"""Testes do saldo a receber/pagar, do fluxo de caixa e da renovação de contratos
(app/utils/: total_em_aberto, saldo_receber_por_cliente, acompanhar_vencimento,
valores_de_renovacao, recalcular_valor_total_contrato; view v_fluxo_caixa em schema.sql).
Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import (
    acompanhar_vencimento, recalcular_valor_total_contrato, recalcular_valores_devolucoes,
    saldo_receber_por_cliente, total_em_aberto, novo_termino_da_renovacao, valor_da_renovacao,
)

_seq = count(1)
CAVALETE = (5.5, 2.0, 1.00, 0.62)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _cliente(conn, nome="Cliente"):
    return conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"{nome} {next(_seq)}",)).lastrowid


def _conta(conn, tabela, valor, valor_pago=0.0, status="aberto", cliente_id=None, vencimento="2026-09-30", locacao_id=None):
    if tabela == "contas_receber":
        return conn.execute(
            # conta ligada a um contrato = a conta AUTOMÁTICA dele (a que o sistema gera sozinho)
            "INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, ?, 'conta', ?, ?, ?, ?)",
            (cliente_id, locacao_id, 1 if locacao_id else 0, valor, valor_pago, vencimento, status),
        ).lastrowid
    return conn.execute(
        "INSERT INTO contas_pagar (descricao, valor, valor_pago, vencimento, status) VALUES ('conta', ?, ?, ?, ?)",
        (valor, valor_pago, vencimento, status),
    ).lastrowid


def _contrato(conn, valor_original=100.0, prevista="2026-09-20 10:00", inicio="2026-09-01 10:00"):
    n = next(_seq)
    return conn.execute(
        """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                 data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
           VALUES (?, ?, 'sistema', 'aberto', 'pendente', ?, ?, ?, ?, ?)""",
        (_cliente(conn), f"C-{n}", inicio[:10], inicio, prevista, valor_original, valor_original),
    ).lastrowid


class TestTotalEmAberto(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_soma_o_saldo_e_nao_o_valor_cheio(self):
        _conta(self.conn, "contas_receber", 100.0)                                   # 100
        _conta(self.conn, "contas_receber", 100.0, valor_pago=60.0, status="parcial")  # 40
        _conta(self.conn, "contas_receber", 100.0, valor_pago=100.0, status="pago")   # quitada
        _conta(self.conn, "contas_receber", 100.0, status="cancelado")                # cortesia / nao aplicavel
        self.assertEqual(total_em_aberto(self.conn, "receber"), 140.0)

    def test_pagamento_a_mais_nao_abate_outras_contas(self):
        _conta(self.conn, "contas_receber", 50.0, valor_pago=80.0, status="parcial")
        _conta(self.conn, "contas_receber", 100.0)
        self.assertEqual(total_em_aberto(self.conn, "receber"), 100.0)

    def test_contas_a_pagar_tambem_usam_o_saldo(self):
        _conta(self.conn, "contas_pagar", 200.0, valor_pago=50.0, status="parcial")
        _conta(self.conn, "contas_pagar", 30.0)
        self.assertEqual(total_em_aberto(self.conn, "pagar"), 180.0)

    def test_sem_contas_e_zero(self):
        self.assertEqual(total_em_aberto(self.conn, "receber"), 0)

    def test_saldo_por_cliente(self):
        a, b = _cliente(self.conn), _cliente(self.conn)
        _conta(self.conn, "contas_receber", 100.0, valor_pago=60.0, status="parcial", cliente_id=a)
        _conta(self.conn, "contas_receber", 30.0, cliente_id=a)
        _conta(self.conn, "contas_receber", 70.0, cliente_id=b)
        _conta(self.conn, "contas_receber", 999.0, status="pago", cliente_id=b)
        self.assertEqual(saldo_receber_por_cliente(self.conn), {a: 70.0, b: 70.0})


class TestFluxoDeCaixa(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _entradas(self):
        return self.conn.execute("SELECT COALESCE(SUM(valor),0) FROM v_fluxo_caixa WHERE tipo='entrada'").fetchone()[0]

    def _relatorio(self, loc, valor_pago, data="2026-09-05 10:00", numero=None):
        return self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'devolucao_parcial', ?, ?, ?)",
            (loc, numero or f"R{next(_seq)}", data, valor_pago),
        ).lastrowid

    def test_pagamento_de_contrato_entra_como_entrada(self):
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 500, '2026-09-01', 'Outros')")
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('saida', 200, '2026-09-02', 'Despesa')")
        loc = _contrato(self.conn)
        self._relatorio(loc, 300.0, numero="521004")
        self.assertEqual(self._entradas(), 800.0)
        linha = self.conn.execute("SELECT * FROM v_fluxo_caixa WHERE origem='contrato'").fetchone()
        self.assertEqual((linha["tipo"], linha["valor"], linha["data"], linha["categoria"]), ("entrada", 300.0, "2026-09-05", "Locação"))
        self.assertIn("521004", linha["descricao"])
        self.assertIn("C-", linha["descricao"])
        self.assertEqual(linha["locacao_id"], loc)

    def test_relatorio_sem_pagamento_nao_entra(self):
        loc = _contrato(self.conn)
        self._relatorio(loc, None)
        self._relatorio(loc, 0.0)
        self.assertEqual(self._entradas(), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM v_fluxo_caixa").fetchone()[0], 0)

    def test_editar_ou_excluir_o_relatorio_atualiza_o_caixa_sozinho(self):
        loc = _contrato(self.conn)
        rel = self._relatorio(loc, 300.0)
        self.assertEqual(self._entradas(), 300.0)
        self.conn.execute("UPDATE relatorios_devolucao SET valor_pago=120 WHERE id=?", (rel,))
        self.assertEqual(self._entradas(), 120.0)
        self.conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (rel,))
        self.assertEqual(self._entradas(), 0)

    def test_varios_pagamentos_do_mesmo_contrato_somam(self):
        loc = _contrato(self.conn)
        self._relatorio(loc, 100.0, "2026-09-03 10:00")
        self._relatorio(loc, 250.0, "2026-09-10 10:00")
        self.assertEqual(self._entradas(), 350.0)
        datas = [r[0] for r in self.conn.execute("SELECT data FROM v_fluxo_caixa ORDER BY data")]
        self.assertEqual(datas, ["2026-09-03", "2026-09-10"])

    def test_excluir_o_contrato_remove_os_pagamentos_do_caixa(self):
        loc = _contrato(self.conn)
        self._relatorio(loc, 300.0)
        self.conn.execute("DELETE FROM locacoes WHERE id=?", (loc,))
        self.assertEqual(self._entradas(), 0)


class TestAcompanharVencimento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.loc = _contrato(self.conn)

    def _vencimento(self, vencimento, status="aberto"):
        self.conn.execute("DELETE FROM contas_receber")
        _conta(self.conn, "contas_receber", 100.0, status=status, vencimento=vencimento, locacao_id=self.loc)

    def _atual(self):
        return self.conn.execute("SELECT vencimento FROM contas_receber").fetchone()[0]

    def test_conta_que_seguia_o_termino_acompanha_a_renovacao(self):
        self._vencimento("2026-09-20")
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-10-20 10:00")
        self.assertEqual(self._atual(), "2026-10-20")

    def test_vencimento_ajustado_a_mao_para_depois_e_respeitado(self):
        self._vencimento("2026-11-15")
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-10-20 10:00")
        self.assertEqual(self._atual(), "2026-11-15")

    def test_vencimento_atrasado_em_relacao_ao_novo_termino_avanca(self):
        self._vencimento("2026-09-10")
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-10-20 10:00")
        self.assertEqual(self._atual(), "2026-10-20")

    def test_encurtar_o_termino_traz_o_vencimento_junto(self):
        self._vencimento("2026-09-20")
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-09-15 10:00")
        self.assertEqual(self._atual(), "2026-09-15")

    def test_conta_ja_paga_nao_muda(self):
        self._vencimento("2026-09-20", status="pago")
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-10-20 10:00")
        self.assertEqual(self._atual(), "2026-09-20")

    def test_sem_conta_nao_quebra(self):
        acompanhar_vencimento(self.conn, self.loc, "2026-09-20 10:00", "2026-10-20 10:00")


class TestRenovacao(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.and_ = self.conn.execute(
            """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes)
               VALUES ('Cavaletes', 'locacao', 'por_peca_dia', ?, ?, ?, ?)""", CAVALETE).lastrowid
        self.bet = self.conn.execute(
            """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes)
               VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 130, 270, 340, 430)""").lastrowid
        self.loc = _contrato(self.conn, valor_original=150.0)
        self.item = self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado)
               VALUES (?, ?, 'Cavaletes', 10, 'quinzena', 1.0, 150.0)""", (self.loc, self.and_)).lastrowid

    def _devolver(self, qtd, data="2026-09-05 10:00"):
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_parcial', ?, ?)",
            (self.loc, f"R{next(_seq)}", data),
        ).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)", (rel, self.item, qtd))
        recalcular_valores_devolucoes(self.conn, self.loc)

    TERMINO = "2026-09-20 10:00"          # o término do contrato de _contrato: 19 dias depois do início (01/09)

    def _renovar_cobra(self, periodo, vezes=1):
        return valor_da_renovacao(self.conn, self.loc, self.TERMINO, novo_termino_da_renovacao(self.TERMINO, periodo, vezes))

    def test_valor_de_renovar_cada_periodo_e_o_que_a_devolucao_cobraria_a_mais(self):
        # 10 cavaletes (diária 5,50; semana 2,00; quinzena 1,00; mês 0,62 por peça e por dia). Devolvidos em 20/09 (19 dias) pagam o mês: 10 x 0,62 x 30 = R$ 186,00
        # (menor que a quinzena + 4 dias, R$ 190,00). A renovação cobra só a diferença para o novo término:
        self.assertEqual(self._renovar_cobra("diaria"), 0.0)        # 20 dias: ainda cabe no mês (R$ 186,00)
        self.assertEqual(self._renovar_cobra("semana"), 0.0)        # 26 dias: ainda cabe no mês
        self.assertEqual(self._renovar_cobra("quinzena"), 24.8)     # 34 dias = 1 mês de calendário (01/10) + 4 dias a R$ 6,20 = R$ 210,80
        self.assertEqual(self._renovar_cobra("mes"), 117.8)         # 01/09 a 20/10 = 1 mês + 19 dias a R$ 6,20 = R$ 303,80

    def test_renovacao_cobra_so_o_que_ainda_esta_com_o_cliente(self):
        self._devolver(4)   # sobram 6
        self.assertEqual(self._renovar_cobra("quinzena"), 14.88)     # 6 x (R$ 21,08 - R$ 18,60) pela mesma conta de 10 cavaletes (R$ 24,80 / 10 x 6)

    def test_novo_termino_antes_do_atual_nunca_cobra_nem_devolve_dinheiro(self):
        self.assertEqual(valor_da_renovacao(self.conn, self.loc, self.TERMINO, "2026-09-10 10:00"), 0.0)

    def test_tudo_devolvido_nao_gera_cobranca(self):
        self._devolver(10)
        for periodo in ("diaria", "semana", "quinzena", "mes"):
            self.assertEqual(self._renovar_cobra(periodo, 2), 0.0)

    def test_renovar_mais_tempo_nunca_cobra_menos(self):
        for periodo in ("diaria", "semana", "quinzena", "mes"):
            valores = [self._renovar_cobra(periodo, vezes) for vezes in range(1, 61)]
            self.assertEqual(valores, sorted(valores), periodo)

    def test_remessa_nao_entra_na_cobranca_da_renovacao(self):
        item_bet = self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado)
               VALUES (?, ?, 'Roçadeira', 0, 'diaria', 130, 0)""", (self.loc, self.bet)).lastrowid
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'remessa', 'REM-1', '2026-09-03 10:00')",
            (self.loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, periodo) VALUES (?, ?, 1, 'diaria')", (rel, item_bet))
        self.assertEqual(self._renovar_cobra("quinzena"), 24.8)   # só os cavaletes (a remessa de Roçadeira não entra)

    def test_valor_do_contrato_soma_as_renovacoes(self):
        self.conn.execute(
            "INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_anterior, data_nova, valor) VALUES (?, 'quinzena', 1, '2026-09-20 10:00', '2026-10-05 10:00', 150.0)",
            (self.loc,))
        self.conn.execute(
            "INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_anterior, data_nova, valor) VALUES (?, 'semana', 2, '2026-10-05 10:00', '2026-10-19 10:00', 280.0)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self.conn.execute("SELECT valor_total FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], 580.0)
        # e a conta a receber espelhada acompanha
        self.assertEqual(self.conn.execute("SELECT valor FROM contas_receber WHERE locacao_id=?", (self.loc,)).fetchone()[0], 580.0)

    def test_desfazer_tira_a_cobranca(self):
        self.conn.execute(
            "INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_anterior, data_nova, valor) VALUES (?, 'quinzena', 1, '2026-09-20 10:00', '2026-10-05 10:00', 150.0)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.conn.execute("DELETE FROM locacao_renovacoes WHERE locacao_id=?", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self.conn.execute("SELECT valor_total FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], 150.0)

    def test_excluir_o_contrato_leva_as_renovacoes(self):
        self.conn.execute(
            "INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_nova, valor) VALUES (?, 'mes', 1, '2026-10-20 10:00', 180)", (self.loc,))
        self.conn.execute("DELETE FROM locacoes WHERE id=?", (self.loc,))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacao_renovacoes").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
