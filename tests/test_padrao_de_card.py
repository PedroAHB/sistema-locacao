"""Teste do PASSO 2.5 do plano visual (Fase 2 — Sistema de design): padrão de card.

- .card-cabecalho (título + área de ações) no lugar de divs com display:flex
  escritas à mão a cada card que precisa de um título com uma ação ao lado;
- .subcard com um raio só (--r-md), em vez do --r-lg que tinha ficado por engano
  no passo 2.4;
- padding de card igual (24px, --sp-5) e margem entre cards igual (16px,
  --sp-4) em todo lugar — os 3 cards do dashboard que tinham margin-bottom:26px
  soltos agora usam o mesmo padrão dos demais.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de
negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"


class TestCardCabecalho(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_regra_definida_com_titulo_e_acao_lado_a_lado(self):
        m = re.search(r"\.card-cabecalho\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("display:flex", regra)
        self.assertIn("justify-content:space-between", regra)

    def test_h2_dentro_do_cabecalho_nao_dobra_a_margem(self):
        m = re.search(r"\.card-cabecalho h2\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("margin-bottom:0", m.group(1).replace(" ", ""))

    def test_dashboard_e_contrato_usam_a_classe_no_lugar_do_flex_a_mao(self):
        dashboard = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")
        contrato = (TEMPLATES_DIR / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('class="card-cabecalho"', dashboard)
        self.assertIn('class="card-cabecalho"', contrato)
        # o header do card de Manutenção não pode mais ter o flex escrito à mão
        self.assertNotRegex(
            dashboard,
            r'<div style="display:flex; justify-content:space-between; align-items:baseline;[^"]*">\s*<h2>Manuten',
        )


class TestSubcardUmRaioSo(unittest.TestCase):
    def test_subcard_usa_r_md(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"\.subcard\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("background:var(--surface-2)", regra)
        self.assertIn("border-radius:var(--r-md)", regra)


class TestPaddingEMargemDeCardIguais(unittest.TestCase):
    def test_padding_do_card_e_24px(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"^\.card\{([^}]*)\}", css, re.M)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("padding:var(--sp-5)var(--sp-5)", regra)
        self.assertIn("margin-bottom:var(--sp-4)", regra)

    def test_dashboard_nao_tem_mais_margem_de_card_solta(self):
        dashboard = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")
        self.assertNotIn("margin-bottom:26px", dashboard)


if __name__ == "__main__":
    unittest.main()
