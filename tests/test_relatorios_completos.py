"""Testes dos relatórios de Documentos corrigidos e completados (08/10/2026).

- app/relatorios_dados.py (banco em memória, a partir de app/schema.sql): contratos antigos em aberto, contratos antigos não devolvidos, equipamentos em campo, devoluções vencidas,
  vendas de acessórios e contas a pagar (vencidas e a vencer);
- as telas (servidor de teste): Clientes com filtro de situação e restrição; Contratos por período com filtros de cliente, situação e pagamento e com totais; Inadimplência com a seção dos
  contratos antigos; as quatro telas novas, a lista vazia com mensagem que explica, e os mesmos relatórios em CSV, Excel e PDF (seções como abas e tabelas).

Rodar com:
    python -m unittest tests.test_relatorios_completos
"""
import io
import re
import sqlite3
import sys
import unittest
from datetime import date, datetime, timedelta
from itertools import count
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from app import exportacao, relatorios_dados
from app.relatorios_dados import cliente_combina_com_a_busca, sem_acento
from app.database import SCHEMA_PATH
from app.exportacao import Secao, Tabela, gerar_pdf, gerar_xlsx, texto_do_vazio
from app.utils import salvar_telefone
from tests.ajuda_servidor import BaseComServidor
from tests.test_exportacao_dos_relatorios import abrir_xlsx, textos_do_pdf

_n = count(1)
HOJE = date(2026, 10, 8)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class BancoEmMemoria(unittest.TestCase):
    """Ajudantes para montar contratos, itens e devoluções direto no banco (nada passa pelas telas)."""

    def setUp(self):
        self.conn = _conn()
        self.addCleanup(self.conn.close)
        self.ana = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Ana Obras')").lastrowid
        self.bruno = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Bruno Reformas')").lastrowid
        salvar_telefone(self.conn, self.ana, "(11) 99999-4321")
        self.roçadeira = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira', 'Construção', 'locacao')").lastrowid
        self.cavalete = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Cavalete', 'Cavaletes', 'locacao')").lastrowid

    def contrato(self, cliente, origem="sistema", pagamento="pendente", operacional="aberto", inicio="2020-01-01 08:00", prazo="2099-01-01 10:00", evento="2020-01-01",
                 nao_devolvido=0):
        n = next(_n)
        numero = ("numero_contrato", f"S{n}") if origem == "sistema" else ("numero_original", f"Contrato {n}")
        return self.conn.execute(
            f"""INSERT INTO locacoes (cliente_id, {numero[0]}, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista,
                                      valor_total, valor_original, equipamento_nao_devolvido)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)""",
            (cliente, numero[1], origem, operacional, pagamento, evento, inicio, prazo, nao_devolvido)).lastrowid

    def item(self, loc, equipamento, quantidade, descricao="item"):
        return self.conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, ?, ?, 0)",
                                 (loc, equipamento, descricao, quantidade)).lastrowid

    def relatorio(self, loc, tipo, data, movimentos, valor=0.0):
        """Um relatório do contrato com as movimentações [(item, quantidade)]; devolve o id."""
        rel = self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)", (loc, tipo, f"R{next(_n)}", data)).lastrowid
        for item, quantidade in movimentos:
            self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, ?, ?)", (rel, item, quantidade, valor))
        return rel

    def acessorio(self, loc, nome, quantidade, valor_total, relatorio=None):
        equip = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES (?, 'Consumíveis (venda)', 'venda')", (nome,)).lastrowid
        self.conn.execute("INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total, relatorio_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (loc, equip, nome, quantidade, valor_total / quantidade, valor_total, relatorio))
        return equip


class TestContratosAntigos(BancoEmMemoria):
    def test_so_migrados_com_pagamento_em_aberto_dos_mais_recentes_para_os_mais_antigos(self):
        self.contrato(self.ana, "migrado", "pago", "encerrado", evento="2020-01-01")
        c_naorecebido = self.contrato(self.ana, "migrado", "nao_recebido", "encerrado", evento="2019-05-01")
        c_pendente = self.contrato(self.bruno, "migrado", "pendente", "encerrado", evento="2021-03-01")
        c_parcial = self.contrato(self.bruno, "migrado", "parcial", "encerrado", evento="2018-02-01")
        c_sem_data = self.contrato(self.ana, "migrado", "pendente", "encerrado", evento=None)
        self.contrato(self.ana, "migrado", "cortesia", "encerrado")
        self.contrato(self.ana, "sistema", "pendente")                                   # contrato do sistema: a conta a receber dele é que vale
        antigos = relatorios_dados.contratos_antigos_em_aberto(self.conn)
        self.assertEqual([a["contrato_id"] for a in antigos], [c_pendente, c_naorecebido, c_parcial, c_sem_data])
        self.assertEqual([a["status"] for a in antigos], ["pendente", "nao_recebido", "parcial", "pendente"])
        self.assertEqual(antigos[0]["cliente"], "Bruno Reformas")
        self.assertEqual([t["texto"] for t in antigos[1]["telefones"]], ["(11) 99999-4321"])
        self.assertEqual(antigos[1]["telefones"][0]["whatsapp"], "https://wa.me/5511999994321")
        self.assertEqual(antigos[0]["telefones"], [])

    def test_nao_devolvidos_so_os_migrados_marcados_com_os_itens_escritos_no_contrato(self):
        c = self.contrato(self.ana, "migrado", "pago", "encerrado", nao_devolvido=1, evento="2015-12-14")
        for i in range(8):
            self.item(c, None, 1, f"Peça {i}")
        self.item(c, self.roçadeira, 2)
        self.contrato(self.ana, "migrado", "pago", "encerrado", nao_devolvido=0)
        self.contrato(self.ana, "sistema", "pago", "encerrado", nao_devolvido=1)
        (antigo,) = relatorios_dados.contratos_antigos_nao_devolvidos(self.conn)
        self.assertEqual((antigo["contrato_id"], antigo["data"], antigo["cliente"]), (c, "2015-12-14", "Ana Obras"))
        self.assertTrue(antigo["itens"].startswith("1x Peça 0; 1x Peça 1"))
        self.assertTrue(antigo["itens"].endswith("e mais 3"))                             # 9 itens: 6 no texto e "e mais 3"
        self.assertEqual(len(antigo["telefones"]), 1)


class TestEquipamentosEmCampo(BancoEmMemoria):
    def setUp(self):
        super().setUp()
        # A: andamento, 3 roçadeiras e 10 cavaletes, 1 roçadeira já voltou. B: prazo vencido, 1 roçadeira. C: tudo devolvido. D: marcado como não devolvido à mão (o cavalete ficou com o cliente).
        self.a = self.contrato(self.ana, inicio="2020-01-01 08:00")
        self.a_bet, self.a_and = self.item(self.a, self.roçadeira, 3), self.item(self.a, self.cavalete, 10)
        self.relatorio(self.a, "devolucao_parcial", "2020-01-05 10:00", [(self.a_bet, 1)])
        self.b = self.contrato(self.bruno, inicio="2020-01-05 08:00", prazo="2020-02-01 10:00")
        self.item(self.b, self.roçadeira, 1)
        self.c = self.contrato(self.ana)
        c_item = self.item(self.c, self.roçadeira, 2)
        self.relatorio(self.c, "devolucao_total", "2020-01-03 10:00", [(c_item, 2)])
        self.d = self.contrato(self.bruno, operacional="encerrado")
        self.item(self.d, self.cavalete, 1)

    def test_detalhe_e_resumo_so_do_que_ainda_esta_com_o_cliente(self):
        detalhe, resumo = relatorios_dados.equipamentos_em_campo(self.conn, hoje=date(2020, 1, 11))
        self.assertEqual({(d["locacao_id"], d["equipamento"], d["quantidade"]) for d in detalhe},
                         {(self.a, "Roçadeira", 2), (self.a, "Cavalete", 10), (self.b, "Roçadeira", 1), (self.d, "Cavalete", 1)})
        self.assertEqual([(d["locacao_id"], d["dias_em_campo"]) for d in detalhe], [(self.a, 10), (self.a, 10), (self.d, 10), (self.b, 6)])          # a saída mais antiga primeiro
        self.assertEqual({d["locacao_id"]: d["situacao"] for d in detalhe}, {self.a: "devolvido_parcial", self.b: "pendente", self.d: "nao_devolvido"})   # o não devolvido também está com o cliente
        self.assertEqual([(r["equipamento"], r["pecas"], r["contratos"]) for r in resumo], [("Cavalete", 11, 2), ("Roçadeira", 3, 2)])
        a_bet = next(d for d in detalhe if d["locacao_id"] == self.a and d["equipamento"] == "Roçadeira")
        self.assertEqual((a_bet["saida"], a_bet["prazo"]), ("2020-01-01", "2099-01-01"))

    def test_sem_nada_em_campo_as_listas_vem_vazias(self):
        self.conn.execute("DELETE FROM locacoes")
        self.assertEqual(relatorios_dados.equipamentos_em_campo(self.conn), ([], []))

    def test_a_saida_e_a_da_peca_mais_antiga_que_ainda_esta_com_o_cliente(self):
        # o contrato levou 5 roçadeiras em 01/01; uma remessa levou mais 2 em 08/01. Enquanto nada volta, a mais antiga saiu em 01/01.
        c = self.contrato(self.ana, inicio="2020-01-01 08:00")
        bet = self.item(c, self.roçadeira, 5)
        self.relatorio(c, "remessa", "2020-01-08 09:00", [(bet, 2)])
        detalhe, _resumo = relatorios_dados.equipamentos_em_campo(self.conn, hoje=date(2020, 1, 11))
        do_contrato = [d for d in detalhe if d["locacao_id"] == c]
        self.assertEqual([(d["quantidade"], d["saida"], d["dias_em_campo"]) for d in do_contrato], [(7, "2020-01-01", 10)])
        # voltam 5 (as do contrato, as mais antigas primeiro): as 2 que sobram saíram na remessa, há 3 dias
        self.relatorio(c, "devolucao_parcial", "2020-01-09 10:00", [(bet, 5)])
        detalhe, _resumo = relatorios_dados.equipamentos_em_campo(self.conn, hoje=date(2020, 1, 11))
        do_contrato = [d for d in detalhe if d["locacao_id"] == c]
        self.assertEqual([(d["quantidade"], d["saida"], d["dias_em_campo"]) for d in do_contrato], [(2, "2020-01-08", 3)])


class TestDevolucoesVencidas(BancoEmMemoria):
    def test_prazo_vencido_com_equipamento_com_o_cliente_inclusive_devolucao_parcial(self):
        a = self.contrato(self.ana, prazo="2020-02-01 10:00")
        a_bet, a_and = self.item(a, self.roçadeira, 3), self.item(a, self.cavalete, 10)
        self.relatorio(a, "devolucao_parcial", "2020-01-05 10:00", [(a_bet, 1)])
        b = self.contrato(self.bruno, prazo="2020-02-20 10:00")
        self.item(b, self.roçadeira, 1)
        self.item(self.contrato(self.ana, prazo="2099-01-01 10:00"), self.roçadeira, 1)                       # dentro do prazo
        d = self.contrato(self.ana, prazo="2020-02-01 10:00")
        d_item = self.item(d, self.roçadeira, 1)
        self.relatorio(d, "devolucao_total", "2020-01-05 10:00", [(d_item, 1)])                               # tudo devolvido
        linhas = relatorios_dados.devolucoes_vencidas(self.conn, hoje=date(2020, 3, 2))
        self.assertEqual([(l["locacao_id"], l["situacao"], l["dias_atraso"], l["falta_voltar"]) for l in linhas],
                         [(a, "devolvido_parcial", 30, "2x Roçadeira; 10x Cavalete"), (b, "pendente", 11, "1x Roçadeira")])           # o mais atrasado primeiro
        self.assertEqual((linhas[0]["cliente"], linhas[0]["prazo"]), ("Ana Obras", "2020-02-01"))
        self.assertEqual(linhas[0]["telefones"][0]["whatsapp"], "https://wa.me/5511999994321")
        self.assertEqual(a_and, a_and)

    def test_contrato_do_sistema_marcado_como_nao_devolvido_continua_na_lista(self):
        # o equipamento ficou com o cliente de vez: o prazo vencido e a peça na rua não somem só porque alguém marcou o contrato como não devolvido
        n = self.contrato(self.bruno, operacional="encerrado", prazo="2020-02-10 10:00")
        self.item(n, self.cavalete, 4)
        (linha,) = relatorios_dados.devolucoes_vencidas(self.conn, hoje=date(2020, 3, 2))
        self.assertEqual((linha["locacao_id"], linha["situacao"], linha["dias_atraso"], linha["falta_voltar"]), (n, "nao_devolvido", 21, "4x Cavalete"))

    def test_contrato_migrado_nao_entra_aqui(self):
        self.contrato(self.ana, "migrado", "pago", "encerrado", prazo="2020-02-01 10:00", nao_devolvido=1)
        self.assertEqual(relatorios_dados.devolucoes_vencidas(self.conn, hoje=date(2020, 3, 2)), [])


class TestVendasDeAcessorios(BancoEmMemoria):
    def test_data_cobranca_resumo_e_periodo(self):
        c1 = self.contrato(self.ana, evento="2026-08-10")
        self.acessorio(c1, "Broca 10", 2, 90.0)
        self.relatorio(c1, "devolucao_total", "2026-08-20 10:00", [(self.item(c1, self.roçadeira, 1), 1)])         # já houve devolução cobrada depois da entrega
        c2 = self.contrato(self.bruno, evento="2026-09-05")
        self.acessorio(c2, "Broca 10", 1, 45.0)
        self.acessorio(c2, "Ponteira", 3, 30.0)                                                                  # nenhuma devolução ainda: a cobrar
        c3 = self.contrato(self.bruno, pagamento="cortesia", evento="2026-09-06")
        self.acessorio(c3, "Ponteira", 1, 10.0)
        remessa = self.relatorio(c2, "remessa", "2026-09-20 09:00", [(self.item(c2, self.cavalete, 1), 1)])
        self.acessorio(c2, "Martelete", 1, 200.0, relatorio=remessa)                                            # entregue na remessa de 20/09, não no dia do contrato
        vendas, resumo = relatorios_dados.vendas_de_acessorios(self.conn)
        self.assertEqual([(v["data"], v["acessorio"], v["quantidade"], v["valor"], v["cobranca"]) for v in vendas],
                         [("2026-09-20", "Martelete", 1, 200.0, "A cobrar"), ("2026-09-06", "Ponteira", 1, 10.0, "Sem cobrança"), ("2026-09-05", "Ponteira", 3, 30.0, "A cobrar"),
                          ("2026-09-05", "Broca 10", 1, 45.0, "A cobrar"), ("2026-08-10", "Broca 10", 2, 90.0, "Cobrado")])
        self.assertEqual([(r["acessorio"], r["quantidade"], r["valor"], r["vendas"]) for r in resumo],
                         [("Martelete", 1, 200.0, 1), ("Broca 10", 3, 135.0, 2), ("Ponteira", 4, 40.0, 2)])
        so_setembro, resumo_setembro = relatorios_dados.vendas_de_acessorios(self.conn, "2026-09-01", "2026-09-30")
        self.assertEqual(len(so_setembro), 4)
        self.assertNotIn("2026-08-10", [v["data"] for v in so_setembro])
        self.assertEqual(relatorios_dados.vendas_de_acessorios(self.conn, "2030-01-01", "2030-12-31"), ([], []))
        self.assertEqual(sum(r["valor"] for r in resumo_setembro), 285.0)

    def test_cobrado_quando_a_devolucao_que_leva_o_primeiro_item_ja_foi_lancada(self):
        c = self.contrato(self.ana, evento="2026-09-25")
        self.acessorio(c, "Broca 12", 1, 50.0)
        self.relatorio(c, "devolucao_parcial", "2026-09-25 18:00", [(self.item(c, self.roçadeira, 1), 1)])
        (venda,), _resumo = relatorios_dados.vendas_de_acessorios(self.conn)
        self.assertEqual((venda["data"], venda["cobranca"]), ("2026-09-25", "Cobrado"))

    def test_acessorio_entregue_depois_da_devolucao_que_o_leva_ja_esta_cobrado(self):
        # os extras saem UMA vez, na devolução do 1º item, mesmo que o acessório venha numa remessa depois dela: o valor daquela devolução sobe (o sistema avisa na remessa)
        c = self.contrato(self.ana, evento="2026-09-01")
        primeiro = self.item(c, self.roçadeira, 1)
        self.relatorio(c, "devolucao_parcial", "2026-09-10 10:00", [(primeiro, 1)])
        remessa = self.relatorio(c, "remessa", "2026-09-20 09:00", [(self.item(c, self.cavalete, 1), 1)])
        self.acessorio(c, "Broca 16", 1, 70.0, relatorio=remessa)
        (venda,), _resumo = relatorios_dados.vendas_de_acessorios(self.conn)
        self.assertEqual((venda["data"], venda["cobranca"]), ("2026-09-20", "Cobrado"))

    def test_a_cobrar_enquanto_o_primeiro_item_nao_voltou_mesmo_com_devolucao_de_outro_item(self):
        # o contrário: voltou outro item, mas os extras esperam o 1º item (ou o fechamento do contrato)
        c = self.contrato(self.ana, evento="2026-09-01")
        primeiro, segundo = self.item(c, self.roçadeira, 1), self.item(c, self.cavalete, 1)
        self.acessorio(c, "Broca 18", 1, 80.0)
        self.relatorio(c, "devolucao_parcial", "2026-09-10 10:00", [(segundo, 1)])
        (venda,), _resumo = relatorios_dados.vendas_de_acessorios(self.conn)
        self.assertEqual(venda["cobranca"], "A cobrar")
        self.relatorio(c, "devolucao_parcial", "2026-09-12 10:00", [(primeiro, 1)])
        (venda,), _resumo = relatorios_dados.vendas_de_acessorios(self.conn)
        self.assertEqual(venda["cobranca"], "Cobrado")

    def test_sem_nenhuma_venda(self):
        self.assertEqual(relatorios_dados.vendas_de_acessorios(self.conn), ([], []))


class TestContasAPagar(BancoEmMemoria):
    def conta(self, descricao, valor, vencimento, pago=0, status="aberto", fornecedor=None):
        self.conn.execute("INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status, categoria) VALUES (?, ?, ?, ?, ?, ?, 'Peças')",
                          (fornecedor, descricao, valor, pago, vencimento, status))

    def test_vencidas_e_a_vencer_pelo_saldo(self):
        forn = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Oficina Silva')").lastrowid
        self.conta("velha", 100, "2026-09-28", fornecedor=forn)                       # 10 dias de atraso
        self.conta("mais velha", 300, "2026-09-08", pago=100, status="parcial")        # 30 dias, saldo 200
        self.conta("ontem", 50, "2026-10-07")
        self.conta("hoje", 70, "2026-10-08")
        self.conta("em sete dias", 20, "2026-10-15")
        self.conta("em oito dias", 20, "2026-10-16")                                   # fora da janela
        self.conta("paga", 100, "2026-09-01", pago=100, status="pago")
        self.conta("cancelada", 100, "2026-09-01", status="cancelado")
        self.conta("quitada mas aberta", 100, "2026-09-01", pago=100)                  # saldo zero: não há o que pagar
        avisos = []
        self.conta("data ruim", 10, "lixo")
        vencidas, a_vencer = relatorios_dados.contas_a_pagar(self.conn, hoje=HOJE, avisos=avisos)
        self.assertEqual([(c["descricao"], c["dias"], c["saldo"]) for c in vencidas], [("mais velha", 30, 200.0), ("velha", 10, 100.0), ("ontem", 1, 50.0)])
        self.assertEqual([(c["descricao"], c["dias"], c["saldo"]) for c in a_vencer], [("hoje", 0, 70.0), ("em sete dias", 7, 20.0)])
        self.assertEqual(next(c for c in vencidas if c["descricao"] == "velha")["fornecedor"], "Oficina Silva")
        self.assertEqual(vencidas[0]["fornecedor"], "Sem fornecedor")
        self.assertEqual(len(avisos), 1)
        self.assertIn("data ruim", avisos[0])

    def test_sem_contas(self):
        self.assertEqual(relatorios_dados.contas_a_pagar(self.conn, hoje=HOJE), ([], []))


def _cliente_de_busca(**campos):
    base = {"nome": "Maria da Conceição Silva", "apelido": "Dona Maria", "nome_original": "MARIA CONCEICAO", "tipo_pessoa": "PF", "cpf_cnpj": "111.444.777-35", "cidade": "Ribeirão Preto",
            "ativo": 1, "restricao": 0, "restricao_motivo": None, "telefones": "(19) 8000-7241 / (11) 99999-4321 (Carlos)", "ultimo_contrato": "2025-07-20", "n_locacoes": 12}
    base.update(campos)
    return base


class TestBuscaDeClientes(unittest.TestCase):
    def combina(self, busca, **campos):
        return cliente_combina_com_a_busca(_cliente_de_busca(**campos), busca)

    def test_sem_acento_e_sem_maiuscula(self):
        self.assertEqual(sem_acento("JOSÉ Conceição Ñandú"), "jose conceicao nandu")
        self.assertEqual(sem_acento(None), "")

    def test_busca_em_branco_combina_com_todos(self):
        for busca in ("", "   ", None):
            self.assertTrue(self.combina(busca))

    def test_acha_por_qualquer_pedaco_de_cada_campo_de_texto(self):
        for busca in ("maria", "CONCEIÇÃO", "conceicao", "silva", "dona", "PF", "ribeirao pre", "preto", "(carlos)", "CARLOS", "8000-7241"):
            with self.subTest(busca):
                self.assertTrue(self.combina(busca), busca)
        self.assertFalse(self.combina("curitiba"))
        self.assertFalse(self.combina("PJ"))

    def test_documento_e_telefone_tambem_pelos_numeros_soltos(self):
        for busca in ("111.444.777-35", "11144477735", "444777", "999994321", "1199999", "80007241", "(11)99999-4321", "111.444.77735", "(19)80007241"):      # inclusive com a pontuação diferente da gravada
            with self.subTest(busca):
                self.assertTrue(self.combina(busca), busca)
        self.assertFalse(self.combina("111.444.777-36"))
        self.assertFalse(self.combina("55"))                         # um número que não está escrito em campo nenhum
        self.assertTrue(self.combina("19"))                            # mas "19" está escrito no telefone (DDD)

    def test_data_do_ultimo_contrato_dos_dois_jeitos(self):
        for busca in ("2025", "2025-07", "20/07/2025", "07/2025"):
            with self.subTest(busca):
                self.assertTrue(self.combina(busca), busca)
        self.assertFalse(self.combina("21/07/2025"))
        self.assertFalse(self.combina("2025", ultimo_contrato=None))

    def test_situacao_e_restricao_valem_pela_palavra_inteira(self):
        self.assertTrue(self.combina("ativo"))
        self.assertTrue(self.combina("ativos"))
        self.assertFalse(self.combina("inativo"))                      # "ativo" não pode achar "inativo" nem o contrário
        self.assertTrue(self.combina("inativo", ativo=0))
        self.assertFalse(self.combina("ativo", ativo=0))
        self.assertTrue(self.combina("não"))                           # restrição: Não
        self.assertTrue(self.combina("nao"))
        self.assertFalse(self.combina("sim"))
        self.assertTrue(self.combina("sim", restricao=1, restricao_motivo="calote"))
        self.assertFalse(self.combina("nao", restricao=1))

    def test_motivo_da_restricao(self):
        self.assertFalse(self.combina("calote"))
        self.assertTrue(self.combina("CALOTE", restricao=1, restricao_motivo="Deu calote no aluguel"))
        self.assertTrue(self.combina("aluguel calote", restricao=1, restricao_motivo="Deu calote no aluguel"))

    def test_quantidade_de_contratos_so_pelo_numero_inteiro(self):
        sem_numeros = {"cpf_cnpj": None, "telefones": None, "ultimo_contrato": None}                 # para o número da quantidade não aparecer escrito em outro campo
        self.assertTrue(self.combina("12", n_locacoes=12, **sem_numeros))
        self.assertFalse(self.combina("1", n_locacoes=12, **sem_numeros))                            # 1 não é 12
        self.assertFalse(self.combina("2", n_locacoes=12, **sem_numeros))
        self.assertTrue(self.combina("0", n_locacoes=0, **sem_numeros))

    def test_varias_palavras_todas_precisam_aparecer_cada_uma_onde_estiver(self):
        self.assertTrue(self.combina("silva ribeirao ativo"))
        self.assertTrue(self.combina("  SILVA   preto  "))
        self.assertFalse(self.combina("silva curitiba"))
        self.assertFalse(self.combina("silva inativo"))

    def test_campo_vazio_ou_ausente_nao_derruba(self):
        c = {"nome": "Só o Nome", "ativo": 1, "restricao": 0}
        self.assertTrue(cliente_combina_com_a_busca(c, "nome"))
        self.assertFalse(cliente_combina_com_a_busca(c, "cpf"))
        self.assertTrue(cliente_combina_com_a_busca(c, "0"))


class TestSecoesNosArquivos(unittest.TestCase):
    def tabela(self):
        secao = Secao("Contratos antigos com pagamento pendente", [("Cliente", "texto"), ("Data", "data")], [("Ana", "2015-01-02"), ("Bruno", None)], notas=["Uma nota da seção."])
        vazia = Secao("Contratos antigos com pagamento pendente", [("Cliente", "texto")], [], vazio="Nada aqui, e explico por quê.")
        return Tabela("Inadimplência", [("Cliente", "texto"), ("Saldo", "moeda")], [("Zé", 10.0)], "inadimplencia", secoes=[secao, vazia])

    def test_cada_secao_vira_uma_aba_com_nome_proprio_e_cabecalho(self):
        wb = load_workbook(io.BytesIO(gerar_xlsx(self.tabela(), {"nome": "Empresa X"}, "admin")))
        self.assertEqual(wb.sheetnames, ["Inadimplência", "Contratos antigos com pagamento", "Contratos antigos com pagam (2)"])           # até 31 letras e sem repetir
        aba = wb["Contratos antigos com pagamento"]
        self.assertEqual(aba["A1"].value, "Empresa X")
        self.assertEqual(aba["A2"].value, "Inadimplência  ·  Contratos antigos com pagamento pendente")
        self.assertEqual([c.value for c in aba[4]], ["Cliente", "Data"])
        self.assertEqual(aba["A5"].value, "Ana")
        self.assertEqual(aba["B5"].number_format, "dd/mm/yyyy")
        self.assertEqual(aba["A8"].value, "Uma nota da seção.")
        self.assertEqual(aba.freeze_panes, "A5")
        self.assertEqual(wb["Contratos antigos com pagam (2)"]["A5"].value, "Nada aqui, e explico por quê.")
        self.assertTrue(wb["Contratos antigos com pagam (2)"]["A3"].value.endswith("por admin · 0 registros"))
        self.assertTrue(aba["A3"].value.endswith("por admin · 2 registros"))                       # a aba conta as linhas dela
        self.assertEqual(abrir_xlsx(gerar_xlsx(self.tabela(), None, "admin"))["A3"].value[-22:], "por admin · 1 registro")

    def test_a_secao_pode_ter_um_nome_curto_de_aba(self):
        tabela = Tabela("Relatório", [("A", "texto")], [("x",)], "r", secoes=[Secao("Um título de seção bem comprido para uma aba do Excel", [("B", "texto")], [("y",)], aba="Curta")])
        wb = load_workbook(io.BytesIO(gerar_xlsx(tabela)))
        self.assertEqual(wb.sheetnames, ["Relatório", "Curta"])
        self.assertEqual(wb["Curta"]["A2"].value, "Relatório  ·  Um título de seção bem comprido para uma aba do Excel")             # o título inteiro continua dentro da aba

    def test_o_pdf_traz_o_titulo_e_a_tabela_de_cada_secao(self):
        textos = textos_do_pdf(gerar_pdf(self.tabela(), {"nome": "Empresa X"}, "admin", comprimir=False))
        self.assertEqual(sum(t == "Contratos antigos com pagamento pendente" for t in textos), 2)
        for esperado in ("Ana", "02/01/2015", "Uma nota da seção.", "Nada aqui, e explico por quê."):
            self.assertIn(esperado, textos)
        self.assertTrue(any("3 registros" in t for t in textos))                         # o rodapé conta a tabela principal e as seções

    def test_a_quantidade_e_a_mensagem_de_vazio(self):
        tabela = self.tabela()
        self.assertEqual(tabela.quantidade(), 3)
        tabela.registros = 7
        self.assertEqual(tabela.quantidade(), 7)
        self.assertEqual(texto_do_vazio(Secao("x", [], [], vazio="  explicação ")), "explicação")
        self.assertEqual(texto_do_vazio(Secao("x", [], [])), "Nenhum registro encontrado.")


class Servidor(BaseComServidor):
    """Base dos testes com o servidor: os dados nascem uma vez por classe (o banco é um só para a classe inteira)."""

    def _arquivo(self, caminho, formato):
        return self._pedido("GET", f"{caminho}{'&' if '?' in caminho else '?'}formato={formato}")

    def _textos_do_pdf(self, caminho):
        """Os textos de dentro do PDF de um relatório: o servidor entrega o PDF comprimido, então aqui ele o gera sem compressão só para a leitura."""
        from unittest import mock
        from app.routers import relatorios
        with mock.patch.object(relatorios.exportacao, "gerar_pdf", side_effect=lambda t, e, u, **k: gerar_pdf(t, e, u, comprimir=False)):
            return textos_do_pdf(self._arquivo(caminho, "pdf").bytes)

    def _cliente_com(self, nome, ativo=1, restricao=0, motivo=None, telefone=None, apelido=None, cpf=None):
        cid = self._sql("INSERT INTO clientes (nome, ativo, restricao, restricao_motivo, apelido, cpf_cnpj, origem) VALUES (?, ?, ?, ?, ?, ?, 'sistema') RETURNING id",
                        nome, ativo, restricao, motivo, apelido, cpf)[0][0]
        if telefone:
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", cid, telefone)
        return cid

    def _contrato_sql(self, cliente, origem="migrado", pagamento="pago", operacional="encerrado", evento="2020-01-01", valor=None, prazo="2020-01-02 10:00", inicio="2020-01-01 08:00",
                      nao_devolvido=0):
        n = self._n()
        campo = "numero_contrato" if origem == "sistema" else "numero_original"
        return self._sql(f"""INSERT INTO locacoes (cliente_id, {campo}, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista,
                                                    valor_total, valor_original, equipamento_nao_devolvido)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                         cliente, f"Contrato {n}", origem, operacional, pagamento, evento, inicio, prazo, valor, valor, nao_devolvido)[0][0]


class TestClientes(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        self.ids.update({
            "zelia": self._cliente_com("Zélia Ativa", telefone="(11) 99999-4321"),
            "yuri": self._cliente_com("Yuri Restrito", ativo=0, restricao=1, motivo="calote", telefone="(11) 3333-4444"),
            "xavier": self._cliente_com("Xavier Restrito Ativo", restricao=1, motivo="cheque sem fundo"),
            "wanda": self._cliente_com("Wanda Inativa", ativo=0),
        })
        self._contrato_sql(self.ids["zelia"], evento="2024-05-10")
        self._contrato_sql(self.ids["zelia"], evento="2025-07-20")
        return self.ids

    def _nomes(self, corpo):
        """Os quatro clientes de teste que aparecem no texto, na ordem em que aparecem."""
        achados = [(corpo.index(n), n) for n in ("Zélia Ativa", "Yuri Restrito", "Xavier Restrito Ativo", "Wanda Inativa") if n in corpo]
        return [n for _posicao, n in sorted(achados)]

    def test_abre_mostrando_todos_com_os_dois_filtros_e_as_colunas_novas(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes").corpo
        self.assertEqual(self._nomes(corpo), ["Wanda Inativa", "Xavier Restrito Ativo", "Yuri Restrito", "Zélia Ativa"])
        for rotulo in ("Situação", "Restrição", "Motivo da restrição", "Telefone(s)", "Último contrato"):
            self.assertIn(f">{rotulo}</th>", corpo)
        self.assertRegex(corpo, r'<select id="campo-situacao" name="situacao">.*?<option value="todos" selected>Todos</option>')
        self.assertIn('<option value="inativos">Inativos</option>', corpo)
        self.assertIn('<option value="com">Só com restrição</option>', corpo)
        self.assertNotIn("Limpar filtros", corpo)                                          # sem filtro nenhum, não há o que limpar
        self.assertIn("calote", corpo)
        self.assertIn("(11) 99999-4321", corpo)
        self.assertIn("20/07/2025", corpo)                                                   # o último contrato da Zélia

    def test_filtra_por_situacao_e_restricao_na_tela_e_nos_arquivos(self):
        self._dados()
        casos = {"situacao=inativos&restricao=todos": ["Wanda Inativa", "Yuri Restrito"], "situacao=ativos&restricao=todos": ["Xavier Restrito Ativo", "Zélia Ativa"],
                 "situacao=todos&restricao=com": ["Xavier Restrito Ativo", "Yuri Restrito"], "situacao=inativos&restricao=com": ["Yuri Restrito"],
                 "situacao=ativos&restricao=sem": ["Zélia Ativa"]}
        for consulta, esperados in casos.items():
            with self.subTest(consulta):
                corpo = self._pedido("GET", f"/relatorios/clientes?{consulta}").corpo
                self.assertEqual(self._nomes(corpo), esperados)
                self.assertIn("Limpar filtros", corpo)
                csv = self._arquivo(f"/relatorios/clientes?{consulta}", "csv").corpo
                self.assertEqual(self._nomes(csv), esperados)
                ws = abrir_xlsx(self._arquivo(f"/relatorios/clientes?{consulta}", "xlsx").bytes)
                self.assertEqual([l[0] for l in ws.iter_rows(min_row=5, values_only=True) if l[0] in ("Zélia Ativa", "Yuri Restrito", "Xavier Restrito Ativo", "Wanda Inativa")], esperados)
        textos = self._textos_do_pdf("/relatorios/clientes?situacao=inativos&restricao=com")
        self.assertIn("Yuri Restrito", textos)
        self.assertNotIn("Wanda Inativa", textos)
        self.assertIn("Situação: Inativos", textos)

    def test_o_csv_ganha_as_colunas_novas(self):
        self._dados()
        linhas = self._arquivo("/relatorios/clientes?situacao=inativos&restricao=com", "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(linhas[0], "Nome;Tipo;CPF/CNPJ;Cidade;Situação;Restrição;Motivo da restrição;Telefone(s);Último contrato;Contratos")
        self.assertTrue(linhas[1].startswith("Yuri Restrito;"))
        self.assertIn(";Inativo;Sim;calote;(11) 3333-4444;;0", linhas[1])

    def test_o_excel_leva_os_filtros_no_titulo_e_os_valores_certos(self):
        self._dados()
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes?situacao=ativos&restricao=sem", "xlsx").bytes)
        self.assertEqual(ws["A2"].value, "Clientes  ·  Situação: Ativos  ·  Restrição: Sem restrição")
        linha = next(l for l in ws.iter_rows(min_row=5, values_only=True) if l[0] == "Zélia Ativa")
        self.assertEqual(linha[4:6], ("Ativo", "Não"))
        self.assertEqual(linha[8], datetime(2025, 7, 20))
        self.assertEqual(linha[9], 2)

    def test_filtro_invalido_cai_no_padrao_e_a_pagina_continua_com_os_filtros(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?situacao=lixo&restricao=outro").corpo
        self.assertEqual(self._nomes(corpo), ["Wanda Inativa", "Xavier Restrito Ativo", "Yuri Restrito", "Zélia Ativa"])
        for i in range(105):
            self._cliente_com(f"Cliente de página {i:03d}", ativo=0)
        pagina = self._pedido("GET", "/relatorios/clientes?situacao=inativos&restricao=todos").corpo
        self.assertIn("?situacao=inativos&amp;restricao=todos&amp;pagina=2", pagina)

    def test_a_caixa_de_busca_aparece_primeiro_e_guarda_o_que_foi_digitado(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?busca=zelia").corpo
        self.assertIn('<label for="campo-busca">Buscar</label>', corpo)
        self.assertIn('<input id="campo-busca" type="text" name="busca" value="zelia" placeholder="nome, CPF/CNPJ, cidade, telefone, motivo da restrição, data...">', corpo)
        self.assertLess(corpo.index('id="campo-busca"'), corpo.index('id="campo-situacao"'))
        self.assertIn("Limpar filtros", corpo)

    def test_a_busca_acha_por_qualquer_coluna_sem_ligar_para_acento_nem_maiuscula(self):
        self._dados()
        casos = {"zelia": ["Zélia Ativa"], "ZÉLIA": ["Zélia Ativa"], "calote": ["Yuri Restrito"], "CHEQUE sem": ["Xavier Restrito Ativo"], "99999-4321": ["Zélia Ativa"],
                 "11999994321": ["Zélia Ativa"], "(11)": ["Yuri Restrito", "Zélia Ativa"], "20/07/2025": ["Zélia Ativa"], "2025-07": ["Zélia Ativa"],
                 "inativo": ["Wanda Inativa", "Yuri Restrito"], "ativo": ["Xavier Restrito Ativo", "Zélia Ativa"], "sim": ["Xavier Restrito Ativo", "Yuri Restrito"],
                 "restrito ativo": ["Xavier Restrito Ativo"], "nada disso": []}
        for busca, esperados in casos.items():
            with self.subTest(busca):
                corpo = self._pedido("GET", "/relatorios/clientes?" + urlencode({"busca": busca})).corpo
                self.assertEqual(self._nomes(corpo), esperados)

    def test_a_busca_soma_com_os_filtros_de_situacao_e_restricao(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?busca=restrito&situacao=inativos&restricao=com").corpo
        self.assertEqual(self._nomes(corpo), ["Yuri Restrito"])
        self.assertEqual(self._nomes(self._pedido("GET", "/relatorios/clientes?busca=restrito&situacao=ativos").corpo), ["Xavier Restrito Ativo"])
        self.assertIn("1 registro", self._pedido("GET", "/relatorios/clientes?busca=restrito&situacao=ativos").corpo)

    def test_a_busca_vale_no_csv_no_excel_e_no_pdf_e_aparece_nos_filtros_do_arquivo(self):
        self._dados()
        csv = self._arquivo("/relatorios/clientes?busca=calote", "csv").corpo
        self.assertEqual(self._nomes(csv), ["Yuri Restrito"])
        self.assertEqual(len(csv.lstrip("﻿").splitlines()), 2)
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes?busca=calote", "xlsx").bytes)
        self.assertEqual(ws["A2"].value, "Clientes  ·  Busca: calote  ·  Situação: Todos  ·  Restrição: Todos")
        self.assertEqual(ws["A5"].value, "Yuri Restrito")
        self.assertIsNone(ws["A6"].value)
        textos = self._textos_do_pdf("/relatorios/clientes?busca=calote")
        self.assertIn("Yuri Restrito", textos)
        self.assertNotIn("Zélia Ativa", textos)
        self.assertIn("Busca: calote", textos)

    def test_o_menu_exportar_leva_a_busca(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?busca=zelia&situacao=ativos").corpo
        for formato in ("csv", "xlsx", "pdf"):
            self.assertIn(f'href="/relatorios/clientes?formato={formato}&amp;busca=zelia&amp;situacao=ativos&amp;restricao=todos"', corpo)

    def test_busca_sem_resultado_explica_e_o_texto_digitado_nao_vira_html(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?" + urlencode({"busca": "<b>zzz</b>"})).corpo
        self.assertIn("Nenhum cliente encontrado para &#34;&lt;b&gt;zzz&lt;/b&gt;&#34; com esses filtros. Mude o texto da busca", corpo)
        self.assertNotIn("<b>zzz</b>", corpo)
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes?" + urlencode({"busca": "zzzzz"}), "xlsx").bytes)
        self.assertIn('Nenhum cliente encontrado para "zzzzz"', ws["A5"].value)

    def test_busca_enorme_ou_so_com_espacos_nao_derruba(self):
        self._dados()
        self.assertEqual(self._pedido("GET", "/relatorios/clientes?" + urlencode({"busca": "a" * 5000})).status, 200)
        corpo = self._pedido("GET", "/relatorios/clientes?busca=%20%20%20").corpo
        self.assertEqual(self._nomes(corpo), ["Wanda Inativa", "Xavier Restrito Ativo", "Yuri Restrito", "Zélia Ativa"])             # só espaços = sem busca
        self.assertNotIn("Limpar filtros", corpo)

    def test_lista_vazia_explica_o_que_fazer(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/clientes?situacao=ativos&restricao=com&formato=html").corpo
        self.assertIn("Xavier Restrito Ativo", corpo)
        self._sql("UPDATE clientes SET restricao=0")
        vazio = self._pedido("GET", "/relatorios/clientes?restricao=com").corpo
        self.assertIn("Nenhum cliente com esses filtros. Mude a situação ou a restrição, ou clique em Limpar filtros.", vazio)
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes?restricao=com", "xlsx").bytes)
        self.assertIn("Nenhum cliente com esses filtros", ws["A5"].value)
        self._sql("UPDATE clientes SET restricao=1 WHERE nome IN ('Yuri Restrito', 'Xavier Restrito Ativo')")


class TestBuscaPaginada(Servidor):
    """Banco só dela: 105 clientes achados pela busca (a lista da outra classe tem de continuar numa página só)."""

    def test_a_pagina_seguinte_continua_com_a_busca(self):
        for i in range(105):
            self._cliente_com(f"Achado Paginado {i:03d}")
        corpo = self._pedido("GET", "/relatorios/clientes?busca=achado+paginado").corpo
        self.assertIn("105 registros — página 1 de 2", corpo)
        self.assertIn("?busca=achado+paginado&amp;situacao=todos&amp;restricao=todos&amp;pagina=2", corpo)
        segunda = self._pedido("GET", "/relatorios/clientes?busca=achado+paginado&situacao=todos&restricao=todos&pagina=2").corpo
        self.assertIn("Achado Paginado 104", segunda)
        self.assertNotIn("Achado Paginado 000", segunda)


class TestContratosPorPeriodo(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        silva = self._cliente_com("João da Silva", apelido="Joãozinho", cpf="111.222.333-44")
        souza = self._cliente_com("Maria Souza", cpf="999.888.777-66")
        cem = self._cliente_com("Obras 100% Certas")
        self.ids.update({
            "antigo_pago": self._contrato_sql(silva, "migrado", "pago", "encerrado", "2031-01-10"),
            "antigo_pendente": self._contrato_sql(souza, "migrado", "pendente", "encerrado", "2031-02-10"),
            "antigo_nao_recebido": self._contrato_sql(souza, "migrado", "nao_recebido", "encerrado", "2031-03-10"),
            "andamento": self._contrato_sql(silva, "sistema", "pendente", "aberto", "2031-04-10", valor=500.0, prazo="2099-01-01 10:00"),
            "vencido": self._contrato_sql(silva, "sistema", "pago", "aberto", "2031-05-10", valor=250.5, prazo="2020-01-01 10:00"),
            "cem": self._contrato_sql(cem, "migrado", "cortesia", "encerrado", "2031-06-10"),
            "fora_do_periodo": self._contrato_sql(silva, "migrado", "pago", "encerrado", "2035-01-01"),
        })
        return self.ids

    PERIODO = "inicio=2031-01-01&fim=2031-12-31"

    def _ids_na_tela(self, **filtros):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/locacoes?{self.PERIODO}&{urlencode(filtros)}").corpo
        return {nome for nome, i in ids.items() if self._contrato_na_tela(corpo, i)}

    def _contrato_na_tela(self, corpo, locacao_id):
        numero = self._sql("SELECT COALESCE(numero_contrato, numero_original) FROM locacoes WHERE id=?", locacao_id)[0][0]
        return f">{numero}<" in corpo or f"{numero}</td>" in corpo

    def test_sem_filtro_traz_todos_do_periodo_com_os_totais_no_topo_e_no_fim(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/locacoes?{self.PERIODO}").corpo
        self.assertEqual({n for n, i in ids.items() if self._contrato_na_tela(corpo, i)}, set(ids) - {"fora_do_periodo"})
        resumo = corpo.split('id="resumo-do-relatorio"')[1].split("</div>\n")[0] if 'id="resumo-do-relatorio"' in corpo else ""
        self.assertIn("<span class=\"faint\">Contratos</span><strong>6</strong>", resumo)
        self.assertIn("<span class=\"faint\">Valor total</span><strong>R$ 750,50</strong>", resumo)             # só os dois que têm valor: 500 + 250,50
        self.assertIn("<span class=\"faint\">Sem valor registrado</span><strong>4 contratos</strong>", resumo)
        self.assertIn("<span class=\"faint\">Em andamento</span><strong>1</strong>", resumo)
        self.assertIn("<span class=\"faint\">Pendente de devolução</span><strong>1</strong>", resumo)
        self.assertIn("<span class=\"faint\">Devolvido</span><strong>4</strong>", resumo)
        self.assertIn("Total do filtro (todas as páginas)", corpo)
        self.assertIn("6 contratos", corpo)

    def test_filtros_de_situacao_e_de_pagamento(self):
        self._dados()
        self.assertEqual(self._ids_na_tela(situacao="andamento"), {"andamento"})
        self.assertEqual(self._ids_na_tela(situacao="pendente"), {"vencido"})
        self.assertEqual(self._ids_na_tela(situacao="encerrado"), {"antigo_pago", "antigo_pendente", "antigo_nao_recebido", "cem"})
        self.assertEqual(self._ids_na_tela(pagamento="pago"), {"antigo_pago", "vencido"})
        self.assertEqual(self._ids_na_tela(pagamento="nao_recebido"), {"antigo_nao_recebido"})
        self.assertEqual(self._ids_na_tela(pagamento="pago", situacao="pendente"), {"vencido"})
        self.assertEqual(self._ids_na_tela(situacao="nao_devolvido"), set())

    def test_filtro_de_cliente_por_nome_apelido_e_documento_sem_tratar_porcento_como_curinga(self):
        self._dados()
        silva = {"antigo_pago", "andamento", "vencido"}
        self.assertEqual(self._ids_na_tela(cliente="silva"), silva)
        self.assertEqual(self._ids_na_tela(cliente="Joãozinho"), silva)
        self.assertEqual(self._ids_na_tela(cliente="111.222"), silva)
        self.assertEqual(self._ids_na_tela(cliente="souza"), {"antigo_pendente", "antigo_nao_recebido"})
        self.assertEqual(self._ids_na_tela(cliente="100%"), {"cem"})                            # "100%" procura o texto, não vira curinga
        self.assertEqual(self._ids_na_tela(cliente="%"), {"cem"})                               # só o cliente que tem o sinal no nome
        self.assertEqual(self._ids_na_tela(cliente="_"), set())                                 # "_" também não é curinga
        self.assertEqual(self._ids_na_tela(cliente="zzzz"), set())

    def test_os_totais_acompanham_o_filtro(self):
        self._dados()
        corpo = self._pedido("GET", f"/relatorios/locacoes?{self.PERIODO}&cliente=silva&pagamento=pago").corpo
        resumo = corpo.split('id="resumo-do-relatorio"')[1].split("</div>\n")[0]
        self.assertIn("<strong>2</strong>", resumo)
        self.assertIn("R$ 250,50", resumo)
        self.assertIn("1 contrato", resumo)                                                       # o contrato antigo pago, sem valor

    def test_a_tela_mostra_os_filtros_escolhidos_o_botao_limpar_e_leva_tudo_para_o_arquivo(self):
        self._dados()
        corpo = self._pedido("GET", f"/relatorios/locacoes?{self.PERIODO}&cliente=silva&situacao=pendente&pagamento=pago").corpo
        self.assertIn('name="cliente" value="silva"', corpo)
        self.assertRegex(corpo, r'<option value="pendente" selected>Pendente de devolução</option>')
        self.assertRegex(corpo, r'<option value="pago" selected>Pago</option>')
        self.assertIn('href="/relatorios/locacoes">Limpar filtros</a>', corpo)
        self.assertIn("/relatorios/locacoes?formato=pdf&amp;inicio=2031-01-01&amp;fim=2031-12-31&amp;cliente=silva&amp;situacao=pendente&amp;pagamento=pago", corpo)

    def test_o_excel_e_o_csv_seguem_os_filtros_com_total_e_resumo_por_situacao(self):
        self._dados()
        consulta = f"/relatorios/locacoes?{self.PERIODO}&pagamento=pago"
        ws = abrir_xlsx(self._arquivo(consulta, "xlsx").bytes)
        self.assertEqual(ws["A2"].value, "Contratos por período  ·  Período: 01/01/2031 a 31/12/2031  ·  Pagamento: Pago")
        linhas = [l for l in ws.iter_rows(min_row=5, values_only=True) if isinstance(l[0], datetime)]
        self.assertEqual(len(linhas), 2)
        total = next(l for l in ws.iter_rows(min_row=5, values_only=True) if l[0] == "Total")
        self.assertEqual((total[1], total[5]), ("2 contratos", 250.5))
        wb = load_workbook(io.BytesIO(self._arquivo(consulta, "xlsx").bytes))
        resumo = wb["Resumo por situação do contrato"]
        self.assertEqual([c.value for c in resumo[4]], ["Situação do contrato", "Contratos", "Valor"])
        self.assertEqual({(l[0], l[1]) for l in resumo.iter_rows(min_row=5, values_only=True) if l[0] in ("Devolvido", "Pendente de devolução")}, {("Devolvido", 1), ("Pendente de devolução", 1)})
        valores = {l[0]: l[2] for l in resumo.iter_rows(min_row=5, values_only=True) if l[0] in ("Devolvido", "Pendente de devolução")}
        self.assertEqual(valores, {"Devolvido": None, "Pendente de devolução": 250.5})                 # situação sem nenhum contrato com valor não mostra R$ 0,00
        csv = self._arquivo(consulta, "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(csv[0], "Data;Cliente;Número;Situação;Financeiro;Valor")
        self.assertEqual(len(csv), 3)
        textos = self._textos_do_pdf(consulta)
        self.assertIn("Resumo por situação do contrato", textos)
        self.assertIn("2 contratos", textos)

    def test_lista_vazia_com_filtro_explica_e_o_arquivo_tambem(self):
        self._dados()
        corpo = self._pedido("GET", f"/relatorios/locacoes?{self.PERIODO}&cliente=zzzz").corpo
        self.assertIn("Nenhum contrato encontrado com esses filtros. Amplie o período ou clique em Limpar filtros.", corpo)
        ws = abrir_xlsx(self._arquivo(f"/relatorios/locacoes?{self.PERIODO}&cliente=zzzz", "xlsx").bytes)
        self.assertIn("Nenhum contrato encontrado com esses filtros", ws["A5"].value)

    def test_paginacao_leva_os_filtros_preenchidos(self):
        self._dados()
        silva = self._cliente_com("Paginado Silva")
        for i in range(105):
            self._contrato_sql(silva, "migrado", "pago", "encerrado", "2032-01-01")
        corpo = self._pedido("GET", "/relatorios/locacoes?inicio=2032-01-01&fim=2032-12-31&cliente=Paginado").corpo
        self.assertIn("?inicio=2032-01-01&amp;fim=2032-12-31&amp;cliente=Paginado&amp;pagina=2", corpo)
        self.assertIn("<strong>105</strong>", corpo)                                                  # o total é do filtro inteiro, não da página
        self.assertEqual(corpo.count('<tr><td class="">'), 100)                                       # 100 linhas na página, mesmo com 105 no filtro
        self.assertIn("página 1 de 2", corpo)


class TestInadimplenciaComOsContratosAntigos(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dados = None

    def _dados(self):
        if type(self).dados:
            return type(self).dados
        ana = self._cliente_com("Ana Devedora", telefone="(11) 99999-4321")
        type(self).dados = {
            "nao_recebido": self._contrato_sql(ana, "migrado", "nao_recebido", "encerrado", "2019-05-01"),
            "pendente": self._contrato_sql(ana, "migrado", "pendente", "encerrado", "2021-03-01"),
            "parcial": self._contrato_sql(ana, "migrado", "parcial", "encerrado", "2018-02-01"),
            "pago": self._contrato_sql(ana, "migrado", "pago", "encerrado", "2020-01-01"),
        }
        self._sql("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 'Parcela', 150, 50, '2026-01-10', 'aberto')",
                  ana, type(self).dados["pendente"])
        return type(self).dados

    def test_a_tela_tem_a_secao_com_a_contagem_por_situacao_e_sem_valor_em_reais(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/inadimplencia").corpo
        self.assertIn("<h2>Contratos antigos com pagamento pendente (3)</h2>", corpo)
        self.assertIn("Não recebido: 1, Pendente: 1, Parcial: 1", corpo)
        secao = corpo.split("<h2>Contratos antigos com pagamento pendente")[1].split("<tbody>")[1]
        self.assertLess(secao.index("Pendente"), secao.index("Não recebido"))                         # os mais recentes primeiro (2021, 2019, 2018)
        self.assertLess(secao.index("Não recebido"), secao.index("Parcial"))
        self.assertIn("(11) 99999-4321", secao)
        self.assertIn("https://wa.me/5511999994321", secao)
        self.assertIn("não há total em R$", corpo)
        self.assertIn("Parcela", corpo.split("<h2>")[0])                                              # a conta a receber continua na tabela de cima

    def test_o_csv_e_um_arquivo_so_com_a_coluna_origem(self):
        self._dados()
        linhas = self._arquivo("/relatorios/inadimplencia", "csv").corpo.lstrip("﻿").splitlines()
        self.assertTrue(linhas[0].endswith(";Origem"))
        self.assertEqual(sum(l.endswith(";Conta a receber") for l in linhas), 1)
        antigos = [l for l in linhas if l.endswith(";Contrato antigo")]
        self.assertEqual(len(antigos), 3)
        self.assertIn("Contrato de 01/03/2021: Pendente", antigos[0])
        self.assertIn("https://wa.me/5511999994321", antigos[0])

    def test_o_excel_ganha_a_segunda_aba_e_o_pdf_a_segunda_tabela(self):
        self._dados()
        wb = load_workbook(io.BytesIO(self._arquivo("/relatorios/inadimplencia", "xlsx").bytes))
        self.assertEqual(wb.sheetnames, ["Inadimplência", "Contratos antigos pendentes"])
        aba = wb["Contratos antigos pendentes"]
        self.assertEqual([c.value for c in aba[4]], ["Cliente", "Contrato", "Data do contrato", "Situação", "Telefone", "WhatsApp"])
        self.assertEqual([aba.cell(row=r, column=4).value for r in (5, 6, 7)], ["Pendente", "Não recebido", "Parcial"])
        self.assertEqual(aba["C5"].value, datetime(2021, 3, 1))
        self.assertEqual(aba["F5"].hyperlink.target, "https://wa.me/5511999994321")

    def test_sem_nenhuma_conta_vencida_a_mensagem_explica_e_aponta_para_a_secao(self):
        self._sql("DELETE FROM contas_receber")
        corpo = self._pedido("GET", "/relatorios/inadimplencia").corpo
        self.assertIn("Nenhuma conta vencida: todas as contas a receber lançadas no sistema estão em dia", corpo)
        self.assertIn("Veja abaixo os contratos antigos da planilha", corpo)
        ws = abrir_xlsx(self._arquivo("/relatorios/inadimplencia", "xlsx").bytes)
        self.assertIn("Nenhuma conta vencida", ws["A5"].value)
        textos = self._textos_do_pdf("/relatorios/inadimplencia")
        self.assertIn("Contratos antigos com pagamento pendente", textos)                          # a segunda tabela, depois da mensagem de vazio
        self.assertIn("Ana Devedora", textos)


class TestSecaoLongaDosAntigos(Servidor):
    def test_a_tela_mostra_so_as_primeiras_e_o_arquivo_traz_todas(self):
        ana = self._cliente_com("Muitos Contratos")
        for i in range(105):
            self._contrato_sql(ana, "migrado", "pendente", "encerrado", "2022-01-01")
        corpo = self._pedido("GET", "/relatorios/inadimplencia").corpo
        self.assertIn("<h2>Contratos antigos com pagamento pendente (105)</h2>", corpo)
        self.assertIn("A tela mostra os 100 primeiros de 105", corpo)
        self.assertEqual(corpo.count('<a class="plaqueta" href="/locacoes/'), 100)
        csv = self._arquivo("/relatorios/inadimplencia", "csv").corpo
        self.assertEqual(csv.count(";Contrato antigo"), 105)
        aba = load_workbook(io.BytesIO(self._arquivo("/relatorios/inadimplencia", "xlsx").bytes))["Contratos antigos pendentes"]
        self.assertEqual(sum(1 for l in aba.iter_rows(min_row=5, values_only=True) if l[0] == "Muitos Contratos"), 105)


class TestFaturamentoPorEquipamentoNaTela(Servidor):
    def test_a_tela_explica_que_cada_maquina_so_tem_o_valor_dela(self):
        corpo = self._pedido("GET", "/relatorios/faturamento-equipamentos").corpo
        self.assertIn("com o valor SÓ dele", corpo)
        self.assertIn("Cada acessório vem na sua linha", corpo)
        self.assertNotIn("não pertencem a nenhum equipamento e não entram aqui", corpo)             # o texto antigo era falso: o frete entrava na primeira máquina
        self.assertIn("Ainda não há devoluções cobradas no sistema.", corpo)
        com_periodo = self._pedido("GET", "/relatorios/faturamento-equipamentos?inicio=2030-01-01&fim=2030-12-31").corpo
        self.assertIn("Nenhuma devolução cobrada neste período.", com_periodo)
        self.assertIn("Ainda não há devoluções cobradas no sistema.", self._pedido("GET", "/relatorios/faturamento").corpo)

    def test_com_devolucao_cobrada_as_linhas_do_frete_e_dos_acessorios_aparecem_e_a_soma_bate(self):
        cliente = self._cliente_com("Cliente Faturado")
        loc = self._contrato_sql(cliente, "sistema", "pendente", "aberto", "2033-08-01", valor=0.0, prazo="2099-01-01 10:00", inicio="2033-08-01 08:00")
        self._sql("UPDATE locacoes SET frete=100, acessorios=60 WHERE id=?", loc)
        equip = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira Fat', 'Construção', 'locacao') RETURNING id")[0][0]
        broca = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Broca Fat', 'Consumíveis (venda)', 'venda') RETURNING id")[0][0]
        item = self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, 'x', 1, 0) RETURNING id", loc, equip)[0][0]
        self._sql("INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total) VALUES (?, ?, 'Broca Fat', 2, 30, 60)", loc, broca)
        rel = self._sql("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'RFAT', '2033-08-20 10:00') RETURNING id", loc)[0][0]
        self._sql("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 360)", rel, item)       # 200 da máquina + 100 + 60
        consulta = "inicio=2033-01-01&fim=2033-12-31"
        corpo = self._pedido("GET", f"/relatorios/faturamento-equipamentos?{consulta}").corpo
        for texto in ("Roçadeira Fat", "R$ 200,00", "Broca Fat", "R$ 60,00", "Frete, acréscimos e descontos dos contratos", "R$ 100,00", "R$ 360,00"):
            self.assertIn(texto, corpo)
        ws = abrir_xlsx(self._arquivo(f"/relatorios/faturamento-equipamentos?{consulta}", "xlsx").bytes)
        valores = {l[0]: l[4] for l in ws.iter_rows(min_row=5, values_only=True) if l[0]}
        self.assertEqual(valores["Roçadeira Fat"], 200.0)
        self.assertEqual(valores["Broca Fat"], 60.0)
        self.assertEqual(valores["Frete, acréscimos e descontos dos contratos"], 100.0)
        self.assertEqual(valores["Total"], 360.0)
        mes = abrir_xlsx(self._arquivo(f"/relatorios/faturamento?{consulta}", "xlsx").bytes)
        self.assertEqual(next(l for l in mes.iter_rows(min_row=5, values_only=True) if l[0] == "Total")[3], 360.0)                 # o mesmo total do faturamento por mês
        csv = self._arquivo(f"/relatorios/faturamento-equipamentos?{consulta}", "csv").corpo
        self.assertIn("Broca Fat;Acessórios;1;;60,00;", csv)


class TestRelatoriosNovos(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        ana = self._cliente_com("Ana em Campo", telefone="(11) 99999-4321")
        bruno = self._cliente_com("Bruno Atrasado")
        equip = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira 400', 'Construção', 'locacao') RETURNING id")[0][0]
        no_prazo = self._contrato_sql(ana, "sistema", "pendente", "aberto", "2034-01-01", prazo="2099-01-01 10:00", inicio="2034-01-01 08:00")
        atrasado = self._contrato_sql(bruno, "sistema", "pendente", "aberto", "2034-01-02", prazo="2020-02-01 10:00", inicio="2034-01-02 08:00")
        for loc, qtd in ((no_prazo, 2), (atrasado, 1)):
            self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, 'Roçadeira', ?, 0)", loc, equip, qtd)
        antigo = self._contrato_sql(bruno, "migrado", "pago", "encerrado", "2015-12-14", nao_devolvido=1)
        self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Cavalete antigo', 4, 0)", antigo)
        self._sql("INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total) VALUES (?, NULL, 'Broca Nova', 2, 22.5, 45)", no_prazo)
        forn = self._sql("INSERT INTO fornecedores (razao_social) VALUES ('Oficina Central') RETURNING id")[0][0]
        passado, futuro = (date.today() - timedelta(days=12)).isoformat(), (date.today() + timedelta(days=3)).isoformat()
        self._sql("INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status, categoria) VALUES (?, 'Peça atrasada', 300, 100, ?, 'parcial', 'Peças')", forn, passado)
        self._sql("INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status, categoria) VALUES (?, 'Serviço a vencer', 80, 0, ?, 'aberto', 'Serviços')", forn, futuro)
        self.ids.update({"no_prazo": no_prazo, "atrasado": atrasado, "antigo": antigo})
        return self.ids

    def test_equipamentos_em_campo_resumo_detalhe_e_contratos_antigos(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/equipamentos-em-campo").corpo
        self.assertIn("<h1>Equipamentos em campo agora</h1>", corpo)
        self.assertIn("3 peças em 2 contratos", corpo)
        self.assertRegex(corpo, r"<td[^>]*>Roçadeira 400</td>\s*<td[^>]*>3</td>\s*<td[^>]*>2</td>")                    # resumo: 3 peças em 2 contratos
        self.assertIn("<h2>Detalhe por contrato</h2>", corpo)
        self.assertIn("Ana em Campo", corpo)
        self.assertIn("<h2>Contratos antigos não devolvidos (1)</h2>", corpo)
        self.assertIn("4x Cavalete antigo", corpo)

    def test_equipamentos_em_campo_nos_arquivos(self):
        self._dados()
        wb = load_workbook(io.BytesIO(self._arquivo("/relatorios/equipamentos-em-campo", "xlsx").bytes))
        self.assertEqual(wb.sheetnames, ["Equipamentos em campo agora", "Detalhe por contrato", "Antigos não devolvidos"])
        resumo = wb["Equipamentos em campo agora"]
        self.assertEqual([c.value for c in resumo[4]], ["Equipamento", "Peças em campo", "Contratos"])
        self.assertEqual([c.value for c in resumo[5]], ["Roçadeira 400", 3, 2])
        detalhe = wb["Detalhe por contrato"]
        self.assertEqual([c.value for c in detalhe[4]], ["Cliente", "Contrato", "Situação", "Equipamento", "Com o cliente", "Saída", "Prazo previsto", "Dias em campo"])
        self.assertEqual({(l[0], l[4]) for l in detalhe.iter_rows(min_row=5, values_only=True) if l[3] == "Roçadeira 400"}, {("Ana em Campo", 2), ("Bruno Atrasado", 1)})
        csv = self._arquivo("/relatorios/equipamentos-em-campo", "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(csv[0], "Cliente;Contrato;Situação;Equipamento;Com o cliente;Saída;Prazo previsto;Dias em campo;Origem")
        self.assertEqual(sum(l.endswith(";Contrato do sistema") for l in csv), 2)
        self.assertEqual(sum(l.endswith(";Contrato antigo") for l in csv), 1)
        textos = self._textos_do_pdf("/relatorios/equipamentos-em-campo")
        for titulo in ("Detalhe por contrato", "Contratos antigos não devolvidos", "Roçadeira 400"):
            self.assertIn(titulo, textos)

    def test_devolucoes_vencidas_so_o_atrasado_e_os_antigos_em_secao_a_parte(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/devolucoes-vencidas").corpo
        self.assertIn("<h1>Devoluções vencidas</h1>", corpo)
        principal = corpo.split("<h2>")[0]
        self.assertIn("Bruno Atrasado", principal)
        self.assertNotIn("Ana em Campo", principal)                                                         # no prazo: não é devolução vencida
        self.assertIn("1x Roçadeira 400", principal)
        self.assertIn("Pendente de devolução", principal)
        self.assertIn("<h2>Contratos antigos não devolvidos (1)</h2>", corpo)
        csv = self._arquivo("/relatorios/devolucoes-vencidas", "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(csv[0], "Cliente;Telefone;WhatsApp;Contrato;Prazo previsto;Dias de atraso;Situação;Falta voltar;Origem")
        self.assertEqual([l.split(";")[-1] for l in csv[1:]], ["Contrato do sistema", "Contrato antigo"])
        self.assertIn("01/02/2020", csv[1])
        wb = load_workbook(io.BytesIO(self._arquivo("/relatorios/devolucoes-vencidas", "xlsx").bytes))
        self.assertEqual(wb.sheetnames, ["Devoluções vencidas", "Antigos não devolvidos"])

    def test_vendas_de_acessorios_resumo_lista_e_filtro_de_periodo(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/vendas-de-acessorios").corpo
        self.assertIn("<h1>Vendas de acessórios</h1>", corpo)
        self.assertIn("Broca Nova", corpo)
        self.assertIn("R$ 45,00", corpo)
        self.assertIn("A cobrar", corpo)
        self.assertIn('id="campo-inicio"', corpo)
        csv = self._arquivo("/relatorios/vendas-de-acessorios?inicio=2034-01-01&fim=2034-12-31", "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(csv[0], "Data;Cliente;Contrato;Acessório;Quantidade;Valor unitário;Total;Cobrança")
        self.assertIn("01/01/2034;Ana em Campo;", csv[1])
        self.assertTrue(csv[1].endswith(";Broca Nova;2;22,50;45,00;A cobrar"))
        vazio = self._pedido("GET", "/relatorios/vendas-de-acessorios?inicio=2040-01-01&fim=2040-12-31").corpo
        self.assertIn("Nenhum acessório vendido neste período. Amplie as datas ou limpe o filtro.", vazio)
        wb = load_workbook(io.BytesIO(self._arquivo("/relatorios/vendas-de-acessorios", "xlsx").bytes))
        self.assertEqual(wb.sheetnames, ["Vendas de acessórios", "Vendas"])
        self.assertEqual([c.value for c in wb["Vendas de acessórios"][5]][:3], ["Broca Nova", 2, 45.0])

    def test_contas_a_pagar_vencidas_e_a_vencer_pelo_saldo(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/contas-a-pagar-vencidas").corpo
        self.assertIn("<h1>Contas a pagar vencidas</h1>", corpo)
        principal = corpo.split("<h2>")[0]
        self.assertIn("Peça atrasada", principal)
        self.assertIn("R$ 200,00", principal)                                                            # o saldo: 300 menos 100 já pagos
        self.assertNotIn("Serviço a vencer", principal)
        self.assertIn("<h2>A vencer nos próximos 7 dias</h2>", corpo)
        self.assertIn("Serviço a vencer", corpo.split("<h2>")[1])
        csv = self._arquivo("/relatorios/contas-a-pagar-vencidas", "csv").corpo.lstrip("﻿").splitlines()
        self.assertEqual(csv[0], "Fornecedor;Descrição;Categoria;Vencimento;Situação;Valor;Já pago;Saldo")
        self.assertIn("Vencida há 12 dias", csv[1])
        self.assertTrue(csv[1].endswith(";300,00;100,00;200,00"))
        self.assertIn("Vence em 3 dias", csv[2])
        wb = load_workbook(io.BytesIO(self._arquivo("/relatorios/contas-a-pagar-vencidas", "xlsx").bytes))
        self.assertEqual(wb.sheetnames, ["Contas a pagar vencidas", "A vencer nos próximos 7 dias"])
        total = next(l for l in wb["Contas a pagar vencidas"].iter_rows(min_row=5, values_only=True) if l[0] == "Total em atraso")
        self.assertEqual((total[1], total[5], total[6], total[7]), ("1 conta", 300.0, 100.0, 200.0))

    def test_cada_relatorio_novo_exporta_nos_tres_formatos_e_fica_na_atividade(self):
        self._dados()
        for caminho, base in (("/relatorios/equipamentos-em-campo", "equipamentos_em_campo"), ("/relatorios/devolucoes-vencidas", "devolucoes_vencidas"),
                              ("/relatorios/vendas-de-acessorios", "vendas_de_acessorios"), ("/relatorios/contas-a-pagar-vencidas", "contas_a_pagar_vencidas")):
            for formato in ("csv", "xlsx", "pdf"):
                with self.subTest(caminho=caminho, formato=formato), self.assertLogs("locacao", level="WARNING") as registro:
                    r = self._arquivo(caminho, formato)
                self.assertEqual(r.status, 200)
                self.assertIn(f'filename="{base}_{date.today().isoformat()}.{formato}"', r.cabecalhos["content-disposition"])
                self.assertTrue(any("[ATIVIDADE] Exportação em" in m and " por admin: relatório " in m for m in registro.output), registro.output)

    def test_o_pdf_leva_as_secoes_com_titulo(self):
        self._dados()
        textos = self._textos_do_pdf("/relatorios/contas-a-pagar-vencidas")
        for esperado in ("A vencer nos próximos 7 dias", "Peça atrasada", "Serviço a vencer", "Total em atraso", "Dias para vencer", "Oficina Central"):
            self.assertIn(esperado, textos)


class TestRelatoriosNovosVazios(Servidor):
    """Banco sem nenhum contrato, conta nem acessório (como o dos dados reais de hoje): cada relatório novo explica por que está vazio, na tela e nos arquivos."""

    def test_cada_relatorio_novo_explica_por_que_esta_vazio(self):
        esperado = {
            "/relatorios/equipamentos-em-campo": "Nenhum equipamento em campo agora nos contratos feitos no sistema",
            "/relatorios/devolucoes-vencidas": "Nenhuma devolução vencida: nenhum contrato feito no sistema está com o prazo vencido",
            "/relatorios/vendas-de-acessorios": "Ainda não há acessórios vendidos.",
            "/relatorios/contas-a-pagar-vencidas": "Nenhuma conta a pagar vencida: tudo em dia",
        }
        for caminho, frase in esperado.items():
            with self.subTest(caminho):
                self.assertIn(frase, self._pedido("GET", caminho).corpo)
                ws = abrir_xlsx(self._arquivo(caminho, "xlsx").bytes)
                self.assertIn(frase, ws["A5"].value)
                self.assertEqual(self._arquivo(caminho, "pdf").status, 200)
        self.assertIn("Nenhuma conta a pagar vence nos próximos 7 dias.", self._pedido("GET", "/relatorios/contas-a-pagar-vencidas").corpo)


class TestTelaDocumentos(Servidor):
    def test_a_tela_documentos_tem_um_cartao_para_cada_relatorio_novo(self):
        corpo = self._pedido("GET", "/relatorios").corpo
        for caminho in ("/relatorios/equipamentos-em-campo", "/relatorios/devolucoes-vencidas", "/relatorios/vendas-de-acessorios", "/relatorios/contas-a-pagar-vencidas"):
            self.assertIn(f'href="{caminho}"', corpo)

    def test_os_documentos_ficam_em_tres_colunas_cada_um_com_o_icone_ao_lado_do_titulo(self):
        corpo = self._pedido("GET", "/relatorios").corpo
        self.assertIn('<div class="grid-3" id="documentos">', corpo)
        self.assertNotIn("grid-2", corpo)
        cartoes = re.findall(r'<a class="card" href="([^"]+)"[^>]*>\s*<h2><span class="card-titulo"><svg class="card-icone icone-([a-z-]+)"[^>]*aria-hidden="true">(.*?)</svg>([^<]+)</span></h2>', corpo, re.S)
        self.assertEqual([c[3] for c in cartoes], ["Clientes", "Contratos por período", "Resumo de Locação", "Fila de revisão", "Faturamento por mês", "Faturamento por equipamento", "Inadimplência",
                                                   "Equipamentos mais alugados", "Equipamentos em campo agora", "Devoluções vencidas", "Vendas de acessórios", "Contas a pagar vencidas"])
        self.assertEqual(len({c[1] for c in cartoes}), 12)                                           # cada documento tem o seu ícone, nenhum repetido
        self.assertEqual(len({c[2] for c in cartoes}), 12)                                           # e cada ícone é um desenho diferente
        self.assertTrue(all(c[2].strip() for c in cartoes))
        self.assertEqual(corpo.count('<a class="card"'), 12)

    def test_o_css_poe_o_icone_e_o_titulo_juntos_a_esquerda_e_a_tela_estreita_volta_para_uma_coluna(self):
        css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".grid-3{display:grid; grid-template-columns:repeat(3,1fr);", css)
        self.assertRegex(css, r"\.card-icone\{width:24px; height:24px; flex:none; color:var\(--text-faint\);\}")
        self.assertRegex(css, r"\.card-titulo\{display:flex; align-items:center;")
        self.assertRegex(css, r"@media \(max-width:900px\)\s*\{[^}]*\.grid-2,\.grid-3,\.grid-4\{grid-template-columns:1fr;\}")

    def test_sem_login_nenhuma_tela_nova_abre(self):
        import http.client
        for caminho in ("/relatorios/equipamentos-em-campo", "/relatorios/devolucoes-vencidas", "/relatorios/vendas-de-acessorios", "/relatorios/contas-a-pagar-vencidas"):
            conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
            try:
                conn.request("GET", caminho)
                r = conn.getresponse()
                r.read()
                self.assertEqual((r.status, r.getheader("Location")), (303, "/login"), caminho)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
