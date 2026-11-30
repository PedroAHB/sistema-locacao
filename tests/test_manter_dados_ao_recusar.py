"""Teste do pedido extra do Passo 3.2: não perder o que foi preenchido quando falta um campo obrigatório.

Parte 1 — bloquear antes de enviar: o cliente escolhido na busca por nome vai num campo OCULTO
(cliente_id), que o navegador não valida. Quem digitava o nome e não escolhia na lista enviava
mesmo assim: na Calculadora o servidor devolvia "Field required" (422, tela de erro crua) e o
formulário inteiro se perdia. Agora o campo VISÍVEL fica inválido (setCustomValidity) enquanto
não houver cliente escolhido — o navegador barra o envio e a mensagem aparece abaixo do campo
(script do passo 3.1), sem recarregar nada.

Parte 2 — restaurar depois de uma recusa do servidor: base.html guarda o que estava preenchido
a cada envio POST e devolve os campos preenchidos SE a página voltar com uma faixa vermelha de
erro, vinda da mesma tela onde o envio foi feito, em até 5 minutos. Depois de um envio aceito o
guardado é descartado (o formulário nunca reaparece com dados de um lançamento já salvo).
Nada é gravado no banco a mais: nenhuma rota nem regra de negócio mudou.

Só verifica a estrutura do HTML/JS (o comportamento foi conferido ao vivo no navegador, na
cópia isolada do banco).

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

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"


def _ler(nome):
    return ler_tela(nome)


class TestMotorDeRestauracaoEmBase(unittest.TestCase):
    def setUp(self):
        html = _ler("base.html")
        m = re.search(r"// manter o que foi digitado: se o envio.*?\n\(function\(\)\{(.*?)\n\}\)\(\);", html, re.S)
        self.assertIsNotNone(m, "não achei o bloco 'manter o que foi digitado' em base.html")
        self.script = m.group(1)

    def test_guarda_ao_enviar_formulario_post_que_nao_foi_barrado(self):
        self.assertIn("addEventListener('submit'", self.script)
        self.assertIn("if(ev.defaultPrevented) return;", self.script)
        self.assertIn("form.method.toLowerCase() !== 'post'", self.script)
        self.assertIn("sessionStorage.setItem(CHAVE", self.script)

    def test_nunca_guarda_arquivo_nem_senha(self):
        m = re.search(r"var IGNORAR = /\^\((.*?)\)\$/;", self.script)
        self.assertIsNotNone(m)
        for tipo in ("file", "password"):
            self.assertIn(tipo, m.group(1).split("|"))

    def test_so_devolve_depois_de_uma_recusa_na_mesma_tela_e_em_ate_5_minutos(self):
        self.assertIn("var VALIDADE_MS = 5 * 60 * 1000;", self.script)
        self.assertIn("Date.now() - guardado.quando > VALIDADE_MS", self.script)
        self.assertIn("document.querySelector('.flash.danger')", self.script)
        self.assertIn("guardado.pagina !== location.pathname", self.script)
        self.assertIn("new URL(document.referrer).pathname !== guardado.pagina", self.script)

    def test_o_guardado_e_consumido_na_primeira_carga_aconteca_o_que_acontecer(self):
        # removeItem vem junto do getItem, ANTES de qualquer condição que possa dar "return"
        self.assertRegex(self.script, r"bruto = sessionStorage\.getItem\(CHAVE\);\s*sessionStorage\.removeItem\(CHAVE\);")

    def test_campo_oculto_so_e_preenchido_se_estiver_vazio(self):
        self.assertIn("if(el.value !== '') return;", self.script)

    def test_pagina_pode_pedir_para_nao_receber_eventos(self):
        self.assertIn("el.dataset.restaurar === 'sem-eventos'", self.script)

    def test_ganchos_para_paginas_com_linhas_dinamicas(self):
        self.assertIn("'locacao:preparar-restauracao'", self.script)
        self.assertIn("'locacao:restaurado'", self.script)

    def test_restaura_um_campo_por_vez_procurando_de_novo_a_cada_um(self):
        # escolher o equipamento refaz o campo de patrimônio da linha: é preciso achar o campo de novo
        self.assertRegex(self.script, r"guardado\.campos\.forEach\(function\(campo\)\{\s*var alvo = controlesDe\(form, campo\.k\)\[campo\.i\];")


class TestClienteEscolhidoObrigatorioAntesDeEnviar(unittest.TestCase):
    def test_calculadora(self):
        html = _ler("calculadora.html")
        self.assertIn('name="cliente_id"', html)  # o contrato com o servidor não mudou
        self.assertIn("Digite o nome e escolha o cliente na lista.", html)
        self.assertRegex(html, r'id="cliente-busca"[^>]*data-restaurar="sem-eventos"')
        self.assertIn("buscaInput.setCustomValidity(", html)

    def test_nova_conta_a_receber(self):
        html = _ler("financeiro.html")
        self.assertIn("Digite o nome e escolha o cliente na lista.", html)
        self.assertRegex(html, r'id="receber-cliente-busca"[^>]*data-restaurar="sem-eventos"')
        self.assertIn(".setCustomValidity(", html)

    def test_escolher_na_lista_avisa_com_change_e_nao_com_input(self):
        # "input" apagaria o cliente que acabou de ser escolhido (é o que a busca escuta)
        for nome, busca in (("calculadora.html", "buscaInput"), ("financeiro.html", "buscaInput")):
            html = _ler(nome)
            self.assertRegex(html, busca + r"\.dispatchEvent\(new Event\((\"|')change(\"|'), \{bubbles: true\}\)\);", nome)
            self.assertNotRegex(html, busca + r"\.dispatchEvent\(new Event\((\"|')input", nome)


class TestPaginasComLinhasDinamicasCriamAsQueFaltam(unittest.TestCase):
    def test_calculadora_cria_linhas_de_item(self):
        html = _ler("calculadora.html")
        self.assertIn('"locacao:preparar-restauracao"', html)
        self.assertIn('ev.detail.contagens["equipamento_id"]', html)
        self.assertIn('"locacao:restaurado"', html)

    def test_novo_relatorio_cria_linhas_de_equipamento_novo(self):
        html = _ler("locacoes_relatorio_novo.html")
        self.assertIn('id="form-relatorio"', html)
        self.assertIn("'locacao:preparar-restauracao'", html)
        self.assertIn("ev.detail.contagens['novo_equipamento_id']", html)
        self.assertIn("'locacao:restaurado'", html)


if __name__ == "__main__":
    unittest.main()
