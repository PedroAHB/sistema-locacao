"""Testes: cobrança do equipamento que entra no lugar de outro numa Troca (app/utils/: calcular_valores_devolucoes).

Reproduzido na auditoria de 30/09/2026: contrato iniciado em 20/09 com 2 Roçadeiras; em 27/09 uma foi trocada por uma
Roçadeira Diesel; na devolução total de 30/09 o substituto foi cobrado como se estivesse com o cliente desde o início do
contrato (1 quinzena, 10 dias, R$ 660), enquanto as Diesel de uma remessa de 26/09 foram cobradas só pelos dias em que
ficaram (1 semana, 4 dias). Regra do sistema:

- o MESMO equipamento do item que saiu não é cobrado à parte: o substituto continua a cobrança do item original — mesmo
  preço e mesmo início das unidades que saíram (trocar uma roçadeira por outra igual não muda o que o cliente paga nem
  recomeça a contagem de dias);
- um equipamento DIFERENTE é um item novo acrescentado ao contrato: pelos preços dele e contado a partir do dia da troca
  (como uma remessa) — MAIS os dias em que a peça que saiu ficou com o cliente (do início dela até a troca, pelos preços
  dela), porque a troca em si não cobra nada. Esses dias somam na primeira cobrança do substituto.

A explicação da cobrança ("Como foi calculado") diz qual dia foi usado. A cobrança dos itens originais e das remessas não
muda. Item de troca de antes desta regra (sem a ligação com o relatório da troca) segue como era.

Roda sobre bancos SQLite em memória ou em pasta temporária criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from itertools import count
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import SCHEMA_PATH
from app.routers.relatorios_devolucao import _criar_substitutos_de_troca, _montar_movimentos
from app.utils import calcular_valores_devolucoes, snapshot_precos

_seq = count(1)
ROÇADEIRA = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 60.0, "preco_semana": 250.0, "preco_quinzena": 400.0, "preco_mes": 700.0}
# a Roçadeira depois de um reajuste do catálogo (o substituto da troca é gravado com estes preços)
ROÇADEIRA_REAJUSTADA = {**ROÇADEIRA, "preco_semana": 300.0, "preco_quinzena": 450.0, "preco_mes": 800.0}
DIESEL = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 120.0, "preco_semana": 470.0, "preco_quinzena": 660.0, "preco_mes": 1300.0}

INICIO = "2026-09-20 08:00"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.bet = self._equip("Roçadeira", ROÇADEIRA)
        self.diesel = self._equip("Roçadeira Diesel", DIESEL)
        self.loc = self._criar_contrato()

    def _criar_contrato(self):
        n = next(_seq)
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
        return self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-20', ?, '2099-01-01 10:00', 0, 0)""",
            (cli, f"C{n}", INICIO)).lastrowid

    def _equip(self, nome, precos):
        return self.conn.execute(
            """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes)
               VALUES (?, 'locacao', ?, ?, ?, ?, ?)""",
            (nome, precos["tipo_precificacao"], precos["preco_diaria"], precos["preco_semana"], precos["preco_quinzena"], precos["preco_mes"]),
        ).lastrowid

    def _item(self, equip_id, qtd, precos, **extra):
        colunas = {"troca_relatorio_id": None, "troca_item_original_id": None, **extra}
        return self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario,
                                           valor_calculado, precos_json, troca_relatorio_id, troca_item_original_id)
               VALUES (?, ?, 'item', ?, 'diaria', NULL, 0, ?, ?, ?)""",
            (self.loc, equip_id, qtd, snapshot_precos(precos), colunas["troca_relatorio_id"], colunas["troca_item_original_id"]),
        ).lastrowid

    def _relatorio(self, tipo, data_hora, movs, precos_da_remessa=None):
        """movs: lista de (item_id, quantidade)."""
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
            (self.loc, tipo, f"R{next(_seq)}", data_hora)).lastrowid
        for item_id, qtd in movs:
            self.conn.execute(
                "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, precos_json) VALUES (?, ?, ?, ?)",
                (rel, item_id, qtd, snapshot_precos(precos_da_remessa) if precos_da_remessa else None))
        return rel

    def _calcular(self):
        return calcular_valores_devolucoes(self.conn, self.loc)

    def _mov_do_item(self, item_id, relatorio_id):
        return self.conn.execute(
            "SELECT id FROM relatorio_movimentacoes WHERE locacao_item_id=? AND relatorio_id=?", (item_id, relatorio_id)).fetchone()[0]

    def _valor(self, resultado, item_id, relatorio_id):
        return resultado["por_movimento"][self._mov_do_item(item_id, relatorio_id)]

    def _texto(self, resultado, item_id, relatorio_id):
        return resultado["explicacoes"][self._mov_do_item(item_id, relatorio_id)]

    def _desligar_substitutos(self):
        """Como o contrato era antes desta regra: o item da troca sem a ligação com o relatório da troca."""
        self.conn.execute("UPDATE locacao_itens SET troca_relatorio_id=NULL, troca_item_original_id=NULL")


class TestMesmoEquipamento(Base):
    """Roçadeira trocada por outra Roçadeira: sem custo extra, vale o item original."""

    def _cenario(self):
        self.a = self._item(self.bet, 2, ROÇADEIRA)
        self.troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(self.a, 1)])
        # o substituto foi gravado com os preços do catálogo já reajustados: não pode mudar o que o cliente paga
        self.s = self._item(self.bet, 1, ROÇADEIRA_REAJUSTADA, troca_relatorio_id=self.troca, troca_item_original_id=self.a)
        self.total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(self.a, 1), (self.s, 1)])

    def test_o_substituto_paga_como_o_item_original(self):
        self._cenario()
        r = self._calcular()
        # 10 dias (20/09 a 30/09) da Roçadeira do contrato: 1 semana + 3 dias (250 + 3 × 250 ÷ 7)
        self.assertEqual(self._valor(r, self.a, self.total), 357.14)
        self.assertEqual(self._valor(r, self.s, self.total), 357.14)

    def test_antes_da_regra_o_substituto_pagava_o_preco_reajustado(self):
        self._cenario()
        self._desligar_substitutos()
        r = self._calcular()
        self.assertEqual(self._valor(r, self.s, self.total), 428.57)   # 300 + 3 × 300 ÷ 7, pelo preço do substituto
        self.assertEqual(self._valor(r, self.a, self.total), 357.14)   # o item original nunca mudou

    def test_o_contrato_com_troca_custa_o_mesmo_que_sem_troca(self):
        self._cenario()
        soma_com_troca = sum(v for v in self._calcular()["por_movimento"].values() if v)
        # o mesmo contrato, sem a troca: as 2 Roçadeiras devolvidas juntas em 30/09
        self.loc = self._criar_contrato()
        a = self._item(self.bet, 2, ROÇADEIRA)
        rel = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 2)])
        sem_troca = self._valor(self._calcular(), a, rel)
        # 2 × 357,14 = 714,28 com a troca (cada movimentação é arredondada sozinha) e 714,29 numa linha só de 2 unidades
        self.assertAlmostEqual(soma_com_troca, sem_troca, delta=0.011)
        self.assertEqual(soma_com_troca, 714.28)

    def test_a_explicacao_diz_o_dia_usado(self):
        self._cenario()
        texto = self._texto(self._calcular(), self.s, self.total)
        self.assertIn("troca sem custo extra", texto)
        self.assertIn("vale o item original", texto)
        self.assertIn("20/09/2026", texto)
        self.assertIn("10 dias", texto)
        self.assertNotIn("27/09/2026", texto)

    def test_o_item_original_nao_ganha_nota(self):
        self._cenario()
        self.assertNotIn("troca", self._texto(self._calcular(), self.a, self.total))

    def test_o_substituto_devolvido_antes_do_fim_tambem_segue_o_original(self):
        self._cenario()
        # só o substituto volta, em 29/09 (9 dias desde 20/09, não 2 desde a troca)
        self.conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (self.total,))
        parcial = self._relatorio("devolucao_parcial", "2026-09-29 09:00", [(self.s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, self.s, parcial), 321.43)   # 9 dias: 1 semana + 2 dias (250 + 2 × 250 ÷ 7)
        self.assertIn("20/09/2026", self._texto(r, self.s, parcial))


class TestEquipamentoDiferente(Base):
    """Roçadeira trocada por uma Diesel (a evidência da auditoria): item novo, cobrado a partir do dia da troca."""

    def _cenario(self):
        self.a = self._item(self.bet, 2, ROÇADEIRA)
        self.troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(self.a, 1)])
        self.s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=self.troca, troca_item_original_id=self.a)
        self.total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(self.a, 1), (self.s, 1)])

    def test_o_substituto_e_cobrado_a_partir_do_dia_da_troca(self):
        self._cenario()
        r = self._calcular()
        # 3 dias (27/09 a 30/09): 3 diárias de 120 = 360, mais os 7 dias da Roçadeira que saiu (20/09 a 27/09): 1 semana = 250
        self.assertEqual(self._valor(r, self.s, self.total), 610.0)

    def test_antes_da_regra_eram_os_10_dias_do_contrato(self):
        self._cenario()
        self._desligar_substitutos()
        r = self._calcular()
        self.assertEqual(self._valor(r, self.s, self.total), 660.0)    # 1 quinzena (10 dias desde 20/09): o valor da auditoria

    def test_a_explicacao_diz_o_dia_usado(self):
        self._cenario()
        texto = self._texto(self._calcular(), self.s, self.total)
        self.assertIn("item novo da troca de 27/09/2026", texto)
        self.assertIn("contado desde esse dia", texto)
        self.assertIn("3 dias", texto)
        # e os dias da peça que saiu, com o dia em que a contagem dela começou
        self.assertIn("1 un. que saiu na troca de 27/09/2026: 7 dias → 1 semana (contados desde 20/09/2026)", texto)

    def test_o_item_original_continua_igual(self):
        self._cenario()
        depois = self._calcular()
        self._desligar_substitutos()
        antes = self._calcular()
        self.assertEqual(self._valor(depois, self.a, self.total), self._valor(antes, self.a, self.total))
        self.assertEqual(self._texto(depois, self.a, self.total), self._texto(antes, self.a, self.total))

    def test_dia_da_troca_no_fim_do_contrato_paga_no_minimo_um_dia(self):
        self.a = self._item(self.bet, 1, ROÇADEIRA)
        self.troca = self._relatorio("troca_total", "2026-09-30 08:00", [(self.a, 1)])
        self.s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=self.troca, troca_item_original_id=self.a)
        total = self._relatorio("devolucao_total", "2026-09-30 18:00", [(self.s, 1)])
        # troca e devolução no mesmo dia: 1 diária do substituto (120) + os 10 dias da Roçadeira que saiu (357,14)
        self.assertEqual(self._valor(self._calcular(), self.s, total), 477.14)

    def test_edicao_da_data_da_troca_muda_o_calculo(self):
        self._cenario()
        self.conn.execute("UPDATE relatorios_devolucao SET data_hora_devolucao='2026-09-29 10:00' WHERE id=?", (self.troca,))
        r = self._calcular()
        # agora 1 dia de Diesel (120) + 9 dias da Roçadeira que saiu (1 semana + 2 dias = 321,43)
        self.assertEqual(self._valor(r, self.s, self.total), 441.43)
        self.assertIn("29/09/2026", self._texto(r, self.s, self.total))


class TestDiasDaPecaQueSaiu(Base):
    """Troca por OUTRO equipamento: os dias em que a peça que saiu ficou com o cliente também são cobrados (antes da troca)."""

    def test_o_exemplo_com_os_precos_do_catalogo_fecha_em_1090(self):
        # catálogo de exemplo: Roçadeira e Roçadeira Diesel
        rocadeira = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 130.0, "preco_semana": 270.0, "preco_quinzena": 340.0, "preco_mes": 430.0}
        precos_diesel = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 255.0, "preco_semana": 480.0, "preco_quinzena": 670.0, "preco_mes": 820.0}
        bet, diesel = self._equip("Roçadeira", rocadeira), self._equip("Roçadeira Diesel", precos_diesel)
        a = self._item(bet, 2, rocadeira)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(diesel, 1, precos_diesel, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, a, total), 340.0)       # a Roçadeira que ficou: 10 dias = 1 quinzena
        self.assertEqual(self._valor(r, s, total), 750.0)       # Diesel 3 dias (1 semana, 480) + 7 dias da Roçadeira que saiu (1 semana, 270)
        self.assertEqual(self._valor(r, a, total) + self._valor(r, s, total), 1090.0)
        texto = self._texto(r, s, total)
        self.assertIn("1 un.: 3 dias → 1 semana (item novo da troca de 27/09/2026, contado desde esse dia)", texto)
        self.assertIn("1 un. que saiu na troca de 27/09/2026: 7 dias → 1 semana (contados desde 20/09/2026)", texto)

    def test_mesmo_equipamento_nao_ganha_essa_cobranca(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.bet, 1, ROÇADEIRA, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s, total), 357.14)
        self.assertNotIn("que saiu", self._texto(r, s, total))

    def test_item_de_antes_da_regra_nao_ganha_essa_cobranca(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL)          # sem a ligação com a troca
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s, total), 660.0)
        self.assertNotIn("que saiu", self._texto(r, s, total))

    def test_so_entra_na_primeira_cobranca_do_substituto(self):
        # 2 Roçadeiras trocadas por 2 Diesel; as Diesel voltam uma de cada vez
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_total", "2026-09-27 10:00", [(a, 2)])
        s = self._item(self.diesel, 2, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        primeira = self._relatorio("devolucao_parcial", "2026-09-29 10:00", [(s, 1)])
        segunda = self._relatorio("devolucao_total", "2026-09-30 10:00", [(s, 1)])
        r = self._calcular()
        # 1ª: 1 Diesel por 2 dias (2 diárias de 120 = 240) + os 7 dias das 2 Roçadeiras que saíram (2 × 250 = 500)
        self.assertEqual(self._valor(r, s, primeira), 740.0)
        self.assertIn("2 un. que saiu na troca de 27/09/2026: 7 dias → 1 semana", self._texto(r, s, primeira))
        # 2ª: 1 Diesel por 3 dias (3 diárias = 360), sem repetir a cobrança das que saíram
        self.assertEqual(self._valor(r, s, segunda), 360.0)
        self.assertNotIn("que saiu", self._texto(r, s, segunda))

    def test_antes_de_o_substituto_ser_cobrado_nada_muda(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        devolucao_da_outra = self._relatorio("devolucao_parcial", "2026-09-30 10:00", [(a, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, a, devolucao_da_outra), 357.14)     # a Roçadeira que ficou, igual a antes
        self.assertNotIn("que saiu", self._texto(r, a, devolucao_da_outra))

    def test_a_peca_que_veio_de_uma_remessa_conta_desde_a_entrega_da_remessa(self):
        # original 1 un. (20/09) + remessa 1 un. (24/09). A devolução de 25/09 consome o original; a troca de 27/09
        # tira, então, a unidade da remessa: 3 dias (24 a 27/09) da Roçadeira = 3 diárias de 60 = 180
        a = self._item(self.bet, 1, ROÇADEIRA)
        remessa = self._relatorio("remessa", "2026-09-24 09:00", [(a, 1)], precos_da_remessa=ROÇADEIRA)
        self._relatorio("devolucao_parcial", "2026-09-25 10:00", [(a, 1)])
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s, total), 360.0 + 180.0)
        self.assertIn("que saiu na troca de 27/09/2026: 3 dias → 3 diárias (contados desde 24/09/2026)", self._texto(r, s, total))
        # o que a remessa já cobrou até agora passa a incluir esses 3 dias (a peça dela foi cobrada aqui)
        self.assertEqual(r["remessa_por_relatorio"][remessa], 180.0)
        self.assertEqual(r["remessa_por_item"][a], 180.0)

    def test_a_cobranca_dos_itens_originais_nao_muda(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        depois = self._calcular()
        self._desligar_substitutos()
        antes = self._calcular()
        self.assertEqual(self._valor(depois, a, total), self._valor(antes, a, total))
        self.assertEqual(self._texto(depois, a, total), self._texto(antes, a, total))


class TestSoOSubstitutoMuda(Base):
    """Contrato com remessa, troca, devolução parcial e devolução total: só o item da troca é diferente do que era."""

    def _cenario(self, substituto):
        self.a = self._item(self.bet, 2, ROÇADEIRA)
        self.remessa = self._relatorio("remessa", "2026-09-24 09:00", [(self.a, 1)], precos_da_remessa=ROÇADEIRA)
        self.troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(self.a, 1)])
        equip, precos = substituto
        self.s = self._item(equip, 1, precos, troca_relatorio_id=self.troca, troca_item_original_id=self.a)
        self.parcial = self._relatorio("devolucao_parcial", "2026-09-28 10:00", [(self.a, 1)])
        self.total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(self.a, 1), (self.s, 1)])

    def _comparar(self, substituto):
        self._cenario(substituto)
        depois = self._calcular()
        self._desligar_substitutos()
        antes = self._calcular()
        return antes, depois

    def _chaves_do_substituto(self):
        return {self._mov_do_item(self.s, self.total)}

    def test_equipamento_diferente_so_o_substituto_muda(self):
        antes, depois = self._comparar((self.diesel, DIESEL))
        chaves_s = self._chaves_do_substituto()
        for chave in set(antes["por_movimento"]) - chaves_s:
            self.assertEqual(depois["por_movimento"][chave], antes["por_movimento"][chave], chave)
            self.assertEqual(depois["explicacoes"].get(chave), antes["explicacoes"].get(chave), chave)
        for campo in ("remessa_por_relatorio", "remessa_por_item"):
            self.assertEqual(depois[campo], antes[campo], campo)
        # e o substituto mudou: 660,00 (10 dias) antes; depois 360,00 (3 dias) + 250,00 (7 dias da peça que saiu) = 610,00
        (chave,) = chaves_s
        self.assertEqual((antes["por_movimento"][chave], depois["por_movimento"][chave]), (660.0, 610.0))

    def test_mesmo_equipamento_so_o_substituto_muda(self):
        antes, depois = self._comparar((self.bet, ROÇADEIRA_REAJUSTADA))
        (chave,) = self._chaves_do_substituto()
        for outra in set(antes["por_movimento"]) - {chave}:
            self.assertEqual(depois["por_movimento"][outra], antes["por_movimento"][outra], outra)
        for campo in ("remessa_por_relatorio", "remessa_por_item"):
            self.assertEqual(depois[campo], antes[campo], campo)
        self.assertEqual((antes["por_movimento"][chave], depois["por_movimento"][chave]), (428.57, 357.14))

    def test_a_remessa_continua_sem_cobranca_na_entrega(self):
        self._cenario((self.diesel, DIESEL))
        r = self._calcular()
        self.assertIsNone(self._valor(r, self.a, self.remessa))


class TestUnidadeQueVeioDeUmaRemessa(Base):
    def test_o_substituto_herda_o_inicio_do_lote_que_saiu(self):
        # original 1 un. (20/09) + remessa 1 un. (24/09, preço da Roçadeira). A devolução de 25/09 consome o original
        # primeiro; a troca de 27/09 tira, então, a unidade da remessa — o substituto segue ESSA unidade (desde 24/09)
        a = self._item(self.bet, 1, ROÇADEIRA)
        self._relatorio("remessa", "2026-09-24 09:00", [(a, 1)], precos_da_remessa=ROÇADEIRA)
        self._relatorio("devolucao_parcial", "2026-09-25 10:00", [(a, 1)])
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.bet, 1, ROÇADEIRA_REAJUSTADA, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s, total), 250.0)                        # 6 dias desde 24/09: 1 semana cheia
        texto = self._texto(r, s, total)
        self.assertIn("24/09/2026", texto)
        self.assertIn("6 dias", texto)
        self.assertNotIn("20/09/2026", texto)


class TestTrocaEncadeada(Base):
    def test_trocar_o_substituto_de_novo_continua_o_item_original(self):
        a = self._item(self.bet, 1, ROÇADEIRA)
        troca1 = self._relatorio("troca_total", "2026-09-25 10:00", [(a, 1)])
        s1 = self._item(self.bet, 1, ROÇADEIRA_REAJUSTADA, troca_relatorio_id=troca1, troca_item_original_id=a)
        troca2 = self._relatorio("troca_total", "2026-09-28 10:00", [(s1, 1)])
        s2 = self._item(self.bet, 1, ROÇADEIRA_REAJUSTADA, troca_relatorio_id=troca2, troca_item_original_id=s1)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(s2, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s2, total), 357.14)       # 10 dias desde 20/09, pelo preço do item do contrato
        self.assertIn("20/09/2026", self._texto(r, s2, total))

    def test_trocar_por_um_equipamento_diferente_depois_de_uma_troca_igual(self):
        a = self._item(self.bet, 1, ROÇADEIRA)
        troca1 = self._relatorio("troca_total", "2026-09-25 10:00", [(a, 1)])
        s1 = self._item(self.bet, 1, ROÇADEIRA, troca_relatorio_id=troca1, troca_item_original_id=a)
        troca2 = self._relatorio("troca_total", "2026-09-28 10:00", [(s1, 1)])
        s2 = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca2, troca_item_original_id=s1)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(s2, 1)])
        r = self._calcular()
        # 2 dias desde 28/09 (2 diárias de 120) + os 8 dias em que o item do contrato ficou até a troca (20/09 a 28/09)
        self.assertEqual(self._valor(r, s2, total), 240.0 + 285.71)
        self.assertIn("28/09/2026", self._texto(r, s2, total))
        self.assertIn("contados desde 20/09/2026", self._texto(r, s2, total))
    # Trocar o substituto por OUTRO equipamento (ou por um igual) tirava da conta os dias da PRIMEIRA peça: a cobrança deles ficava à espera de uma devolução do
    # substituto, que já tinha saído (achado da auditoria de 28/12/2026: um aluguel de 30 dias saía sem os 10 primeiros)
    def _segunda_troca(self, equip, precos, qtd_da_primeira=1, qtd_da_segunda=1):
        """`qtd_da_primeira` Roçadeiras (20/09) viram Diesel em 25/09, e `qtd_da_segunda` delas viram `equip` em 28/09. Devolve (Diesel, o que entrou por último)."""
        a = self._item(self.bet, qtd_da_primeira, ROÇADEIRA)
        troca1 = self._relatorio("troca_total", "2026-09-25 10:00", [(a, qtd_da_primeira)])
        b = self._item(self.diesel, qtd_da_primeira, DIESEL, troca_relatorio_id=troca1, troca_item_original_id=a)
        troca2 = self._relatorio("troca_parcial", "2026-09-28 10:00", [(b, qtd_da_segunda)])
        return b, self._item(equip, qtd_da_segunda, precos, troca_relatorio_id=troca2, troca_item_original_id=b)

    def test_duas_trocas_por_equipamentos_diferentes_cobram_as_tres_pecas(self):
        outra = self._equip("Terceira", ROÇADEIRA)
        _, c = self._segunda_troca(outra, ROÇADEIRA)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(c, 1)])
        r = self._calcular()
        # 5 dias da primeira (1 semana) + 3 dias da Diesel (3 diárias) + 2 dias da terceira (2 diárias)
        self.assertEqual(self._valor(r, c, total), 250.0 + 360.0 + 2 * 60.0)
        self.assertEqual(r["saida_da_troca"][self._mov_do_item(c, total)], 250.0 + 360.0)
        texto = self._texto(r, c, total)
        self.assertLess(texto.index("saiu na troca de 25/09/2026: 5 dias"), texto.index("saiu na troca de 28/09/2026: 3 dias"))

    def test_trocar_o_substituto_por_um_igual_nao_perde_a_primeira_peca(self):
        _, c = self._segunda_troca(self.diesel, DIESEL)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(c, 1)])
        # 5 dias da primeira (1 semana) + 5 dias de Diesel, contados desde a primeira troca (1 semana)
        self.assertEqual(self._valor(self._calcular(), c, total), 250.0 + 470.0)

    def test_tres_trocas_seguidas_cobram_as_quatro_pecas(self):
        outra, quarta = self._equip("Terceira", ROÇADEIRA), self._equip("Quarta", ROÇADEIRA)
        _, c = self._segunda_troca(outra, ROÇADEIRA)
        troca3 = self._relatorio("troca_total", "2026-09-29 10:00", [(c, 1)])
        d = self._item(quarta, 1, ROÇADEIRA, troca_relatorio_id=troca3, troca_item_original_id=c)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(d, 1)])
        self.assertEqual(self._valor(self._calcular(), d, total), 250.0 + 360.0 + 60.0 + 60.0)

    def test_segunda_troca_de_so_uma_parte_cobra_a_primeira_uma_vez_so(self):
        outra = self._equip("Terceira", ROÇADEIRA)
        b, c = self._segunda_troca(outra, ROÇADEIRA, qtd_da_primeira=2)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(b, 1), (c, 1)])
        r = self._calcular()
        # a Diesel que ficou leva os 5 dias das 2 primeiras (2 semanas) e os 5 dias dela (1 semana); a terceira leva só os 3 dias da Diesel que ela substituiu
        self.assertEqual(self._valor(r, b, total), 2 * 250.0 + 470.0)
        self.assertEqual(self._valor(r, c, total), 360.0 + 2 * 60.0)

    def test_trocar_o_resto_do_substituto_depois_leva_a_primeira_junto(self):
        outra = self._equip("Terceira", ROÇADEIRA)
        b, c = self._segunda_troca(outra, ROÇADEIRA, qtd_da_primeira=2)
        troca3 = self._relatorio("troca_total", "2026-09-29 10:00", [(b, 1)])
        d = self._item(outra, 1, ROÇADEIRA, troca_relatorio_id=troca3, troca_item_original_id=b)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(c, 1), (d, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, c, total), 360.0 + 2 * 60.0)
        self.assertEqual(self._valor(r, d, total), 2 * 250.0 + 470.0 + 60.0)       # 5 dias das 2 primeiras, 4 dias da Diesel (1 semana) e 1 dia da última

    def test_nao_devolvido_depois_de_duas_trocas_cobra_as_tres_pecas(self):
        outra = self._equip("Terceira", ROÇADEIRA)
        _, c = self._segunda_troca(outra, ROÇADEIRA)
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado', encerramento_automatico=0, data_devolucao_real='2026-09-30' WHERE id=?", (self.loc,))
        nao_devolvido = self._calcular()["nao_devolvido"]
        self.assertEqual(nao_devolvido["total"], 250.0 + 360.0 + 2 * 60.0)
        self.assertEqual(list(nao_devolvido["por_item"]), [c])

    def test_a_remessa_da_primeira_peca_continua_com_o_que_ela_cobrou(self):
        outra = self._equip("Terceira", ROÇADEIRA)
        a = self._item(self.bet, 1, ROÇADEIRA)
        remessa = self._relatorio("remessa", "2026-09-22 09:00", [(a, 1)], precos_da_remessa=ROÇADEIRA)
        self._relatorio("devolucao_parcial", "2026-09-23 10:00", [(a, 1)])
        troca1 = self._relatorio("troca_total", "2026-09-25 10:00", [(a, 1)])
        b = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca1, troca_item_original_id=a)
        troca2 = self._relatorio("troca_total", "2026-09-28 10:00", [(b, 1)])
        c = self._item(outra, 1, ROÇADEIRA, troca_relatorio_id=troca2, troca_item_original_id=b)
        self._relatorio("devolucao_total", "2026-09-30 10:00", [(c, 1)])
        r = self._calcular()
        self.assertEqual((r["remessa_por_relatorio"], r["remessa_por_item"]), ({remessa: 3 * 60.0}, {a: 3 * 60.0}))      # 3 dias, de 22 a 25/09


class TestDeAntesDaRegra(Base):
    def test_item_de_troca_sem_ligacao_segue_desde_o_inicio_do_contrato(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL)          # sem troca_relatorio_id: como os de antes desta regra
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        r = self._calcular()
        self.assertEqual(self._valor(r, s, total), 660.0)
        self.assertNotIn("troca", self._texto(r, s, total))

    def test_ligacao_para_um_relatorio_que_nao_existe_mais_volta_ao_jeito_antigo(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        self.conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (troca,))     # ON DELETE SET NULL desliga o item
        self.assertIsNone(self.conn.execute("SELECT troca_relatorio_id FROM locacao_itens WHERE id=?", (s,)).fetchone()[0])
        self.assertEqual(self._valor(self._calcular(), s, total), 660.0)


class TestQuemAindaEstaComOCliente(Base):
    def test_o_que_veio_de_troca_continua_contando_como_do_contrato_na_renovacao(self):
        a = self._item(self.bet, 2, ROÇADEIRA)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        s = self._item(self.diesel, 1, DIESEL, troca_relatorio_id=troca, troca_item_original_id=a)
        r = self._calcular()
        self.assertEqual(r["original_restante"], {a: 1, s: 1})


class TestGravacaoDaLigacao(Base):
    def _trocar(self, substituto_id):
        a = self._item(self.bet, 2, ROÇADEIRA)
        erro, movimentos, _valor, novos = _montar_movimentos(
            self.conn, self.loc, None, "troca_parcial", "2026-09-27 10:00", "defeito",
            [a], [1], [""], [str(substituto_id) if substituto_id else ""], [""], [""],
        )
        self.assertIsNone(erro)
        return a, novos

    def test_o_item_criado_pela_troca_guarda_o_relatorio_e_o_item_que_saiu(self):
        a, novos = self._trocar(self.diesel)
        self.assertEqual(novos[0]["item_original_id"], a)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        _criar_substitutos_de_troca(self.conn, self.loc, novos, troca)
        linha = self.conn.execute(
            "SELECT troca_relatorio_id, troca_item_original_id FROM locacao_itens WHERE equipamento_id=?", (self.diesel,)).fetchone()
        self.assertEqual(tuple(linha), (troca, a))

    def test_sem_o_relatorio_a_ligacao_fica_vazia_como_antes(self):
        a, novos = self._trocar(self.diesel)
        _criar_substitutos_de_troca(self.conn, self.loc, novos)       # como o código antigo chamava
        linha = self.conn.execute(
            "SELECT troca_relatorio_id, troca_item_original_id FROM locacao_itens WHERE equipamento_id=?", (self.diesel,)).fetchone()
        self.assertEqual(tuple(linha), (None, None))

    def test_troca_do_mesmo_equipamento_tambem_grava_a_ligacao(self):
        a, novos = self._trocar(None)       # sem substituto explícito: o mesmo equipamento do item
        self.assertEqual(novos[0]["equipamento_id"], self.bet)
        troca = self._relatorio("troca_parcial", "2026-09-27 10:00", [(a, 1)])
        _criar_substitutos_de_troca(self.conn, self.loc, novos, troca)
        (s,) = [r[0] for r in self.conn.execute("SELECT id FROM locacao_itens WHERE troca_relatorio_id=?", (troca,)).fetchall()]
        total = self._relatorio("devolucao_total", "2026-09-30 10:00", [(a, 1), (s, 1)])
        self.assertIn("troca sem custo extra", self._texto(self._calcular(), s, total))


class TestColunasNovas(unittest.TestCase):
    def _colunas(self, caminho):
        conn = sqlite3.connect(caminho)
        try:
            return {r[1] for r in conn.execute("PRAGMA table_info(locacao_itens)")}
        finally:
            conn.close()

    def test_o_schema_de_um_banco_novo_ja_tem_as_colunas(self):
        colunas = {r["name"] for r in _conn().execute("PRAGMA table_info(locacao_itens)")}
        self.assertTrue({"troca_relatorio_id", "troca_item_original_id"} <= colunas)

    def test_um_banco_antigo_ganha_as_colunas_sem_perder_dados(self):
        antigo = SCHEMA_PATH.read_text(encoding="utf-8")
        antigo = re.sub(r"    -- só para o item que ENTROU.*?troca_item_original_id INTEGER[^\n]*\n", "", antigo, flags=re.S)
        antigo = antigo.replace("    precos_json TEXT,                                --", "    precos_json TEXT                                 --", 1)
        antigo = re.sub(r"CREATE INDEX IF NOT EXISTS idx_locacao_itens_troca_\w+ ON locacao_itens\(\w+\);\n", "", antigo)   # (os índices novos dessas colunas)
        self.assertNotIn("troca_relatorio_id", antigo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "antigo.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(antigo)
            conn.execute("INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento) VALUES ('C-1', 'sistema', 'aberto', '2026-09-01')")
            conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (1, 'Roçadeira', 2)")
            conn.commit()
            conn.close()
            self.assertNotIn("troca_relatorio_id", self._colunas(caminho))

            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database_mod.atualizar_esquema_do_arquivo(caminho)
                database_mod.atualizar_esquema_do_arquivo(caminho)   # de novo: idempotente

            self.assertTrue({"troca_relatorio_id", "troca_item_original_id"} <= self._colunas(caminho))
            conn = sqlite3.connect(caminho)
            linha = conn.execute("SELECT descricao_original, quantidade, troca_relatorio_id, troca_item_original_id FROM locacao_itens").fetchall()
            conn.close()
            self.assertEqual(linha, [("Roçadeira", 2, None, None)])


if __name__ == "__main__":
    unittest.main()
