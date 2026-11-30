"""Testes de app/routers/locacoes.py: _validar_valor_pago. Confere que o teto do CONTRATO INTEIRO
(valor_disponivel_para_pagamento) é recusa definitiva, sem confirmação possível — igual ao Financeiro
(registrar_recebimento_do_contrato) — e que só o teto da MOVIMENTAÇÃO em si (valor_referencia) aceita a
confirmação "confirmo mesmo se o valor pago for maior que o devido". Antes desta correção, a caixa de
confirmação também contornava o teto do contrato inteiro, reabrindo a mesma inconsistência de pagamento
(valor pago maior que o total do contrato) que esse teto foi criado para evitar.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote_plus, urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers.relatorios_devolucao import _validar_valor_pago
from app.utils import recalcular_valor_total_contrato


class _RequestFake:
    class state:
        usuario = "Teste"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _msg(resposta):
    if resposta is None:
        return None
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', 320, 320)""",
            (self.cli,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 320)", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)

    def _validar(self, valor_pago, valor_referencia, confirmar=""):
        return _validar_valor_pago(
            self.conn, _RequestFake(), "/voltar", "R-1", self.loc, valor_pago, valor_referencia, confirmar,
        )


class TestTetoDoContratoInteiroENuncaConfirmavel(Base):
    def test_dentro_do_contrato_e_da_movimentacao_passa_direto(self):
        self.assertIsNone(self._validar(valor_pago=300.0, valor_referencia=300.0))

    def test_estoura_o_contrato_sem_confirmar_e_recusado(self):
        resp = self._validar(valor_pago=400.0, valor_referencia=400.0)
        self.assertIsNotNone(resp)
        self.assertIn("passa do que ainda falta no contrato inteiro", _msg(resp))

    def test_estoura_o_contrato_MESMO_confirmando_continua_recusado(self):
        # este é o comportamento corrigido: antes, "confirmar_valor_pago=1" bypassava também o teto
        # do contrato inteiro — agora só o teto da própria movimentação aceita essa confirmação
        resp = self._validar(valor_pago=400.0, valor_referencia=400.0, confirmar="1")
        self.assertIsNotNone(resp)
        self.assertIn("passa do que ainda falta no contrato inteiro", _msg(resp))

    def test_mensagem_do_teto_do_contrato_usa_formato_de_moeda_brasileiro(self):
        resp = self._validar(valor_pago=400.0, valor_referencia=400.0)
        msg = _msg(resp)
        self.assertIn("R$ 400,00", msg)
        self.assertIn("R$ 320,00", msg)


class TestTetoDaMovimentacaoAceitaConfirmacao(Base):
    def test_maior_que_a_movimentacao_sem_confirmar_e_recusado(self):
        # 200 cabe no contrato (320) mas é maior que o valor_referencia (100) desta movimentação
        resp = self._validar(valor_pago=200.0, valor_referencia=100.0)
        self.assertIsNotNone(resp)
        self.assertIn("é maior que o valor devido deste relatório", _msg(resp))

    def test_maior_que_a_movimentacao_com_confirmacao_e_aceito(self):
        self.assertIsNone(self._validar(valor_pago=200.0, valor_referencia=100.0, confirmar="1"))

    def test_valor_pago_none_nao_valida_nada(self):
        self.assertIsNone(self._validar(valor_pago=None, valor_referencia=100.0))


if __name__ == "__main__":
    unittest.main()
