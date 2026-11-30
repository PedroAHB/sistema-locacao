"""Exportação dos relatórios da aba Documentos em Excel (.xlsx) e PDF (A4 na horizontal). O CSV continua em app/routers/relatorios.py (csv_response).

Cada relatório monta uma `Tabela` com os valores CRUS (número, data, texto) e este módulo faz o resto:

- Excel (openpyxl): números e datas de verdade (R$ e dd/mm/aaaa: dá para somar, filtrar e ordenar), cabeçalho da empresa nas primeiras linhas, linha de títulos congelada e com filtro,
  largura de coluna ajustada, linha de total, impressão horizontal ajustada à largura com os títulos repetidos em cada página. Texto NUNCA vira fórmula (nome de cliente "=1+1" fica texto);
- PDF (ReportLab): A4 na horizontal, cabeçalho da empresa em toda página, títulos da tabela repetidos, colunas medidas pelo conteúdo (texto comprido quebra de linha em vez de
  estourar a página), linhas alternadas, total no fim, "Gerado em ... por ..." e "Página x de y". Texto digitado entra sempre escapado e só com caracteres do alfabeto do PDF padrão.

As bibliotecas só são importadas na hora de gerar o arquivo: se alguma faltar neste computador, só o PDF (ou o Excel) deixa de funcionar, com uma mensagem clara, e o resto do sistema abre
normalmente (`BibliotecaAusente`).
"""
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from types import SimpleNamespace
from xml.sax.saxutils import escape

from app.utils import fmt_moeda, plural

XLSX_TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TIPO = "application/pdf"
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ABA_INVALIDA = re.compile(r"[\\/*?:\[\]]")
TEXTO_DO_LINK = "Abrir conversa"
LIMITE_DO_TEXTO_NO_EXCEL = 32000        # uma célula do Excel aceita até 32.767 caracteres
LIMITE_DO_TEXTO_NO_PDF = 300            # uma célula do PDF não passa disso (um texto gigante não cabe numa página e derrubaria o arquivo todo)


class BibliotecaAusente(Exception):
    """A biblioteca do formato não está instalada neste computador (o texto é o nome dela, para a mensagem da tela)."""


@dataclass
class Tabela:
    """O relatório pronto para virar arquivo. `colunas` = [(nome, tipo)] com tipo "texto", "inteiro", "moeda", "data", "percentual" ou "link"; `linhas` = tuplas com o valor CRU de cada coluna (moeda: número ou None;
    data: 'AAAA-MM-DD' ou date; percentual: 12.5 para 12,5%; link: lista de endereços); `rodape` = a linha de total (mesmas colunas) ou None; `arquivo` = o começo do nome do arquivo;
    `filtros` = linhas abaixo do título (período, quantidade); `notas` = explicações e avisos que vão no fim."""
    titulo: str
    colunas: list
    linhas: list
    arquivo: str
    rodape: tuple = None
    filtros: list = field(default_factory=list)
    notas: list = field(default_factory=list)
    secoes: list = field(default_factory=list)
    vazio: str = ""
    registros: int = None

    def quantidade(self):
        """Quantos registros o arquivo tem (o "N registro(s)" do rodapé e do registro na Atividade): `registros`, quando o relatório diz (um resumo seguido do detalhe não conta duas vezes),
        senão as linhas da tabela principal mais as das seções."""
        return self.registros if self.registros is not None else len(self.linhas) + sum(len(secao.linhas) for secao in self.secoes)


@dataclass
class Secao:
    """Uma tabela a mais dentro do mesmo relatório (ex.: "Contratos antigos" depois das contas vencidas). No Excel vira outra aba, no PDF outra tabela com o título dela; o CSV é uma tabela
    só (cada relatório decide o que vai nele). `vazio` = a mensagem de quando não há linhas; `notas` = explicações que vão no fim dela."""
    titulo: str
    colunas: list
    linhas: list
    rodape: tuple = None
    vazio: str = ""
    notas: list = field(default_factory=list)
    aba: str = ""                       # o nome da aba no Excel, quando o título passa de 31 letras (o limite do Excel)


def texto_do_vazio(parte):
    """A mensagem de quando a tabela não tem linhas: a do relatório (que explica o motivo), ou a padrão."""
    return texto_limpo(parte.vazio) or "Nenhum registro encontrado."


# ------------------------------------------------------------------------------------------------------------------ textos e valores
def texto_limpo(valor):
    """O valor como texto, sem os caracteres de controle (que deixam um arquivo Excel ou PDF inválido)."""
    return _CONTROLE.sub(" ", "" if valor is None else str(valor)).strip()


def texto_do_pdf(valor):
    """O texto para o PDF: uma linha só (quebra e tabulação viram espaço) e com o alfabeto do Windows (Windows-1252, que tem todos os acentos do português), porque os tipos de letra
    padrão do PDF cobrem só ele; o que sair disso vira "?"."""
    return re.sub(r"\s+", " ", texto_limpo(valor)).encode("cp1252", "replace").decode("cp1252")


def _como_data(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor or "")
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return date(int(s[0:4]), int(s[5:7]), int(s[8:10]))
        except ValueError:
            return None
    return None


def _milhar(n):
    return f"{int(n):,}".replace(",", ".")


def texto_exibido(valor, tipo):
    """O valor do jeito que a tela e o PDF o mostram (R$ 1.234,56, 31/12/2026, 12,5%, 1.234)."""
    if valor is None or valor == "" or valor == []:
        return ""
    if tipo == "moeda":
        return fmt_moeda(valor)
    if tipo == "data":
        data = _como_data(valor)
        return data.strftime("%d/%m/%Y") if data else texto_limpo(valor)
    if tipo == "inteiro":
        try:
            return _milhar(valor)
        except (TypeError, ValueError):
            return texto_limpo(valor)
    if tipo == "percentual":
        try:
            return f"{float(valor):.1f}%".replace(".", ",")
        except (TypeError, ValueError):
            return texto_limpo(valor)
    if tipo == "link":
        return " / ".join(TEXTO_DO_LINK for _ in (valor or []))
    return texto_limpo(valor)


def nome_do_arquivo(base, extensao, hoje=None):
    """clientes_2026-10-08.pdf: o nome do relatório, a data e o formato, só com letras, números, traço e sublinhado."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_") or "relatorio"
    return f"{base}_{(hoje or date.today()).isoformat()}.{extensao}"


def _quando(agora):
    agora = agora or datetime.now()
    return agora.strftime("%d/%m/%Y às %H:%M")


def _linha_da_empresa(empresa):
    if not empresa:
        return ""
    partes = [empresa.get("nome") or ""]
    if empresa.get("cnpj"):
        partes.append(f"CNPJ {empresa['cnpj']}")
    if empresa.get("endereco"):
        partes.append(empresa["endereco"])
    if empresa.get("telefone"):
        partes.append(f"Tel. {empresa['telefone']}")
    return " · ".join(p for p in partes if p)


def _gerado(gerado_por, agora, quantidade):
    return f"Gerado em {_quando(agora)}" + (f" por {gerado_por}" if gerado_por else "") + f" · {plural(quantidade, 'registro', 'registros')}"

# ------------------------------------------------------------------------------------------------------------------ Excel
AZUL, CINZA, FAIXA_DO_TOTAL, AZUL_DO_LINK = "0B2A5B", "5A6475", "EEF2F9", "1D4ED8"


def _openpyxl():
    """As peças do openpyxl que o Excel usa, importadas só aqui: sem a biblioteca neste computador, só o Excel deixa de funcionar (BibliotecaAusente)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
        from openpyxl.worksheet.properties import PageSetupProperties
    except ImportError as erro:
        raise BibliotecaAusente("openpyxl (Excel)") from erro
    return SimpleNamespace(Workbook=Workbook, Alignment=Alignment, Border=Border, Font=Font, PatternFill=PatternFill, Side=Side, get_column_letter=get_column_letter,
                           PageSetupProperties=PageSetupProperties,
                           # os alinhamentos das células de dados nascem uma vez só (criar um por célula faria um relatório de 12 mil linhas levar o dobro do tempo)
                           direita=Alignment(horizontal="right", vertical="top"), centro=Alignment(horizontal="center", vertical="top"), topo=Alignment(vertical="top"),
                           texto=Alignment(vertical="top", wrap_text=True))


def _escrever_no_excel(px, ws, linha, coluna, valor, tipo, negrito=False):
    """Escreve um valor na célula com o formato do tipo dele. Devolve (a célula, quantos caracteres ela mostra, para a largura da coluna). Célula vazia fica vazia."""
    celula = ws.cell(row=linha, column=coluna)
    if valor is None or valor == "" or valor == []:
        return celula, 0
    if tipo == "moeda":
        celula.value, celula.number_format, celula.alignment = float(valor), '"R$" #,##0.00', px.direita
    elif tipo == "inteiro":
        celula.value, celula.number_format, celula.alignment = int(valor), "#,##0", px.direita
    elif tipo == "percentual":
        celula.value, celula.number_format, celula.alignment = float(valor) / 100, "0.0%", px.direita
    elif tipo == "data" and _como_data(valor):
        celula.value, celula.number_format, celula.alignment = _como_data(valor), "dd/mm/yyyy", px.centro
    elif tipo == "link":
        if len(valor) == 1:
            celula.value, celula.hyperlink = TEXTO_DO_LINK, valor[0]
            celula.font = px.Font(color=AZUL_DO_LINK, underline="single", bold=negrito)
        else:
            celula.value, celula.data_type = " / ".join(valor), "s"
        celula.alignment = px.topo
    else:
        celula.value = texto_limpo(valor)[:LIMITE_DO_TEXTO_NO_EXCEL]
        celula.data_type = "s"                          # texto é texto: nunca vira fórmula, nem quando começa com "="
        celula.alignment = px.texto
    if negrito and tipo != "link":
        celula.font = px.Font(bold=True)
    return celula, len(texto_exibido(valor, tipo))


def _cabecalho_do_excel(px, ws, titulo, filtros, quantidade, empresa, gerado_por, agora):
    """As três primeiras linhas: a empresa, o relatório (com os filtros) e quando foi gerado."""
    titulo = titulo + ("  ·  " + "  ·  ".join(texto_limpo(f) for f in filtros) if filtros else "")
    ws.cell(row=1, column=1, value=texto_limpo(_linha_da_empresa(empresa) or "Sistema de Locação")).font = px.Font(bold=True, size=11)
    ws.cell(row=2, column=1, value=titulo).font = px.Font(bold=True, size=13, color=AZUL)
    ws.cell(row=3, column=1, value=_gerado(gerado_por, agora, quantidade)).font = px.Font(size=9, color=CINZA)


def _tabela_no_excel(px, ws, tabela, cab):
    """Os títulos (na linha `cab`), os dados e o total. Devolve a última linha de dados, a última linha usada e a largura (em caracteres) que cada coluna pede."""
    larguras = [len(nome) + 2 for nome, _tipo in tabela.colunas]
    for c, (nome, _tipo) in enumerate(tabela.colunas, 1):
        celula = ws.cell(row=cab, column=c, value=nome)
        celula.font = px.Font(bold=True, color="FFFFFF")
        celula.fill = px.PatternFill("solid", fgColor=AZUL)
        celula.alignment = px.Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[cab].height = 20
    linha = cab
    for dados in tabela.linhas:
        linha += 1
        for c, ((_nome, tipo), valor) in enumerate(zip(tabela.colunas, dados), 1):
            larguras[c - 1] = max(larguras[c - 1], _escrever_no_excel(px, ws, linha, c, valor, tipo)[1] + 2)
    ultima_de_dados = linha
    if tabela.rodape:
        linha += 1
        for c, ((_nome, tipo), valor) in enumerate(zip(tabela.colunas, tabela.rodape), 1):
            celula, tamanho = _escrever_no_excel(px, ws, linha, c, valor, tipo, negrito=True)
            celula.border = px.Border(top=px.Side(style="medium", color=AZUL))
            celula.fill = px.PatternFill("solid", fgColor=FAIXA_DO_TOTAL)
            larguras[c - 1] = max(larguras[c - 1], tamanho + 2)
    return ultima_de_dados, linha, larguras


def _impressao_do_excel(px, ws, ncol, cab, ultima, agora):
    """Impressão na horizontal, ajustada à largura da página, com os títulos repetidos em cada página e "Página x de y" no rodapé."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = px.PageSetupProperties(fitToPage=True)
    ws.print_title_rows = f"{cab}:{cab}"
    ws.print_area = f"A1:{px.get_column_letter(ncol)}{ultima}"
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    ws.oddFooter.left.text = "Gerado em " + _quando(agora)
    ws.oddFooter.left.size = 8
    ws.oddFooter.right.text = "Página &P de &N"
    ws.oddFooter.right.size = 8


def _nome_da_aba(titulo, usados):
    """O nome de uma aba do Excel: até 31 letras, sem os caracteres que o Excel proíbe e diferente das outras abas."""
    base = (_ABA_INVALIDA.sub(" ", titulo).strip() or "Relatório")[:31]
    nome, n = base, 2
    while nome.lower() in usados:
        sufixo = f" ({n})"
        nome, n = base[:31 - len(sufixo)] + sufixo, n + 1
    usados.add(nome.lower())
    return nome


def _aba_do_excel(px, ws, parte, titulo, filtros, quantidade, empresa, gerado_por, agora):
    """Uma aba inteira: o cabeçalho, a tabela de `parte` (a principal do relatório ou uma seção), o aviso de "vazio", as notas, filtro, títulos congelados e impressão."""
    _cabecalho_do_excel(px, ws, titulo, filtros, quantidade, empresa, gerado_por, agora)
    cab = 4
    ultima_de_dados, ultima, larguras = _tabela_no_excel(px, ws, parte, cab)
    if not parte.linhas:
        ws.cell(row=cab + 1, column=1, value=texto_do_vazio(parte)).font = px.Font(italic=True, color=CINZA)
    if parte.notas:
        ultima += 1                                     # uma linha em branco antes das notas
    for nota in parte.notas:
        ultima += 1
        ws.cell(row=ultima, column=1, value=texto_limpo(nota)).font = px.Font(italic=True, size=9, color=CINZA)
    ncol = len(parte.colunas)
    for c, largura in enumerate(larguras, 1):
        ws.column_dimensions[px.get_column_letter(c)].width = min(max(largura, 9), 60)
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    if parte.linhas:
        ws.auto_filter.ref = f"A{cab}:{px.get_column_letter(ncol)}{ultima_de_dados}"
    _impressao_do_excel(px, ws, ncol, cab, max(ultima, cab + 1), agora)


def gerar_xlsx(tabela, empresa=None, gerado_por="", agora=None):
    """O relatório como arquivo Excel (bytes). Primeiras linhas: empresa, relatório (com os filtros) e quando foi gerado; depois a tabela (títulos com filtro e congelados), o total
    e, por último, as notas. Cada seção do relatório vira outra aba, com o mesmo cabeçalho."""
    px = _openpyxl()
    wb = px.Workbook()
    wb.properties.title = tabela.titulo
    wb.properties.creator = "Sistema de Locação"
    usados = set()
    ws = wb.active
    ws.title = _nome_da_aba(tabela.titulo, usados)
    _aba_do_excel(px, ws, tabela, tabela.titulo, tabela.filtros, len(tabela.linhas), empresa, gerado_por, agora)
    for secao in tabela.secoes:
        aba = wb.create_sheet(_nome_da_aba(secao.aba or secao.titulo, usados))
        _aba_do_excel(px, aba, secao, f"{tabela.titulo}  ·  {secao.titulo}", tabela.filtros, len(secao.linhas), empresa, gerado_por, agora)
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


# ------------------------------------------------------------------------------------------------------------------ PDF
FONTE, FONTE_NEGRITO, TAMANHO_DA_LETRA, FOLGA = "Helvetica", "Helvetica-Bold", 8, 4.0       # FOLGA: o espaço entre o texto e a borda da célula, em pontos
MARGEM_LATERAL_MM, MARGEM_DO_TOPO_MM, MARGEM_DA_BASE_MM = 12, 24, 14
ALTURA_DA_LINHA = TAMANHO_DA_LETRA * 1.2 + 2 * 2.6          # uma linha de texto simples: a altura da letra mais a folga de cima e de baixo (2,6 pontos cada)


def larguras_das_colunas(naturais, e_texto, disponivel, minimo=60.0, esticar_ate=1.35):
    """A largura de cada coluna do PDF (em pontos), somando no máximo `disponivel`. `naturais` = a largura que cada coluna pediria sem quebrar linha; `e_texto` = quais colunas são
    de texto (as únicas que encolhem, quebrando linha). Se tudo cabe, a tabela estica até `esticar_ate` vezes (a sobra vai para as de texto). Se não cabe, as de número e data ficam
    do tamanho certo e as de texto dividem o resto pelo tamanho que pediam, nenhuma abaixo de `minimo` (ou do que pedia, se pedia menos). Se nem assim couber, tudo encolhe junto."""
    total = sum(naturais)
    if total <= 0:
        return [disponivel / max(len(naturais), 1)] * len(naturais)
    if total <= disponivel:
        pesos = [n if t else 0 for n, t in zip(naturais, e_texto)]
        if not sum(pesos):
            pesos = list(naturais)
        sobra = min(disponivel, total * esticar_ate) - total
        return [n + sobra * p / sum(pesos) for n, p in zip(naturais, pesos)]
    espaco = disponivel - sum(n for n, t in zip(naturais, e_texto) if not t)
    pisos = {i: min(naturais[i], minimo) for i, t in enumerate(e_texto) if t}
    if not pisos or espaco < sum(pisos.values()):
        return [n * disponivel / total for n in naturais]
    largura = {}
    livres = list(pisos)
    while livres:
        restante = espaco - sum(largura.values())
        soma = sum(naturais[i] for i in livres)
        baixas = [i for i in livres if naturais[i] * restante / soma < pisos[i]]
        if not baixas:
            for i in livres:
                largura[i] = naturais[i] * restante / soma
            break
        for i in baixas:                    # esta coluna bateu no piso: fica nele e o resto se divide entre as outras
            largura[i] = pisos[i]
            livres.remove(i)
    return [largura[i] if i in largura else n for i, n in enumerate(naturais)]


def _reportlab():
    """As peças do ReportLab que o PDF usa, importadas só aqui: sem a biblioteca neste computador, só o PDF deixa de funcionar (BibliotecaAusente)."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas
        from reportlab.platypus import BaseDocTemplate, CondPageBreak, Flowable, Frame, LongTable, PageTemplate, Paragraph, Spacer, TableStyle
    except ImportError as erro:
        raise BibliotecaAusente("ReportLab (PDF)") from erro
    return SimpleNamespace(colors=colors, A4=A4, landscape=landscape, ParagraphStyle=ParagraphStyle, mm=mm, stringWidth=_largura_do_texto(stringWidth), canvas=canvas, BaseDocTemplate=BaseDocTemplate,
                           CondPageBreak=CondPageBreak, Flowable=Flowable, Frame=Frame, LongTable=LongTable, PageTemplate=PageTemplate, Paragraph=Paragraph, Spacer=Spacer,
                           TableStyle=TableStyle)


def _largura_do_texto(stringWidth):
    """A largura de um texto, lembrando as que já mediu: o mesmo texto (uma situação, uma data, "Pago") volta em milhares de linhas, e medir é a conta que mais repete no PDF."""
    @lru_cache(maxsize=100_000)
    def medir(texto, fonte, tamanho):
        return stringWidth(texto, fonte, tamanho)
    return medir


def _estilos_do_pdf(rl):
    cor = rl.colors.HexColor
    celula = rl.ParagraphStyle("celula", fontName=FONTE, fontSize=TAMANHO_DA_LETRA, leading=TAMANHO_DA_LETRA + 1.6, textColor=cor("#1A1F2B"), splitLongWords=1)
    return SimpleNamespace(
        celula=celula, negrito=rl.ParagraphStyle("negrito", parent=celula, fontName=FONTE_NEGRITO),
        titulo=rl.ParagraphStyle("titulo", fontName=FONTE_NEGRITO, fontSize=15, leading=18, textColor=cor("#" + AZUL), spaceAfter=2),
        filtro=rl.ParagraphStyle("filtro", fontName=FONTE, fontSize=9, leading=11.5, textColor=cor("#" + CINZA)),
        nota=rl.ParagraphStyle("nota", fontName="Helvetica-Oblique", fontSize=8, leading=10, textColor=cor("#" + CINZA), spaceBefore=3),
        secao=rl.ParagraphStyle("secao", fontName=FONTE_NEGRITO, fontSize=12, leading=15, textColor=cor("#" + AZUL), spaceAfter=2),
        cabecalho=rl.ParagraphStyle("cabecalho", parent=celula, fontName=FONTE_NEGRITO, textColor=rl.colors.white, alignment=1))


def _texto_da_celula_no_pdf(valor, tipo):
    texto = texto_do_pdf(texto_exibido(valor, tipo))
    return texto if len(texto) <= LIMITE_DO_TEXTO_NO_PDF else texto[:LIMITE_DO_TEXTO_NO_PDF - 1] + "…"


def _larguras_naturais(rl, tabela, exibidas, rodape, disponivel):
    """A largura que cada coluna pediria sem quebrar linha (o maior texto dela, título e total incluídos); as de texto pedem no máximo 45% da página."""
    naturais = []
    for c, (nome, tipo) in enumerate(tabela.colunas):
        maior = rl.stringWidth(texto_do_pdf(nome), FONTE_NEGRITO, TAMANHO_DA_LETRA)
        for linha in exibidas:
            maior = max(maior, rl.stringWidth(linha[c], FONTE, TAMANHO_DA_LETRA))
        if rodape:
            maior = max(maior, rl.stringWidth(rodape[c], FONTE_NEGRITO, TAMANHO_DA_LETRA))
        naturais.append(min(maior + 2 * FOLGA, disponivel * 0.45) if tipo in ("texto", "link") else maior + 2 * FOLGA)
    return naturais


def _celula_do_pdf(rl, estilos, texto, largura, enderecos=None, negrito=False):
    """Uma célula da tabela: texto simples quando cabe numa linha (bem mais rápido); um parágrafo (que quebra a linha) quando não cabe; os links do WhatsApp são clicáveis, só se começam
    com https://."""
    if enderecos:
        ligacoes = " / ".join(f'<a href="{escape(u, {chr(34): "&quot;"})}" color="#{AZUL_DO_LINK}">{TEXTO_DO_LINK}</a>' if str(u).startswith("https://") else TEXTO_DO_LINK
                              for u in enderecos)
        return rl.Paragraph(ligacoes, estilos.celula)
    if rl.stringWidth(texto, FONTE_NEGRITO if negrito else FONTE, TAMANHO_DA_LETRA) <= largura - 2 * FOLGA + 0.5:
        return texto
    return rl.Paragraph(escape(texto), estilos.negrito if negrito else estilos.celula)


def _tabela_do_pdf(rl, estilos, tabela, exibidas, rodape, larguras):
    """A tabela do PDF: o ReportLab parte uma tabela longa página a página refazendo a tabela INTEIRA a cada página (o tempo cresce com o quadrado das linhas: um relatório de 30 mil
    linhas levava mais de 20 segundos). Aqui a tabela vira uma lista de janelas, cada uma com o título (repetido em toda página) e só as linhas que cabem na página."""
    tipos = [t for _n, t in tabela.colunas]
    cor = rl.colors.HexColor
    cabecalho = [rl.Paragraph(escape(texto_do_pdf(nome)), estilos.cabecalho) for nome, _t in tabela.colunas]
    corpo = [[_celula_do_pdf(rl, estilos, linha[c], larguras[c], bruto[c] if tipos[c] == "link" else None) for c in range(len(tipos))]
             for bruto, linha in zip(tabela.linhas, exibidas)]
    linha_do_total = [_celula_do_pdf(rl, estilos, rodape[c], larguras[c], negrito=True) for c in range(len(tipos))] if rodape else None
    azul, regua = cor("#" + AZUL), cor("#C9D1E0")
    regras = [
        ("FONTNAME", (0, 1), (-1, -1), FONTE), ("FONTSIZE", (0, 0), (-1, -1), TAMANHO_DA_LETRA), ("TEXTCOLOR", (0, 1), (-1, -1), cor("#1A1F2B")),
        ("BACKGROUND", (0, 0), (-1, 0), azul), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), FOLGA), ("RIGHTPADDING", (0, 0), (-1, -1), FOLGA), ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6),
        ("TOPPADDING", (0, 0), (-1, 0), 4), ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, regua), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl.colors.white, cor("#F2F5FA")]),
    ]
    for c, tipo in enumerate(tipos):
        regras.append(("ALIGN", (c, 1), (c, -1), "RIGHT" if tipo in ("inteiro", "moeda", "percentual") else ("CENTER" if tipo == "data" else "LEFT")))
    regras_do_total = [("FONTNAME", (0, -1), (-1, -1), FONTE_NEGRITO), ("LINEABOVE", (0, -1), (-1, -1), 1.0, azul), ("BACKGROUND", (0, -1), (-1, -1), cor("#EAF0FA"))]

    def janela(inicio, fim):
        """O título, as linhas de `inicio` a `fim` e, se `fim` é o fim da tabela, o total — como uma tabela só do ReportLab."""
        linhas = [list(l) for l in corpo[inicio:fim]]
        if linha_do_total is not None and fim >= len(corpo):
            linhas.append(list(linha_do_total))
        # a linha de texto simples tem sempre a mesma altura: dizer isso à tabela poupa a conta linha por linha; só as que têm parágrafo (texto que quebra a linha) e o título têm a altura calculada
        alturas = [None] + [None if any(isinstance(c, rl.Paragraph) for c in l) else ALTURA_DA_LINHA for l in linhas]
        total = linha_do_total is not None and fim >= len(corpo)
        return rl.LongTable([cabecalho] + linhas, colWidths=larguras, rowHeights=alturas, repeatRows=1, hAlign="LEFT",
                            style=rl.TableStyle(regras + (regras_do_total if total else [])))

    return _tabela_em_janelas(rl, janela, len(corpo), 0)


def _tabela_em_janelas(rl, janela, total, inicio):
    """O flowable das linhas de `inicio` até `total`: `janela(a, b)` monta a tabela do ReportLab com as linhas a..b. Só mede e parte as linhas que cabem na página; o resto continua
    como outro flowable do mesmo tipo (o ReportLab o põe na página seguinte)."""
    class TabelaEmJanelas(rl.Flowable):
        def __init__(self, a):
            super().__init__()
            self.hAlign, self._inicio, self._tabela = "LEFT", a, None

        def _candidata(self, altura):
            # nenhuma linha tem menos que ALTURA_DA_LINHA: com duas a mais do que cabem, a janela sempre passa da página, e o ReportLab diz até onde vai
            fim = min(total, self._inicio + int(altura / ALTURA_DA_LINHA) + 2)
            return fim, janela(self._inicio, fim)

        def wrap(self, largura, altura):
            self._fim, self._tabela = self._candidata(altura)
            self.width, self.height = self._tabela.wrap(largura, altura)
            return self.width, self.height

        def split(self, largura, altura):
            if self._tabela is None:
                self.wrap(largura, altura)
            if self.height <= altura:
                return [self._tabela] if self._fim >= total else [self._tabela, TabelaEmJanelas(self._fim)]
            partes = self._tabela.split(largura, altura)
            if not partes:
                return []
            cabeca = partes[0]
            consumidas = len(cabeca._cellvalues) - 1               # o título não conta
            if consumidas <= 0:
                return []
            adiante = self._inicio + consumidas
            return [cabeca] if adiante >= total and len(partes) == 1 else [cabeca, TabelaEmJanelas(adiante)]

        def draw(self):
            self._tabela.drawOn(self.canv, 0, 0)

    return TabelaEmJanelas(inicio)


def _canvas_numerado(rl, desenhar_moldura):
    """Um canvas que só desenha o cabeçalho e o rodapé de cada página no fim, quando já se sabe quantas páginas são ("Página x de y")."""
    class CanvasNumerado(rl.canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._estados = []

        def showPage(self):
            self._estados.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._estados)
            for estado in self._estados:
                self.__dict__.update(estado)
                desenhar_moldura(self, self._pageNumber, total)
                super().showPage()
            super().save()
    return CanvasNumerado


def _moldura_da_pagina(rl, tabela, empresa, gerado_por, agora, largura_pagina, altura_pagina):
    """A função que desenha o cabeçalho (empresa, relatório) e o rodapé (quando e por quem foi gerado, "Página x de y") de uma página."""
    mm, cor = rl.mm, rl.colors.HexColor
    nome_da_empresa = texto_do_pdf((empresa or {}).get("nome") or "Sistema de Locação")
    linha_da_empresa = texto_do_pdf(_linha_da_empresa(empresa))
    rodape_esquerdo = texto_do_pdf(_gerado(gerado_por, agora, tabela.quantidade()))
    titulo = texto_do_pdf(tabela.titulo)
    esquerda, direita, base = MARGEM_LATERAL_MM * mm, largura_pagina - MARGEM_LATERAL_MM * mm, MARGEM_DA_BASE_MM * mm

    def desenhar(pagina, numero, total):
        pagina.setFillColor(cor("#" + AZUL))
        pagina.setFont(FONTE_NEGRITO, 10)
        pagina.drawString(esquerda, altura_pagina - 11 * mm, nome_da_empresa)
        pagina.setFillColor(cor("#" + CINZA))
        pagina.setFont(FONTE, 9)
        pagina.drawRightString(direita, altura_pagina - 11 * mm, titulo)
        pagina.setFont(FONTE, 7)
        if linha_da_empresa and linha_da_empresa != nome_da_empresa:
            pagina.drawString(esquerda, altura_pagina - 15 * mm, linha_da_empresa[:190])
        pagina.setStrokeColor(cor("#C9D1E0"))
        pagina.setLineWidth(0.6)
        pagina.line(esquerda, altura_pagina - 18 * mm, direita, altura_pagina - 18 * mm)
        pagina.line(esquerda, base - 3 * mm, direita, base - 3 * mm)
        pagina.setFont(FONTE, 7.5)
        pagina.drawString(esquerda, base - 7 * mm, rodape_esquerdo)
        pagina.drawRightString(direita, base - 7 * mm, f"Página {numero} de {total}")
    return desenhar


def _parte_do_pdf(rl, estilos, parte, disponivel):
    """Os elementos de uma tabela do PDF (a principal ou uma seção): a tabela, ou a mensagem de "vazio", e as notas dela."""
    if parte.linhas:
        tipos = [t for _n, t in parte.colunas]
        exibidas = [[_texto_da_celula_no_pdf(v, t) for v, t in zip(dados, tipos)] for dados in parte.linhas]
        rodape = [_texto_da_celula_no_pdf(v, t) for v, t in zip(parte.rodape, tipos)] if parte.rodape else None
        larguras = larguras_das_colunas(_larguras_naturais(rl, parte, exibidas, rodape, disponivel), [t in ("texto", "link") for t in tipos], disponivel)
        elementos = [_tabela_do_pdf(rl, estilos, parte, exibidas, rodape, larguras)]
    else:
        elementos = [rl.Paragraph(escape(texto_do_pdf(texto_do_vazio(parte))), estilos.filtro)]
    return elementos + [rl.Paragraph(escape(texto_do_pdf(nota)), estilos.nota) for nota in parte.notas]


def gerar_pdf(tabela, empresa=None, gerado_por="", agora=None, comprimir=True):
    """O relatório como PDF A4 na horizontal (bytes): título, filtros, tabela (títulos repetidos em cada página), total e notas, com o cabeçalho da empresa e o rodapé em toda página.
    Cada seção vem depois, com o título dela. `comprimir=False` deixa o conteúdo legível (só os testes usam)."""
    rl = _reportlab()
    largura_pagina, altura_pagina = rl.landscape(rl.A4)
    mm = rl.mm
    disponivel = largura_pagina - 2 * MARGEM_LATERAL_MM * mm
    estilos = _estilos_do_pdf(rl)

    historia = [rl.Paragraph(escape(texto_do_pdf(tabela.titulo)), estilos.titulo)]
    historia += [rl.Paragraph(escape(texto_do_pdf(filtro)), estilos.filtro) for filtro in tabela.filtros]
    historia.append(rl.Spacer(1, 6))
    historia += _parte_do_pdf(rl, estilos, tabela, disponivel)
    for secao in tabela.secoes:
        historia += [rl.CondPageBreak(60), rl.Spacer(1, 10), rl.Paragraph(escape(texto_do_pdf(secao.titulo)), estilos.secao), rl.Spacer(1, 4)]
        historia += _parte_do_pdf(rl, estilos, secao, disponivel)

    saida = io.BytesIO()
    doc = rl.BaseDocTemplate(saida, pagesize=(largura_pagina, altura_pagina), leftMargin=MARGEM_LATERAL_MM * mm, rightMargin=MARGEM_LATERAL_MM * mm,
                             topMargin=MARGEM_DO_TOPO_MM * mm, bottomMargin=MARGEM_DA_BASE_MM * mm, title=texto_do_pdf(tabela.titulo), author="Sistema de Locação",
                             subject=texto_do_pdf(tabela.titulo), pageCompression=1 if comprimir else 0)
    quadro = rl.Frame(MARGEM_LATERAL_MM * mm, MARGEM_DA_BASE_MM * mm, disponivel, altura_pagina - (MARGEM_DO_TOPO_MM + MARGEM_DA_BASE_MM) * mm,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([rl.PageTemplate(id="pagina", frames=[quadro])])
    doc.build(historia, canvasmaker=_canvas_numerado(rl, _moldura_da_pagina(rl, tabela, empresa, gerado_por, agora, largura_pagina, altura_pagina)))
    return saida.getvalue()
