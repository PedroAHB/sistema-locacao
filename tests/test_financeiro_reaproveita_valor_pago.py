"""Teste de app/utils/: calcular_financeiro_locacao() e valor_pago_no_contrato() somavam os
pagamentos do contrato (relatórios + Financeiro) em duas queries quase idênticas — risco de as duas
contas divergirem se uma fosse editada sem a outra. Agora calcular_financeiro_locacao reaproveita
valor_pago_no_contrato internamente para o total, só recalculando a parte dos relatórios (que já
precisa buscar de qualquer forma, para valor_realizado) para manter a repartição
valor_pago_relatorios/valor_pago_financeiro.

Reaproveita a fixture (Base) de test_contas_do_contrato.py — 1 cliente, 1 contrato de R$320 com
1 item e a conta automática. Roda sobre um banco SQLite em memória — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import calcular_financeiro_locacao, registrar_recebimento_do_contrato, valor_pago_no_contrato
from tests.test_contas_do_contrato import Base


class TestCalcularFinanceiroReaproveitaValorPagoNoContrato(Base):
    def _relatorio_pago(self, valor_pago):
        return self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'devolucao_parcial', ?, '2026-09-05 10:00', ?)",
            (self.loc, f"R-{valor_pago}", valor_pago),
        ).lastrowid

    def test_valor_pago_bate_com_valor_pago_no_contrato_so_com_relatorio(self):
        self._relatorio_pago(200)
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual(financeiro["valor_pago"], valor_pago_no_contrato(self.conn, self.loc))
        self.assertEqual(financeiro["valor_pago"], 200.0)

    def test_valor_pago_bate_com_valor_pago_no_contrato_misturando_relatorio_e_financeiro(self):
        self._relatorio_pago(200)
        registrar_recebimento_do_contrato(self.conn, self.auto, 50.0)
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual(financeiro["valor_pago"], valor_pago_no_contrato(self.conn, self.loc))
        self.assertEqual(financeiro["valor_pago"], 250.0)

    def test_repartiao_entre_relatorios_e_financeiro_soma_o_total(self):
        self._relatorio_pago(200)
        registrar_recebimento_do_contrato(self.conn, self.auto, 50.0)
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual(financeiro["valor_pago_relatorios"], 200.0)
        self.assertEqual(financeiro["valor_pago_financeiro"], 50.0)
        self.assertEqual(financeiro["valor_pago_relatorios"] + financeiro["valor_pago_financeiro"], financeiro["valor_pago"])

    def test_sem_nenhum_pagamento_os_dois_ficam_em_zero(self):
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual((financeiro["valor_pago"], financeiro["valor_pago_relatorios"], financeiro["valor_pago_financeiro"]), (0.0, 0.0, 0.0))
        self.assertEqual(valor_pago_no_contrato(self.conn, self.loc), 0.0)


if __name__ == "__main__":
    unittest.main()
