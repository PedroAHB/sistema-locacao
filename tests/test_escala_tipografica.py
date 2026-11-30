"""Teste do PASSO 2.1 do plano visual (Fase 2 — Sistema de design): os 17 tamanhos de fonte do CSS
(e os font-size soltos nos templates) viram 6 tokens (--fs-xs a --fs-kpi), sem nada abaixo de 12px.
Cada valor foi para o token mais próximo, com duas exceções semânticas justificadas pelo próprio
nome do token: título de card usa --fs-lg (não o mais próximo por distância, --fs-md, que deixaria
o título do mesmo tamanho do corpo — exatamente o problema que este passo corrige) e valores de KPI
usam --fs-kpi (não --fs-xl, para não ficarem do mesmo tamanho do título da página).

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"

TOKENS = {"--fs-xs": "12px", "--fs-sm": "14px", "--fs-md": "16px", "--fs-lg": "18px", "--fs-xl": "24px", "--fs-kpi": "28px"}


class TestTokensDefinidos(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_os_6_tokens_existem_com_o_valor_certo(self):
        for nome, valor in TOKENS.items():
            self.assertIn(f"{nome}:{valor}", self.css.replace(" ", ""), f"falta {nome}:{valor} no :root")

    def test_nenhum_token_fica_abaixo_de_12px(self):
        for valor in TOKENS.values():
            self.assertGreaterEqual(int(valor.replace("px", "")), 12)


class TestNenhumFontSizeBrutoSobrou(unittest.TestCase):
    """Depois da substituição, só as 6 linhas que DEFINEM os tokens (dentro de :root) podem ter um
    número junto de font-size — todo o resto do arquivo (e dos templates) usa var(--fs-*)."""

    def _sobrou_valor_bruto(self, texto):
        return re.search(r"font-size:\s*\d", texto)

    def test_style_css_so_tem_numero_nas_definicoes_dos_tokens(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        # remove o bloco onde os tokens são definidos (o único lugar com "--fs-...:NNpx")
        sem_definicoes = re.sub(r"--fs-[\w-]+:\s*\d+px;", "", css)
        self.assertIsNone(self._sobrou_valor_bruto(sem_definicoes), "sobrou um font-size em px direto no CSS")

    def test_templates_sem_font_size_em_px(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            html = arquivo.read_text(encoding="utf-8")
            m = self._sobrou_valor_bruto(html)
            self.assertIsNone(m, f"{arquivo.name} ainda tem font-size em px direto: {m.group(0) if m else ''}")


class TestCorpoDaPagina(unittest.TestCase):
    def test_body_usa_o_token_md_e_altura_de_linha_1_5(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        # "html,body{height:100%;}" também bate com "body\{...\}" — a regra de verdade é a que
        # define a margem/fonte da página, não esse reset de altura
        m = re.search(r"body\{[^}]*margin[^}]*\}", css)
        self.assertIsNotNone(m)
        corpo = m.group(0).replace(" ", "")
        self.assertIn("font-size:var(--fs-md)", corpo)
        self.assertIn("line-height:1.5;", corpo)


class TestExcecoesSemanticasNomeadas(unittest.TestCase):
    """--fs-lg (não --fs-md) para título de card, e --fs-kpi (não --fs-xl) para valores de KPI —
    ambos mais distantes do valor NUMÉRICO original, mas corretos pelo papel que o nome do token já
    define; sem essas duas exceções o passo não resolveria o problema que motivou o diagnóstico."""

    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_titulo_de_card_usa_fs_lg(self):
        m = re.search(r"\.card h2\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("var(--fs-lg)", m.group(1))

    def test_valor_de_kpi_do_dashboard_usa_fs_kpi(self):
        m = re.search(r"\.kpi \.v\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("var(--fs-kpi)", m.group(1))

    def test_valor_de_kpi_de_manutencao_usa_fs_kpi(self):
        m = re.search(r"\.manut-kpi \.v\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("var(--fs-kpi)", m.group(1))

    def test_titulo_de_pagina_usa_fs_xl_nao_fs_kpi(self):
        # o h1 da página continua distinto (menor) dos valores de KPI, mesmo tendo o mesmo valor em
        # px hoje (24px) — são tokens diferentes de propósito
        m = re.search(r"\.page-head h1\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("var(--fs-xl)", m.group(1))


if __name__ == "__main__":
    unittest.main()
