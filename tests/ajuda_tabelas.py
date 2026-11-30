"""Confere se toda tabela de uma página (já montada) ou de um arquivo de tela tem CÉLULA DE CABEÇALHO (`<th>`), o que o leitor de tela usa para dizer a que cada valor se refere. Não é um teste: o nome
não começa com "test", então o unittest não o coleta.

Regra (ACE-04 da análise do frontend de 16/11/2026): toda tabela tem pelo menos um `<th>`. Numa tabela de lista o cabeçalho fica no `<thead>`; numa tabela pequena de "rótulo e valor" (duas colunas, sem
cabeçalho à vista) a primeira coluna é o cabeçalho da linha, `<th scope="row">`, com a mesma aparência de uma célula comum. A única exceção é a tabela que só mostra a mensagem de lista vazia (uma
célula `.table-empty`): não há valor para dizer a que se refere.

    from tests.ajuda_tabelas import tabelas_sem_cabecalho
    self.assertEqual(tabelas_sem_cabecalho(corpo), [])
"""
from html.parser import HTMLParser


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabelas = []              # [{"tag": o texto da tag, "th": n, "td": n, "td_vazios": n (células .table-empty), "linha": n}]
        self._abertas = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            t = {"tag": "<table" + "".join(f' {k}="{v}"' for k, v in a.items() if k in ("id", "class")) + ">", "th": 0, "td": 0, "td_vazios": 0, "linha": self.getpos()[0]}
            self.tabelas.append(t)
            self._abertas.append(t)
        elif self._abertas:
            t = self._abertas[-1]
            if tag == "th":
                t["th"] += 1
            elif tag == "td":
                t["td"] += 1
                if "table-empty" in (a.get("class") or "").split():
                    t["td_vazios"] += 1

    def handle_endtag(self, tag):
        if tag == "table" and self._abertas:
            self._abertas.pop()


def tabelas_sem_cabecalho(html):
    """[(a tag da tabela, a linha do arquivo)] das tabelas de `html` sem nenhum `<th>` (fora a que só mostra a mensagem de lista vazia); lista vazia = todas certas."""
    leitor = _Leitor()
    leitor.feed(html)
    leitor.close()
    return [(t["tag"], t["linha"]) for t in leitor.tabelas if t["th"] == 0 and not (t["td"] and t["td"] == t["td_vazios"])]
