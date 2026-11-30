"""Testes da aritmética de dinheiro em centavos (app/dinheiro.py) e de onde ela é usada: preços, totais,
conta a receber, normalização dos valores gravados. Roda sobre um banco SQLite em memória criado a partir
de app/schema.sql — nunca toca o banco real.

O problema que isto evita: o número decimal do computador não representa 0,10 nem 0,20 exatamente
(0,1 + 0,2 = 0,30000000000000004; 10 x 0,10 = 0,9999999999999999) e round(2.675, 2) dá 2,67. Dinheiro é
sempre calculado em centavos inteiros, com meio centavo subindo.

Rodar com:
    python -m unittest discover -s tests
"""
import math
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import COLUNAS_DINHEIRO, SCHEMA_PATH, ensure_schema_upgrades
from app.dinheiro import arredondar, centavos, excede, finito, multiplicar, quitado, reais, somar
from app.utils import (
    calcular_valor_item, recalcular_valor_total_contrato, saldo_receber_por_cliente, total_em_aberto,
    total_vencido, validar_valores_do_contrato, valor_por_dias,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestCentavos(unittest.TestCase):
    def test_o_erro_classico_do_decimal_nao_aparece(self):
        self.assertNotEqual(0.1 + 0.2, 0.3)
        self.assertEqual(centavos(0.1 + 0.2), 30)
        self.assertEqual(arredondar(0.1 + 0.2), 0.3)
        acumulado = 0.0
        for _ in range(10):
            acumulado += 0.1
        self.assertNotEqual(acumulado, 1.0)  # 0.9999999999999999
        self.assertEqual(somar([0.1] * 10), 1.0)

    def test_meio_centavo_sobe(self):
        self.assertEqual(round(2.675, 2), 2.67)  # o que o round() do Python faz com o número binário
        self.assertEqual(arredondar(2.675), 2.68)
        self.assertEqual(arredondar(1.005), 1.01)
        self.assertEqual(arredondar(0.125), 0.13)
        self.assertEqual(arredondar(-2.675), -2.68)

    def test_entradas_variadas(self):
        self.assertEqual(centavos(None), 0)
        self.assertEqual(centavos(10), 1000)
        self.assertEqual(centavos("10,50"), 1050)
        self.assertEqual(centavos(" 7.5 "), 750)
        self.assertEqual(reais(285), 2.85)
        self.assertEqual(somar([]), 0.0)
        self.assertEqual(somar([None, 1.10, 2.20]), 3.3)

    def test_valor_invalido_e_recusado(self):
        for ruim in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                centavos(ruim)
        self.assertFalse(finito(1.0, float("nan")))
        self.assertFalse(finito(float("inf")))
        self.assertTrue(finito(1.0, None, 0))

    def test_multiplicar_arredonda_so_no_fim(self):
        self.assertEqual(multiplicar(0.95, 20, 15), 285.0)
        self.assertEqual(multiplicar(33.33, 3), 99.99)
        self.assertEqual(multiplicar(1.005, 1), 1.01)       # a conta em decimal comum daria 1.0
        self.assertEqual(multiplicar(0.1, 3), 0.3)          # e 0.30000000000000004
        self.assertEqual(multiplicar(0.005, 3), 0.02)       # 0,015 sobe para 0,02

    def test_quitado_e_excede_sao_exatos(self):
        self.assertTrue(quitado(100.0, 100.0))
        self.assertTrue(quitado(0.1 + 0.2, 0.3))              # o ruído do decimal não conta
        self.assertFalse(quitado(99.99, 100.0))               # falta 1 centavo: não está quitado
        self.assertFalse(excede(100.0, 100.0))
        self.assertTrue(excede(100.01, 100.0))
        self.assertFalse(excede(0.1 + 0.2, 0.3))


class TestUsoNosCalculos(unittest.TestCase):
    def test_valor_de_item_arredonda_meio_centavo_para_cima(self):
        equip = {"tipo_precificacao": "por_peca_dia", "preco_diaria": 1.005}
        self.assertEqual(calcular_valor_item(equip, 1, "diaria"), 1.01)
        self.assertEqual(calcular_valor_item({"tipo_precificacao": "pacote_periodo", "preco_semana": 33.33}, 3, "semana"), 99.99)

    def test_preco_por_dia_na_devolucao_e_exato(self):
        # 1 semana + 2 dias a (semana / 7): 250 + 71,428... = 321,43 (e não 321,4285714...)
        precos = {"tipo_precificacao": "pacote_periodo", "preco_semana": 250.0, "preco_mes": 900.0}
        self.assertEqual(valor_por_dias(precos, 1, 9), (321.43, "1 semana + 2 dias (semana ÷ 7)"))

    def test_empate_entre_faixas_fica_com_a_maior(self):
        # semana R$ 70,00 e mês R$ 300,00 (30 dias); 8 dias: 70 + 10 = 80 (nunca o mês)
        precos = {"tipo_precificacao": "pacote_periodo", "preco_semana": 70.0, "preco_mes": 300.0}
        self.assertEqual(valor_por_dias(precos, 1, 8)[0], 80.0)

    def test_totais_do_contrato(self):
        self.assertEqual(validar_valores_do_contrato(0.1 + 0.2, 0.01, 0.1, 0.1), (None, 0.49))
        # desconto que "mudou" só pelo ruído do decimal não conta como mudança na edição
        self.assertEqual(validar_valores_do_contrato(100, 0.1 + 0.2, 0, 0, desconto_atual=0.3), (None, 99.7))
        # 30,00% exatos de 100,10 pede confirmação; 1 centavo abaixo não pede
        self.assertIn("Confirme", validar_valores_do_contrato(100.0, 30.0, 0, 0)[0])
        self.assertEqual(validar_valores_do_contrato(100.10, 30.02, 0, 0), (None, 70.08))


class TestContasEmCentavos(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def _conta(self, valor, pago=0.0, status="aberto"):
        return self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, 'x', ?, ?, '2026-10-01', ?)",
            (self.cli, valor, pago, status)).lastrowid

    def test_dez_contas_de_dez_centavos_somam_um_real(self):
        for _ in range(10):
            self._conta(0.10)
        self.assertEqual(total_em_aberto(self.conn, "receber"), 1.0)
        self.assertEqual(saldo_receber_por_cliente(self.conn), {self.cli: 1.0})

    def test_saldo_de_conta_parcial_e_pagamento_a_mais_nao_abate_outras(self):
        self._conta(100.0, 40.10, "parcial")
        self._conta(50.0, 60.0, "parcial")  # pago a mais: saldo zero, não negativo
        self.assertEqual(total_em_aberto(self.conn, "receber"), 59.9)

    def test_conta_do_contrato_fecha_com_o_ruido_do_decimal(self):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-09-20 10:00', 0.3, 0.3)""",
            (self.cli,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 0.3)", (loc,))
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', ?)",
            (loc, 0.1 + 0.2))
        recalcular_valor_total_contrato(self.conn, loc)
        self.assertEqual(self.conn.execute("SELECT status FROM contas_receber WHERE locacao_id=?", (loc,)).fetchone()[0], "pago")
        self.assertEqual(self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (loc,)).fetchone()[0], "pago")

    def test_falta_um_centavo_e_parcial(self):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-2', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-09-20 10:00', 100, 100)""",
            (self.cli,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 100)", (loc,))
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-2', '2026-09-02 10:00', 99.99)",
            (loc,))
        recalcular_valor_total_contrato(self.conn, loc)
        self.assertEqual(self.conn.execute("SELECT status FROM contas_receber WHERE locacao_id=?", (loc,)).fetchone()[0], "parcial")


class TestTotalVencido(unittest.TestCase):
    """O cartão "a receber vencido" do Dashboard: saldo das contas em aberto/parciais já vencidas."""

    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def _conta(self, valor, venc, pago=0.0, status="aberto"):
        self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, 'x', ?, ?, ?, ?)",
            (self.cli, valor, pago, venc, status))

    def test_sem_contas_nada_vencido(self):
        self.assertEqual(total_vencido(self.conn, "receber", "2026-09-21"), (0.0, 0))

    def test_soma_o_saldo_so_do_que_ja_venceu(self):
        self._conta(100.0, "2026-09-20")                      # venceu ontem: 100
        self._conta(200.0, "2026-09-01", pago=50.10, status="parcial")  # venceu, parcial: saldo 149,90
        self._conta(300.0, "2026-09-21")                      # vence hoje: ainda não venceu
        self._conta(400.0, "2026-10-01")                      # futura
        self.assertEqual(total_vencido(self.conn, "receber", "2026-09-21"), (249.9, 2))

    def test_conta_paga_ou_cancelada_nao_conta(self):
        self._conta(100.0, "2026-09-01", pago=100.0, status="pago")
        self._conta(100.0, "2026-09-01", status="cancelado")
        self._conta(100.0, "2026-09-01", pago=100.0, status="parcial")  # parcial já quitado: sem saldo
        self.assertEqual(total_vencido(self.conn, "receber", "2026-09-21"), (0.0, 0))

    def test_a_pagar_usa_a_outra_tabela(self):
        self.conn.execute("INSERT INTO contas_pagar (descricao, valor, vencimento, status) VALUES ('x', 80, '2026-09-01', 'aberto')")
        self.assertEqual(total_vencido(self.conn, "pagar", "2026-09-21"), (80.0, 1))
        self.assertEqual(total_vencido(self.conn, "receber", "2026-09-21"), (0.0, 0))


class TestNormalizacaoDoBanco(unittest.TestCase):
    def test_valores_com_mais_de_2_casas_sao_arredondados_uma_vez(self):
        conn = _conn()
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, 'x', 0.30000000000000004, 0.1999999999999, '2026-10-01', 'aberto')",
            (cli,))
        conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_diaria) VALUES ('Eq', 'locacao', 12.3456)")
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'ok', 1234.56, '2026-10-01', 'aberto')", (cli,))
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}):
            ensure_schema_upgrades(conn)
            ensure_schema_upgrades(conn)  # idempotente
        conta = conn.execute("SELECT valor, valor_pago FROM contas_receber WHERE descricao='x'").fetchone()
        self.assertEqual((conta["valor"], conta["valor_pago"]), (0.3, 0.2))
        self.assertEqual(conn.execute("SELECT preco_diaria FROM equipamentos").fetchone()[0], 12.35)
        self.assertEqual(conn.execute("SELECT valor FROM contas_receber WHERE descricao='ok'").fetchone()[0], 1234.56)

    def test_toda_coluna_de_dinheiro_listada_existe_no_esquema(self):
        conn = _conn()
        for tabela, colunas in COLUNAS_DINHEIRO.items():
            existentes = {r["name"] for r in conn.execute(f"PRAGMA table_info({tabela})").fetchall()}
            self.assertLessEqual(set(colunas), existentes, tabela)


if __name__ == "__main__":
    unittest.main()
