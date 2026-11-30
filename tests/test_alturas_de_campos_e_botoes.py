"""PAD-02 e PAD-03 da análise do frontend de 16/11/2026: uma altura só para botão pequeno e uma só para campo e botão da mesma linha.

Antes (medido no navegador): o botão pequeno (`.btn-sm`) tinha 36 px quando era um link e 34 px quando era um botão de formulário (em Fornecedores, "Editar" e "Inativar" lado a lado ficavam
2 px desencontrados); o campo de texto, número, busca e senha tinha 43 px, a lista de opções, a data e a data com hora 45 px e o botão 40 px, e na barra de filtro os três ficam lado a lado.
Agora: campo de uma linha e botão normal medem 44 px (`--h-controle`) e o botão pequeno 36 px (`--h-controle-sm`), seja link, botão ou `<summary>`.

Só confere o texto do CSS (a medida no navegador foi feita à parte, em todas as telas do sistema de ensaio, antes e depois).
"""
import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
LINHA_UNICA = ("input[type=text]", "input[type=search]", "input[type=date]", "input[type=number]", "input[type=email]", "input[type=password]", "input[type=datetime-local]",
               "input[type=time]", "input[type=tel]", "input[type=url]", "input[type=month]", "select")


def regras_com(texto_do_corpo):
    """Todos os (seletor, corpo) cujo corpo contém o trecho."""
    sem_comentario = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    achou = re.compile(r"(^|;)" + re.escape(texto_do_corpo))                      # começo da declaração: `height:` e não o `min-height:` do botão
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", sem_comentario) if achou.search(re.sub(r"\s+", "", m.group(2)))]


def corpo_de(seletor):
    sem_comentario = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", sem_comentario):
        if m.group(1).strip() == seletor:
            return m.group(2).replace(" ", "").replace("\n", "")
    return None


class TestAlturaDosControles(unittest.TestCase):
    def test_as_duas_alturas_sao_tokens(self):
        sem_espaco = CSS.replace(" ", "")
        self.assertIn("--h-controle:44px;", sem_espaco)
        self.assertIn("--h-controle-sm:36px;", sem_espaco)

    def test_botao_normal_tem_44px(self):
        self.assertIn("min-height:var(--h-controle)", corpo_de(".btn"))

    def test_botao_pequeno_tem_36px_seja_link_botao_ou_summary(self):
        """O link tinha 36 px porque a linha dele é mais alta; o botão de formulário só 34 px porque o mínimo era 34. O mínimo agora é 36 para os dois."""
        corpo = corpo_de(".btn-sm")
        self.assertIn("min-height:var(--h-controle-sm)", corpo)
        self.assertNotIn("34px", corpo)

    def test_campo_de_linha_unica_tem_a_mesma_altura_do_botao(self):
        achadas = regras_com("height:var(--h-controle);")
        self.assertEqual(len(achadas), 1, "uma regra só dá a altura aos campos de uma linha")
        seletores = [s.strip() for s in achadas[0][0].split(",")]
        for tipo in LINHA_UNICA:
            self.assertIn(tipo, seletores, f"{tipo} ficou de fora da altura única")

    def test_campo_de_varias_linhas_arquivo_e_caixa_de_marcar_ficam_de_fora(self):
        seletores = regras_com("height:var(--h-controle);")[0][0]
        for fora in ("textarea", "type=file", "type=checkbox", "type=radio"):
            self.assertNotIn(fora, seletores)
        self.assertIn("min-height:70px", corpo_de("textarea"))

    def test_o_texto_do_campo_fica_no_meio_porque_o_espaco_de_cima_e_de_baixo_sai_do_padding(self):
        """Com a altura fixa, o `padding` de 12 px em cima e embaixo faria a data (de miolo mais alto) vazar 1 px; o texto de um campo de uma linha se centraliza sozinho."""
        corpo = regras_com("height:var(--h-controle);")[0][1].replace(" ", "")
        self.assertIn("padding-block:0", corpo)

    def test_a_busca_do_menu_tem_altura_propria(self):
        """O campo de busca do menu lateral (36 px) é um `input[type=search]` como os outros; sem `height:auto` ele ia para 44 px e engrossava o menu."""
        self.assertIn("height:auto", corpo_de('.sidebar-busca input[type="search"]'))


if __name__ == "__main__":
    unittest.main()
