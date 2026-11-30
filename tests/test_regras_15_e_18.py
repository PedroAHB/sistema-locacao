"""Testes de duas regras de negócio, depois de conferir as regras de negócio uma a uma:

- Regra 15: o contrato marcado como "Não devolvido" COBRA o equipamento que ficou com o cliente, pelos dias do início até o dia da marcação (a opção mais barata de faixas,
  como numa devolução), junto com o frete, o acréscimo, o desconto e os acessórios quando nenhuma devolução os levou. O cliente segue inativo e com restrição. Antes o
  contrato ficava só com o valor do que voltou (R$ 0,00 se nada voltou).
- Regra 18: a ficha do cliente com restrição ganha o botão "Liberar restrição", com motivo obrigatório e registro na Atividade (antes nenhuma tela tirava a restrição).

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_regras_15_e_18
"""
import json
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.faturamento import faturamento_por_equipamento, faturamento_por_mes
from app.routers import clientes, locacoes
from app.utils import (
    calcular_valores_devolucoes, cobranca_do_nao_devolvido, contas_do_contrato, marcar_nao_devolvido, recalcular_valor_total_contrato, recalcular_valores_devolucoes,
    valor_exibicao_locacao, valor_realizado_do_contrato, valores_de_exibicao, verificar_restricao_do_cliente,
)
from app.utils.cobranca import calcular_valor_item

ROÇADEIRA = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 130.0, "preco_semana": 270.0, "preco_quinzena": 340.0, "preco_mes": 430.0}
DIESEL = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 255.0, "preco_semana": 480.0, "preco_quinzena": 670.0, "preco_mes": 820.0}
CAVALETES = {"tipo_precificacao": "por_peca_dia", "preco_diaria": 5.5, "preco_semana": 2.0, "preco_quinzena": 1.00, "preco_mes": 0.62}


class _NoCloseConnection(sqlite3.Connection):
    """As rotas fecham a conexão ao final; o close() desta conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _RequestFake:
    class state:
        usuario = "admin"


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    return _consulta(resposta).get("tipo", [""])[0]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self._n = 0
        for modulo in (locacoes, clientes):
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def contrato(self, itens, inicio="2026-09-01 08:00", termino="2026-09-08 08:00", frete=0, desconto=0, acrescimo=0, acessorios=0):
        """Contrato do sistema com os itens [(preços, quantidade, período)]. Devolve (id do contrato, [ids dos itens], valor assinado)."""
        self._n += 1
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Construtora X')").lastrowid
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista,
                                     valor_total, valor_original, frete, desconto, acrescimo, acessorios)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', ?, ?, ?, 0, 0, ?, ?, ?, ?)""",
            (cli, f"C-{self._n}", inicio[:10], inicio, termino, frete, desconto, acrescimo, acessorios)).lastrowid
        ids, total = [], 0.0
        for precos, quantidade, periodo in itens:
            eq = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Equipamento', 'Cat', 'locacao')").lastrowid
            valor = calcular_valor_item(precos, quantidade, periodo)
            total += valor
            ids.append(self.conn.execute(
                """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado, precos_json)
                   VALUES (?, ?, 'Equipamento', ?, ?, ?, ?, ?)""",
                (loc, eq, quantidade, periodo, precos[f"preco_{periodo}"], valor, json.dumps(precos))).lastrowid)
        original = round(total - desconto + acrescimo + frete + acessorios, 2)
        self.conn.execute("UPDATE locacoes SET valor_original=?, valor_total=? WHERE id=?", (original, original, loc))
        recalcular_valor_total_contrato(self.conn, loc)
        return loc, ids, original

    def relatorio(self, loc, tipo, quando, movs):
        self._n += 1
        rel = self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
                                (loc, tipo, f"R-{self._n}", quando)).lastrowid
        for item, quantidade in movs:
            self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)", (rel, item, quantidade))
        recalcular_valores_devolucoes(self.conn, loc)
        recalcular_valor_total_contrato(self.conn, loc)
        return rel

    def marcar(self, loc, em="2026-10-01 08:00"):
        """Marca como não devolvido e põe a data da marcação num dia certo (a função usa o agora, e o teste precisa de uma conta fixa)."""
        erro, info = marcar_nao_devolvido(self.conn, loc)
        self.assertIsNone(erro)
        self.conn.execute("UPDATE locacoes SET data_devolucao_real=? WHERE id=?", (em, loc))
        recalcular_valor_total_contrato(self.conn, loc)
        return info

    def linha(self, loc):
        return self.conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()

    def conta(self, loc):
        return self.conn.execute("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=? AND status <> 'cancelado'", (loc,)).fetchone()


class TestCobrancaDoNaoDevolvido(Base):
    def _exemplo(self):
        """Roçadeira (1ª linha) + 20 cavaletes, frete R$ 80. Os cavaletes voltam em 04/09 (3 dias = R$ 280); a roçadeira não volta e é marcada em 01/10 (1 mês = R$ 430)."""
        loc, (bet, andi), original = self.contrato([(ROÇADEIRA, 1, "semana"), (CAVALETES, 20, "semana")], frete=80)
        self.relatorio(loc, "devolucao_parcial", "2026-09-04 10:00", [(andi, 20)])
        return loc, bet, andi, original

    def test_o_exemplo_vale_790(self):
        loc, _bet, _andi, original = self._exemplo()
        self.assertEqual(original, 630.0)
        info = self.marcar(loc)
        nd = cobranca_do_nao_devolvido(self.conn, loc)
        self.assertEqual(nd["total"], 510.0)                          # roçadeira R$ 430 + frete R$ 80
        self.assertEqual(nd["extras"], 80.0)
        self.assertEqual(info["em_posse"], 1)
        self.assertEqual(valor_realizado_do_contrato(self.conn, loc), 790.0)          # R$ 280 que voltaram + R$ 510
        self.assertEqual(valor_exibicao_locacao(self.conn, self.linha(loc)), 790.0)
        conta = self.conta(loc)
        self.assertEqual((conta["valor"], conta["valor_pago"], conta["status"]), (790.0, 0.0, "aberto"))
        self.assertEqual(self.linha(loc)["status_financeiro"], "nao_recebido")

    def test_o_cliente_continua_inativo_e_com_restricao(self):
        loc, *_ = self._exemplo()
        self.marcar(loc)
        cliente = self.conn.execute("SELECT restricao, ativo FROM clientes").fetchone()
        self.assertEqual((cliente["restricao"], cliente["ativo"]), (1, 0))

    def test_o_equipamento_nao_voltou_a_cobrança_nao_o_devolve(self):
        """A cobrança não tira a peça da posse do cliente: o estoque e a situação "Não devolvido" seguem como eram."""
        from app.utils import calcular_saldo_locacao, status_do_contrato
        loc, *_ = self._exemplo()
        self.marcar(loc)
        self.assertEqual(calcular_saldo_locacao(self.conn, loc)[1], 1)
        self.assertEqual(status_do_contrato(self.conn, loc), "nao_devolvido")

    def test_nada_voltou_cobra_o_contrato_inteiro_pelos_dias(self):
        loc, _ids, original = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.assertEqual(original, 270.0)
        self.marcar(loc)                                              # 01/09 a 01/10 = 1 mês
        self.assertEqual(valor_exibicao_locacao(self.conn, self.linha(loc)), 430.0)
        self.assertEqual(self.conta(loc)["valor"], 430.0)

    def test_o_frete_nao_entra_de_novo_se_uma_devolucao_ja_o_levou(self):
        loc, (bet, andi), _ = self.contrato([(ROÇADEIRA, 2, "semana"), (CAVALETES, 20, "semana")], frete=80)
        self.relatorio(loc, "devolucao_parcial", "2026-09-04 10:00", [(bet, 1)])     # a 1ª roçadeira traz o 1º item: leva o frete (R$ 270 + R$ 80)
        self.marcar(loc)
        nd = cobranca_do_nao_devolvido(self.conn, loc)
        self.assertEqual(nd["extras"], 0.0)
        self.assertEqual(nd["por_item"][bet]["valor"], 430.0)         # a 2ª roçadeira, 1 mês
        self.assertEqual(nd["por_item"][andi]["valor"], 372.0)        # 20 cavaletes por 1 mês (R$ 0,62 × 30 dias × 20)
        self.assertEqual(nd["total"], 802.0)
        self.assertEqual(valor_realizado_do_contrato(self.conn, loc), 350.0 + 802.0)

    def test_se_o_cliente_devolve_depois_a_cobranca_volta_a_ser_a_da_devolucao_normal(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc)
        self.assertEqual(valor_exibicao_locacao(self.conn, self.linha(loc)), 430.0)
        self.relatorio(loc, "devolucao_total", "2026-09-20 10:00", [(bet, 1)])        # voltou em 20/09 (19 dias = R$ 430, 1 mês)
        self.assertEqual(cobranca_do_nao_devolvido(self.conn, loc)["total"], 0.0)
        self.assertEqual(valor_exibicao_locacao(self.conn, self.linha(loc)), 430.0)
        # devolvido mais cedo: 5 dias valem a semana (R$ 270), não o mês da marcação
        loc2, (bet2,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc2)
        self.relatorio(loc2, "devolucao_total", "2026-09-05 10:00", [(bet2, 1)])
        self.assertEqual(valor_exibicao_locacao(self.conn, self.linha(loc2)), 270.0)

    def test_contrato_encerrado_sozinho_nao_tem_cobranca_de_nao_devolvido_nem_refaz_a_conta(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.relatorio(loc, "devolucao_total", "2026-09-05 10:00", [(bet, 1)])
        self.assertEqual(self.linha(loc)["status_operacional"], "encerrado")
        with mock.patch.object(contas_do_contrato, "calcular_valores_devolucoes", side_effect=AssertionError("não devia refazer a conta")):
            self.assertEqual(cobranca_do_nao_devolvido(self.conn, loc)["total"], 0.0)

    def test_troca_por_outro_equipamento_nao_devolvido_cobra_tambem_os_dias_da_peca_que_saiu(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        # a troca e o item que entra no lugar nascem juntos (como no sistema): sem isso o contrato se encerraria no meio do caminho
        troca = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'troca_parcial', 'T-1', '2026-09-04 10:00')", (loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 1)", (troca, bet))
        eq = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Diesel', 'Cat', 'locacao')").lastrowid
        self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, precos_json, troca_relatorio_id, troca_item_original_id)
               VALUES (?, ?, 'Diesel', 1, ?, ?, ?)""", (loc, eq, json.dumps(DIESEL), troca, bet))
        recalcular_valores_devolucoes(self.conn, loc)
        recalcular_valor_total_contrato(self.conn, loc)
        self.marcar(loc, em="2026-09-08 10:00")                       # a Diesel ficou 4 dias (R$ 480) e a peça que saiu, 3 dias (R$ 270)
        self.assertEqual(cobranca_do_nao_devolvido(self.conn, loc)["total"], 750.0)

    def test_valor_do_lote_e_igual_ao_de_cada_contrato(self):
        loc, *_ = self._exemplo()
        self.marcar(loc)
        normal, _ids, _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        linhas = self.conn.execute("SELECT * FROM locacoes ORDER BY id").fetchall()
        esperado = {l["id"]: valor_exibicao_locacao(self.conn, l) for l in linhas}
        with mock.patch.object(contas_do_contrato, "MINIMO_PARA_CALCULAR_EM_LOTE", 1):
            self.assertEqual(valores_de_exibicao(self.conn, linhas), esperado)
        self.assertEqual(esperado[loc], 790.0)
        self.assertEqual(esperado[normal], 270.0)

    def test_sem_data_de_marcacao_nao_cobra_nada(self):
        loc, *_ = self._exemplo()
        self.marcar(loc)
        self.conn.execute("UPDATE locacoes SET data_devolucao_real=NULL WHERE id=?", (loc,))
        self.assertEqual(cobranca_do_nao_devolvido(self.conn, loc)["total"], 0.0)


class TestFaturamentoDoNaoDevolvido(Base):
    def test_o_equipamento_que_nao_voltou_e_faturado_no_mes_da_marcacao(self):
        loc, (bet, andi), _ = self.contrato([(ROÇADEIRA, 1, "semana"), (CAVALETES, 20, "semana")], frete=80)
        self.relatorio(loc, "devolucao_parcial", "2026-09-04 10:00", [(andi, 20)])
        self.marcar(loc, em="2026-10-01 08:00")
        meses = {m["mes"]: m for m in faturamento_por_mes(self.conn)}
        self.assertEqual(meses["2026-09"]["faturado"], 280.0)
        self.assertEqual((meses["2026-09"]["devolucoes"], meses["2026-09"]["contratos"]), (1, 1))
        self.assertEqual(meses["2026-10"]["faturado"], 510.0)                        # roçadeira R$ 430 + frete R$ 80
        self.assertEqual((meses["2026-10"]["devolucoes"], meses["2026-10"]["contratos"]), (0, 1))   # não é uma devolução

    def test_por_equipamento_bate_com_o_do_mes_e_separa_o_frete(self):
        loc, (bet, andi), _ = self.contrato([(ROÇADEIRA, 1, "semana"), (CAVALETES, 20, "semana")], frete=80)
        self.relatorio(loc, "devolucao_parcial", "2026-09-04 10:00", [(andi, 20)])
        self.marcar(loc)
        linhas = faturamento_por_equipamento(self.conn)
        self.assertEqual(round(sum(l["faturado"] for l in linhas), 2), 790.0)
        self.assertEqual(round(sum(m["faturado"] for m in faturamento_por_mes(self.conn)), 2), 790.0)
        frete = [l for l in linhas if l["tipo"] == "frete"]
        self.assertEqual(len(frete), 1)
        self.assertEqual(frete[0]["faturado"], 80.0)
        pecas = sum(l["pecas"] or 0 for l in linhas if l["tipo"] == "equipamento")
        self.assertEqual(pecas, 20)                                                  # só as peças que voltaram: a roçadeira não foi devolvida

    def test_janela_de_datas_so_pega_o_mes_da_marcacao(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc, em="2026-10-01 08:00")
        self.assertEqual(faturamento_por_mes(self.conn, "2026-09-01", "2026-09-30"), [])
        self.assertEqual([m["faturado"] for m in faturamento_por_mes(self.conn, "2026-10-01", "2026-10-31")], [430.0])
        self.assertEqual(faturamento_por_mes(self.conn, "2026-11-01", ""), [])

    def test_cortesia_nao_entra(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc)
        self.conn.execute("UPDATE locacoes SET status_financeiro='cortesia' WHERE id=?", (loc,))
        self.assertEqual(faturamento_por_mes(self.conn), [])


class TestMarcarNaRota(Base):
    def test_a_mensagem_e_o_registro_dizem_quanto_foi_cobrado(self):
        loc, (bet, andi), _ = self.contrato([(ROÇADEIRA, 1, "semana"), (CAVALETES, 20, "semana")], frete=80)
        self.relatorio(loc, "devolucao_parcial", "2026-09-04 10:00", [(andi, 20)])
        with self.assertLogs("locacao", level="WARNING") as registro:
            resp = locacoes.marcar_contrato_nao_devolvido(_RequestFake(), loc)
        self.assertEqual(_tipo(resp), "success")
        self.assertIn("foi cobrado pelos dias até hoje", _msg(resp))
        self.assertIn("restrição", _msg(resp))
        texto = " ".join(registro.output)
        self.assertIn("[ATIVIDADE]", texto)
        self.assertIn("marcado como não devolvido por admin", texto)
        self.assertIn("cobrados em R$", texto)

    def test_a_ficha_mostra_a_linha_do_equipamento_nao_devolvido(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc)
        nd = calcular_valores_devolucoes(self.conn, loc)["nao_devolvido"]
        html = _render("locacoes_detalhe.html", locacao=dict(self.linha(loc), cliente_nome="Construtora X", cliente_id=1), itens=[], acessorios=[], pendencias=[], historico=[],
                       nao_devolvido=nd, financeiro={"valor_realizado": nd["total"], "valor_pago": 0, "valor_em_aberto": nd["total"], "valor_pago_relatorios": 0,
                                                     "valor_pago_financeiro": 0},
                       valor_exibicao=nd["total"], contas_contrato=[], renovacoes=[], saldo_itens=[], saldo_total_em_posse=1, os_contrato=[], remessa_cobrada={},
                       previa_renovacao_json="{}", periodo_nomes={}, equipamentos_catalogo=[], hoje_iso="2026-10-13", pode_marcar_nao_devolvido=False,
                       status_label=("Não devolvido", "pill-bad"))
        self.assertIn("Equipamento não devolvido", html)
        self.assertIn("R$ 430,00", html)


def _render(nome, **ctx):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template(nome).render(**ctx)


class TestLiberarRestricao(Base):
    def _cliente(self, ativo=0, restricao=1, motivo="Contrato com pagamento não recebido"):
        return self.conn.execute("INSERT INTO clientes (nome, ativo, restricao, restricao_motivo) VALUES ('Construtora Y', ?, ?, ?)",
                                 (ativo, restricao, motivo)).lastrowid

    def _estado(self, cid):
        r = self.conn.execute("SELECT restricao, restricao_motivo, ativo FROM clientes WHERE id=?", (cid,)).fetchone()
        return (r["restricao"], r["restricao_motivo"], r["ativo"])

    def test_libera_com_motivo_e_reativa(self):
        cid = self._cliente()
        with self.assertLogs("locacao", level="WARNING") as registro:
            resp = clientes.liberar_restricao(_RequestFake(), cid, motivo="pagou a dívida em 10/10, liberado pela diretoria", reativar="1")
        self.assertEqual(_tipo(resp), "success")
        self.assertIn("Restrição liberada", _msg(resp))
        self.assertEqual(self._estado(cid), (0, None, 1))
        texto = " ".join(registro.output)
        self.assertIn("[ATIVIDADE]", texto)
        self.assertIn("liberada por admin", texto)
        self.assertIn("Contrato com pagamento não recebido", texto)          # a restrição que saiu
        self.assertIn("pagou a dívida", texto)                                # o motivo da liberação

    def test_sem_marcar_reativar_o_cliente_continua_inativo_e_avisa(self):
        cid = self._cliente()
        resp = clientes.liberar_restricao(_RequestFake(), cid, motivo="pagou", reativar="")
        self.assertEqual(self._estado(cid), (0, None, 0))
        self.assertIn("continua inativo", _msg(resp))

    def test_sem_motivo_nao_libera(self):
        cid = self._cliente()
        for motivo in ("", "   ", None):
            resp = clientes.liberar_restricao(_RequestFake(), cid, motivo=motivo, reativar="1")
            self.assertEqual(_tipo(resp), "danger")
            self.assertIn("motivo", _msg(resp).lower())
        self.assertEqual(self._estado(cid), (1, "Contrato com pagamento não recebido", 0))

    def test_motivo_comprido_demais_e_recusado(self):
        cid = self._cliente()
        resp = clientes.liberar_restricao(_RequestFake(), cid, motivo="x" * 201, reativar="")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(self._estado(cid)[0], 1)

    def test_cliente_sem_restricao_so_avisa(self):
        cid = self._cliente(ativo=1, restricao=0, motivo=None)
        resp = clientes.liberar_restricao(_RequestFake(), cid, motivo="qualquer", reativar="1")
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("não tem restrição", _msg(resp))

    def test_cliente_que_nao_existe(self):
        resp = clientes.liberar_restricao(_RequestFake(), 9999, motivo="qualquer", reativar="")
        self.assertEqual(_tipo(resp), "danger")

    def test_depois_de_liberado_o_contrato_novo_nao_pede_excecao(self):
        cid = self._cliente(ativo=1)
        erro, _ = verificar_restricao_do_cliente(self.conn, cid, autorizou=False, motivo="")
        self.assertIn("restrição", erro)
        clientes.liberar_restricao(_RequestFake(), cid, motivo="pagou", reativar="")
        self.assertEqual(verificar_restricao_do_cliente(self.conn, cid, autorizou=False, motivo=""), (None, None))

    def test_a_restricao_que_o_nao_devolvido_cria_tambem_pode_ser_liberada(self):
        loc, (bet,), _ = self.contrato([(ROÇADEIRA, 1, "semana")])
        self.marcar(loc)
        cid = self.conn.execute("SELECT id FROM clientes").fetchone()[0]
        self.assertEqual(self._estado(cid)[0], 1)
        clientes.liberar_restricao(_RequestFake(), cid, motivo="o cliente devolveu a roçadeira", reativar="1")
        self.assertEqual(self._estado(cid), (0, None, 1))


CLIENTE = {"id": 7, "nome": "ACME", "tipo_pessoa": "PJ", "cpf_cnpj": None, "inscricao_identidade": None, "endereco": None, "cidade": None, "uf": None, "cep": None,
           "observacoes": None, "restricao": 0, "ativo": 1, "origem": "sistema", "status_revisao": "confirmado", "restricao_motivo": None}


def _ficha(**cliente):
    return _render("clientes_detalhe.html", cliente=dict(CLIENTE, **cliente), telefones=[], locacoes_linhas=[], contas=[], pendencias=[], total_aberto=0, total_locacoes=0,
                   pagina=1, total_paginas=1)


class TestFichaComRestricao(unittest.TestCase):
    def test_cliente_restrito_tem_o_formulario_de_liberar(self):
        html = _ficha(restricao=1, restricao_motivo="Contrato com pagamento não recebido", ativo=0)
        self.assertIn('action="/clientes/7/liberar-restricao"', html)
        self.assertIn('name="motivo"', html)
        self.assertIn("required", html[html.index('id="motivo-liberacao"'):html.index('id="motivo-liberacao"') + 120])
        self.assertRegex(html, r'name="reativar" value="1" checked')        # inativo: já vem marcado

    def test_cliente_restrito_e_ativo_nao_vem_com_reativar_marcado(self):
        html = _ficha(restricao=1, restricao_motivo="x", ativo=1)
        self.assertNotRegex(html, r'name="reativar" value="1" checked')

    def test_cliente_sem_restricao_nao_mostra_o_formulario(self):
        self.assertNotIn("liberar-restricao", _ficha())


if __name__ == "__main__":
    unittest.main()
