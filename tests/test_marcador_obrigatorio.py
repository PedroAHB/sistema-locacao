"""Teste do PASSO 3.2 do plano visual (Fase 3 — Formulários e tabelas): marcador de campo obrigatório.

- o asterisco solto (de contraste abaixo dos 4,5:1 sobre branco) virou a
  palavra "obrigatório", pequena, ao lado do rótulo — com cor própria (--req-fg) que passa de
  4,5:1 sobre TODAS as superfícies do sistema, nos dois temas;
- as legendas "* campo obrigatório" do rodapé de 4 formulários saíram: sem asterisco,
  elas não apontariam para nada;
- todo campo obrigatório que tem rótulo ganhou o marcador (alguns, como "Número do relatório",
  eram obrigatórios mas não tinham nenhum) — sem mudar QUAIS campos são required.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from tests.ajuda_js import ler_tela
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CSS_PATH = RAIZ / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = RAIZ / "app" / "templates"


def _luminancia(hexcolor):
    h = hexcolor.lstrip("#")
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(a, b):
    la, lb = _luminancia(a), _luminancia(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class TestMarcadorNosTemplates(unittest.TestCase):
    def test_nenhum_asterisco_solto_sobrou(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn('<span class="req">*</span>', texto, f"{arquivo.name} ainda tem o asterisco")

    def test_legenda_antiga_saiu(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn("campo obrigatório", texto, f"{arquivo.name} ainda tem a legenda do asterisco")

    def test_todo_marcador_diz_obrigatorio(self):
        total = 0
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            for m in re.finditer(r'<span class="req">(.*?)</span>', arquivo.read_text(encoding="utf-8")):
                total += 1
                self.assertEqual(m.group(1), "obrigatório", f"{arquivo.name}: marcador com texto {m.group(1)!r}")
        self.assertGreater(total, 25)

    def test_todo_campo_obrigatorio_com_rotulo_tem_marcador(self):
        # login.html tem só usuário e senha, ambos óbvios — fica sem marcador de propósito
        faltando = []
        for arquivo in sorted(TEMPLATES_DIR.glob("*.html")):
            if arquivo.name == "login.html":
                continue
            texto = arquivo.read_text(encoding="utf-8")
            for m in re.finditer(r'<div class="field[^"]*"[^>]*>(.*?)</div>', texto, re.S):
                bloco = m.group(1)
                obrigatorio = re.search(r"<(input|select|textarea)\b[^>]*\brequired\b", bloco)
                if "<label" in bloco and obrigatorio and 'class="req"' not in bloco:
                    rotulo = re.search(r"<label[^>]*>(.*?)</label>", bloco, re.S).group(1).strip()
                    faltando.append(f"{arquivo.name}: {rotulo}")
        self.assertEqual(faltando, [], f"campos obrigatórios sem marcador: {faltando}")

    def test_rotulo_dinamico_da_os_tambem_usa_a_palavra(self):
        html = ler_tela("manutencao_os_form.html")
        self.assertIn("rot.innerHTML = 'Descrição do problema <span class=\"req\">obrigatório</span>'", html)


class TestEstiloEContrasteDoMarcador(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_regra_usa_o_token_proprio_e_texto_pequeno(self):
        m = re.search(r"\.req\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("color:var(--req-fg)", regra)
        self.assertIn("font-size:var(--fs-xs)", regra)
        self.assertNotIn("var(--secundaria)", regra)

    def _token(self, bloco_regex, token):
        bloco = re.search(bloco_regex, self.css, re.S)
        self.assertIsNotNone(bloco)
        m = re.search(re.escape(token) + r":(#[0-9A-Fa-f]{6})", bloco.group(0))
        self.assertIsNotNone(m, f"não achei {token}")
        return m.group(1)

    def test_contraste_minimo_em_todas_as_superficies_nos_dois_temas(self):
        claro = r":root\{.*?\n\}"
        escuro = r':root\[data-theme="dark"\]\{.*?\n\}'
        cor_claro = self._token(claro, "--req-fg")
        cor_escuro = self._token(escuro, "--req-fg")
        for nome, bloco, cor in (("claro", claro, cor_claro), ("escuro", escuro, cor_escuro)):
            for superficie in ("--surface", "--surface-2", "--surface-3", "--bg"):
                c = _contraste(cor, self._token(bloco, superficie))
                self.assertGreaterEqual(c, 4.5, f"marcador sobre {superficie} no tema {nome}: {c:.2f}:1")


if __name__ == "__main__":
    unittest.main()
