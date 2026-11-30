"""Testes: a aba Caixa do Financeiro ganha período e totais (MEL-07 da revisão geral das telas de 10/11/2026).

O defeito: a aba Caixa não tinha filtro e os cartões do topo somam tudo desde o começo (R$ 46.328,14 de entradas no ensaio): quem quer saber "quanto entrou hoje" ou "como fechou o mês"
tinha de somar linha por linha.

A regra:
  - a aba Caixa tem o filtro de período (Todos, Hoje, Esta semana, Este mês, Período personalizado De/Até), o mesmo seletor das contas a receber e a pagar; vale para a lista (e para as
    páginas dela) e confere só o DIA do lançamento (um pagamento de conta guarda a hora junto: o último dia do período não pode perdê-lo);
  - um quadro "Resumo do caixa" mostra entradas, saídas e saldo de HOJE, de ESTE MÊS e do PERÍODO DA LISTA (ou "desde o começo", sem filtro); hoje e este mês não mudam com o filtro;
  - o total do quadro é o da lista inteira, não o da página; o pagamento digitado num relatório de contrato conta como entrada, no dia do relatório;
  - "desde o começo" é a mesma conta dos cartões do topo (agora com o nome "desde o começo" para ninguém tomar por total do período);
  - as outras abas não mudam.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_caixa_com_periodo_e_totais
"""
import re
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.caixa import resumo_do_caixa
from app.routers import financeiro as financeiro_router
from tests.ajuda_servidor import BaseComServidor


def _reais(texto):
    """'R$ 1.234,50' (ou 'R$ -30,00') -> 1234.5."""
    return float(re.sub(r"[^\d,\-]", "", texto).replace(",", "."))


class TestResumoDoCaixa(unittest.TestCase):
    """A função que soma o caixa (em banco de memória, sem servidor)."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(Path(database_mod.SCHEMA_PATH).read_text(encoding="utf-8"))

    def _mov(self, tipo, valor, data):
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data) VALUES (?, ?, ?)", (tipo, valor, data))

    def test_soma_entradas_saidas_e_saldo(self):
        self._mov("entrada", 100, "2026-03-05")
        self._mov("entrada", 50.5, "2026-03-06")
        self._mov("saida", 30.25, "2026-03-06")
        self.assertEqual(resumo_do_caixa(self.conn), {"entradas": 150.5, "saidas": 30.25, "saldo": 120.25})

    def test_caixa_vazio_e_tudo_zero(self):
        self.assertEqual(resumo_do_caixa(self.conn), {"entradas": 0.0, "saidas": 0.0, "saldo": 0.0})

    def test_centavos_exatos_sem_erro_de_ponto_flutuante(self):
        for _ in range(10):
            self._mov("entrada", 0.1, "2026-03-05")
        for _ in range(3):
            self._mov("saida", 0.2, "2026-03-05")
        self.assertEqual(resumo_do_caixa(self.conn), {"entradas": 1.0, "saidas": 0.6, "saldo": 0.4})

    def test_saldo_pode_ficar_negativo(self):
        self._mov("entrada", 10, "2026-03-05")
        self._mov("saida", 25, "2026-03-05")
        self.assertEqual(resumo_do_caixa(self.conn)["saldo"], -15.0)

    def test_o_periodo_inclui_o_primeiro_e_o_ultimo_dia_e_deixa_de_fora_os_vizinhos(self):
        for dia in ("2026-02-28", "2026-03-01", "2026-03-15", "2026-03-31", "2026-04-01"):
            self._mov("entrada", 10, dia)
        self.assertEqual(resumo_do_caixa(self.conn, "2026-03-01", "2026-03-31")["entradas"], 30.0)

    def test_so_o_dia_conta_a_hora_do_pagamento_nao_tira_o_ultimo_dia_do_periodo(self):
        self._mov("entrada", 40, "2026-03-31 18:30")
        self._mov("entrada", 5, "2026-04-01 00:05")
        self.assertEqual(resumo_do_caixa(self.conn, "2026-03-01", "2026-03-31")["entradas"], 40.0)

    def test_so_o_inicio_ou_so_o_fim_deixam_o_outro_lado_aberto(self):
        for dia in ("2026-01-10", "2026-03-10", "2026-06-10"):
            self._mov("entrada", 10, dia)
        self.assertEqual(resumo_do_caixa(self.conn, "2026-03-01", None)["entradas"], 20.0)
        self.assertEqual(resumo_do_caixa(self.conn, None, "2026-03-31")["entradas"], 20.0)
        self.assertEqual(resumo_do_caixa(self.conn, "", "")["entradas"], 30.0)

    def test_o_quadro_com_a_data_de_hoje_fixa_separa_hoje_do_mes_e_do_periodo(self):
        """Com "hoje" = 15/05/2026: hoje só tem o dia 15; o mês tem o dia 2 e o 15 (nunca o fim de abril nem o começo de junho); o período da lista tem o que o filtro disser."""
        class DataFixa(date):
            @classmethod
            def today(cls):
                return date(2026, 5, 15)
        for dia, valor in (("2026-04-30", 1), ("2026-05-02", 10), ("2026-05-15", 100), ("2026-06-01", 1000)):
            self._mov("entrada", valor, dia)
        with mock.patch.object(financeiro_router, "date", DataFixa), mock.patch("app.utils.apresentacao.date", DataFixa):
            linhas = financeiro_router._resumo_da_aba_caixa(self.conn, "2026-04-01", "2026-04-30")
        self.assertEqual([(nome, detalhe) for nome, detalhe, _ in linhas], [("Hoje", "15/05/2026"), ("Este mês", "05/2026"), ("Período da lista", "01/04/2026 a 30/04/2026")])
        self.assertEqual([r["entradas"] for _, _, r in linhas], [100.0, 110.0, 1.0])

    def test_o_rotulo_do_periodo_diz_so_o_que_foi_escolhido(self):
        rotulo = financeiro_router._rotulo_do_periodo_do_caixa
        self.assertEqual(rotulo(None, None), ("Tudo, desde o começo", ""))
        self.assertEqual(rotulo("2026-03-01", "2026-03-31"), ("Período da lista", "01/03/2026 a 31/03/2026"))
        self.assertEqual(rotulo("2026-03-01", None), ("Período da lista", "a partir de 01/03/2026"))
        self.assertEqual(rotulo(None, "2026-03-31"), ("Período da lista", "até 31/03/2026"))

    def test_o_pagamento_no_relatorio_de_contrato_entra_como_entrada_no_dia_do_relatorio(self):
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Fulano')").lastrowid
        loc = self.conn.execute("INSERT INTO locacoes (cliente_id, origem, numero_contrato) VALUES (?, 'sistema', 'C-1')", (cli,)).lastrowid
        self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'devolucao_parcial', 'R-1', '2026-03-20 10:00', 75)", (loc,))
        self.assertEqual(resumo_do_caixa(self.conn, "2026-03-01", "2026-03-31")["entradas"], 75.0)
        self.assertEqual(resumo_do_caixa(self.conn, "2026-04-01", "2026-04-30")["entradas"], 0.0)


class TestAbaCaixa(BaseComServidor):
    HOJE = date.today()
    ONTEM = HOJE - timedelta(days=1)
    MES_PASSADO = HOJE.replace(day=1) - timedelta(days=1)             # sempre no mês anterior

    def _caixa(self, consulta=""):
        return self._pedido("GET", "/financeiro?tab=movimentacoes" + consulta).corpo

    def _lancar(self, tipo, valor, data, descricao=None):
        self._sql("INSERT INTO movimentacoes (tipo, valor, data, descricao) VALUES (?, ?, ?, ?)", tipo, valor, str(data), descricao or f"Caixa teste {self._n()}")

    def _resumo(self, pagina):
        """{linha: (entradas, saídas, saldo)} do quadro 'Resumo do caixa', pela primeira palavra do rótulo (Hoje, Este mês, Período/Tudo)."""
        quadro = re.search(r'<table id="resumo-do-caixa">(.*?)</table>', pagina, re.S)
        self.assertIsNotNone(quadro, "o quadro 'Resumo do caixa' não apareceu")
        linhas = {}
        for tr in re.findall(r"<tr>(.*?)</tr>", quadro.group(1).split("<tbody>")[1], re.S):
            celulas = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
            linhas[celulas[0]] = tuple(_reais(c) for c in celulas[1:4])
        return linhas

    def _chave(self, resumo, comeco):
        achadas = [k for k in resumo if k.startswith(comeco)]
        self.assertEqual(len(achadas), 1, f"{comeco!r} em {list(resumo)}")
        return resumo[achadas[0]]

    def _descricoes(self, pagina):
        return re.findall(r"Caixa teste [\w-]+", pagina)

    def _periodo(self, inicio, fim):
        return f"&periodo_mov=personalizado&periodo_inicio_mov={inicio}&periodo_fim_mov={fim}"

    # ---------------------------------------------------------------- a tela
    def test_a_aba_caixa_tem_o_filtro_de_periodo_e_o_quadro_de_resumo(self):
        pagina = self._caixa()
        self.assertRegex(pagina, r'<select id="campo-periodo-mov" name="periodo_mov" data-filtro-periodo>')
        for valor, texto in (("", "Todos"), ("hoje", "Hoje"), ("semana", "Esta semana"), ("mes", "Este mês"), ("personalizado", "Período personalizado")):
            self.assertRegex(pagina, rf'<option value="{valor}"[^>]*>{texto}</option>')
        self.assertIn('name="periodo_inicio_mov"', pagina)
        self.assertIn('name="periodo_fim_mov"', pagina)
        self.assertIn('<input type="hidden" name="tab" value="movimentacoes">', pagina)
        resumo = self._resumo(pagina)
        self.assertEqual(len(resumo), 3)

    def test_as_outras_abas_nao_ganham_o_quadro_nem_o_filtro(self):
        for aba in ("receber", "pagar"):
            pagina = self._pedido("GET", f"/financeiro?tab={aba}").corpo
            self.assertNotIn('id="resumo-do-caixa"', pagina, aba)
            self.assertNotIn("periodo_mov", pagina, aba)

    def test_o_quadro_diz_hoje_este_mes_e_desde_o_comeco(self):
        rotulos = list(self._resumo(self._caixa()))
        self.assertTrue(rotulos[0].startswith("Hoje"), rotulos)
        self.assertIn(self.HOJE.strftime("%d/%m/%Y"), rotulos[0])
        self.assertTrue(rotulos[1].startswith("Este mês"), rotulos)
        self.assertIn(self.HOJE.strftime("%m/%Y"), rotulos[1])
        self.assertTrue(rotulos[2].startswith("Tudo, desde o começo"), rotulos)

    def test_o_quadro_diz_o_periodo_escolhido_com_as_datas(self):
        rotulos = list(self._resumo(self._caixa(self._periodo("2019-03-01", "2019-03-31"))))
        self.assertTrue(rotulos[2].startswith("Período da lista"), rotulos)
        self.assertIn("01/03/2019 a 31/03/2019", rotulos[2])

    # ---------------------------------------------------------------- os totais de hoje e do mês
    def test_hoje_e_este_mes_somam_so_o_que_e_deles(self):
        antes = self._resumo(self._caixa())
        self._lancar("entrada", 100, self.HOJE)
        self._lancar("saida", 30, self.HOJE)
        self._lancar("entrada", 7, self.MES_PASSADO)                             # nem hoje nem este mês
        depois = self._resumo(self._caixa())
        dif = lambda comeco: tuple(round(a - b, 2) for a, b in zip(self._chave(depois, comeco), self._chave(antes, comeco)))        # noqa: E731
        self.assertEqual(dif("Hoje"), (100.0, 30.0, 70.0))
        self.assertEqual(dif("Este mês"), (100.0, 30.0, 70.0))
        self.assertEqual(dif("Tudo"), (107.0, 30.0, 77.0))

    def test_o_primeiro_dia_do_mes_conta_no_mes_e_o_dia_anterior_nao(self):
        antes = self._resumo(self._caixa())
        self._lancar("entrada", 11, self.HOJE.replace(day=1))
        self._lancar("entrada", 13, self.MES_PASSADO)
        depois = self._resumo(self._caixa())
        mes = tuple(round(a - b, 2) for a, b in zip(self._chave(depois, "Este mês"), self._chave(antes, "Este mês")))
        self.assertEqual(mes[0], 11.0)

    def test_o_dia_de_hoje_com_hora_marcada_tambem_conta_hoje(self):
        antes = self._resumo(self._caixa())
        self._lancar("entrada", 21, f"{self.HOJE.isoformat()} 23:59")
        depois = self._resumo(self._caixa())
        self.assertEqual(round(self._chave(depois, "Hoje")[0] - self._chave(antes, "Hoje")[0], 2), 21.0)

    def test_hoje_e_este_mes_nao_mudam_com_o_filtro_da_lista(self):
        sem_filtro = self._resumo(self._caixa())
        com_filtro = self._resumo(self._caixa(self._periodo("2001-01-01", "2001-01-31")))
        self.assertEqual(self._chave(sem_filtro, "Hoje"), self._chave(com_filtro, "Hoje"))
        self.assertEqual(self._chave(sem_filtro, "Este mês"), self._chave(com_filtro, "Este mês"))

    def test_desde_o_comeco_e_o_mesmo_dos_cartoes_do_topo(self):
        self._lancar("entrada", 321.45, "2010-02-02")
        self._lancar("saida", 21.45, "2010-02-03")
        pagina = self._caixa()
        topo = re.findall(r'<div class="kpi[^"]*"><div class="v">(.*?)</div><div class="l">(.*?)</div></div>', pagina)
        entradas_do_topo = _reais(next(v for v, l in topo if l.startswith("entradas")))
        saldo_do_topo = _reais(next(v for v, l in topo if l.startswith("saldo")))
        todo = self._chave(self._resumo(pagina), "Tudo")
        self.assertEqual((todo[0], todo[2]), (entradas_do_topo, saldo_do_topo))

    def test_os_cartoes_do_topo_dizem_que_sao_desde_o_comeco(self):
        pagina = self._caixa()
        self.assertIn("entradas, desde o começo", pagina)
        self.assertIn("saldo desde o começo (entradas − saídas)", pagina)
        self.assertNotIn(">total de entradas<", pagina)

    # ---------------------------------------------------------------- o filtro da lista
    def test_o_periodo_personalizado_mostra_so_os_lancamentos_do_periodo_e_soma_so_eles(self):
        for dia, valor in (("2019-02-28", 1), ("2019-03-01", 10), ("2019-03-15", 20), ("2019-03-31", 40), ("2019-04-01", 80)):
            self._lancar("entrada", valor, dia, f"Caixa teste 2019-{dia}")
        self._lancar("saida", 5, "2019-03-20", "Caixa teste 2019-saida")
        pagina = self._caixa(self._periodo("2019-03-01", "2019-03-31"))
        self.assertEqual(sorted(self._descricoes(pagina)), ["Caixa teste 2019-2019-03-01", "Caixa teste 2019-2019-03-15", "Caixa teste 2019-2019-03-31", "Caixa teste 2019-saida"])
        self.assertEqual(self._chave(self._resumo(pagina), "Período"), (70.0, 5.0, 65.0))

    def test_lancamento_com_hora_no_ultimo_dia_do_periodo_aparece_e_soma(self):
        self._lancar("entrada", 33, "2018-07-31 18:30", "Caixa teste 2018-com-hora")
        pagina = self._caixa(self._periodo("2018-07-01", "2018-07-31"))
        self.assertIn("Caixa teste 2018-com-hora", pagina)
        self.assertEqual(self._chave(self._resumo(pagina), "Período")[0], 33.0)

    def test_so_a_data_inicial_ou_so_a_final_deixam_o_outro_lado_aberto(self):
        self._lancar("entrada", 3, "2017-05-10", "Caixa teste 2017-a")
        self._lancar("entrada", 4, "2017-06-10", "Caixa teste 2017-b")
        self._lancar("entrada", 5, "2017-07-10", "Caixa teste 2017-c")
        so_inicio = self._caixa("&periodo_mov=personalizado&periodo_inicio_mov=2017-06-01&periodo_fim_mov=")
        so_fim = self._caixa("&periodo_mov=personalizado&periodo_inicio_mov=&periodo_fim_mov=2017-06-30")
        self.assertIn("Caixa teste 2017-b", so_inicio)
        self.assertIn("Caixa teste 2017-c", so_inicio)
        self.assertNotIn("Caixa teste 2017-a", so_inicio)
        self.assertIn("Caixa teste 2017-a", so_fim)
        self.assertIn("Caixa teste 2017-b", so_fim)
        self.assertNotIn("Caixa teste 2017-c", so_fim)

    def test_hoje_mostra_so_os_lancamentos_de_hoje(self):
        self._lancar("entrada", 9, self.HOJE, "Caixa teste hoje-sim")
        self._lancar("entrada", 9, self.MES_PASSADO, "Caixa teste hoje-nao")
        pagina = self._caixa("&periodo_mov=hoje")
        self.assertIn("Caixa teste hoje-sim", pagina)
        self.assertNotIn("Caixa teste hoje-nao", pagina)
        self.assertRegex(self._resumo(pagina) and list(self._resumo(pagina))[2], r"^Período da lista")

    def test_este_mes_mostra_so_os_lancamentos_do_mes(self):
        self._lancar("entrada", 9, self.HOJE, "Caixa teste mes-sim")
        self._lancar("entrada", 9, self.MES_PASSADO, "Caixa teste mes-nao")
        pagina = self._caixa("&periodo_mov=mes")
        self.assertIn("Caixa teste mes-sim", pagina)
        self.assertNotIn("Caixa teste mes-nao", pagina)

    def test_periodo_que_nao_existe_vale_como_todos_sem_erro(self):
        self._lancar("entrada", 9, "2016-01-01", "Caixa teste 2016-sempre")
        r = self._pedido("GET", "/financeiro?tab=movimentacoes&periodo_mov=inventado")
        self.assertEqual(r.status, 200)
        self.assertTrue(list(self._resumo(r.corpo))[2].startswith("Tudo"))

    def test_periodo_sem_nada_diz_que_nao_ha_lancamento_naquele_periodo(self):
        pagina = self._caixa(self._periodo("1999-01-01", "1999-01-31"))
        self.assertIn("Nenhum lançamento no caixa neste período.", pagina)
        self.assertNotIn("Nenhum lançamento no caixa ainda", pagina)
        self.assertEqual(self._chave(self._resumo(pagina), "Período"), (0.0, 0.0, 0.0))

    def test_o_pagamento_do_relatorio_de_contrato_entra_na_lista_e_na_soma_do_dia_do_relatorio(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], inicio="2015-03-02T08:00", termino="2015-03-09T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", f"R-CAIXA-{self._n()}", "2015-03-05T10:00", [(item, 1, "")], valor_pago="64.50", confirmar_valor_pago="1")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        dentro = self._caixa(self._periodo("2015-03-01", "2015-03-31"))
        fora = self._caixa(self._periodo("2015-04-01", "2015-04-30"))
        self.assertEqual(self._chave(self._resumo(dentro), "Período")[0], 64.5)
        self.assertEqual(self._chave(self._resumo(fora), "Período")[0], 0.0)
        self.assertIn("pagamento no relatório R-CAIXA-", dentro)

    # ---------------------------------------------------------------- páginas e ordenação
    def test_o_filtro_vale_para_todas_as_paginas_e_o_total_e_o_da_lista_inteira(self):
        for i in range(45):
            self._lancar("entrada", 2, "2014-05-10", f"Caixa teste 2014-{i:02d}")
        self._lancar("entrada", 1000, "2014-06-10", "Caixa teste 2014-fora")
        consulta = self._periodo("2014-05-01", "2014-05-31")
        p1, p2 = self._caixa(consulta), self._caixa(consulta + "&pagina=2")
        self.assertEqual(len(self._descricoes(p1)), 40)
        self.assertEqual(len(self._descricoes(p2)), 5)
        self.assertIn("página 1 de 2", p1)                                                   # as páginas são as da lista filtrada, não as do caixa inteiro
        self.assertIn("página 2 de 2", p2)
        self.assertNotIn("próxima →", p2)
        curto = self._caixa(self._periodo("2014-06-01", "2014-06-30"))                       # 1 lançamento: o caixa inteiro tem mais de 40, o período não
        self.assertEqual(self._descricoes(curto), ["Caixa teste 2014-fora"])
        self.assertNotIn('class="pagination"', curto)
        self.assertNotIn("Caixa teste 2014-fora", p1 + p2)
        self.assertEqual(self._chave(self._resumo(p1), "Período")[0], 90.0)                  # 45 x R$ 2,00: a lista inteira, não a página
        self.assertEqual(self._chave(self._resumo(p2), "Período")[0], 90.0)
        proxima = re.search(r'<a href="([^"]*pagina=2[^"]*)">próxima', p1)
        self.assertIsNotNone(proxima, "o link da próxima página não apareceu")
        self.assertIn("periodo_mov=personalizado", proxima.group(1))
        self.assertIn("periodo_inicio_mov=2014-05-01", proxima.group(1))
        self.assertIn("periodo_fim_mov=2014-05-31", proxima.group(1))

    def test_ordenar_uma_coluna_nao_perde_o_periodo(self):
        self._lancar("entrada", 1, "2013-05-10", "Caixa teste 2013-a")
        pagina = self._caixa(self._periodo("2013-05-01", "2013-05-31"))
        link = re.search(r'<a href="([^"]*ord_mov=valor[^"]*)"', pagina)
        self.assertIsNotNone(link, "o link para ordenar por valor não apareceu")
        self.assertIn("periodo_mov=personalizado", link.group(1).replace("&amp;", "&"))

    def test_o_formulario_de_filtro_lembra_o_periodo_escolhido(self):
        pagina = self._caixa(self._periodo("2012-05-01", "2012-05-31"))
        self.assertRegex(pagina, r'<option value="personalizado"\s+selected>')
        self.assertRegex(pagina, r'name="periodo_inicio_mov" value="2012-05-01"')
        self.assertRegex(pagina, r'name="periodo_fim_mov" value="2012-05-31"')
        self.assertRegex(pagina, r'class="field-inline periodo-custom" style="display:flex;')

    def test_sem_periodo_personalizado_as_datas_ficam_escondidas(self):
        self.assertRegex(self._caixa(), r'class="field-inline periodo-custom" style="display:none;')

    def test_o_endereco_antigo_da_caixa_continua_abrindo(self):
        r = self._pedido("GET", "/financeiro?tab=movimentacoes&pagina=1&ord_mov=data&dir_mov=desc")
        self.assertEqual(r.status, 200)
        self.assertIn('id="resumo-do-caixa"', r.corpo)


if __name__ == "__main__":
    unittest.main()
