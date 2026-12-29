"""Testes: os relatórios da aba Documentos exportam em CSV, Excel (.xlsx) e PDF (A4 na horizontal).

- app/exportacao.py: o arquivo Excel (números e datas de verdade, texto nunca vira fórmula, filtro, títulos congelados, impressão na horizontal) e o PDF (horizontal, títulos repetidos em cada
  página, "Página x de y", total, texto escapado, links do WhatsApp clicáveis, coluna que não estoura a página);
- as 6 telas: cada uma entrega os 3 formatos com o relatório INTEIRO (não só a página da tela) e o mesmo período, com o nome do arquivo datado, o cabeçalho da empresa e cada exportação
  registrada na Atividade (quem, qual relatório, formato, quantas linhas) com a pessoa no lugar que a tela de Atividade lê;
- faltando a biblioteca neste computador, a tela volta com uma mensagem clara (nada de página de erro) e o CSV segue funcionando.

Rodar com:
    python -m unittest tests.test_exportacao_dos_relatorios
"""
import io
import re
import sys
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from xml.dom import minidom

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from app import exportacao
from app.exportacao import BibliotecaAusente, Tabela, gerar_pdf, gerar_xlsx, larguras_das_colunas, nome_do_arquivo, texto_do_pdf, texto_exibido
from app.routers import relatorios
from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM
from tests.ajuda_servidor import BaseComServidor

EMPRESA = {"nome": "Empresa de Teste Ltda", "cnpj": "11.222.333/0001-81", "endereco": "Rua A, 10, Campinas - SP", "telefone": "(19) 91234-5678"}
AGORA = datetime(2026, 10, 8, 14, 30)
COLUNAS = [("Cliente", "texto"), ("Contrato", "texto"), ("Telefone", "texto"), ("WhatsApp", "link"), ("Saldo", "moeda"), ("Vencimento", "data"), ("Dias", "inteiro"), ("Parte", "percentual")]


def tabela_de_exemplo(linhas=None, rodape=True, **extra):
    linhas = linhas if linhas is not None else [
        ("Ana Silva", "C-0001", "(11) 99999-4321", ["https://wa.me/5511999994321"], 1234.5, "2026-09-01", 36, 12.5),
        ("Bruno Souza", "C-0002", "(11) 3333-4444", [], 80.0, "2026-08-15", 1200, 100.0),
    ]
    return Tabela("Inadimplência", COLUNAS, linhas, "inadimplencia", rodape=("Total", "2 contas", "", None, 1314.5, None, None, None) if rodape else None,
                  filtros=["Período: todas as datas"], notas=["Uma nota qualquer."], **extra)


def textos_do_pdf(pdf):
    """Os textos escritos no PDF (sem compressão), na ordem, já decodificados do alfabeto do Windows."""
    saida = []
    for m in re.finditer(rb"\(((?:[^()\\]|\\.)*)\) Tj", pdf):
        bruto = re.sub(rb"\\([0-7]{3})", lambda x: bytes([int(x.group(1), 8)]), m.group(1))
        saida.append(re.sub(rb"\\(.)", rb"\1", bruto).decode("cp1252"))
    return saida


def paginas_do_pdf(pdf):
    return len(re.findall(rb"/Type /Page\b", pdf))


def abrir_xlsx(conteudo):
    return load_workbook(io.BytesIO(conteudo)).active


class TestTextos(unittest.TestCase):
    def test_nome_do_arquivo_leva_a_data_e_so_caracteres_seguros(self):
        self.assertEqual(nome_do_arquivo("clientes", "pdf", date(2026, 10, 8)), "clientes_2026-10-08.pdf")
        self.assertEqual(nome_do_arquivo("faturamento_por_mes", "xlsx", date(2026, 1, 2)), "faturamento_por_mes_2026-01-02.xlsx")
        self.assertEqual(nome_do_arquivo('../x"y z', "csv", date(2026, 10, 8)), "x_y_z_2026-10-08.csv")
        self.assertEqual(nome_do_arquivo("", "csv", date(2026, 10, 8)), "relatorio_2026-10-08.csv")

    def test_o_valor_do_jeito_que_a_tela_mostra(self):
        self.assertEqual(texto_exibido(1234.5, "moeda"), "R$ 1.234,50")
        self.assertEqual(texto_exibido("2026-09-01", "data"), "01/09/2026")
        self.assertEqual(texto_exibido(date(2026, 9, 1), "data"), "01/09/2026")
        self.assertEqual(texto_exibido(1234567, "inteiro"), "1.234.567")
        self.assertEqual(texto_exibido(12.5, "percentual"), "12,5%")
        self.assertEqual(texto_exibido(None, "moeda"), "")
        self.assertEqual(texto_exibido("", "data"), "")
        self.assertEqual(texto_exibido("lixo", "data"), "lixo")
        self.assertEqual(texto_exibido(["https://a", "https://b"], "link"), "Abrir conversa / Abrir conversa")

    def test_texto_do_pdf_fica_numa_linha_e_so_com_o_alfabeto_do_windows(self):
        self.assertEqual(texto_do_pdf("Conceição\ncom\ttab  e espaço"), "Conceição com tab e espaço")
        self.assertEqual(texto_do_pdf("a\x00b\x07c"), "a b c")
        self.assertEqual(texto_do_pdf("ok 😀 ł"), "ok ? ?")
        self.assertEqual(texto_do_pdf(None), "")


class TestLarguras(unittest.TestCase):
    def test_se_cabe_estica_um_pouco_e_a_sobra_vai_para_o_texto(self):
        larguras = larguras_das_colunas([100, 50, 50], [True, False, False], 400)
        self.assertAlmostEqual(sum(larguras), 270, delta=0.01)          # 200 x 1,35
        self.assertEqual(larguras[1], 50)
        self.assertEqual(larguras[2], 50)
        self.assertGreater(larguras[0], 100)

    def test_se_nao_cabe_so_o_texto_encolhe_e_nunca_abaixo_do_piso(self):
        naturais, e_texto = [300, 400, 60, 60, 60], [True, True, False, False, False]
        larguras = larguras_das_colunas(naturais, e_texto, 500)
        self.assertLessEqual(sum(larguras), 500.01)
        self.assertEqual(larguras[2:], [60, 60, 60])
        self.assertGreaterEqual(min(larguras[:2]), 60)
        self.assertGreater(larguras[1], larguras[0])                    # a que pedia mais continua com mais

    def test_coluna_de_texto_curta_nao_ganha_espaco_a_toa(self):
        larguras = larguras_das_colunas([30, 800, 60], [True, True, False], 400)
        self.assertEqual(larguras[0], 30)
        self.assertLessEqual(sum(larguras), 400.01)

    def test_sem_espaco_nem_para_os_pisos_tudo_encolhe_junto(self):
        larguras = larguras_das_colunas([200, 200, 200], [False, False, False], 300)
        self.assertAlmostEqual(sum(larguras), 300, delta=0.01)
        self.assertAlmostEqual(larguras[0], 100, delta=0.01)

    def test_a_soma_nunca_passa_da_pagina(self):
        for naturais in ([10], [500, 500], [20, 30, 40, 50, 60, 70, 80, 90], [1000] * 6):
            for e_texto in ([True] * len(naturais), [False] * len(naturais), [i % 2 == 0 for i in range(len(naturais))]):
                self.assertLessEqual(sum(larguras_das_colunas(naturais, e_texto, 770)), 770.01, (naturais, e_texto))


class TestExcel(unittest.TestCase):
    def setUp(self):
        self.ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo(), EMPRESA, "admin", AGORA))

    def test_cabecalho_acima_da_tabela(self):
        self.assertEqual(self.ws["A1"].value, "Empresa de Teste Ltda · CNPJ 11.222.333/0001-81 · Rua A, 10, Campinas - SP · Tel. (19) 91234-5678")
        self.assertEqual(self.ws["A2"].value, "Inadimplência  ·  Período: todas as datas")
        self.assertEqual(self.ws["A3"].value, "Gerado em 08/10/2026 às 14:30 por admin · 2 registros")
        self.assertEqual([c.value for c in self.ws[4]], [nome for nome, _ in COLUNAS])

    def test_numeros_e_datas_sao_de_verdade(self):
        saldo, vencimento, dias, parte = self.ws["E5"], self.ws["F5"], self.ws["G5"], self.ws["H5"]
        self.assertEqual(saldo.value, 1234.5)
        self.assertEqual(saldo.number_format, '"R$" #,##0.00')
        self.assertEqual(vencimento.value, datetime(2026, 9, 1))
        self.assertEqual(vencimento.number_format, "dd/mm/yyyy")
        self.assertEqual((dias.value, dias.number_format), (36, "#,##0"))
        self.assertAlmostEqual(parte.value, 0.125)
        self.assertEqual(parte.number_format, "0.0%")

    def test_filtro_e_titulos_congelados(self):
        self.assertEqual(self.ws.freeze_panes, "A5")
        self.assertEqual(self.ws.auto_filter.ref, "A4:H6")

    def test_impressao_na_horizontal_e_ajustada_a_largura(self):
        self.assertEqual(self.ws.page_setup.orientation, "landscape")
        self.assertEqual(self.ws.page_setup.fitToWidth, 1)
        self.assertEqual(self.ws.page_setup.fitToHeight, 0)
        self.assertTrue(self.ws.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(self.ws.print_title_rows, "$4:$4")
        self.assertIn("Página &P de &N", self.ws.oddFooter.right.text)

    def test_total_e_notas_no_fim(self):
        self.assertEqual([c.value for c in self.ws[7]][:3], ["Total", "2 contas", None])
        self.assertEqual(self.ws["E7"].value, 1314.5)
        self.assertTrue(self.ws["A7"].font.bold)
        self.assertEqual(self.ws["A9"].value, "Uma nota qualquer.")

    def test_o_link_do_whatsapp_e_clicavel_e_a_coluna_sem_link_fica_vazia(self):
        self.assertEqual(self.ws["D5"].value, "Abrir conversa")
        self.assertEqual(self.ws["D5"].hyperlink.target, "https://wa.me/5511999994321")
        self.assertIsNone(self.ws["D6"].value)

    def test_texto_digitado_nunca_vira_formula(self):
        for hostil in ('=1+1', '=HYPERLINK("http://x","y")', "+SOMA(A1)", "-2+3", "@x", "\t=1"):
            ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([(hostil, "C", "", [], 1.0, "2026-09-01", 1, 1.0)], rodape=False), EMPRESA))
            celula = ws["A5"]
            self.assertEqual(celula.data_type, "s", hostil)
            self.assertEqual(celula.value, hostil.strip(), hostil)

    def test_o_nome_da_empresa_o_titulo_os_avisos_e_as_notas_tambem_nunca_viram_formula(self):
        hostil = '=HYPERLINK("http://x","y")'
        tabela = Tabela(hostil, [(hostil, "texto")], [], "t", filtros=["Busca: x"], notas=[hostil], vazio=hostil)
        ws = abrir_xlsx(gerar_xlsx(tabela, {**EMPRESA, "nome": hostil}))
        self.assertTrue(ws["A1"].value.startswith(hostil))                      # aparece do jeito que foi digitado
        self.assertEqual({c.coordinate: c.data_type for linha in ws for c in linha if c.data_type == "f"}, {})
        self.assertGreaterEqual(sum(str(c.value).startswith("=") for linha in ws for c in linha), 5)

    def test_caractere_de_controle_sai_e_texto_gigante_e_cortado(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([("a\x00b\x1fc", "x" * 40000, "", [], 1.0, "2026-09-01", 1, 1.0)], rodape=False), EMPRESA))
        self.assertEqual(ws["A5"].value, "a b c")
        self.assertEqual(len(ws["B5"].value), exportacao.LIMITE_DO_TEXTO_NO_EXCEL)

    def test_caractere_que_o_excel_nao_aceita_sai_e_o_arquivo_continua_valido(self):
        for letra in "\ufffe", "\uffff", "\ud800":
            with self.subTest(repr(letra)):
                arquivo = zipfile.ZipFile(io.BytesIO(gerar_xlsx(tabela_de_exemplo([(f"Ana{letra}Silva", "C-1", "", [], 1.0, None, None, None)]), {"nome": f"Empresa{letra}X"}, "maria", AGORA)))
                for parte in arquivo.namelist():
                    minidom.parseString(arquivo.read(parte))
                ws = load_workbook(io.BytesIO(arquivo.fp.getvalue())).active
                self.assertEqual((ws["A1"].value, ws["A5"].value), ("Empresa X", "Ana Silva"))

    def test_links_demais_nao_passam_do_que_cabe_numa_celula(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([("Ana", "C-1", "", ["https://wa.me/5531999991866"] * 2000, 1.0, None, None, None)]), EMPRESA, "maria", AGORA))
        self.assertEqual(len(ws["D5"].value), exportacao.LIMITE_DO_TEXTO_NO_EXCEL)

    def test_celula_vazia_continua_vazia_e_sem_valor_nao_vira_zero(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([("Sem valor", "C", "", [], None, None, None, None)], rodape=False), EMPRESA))
        self.assertEqual([c.value for c in ws[5]], ["Sem valor", "C", None, None, None, None, None, None])

    def test_data_que_nao_e_data_vira_texto_e_nao_derruba(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([("A", "C", "", [], 1.0, "31/02/2026", 1, 1.0)], rodape=False), EMPRESA))
        self.assertEqual(ws["F5"].value, "31/02/2026")

    def test_relatorio_vazio_diz_que_esta_vazio_e_nao_cria_filtro(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([], rodape=False), EMPRESA))
        self.assertEqual(ws["A5"].value, "Nenhum registro encontrado.")
        self.assertIsNone(ws.auto_filter.ref)

    def test_nome_da_aba_e_valido(self):
        ws = abrir_xlsx(gerar_xlsx(Tabela('Contratos: a/b [x]? * muito comprido para uma aba', COLUNAS, [], "x"), EMPRESA))
        self.assertLessEqual(len(ws.title), 31)
        self.assertFalse(set(ws.title) & set("\\/*?:[]"))

    def test_sem_dados_da_empresa_o_cabecalho_usa_o_nome_do_sistema(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo(), None, ""))
        self.assertEqual(ws["A1"].value, "Sistema de Locação")
        self.assertEqual(ws["A3"].value, "Gerado em " + ws["A3"].value[len("Gerado em "):])
        self.assertNotIn(" por ", ws["A3"].value)

    def test_coluna_nunca_fica_estreita_nem_larga_demais(self):
        ws = abrir_xlsx(gerar_xlsx(tabela_de_exemplo([("x" * 500, "C", "", [], 1.0, "2026-09-01", 1, 1.0)], rodape=False), EMPRESA))
        self.assertLessEqual(ws.column_dimensions["A"].width, 60)
        self.assertGreaterEqual(ws.column_dimensions["G"].width, 9)


class TestPdf(unittest.TestCase):
    def setUp(self):
        self.pdf = gerar_pdf(tabela_de_exemplo(), EMPRESA, "admin", AGORA, comprimir=False)
        self.textos = textos_do_pdf(self.pdf)

    def test_e_um_pdf_a4_na_horizontal(self):
        self.assertTrue(self.pdf.startswith(b"%PDF"))
        for largura, altura in re.findall(rb"/MediaBox \[ 0 0 ([\d.]+) ([\d.]+) \]", self.pdf):
            self.assertAlmostEqual(float(largura), 841.89, delta=0.1)
            self.assertAlmostEqual(float(altura), 595.28, delta=0.1)

    def test_cabecalho_rodape_e_total(self):
        for esperado in ("Empresa de Teste Ltda", "Inadimplência", "Página 1 de 1", "Gerado em 08/10/2026 às 14:30 por admin · 2 registros", "Período: todas as datas",
                         "Cliente", "R$ 1.234,50", "01/09/2026", "12,5%", "Total", "R$ 1.314,50", "Uma nota qualquer."):
            self.assertTrue(any(esperado in t for t in self.textos), esperado)
        self.assertTrue(any("CNPJ 11.222.333/0001-81" in t for t in self.textos))

    def test_o_link_do_whatsapp_e_clicavel(self):
        self.assertIn(b"/URI (https://wa.me/5511999994321)", self.pdf)

    def test_cliente_com_telefones_demais_mostra_os_primeiros_e_o_pdf_sai(self):
        for quantos, mais in ((10, None), (11, "e mais 1"), (400, "e mais 390")):
            with self.subTest(quantos):
                links = [f"https://wa.me/55319{n:08d}" for n in range(quantos)]
                pdf = gerar_pdf(tabela_de_exemplo([("Ana", "C-1", "(31) 99999-1866 / " * quantos, links, 1.0, None, None, None)]), EMPRESA, "maria", AGORA, comprimir=False)
                self.assertIn(links[9].encode(), pdf)
                self.assertEqual(len(set(re.findall(rb"https://wa\.me/\d+", pdf))), 10)
                texto = " ".join(" ".join(textos_do_pdf(pdf)).split())
                self.assertIn(mais, texto) if mais else self.assertNotIn("e mais", texto)

    def test_so_aceita_link_seguro(self):
        pdf = gerar_pdf(tabela_de_exemplo([("A", "C", "", ["javascript:alert(1)", "https://wa.me/5511999994321"], 1.0, "2026-09-01", 1, 1.0)], rodape=False), EMPRESA, comprimir=False)
        self.assertNotIn(b"javascript", pdf)
        self.assertIn(b"/URI (https://wa.me/5511999994321)", pdf)

    def test_texto_digitado_entra_como_texto(self):
        tabela = tabela_de_exemplo([("<b>Fulano</b> & <script>x</script>", "=1+1", "", [], 1.0, "2026-09-01", 1, 1.0)], rodape=False)
        textos = " ".join(textos_do_pdf(gerar_pdf(tabela, EMPRESA, comprimir=False)))
        self.assertIn("<b>Fulano</b> & <script>x</script>", textos)
        self.assertIn("=1+1", textos)

    def test_letra_fora_do_alfabeto_vira_interrogacao_e_nao_derruba(self):
        textos = " ".join(textos_do_pdf(gerar_pdf(tabela_de_exemplo([("Ação 😀 ł", "C", "", [], 1.0, "2026-09-01", 1, 1.0)], rodape=False), EMPRESA, comprimir=False)))
        self.assertIn("Ação ? ?", textos)

    def test_lista_longa_continua_em_outras_paginas_com_os_titulos_repetidos(self):
        linhas = [(f"Cliente {i}", f"C-{i}", "(11) 3333-4444", [], float(i), "2026-09-01", i, 1.0) for i in range(300)]
        pdf = gerar_pdf(tabela_de_exemplo(linhas), EMPRESA, "admin", AGORA, comprimir=False)
        paginas = paginas_do_pdf(pdf)
        self.assertGreater(paginas, 3)
        textos = textos_do_pdf(pdf)
        self.assertEqual(textos.count("Saldo"), paginas)                 # o título da coluna em TODAS as páginas
        self.assertIn(f"Página {paginas} de {paginas}", textos)
        self.assertIn("Página 1 de %d" % paginas, textos)
        self.assertTrue(any("Cliente 299" in t for t in textos))
        self.assertEqual(sum("Total" == t for t in textos), 1)           # o total só no fim

    def test_texto_comprido_quebra_a_linha_e_nao_estoura_a_pagina(self):
        colunas = [(f"Texto {i}", "texto") for i in range(6)] + [("Valor", "moeda")]
        linhas = [tuple("palavra comprida " * 40 for _ in range(6)) + (10.0,) for _ in range(3)]
        pdf = gerar_pdf(Tabela("Largo", colunas, linhas, "largo"), EMPRESA, comprimir=False)
        self.assertTrue(pdf.startswith(b"%PDF"))
        textos = textos_do_pdf(pdf)
        self.assertTrue(any("…" in t for t in textos))                  # o excesso é cortado com reticências

    def test_relatorio_vazio(self):
        textos = textos_do_pdf(gerar_pdf(tabela_de_exemplo([], rodape=False), EMPRESA, comprimir=False))
        self.assertIn("Nenhum registro encontrado.", textos)
        self.assertIn("Página 1 de 1", textos)

    def test_sem_dados_da_empresa(self):
        textos = textos_do_pdf(gerar_pdf(tabela_de_exemplo(), None, "", comprimir=False))
        self.assertIn("Sistema de Locação", textos)
        self.assertFalse(any(" por " in t for t in textos if t.startswith("Gerado")))

    def test_comprimido_e_menor_e_continua_valido(self):
        comprimido = gerar_pdf(tabela_de_exemplo([(f"Cliente {i}", "C", "", [], 1.0, "2026-09-01", 1, 1.0) for i in range(200)]), EMPRESA)
        legivel = gerar_pdf(tabela_de_exemplo([(f"Cliente {i}", "C", "", [], 1.0, "2026-09-01", 1, 1.0) for i in range(200)]), EMPRESA, comprimir=False)
        self.assertTrue(comprimido.startswith(b"%PDF"))
        self.assertLess(len(comprimido), len(legivel))


class TestBibliotecaAusente(unittest.TestCase):
    def test_sem_reportlab_o_pdf_avisa_e_o_excel_continua(self):
        gerar_pdf(tabela_de_exemplo(), EMPRESA)                                  # carrega a biblioteca (para o teste poder escondê-la inteira)
        escondidas = {nome: None for nome in list(sys.modules) if nome == "reportlab" or nome.startswith("reportlab.")}
        with mock.patch.dict(sys.modules, escondidas):
            with self.assertRaises(BibliotecaAusente) as erro:
                gerar_pdf(tabela_de_exemplo(), EMPRESA)
            self.assertIn("ReportLab", str(erro.exception))
            self.assertTrue(gerar_xlsx(tabela_de_exemplo(), EMPRESA).startswith(b"PK"))

    def test_sem_openpyxl_o_excel_avisa_e_o_pdf_continua(self):
        with mock.patch.dict(sys.modules, {"openpyxl": None}):
            with self.assertRaises(BibliotecaAusente) as erro:
                gerar_xlsx(tabela_de_exemplo(), EMPRESA)
            self.assertIn("Excel", str(erro.exception))
            self.assertTrue(gerar_pdf(tabela_de_exemplo(), EMPRESA).startswith(b"%PDF"))


TELAS = {
    "/relatorios/clientes": ("clientes", "Clientes"),
    "/relatorios/locacoes": ("contratos", "Contratos por período"),
    "/relatorios/equipamentos-mais-alugados": ("equipamentos_mais_alugados", "Equipamentos mais alugados"),
    "/relatorios/inadimplencia": ("inadimplencia", "Inadimplência"),
    "/relatorios/faturamento": ("faturamento_por_mes", "Faturamento por mês"),
    "/relatorios/faturamento-equipamentos": ("faturamento_por_equipamento", "Faturamento por equipamento"),
}
CONTENT_TYPE = {"csv": "text/csv", "xlsx": exportacao.XLSX_TIPO, "pdf": "application/pdf"}


class TestAsSeisTelas(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._empresa = {"empresa_nome": EMPRESA["nome"], "empresa_cnpj": EMPRESA["cnpj"], "empresa_endereco": EMPRESA["endereco"], "empresa_telefone": "19912345678"}

    def setUp(self):
        self._sql("DELETE FROM config WHERE chave LIKE 'empresa_%'")
        for chave, valor in self._empresa.items():
            self._sql("INSERT INTO config (chave, valor) VALUES (?, ?)", chave, valor)
        self.hoje = date.today().isoformat()

    def _dados(self):
        """Dois clientes (um com nome hostil), dois contratos em datas diferentes, uma conta vencida com saldo e uma devolução cobrada. O banco é um só para a classe inteira:
        os dados nascem na primeira chamada e as outras só os devolvem."""
        if getattr(type(self), "_ids", None):
            return type(self)._ids
        ana = self._cliente("Ana Exporta")
        self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", ana, "(11) 99999-4321")
        bruno = self._cliente('=HYPERLINK("http://x","y") <b>Bruno</b> & Cia')
        equipamento = self._equipamento("Roçadeira Exporta")
        _, contrato_a = self._gerar(ana, [(equipamento, 1, "diaria")], numero="C-EXP-A")
        _, contrato_b = self._gerar(bruno, [(equipamento, 1, "diaria")], numero="C-EXP-B")
        self._sql("UPDATE locacoes SET data_evento='2031-08-01' WHERE id=?", contrato_a)
        self._sql("UPDATE locacoes SET data_evento='2030-03-01' WHERE id=?", contrato_b)
        self._sql("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 'Parcela exportada', 150, 50, '2026-01-10', 'aberto')",
                  ana, contrato_a)
        item = self._itens(contrato_a)[0]
        relatorio = self._sql("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R-EXP', '2031-08-20 10:00') RETURNING id", contrato_a)[0][0]
        self._sql("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 120)", relatorio, item)
        type(self)._ids = {"ana": ana, "bruno": bruno, "a": contrato_a, "b": contrato_b}
        return type(self)._ids

    def _arquivo(self, caminho, formato):
        sep = "&" if "?" in caminho else "?"
        return self._pedido("GET", f"{caminho}{sep}formato={formato}")

    def test_as_seis_telas_entregam_os_tres_formatos_com_nome_datado(self):
        self._dados()
        for caminho, (base, _titulo) in TELAS.items():
            for formato, tipo in CONTENT_TYPE.items():
                with self.subTest(caminho=caminho, formato=formato):
                    r = self._arquivo(caminho, formato)
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.cabecalhos["content-type"].startswith(tipo), r.cabecalhos["content-type"])
                    self.assertEqual(r.cabecalhos["content-disposition"], f'attachment; filename="{base}_{self.hoje}.{formato}"')
        self.assertTrue(self._arquivo("/relatorios/clientes", "pdf").bytes.startswith(b"%PDF"))
        self.assertTrue(self._arquivo("/relatorios/clientes", "xlsx").bytes.startswith(b"PK"))

    def test_o_excel_leva_o_relatorio_inteiro_e_o_cabecalho_da_empresa(self):
        for i in range(relatorios.PAGE_SIZE + 5):
            self._cliente(f"Cliente para paginar {i:03d}")
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes", "xlsx").bytes)
        total = self._um("SELECT COUNT(*) FROM clientes WHERE ativo=1")
        self.assertGreater(total, relatorios.PAGE_SIZE)
        nomes = [l[0] for l in ws.iter_rows(min_row=5, values_only=True) if l[0]]
        self.assertGreaterEqual(len(nomes), total)                       # todos os clientes, não só os 100 da tela
        self.assertIn("Cliente para paginar 104", nomes)
        self.assertIn("Empresa de Teste Ltda", ws["A1"].value)
        self.assertIn("CNPJ 11.222.333/0001-81", ws["A1"].value)
        self.assertIn("Tel. (19) 91234-5678", ws["A1"].value)
        self.assertEqual(ws["A2"].value, "Clientes  ·  Situação: Todos  ·  Restrição: Todos")
        self.assertIn("por admin", ws["A3"].value)

    def test_o_pdf_leva_o_cabecalho_da_empresa(self):
        pdf = self._arquivo("/relatorios/clientes", "pdf").bytes
        self.assertIn(b"%PDF", pdf[:8])
        with mock.patch.object(relatorios.exportacao, "gerar_pdf", wraps=lambda t, e, u, **k: gerar_pdf(t, e, u, comprimir=False)):
            textos = textos_do_pdf(self._arquivo("/relatorios/clientes", "pdf").bytes)
        self.assertTrue(any("Empresa de Teste Ltda" in t for t in textos))
        self.assertTrue(any("por admin" in t for t in textos))

    def test_contratos_por_periodo_respeita_o_periodo_e_guarda_a_data_de_verdade(self):
        dados = self._dados()
        ws = abrir_xlsx(self._arquivo("/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31", "xlsx").bytes)
        self.assertEqual(ws["A2"].value, "Contratos por período  ·  Período: 01/01/2031 a 31/12/2031")
        linhas = [l for l in ws.iter_rows(min_row=5, values_only=True) if isinstance(l[0], datetime)]          # sem a linha de total e o resumo
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0][0], datetime(2031, 8, 1))
        self.assertEqual(linhas[0][1], "Ana Exporta")
        self.assertEqual(linhas[0][2], "C-EXP-A")
        self.assertEqual(ws["A5"].number_format, "dd/mm/yyyy")
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE id=?", dados["b"]), 1)
        sem_periodo = abrir_xlsx(self._arquivo("/relatorios/locacoes", "xlsx").bytes)
        self.assertEqual(sem_periodo["A2"].value, "Contratos por período  ·  Período: todas as datas")
        nomes = {l[1] for l in sem_periodo.iter_rows(min_row=5, values_only=True)}
        self.assertTrue({"Ana Exporta", '=HYPERLINK("http://x","y") <b>Bruno</b> & Cia'} <= nomes)

    def test_nome_de_cliente_hostil_continua_texto_no_excel(self):
        self._dados()
        ws = abrir_xlsx(self._arquivo("/relatorios/clientes", "xlsx").bytes)
        for linha in ws.iter_rows(min_row=5):
            if linha[0].value and linha[0].value.startswith("=HYPERLINK"):
                self.assertEqual(linha[0].data_type, "s")
                break
        else:
            self.fail("o cliente de nome hostil não saiu no relatório")

    def test_inadimplencia_em_excel_e_pdf_com_saldo_total_e_whatsapp(self):
        dados = self._dados()
        ws = abrir_xlsx(self._arquivo("/relatorios/inadimplencia", "xlsx").bytes)
        cabecalho = [c.value for c in ws[4]]
        self.assertEqual(cabecalho, ["Cliente", "Contrato", "Descrição", "Telefone", "WhatsApp", "Saldo pendente", "Vencimento", "Dias em atraso"])
        minha = [l for l in ws.iter_rows(min_row=5) if l[0].value == "Ana Exporta" and l[2].value == "Parcela exportada"]
        self.assertEqual(len(minha), 1)
        linha = minha[0]
        self.assertEqual(linha[1].value, "C-EXP-A")
        self.assertEqual(linha[3].value, "(11) 99999-4321")
        self.assertEqual(linha[4].hyperlink.target, "https://wa.me/5511999994321")
        self.assertEqual(linha[5].value, 100.0)                                  # o saldo que falta, não o valor cheio
        self.assertEqual(linha[6].value, datetime(2026, 1, 10))
        self.assertGreater(linha[7].value, 0)
        total = [l for l in ws.iter_rows(min_row=5) if l[0].value == "Total em atraso"]
        self.assertEqual(len(total), 1)
        self.assertGreaterEqual(total[0][5].value, 100.0)
        self.assertTrue(self._arquivo("/relatorios/inadimplencia", "pdf").bytes.startswith(b"%PDF"))
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE id=?", dados["a"]), 1)

    def test_o_csv_continua_igual_com_o_nome_datado(self):
        self._dados()
        r = self._arquivo("/relatorios/inadimplencia", "csv")
        linhas = r.corpo.lstrip("﻿").splitlines()
        self.assertEqual(linhas[0], "Cliente;Contrato;Descrição;Telefone;WhatsApp;Saldo pendente;Vencimento;Dias em atraso;Origem")
        minha = [l for l in linhas if "Parcela exportada" in l][0]
        self.assertTrue(minha.endswith(";Conta a receber"))
        self.assertIn("100,00", minha)
        self.assertIn("10/01/2026", minha)
        self.assertIn("https://wa.me/5511999994321", minha)
        self.assertNotIn("Empresa de Teste", r.corpo)

    def test_faturamento_em_excel_tem_numeros_e_total(self):
        self._dados()
        ws = abrir_xlsx(self._arquivo("/relatorios/faturamento?inicio=2031-01-01&fim=2031-12-31", "xlsx").bytes)
        self.assertEqual([c.value for c in ws[4]], ["Mês", "Devoluções", "Contratos", "Faturado", "Recebido no caixa"])
        self.assertEqual([c.value for c in ws[5]][:4], ["Agosto/2031", 1, 1, 120.0])
        self.assertEqual(ws["D5"].number_format, '"R$" #,##0.00')
        self.assertEqual([c.value for c in ws[6]][:4], ["Total", 1, None, 120.0])
        por_equipamento = abrir_xlsx(self._arquivo("/relatorios/faturamento-equipamentos?inicio=2031-01-01&fim=2031-12-31", "xlsx").bytes)
        self.assertEqual([c.value for c in por_equipamento[5]][:6], ["Roçadeira Exporta", "Teste", 1, 1, 120.0, 1.0])
        self.assertEqual(por_equipamento["F5"].number_format, "0.0%")
        self.assertEqual(por_equipamento["F6"].value, 1.0)

    def test_relatorios_vazios_exportam_sem_erro(self):
        for formato in ("xlsx", "pdf"):
            r = self._arquivo("/relatorios/faturamento?inicio=1999-01-01&fim=1999-12-31", formato)
            self.assertEqual(r.status, 200, formato)
        ws = abrir_xlsx(self._arquivo("/relatorios/faturamento?inicio=1999-01-01&fim=1999-12-31", "xlsx").bytes)
        self.assertIn("Nenhuma devolução cobrada neste período", ws["A5"].value)

    def test_cada_exportacao_fica_registrada_na_atividade_com_a_pessoa_no_lugar_certo(self):
        self._dados()
        for formato, nome in (("csv", "CSV"), ("xlsx", "Excel"), ("pdf", "PDF")):
            with self.assertLogs("locacao", level="WARNING") as registro:
                r = self._arquivo("/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31", formato)
            self.assertEqual(r.status, 200)
            mensagens = [m for m in registro.output if "[ATIVIDADE]" in m and "Exportação" in m]
            self.assertEqual(len(mensagens), 1, registro.output)
            mensagem = mensagens[0].split("[ATIVIDADE] ", 1)[1]
            self.assertEqual(mensagem, f'Exportação em {nome} por admin: relatório "Contratos por período" (Período: 01/01/2031 a 31/12/2031), 1 linha, arquivo contratos_{self.hoje}.{formato}.')
            self.assertEqual(_PADRAO_USUARIO_NA_MENSAGEM.search(mensagem).group(1), "admin")        # a tela de Atividade lê "admin", não um pedaço do nome do relatório
            self.assertNotIn("Ana Exporta", mensagem)                                                  # o conteúdo do relatório não vai para o registro

    def test_o_registro_diz_quantas_linhas_o_arquivo_inteiro_tem(self):
        for i in range(relatorios.PAGE_SIZE + 3):
            self._cliente(f"Registro de linhas {i:03d}")
        total = self._um("SELECT COUNT(*) FROM clientes WHERE ativo=1")
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._arquivo("/relatorios/clientes", "pdf")
        self.assertTrue(any(f", {total} linhas, arquivo clientes_" in m for m in registro.output), registro.output)

    def test_as_telas_tem_um_botao_exportar_com_a_lista_dos_tres_formatos_e_o_mesmo_periodo(self):
        r = self._pedido("GET", "/relatorios/faturamento?inicio=2031-01-01&fim=2031-12-31")
        self.assertEqual(r.corpo.count('<details class="menu-exportar" id="exportar-relatorio">'), 1)
        self.assertEqual(r.corpo.count('<summary class="btn btn-ghost">Exportar</summary>'), 1)
        for formato, rotulo in (("csv", "CSV"), ("xlsx", "Excel (.xlsx)"), ("pdf", "PDF")):
            self.assertIn(f'<a class="menu-exportar-item" href="/relatorios/faturamento?formato={formato}&amp;inicio=2031-01-01&amp;fim=2031-12-31"><strong>{rotulo}</strong>', r.corpo)
        self.assertEqual(r.corpo.count('class="menu-exportar-item"'), 3)
        for solto in ("Exportar CSV", "Exportar Excel", "Exportar PDF"):                  # os três botões soltos de antes não existem mais
            self.assertNotIn(solto, r.corpo)
        self.assertIn('<script src="/static/js/menu-exportar.js"></script>', r.corpo)
        for caminho in TELAS:
            corpo = self._pedido("GET", caminho).corpo
            self.assertEqual(corpo.count('class="menu-exportar-item"'), 3, caminho)
            for formato in ("csv", "xlsx", "pdf"):
                self.assertIn(f"formato={formato}", corpo, caminho)

    def test_o_javascript_do_menu_fecha_ao_clicar_fora_no_esc_e_depois_de_escolher(self):
        js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "menu-exportar.js").read_text(encoding="utf-8")
        self.assertIn("document.getElementById('exportar-relatorio')", js)
        self.assertIn("!menu.contains(e.target)", js)                      # clique fora
        self.assertIn("e.key === 'Escape'", js)                            # Esc
        self.assertIn("e.target.closest", js)                              # escolher um formato
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("eval(", js)

    def test_o_texto_da_tela_inicial_cita_os_tres_formatos(self):
        self.assertIn("CSV, Excel ou PDF", self._pedido("GET", "/relatorios").corpo)

    def test_formato_desconhecido_abre_a_tela_como_antes(self):
        r = self._pedido("GET", "/relatorios/clientes?formato=docx")
        self.assertEqual(r.status, 200)
        self.assertIn("<table", r.corpo)

    def test_faltando_a_biblioteca_a_tela_volta_com_mensagem_clara_e_o_csv_funciona(self):
        for formato, nome, patch in (("pdf", "PDF", "gerar_pdf"), ("xlsx", "Excel", "gerar_xlsx")):
            with mock.patch.object(relatorios.exportacao, patch, side_effect=BibliotecaAusente("biblioteca de teste")), \
                    self.assertLogs("locacao", level="ERROR") as registro:
                r = self._arquivo("/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31", formato)
            self.assertEqual(r.status, 303, formato)
            self.assertEqual(r.caminho, "/relatorios/locacoes")
            self.assertIn("inicio=2031-01-01", r.local)                       # volta para o mesmo relatório, com o mesmo período
            self.assertNotIn("formato=", r.local)
            self.assertIn(f"Não foi possível gerar o arquivo em {nome}", r.msg)
            self.assertIn("Preparar Ambiente", r.msg)
            self.assertEqual(r.tipo, "danger")
            self.assertTrue(any("falta a biblioteca biblioteca de teste" in m for m in registro.output))
        self.assertEqual(self._arquivo("/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31", "csv").status, 200)

    def test_nao_registra_como_exportado_o_que_nao_foi_entregue(self):
        with mock.patch.object(relatorios.exportacao, "gerar_pdf", side_effect=BibliotecaAusente("x")), self.assertLogs("locacao", level="ERROR") as registro:
            self._arquivo("/relatorios/clientes", "pdf")
        self.assertFalse(any("Exportação em PDF por" in m for m in registro.output))

    def test_sem_login_nao_entrega_nada(self):
        import http.client
        for formato in ("xlsx", "pdf", "csv"):
            conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
            try:
                conn.request("GET", f"/relatorios/clientes?formato={formato}")
                resposta = conn.getresponse()
                resposta.read()
                self.assertEqual((resposta.status, resposta.getheader("Location")), (303, "/login"), formato)
            finally:
                conn.close()


class TestLinhasEscritasDiretoNoArquivo(unittest.TestCase):
    """As linhas de dados do Excel e do PDF não passam célula por célula pelas bibliotecas: o que sai tem de ser o que elas fariam."""
    TIPOS = ("data", "texto", "moeda", "inteiro", "percentual", "link")
    LINHAS = [("2026-01-31", "Ana & Cia <ltda>", 10.1, 3, 12.5, ["https://wa.me/1?a=1&b=2"]), ("lixo", "=1+1", -0.07, "4", 0, ["https://a", "https://b"]), (None, "", None, None, None, []),
              ("1900-01-15", "duas\nlinhas \x07", 1234567.89, 0, 100, None), ("2026-01-31", "José 😀", 0, -5, 33.333, ["https://c"])]

    def test_cada_celula_do_excel_e_igual_a_da_definicao_do_formato(self):
        tabela = Tabela("T", [(t, t) for t in self.TIPOS], self.LINHAS, "t")
        feita = load_workbook(io.BytesIO(gerar_xlsx(tabela))).active
        px = exportacao._openpyxl()
        livro = px.Workbook()
        for i, linha in enumerate(self.LINHAS):
            for c, (tipo, valor) in enumerate(zip(self.TIPOS, linha), 1):
                exportacao._escrever_no_excel(px, livro.active, 5 + i, c, valor, tipo)
        saida = io.BytesIO()
        livro.save(saida)
        certa = load_workbook(saida).active
        ver = lambda cel: (cel.value, cel.data_type, cel.number_format, repr(cel.font), repr(cel.alignment), cel.hyperlink and cel.hyperlink.target)
        for i in range(len(self.LINHAS)):
            for c in range(1, len(self.TIPOS) + 1):
                self.assertEqual(ver(feita.cell(5 + i, c)), ver(certa.cell(5 + i, c)), (i, self.TIPOS[c - 1]))
        self.assertEqual(feita.dimensions, "A1:F9")

    def test_o_pdf_tem_todas_as_linhas_e_o_total_uma_vez_so_em_qualquer_tamanho(self):
        for n in (1, 27, 28, 29, 30, 31, 57, 58, 59, 60, 61):                       # em volta da quebra de página
            linhas = [(f"cliente{i}x", i) for i in range(n)]
            texto = gerar_pdf(Tabela("T", [("Nome", "texto"), ("N", "inteiro")], linhas, "t", rodape=("SomaFinal", n)), comprimir=False)
            self.assertEqual([texto.count(b"(cliente%dx)" % i) for i in range(n)], [1] * n, n)
            self.assertEqual(texto.count(b"(SomaFinal)"), 1, n)


if __name__ == "__main__":
    unittest.main()
