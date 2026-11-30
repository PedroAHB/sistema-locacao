"""ACE-06 da análise do frontend de 16/11/2026: as etiquetas (.pill) não perdem a forma no alto contraste do Windows.

No alto contraste (`forced-colors: active`) o navegador tira o fundo colorido da etiqueta; sem borda ela vira texto solto (o texto continua dizendo a situação, então nenhuma informação se perde, mas
a forma sim). Só nesse modo a etiqueta ganha `border:1px solid CanvasText`. A borda não fica sempre ligada porque, medido no navegador, ela faria todas as etiquetas (mais de 2.400 nas telas) crescerem 2 px
(26 px → 28 px) no uso normal; assim, fora do alto contraste, nada muda. A prova (a etiqueta antes e depois nos dois modos, no Edge com `--force-high-contrast`) foi feita à parte.

Como a borda está na classe-base `.pill`, toda etiqueta colorida (`pill-ok`, `pill-warn`...) precisa levar também `pill`; o teste que abre todas as telas confere isso em cada tela montada
(`tests/ajuda_etiquetas.py`).

Rodar com:
    python -m unittest tests.test_etiquetas_no_alto_contraste
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_etiquetas import etiquetas_sem_forma, total_de_etiquetas
from tests.ajuda_fila import BaseDaFila

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")


def _sem_comentario(css):
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def _tira_bloco(css, abertura):
    """Tira de `css` o bloco `@media ...{ ... }` que começa em `abertura` (conta as chaves, porque o bloco tem regras dentro)."""
    while abertura in css:
        i = css.index(abertura)
        fundo = css.index("{", i)
        nivel, j = 1, fundo + 1
        while nivel:
            nivel += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        css = css[:i] + css[j:]
    return css


CSS_LIMPO = _sem_comentario(CSS)
CSS_DO_USO_NORMAL = _tira_bloco(_tira_bloco(CSS_LIMPO, "@media print"), "@media (forced-colors: active)")


class TestARegra(unittest.TestCase):
    def test_so_no_alto_contraste_a_etiqueta_ganha_borda(self):
        self.assertIn("@media (forced-colors: active){ .pill{border:1px solid CanvasText;} }", CSS_LIMPO)

    def test_no_uso_normal_a_etiqueta_nao_tem_borda_e_nao_cresce(self):
        base = re.search(r"(?:^| )\.pill\{([^}]*)\}", CSS_DO_USO_NORMAL).group(1)
        self.assertNotRegex(base.replace("border-radius", ""), r"border")                  # (o border-radius é o canto redondo, não uma borda)
        self.assertIn("padding:var(--sp-1) var(--sp-3)", base)                              # 4 + 4 + a linha de 18 = os 26 px de sempre

    def test_nenhuma_regra_da_pill_escreve_borda_fora_do_alto_contraste_e_do_papel(self):
        achadas = 0
        for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS_DO_USO_NORMAL):
            if re.search(r"(?<![\w-])\.pill(?![\w-])", seletor):
                achadas += 1
                self.assertNotRegex(corpo.replace("border-radius", ""), r"border", seletor)
        self.assertGreater(achadas, 0)

    def test_o_papel_continua_com_a_borda_propria(self):
        """No papel a etiqueta já tem borda (preto no branco, PAD/DEF-09): o alto contraste não mexe nisso."""
        papel = CSS_LIMPO[CSS_LIMPO.index("@media print"):]
        self.assertIn(".pill, .pill-ok, .pill-warn, .pill-bad, .pill-info, .pill-muted{background:none; color:#000; border:1px solid #444;", papel)


class TestOAjudante(unittest.TestCase):
    def test_etiqueta_com_a_base_passa(self):
        self.assertEqual(etiquetas_sem_forma('<span class="pill pill-ok">Pago</span><span class="pill pill-muted">x</span>'), [])

    def test_cor_sem_a_base_nao_passa(self):
        achado = etiquetas_sem_forma('<p>a</p>\n<span class="pill-warn">Parcial</span>')
        self.assertEqual(achado, [('<span class="pill-warn">', 2)])

    def test_a_base_sozinha_passa_e_nao_conta_como_colorida(self):
        self.assertEqual(etiquetas_sem_forma('<span class="pill">x</span>'), [])
        self.assertEqual(total_de_etiquetas('<span class="pill">x</span>'), 0)

    def test_conta_as_coloridas(self):
        self.assertEqual(total_de_etiquetas('<i class="pill pill-ok"></i><i class="pill pill-bad"></i><i class="u-x"></i>'), 2)


class TestAsFontes(unittest.TestCase):
    def test_a_pill_do_javascript_leva_a_base(self):
        total = 0
        for caminho in sorted((RAIZ / "app" / "static" / "js").glob("*.js")):
            for literal in re.findall(r"""['"`]([^'"`\n]*\bpill-(?:ok|warn|bad|info|muted)\b[^'"`\n]*)['"`]""", caminho.read_text(encoding="utf-8")):
                total += 1
                self.assertIn("pill", literal.split(), f"{caminho.name}: {literal}")
        self.assertGreater(total, 0)

    def test_nenhum_modelo_escreve_a_cor_de_etiqueta_sozinha_numa_classe_fixa(self):
        """Nos modelos a cor também pode vir de uma variável (`class="pill {{ cor }}"`, conferida nas telas montadas); aqui só as classes escritas por extenso."""
        for caminho in sorted((RAIZ / "app" / "templates").glob("*.html")):
            for valor in re.findall(r'class="([^"]*)"', caminho.read_text(encoding="utf-8")):
                if re.search(r"\bpill-(?:ok|warn|bad|info|muted)\b", valor) and "{{" not in valor:
                    self.assertIn("pill", valor.split(), f"{caminho.name}: {valor}")


class TestNaTela(BaseDaFila):
    def test_a_lista_de_equipamentos_tem_etiquetas_e_todas_com_a_base(self):
        self._catalogo("Plataforma Metálica")
        corpo = self._pedido("GET", "/equipamentos").corpo
        self.assertGreater(total_de_etiquetas(corpo), 0)
        self.assertEqual(etiquetas_sem_forma(corpo), [])

    def test_o_teste_que_abre_todas_as_telas_confere_as_etiquetas(self):
        abertura = (RAIZ / "tests" / "test_abertura_de_todas_as_telas.py").read_text(encoding="utf-8")
        self.assertIn("from tests.ajuda_etiquetas import etiquetas_sem_forma", abertura)
        self.assertIn("etiquetas_sem_forma(corpo)", abertura)


class TestOGuiaEOReadme(unittest.TestCase):
    def test_o_guia_explica_o_alto_contraste(self):
        guia = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
        self.assertIn("forced-colors", guia)
        self.assertIn("alto contraste do Windows", guia)

    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Etiqueta no alto contraste do Windows**")[1].split("\n- **")[0]
        for esperado in ("forced-colors: active", "CanvasText", "26 px", "28 px", "--force-high-contrast", "tests/test_etiquetas_no_alto_contraste.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
