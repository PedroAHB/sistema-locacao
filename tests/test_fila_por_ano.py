"""Testes da melhoria 8 da análise da Fila de revisão de 12/11/2026: filtrar por ano do contrato, ordenar dentro de cada motivo e deixar como estão os itens do histórico antigo.

Os contratos de uma fila de planilha antiga costumam ser todos antigos e encerrados: o dono decide até que ano vale conferir, e o resto sai da fila de uma vez, com a
decisão "Histórico antigo: deixado como está" escrita em cada item (aba Resolvidos, dá para reabrir) e uma linha na Atividade.

O que se trava aqui:
- `de` e `ate` (anos de 4 dígitos entre 1900 e 2100) filtram pelo ano do contrato; contrato sem data e cliente (que não tem ano) ficam de fora de qualquer filtro por ano; anos trocados valem na ordem
  certa; ano que não é ano vale como sem filtro; o filtro e a ordem voltam em cada ação, nos links de página e nos campos escondidos (só quando escolhidos);
- a ordem muda DENTRO de cada motivo (os motivos seguem a ordem do guia): mais recentes, mais antigos, cliente de A a Z; sem data e sem cliente por último; sem ordem escolhida, os cadastros repetidos com
  telefone em comum vêm primeiro;
- `POST /pendencias/resolver-recorte`: só com um ano no filtro, com a confirmação e o número visto na tela; só mexe no que o filtro mostrava; escreve a decisão; reabrir devolve.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_por_ano
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers.pendencias import ORDENS, url_da_fila  # noqa: E402
from app.utils import DECISAO_HISTORICO, MOTIVO_DUPLICADO, MOTIVO_SEM_DATA, MOTIVO_SEM_NUMERO  # noqa: E402
from tests.ajuda_fila import BaseDaFila  # noqa: E402

M = MOTIVO_SEM_NUMERO
TELA = "?motivo=" + quote(M)


class _BaseDeAnos(BaseDaFila):
    def _pc(self, ano, motivo=M, nome=None, data=None):
        """Uma pendência de contrato do ano `ano` (ou sem data, com ano None): (id da pendência, id do contrato)."""
        cliente = self._cliente(nome) if nome else self._cliente()
        contrato = self._contrato_migrado(data=data or (f"{ano}-06-15" if ano else None), cliente=cliente)
        return self._pendencia("locacao", contrato, motivo, "x"), contrato


class TestFiltroPorAno(_BaseDeAnos):
    def setUp(self):
        super().setUp()
        self.p = {ano: self._pc(ano)[0] for ano in (2010, 2013, 2016, 2020)}

    def test_de_e_ate(self):
        self.assertEqual(sorted(self._ids(self._tela(TELA + "&de=2013&ate=2016"))), sorted([self.p[2013], self.p[2016]]))
        self.assertEqual(sorted(self._ids(self._tela(TELA + "&ate=2013"))), sorted([self.p[2010], self.p[2013]]))
        self.assertEqual(sorted(self._ids(self._tela(TELA + "&de=2016"))), sorted([self.p[2016], self.p[2020]]))
        self.assertEqual(self._ids(self._tela(TELA + "&de=2013&ate=2013")), [self.p[2013]])

    def test_sem_filtro_mostra_todos(self):
        self.assertEqual(sorted(self._ids(self._tela(TELA))), sorted(self.p.values()))

    def test_ano_sem_nenhum_item_mostra_a_tela_vazia_do_filtro(self):
        corpo = self._tela(TELA + "&de=2030&ate=2030")
        self.assertEqual(self._ids(corpo), [])
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertNotIn('id="recorte-do-ano"', corpo)

    def test_contrato_sem_data_e_cliente_ficam_de_fora_de_qualquer_filtro_por_ano(self):
        sem_data, _c = self._pc(None)
        cliente = self._pendencia("cliente", self._cliente(), M, "x")
        todos = self._ids(self._tela(TELA))
        self.assertIn(sem_data, todos)
        self.assertIn(cliente, todos)
        for consulta in ("&de=1900", "&ate=2100", "&de=2010&ate=2020"):
            filtrados = self._ids(self._tela(TELA + consulta))
            self.assertNotIn(sem_data, filtrados, consulta)
            self.assertNotIn(cliente, filtrados, consulta)

    def test_item_de_contrato_tem_o_ano_do_contrato_dele(self):
        contrato = self._contrato_migrado(data="2011-03-03")
        item = self._item(contrato, "Peça")
        pid = self._pendencia("locacao_item", item, M, "x")
        self.assertIn(pid, self._ids(self._tela(TELA + "&ate=2012")))
        self.assertNotIn(pid, self._ids(self._tela(TELA + "&de=2012")))

    def test_anos_trocados_valem_na_ordem_certa(self):
        direto = self._ids(self._tela(TELA + "&de=2013&ate=2016"))
        trocado = self._ids(self._tela(TELA + "&de=2016&ate=2013"))
        self.assertEqual(direto, trocado)
        self.assertRegex(self._tela(TELA + "&de=2016&ate=2013"), r'<option value="2013" selected>2013 \(1\)</option>')

    def test_ano_que_nao_e_ano_vale_como_sem_filtro(self):
        for ruim in ("abc", "99999", "1800", "2101", "20", "", " ", "2013.5", "-2013"):
            corpo = self._tela(TELA + "&de=" + quote(ruim))
            self.assertEqual(sorted(self._ids(corpo)), sorted(self.p.values()), ruim)
            self.assertNotIn('id="recorte-do-ano"', corpo, ruim)

    def test_o_seletor_traz_os_anos_com_a_contagem_e_so_os_anos_que_tem_item(self):
        self._pc(2013)
        corpo = self._tela(TELA)
        opcoes = re.findall(r'<option value="(\d{4})" >(\d{4}) \((\d+)\)</option>', re.search(r'<select id="campo-de".*?</select>', corpo, re.S).group(0))
        self.assertEqual([(a, n) for a, _b, n in opcoes], [("2010", "1"), ("2013", "2"), ("2016", "1"), ("2020", "1")])

    def test_os_anos_do_seletor_seguem_o_motivo_escolhido(self):
        self._pc(2018, motivo=MOTIVO_SEM_DATA)
        self.assertNotIn('value="2018"', self._tela(TELA))
        self.assertIn('value="2018"', self._tela("?motivo=" + quote(MOTIVO_SEM_DATA)))

    def test_o_ano_pedido_que_nao_esta_na_lista_continua_escolhido(self):
        self.assertIn('<option value="2005" selected>2005</option>', self._tela(TELA + "&ate=2005"))

    def test_a_caixa_dos_filtros_so_vem_aberta_quando_ha_filtro(self):
        self.assertRegex(self._tela(TELA), r'<details class="filtros-da-fila" id="caixa-dos-filtros">')
        self.assertRegex(self._tela(TELA + "&ate=2013"), r'<details class="filtros-da-fila" id="caixa-dos-filtros" open>')
        self.assertRegex(self._tela(TELA + "&ordem=recentes"), r'<details class="filtros-da-fila" id="caixa-dos-filtros" open>')
        self.assertIn('<span class="pill pill-info">em uso</span>', self._tela(TELA + "&ate=2013"))

    def test_sem_nenhum_contrato_com_data_nao_ha_caixa_de_filtros(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._pendencia("cliente", self._cliente(), M, "x")
        self.assertNotIn('id="filtros-da-fila"', self._tela(TELA))

    def test_o_aviso_dos_contratos_sem_data_aparece_com_o_filtro(self):
        self.assertIn("Contratos sem data não entram no filtro por ano.", self._tela(TELA + "&ate=2013"))
        self.assertNotIn("Contratos sem data não entram no filtro por ano.", self._tela(TELA))

    def test_o_endereco_de_limpar_filtros_guarda_o_motivo_e_a_busca(self):
        corpo = self._tela(TELA + "&ate=2013&q=x")
        self.assertRegex(corpo, r'<a class="btn btn-ghost" id="limpar-filtros" href="/pendencias\?motivo=[^"&]*&amp;q=x">Limpar filtros</a>')

    def test_a_aba_resolvidos_ignora_os_anos_e_a_ordem_e_nao_tem_a_caixa(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1, resolvido_em='2026-01-01 10:00:00'")
        corpo = self._tela("?situacao=resolvidos&de=2020&ate=2020&ordem=cliente")
        self.assertEqual(len(self._ids(corpo)), 4)                                           # os quatro, não só o de 2020
        self.assertNotIn('id="filtros-da-fila"', corpo)
        self.assertNotIn('id="recorte-do-ano"', corpo)

    def test_a_busca_guarda_os_anos_e_a_ordem(self):
        corpo = self._tela(TELA + "&de=2013&ate=2016&ordem=antigos")
        busca = re.search(r'<form class="filter-bar" id="busca-da-fila".*?</form>', corpo, re.S).group(0)
        for campo, valor in (("de", "2013"), ("ate", "2016"), ("ordem", "antigos")):
            self.assertIn(f'<input type="hidden" name="{campo}" value="{valor}">', busca)

    def test_a_busca_ainda_acha_dentro_do_filtro_por_ano(self):
        _p, _c = self._pc(2013, nome="Zacarias Unicórnio")
        achados = self._ids(self._tela(TELA + "&ate=2013&q=unicornio"))
        self.assertEqual(len(achados), 1)


class TestOsAnosVoltamEmCadaAcao(_BaseDeAnos):
    def test_os_campos_escondidos_levam_so_o_que_foi_escolhido(self):
        self._pc(2013)
        sem = re.search(r'<form method="post" action="/pendencias/resolver-lote" id="form-lote">.*?<div class="table-wrap">', self._tela(TELA), re.S).group(0)
        for campo in ("de", "ate", "ordem"):
            self.assertNotIn(f'name="{campo}"', sem)
        com = re.search(r'<form method="post" action="/pendencias/resolver-lote" id="form-lote">.*?<div class="table-wrap">', self._tela(TELA + "&de=2010&ate=2020&ordem=antigos"), re.S).group(0)
        for campo, valor in (("de", "2010"), ("ate", "2020"), ("ordem", "antigos")):
            self.assertIn(f'<input type="hidden" name="{campo}" value="{valor}">', com)

    def test_resolver_um_item_volta_com_os_anos_e_a_ordem(self):
        pid, _c = self._pc(2013)
        r = self._pedido("POST", f"/pendencias/{pid}/resolver", {"entidade": "locacao", "motivo": M, "pagina": "1", "q": "", "de": "2010", "ate": "2020", "ordem": "cliente"})
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["de"], consulta["ate"], consulta["ordem"]), (["2010"], ["2020"], ["cliente"]))

    def test_resolver_em_lote_corrigir_e_ligar_tambem_voltam_com_os_anos(self):
        pid, contrato = self._pc(None)
        for r in (self._pedido("POST", "/pendencias/resolver-lote", {"ids": [pid], "de": "2001", "ate": "2002"}),
                  self._pedido("POST", f"/pendencias/{pid}/corrigir", {"acao": "numero", "valor": "N-99", "de": "2001", "ate": "2002"})):
            consulta = parse_qs(urlsplit(r.local).query)
            self.assertEqual((consulta["de"], consulta["ate"]), (["2001"], ["2002"]))

    def test_os_links_de_pagina_guardam_os_anos_e_a_ordem(self):
        for _ in range(45):
            self._pc(2013)
        corpo = self._tela(TELA + "&de=2010&ate=2020&ordem=recentes")
        proxima = re.search(r'<a href="\?([^"]*)">próxima', corpo).group(1).replace("&amp;", "&")
        consulta = parse_qs(proxima)
        self.assertEqual((consulta["de"], consulta["ate"], consulta["ordem"], consulta["pagina"]), (["2010"], ["2020"], ["recentes"], ["2"]))
        self.assertEqual(len(self._ids(self._tela(TELA + "&de=2010&ate=2020&pagina=2"))), 5)

    def test_url_da_fila(self):
        self.assertEqual(url_da_fila(), "/pendencias")
        self.assertEqual(url_da_fila("locacao", M, 2, "abc", "", "2012", "2018", "recentes"),
                         "/pendencias?entidade=locacao&motivo=" + quote(M).replace("%20", "+") + "&q=abc&de=2012&ate=2018&ordem=recentes&pagina=2")
        self.assertEqual(url_da_fila(de="2018", ate="2012"), "/pendencias?de=2012&ate=2018")                 # a ordem certa
        self.assertEqual(url_da_fila(de="abc", ate="1800", ordem="qualquer"), "/pendencias")
        self.assertEqual(url_da_fila(situacao="resolvidos"), "/pendencias?situacao=resolvidos")
        self.assertEqual(set(ORDENS), {"", "recentes", "antigos", "cliente"})


class TestOrdem(_BaseDeAnos):
    def test_sem_ordem_o_mais_novo_primeiro(self):
        ps = [self._pc(2015)[0] for _ in range(3)]
        self.assertEqual(self._ids(self._tela(TELA)), list(reversed(ps)))

    def test_mais_recentes_e_mais_antigos_com_sem_data_por_ultimo(self):
        p2012, p2018, p2015, sem = self._pc(2012)[0], self._pc(2018)[0], self._pc(2015)[0], self._pc(None)[0]
        self.assertEqual(self._ids(self._tela(TELA + "&ordem=recentes")), [p2018, p2015, p2012, sem])
        self.assertEqual(self._ids(self._tela(TELA + "&ordem=antigos")), [p2012, p2015, p2018, sem])

    def test_por_cliente_de_a_a_z_sem_diferenciar_acento_e_sem_cliente_por_ultimo(self):
        pb, pa, pc = self._pc(2015, nome="Bruno")[0], self._pc(2015, nome="Álvaro")[0], self._pc(2015, nome="carlos")[0]
        orfao = self._pendencia("locacao", self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_original, data_evento) VALUES (NULL, 'migrado', 'encerrado', 'sem-cliente', '2015-01-01') RETURNING id")[0][0], M, "x")
        self.assertEqual(self._ids(self._tela(TELA + "&ordem=cliente")), [pa, pb, pc, orfao])

    def test_os_motivos_continuam_na_ordem_do_guia_qualquer_que_seja_a_ordem(self):
        d1 = self._pc(2010, motivo=MOTIVO_SEM_DATA)[0]
        n1 = self._pc(2020, motivo=MOTIVO_SEM_NUMERO)[0]
        for ordem in ("", "recentes", "antigos", "cliente"):
            self.assertEqual(self._ids(self._tela("?ordem=" + ordem)), [d1, n1], ordem)                       # "Contrato sem data" vem antes de "Contrato sem número" no guia

    def test_ordem_que_nao_existe_vale_como_sem_ordem(self):
        ps = [self._pc(2015)[0] for _ in range(2)]
        self.assertEqual(self._ids(self._tela(TELA + "&ordem=aleatoria")), list(reversed(ps)))
        self.assertNotRegex(self._tela(TELA + "&ordem=aleatoria"), r'<details class="filtros-da-fila" id="caixa-dos-filtros" open>')

    def test_a_ordem_escolhida_aparece_marcada_no_seletor(self):
        self._pc(2015)
        corpo = self._tela(TELA + "&ordem=antigos")
        self.assertIn('<option value="antigos" selected>Contratos mais antigos primeiro</option>', corpo)
        self.assertIn('<option value="" >Ordem do guia</option>', corpo)

    def test_repetidos_com_telefone_em_comum_vem_primeiro_na_ordem_do_guia(self):
        c1, c2, c3 = (self._cliente() for _ in range(3))
        talvez = self._pendencia("cliente", c1, MOTIVO_DUPLICADO, f"Eles não têm telefone em comum: pode ser outra pessoa. [cliente:{c1}]")
        provavel = self._pendencia("cliente", c2, MOTIVO_DUPLICADO, f"Eles têm telefone em comum: provavelmente é a mesma pessoa. [cliente:{c2}]")
        outro_talvez = self._pendencia("cliente", c3, MOTIVO_DUPLICADO, f"Eles não têm telefone em comum. [cliente:{c3}]")
        consulta = "?motivo=" + quote(MOTIVO_DUPLICADO)
        self.assertEqual(self._ids(self._tela(consulta)), [provavel, outro_talvez, talvez])                  # o provável primeiro; os outros, o mais novo primeiro
        self.assertEqual(self._ids(self._tela(consulta + "&ordem=cliente")), [talvez, provavel, outro_talvez])      # com a ordem escolhida vale ela (os nomes saem na ordem em que foram criados)


class TestHistoricoAntigo(_BaseDeAnos):
    def setUp(self):
        super().setUp()
        self.antigos = [self._pc(2010), self._pc(2013)]
        self.novos = [self._pc(2016), self._pc(2020)]
        self.sem_data = self._pc(None)
        self.cliente = self._pendencia("cliente", self._cliente(), M, "x")

    def _recortar(self, **dados):
        base = {"de": "", "ate": "2013", "quantos": "2", "confirmar": "1", "entidade": "", "motivo": M, "q": ""}
        return self._pedido("POST", "/pendencias/resolver-recorte", {**base, **dados})

    def test_deixa_como_estao_so_os_itens_dos_anos_escolhidos(self):
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._recortar()))
        res = r["res"]
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertEqual(res.msg, "2 itens deixados como estão (contratos de 2013 ou antes). Dá para reabrir na aba Resolvidos.")
        for pid, contrato in self.antigos:
            self.assertFalse(self._aberta(pid))
            self.assertEqual(self._decisao(pid), DECISAO_HISTORICO)
            self.assertEqual(self._um("SELECT resolvido_por FROM revisao_pendente WHERE id=?", pid), "admin")
            self.assertEqual(self._selo(contrato), "confirmado")
        for pid, contrato in self.novos + [self.sem_data]:
            self.assertTrue(self._aberta(pid))
            self.assertEqual(self._selo(contrato), "pendente")
        self.assertTrue(self._aberta(self.cliente))
        self.assertTrue(any("histórico antigo" in m and "2 itens" in m and "contratos de 2013 ou antes" in m and "admin" in m for m in mensagens), mensagens)

    def test_volta_para_a_fila_sem_os_anos(self):
        r = self._recortar()
        self.assertEqual(urlsplit(r.local).path, "/pendencias")
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertNotIn("ate", consulta)
        self.assertEqual(consulta["motivo"], [M])

    def test_de_e_ate_juntos_e_anos_trocados(self):
        r = self._recortar(de="2016", ate="2010", quantos="3")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn("contratos de 2010 a 2016", r.msg)

    def test_so_de(self):
        r = self._recortar(de="2016", ate="", quantos="2")
        self.assertIn("contratos de 2016 em diante", r.msg)
        self.assertFalse(self._aberta(self.novos[0][0]) or self._aberta(self.novos[1][0]))

    def test_um_ano_so(self):
        r = self._recortar(de="2013", ate="2013", quantos="1")
        self.assertIn("1 item deixado como está (contratos de 2013)", r.msg)

    def test_nunca_vale_sem_ano_para_nao_pegar_a_fila_inteira(self):
        for dados in ({"de": "", "ate": ""}, {"de": "abc", "ate": "99999"}):
            r = self._recortar(quantos="6", **dados)
            self.assertEqual(r.tipo, "danger", dados)
            self.assertIn("Escolha o ano", r.msg)
        self.assertTrue(all(self._aberta(p) for p, _c in self.antigos + self.novos + [self.sem_data]))

    def test_sem_a_confirmacao_nada_e_marcado(self):
        r = self._recortar(confirmar="")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Marque a confirmação", r.msg)
        self.assertTrue(all(self._aberta(p) for p, _c in self.antigos))

    def test_o_numero_visto_na_tela_precisa_bater(self):
        for visto in ("1", "3", "", "dois"):
            r = self._recortar(quantos=visto)
            self.assertEqual(r.tipo, "danger", visto)
            self.assertIn("A lista mudou", r.msg)
        self.assertTrue(all(self._aberta(p) for p, _c in self.antigos))

    def test_filtro_sem_nenhum_item_aberto(self):
        r = self._recortar(ate="2001", quantos="0")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Nenhum item aberto com este filtro", r.msg)

    def test_respeita_o_motivo_da_tela(self):
        outro, _c = self._pc(2011, motivo=MOTIVO_SEM_DATA)
        r = self._recortar(quantos="2")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertTrue(self._aberta(outro))                                                  # outro motivo da mesma época não é tocado

    def test_sem_motivo_pega_todos_os_motivos_dos_anos_escolhidos(self):
        outro, _c = self._pc(2011, motivo=MOTIVO_SEM_DATA)
        r = self._recortar(motivo="", quantos="3")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertFalse(self._aberta(outro))

    def test_respeita_a_busca_da_tela(self):
        achado, _c = self._pc(2012, nome="Zacarias Unicórnio")
        r = self._recortar(q="unicornio", quantos="1")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertFalse(self._aberta(achado))
        self.assertTrue(all(self._aberta(p) for p, _c in self.antigos))

    def test_respeita_o_tipo_da_tela(self):
        item = self._item(self.antigos[0][1], "Peça")
        p_item = self._pendencia("locacao_item", item, M, "x")
        r = self._recortar(entidade="locacao_item", quantos="1")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertFalse(self._aberta(p_item))
        self.assertTrue(self._aberta(self.antigos[0][0]))

    def test_o_selo_do_contrato_fica_quando_ainda_sobra_outra_pendencia(self):
        pid, contrato = self.antigos[0]
        outra = self._pendencia("locacao", contrato, MOTIVO_SEM_DATA, "x")
        self._recortar()
        self.assertTrue(self._aberta(outra))
        self.assertEqual(self._selo(contrato), "pendente")

    def test_aba_resolvidos_mostra_a_decisao_e_reabrir_devolve(self):
        self._recortar()
        pid, contrato = self.antigos[0]
        self.assertIn(f'<div class="fila-decisao">{DECISAO_HISTORICO}</div>', self._tela("?situacao=resolvidos"))
        r = self._pedido("POST", f"/pendencias/{pid}/reabrir", {})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertTrue(self._aberta(pid))
        self.assertIsNone(self._decisao(pid))
        self.assertEqual(self._selo(contrato), "pendente")

    def test_o_quadro_so_aparece_com_um_ano_no_filtro(self):
        self.assertNotIn('id="recorte-do-ano"', self._tela(TELA))
        corpo = self._tela(TELA + "&ate=2013")
        self.assertIn('id="recorte-do-ano"', corpo)
        quadro = re.search(r'<form method="post" action="/pendencias/resolver-recorte".*?</form>', corpo, re.S).group(0)
        for campo, valor in (("quantos", "2"), ("de", ""), ("ate", "2013"), ("entidade", ""), ("motivo", M), ("q", "")):
            self.assertIn(f'<input type="hidden" name="{campo}" value="{valor}">', quadro, campo)
        self.assertRegex(quadro, r'<input type="checkbox" name="confirmar" value="1" required>')
        self.assertIn("Deixar os 2 itens como estão (não vale mais o esforço)", quadro)
        self.assertIn("2 itens abertos dos contratos de 2013 ou antes, só do motivo escolhido.", corpo)

    def test_o_quadro_manda_o_numero_certo_e_serve_para_deixar_como_esta(self):
        corpo = self._tela(TELA + "&ate=2013")
        quadro = re.search(r'<form method="post" action="/pendencias/resolver-recorte".*?</form>', corpo, re.S).group(0)
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', quadro))
        r = self._pedido("POST", "/pendencias/resolver-recorte", {**campos, "confirmar": "1"})                  # o que o navegador mandaria
        self.assertEqual(r.tipo, "success", r.msg)

    def test_com_o_filtro_por_ano_o_botao_de_resolver_o_motivo_inteiro_some(self):
        self.assertIn('id="form-resolver-motivo"', self._tela(TELA))
        self.assertNotIn('id="form-resolver-motivo"', self._tela(TELA + "&ate=2013"))                         # esse botão vale para o motivo todo, não para o recorte

    def test_quadro_no_singular(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._pc(2010)
        corpo = self._tela(TELA + "&ate=2013")
        self.assertIn("Deixar o item como está (não vale mais o esforço)", corpo)
        self.assertIn("1 item aberto dos contratos de 2013 ou antes", corpo)

    def test_o_guia_some_com_o_filtro_por_ano(self):
        self.assertNotIn('id="guia-da-fila"', self._tela("?ate=2013"))
        self.assertIn('id="guia-da-fila"', self._tela())


if __name__ == "__main__":
    unittest.main()
