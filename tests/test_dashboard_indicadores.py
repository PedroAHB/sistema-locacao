"""Teste do PASSO 4.1 do plano visual (Fase 4 — Telas densas): indicadores do Dashboard.

- a faixa de 7 indicadores virou uma faixa de 5 essenciais, nesta ordem: a receber em aberto,
  a receber vencido, contratos em aberto, contratos pendentes de devolução, equipamentos disponíveis;
- "clientes ativos" e "contratos no total" saíram da faixa e ficaram numa linha discreta, sempre visível (sem clique,
  nada escondido); desde 22/12/2026 ela fica no cabeçalho do quadro "Contratos por mês" (escolha do dono entre 5 lugares);
- nenhum cálculo mudou: cada indicador continua vindo da mesma variável, com o mesmo texto de rótulo,
  e o indicador "a receber vencido" continua sendo o link para o Financeiro;
- a faixa se ajusta à largura do bloco (não da janela) sem deixar célula vazia: 5 lado a lado,
  3 + 2 (em 6 colunas) e, no celular, 2 + 2 + 1;
- a regra global .kpis (usada no Financeiro, no contrato e no equipamento) não mudou.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CSS_PATH = RAIZ / "app" / "static" / "css" / "style.css"
HTML_PATH = RAIZ / "app" / "templates" / "dashboard.html"


def _faixa_e_linha(html):
    """(miolo da faixa .kpis-5, miolo da linha .kpis-extra) do dashboard."""
    faixa = re.search(r'<div class="kpis kpis-5">(.*?)\n  </div>', html, re.S)
    linha = re.search(r'<p class="kpis-extra">(.*?)</p>', html, re.S)
    assert faixa, "não achei a faixa .kpis-5"
    assert linha, "não achei a linha .kpis-extra"
    return faixa.group(1), linha.group(1)


def _rotulos(miolo):
    """Os rótulos (div.l) na ordem em que aparecem, com os {% if %} de fora e o espaço aparado."""
    return [" ".join(m.split()) for m in re.findall(r'<div class="l">(.*?)</div>', miolo, re.S)]


class TestFaixaDeCincoIndicadores(unittest.TestCase):
    def setUp(self):
        self.html = HTML_PATH.read_text(encoding="utf-8")
        self.faixa, self.linha = _faixa_e_linha(self.html)

    def test_so_ha_uma_faixa_de_kpis_no_dashboard(self):
        self.assertEqual(len(re.findall(r'class="kpis[ "]', self.html)), 1)

    def test_a_faixa_tem_exatamente_5_indicadores(self):
        self.assertEqual(len(re.findall(r'<(?:div|a) class="kpi[ "]', self.faixa)), 5)

    def test_ordem_e_texto_dos_rotulos(self):
        r = _rotulos(self.faixa)
        self.assertEqual(len(r), 5)
        self.assertEqual(r[0], "a receber (saldo pendente)")
        self.assertTrue(r[1].startswith("a receber vencido — "))
        self.assertIn('{{ vencido_n|plural("conta em atraso", "contas em atraso") }}', r[1])
        self.assertIn("nenhuma conta em atraso", r[1])
        self.assertEqual(r[2], "contratos abertos")
        self.assertEqual(r[3], "contratos pendentes de devolução (prazo vencido)")
        self.assertTrue(r[4].startswith("equipamentos disponíveis"))
        self.assertIn('{% call ajuda("ajuda-equipamentos-disponiveis"', r[4])         # o "?" que explica a conta
        self.assertIn("alguma peça livre", r[4])

    def test_cada_indicador_continua_vindo_da_mesma_variavel(self):
        for expr in (
            "{{ valor_do_indicador(locacoes_a_receber|moeda) }}",           # o valor em reais passa pelo macro (DEF-05, 16/11/2026): ele marca o valor comprido
            "{{ valor_do_indicador(vencido_valor|moeda) }}",
            "{{ locacoes_abertas }}",
            "{{ contratos_pendentes_devolucao|length }}",
            "{{ equip_disp }}/{{ total_equip }}",
        ):
            self.assertIn(expr, self.faixa, expr)

    def test_vencido_continua_sendo_o_link_para_o_financeiro(self):
        self.assertIn(
            '<a class="kpi {{ \'accent\' if vencido_n }}" href="/financeiro?tab=receber&status_receber=vencido" '
            'title="Ver as contas vencidas no Financeiro">',
            self.faixa,
        )

    def test_destaque_de_alerta_continua_nos_mesmos_dois(self):
        self.assertIn("{{ 'accent' if vencido_n }}", self.faixa)
        self.assertIn("{{ 'accent' if contratos_pendentes_devolucao }}", self.faixa)
        self.assertEqual(self.faixa.count("'accent'"), 2)

    def test_clientes_e_contratos_no_total_sairam_da_faixa(self):
        self.assertNotIn("total_clientes", self.faixa)
        self.assertNotIn("total_locacoes", self.faixa)
        self.assertNotIn("clientes ativos", self.faixa)
        self.assertNotIn("contratos no total", self.faixa)


class TestLinhaDiscreta(unittest.TestCase):
    def setUp(self):
        html = HTML_PATH.read_text(encoding="utf-8")
        self.faixa, self.linha = _faixa_e_linha(html)
        self.html = html

    def test_linha_fica_no_cabecalho_do_quadro_contratos_por_mes(self):
        self.assertRegex(self.html, r'<div class="card-cabecalho">\s*<h2>Contratos por mês[^<]*</h2>\s*<p class="kpis-extra">')
        self.assertLess(self.html.index('<p class="kpis-extra">'), self.html.index('<div class="trend-chart">'))
        self.assertNotIn("kpis-extra", self.html[self.html.index('<div class="kpis-bloco">'):self.html.index("<h2>Contratos por mês")])

    def test_mesmos_valores_e_textos_de_antes(self):
        self.assertIn('<strong>{{ total_clientes|milhar }}</strong> {{ "cliente ativo" if total_clientes == 1 else "clientes ativos" }}', self.linha)
        self.assertIn(
            "<strong>{{ total_locacoes|milhar }}</strong> contratos no total",
            self.linha,
        )
        self.assertIn('<strong>{{ locacoes_sistema|milhar }}</strong> {{ "lançado no sistema" if locacoes_sistema == 1 else "lançados no sistema" }}', self.linha)

    def test_linha_sempre_visivel_sem_clique(self):
        for proibido in ("<details", "<summary", "onclick", "hidden", "display:none", "ver mais"):
            self.assertNotIn(proibido, self.html[self.html.index('<div class="kpis-bloco">'):self.html.index('<div class="trend-chart">')])


class TestCssDaFaixa(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _regra(self, seletor):
        m = re.search(re.escape(seletor) + r"\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, f"não achei a regra {seletor}")
        return m.group(1).replace(" ", "")

    def test_regra_global_dos_kpis_nao_mudou(self):
        # o Financeiro, o contrato e o equipamento continuam com a grade automática de antes
        regra = self._regra(".kpis")
        self.assertIn("grid-template-columns:repeat(auto-fit,minmax(160px,1fr))", regra)
        self.assertIn("gap:1px", regra)
        self.assertIn("margin-bottom:var(--sp-5)", regra)

    def test_bloco_e_um_container_nomeado(self):
        self.assertIn("container:kpis-bloco/inline-size", self._regra(".kpis-bloco"))

    def test_faixa_larga_tem_5_colunas(self):
        self.assertIn("grid-template-columns:repeat(5,1fr)", self._regra(".kpis-5"))

    def test_faixa_media_usa_6_colunas_3_mais_2(self):
        m = re.search(r"@container kpis-bloco \(max-width:799px\)\{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        corpo = m.group(1).replace(" ", "")
        self.assertIn(".kpis-5{grid-template-columns:repeat(6,1fr);}", corpo)
        self.assertIn(".kpis-5>.kpi{grid-column:span2;}", corpo)
        self.assertIn(".kpis-5>.kpi:nth-child(n+4){grid-column:span3;}", corpo)

    def test_celular_usa_2_colunas_e_o_quinto_ocupa_a_linha(self):
        m = re.search(r"@container kpis-bloco \(max-width:519px\)\{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        corpo = m.group(1).replace(" ", "")
        # minmax(0,1fr) e não 1fr: com 1fr a coluna cresce até o número (R$ 120.766,51) e o cartão passa da borda (passo C.1)
        self.assertIn(".kpis-5{grid-template-columns:repeat(2,minmax(0,1fr));}", corpo)
        # o reset precisa ser tão específico quanto o :nth-child(n+4) da faixa média, senão perde
        self.assertIn(".kpis-5>.kpi,.kpis-5>.kpi:nth-child(n+4){grid-column:auto;}", corpo)
        self.assertIn(".kpis-5>.kpi:last-child{grid-column:1/-1;}", corpo)

    def test_a_faixa_do_dashboard_nao_corta_a_dica_do_ponto_de_interrogacao(self):
        # a dica de "equipamentos disponíveis" abre para baixo, para fora da faixa: o overflow:hidden global (só para arredondar os cantos)
        # a cortava. Só a faixa do Dashboard fica sem corte; as outras telas com .kpis continuam como eram.
        self.assertIn("overflow:hidden", self._regra(".kpis"))
        self.assertIn("overflow:visible", self._regra(".kpis.kpis-5"))
        # e fica acima do cartão seguinte, para a dica aparecer inteira por cima dele
        bloco = self._regra("div.kpis-bloco")
        self.assertIn("position:relative", bloco)
        self.assertRegex(bloco, r"z-index:\d+")

    def test_cada_disposicao_arredonda_os_cantos_nas_celulas_certas(self):
        # sem o corte, os cantos arredondados passam para as células (borda de 1px: raio do cartão menos 1px)
        self.assertIn("--r-canto:calc(var(--r-lg)-1px)", self._regra(".kpis.kpis-5"))
        self.assertIn("border-radius:var(--r-canto)00var(--r-canto)", self._regra(".kpis-5>.kpi:nth-child(1)"))        # 5 em linha: 1º à esquerda
        self.assertIn("border-radius:0var(--r-canto)var(--r-canto)0", self._regra(".kpis-5>.kpi:nth-child(5)"))        # 5 em linha: 5º à direita
        media = re.search(r"@container kpis-bloco \(max-width:799px\)\{\n  \.kpis-5>\.kpi:nth-child\(1\)(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(media)
        corpo = media.group(0).replace(" ", "")
        for filho, raio in ((1, "var(--r-canto)000"), (3, "0var(--r-canto)00"), (4, "000var(--r-canto)"), (5, "00var(--r-canto)0")):    # 3 + 2: cantos da 1ª e da 2ª linha
            self.assertIn(f".kpis-5>.kpi:nth-child({filho}){{border-radius:{raio};}}", corpo)
        celular = re.search(r"@container kpis-bloco \(max-width:519px\)\{\n  \.kpis-5>\.kpi:nth-child\(2\)(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(celular)
        corpo = celular.group(0).replace(" ", "")
        self.assertIn(".kpis-5>.kpi:nth-child(2){border-radius:0var(--r-canto)00;}", corpo)                         # 2 + 2 + 1
        self.assertIn(".kpis-5>.kpi:nth-child(5){border-radius:00var(--r-canto)var(--r-canto);}", corpo)               # o último ocupa a linha: os dois cantos de baixo
        self.assertIn(".kpis-5>.kpi:nth-child(3){border-top-right-radius:0;}", corpo)                             # o 3º e o 4º deixam de ser canto (valia na disposição 3 + 2)
        self.assertIn(".kpis-5>.kpi:nth-child(4){border-bottom-left-radius:0;}", corpo)

    def test_linha_discreta_usa_so_tokens(self):
        regra = self._regra(".kpis-extra")
        self.assertIn("font-size:var(--fs-sm)", regra)
        self.assertIn("color:var(--text-muted)", regra)
        self.assertIn("flex-wrap:wrap", regra)
        self.assertNotRegex(regra, r"\d+px")  # espaçamentos vêm da régua (--sp-*)
        self.assertIn("color:var(--text)", self._regra(".kpis-extra strong"))


if __name__ == "__main__":
    unittest.main()
