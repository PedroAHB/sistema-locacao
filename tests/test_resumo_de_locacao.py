"""Testes: Resumo de Locação (aba Documentos) — o histórico de um cliente num documento do Word.

- app/documento_word.py: o .docx é um ZIP de XML válido, o texto digitado entra escapado e sem caractere de controle, cada elemento sai na ordem que o Word exige, as colunas somam a
  largura da página, o cabeçalho da tabela se repete e nenhuma tabela termina o documento;
- a tela: o cartão em Documentos, a busca de cliente (sem acento, por documento, limite), a lista de contratos com os relatórios de cada um e os relatórios antigos, o período;
- o documento: cada número é o MESMO da ficha do contrato (valor, pago, pendente, itens, relatórios), só entra o que foi marcado e é do cliente, o contrato antigo aparece "sem valor" e
  fica fora da soma, a soma final bate, e cada documento gerado fica registrado na Atividade.

Rodar com:
    python -m unittest tests.test_resumo_de_locacao
"""
import io
import json
import re
import sqlite3
import sys
import time
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import get_connection
from app.documento_word import LARGURA_UTIL, Celula, Documento, T, texto_limpo
from app.utils import calcular_financeiro_locacao, fmt_moeda, plural, valor_exibicao_locacao
from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM
from tests.ajuda_servidor import BaseComServidor

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# a ordem dos filhos que o formato do Word pede (o Word recusa o arquivo fora dela; o LibreOffice aceita qualquer ordem)
ORDEM = {
    "pPr": ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
            "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
            "suppressOverlap", "jc", "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange"],
    "rPr": ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden",
            "color", "spacing", "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout"],
    "tblPr": ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout",
              "tblCellMar", "tblLook"],
    "tcPr": ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"],
}


def partes_do_docx(conteudo):
    """{nome do arquivo: texto do XML} de dentro do .docx (e confere que é um ZIP)."""
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
        assert zf.testzip() is None
        return {n: zf.read(n).decode("utf-8") for n in zf.namelist()}


def paragrafos(conteudo):
    """O texto de cada parágrafo do corpo (inclusive os das tabelas, cada célula é um parágrafo), na ordem."""
    corpo = ElementTree.fromstring(partes_do_docx(conteudo)["word/document.xml"])
    saida = []
    for p in corpo.iter(W + "p"):
        texto = ""
        for no in p.iter():
            if no.tag == W + "t":
                texto += no.text or ""
            elif no.tag == W + "br":
                texto += "\n"
        saida.append(texto)
    return saida


def texto_do_docx(conteudo):
    return "\n".join(paragrafos(conteudo))


class TestDocumentoWord(unittest.TestCase):
    def _exemplo(self, nome="Cliente & Filhos <Ltda>"):
        d = Documento(f"Resumo — {nome}", autor="admin", cabecalho_esquerda="Empresa & Cia", cabecalho_direita=nome, rodape_esquerda="Emitido", agora=datetime(2026, 11, 2, 9, 30))
        d.titulo("Resumo de Locação", 0)
        d.paragrafo(f"Cliente: {nome}")
        d.titulo("Contrato 0042", 2)
        d.tabela([("Equipamento", 5, "left"), ("Qtd.", 1, "right"), ("Valor", 2, "right")], [["Cavalete Tubular", "20", "R$ 380,00"], [Celula([T("Roçadeira", negrito=True), " Elétrica"]), "1", "R$ 270,00"]],
                 total=[Celula("Total", ocupa=2), "R$ 650,00"])
        return d

    def test_o_arquivo_e_um_zip_com_os_arquivos_do_formato_e_todo_xml_e_valido(self):
        partes = partes_do_docx(self._exemplo().para_bytes())
        self.assertEqual(set(partes), {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/_rels/document.xml.rels", "word/styles.xml", "word/settings.xml", "word/header1.xml",
                                       "word/footer1.xml", "docProps/core.xml", "docProps/app.xml"})
        for nome, xml in partes.items():
            ElementTree.fromstring(xml)                          # um XML mal formado derruba a abertura no Word
        self.assertTrue(partes["[Content_Types].xml"].startswith("<?xml"))

    def test_o_primeiro_arquivo_do_zip_e_o_de_tipos(self):
        with zipfile.ZipFile(io.BytesIO(self._exemplo().para_bytes())) as zf:
            self.assertEqual(zf.namelist()[0], "[Content_Types].xml")

    def test_texto_digitado_entra_escapado(self):
        partes = partes_do_docx(self._exemplo().para_bytes())
        self.assertIn("Cliente &amp; Filhos &lt;Ltda&gt;", partes["word/document.xml"])
        self.assertNotIn("<Ltda>", partes["word/document.xml"])
        self.assertIn("Empresa &amp; Cia", partes["word/header1.xml"])
        self.assertIn("Cliente &amp; Filhos &lt;Ltda&gt;", partes["docProps/core.xml"])

    def test_caractere_de_controle_e_surrogate_solto_somem_e_o_resto_fica(self):
        sujo = "A\x00B\x0bC\x1fD\ud800E\x7fF￾G ação 日本 😀"
        self.assertEqual(texto_limpo(sujo), "ABCDEFG ação 日本 😀")
        d = Documento("t")
        d.paragrafo(sujo)
        d.tabela([("Col", 1)], [[sujo]])
        conteudo = d.para_bytes()                               # com o surrogate solto o encode quebraria
        self.assertIn("ABCDEFG ação 日本 😀", texto_do_docx(conteudo))
        for xml in partes_do_docx(conteudo).values():
            ElementTree.fromstring(xml)

    def test_nada_vira_texto_none_e_numero_vira_texto(self):
        d = Documento("t")
        d.paragrafo(None)
        d.paragrafo(0)
        d.tabela([("A", 1), ("B", 1)], [[None, 3.5]])
        texto = texto_do_docx(d.para_bytes())
        self.assertNotIn("None", texto)
        self.assertIn("3.5", texto)

    def test_quebra_de_linha_vira_quebra_do_word(self):
        d = Documento("t")
        d.paragrafo("linha 1\nlinha 2")
        partes = partes_do_docx(d.para_bytes())
        self.assertEqual(partes["word/document.xml"].count("<w:br/>"), 1)
        self.assertEqual(paragrafos(d.para_bytes())[0], "linha 1\nlinha 2")

    def test_cada_elemento_sai_na_ordem_que_o_word_exige(self):
        for nome, xml in partes_do_docx(self._exemplo().para_bytes()).items():
            if not nome.endswith(".xml") or nome.startswith("docProps"):
                continue
            for no in ElementTree.fromstring(xml).iter():
                tag = no.tag.replace(W, "")
                if tag in ORDEM:
                    posicoes = []
                    for filho in no:
                        nome_filho = filho.tag.replace(W, "")
                        self.assertIn(nome_filho, ORDEM[tag], f"{nome}: <{tag}> tem <{nome_filho}>, que não está na lista do formato")
                        posicoes.append(ORDEM[tag].index(nome_filho))
                    self.assertEqual(posicoes, sorted(posicoes), f"{nome}: os filhos de <{tag}> estão fora de ordem: {[f.tag.replace(W, '') for f in no]}")

    def test_as_colunas_somam_a_largura_da_pagina_mesmo_com_pesos_quebrados(self):
        d = Documento("t")
        d.tabela([("A", 13, "left"), ("B", 18, "left"), ("C", 33, "left"), ("D", 12, "right"), ("E", 12, "right"), ("F", 12, "right")], [["1", "2", "3", "4", "5", "6"]])
        raiz = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"])
        grade = [int(g.get(W + "w")) for g in raiz.iter(W + "gridCol")]
        self.assertEqual(sum(grade), LARGURA_UTIL)
        celulas = [int(c.find(W + "tcPr").find(W + "tcW").get(W + "w")) for c in raiz.iter(W + "tc")]
        self.assertEqual(celulas, grade + grade)                 # a linha de títulos e a de dados

    def test_celula_que_junta_colunas_soma_a_largura_delas(self):
        d = Documento("t")
        d.tabela([("A", 1), ("B", 1), ("C", 2)], [[Celula("junta", ocupa=2), "c"]], total=[Celula("total", ocupa=3)])
        raiz = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"])
        grade = [int(g.get(W + "w")) for g in raiz.iter(W + "gridCol")]
        linhas = list(raiz.iter(W + "tr"))
        larguras = [[int(c.find(W + "tcPr").find(W + "tcW").get(W + "w")) for c in tr.iter(W + "tc")] for tr in linhas]
        self.assertEqual(larguras[1], [grade[0] + grade[1], grade[2]])
        self.assertEqual(larguras[2], [sum(grade)])
        self.assertEqual(int(linhas[1].find(W + "tc").find(W + "tcPr").find(W + "gridSpan").get(W + "val")), 2)

    def test_so_o_cabecalho_repete_em_cada_pagina_e_nenhuma_linha_e_cortada(self):
        d = Documento("t")
        d.tabela([("A", 1)], [["1"], ["2"]], total=["tot"])
        raiz = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"])
        linhas = list(raiz.iter(W + "tr"))
        self.assertEqual([tr.find(W + "trPr").find(W + "tblHeader") is not None for tr in linhas], [True, False, False, False])
        self.assertTrue(all(tr.find(W + "trPr").find(W + "cantSplit") is not None for tr in linhas))

    def test_tabela_que_fica_junto_do_que_vem_depois_prende_todas_as_linhas_e_o_espaco(self):
        d = Documento("t")
        d.tabela([("A", 1)], [["1"], ["2"]], manter_com_proximo=True)
        d.tabela([("B", 1)], [["3"]])
        raiz = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"])
        tabelas = list(raiz.iter(W + "tbl"))
        presos = [[p.find(W + "pPr").find(W + "keepNext") is not None for p in t.iter(W + "p")] for t in tabelas]
        self.assertEqual(presos, [[True, True, True], [False, False]])
        espacos = [p for p in raiz.find(W + "body") if p.tag == W + "p"]
        self.assertIsNotNone(espacos[0].find(W + "pPr").find(W + "keepNext"))
        self.assertIsNone(espacos[1].find(W + "pPr").find(W + "keepNext"))

    def test_tabela_sem_cabecalho_nao_cria_linha_de_titulo(self):
        d = Documento("t")
        d.tabela([("", 1), ("", 1)], [["rótulo", "valor"]], com_cabecalho=False, bordas=False)
        raiz = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"])
        self.assertEqual(len(list(raiz.iter(W + "tr"))), 1)
        self.assertIsNone(raiz.find(f".//{W}tblBorders"))

    def test_depois_de_toda_tabela_vem_um_paragrafo_e_o_corpo_nunca_termina_numa_tabela(self):
        d = Documento("t")
        d.tabela([("A", 1)], [["1"]])
        corpo = ElementTree.fromstring(partes_do_docx(d.para_bytes())["word/document.xml"]).find(W + "body")
        filhos = [f.tag.replace(W, "") for f in corpo]
        self.assertEqual(filhos, ["tbl", "p", "sectPr"])

    def test_pagina_a4_em_pe_e_rodape_com_pagina_x_de_y(self):
        partes = partes_do_docx(self._exemplo().para_bytes())
        self.assertIn('<w:pgSz w:w="11906" w:h="16838"/>', partes["word/document.xml"])
        self.assertIn(" PAGE ", partes["word/footer1.xml"])
        self.assertIn(" NUMPAGES ", partes["word/footer1.xml"])
        self.assertIn("Emitido", partes["word/footer1.xml"])

    def test_propriedades_do_arquivo_levam_o_titulo_e_quem_gerou(self):
        core = partes_do_docx(self._exemplo().para_bytes())["docProps/core.xml"]
        self.assertIn("<dc:creator>admin</dc:creator>", core)
        self.assertIn("2026-11-02T09:30:00Z", core)


class Servidor(BaseComServidor):
    """Base dos testes com o servidor: os dados nascem uma vez por classe."""

    def _cliente_completo(self, nome, cpf=None, telefone=None, ativo=1):
        cid = self._sql("INSERT INTO clientes (nome, cpf_cnpj, endereco, cidade, uf, ativo, origem) VALUES (?, ?, 'Rua A, 10', 'Campinas', 'SP', ?, 'sistema') RETURNING id",
                        nome, cpf, ativo)[0][0]
        if telefone:
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", cid, telefone)
        return cid

    def _contrato_antigo(self, cliente, numero, evento, tipo="contrato", itens=(("Cavaletes", 2, None),), pago="pago"):
        """Um contrato (ou relatório) da planilha antiga. `itens` = [(descrição da planilha, quantidade, id do equipamento do catálogo ou None)]."""
        loc = self._sql("INSERT INTO locacoes (cliente_id, numero_original, tipo_documento, data_evento, status_operacional, status_financeiro, origem, endereco_evento) "
                        "VALUES (?, ?, ?, ?, 'encerrado', ?, 'migrado', 'Rua do Comércio, 120, Centro, Campinas') RETURNING id", cliente, numero, tipo, evento, pago)[0][0]
        for nome, quantidade, equipamento in itens:
            self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, ?, ?)", loc, equipamento, nome, quantidade)
        return loc

    def _conta(self, loc):
        """Os números do contrato como a ficha mostra: (valor, pago, pendente)."""
        conn = get_connection()
        try:
            locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()
            fin = calcular_financeiro_locacao(conn, loc)
            return valor_exibicao_locacao(conn, locacao), fin["valor_pago"], fin["valor_em_aberto"]
        finally:
            conn.close()

    def _documento(self, cliente, contratos=(), relatorios=(), antigos=(), **extra):
        dados = {"cliente": cliente, "contrato": list(contratos), "relatorio": list(relatorios), "antigo": list(antigos), **extra}
        return self._pedido("POST", "/relatorios/resumo-de-locacao/documento", dados)


class TestTelaDoResumo(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        cavalete = self._equipamento("Cavalete Tubular")
        roçadeira = self._equipamento("Roçadeira Elétrica", tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)
        cliente = self._cliente_completo("Construtora Teste & Filhos <Ltda>", cpf="11.222.333/0001-81", telefone="(19) 99999-1111")
        outro = self._cliente_completo("José da Conceição Silva", cpf="529.982.247-25")
        r, c1 = self._gerar(cliente, [(cavalete, 20, "quinzena"), (roçadeira, 1, "semana")], numero="R-1001", inicio="2026-09-01T08:00", termino="2026-09-16T08:00", frete="60")
        self.assertIsNotNone(c1, r.msg)
        i_cavalete, i_roçadeira = self._itens(c1)
        for r in (self._relatorio(c1, "devolucao_parcial", "REL-1001-A", "2026-09-10T08:00", mov=[(i_cavalete, 8, "")], valor_pago="50"),
                  self._relatorio(c1, "devolucao_total", "REL-1001-B", "2026-09-16T08:00", mov=[(i_cavalete, 12, ""), (i_roçadeira, 1, "")])):
            self.assertEqual(r.tipo, "success", r.msg)
        r, c2 = self._gerar(cliente, [(cavalete, 5, "mes")], numero="R-1002", inicio="2026-10-01T08:00", termino="2026-10-31T08:00")
        self.assertIsNotNone(c2, r.msg)
        r, c3 = self._gerar(outro, [(cavalete, 1, "diaria")], numero="R-2001", inicio="2026-10-05T08:00", termino="2026-10-06T08:00")
        self.assertIsNotNone(c3, r.msg)
        antigo = self._contrato_antigo(cliente, "Contrato 90866", "2019-03-07", itens=(("Cavaletes", 2, cavalete),))
        solto = self._contrato_antigo(cliente, "Relatórios 91389/91521", "2022-05-18", tipo="relatorio", itens=(("Cavaletes", 1, None), ("Rodízios giratórios", 1, None)))
        antigo_do_outro = self._contrato_antigo(outro, "Contrato 77", "2019-01-01")
        rel_a, rel_b = [r[0] for r in self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id", c1)]
        self.ids.update({"cliente": cliente, "outro": outro, "c1": c1, "c2": c2, "c3": c3, "antigo": antigo, "solto": solto, "antigo_do_outro": antigo_do_outro,
                         "rel_a": rel_a, "rel_b": rel_b, "cavalete": cavalete, "roçadeira": roçadeira})
        return self.ids

    # ---- Documentos e busca
    def test_as_classes_da_tela_sao_so_dela_e_todas_tem_estilo(self):
        """Uma classe com o mesmo nome de outra tela herda o estilo dela sem ninguém perceber (o .resumo-relatorio dos totais virou a linha de relatório da lista): as daqui levam o prefixo rl-."""
        raiz = Path(__file__).resolve().parent.parent / "app"
        modelo = (raiz / "templates" / "resumo_locacao.html").read_text(encoding="utf-8")
        css = (raiz / "static" / "css" / "style.css").read_text(encoding="utf-8")
        usadas = {c for valor in re.findall(r'class="([^"{]*)"', modelo) for c in valor.split()}
        proprias = {c for c in usadas if c.startswith("rl-")}
        self.assertGreaterEqual(len(proprias), 8)
        for classe in sorted(proprias):
            self.assertIn("." + classe, css, f"a classe {classe} não tem estilo")
        self.assertEqual([c for c in usadas if c.startswith("resumo-")], [], "o prefixo resumo- é de outras telas")

    def test_a_tela_tem_a_caixa_documento_para_o_cliente(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}").corpo
        self.assertIn('name="para_o_cliente" value="1"', corpo)
        self.assertIn("Documento para o cliente: inclui a frase informativa e o campo de ciência (data e assinatura)", corpo)
        self.assertNotIn(' checked', corpo.split('name="para_o_cliente"')[1].split(">")[0])         # começa desmarcada: o padrão é o documento de uso interno

    def test_o_cartao_do_resumo_esta_em_documentos(self):
        corpo = self._pedido("GET", "/relatorios").corpo
        self.assertIn('href="/relatorios/resumo-de-locacao"', corpo)
        self.assertIn("Resumo de Locação", corpo)

    def test_a_tela_abre_pedindo_o_cliente(self):
        r = self._pedido("GET", "/relatorios/resumo-de-locacao")
        self.assertEqual(r.status, 200)
        self.assertIn('id="busca-de-cliente"', r.corpo)
        self.assertIn("Comece a digitar o nome, o apelido ou o CPF/CNPJ", r.corpo)
        self.assertNotIn('id="resumo-de-locacao"', r.corpo)

    def test_a_busca_acha_sem_acento_sem_maiuscula_e_por_palavras_soltas(self):
        ids = self._dados()
        for texto in ("jose conceicao", "JOSÉ DA CONCEIÇÃO", "conceição silva"):
            corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=" + quote(texto)).corpo
            self.assertIn("José da Conceição Silva", corpo, texto)
            self.assertIn(f"cliente={ids['outro']}", corpo)

    def test_a_busca_usa_so_os_primeiros_200_caracteres(self):
        """Sem limite, cada palavra a mais era procurada em cada cliente: um pedido com dezenas de milhares delas segurava o sistema."""
        ids = self._dados()
        texto = quote("conceicao " * 20 + "palavra que nenhum cliente tem")
        self.assertIn(f"cliente={ids['outro']}", self._pedido("GET", "/relatorios/resumo-de-locacao?busca=" + texto).corpo)
        self.assertIn("José da Conceição Silva", json.loads(self._pedido("GET", "/relatorios/resumo-de-locacao/clientes.json?busca=" + texto).corpo)["clientes"][0]["nome"])

    def test_a_busca_acha_pelo_documento_so_com_numeros(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=52998224725").corpo
        self.assertIn("José da Conceição Silva", corpo)
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=11222333").corpo
        self.assertIn("Construtora Teste &amp; Filhos &lt;Ltda&gt;", corpo)

    def test_a_busca_mostra_quantos_contratos_cada_cliente_tem(self):
        self._dados()
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=Construtora+Teste").corpo
        linha = re.search(r"<tr>\s*<td>Construtora Teste.*?</tr>", corpo, re.S).group(0)
        self.assertIn('<td class="num mono">4</td>', linha)          # dois do sistema, o antigo e o relatório antigo da planilha

    def test_busca_sem_resultado_diz_o_que_fazer(self):
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=ninguem+com+este+nome").corpo
        self.assertIn("Nenhum cliente encontrado", corpo)
        self.assertIn("Confira o nome", corpo)

    def test_busca_com_muitos_resultados_mostra_os_primeiros_e_avisa(self):
        from app import resumo_locacao
        for i in range(resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA + 5):
            self._cliente(f"Muitos Clientes {i:03d}")
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=Muitos+Clientes").corpo
        self.assertEqual(corpo.count('class="btn btn-ghost btn-sm" href="/relatorios/resumo-de-locacao?cliente='), resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA)
        self.assertIn(f"Mostrando os {resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA} primeiros de {resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA + 5}", corpo)

    def test_cliente_inativo_tambem_aparece_marcado(self):
        self._cliente_completo("Inativa Com Historico Ltda", ativo=0)
        corpo = self._pedido("GET", "/relatorios/resumo-de-locacao?busca=Inativa+Com+Historico").corpo
        self.assertIn("Inativa Com Historico Ltda", corpo)
        self.assertIn("inativo", corpo)

    # ---- a lista de contratos do cliente
    def test_a_lista_traz_os_contratos_do_cliente_com_os_relatorios_e_os_antigos(self):
        ids = self._dados()
        r = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}")
        self.assertEqual(r.status, 200)
        corpo = r.corpo
        self.assertIn('id="resumo-de-locacao"', corpo)
        for numero in ("R-1001", "R-1002", "Contrato 90866"):
            self.assertIn(numero, corpo)
        self.assertNotIn("R-2001", corpo)                          # contrato de outro cliente
        self.assertNotIn("Contrato 77", corpo)
        self.assertIn(f'name="contrato" value="{ids["c1"]}"', corpo)
        self.assertIn(f'name="relatorio" value="{ids["rel_a"]}" data-do-contrato="{ids["c1"]}"', corpo)
        self.assertIn("REL-1001-A", corpo)
        self.assertIn("Devolução parcial", corpo)
        self.assertIn("Relatórios antigos da planilha", corpo)
        self.assertIn(f'name="antigo" value="{ids["solto"]}"', corpo)
        self.assertIn('/static/js/resumo-locacao.js', corpo)
        self.assertEqual(corpo.count('type="submit" value="Gerar documento Word"'), 3)                  # no alto, no painel da prévia e no fim
        self.assertEqual(corpo.count('type="submit" value="Gerar documento em PDF" formaction="/relatorios/resumo-de-locacao/documento/pdf"'), 3)

    def test_o_nome_do_cliente_sai_escapado_na_tela(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}").corpo
        self.assertIn("Construtora Teste &amp; Filhos &lt;Ltda&gt;", corpo)
        self.assertNotIn("<Ltda>", corpo)

    def test_o_valor_do_contrato_da_lista_e_o_da_ficha_e_o_antigo_diz_sem_valor(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}").corpo
        valor_c1 = self._conta(ids["c1"])[0]
        linha = re.search(r'<tr class="rl-contrato"[^>]*>(?:(?!</tr>).)*?id="contrato-%d".*?</tr>' % ids["c1"], corpo, re.S).group(0)
        self.assertIn(fmt_moeda(valor_c1), linha)
        antigo = re.search(r'<tr class="rl-contrato"[^>]*>(?:(?!</tr>).)*?id="contrato-%d".*?</tr>' % ids["antigo"], corpo, re.S).group(0)
        self.assertIn("sem valor", antigo)
        self.assertIn("antigo", antigo)

    def test_cliente_que_nao_existe_volta_com_aviso(self):
        r = self._pedido("GET", "/relatorios/resumo-de-locacao?cliente=999999")
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Cliente não encontrado", r.msg)

    def test_o_periodo_estreita_a_lista_e_data_invalida_e_ignorada(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}&inicio=2026-10-01&fim=2026-10-31").corpo
        self.assertIn("R-1002", corpo)
        self.assertNotIn("R-1001", corpo)
        self.assertNotIn("Contrato 90866", corpo)
        self.assertIn("Limpar filtros", corpo)
        r = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}&inicio=nao-e-data&fim=2026-02-31")
        self.assertEqual(r.status, 200)
        self.assertIn("R-1001", r.corpo)                            # as duas datas foram ignoradas

    def test_periodo_sem_contratos_diz_o_que_fazer(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={ids['cliente']}&inicio=1999-01-01&fim=1999-12-31").corpo
        self.assertIn("não tem contratos neste período", corpo)
        self.assertNotIn('id="resumo-de-locacao"', corpo)

    def test_cliente_sem_contratos_diz_que_nao_ha(self):
        sem = self._cliente_completo("Sem Nenhum Contrato Ltda")
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={sem}").corpo
        self.assertIn("não tem contratos", corpo)

    def test_passando_do_limite_a_tela_mostra_os_mais_novos_e_avisa(self):
        from app import resumo_locacao
        cliente = self._cliente_completo("Cliente Com Contratos Demais")
        for i in range(resumo_locacao.LIMITE_DE_CONTRATOS + 3):
            self._contrato_antigo(cliente, f"Contrato {i:04d}", f"2020-01-{1 + i % 28:02d}")
        corpo = self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={cliente}").corpo
        self.assertEqual(corpo.count('name="contrato" value="'), resumo_locacao.LIMITE_DE_CONTRATOS)
        self.assertIn("3 contratos ficaram de fora", corpo)


class TestDocumentoDoResumo(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    _dados = TestTelaDoResumo._dados

    def _gerado(self, ids=None, **escolha):
        ids = ids or self._dados()
        escolha.setdefault("contratos", [ids["c1"], ids["c2"], ids["antigo"]])
        escolha.setdefault("relatorios", [ids["rel_a"], ids["rel_b"]])
        escolha.setdefault("antigos", [ids["solto"]])
        r = self._documento(ids["cliente"], **escolha)
        self.assertEqual(r.status, 200, r.msg or r.corpo[:200])
        return r

    def test_entrega_um_docx_com_o_nome_do_cliente_e_a_data(self):
        r = self._gerado()
        self.assertEqual(r.cabecalhos["content-type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertEqual(r.cabecalhos["content-disposition"], f'attachment; filename="resumo_de_locacao_construtora_teste_filhos_ltda_{date.today().isoformat()}.docx"')
        self.assertEqual(r.bytes[:2], b"PK")
        for xml in partes_do_docx(r.bytes).values():
            ElementTree.fromstring(xml)

    def test_o_documento_descreve_o_cliente_e_cada_contrato(self):
        texto = texto_do_docx(self._gerado().bytes)
        for esperado in ("Resumo de Locação", "Construtora Teste & Filhos <Ltda>", "11.222.333/0001-81", "(19) 99999-1111", "Rua A, 10, Campinas - SP",
                         "3 contratos e 3 relatórios", "Contrato R-1001", "Contrato R-1002", "Contrato 90866", "Cavalete Tubular", "Roçadeira Elétrica", "Resumo geral"):
            self.assertIn(esperado, texto)
        self.assertNotIn("Contrato Contrato", texto)                  # o número do contrato antigo já traz a palavra
        self.assertNotIn("R-2001", texto)

    def test_valor_pago_e_pendente_sao_os_da_ficha_do_contrato(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids).bytes)
        for chave in ("c1", "c2"):
            valor, pago, pendente = self._conta(ids[chave])
            self.assertIn(fmt_moeda(valor), texto, chave)
        valor, pago, pendente = self._conta(ids["c1"])
        self.assertGreater(valor, 0)
        self.assertEqual(pago, 50.0)
        linha = [p for p in paragrafos(self._gerado(ids).bytes) if p.startswith(fmt_moeda(valor))]
        self.assertTrue(linha, "o quadro Valor / Pago / Pendente do contrato 1")
        self.assertIn(fmt_moeda(pago), paragrafos(self._gerado(ids).bytes))

    def test_os_itens_tem_quantidade_periodo_e_valor(self):
        texto = texto_do_docx(self._gerado().bytes)
        self.assertIn("quinzena", texto)
        self.assertIn("semana", texto)
        paragrafos_ = paragrafos(self._gerado().bytes)
        contrato_1 = next(n for n, p in enumerate(paragrafos_) if p.startswith("Contrato R-1001"))
        i = paragrafos_.index("Cavalete Tubular", contrato_1)
        self.assertEqual(paragrafos_[i + 1:i + 3], ["20", "quinzena"])

    def test_contrato_devolvido_antes_do_prazo_explica_porque_o_valor_e_menor_que_o_assinado(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c1"]], relatorios=[], antigos=[]).bytes)
        assinado = self._um("SELECT valor_total FROM locacoes WHERE id=?", ids["c1"])
        self.assertNotEqual(self._conta(ids["c1"])[0], assinado)
        self.assertIn(f"Valor cobrado pelos dias em que o equipamento ficou com o cliente (o contrato foi assinado por {fmt_moeda(assinado)}).", texto)
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c2"]], relatorios=[], antigos=[]).bytes)
        self.assertNotIn("Valor cobrado pelos dias", texto)                # contrato aberto: o valor é o assinado

    def test_o_frete_e_os_ajustes_aparecem_no_contrato(self):
        texto = texto_do_docx(self._gerado().bytes)
        ps = paragrafos(self._gerado().bytes)
        i = ps.index("Frete")
        self.assertEqual(ps[i:i + 2], ["Frete", "+ R$ 60,00"])

    def test_so_os_relatorios_marcados_entram_e_com_o_que_foi_devolvido(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, relatorios=[ids["rel_a"]]).bytes)
        self.assertIn("Relatórios deste contrato", texto)
        self.assertIn("REL-1001-A", texto)
        self.assertIn("Devolução parcial", texto)
        self.assertIn("8 × Cavalete Tubular", texto)
        self.assertIn("10/09/2026 08:00", texto)
        self.assertNotIn("REL-1001-B", texto)
        self.assertIn("3 contratos e 2 relatórios", texto)           # 1 do sistema + 1 antigo

    def test_sem_relatorios_marcados_o_contrato_nao_tem_a_tabela_de_relatorios(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c2"]], relatorios=[], antigos=[]).bytes)
        self.assertNotIn("Relatórios deste contrato", texto)
        self.assertIn("Contrato R-1002", texto)
        self.assertNotIn("Contrato R-1001", texto)

    def test_relatorio_de_contrato_que_nao_foi_marcado_e_ignorado(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c2"]], relatorios=[ids["rel_a"], ids["rel_b"]], antigos=[]).bytes)
        self.assertNotIn("REL-1001", texto)

    def test_contrato_antigo_aparece_sem_valor_e_fora_da_soma(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids).bytes)
        self.assertIn("Histórico anterior ao sistema", texto)
        self.assertIn("Registros anteriores ao sistema atual: constam apenas as datas e os equipamentos.", texto)
        self.assertIn("1 contrato anterior ao sistema não tem valor registrado e fica fora da soma em reais.", texto)
        self.assertIn("Obra: Rua do Comércio, 120, Centro, Campinas", texto)

    def test_a_soma_final_bate_com_os_contratos_que_tem_valor(self):
        ids = self._dados()
        paragrafos_ = paragrafos(self._gerado(ids).bytes)
        v1, p1, a1 = self._conta(ids["c1"])
        v2, p2, a2 = self._conta(ids["c2"])
        i = paragrafos_.index("Soma de 2 contratos")
        self.assertEqual(paragrafos_[i + 1:i + 4], [fmt_moeda(round(v1 + v2, 2)), fmt_moeda(round(p1 + p2, 2)), fmt_moeda(round(a1 + a2, 2))])

    def test_a_soma_dos_equipamentos_junta_as_quantidades_dos_contratos(self):
        paragrafos_ = paragrafos(self._gerado().bytes)
        i = paragrafos_.index("Equipamentos somados")
        tabela = paragrafos_[i + 4:]                                   # depois dos três títulos de coluna
        self.assertEqual(tabela[:3], ["Cavalete Tubular", "27", "3"])   # 20 + 5 + 2 do contrato antigo, em 3 contratos
        self.assertEqual(tabela[3:6], ["Roçadeira Elétrica", "1", "1"])

    def test_os_relatorios_antigos_ficam_num_grupo_a_parte_e_nao_entram_na_soma_de_equipamentos(self):
        texto = texto_do_docx(self._gerado().bytes)
        self.assertIn("Relatórios antigos", texto)
        self.assertIn("Relatórios 91389/91521", texto)
        self.assertIn("1 × Rodízios giratórios", texto)
        self.assertIn("Mais 1 relatório anterior ao sistema neste documento, sem valor e fora da soma.", texto)
        paragrafos_ = paragrafos(self._gerado().bytes)
        soma = paragrafos_[paragrafos_.index("Equipamentos somados"):]
        self.assertNotIn("Rodízios giratórios", soma)

    def test_so_relatorios_antigos_tambem_gera_o_documento(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[], relatorios=[], antigos=[ids["solto"]]).bytes)
        self.assertIn("Relatórios 91389/91521", texto)
        self.assertNotIn("Soma de", texto)

    def test_os_contratos_saem_na_ordem_das_datas_e_nao_na_ordem_em_que_foram_marcados(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c2"], ids["c1"], ids["antigo"]]).bytes)
        self.assertLess(texto.index("Contrato 90866"), texto.index("Contrato R-1001 —"))
        self.assertLess(texto.index("Contrato R-1001 —"), texto.index("Contrato R-1002 —"))

    def test_id_de_outro_cliente_ou_repetido_ou_lixo_e_ignorado(self):
        ids = self._dados()
        texto = texto_do_docx(self._gerado(ids, contratos=[ids["c1"], ids["c1"], ids["c3"], ids["antigo_do_outro"], "abc", "", "-5"], relatorios=["x"], antigos=[]).bytes)
        self.assertIn("Contrato R-1001", texto)
        self.assertNotIn("R-2001", texto)
        self.assertNotIn("Contrato 77", texto)
        self.assertIn("1 contrato", texto)

    def test_so_ids_de_outro_cliente_volta_para_a_tela_com_aviso(self):
        ids = self._dados()
        r = self._documento(ids["cliente"], contratos=[ids["c3"]])
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Nenhum dos itens marcados é deste cliente", r.msg)
        self.assertEqual(r.caminho, "/relatorios/resumo-de-locacao")
        self.assertIn(f"cliente={ids['cliente']}", r.local)

    def test_nada_marcado_volta_para_a_tela_do_cliente_com_o_periodo_e_o_aviso(self):
        ids = self._dados()
        r = self._documento(ids["cliente"], inicio="2026-09-01", fim="2026-10-31")
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Marque pelo menos um contrato", r.msg)
        self.assertIn(f"cliente={ids['cliente']}", r.local)
        self.assertIn("inicio=2026-09-01", r.local)
        self.assertIn("fim=2026-10-31", r.local)

    def test_cliente_que_nao_existe_volta_com_aviso(self):
        r = self._documento(999999, contratos=[1])
        self.assertEqual(r.status, 303)
        self.assertIn("Cliente não encontrado", r.msg)

    def test_passar_do_limite_de_contratos_e_recusado(self):
        from app import resumo_locacao
        ids = self._dados()
        r = self._documento(ids["cliente"], contratos=list(range(1, resumo_locacao.LIMITE_DE_CONTRATOS + 2)))
        self.assertEqual(r.status, 303)
        self.assertIn(f"no máximo {resumo_locacao.LIMITE_DE_CONTRATOS} contratos", r.msg)

    def test_a_lista_da_escolha_e_conferida_depressa_e_na_mesma_ordem(self):
        from app import resumo_locacao
        self.assertEqual(resumo_locacao._ids(["3", "1", "3", "x", None, "2", 1]), [3, 1, 2])
        inicio = time.perf_counter()
        self.assertEqual(len(resumo_locacao._ids([str(n) for n in range(60_000)])), 60_000)
        self.assertLess(time.perf_counter() - inicio, 3)

    def test_a_previa_e_o_documento_nao_entram_na_fila_de_quem_grava(self):
        """Eles só leem: saem na hora com outra gravação em andamento, e não seguram a dos outros."""
        from app import database
        ids = self._dados()
        gravando = sqlite3.connect(database.DB_PATH, timeout=5)
        try:
            gravando.execute("BEGIN IMMEDIATE")
            for caminho in ("previa", "documento"):
                inicio = time.perf_counter()
                r = self._pedido("POST", "/relatorios/resumo-de-locacao/" + caminho, {"cliente": ids["cliente"], "contrato": [ids["c1"], ids["c2"]]})
                self.assertEqual(r.status, 200, caminho)
                self.assertLess(time.perf_counter() - inicio, 4, caminho)
        finally:
            gravando.rollback()
            gravando.close()

    def test_uma_escolha_grande_chega_inteira_ao_servidor(self):
        ids = self._dados()
        marcados = [ids["c1"], ids["c2"]] + list(range(900000, 900300))                    # 300 contratos que não existem: ignorados
        r = self._gerado(ids, contratos=marcados, relatorios=list(range(800000, 801500)) + [ids["rel_a"]], antigos=[])
        texto = texto_do_docx(r.bytes)
        self.assertIn("REL-1001-A", texto)
        self.assertIn("Contrato R-1002", texto)

    def test_cada_documento_fica_registrado_na_atividade_com_a_pessoa_no_lugar_certo(self):
        ids = self._dados()
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._gerado(ids)
        mensagens = [m for m in registro.output if "[ATIVIDADE]" in m and "Resumo de Locação" in m]
        self.assertEqual(len(mensagens), 1, registro.output)
        mensagem = mensagens[0].split("[ATIVIDADE] ", 1)[1]
        self.assertRegex(mensagem, re.escape('Resumo de Locação gerado por admin: cliente "Construtora Teste & Filhos <Ltda>", 3 contratos e 3 relatórios, referência RL-') + rf"{ids['cliente']}-\d{{12}}, "
                                   + re.escape(f"arquivo resumo_de_locacao_construtora_teste_filhos_ltda_{date.today().isoformat()}.docx."))
        self.assertEqual(_PADRAO_USUARIO_NA_MENSAGEM.search(mensagem).group(1), "admin")
        self.assertNotIn("Cavalete", mensagem)                          # o conteúdo do documento não vai para o registro

    # ---- pacote 1 de melhorias: histórico antigo compacto, quadro "Em números", posição e referência, títulos de valor e preço
    def test_o_quadro_em_numeros_abre_o_documento_com_as_mesmas_contas_da_ficha(self):
        ids = self._dados()
        paragrafos_ = paragrafos(self._gerado(ids).bytes)
        i = paragrafos_.index("Em números")
        v1, p1, a1 = self._conta(ids["c1"])
        v2, p2, a2 = self._conta(ids["c2"])
        self.assertEqual(paragrafos_[i + 1:i + 7], ["Contratos\n3 contratos e 3 relatórios", "Período\n07/03/2019 a 31/10/2026", "Devolução em atraso\n1 contrato",
                                                     f"Valor dos contratos\n{fmt_moeda(round(v1 + v2, 2))}", f"Pago\n{fmt_moeda(round(p1 + p2, 2))}", f"Pendente\n{fmt_moeda(round(a1 + a2, 2))}"])
        self.assertLess(paragrafos_.index("Em números"), next(n for n, p in enumerate(paragrafos_) if p.startswith("Histórico anterior ao sistema")))

    def test_sem_atraso_o_quadro_diz_nenhuma(self):
        ids = self._dados()
        paragrafos_ = paragrafos(self._gerado(ids, contratos=[ids["c1"]], relatorios=[], antigos=[]).bytes)
        i = paragrafos_.index("Em números")
        self.assertEqual(paragrafos_[i + 3], "Devolução em atraso\nNenhuma")

    def test_so_com_material_antigo_o_quadro_mostra_os_contadores_e_nao_o_dinheiro(self):
        ids = self._dados()
        paragrafos_ = paragrafos(self._gerado(ids, contratos=[ids["antigo"]], relatorios=[], antigos=[ids["solto"]]).bytes)
        i = paragrafos_.index("Em números")
        self.assertEqual(paragrafos_[i + 1], "Contratos\n1 contrato e 1 relatório")
        self.assertEqual(paragrafos_[i + 3], "Valores\nSem valor registrado")
        self.assertNotIn("Valor dos contratos", "\n".join(paragrafos_[i:i + 8]))
        self.assertNotIn("Resumo geral\nSoma", "\n".join(paragrafos_))

    def test_a_posicao_e_a_referencia_estao_no_documento_e_a_referencia_e_a_do_registro(self):
        ids = self._dados()
        with self.assertLogs("locacao", level="WARNING") as registro:
            texto = texto_do_docx(self._gerado(ids).bytes)
        self.assertRegex(texto, r"Posição em\n\d{2}/\d{2}/\d{4} às \d{2}:\d{2}")
        referencia = re.search(r"Referência\n(RL-\d+-\d{12})", texto).group(1)
        self.assertTrue(referencia.startswith(f"RL-{ids['cliente']}-"))
        self.assertTrue(any(f"referência {referencia}," in m for m in registro.output), registro.output)

    def test_a_referencia_e_o_cliente_mais_o_minuto(self):
        from app import resumo_locacao
        self.assertEqual(resumo_locacao.referencia_do_resumo(1669, datetime(2026, 11, 2, 14, 5)), "RL-1669-202611021405")

    def test_contratos_antigos_vao_numa_tabela_so_com_a_obra_e_nao_um_bloco_cada(self):
        ids = self._dados()
        cliente = self._cliente_completo("Cliente Com Muito Historico")
        antigos = [self._contrato_antigo(cliente, f"Contrato {n:04d}", f"2019-{1 + n % 12:02d}-10", itens=(("Cavaletes", 2, None), ("Rodízios giratórios", 1, None))) for n in range(1, 41)]
        r = self._documento(cliente, contratos=antigos)
        self.assertEqual(r.status, 200, r.msg)
        paragrafos_ = paragrafos(r.bytes)
        self.assertEqual([p for p in paragrafos_ if re.match(r"Contrato \d+ — ", p)], [], "nenhum contrato antigo ganha título de bloco")
        self.assertIn("Histórico anterior ao sistema", paragrafos_)
        self.assertEqual(sum(1 for p in paragrafos_ if p.startswith("2 × Cavaletes, 1 × Rodízios giratórios")), 40)
        self.assertIn("2 × Cavaletes, 1 × Rodízios giratórios\nObra: Rua do Comércio, 120, Centro, Campinas", paragrafos_)
        self.assertLess(len(paragrafos_), 40 * 5 + 40, "o histórico cabe numa tabela só (4 colunas por linha), não em 40 blocos")

    def test_o_historico_antigo_vem_antes_dos_contratos_do_sistema_com_o_titulo_de_cada_parte(self):
        texto = texto_do_docx(self._gerado().bytes)
        self.assertLess(texto.index("Histórico anterior ao sistema"), texto.index("Contratos do sistema"))
        self.assertLess(texto.index("Contratos do sistema"), texto.index("Contrato R-1001 —"))
        self.assertLess(texto.index("Contrato R-1002 —"), texto.index("Resumo geral"))
        sem_historico = texto_do_docx(self._gerado(contratos=[self._dados()["c2"]], relatorios=[], antigos=[]).bytes)
        self.assertNotIn("Histórico anterior ao sistema", sem_historico)
        self.assertNotIn("Contratos do sistema", sem_historico)

    def test_a_soma_final_resume_os_antigos_numa_linha_so(self):
        paragrafos_ = paragrafos(self._gerado().bytes)
        i = paragrafos_.index("Resumo geral")
        final = paragrafos_[i:]
        self.assertIn("Histórico anterior ao sistema: 1 contrato, sem valor registrado", final)
        self.assertNotIn("Contrato 90866", "\n".join(final), "o contrato antigo não vira linha própria na soma")

    def test_a_tabela_de_itens_tem_preco_e_valor_contratado_e_a_de_relatorios_valor_cobrado(self):
        texto = texto_do_docx(self._gerado().bytes)
        titulos = paragrafos(self._gerado().bytes)                         # (a frase "Valor cobrado pelos dias..." também tem o texto: aqui vale o título da coluna, sozinho)
        for titulo in ("Preço", "Valor contratado", "Valor cobrado"):
            self.assertIn(titulo, titulos)
        self.assertIn("R$ 28,50 por peça/dia", texto)                    # o cavalete do contrato 1: taxa por peça e por dia, na quinzena
        self.assertIn("R$ 270,00 por semana", texto)                      # a roçadeira: pacote da semana
        self.assertIn("R$ 60,00 por peça/dia", texto)                     # o cavalete do contrato 2, no mês

    def test_item_em_cortesia_diz_cortesia_no_preco(self):
        ids = self._dados()
        gratis = self._equipamento("Barra Diagonal Teste", tipo="pacote_periodo", diaria=0.0, semana=0.0, quinzena=0.0, mes=0.0)
        r, loc = self._gerar(ids["cliente"], [(ids["cavalete"], 2, "semana"), (gratis, 4, "semana")], numero="R-1005", inicio="2026-11-01T08:00", termino="2026-11-08T08:00")
        self.assertIsNotNone(loc, r.msg)
        paragrafos_ = paragrafos(self._gerado(ids, contratos=[loc], relatorios=[], antigos=[]).bytes)
        i = paragrafos_.index("Barra Diagonal Teste")
        self.assertEqual(paragrafos_[i + 1:i + 5], ["4", "semana", "cortesia", "R$ 0,00"])

    def test_com_a_caixa_marcada_o_documento_leva_a_frase_e_a_ciencia_e_sem_ela_nao(self):
        ids = self._dados()
        com = paragrafos(self._gerado(ids, para_o_cliente="1").bytes)
        sem = "\n".join(paragrafos(self._gerado(ids).bytes))
        self.assertIn("Informações importantes", com)
        self.assertTrue(any(p.startswith("Este resumo é informativo e não substitui os contratos e relatórios assinados.") for p in com))
        self.assertIn("Ciência do cliente", com)
        self.assertIn("Ciente das informações deste resumo.", com)
        self.assertIn("Data: ____ / ____ / ________", com)
        self.assertIn("Construtora Teste & Filhos <Ltda>: nome e assinatura", com)
        self.assertGreater(com.index("Ciência do cliente"), com.index("Resumo geral"))               # o fecho vem depois da soma
        for texto in ("Informações importantes", "Ciência do cliente", "Ciente das informações", "Data: ____", "nome e assinatura"):
            self.assertNotIn(texto, sem)

    def test_a_frase_informativa_leva_o_telefone_da_empresa_quando_ha(self):
        self._sql("INSERT INTO config (chave, valor) VALUES ('empresa_telefone', '19912345678') ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor")
        try:
            com = paragrafos(self._gerado(para_o_cliente="1").bytes)
        finally:
            self._sql("DELETE FROM config WHERE chave='empresa_telefone'")
        frase = next(p for p in com if p.startswith("Este resumo é informativo"))
        self.assertTrue(frase.endswith("Dúvidas: (19) 91234-5678."), frase)

    def test_o_documento_nao_leva_logotipo_nem_imagem_nenhuma(self):
        """O dono pediu para tirar a logo do documento (02/11/2026): o cabeçalho é só texto."""
        r = self._gerado()
        arquivos = zipfile.ZipFile(io.BytesIO(r.bytes)).namelist()
        self.assertEqual([a for a in arquivos if a.startswith("word/media") or a.endswith(".png")], [])
        self.assertNotIn("drawing", partes_do_docx(r.bytes)["word/header1.xml"])
        self.assertIn("Sistema de Locação", partes_do_docx(r.bytes)["word/header1.xml"])

    def test_contrato_em_atraso_tem_o_aviso_com_os_dias_e_o_que_voltou_no_prazo_nao_tem(self):
        ids = self._dados()
        dias = (date.today() - date(2026, 10, 31)).days
        ps = paragrafos(self._gerado(ids, contratos=[ids["c2"]], relatorios=[], antigos=[]).bytes)
        self.assertIn(f"DEVOLUÇÃO EM ATRASO: {plural(dias, 'dia', 'dias')} (o prazo era 31/10/2026)", ps)
        self.assertLess(ps.index("Contrato R-1002 — Pendente de devolução"), ps.index(f"DEVOLUÇÃO EM ATRASO: {plural(dias, 'dia', 'dias')} (o prazo era 31/10/2026)"))
        self.assertNotIn("DEVOLUÇÃO EM ATRASO", texto_do_docx(self._gerado(ids, contratos=[ids["c1"]], relatorios=[], antigos=[]).bytes))

    def test_o_cabecalho_da_empresa_aparece_quando_esta_cadastrada(self):
        for chave, valor in (("empresa_nome", "Empresa de Teste Ltda"), ("empresa_cnpj", "11.222.333/0001-81"), ("empresa_endereco", "Rua B, 20"), ("empresa_telefone", "(19) 91234-5678")):
            self._sql("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", chave, valor)
        try:
            r = self._gerado()
            partes = partes_do_docx(r.bytes)
            self.assertIn("Empresa de Teste Ltda", partes["word/header1.xml"])
            self.assertIn("Empresa de Teste Ltda · CNPJ 11.222.333/0001-81 · Rua B, 20 · (19) 91234-5678", texto_do_docx(r.bytes))
        finally:
            self._sql("DELETE FROM config WHERE chave LIKE 'empresa_%'")

    def test_o_rodape_diz_quem_gerou_e_quando(self):
        partes = partes_do_docx(self._gerado().bytes)
        self.assertRegex(partes["word/footer1.xml"], r"Emitido em \d{2}/\d{2}/\d{4} às \d{2}:\d{2} por admin")

    def test_nao_leva_observacoes_internas_nem_restricao_do_cliente(self):
        ids = self._dados()
        self._sql("UPDATE locacoes SET observacoes='anotacao interna sigilosa' WHERE id=?", ids["c1"])
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='motivo sigiloso da restricao' WHERE id=?", ids["cliente"])
        try:
            texto = texto_do_docx(self._gerado(ids).bytes)
        finally:
            self._sql("UPDATE clientes SET restricao=0, restricao_motivo=NULL WHERE id=?", ids["cliente"])
        self.assertNotIn("anotacao interna sigilosa", texto)
        self.assertNotIn("motivo sigiloso", texto)

    def test_contrato_com_acessorio_mostra_o_acessorio_e_o_valor_dele_entre_os_ajustes(self):
        ids = self._dados()
        broca = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status) VALUES ('Broca Teste Resumo', 'Acessórios', 'venda', 'peça', 18.0, 'disponivel') RETURNING id")[0][0]
        r, loc = self._gerar(ids["cliente"], [(ids["cavalete"], 3, "semana")], numero="R-1003", inicio="2026-11-01T08:00", termino="2026-11-08T08:00",
                             acessorio_id=[broca], acessorio_qtd=[2])
        self.assertIsNotNone(loc, r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_acessorios WHERE locacao_id=?", loc), 1)
        texto = texto_do_docx(self._gerado(ids, contratos=[loc], relatorios=[], antigos=[]).bytes)
        self.assertIn("Contrato R-1003", texto)
        self.assertIn("Broca Teste Resumo", texto)
        self.assertIn("Acessório (preço único)", texto)
        ps = paragrafos(self._gerado(ids, contratos=[loc], relatorios=[], antigos=[]).bytes)
        i = ps.index("Acessórios")
        self.assertEqual(ps[i:i + 2], ["Acessórios", "+ R$ 36,00"])

    def test_nome_de_cliente_com_caracteres_estranhos_nao_quebra_o_arquivo(self):
        estranho = self._cliente_completo('Ação & "Cia" <b>Ltda</b> \x0b 日本 😀')
        self._contrato_antigo(estranho, "Contrato 1", "2021-01-01")
        r = self._documento(estranho, contratos=[self._um("SELECT id FROM locacoes WHERE cliente_id=?", estranho)])
        self.assertEqual(r.status, 200)
        for xml in partes_do_docx(r.bytes).values():
            ElementTree.fromstring(xml)
        self.assertIn('Ação & "Cia" <b>Ltda</b>', texto_do_docx(r.bytes))
        self.assertRegex(r.cabecalhos["content-disposition"], r'filename="resumo_de_locacao_acao_cia_b_ltda_b_[a-z0-9_]*\d{4}-\d{2}-\d{2}\.docx"')


def numero_de(texto):
    """O número de um texto como "− R$ 1.234,50": -1234.5 (o sinal vale)."""
    return (-1 if "−" in texto else 1) * float(re.sub(r"[^\d,]", "", texto).replace(",", "."))


class TestCoberturaDosValores(Servidor):
    """Pacote 2: o documento mostra tudo o que mexe no valor do contrato e tudo o que cada tipo de relatório diz: desconto, acréscimo, frete, acessórios, renovação, remessa, troca, assistência
    técnica, valor combinado à mão, equipamento não devolvido, dinheiro devolvido ao cliente e relatórios que ficaram de fora."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        cavalete = self._equipamento("Cavalete Tubular")
        roçadeira = self._equipamento("Roçadeira Elétrica", tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)
        compressor = self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        broca = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status) VALUES ('Broca Teste', 'Acessórios', 'venda', 'peça', 20.0, 'disponivel') RETURNING id")[0][0]
        cli = self._cliente_completo("Cliente da Cobertura")
        r, x1 = self._gerar(cli, [(cavalete, 10, "semana"), (roçadeira, 1, "semana")], numero="X-1", inicio="2026-09-01T08:00", termino="2026-09-08T08:00",
                            desconto="50", acrescimo="30", frete="40", acessorio_id=[broca], acessorio_qtd=[2])
        self.assertIsNotNone(x1, r.msg)
        i_cavalete, i_roçadeira = self._itens(x1)
        for resposta in (
            self._relatorio(x1, "remessa", "REL-A", "2026-09-03T09:00", mov=[], novo_equipamento_id=[compressor], nova_quantidade=["1"], novo_periodo=["semana"], novo_numero_controle=[""]),
            self._relatorio(x1, "remessa", "REL-B", "2026-09-03T10:00", mov=[], acessorio_id=[broca], acessorio_qtd=[3]),
            self._relatorio(x1, "troca_parcial", "REL-C", "2026-09-04T10:00", mov=[(i_roçadeira, 1, "", compressor)], motivo="Motor com barulho", patrimonio_retirado=["B-01"], patrimonio_novo=["C-07"]),
            self._relatorio(x1, "assistencia_tecnica", "REL-D", "2026-09-05T08:00", mov=[(i_cavalete, 2, "")], causa_provavel="Rolamento gasto", servico_realizado="Troca do rolamento",
                            pecas_utilizadas="2 rolamentos", resultado="Funcionando"),
            self._relatorio(x1, "devolucao_parcial", "REL-E", "2026-09-07T08:00", mov=[(i_cavalete, 4, "")], valor_manual="100", valor_pago="60"),
        ):
            self.assertEqual(resposta.tipo, "success", resposta.msg)
        inicio_x2 = (datetime.now() + timedelta(days=20)).replace(hour=8, minute=0, second=0, microsecond=0)          # relativo a hoje: o contrato nunca fica em atraso com o passar do tempo
        r, x2 = self._gerar(cli, [(cavalete, 10, "semana")], numero="X-2", inicio=inicio_x2.strftime("%Y-%m-%dT%H:%M"), termino=(inicio_x2 + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M"), frete="20")
        self.assertEqual(self._pedido("POST", f"/locacoes/{x2}/renovar", {"periodo": "semana", "vezes": 1}).tipo, "success")
        cls_ids_fim_x2 = (inicio_x2 + timedelta(days=14)).strftime("%d/%m/%Y")
        r, x3 = self._gerar(cli, [(cavalete, 10, "semana")], numero="X-3", inicio="2026-09-01T08:00", termino="2026-09-08T08:00", frete="20")
        self.assertEqual(self._pedido("POST", f"/locacoes/{x3}/nao-devolvido", {}).tipo, "success")
        relatorios = [x[0] for x in self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id", x1)]
        self.ids.update({"cli": cli, "x1": x1, "x2": x2, "x3": x3, "rels": relatorios, "fim_x2": cls_ids_fim_x2})
        return self.ids

    def _bloco(self, numero, **escolha):
        """Os parágrafos do contrato `numero` no documento (do título até o título do próximo)."""
        ids = self._dados()
        escolha.setdefault("contratos", [ids["x1"], ids["x2"], ids["x3"]])
        escolha.setdefault("relatorios", ids["rels"])
        r = self._documento(ids["cli"], antigos=[], **escolha)
        self.assertEqual(r.status, 200, r.msg)
        ps = paragrafos(r.bytes)
        inicio = next(n for n, p in enumerate(ps) if p.startswith(f"Contrato {numero} — "))
        fim = next((n for n in range(inicio + 1, len(ps)) if re.match(r"Contrato \S+ — ", ps[n]) or ps[n] == "Resumo geral"), len(ps))
        return ps[inicio:fim]

    def _linhas_da_conta(self, bloco):
        """[(texto, valor)] da conta do contrato (de "Itens do contrato" até "Valor combinado")."""
        i = bloco.index("Itens do contrato")
        j = bloco.index("Valor combinado", i)
        corpo = bloco[i:j + 2]
        return [(corpo[n], corpo[n + 1]) for n in range(0, len(corpo), 2)]

    def test_a_conta_do_contrato_tem_cada_linha_com_sinal_e_fecha_no_valor_combinado(self):
        ids = self._dados()
        linhas = self._linhas_da_conta(self._bloco("X-1"))
        subtotal = self._um("SELECT SUM(valor_calculado) FROM locacao_itens WHERE locacao_id=?", ids["x1"])
        total = self._um("SELECT valor_total FROM locacoes WHERE id=?", ids["x1"])
        self.assertEqual(linhas, [("Itens do contrato", fmt_moeda(subtotal)), ("Desconto", "− R$ 50,00"), ("Acréscimo", "+ R$ 30,00"), ("Frete", "+ R$ 40,00"), ("Acessórios", "+ R$ 100,00"),
                                  ("Valor combinado", fmt_moeda(total))])
        self.assertAlmostEqual(sum(numero_de(v) for _t, v in linhas[:-1]), numero_de(linhas[-1][1]), places=2)         # a conta fecha

    def test_a_renovacao_entra_na_conta_e_a_conta_fecha(self):
        ids = self._dados()
        linhas = self._linhas_da_conta(self._bloco("X-2"))
        self.assertIn((f"Renovação por 1 semana, até {ids['fim_x2']}", "+ R$ 350,00"), linhas)
        self.assertEqual(linhas[-1], ("Valor combinado", fmt_moeda(self._um("SELECT valor_total FROM locacoes WHERE id=?", ids["x2"]))))
        self.assertAlmostEqual(sum(numero_de(v) for _t, v in linhas[:-1]), numero_de(linhas[-1][1]), places=2)

    def test_contrato_sem_ajuste_nenhum_nao_ganha_a_tabela_da_conta(self):
        outro = self._cliente_completo("Cliente Sem Ajuste")           # (o cliente do contrato "não devolvido" fica com restrição e não aluga mais)
        simples_eq = self._equipamento("Cavalete Simples")
        r, simples = self._gerar(outro, [(simples_eq, 3, "semana")], numero="X-9", inicio="2026-11-01T08:00", termino="2026-11-08T08:00")
        self.assertIsNotNone(simples, r.msg)
        ps = paragrafos(self._documento(outro, contratos=[simples]).bytes)
        self.assertNotIn("Valor combinado", ps)
        self.assertNotIn("Itens do contrato", ps)

    def test_remessa_so_de_acessorio_mostra_o_acessorio_e_nao_diz_que_esta_vazia(self):
        bloco = self._bloco("X-1")
        i = bloco.index("REL-B")
        self.assertEqual(bloco[i + 1], "Remessa")
        self.assertIn("3 × Broca Teste (acessório)", bloco[i:i + 6])
        self.assertNotIn("sem itens registrados", bloco)

    def test_remessa_diz_que_so_e_cobrada_na_devolucao_na_linha_do_relatorio_e_no_item(self):
        bloco = self._bloco("X-1")
        self.assertEqual(bloco.count("na devolução"), 3)                  # REL-A, REL-B e o compressor que veio na remessa
        i = bloco.index("Compressor de Ar")
        self.assertEqual(bloco[i + 1:i + 5], ["1", "semana", "R$ 230,00 por semana", "na devolução"])

    def test_troca_mostra_motivo_e_patrimonios_e_o_item_que_entrou_no_lugar_nao_tem_valor_proprio(self):
        bloco = self._bloco("X-1")
        i = bloco.index("REL-C")
        celula = bloco[i + 3]
        self.assertIn("1 × Roçadeira Elétrica (substituído por 1 × Compressor de Ar)", celula)
        self.assertIn("Motivo: Motor com barulho", celula)
        self.assertIn("Patrimônio: B-01 → C-07", celula)
        j = bloco.index("Compressor de Ar  (controle C-07)")
        self.assertEqual(bloco[j + 4], "—")

    def test_assistencia_tecnica_mostra_causa_servico_pecas_e_resultado(self):
        bloco = self._bloco("X-1")
        celula = bloco[bloco.index("REL-D") + 3]
        for linha in ("2 × Cavalete Tubular", "Causa provável: Rolamento gasto", "Serviço realizado: Troca do rolamento", "Peças utilizadas: 2 rolamentos", "Resultado: Funcionando"):
            self.assertIn(linha, celula)

    def test_valor_combinado_a_mao_vem_marcado_e_o_calculado_nao(self):
        bloco = self._bloco("X-1")
        celula = bloco[bloco.index("REL-E") + 4]
        self.assertEqual(celula, "R$ 100,00\nvalor combinado à mão")
        self.assertEqual(sum(1 for p in bloco if "valor combinado à mão" in p), 1)

    def test_equipamento_nao_devolvido_explica_de_onde_vem_a_cobranca(self):
        ids = self._dados()
        bloco = self._bloco("X-3")
        valor = self._conta(ids["x3"])[0]
        self.assertTrue(any(p.startswith(f"Equipamento não devolvido: cobrado pelos dias até a marcação do contrato, {fmt_moeda(valor)} no total") for p in bloco), bloco)
        self.assertNotIn("Equipamento não devolvido", "\n".join(self._bloco("X-1")))

    def test_relatorios_que_ficaram_de_fora_sao_avisados_e_o_valor_continua_o_do_contrato(self):
        ids = self._dados()
        rel_e = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? AND numero='REL-E'", ids["x1"])
        bloco = self._bloco("X-1", relatorios=[rel_e])
        self.assertIn("4 relatórios deste contrato não foram marcados para este documento; o valor do contrato inclui todos.", bloco)
        self.assertEqual(self._linhas_da_conta(bloco)[-1], ("Valor combinado", fmt_moeda(self._um("SELECT valor_total FROM locacoes WHERE id=?", ids["x1"]))))
        tudo = "\n".join(self._bloco("X-1"))
        self.assertNotIn("não foi marcado", tudo)
        self.assertNotIn("não foram marcados", tudo)
        um_fora = "\n".join(self._bloco("X-1", relatorios=ids["rels"][1:]))
        self.assertIn("1 relatório deste contrato não foi marcado para este documento; o valor do contrato inclui ele.", um_fora)

    def test_dinheiro_devolvido_ao_cliente_aparece_embaixo_do_quadro(self):
        ids = self._dados()
        self._sql("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, locacao_id) VALUES ('saida', 25, '2026-09-10', 'Devolução ao cliente', 'teste', ?)", ids["x1"])
        try:
            bloco = self._bloco("X-1")
        finally:
            self._sql("DELETE FROM movimentacoes WHERE locacao_id=? AND categoria='Devolução ao cliente'", ids["x1"])
        self.assertIn("Dinheiro devolvido ao cliente: R$ 25,00 (já descontado do pago).", bloco)
        self.assertNotIn("Dinheiro devolvido ao cliente", "\n".join(self._bloco("X-1")))

    def test_contrato_nao_devolvido_tambem_tem_o_aviso_de_atraso(self):
        dias = (date.today() - date(2026, 9, 8)).days
        self.assertIn(f"DEVOLUÇÃO EM ATRASO: {plural(dias, 'dia', 'dias')} (o prazo era 08/09/2026)", self._bloco("X-3"))
        self.assertNotIn("DEVOLUÇÃO EM ATRASO", "\n".join(self._bloco("X-2")))                         # começa daqui a 20 dias e a renovação ainda soma uma semana

    def test_aviso_de_atraso_do_devolvido_parcial_so_vale_depois_do_prazo(self):
        from datetime import datetime as relogio
        from app import resumo_locacao
        base = {"situacao_chave": "devolvido_parcial", "previsto": "2026-11-05 08:00"}
        agora = relogio(2026, 11, 2, 14, 30)
        self.assertFalse(resumo_locacao._em_atraso(base, agora))
        self.assertTrue(resumo_locacao._em_atraso(dict(base, previsto="2026-11-01 08:00"), agora))
        self.assertFalse(resumo_locacao._em_atraso(dict(base, situacao_chave="encerrado", previsto="2026-01-01 08:00"), agora))

    def test_pago_a_mais_a_devolver_aparece(self):
        from app import resumo_locacao
        from app.documento_word import Documento
        bloco = {"numero": "0042", "situacao": "Devolvido", "inicio": "2026-09-01 08:00", "previsto": "2026-09-16 08:00", "devolvido": "2026-09-10 08:00", "pagamento": "Pago", "entrega": "", "obra": "",
                 "itens": [{"nome": "Cavalete Tubular", "quantidade": 1, "periodo": "quinzena", "preco": None, "valor": 10.0, "bruto": 10.0, "origem": None, "controle": None}], "acessorios": [],
                 "composicao": ([("Itens do contrato", "R$ 10,00")], "R$ 10,00"), "valor": 6.0, "valor_assinado": 10.0, "pago": 10.0, "pendente": 0.0, "devolvido_ao_cliente": 0, "pago_a_mais": 4.0,
                 "nao_devolvido": None, "nao_devolvido_com_extras": False, "relatorios": [], "relatorios_fora": 0}
        doc = Documento("t")
        resumo_locacao._valores_do_contrato(doc, bloco)
        self.assertIn("Pago a mais, a devolver ao cliente: R$ 4,00.", paragrafos(doc.para_bytes()))


class TestPrecisaoEPolimento(Servidor):
    """Pacote 4, revisão profissional: o pendente de um contrato em atraso diz quanto seria com o equipamento devolvido hoje (a conta da prévia do relatório), os registros antigos com pagamento
    por fazer são contados e marcados, o texto do documento não fala em "planilha", os telefones têm limite e o nome comprido não quebra o cabeçalho."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        cavalete = self._equipamento("Cavalete Tubular", tipo="por_peca_dia", diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)
        cli = self._cliente_completo("Cliente da Precisão")
        r, atrasado = self._gerar(cli, [(cavalete, 10, "semana")], numero="P-1", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertIsNotNone(atrasado, r.msg)
        r, devolvido = self._gerar(cli, [(cavalete, 5, "semana")], numero="P-2", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertIsNotNone(devolvido, r.msg)
        self.assertEqual(self._relatorio(devolvido, "devolucao_total", "REL-P2", "2026-09-08T08:00", mov=[(self._itens(devolvido)[0], 5, "")]).tipo, "success")
        r, no_prazo = self._gerar(cli, [(cavalete, 3, "semana")], numero="P-3", inicio="2026-11-01T08:00", termino="2030-01-01T08:00")
        self.assertIsNotNone(no_prazo, r.msg)
        antigo = self._cliente_completo("Cliente Só Com Registros Antigos")
        for n, status in enumerate(("pago", "pendente", "nao_recebido", "parcial", "cortesia", "nao_aplicavel"), 1):
            self._contrato_antigo(antigo, f"Contrato {n}", f"2020-0{n}-10", pago=status)
        self._contrato_antigo(antigo, "Relatórios 10/11", "2021-01-10", tipo="relatorio", pago="pendente")
        self._contrato_antigo(antigo, "Relatórios 12/13", "2021-02-10", tipo="relatorio", pago="pago")
        quitado = self._cliente_completo("Cliente Antigo Quitado")
        self._contrato_antigo(quitado, "Contrato 77", "2020-05-10", pago="pago")
        self.ids.update({"cli": cli, "atrasado": atrasado, "devolvido": devolvido, "no_prazo": no_prazo, "cavalete": cavalete, "antigo": antigo, "quitado": quitado})
        return self.ids

    def _todos_de(self, cliente, tipo="contrato"):
        return [x[0] for x in self._sql("SELECT id FROM locacoes WHERE cliente_id=? AND " + ("tipo_documento='relatorio'" if tipo == "relatorio" else "tipo_documento<>'relatorio'"), cliente)]

    # ---- 1. o valor se devolvido hoje
    def _previa(self, loc, itens=None):
        """A prévia do relatório de devolução total de hoje, como a tela do relatório pede (JSON: valor e em_aberto). `itens` = [(item, quantidade que falta)]; sem ele, os itens inteiros."""
        import json
        itens = itens or self._sql("SELECT id, quantidade FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)
        consulta = "&".join(f"locacao_item_id={i}&quantidade={q}&periodo=" for i, q in itens)
        r = self._pedido("GET", f"/locacoes/{loc}/relatorio/simular?tipo=devolucao_total&data_hora={datetime.now().strftime('%Y-%m-%dT%H:%M')}&{consulta}")
        return json.loads(r.corpo)

    def test_contrato_em_atraso_diz_o_valor_e_o_pendente_se_o_equipamento_voltar_hoje_e_bate_com_a_previa_do_relatorio(self):
        ids = self._dados()
        previa = self._previa(ids["atrasado"])
        valor, pago, pendente = self._conta(ids["atrasado"])
        self.assertGreater(previa["valor"], valor, "o contrato está atrasado: voltar hoje custa mais que o combinado")
        ps = paragrafos(self._documento(ids["cli"], contratos=[ids["atrasado"]]).bytes)
        esperado = (f"Se o equipamento voltar hoje: valor {fmt_moeda(previa['valor'])}; pendente {fmt_moeda(previa['em_aberto'])} "
                    f"({fmt_moeda(round(previa['valor'] - valor, 2))} a mais que o combinado, pelos dias de atraso)")
        self.assertIn(esperado, "\n".join(ps))

    def test_contrato_devolvido_em_parte_e_em_atraso_soma_o_que_os_relatorios_ja_cobraram(self):
        ids = self._dados()
        compressor = self._equipamento("Compressor Teste Parcial", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        r, loc = self._gerar(ids["cli"], [(ids["cavalete"], 10, "semana"), (compressor, 1, "semana")], numero="P-4", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertIsNotNone(loc, r.msg)
        i_cavalete, i_compressor = self._itens(loc)
        self.assertEqual(self._relatorio(loc, "devolucao_parcial", "REL-P4", "2026-09-05T08:00", mov=[(i_cavalete, 4, "")]).tipo, "success")
        previa = self._previa(loc, [(i_cavalete, 6), (i_compressor, 1)])                       # o que ainda está fora
        realizado = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE relatorio_id IN (SELECT id FROM relatorios_devolucao WHERE locacao_id=?)", loc)
        self.assertGreater(realizado, 0)
        rel = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        texto = texto_do_docx(self._documento(ids["cli"], contratos=[loc], relatorios=[rel]).bytes)
        self.assertIn(f"Se o equipamento voltar hoje: valor {fmt_moeda(round(realizado + previa['valor'], 2))}; pendente {fmt_moeda(previa['em_aberto'])}", texto)

    def test_contrato_no_prazo_ou_ja_devolvido_nao_tem_o_valor_de_hoje(self):
        ids = self._dados()
        for chave in ("devolvido", "no_prazo"):
            texto = texto_do_docx(self._documento(ids["cli"], contratos=[ids[chave]]).bytes)
            self.assertNotIn("Se o equipamento voltar hoje", texto, chave)
            self.assertNotIn("Com o equipamento em atraso devolvido hoje", texto, chave)

    def test_o_quadro_diz_quanto_seria_o_pendente_com_o_atraso_devolvido_hoje(self):
        ids = self._dados()
        previa = self._previa(ids["atrasado"])
        valor, pago, pendente = self._conta(ids["atrasado"])
        pendente_do_outro = self._conta(ids["devolvido"])[2]                          # o contrato já devolvido entra na soma com o pendente de sempre
        ps = paragrafos(self._documento(ids["cli"], contratos=[ids["atrasado"], ids["devolvido"]]).bytes)
        esperado = (f"Com o equipamento em atraso devolvido hoje, o pendente seria {fmt_moeda(round(previa['em_aberto'] + pendente_do_outro, 2))} "
                    f"({fmt_moeda(round(previa['em_aberto'] - pendente, 2))} a mais que o combinado, pelos dias de atraso).")
        self.assertIn(esperado, ps)

    # ---- 2. os registros antigos com pagamento por fazer
    def test_o_quadro_conta_os_registros_antigos_com_pagamento_por_fazer(self):
        ids = self._dados()
        ps = paragrafos(self._documento(ids["antigo"], contratos=self._todos_de(ids["antigo"]), antigos=self._todos_de(ids["antigo"], "relatorio")).bytes)
        self.assertIn("Pagamento pendente nos registros antigos\n3 contratos e 1 relatório (sem valor registrado)", ps)           # pendente, não recebido e parcial; cortesia e não aplicável não contam
        self.assertTrue(any(p.startswith("Registros anteriores ao sistema atual") and p.endswith("Pagamento em negrito: pendente, parcial ou não recebido.") for p in ps))

    def test_sem_pagamento_por_fazer_nao_ha_faixa_nem_legenda(self):
        ids = self._dados()
        ps = paragrafos(self._documento(ids["quitado"], contratos=self._todos_de(ids["quitado"])).bytes)
        self.assertNotIn("Pagamento pendente nos registros antigos", "\n".join(ps))
        self.assertFalse(any("Pagamento em negrito" in p for p in ps))

    def test_so_relatorios_antigos_pendentes_tambem_sao_contados(self):
        ids = self._dados()
        ps = paragrafos(self._documento(ids["antigo"], contratos=[], antigos=self._todos_de(ids["antigo"], "relatorio")).bytes)
        self.assertIn("Pagamento pendente nos registros antigos\n1 relatório (sem valor registrado)", ps)

    def test_o_pagamento_por_fazer_vai_em_negrito_e_o_pago_nao(self):
        ids = self._dados()
        r = self._documento(ids["antigo"], contratos=self._todos_de(ids["antigo"]), antigos=self._todos_de(ids["antigo"], "relatorio"))
        raiz = ElementTree.fromstring(partes_do_docx(r.bytes)["word/document.xml"])
        negrito = {}
        for run in raiz.iter(W + "r"):
            texto = "".join(t.text or "" for t in run.iter(W + "t"))
            if texto in ("Pendente", "Não recebido", "Parcial", "Pago", "Cortesia", "Não aplicável"):
                negrito.setdefault(texto, set()).add(run.find(W + "rPr") is not None and run.find(W + "rPr").find(W + "b") is not None)
        self.assertEqual({k: v for k, v in negrito.items()}, {"Pendente": {True}, "Não recebido": {True}, "Parcial": {True}, "Pago": {False}, "Cortesia": {False}, "Não aplicável": {False}})

    # ---- 3. o texto do documento não fala da planilha
    def test_o_documento_nao_menciona_a_planilha_nem_na_versao_para_o_cliente(self):
        ids = self._dados()
        for escolha in ({"contratos": self._todos_de(ids["antigo"]), "antigos": self._todos_de(ids["antigo"], "relatorio")}, {"contratos": [ids["atrasado"]]}):
            for extra in ({}, {"para_o_cliente": "1"}):
                texto = texto_do_docx(self._documento(ids["antigo"] if "antigos" in escolha else ids["cli"], **escolha, **extra).bytes)
                self.assertNotIn("planilha", texto.lower())

    # ---- 6 e 7. telefones e cabeçalho
    def test_telefones_aparecem_ate_tres_e_o_resto_vira_mais_n(self):
        ids = self._dados()
        muitos = self._cliente_completo("Cliente Com Muitos Telefones")
        self._contrato_antigo(muitos, "Contrato 1", "2020-01-10")
        for n in range(1, 9):
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", muitos, f"(19) 9000{n}-000{n}")
        ps = paragrafos(self._documento(muitos, contratos=self._todos_de(muitos)).bytes)
        self.assertIn("(19) 90001-0001, (19) 90002-0002, (19) 90003-0003 (+5)", ps)
        tres = self._cliente_completo("Cliente Com Tres Telefones", telefone="(19) 91111-1111")
        self._contrato_antigo(tres, "Contrato 1", "2020-01-10")
        self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 92222-2222'), (?, '(19) 93333-3333')", tres, tres)
        ps = paragrafos(self._documento(tres, contratos=self._todos_de(tres)).bytes)
        self.assertIn("(19) 91111-1111, (19) 92222-2222, (19) 93333-3333", ps)

    def test_nome_muito_comprido_e_cortado_no_cabecalho_e_fica_inteiro_no_corpo(self):
        longo = "Oficina Exemplo (Reparos e Reformas Exemplo Ltda) (Maria Aparecida Souza) Construções, Reformas e Serviços de Engenharia"
        cliente = self._cliente_completo(longo)
        self._contrato_antigo(cliente, "Contrato 1", "2020-01-10")
        r = self._documento(cliente, contratos=self._todos_de(cliente))
        partes = partes_do_docx(r.bytes)
        cabecalho = ElementTree.fromstring(partes["word/header1.xml"])
        texto = "".join(t.text or "" for t in cabecalho.iter(W + "t"))
        self.assertIn("Resumo de Locação — " + longo[:54] + "…", texto)
        self.assertNotIn(longo, texto)
        self.assertIn(longo, paragrafos(r.bytes))
        curto = "\n".join(paragrafos(self._documento(self._dados()["quitado"], contratos=self._todos_de(self._dados()["quitado"])).bytes))
        self.assertNotIn("…", curto)

    def test_a_funcao_dos_telefones_nao_corta_ate_o_limite(self):
        from app import resumo_locacao
        self.assertEqual(resumo_locacao._telefones([]), "")
        self.assertEqual(resumo_locacao._telefones(["a", "b", "c"]), "a, b, c")
        self.assertEqual(resumo_locacao._telefones(["a", "b", "c", "d"]), "a, b, c (+1)")


if __name__ == "__main__":
    unittest.main()
