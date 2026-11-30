"""Teste de app/routers/financeiro.py: o registro de pagamento das contas a pagar (fornecedores)
passa a ter a mesma riqueza do das contas a receber — quem pagou, forma de pagamento e data/hora
(inclusive retroativa), numa tela própria (GET /financeiro/pagar/{id}/pagamento), em vez do
formulário mínimo (só o valor) que ficava embutido na linha da lista. Os dois fluxos alimentam o
mesmo Caixa (tabela movimentacoes), que já tinha as colunas forma_pagamento/responsavel prontas —
só o lado de contas a pagar não as usava.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
import app.main as main_mod
from app.utils import apresentacao as apresentacao_mod
from app.routers import financeiro


class _NoCloseConnection(sqlite3.Connection):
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


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(financeiro, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher2 = mock.patch.object(apresentacao_mod, "get_connection", lambda: self.conn)
        patcher2.start()
        self.addCleanup(patcher2.stop)

        self.fornecedor = self.conn.execute(
            "INSERT INTO fornecedores (razao_social) VALUES ('Ferragens Campinas')"
        ).lastrowid

    def _conta_pagar(self, valor=300.0, valor_pago=0.0, status="aberto"):
        return self.conn.execute(
            "INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status) "
            "VALUES (?, 'Cimento e areia', ?, ?, '2026-10-01', ?)",
            (self.fornecedor, valor, valor_pago, status),
        ).lastrowid

    def _conta(self, cid):
        return dict(self.conn.execute("SELECT * FROM contas_pagar WHERE id=?", (cid,)).fetchone())

    def _movimentacao(self, cid):
        return dict(self.conn.execute(
            "SELECT * FROM movimentacoes WHERE conta_pagar_id=? ORDER BY id DESC LIMIT 1", (cid,)
        ).fetchone())

    def _pagar(self, cid, valor, forma_pagamento="", responsavel="", data_hora=""):
        return financeiro.pagar_pagamento(
            cid, valor=valor, forma_pagamento=forma_pagamento, responsavel=responsavel, data_hora=data_hora
        )


class TestDetalhesDoPagamento(Base):
    """Espelha TestDetalhesDoPagamento de test_contas_do_contrato.py, do lado de contas a pagar."""

    def test_forma_de_pagamento_quem_pagou_e_data_hora_ficam_na_movimentacao(self):
        cid = self._conta_pagar(valor=300.0)
        resp = self._pagar(cid, 100.0, forma_pagamento="PIX", responsavel="Maria", data_hora="2026-09-20T14:30")
        self.assertIn("Pagamento registrado", _msg(resp))
        mov = self._movimentacao(cid)
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"], mov["data"]), ("PIX", "Maria", "2026-09-20 14:30"))
        self.assertEqual(self._conta(cid)["pagamento"], "2026-09-20")

    def test_sem_informar_nada_fica_em_branco_e_usa_agora(self):
        cid = self._conta_pagar(valor=300.0)
        self._pagar(cid, 100.0)
        mov = self._movimentacao(cid)
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"]), (None, None))
        hoje = date.today().isoformat()
        self.assertEqual(mov["data"][:10], hoje)
        self.assertEqual(self._conta(cid)["pagamento"], hoje)

    def test_espacos_em_branco_viram_none(self):
        cid = self._conta_pagar(valor=300.0)
        self._pagar(cid, 50.0, forma_pagamento="  ", responsavel="   ", data_hora="  ")
        mov = self._movimentacao(cid)
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"]), (None, None))


class TestRegrasDoPagamentoContinuamValendo(Base):
    def test_valor_zero_ou_negativo_e_recusado(self):
        cid = self._conta_pagar(valor=300.0)
        self.assertIn("maior que zero", _msg(self._pagar(cid, 0)))

    def test_conta_inexistente(self):
        self.assertIn("não encontrada", _msg(self._pagar(9999, 10.0)))

    def test_conta_ja_paga_recusa_novo_pagamento(self):
        cid = self._conta_pagar(valor=300.0, valor_pago=300.0, status="pago")
        self.assertIn("já está paga", _msg(self._pagar(cid, 10.0)))

    def test_pagamento_que_passa_do_valor_da_conta_e_recusado(self):
        cid = self._conta_pagar(valor=300.0)
        self.assertIn("não pode ultrapassar", _msg(self._pagar(cid, 301.0)))
        self.assertEqual(self._conta(cid)["valor_pago"], 0.0)

    def test_pagamento_parcial_deixa_status_parcial_e_completar_deixa_pago(self):
        cid = self._conta_pagar(valor=300.0)
        self._pagar(cid, 100.0)
        self.assertEqual(self._conta(cid)["status"], "parcial")
        self._pagar(cid, 200.0)
        self.assertEqual(self._conta(cid)["status"], "pago")


class TestTelaDeRegistrarPagamento(Base):
    def _form(self, cid):
        capturado = {}

        def _fake_template_response(request, nome, ctx):
            capturado.update(ctx)
            return "resposta-fake"

        patcher = mock.patch.object(main_mod.templates, "TemplateResponse", _fake_template_response)
        patcher.start()
        self.addCleanup(patcher.stop)
        resp = financeiro.pagar_pagamento_form(_RequestFake(), cid)
        return resp, capturado

    def test_mostra_o_fornecedor_e_o_saldo_da_conta(self):
        cid = self._conta_pagar(valor=300.0, valor_pago=100.0)
        resp, ctx = self._form(cid)
        self.assertEqual(resp, "resposta-fake")
        self.assertEqual(ctx["tipo"], "pagar")
        self.assertEqual(ctx["conta"]["fornecedor_nome"], "Ferragens Campinas")
        self.assertEqual(ctx["saldo"], 200.0)

    def test_conta_inexistente_redireciona(self):
        resp, _ = self._form(9999)
        self.assertIn("não encontrada", _msg(resp))

    def test_conta_ja_paga_redireciona(self):
        cid = self._conta_pagar(valor=300.0, valor_pago=300.0, status="pago")
        resp, _ = self._form(cid)
        self.assertIn("já está paga", _msg(resp))


if __name__ == "__main__":
    unittest.main()
