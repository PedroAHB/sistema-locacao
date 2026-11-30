"""Lê o HTML de uma página já montada, tag por tag, e acusa o que o navegador esconde: tag que abre e não fecha, `</div>` a mais, formulário dentro de formulário. Não é um teste: não começa com
"test", então o unittest não o coleta.

Origem (COD-02 da análise do frontend de 16/11/2026): em 12/11/2026 um `</div>` ficou faltando no cabeçalho da Fila de revisão; o resto da página (a busca, os filtros, o guia) passou a ficar DENTRO
do cabeçalho, que alinha os filhos lado a lado, e a tela abriu com a metade da esquerda vazia. Os testes do conteúdo não viam isso, porque o texto estava todo lá. A leitura nasceu só para a Fila;
agora vale para toda tela que o teste de abertura monta (`tests/test_abertura_de_todas_as_telas.py`).

    from tests.ajuda_html import problemas_de_estrutura
    self.assertEqual(problemas_de_estrutura(corpo), [])
"""
import re
from html.parser import HTMLParser

VAZIAS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"}
FECHA_SOZINHA = {"option"}                                        # em HTML o </option> é opcional (o cadastro de equipamento escreve a lista sem ele): o próximo irmão ou o fim da lista fecha


class Estrutura(HTMLParser):
    """Lê o HTML e anota: as tags que ficaram sem par, os formulários dentro de formulários e os filhos diretos de cada `.page-head`."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pilha, self.erros, self.filhos_do_cabecalho = [], [], []

    def handle_starttag(self, tag, atributos):
        if tag in VAZIAS:
            return
        classes = (dict(atributos).get("class") or "").split()
        while tag in FECHA_SOZINHA and self.pilha and self.pilha[-1]["tag"] == tag:
            self.pilha.pop()
        if tag == "form" and any(p["tag"] == "form" for p in self.pilha):
            self.erros.append(f"<form> na linha {self.getpos()[0]} está dentro de outro formulário (o navegador ignora o de dentro)")
        if self.pilha and self.pilha[-1]["cabecalho"]:
            self.filhos_do_cabecalho[-1].append(tag)
        self.pilha.append({"tag": tag, "linha": self.getpos()[0], "cabecalho": tag == "div" and "page-head" in classes})
        if self.pilha[-1]["cabecalho"]:
            self.filhos_do_cabecalho.append([])

    def handle_startendtag(self, tag, atributos):                 # <path ... /> e parecidos: abre e fecha na mesma tag
        pass

    def handle_endtag(self, tag):
        if tag in VAZIAS:
            return
        while self.pilha and self.pilha[-1]["tag"] in FECHA_SOZINHA and tag != self.pilha[-1]["tag"]:
            self.pilha.pop()
        if not self.pilha or self.pilha[-1]["tag"] != tag:
            esperava = self.pilha[-1] if self.pilha else None
            self.erros.append(f"</{tag}> na linha {self.getpos()[0]} não combina com o que está aberto ({esperava['tag'] + ' da linha ' + str(esperava['linha']) if esperava else 'nada'})")
            return
        self.pilha.pop()

    def sobrou(self):
        return [f"<{p['tag']}> da linha {p['linha']} nunca fecha" for p in self.pilha]


def conteudo(corpo):
    """O que está dentro do `<main id="conteudo">`; levanta AssertionError se a tela não tem esse bloco."""
    achado = re.search(r'<main id="conteudo"[^>]*>(.*?)</main>', corpo, re.S)
    assert achado, "a tela não tem o <main id=conteudo>"
    return achado.group(1)


def estrutura_de(corpo):
    """A leitura do `<main id="conteudo">` de uma tela (a que a Fila usa)."""
    e = Estrutura()
    e.feed(conteudo(corpo))
    e.close()
    return e


def estrutura_da_pagina(corpo):
    """A leitura da página INTEIRA, de `<body>` a `</body>` (menu, conteúdo e rodapé); sem `<body>` (não deveria), lê tudo."""
    achado = re.search(r"<body\b[^>]*>(.*)</body>", corpo, re.S)
    e = Estrutura()
    e.feed(achado.group(1) if achado else corpo)
    e.close()
    return e


def problemas_de_estrutura(corpo):
    """Lista de frases com o que está errado no HTML de `corpo` (tag sem par, formulário dentro de formulário, cabeçalho de página com mais de 2 filhos); lista vazia = estrutura certa."""
    e = estrutura_da_pagina(corpo)
    problemas = list(e.erros) + e.sobrou()
    for filhos in e.filhos_do_cabecalho:
        if len(filhos) > 2:
            problemas.append(f"o cabeçalho da página tem filhos demais ({filhos}): o resto da página ficou dentro dele")
        if "form" in filhos:
            problemas.append("um formulário ficou dentro do cabeçalho da página")
    return problemas
