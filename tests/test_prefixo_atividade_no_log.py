"""Teste do PASSO A.4 da auditoria funcional: as chamadas de logger.warning já existentes para ações
sensíveis (excluir contrato com pagamento, excluir conta a receber com recebimento, marcar contrato
como não devolvido) ganham o prefixo "[ATIVIDADE]" no início da mensagem, sem mudar o resto do texto —
para dar um jeito de filtrar essas linhas depois (ver o próximo passo, a tela de atividade).

A mensagem sobre "valor pago acima do devido deste relatório" (locacoes.py:_validar_valor_pago) NÃO
faz parte da lista do passo A.4 e continua sem o prefixo de propósito — esse teste também garante isso,
para não deixar o escopo crescer sozinho num passo futuro.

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
from app.routers import financeiro, locacoes, relatorios_devolucao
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


class _RequestFake:
    class state:
        usuario = "Teste"


class TestPrefixoAtividade(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        for router in (locacoes, relatorios_devolucao, financeiro):
            patcher = mock.patch.object(router, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def _contrato(self, prevista="2026-10-01 10:00"):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', ?, 300, 300)""",
            (self.cli, prevista),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 300)",
            (loc,),
        )
        self.conn.commit()
        return loc

    def test_exclusao_de_contrato_com_pagamento_ganha_o_prefixo(self):
        loc = self._contrato()
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 150)",
            (loc,),
        )
        recalcular_valor_total_contrato(self.conn, loc)
        self.conn.commit()
        with self.assertLogs("locacao", level="WARNING") as captura:
            locacoes.excluir(_RequestFake(), loc, confirmar_exclusao="1")
        self.assertEqual(len(captura.output), 1)
        self.assertTrue(captura.output[0].startswith("WARNING:locacao:[ATIVIDADE] Contrato "))
        self.assertIn("excluído por Teste com R$ 150,00 de pagamento já registrado", captura.output[0])

    def test_marcar_nao_devolvido_ganha_o_prefixo(self):
        loc = self._contrato(prevista="2020-01-01 10:00")  # prazo já vencido
        with self.assertLogs("locacao", level="WARNING") as captura:
            resp = locacoes.marcar_contrato_nao_devolvido(_RequestFake(), loc)
        self.assertEqual(resp.status_code, 303)
        self.assertEqual(len(captura.output), 1)
        self.assertTrue(captura.output[0].startswith("WARNING:locacao:[ATIVIDADE] Contrato "))
        self.assertIn("marcado como não devolvido por Teste", captura.output[0])

    def test_exclusao_de_conta_a_receber_com_recebimento_ganha_o_prefixo(self):
        conta = self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) "
            "VALUES (?, 'Conta avulsa', 200, 150, '2026-10-01', 'parcial')",
            (self.cli,),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, conta_receber_id) "
            "VALUES ('entrada', 150, '2026-09-20', 'Locação', 'Conta avulsa', ?)",
            (conta,),
        )
        self.conn.commit()
        with self.assertLogs("locacao", level="WARNING") as captura:
            financeiro.receber_excluir(_RequestFake(), conta, confirmar_exclusao="1")
        self.assertEqual(len(captura.output), 1)
        self.assertTrue(captura.output[0].startswith("WARNING:locacao:[ATIVIDADE] Conta a receber "))
        self.assertIn("excluída por Teste: R$ 150,00 de recebimento apagado do caixa", captura.output[0])

    def test_valor_pago_acima_do_devido_fica_fora_do_escopo_deste_passo(self):
        # essa mensagem não está na lista do PASSO A.4 (é sobre o valor pago de UM relatório, não sobre
        # excluir/marcar não devolvido/ajustar status) — continua sem o prefixo de propósito
        loc = self._contrato()
        with self.assertLogs("locacao", level="WARNING") as captura:
            relatorios_devolucao._validar_valor_pago(
                self.conn, _RequestFake(), "/voltar", "R-1", loc,
                valor_pago_num=200.0, valor_referencia=100.0, confirmar_valor_pago="1",
            )
        self.assertEqual(len(captura.output), 1)
        self.assertNotIn("[ATIVIDADE]", captura.output[0])
        self.assertIn("Valor pago acima do devido deste relatório", captura.output[0])


if __name__ == "__main__":
    unittest.main()
