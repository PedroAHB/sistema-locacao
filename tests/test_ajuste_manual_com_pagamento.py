"""Testes de app/routers/locacoes.py: atualizar_status exige confirmação explícita ao ajustar um
contrato para Cortesia/Não aplicável quando ele já tem pagamento real registrado (relatórios +
Financeiro) — sincronizar_conta_receber_contrato zera o "valor pago" exibido nesses dois ajustes, o
que sem essa confirmação era um jeito fácil (por engano ou não) de esconder que um cliente pagou.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import locacoes
from app.utils import recalcular_valor_total_contrato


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


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(locacoes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00',
                       '2026-10-01 10:00', 300, 300)""",
            (self.cli,),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 300)",
            (self.loc,),
        )
        recalcular_valor_total_contrato(self.conn, self.loc)

    def _pagar_via_relatorio(self, valor_pago):
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'devolucao_parcial', 'R-1', '2026-09-05 10:00', ?)",
            (self.loc, valor_pago),
        )

    def _status_financeiro(self):
        return self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (self.loc,)).fetchone()["status_financeiro"]

    def _ajustar(self, status_financeiro, confirmar_ajuste=""):
        return locacoes.atualizar_status(self.loc, status_financeiro=status_financeiro, confirmar_ajuste=confirmar_ajuste)


class TestExigeConfirmacaoComPagamentoReal(Base):
    def test_cortesia_com_pagamento_sem_confirmar_e_recusado(self):
        self._pagar_via_relatorio(150)
        resp = self._ajustar("cortesia")
        msg = _msg(resp)
        self.assertIn("já tem", msg)
        self.assertIn("R$ 150,00", msg)
        self.assertEqual(self._status_financeiro(), "pendente")  # nada mudou

    def test_cortesia_com_pagamento_e_confirmando_e_aceito(self):
        self._pagar_via_relatorio(150)
        resp = self._ajustar("cortesia", confirmar_ajuste="1")
        self.assertIn("Situação atualizada", _msg(resp))
        self.assertEqual(self._status_financeiro(), "cortesia")

    def test_nao_aplicavel_com_pagamento_sem_confirmar_e_recusado(self):
        self._pagar_via_relatorio(150)
        resp = self._ajustar("nao_aplicavel")
        self.assertIn("já tem", _msg(resp))
        self.assertEqual(self._status_financeiro(), "pendente")

    def test_cortesia_sem_nenhum_pagamento_nao_precisa_confirmar(self):
        resp = self._ajustar("cortesia")
        self.assertIn("Situação atualizada", _msg(resp))
        self.assertEqual(self._status_financeiro(), "cortesia")

    def test_nao_recebido_com_pagamento_nao_exige_essa_confirmacao(self):
        # a confirmação é só para cortesia/não aplicável (que zeram o valor pago exibido) — "não
        # recebido" tem semântica própria (equipamento não devolvido) e não é o foco deste achado
        self._pagar_via_relatorio(150)
        resp = self._ajustar("nao_recebido")
        self.assertIn("Situação atualizada", _msg(resp))
        self.assertEqual(self._status_financeiro(), "nao_recebido")


if __name__ == "__main__":
    unittest.main()
