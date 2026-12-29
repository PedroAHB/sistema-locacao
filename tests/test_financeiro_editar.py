"""Testes de app/routers/financeiro.py: receber_editar_salvar e pagar_editar_salvar recalculam
o status da conta (aberto/parcial/pago) depois de qualquer edição de valor — antes desta correção,
uma conta avulsa editada depois de "Pago" continuava marcada "Pago" mesmo passando a ter saldo
devedor, sumindo dos indicadores de "em aberto"/inadimplência. "Cancelado" nunca é recalculado:
editar uma conta cancelada não deve reativá-la sozinha.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tests  # noqa: F401 — antes do app: a edição escreve na Atividade, e ela tem de ir para a pasta temporária
from app.database import SCHEMA_PATH
from app.routers import financeiro

PEDIDO = SimpleNamespace(state=SimpleNamespace(usuario="Teste"))


class _NoCloseConnection(sqlite3.Connection):
    """A rota fecha a conexão ao final (conn.close()); pra conseguir ler o resultado depois no
    teste, o close() dessa conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(financeiro, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _conta_receber(self, valor, valor_pago=0.0, status="aberto"):
        return self.conn.execute(
            "INSERT INTO contas_receber (descricao, valor, valor_pago, vencimento, status) "
            "VALUES ('conta avulsa', ?, ?, '2026-10-01', ?)",
            (valor, valor_pago, status),
        ).lastrowid

    def _conta_pagar(self, valor, valor_pago=0.0, status="aberto"):
        return self.conn.execute(
            "INSERT INTO contas_pagar (descricao, valor, valor_pago, vencimento, status) "
            "VALUES ('conta avulsa', ?, ?, '2026-10-01', ?)",
            (valor, valor_pago, status),
        ).lastrowid

    def _status_receber(self, cid):
        return self.conn.execute("SELECT status FROM contas_receber WHERE id=?", (cid,)).fetchone()["status"]

    def _status_pagar(self, cid):
        return self.conn.execute("SELECT status FROM contas_pagar WHERE id=?", (cid,)).fetchone()["status"]


class TestReceberEditarRecalculaStatus(Base):
    def test_aumentar_valor_de_conta_paga_vira_parcial(self):
        cid = self._conta_receber(valor=100.0, valor_pago=100.0, status="pago")
        financeiro.receber_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=300.0, vencimento="2026-10-01", forma_pagamento="")
        self.assertEqual(self._status_receber(cid), "parcial")

    def test_diminuir_valor_ate_o_ja_pago_vira_pago(self):
        cid = self._conta_receber(valor=300.0, valor_pago=200.0, status="parcial")
        financeiro.receber_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=200.0, vencimento="2026-10-01", forma_pagamento="")
        self.assertEqual(self._status_receber(cid), "pago")

    def test_sem_nenhum_pagamento_continua_aberto(self):
        cid = self._conta_receber(valor=100.0, valor_pago=0.0, status="aberto")
        financeiro.receber_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=150.0, vencimento="2026-10-01", forma_pagamento="")
        self.assertEqual(self._status_receber(cid), "aberto")

    def test_conta_cancelada_nao_e_reativada_pela_edicao(self):
        cid = self._conta_receber(valor=100.0, valor_pago=0.0, status="cancelado")
        financeiro.receber_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=150.0, vencimento="2026-10-01", forma_pagamento="")
        self.assertEqual(self._status_receber(cid), "cancelado")


class TestPagarEditarRecalculaStatus(Base):
    def test_aumentar_valor_de_conta_paga_vira_parcial(self):
        cid = self._conta_pagar(valor=100.0, valor_pago=100.0, status="pago")
        financeiro.pagar_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=300.0, vencimento="2026-10-01", categoria="")
        self.assertEqual(self._status_pagar(cid), "parcial")

    def test_diminuir_valor_ate_o_ja_pago_vira_pago(self):
        cid = self._conta_pagar(valor=300.0, valor_pago=200.0, status="parcial")
        financeiro.pagar_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=200.0, vencimento="2026-10-01", categoria="")
        self.assertEqual(self._status_pagar(cid), "pago")

    def test_conta_cancelada_nao_e_reativada_pela_edicao(self):
        cid = self._conta_pagar(valor=100.0, valor_pago=0.0, status="cancelado")
        financeiro.pagar_editar_salvar(PEDIDO, cid, descricao="conta avulsa", valor=150.0, vencimento="2026-10-01", categoria="")
        self.assertEqual(self._status_pagar(cid), "cancelado")


if __name__ == "__main__":
    unittest.main()
