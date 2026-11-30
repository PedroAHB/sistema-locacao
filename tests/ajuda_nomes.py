"""Confere se todo campo e todo botão de uma página (já montada) ou de um arquivo de tela tem NOME PRÓPRIO, o nome que o leitor de tela lê. Não é um teste: o nome não começa com "test", então o
unittest não o coleta.

Regra (ACE-02 da análise do frontend de 16/11/2026): o nome vem de um `<label>` (`for`, em volta do campo, ou o rótulo de um `.field` com um campo só, que o `base.js` liga sozinho), de um
`aria-label` ou de um `aria-labelledby`; um botão pode também ter texto dentro dele. O texto de exemplo (`placeholder`) e o texto de passar o mouse (`title`) NÃO contam: o exemplo some quando se
começa a digitar, e o `title` só aparece para quem usa o mouse.

O que fica de fora: campo `hidden`, `submit`, `button`, `reset`, `image` (o botão tem o `value` como nome) e o que está escondido do leitor de tela de propósito (`aria-hidden="true"`, como o usuário
falso da tela Minha conta e o espelho escondido do botão "Controlar horímetro").

    from tests.ajuda_nomes import controles_sem_nome
    self.assertEqual(controles_sem_nome(corpo), [])
"""
from html.parser import HTMLParser

CAMPOS_SEM_TEXTO = {"hidden", "submit", "button", "reset", "image"}
VAZIOS = {"input", "br", "img", "hr", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


class _Elemento:
    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.texto = tag, attrs, ""
        self.tem_campo = False                       # (só para <label>) tem um campo dentro, ou seja, é um rótulo "em volta"


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.controles = []                  # [{tag, attrs, rotulos_em_volta, campos_em_volta (os .field abertos), botao (o _Elemento)}]
        self.rotulos_por_for = {}            # id do campo -> texto dos <label for=...>
        self.textos_por_id = {}              # id -> texto (para aria-labelledby)
        self.fields = []                     # cada .field: {"rotulos": [_Elemento sem campo dentro], "controles": [controle fora de rótulo e sem hidden]}
        self._pilha = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        e = _Elemento(tag, a)
        if tag == "div" and "field" in (a.get("class") or "").split():
            e.field = {"rotulos": [], "controles": []}
            self.fields.append(e.field)
        eh_campo = tag in ("select", "textarea") or (tag == "input" and (a.get("type") or "text").lower() not in CAMPOS_SEM_TEXTO)
        if eh_campo or tag == "button":
            em_volta = [x for x in self._pilha if x.tag == "label"]
            controle = {"tag": tag, "attrs": a, "rotulos_em_volta": em_volta, "elemento": e,
                        "escondido": a.get("aria-hidden") == "true" or any(x.attrs.get("aria-hidden") == "true" for x in self._pilha)}
            self.controles.append(controle)
            for x in em_volta:
                x.tem_campo = True
            if eh_campo and not em_volta and "hidden" not in a:
                for x in self._pilha:
                    if hasattr(x, "field"):
                        x.field["controles"].append(controle)
        if tag not in VAZIOS:
            self._pilha.append(e)

    def handle_endtag(self, tag):
        for i in range(len(self._pilha) - 1, -1, -1):
            if self._pilha[i].tag == tag:
                e = self._pilha.pop(i)
                texto = " ".join(e.texto.split())
                if tag == "label":
                    para = e.attrs.get("for")
                    if para:
                        self.rotulos_por_for[para] = (self.rotulos_por_for.get(para, "") + " " + texto).strip()
                    if not e.tem_campo:
                        for x in self._pilha:
                            if hasattr(x, "field"):
                                x.field["rotulos"].append(e)
                if e.attrs.get("id"):
                    self.textos_por_id[e.attrs["id"]] = texto
                if self._pilha:
                    self._pilha[-1].texto += " " + e.texto
                break

    def handle_data(self, dados):
        if self._pilha:
            self._pilha[-1].texto += dados


def _texto(e):
    return " ".join(e.texto.split())


def controles_sem_nome(html):
    """[(a tag do campo ou botão, o que ele tem no lugar do nome)] dos controles de `html` sem nome próprio; lista vazia = todos certos."""
    leitor = _Leitor()
    leitor.feed(html)
    leitor.close()
    ligados_pelo_field = set()                       # o que o base.js liga sozinho: .field com UM campo (fora de rótulo) e um rótulo à parte, que ainda não tem `for`
    for f in leitor.fields:
        if len(f["controles"]) == 1 and f["rotulos"]:
            c, r = f["controles"][0], f["rotulos"][0]
            if not (c["attrs"].get("aria-label") or c["attrs"].get("aria-labelledby")) and not r.attrs.get("for") and _texto(r):
                ligados_pelo_field.add(id(c))
    problemas = []
    for c in leitor.controles:
        a = c["attrs"]
        if c["escondido"] or (a.get("aria-label") or "").strip():
            continue
        ligados = (a.get("aria-labelledby") or "").split()
        if ligados and all(leitor.textos_por_id.get(i) for i in ligados):
            continue
        if c["tag"] == "button":
            if _texto(c["elemento"]):
                continue
        else:
            if a.get("id") and leitor.rotulos_por_for.get(a["id"], "").strip():
                continue
            if any(_texto(r) for r in c["rotulos_em_volta"]) or id(c) in ligados_pelo_field:
                continue
        sobra = [f'{k}="{a[k]}"' for k in ("placeholder", "title") if a.get(k)]
        tag = f'<{c["tag"]}' + "".join(f' {k}="{v}"' for k, v in a.items() if k in ("type", "name", "id", "class")) + ">"
        problemas.append((tag, "só " + " e ".join(sobra) if sobra else "sem nome nenhum"))
    return problemas
