"""ACE-04 da análise do frontend de 16/11/2026: toda tabela tem cabeçalho para o leitor de tela.

Medido: 35 tabelas de "rótulo e valor" (duas colunas, sem cabeçalho à vista) não tinham nenhuma célula de cabeçalho; o leitor de tela lia os valores sem dizer a que se referiam. Eram as dos totais e
dos dados da ficha do contrato, a conta do Registrar pagamento, os dois rankings do Dashboard, os três quadros dos Indicadores de manutenção, os dados da ordem de serviço, a lista dos backups das
Configurações e a amostra do Guia de peças. Agora a primeira célula de cada linha é `<th scope="row">`, o cabeçalho da linha, e o CSS (`tbody th[scope="row"]`) dá a ela a aparência de uma célula
comum (sem o negrito, o centro e o respiro mínimo que o navegador dá a um `<th>`; também no celular e no papel). A tabela de lista segue com o `<thead>`. A única exceção é a tabela que só mostra a
mensagem de lista vazia (uma célula `.table-empty`).

Os testes conferem cada arquivo de tela, as telas montadas (o teste que abre todas as telas também), a primeira célula de cada linha das tabelinhas e as regras do CSS. A prova de que a aparência não mudou
(a posição, o tamanho e o estilo de cada célula antes e depois, nos dois temas e no celular) foi feita à parte, no navegador.

Rodar com:
    python -m unittest tests.test_tabelas_com_cabecalho
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_tabelas import tabelas_sem_cabecalho

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")
CSS_SEM_ESPACO = re.sub(r"\s+", " ", CSS)
COM_CABECALHO_NA_LINHA = ["config.html", "config_pecas.html", "dashboard.html", "financeiro_pagamento.html", "locacoes_detalhe.html", "manutencao_indicadores.html", "manutencao_os_detalhe.html"]


class TestOAjudante(unittest.TestCase):
    def test_tabela_com_cabecalho_passa(self):
        self.assertEqual(tabelas_sem_cabecalho("<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>"), [])
        self.assertEqual(tabelas_sem_cabecalho('<table class="compacta"><tbody><tr><th scope="row">Rótulo</th><td>Valor</td></tr></tbody></table>'), [])

    def test_tabela_so_com_celulas_comuns_nao_passa(self):
        achados = tabelas_sem_cabecalho('<table class="compacta"><tbody><tr><td>Rótulo</td><td>Valor</td></tr></tbody></table>')
        self.assertEqual([a[0] for a in achados], ['<table class="compacta">'])
        self.assertEqual(len(tabelas_sem_cabecalho("<table><tr><td>a</td></tr></table><table><tr><td>b</td></tr></table>")), 2)

    def test_a_tabela_que_so_mostra_a_lista_vazia_passa(self):
        self.assertEqual(tabelas_sem_cabecalho('<table><tbody><tr><td class="table-empty" colspan="4">Nenhum backup.</td></tr></tbody></table>'), [])
        self.assertEqual(len(tabelas_sem_cabecalho('<table><tbody><tr><td class="table-empty">vazio</td></tr><tr><td>dado</td></tr></tbody></table>')), 1)

    def test_uma_tabela_com_cabecalho_dentro_de_outra_nao_salva_a_de_fora(self):
        self.assertEqual(len(tabelas_sem_cabecalho("<table><tr><td><table><tr><th>x</th></tr></table></td></tr></table>")), 1)


class TestOsModelos(unittest.TestCase):
    def test_toda_tabela_dos_modelos_tem_cabecalho(self):
        total = 0
        for caminho in MODELOS:
            texto = caminho.read_text(encoding="utf-8")
            total += len(re.findall(r"<table\b", texto))
            self.assertEqual(tabelas_sem_cabecalho(texto), [], caminho.name)
        self.assertGreaterEqual(total, 40, "tabelas nos modelos (se baixou muito, o teste deixou de enxergá-las)")

    def test_nas_tabelinhas_a_primeira_celula_de_cada_linha_e_o_cabecalho_da_linha(self):
        convertidas = 0
        for nome in COM_CABECALHO_NA_LINHA:
            texto = (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8")
            for tabela in re.findall(r"<table\b.*?</table>", texto, re.S):
                if "<thead" in tabela:
                    continue
                for celula, atributos in re.findall(r"<tr\b[^>]*>\s*<(t[dh])\b([^>]*)>", tabela):
                    if "table-empty" in atributos:
                        continue
                    self.assertEqual((celula, 'scope="row"' in atributos), ("th", True), f"{nome}: a primeira célula de uma linha é <{celula}{atributos}>")
                    convertidas += 1
        self.assertGreaterEqual(convertidas, 38)

    def test_a_tabela_de_lista_continua_com_o_thead(self):
        for nome in ("clientes_lista.html", "locacoes_lista.html", "equipamentos_lista.html", "financeiro.html"):
            texto = (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8")
            self.assertIn("<thead", texto, nome)


class TestOCss(unittest.TestCase):
    def test_o_cabecalho_da_linha_tem_a_cara_de_uma_celula_comum(self):
        regras = re.findall(r'tbody th\[scope="row"\]\{([^}]*)\}', CSS_SEM_ESPACO)                # (há também as regras do celular e do papel, em lista com a da célula comum)
        regra = next(r for r in regras if "font-weight" in r).replace(" ", "")
        for esperado in ("padding:var(--sp-3)var(--sp-4)", "border-bottom:1pxsolidvar(--border)", "vertical-align:middle", "text-align:left", "font-weight:inherit"):
            self.assertIn(esperado, regra)
        celula = re.search(r"tbody td\{([^}]*)\}", CSS_SEM_ESPACO).group(1).replace(" ", "")
        for esperado in ("padding:var(--sp-3)var(--sp-4)", "border-bottom:1pxsolidvar(--border)", "vertical-align:middle"):
            self.assertIn(esperado, celula)                                          # o mesmo respiro, a mesma linha e o mesmo alinhamento da célula comum
        self.assertIn('tbody tr:last-child th[scope="row"]{border-bottom:none;}', CSS_SEM_ESPACO)

    def test_no_celular_e_no_papel_o_cabecalho_da_linha_segue_a_celula_comum(self):
        self.assertIn('.table-wrap thead th, .table-wrap tbody td, .table-wrap tbody th[scope="row"]{padding-left:var(--sp-2); padding-right:var(--sp-2);}', CSS_SEM_ESPACO)
        self.assertRegex(CSS_SEM_ESPACO, r'th, td, thead th, tbody td, tbody th\[scope="row"\], tfoot td, \.table-wrap thead th, \.table-wrap tbody td, \.table-wrap tbody th\[scope="row"\],')


class TestOGuiaEOReadme(unittest.TestCase):
    def test_o_guia_diz_a_regra_e_a_amostra_a_segue(self):
        guia = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
        self.assertIn('&lt;th scope="row"&gt;', guia)
        self.assertRegex(guia, r'<th scope="row"[^>]*>Valor desta conta</th>')

    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Toda tabela tem cabeçalho**")[1].split("\n- **")[0]
        for esperado in ('<th scope="row">', "tbody th", "table-empty", "tests/test_tabelas_com_cabecalho.py", "tests/ajuda_tabelas.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
