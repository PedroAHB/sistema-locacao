"""Ajuda dos testes que conferem o JavaScript das telas. Não é um teste: o nome não começa com "test", então o unittest não o coleta.

Desde a Fase 6 o JavaScript não fica dentro das telas: mora em app/static/js/ e a tela só aponta para ele (`<script src="/static/js/x.js">`). Um teste que quer ver
"o que a tela faz" lê a tela JUNTO com os arquivos .js que ela carrega (e os das telas parciais que ela inclui):

    from tests.ajuda_js import com_o_javascript, ler_tela, js
    html = com_o_javascript(corpo_da_resposta)      # uma tela já montada (com os arquivos .js que ela carrega)
    fonte = ler_tela("calculadora.html")            # o arquivo da tela, com os .js dela
    base = js("base.js")                            # um arquivo .js só
"""
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TEMPLATES = RAIZ / "app" / "templates"
JS = RAIZ / "app" / "static" / "js"


def js(nome):
    return (JS / nome).read_text(encoding="utf-8")


def com_o_javascript(texto, _vistos=None):
    """O texto da tela mais, em seguida, o conteúdo de cada arquivo .js que ela carrega (e das telas parciais que ela inclui com {% include %})."""
    vistos = _vistos if _vistos is not None else set()
    partes = [texto]
    for nome in re.findall(r'<script[^>]*\ssrc="/static/js/([\w.\-]+\.js)"', texto):
        if nome not in vistos:
            vistos.add(nome)
            partes.append(js(nome))
    for parcial in re.findall(r'\{%\s*include\s+"([\w.\-]+\.html)"', texto):
        if (TEMPLATES / parcial).exists() and parcial not in vistos:
            vistos.add(parcial)
            partes.append(com_o_javascript((TEMPLATES / parcial).read_text(encoding="utf-8"), vistos))
    return "\n".join(partes)


def ler_tela(nome):
    """O arquivo de uma tela (app/templates/<nome>) com o JavaScript que ela carrega."""
    return com_o_javascript((TEMPLATES / nome).read_text(encoding="utf-8"))


ATRIBUTO_DE_EVENTO = re.compile(r"""\son[a-z]+\s*=\s*["']""", re.I)


def problemas_do_javascript(html, validar_json=True):
    """O que há de errado, quanto ao JavaScript, numa tela (pronta, ou o arquivo dela com `validar_json=False`): código dentro do HTML (bloco <script> sem src, atributo
    onclick/onchange/onsubmit..., endereço javascript:) e bloco de dados que não é um JSON válido. Lista vazia = a tela está como a Fase 6 deixou."""
    problemas = []
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        atributos, corpo = m.group(1), m.group(2)
        if re.search(r"\bsrc\s*=", atributos):
            if corpo.strip():
                problemas.append("<script src=...> com código escrito dentro")
        elif re.search(r'type\s*=\s*"application/json"', atributos):
            if validar_json:
                try:
                    json.loads(corpo)
                except ValueError as erro:
                    problemas.append(f"bloco de dados que não é um JSON válido ({erro})")
        else:
            problemas.append("bloco <script> com código dentro da tela: o JavaScript mora em app/static/js/")
    for m in ATRIBUTO_DE_EVENTO.finditer(html):
        problemas.append(f"atributo de evento dentro da tela:{m.group(0).strip()[:30]}")
    if re.search(r"""(href|action|src)\s*=\s*["']\s*javascript:""", html, re.I):
        problemas.append("endereço javascript: dentro da tela")
    return problemas
