"""Teste do ajuste da barra lateral: textos e ícones um pouco maiores, sem mexer no espaçamento horizontal.

- itens do menu: 14px -> 16px (--fs-md); ícones: 17px -> 20px; rótulos de grupo (FINANCEIRO, SISTEMA): 12px -> 14px;
- campo de busca: texto 12px -> 14px e lupa 15px -> 17px; nome do usuário e "Sair": 14px -> 16px;
- a largura da barra (240px) e todo o espaçamento horizontal continuam como eram: padding lateral da barra
  (--sp-4), padding lateral dos itens (--sp-3), espaço entre ícone e texto (--sp-3), largura da coluna do layout;
- o texto de um item não quebra em duas linhas (a linha "Fila de revisão" + selo com a contagem ficaria com
  duas quando a barra de rolagem da lateral aparece em tela baixa);
- o texto de exemplo da busca ("placeholder") passou de 50% para 60% de branco, para chegar a 4,5:1.

Só verifica a estrutura do CSS, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


CSS_SEM_COMENTARIOS = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)  # há comentários com "}" dentro de regras


def _regra(seletor):
    m = re.search(r"(?:^|\n)" + re.escape(seletor) + r"\s*\{([^}]*)\}", CSS_SEM_COMENTARIOS)
    assert m, f"não achei a regra {seletor}"
    return m.group(1).replace(" ", "").replace("\n", "").replace("\r", "")


class TestTamanhos(unittest.TestCase):
    def test_itens_do_menu_16px(self):
        self.assertIn("font-size:var(--fs-md)", _regra(".nav-link"))

    def test_icones_do_menu_20px(self):
        regra = _regra(".nav-icon")
        self.assertIn("width:20px", regra)
        self.assertIn("height:20px", regra)

    def test_rotulos_de_grupo_14px(self):
        self.assertIn("font-size:var(--fs-sm)", _regra(".nav-label"))

    def test_busca_texto_14px_e_lupa_17px(self):
        self.assertIn("font-size:var(--fs-sm)", _regra('.sidebar-busca input[type="search"]'))
        regra = _regra(".sidebar-busca-icon")
        self.assertIn("width:17px", regra)
        self.assertIn("height:17px", regra)

    def test_usuario_e_sair_16px(self):
        self.assertIn("font-size:var(--fs-md)", _regra(".sidebar-user-nome"))
        self.assertIn("font-size:var(--fs-md)", _regra(".sidebar-user-sair"))

    def test_a_escala_de_fontes_continua_a_mesma(self):
        raiz = re.search(r":root\{([^}]*)\}", CSS, re.S).group(1).replace(" ", "")
        for token in ("--fs-xs:12px", "--fs-sm:14px", "--fs-md:16px"):
            self.assertIn(token, raiz)


class TestEspacamentoHorizontalIntacto(unittest.TestCase):
    def test_largura_da_barra(self):
        self.assertIn("grid-template-columns:240px1fr", _regra(".shell"))

    def test_padding_lateral_da_barra(self):
        self.assertIn("padding:var(--sp-5)var(--sp-4)", _regra(".sidebar"))

    def test_padding_e_espaco_entre_icone_e_texto(self):
        regra = _regra(".nav-link")
        self.assertIn("padding:var(--sp-2)var(--sp-3)", regra)
        self.assertIn("gap:var(--sp-3)", regra)
        self.assertIn("border-left:3px solid transparent".replace(" ", ""), regra)

    def test_padding_dos_rotulos_e_do_usuario(self):
        self.assertIn("padding:var(--sp-2)var(--sp-3)", _regra(".nav-label"))
        self.assertIn("padding:0var(--sp-3)var(--sp-1)", _regra(".sidebar-user-nome"))

    def test_campo_de_busca_mantem_o_padding_que_abre_espaco_para_a_lupa(self):
        self.assertIn("padding:var(--sp-2)var(--sp-3)var(--sp-2)var(--sp-6)", _regra('.sidebar-busca input[type="search"]'))
        self.assertIn("left:12px", _regra(".sidebar-busca-icon"))


class TestSemQuebraDeLinha(unittest.TestCase):
    def test_item_do_menu_nao_quebra(self):
        self.assertIn("white-space:nowrap", _regra(".nav-link"))

    def test_barra_de_rolagem_fina_quando_a_lateral_rola(self):
        regra = _regra(".sidebar")
        self.assertIn("overflow-y:auto", regra)
        self.assertIn("scrollbar-width:thin", regra)


class TestPlaceholderDaBusca(unittest.TestCase):
    def test_placeholder_com_a_cor_dos_outros_campos(self):
        # a barra lateral deixou de ser azul (visual de 14/12/2026): o texto de exemplo da busca é o mesmo dos outros campos
        self.assertIn("color:var(--placeholder)", _regra('.sidebar-busca input[type="search"]::placeholder'))


if __name__ == "__main__":
    unittest.main()
