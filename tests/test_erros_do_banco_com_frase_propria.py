"""Testes: disco cheio, banco em uso, arquivo bloqueado e banco danificado têm a sua frase, em vez da página "Algo deu errado" (app/erros_do_banco.py
e app/main.py). Achado DUR-06 do teste de durabilidade de 16/10/2026.

Os erros são os de verdade do SQLite (disco cheio de verdade com PRAGMA max_page_count, arquivo preso por outra conexão, arquivo só de leitura,
pasta que não existe, arquivo que não é banco): se uma versão nova do SQLite mudar a mensagem, o teste avisa.

Rodar com:
    python -m unittest tests.test_erros_do_banco_com_frase_propria
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.erros_do_banco as erros
import app.main as main_mod
import app.routers.clientes as clientes_router
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_cliente import dados_do_cliente


def _erro_de_verdade(funcao):
    try:
        funcao()
    except sqlite3.Error as erro:
        return erro
    raise AssertionError("o SQLite não deu o erro esperado")


class TestClassificacaoComErrosReais(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.pasta = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_disco_cheio(self):
        caminho = self.pasta / "cheio.db"
        conn = sqlite3.connect(caminho)
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.commit()
        conn.execute("PRAGMA max_page_count = 8")           # o mesmo erro de um disco sem espaço: o arquivo não pode crescer

        def encher():
            for _ in range(500):
                conn.execute("INSERT INTO t VALUES (?)", ("x" * 4000,))
        erro = _erro_de_verdade(encher)
        conn.close()
        self.assertIn("full", str(erro).lower())
        self.assertEqual(erros.classificar(erro).chave, "disco_cheio")

    def test_banco_em_uso_por_outra_conexao(self):
        caminho = self.pasta / "em_uso.db"
        a = sqlite3.connect(caminho, timeout=0)
        a.execute("CREATE TABLE t (x)")
        a.commit()
        a.execute("BEGIN IMMEDIATE")
        b = sqlite3.connect(caminho, timeout=0)
        erro = _erro_de_verdade(lambda: b.execute("BEGIN IMMEDIATE"))
        a.rollback()
        a.close()
        b.close()
        self.assertEqual(erros.classificar(erro).chave, "ocupado")

    def test_arquivo_so_de_leitura(self):
        caminho = self.pasta / "leitura.db"
        c = sqlite3.connect(caminho)
        c.execute("CREATE TABLE t (x)")
        c.commit()
        c.close()
        so_leitura = sqlite3.connect(caminho.as_uri() + "?mode=ro", uri=True)
        erro = _erro_de_verdade(lambda: so_leitura.execute("INSERT INTO t VALUES (1)"))
        so_leitura.close()
        self.assertEqual(erros.classificar(erro).chave, "inacessivel")

    def test_pasta_que_nao_existe(self):
        erro = _erro_de_verdade(lambda: sqlite3.connect(self.pasta / "sumiu" / "x.db").execute("SELECT 1"))
        self.assertEqual(erros.classificar(erro).chave, "inacessivel")

    def test_arquivo_que_nao_e_banco(self):
        caminho = self.pasta / "lixo.db"
        caminho.write_bytes(b"isto nao e um banco de dados " * 200)
        erro = _erro_de_verdade(lambda: sqlite3.connect(caminho).execute("SELECT * FROM sqlite_master").fetchall())
        self.assertEqual(erros.classificar(erro).chave, "danificado")

    def test_banco_com_paginas_estragadas(self):
        caminho = self.pasta / "estragado.db"
        c = sqlite3.connect(caminho)
        c.execute("CREATE TABLE t (x TEXT)")
        for i in range(300):
            c.execute("INSERT INTO t VALUES (?)", ("linha %d " % i * 20,))
        c.commit()
        c.close()
        dados = bytearray(caminho.read_bytes())
        for i in range(4096 * 2, len(dados), 7):             # estraga o conteúdo das páginas depois do cabeçalho
            dados[i] = 0xFF
        caminho.write_bytes(bytes(dados))
        c = sqlite3.connect(caminho)
        erro = _erro_de_verdade(lambda: c.execute("SELECT * FROM t").fetchall())
        c.close()
        self.assertEqual(erros.classificar(erro).chave, "danificado")

    def test_o_que_nao_e_de_arquivo_ou_disco_nao_e_classificado(self):
        self.assertIsNone(erros.classificar(sqlite3.IntegrityError("UNIQUE constraint failed: clientes.nome")))
        self.assertIsNone(erros.classificar(sqlite3.OperationalError("no such table: nada")))
        self.assertIsNone(erros.classificar(sqlite3.ProgrammingError("Cannot operate on a closed database.")))
        self.assertIsNone(erros.classificar(ValueError("database is locked")))        # só vale erro do SQLite
        self.assertIsNone(erros.classificar(RuntimeError("disk is full")))

    def test_toda_causa_tem_frase_de_tela_e_de_aviso(self):
        for p in (erros._DISCO_CHEIO, erros._OCUPADO, erros._INACESSIVEL, erros._DANIFICADO):
            self.assertTrue(p.titulo and p.texto and p.curto, p.chave)
            self.assertLess(len(p.curto), 260, p.chave)            # o aviso sobe no endereço da tela: curto
            for frase in (p.titulo, p.texto, p.curto):
                self.assertNotRegex(frase, r"sqlite|OperationalError|traceback", msg=p.chave)       # nada técnico na tela
        self.assertIn("Nada foi gravado", erros._OCUPADO.curto)
        self.assertIn("backups", erros._DANIFICADO.texto)

    def test_o_aviso_da_atividade_sai_uma_vez_a_cada_dez_minutos_por_causa(self):
        erros._ultimo_aviso.clear()
        cheio, ocupado = erros._DISCO_CHEIO, erros._OCUPADO
        self.assertTrue(erros.deve_avisar_na_atividade(cheio, agora=1000.0))
        self.assertFalse(erros.deve_avisar_na_atividade(cheio, agora=1001.0))
        self.assertFalse(erros.deve_avisar_na_atividade(cheio, agora=1599.0))
        self.assertTrue(erros.deve_avisar_na_atividade(ocupado, agora=1001.0))     # outra causa avisa na hora
        self.assertTrue(erros.deve_avisar_na_atividade(cheio, agora=1601.0))
        erros._ultimo_aviso.clear()


class TestTelaComAFraseDaCausa(BaseComServidor):
    def setUp(self):
        erros._ultimo_aviso.clear()

    def _pedir_com_erro(self, metodo, caminho, mensagem, dados=None, onde=clientes_router, nome="get_connection"):
        with mock.patch.object(onde, nome, side_effect=sqlite3.OperationalError(mensagem)):
            return self._pedido(metodo, caminho, dados, {"Referer": f"http://127.0.0.1:{self.porta}/clientes"})

    def test_tela_com_disco_cheio_diz_que_o_computador_esta_sem_espaco(self):
        r = self._pedir_com_erro("GET", "/clientes", "database or disk is full")
        self.assertEqual(r.status, 507)
        self.assertIn("O computador está sem espaço", r.corpo)
        self.assertIn("Libere espaço", r.corpo)
        self.assertNotIn("Algo deu errado", r.corpo)

    def test_tela_com_banco_em_uso_pede_para_esperar_e_diz_quando_tentar_de_novo(self):
        r = self._pedir_com_erro("GET", "/clientes", "database is locked")
        self.assertEqual(r.status, 503)
        self.assertEqual(r.cabecalhos.get("retry-after"), "10")
        self.assertIn("O sistema está ocupado", r.corpo)
        self.assertIn("tente de novo", r.corpo)

    def test_tela_com_arquivo_bloqueado_ou_so_de_leitura(self):
        for mensagem in ("unable to open database file", "attempt to write a readonly database", "disk I/O error"):
            r = self._pedir_com_erro("GET", "/clientes", mensagem)
            self.assertEqual(r.status, 503, mensagem)
            self.assertIn("O sistema não consegue usar o banco de dados", r.corpo, mensagem)
            self.assertIn("data\\backups", r.corpo, mensagem)

    def test_tela_com_banco_danificado_manda_parar_e_chamar_quem_cuida(self):
        for mensagem in ("database disk image is malformed", "file is not a database"):
            r = self._pedir_com_erro("GET", "/clientes", mensagem)
            self.assertEqual(r.status, 500, mensagem)
            self.assertIn("O banco de dados está danificado", r.corpo, mensagem)
            self.assertIn("Não apague nada da pasta data", r.corpo, mensagem)

    def test_formulario_volta_para_a_tela_de_origem_com_o_aviso_e_nada_gravado(self):
        r = self._pedir_com_erro("POST", "/clientes/novo", "database or disk is full", dados_do_cliente("Fulano do Disco Cheio"))
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/clientes", "danger"))
        self.assertEqual(r.msg, erros._DISCO_CHEIO.curto)
        self.assertEqual(self._sql("SELECT COUNT(*) FROM clientes WHERE nome='Fulano do Disco Cheio'")[0][0], 0)

    def test_formulario_com_banco_em_uso_diz_para_tentar_de_novo(self):
        r = self._pedir_com_erro("POST", "/clientes/novo", "database is locked", dados_do_cliente("Fulano Ocupado"))
        self.assertEqual((r.status, r.tipo, r.msg), (303, "danger", erros._OCUPADO.curto))

    def test_a_primeira_consulta_do_pedido_falhando_tambem_tem_a_frase(self):
        """A conferência do login é a primeira coisa que toca o banco em todo pedido: se o arquivo está preso, é ali que o erro aparece (no
        middleware, fora do tratador das rotas)."""
        with mock.patch.object(main_mod, "usuario_da_sessao", side_effect=sqlite3.OperationalError("unable to open database file")),                 self.assertNoLogs("uvicorn.error", level="ERROR"):          # a resposta sai do middleware: o erro não sobe até o servidor (que o registraria e fecharia a conexão)
            r = self._pedido("GET", "/clientes")
        self.assertEqual(r.status, 503)
        self.assertIn("O sistema não consegue usar o banco de dados", r.corpo)

    def test_a_primeira_consulta_falhando_num_formulario_volta_com_o_aviso(self):
        with mock.patch.object(main_mod, "usuario_da_sessao", side_effect=sqlite3.OperationalError("database or disk is full")),                 self.assertNoLogs("uvicorn.error", level="ERROR"):
            r = self._pedido("POST", "/clientes/novo", dados_do_cliente("X"), {"Referer": f"http://127.0.0.1:{self.porta}/clientes"})
        self.assertEqual((r.status, r.caminho, r.msg), (303, "/clientes", erros._DISCO_CHEIO.curto))

    def test_erro_do_banco_que_nao_e_de_arquivo_continua_na_pagina_de_erro_de_sempre(self):
        r = self._pedir_com_erro("GET", "/clientes", "no such table: clientes")
        self.assertEqual(r.status, 500)
        self.assertIn("Algo deu errado", r.corpo)

    def test_dado_repetido_continua_com_o_aviso_proprio(self):
        with mock.patch.object(clientes_router, "get_connection", side_effect=sqlite3.IntegrityError("UNIQUE constraint failed: x.y")):
            r = self._pedido("POST", "/clientes/novo", dados_do_cliente("Repetido"), {"Referer": f"http://127.0.0.1:{self.porta}/clientes"})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("já existe um registro com esses dados", r.msg)

    def test_depois_do_problema_o_sistema_volta_ao_normal(self):
        self._pedir_com_erro("GET", "/clientes", "database or disk is full")
        r = self._pedido("GET", "/clientes")
        self.assertEqual(r.status, 200)

    def test_o_registro_guarda_o_detalhe_e_a_atividade_so_avisa_uma_vez(self):
        with self.assertLogs("locacao", level="ERROR") as capturado:
            for _ in range(3):
                self._pedir_com_erro("GET", "/clientes", "database or disk is full")
        todas = "\n".join(capturado.output)
        self.assertEqual(todas.count("database or disk is full"), 3)                 # o detalhe técnico, sempre, no registro
        self.assertEqual(todas.count("[ATIVIDADE] O computador está sem espaço"), 1)   # a tela Atividade, uma vez só


if __name__ == "__main__":
    unittest.main()
