"""Confere o limite de tamanho (`maxlength`) dos campos de texto de uma página já montada ou de um arquivo de tela. Não é um teste: o nome não começa com "test", então o unittest não o coleta.

Regra (COD-08 da análise do frontend de 16/11/2026): todo campo de texto cujo `name` está em `app.validacao.LIMITE_POR_CAMPO` tem `maxlength` igual ao que o servidor aplica ao gravar; o modelo pede o
número com `maxlength="{{ limite_do_campo('nome-do-campo') }}"`.

    from tests.ajuda_limites import campos_com_limite_errado, campos_de_texto
    self.assertEqual(campos_com_limite_errado(corpo), [])
"""
import re

from app.validacao import LIMITE_POR_CAMPO

TIPOS_DE_TEXTO = {"text", "search", "tel", "email", "url", "textarea"}


def fim_da_tag(texto, i):
    """O índice do `>` que fecha a tag que começa em `i`, pulando aspas e os blocos {{ }} e {% %} do Jinja (que podem ter `>` dentro)."""
    j, aspas = i, None
    while j < len(texto):
        c = texto[j]
        if aspas:
            if c == aspas:
                aspas = None
        elif texto.startswith("{{", j):
            j = texto.index("}}", j) + 1
        elif texto.startswith("{%", j):
            j = texto.index("%}", j) + 1
        elif c in "\"'":
            aspas = c
        elif c == ">":
            return j
        j += 1
    raise ValueError("tag sem fim")


def campos_de_texto(texto):
    """[{tag, tipo, nome, maxlength, linha}] de cada <input> e <textarea> de texto de `texto` (HTML montado ou arquivo de tela); `maxlength` é o que está escrito (pode ser um pedido do Jinja), ou None."""
    achados, pos = [], 0
    for m in re.finditer(r"<(input|textarea)\b", texto):
        if m.start() < pos:
            continue
        fim = fim_da_tag(texto, m.start())
        pos = fim
        tag = texto[m.start():fim + 1]
        tipo = re.search(r'\btype="([^"{]*)"', tag)
        tipo = tipo.group(1).lower() if tipo else ("textarea" if m.group(1) == "textarea" else "text")
        if tipo not in TIPOS_DE_TEXTO:
            continue
        nome = re.search(r'\bname="([^"]*)"', tag)
        limite = re.search(r'\bmaxlength="([^"]*)"', tag)
        achados.append({"tag": tag, "tipo": tipo, "nome": nome.group(1) if nome else None, "maxlength": limite.group(1) if limite else None, "linha": texto[:m.start()].count("\n") + 1})
    return achados


def campos_com_limite_errado(html):
    """[(nome do campo, o que a tela escreve, o que o servidor aplica, a linha)] dos campos de uma página MONTADA cujo `maxlength` falta ou difere do servidor; vazio = todos certos."""
    errados = []
    for c in campos_de_texto(html):
        esperado = LIMITE_POR_CAMPO.get(c["nome"])
        if esperado is not None and c["maxlength"] != str(esperado):
            errados.append((c["nome"], c["maxlength"], esperado, c["linha"]))
    return errados
