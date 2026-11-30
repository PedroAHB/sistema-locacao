"""Teste de app/routers/clientes.py: a rota detalhe() mostra o mesmo saldo "em aberto" (valor menos
o já pago) usado no resto do sistema (total_em_aberto/saldo_receber_por_cliente, já usada na lista de
Clientes) — antes desta correção, a ficha do cliente somava o valor CHEIO das contas em aberto/parcial,
ignorando quanto já tinha sido pago, mostrando um "em aberto" maior do que o real para qualquer cliente
com pagamento parcial.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
import app.main as main_mod
from app.utils import apresentacao as apresentacao_mod
from app.routers import clientes


class _NoCloseConnection(sqlite3.Connection):
    """base_ctx e detalhe() fecham a conexão ao final; pra reaproveitar a mesma conexão em memória
    entre as chamadas do teste, o close() dela não fecha de fato."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class _RequestFake:
    query_params = {}

    class state:
        usuario = "Teste"


class TestFichaDoClienteMostraOSaldoCerto(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        # detalhe() usa clientes.get_connection; base_ctx (chamada por detalhe) usa app.utils.apresentacao.get_connection
        # direto — os dois precisam apontar pra mesma conexão de teste
        patcher_conn1 = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher_conn1.start()
        self.addCleanup(patcher_conn1.stop)
        patcher_conn2 = mock.patch.object(apresentacao_mod, "get_connection", lambda: self.conn)
        patcher_conn2.start()
        self.addCleanup(patcher_conn2.stop)

        self.capturado = {}

        def _fake_template_response(request, nome, ctx):
            self.capturado.update(ctx)
            return "resposta-fake"

        patcher_tpl = mock.patch.object(main_mod.templates, "TemplateResponse", _fake_template_response)
        patcher_tpl.start()
        self.addCleanup(patcher_tpl.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def _conta(self, valor, valor_pago, status="parcial"):
        self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) "
            "VALUES (?, 'conta', ?, ?, '2026-10-01', ?)",
            (self.cli, valor, valor_pago, status),
        )

    def _abrir_ficha(self):
        clientes.detalhe(_RequestFake(), self.cli)
        return self.capturado["total_aberto"]

    def test_conta_parcial_mostra_o_saldo_e_nao_o_valor_cheio(self):
        self._conta(valor=300.0, valor_pago=100.0)  # saldo real: 200
        self.assertEqual(self._abrir_ficha(), 200.0)

    def test_bate_com_a_mesma_conta_usada_na_lista_de_clientes(self):
        from app.utils import saldo_receber_por_cliente
        self._conta(valor=500.0, valor_pago=120.0)
        self._conta(valor=80.0, valor_pago=0.0)
        esperado = saldo_receber_por_cliente(self.conn).get(self.cli)
        self.assertEqual(self._abrir_ficha(), esperado)
        self.assertEqual(esperado, 460.0)

    def test_conta_totalmente_paga_nao_conta_no_em_aberto(self):
        self._conta(valor=100.0, valor_pago=100.0, status="pago")
        self.assertEqual(self._abrir_ficha(), 0.0)

    def test_sem_nenhuma_conta_fica_zero(self):
        self.assertEqual(self._abrir_ficha(), 0.0)


if __name__ == "__main__":
    unittest.main()
