"""Testes da cobrança das devoluções e das remessas (app/utils/: valor_por_dias,
calcular_valores_devolucoes e afins).

Regras: a remessa só registra a ENTREGA (não cobra na hora); a cobrança nasce na devolução,
pelos dias em que o equipamento ficou com o cliente (dias contados pela data, sem olhar a hora), sempre a opção de menor
valor entre as faixas de preço — faixa cheia até os dias dela e, passando disso, faixas cheias
mais os dias que sobram a preço da faixa ÷ dias dela. O período contratado não entra na conta.
Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.utils import (
    calcular_financeiro_locacao, calcular_valores_devolucoes, dias_cobrados, recalcular_cobranca_do_contrato,
    recalcular_valor_total_contrato, recalcular_valores_devolucoes, snapshot_precos,
    valor_exibicao_locacao, valor_por_dias, valor_relatorio,
)

_seq = count(1)
ROÇADEIRA = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 130.0, "preco_semana": 270.0,
             "preco_quinzena": 340.0, "preco_mes": 430.0}
ROMPEDOR = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 115.0, "preco_semana": 400.0,
            "preco_quinzena": 600.0, "preco_mes": 780.0}
COMPACTADOR = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 210.0, "preco_semana": 640.0,
               "preco_quinzena": 900.0, "preco_mes": 1300.0}
CAVALETE = {"tipo_precificacao": "por_peca_dia", "preco_diaria": 5.5, "preco_semana": 2.0,
           "preco_quinzena": 1.00, "preco_mes": 0.62}


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, precos):
    return conn.execute(
        """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana,
                                     preco_quinzena, preco_mes)
           VALUES (?, 'locacao', ?, ?, ?, ?, ?)""",
        (nome, precos["tipo_precificacao"], precos["preco_diaria"], precos["preco_semana"],
         precos["preco_quinzena"], precos["preco_mes"]),
    ).lastrowid


def _contrato(conn, inicio="2026-09-01 08:00", valor_original=100.0):
    n = next(_seq)
    cli = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    return conn.execute(
        """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                 data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
           VALUES (?, ?, 'sistema', 'aberto', 'pendente', ?, ?, '2099-01-01 10:00', ?, ?)""",
        (cli, f"C{n}", inicio[:10], inicio, valor_original, valor_original),
    ).lastrowid


def _item(conn, loc, equip_id, qtd, valor_unitario=None, periodo="quinzena"):
    return conn.execute(
        """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo,
                                       valor_unitario, valor_calculado)
           VALUES (?, ?, 'item', ?, ?, ?, ?)""",
        (loc, equip_id, qtd, periodo, valor_unitario, (valor_unitario or 0) * qtd),
    ).lastrowid


def _relatorio(conn, loc, tipo, data_hora, movs, valor_manual=None):
    """movs: lista de (item_id, quantidade, periodo, precos_json_ou_None, valor_calculado)."""
    rel = conn.execute(
        "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_manual) VALUES (?, ?, ?, ?, ?)",
        (loc, tipo, f"R{next(_seq)}", data_hora, valor_manual),
    ).lastrowid
    for item_id, qtd, periodo, precos, valor in movs:
        conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, periodo, precos_json, valor_calculado)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (rel, item_id, qtd, periodo, precos, valor),
        )
    return rel


def _valor_do_relatorio(conn, rel):
    return [r["valor_calculado"] for r in conn.execute(
        "SELECT valor_calculado FROM relatorio_movimentacoes WHERE relatorio_id=? ORDER BY id", (rel,)).fetchall()]


class TestDiasCobrados(unittest.TestCase):
    def test_conta_pela_data_sem_olhar_a_hora(self):
        # o caso que motivou a regra: contrato de 1 diária (20/09 17:21), devolvido no dia seguinte às 19:08 = 1 diária
        self.assertEqual(dias_cobrados("2026-09-20 17:21", "2026-09-21 19:08"), 1)
        self.assertEqual(dias_cobrados("2026-09-03 14:03", "2026-09-04 16:29"), 1)   # 1 dia e 2 horas
        self.assertEqual(dias_cobrados("2026-09-03 14:03", "2026-09-04 14:03"), 1)   # exatamente 24 h
        self.assertEqual(dias_cobrados("2026-09-03 14:03", "2026-09-04 23:59"), 1)   # ainda a mesma data seguinte
        self.assertEqual(dias_cobrados("2026-09-03 14:03", "2026-09-05 00:01"), 2)   # a data seguinte chegou
        self.assertEqual(dias_cobrados("2026-09-03 10:00", "2026-09-10 10:00"), 7)   # 1 semana redonda
        self.assertEqual(dias_cobrados("2026-09-03 23:50", "2026-09-10 00:10"), 7)   # a hora não muda a conta

    def test_minimo_de_1_dia(self):
        self.assertEqual(dias_cobrados("2026-09-03 10:00", "2026-09-03 10:00"), 1)
        self.assertEqual(dias_cobrados("2026-09-03 10:00", "2026-09-03 10:30"), 1)
        self.assertEqual(dias_cobrados("2026-09-03 10:00", "2026-09-02 10:00"), 1)   # data fora de ordem
        self.assertEqual(dias_cobrados(None, "2026-09-03 10:00"), 1)

    def test_aceita_so_a_data(self):
        self.assertEqual(dias_cobrados("2026-09-03", "2026-09-10"), 7)


class TestValorPorDias(unittest.TestCase):
    """Os exemplos definidos pela empresa, com os preços reais do catálogo."""

    def test_rompedor_devolvido_com_1_dia_paga_1_diaria(self):
        # alugado por 1 semana, devolvido em 1 dia: 1 diária, não a semana ÷ 7 (R$ 57,14)
        self.assertEqual(valor_por_dias(ROMPEDOR, 1, 1), (115.0, "1 diária"))

    def test_rompedor_devolvido_com_4_dias_paga_1_semana(self):
        # 1 semana (R$ 400,00), não 4 diárias (R$ 460,00)
        self.assertEqual(valor_por_dias(ROMPEDOR, 1, 4), (400.0, "1 semana"))

    def test_roçadeira_alugada_por_um_mes_devolvida_com_20_dias_paga_o_mes(self):
        # o mês (R$ 430,00) é mais barato que 1 quinzena + 5 dias a quinzena ÷ 15 (R$ 453,33)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 20), (430.0, "1 mês"))

    def test_cavaletes_pedidos_por_quinzena_e_11_dias_pagam_a_quinzena_cheia(self):
        # 30 cavaletes: quinzena cheia R$ 450,00 contra 1 semana + 4 dias a semana ÷ 7 (R$ 660,00)
        self.assertEqual(valor_por_dias(CAVALETE, 30, 11), (450.0, "1 quinzena"))

    def test_compactador_1_semana_e_9_dias_paga_a_semana_mais_2_dias(self):
        # 640 + 2 x (640 ÷ 7) = R$ 822,86 (a quinzena cheia custaria R$ 900,00)
        self.assertEqual(valor_por_dias(COMPACTADOR, 1, 9), (822.86, "1 semana + 2 dias (semana ÷ 7)"))

    def test_faixa_cheia_ate_os_dias_da_faixa(self):
        self.assertEqual(valor_por_dias(COMPACTADOR, 1, 1)[0], 210.0)
        self.assertEqual(valor_por_dias(COMPACTADOR, 1, 7)[0], 640.0)
        self.assertEqual(valor_por_dias(COMPACTADOR, 1, 15)[0], 900.0)
        self.assertEqual(valor_por_dias(COMPACTADOR, 1, 30)[0], 1300.0)

    def test_a_menor_opcao_vence(self):
        # roçadeira em 2 dias: 2 diárias (R$ 260,00) custam menos que a semana (R$ 270,00)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 2), (260.0, "2 diárias"))
        # em 3 dias a semana já é mais barata
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 3), (270.0, "1 semana"))

    def test_acima_de_um_mes(self):
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31)[0], 444.33)   # 1 mês + 1 dia a mês ÷ 30
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 60), (860.0, "2 meses"))

    def test_quantidade_multiplica(self):
        self.assertEqual(valor_por_dias(ROÇADEIRA, 3, 7)[0], 810.0)
        self.assertEqual(valor_por_dias(CAVALETE, 20, 1)[0], 110.0)    # 20 peças x R$ 5,50
        self.assertEqual(valor_por_dias(CAVALETE, 20, 7)[0], 280.0)    # 20 peças x R$ 2,00 x 7 dias

    def test_faixa_sem_preco_e_ignorada(self):
        so_semana = {"tipo_precificacao": "pacote_periodo", "preco_diaria": None, "preco_semana": 250.0,
                     "preco_quinzena": 0, "preco_mes": None}
        self.assertEqual(valor_por_dias(so_semana, 1, 1)[0], 250.0)
        self.assertEqual(valor_por_dias(so_semana, 1, 8)[0], 285.71)   # 1 semana + 1 dia a semana ÷ 7
        self.assertEqual(valor_por_dias({"tipo_precificacao": "pacote_periodo"}, 1, 5), (0.0, "sem preço cadastrado"))

    def test_nunca_diminui_com_mais_dias(self):
        for precos in (ROÇADEIRA, ROMPEDOR, COMPACTADOR, CAVALETE):
            valores = [valor_por_dias(precos, 3, d)[0] for d in range(1, 181)]
            self.assertEqual(valores, sorted(valores))


class TestValorPorDiasComRetornarPeriodo(unittest.TestCase):
    """retornar_periodo=True devolve o código da faixa vencedora (diaria/semana/quinzena/mes) além
    de (valor, texto) — usado pela tela do relatório pra mostrar qual período foi de fato aplicado,
    que pode ser diferente do período contratado (achado da auditoria: "o período que o cliente
    contratou não entra na conta"). Sem o parâmetro, continua devolvendo só a dupla de sempre —
    nenhum dos testes de TestValorPorDias usa retornar_periodo, e não devem quebrar."""

    def test_devolve_o_periodo_vencedor(self):
        self.assertEqual(valor_por_dias(ROMPEDOR, 1, 1, retornar_periodo=True), (115.0, "1 diária", "diaria"))
        self.assertEqual(valor_por_dias(ROMPEDOR, 1, 4, retornar_periodo=True), (400.0, "1 semana", "semana"))
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 20, retornar_periodo=True), (430.0, "1 mês", "mes"))
        self.assertEqual(valor_por_dias(CAVALETE, 30, 11, retornar_periodo=True), (450.0, "1 quinzena", "quinzena"))

    def test_sem_preco_cadastrado_devolve_periodo_none(self):
        self.assertEqual(
            valor_por_dias({"tipo_precificacao": "pacote_periodo"}, 1, 5, retornar_periodo=True),
            (0.0, "sem preço cadastrado", None),
        )

    def test_sem_o_parametro_continua_devolvendo_so_a_dupla(self):
        self.assertEqual(valor_por_dias(ROMPEDOR, 1, 1), (115.0, "1 diária"))


class TestValorPorDiasComCalendario(unittest.TestCase):
    """Com data_inicio/data_fim, a faixa "mês" é contada pelo calendário (mesmo dia do mês
    seguinte) em vez de um bloco fixo de 30 dias — regressão: um mês de 31 dias (ex.: agosto)
    não pode cobrar "1 mês + 1 dia" só por ter mais dias que a média. Sem as datas, mantém o
    bloco fixo de 30 dias (ver TestValorPorDias.test_acima_de_um_mes)."""

    def test_mes_de_31_dias_paga_so_1_mes(self):
        # 21/08 a 21/09: 31 dias corridos (agosto tem 31 dias) — mesmo dia do mês seguinte
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31, "2026-08-21", "2026-09-21"), (430.0, "1 mês"))

    def test_mes_de_30_dias_continua_1_mes(self):
        # setembro tem 30 dias: já funcionava antes, é o caso normal (sem sobra)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 30, "2026-09-21", "2026-10-21"), (430.0, "1 mês"))

    def test_dia_31_ajusta_para_o_ultimo_dia_de_fevereiro(self):
        # 31/01 a 28/02 (2026, não bissexto): fevereiro não tem dia 31, ajusta pro último dia dele
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 28, "2026-01-31", "2026-02-28"), (430.0, "1 mês"))

    def test_ano_bissexto_29_de_fevereiro(self):
        # 29/01 a 29/02/2028 (bissexto): 31 dias corridos (janeiro tem 31 dias), mesmo assim 1 mês
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31, "2028-01-29", "2028-02-29"), (430.0, "1 mês"))

    def test_dias_a_mais_que_um_mes_cheio_contam_pelo_calendario(self):
        # 21/08 a 26/09: 1 mês (21/08 a 21/09) + 5 dias reais (21/09 a 26/09), não 6 dias como o
        # bloco fixo de 30 daria (36 dias corridos ÷ 30 = 1 mês e 6)
        valor, texto = valor_por_dias(ROÇADEIRA, 1, 36, "2026-08-21", "2026-09-26")
        self.assertEqual((valor, texto), (round(430 + 5 * 430 / 30, 2), "1 mês + 5 dias (mês ÷ 30)"))

    def test_meses_curtos_em_sequencia_nao_perdem_dias(self):
        # 31/01 a 31/03: janeiro (31) + fevereiro (28, 2026 não é bissexto) = 59 dias corridos,
        # mas são exatamente 2 meses de calendário — o bloco fixo de 30 dias erraria pra menos
        # (59 ÷ 30 = 1 mês e 29 dias, mais barato que 2 meses, então escolheria o valor errado)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 59, "2026-01-31", "2026-03-31"), (860.0, "2 meses"))

    def test_menos_de_um_mes_de_calendario_ainda_paga_a_faixa_cheia(self):
        # 21/08 a 15/09: 25 dias, ainda não fechou o mês (21/08 a 21/09) — paga 1 mês cheio,
        # que continua sendo a opção mais barata
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 25, "2026-08-21", "2026-09-15"), (430.0, "1 mês"))

    def test_sem_as_duas_datas_cai_no_bloco_fixo_de_30_dias(self):
        # só uma das datas (ou nenhuma): comportamento antigo, sem quebrar quem já chama assim
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31)[0], 444.33)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31, "2026-08-21", None)[0], 444.33)
        self.assertEqual(valor_por_dias(ROÇADEIRA, 1, 31, None, "2026-09-21")[0], 444.33)


class TestCobrancaNaDevolucao(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.bet = _equip(self.conn, "Roçadeira", ROÇADEIRA)
        self.and_ = _equip(self.conn, "Cavaletes", CAVALETE)

    def _remessa_roçadeira(self, loc, quando="2026-09-03 19:03", periodo="diaria"):
        item = _item(self.conn, loc, self.bet, 0, valor_unitario=130.0, periodo=periodo)
        rel = _relatorio(self.conn, loc, "remessa", quando, [(item, 1, periodo, snapshot_precos(ROÇADEIRA), None)])
        return item, rel

    def test_remessa_nao_cobra_na_entrega(self):
        loc = _contrato(self.conn)
        item, rel = self._remessa_roçadeira(loc)
        recalcular_valores_devolucoes(self.conn, loc)
        recalcular_valor_total_contrato(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, rel), [None])
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_realizado"], 0)
        self.assertEqual(self.conn.execute("SELECT valor_total FROM locacoes WHERE id=?", (loc,)).fetchone()[0], 100.0)

    def test_remessa_de_1_dia_devolvida_em_1_semana_cobra_a_semana(self):
        # o pedido: remessa inicialmente de 1 dia de 1 roçadeira que fica 1 semana
        loc = _contrato(self.conn)
        item, rel = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-10 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [270.0])
        self.assertEqual(_valor_do_relatorio(self.conn, rel), [None])
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_realizado"], 270.0)

    def test_remessa_devolvida_no_mesmo_dia_cobra_a_diaria(self):
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-03 18:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [130.0])

    def test_contrato_com_remessa_nao_cobra_a_roçadeira_duas_vezes(self):
        # o caso que motivou a regra: 40 cavaletes (quinzena, R$ 1,00/dia) + remessa de 1 roçadeira (diária).
        # Devolvido no dia seguinte (à tarde): 1 dia pela data, pago como diária (R$ 5,50 por peça
        # por dia, mais barato que a semana), e não mais pela taxa da quinzena
        loc = _contrato(self.conn, inicio="2026-09-03 14:03", valor_original=660.0)
        and_item = _item(self.conn, loc, self.and_, 40, valor_unitario=1.0, periodo="quinzena")
        bet_item, rem = self._remessa_roçadeira(loc, "2026-09-03 19:03", "diaria")
        # valor antigo gravado na remessa (R$ 130 na entrega) — o recálculo tem que zerar
        self.conn.execute("UPDATE relatorio_movimentacoes SET valor_calculado=130.0, precos_json=NULL WHERE relatorio_id=?", (rem,))
        _relatorio(self.conn, loc, "devolucao_parcial", "2026-09-04 16:29", [(and_item, 20, None, None, 20.0)])
        _relatorio(self.conn, loc, "devolucao_total", "2026-09-04 16:30",
                   [(and_item, 20, None, None, 20.0), (bet_item, 1, None, None, 130.0)])
        recalcular_valores_devolucoes(self.conn, loc)
        recalcular_valor_total_contrato(self.conn, loc)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_realizado"], 350.0)  # 40 x 1 x 5,50 + 130
        self.assertEqual(_valor_do_relatorio(self.conn, rem), [None])
        # contrato ainda "aberto" no banco: o total contratado inclui só o que a remessa já cobrou
        self.assertEqual(self.conn.execute("SELECT valor_total FROM locacoes WHERE id=?", (loc,)).fetchone()[0], 790.0)

    def test_remessa_de_item_ja_no_contrato_sai_por_ultimo(self):
        # 10 cavaletes originais + 5 de remessa (semana) entregues no dia 5; devolve 12 no dia 10 e 3 no dia 12
        loc = _contrato(self.conn, inicio="2026-09-01 08:00")
        item = _item(self.conn, loc, self.and_, 10, valor_unitario=1.0, periodo="quinzena")
        _relatorio(self.conn, loc, "remessa", "2026-09-05 08:00", [(item, 5, "semana", snapshot_precos(CAVALETE), None)])
        d1 = _relatorio(self.conn, loc, "devolucao_parcial", "2026-09-10 08:00", [(item, 12, None, None, None)])
        d2 = _relatorio(self.conn, loc, "devolucao_total", "2026-09-12 08:00", [(item, 3, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        # d1: 10 do contrato original (9 dias: quinzena cheia, 10 x 1,00 x 15 = 150,00)
        #     + 2 da remessa (5 dias: semana cheia, 2 x 2,00 x 7 = 28,00)
        self.assertEqual(_valor_do_relatorio(self.conn, d1), [178.0])
        # d2: 3 da remessa, 7 dias = semana: 2,00 x 7 x 3 = 42,00
        self.assertEqual(_valor_do_relatorio(self.conn, d2), [42.0])
        res = calcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(sum(res["remessa_por_relatorio"].values()), 70.0)

    def test_item_mensal_do_contrato_devolvido_no_mesmo_dia_do_mes_seguinte_paga_so_1_mes(self):
        # regressão real: contrato mensal de 21/08 a 21/09 (agosto tem 31 dias) tinha que pagar
        # "1 mês + 1 dia" pelo bloco fixo de 30 dias; agora paga exatamente 1 mês
        loc = _contrato(self.conn, inicio="2026-08-21 10:00")
        item = _item(self.conn, loc, self.bet, 1, valor_unitario=430.0, periodo="mes")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-21 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [430.0])

    def test_remessa_mensal_devolvida_no_mesmo_dia_do_mes_seguinte_paga_so_1_mes(self):
        loc = _contrato(self.conn)
        item = _item(self.conn, loc, self.bet, 0, valor_unitario=430.0, periodo="mes")
        rem = _relatorio(self.conn, loc, "remessa", "2026-08-21 10:00", [(item, 1, "mes", snapshot_precos(ROÇADEIRA), None)])
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-21 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [430.0])
        self.assertEqual(_valor_do_relatorio(self.conn, rem), [None])

    def test_recalculo_e_idempotente(self):
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-17 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        primeiro = _valor_do_relatorio(self.conn, dev)
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), primeiro)
        self.assertEqual(primeiro, [340.0])  # 14 dias = quinzena

    def test_excluir_devolucao_anterior_refaz_as_seguintes(self):
        loc = _contrato(self.conn, inicio="2026-09-01 08:00")
        item = _item(self.conn, loc, self.and_, 10, valor_unitario=1.0, periodo="quinzena")
        _relatorio(self.conn, loc, "remessa", "2026-09-03 08:00", [(item, 4, "diaria", snapshot_precos(CAVALETE), None)])
        d1 = _relatorio(self.conn, loc, "devolucao_parcial", "2026-09-05 08:00", [(item, 10, None, None, None)])
        d2 = _relatorio(self.conn, loc, "devolucao_total", "2026-09-06 08:00", [(item, 4, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        # d1 leva os 10 originais; d2 leva os 4 da remessa (3 dias = semana: 2,00 x 7 x 4 = 56,00)
        self.assertEqual(_valor_do_relatorio(self.conn, d2), [56.0])
        self.conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (d1,))
        _relatorio(self.conn, loc, "devolucao_parcial", "2026-09-05 09:00", [(item, 10, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, d2), [56.0])

    def test_precos_da_entrega_valem_mesmo_se_o_catalogo_mudar(self):
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-10 10:00", [(item, 1, None, None, None)])
        self.conn.execute("UPDATE equipamentos SET preco_semana=999 WHERE id=?", (self.bet,))
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [270.0])

    def test_remessa_antiga_sem_foto_dos_precos_usa_o_catalogo(self):
        loc = _contrato(self.conn)
        item = _item(self.conn, loc, self.bet, 0, valor_unitario=130.0, periodo="diaria")
        _relatorio(self.conn, loc, "remessa", "2026-09-03 10:00", [(item, 1, "diaria", None, 120.0)])
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-10 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [270.0])

    def test_devolucao_antecipada_nao_paga_o_periodo_contratado(self):
        # remessa "por 1 semana" devolvida no dia seguinte: 1 diária, não a semana
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "semana")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-04 09:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [130.0])

    def test_explicacao_de_como_cada_devolucao_foi_calculada(self):
        loc = _contrato(self.conn, inicio="2026-09-01 08:00")
        item = _item(self.conn, loc, self.bet, 1, valor_unitario=130.0, periodo="diaria")
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-10 08:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        mov = self.conn.execute("SELECT id FROM relatorio_movimentacoes WHERE relatorio_id=?", (dev,)).fetchone()[0]
        res = calcular_valores_devolucoes(self.conn, loc)
        # 9 dias: 1 semana + 2 dias (270 + 2 x 270 ÷ 7 = 347,14) custa mais que a quinzena cheia (340,00)
        self.assertEqual(res["por_movimento"][mov], 340.0)
        self.assertEqual(res["explicacoes"][mov], "1 un.: 9 dias → 1 quinzena")

    def test_devolucao_com_data_anterior_a_entrega_nao_perde_a_cobranca(self):
        loc = _contrato(self.conn, inicio="2026-09-01 08:00")
        item = _item(self.conn, loc, self.bet, 0, valor_unitario=130.0, periodo="diaria")
        _relatorio(self.conn, loc, "remessa", "2026-09-10 10:00", [(item, 1, "diaria", snapshot_precos(ROÇADEIRA), None)])
        dev = _relatorio(self.conn, loc, "devolucao_total", "2026-09-05 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, dev), [270.0])   # 5 dias contados desde o início do contrato

    def test_troca_consome_a_remessa_mas_nao_cobra(self):
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        troca = _relatorio(self.conn, loc, "troca_total", "2026-09-04 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        self.assertEqual(_valor_do_relatorio(self.conn, troca), [None])
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_realizado"], 0)

    def test_valor_manual_da_remessa_e_ignorado(self):
        loc = _contrato(self.conn)
        item = _item(self.conn, loc, self.bet, 0, valor_unitario=130.0, periodo="diaria")
        rel = _relatorio(self.conn, loc, "remessa", "2026-09-03 10:00",
                         [(item, 1, "diaria", snapshot_precos(ROÇADEIRA), None)], valor_manual=999.0)
        relatorio = self.conn.execute("SELECT * FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone()
        self.assertEqual(valor_relatorio(relatorio, []), 0)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_realizado"], 0)

    def test_contrato_devolvido_mostra_o_realizado(self):
        loc = _contrato(self.conn)
        item, _ = self._remessa_roçadeira(loc, "2026-09-03 10:00", "diaria")
        _relatorio(self.conn, loc, "devolucao_total", "2026-09-10 10:00", [(item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, loc)
        linha = self.conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()
        self.assertEqual(valor_exibicao_locacao(self.conn, linha), 270.0)


class TestDevolucaoNoDiaSeguinte(unittest.TestCase):
    """O caso que motivou a regra: 1 diária (R$ 210,00) entregue dia 20 às 17:21 e devolvida dia 21 às
    19:08. Pela data é 1 dia (uma diária), e o pagamento de R$ 210,00 quita o contrato — antes, o dia
    iniciado virava 2 diárias (R$ 420,00) e o contrato ficava "Parcial"."""

    def setUp(self):
        self.conn = _conn()
        self.comp = _equip(self.conn, "Compactador de Solo", COMPACTADOR)
        self.loc = _contrato(self.conn, inicio="2026-09-20 17:21", valor_original=210.0)
        self.item = _item(self.conn, self.loc, self.comp, 1, valor_unitario=210.0, periodo="diaria")
        self.conn.execute("UPDATE locacao_itens SET precos_json=? WHERE id=?", (snapshot_precos(COMPACTADOR), self.item))

    def _devolver(self, data_hora, valor_pago=210.0, valor_gravado=None):
        rel = _relatorio(self.conn, self.loc, "devolucao_total", data_hora, [(self.item, 1, None, None, valor_gravado)])
        self.conn.execute("UPDATE relatorios_devolucao SET valor_pago=? WHERE id=?", (valor_pago, rel))
        recalcular_valores_devolucoes(self.conn, self.loc)
        recalcular_valor_total_contrato(self.conn, self.loc)
        return rel

    def _situacao(self):
        contrato = self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0]
        conta = self.conn.execute("SELECT status, valor, valor_pago FROM contas_receber WHERE locacao_id=?", (self.loc,)).fetchone()
        return contrato, conta["status"], conta["valor"], conta["valor_pago"]

    def test_1_dia_e_1h47_cobra_1_diaria_e_o_pagamento_quita(self):
        self._devolver("2026-09-21 19:08")
        self.assertEqual(calcular_financeiro_locacao(self.conn, self.loc)["valor_realizado"], 210.0)
        self.assertEqual(self._situacao(), ("pago", "pago", 210.0, 210.0))

    def test_a_data_seguinte_chegando_cobra_outra_diaria(self):
        self._devolver("2026-09-22 08:00")  # 20 -> 22: 2 dias, 2 diárias (mais barato que a semana)
        self.assertEqual(calcular_financeiro_locacao(self.conn, self.loc)["valor_realizado"], 420.0)
        self.assertEqual(self._situacao(), ("parcial", "parcial", 420.0, 210.0))

    def test_devolvido_no_mesmo_dia_cobra_a_diaria(self):
        self._devolver("2026-09-20 21:00")
        self.assertEqual(calcular_financeiro_locacao(self.conn, self.loc)["valor_realizado"], 210.0)


class TestMudarOInicioRecalculaAsDevolucoes(unittest.TestCase):
    """Mudar a data de início do contrato recalcula a cobrança das devoluções já lançadas (o valor delas
    depende dessa data) e devolve o antes/depois, para a tela poder avisar."""

    def setUp(self):
        self.conn = _conn()
        self.comp = _equip(self.conn, "Compactador de Solo", COMPACTADOR)
        self.loc = _contrato(self.conn, inicio="2026-09-20 17:21", valor_original=210.0)
        self.item = _item(self.conn, self.loc, self.comp, 1, valor_unitario=210.0, periodo="diaria")
        self.conn.execute("UPDATE locacao_itens SET precos_json=? WHERE id=?", (snapshot_precos(COMPACTADOR), self.item))
        self.rel = _relatorio(self.conn, self.loc, "devolucao_total", "2026-09-21 19:08", [(self.item, 1, None, None, None)])
        recalcular_valores_devolucoes(self.conn, self.loc)

    def test_sem_mudanca_nada_muda(self):
        self.assertEqual(recalcular_cobranca_do_contrato(self.conn, self.loc), (1, 210.0, 210.0))

    def test_inicio_mais_cedo_aumenta_a_cobranca_e_informa_antes_e_depois(self):
        self.conn.execute("UPDATE locacoes SET data_hora_inicio='2026-09-18 17:21' WHERE id=?", (self.loc,))
        self.assertEqual(recalcular_cobranca_do_contrato(self.conn, self.loc), (1, 210.0, 630.0))  # 3 diárias
        self.assertEqual(_valor_do_relatorio(self.conn, self.rel), [630.0])

    def test_sem_devolucao_lancada_nao_ha_o_que_recalcular(self):
        loc = _contrato(self.conn, inicio="2026-09-20 17:21")
        self.assertEqual(recalcular_cobranca_do_contrato(self.conn, loc), (0, 0.0, 0.0))

    def test_remessa_nao_conta_como_devolucao_cobrada(self):
        loc = _contrato(self.conn, inicio="2026-09-20 17:21")
        item = _item(self.conn, loc, self.comp, 1, valor_unitario=210.0, periodo="diaria")
        _relatorio(self.conn, loc, "remessa", "2026-09-21 10:00", [(item, 1, "diaria", snapshot_precos(COMPACTADOR), None)])
        self.assertEqual(recalcular_cobranca_do_contrato(self.conn, loc)[0], 0)


class TestRecalculoUnicoDaRegraDeCobranca(unittest.TestCase):
    """A regra de contagem dos dias mudou: as devoluções já lançadas, gravadas pela regra antiga, são
    recalculadas UMA vez na atualização (PRAGMA user_version), e não a cada vez que o sistema abre."""

    def test_recalcula_uma_unica_vez(self):
        conn = _conn()
        comp = _equip(conn, "Compactador de Solo", COMPACTADOR)
        loc = _contrato(conn, inicio="2026-09-20 17:21", valor_original=210.0)
        item = _item(conn, loc, comp, 1, valor_unitario=210.0, periodo="diaria")
        conn.execute("UPDATE locacao_itens SET precos_json=? WHERE id=?", (snapshot_precos(COMPACTADOR), item))
        rel = _relatorio(conn, loc, "devolucao_total", "2026-09-21 19:08", [(item, 1, None, None, 440.0)])  # gravado pela regra antiga
        senhas = {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}
        with mock.patch.dict(os.environ, senhas):
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            ensure_schema_upgrades(conn)
            self.assertEqual(_valor_do_relatorio(conn, rel), [210.0])
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)  # versão atual da regra de cobrança
            conn.execute("UPDATE relatorio_movimentacoes SET valor_calculado=999.0 WHERE relatorio_id=?", (rel,))
            ensure_schema_upgrades(conn)  # não recalcula de novo
        self.assertEqual(_valor_do_relatorio(conn, rel), [999.0])


if __name__ == "__main__":
    unittest.main()
