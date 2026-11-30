"""Testes: ACESSÓRIOS lançados dentro de uma REMESSA.

Regras decididas com o dono:
- o formulário da remessa tem a seção "Acessórios" (escolhe o acessório e a quantidade; o valor é quantidade × preço do cadastro, o formulário nunca decide o valor);
- o acessório entra na lista de acessórios do contrato (como na Calculadora): soma em locacoes.acessorios e no valor combinado (valor_original), na conta a receber, e é cobrado
  UMA vez, junto com a primeira devolução cobrada; a peça fica com o cliente (nada de devolução, estoque ou saldo);
- a remessa sabe quais acessórios entregou: corrigir a remessa troca só os dela; excluir a remessa leva os dela (o valor do contrato acompanha); mudar o tipo do relatório tira;
- só a remessa leva acessórios; uma remessa pode ter SÓ acessórios (sem equipamento);
- se o contrato já tinha devolução cobrada, o valor dela sobe e o sistema avisa; tirar acessórios não deixa o contrato abaixo do que já foi pago.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_acessorios_na_remessa
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import acessorios_do_contrato, calcular_saldo_locacao, calcular_valores_devolucoes, gravar_acessorios_da_remessa
from tests.ajuda_servidor import BaseComServidor

TOKEN = re.compile(r'name="versao" value="([0-9a-f]{16})"')


class TestRemessaComAcessorios(BaseComServidor):
    def _acessorio(self, nome=None, preco=25.0):
        return self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status, ativo) VALUES (?, 'Acessórios', 'venda', 'unidade', ?, 'disponivel', 1) "
                         "RETURNING id", nome or f"Acessório {self._n()}", preco)[0][0]

    def _contrato(self, **extra):
        """Contrato de 10 peças por semana, sem acessórios. Devolve (contrato, cliente, equipamento, item)."""
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], **extra)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, cli, eq, self._itens(loc)[0]

    def _remessa(self, loc, acessorios, numero=None, mov=(), data="2026-09-05T10:00", **extra):
        """Remessa pelo formulário. `acessorios` = [(acessorio_id, quantidade)] ou [(id, qtd, id_da_linha)]; `mov` = [(item_id, quantidade, periodo)]."""
        dados = self._dados_relatorio("remessa", numero or f"RM-{self._n()}", data, mov)
        dados["acessorio_id"] = [a[0] for a in acessorios]
        dados["acessorio_qtd"] = [a[1] for a in acessorios]
        dados["acessorio_linha"] = [(a[2] if len(a) > 2 else "") for a in acessorios]
        dados.update(extra)
        return self._pedido("POST", f"/locacoes/{loc}/relatorio/novo", dados)

    def _id_da_remessa(self, loc, numero):
        return self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? AND numero=?", loc, numero)

    def _linhas(self, loc):
        return [tuple(r) for r in self._sql("SELECT equipamento_id, quantidade, valor_unitario, valor_total, relatorio_id FROM locacao_acessorios WHERE locacao_id=? ORDER BY id", loc)]

    def _contrato_valores(self, loc):
        return tuple(self._sql("SELECT acessorios, valor_original, valor_total FROM locacoes WHERE id=?", loc)[0])

    # ---------------------------------------------------------------------------------- a tela
    def test_o_formulario_da_remessa_tem_a_secao_quando_ha_acessorios(self):
        loc, *_ = self._contrato()
        self._acessorio(preco=19.9)
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=remessa").corpo
        self.assertIn('id="add-acessorio-remessa"', pagina)
        self.assertIn('id="acessorio-remessa-template"', pagina)
        self.assertIn('name="acessorio_id"', pagina)
        catalogo = json.loads(re.search(r'"acessorios": (\[.*?\]), "acessoriosDaRemessa"', pagina, re.S).group(1))
        self.assertIn(19.9, [a["preco"] for a in catalogo])
        # a seção mora no bloco que só aparece na remessa
        self.assertLess(pagina.index('id="bloco-remessa-novos"'), pagina.index('id="add-acessorio-remessa"'))

    # ---------------------------------------------------------------------------------- lançar
    def test_remessa_com_acessorios_grava_soma_no_contrato_e_na_conta(self):
        loc, cli, eq, item = self._contrato()
        a1, a2 = self._acessorio(preco=25.0), self._acessorio(preco=12.5)
        antes = self._contrato_valores(loc)
        r = self._remessa(loc, [(a1, 2), (a2, 3)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        self.assertEqual(self._linhas(loc), [(a1, 2, 25.0, 50.0, rid), (a2, 3, 12.5, 37.5, rid)])
        acess, original, total = self._contrato_valores(loc)
        self.assertEqual((acess, original, total), (87.5, round(antes[1] + 87.5, 2), round(antes[2] + 87.5, 2)))
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc), total)
        # a remessa em si continua sem valor próprio
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorio_movimentacoes WHERE relatorio_id=?", rid), 0)

    def test_o_preco_vem_do_catalogo_e_nao_do_formulario(self):
        loc, *_ = self._contrato()
        a = self._acessorio(preco=25.0)
        r = self._remessa(loc, [(a, 2)], acessorio_preco=["0.01"], acessorio_valor=["0.01"], valor_acessorios="0.01")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._linhas(loc)[0][2:4], (25.0, 50.0))

    def test_uma_remessa_pode_ter_so_acessorios(self):
        loc, *_ = self._contrato()
        a = self._acessorio()
        r = self._remessa(loc, [(a, 1)])
        self.assertEqual(r.tipo, "success", r.msg)
        # ...mas sem equipamento nem acessório continua recusada, como sempre
        r = self._remessa(loc, [])
        self.assertEqual(r.tipo, "danger")
        self.assertIn("ao menos um equipamento", r.msg)

    def test_remessa_com_equipamento_novo_e_acessorio_juntos(self):
        loc, cli, eq, item = self._contrato()
        outro = self._equipamento()
        a = self._acessorio(preco=10.0)
        r = self._remessa(loc, [(a, 2)], novo_equipamento_id=[outro], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[""])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_itens WHERE locacao_id=?", loc), 2)
        self.assertEqual(self._contrato_valores(loc)[0], 20.0)

    def test_acessorio_recusado_nao_grava_a_remessa(self):
        loc, *_ = self._contrato()
        sem_preco, valido = self._acessorio(preco=0), self._acessorio()
        casos = [([(99999999, 1)], "não existe mais"), ([(sem_preco, 1)], "sem preço"), ([(valido, -1)], "quantidade -1"), ([(valido, "x")], "número inteiro")]
        for acessorios, trecho in casos:
            numero = f"REC-{self._n()}"
            r = self._remessa(loc, acessorios, numero=numero)
            self.assertEqual(r.tipo, "danger", (acessorios, r.msg))
            self.assertIn(trecho, r.msg)
            self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE numero=?", numero), 0)
        self.assertEqual(self._linhas(loc), [])

    def test_so_a_remessa_leva_acessorios(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio()
        dados = self._dados_relatorio("devolucao_parcial", f"DP-{self._n()}", "2026-09-05T10:00", [(item, 2, "")])
        dados.update({"acessorio_id": [a], "acessorio_qtd": [3], "acessorio_linha": [""]})
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/novo", dados)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._linhas(loc), [])
        self.assertEqual(self._contrato_valores(loc)[0], 0)

    def test_acessorio_nao_entra_no_saldo_do_contrato(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio()
        self._remessa(loc, [(a, 5)])
        conn = database_mod.get_connection()
        try:
            itens, em_posse = calcular_saldo_locacao(conn, loc)
        finally:
            conn.close()
        self.assertEqual((len(itens), em_posse), (1, 10))

    # ---------------------------------------------------------------------------------- cobrança
    def test_o_acessorio_da_remessa_e_cobrado_uma_vez_com_a_primeira_devolucao(self):
        loc, cli, eq, item = self._contrato()
        outro_cli = self._cliente()
        r, gemeo = self._gerar(outro_cli, [(eq, 10, "semana")])                        # o mesmo contrato, sem acessórios
        a = self._acessorio(preco=25.0)
        self._remessa(loc, [(a, 2)], data="2026-09-02T10:00")
        self._relatorio(loc, "devolucao_total", "DT-A", "2026-09-04T10:00", [(item, 10)])
        self._relatorio(gemeo, "devolucao_total", "DT-B", "2026-09-04T10:00", [(self._itens(gemeo)[0], 10)])
        com = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item)
        sem = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", self._itens(gemeo)[0])
        self.assertEqual(round(com - sem, 2), 50.0)
        conn = database_mod.get_connection()
        try:
            textos = list(calcular_valores_devolucoes(conn, loc)["explicacoes"].values())
        finally:
            conn.close()
        self.assertEqual(sum("acessórios do contrato: R$ 50,00" in t for t in textos), 1)
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")

    def test_com_devolucao_ja_lancada_o_valor_dela_sobe_e_o_sistema_avisa(self):
        loc, cli, eq, item = self._contrato()
        self._relatorio(loc, "devolucao_parcial", "DP-1", "2026-09-03T10:00", [(item, 4)])
        antes = self._um("SELECT valor_calculado FROM relatorio_movimentacoes WHERE locacao_item_id=?", item)
        a = self._acessorio(preco=25.0)
        r = self._remessa(loc, [(a, 2)], data="2026-09-04T10:00")
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("Relatório registrado.", r.msg)
        self.assertIn("entram na cobrança da devolução que leva o 1º item do contrato", r.msg)
        self.assertEqual(round(self._um("SELECT valor_calculado FROM relatorio_movimentacoes WHERE locacao_item_id=?", item) - antes, 2), 50.0)

    # ---------------------------------------------------------------------------------- corrigir
    def test_corrigir_a_remessa_troca_so_os_acessorios_dela(self):
        loc, cli, eq, item = self._contrato()
        da_calculadora, a1, a2 = self._acessorio(preco=5.0), self._acessorio(preco=25.0), self._acessorio(preco=12.5)
        numero_contrato = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        self._editar_contrato(loc, cli, numero_contrato, [(item, eq, 10, "semana")], acessorio_id=[da_calculadora], acessorio_qtd=[4], acessorio_linha=[""])
        self._remessa(loc, [(a1, 2)], numero="RM-C")
        rid = self._id_da_remessa(loc, "RM-C")
        base = self._contrato_valores(loc)                                              # 20 (da Calculadora) + 50 (desta remessa)
        self.assertEqual(base[0], 70.0)
        propria = self._um("SELECT id FROM locacao_acessorios WHERE relatorio_id=?", rid)
        self._sql("UPDATE equipamentos SET preco_venda=30 WHERE id=?", a1)                # o catálogo subiu: o preço combinado da linha fica
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", dict(
            self._dados_relatorio("remessa", "RM-C", "2026-09-05T10:00"), acessorio_id=[a1, a2], acessorio_qtd=[3, 2], acessorio_linha=[propria, ""]))
        self.assertEqual(r.status, 303, r.msg)
        self.assertEqual(r.tipo, "success", r.msg)
        linhas = self._linhas(loc)
        self.assertEqual((da_calculadora, 4, 5.0, 20.0, None), linhas[0])                # a da Calculadora não foi tocada
        self.assertEqual({(a1, 3, 25.0, 75.0, rid), (a2, 2, 12.5, 25.0, rid)}, set(linhas[1:]))
        acess, original, total = self._contrato_valores(loc)
        self.assertEqual((acess, original), (120.0, round(base[1] - 50.0 + 100.0, 2)))
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc), total)

    def test_corrigir_tirando_todos_os_acessorios_da_remessa(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio(preco=25.0)
        antes = self._contrato_valores(loc)
        r = self._remessa(loc, [(a, 2)], numero="RM-T", mov=[(item, 1, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._id_da_remessa(loc, "RM-T")
        self.assertEqual(self._contrato_valores(loc)[0], 50.0)
        # corrigida sem nenhuma linha de acessório (e mantendo o equipamento da remessa): os acessórios saem e o valor volta
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", self._dados_relatorio("remessa", "RM-T", "2026-09-05T10:00", [(item, 1, "semana")]))
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._linhas(loc), [])
        self.assertEqual(self._contrato_valores(loc), antes)

    def test_corrigir_uma_remessa_so_de_acessorios_deixando_a_vazia_e_recusado(self):
        loc, *_ = self._contrato()
        a = self._acessorio(preco=25.0)
        self._remessa(loc, [(a, 2)], numero="RM-Z")
        rid = self._id_da_remessa(loc, "RM-Z")
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", self._dados_relatorio("remessa", "RM-Z", "2026-09-05T10:00"))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("ao menos um equipamento", r.msg)
        self.assertEqual(len(self._linhas(loc)), 1, "nada mudou")

    def test_mudar_o_tipo_da_remessa_tira_os_acessorios_dela(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio(preco=25.0)
        antes = self._contrato_valores(loc)
        self._remessa(loc, [(a, 2)], numero="RM-X")
        rid = self._id_da_remessa(loc, "RM-X")
        dados = self._dados_relatorio("devolucao_parcial", "RM-X", "2026-09-05T10:00", [(item, 1, "")])
        dados.update({"acessorio_id": [a], "acessorio_qtd": [2], "acessorio_linha": [self._um("SELECT id FROM locacao_acessorios WHERE relatorio_id=?", rid)]})
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", dados)
        self.assertEqual(r.status, 303, r.msg)
        self.assertEqual(self._linhas(loc), [])
        self.assertEqual(self._contrato_valores(loc)[0:2], antes[0:2])

    def test_a_tela_de_correcao_traz_os_acessorios_da_remessa_e_a_versao_muda(self):
        loc, *_ = self._contrato()
        a = self._acessorio(preco=25.0)
        self._remessa(loc, [(a, 2)], numero="RM-V")
        rid = self._id_da_remessa(loc, "RM-V")
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}/editar").corpo
        da_remessa = json.loads(re.search(r'"acessoriosDaRemessa": (\[.*?\]), "locacaoId"', pagina, re.S).group(1))
        self.assertEqual([(x["equipamento_id"], x["quantidade"], x["valor_unitario"]) for x in da_remessa], [(a, 2, 25.0)])
        versao = TOKEN.search(pagina).group(1)
        # outra pessoa muda a quantidade; quem abriu antes é avisado
        propria = self._um("SELECT id FROM locacao_acessorios WHERE relatorio_id=?", rid)
        self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", dict(self._dados_relatorio("remessa", "RM-V", "2026-09-05T10:00"), acessorio_id=[a], acessorio_qtd=[5], acessorio_linha=[propria]))
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", dict(self._dados_relatorio("remessa", "RM-V", "2026-09-05T10:00"), versao=versao))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("alterado por outra pessoa", r.msg)

    # ---------------------------------------------------------------------------------- excluir
    def test_excluir_a_remessa_leva_os_acessorios_e_o_valor_acompanha(self):
        loc, *_ = self._contrato()
        a = self._acessorio(preco=25.0)
        antes = self._contrato_valores(loc)
        self._remessa(loc, [(a, 2)], numero="RM-D")
        rid = self._id_da_remessa(loc, "RM-D")
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/excluir")
        self.assertEqual((r.tipo, r.msg), ("success", "Relatório excluído."))
        self.assertEqual(self._linhas(loc), [])
        self.assertEqual(self._contrato_valores(loc), antes)
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc), antes[2])

    def test_excluir_nao_deixa_o_contrato_abaixo_do_ja_pago(self):
        loc, *_ = self._contrato()
        a = self._acessorio(preco=25.0)
        self._remessa(loc, [(a, 2)], numero="RM-P")
        rid = self._id_da_remessa(loc, "RM-P")
        total = self._contrato_valores(loc)[2]
        self._sql("UPDATE relatorios_devolucao SET valor_pago=? WHERE locacao_id=? AND id<>?", 0, loc, rid)
        # pagamento que só cabe com os acessórios no contrato
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": str(total), "data": "2026-09-06", "forma_pagamento": "PIX"})
        self.assertEqual(self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE conta_receber_id=?", conta), total, r.msg)
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/excluir")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("pagamento registrado", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE id=?", rid), 1)
        self.assertEqual(len(self._linhas(loc)), 1)
        self.assertEqual(self._contrato_valores(loc)[0], 50.0)

    # ---------------------------------------------------------------------------------- telas que mostram
    def test_a_ficha_do_relatorio_e_a_do_contrato_mostram_os_acessorios_da_remessa(self):
        loc, *_ = self._contrato()
        a = self._acessorio(nome="Ponteira da Remessa", preco=25.0)
        self._remessa(loc, [(a, 2)], numero="RM-F")
        rid = self._id_da_remessa(loc, "RM-F")
        relatorio = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}").corpo
        self.assertIn("Acessórios entregues nesta remessa", relatorio)
        self.assertIn("Ponteira da Remessa", relatorio)
        contrato = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Ponteira da Remessa <span class=\"faint\">(remessa RM-F)</span>", contrato)
        # no Histórico do contrato, a remessa só de acessórios mostra o que entregou (e não "sem itens registrados")
        historico = contrato.split("Histórico")[-1]
        self.assertIn("2x Ponteira da Remessa (acessório)", historico)
        self.assertNotIn("sem itens registrados", historico)

    def test_remessa_com_equipamento_e_acessorio_junta_os_dois_no_historico(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio(nome="Broca do Historico", preco=10.0)
        self._remessa(loc, [(a, 3)], numero="RM-H", mov=[(item, 1, "semana")])
        historico = self._pedido("GET", f"/locacoes/{loc}").corpo.split("Histórico")[-1]
        self.assertRegex(historico, r"1x [^<,]+,\s*3x Broca do Historico \(acessório\)")

    def test_remessa_sem_acessorios_nao_ganha_o_cartao(self):
        loc, cli, eq, item = self._contrato()
        outro = self._equipamento()
        self._remessa(loc, [], numero="RM-S", novo_equipamento_id=[outro], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[""])
        rid = self._id_da_remessa(loc, "RM-S")
        self.assertNotIn("Acessórios entregues", self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}").corpo)

    def test_editar_o_contrato_pela_calculadora_nao_perde_a_origem_da_remessa(self):
        loc, cli, eq, item = self._contrato()
        a = self._acessorio(preco=25.0)
        self._remessa(loc, [(a, 2)], numero="RM-E")
        rid = self._id_da_remessa(loc, "RM-E")
        propria = self._um("SELECT id FROM locacao_acessorios WHERE relatorio_id=?", rid)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, cli, numero, [(item, eq, 10, "semana")], acessorio_id=[a], acessorio_qtd=[3], acessorio_linha=[propria])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._linhas(loc), [(a, 3, 25.0, 75.0, rid)])


class TestFuncaoGravarDaRemessa(unittest.TestCase):
    def test_so_a_variacao_desta_remessa_mexe_no_contrato(self):
        import sqlite3
        from app.database import SCHEMA_PATH
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
        self.addCleanup(conn.close)
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('C')").lastrowid
        loc = conn.execute("INSERT INTO locacoes (cliente_id, numero_contrato, origem, valor_original, valor_total, acessorios) VALUES (?, 'X', 'sistema', 100, 100, 30)", (cli,)).lastrowid
        rel = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'remessa', 'R1', '2026-09-02 10:00')", (loc,)).lastrowid
        acess = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_venda) VALUES ('Broca', 'venda', 10)").lastrowid
        linha = {"equipamento_id": acess, "descricao": "Broca", "quantidade": 2, "valor_unitario": 10.0, "valor_total": 20.0}
        self.assertEqual(gravar_acessorios_da_remessa(conn, loc, rel, [linha]), 20.0)
        self.assertEqual(tuple(conn.execute("SELECT acessorios, valor_original FROM locacoes WHERE id=?", (loc,)).fetchone()), (50.0, 120.0))
        self.assertEqual(gravar_acessorios_da_remessa(conn, loc, rel, [dict(linha, quantidade=1, valor_total=10.0)]), -10.0)
        self.assertEqual(tuple(conn.execute("SELECT acessorios, valor_original FROM locacoes WHERE id=?", (loc,)).fetchone()), (40.0, 110.0))
        self.assertEqual(gravar_acessorios_da_remessa(conn, loc, rel, [dict(linha, quantidade=1, valor_total=10.0)]), 0.0)       # igual: nada muda
        self.assertEqual(gravar_acessorios_da_remessa(conn, loc, rel, []), -10.0)
        self.assertEqual(tuple(conn.execute("SELECT acessorios, valor_original FROM locacoes WHERE id=?", (loc,)).fetchone()), (30.0, 100.0))
        self.assertEqual(len(acessorios_do_contrato(conn, loc)), 0)
        # apagar a remessa (sem passar pela função) leva as linhas dela, pelo banco
        gravar_acessorios_da_remessa(conn, loc, rel, [linha])
        conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (rel,))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM locacao_acessorios").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
