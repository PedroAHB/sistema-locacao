"""As outras saídas do mesmo documento montado em `Documento` (app/documento_word.py): a PRÉVIA em HTML, que a tela mostra antes de exportar, e o PDF. O Word, a prévia e o PDF saem dos MESMOS
elementos (título, parágrafo, tabela), então dizem sempre a mesma coisa: o que a pessoa vê na prévia é o que baixa.

- prévia: um trecho de HTML (a "folha") sem script e sem <style>, só com classes `df-*` do style.css e estilo no próprio elemento (a política de segurança do sistema aceita os dois). Todo texto
  entra escapado. Não se usa PDF embutido na tela de propósito: a política do sistema (object-src 'none', X-Frame-Options DENY) barra PDF dentro de moldura;
- PDF (ReportLab, o mesmo do Excel/PDF dos relatórios): A4 em pé, margens de 2 cm, cabeçalho e rodapé com "Página x de y", título e cabeçalho da tabela como no Word. Usa o alfabeto do Windows
  (Windows-1252) do tipo de letra padrão do PDF: o que não existe nele vira "?", exceto o sinal de menos e a seta, que viram "-" e "->".
"""
import io
import re
from html import escape as escapar_html
from types import SimpleNamespace
from xml.sax.saxutils import escape as escapar_xml

from app.documento_word import COR_DA_LINHA, COR_DO_TITULO, FUNDO_DA_FAIXA, FUNDO_DO_CABECALHO, LARGURA_UTIL, Celula, T, texto_limpo
from app.exportacao import BibliotecaAusente, _canvas_numerado, _reportlab

_COR = re.compile(r"^[0-9A-Fa-f]{6}$")
_ALINHAMENTO = {"left": "esq", "center": "centro", "right": "dir"}
_SUBSTITUICOES_DO_PDF = {"−": "-", "→": "->", " ": " ", " ": " ", " ": " "}       # o que o alfabeto do PDF padrão não tem e tem um parecido


def _partes(valor):
    """O conteúdo de um parágrafo ou de uma célula como lista de T (aceita texto, número, None, T ou lista deles)."""
    if isinstance(valor, (list, tuple)):
        return [p if isinstance(p, T) else T(p) for p in valor]
    return [valor if isinstance(valor, T) else T(valor)]


def _cor(valor):
    return valor if valor and _COR.match(str(valor)) else None


def _alinhamentos(colunas):
    return [c[2] if len(c) > 2 and c[2] else "left" for c in colunas]


# ------------------------------------------------------------------------------------------------------------------------ prévia em HTML
def _html_partes(partes, negrito=False, tamanho=None, cor=None):
    saida = []
    for t in _partes(partes):
        texto = "<br>".join(escapar_html(p) for p in texto_limpo(t.texto).split("\n"))
        classes = (["df-b"] if negrito or t.negrito else []) + (["df-i"] if t.italico else [])
        estilos = []
        if _cor(t.cor or cor):
            estilos.append(f"color:#{t.cor or cor}")
        if t.tamanho or tamanho:
            estilos.append(f"font-size:{(t.tamanho or tamanho) / 2:g}pt")
        if classes or estilos:
            atributos = (' class="' + " ".join(classes) + '"' if classes else "") + (' style="' + ";".join(estilos) + '"' if estilos else "")
            texto = f"<span{atributos}>{texto}</span>"
        saida.append(texto)
    return "".join(saida)


def _html_do_paragrafo(a):
    estilos = (([f"margin-top:{a['antes'] / 20:g}pt"] if a["antes"] is not None else []) + ([f"margin-bottom:{a['depois'] / 20:g}pt"] if a["depois"] is not None else []))
    classe = "df-p" + (f" df-{_ALINHAMENTO[a['alinhamento']]}" if a["alinhamento"] in _ALINHAMENTO else "")
    estilo = f' style="{";".join(estilos)}"' if estilos else ""
    return f'<p class="{classe}"{estilo}>{_html_partes(a["partes"], a["negrito"], a["tamanho"], a["cor"])}</p>'


def _html_da_tabela(a):
    colunas, pesos = a["colunas"], [c[1] for c in a["colunas"]]
    alinhar = _alinhamentos(colunas)

    def linha(celulas, cabecalho=False, e_total=False):
        saida, posicao = [], 0
        for item in celulas:
            c = item if isinstance(item, Celula) else Celula(item)
            alinhamento = c.alinhamento or alinhar[min(posicao, len(alinhar) - 1)]
            classes = f"df-{_ALINHAMENTO.get(alinhamento, 'esq')}"
            fundo = c.fundo if _cor(c.fundo) else None
            estilo = f' style="background:#{fundo}"' if fundo else ""
            span = f' colspan="{c.ocupa}"' if c.ocupa > 1 else ""
            tag = "th" if cabecalho else "td"
            saida.append(f'<{tag} class="{classes}"{span}{estilo}>{_html_partes(c.partes, c.negrito or cabecalho or e_total)}</{tag}>')
            posicao += c.ocupa
        return ('<tr class="df-total">' if e_total else "<tr>") + "".join(saida) + "</tr>"

    grupo = "<colgroup>" + "".join(f'<col style="width:{100 * p / sum(pesos):.2f}%">' for p in pesos) + "</colgroup>"
    cabecalho = "<thead>" + linha([c[0] for c in colunas], cabecalho=True) + "</thead>" if a["com_cabecalho"] else ""
    corpo = "".join(linha(celulas) for celulas in a["linhas"]) + (linha(a["total"], e_total=True) if a["total"] is not None else "")
    classe = "df-tabela" + (" df-bordas" if a["bordas"] else "")
    return f'<table class="{classe}" style="font-size:{a["tamanho"] / 2:g}pt">{grupo}{cabecalho}<tbody>{corpo}</tbody></table>'


def para_html(doc):
    """A "folha" do documento em HTML: cabeçalho, o corpo na ordem em que foi montado e o rodapé (com "Prévia" no lugar de "Página x de y")."""
    corpo = []
    for item in doc.itens:
        tipo = item[0]
        if tipo == "titulo":
            corpo.append(f'<h{item[2] + 1} class="df-titulo df-t{item[2]}">{_html_partes(item[1])}</h{item[2] + 1}>')
        elif tipo == "paragrafo":
            corpo.append(_html_do_paragrafo(item[1]))
        elif tipo == "tabela":
            corpo.append(_html_da_tabela(item[1]))
        elif tipo == "quebra":
            corpo.append('<hr class="df-quebra">')
    esquerda, direita = doc.cabecalho
    return (f'<div class="df-folha"><div class="df-cabecalho"><span>{escapar_html(esquerda)}</span><span>{escapar_html(direita)}</span></div>'
            f'{"".join(corpo)}<div class="df-rodape"><span>{escapar_html(doc.rodape_esquerda)}</span><span>Prévia</span></div></div>')


# ------------------------------------------------------------------------------------------------------------------------ PDF
def _texto_do_pdf(valor):
    """O texto como o PDF o escreve: sem caractere de controle, com os sinais parecidos no lugar dos que o alfabeto do PDF não tem, e só com o alfabeto do Windows (o resto vira "?")."""
    texto = texto_limpo(valor)
    for de, para in _SUBSTITUICOES_DO_PDF.items():
        texto = texto.replace(de, para)
    return texto.encode("cp1252", "replace").decode("cp1252")


def _marcacao_do_pdf(partes, negrito=False, tamanho=None, cor=None):
    """O texto do parágrafo ou da célula na marcação do ReportLab (<b>, <i>, <font>, <br/>), com o texto escapado. `tamanho` e T.tamanho vêm em meios pontos, como no Word."""
    saida = []
    for t in _partes(partes):
        texto = "<br/>".join(escapar_xml(_texto_do_pdf(p)) for p in texto_limpo(t.texto).split("\n"))
        if negrito or t.negrito:
            texto = f"<b>{texto}</b>"
        if t.italico:
            texto = f"<i>{texto}</i>"
        atributos = (f' color="#{t.cor or cor}"' if _cor(t.cor or cor) else "") + (f' size="{(t.tamanho or tamanho) / 2:g}"' if (t.tamanho or tamanho) else "")
        saida.append(f"<font{atributos}>{texto}</font>" if atributos else texto)
    return "".join(saida)


def _estilos_do_pdf(rl_estilo, cores):
    base = rl_estilo("base", fontName="Helvetica", fontSize=10, leading=12.5, textColor=cores.HexColor("#1A1F2B"), spaceAfter=4, splitLongWords=1)
    titulo = lambda nome, tamanho, antes, depois, cor, **mais: rl_estilo(nome, parent=base, fontName="Helvetica-Bold", fontSize=tamanho, leading=tamanho * 1.2, spaceBefore=antes, spaceAfter=depois,
                                                                         textColor=cores.HexColor("#" + cor), keepWithNext=1, **mais)
    return SimpleNamespace(base=base, titulos={0: titulo("t0", 22, 0, 3, COR_DO_TITULO), 1: titulo("t1", 15, 16, 6, COR_DO_TITULO),
                                               2: titulo("t2", 12, 14, 4, COR_DO_TITULO, backColor=cores.HexColor("#" + FUNDO_DA_FAIXA), borderPadding=(3, 4, 3, 4), leftIndent=4, rightIndent=4),
                                               3: titulo("t3", 10.5, 8, 3, "404040")})


def _paragrafo_do_pdf(a, estilos, rl_estilo, Paragraph):
    extras = {"fontSize": a["tamanho"] / 2, "leading": a["tamanho"] / 2 * 1.25} if a["tamanho"] else {}
    extras.update(spaceBefore=a["antes"] / 20 if a["antes"] is not None else 0, spaceAfter=a["depois"] / 20 if a["depois"] is not None else 4,
                  alignment={"left": 0, "center": 1, "right": 2}.get(a["alinhamento"], 0), keepWithNext=1 if a["manter_com_proximo"] else 0)
    return Paragraph(_marcacao_do_pdf(a["partes"], a["negrito"], None, a["cor"]), rl_estilo("p", parent=estilos.base, **extras))


def _tabela_do_pdf(a, estilos, rl_estilo, cores, Paragraph, Table, TableStyle, KeepTogether, Spacer):
    """A tabela do documento: as larguras seguem os pesos, o cabeçalho se repete em cada página, uma célula que ocupa várias colunas é juntada, a linha do total vem em negrito com uma linha acima."""
    colunas, pesos, alinhar, tamanho = a["colunas"], [c[1] for c in a["colunas"]], _alinhamentos(a["colunas"]), a["tamanho"] / 2
    largura = LARGURA_UTIL / 20
    larguras = [largura * p / sum(pesos) for p in pesos]
    dados, juntar, fundos, cinza = [], [], [], cores.HexColor("#" + COR_DA_LINHA)

    def linha(celulas, numero, cabecalho=False, e_total=False):
        saida, posicao = [], 0
        for item in celulas:
            c = item if isinstance(item, Celula) else Celula(item)
            alinhamento = c.alinhamento or alinhar[min(posicao, len(alinhar) - 1)]
            estilo = rl_estilo("c", parent=estilos.base, fontSize=tamanho, leading=tamanho * 1.25, spaceAfter=0, alignment={"left": 0, "center": 1, "right": 2}.get(alinhamento, 0))
            saida.append(Paragraph(_marcacao_do_pdf(c.partes, c.negrito or cabecalho or e_total), estilo))
            saida += [""] * (c.ocupa - 1)
            if c.ocupa > 1:
                juntar.append(("SPAN", (posicao, numero), (posicao + c.ocupa - 1, numero)))
            if _cor(c.fundo):
                fundos.append(("BACKGROUND", (posicao, numero), (posicao + c.ocupa - 1, numero), cores.HexColor("#" + c.fundo)))
            posicao += c.ocupa
        dados.append(saida + [""] * (len(colunas) - len(saida)))

    if a["com_cabecalho"]:
        linha([c[0] for c in colunas], 0, cabecalho=True)
    for celulas in a["linhas"]:
        linha(celulas, len(dados))
    if a["total"] is not None:
        linha(a["total"], len(dados), e_total=True)
    if not dados:
        return []
    estilo_da_tabela = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2)] + juntar + fundos
    if a["bordas"]:
        estilo_da_tabela += [("LINEABOVE", (0, 0), (-1, 0), 0.5, cinza), ("LINEBELOW", (0, 0), (-1, -1), 0.5, cinza)]
    if a["com_cabecalho"]:
        estilo_da_tabela.append(("BACKGROUND", (0, 0), (-1, 0), cores.HexColor("#" + FUNDO_DO_CABECALHO)))
    if a["total"] is not None:
        estilo_da_tabela.append(("LINEABOVE", (0, len(dados) - 1), (-1, len(dados) - 1), 1, cores.HexColor("#7F7F7F")))
    tabela = Table(dados, colWidths=larguras, repeatRows=1 if a["com_cabecalho"] else 0, splitInRow=1)
    tabela.setStyle(TableStyle(estilo_da_tabela))
    espaco = Spacer(1, 6)
    return [KeepTogether([tabela, espaco])] if a["manter_com_proximo"] else [tabela, espaco]


def _moldura_do_pdf(doc, cores, largura_pagina, altura_pagina):
    esquerda_x, direita_x = 2 * 28.3465, largura_pagina - 2 * 28.3465
    esquerda, direita = _texto_do_pdf(" ".join(doc.cabecalho[0].split())), _texto_do_pdf(" ".join(doc.cabecalho[1].split()))
    rodape = _texto_do_pdf(" ".join(doc.rodape_esquerda.split()))

    def desenhar(pagina, numero, total):
        pagina.setFillColor(cores.HexColor("#595959"))
        pagina.setStrokeColor(cores.HexColor("#7F7F7F"))
        pagina.setLineWidth(0.5)
        pagina.setFont("Helvetica", 8)
        pagina.drawString(esquerda_x, altura_pagina - 30, esquerda)
        pagina.drawRightString(direita_x, altura_pagina - 30, direita)
        pagina.line(esquerda_x, altura_pagina - 34, direita_x, altura_pagina - 34)
        pagina.line(esquerda_x, 44, direita_x, 44)
        pagina.drawString(esquerda_x, 32, rodape)
        pagina.drawRightString(direita_x, 32, f"Página {numero} de {total}")
    return desenhar


def para_pdf(doc, comprimir=True):
    """O documento como PDF A4 em pé (bytes). `comprimir=False` deixa o conteúdo legível (só os testes usam). Sem o ReportLab neste computador, levanta BibliotecaAusente."""
    rl = _reportlab()
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError as erro:
        raise BibliotecaAusente("ReportLab (PDF)") from erro
    largura_pagina, altura_pagina = A4
    estilos = _estilos_do_pdf(ParagraphStyle, rl.colors)
    historia = []
    for item in doc.itens:
        tipo = item[0]
        if tipo == "titulo":
            historia.append(Paragraph(_marcacao_do_pdf(item[1]), estilos.titulos[item[2]]))
        elif tipo == "paragrafo":
            historia.append(_paragrafo_do_pdf(item[1], estilos, ParagraphStyle, Paragraph))
        elif tipo == "tabela":
            historia += _tabela_do_pdf(item[1], estilos, ParagraphStyle, rl.colors, Paragraph, Table, TableStyle, KeepTogether, Spacer)
        elif tipo == "quebra":
            historia.append(PageBreak())
    saida = io.BytesIO()
    margem = 2 * 28.3465
    pdf = BaseDocTemplate(saida, pagesize=A4, leftMargin=margem, rightMargin=margem, topMargin=2.5 * 28.3465, bottomMargin=margem, title=_texto_do_pdf(doc.titulo_do_arquivo),
                          author=_texto_do_pdf(doc.autor) or "Sistema de Locação", subject=_texto_do_pdf(doc.titulo_do_arquivo), pageCompression=1 if comprimir else 0)
    pdf.addPageTemplates([PageTemplate(id="pagina", frames=[Frame(margem, margem, largura_pagina - 2 * margem, altura_pagina - 4.5 * 28.3465, leftPadding=0, rightPadding=0, topPadding=0,
                                                                  bottomPadding=0)])])
    pdf.build(historia or [Spacer(1, 1)], canvasmaker=_canvas_numerado(rl, _moldura_do_pdf(doc, rl.colors, largura_pagina, altura_pagina)))
    return saida.getvalue()
