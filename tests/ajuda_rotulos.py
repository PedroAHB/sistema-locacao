"""Confere os rótulos de campos de uma página já montada (HTML). Não é um teste: o nome não começa com "test", então o unittest não o coleta.

- todo <label for="x"> aponta para um campo (id="x") que existe na mesma página;
- nenhum id aparece duas vezes na mesma página (com id repetido, o rótulo e o leitor de tela se confundem sobre qual é o campo).
"""
import re
from collections import Counter


def problemas_de_rotulos(html):
    """(rótulos que apontam para um id que não existe, ids repetidos) de uma página; as duas listas vazias = tudo certo."""
    ids = re.findall(r'<(?!label\b)[a-z][^>]*?\sid="([^"{]+)"', html)
    todos = set(re.findall(r'\sid="([^"{]+)"', html))
    repetidos = sorted(i for i, n in Counter(ids).items() if n > 1)
    sem_campo = sorted({f for f in re.findall(r'<label\b[^>]*\sfor="([^"{]+)"', html) if f not in todos})
    return sem_campo, repetidos
