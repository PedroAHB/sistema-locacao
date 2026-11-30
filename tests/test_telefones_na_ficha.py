"""Testes do passo C.2 do teste de volume (30/09/2026): os telefones da ficha do cliente dentro do cartão Contato.

Reproduzido: em /clientes/{id}, ao clicar em Editar ao lado de um telefone, o formulário embutido (campos telefone e pessoa e botão
Salvar) passava da borda do cartão Contato (de cerca de 340 px: a borda direita chegava a 506 e 574 px) e cobria o cartão Financeiro;
a 390 px o botão Salvar ficava a 574 px, fora da tela. A linha "Adicionar telefone / Pessoa / +" também passava da borda. Causa: campos
com largura fixa de 140 px (estilo na própria tag) dentro de um grupo de botões que não encolhe. Agora:

- a linha do telefone e os formulários usam classes (.tel-linha, .tel-numero, .tel-acoes, .tel-editar, .tel-form) em vez de estilo
  na tag, com a régua de espaçamento do sistema;
- os campos dividem a largura do cartão (flex: 1 1 140px; min-width: 0) e empilham quando faltar largura;
- a edição aberta ocupa a linha toda (.tel-editar[open]) em vez de crescer para a direita;
- só layout: textos, rotas e campos continuam os mesmos.

O teste confere a estrutura do CSS e do HTML; a medida em pixels (360, 390, 1440 e 1920 px, tema claro e escuro, edição aberta e
fechada) foi feita no navegador.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
HTML = (RAIZ / "app" / "templates" / "clientes_detalhe.html").read_text(encoding="utf-8")


def _regra(seletor):
    m = re.search(re.escape(seletor) + r"\{([^}]*)\}", CSS)
    assert m, f"falta a regra {seletor}"
    return re.sub(r"\s+", "", m.group(1))


def _cartao_contato():
    inicio = HTML.index("<h2>Contato</h2>")
    fim = HTML.index("<h2>Financeiro</h2>")
    return HTML[inicio:fim]


class TestCss(unittest.TestCase):
    def test_a_linha_quebra_e_o_numero_cede_espaco(self):
        linha = _regra(".tel-linha")
        self.assertIn("display:flex", linha)
        self.assertIn("flex-wrap:wrap", linha)
        numero = _regra(".tel-numero")
        self.assertIn("flex:110", numero)             # flex: 1 1 0 (sem espaços, como _regra devolve)
        self.assertIn("min-width:0", numero)
        self.assertIn("overflow-wrap:anywhere", numero)

    def test_os_botoes_viram_itens_da_propria_linha_e_a_edicao_aberta_ocupa_a_linha_toda(self):
        self.assertIn("display:contents", _regra(".tel-acoes"))
        aberta = _regra(".tel-editar[open]")
        self.assertIn("flex:10100%", aberta)          # flex: 1 0 100%
        self.assertIn("order:3", aberta)

    def test_os_campos_dividem_a_largura_do_cartao_e_empilham_quando_falta(self):
        self.assertIn("flex-wrap:wrap", _regra(".tel-form"))
        campo = _regra(".tel-form input[type=text]")
        self.assertIn("flex:11140px", campo)           # flex: 1 1 140px
        self.assertIn("min-width:0", campo)
        self.assertIn("width:auto", campo)      # a largura fixa de 140px da tag não vale mais
        self.assertIn("flex:00auto", _regra(".tel-form .btn"))

    def test_espacos_vem_da_regua_e_nao_de_px_soltos(self):
        for seletor in (".tel-linha", ".tel-numero", ".tel-form", ".tel-form-novo"):
            self.assertNotRegex(_regra(seletor), r"(padding|margin|gap):[^;]*\d+px", seletor)


class TestTemplate(unittest.TestCase):
    def setUp(self):
        self.contato = _cartao_contato()

    def test_sem_largura_fixa_nos_campos_de_telefone(self):
        self.assertNotIn("width:140px", self.contato)
        self.assertNotIn('style="display:flex; gap:6px', self.contato)
        self.assertNotIn('style="display:flex; align-items:center; justify-content:space-between', self.contato)

    def test_usa_as_classes_do_layout(self):
        for classe in ("tel-linha", "tel-numero", "tel-acoes", "tel-editar", "tel-form", "tel-form-novo"):
            self.assertIn(classe, self.contato, classe)

    def test_os_dois_formularios_de_telefone_usam_a_mesma_classe(self):
        self.assertEqual(len(re.findall(r'class="tel-form"', self.contato)), 1)          # o de editar (dentro do laço)
        self.assertEqual(len(re.findall(r'class="tel-form tel-form-novo so-na-tela"', self.contato)), 1)

    def test_rotas_campos_e_textos_continuam_os_mesmos(self):
        self.assertIn('action="/clientes/{{ cliente.id }}/telefone/{{ t.id }}/editar"', self.contato)
        self.assertIn('action="/clientes/{{ cliente.id }}/telefone/{{ t.id }}/excluir"', self.contato)
        self.assertIn('action="/clientes/{{ cliente.id }}/telefone"', self.contato)
        for texto in ('placeholder="Telefone"', 'placeholder="Pessoa (opcional)"', 'placeholder="Adicionar telefone"', ">Editar</summary>", ">Salvar</button>",
                      ">Excluir</button>", ">+</button>", "Excluir este telefone?", "Nenhum telefone cadastrado."):
            self.assertIn(texto, self.contato, texto)
        self.assertEqual(self.contato.count('name="telefone"'), 2)
        self.assertEqual(self.contato.count('name="pessoa"'), 2)

    def test_o_botao_editar_continua_sendo_um_details_com_summary(self):
        self.assertRegex(self.contato, r'<details class="tel-editar">\s*<summary class="btn btn-ghost btn-sm">Editar</summary>')


if __name__ == "__main__":
    unittest.main()
