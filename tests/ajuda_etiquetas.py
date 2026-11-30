"""Confere se toda etiqueta colorida de uma página (já montada) tem também a classe-base `pill`. Não é um teste: não começa com "test", então o unittest não o coleta.

Regra (ACE-06 da análise do frontend de 16/11/2026): a forma da etiqueta (altura, canto, e a borda do alto contraste do Windows) está em `.pill`; as cores (`pill-ok`, `pill-warn`, `pill-bad`,
`pill-info`, `pill-muted`) só pintam. Uma cor sem a `pill` ao lado não tem forma nenhuma, e no alto contraste (que tira as cores) o texto ficaria solto.

    from tests.ajuda_etiquetas import etiquetas_sem_forma
    self.assertEqual(etiquetas_sem_forma(corpo), [])
"""
from html.parser import HTMLParser

CORES = {"pill-ok", "pill-warn", "pill-bad", "pill-info", "pill-muted"}


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sem_forma = []            # [(a tag, a linha da página)]
        self.total = 0                 # quantas etiquetas coloridas a página tem

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        if CORES & set(classes):
            self.total += 1
            if "pill" not in classes:
                self.sem_forma.append((f'<{tag} class="{" ".join(classes)}">', self.getpos()[0]))


def _ler(html):
    leitor = _Leitor()
    leitor.feed(html)
    leitor.close()
    return leitor


def etiquetas_sem_forma(html):
    """[(a tag, a linha da página)] das etiquetas coloridas de `html` que não levam `pill`; lista vazia = todas certas."""
    return _ler(html).sem_forma


def total_de_etiquetas(html):
    """Quantas etiquetas coloridas `html` tem (para os testes provarem que olharam alguma)."""
    return _ler(html).total
