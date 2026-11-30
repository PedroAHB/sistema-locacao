"""Teste do PASSO 1.4 do plano visual (Fase 1): os tipos de campo que ainda caíam no visual padrão
do navegador (datetime-local, time, tel, url, month, file) passam a usar o mesmo bloco de estilo
(padding, borda, raio, fonte, largura) que text/search/date/number/email/password/select/textarea
já usavam — visível no campo Data/hora do Novo relatório, do Novo contrato, de Registrar pagamento e
no campo de arquivo da importação de backup em Configurações.

O anel de foco (input:focus) já era um seletor genérico (sem tipo), então já cobria esses campos
desde antes — este passo não precisa mexer nele, só confirma que continua assim.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"

TIPOS_JA_ESTILIZADOS = ["text", "search", "date", "number", "email", "password"]
TIPOS_NOVOS_DO_PASSO = ["datetime-local", "time", "tel", "url", "month", "file"]


class TestBlocoDeEstiloDosCampos(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")
        # a regra que declara padding/borda/raio/fonte/largura dos campos — identificada pelo
        # conjunto de propriedades, não por uma lista fixa de tipos (essa lista é o que o teste confere)
        m = re.search(
            r"((?:input\[type=[\w-]+\],\s*)+select,\s*textarea)\{([^}]*)\}", self.css,
        )
        self.assertIsNotNone(m, "não achei a regra de estilo dos campos no CSS")
        self.seletor, self.propriedades = m.group(1), m.group(2)

    def test_mantem_os_tipos_que_ja_tinham_estilo(self):
        for tipo in TIPOS_JA_ESTILIZADOS:
            self.assertIn(f"input[type={tipo}]", self.seletor, f"o tipo {tipo} sumiu da regra")

    def test_novos_tipos_entraram_na_mesma_regra(self):
        for tipo in TIPOS_NOVOS_DO_PASSO:
            self.assertIn(f"input[type={tipo}]", self.seletor, f"falta input[type={tipo}] na regra de estilo dos campos")

    def test_regra_continua_com_padding_borda_raio_fonte_e_largura(self):
        for prop in ("padding", "border", "border-radius", "font-size", "width:100%"):
            self.assertIn(prop, self.propriedades)

    def test_anel_de_foco_continua_generico_e_ja_cobre_os_novos_tipos(self):
        m = re.search(r"input:focus,\s*select:focus,\s*textarea:focus\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, "a regra de foco (input:focus) sumiu ou ganhou um tipo específico")
        self.assertIn("border-color", m.group(1))


class TestCamposCitadosNoDiagnostico(unittest.TestCase):
    """Confere que os campos citados no passo (Data/hora do relatório e do contrato, e os demais
    campos desses tipos) realmente existem com esses tipos — não é o CSS, é só garantir que a
    verificação manual (capturas) olhou os lugares certos."""

    def _tem_campo(self, arquivo, tipo, nome=None):
        html = (TEMPLATES_DIR / arquivo).read_text(encoding="utf-8")
        padrao = rf'<input(?: id="[^"]*")? type="{tipo}"' + (rf'[^>]*name="{nome}"' if nome else "")
        return re.search(padrao, html) is not None

    def test_data_hora_do_novo_relatorio(self):
        self.assertTrue(self._tem_campo("locacoes_relatorio_novo.html", "datetime-local", "data_hora"))

    def test_data_hora_do_novo_contrato(self):
        self.assertTrue(self._tem_campo("calculadora.html", "datetime-local", "data_hora_inicio"))

    def test_data_hora_do_pagamento(self):
        self.assertTrue(self._tem_campo("financeiro_pagamento.html", "datetime-local", "data_hora"))

    def test_arquivo_de_importar_backup(self):
        self.assertTrue(self._tem_campo("config.html", "file", "arquivo"))


if __name__ == "__main__":
    unittest.main()
