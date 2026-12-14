"""ACE-07 da análise do frontend de 16/11/2026: os contrastes que o dono já decidiu manter ficam registrados e não podem piorar.

A análise mediu de novo, com os mesmos números de outubro, exceções que o dono decidiu manter (não reabrir): os links azuis do tema escuro (de 3,47 a 4,28 sobre o fundo, o cartão e o cinza das divisões); a setinha entre as etapas da ordem de serviço (uma figura: 3:1 basta, 3,77 no claro). Também trava o azul-marinho sobre o cinza claro e o anel de foco. este teste só registra as exceções (a lista está no README, "Contrastes que o dono decidiu manter") e impede que algum número PIORE sem
ninguém perceber: se uma cor dessas mudar para pior, o teste falha e a decisão volta ao dono.

Rodar com:
    python -m unittest tests.test_contrastes_decididos
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")
CSS_SEM_ESPACO = re.sub(r"\s+", " ", CSS)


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


class TestOsNumerosNaoPioram(unittest.TestCase):
    def test_azul_marinho_sobre_o_cinza_claro(self):
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            for fundo in ("--secundaria", "--secundaria-hover"):
                self.assertGreaterEqual(razao(tokens["--brand-navy"], tokens[fundo]), 7.0, (tema, fundo))      # botão de abrir algo novo e selo do menu

    def test_o_anel_de_foco_aparece_em_todo_fundo(self):
        self.assertEqual(CLARO["--foco"], "var(--navy)")
        self.assertIn(".sidebar{--foco:var(--navy);}", CSS_SEM_ESPACO)      # a barra lateral tem o fundo dos cartões desde o visual de 14/12/2026
        self.assertIn(".sidebar-busca-resultados{--foco:var(--navy);}", CSS_SEM_ESPACO)
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            for fundo in ("--bg", "--surface", "--surface-2"):
                self.assertGreaterEqual(razao(tokens["--navy"], tokens[fundo]), 3.0, (tema, fundo))
        for azul in ("--brand-navy", "--brand-navy-deep"):
            self.assertGreaterEqual(razao(CLARO["--secundaria"], CLARO[azul]), 7.0, azul)

    def test_links_do_tema_escuro(self):
        self.assertIn("a{color:var(--navy); text-decoration:none;}", CSS_SEM_ESPACO)
        for fundo in ("--bg", "--surface", "--surface-2"):
            self.assertGreaterEqual(razao(ESCURO["--navy"], ESCURO[fundo]), 3.4, fundo)                # hoje de 3,47 a 4,28

    def test_links_do_tema_claro_passam_com_folga(self):
        for fundo in ("--bg", "--surface", "--surface-2", "--surface-3"):
            self.assertGreaterEqual(razao(CLARO["--navy"], CLARO[fundo]), 7.0, fundo)

    def test_a_setinha_da_ordem_de_servico_e_uma_figura_com_3_para_1(self):
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            self.assertGreaterEqual(razao(tokens["--text-faint"], tokens["--surface"]), 3.0, tema)
        self.assertGreaterEqual(razao(CLARO["--text-faint"], CLARO["--surface"]), 3.7)             # hoje 3,77

    def test_a_busca_do_menu_mostra_o_anel_de_foco(self):
        self.assertIn('.sidebar-busca input[type="search"]:focus{outline:2px solid var(--foco); outline-offset:0; border-color:var(--foco); background:var(--surface);}', CSS_SEM_ESPACO)


class TestORegistro(unittest.TestCase):
    def test_o_readme_lista_as_exceções_com_os_numeros(self):
        trecho = README.split("**Contrastes que o dono decidiu manter**")[1].split("\n- **")[0]
        for esperado in ("3,47", "4,28", "3,77", "os-seta", "não reabrir", "tests/test_contrastes_decididos.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
