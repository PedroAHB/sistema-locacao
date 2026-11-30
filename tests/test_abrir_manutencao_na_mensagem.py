"""Testes: depois de salvar um relatório "voltou com defeito", a própria mensagem oferece "Abrir manutenção" (MEL-05 da revisão geral das telas de 10/11/2026).

O defeito: a resposta era só "Relatório registrado." e o botão "Abrir manutenção" ficava dentro do relatório, dois cliques adiante.

A regra:
  - ao salvar um relatório NOVO (devolução, troca ou assistência; remessa nunca tem defeito) com a caixa "voltou com defeito" marcada, o aviso continua dizendo "Relatório registrado." (e os
    outros avisos de sempre) e ganha, dentro da mesma faixa, "Algum equipamento voltou com defeito. Abrir manutenção:" com um link por equipamento do relatório;
  - o link é exatamente o botão "Abrir manutenção" da ficha do relatório: a ordem de serviço já nasce ligada ao contrato e ao relatório, e à unidade (patrimônio) quando o relatório diz qual foi;
  - equipamento que já tem ordem de serviço aberta a partir desse relatório não é oferecido de novo (a faixa fica na tela se a página for recarregada, e um clique a mais abriria uma ordem repetida);
  - relatório sem defeito, remessa, contrato antigo, número que não é de um relatório deste contrato, e endereço sem o aviso assinado do sistema nunca mostram a oferta.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_abrir_manutencao_na_mensagem
"""
import html
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app import manutencao as manut
from tests.ajuda_servidor import BaseComServidor


class TestOfertaDeManutencao(BaseComServidor):
    def _contrato(self, nome_equipamento="Roçadeira 400L", quantidade=3, **extra):
        cli, eq = self._cliente(), self._equipamento(nome_equipamento)
        r, loc = self._gerar(cli, [(eq, quantidade, "semana")], inicio="2026-09-01T08:00", termino="2026-09-20T08:00", **extra)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, eq, self._itens(loc)[0]

    def _rid(self, numero):
        return self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)

    def _devolver(self, loc, item, com_defeito="1", qtd=1, tipo="devolucao_parcial", data="2026-09-05T10:00", **extra):
        numero = f"R-{self._n()}"
        r = self._relatorio(loc, tipo, numero, data, [(item, qtd, "")], com_defeito=com_defeito, **extra)
        return r, numero

    def _faixa(self, pagina):
        achado = re.search(r'<div class="flash (?:success|warning|danger)" role="(?:alert|status)">(.*?)<div id="faixa-relogio"', pagina, re.S)
        return achado.group(1) if achado else ""

    def _links_de_manutencao(self, pagina):
        return [(html.unescape(url), html.unescape(nome)) for url, nome in re.findall(r'<a href="(/manutencao/os/nova\?[^"]+)"[^>]*>([^<]*)</a>', self._faixa(pagina))]

    def _pagina_depois_de_salvar(self, r):
        return self._pedido("GET", r.local).corpo

    # ---------------------------------------------------------------- a oferta aparece
    def test_salvar_com_defeito_leva_o_numero_do_relatorio_e_deixa_a_mensagem_como_era(self):
        loc, eq, item = self._contrato()
        r, numero = self._devolver(loc, item)
        self.assertEqual((r.tipo, r.msg), ("success", "Relatório registrado."))
        self.assertEqual(parse_qs(urlparse(r.local).query)["manutencao"], [str(self._rid(numero))])

    def test_a_mensagem_oferece_abrir_manutencao_com_um_link_por_equipamento(self):
        loc, eq, item = self._contrato("Roçadeira Oferta")
        r, numero = self._devolver(loc, item)
        faixa = self._faixa(self._pagina_depois_de_salvar(r))
        self.assertIn("Relatório registrado.", faixa)
        self.assertIn("Algum equipamento voltou com defeito.", faixa)
        self.assertIn("Abrir manutenção:", faixa)
        links = self._links_de_manutencao(self._pagina_depois_de_salvar(r))
        self.assertEqual(links, [(f"/manutencao/os/nova?equipamento_id={eq}&locacao_id={loc}&relatorio_id={self._rid(numero)}&tipo=corretiva", "Roçadeira Oferta")])

    def test_o_link_da_mensagem_e_o_mesmo_botao_da_ficha_do_relatorio(self):
        loc, eq, item = self._contrato("Roçadeira Mesmo Botao")
        r, numero = self._devolver(loc, item)
        link_da_mensagem = self._links_de_manutencao(self._pagina_depois_de_salvar(r))[0][0]
        ficha = self._pedido("GET", f"/locacoes/{loc}/relatorio/{self._rid(numero)}").corpo
        botoes = re.findall(r'href="(/manutencao/os/nova\?[^"]+tipo=corretiva)"', ficha.replace("&amp;", "&"))
        self.assertEqual(botoes, [link_da_mensagem])

    def test_o_link_abre_a_tela_da_ordem_ja_ligada_ao_contrato_e_ao_relatorio(self):
        loc, eq, item = self._contrato("Roçadeira Abre")
        r, numero = self._devolver(loc, item)
        link = self._links_de_manutencao(self._pagina_depois_de_salvar(r))[0][0]
        tela = self._pedido("GET", link)
        self.assertEqual(tela.status, 200)
        self.assertIn("Roçadeira Abre", tela.corpo)

    def test_com_a_unidade_cadastrada_a_ordem_nasce_ligada_a_ela(self):
        cli, eq = self._cliente(), self._equipamento("Serra Unidade")
        self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'SERRA-U1')", eq)
        uid = self._um("SELECT id FROM equipamento_unidades WHERE patrimonio='SERRA-U1'")
        r, loc = self._gerar(cli, [(eq, 1, "semana")], numero_controle=["SERRA-U1"], inicio="2026-09-01T08:00", termino="2026-09-20T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        r, numero = self._devolver(loc, item)
        links = self._links_de_manutencao(self._pagina_depois_de_salvar(r))
        self.assertEqual(links, [(f"/manutencao/os/nova?equipamento_id={eq}&unidade_id={uid}&locacao_id={loc}&relatorio_id={self._rid(numero)}&tipo=corretiva", "Serra Unidade (SERRA-U1)")])

    def test_dois_equipamentos_no_mesmo_relatorio_dao_dois_links(self):
        cli, a, b = self._cliente(), self._equipamento("Roçadeira Dupla"), self._equipamento("Cavalete Duplo")
        r, loc = self._gerar(cli, [(a, 2, "semana"), (b, 5, "semana")], inicio="2026-09-01T08:00", termino="2026-09-20T08:00")
        itens = self._itens(loc)
        numero = f"R-{self._n()}"
        r = self._relatorio(loc, "devolucao_parcial", numero, "2026-09-05T10:00", [(itens[0], 1, ""), (itens[1], 2, "")], com_defeito="1")
        self.assertEqual(r.tipo, "success", r.msg)
        links = self._links_de_manutencao(self._pagina_depois_de_salvar(r))
        self.assertEqual(sorted(nome for _, nome in links), ["Cavalete Duplo", "Roçadeira Dupla"])
        self.assertEqual(len({u for u, _ in links}), 2)

    def test_troca_com_defeito_tambem_oferece(self):
        loc, eq, item = self._contrato("Compressor Troca")
        outro = self._equipamento("Compressor Novo")
        numero = f"T-{self._n()}"
        r = self._relatorio(loc, "troca_parcial", numero, "2026-09-05T10:00", [(item, 1, "", outro)], com_defeito="1", motivo="Motor com defeito")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual([nome for _, nome in self._links_de_manutencao(self._pagina_depois_de_salvar(r))], ["Compressor Troca"])

    def test_assistencia_com_defeito_tambem_oferece(self):
        loc, eq, item = self._contrato("Gerador Assistencia")
        numero = f"A-{self._n()}"
        r = self._relatorio(loc, "assistencia_tecnica", numero, "2026-09-05T10:00", [(item, 1, "")], com_defeito="1", causa_provavel="Capacitor", servico_realizado="Troca na obra")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual([nome for _, nome in self._links_de_manutencao(self._pagina_depois_de_salvar(r))], ["Gerador Assistencia"])

    def test_com_outro_aviso_a_oferta_vem_junto(self):
        """Data à frente grava com aviso amarelo: a oferta não se perde por causa dele."""
        loc, eq, item = self._contrato("Roçadeira Aviso")
        r, numero = self._devolver(loc, item, data="2031-01-05T10:00")
        self.assertEqual(r.tipo, "warning", r.msg)
        faixa = self._faixa(self._pagina_depois_de_salvar(r))
        self.assertIn("A data do relatório ainda não chegou", faixa)
        self.assertIn("Abrir manutenção:", faixa)

    # ---------------------------------------------------------------- a oferta NÃO aparece
    def test_sem_a_caixa_de_defeito_nao_tem_oferta_nem_numero_no_endereco(self):
        loc, eq, item = self._contrato("Roçadeira Sem Defeito")
        r, _ = self._devolver(loc, item, com_defeito="")
        self.assertNotIn("manutencao=", r.local)
        faixa = self._faixa(self._pagina_depois_de_salvar(r))
        self.assertIn("Relatório registrado.", faixa)
        self.assertNotIn("Abrir manutenção", faixa)

    def test_remessa_nunca_oferece_mesmo_com_a_caixa_marcada(self):
        loc, eq, item = self._contrato("Roçadeira Remessa")
        r = self._relatorio(loc, "remessa", f"RM-{self._n()}", "2026-09-03T10:00", [(item, 1, "semana")], com_defeito="1")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertNotIn("manutencao=", r.local)
        self.assertNotIn("Abrir manutenção", self._faixa(self._pagina_depois_de_salvar(r)))

    def test_equipamento_que_ja_tem_ordem_desse_relatorio_nao_e_oferecido_de_novo(self):
        loc, eq, item = self._contrato("Roçadeira Ja Aberta")
        r, numero = self._devolver(loc, item)
        rid = self._rid(numero)
        self._sql("INSERT INTO manutencao_os (numero, equipamento_id, locacao_id, relatorio_id, tipo, status, problema, data_abertura) "
                  "VALUES (?, ?, ?, ?, 'corretiva', 'aberta', 'Defeito', '2026-09-05')", f"OS-{self._n()}", eq, loc, rid)
        pagina = self._pagina_depois_de_salvar(r)                                   # a pessoa recarregou a página: a faixa continua no endereço
        self.assertIn("Relatório registrado.", self._faixa(pagina))
        self.assertNotIn("Abrir manutenção", self._faixa(pagina))

    def test_numero_de_relatorio_de_outro_contrato_nao_oferece(self):
        loc, eq, item = self._contrato("Roçadeira Do Outro")
        r, numero = self._devolver(loc, item)
        outro_loc, outro_eq, outro_item = self._contrato("Roçadeira Este")
        r2 = self._relatorio(outro_loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", [(outro_item, 1, "")], com_defeito="")
        trocado = r2.local.split("?")[0] + "?" + re.sub(r"manutencao=\d+&?", "", urlparse(r2.local).query) + f"&manutencao={self._rid(numero)}"
        faixa = self._faixa(self._pedido("GET", trocado).corpo)
        self.assertIn("Relatório registrado.", faixa)
        self.assertNotIn("Abrir manutenção", faixa)

    def test_lixo_no_lugar_do_numero_nao_derruba_a_pagina_nem_oferece(self):
        loc, eq, item = self._contrato("Roçadeira Lixo")
        r, numero = self._devolver(loc, item, com_defeito="")
        base = r.local
        for lixo in ("abc", "-1", "1.5", "99999999999999999999999", "%C2%B2", ""):
            resposta = self._pedido("GET", f"{base}&manutencao={lixo}")
            self.assertEqual(resposta.status, 200, lixo)
            self.assertNotIn("Abrir manutenção", self._faixa(resposta.corpo), lixo)

    def test_sem_o_aviso_assinado_do_sistema_o_numero_sozinho_nao_mostra_nada(self):
        loc, eq, item = self._contrato("Roçadeira Sem Sig")
        r, numero = self._devolver(loc, item)
        for endereco in (f"/locacoes/{loc}?manutencao={self._rid(numero)}",
                         f"/locacoes/{loc}?msg=Qualquer+coisa&tipo=success&manutencao={self._rid(numero)}"):           # o segundo: aviso sem assinatura, que o sistema não mostra
            pagina = self._pedido("GET", endereco).corpo
            self.assertNotIn("Abrir manutenção:", pagina, endereco)
            self.assertEqual(self._faixa(pagina), "", endereco)

    def test_contrato_antigo_da_planilha_nao_oferece(self):
        cli = self._cliente()
        antigo = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_contrato) VALUES (?, 'migrado', 'encerrado', 'ANTIGO-MAN') RETURNING id", cli)[0][0]
        conn = database_mod.get_connection()
        try:
            self.assertEqual(manut.atalhos_de_manutencao_do_relatorio(conn, antigo, 1), [])
        finally:
            conn.close()

    def test_a_faixa_continua_igual_quando_nao_ha_oferta(self):
        loc, eq, item = self._contrato("Roçadeira Faixa Igual")
        r, _ = self._devolver(loc, item, com_defeito="")
        self.assertRegex(self._pedido("GET", r.local).corpo, r'<div class="flash success" role="status">Relatório registrado\.</div>')

    # ---------------------------------------------------------------- a função
    def test_a_funcao_devolve_vazio_para_relatorio_que_nao_existe_ou_e_de_outro_contrato(self):
        loc, eq, item = self._contrato("Roçadeira Funcao")
        r, numero = self._devolver(loc, item)
        outro_loc, _eq, _item = self._contrato("Roçadeira Funcao Outro")
        conn = database_mod.get_connection()
        try:
            self.assertEqual(manut.atalhos_de_manutencao_do_relatorio(conn, loc, 999999), [])
            self.assertEqual(manut.atalhos_de_manutencao_do_relatorio(conn, outro_loc, self._rid(numero)), [])
            achados = manut.atalhos_de_manutencao_do_relatorio(conn, loc, self._rid(numero))
        finally:
            conn.close()
        self.assertEqual([a["equipamento"] for a in achados], ["Roçadeira Funcao"])
        self.assertIsNone(achados[0]["patrimonio"])

    def _atalhos(self, loc, rid):
        conn = database_mod.get_connection()
        try:
            return manut.atalhos_de_manutencao_do_relatorio(conn, loc, rid)
        finally:
            conn.close()

    def test_a_funcao_so_oferece_relatorio_marcado_com_defeito(self):
        loc, eq, item = self._contrato("Roçadeira Marca")
        r, numero = self._devolver(loc, item, com_defeito="")
        self.assertEqual(self._atalhos(loc, self._rid(numero)), [])
        self._sql("UPDATE relatorios_devolucao SET com_defeito=1 WHERE numero=?", numero)
        self.assertEqual(len(self._atalhos(loc, self._rid(numero))), 1)

    def test_a_funcao_nunca_oferece_remessa_mesmo_que_o_banco_diga_com_defeito(self):
        loc, eq, item = self._contrato("Roçadeira Remessa Banco")
        numero = f"RM-{self._n()}"
        self.assertEqual(self._relatorio(loc, "remessa", numero, "2026-09-03T10:00", [(item, 1, "semana")]).tipo, "success")
        self._sql("UPDATE relatorios_devolucao SET com_defeito=1 WHERE numero=?", numero)
        self.assertEqual(self._atalhos(loc, self._rid(numero)), [])

    def test_a_funcao_nunca_oferece_contrato_antigo_da_planilha_mesmo_com_relatorio_marcado(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Antiga Marcada")
        antigo = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_contrato) VALUES (?, 'migrado', 'encerrado', 'ANTIGO-REL') RETURNING id", cli)[0][0]
        item = self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'item', 2) RETURNING id", antigo, eq)[0][0]
        rid = self._sql("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, com_defeito) VALUES (?, 'devolucao_parcial', ?, 1) RETURNING id", antigo, f"R-ANT-{self._n()}")[0][0]
        self._sql("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 1)", rid, item)
        self.assertEqual(self._atalhos(antigo, rid), [])

    def test_a_unidade_do_atalho_na_troca_e_a_que_saiu_e_nos_outros_tipos_a_do_item(self):
        eq, outro_eq = self._equipamento("Compressor Unidades"), self._equipamento("Outro Equipamento Unidades")
        for equip, patrimonio in ((eq, "U-A"), (eq, "U-B"), (outro_eq, "U-C")):
            self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?)", equip, patrimonio)
        id_de = {p: self._um("SELECT id FROM equipamento_unidades WHERE patrimonio=?", p) for p in ("U-A", "U-B", "U-C")}
        mov = {"patrimonio_retirado": "U-B", "item_numero_controle": "U-A", "item_equipamento_id": eq}
        conn = database_mod.get_connection()
        try:
            self.assertEqual(manut.unidade_do_atalho(conn, "troca_parcial", mov), id_de["U-B"])
            self.assertEqual(manut.unidade_do_atalho(conn, "troca_total", mov), id_de["U-B"])
            for tipo in ("devolucao_parcial", "devolucao_total", "assistencia_tecnica"):
                self.assertEqual(manut.unidade_do_atalho(conn, tipo, mov), id_de["U-A"], tipo)
            self.assertIsNone(manut.unidade_do_atalho(conn, "devolucao_parcial", {**mov, "item_numero_controle": "U-C"}))        # U-C é de OUTRO equipamento
            self.assertIsNone(manut.unidade_do_atalho(conn, "devolucao_parcial", {**mov, "item_numero_controle": ""}))
            self.assertIsNone(manut.unidade_do_atalho(conn, "devolucao_parcial", {**mov, "item_numero_controle": "NAO-EXISTE"}))
            self.assertIsNone(manut.unidade_do_atalho(conn, "devolucao_parcial", {**mov, "item_equipamento_id": None}))
        finally:
            conn.close()

    def test_a_ficha_do_relatorio_e_a_mensagem_apontam_para_a_mesma_unidade(self):
        cli, eq = self._cliente(), self._equipamento("Serra Mesma Unidade")
        self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'SERRA-MU1')", eq)
        r, loc = self._gerar(cli, [(eq, 1, "semana")], numero_controle=["SERRA-MU1"], inicio="2026-09-01T08:00", termino="2026-09-20T08:00")
        item = self._itens(loc)[0]
        r, numero = self._devolver(loc, item)
        link_da_mensagem = self._links_de_manutencao(self._pagina_depois_de_salvar(r))[0][0]
        ficha = self._pedido("GET", f"/locacoes/{loc}/relatorio/{self._rid(numero)}").corpo
        botoes = re.findall(r'href="(/manutencao/os/nova\?[^"]+tipo=corretiva)"', html.unescape(ficha))
        self.assertIn("unidade_id=", link_da_mensagem)
        self.assertEqual(botoes, [link_da_mensagem])

    def test_o_nome_do_equipamento_com_sinais_de_html_vira_texto(self):
        loc, eq, item = self._contrato('Serra <script>alert(1)</script> & "Cia"')
        r, _ = self._devolver(loc, item)
        faixa = self._faixa(self._pagina_depois_de_salvar(r))
        self.assertNotIn("<script>alert(1)</script>", faixa)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", faixa)


if __name__ == "__main__":
    unittest.main()
