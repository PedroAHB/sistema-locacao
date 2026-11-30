"""Gera arquivos do Word (.docx) sem nenhuma biblioteca de fora. Um .docx é um ZIP com alguns arquivos XML; este módulo escreve só o que o sistema precisa: títulos, parágrafos, tabelas (com cabeçalho
repetido em cada página), cabeçalho e rodapé com "Página x de y". Papel A4 em pé, margens de 2 cm, fonte Calibri.

Regras que mantêm o arquivo abrindo em qualquer Word e no LibreOffice:
- todo texto digitado entra ESCAPADO (&, <, >) e sem os caracteres de controle que o XML não aceita (um nome de cliente com "&" ou um texto colado com caractere estranho não pode quebrar o arquivo);
- cada elemento sai na ordem que o formato exige (pPr, rPr, tblPr, tcPr...): o Word é rígido com isso e o LibreOffice não;
- uma linha de tabela não é cortada no meio da página, e depois de toda tabela vem um parágrafo (o Word recusa uma tabela como último item).
"""
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from xml.sax.saxutils import escape

TIPO_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
LARGURA_UTIL = 9638                    # em vigésimos de ponto: A4 em pé (11906) menos 2 cm de margem de cada lado (1134)
COR_DO_TITULO = "1F3864"
FUNDO_DA_FAIXA = "E9EEF5"
FUNDO_DO_CABECALHO = "F2F2F2"
COR_DA_LINHA = "BFBFBF"
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def texto_limpo(texto):
    """O texto sem os caracteres que o XML não aceita (e como texto, mesmo que chegue um número ou None)."""
    return _CONTROLE.sub("", "" if texto is None else str(texto))


@dataclass
class T:
    """Um pedaço de texto com formatação própria dentro de um parágrafo ou de uma célula."""
    texto: str
    negrito: bool = False
    italico: bool = False
    tamanho: int = None             # em meios pontos (20 = 10 pt)
    cor: str = None                 # "RRGGBB"


@dataclass
class Celula:
    """Uma célula de tabela. `partes` aceita texto simples ou uma lista de textos/T; `ocupa` junta colunas vizinhas."""
    partes: object = ""
    negrito: bool = False
    alinhamento: str = None         # "left", "center" ou "right"; sem valor, vale o da coluna
    ocupa: int = 1
    fundo: str = None


def _runs(partes, negrito=False, tamanho=None, cor=None):
    if isinstance(partes, (str, int, float, T)) or partes is None:
        partes = [partes]
    saida = []
    for parte in partes:
        t = parte if isinstance(parte, T) else T(parte)
        props = ""
        if negrito or t.negrito:
            props += "<w:b/><w:bCs/>"
        if t.italico:
            props += "<w:i/><w:iCs/>"
        if t.cor or cor:
            props += f'<w:color w:val="{t.cor or cor}"/>'
        tam = t.tamanho or tamanho
        if tam:
            props += f'<w:sz w:val="{tam}"/><w:szCs w:val="{tam}"/>'
        props = f"<w:rPr>{props}</w:rPr>" if props else ""
        pedacos = texto_limpo(t.texto).split("\n")
        conteudo = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(p)}</w:t>' for p in pedacos)
        saida.append(f"<w:r>{props}{conteudo}</w:r>")
    return "".join(saida)


def _paragrafo(partes, estilo=None, alinhamento=None, antes=None, depois=None, manter_com_proximo=False, negrito=False, tamanho=None, cor=None):
    props = ""
    if estilo:
        props += f'<w:pStyle w:val="{estilo}"/>'
    if manter_com_proximo:
        props += "<w:keepNext/>"
    if antes is not None or depois is not None:
        props += "<w:spacing" + (f' w:before="{antes}"' if antes is not None else "") + (f' w:after="{depois}"' if depois is not None else "") + "/>"
    if alinhamento:
        props += f'<w:jc w:val="{alinhamento}"/>'
    props = f"<w:pPr>{props}</w:pPr>" if props else ""
    return f"<w:p>{props}{_runs(partes, negrito, tamanho, cor)}</w:p>"


def _fundo(cor):
    return f'<w:shd w:val="clear" w:color="auto" w:fill="{cor}"/>' if cor else ""


class Documento:
    """Um documento do Word em montagem: `titulo`, `paragrafo`, `tabela`..., e no fim `para_bytes()`."""

    def __init__(self, titulo, autor="", cabecalho_esquerda="", cabecalho_direita="", rodape_esquerda="", agora=None):
        self.titulo_do_arquivo, self.autor = texto_limpo(titulo), texto_limpo(autor)
        self.cabecalho = (texto_limpo(cabecalho_esquerda), texto_limpo(cabecalho_direita))
        self.rodape_esquerda = texto_limpo(rodape_esquerda)
        self.agora = agora or datetime.now()
        self._corpo = []
        self.itens = []              # os mesmos elementos, sem formato: o que a prévia em HTML e o PDF (app/documento_saidas.py) desenham

    def titulo(self, texto, nivel=1):
        """Título de seção: nível 1 grande, 2 em faixa colorida (um contrato), 3 pequeno. Fica sempre junto do que vem depois."""
        estilo = {0: "Title", 1: "Heading1", 2: "Heading2", 3: "Heading3"}[nivel]
        self._corpo.append(_paragrafo(texto, estilo=estilo))
        self.itens.append(("titulo", texto, nivel))

    def paragrafo(self, partes, alinhamento=None, antes=None, depois=None, manter_com_proximo=False, negrito=False, tamanho=None, cor=None):
        self._corpo.append(_paragrafo(partes, None, alinhamento, antes, depois, manter_com_proximo, negrito, tamanho, cor))
        self.itens.append(("paragrafo", {"partes": partes, "alinhamento": alinhamento, "antes": antes, "depois": depois, "manter_com_proximo": manter_com_proximo, "negrito": negrito,
                                         "tamanho": tamanho, "cor": cor}))

    def quebra_de_pagina(self):
        self._corpo.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        self.itens.append(("quebra",))

    def tabela(self, colunas, linhas, total=None, com_cabecalho=True, bordas=True, tamanho=18, manter_com_proximo=False):
        """Uma tabela. `colunas` = [(título, peso, alinhamento)] (o peso é a largura em relação às outras; alinhamento "left", "center" ou "right"); `linhas` = listas de células (texto, T,
        lista de textos ou Celula); `total` = a última linha, em negrito e com uma linha acima. Sem cabeçalho (`com_cabecalho=False`) serve para pares "rótulo / valor".
        Com `manter_com_proximo`, a tabela inteira fica na mesma página do que vem depois dela (o quadro de valores não fica sozinho no topo da página seguinte)."""
        self.itens.append(("tabela", {"colunas": colunas, "linhas": linhas, "total": total, "com_cabecalho": com_cabecalho, "bordas": bordas, "tamanho": tamanho,
                                      "manter_com_proximo": manter_com_proximo}))
        pesos = [c[1] for c in colunas]
        larguras = [round(LARGURA_UTIL * p / sum(pesos)) for p in pesos]
        larguras[-1] += LARGURA_UTIL - sum(larguras)
        alinhar = [c[2] if len(c) > 2 and c[2] else "left" for c in colunas]
        linha_fina = f'w:val="single" w:sz="4" w:space="0" w:color="{COR_DA_LINHA}"'
        borda = (f'<w:tblBorders><w:top {linha_fina}/><w:bottom {linha_fina}/><w:insideH {linha_fina}/></w:tblBorders>' if bordas else "")
        xml = (f'<w:tbl><w:tblPr><w:tblW w:w="{LARGURA_UTIL}" w:type="dxa"/>{borda}<w:tblLayout w:type="fixed"/>'
               '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr>'
               "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in larguras) + "</w:tblGrid>")

        def linha(celulas, cabecalho=False, e_total=False):
            saida = "<w:tr><w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if cabecalho else "") + "</w:trPr>"
            posicao = 0
            for celula in celulas:
                c = celula if isinstance(celula, Celula) else Celula(celula)
                largura = sum(larguras[posicao:posicao + c.ocupa])
                alinhamento = c.alinhamento or alinhar[min(posicao, len(alinhar) - 1)]
                topo = f'<w:tcBorders><w:top w:val="single" w:sz="8" w:space="0" w:color="7F7F7F"/></w:tcBorders>' if e_total else ""
                fundo = _fundo(c.fundo or (FUNDO_DO_CABECALHO if cabecalho else None))
                span = f'<w:gridSpan w:val="{c.ocupa}"/>' if c.ocupa > 1 else ""
                saida += (f'<w:tc><w:tcPr><w:tcW w:w="{largura}" w:type="dxa"/>{span}{topo}{fundo}<w:vAlign w:val="top"/></w:tcPr>'
                          + _paragrafo(c.partes, alinhamento=alinhamento, antes=0, depois=0, negrito=c.negrito or cabecalho or e_total, tamanho=tamanho,
                                                  manter_com_proximo=manter_com_proximo) + "</w:tc>")
                posicao += c.ocupa
            return saida + "</w:tr>"

        if com_cabecalho:
            xml += linha([c[0] for c in colunas], cabecalho=True)
        for celulas in linhas:
            xml += linha(celulas)
        if total is not None:
            xml += linha(total, e_total=True)
        junto = "<w:keepNext/>" if manter_com_proximo else ""
        self._corpo.append(xml + "</w:tbl>" + f'<w:p><w:pPr>{junto}<w:spacing w:before="0" w:after="120"/></w:pPr></w:p>')

    # ------------------------------------------------------------------------------------------------------------------------ arquivos do pacote
    def _documento(self):
        pagina = ('<w:sectPr><w:headerReference w:type="default" r:id="rId3"/><w:footerReference w:type="default" r:id="rId4"/>'
                  '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1418" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
        return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_NS}><w:body>{"".join(self._corpo)}{pagina}</w:body></w:document>'

    def _cabecalho(self):
        esquerda, direita = self.cabecalho
        linha = '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="7F7F7F"/></w:pBdr>'
        tabulacao = f'<w:tabs><w:tab w:val="right" w:pos="{LARGURA_UTIL}"/></w:tabs>'
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {_NS}><w:p><w:pPr><w:pStyle w:val="Header"/>{linha}{tabulacao}</w:pPr>'
                f'{_runs(esquerda)}<w:r><w:tab/></w:r>{_runs(direita)}</w:p></w:hdr>')

    def _rodape(self):
        tabulacao = f'<w:tabs><w:tab w:val="right" w:pos="{LARGURA_UTIL}"/></w:tabs>'
        campo = lambda nome: (f'<w:fldSimple w:instr=" {nome} "><w:r><w:rPr><w:sz w:val="16"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>')
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {_NS}><w:p><w:pPr><w:pStyle w:val="Footer"/>{tabulacao}</w:pPr>'
                f'{_runs(self.rodape_esquerda)}<w:r><w:tab/></w:r><w:r><w:t xml:space="preserve">Página </w:t></w:r>{campo("PAGE")}'
                f'<w:r><w:t xml:space="preserve"> de </w:t></w:r>{campo("NUMPAGES")}</w:p></w:ftr>')

    def _propriedades(self):
        momento = self.agora.strftime("%Y-%m-%dT%H:%M:%SZ")
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{escape(self.titulo_do_arquivo)}</dc:title><dc:creator>{escape(self.autor or "Sistema de Locação")}</dc:creator>'
                f'<cp:lastModifiedBy>{escape(self.autor or "Sistema de Locação")}</cp:lastModifiedBy>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{momento}</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">{momento}</dcterms:modified></cp:coreProperties>')

    def para_html(self):
        """A "folha" do documento em HTML, para a prévia na tela (ver app/documento_saidas.py)."""
        from app.documento_saidas import para_html
        return para_html(self)

    def para_pdf(self, comprimir=True):
        """O documento como PDF A4 em pé (bytes), com os mesmos elementos do Word (ver app/documento_saidas.py)."""
        from app.documento_saidas import para_pdf
        return para_pdf(self, comprimir)

    def para_bytes(self):
        """O arquivo .docx pronto (em bytes)."""
        pacote = io.BytesIO()
        quando = self.agora.timetuple()[:6]
        with zipfile.ZipFile(pacote, "w", zipfile.ZIP_DEFLATED) as zf:
            for nome, conteudo in (
                ("[Content_Types].xml", _TIPOS), ("_rels/.rels", _RELACOES), ("word/document.xml", self._documento()), ("word/_rels/document.xml.rels", _RELACOES_DO_DOCUMENTO),
                ("word/styles.xml", _ESTILOS), ("word/settings.xml", _CONFIGURACOES), ("word/header1.xml", self._cabecalho()), ("word/footer1.xml", self._rodape()),
                ("docProps/core.xml", self._propriedades()), ("docProps/app.xml", _APLICATIVO),
            ):
                zf.writestr(zipfile.ZipInfo(nome, quando), conteudo.encode("utf-8"), zipfile.ZIP_DEFLATED)
        return pacote.getvalue()


_CABECA = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_PACOTE = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TIPOS = (_CABECA + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
          '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
          '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>')
_RELACOES = (_CABECA + f'<Relationships xmlns="{_PACOTE}"><Relationship Id="rId1" Type="{_OFFICE}/officeDocument" Target="word/document.xml"/>'
             f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
             f'<Relationship Id="rId3" Type="{_OFFICE}/extended-properties" Target="docProps/app.xml"/></Relationships>')
_RELACOES_DO_DOCUMENTO = (_CABECA + f'<Relationships xmlns="{_PACOTE}"><Relationship Id="rId1" Type="{_OFFICE}/styles" Target="styles.xml"/>'
                          f'<Relationship Id="rId2" Type="{_OFFICE}/settings" Target="settings.xml"/><Relationship Id="rId3" Type="{_OFFICE}/header" Target="header1.xml"/>'
                          f'<Relationship Id="rId4" Type="{_OFFICE}/footer" Target="footer1.xml"/></Relationships>')
_APLICATIVO = _CABECA + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>Sistema de Locação</Application></Properties>'
_CONFIGURACOES = (_CABECA + f'<w:settings {_NS}><w:defaultTabStop w:val="708"/><w:characterSpacingControl w:val="doNotCompress"/>'
                  '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')


def _estilo(id_, nome, base="Normal", propriedades_do_paragrafo="", propriedades_do_texto="", proximo=None):
    return (f'<w:style w:type="paragraph" w:styleId="{id_}"><w:name w:val="{nome}"/>' + (f'<w:basedOn w:val="{base}"/>' if base else "")
            + (f'<w:next w:val="{proximo}"/>' if proximo else "") + "<w:qFormat/>"
            + (f"<w:pPr>{propriedades_do_paragrafo}</w:pPr>" if propriedades_do_paragrafo else "") + (f"<w:rPr>{propriedades_do_texto}</w:rPr>" if propriedades_do_texto else "") + "</w:style>")


_ESTILOS = (_CABECA + f'<w:styles {_NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/>'
            '<w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="pt-BR" w:eastAsia="pt-BR" w:bidi="ar-SA"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="80" w:line="252" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
            + _estilo("Title", "Title", propriedades_do_paragrafo='<w:keepNext/><w:spacing w:before="0" w:after="60"/>',
                      propriedades_do_texto=f'<w:b/><w:bCs/><w:color w:val="{COR_DO_TITULO}"/><w:sz w:val="44"/><w:szCs w:val="44"/>')
            + _estilo("Heading1", "heading 1", propriedades_do_paragrafo='<w:keepNext/><w:keepLines/><w:spacing w:before="320" w:after="120"/><w:outlineLvl w:val="0"/>',
                      propriedades_do_texto=f'<w:b/><w:bCs/><w:color w:val="{COR_DO_TITULO}"/><w:sz w:val="30"/><w:szCs w:val="30"/>', proximo="Normal")
            + _estilo("Heading2", "heading 2", propriedades_do_paragrafo=f'<w:keepNext/><w:keepLines/><w:shd w:val="clear" w:color="auto" w:fill="{FUNDO_DA_FAIXA}"/>'
                      '<w:spacing w:before="280" w:after="80"/><w:outlineLvl w:val="1"/>',
                      propriedades_do_texto=f'<w:b/><w:bCs/><w:color w:val="{COR_DO_TITULO}"/><w:sz w:val="24"/><w:szCs w:val="24"/>', proximo="Normal")
            + _estilo("Heading3", "heading 3", propriedades_do_paragrafo='<w:keepNext/><w:keepLines/><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/>',
                      propriedades_do_texto='<w:b/><w:bCs/><w:color w:val="404040"/><w:sz w:val="21"/><w:szCs w:val="21"/>', proximo="Normal")
            + _estilo("Header", "header", propriedades_do_paragrafo='<w:spacing w:after="0"/>', propriedades_do_texto='<w:color w:val="595959"/><w:sz w:val="16"/><w:szCs w:val="16"/>')
            + _estilo("Footer", "footer", propriedades_do_paragrafo='<w:spacing w:after="0"/>', propriedades_do_texto='<w:color w:val="595959"/><w:sz w:val="16"/><w:szCs w:val="16"/>')
            + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:uiPriority w:val="99"/><w:semiHidden/><w:unhideWhenUsed/>'
              '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
              '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style></w:styles>')
