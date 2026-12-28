"""Teste de larguras (PASSO 3.3 do plano visual, ajustado depois a pedido do usuário).

Situação atual:
- os formulários de cadastro (cliente, fornecedor, equipamento, contrato, manutenção: OS e plano) ocupam a
  LARGURA TODA do conteúdo, como sempre foi. O passo 3.3 tinha limitado todos a 760px, e num monitor de
  1920px a tela ficou vazia e os campos menores — isso foi desfeito;
- só duas telas financeiras pequenas têm largura própria, a de antes do passo 3.3: Editar conta (520px, classe
  .form-estreito) e Registrar pagamento (640px, classe .form-medio), no cartão e, em Editar conta, também no
  cabeçalho (para o botão Excluir ficar no canto do cartão);
- a largura do conteúdo para de crescer em telas muito largas: main tem largura máxima (1600px de conteúdo +
  80px do padding lateral máximo), centralizado na coluna ao lado do menu. Num monitor de 1920px o conteúdo
  ocupa a tela toda; o limite só age em monitores maiores;
- não há max-width inline em formulário; ficam só os que limitam a linha de um TEXTO;
- a linha de item do contrato (6 colunas) tem uma regra para quando o cartão fica entre 601px e 820px (janela
  estreita ao lado do menu): o equipamento ganha a linha inteira.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CSS_PATH = RAIZ / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = RAIZ / "app" / "templates"

FORMULARIOS_DE_LARGURA_TOTAL = (
    "calculadora.html",
    "clientes_form.html",
    "fornecedores_form.html",
    "equipamentos_form.html",
    "manutencao_os_form.html",
    "manutencao_plano_form.html",
)


def _ler(nome):
    return (TEMPLATES_DIR / nome).read_text(encoding="utf-8")


class TestTokensEClasses(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_tokens_de_largura(self):
        raiz = re.search(r":root\{([^}]*)\}", self.css, re.S).group(1).replace(" ", "")
        self.assertIn("--w-conteudo:1600px", raiz)
        self.assertIn("--w-form-estreito:520px", raiz)
        self.assertIn("--w-form-medio:640px", raiz)  # a largura de antes do "Registrar pagamento"

    def test_classes_de_largura_usam_os_tokens(self):
        self.assertRegex(self.css, r"\.form-estreito\{max-width:var\(--w-form-estreito\);\}")
        self.assertRegex(self.css, r"\.form-medio\{max-width:var\(--w-form-medio\);\}")

    def test_conteudo_centralizado_com_largura_maxima(self):
        m = re.search(r"^main\{([^}]*)\}", self.css, re.M)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("max-width:calc(var(--w-conteudo)+80px)", regra)
        self.assertIn("margin-inline:auto", regra)
        # numa célula de grid, margem automática dos dois lados tira o esticamento: sem width:100% a caixa encolheria
        self.assertIn("width:100%", regra)
        self.assertIn("min-width:0", regra)  # continua podendo encolher (a tabela larga rola por conta própria)


class TestFormulariosOcupamALarguraToda(unittest.TestCase):
    def test_nenhum_formulario_de_cadastro_tem_classe_de_largura(self):
        for arquivo in FORMULARIOS_DE_LARGURA_TOTAL:
            self.assertNotRegex(_ler(arquivo), r"form-(estreito|medio)", arquivo)

    def test_cabecalho_e_cartao_sao_os_comuns(self):
        casos = {
            "calculadora.html": ('<div class="page-head">', '<form class="card" method="post"'),
            "clientes_form.html": ('<div class="page-head">', '<form class="card" method="post"'),
            "fornecedores_form.html": ('<div class="page-head">', '<form class="card" method="post"'),
            "equipamentos_form.html": ('<div class="page-head">', '<form class="card" method="post"'),
            "manutencao_os_form.html": ('<div class="page-head">', '<form method="post" action="/manutencao/os/nova" class="card">'),
            "manutencao_plano_form.html": ('<div class="page-head">', 'class="card">'),
        }
        for arquivo, trechos in casos.items():
            html = _ler(arquivo)
            for trecho in trechos:
                self.assertIn(trecho, html, f"{arquivo}: falta {trecho}")

    def test_os_com_origem_tem_o_cartao_de_origem_na_largura_toda(self):
        self.assertIn('<div class="card" style="border-color:var(--navy);">', _ler("manutencao_os_form.html"))

    def test_telas_largas_continuam_sem_classe_de_largura(self):
        for arquivo in ("locacoes_relatorio_novo.html", "config.html", "manutencao_os_detalhe.html", "dashboard.html"):
            self.assertNotRegex(_ler(arquivo), r"form-(estreito|medio)", arquivo)


class TestDuasTelasFinanceirasComLarguraPropria(unittest.TestCase):
    def test_editar_conta_e_estreita_no_cabecalho_e_no_cartao(self):
        html = _ler("financeiro_editar.html")
        self.assertRegex(html, r'class="page-head form-estreito[ "]')                      # (com u-topo desde o PAD-01: o alinhamento antes escrito no style)
        self.assertIn('<div class="card form-estreito">', html)

    def test_registrar_pagamento_tem_os_dois_cartoes_na_mesma_largura(self):
        html = _ler("financeiro_pagamento.html")
        self.assertEqual(html.count('<div class="card form-medio">'), 2)
        self.assertIn('<div class="page-head">', html)  # o cabeçalho não tinha largura própria antes


class TestMaxWidthInline(unittest.TestCase):
    PERMITIDOS = {"max-width:820px", "max-width:300px"}  # limitam a linha de um texto, não um formulário

    def test_nenhum_max_width_inline_de_formulario_sobrou(self):
        encontrados = set()
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            if arquivo.name in ("login.html", "erro.html"):  # telas autônomas, com <style> próprio
                continue
            for m in re.finditer(r'style="[^"]*?(max-width:\s*\d+px)', arquivo.read_text(encoding="utf-8")):
                encontrados.add(m.group(1).replace(" ", ""))
        self.assertEqual(encontrados - self.PERMITIDOS, set(), f"max-width inline fora da lista de textos: {encontrados}")


class TestLinhaDeItemDoContrato(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_cartao_do_contrato_e_um_container_nomeado(self):
        self.assertIn("#calc-form{container:calc-form / inline-size;}", self.css)

    def test_faixa_estreita_do_cartao_poe_o_equipamento_na_linha_inteira(self):
        m = re.search(r"@container calc-form \(min-width:601px\) and \(max-width:820px\)\{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m, "não achei a regra @container da linha de item")
        corpo = m.group(1).replace(" ", "")
        self.assertIn(".calc-line{grid-template-columns:.7fr1fr1.1fr1.1frauto;}", corpo)
        self.assertIn(".calc-line>.field:first-of-type{grid-column:1/-1;}", corpo)

    def test_celular_continua_com_2_colunas(self):
        self.assertIn("@media (max-width:700px){.calc-line{grid-template-columns:1fr 1fr;}}", self.css)
        # janela larga com o cartão estreito (celular grande deitado): também duas colunas, e depois da regra de 6 colunas, que tem a mesma força
        self.assertIn("@container calc-form (max-width:600px){.calc-line, .calc-line.calc-acessorio{grid-template-columns:1fr 1fr;}}", self.css)


if __name__ == "__main__":
    unittest.main()
