"""Testes: o DESCONTO do contrato fica limitado ao que o contrato cobra (COR-12 da revisão geral das telas de 10/11/2026).

O defeito: frete, acréscimo, desconto e acessórios entram inteiros, uma vez só, na primeira devolução cobrada que traz o 1º item do contrato. Quando essa devolução cobrava menos que
o desconto (o 1º item é cortesia, ou é barato e voltou cedo), o valor da movimentação ficava NEGATIVO: o banco recusava (valor negativo) e a tela dizia só "Não foi possível
gravar: já existe um registro com esses dados". O contrato nunca mais podia ser devolvido.

A regra decidida pelo dono (10/11/2026): o desconto fica limitado ao que o contrato cobra. Nenhuma devolução cobra menos que zero: o que o desconto não coube na devolução que o leva é
abatido nas devoluções seguintes (e, não havendo, nas anteriores), até acabar o desconto ou acabar o que o contrato cobra. Assim o cliente tem o desconto combinado inteiro sempre que o
contrato cobra o bastante, e nunca recebe dinheiro de volta por desconto. O que a tela mostra (prévia) e o faturamento por equipamento seguem a mesma conta.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_desconto_limitado_ao_que_o_contrato_cobra
"""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app import faturamento
from app.utils.cobranca import _cobranca_do_nao_devolvido, calcular_valores_devolucoes
from tests.ajuda_servidor import BaseComServidor


class TestDescontoLimitadoAoQueOContratoCobra(BaseComServidor):
    def _pecas(self):
        """Peças baratas (preço por peça por dia): 2 peças por uma semana custam R$ 28,00."""
        return self._equipamento(diaria=5.0, semana=2.0, quinzena=1.0, mes=0.5)

    def _maquina(self):
        return self._equipamento(tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)

    def _contrato(self, itens, desconto, frete, termino="2026-09-08T08:00"):
        r, loc = self._gerar(self._cliente(), itens, inicio="2026-09-01T08:00", termino=termino, desconto=str(desconto), frete=str(frete), confirmar_desconto="1")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)

    def _valores(self, loc):
        """O valor gravado em cada movimentação do contrato, na ordem em que foram gravadas."""
        return [r[0] for r in self._sql("SELECT rm.valor_calculado FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id=rm.relatorio_id WHERE r.locacao_id=? ORDER BY rm.id", loc)]

    def _previa(self, loc, tipo, data_hora, movimentos):
        consulta = [("tipo", tipo), ("data_hora", data_hora)] + [x for item, qtd in movimentos for x in (("locacao_item_id", item), ("quantidade", qtd), ("periodo", ""))]
        return json.loads(self._pedido("GET", f"/locacoes/{loc}/relatorio/simular?{urlencode(consulta)}").corpo)

    def _devolver(self, loc, tipo, data_hora, movimentos):
        r = self._relatorio(loc, tipo, f"R-{self._n()}", data_hora, [(item, qtd, "") for item, qtd in movimentos])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)

    def _custo_sem_extras(self, itens, devolucao):
        """O que a devolução custa SEM frete nem desconto: o mesmo contrato, mesmo dia, sem os dois (a régua para o que o desconto muda)."""
        loc, ids = self._contrato(itens, desconto=0, frete=0)
        previa = self._previa(loc, *devolucao(ids))
        return [linha["total"] for linha in previa["itens"]]

    # ---------------------------------------------------------------------------------- o 1º item é cortesia
    def test_contrato_cujo_primeiro_item_e_cortesia_com_desconto_maior_que_o_frete_pode_ser_devolvido(self):
        cortesia, pago = self._equipamento(diaria=0.0, semana=0.0, quinzena=0.0, mes=0.0), self._pecas()
        base = self._custo_sem_extras([(cortesia, 20, "semana"), (pago, 8, "semana")],
                                      lambda ids: ("devolucao_total", "2026-09-08T08:00", [(ids[0], 20), (ids[1], 8)]))
        self.assertEqual(base[0], 0.0)
        custo_pago = base[1]
        loc, (i_cortesia, i_pago) = self._contrato([(cortesia, 20, "semana"), (pago, 8, "semana")], desconto=50, frete=30)
        self._devolver(loc, "devolucao_total", "2026-09-08T08:00", [(i_cortesia, 20), (i_pago, 8)])
        self.assertEqual(self._valores(loc), [0.0, round(custo_pago - 20.0, 2)])        # a cortesia não cobra nada; os R$ 20,00 de desconto que não couberam abateram o item pago
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")
        self.assertEqual(round(sum(self._valores(loc)), 2), round(custo_pago + 30 - 50, 2))   # o desconto inteiro valeu: o cliente paga o combinado

    # ---------------------------------------------------------------------------------- o 1º item é barato e volta cedo
    def test_o_desconto_que_nao_coube_na_primeira_devolucao_abate_a_devolucao_seguinte(self):
        pecas, maquina = self._pecas(), self._maquina()
        loc, (i_pecas, i_maquina) = self._contrato([(pecas, 2, "semana"), (maquina, 1, "semana")], desconto=100, frete=30)
        previa = self._previa(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])
        a = previa["itens"][0]["valor"]                                                  # as 2 peças por 1 dia
        self.assertLess(a + 30, 100)                                                      # frete + peças < desconto: sem a regra daria negativo
        self._devolver(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])
        self.assertEqual(self._valores(loc), [0.0])                                       # fica em zero, não negativo
        self._devolver(loc, "devolucao_total", "2026-09-08T08:00", [(i_maquina, 1)])
        self.assertEqual(self._valores(loc), [0.0, round(230.0 - (100 - 30 - a), 2)])     # a máquina abate os R$ 70,00 − a que sobraram do desconto
        self.assertEqual(round(sum(self._valores(loc)), 2), round(a + 230 + 30 - 100, 2))

    def test_o_desconto_que_sobra_tambem_vai_para_tras_quando_nao_ha_devolucao_depois(self):
        # o 1º item sai por último e custa pouco: o desconto que não coube nele abate a devolução de antes
        pecas, maquina = self._pecas(), self._maquina()
        loc, (i_pecas, i_maquina) = self._contrato([(pecas, 2, "semana"), (maquina, 1, "semana")], desconto=100, frete=30)
        self._devolver(loc, "devolucao_parcial", "2026-09-08T08:00", [(i_maquina, 1)])
        self.assertEqual(self._valores(loc), [230.0])                                     # ainda sem o 1º item: nada de frete nem desconto
        custo_pecas = self._previa(loc, "devolucao_total", "2026-09-08T09:00", [(i_pecas, 2)])["itens"][0]["valor"]
        self._devolver(loc, "devolucao_total", "2026-09-08T09:00", [(i_pecas, 2)])
        valores = self._valores(loc)
        self.assertTrue(all(v >= 0 for v in valores), valores)
        self.assertEqual(valores[1], 0.0)
        self.assertEqual(round(sum(valores), 2), round(custo_pecas + 230 + 30 - 100, 2))   # o desconto inteiro valeu: o que não coube nas peças abateu a máquina

    def test_desconto_que_cabe_inteiro_na_primeira_devolucao_nao_muda(self):
        maquina, pecas = self._maquina(), self._pecas()
        loc, (i_maquina, i_pecas) = self._contrato([(maquina, 1, "semana"), (pecas, 2, "semana")], desconto=50, frete=30)
        self._devolver(loc, "devolucao_parcial", "2026-09-08T08:00", [(i_maquina, 1)])
        self.assertEqual(self._valores(loc), [210.0])                                     # 230 + 30 − 50, como sempre
        conn = database_mod.get_connection()
        try:
            resultado = calcular_valores_devolucoes(conn, loc)
        finally:
            conn.close()
        self.assertEqual((resultado["desconto_repassado"], resultado["desconto_sem_onde_abater"]), ({}, 0.0))

    # ---------------------------------------------------------------------------------- o que a tela mostra
    def test_a_previa_da_tela_mostra_colunas_que_fecham_com_o_total(self):
        pecas, maquina = self._pecas(), self._maquina()
        loc, (i_pecas, i_maquina) = self._contrato([(pecas, 2, "semana"), (maquina, 1, "semana")], desconto=100, frete=30)
        item = self._previa(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])["itens"][0]
        a = item["valor"]
        self.assertEqual((item["frete"], item["desconto"], item["total"]), (30.0, round(a + 30, 2), 0.0))      # o desconto mostrado é só o que coube
        self._devolver(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])
        previa = self._previa(loc, "devolucao_total", "2026-09-08T08:00", [(i_maquina, 1)])
        item = previa["itens"][0]
        self.assertEqual((item["valor"], item["frete"], item["desconto"], item["total"]), (230.0, 0.0, round(70 - a, 2), round(230 - (70 - a), 2)))   # o resto do desconto aparece na devolução que o abate
        for linha in previa["itens"]:
            self.assertEqual(round(linha["valor"] + linha["acrescimo"] + linha["frete"] + linha["acessorios"] - linha["desconto"], 2), linha["total"])

    def test_o_faturamento_por_equipamento_nao_inventa_receita_na_cortesia(self):
        cortesia, pago = self._equipamento(diaria=0.0, semana=0.0, quinzena=0.0, mes=0.0), self._pecas()
        loc, (i_cortesia, i_pago) = self._contrato([(cortesia, 20, "semana"), (pago, 8, "semana")], desconto=50, frete=30)
        custo_pago = self._previa(loc, "devolucao_total", "2026-09-08T08:00", [(i_cortesia, 20), (i_pago, 8)])["itens"][1]["valor"]
        self._devolver(loc, "devolucao_total", "2026-09-08T08:00", [(i_cortesia, 20), (i_pago, 8)])
        conn = database_mod.get_connection()
        try:
            devolucoes = [d for d in faturamento._devolucoes_cobradas(conn) if d["locacao_id"] == loc]
        finally:
            conn.close()
        self.assertEqual(len(devolucoes), 1)
        d = devolucoes[0]
        por_item = {m["locacao_item_id"]: m["valor_maquina"] for m in d["movimentos"]}
        self.assertEqual(por_item, {i_cortesia: 0.0, i_pago: custo_pago})                # a máquina vale o que o preço dela diz, sem desconto nem frete dentro
        soma = round(sum(por_item.values()) + d["frete"] + sum(a["valor"] for a in d["acessorios"]) + d["troca"] + d["ajuste"], 2)
        self.assertEqual(soma, d["valor"])                                              # máquinas + frete/desconto + acessórios + troca + ajuste = o valor da devolução
        self.assertEqual(d["frete"], -20.0)                                             # frete 30 − desconto 50: o desconto valeu inteiro

    # ---------------------------------------------------------------------------------- Não devolvido
    def test_nao_devolvido_com_desconto_que_sobrou_abate_o_equipamento_que_ficou(self):
        pecas, maquina = self._pecas(), self._maquina()
        loc, (i_pecas, i_maquina) = self._contrato([(pecas, 2, "semana"), (maquina, 1, "semana")], desconto=100, frete=30)
        a = self._previa(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])["itens"][0]["valor"]
        self._devolver(loc, "devolucao_parcial", "2026-09-02T08:00", [(i_pecas, 2)])
        r = self._pedido("POST", f"/locacoes/{loc}/nao-devolvido", {})
        self.assertEqual(r.tipo, "success", r.msg)
        conn = database_mod.get_connection()
        try:
            nd = calcular_valores_devolucoes(conn, loc)["nao_devolvido"]
        finally:
            conn.close()
        sobra = round(70 - a, 2)
        cobrado_da_maquina = nd["por_item"][i_maquina]["valor"]
        self.assertGreater(cobrado_da_maquina, sobra)
        self.assertEqual(nd["basicos"], -sobra)                                          # o desconto que não coube na devolução das peças abate o que ficou com o cliente
        self.assertEqual(nd["total"], round(cobrado_da_maquina - sobra, 2))

    def test_nao_devolvido_que_leva_os_extras_nao_fica_abaixo_de_zero(self):
        # contrato sem nenhuma devolução cobrada: o desconto fica limitado ao que o equipamento que ficou custa
        precos = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 120.0, "preco_semana": 230.0, "preco_quinzena": 290.0, "preco_mes": 370.0}
        contrato = {"origem": "sistema", "status_operacional": "encerrado", "encerramento_automatico": 0, "data_devolucao_real": "2026-09-02 08:00"}
        filas = {1: [{"origem": "original", "restante": 1, "inicio": "2026-09-01 08:00", "precos": precos}]}
        nd = _cobranca_do_nao_devolvido(contrato, filas, {}, None, -300.0, 0.0, -300.0)
        self.assertEqual(nd["por_item"][1]["valor"], 120.0)                              # 1 dia
        self.assertEqual((nd["total"], nd["extras"], nd["basicos"]), (0.0, -120.0, -120.0))


if __name__ == "__main__":
    unittest.main()
