"""Testes da proteção "a conexão do banco é sempre fechada ao fim do pedido" (app/database.py e o middleware de app/main.py).

O problema: cada rota abre o banco com get_connection() e o fecha na mão. Se ela dava erro depois do primeiro INSERT ou
UPDATE, a conexão ficava aberta com a gravação pela metade, e TODAS as outras gravações do sistema falhavam com
"database is locked" (de ~100 segundos a mais de 5 minutos, até o Python se livrar da conexão sozinho).

- a parte do banco: get_connection() anota a conexão na lista do pedido; fechar_conexoes desfaz a gravação pela
  metade, fecha o que sobrou e ignora o que a rota já fechou;
- a parte de verdade: sobe o sistema inteiro (uvicorn, numa porta livre, com um banco temporário), provoca os erros
  reproduzidos na auditoria (chave estrangeira e CHECK) e confere que a gravação seguinte funciona logo em seguida.

Roda sobre bancos SQLite em pasta temporária — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import gc
import hashlib
import http.client
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

import app.database as database_mod
from app.main import app


def _banco_temporario(pasta):
    caminho = Path(pasta) / "teste.db"
    with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
        database_mod.atualizar_esquema_do_arquivo(caminho)
    return caminho


class _BancoApontado(unittest.TestCase):
    """Aponta get_connection() para um banco temporário durante o teste."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._db_antigo, self._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(self._tmp.name)
        database_mod.DB_PATH = _banco_temporario(self._tmp.name)
        self.addCleanup(self._restaurar)

    def _restaurar(self):
        database_mod.DB_PATH, database_mod.DATA_DIR = self._db_antigo, self._dir_antigo
        self._tmp.cleanup()

    def _abrir_outra(self, espera_ms=200):
        """Uma segunda conexão, com espera curta, para provar se o banco está travado ou livre."""
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute(f"PRAGMA busy_timeout = {espera_ms}")
        self.addCleanup(conn.close)
        return conn


class TestListaDeConexoesDoPedido(_BancoApontado):
    def test_fora_de_um_pedido_nada_e_anotado(self):
        self.assertIsNone(database_mod._conexoes_do_pedido.get())
        conn = database_mod.get_connection()
        self.addCleanup(conn.close)
        self.assertIsNone(database_mod._conexoes_do_pedido.get())

    def test_dentro_do_pedido_cada_conexao_entra_na_lista_e_ao_encerrar_todas_fecham(self):
        lista, token = database_mod.iniciar_controle_de_conexoes()
        a, b = database_mod.get_connection(), database_mod.get_connection()
        self.assertEqual(lista, [a, b])
        database_mod.encerrar_controle_de_conexoes(lista, token)
        self.assertIsNone(database_mod._conexoes_do_pedido.get())  # deixou de anotar
        for conn in (a, b):
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_uma_conexao_que_a_rota_ja_fechou_nao_da_erro(self):
        lista, token = database_mod.iniciar_controle_de_conexoes()
        a, b = database_mod.get_connection(), database_mod.get_connection()
        a.close()  # como as rotas fazem (conn.close())
        database_mod.encerrar_controle_de_conexoes(lista, token)
        with self.assertRaises(sqlite3.ProgrammingError):
            b.execute("SELECT 1")

    def test_um_erro_ao_fechar_uma_conexao_nao_impede_de_fechar_as_outras(self):
        ruim = mock.Mock()
        ruim.in_transaction = True
        ruim.rollback.side_effect = sqlite3.OperationalError("falhou")
        ruim.close.side_effect = sqlite3.OperationalError("falhou de novo")
        boa = database_mod.get_connection()
        self.assertEqual(database_mod.fechar_conexoes([ruim, boa]), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            boa.execute("SELECT 1")

    def test_uma_conexao_aberta_numa_thread_pode_ser_fechada_por_outra(self):
        # a rota roda numa thread do servidor; quem fecha, no erro, é o middleware, em outra
        achadas = []
        t = threading.Thread(target=lambda: achadas.append(database_mod.get_connection()))
        t.start()
        t.join()
        self.assertEqual(database_mod.fechar_conexoes(achadas), 0)
        with self.assertRaises(sqlite3.ProgrammingError):
            achadas[0].execute("SELECT 1")


class TestGravacaoPelaMetade(_BancoApontado):
    def _deixar_gravacao_pela_metade(self):
        conn = database_mod.get_connection()
        conn.execute("INSERT INTO config (chave, valor) VALUES ('teste-pela-metade', '1')")  # sem commit, sem close
        return conn

    def test_a_gravacao_esquecida_trava_o_banco_e_fechar_libera(self):
        esquecida = self._deixar_gravacao_pela_metade()
        outra = self._abrir_outra()
        with self.assertRaises(sqlite3.OperationalError) as erro:
            outra.execute("INSERT INTO config (chave, valor) VALUES ('outra', '1')")
        self.assertIn("locked", str(erro.exception))

        self.assertEqual(database_mod.fechar_conexoes([esquecida]), 1)

        outra.execute("INSERT INTO config (chave, valor) VALUES ('outra', '1')")  # agora grava
        outra.commit()

    def test_o_que_estava_pela_metade_e_desfeito_nao_gravado(self):
        esquecida = self._deixar_gravacao_pela_metade()
        database_mod.fechar_conexoes([esquecida])
        conn = database_mod.get_connection()
        self.addCleanup(conn.close)
        self.assertIsNone(conn.execute("SELECT 1 FROM config WHERE chave='teste-pela-metade'").fetchone())

    def test_ao_encerrar_o_pedido_a_gravacao_pela_metade_vai_para_o_log(self):
        lista, token = database_mod.iniciar_controle_de_conexoes()
        self._deixar_gravacao_pela_metade()
        with self.assertLogs("locacao", level="WARNING") as registro:
            self.assertEqual(database_mod.encerrar_controle_de_conexoes(lista, token), 1)
        self.assertIn("pela metade", registro.output[0])

    def test_pedido_normal_sem_gravacao_pendente_nao_registra_aviso(self):
        lista, token = database_mod.iniciar_controle_de_conexoes()
        conn = database_mod.get_connection()
        conn.execute("INSERT INTO config (chave, valor) VALUES ('normal', '1')")
        conn.commit()
        conn.close()
        with self.assertNoLogs("locacao", level="WARNING"):
            self.assertEqual(database_mod.encerrar_controle_de_conexoes(lista, token), 0)


class _Resposta:
    def __init__(self, status, local):
        self.status, self.local = status, local
        partes = urlparse(local)
        self.caminho, self.msg = partes.path, parse_qs(partes.query).get("msg", [""])[-1]


class TestSistemaInteiroNaoTravaDepoisDeUmErro(_BancoApontado):
    """Sobe o sistema de verdade e reproduz os erros da auditoria."""

    def setUp(self):
        super().setUp()
        # sem o coletor de lixo, uma conexão esquecida nunca é liberada sozinha: o teste falharia sem a proteção
        gc.disable()
        self.addCleanup(gc.enable)
        self.token = "token-de-teste-da-conexao"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute(
            "INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
            (hashlib.sha256(self.token.encode()).hexdigest(), agora, agora + 3600),
        )
        conn.commit()
        conn.close()
        self._subir_servidor()

    def _subir_servidor(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.porta = s.getsockname()[1]
        self.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.porta, log_level="critical"))
        self.thread = threading.Thread(target=self.servidor.run, daemon=True)
        self.thread.start()
        limite = time.time() + 15
        while not self.servidor.started and time.time() < limite:
            time.sleep(0.05)
        self.assertTrue(self.servidor.started, "o servidor de teste não subiu")
        self.addCleanup(self._parar_servidor)

    def _parar_servidor(self):
        self.servidor.should_exit = True
        self.thread.join(timeout=15)

    def _pedido(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            corpo = urlencode(dados or {}) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            r.read()
            return _Resposta(r.status, r.getheader("Location") or "")
        finally:
            conn.close()

    def _linhas(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            return conn.execute(consulta, args).fetchall()
        finally:
            conn.close()

    def _gravar_movimentacao(self, descricao):
        t0 = time.time()
        r = self._pedido("POST", "/financeiro/movimentacao/novo",
                         {"tipo": "entrada", "valor": "10", "data": "2026-09-30", "descricao": descricao})
        return r, time.time() - t0

    def _conferir_que_a_gravacao_seguinte_funciona(self, descricao):
        r, demora = self._gravar_movimentacao(descricao)
        self.assertEqual(r.status, 303, "a gravação depois do erro falhou: o banco ficou travado")
        self.assertLess(demora, 3, "a gravação esperou o banco destravar (o erro deixou a conexão aberta)")
        self.assertEqual(self._linhas("SELECT COUNT(*) FROM movimentacoes WHERE descricao=?", descricao), [(1,)])

    def test_pedido_normal_continua_gravando(self):
        self._conferir_que_a_gravacao_seguinte_funciona("normal")

    def test_erro_de_chave_estrangeira_em_conta_a_pagar_nao_trava_o_resto(self):
        # (fornecedor que não existe agora é recusado com mensagem, sem chegar ao banco; o erro de chave estrangeira que sobrar cai
        # no tratador de conflito do banco, também com mensagem — em nenhum caso o banco fica travado)
        r = self._pedido("POST", "/financeiro/pagar/novo",
                         {"fornecedor_id": "999999", "descricao": "fk", "valor": "10", "vencimento": "2026-10-10", "categoria": "x"})
        self.assertEqual((r.status, r.caminho), (303, "/financeiro"))
        self._conferir_que_a_gravacao_seguinte_funciona("depois da chave estrangeira")

    def test_erro_de_chave_estrangeira_em_conta_a_receber_nao_trava_o_resto(self):
        r = self._pedido("POST", "/financeiro/receber/novo",
                         {"cliente_id": "99999999", "descricao": "fk", "valor": "10", "vencimento": "2026-10-10", "forma_pagamento": "pix", "locacao_id": ""})
        self.assertEqual((r.status, r.caminho), (303, "/financeiro"))
        self._conferir_que_a_gravacao_seguinte_funciona("depois da conta a receber")

    def _falha_depois_de_gravar_pela_metade(self):
        """Faz a rota de conta a receber gravar uma linha e, em seguida, dar um erro de verdade (500), com a transação ainda aberta."""
        from app.routers import financeiro as financeiro_router

        def quebra(conn, *args, **kwargs):
            conn.execute("INSERT INTO movimentacoes (tipo, valor, data, descricao) VALUES ('entrada', 1, '2026-09-30', 'pela metade')")
            raise RuntimeError("falha de teste")

        return mock.patch.object(financeiro_router, "lancar_conta_do_contrato", quebra)

    def test_erro_de_verdade_no_meio_da_gravacao_nao_trava_o_resto(self):
        with self._falha_depois_de_gravar_pela_metade():
            r = self._pedido("POST", "/financeiro/receber/novo",
                             {"cliente_id": "", "descricao": "x", "valor": "10", "vencimento": "2026-10-10", "forma_pagamento": "", "locacao_id": "1"})
        self.assertEqual(r.status, 500)
        self._conferir_que_a_gravacao_seguinte_funciona("depois do erro de verdade")
        self.assertEqual(self._linhas("SELECT COUNT(*) FROM movimentacoes WHERE descricao='pela metade'"), [(0,)])   # o que deu erro não ficou gravado

    def _locacao_migrada(self):
        """Um contrato migrado da planilha: o status do pagamento dele ainda vai direto para o banco, sem conferir a lista
        (o contrato criado no sistema só aceita os ajustes manuais), então um valor fora da lista dá o erro de CHECK."""
        conn = sqlite3.connect(database_mod.DB_PATH)
        cur = conn.execute("INSERT INTO locacoes (numero_contrato, origem, data_evento) VALUES ('MIG-1', 'migrado', '2026-01-10')")
        conn.commit()
        locacao_id = cur.lastrowid
        conn.close()
        return locacao_id

    def test_erro_de_CHECK_no_status_do_contrato_nao_trava_o_resto(self):
        # (o erro de CHECK vinha de /clientes/novo com tipo_pessoa "XX" e do tipo errado no caixa; os dois agora são
        # recusados antes de chegar ao banco — ver test_mensagem_no_lugar_de_erro e test_financeiro_datas_e_valores)
        loc = self._locacao_migrada()
        antes = self._linhas("SELECT status_financeiro FROM locacoes WHERE id=?", loc)
        r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "xyz"})
        self.assertEqual((r.status, r.caminho), (303, f"/locacoes/{loc}"))            # agora recusado com mensagem, antes de chegar ao banco
        self.assertIn("Situação de pagamento inválida", r.msg)
        self._conferir_que_a_gravacao_seguinte_funciona("depois do contrato")
        self.assertEqual(self._linhas("SELECT status_financeiro FROM locacoes WHERE id=?", loc), antes)  # o que deu erro não ficou gravado

    def test_varios_erros_seguidos_continuam_sem_travar(self):
        loc = self._locacao_migrada()
        for _ in range(3):
            with self._falha_depois_de_gravar_pela_metade():
                r = self._pedido("POST", "/financeiro/receber/novo",
                                 {"cliente_id": "", "descricao": "x", "valor": "10", "vencimento": "2026-10-10", "forma_pagamento": "", "locacao_id": str(loc)})
            self.assertEqual(r.status, 500)
        self._conferir_que_a_gravacao_seguinte_funciona("depois de tres erros")

    def test_tela_de_login_e_leituras_seguem_funcionando(self):
        self.assertEqual(self._pedido("GET", "/login").status, 200)
        self.assertEqual(self._pedido("GET", "/financeiro").status, 200)


if __name__ == "__main__":
    unittest.main()
