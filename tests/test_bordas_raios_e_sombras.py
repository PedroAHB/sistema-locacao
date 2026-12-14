"""Teste do PASSO 2.4 do plano visual (Fase 2 — Sistema de design): bordas, raios e sombras.

- 4 tokens de raio (--r-sm:4px, --r-md:8px para controles, --r-lg:12px para cards,
  --r-pill para badges/círculos) no lugar dos 7 valores soltos que existiam
  (4, 6, 8, 10, 12, 20 e 50%);
- --r-pill usa um valor bem maior que qualquer caixa real (o navegador limita
  sozinho a 50% da altura) — funciona tanto para o badge/pill quanto para os
  círculos (.ajuda-icone, .pizza, .pizza-dot), sem precisar de duas regras;
- 2 tokens de sombra (--shadow-card sutil, --shadow-pop para menus/.ajuda-texto);
- .kpis, .filter-bar, .pizza e .manut-kpi perderam a sombra.

Exceção documentada: o raio do logo da marca (.brand-logo, 16px no desktop e
10px no menu mobile) fica fora da régua — é a forma do logotipo, não um raio
de "controle/card" do sistema de design.

Só verifica a estrutura do CSS, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"


class TestTokensDeRaioESombra(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_quatro_tokens_de_raio_no_root(self):
        raiz = re.search(r":root\{([^}]*)\}", self.css, re.S)
        self.assertIsNotNone(raiz)
        bloco = raiz.group(1).replace(" ", "")
        self.assertIn("--r-sm:4px", bloco)
        self.assertIn("--r-md:8px", bloco)
        self.assertIn("--r-lg:12px", bloco)
        self.assertIn("--r-pill:999px", bloco)

    def test_dois_tokens_de_sombra_definidos_nos_dois_temas(self):
        for bloco_regex in (r":root\{([^}]*)\}", r':root\[data-theme="dark"\]\{([^}]*)\}'):
            m = re.search(bloco_regex, self.css, re.S)
            self.assertIsNotNone(m)
            texto = m.group(1).replace(" ", "")
            self.assertIn("--shadow-card:", texto)
            self.assertIn("--shadow-pop:", texto)

    def test_nao_sobra_referencia_aos_tokens_antigos(self):
        self.assertNotIn("var(--radius)", self.css)
        self.assertNotRegex(self.css, r"var\(--shadow\)(?!-)")


class TestValoresDeRaioForamMigrados(unittest.TestCase):
    """Só o raio do logo da marca (forma do logotipo, não um raio de sistema de
    design) pode continuar como número solto — todo o resto usa os tokens."""

    EXCECOES_LOGO = ("8px",)      # o símbolo de 32 px ao lado do nome (visual de 14/12/2026; antes 112 px com 16 px de canto, e 44 px com 10 px no celular)

    def test_nenhum_border_radius_solto_fora_do_logo(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        sobrando = []
        for m in re.finditer(r"border-radius\s*:\s*([^;{}]+);", css):
            valor = m.group(1).strip()
            if "var(--r-" in valor:
                continue
            if valor in self.EXCECOES_LOGO:
                continue
            sobrando.append(valor)
        self.assertEqual(sobrando, [], f"border-radius fora da régua e fora da exceção do logo: {sobrando}")

    def test_logo_da_marca_continua_fora_da_regua(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        self.assertRegex(css, r"\.sidebar \.brand-logo\{[^}]*width:32px; height:32px; border-radius:8px")


class TestSombraRemovidaDosQuatroComponentes(unittest.TestCase):
    def test_kpis_filter_bar_pizza_manut_kpi_sem_sombra(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        for seletor in (".kpis", ".filter-bar", ".pizza", ".manut-kpi"):
            m = re.search(re.escape(seletor) + r"\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"não achei {seletor}")
            self.assertNotIn("box-shadow", m.group(1), f"{seletor} ainda tem box-shadow")


class TestSombraDePopoverNosMenusEAjuda(unittest.TestCase):
    def test_resultados_de_busca_e_ajuda_texto_usam_shadow_pop(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"\.sidebar-busca-resultados\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        self.assertIn("box-shadow:var(--shadow-pop)", m.group(1).replace(" ", ""))
        m2 = re.search(r"\.ajuda-texto\{([^}]*)\}", css, re.S)
        self.assertIsNotNone(m2)
        self.assertIn("box-shadow:var(--shadow-pop)", m2.group(1).replace(" ", "").replace("\n", ""))

    def test_card_usa_shadow_card(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"^\.card\{([^}]*)\}", css, re.M)
        self.assertIsNotNone(m)
        self.assertIn("box-shadow:var(--shadow-card)", m.group(1).replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
