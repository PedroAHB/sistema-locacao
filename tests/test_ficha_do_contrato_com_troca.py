"""Testes: a ficha do contrato (GET /locacoes/{id}) abre quando o contrato tem um item criado por uma Troca.

O caso: troca total de um Martelo Rompedor por ele mesmo, com frete de
R$ 40: a ficha dava erro 500 ("Algo deu errado"). O item que ENTRA NUMA TROCA não tem valor próprio (valor_calculado
fica vazio: o valor do item que saiu já está no contrato), e o "Subtotal dos itens" — que aparece quando o contrato tem
frete, desconto, acréscimo, remessa ou renovação — somava os valores sem tratar o vazio. Agora o item sem valor fica de
fora da soma.

Sobe o sistema inteiro (uvicorn, numa porta livre, com um banco temporário) e abre a ficha de verdade. Nunca toca o banco
real.

Rodar com:
    python -m unittest discover -s tests
"""
import hashlib
import http.client
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

import app.database as database_mod
from app.main import app


class TestFichaDoContratoComTroca(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-ficha-troca"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
                     (hashlib.sha256(cls.token.encode()).hexdigest(), agora, agora + 3600))
        conn.commit()
        conn.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.porta = s.getsockname()[1]
        cls.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cls.porta, log_level="critical"))
        cls.thread = threading.Thread(target=cls.servidor.run, daemon=True)
        cls.thread.start()
        limite = time.time() + 15
        while not cls.servidor.started and time.time() < limite:
            time.sleep(0.05)
        assert cls.servidor.started, "o servidor de teste não subiu"

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.thread.join(timeout=15)
        database_mod.DB_PATH, database_mod.DATA_DIR = cls._db_antigo, cls._dir_antigo
        cls._tmp.cleanup()

    # ------------------------------------------------------------------ apoio
    def _sql(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            linhas = conn.execute(consulta, args).fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _abrir(self, caminho):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", caminho, headers={"Cookie": f"locacao_sessao={self.token}"})
            r = conn.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _contrato(self, valor_total, frete=0.0, desconto=0.0, acrescimo=0.0, itens=((125.0, "diaria"),)):
        """Contrato do sistema com os itens (valor, período). Retorna (contrato, [ids dos itens])."""
        n = self._sql("SELECT COUNT(*) FROM locacoes")[0][0] + 1
        cli = self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {n}")[0][0]
        loc = self._sql(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio,
                                     data_devolucao_prevista, valor_total, valor_original, frete, desconto, acrescimo)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-30', '2026-09-30 15:49', '2026-10-30 10:00', ?, ?, ?, ?, ?) RETURNING id""",
            cli, f"FT{n}", valor_total, valor_total, frete, desconto, acrescimo)[0][0]
        ids = [self._sql(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, periodo, valor_calculado) VALUES (?, 'Martelo Rompedor 10 kg', 1, ?, ?) RETURNING id",
            loc, periodo if valor is not None else None, valor)[0][0] for valor, periodo in itens]
        return loc, ids

    def _troca_com_substituto(self, loc, item):
        """Uma troca total do item por um igual: o substituto nasce sem valor, ligado ao relatório da troca."""
        rel = self._sql(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'troca_total', ?, '2026-09-30 15:49') RETURNING id",
            loc, f"TR{loc}")[0][0]
        self._sql("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 1)", rel, item)
        return self._sql(
            """INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, troca_relatorio_id, troca_item_original_id)
               VALUES (?, 'Martelo Rompedor 10 kg', 1, ?, ?) RETURNING id""", loc, rel, item)[0][0]

    def _subtotal(self, html):
        achado = re.search(r"Subtotal dos itens</th><td class=\"num mono\">(.*?)</td>", html)
        return achado.group(1) if achado else None

    # ------------------------------------------------------------------ os casos
    def test_troca_total_do_mesmo_equipamento_com_frete(self):
        loc, (item,) = self._contrato(165.0, frete=40.0)
        self._troca_com_substituto(loc, item)
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertEqual(self._subtotal(html), "R$ 125,00")          # o item da troca não tem valor e fica de fora
        self.assertIn("Frete", html)

    def test_com_desconto_e_acrescimo(self):
        loc, (item,) = self._contrato(130.0, desconto=15.0, acrescimo=20.0)
        self._troca_com_substituto(loc, item)
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertEqual(self._subtotal(html), "R$ 125,00")
        self.assertIn("Desconto", html)
        self.assertIn("Acréscimo", html)

    def test_troca_parcial_de_varios_itens(self):
        loc, (a, b) = self._contrato(190.0, frete=40.0, itens=((100.0, "diaria"), (50.0, "diaria")))
        self._troca_com_substituto(loc, a)
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertEqual(self._subtotal(html), "R$ 150,00")

    def test_sem_nenhum_valor_nos_itens_nao_da_erro(self):
        loc, (item,) = self._contrato(40.0, frete=40.0, itens=((None, None),))
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertEqual(self._subtotal(html), "R$ 0,00")

    def test_contrato_sem_troca_continua_com_o_mesmo_subtotal(self):
        loc, _ = self._contrato(190.0, frete=40.0, itens=((100.0, "diaria"), (50.0, "diaria")))
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertEqual(self._subtotal(html), "R$ 150,00")

    def test_contrato_sem_frete_nem_ajuste_nao_mostra_a_tabela_de_subtotal(self):
        loc, (item,) = self._contrato(125.0)
        self._troca_com_substituto(loc, item)
        status, html = self._abrir(f"/locacoes/{loc}")
        self.assertEqual(status, 200)
        self.assertIsNone(self._subtotal(html))

    def test_a_tela_do_relatorio_da_troca_e_a_lista_de_contratos_tambem_abrem(self):
        loc, (item,) = self._contrato(165.0, frete=40.0)
        self._troca_com_substituto(loc, item)
        rel = self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)[0][0]
        for caminho in (f"/locacoes/{loc}/relatorio/{rel}", f"/locacoes/{loc}/relatorio/novo", "/locacoes"):
            with self.subTest(caminho=caminho):
                self.assertEqual(self._abrir(caminho)[0], 200)


if __name__ == "__main__":
    unittest.main()
