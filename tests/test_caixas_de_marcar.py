"""ACE-05 da análise do frontend de 16/11/2026: as caixinhas de marcar e as bolinhas de escolha ficam com 18 px, na cor da marca.

Medido: as caixinhas de marcar tinham 13 × 13 px, o tamanho padrão do navegador: passam na regra de acessibilidade só pela exceção do espaço em volta, mas são pequenas para o dedo no celular e para
quem treme a mão (29 caixinhas em 13 telas; a Fila de revisão tem uma por linha, até 304 por página, mais a "marcar todos"). O dono escolheu (19/11/2026): 18 px, na cor azul da marca, e as 2 bolinhas de
escolha da tela de unir cadastros acompanham (mesmo tamanho, mesma cor). Uma regra só no `style.css`: `input[type=checkbox], input[type=radio]{width:18px; height:18px; margin-top:0;
margin-bottom:0; vertical-align:middle; accent-color:var(--navy); flex-shrink:0;}`, depois da regra `.checkbox-row input{width:auto;}`, que também mira o input e senão deixava as caixinhas dos
`.checkbox-row` com 13 px. A cor é a `--navy` (e não a `--navy-solid` dos botões) porque no tema escuro o azul dos botões dá 2,95:1 contra o cartão (uma figura precisa de 3:1) e o azul `--navy` dá
3,84:1; no tema claro os dois são o mesmo azul-marinho. As margens de cima e de baixo zeradas e o `vertical-align:middle` existem porque, medido no navegador, a caixa de 18 px com os 3 px de margem do
navegador, alinhada pela linha de base do texto, fazia a linha dos títulos da Fila de revisão crescer 5 px; assim ela cabe na linha de 20 px e nada ao redor se mexe na vertical.

Os testes conferem a regra, a ordem, o contraste da cor nos dois temas, que nenhuma outra regra nem nenhuma tela escreve o tamanho de uma caixinha, e o guia e o README. A medida no navegador (o tamanho,
a cor e que nada ao redor mudou de lugar, nos dois temas e no celular) foi feita à parte.

Rodar com:
    python -m unittest tests.test_caixas_de_marcar
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")
CSS_SEM_ESPACO = re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S))
REGRA = "input[type=checkbox], input[type=radio]{width:18px; height:18px; margin-top:0; margin-bottom:0; vertical-align:middle; accent-color:var(--navy); flex-shrink:0;}"


def _bloco(seletor):
    i = CSS.index(seletor + "{")
    return CSS[i + len(seletor) + 1:CSS.index("}", i)]


def _tokens(bloco):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+);", bloco)}


CLARO = _tokens(_bloco(":root"))
ESCURO = {**CLARO, **_tokens(_bloco(':root[data-theme="dark"]'))}


def _luminancia(cor):
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    cor = cor.strip().lstrip("#")
    r, g, b = (int(cor[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def razao(a, b):
    la, lb = _luminancia(a), _luminancia(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class TestARegra(unittest.TestCase):
    def test_a_caixinha_e_a_bolinha_tem_18_px_e_a_cor_da_marca(self):
        self.assertIn(REGRA, CSS_SEM_ESPACO)

    def test_a_regra_vem_depois_da_do_checkbox_row_que_tambem_mira_o_input(self):
        self.assertIn(".checkbox-row input{width:auto;}", CSS_SEM_ESPACO)
        self.assertGreater(CSS_SEM_ESPACO.index(REGRA), CSS_SEM_ESPACO.index(".checkbox-row input{width:auto;}"))

    def test_nenhuma_outra_regra_escreve_o_tamanho_da_caixinha(self):
        for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS_SEM_ESPACO):
            if ("[type=checkbox]" in seletor or "[type=radio]" in seletor) and seletor.strip() != "input[type=checkbox], input[type=radio]":
                self.assertNotRegex(corpo, r"(?<![\w-])(width|height|min-width|min-height|zoom|transform)\s*:", seletor)
        for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS_SEM_ESPACO):
            if seletor.strip() == ".checkbox-row input":
                self.assertEqual(corpo.strip(), "width:auto;")                                                 # a regra de cima só desliga o 100% dos campos; o tamanho vem da nova

    def test_a_cor_marcada_tem_3_para_1_nos_dois_temas(self):
        """Uma figura (a caixinha marcada) precisa de 3:1 contra o que está atrás: o fundo, o cartão e o cinza das divisórias."""
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            for fundo in ("--bg", "--surface", "--surface-2"):
                self.assertGreaterEqual(razao(tokens["--navy"], tokens[fundo]), 3.0, f"{tema}: caixinha marcada sobre {fundo}")


class TestAsTelas(unittest.TestCase):
    def test_nenhuma_tela_escreve_o_tamanho_de_uma_caixinha_ou_bolinha(self):
        total = 0
        for caminho in MODELOS:
            for tag in re.findall(r'<input\b[^>]*type="(?:checkbox|radio)"[^>]*>', caminho.read_text(encoding="utf-8")):
                total += 1
                self.assertNotRegex(tag, r'\s(style|width|height)=', f"{caminho.name}: {tag[:90]}")
        self.assertGreaterEqual(total, 31, "caixinhas e bolinhas nos modelos (29 e 2)")


class TestOGuiaEOReadme(unittest.TestCase):
    def test_o_guia_diz_o_tamanho_e_a_cor(self):
        guia = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
        for esperado in ("18 px", "caixinha de marcar", "accent-color"):
            self.assertIn(esperado, guia)

    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Caixinha de marcar e bolinha de escolha**")[1].split("\n- **")[0]
        for esperado in ("18 px", "accent-color", "--navy", "checkbox-row", "tests/test_caixas_de_marcar.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
