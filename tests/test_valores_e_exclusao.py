"""Testes da validação dos valores do contrato (app/utils/: validar_valores_do_contrato) e da exclusão
de contratos (excluir_locacao). Roda sobre um banco SQLite em memória criado a partir de app/schema.sql —
nunca toca o banco real.

Regras: desconto, acréscimo e frete nunca são negativos, o total nunca fica abaixo de zero e um desconto
alto (30% do valor dos itens, ou mais) só passa com confirmação; contrato com pagamento registrado não pode
ser excluído, e a conta a receber de um contrato excluído é cancelada junto (não vira dívida "fantasma").

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import (
    DESCONTO_ALTO_PERCENTUAL, excluir_locacao, recalcular_valor_total_contrato, total_em_aberto,
    validar_valores_do_contrato,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestValoresDoContrato(unittest.TestCase):
    def test_valores_normais_passam(self):
        self.assertEqual(validar_valores_do_contrato(300, 20, 10, 40), (None, 330.0))
        self.assertEqual(validar_valores_do_contrato(300, 0, 0, 0), (None, 300.0))
        self.assertEqual(validar_valores_do_contrato(0, 0, 0, 0), (None, 0.0))

    def test_o_caso_da_analise_desconto_de_5000_num_contrato_de_300(self):
        erro, total = validar_valores_do_contrato(300, 5000, 0, 0)
        self.assertIsNone(total)
        self.assertIn("negativo", erro)
        self.assertIn("R$ 5.000,00", erro)

    def test_nao_aceita_valores_negativos(self):
        for args in ((300, -10, 0, 0), (300, 0, -10, 0), (300, 0, 0, -10)):
            erro, total = validar_valores_do_contrato(*args)
            self.assertIn("não podem ser negativos", erro)
            self.assertIsNone(total)

    def test_nao_aceita_nan_nem_infinito(self):
        for valor in (float("nan"), float("inf")):
            self.assertIn("valores válidos", validar_valores_do_contrato(300, valor, 0, 0)[0])
            self.assertIn("valores válidos", validar_valores_do_contrato(300, 0, valor, 0)[0])
            self.assertIn("valores válidos", validar_valores_do_contrato(300, 0, 0, valor)[0])

    def test_campos_vazios_valem_zero(self):
        self.assertEqual(validar_valores_do_contrato(300, None, None, None), (None, 300.0))

    def test_desconto_de_30_por_cento_ou_mais_pede_confirmacao(self):
        self.assertEqual(DESCONTO_ALTO_PERCENTUAL, 30)
        erro, total = validar_valores_do_contrato(300, 90, 0, 0)  # exatamente 30%
        self.assertIsNone(total)
        self.assertIn("30%", erro)
        self.assertIn("Confirme", erro)
        self.assertEqual(validar_valores_do_contrato(300, 90, 0, 0, confirmou_desconto=True), (None, 210.0))

    def test_desconto_abaixo_do_limite_nao_pede_confirmacao(self):
        self.assertEqual(validar_valores_do_contrato(300, 89.99, 0, 0), (None, 210.01))

    def test_desconto_total_zera_o_contrato_mas_so_com_confirmacao(self):
        self.assertIn("Confirme", validar_valores_do_contrato(300, 300, 0, 0)[0])
        self.assertEqual(validar_valores_do_contrato(300, 300, 0, 0, confirmou_desconto=True), (None, 0.0))

    def test_confirmar_nao_libera_total_negativo(self):
        erro, total = validar_valores_do_contrato(300, 5000, 0, 0, confirmou_desconto=True)
        self.assertIn("negativo", erro)
        self.assertIsNone(total)

    def test_acrescimo_e_frete_entram_no_total_que_nao_pode_ser_negativo(self):
        # desconto maior que os itens, mas o frete cobre: total fica positivo (e o desconto alto pede confirmação)
        self.assertEqual(validar_valores_do_contrato(300, 350, 0, 100, confirmou_desconto=True), (None, 50.0))
        self.assertIn("negativo", validar_valores_do_contrato(300, 450, 0, 100, confirmou_desconto=True)[0])

    def test_na_edicao_desconto_que_nao_mudou_nao_pede_confirmacao_de_novo(self):
        self.assertEqual(validar_valores_do_contrato(300, 120, 0, 0, desconto_atual=120), (None, 180.0))
        self.assertIn("Confirme", validar_valores_do_contrato(300, 150, 0, 0, desconto_atual=120)[0])

    def test_sem_itens_com_valor_desconto_positivo_e_negativo(self):
        self.assertIn("negativo", validar_valores_do_contrato(0, 10, 0, 0)[0])


class TestExcluirContrato(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self._contrato("C-1", 500.0)

    def _contrato(self, numero, valor, origem="sistema"):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, ?, 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-09-20 10:00', ?, ?)""",
            (self.cli, numero, origem, valor, valor)).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, ?)", (loc, valor))
        recalcular_valor_total_contrato(self.conn, loc)
        return loc

    def test_exclui_e_cancela_a_conta_a_receber_junto(self):
        self.assertEqual(total_em_aberto(self.conn, "receber"), 500.0)
        self.assertIsNone(excluir_locacao(self.conn, self.loc))
        self.assertIsNone(self.conn.execute("SELECT id FROM locacoes WHERE id=?", (self.loc,)).fetchone())
        (conta,) = self.conn.execute("SELECT * FROM contas_receber").fetchall()
        self.assertEqual((conta["status"], conta["valor_pago"], conta["locacao_id"]), ("cancelado", 0, None))
        self.assertIn("contrato excluído", conta["descricao"])
        self.assertEqual(total_em_aberto(self.conn, "receber"), 0.0)  # sem dívida fantasma no a receber nem na inadimplência

    def test_a_conta_cancelada_nao_entra_na_inadimplencia(self):
        self.conn.execute("UPDATE contas_receber SET vencimento='2020-01-01'")
        excluir_locacao(self.conn, self.loc)
        vencidas = self.conn.execute(
            "SELECT COUNT(*) FROM contas_receber WHERE status IN ('aberto','parcial') AND vencimento < date('now','localtime')").fetchone()[0]
        self.assertEqual(vencidas, 0)

    def test_contrato_com_pagamento_nao_pode_ser_excluido(self):
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 150)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        erro = excluir_locacao(self.conn, self.loc)
        self.assertIn("R$ 150,00 de pagamento registrado", erro)
        self.assertIsNotNone(self.conn.execute("SELECT id FROM locacoes WHERE id=?", (self.loc,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT status FROM contas_receber").fetchone()[0], "parcial")  # nada mudou

    def test_contrato_com_pagamento_e_excluido_com_confirmacao(self):
        # quem usa o sistema pode precisar desfazer um contrato lançado por engano mesmo já tendo
        # pagamento registrado — com a confirmação explícita, a exclusão segue como qualquer outra
        # (cancela a conta espelhada, apaga o contrato e o pagamento some do caixa junto, como avisado)
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 150)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertIsNone(excluir_locacao(self.conn, self.loc, confirmar_com_pagamento=True))
        self.assertIsNone(self.conn.execute("SELECT id FROM locacoes WHERE id=?", (self.loc,)).fetchone())
        (conta,) = self.conn.execute("SELECT * FROM contas_receber").fetchall()
        self.assertEqual((conta["status"], conta["valor_pago"]), ("cancelado", 0))

    def test_contrato_inexistente(self):
        self.assertEqual(excluir_locacao(self.conn, 9999), "Contrato não encontrado. Volte à lista e abra de novo.")

    def test_contrato_migrado_sem_conta_e_excluido(self):
        migrada = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_operacional, status_financeiro, data_evento) "
            "VALUES (?, 'M-1', 'migrado', 'encerrado', 'pago', '2020-01-01')", (self.cli,)).lastrowid
        self.assertIsNone(excluir_locacao(self.conn, migrada))
        self.assertIsNone(self.conn.execute("SELECT id FROM locacoes WHERE id=?", (migrada,)).fetchone())

    def test_so_a_conta_do_contrato_excluido_e_cancelada(self):
        outro = self._contrato("C-2", 300.0)
        excluir_locacao(self.conn, self.loc)
        status = {r["locacao_id"]: r["status"] for r in self.conn.execute("SELECT locacao_id, status FROM contas_receber").fetchall()}
        self.assertEqual(status.get(outro), "aberto")
        self.assertEqual(total_em_aberto(self.conn, "receber"), 300.0)

    def test_conta_manual_de_outro_cliente_nao_e_tocada(self):
        self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Locação avulsa combinada', 80, '2026-10-01', 'aberto')",
            (self.cli,))
        excluir_locacao(self.conn, self.loc)
        manual = self.conn.execute("SELECT status, descricao FROM contas_receber WHERE locacao_id IS NULL AND valor=80").fetchone()
        self.assertEqual((manual["status"], manual["descricao"]), ("aberto", "Locação avulsa combinada"))

    def test_limpa_as_pendencias_de_revisao_do_contrato(self):
        item = self.conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=?", (self.loc,)).fetchone()[0]
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo) VALUES ('locacao', ?, 'x')", (self.loc,))
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo) VALUES ('locacao_item', ?, 'y')", (item,))
        excluir_locacao(self.conn, self.loc)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM revisao_pendente").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
