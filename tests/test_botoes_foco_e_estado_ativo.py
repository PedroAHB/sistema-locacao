"""Teste do PASSO 1.5 do plano visual (Fase 1 — Correções que afetam o uso):

- button{font-family:inherit} global: os botões nativos (Sair, Tema, o menu do celular) deixam de
  cair na fonte padrão do navegador (normalmente Arial) e passam a usar a mesma fonte da página;
- um único anel de foco (:focus-visible), mesma cor e espessura do anel que os campos já tinham,
  para .btn, a, .nav-link, .tab, a.kpi, a.card, summary e .th-sort — antes só os campos tinham
  anel próprio;
- .btn:active ganha um estado discreto (escurece um pouco ao ser pressionado).

Só verifica a estrutura do CSS, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"

SELETORES_DO_ANEL = [
    ".btn", "a", ".nav-link", ".tab", "a.kpi", "a.card", "summary", ".th-sort",
]


class TestFonteDosBotoesNativos(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_button_generico_herda_a_fonte_da_pagina(self):
        m = re.search(r"(?<![.\w-])button\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, "falta a regra global button{...}")
        self.assertIn("font-family:inherit", m.group(1).replace(" ", ""))

    def test_regra_fica_perto_do_reset_de_links_no_topo_do_arquivo(self):
        # button{...} entra cedo no arquivo (junto do reset de "a"), não escondida lá embaixo —
        # assim vale pra qualquer <button> novo que apareça no sistema, sem precisar lembrar de repetir
        pos_a = self.css.index("a:hover{text-decoration:underline;}")
        pos_button = re.search(r"(?<![.\w-])button\{", self.css).start()
        pos_btn_classe = self.css.index(".btn{")
        self.assertLess(pos_a, pos_button)
        self.assertLess(pos_button, pos_btn_classe)


class TestAnelDeFocoUnico(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(
            r"((?:[\w.-]+:focus-visible,\s*)+[\w.-]+:focus-visible)\{([^}]*)\}", self.css,
        )
        self.assertIsNotNone(m, "não achei a regra de :focus-visible dos elementos que não são campo")
        self.seletor, self.propriedades = m.group(1), m.group(2)

    def test_cobre_todos_os_elementos_pedidos(self):
        for seletor in SELETORES_DO_ANEL:
            self.assertIn(f"{seletor}:focus-visible", self.seletor, f"falta {seletor}:focus-visible no anel único")

    def test_anel_tem_espessura_de_2_a_3px_e_offset(self):
        m = re.search(r"outline:(\d+)px solid[^;]+;\s*outline-offset:(\d+)px", self.propriedades)
        self.assertIsNotNone(m, "não achei outline/outline-offset na regra")
        espessura, offset = int(m.group(1)), int(m.group(2))
        self.assertIn(espessura, (2, 3))
        self.assertGreater(offset, 0, "o passo pede um anel 'com offset' — offset 0 é o mesmo dos campos")

    def test_usa_a_mesma_cor_do_anel_dos_campos(self):
        anel_campo = re.search(r"input:focus,[^{]*\{([^}]*)\}", self.css).group(1)
        cor_campo = re.search(r"outline:\d+px solid ([^;]+);", anel_campo).group(1).strip()
        cor_geral = re.search(r"outline:\d+px solid ([^;]+);", self.propriedades).group(1).strip()
        self.assertEqual(cor_campo, cor_geral, "o anel dos botões/links deveria usar a mesma cor do anel dos campos")

    def test_nao_mexeu_no_anel_ja_existente_da_dica_de_ajuda(self):
        # .ajuda-icone já tinha seu próprio :focus-visible (info-fg) antes deste passo — continua existindo
        self.assertIn(".ajuda:focus-visible .ajuda-icone", self.css)


class TestEstadoAtivoDoBotao(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_btn_active_existe_e_e_discreto(self):
        m = re.search(r"\.btn:active\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, "falta a regra .btn:active{...}")
        prop = m.group(1)
        # (visual de 14/12/2026) o botão apertado encolhe um pouco, no lugar de escurecer
        self.assertIn("transform:scale(", prop)
        valor = float(re.search(r"scale\(([\d.]+)\)", prop).group(1))
        # "discreto": perto de 1 (não pode ficar quase preto nem sem efeito nenhum)
        self.assertTrue(0.85 <= valor < 1.0, f"brightness {valor} não parece um efeito discreto")

    def test_active_vem_depois_do_hover_no_mesmo_bloco_do_btn(self):
        pos_hover = self.css.index(".btn:hover{")
        pos_active = self.css.index(".btn:active{")
        pos_variantes = self.css.index(".btn-primary{")
        self.assertLess(pos_hover, pos_active)
        self.assertLess(pos_active, pos_variantes)


if __name__ == "__main__":
    unittest.main()
