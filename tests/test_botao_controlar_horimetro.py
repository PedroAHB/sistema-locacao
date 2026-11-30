"""Testes de estrutura de app/templates/equipamentos_form.html: na linha "nova unidade", "Controlar
horímetro" é um botão azul (mesmo estilo do "Salvar" da tela) que liga/desliga a caixa escondida — a que vai
no formulário —, em vez de uma caixinha de marcar solta.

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
HTML = ler_tela("equipamentos_form.html")
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


class TestBotaoControlarHorimetro(unittest.TestCase):
    def test_e_um_botao_azul_como_o_salvar(self):
        botao = re.search(r'<button[^>]*id="btn-horimetro-nova"[^>]*>', HTML).group(0)
        self.assertIn("btn btn-primary", botao)
        self.assertNotIn("btn-sm", botao)  # maior que os botões pequenos da linha
        self.assertIn('type="button"', botao)  # ligar/desligar não envia o formulário
        self.assertIn('aria-pressed="false"', botao)
        salvar = re.search(r'<button class="btn btn-primary" type="submit">Salvar</button>', HTML)
        self.assertIsNotNone(salvar, "o botão Salvar da tela mudou — o estilo de referência precisa ser revisto")

    def test_a_caixa_escondida_continua_indo_no_formulario_da_unidade_nova(self):
        caixa = re.search(r'<input type="checkbox"[^>]*id="chk-horimetro-nova"[^>]*>', HTML).group(0)
        self.assertIn('name="horimetro_ativo"', caixa)
        self.assertIn("hidden", caixa)
        # desde o DEF-07 (16/11/2026) a unidade nova é um formulário embaixo da tabela e a caixa fica DENTRO dele: não precisa mais do atributo form= (antes eram campos soltos numa linha da tabela)
        formulario = re.search(r'<form id="form-nova-unidade"[^>]*>(.*?)</form>', HTML, re.S).group(1)
        self.assertIn('id="chk-horimetro-nova"', formulario)
        self.assertNotIn('form="form-nova-unidade"', caixa)

    def test_o_botao_liga_a_caixa_e_mostra_a_leitura_inicial(self):
        self.assertIn("chkHorimetroNova.checked = !chkHorimetroNova.checked", HTML)
        self.assertIn("campoHorimetroNova.style.display = chkHorimetroNova.checked", HTML)
        self.assertIn("setAttribute('aria-pressed'", HTML)

    def test_a_caixinha_do_botao_tem_estilo_marcado_e_desmarcado(self):
        self.assertIn(".btn-alternar-marca", CSS)
        self.assertIn('.btn-alternar[aria-pressed="true"]', CSS)

    def test_a_edicao_da_unidade_existente_continua_com_a_caixinha(self):
        # só a linha de cadastro virou botão; o painel de editar uma unidade não mudou
        self.assertIn("Controlar horímetro desta unidade", HTML)


if __name__ == "__main__":
    unittest.main()
