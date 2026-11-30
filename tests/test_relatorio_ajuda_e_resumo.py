"""Testes de estrutura de app/templates/locacoes_relatorio_novo.html (tela "Novo relatório"):

- os textos explicativos de "Valor calculado" e "Valor pago" viraram um ícone "?" com a explicação
  numa dica (tooltip) ao passar o mouse, em vez de um texto avulso na tela;
- o resumo "já pago / em aberto, no contrato inteiro" fica dentro do card "Valor pago no relatório",
  numa moldura, e não mais sob a tabela "Valor contratado";
- todo elemento que o JavaScript da tela procura pelo id existe no HTML (senão o script quebra em
  silêncio ao tentar usar um elemento removido).

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from tests.ajuda_js import com_o_javascript
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "app" / "templates" / "locacoes_relatorio_novo.html"


class TestRelatorioNovoEstrutura(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = com_o_javascript(TEMPLATE.read_text(encoding="utf-8"))

    def test_todo_id_usado_pelo_javascript_existe_no_html(self):
        usados = set(re.findall(r"getElementById\('([^']+)'\)", self.html))
        existentes = set(re.findall(r'\bid="([^"]+)"', self.html))
        self.assertEqual(sorted(usados - existentes), [])

    def test_explicacoes_estao_em_dicas_de_ajuda(self):
        # a dica do valor pago é preenchida pelo JavaScript conforme o tipo do relatório
        self.assertRegex(self.html, r'class="ajuda-texto"[^>]*id="hint-valor-pago"')
        self.assertRegex(self.html, r'class="ajuda-texto"[^>]*id="ajuda-valor-calculado"')
        self.assertIn("O valor da devolução é calculado sozinho", self.html)

    def test_nao_sobra_texto_avulso_de_explicacao(self):
        self.assertNotIn('id="explicacao-calculo"', self.html)
        self.assertNotRegex(self.html, r'<div class="hint" id="hint-valor-pago"')

    def test_resumo_de_pagamento_fica_no_card_do_valor_pago(self):
        titulo = self.html.index('<div class="section-title">Valor pago no relatório</div>')
        resumo = self.html.index('class="resumo-pago"')
        campo = self.html.index('id="input-valor-pago"')
        self.assertLess(titulo, resumo)
        self.assertLess(resumo, campo)
        # o texto "já pago" não aparece antes do card — não sobrou uma cópia solta sob a tabela "Valor contratado"
        self.assertNotIn("já pago", self.html[:titulo])

    def test_resumo_de_pagamento_e_atualizado_pelo_valor_calculado(self):
        self.assertIn('id="resumo-pago"', self.html)
        self.assertIn("resumoPagoCalculado(data.pago, data.em_aberto)", self.html)
        self.assertIn("pelo valor calculado", self.html)

    def test_espacamento_entre_os_cards_nao_depende_de_textos_de_ajuda(self):
        css = (TEMPLATE.parent.parent / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.valor-comparativo\{[^}]*margin:var\(--sp-4\) 0")

    def test_nao_ha_textos_avulsos_abaixo_do_card_de_equipamentos(self):
        # os avisos "Todos os itens ainda em posse...", da troca e do horímetro saíram de todos os tipos
        for trecho in ('id="hint-itens"', "col-troca-hint", "col-horimetro-hint", "HINTS_ITENS", "preenchidos automaticamente"):
            self.assertNotIn(trecho, self.html)

    def test_extras_do_contrato_vem_do_servidor_e_nao_sao_somados_na_tela(self):
        # a conta dos extras (frete/acréscimo/desconto) é feita em /relatorio/simular; o JS só mostra
        self.assertNotIn("DESCONTO_CONTRATO", self.html)
        self.assertNotIn("FRETE_CONTRATO", self.html)
        self.assertIn("it.total", self.html)

    def test_as_duas_tabelas_ficam_num_container_de_consulta(self):
        self.assertRegex(self.html, r'<div class="valor-comparativo">\s*<div class="grid-valor-comparativo">')


if __name__ == "__main__":
    unittest.main()
