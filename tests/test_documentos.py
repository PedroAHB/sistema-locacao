"""Testes dos documentos gerenciais: faturamento por mês e por equipamento (app/faturamento.py) e a
inadimplência com contrato, telefone e WhatsApp (app/routers/relatorios.py: linhas_inadimplencia). Roda sobre
um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Regras: faturado = o que foi cobrado nas devoluções (na data da devolução), sem cortesia/não aplicável e sem os
contratos migrados; recebido = entradas do caixa; a inadimplência usa o saldo e o vencimento atual da conta.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.faturamento import faturamento_por_equipamento, faturamento_por_mes, ratear, rotulo_do_mes
from app.routers.relatorios import linhas_inadimplencia
from app.utils import acompanhar_vencimento, recalcular_valor_total_contrato, salvar_telefone, telefones_do_cliente


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestRatear(unittest.TestCase):
    def test_divide_sem_perder_nem_criar_centavo(self):
        for total, pesos in ((100.0, [1, 1, 1]), (0.10, [1, 1, 1]), (99.99, [3, 3, 4]), (10.0, [0.01, 0.02])):
            partes = ratear(total, pesos)
            self.assertEqual(round(sum(partes) * 100), round(total * 100), (total, pesos, partes))

    def test_proporcional_aos_pesos(self):
        self.assertEqual(ratear(300.0, [100.0, 200.0]), [100.0, 200.0])
        self.assertEqual(ratear(90.0, [1, 2]), [30.0, 60.0])

    def test_sem_peso_divide_por_igual(self):
        self.assertEqual(ratear(10.0, [0, 0]), [5.0, 5.0])
        self.assertEqual(ratear(10.0, [None, None]), [5.0, 5.0])

    def test_o_centavo_que_sobra_vai_para_o_maior_resto(self):
        self.assertEqual(ratear(0.10, [1, 1, 1]), [0.04, 0.03, 0.03])

    def test_lista_vazia(self):
        self.assertEqual(ratear(10.0, []), [])

    def test_rotulo_do_mes(self):
        self.assertEqual(rotulo_do_mes("2026-08"), "Agosto/2026")
        self.assertEqual(rotulo_do_mes("2026-12"), "Dezembro/2026")


class BaseFaturamento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.bet = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira', 'Construção', 'locacao')").lastrowid
        self.and_ = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Cavaletes', 'Cavaletes', 'locacao')").lastrowid
        self._n = 0

    def _contrato(self, status_fin="pendente", origem="sistema"):
        self._n += 1
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, ?, 'aberto', ?, '2026-08-01', '2026-08-01 08:00', '2026-12-01 10:00', 1000, 1000)""",
            (self.cli, f"C-{self._n}", origem, status_fin)).lastrowid
        return loc

    def _item(self, loc, equip, qtd=1):
        return self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, 'item', ?, 0)",
            (loc, equip, qtd)).lastrowid

    def _devolucao(self, loc, data, movs, tipo="devolucao_parcial", valor_manual=None, valor_pago=None):
        """movs: [(item, quantidade, valor_calculado)]"""
        self._n += 1
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_manual, valor_pago) VALUES (?, ?, ?, ?, ?, ?)",
            (loc, tipo, f"R-{self._n}", data, valor_manual, valor_pago)).lastrowid
        for item, qtd, valor in movs:
            self.conn.execute(
                "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, ?, ?)",
                (rel, item, qtd, valor))
        return rel


class TestFaturamentoPorMes(BaseFaturamento):
    def test_agrupa_pela_data_da_devolucao_e_mostra_o_mais_recente_primeiro(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 120.0)])
        self._devolucao(loc, "2026-08-25 10:00", [(item, 1, 80.5)])
        self._devolucao(loc, "2026-09-02 10:00", [(item, 1, 200.0)], tipo="devolucao_total")
        meses = faturamento_por_mes(self.conn)
        self.assertEqual([(m["mes"], m["devolucoes"], m["contratos"], m["faturado"]) for m in meses],
                         [("2026-09", 1, 1, 200.0), ("2026-08", 2, 1, 200.5)])
        self.assertEqual(meses[1]["rotulo"], "Agosto/2026")

    def test_remessa_e_troca_nao_faturam(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, None)], tipo="remessa")
        self._devolucao(loc, "2026-08-11 10:00", [(item, 1, None)], tipo="troca_parcial")
        self.assertEqual(faturamento_por_mes(self.conn), [])

    def test_cortesia_nao_aplicavel_e_migrados_ficam_de_fora(self):
        for status_fin, origem in (("cortesia", "sistema"), ("nao_aplicavel", "sistema"), ("pago", "migrado")):
            loc = self._contrato(status_fin, origem)
            item = self._item(loc, self.bet)
            self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 100.0)])
        self.assertEqual(faturamento_por_mes(self.conn), [])

    def test_nao_recebido_conta_como_faturado(self):
        loc = self._contrato("nao_recebido")
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 100.0)])
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 100.0)

    def test_valor_manual_do_relatorio_vale_no_lugar_do_calculado(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 100.0)], valor_manual=150.0)
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 150.0)

    def test_recebido_e_o_caixa_do_mes_inclusive_pagamento_de_relatorio_e_lancamento_avulso(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 100.0)], valor_pago=60.0)
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 25.5, '2026-08-20', 'Outros')")
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('saida', 999, '2026-08-21', 'Despesa')")
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 40, '2026-10-05', 'Outros')")
        meses = {m["mes"]: m for m in faturamento_por_mes(self.conn)}
        self.assertEqual((meses["2026-08"]["faturado"], meses["2026-08"]["recebido"]), (100.0, 85.5))
        self.assertEqual((meses["2026-10"]["faturado"], meses["2026-10"]["recebido"], meses["2026-10"]["devolucoes"]), (0.0, 40.0, 0))

    def test_filtro_de_periodo(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-07-31 23:00", [(item, 1, 10.0)])
        self._devolucao(loc, "2026-08-01 08:00", [(item, 1, 20.0)])
        self._devolucao(loc, "2026-08-31 18:00", [(item, 1, 30.0)])
        self._devolucao(loc, "2026-09-01 08:00", [(item, 1, 40.0)])
        meses = faturamento_por_mes(self.conn, "2026-08-01", "2026-08-31")
        self.assertEqual([(m["mes"], m["faturado"]) for m in meses], [("2026-08", 50.0)])

    def test_soma_em_centavos_sem_erro_de_decimal(self):
        loc = self._contrato()
        item = self._item(loc, self.bet)
        for _ in range(10):
            self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 0.10)])
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 1.0)


class TestFaturamentoPorEquipamento(BaseFaturamento):
    def test_agrupa_por_equipamento_com_contratos_pecas_e_percentual(self):
        c1, c2 = self._contrato(), self._contrato()
        b1, a1, b2 = self._item(c1, self.bet), self._item(c1, self.and_, 40), self._item(c2, self.bet)
        self._devolucao(c1, "2026-08-10 10:00", [(b1, 1, 250.0), (a1, 40, 200.0)], tipo="devolucao_total")
        self._devolucao(c2, "2026-08-12 10:00", [(b2, 2, 350.0)])
        linhas = faturamento_por_equipamento(self.conn)
        self.assertEqual([(l["nome"], l["contratos"], l["pecas"], l["faturado"]) for l in linhas],
                         [("Roçadeira", 2, 3, 600.0), ("Cavaletes", 1, 40, 200.0)])
        self.assertEqual([l["percentual"] for l in linhas], [75.0, 25.0])
        self.assertEqual(linhas[0]["categoria"], "Construção")

    def test_o_total_por_equipamento_bate_com_o_do_mes_mesmo_com_valor_manual(self):
        loc = self._contrato()
        b, a = self._item(loc, self.bet), self._item(loc, self.and_, 10)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 100.0), (a, 10, 200.0)], valor_manual=333.0)
        por_equip = faturamento_por_equipamento(self.conn)
        self.assertEqual(round(sum(l["faturado"] for l in por_equip), 2), 333.0)
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 333.0)
        # cada máquina fica com o valor que o sistema calculou para ela; a diferença do valor digitado à mão vai numa linha à parte
        self.assertEqual({l["nome"]: l["faturado"] for l in por_equip}, {"Roçadeira": 100.0, "Cavaletes": 200.0, "Ajustes de valor digitados à mão": 33.0})
        self.assertEqual([l["tipo"] for l in por_equip], ["equipamento", "equipamento", "ajuste"])

    def test_valor_digitado_a_menos_vira_ajuste_negativo_e_o_total_continua_batendo(self):
        loc = self._contrato()
        b = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 100.0)], valor_manual=80.0)
        por_equip = {l["nome"]: l["faturado"] for l in faturamento_por_equipamento(self.conn)}
        self.assertEqual(por_equip, {"Roçadeira": 100.0, "Ajustes de valor digitados à mão": -20.0})
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 80.0)

    def _contrato_com_extras(self, frete=0, acrescimo=0, desconto=0, acessorios=0):
        loc = self._contrato()
        self.conn.execute("UPDATE locacoes SET frete=?, acrescimo=?, desconto=?, acessorios=? WHERE id=?", (frete, acrescimo, desconto, acessorios, loc))
        return loc

    def _acessorio(self, loc, nome, valor, quantidade=1):
        equip = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES (?, 'Consumíveis (venda)', 'venda')", (nome,)).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total) VALUES (?, ?, ?, ?, ?, ?)",
            (loc, equip, nome, quantidade, valor / quantidade, valor))
        return equip

    def test_frete_acrescimo_e_desconto_nao_entram_no_valor_da_maquina(self):
        loc = self._contrato_com_extras(frete=100, acrescimo=10, desconto=20)         # +90 por cima das máquinas
        b, a = self._item(loc, self.bet), self._item(loc, self.and_, 10)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 190.0), (a, 10, 200.0)], tipo="devolucao_total")      # o 1º item leva os extras: 100 da máquina + 90
        por_equip = faturamento_por_equipamento(self.conn)
        self.assertEqual([(l["nome"], l["tipo"], l["faturado"]) for l in por_equip],
                         [("Cavaletes", "equipamento", 200.0), ("Roçadeira", "equipamento", 100.0), ("Frete, acréscimos e descontos dos contratos", "frete", 90.0)])
        self.assertEqual(por_equip[-1]["contratos"], 1)
        self.assertIsNone(por_equip[-1]["pecas"])
        self.assertEqual(round(sum(l["faturado"] for l in por_equip), 2), faturamento_por_mes(self.conn)[0]["faturado"])      # 390: bate com o mês
        self.assertEqual(round(sum(l["percentual"] for l in por_equip), 1), 100.0)

    def test_frete_entra_uma_vez_so_mesmo_com_varias_devolucoes(self):
        loc = self._contrato_com_extras(frete=50)
        b = self._item(loc, self.bet, 2)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 150.0)])                       # 100 da máquina + 50 de frete
        self._devolucao(loc, "2026-08-20 10:00", [(b, 1, 100.0)], tipo="devolucao_total")
        por_equip = {l["nome"]: l for l in faturamento_por_equipamento(self.conn)}
        self.assertEqual((por_equip["Roçadeira"]["faturado"], por_equip["Roçadeira"]["pecas"]), (200.0, 2))
        self.assertEqual(por_equip["Frete, acréscimos e descontos dos contratos"]["faturado"], 50.0)

    def test_cada_acessorio_tem_a_sua_linha_com_categoria_acessorios(self):
        loc = self._contrato_com_extras(acessorios=60)
        b = self._item(loc, self.bet)
        self._acessorio(loc, "Broca 10", 40.0, 2)
        self._acessorio(loc, "Ponteira", 20.0)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 160.0)], tipo="devolucao_total")
        linhas = faturamento_por_equipamento(self.conn)
        self.assertEqual([(l["nome"], l["tipo"], l["categoria"], l["faturado"], l["pecas"]) for l in linhas],
                         [("Roçadeira", "equipamento", "Construção", 100.0, 1), ("Broca 10", "acessorio", "Acessórios", 40.0, None), ("Ponteira", "acessorio", "Acessórios", 20.0, None)])
        self.assertEqual(round(sum(l["faturado"] for l in linhas), 2), 160.0)

    def test_acessorios_que_nao_batem_com_o_total_do_contrato_viram_uma_linha_sem_detalhe(self):
        loc = self._contrato_com_extras(acessorios=70)
        b = self._item(loc, self.bet)
        self._acessorio(loc, "Broca 10", 60.0)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 170.0)], tipo="devolucao_total")
        linhas = {l["nome"]: l["faturado"] for l in faturamento_por_equipamento(self.conn)}
        self.assertEqual(linhas, {"Roçadeira": 100.0, "Broca 10": 60.0, "Acessórios sem detalhe": 10.0})

    def test_tudo_junto_frete_acessorio_e_valor_digitado_soma_o_valor_da_devolucao(self):
        loc = self._contrato_com_extras(frete=30, acessorios=60)
        b = self._item(loc, self.bet)
        self._acessorio(loc, "Broca 10", 60.0)
        self._devolucao(loc, "2026-08-10 10:00", [(b, 1, 190.0)], tipo="devolucao_total", valor_manual=250.0)        # automático 190 (100 + 30 + 60); digitado 250
        linhas = {l["nome"]: l["faturado"] for l in faturamento_por_equipamento(self.conn)}
        self.assertEqual(linhas, {"Roçadeira": 100.0, "Broca 10": 60.0, "Frete, acréscimos e descontos dos contratos": 30.0, "Ajustes de valor digitados à mão": 60.0})
        self.assertEqual(round(sum(linhas.values()), 2), 250.0)
        self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 250.0)

    def test_periodo_e_exclusoes_valem_tambem_por_equipamento(self):
        loc = self._contrato("cortesia")
        item = self._item(loc, self.bet)
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 100.0)])
        ok_loc = self._contrato()
        ok_item = self._item(ok_loc, self.and_)
        self._devolucao(ok_loc, "2026-09-10 10:00", [(ok_item, 1, 50.0)])
        self.assertEqual([l["nome"] for l in faturamento_por_equipamento(self.conn)], ["Cavaletes"])
        self.assertEqual(faturamento_por_equipamento(self.conn, "2026-10-01", ""), [])

    def test_item_sem_equipamento_no_catalogo(self):
        loc = self._contrato()
        item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, NULL, 'Peça avulsa', 1, 0)", (loc,)).lastrowid
        self._devolucao(loc, "2026-08-10 10:00", [(item, 1, 30.0)])
        (linha,) = faturamento_por_equipamento(self.conn)
        self.assertEqual((linha["nome"], linha["faturado"]), ("Sem equipamento no catálogo", 30.0))


class TestInadimplencia(unittest.TestCase):
    HOJE = "2026-09-21"

    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        self.cli2 = self.conn.execute("INSERT INTO clientes (nome) VALUES ('José Obras')").lastrowid
        salvar_telefone(self.conn, self.cli, "(11) 99999-4321", "Maria")
        salvar_telefone(self.conn, self.cli, "(11) 3333-4444")
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-08-01', '2026-08-01 08:00', '2026-09-10 10:00', 500, 500)""",
            (self.cli,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 500)", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)

    def test_traz_contrato_saldo_telefones_e_whatsapp(self):
        (l,) = linhas_inadimplencia(self.conn, self.HOJE)
        self.assertEqual((l["cliente"], l["contrato"], l["contrato_id"], l["saldo"], l["dias_atraso"]), ("Maria Construções", "90111", self.loc, 500.0, 11))
        self.assertEqual([t["texto"] for t in l["telefones"]], ["(11) 99999-4321 (Maria)", "(11) 3333-4444"])
        self.assertEqual(l["telefones"][0]["whatsapp"], "https://wa.me/5511999994321")
        self.assertIsNone(l["telefones"][1]["whatsapp"])  # telefone fixo não tem WhatsApp

    def test_mostra_o_saldo_e_nao_o_valor_cheio(self):
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-08-02 10:00', 150)", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        (l,) = linhas_inadimplencia(self.conn, self.HOJE)
        self.assertEqual(l["saldo"], 350.0)

    def test_renovar_o_contrato_tira_da_lista_porque_o_vencimento_acompanha(self):
        self.assertEqual(len(linhas_inadimplencia(self.conn, self.HOJE)), 1)
        acompanhar_vencimento(self.conn, self.loc, "2026-09-10 10:00", "2026-10-10 10:00")  # renovação de 1 mês
        self.assertEqual(linhas_inadimplencia(self.conn, self.HOJE), [])

    def test_conta_paga_cancelada_ou_a_vencer_nao_entra(self):
        self.conn.execute("UPDATE contas_receber SET status='pago', valor_pago=valor")
        self.assertEqual(linhas_inadimplencia(self.conn, self.HOJE), [])
        self.conn.execute("UPDATE contas_receber SET status='aberto', valor_pago=0, vencimento='2026-09-21'")
        self.assertEqual(linhas_inadimplencia(self.conn, self.HOJE), [])  # vence hoje: ainda não venceu
        self.conn.execute("UPDATE contas_receber SET status='cancelado', vencimento='2026-09-01'")
        self.assertEqual(linhas_inadimplencia(self.conn, self.HOJE), [])

    def test_varias_contas_do_mesmo_contrato_aparecem_separadas(self):
        self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, vencimento, status) VALUES (?, ?, 0, 'Contrato 90111 — parcela', 100, '2026-09-01', 'aberto')",
            (self.cli, self.loc))
        linhas = linhas_inadimplencia(self.conn, self.HOJE)
        self.assertEqual(len(linhas), 2)
        self.assertEqual(linhas[0]["descricao"], "Contrato 90111 — parcela")  # a mais atrasada primeiro (20 dias)

    def test_conta_avulsa_sem_contrato_e_cliente_sem_telefone(self):
        self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Aluguel avulso', 80, '2026-09-15', 'aberto')", (self.cli2,))
        linhas = {l["cliente"]: l for l in linhas_inadimplencia(self.conn, self.HOJE)}
        self.assertEqual((linhas["José Obras"]["contrato"], linhas["José Obras"]["contrato_id"], linhas["José Obras"]["telefones"]), (None, None, []))

    def test_ordena_pelos_mais_atrasados_e_depois_pelo_maior_saldo(self):
        self.conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'a', 900, '2026-09-10', 'aberto')", (self.cli2,))
        self.conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'b', 10, '2026-08-01', 'aberto')", (self.cli2,))
        ordem = [(l["descricao"], l["dias_atraso"]) for l in linhas_inadimplencia(self.conn, self.HOJE)]
        self.assertEqual(ordem, [("b", 51), ("a", 11), ("Contrato 90111", 11)])

    def test_telefones_do_cliente_sem_cadastro(self):
        self.assertEqual(telefones_do_cliente(self.conn, self.cli2), [])


if __name__ == "__main__":
    unittest.main()
