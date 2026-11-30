"""Confere o papel dos avisos (.flash) de uma página já montada, ou de um arquivo de tela. Não é um teste: o nome não começa com "test", então o unittest não o coleta.

Regra (ACE-01 da análise do frontend de 16/11/2026): todo aviso leva o papel que o leitor de tela anuncia: `role="alert"` (lido na hora) no vermelho (.danger, a recusa) e `role="alert"` ou
`role="status"` (lido com calma) nos outros. Um aviso sem papel é só texto na tela: quem não enxerga não fica sabendo que salvou ou que deu erro.

    from tests.ajuda_avisos import avisos_sem_papel
    self.assertEqual(avisos_sem_papel(corpo), [])
"""
import re

TAG = re.compile(r"<[a-zA-Z][a-zA-Z0-9]*\b[^>]*>")


def avisos_sem_papel(html):
    """[(a tag, o que falta)] dos avisos de `html` sem o papel certo; lista vazia = todos certos.

    - `class` com `flash` sozinho como uma das palavras (`flashy` e `u-flash` não contam);
    - sem `role`: falta o papel;
    - um aviso que a tela escreve como `danger` (ou, no arquivo da tela, qualquer aviso com `danger` escrito) tem de ser `role="alert"`;
    - o aviso de tipo variável (`class="flash {{ flash.tipo }}"`, no arquivo da tela) tem de escolher o papel pelo tipo: `'alert' if flash.tipo == 'danger' else 'status'`.
    """
    problemas = []
    for tag in TAG.findall(html):
        classe = re.search(r'\sclass="([^"]*)"', tag)
        if not classe or "flash" not in classe.group(1).split():
            continue
        papel = re.search(r'\srole="([^"]*)"', tag)
        if not papel:
            problemas.append((tag, "sem role"))
            continue
        valor = papel.group(1)
        if "{{" in classe.group(1):
            if not ("'alert' if flash.tipo == 'danger' else 'status'" in valor):
                problemas.append((tag, "o tipo varia: o papel tem de sair do tipo (alert no danger, status nos outros)"))
        elif valor not in ("alert", "status"):
            problemas.append((tag, f'role="{valor}" não é alert nem status'))
        elif "danger" in classe.group(1).split() and valor != "alert":
            problemas.append((tag, "o vermelho tem de ser role=\"alert\""))
    return problemas
