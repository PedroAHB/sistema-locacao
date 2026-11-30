"""Teste do PASSO 4.3 do plano visual (Fase 4 — Telas densas): Dashboard em camadas.

- a ordem da tela: indicadores, (contratos pendentes de devolução, quando há), gráficos (barras e
  pizzas), Manutenção, listas (equipamentos mais alugados, clientes) e, por último, a fila de revisão;
- o bloco de Manutenção vira uma linha compacta quando TODOS os números são zero e não há nada na lista
  de atenção; se qualquer um deles tiver valor, o bloco completo de antes volta igual;
- as listas e a fila ganham o link "ver todos" (para a lista completa que já existe), sem rota nova;
- as duas tabelas de clientes deixam de ter rolagem interna (são tabelas pequenas de resumo);
- nenhum cálculo muda: o template só reordena e esconde/mostra, sem nova variável vinda do servidor.

Só verifica a estrutura do CSS/HTML e renderiza o trecho de Manutenção com números de mentira.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from app import manutencao as manutencao_mod

RAIZ = Path(__file__).resolve().parent.parent
CSS_PATH = RAIZ / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = RAIZ / "app" / "templates"
HTML = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")


class TestOrdemDasCamadas(unittest.TestCase):
    def test_ordem_dos_blocos(self):
        marcas = [
            '<div class="kpis-bloco">',
            '<h2>Contratos pendentes de devolução</h2>',
            "<h2>Contratos por mês",
            '<div class="grid-4">',
            "{% set manut_zerada",
            '<div class="grid-3 grid-listas">',
            "<h2>Fila de revisão</h2>",
        ]
        posicoes = [HTML.index(m) for m in marcas]
        self.assertEqual(posicoes, sorted(posicoes), "os blocos do Dashboard saíram da ordem das camadas")

    def test_listas_na_ordem_equipamentos_e_clientes(self):
        i_eq = HTML.index("<h2>Equipamentos mais alugados</h2>")
        i_vol = HTML.index("<h2>Clientes com maior volume</h2>")
        i_fat = HTML.index("<h2>Clientes com maior faturamento</h2>")
        self.assertLess(i_eq, i_vol)
        self.assertLess(i_vol, i_fat)

    def test_nada_de_novo_vindo_do_servidor(self):
        # só as variáveis que o dashboard.py já entregava; o "manut_zerada" é calculado no próprio template
        py = (RAIZ / "app" / "routers" / "dashboard.py").read_text(encoding="utf-8")
        self.assertNotIn("manut_zerada", py)
        self.assertNotIn("camada", py.lower())


class TestVerTodos(unittest.TestCase):
    def test_tres_listas_com_link_para_a_lista_completa(self):
        self.assertEqual(HTML.count('class="ver-todos link-camada"'), 3)
        self.assertIn('href="/equipamentos" aria-label="Ver todos os equipamentos">ver todos →', HTML)
        self.assertEqual(HTML.count('href="/clientes" aria-label="Ver todos os clientes">ver todos →'), 2)

    def test_cada_lista_e_um_cartao_de_lista(self):
        self.assertEqual(HTML.count('<div class="card card-lista">'), 3)

    def test_fila_de_revisao_usa_o_cabecalho_padrao_de_card(self):
        self.assertRegex(
            HTML,
            r'<div class="card-cabecalho">\s*<h2>Fila de revisão</h2>\s*'
            r'<a class="link-camada" href="/pendencias">ver todas →</a>\s*</div>',
        )

    def test_tabelas_de_clientes_sao_compactas_e_dentro_do_table_wrap(self):
        for titulo in ("Clientes com maior volume", "Clientes com maior faturamento"):
            pos = HTML.index(f"<h2>{titulo}</h2>")
            trecho = HTML[pos:HTML.index("</table>", pos)]
            self.assertIn('<div class="table-wrap">', trecho, titulo)
            self.assertIn('<table class="compacta">', trecho, titulo)


class TestCssDasCamadas(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _regra(self, seletor):
        m = re.search(re.escape(seletor) + r"\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, f"não achei a regra {seletor}")
        return m.group(1).replace(" ", "")

    def test_linha_compacta_usa_so_tokens_e_quebra_no_celular(self):
        regra = self._regra(".card.card-linha")
        self.assertIn("flex-wrap:wrap", regra)
        self.assertIn("padding-block:var(--sp-3)", regra)
        self.assertNotRegex(regra, r"\d+px")
        self.assertIn("margin-bottom:0", self._regra(".card-linha h2"))
        self.assertIn("var(--fs-sm)", self._regra(".card-linha p"))
        self.assertIn("color:var(--text-muted)", self._regra(".card-linha p"))

    def test_link_ver_todos_fica_no_pe_do_cartao(self):
        self.assertIn("flex-direction:column", self._regra(".card-lista"))
        regra = self._regra(".card-lista .ver-todos")
        self.assertIn("margin-top:auto", regra)
        self.assertIn("align-self:flex-start", regra)

    def test_link_da_camada_passa_de_4_5_no_escuro(self):
        # o --navy comum de link dá 3,84:1 no escuro; o --navy-deep (tom mais claro no escuro) passa de 4,5:1
        self.assertIn("color:var(--navy-deep)", self._regra(".link-camada"))

    def test_listas_em_tela_media_ficam_2_mais_1(self):
        m = re.search(r"@media \(min-width:901px\) and \(max-width:1200px\)\{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        corpo = m.group(1).replace(" ", "")
        self.assertIn(".grid-listas{grid-template-columns:repeat(2,1fr);}", corpo)
        self.assertIn(".grid-listas>:last-child{grid-column:1/-1;}", corpo)


def _trecho_manutencao():
    """O trecho do dashboard.html que decide entre a linha compacta e o bloco completo."""
    m = re.search(
        r"\{# Sem nenhum número.*?\{\{ tabela_atencao\(manutencao\.atencao\) \}\}\s*</div>\s*\{% endif %\}",
        HTML,
        re.S,
    )
    assert m, "não achei o trecho de Manutenção no dashboard.html"
    return m.group(0)


def _renderizar(**manutencao):
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)))
    for nome in ("horas", "moeda", "data", "data_hora"):
        env.filters[nome] = lambda v, *a, **k: v
    env.globals["manut"] = manutencao_mod  # o app registra o módulo como global dos templates
    base = {"em_manutencao": 0, "vencidas": 0, "proximas": 0, "programadas": 0, "aguardando": 0,
            "liberados": 0, "os_abertas": 0, "atencao": []}
    base.update(manutencao)
    cabecalho = ('{% from "_manutencao_macros.html" import tabela_atencao %}'
                 '{% from "_icones.html" import icone %}')
    return env.from_string(cabecalho + _trecho_manutencao()).render(manutencao=base)


ITEM_ATENCAO = {
    "id": 1, "unidade_id": None, "equipamento_id": 7, "equipamento_nome": "Roçadeira", "patrimonio": None,
    "nome": "Troca de óleo", "limite_texto": "100 h",
    "avaliacao": {"mensagem": "vencida", "horimetro_atual": None, "dias_em_campo": None, "situacao": "vencida"},
}


class TestManutencaoCompactaQuandoZerada(unittest.TestCase):
    def test_tudo_zero_vira_uma_linha(self):
        html = _renderizar()
        self.assertIn("card card-linha", html)
        self.assertIn("<h2>Manutenção</h2>", html)
        self.assertIn("Nada pendente:", html)
        self.assertIn('href="/manutencao"', html)
        self.assertNotIn("manut-kpi", html)
        self.assertNotIn("Manutenções que exigem atenção", html)

    def test_qualquer_numero_diferente_de_zero_traz_o_bloco_completo(self):
        for chave in ("em_manutencao", "vencidas", "proximas", "programadas", "aguardando", "liberados", "os_abertas"):
            html = _renderizar(**{chave: 2})
            self.assertNotIn("card-linha", html, chave)
            self.assertEqual(len(re.findall(r'class="manut-kpi[ "]', html)), 7, chave)
            self.assertIn("Manutenções que exigem atenção", html, chave)

    def test_lista_de_atencao_preenchida_traz_o_bloco_completo_com_borda_de_alerta(self):
        html = _renderizar(atencao=[ITEM_ATENCAO])
        self.assertNotIn("card-linha", html)
        self.assertIn('class="card u-borda-aviso"', html)                     # a borda de alerta é a peça u-borda-aviso (antes style="border-color:var(--warn-fg);"; PAD-01)
        self.assertIn("Roçadeira", html)

    def test_bloco_completo_mantem_os_sete_indicadores_e_os_textos(self):
        html = _renderizar(em_manutencao=1)
        for texto in (
            "equipamentos em manutenção", "manutenções vencidas", "manutenções próximas",
            "manutenções programadas", "aguardando manutenção", "disponíveis após manutenção (30 dias)",
            "ordens de serviço abertas", "Abrir painel de manutenção →",
        ):
            self.assertIn(texto, html)

    def test_a_condicao_olha_os_oito_campos(self):
        m = re.search(r"\{% set manut_zerada = (.*?) %\}", HTML, re.S)
        self.assertIsNotNone(m)
        for campo in ("em_manutencao", "vencidas", "proximas", "programadas", "aguardando", "liberados", "os_abertas", "atencao"):
            self.assertIn(f"manutencao.{campo}", m.group(1))


if __name__ == "__main__":
    unittest.main()
