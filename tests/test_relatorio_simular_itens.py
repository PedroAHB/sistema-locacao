"""Teste de app/routers/locacoes.py: a rota /relatorio/simular passou a devolver o valor calculado
por ITEM (nome, período efetivamente aplicado e valor), não mais um total único com um texto de
explicações concatenado — para a tela de "Novo relatório" montar a seção "Valor calculado" da
tabela "Valor contratado" (uma linha por equipamento, nas mesmas colunas da seção "Valor
contratado": Equipamento, Valor, Período, Desconto, Acréscimo, Frete).

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import relatorios_devolucao
from app.utils import composicao_valor_contrato


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _corpo(resposta):
    return json.loads(resposta.body)


class TestRelatorioSimularPorItem(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(relatorios_devolucao, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana) "
            "VALUES ('Martelo Rompedor 10 kg', 'locacao', 'pacote_periodo', 115.0, 400.0)"
        ).lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento,
                                     data_hora_inicio, data_devolucao_prevista)
               VALUES ('C-1', 'sistema', 'aberto', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00')"""
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo) "
            "VALUES (?, ?, 'Martelo Rompedor 10 kg', 1, 'semana')",
            (self.loc, self.equip),
        ).lastrowid

    def _simular(self, tipo="devolucao_total", data_hora="2026-09-02T10:00", quantidade=1):
        return relatorios_devolucao.relatorio_simular(
            self.loc, tipo=tipo, data_hora=data_hora,
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=[""],
        )

    def test_devolve_nome_periodo_aplicado_e_valor_por_item(self):
        corpo = _corpo(self._simular())
        self.assertEqual(corpo["valor"], 115.0)
        self.assertEqual(len(corpo["itens"]), 1)
        item = corpo["itens"][0]
        self.assertEqual(item["nome"], "Martelo Rompedor 10 kg")
        self.assertEqual(item["periodo"], "diaria")  # a faixa que venceu, não a contratada ("semana")
        self.assertEqual(item["valor"], 115.0)

    def test_tipo_sem_cobranca_automatica_nao_devolve_itens(self):
        corpo = _corpo(self._simular(tipo="troca_parcial"))
        self.assertIsNone(corpo["valor"])
        self.assertEqual(corpo["itens"], [])

    def test_sem_quantidade_devolve_vazio_sem_erro(self):
        corpo = _corpo(self._simular(quantidade=0))
        self.assertEqual(corpo, {"valor": 0.0, "itens": []})

    def test_tipo_invalido_devolve_vazio(self):
        corpo = _corpo(self._simular(tipo="chute-qualquer"))
        self.assertIsNone(corpo["valor"])
        self.assertEqual(corpo["itens"], [])

    def test_sem_extras_no_contrato_o_valor_do_item_e_o_total(self):
        item = _corpo(self._simular())["itens"][0]
        self.assertEqual((item["desconto"], item["acrescimo"], item["frete"]), (0, 0, 0))
        self.assertEqual(item["total"], item["valor"])


class TestRelatorioSimularComExtrasDoContrato(unittest.TestCase):
    """Frete, acréscimo e desconto do contrato entram UMA vez, no 1º item do relatório que fecha o contrato
    (Devolução total, ou Parcial que devolve tudo). A tela mostra
    o valor do equipamento, os extras em colunas próprias e o total — sem contar os extras duas vezes (o
    valor calculado da movimentação já os traz somados) — e o total tem que bater com o "Valor contratado"
    quando o cliente fica o mesmo tempo que contratou."""

    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(relatorios_devolucao, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.serra = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Serra Circular', 'locacao', 'pacote_periodo', 80.0)"
        ).lastrowid
        self.beto = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 100.0)"
        ).lastrowid
        self.loc = self._contrato(frete=40, acrescimo=0, desconto=10)

    def _contrato(self, frete, acrescimo, desconto):
        loc = self.conn.execute(
            """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento, data_hora_inicio,
                                     data_devolucao_prevista, frete, acrescimo, desconto, valor_original)
               VALUES ('C-1', 'sistema', 'aberto', '2026-09-23', '2026-09-23 10:00', '2026-09-24 10:00', ?, ?, ?, 0)""",
            (frete, acrescimo, desconto),
        ).lastrowid
        return loc

    def _item(self, equip, valor):
        return self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado) "
            "VALUES (?, ?, 'item', 1, 'diaria', ?, ?)",
            (self.loc, equip, valor, valor),
        ).lastrowid

    def _simular(self, itens, tipo="devolucao_total"):
        return _corpo(relatorios_devolucao.relatorio_simular(
            self.loc, tipo=tipo, data_hora="2026-09-24T09:00", locacao_item_id=[i for i in itens],
            quantidade=[1] * len(itens), periodo=[""] * len(itens),
        ))

    def test_devolucao_total_separa_o_valor_do_item_dos_extras_e_o_total_fecha_a_conta(self):
        item = self._item(self.serra, 80.0)
        corpo = self._simular([item])
        linha = corpo["itens"][0]
        self.assertEqual(linha["valor"], 80.0)            # só o equipamento, sem o frete e o desconto
        self.assertEqual((linha["desconto"], linha["acrescimo"], linha["frete"]), (10.0, 0, 40.0))
        self.assertEqual(linha["total"], 110.0)           # 80 + 40 − 10, contado uma vez só
        self.assertEqual(corpo["valor"], 110.0)

    def test_total_calculado_bate_com_o_valor_contratado_quando_o_tempo_e_o_mesmo(self):
        item = self._item(self.serra, 80.0)
        locacao = self.conn.execute("SELECT * FROM locacoes WHERE id=?", (self.loc,)).fetchone()
        contratado = composicao_valor_contrato(self.conn, locacao, 110.0)["itens"][0]
        calculado = self._simular([item])["itens"][0]
        self.assertEqual((calculado["valor"], calculado["total"]), (contratado["valor_calculado"], contratado["total"]))

    def test_so_o_primeiro_item_leva_os_extras(self):
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        primeiro_l, segundo_l = self._simular([primeiro, segundo])["itens"]
        self.assertEqual((primeiro_l["valor"], primeiro_l["total"]), (80.0, 110.0))
        self.assertEqual((segundo_l["valor"], segundo_l["total"]), (100.0, 100.0))
        self.assertEqual((segundo_l["desconto"], segundo_l["acrescimo"], segundo_l["frete"]), (0, 0, 0))

    def test_editando_o_relatorio_da_devolucao_total_a_conta_continua_a_mesma(self):
        item = self._item(self.serra, 80.0)
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) "
            "VALUES (?, 'devolucao_total', 'R-1', '2026-09-24 09:00')", (self.loc,)
        ).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 110)",
            (rel, item),
        )
        corpo = _corpo(relatorios_devolucao.relatorio_simular(
            self.loc, tipo="devolucao_total", data_hora="2026-09-24T09:00", relatorio_id_excluir=rel,
            locacao_item_id=[item], quantidade=[1], periodo=[""],
        ))
        linha = corpo["itens"][0]
        self.assertEqual((linha["valor"], linha["frete"], linha["desconto"], linha["total"]), (80.0, 40.0, 10.0, 110.0))

    def test_em_aberto_do_card_azul_segue_o_valor_calculado_nao_o_contratado(self):
        # contrato de R$ 110 (80 + 40 − 10), mas o cliente devolve DOIS itens: o calculado é 225
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        self.conn.execute("UPDATE locacao_itens SET valor_unitario=115, valor_calculado=115 WHERE id=?", (segundo,))
        self.conn.execute("UPDATE equipamentos SET preco_diaria=115 WHERE id=?", (self.beto,))
        corpo = self._simular([primeiro, segundo])
        self.assertEqual(corpo["valor"], 225.0)          # 110 (serra + extras) + 115
        self.assertEqual(corpo["pago"], 0)
        self.assertEqual(corpo["em_aberto"], 225.0)

    def test_em_aberto_desconta_o_que_ja_foi_pago(self):
        item = self._item(self.serra, 80.0)
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'remessa', 'R-0', '2026-09-23 12:00', 30)", (self.loc,)
        )
        corpo = self._simular([item])
        self.assertEqual((corpo["pago"], corpo["em_aberto"]), (30.0, 80.0))  # 110 calculado − 30 pagos

    def test_em_aberto_soma_o_realizado_dos_outros_relatorios(self):
        # uma devolução parcial anterior da Serra (já com os extras: R$ 80 + 30 = R$ 110, sem pagamento) continua
        # em aberto junto com esta
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) "
            "VALUES (?, 'devolucao_parcial', 'R-1', '2026-09-24 08:00')", (self.loc,)
        ).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 110)",
            (rel, primeiro),
        )
        corpo = self._simular([segundo])   # devolve o que restou: só a Roçadeira (R$ 100) - os extras já saíram com a Serra
        self.assertEqual(corpo["valor"], 100.0)
        self.assertEqual(corpo["em_aberto"], 210.0)  # 110 já realizados + 100 desta movimentação

    def test_editando_um_relatorio_o_valor_dele_nao_conta_duas_vezes_no_em_aberto(self):
        item = self._item(self.serra, 80.0)
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) "
            "VALUES (?, 'devolucao_total', 'R-1', '2026-09-24 09:00')", (self.loc,)
        ).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 110)",
            (rel, item),
        )
        corpo = _corpo(relatorios_devolucao.relatorio_simular(
            self.loc, tipo="devolucao_total", data_hora="2026-09-24T09:00", relatorio_id_excluir=rel,
            locacao_item_id=[item], quantidade=[1], periodo=[""],
        ))
        self.assertEqual(corpo["em_aberto"], 110.0)

    def test_em_aberto_nunca_fica_negativo(self):
        item = self._item(self.serra, 80.0)
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'remessa', 'R-0', '2026-09-23 12:00', 500)", (self.loc,)
        )
        self.assertEqual(self._simular([item])["em_aberto"], 0)

    def test_devolucao_parcial_da_primeira_linha_leva_os_extras_mesmo_sobrando_outro_equipamento(self):
        # frete/desconto ficam "atrelados" à 1ª linha do contrato (a Serra): saem junto com a devolução dela,
        # sem esperar o resto — a linha bate com a do "Valor contratado" (R$ 80 + 40 - 10 = R$ 110)
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        corpo = self._simular([primeiro], tipo="devolucao_parcial")  # a Roçadeira continua com o cliente
        (linha,) = corpo["itens"]
        self.assertEqual((linha["valor"], linha["total"]), (80.0, 110.0))
        self.assertEqual((linha["desconto"], linha["acrescimo"], linha["frete"]), (10.0, 0, 40.0))
        self.assertEqual(corpo["valor"], 110.0)

    def test_devolucao_parcial_so_da_segunda_linha_nao_leva_os_extras(self):
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        (linha,) = self._simular([segundo], tipo="devolucao_parcial")["itens"]  # a Serra continua com o cliente
        self.assertEqual((linha["valor"], linha["total"]), (100.0, 100.0))
        self.assertEqual((linha["desconto"], linha["acrescimo"], linha["frete"]), (0, 0, 0))

    def test_devolucao_parcial_que_devolve_tudo_leva_os_extras_como_a_total(self):
        # o contrato se encerra sozinho quando o saldo zera: uma Parcial que devolve tudo o fecha, e os
        # extras (frete 40, desconto 10) entram nela — senão sumiam do valor do contrato
        primeiro, segundo = self._item(self.serra, 80.0), self._item(self.beto, 100.0)
        corpo = self._simular([primeiro, segundo], tipo="devolucao_parcial")
        primeira, segunda = corpo["itens"]
        self.assertEqual((primeira["valor"], primeira["total"]), (80.0, 110.0))
        self.assertEqual((primeira["desconto"], primeira["frete"]), (10.0, 40.0))
        self.assertEqual((segunda["valor"], segunda["total"]), (100.0, 100.0))
        self.assertEqual(corpo["valor"], 210.0)

    def test_extras_que_se_anulam_aparecem_nas_colunas_mas_nao_mudam_o_total(self):
        self.conn.execute("UPDATE locacoes SET frete=10, desconto=10, acrescimo=0 WHERE id=?", (self.loc,))
        item = self._item(self.serra, 80.0)
        linha = self._simular([item])["itens"][0]
        self.assertEqual((linha["desconto"], linha["frete"]), (10.0, 10.0))
        self.assertEqual((linha["valor"], linha["total"]), (80.0, 80.0))

    def test_acrescimo_soma_e_desconto_subtrai(self):
        self.conn.execute("UPDATE locacoes SET frete=0, desconto=5, acrescimo=25 WHERE id=?", (self.loc,))
        item = self._item(self.serra, 80.0)
        linha = self._simular([item])["itens"][0]
        self.assertEqual((linha["valor"], linha["total"]), (80.0, 100.0))  # 80 + 25 − 5
        self.assertEqual((linha["desconto"], linha["acrescimo"], linha["frete"]), (5.0, 25.0, 0))


if __name__ == "__main__":
    unittest.main()
