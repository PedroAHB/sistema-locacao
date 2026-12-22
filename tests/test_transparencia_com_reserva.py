"""UI-02 (22/12/2026): a transparência média, com reserva sólida.

O que se trava: o padrão é sólido e o vidro só entra onde o navegador sabe fazer; no papel, no alto contraste e com a transparência do Windows desligada tudo volta a ser sólido; só o menu Exportar, o
resultado da busca do menu, o cabeçalho fixo e (de leve) o botão neutro usam; e, no pior caso (um bloco de texto, um botão azul ou uma etiqueta passando por trás), a letra continua com 4,5:1.

Rodar com:
    python -m unittest tests.test_transparencia_com_reserva
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.test_contrastes_decididos import CLARO, CSS, ESCURO, razao

SEM_COMENTARIO = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
SOLIDO = "--vidro:var(--surface); --vidro-fundo:var(--bg); --desfoque:none; --neutro:var(--surface); --neutro-hover:var(--surface-2); --neutro-borda:var(--border);"


def _mistura(cor, fundo, parte):
    """A cor `cor` com `parte` (0 a 1) de opacidade por cima de `fundo`."""
    a, b = ([int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)] for c in (cor, fundo))
    return "#" + "".join(f"{round(x * parte + y * (1 - parte)):02x}" for x, y in zip(a, b))


def _regras_com(variavel):
    return sorted(m.group(1).strip().split("\n")[-1].strip() for m in re.finditer(r"([^{}]+)\{[^{}]*var\(" + variavel + r"\)", SEM_COMENTARIO))


class TestAReservaSolida(unittest.TestCase):
    def test_o_padrao_e_solido_e_o_vidro_so_entra_com_suporte(self):
        padrao = SEM_COMENTARIO.index(":root{" + SOLIDO)
        suporte = SEM_COMENTARIO.index("@supports (backdrop-filter:blur(1px)) and (background:color-mix(in srgb, #000 50%, transparent)){")
        saida = SEM_COMENTARIO.index("@media print, (forced-colors: active), (prefers-reduced-transparency: reduce){\n  :root{" + SOLIDO)
        self.assertLess(padrao, suporte)
        self.assertLess(suporte, saida, "a volta ao sólido tem de vir depois, para vencer")

    def test_quem_usa_o_vidro(self):
        self.assertEqual(_regras_com("--vidro"), [".barra-acoes", ".menu-exportar-lista", ".sidebar-busca-resultados"])
        self.assertEqual(_regras_com("--vidro-fundo"), [".page-head:has(> .page-actions)::before"])
        self.assertEqual(_regras_com("--desfoque"), [".barra-acoes", ".menu-exportar-lista", ".page-head:has(> .page-actions)::before", ".sidebar-busca-resultados"])
        self.assertEqual(_regras_com("--neutro"), [".btn-ghost", ".btn-ghost:disabled:hover"])

    def test_o_fundo_da_janela_de_pergunta_tambem_tem_reserva(self):
        self.assertIn(".janela::backdrop{background:rgba(18,20,23,.6);}", SEM_COMENTARIO)
        self.assertIn("@media (forced-colors: active), (prefers-reduced-transparency: reduce){.janela::backdrop{background:rgb(18,20,23); backdrop-filter:none;}}", SEM_COMENTARIO)


class TestOContrasteNoPiorCaso(unittest.TestCase):
    ATRAS = ("--text", "--navy-solid", "--secundaria", "--bad-fg", "--warn-bg", "--ok-bg", "--bg", "--surface-3")

    def test_a_letra_sobre_o_vidro(self):
        parte = int(re.search(r"--vidro:color-mix\(in srgb, var\(--surface\) (\d+)%", SEM_COMENTARIO).group(1)) / 100
        self.assertGreaterEqual(parte, .86)
        for tema, t in (("claro", CLARO), ("escuro", ESCURO)):
            for atras in self.ATRAS:
                fundo = _mistura(t["--surface"], t[atras], parte)
                for letra in ("--text", "--text-muted"):
                    self.assertGreaterEqual(razao(t[letra], fundo), 4.5, (tema, atras, letra))
                cabecalho = _mistura(t["--bg"], t[atras], parte)                                      # o cabeçalho fixo: título, descrição e link
                for letra in ("--text", "--text-muted", "--navy"):
                    self.assertGreaterEqual(razao(t[letra], cabecalho), 4.5, (tema, atras, letra, "cabeçalho"))

    def test_a_letra_do_botao_neutro(self):
        for tema, t in (("claro", CLARO), ("escuro", ESCURO)):
            for atras in ("--bg", "--surface", "--surface-2", "--surface-3", "--warn-bg", "--bad-bg", "--info-bg"):
                self.assertGreaterEqual(razao(t["--text"], _mistura(t["--surface"], t[atras], .55)), 7, (tema, atras))
                self.assertGreaterEqual(razao(t["--text"], _mistura(t["--text"], t[atras], .07)), 7, (tema, atras, "com o mouse"))


if __name__ == "__main__":
    unittest.main()
