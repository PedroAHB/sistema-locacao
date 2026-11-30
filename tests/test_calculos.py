"""Testes das funções de cálculo mais sensíveis do sistema — saldo de
equipamentos, valor de contrato/remessa, financeiro do contrato, e as
validações de documento/e-mail. Não testa rotas HTTP nem toca o banco real:
cria um banco SQLite em memória a partir de app/schema.sql para cada teste.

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
    calcular_valor_item, calcular_saldo_locacao, calcular_financeiro_locacao,
    recalcular_valor_total_contrato, recalcular_valores_devolucoes, validar_documento, validar_email,
)


def _nova_conexao():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestValidacoes(unittest.TestCase):
    def test_documento_vazio_sempre_valido(self):
        self.assertIsNone(validar_documento("", "PF"))

    def test_cpf_valido(self):
        self.assertIsNone(validar_documento("123.456.789-01", "PF"))

    def test_cpf_com_digitos_a_menos(self):
        self.assertIsNotNone(validar_documento("123.456.789", "PF"))

    def test_cnpj_valido(self):
        self.assertIsNone(validar_documento("12.345.678/0001-90", "PJ"))

    def test_email_vazio_sempre_valido(self):
        self.assertIsNone(validar_email(""))

    def test_email_invalido(self):
        self.assertIsNotNone(validar_email("nao-e-email"))

    def test_email_valido(self):
        self.assertIsNone(validar_email("contato@empresa.com"))


class TestCalculoValorItem(unittest.TestCase):
    def test_pacote_periodo_nao_multiplica_por_dias(self):
        # pacote fechado (ex.: Roçadeira): preço do período já é o total, não uma
        # taxa diária — multiplicar por dias dobraria o valor de contratos longos
        equip = {"tipo_precificacao": "pacote_periodo", "preco_semana": 250}
        self.assertEqual(calcular_valor_item(equip, 2, "semana"), 500.0)

    def test_por_peca_dia_multiplica_por_dias_do_periodo(self):
        # peça/dia (ex.: Cavaletes): o preço é uma taxa diária por peça
        equip = {"tipo_precificacao": "por_peca_dia", "preco_semana": 10}
        self.assertEqual(calcular_valor_item(equip, 3, "semana"), 210.0)  # 3 pecas x 10 x 7 dias

    def test_periodo_sem_preco_cadastrado_retorna_zero(self):
        equip = {"tipo_precificacao": "pacote_periodo", "preco_mes": None}
        self.assertEqual(calcular_valor_item(equip, 1, "mes"), 0.0)


class TestSaldoEFinanceiroContrato(unittest.TestCase):
    def setUp(self):
        self.conn = _nova_conexao()
        self.conn.execute("INSERT INTO clientes (id, nome, tipo_pessoa) VALUES (1, 'Cliente Teste', 'PF')")
        self.conn.execute(
            """INSERT INTO equipamentos (id, nome, tipo_negocio, tipo_precificacao, preco_diaria)
               VALUES (1, 'Roçadeira Teste', 'locacao', 'pacote_periodo', 100)"""
        )
        self.conn.execute(
            """INSERT INTO locacoes (id, cliente_id, numero_contrato, data_evento, status_operacional,
                                      status_financeiro, valor_total, valor_original, origem, status_revisao)
               VALUES (1, 1, 'T-0001', '2026-01-01', 'aberto', 'pendente', 100, 100, 'sistema', 'confirmado')"""
        )
        self.conn.execute(
            """INSERT INTO locacao_itens (id, locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario)
               VALUES (1, 1, 1, 'Roçadeira Teste', 1, 'diaria', 100)"""
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_saldo_sem_relatorio_fica_tudo_em_posse(self):
        itens, total = calcular_saldo_locacao(self.conn, 1)
        self.assertEqual(total, 1)
        self.assertEqual(itens[0]["contratado"], 1)
        self.assertEqual(itens[0]["em_posse"], 1)

    def test_remessa_soma_ao_contratado_mas_so_cobra_na_devolucao(self):
        # regressão do bug corrigido antes: um item trazido por remessa tem quantidade=0 na
        # linha original de locacao_itens — o "contratado" de verdade só existe somando a
        # remessa via relatorio_movimentacoes. Regra atual: a remessa só ENTREGA (não soma
        # valor ao contrato); o que ela custa nasce na devolução, pelos dias em campo
        self.conn.execute(
            """INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao)
               VALUES (1, 1, 'remessa', 'R-0001', '2026-01-05 10:00')"""
        )
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, periodo)
               VALUES (1, 1, 2, 'diaria')"""
        )
        self.conn.commit()

        itens, total = calcular_saldo_locacao(self.conn, 1)
        self.assertEqual(itens[0]["contratado"], 3)  # 1 original + 2 da remessa
        self.assertEqual(total, 3)

        recalcular_valor_total_contrato(self.conn, 1)
        valor_total = self.conn.execute("SELECT valor_total FROM locacoes WHERE id=1").fetchone()["valor_total"]
        self.assertEqual(valor_total, 100)  # a remessa ainda não cobrou nada

        # devolve tudo no dia seguinte: 1 do contrato original (R$ 100) + 2 da remessa (1 diária cada)
        self.conn.execute(
            """INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao)
               VALUES (2, 1, 'devolucao_total', 'R-0002', '2026-01-06 10:00')"""
        )
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade)
               VALUES (2, 1, 3)"""
        )
        self.conn.commit()
        recalcular_valores_devolucoes(self.conn, 1)
        recalcular_valor_total_contrato(self.conn, 1)
        valor_total = self.conn.execute("SELECT valor_total FROM locacoes WHERE id=1").fetchone()["valor_total"]
        self.assertEqual(valor_total, 300)  # 100 original + 200 cobrados da remessa na devolução
        self.assertEqual(calcular_financeiro_locacao(self.conn, 1)["valor_realizado"], 300)

    def test_devolucao_parcial_reduz_em_posse_sem_mudar_contratado(self):
        self.conn.execute(
            """INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao)
               VALUES (2, 1, 'devolucao_parcial', 'R-0002', '2026-01-10 10:00')"""
        )
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade)
               VALUES (2, 1, 1)"""
        )
        self.conn.commit()

        itens, total = calcular_saldo_locacao(self.conn, 1)
        self.assertEqual(itens[0]["contratado"], 1)
        self.assertEqual(itens[0]["em_posse"], 0)
        self.assertEqual(total, 0)

    def test_financeiro_soma_valor_pago_por_relatorio(self):
        # remessa com R$ 150 pagos adiantado (a remessa em si não tem valor) e uma devolução de R$ 200
        self.conn.execute(
            """INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao, valor_pago)
               VALUES (1, 1, 'remessa', 'R-0001', '2026-01-05 10:00', 150)"""
        )
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade)
               VALUES (1, 1, 2)"""
        )
        self.conn.execute(
            """INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao)
               VALUES (2, 1, 'devolucao_parcial', 'R-0002', '2026-01-06 10:00')"""
        )
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado)
               VALUES (2, 1, 2, 200)"""
        )
        self.conn.commit()

        financeiro = calcular_financeiro_locacao(self.conn, 1)
        self.assertEqual(financeiro["valor_realizado"], 200)
        self.assertEqual(financeiro["valor_pago"], 150)
        # "em aberto" vem do saldo das contas a receber do contrato (ver saldo_a_receber_do_contrato),
        # não mais de valor_realizado − valor_pago — este teste não passa pela criação normal do
        # contrato (sem recalcular_valor_total_contrato), então não existe conta a receber aqui, e
        # fica 0; o comportamento corrigido (contrato pago adiantado, antes de qualquer relatório,
        # não pode ficar "em aberto" negativo) é testado em test_contas_do_contrato.py
        self.assertEqual(financeiro["valor_em_aberto"], 0)


# a situação do contrato (andamento, pendente, aguardando encerramento...) é testada em
# tests/test_status_contrato.py — há uma única definição, em SQL, usada por todas as telas


if __name__ == "__main__":
    unittest.main()
