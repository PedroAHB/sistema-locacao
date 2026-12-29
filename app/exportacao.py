"""Exportação dos relatórios da aba Documentos em Excel (.xlsx) e PDF (A4 na horizontal). O CSV continua em app/routers/relatorios.py (csv_response).

Cada relatório monta uma `Tabela` com os valores CRUS (número, data, texto) e este módulo faz o resto:

- Excel (openpyxl): números e datas de verdade (R$ e dd/mm/aaaa: dá para somar, filtrar e ordenar), cabeçalho da empresa nas primeiras linhas, linha de títulos congelada e com filtro,
  largura de coluna ajustada, linha de total, impressão horizontal ajustada à largura com os títulos repetidos em cada página. Texto NUNCA vira fórmula (nome de cliente ou da empresa "=1+1" fica texto);
- PDF (ReportLab): A4 na horizontal, cabeçalho da empresa em toda página, títulos da tabela repetidos, colunas medidas pelo conteúdo (texto comprido quebra de linha em vez de
  estourar a página), linhas alternadas, total no fim, "Gerado em ... por ..." e "Página x de y". Texto digitado entra sempre escapado e só com caracteres do alfabeto do PDF padrão.

As bibliotecas só são importadas na hora de gerar o arquivo: se alguma faltar neste computador, só o PDF (ou o Excel) deixa de funcionar, com uma mensagem clara, e o resto do sistema abre
normalmente (`BibliotecaAusente`).
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from functools import lru_cache
from types import SimpleNamespace
from xml.sax.saxutils import escape

from app.utils import fmt_moeda, plural

XLSX_TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TIPO = "application/pdf"
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")        # os mesmos do Word (app/documento_word.py)
_ABA_INVALIDA = re.compile(r"[\\/*?:\[\]]")
TEXTO_DO_LINK = "Abrir conversa"
LIMITE_DO_TEXTO_NO_EXCEL = 32000        # uma célula do Excel aceita até 32.767 caracteres
LIMITE_DO_TEXTO_NO_PDF = 300            # uma célula do PDF não passa disso (um texto gigante não cabe numa página e derrubaria o arquivo todo)
LIMITE_DE_LINKS_NO_PDF = 10             # por célula, pelo mesmo motivo: os outros viram "e mais N"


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
        from openpyxl.compat import safe_string
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
        from openpyxl.utils.datetime import to_excel
        from openpyxl.worksheet._writer import WorksheetWriter
        from openpyxl.worksheet.dimensions import SheetDimension
        from openpyxl.worksheet.hyperlink import Hyperlink
        from openpyxl.worksheet.properties import PageSetupProperties
        from openpyxl.writer.excel import ExcelWriter
    except ImportError as erro:
        raise BibliotecaAusente("openpyxl (Excel)") from erro
    return SimpleNamespace(Workbook=Workbook, Alignment=Alignment, Border=Border, Font=Font, PatternFill=PatternFill, Side=Side, get_column_letter=get_column_letter,
                           PageSetupProperties=PageSetupProperties, safe_string=safe_string, to_excel=to_excel, WorksheetWriter=WorksheetWriter, SheetDimension=SheetDimension,
                           Hyperlink=Hyperlink, ExcelWriter=ExcelWriter,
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
            celula.value, celula.data_type = " / ".join(valor)[:LIMITE_DO_TEXTO_NO_EXCEL], "s"
        celula.alignment = px.topo
    else:
        celula.value = texto_limpo(valor)[:LIMITE_DO_TEXTO_NO_EXCEL]
        celula.data_type = "s"                          # texto é texto: nunca vira fórmula, nem quando começa com "="
        celula.alignment = px.texto
    if negrito and tipo != "link":
        celula.font = px.Font(bold=True)
    return celula, len(texto_exibido(valor, tipo))


class _LinhasDeDados:
    """As linhas de dados de uma aba, já no texto que o Excel guarda. O openpyxl cria um objeto por célula (110 mil num relatório de 12 mil linhas) e era quase todo o tempo do arquivo;
    aqui ele só monta a PRIMEIRA célula de cada formato (_escrever_no_excel, a definição do formato), e as outras copiam o estilo dela."""

    def __init__(self, px, ws, primeira, tipos):
        self.px, self.ws, self.primeira = px, ws, primeira
        self.colunas = [(px.get_column_letter(c), tipo) for c, tipo in enumerate(tipos, 1)]
        self.modelos, self.datas, self.linhas, self.links = {}, {}, [], []

    def _celula(self, valor, tipo):
        """(o formato, o miolo da célula, quantos caracteres ela mostra) de um valor que não está vazio."""
        if tipo == "moeda":
            return "moeda", f' t="n"><v>{self.px.safe_string(float(valor))}</v></c>', len(fmt_moeda(valor))
        if tipo == "inteiro":
            return "inteiro", f' t="n"><v>{self.px.safe_string(int(valor))}</v></c>', len(texto_exibido(valor, tipo))
        if tipo == "percentual":
            return "percentual", f' t="n"><v>{self.px.safe_string(float(valor) / 100)}</v></c>', len(texto_exibido(valor, tipo))
        if tipo == "data":
            if valor not in self.datas:
                data = _como_data(valor)
                self.datas[valor] = data and ("data", f' t="n"><v>{self.px.safe_string(self.px.to_excel(data))}</v></c>', len(texto_exibido(valor, tipo)))
            if self.datas[valor]:
                return self.datas[valor]
        if tipo == "link":
            formato, texto = ("link", TEXTO_DO_LINK) if len(valor) == 1 else ("links", " / ".join(valor)[:LIMITE_DO_TEXTO_NO_EXCEL])
        else:
            formato, texto = "texto", texto_limpo(valor)[:LIMITE_DO_TEXTO_NO_EXCEL]
        if not texto:
            return formato, " />", 0
        espaco = ' xml:space="preserve"' if texto != texto.strip() else ""
        return formato, f' t="inlineStr"><is><t{espaco}>{escape(texto)}</t></is></c>', len(texto_exibido(valor, tipo))

    def juntar(self, dados, larguras):
        """Guarda uma linha e alarga as colunas que ela pede."""
        linha = self.primeira + len(self.linhas)
        celulas = []
        for c, ((letra, tipo), valor) in enumerate(zip(self.colunas, dados)):
            if valor is None or valor == "" or valor == []:
                continue
            formato, miolo, tamanho = self._celula(valor, tipo)
            if formato not in self.modelos:
                self.modelos[formato] = _escrever_no_excel(self.px, self.ws, linha, c + 1, valor, tipo)[0]
                del self.ws._cells[linha, c + 1]
            if formato == "link":
                self.links.append((letra + str(linha), valor[0]))
            celulas.append((letra, formato, miolo))
            if tamanho + 2 > larguras[c]:
                larguras[c] = tamanho + 2
        self.linhas.append(celulas)

    def xml(self):
        """O texto de todas as linhas, na hora em que a aba é gravada (é aí que o openpyxl numera os estilos, na ordem em que aparecem)."""
        numeros, partes = {}, []
        for linha, celulas in enumerate(self.linhas, self.primeira):
            partes.append(f'<row r="{linha}">')
            for letra, formato, miolo in celulas:
                if formato not in numeros:
                    numeros[formato] = self.modelos[formato].style_id
                partes.append(f'<c r="{letra}{linha}" s="{numeros[formato]}"{miolo}')
            partes.append("</row>")
        self.ws._hyperlinks += [self.px.Hyperlink(ref=celula, target=endereco) for celula, endereco in self.links]
        return "".join(partes)


def _salvar_o_excel(px, wb, dados):
    """wb.save() com as linhas de `dados` (título da aba -> _LinhasDeDados) no lugar delas em cada aba. Devolve os bytes do arquivo."""
    marca = "@@as linhas de dados entram aqui@@"

    class EscritorDaAba(px.WorksheetWriter):
        def write_dimensions(self):
            prontas, ws = dados[self.ws.title], self.ws
            ultima = max(ws.max_row, prontas.primeira + len(prontas.linhas) - 1)
            self.xf.send(px.SheetDimension(f"A1:{px.get_column_letter(ws.max_column)}{ultima}").to_tree())

        def write_rows(self):
            prontas = dados[self.ws.title]
            xf = self.xf.send(True)
            with xf.element("sheetData"):
                for numero, linha in self.rows():
                    if numero >= prontas.primeira and not hasattr(self, "linhas_prontas"):
                        self._marcar(xf, prontas)
                    if not prontas.primeira <= numero < prontas.primeira + len(prontas.linhas):         # congelar os títulos cria uma célula vazia na primeira linha de dados
                        self.write_row(xf, linha, numero)
                if not hasattr(self, "linhas_prontas"):
                    self._marcar(xf, prontas)
            self.xf.send(None)

        def _marcar(self, xf, prontas):
            self.linhas_prontas = prontas.xml()
            xf.write(marca)

        def write(self):
            super().write()
            with open(self.out, "rb") as arquivo:
                antes, depois = arquivo.read().split(marca.encode(), 1)
            with open(self.out, "wb") as arquivo:
                arquivo.writelines((antes, self.linhas_prontas.encode("utf-8", "xmlcharrefreplace"), depois))

    class EscritorDoArquivo(px.ExcelWriter):
        def write_worksheet(self, ws):
            ws._drawing = None                              # nossos relatórios não têm gráfico nem imagem
            escritor = EscritorDaAba(ws)
            escritor.write()
            ws._rels = escritor._rels
            self._archive.write(escritor.out, ws.path[1:])
            self.manifest.append(ws)
            escritor.cleanup()

    saida = io.BytesIO()
    wb.properties.modified = datetime.now(timezone.utc).replace(tzinfo=None)
    EscritorDoArquivo(wb, zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED)).save()
    return saida.getvalue()


def _cabecalho_do_excel(px, ws, titulo, filtros, quantidade, empresa, gerado_por, agora):
    """As três primeiras linhas: a empresa, o relatório (com os filtros) e quando foi gerado."""
    titulo = titulo + ("  ·  " + "  ·  ".join(texto_limpo(f) for f in filtros) if filtros else "")
    ws.cell(row=1, column=1, value=texto_limpo(_linha_da_empresa(empresa) or "Sistema de Locação")).font = px.Font(bold=True, size=11)
    ws.cell(row=2, column=1, value=titulo).font = px.Font(bold=True, size=13, color=AZUL)
    ws.cell(row=3, column=1, value=_gerado(gerado_por, agora, quantidade)).font = px.Font(size=9, color=CINZA)


def _tabela_no_excel(px, ws, tabela, cab):
    """Os títulos (na linha `cab`), os dados e o total. Devolve os dados prontos (_LinhasDeDados), a última linha de dados, a última linha usada e a largura (em caracteres) que cada
    coluna pede."""
    larguras = [len(nome) + 2 for nome, _tipo in tabela.colunas]
    for c, (nome, _tipo) in enumerate(tabela.colunas, 1):
        celula = ws.cell(row=cab, column=c, value=nome)
        celula.font = px.Font(bold=True, color="FFFFFF")
        celula.fill = px.PatternFill("solid", fgColor=AZUL)
        celula.alignment = px.Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[cab].height = 20
    prontas = _LinhasDeDados(px, ws, cab + 1, [tipo for _nome, tipo in tabela.colunas])
    for dados in tabela.linhas:
        prontas.juntar(dados, larguras)
    ultima_de_dados = linha = cab + len(tabela.linhas)
    if tabela.rodape:
        linha += 1
        for c, ((_nome, tipo), valor) in enumerate(zip(tabela.colunas, tabela.rodape), 1):
            celula, tamanho = _escrever_no_excel(px, ws, linha, c, valor, tipo, negrito=True)
            celula.border = px.Border(top=px.Side(style="medium", color=AZUL))
            celula.fill = px.PatternFill("solid", fgColor=FAIXA_DO_TOTAL)
            larguras[c - 1] = max(larguras[c - 1], tamanho + 2)
    return prontas, ultima_de_dados, linha, larguras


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
    """Uma aba inteira: o cabeçalho, a tabela de `parte` (a principal do relatório ou uma seção), o aviso de "vazio", as notas, filtro, títulos congelados e impressão. Devolve as linhas
    de dados, que só entram no arquivo na hora de gravar (_salvar_o_excel)."""
    _cabecalho_do_excel(px, ws, titulo, filtros, quantidade, empresa, gerado_por, agora)
    cab = 4
    prontas, ultima_de_dados, ultima, larguras = _tabela_no_excel(px, ws, parte, cab)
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
    for celula in ws._cells.values():               # nenhum relatório tem fórmula: o que o openpyxl tomou por uma (nome da empresa, título, nota que começa com "=") é texto
        if celula.data_type == "f":
            celula.data_type = "s"
    return prontas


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
    dados = {ws.title: _aba_do_excel(px, ws, tabela, tabela.titulo, tabela.filtros, len(tabela.linhas), empresa, gerado_por, agora)}
    for secao in tabela.secoes:
        aba = wb.create_sheet(_nome_da_aba(secao.aba or secao.titulo, usados))
        dados[aba.title] = _aba_do_excel(px, aba, secao, f"{tabela.titulo}  ·  {secao.titulo}", tabela.filtros, len(secao.linhas), empresa, gerado_por, agora)
    return _salvar_o_excel(px, wb, dados)


# ------------------------------------------------------------------------------------------------------------------ PDF
FONTE, FONTE_NEGRITO, TAMANHO_DA_LETRA, FOLGA = "Helvetica", "Helvetica-Bold", 8, 4.0       # FOLGA: o espaço entre o texto e a borda da célula, em pontos
MARGEM_LATERAL_MM, MARGEM_DO_TOPO_MM, MARGEM_DA_BASE_MM = 12, 24, 14
ALTURA_DA_LINHA = TAMANHO_DA_LETRA * 1.2 + 2 * 2.6          # uma linha de texto simples: a altura da letra mais a folga de cima e de baixo (2,6 pontos cada)
ENTRELINHA_DA_TABELA = 12                                   # a do ReportLab para o texto simples: vale na linha que também tem um parágrafo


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
        from reportlab import rl_config
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.rl_accel import fp_str
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas
        from reportlab.platypus import BaseDocTemplate, CondPageBreak, Flowable, Frame, LongTable, PageTemplate, Paragraph, Spacer, TableStyle
    except ImportError as erro:
        raise BibliotecaAusente("ReportLab (PDF)") from erro
    rl_config.useA85 = 0            # o conteúdo comprimido vai direto para o arquivo, sem virar texto antes: o mesmo PDF, menor e feito mais depressa
    LongTable, ParagrafoDaTabela = _pecas_da_tabela(LongTable, Paragraph, fp_str)
    return SimpleNamespace(colors=colors, A4=A4, landscape=landscape, ParagraphStyle=ParagraphStyle, mm=mm, stringWidth=_largura_do_texto(stringWidth), canvas=canvas, BaseDocTemplate=BaseDocTemplate,
                           CondPageBreak=CondPageBreak, Flowable=Flowable, Frame=Frame, LongTable=LongTable, PageTemplate=PageTemplate, Paragraph=Paragraph, ParagrafoDaTabela=ParagrafoDaTabela, Spacer=Spacer,
                           TableStyle=TableStyle)


def _pecas_da_tabela(LongTable, Paragraph, fp_str):
    """A tabela e o parágrafo do ReportLab, escrevendo no PDF exatamente o que eles escrevem, sem refazer para cada célula as contas que se repetem em milhares delas: a posição (as
    mesmas em toda página), o texto já codificado e a quebra das linhas de cada parágrafo."""
    numero = lru_cache(maxsize=20_000)(fp_str)

    class Tabela(LongTable):
        def _drawCell(self, valor, estilo, posicao, tamanho):
            if type(valor) is not str or estilo.valign != "TOP" or "\n" in valor or estilo.href or estilo.destination or estilo.direction or estilo.shaping:
                return super()._drawCell(valor, estilo, posicao, tamanho)
            pagina, atual = self.canv, self._curcellstyle
            if atual is not estilo:
                if atual is None or estilo.color != atual.color:
                    pagina.setFillColor(estilo.color)
                if atual is None or (estilo.leading, estilo.fontname, estilo.fontsize) != (atual.leading, atual.fontname, atual.fontsize):
                    pagina.setFont(estilo.fontname, estilo.fontsize, estilo.leading)
                self._curcellstyle = estilo
            escritos = pagina.__dict__.setdefault("_textos_escritos", {})        # do próprio documento: o nome interno de cada tipo de letra é dele
            chave = (valor, estilo.fontname, estilo.fontsize)
            escrito = escritos.get(chave)
            if escrito is None:
                escrito = escritos[chave] = pagina.beginText(0, 0)._formatText(valor), pagina.stringWidth(valor, estilo.fontname, estilo.fontsize)
            texto, largura = escrito
            x, y = posicao
            if estilo.alignment == "LEFT":
                x += estilo.leftPadding
            elif estilo.alignment == "RIGHT":
                x = x + tamanho[0] - estilo.rightPadding - largura
            else:
                x = x + (tamanho[0] + estilo.leftPadding - estilo.rightPadding) * 0.5 - 0.5 * largura
            pagina._code.append(f"BT 1 0 0 1 {numero(x)} {numero(y + tamanho[1] - estilo.topPadding - estilo.fontsize)} Tm {texto} T* ET")

    class Paragrafo(Paragraph):
        def wrap(self, largura, altura):
            if self.__dict__.get("_medido") != largura:
                super().wrap(largura, altura)
                self._medido = largura
            return self.width, self.height

    return Tabela, Paragrafo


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
                              for u in enderecos[:LIMITE_DE_LINKS_NO_PDF])
        if len(enderecos) > LIMITE_DE_LINKS_NO_PDF:
            ligacoes += f" e mais {len(enderecos) - LIMITE_DE_LINKS_NO_PDF}"
        return rl.ParagrafoDaTabela(ligacoes, estilos.celula)
    if rl.stringWidth(texto, FONTE_NEGRITO if negrito else FONTE, TAMANHO_DA_LETRA) <= largura - 2 * FOLGA + 0.5:
        return texto
    return rl.ParagrafoDaTabela(escape(texto), estilos.negrito if negrito else estilos.celula)


def _tabela_do_pdf(rl, estilos, tabela, exibidas, rodape, larguras):
    """A tabela do PDF: o ReportLab parte uma tabela longa página a página refazendo a tabela INTEIRA a cada página (o tempo cresce com o quadrado das linhas: um relatório de 30 mil
    linhas levava mais de 20 segundos). Aqui a tabela vira uma lista de janelas, cada uma com o título (repetido em toda página) e só as linhas que cabem na página."""
    tipos = [t for _n, t in tabela.colunas]
    cor = rl.colors.HexColor
    cabecalho = [rl.ParagrafoDaTabela(escape(texto_do_pdf(nome)), estilos.cabecalho) for nome, _t in tabela.colunas]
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

    folga_da_linha, folga_do_titulo = 2.6 + 2.6, 4 + 4
    altura_do_titulo = max(celula.wrap(larguras[c] - 2 * FOLGA, 0)[1] for c, celula in enumerate(cabecalho)) + folga_do_titulo

    def altura(linha):
        """A altura que o ReportLab dá à linha: sempre a mesma quando é só texto simples; com parágrafo (texto que quebra a linha, link), a do mais alto dela."""
        paragrafos = [celula.wrap(larguras[c] - 2 * FOLGA, 0)[1] + folga_da_linha for c, celula in enumerate(linha) if type(celula) is not str]
        if not paragrafos:
            return ALTURA_DA_LINHA
        return max(paragrafos + ([ENTRELINHA_DA_TABELA + folga_da_linha] if len(paragrafos) < len(linha) else []))

    linhas = corpo + ([linha_do_total] if linha_do_total else [])       # o total é a última linha
    alturas = [altura(linha) for linha in linhas]

    def janela(inicio, fim):
        """O título e as linhas de `inicio` a `fim`, como uma tabela só do ReportLab."""
        if fim == len(linhas) and linha_do_total:
            regras_do_fim = regras_do_total
        elif fim == len(corpo):                             # o total ficou sozinho na página seguinte: a linha azul de cima dele também fecha esta
            regras_do_fim = [("LINEBELOW", (0, -1), (-1, -1), 1.0, azul)] if linha_do_total else []
        else:
            regras_do_fim = []
        return rl.LongTable([cabecalho] + linhas[inicio:fim], colWidths=larguras, rowHeights=[altura_do_titulo] + alturas[inicio:fim], repeatRows=1, hAlign="LEFT",
                            style=rl.TableStyle(regras + regras_do_fim))

    return _tabela_em_janelas(rl, janela, altura_do_titulo, alturas, sum(larguras))


def _tabela_em_janelas(rl, janela, altura_do_titulo, alturas, largura_total):
    """O flowable da tabela inteira: `janela(a, b)` monta a tabela do ReportLab com as linhas a..b, já com a altura de cada uma em `alturas`. A cada página só as linhas que cabem nela
    viram tabela; o resto continua como outro flowable do mesmo tipo (o ReportLab o põe na página seguinte)."""
    class TabelaEmJanelas(rl.Flowable):
        def __init__(self, inicio, fim):
            super().__init__()
            self.hAlign, self._inicio, self._fim = "LEFT", inicio, fim

        def wrap(self, largura, altura):
            # nenhuma linha tem menos que ALTURA_DA_LINHA: com duas a mais do que cabem, a soma já passa da página
            self.width, self.height = largura_total, _soma_do_reportlab([altura_do_titulo] + alturas[self._inicio:min(self._fim, self._inicio + int(altura / ALTURA_DA_LINHA) + 2)])
            return self.width, self.height

        def split(self, largura, altura):
            usada, corte = altura_do_titulo, self._inicio
            while corte < self._fim and usada + alturas[corte] <= altura:
                usada, corte = usada + alturas[corte], corte + 1
            if corte == self._inicio:
                return []
            return [TabelaEmJanelas(self._inicio, corte)] + ([TabelaEmJanelas(corte, self._fim)] if corte < self._fim else [])

        def draw(self):
            tabela = janela(self._inicio, self._fim)
            tabela.wrapOn(self.canv, self.width, self.height)
            tabela._drawOn(self.canv)

    return TabelaEmJanelas(0, len(alturas))


def _soma_do_reportlab(alturas):
    """A altura de uma tabela somada como o ReportLab soma (de baixo para cima, compensando o arredondamento): a mesma até a última casa, para a quebra de página cair na mesma linha."""
    soma = resto = 0
    for altura in reversed(alturas):
        y = altura - resto
        t = soma + y
        resto, soma = (t - soma) - y, t
    return soma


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
