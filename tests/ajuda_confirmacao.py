"""Ajuda dos testes da confirmação de quem apaga, cancela ou desfaz (COD-05 da análise do frontend de 16/11/2026). Não é um teste: o nome não começa com "test", então o unittest não o coleta.

O servidor só faz uma ação de apagar, cancelar ou desfazer se o pedido trouxer `confirmado=1` (app/confirmacao.py); quem põe o campo é o `base.js`, depois do OK da janela. Então:

- um teste que quer SIMULAR a pessoa que respondeu OK usa `_pedido`, que já manda o campo nas rotas que o exigem (ver tests/ajuda_servidor.py); para provar a recusa, manda `{"confirmado": ""}`;
- toda tela montada tem de ter a pergunta (`data-confirma` não vazio) em cada botão que apaga, cancela ou desfaz: sem ela o botão ficaria sem saída (o servidor recusa e o script não
  ofereceria o OK).

    from tests.ajuda_confirmacao import botoes_de_apagar_sem_pergunta, com_confirmacao, rotas_com_confirmacao
"""
import re
from functools import lru_cache
from html.parser import HTMLParser

from app.confirmacao import CAMPO_DE_CONFIRMACAO, exigir_confirmacao
from app.main import app

DESTINO_QUE_APAGA = re.compile(r"/(excluir|cancelar|desfazer)(\?.*)?$")


def _rotas_com_o_que_elas_exigem(rotas=None, prefixo=""):
    """[(endereço completo, métodos, as dependências da rota)] de cada rota do sistema, em qualquer versão do FastAPI (a partir da 0.142 `include_router` guarda um `_IncludedRouter` em vez
    de copiar as rotas; ver tests/ajuda_rotas.py). Não usa `rotas_planas` porque ela não leva as dependências."""
    saida = []
    for r in (app.routes if rotas is None else rotas):
        original = getattr(r, "original_router", None)
        if original is not None:
            saida += _rotas_com_o_que_elas_exigem(original.routes, prefixo + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
        elif hasattr(r, "methods") and hasattr(r, "path"):
            dependencias = [d.call for d in r.dependant.dependencies] if hasattr(r, "dependant") else []
            saida.append((prefixo + r.path, set(r.methods or ()), dependencias))
    return saida


@lru_cache(maxsize=None)
def rotas_com_confirmacao():
    """Os endereços (POST) das rotas que exigem `confirmado=1`, como o sistema os registra (com {id})."""
    return tuple(sorted({caminho for caminho, metodos, dependencias in _rotas_com_o_que_elas_exigem() if "POST" in metodos and exigir_confirmacao in dependencias}))


def rotas_que_apagam():
    """Os endereços (POST) das rotas do sistema cujo fim é /excluir, /cancelar ou /desfazer: todas têm de exigir a confirmação."""
    return tuple(sorted({caminho for caminho, metodos, _ in _rotas_com_o_que_elas_exigem() if "POST" in metodos and DESTINO_QUE_APAGA.search(caminho)}))


@lru_cache(maxsize=None)
def _padroes():
    return tuple(re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(caminho)) + "$") for caminho in rotas_com_confirmacao())


def exige_confirmacao(caminho):
    """O endereço de um pedido (sem a pergunta `?...`) é o de uma rota que exige a confirmação?"""
    sem_pergunta = caminho.split("?", 1)[0]
    return any(p.match(sem_pergunta) for p in _padroes())


def com_confirmacao(caminho, dados):
    """Os `dados` de um POST, mais `confirmado=1` quando a rota o exige e o teste não escolheu um valor (nem o vazio, que prova a recusa)."""
    if not exige_confirmacao(caminho) or (dados and CAMPO_DE_CONFIRMACAO in dados):
        return dados
    return {**(dados or {}), CAMPO_DE_CONFIRMACAO: "1"}


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.formularios = {}          # id interno -> {"id", "action", "confirma", "ocultos"}
        self.botoes = []               # {"tag", "form" (id interno ou id do atributo form=), "formaction", "confirma", "linha"}
        self._abertos = []
        self._n = 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._n += 1
            chave = f"f{self._n}"
            self.formularios[chave] = {"id": a.get("id", ""), "action": a.get("action", ""), "confirma": a.get("data-confirma", ""), "ocultos": {}}
            self._abertos.append(chave)
        elif tag == "input" and a.get("type") == "hidden" and self._abertos:
            self.formularios[self._abertos[-1]]["ocultos"][a.get("name", "")] = a.get("value", "")
        elif tag in ("button", "input") and (a.get("type", "submit" if tag == "button" else "") == "submit"):
            self.botoes.append({"tag": tag, "form": a.get("form") or (self._abertos[-1] if self._abertos else ""), "por_id": bool(a.get("form")), "formaction": a.get("formaction", ""),
                                "confirma": a.get("data-confirma", ""), "linha": self.getpos()[0]})

    def handle_endtag(self, tag):
        if tag == "form" and self._abertos:
            self._abertos.pop()


def botoes_de_apagar_sem_pergunta(html):
    """[(o que o botão envia, a linha)] dos botões de uma página que apagam, cancelam ou desfazem e não têm a pergunta (`data-confirma` não vazio, no botão ou no formulário); vazio = todos certos."""
    leitor = _Leitor()
    leitor.feed(html)
    leitor.close()
    por_id = {f["id"]: f for f in leitor.formularios.values() if f["id"]}
    faltando = []
    for b in leitor.botoes:
        form = por_id.get(b["form"]) if b["por_id"] else leitor.formularios.get(b["form"])
        if form is None:
            continue
        destino = b["formaction"] or form["action"]
        apaga = bool(DESTINO_QUE_APAGA.search(destino)) or (destino.endswith("/status") and form["ocultos"].get("novo_status") == "cancelada")
        if apaga and not (b["confirma"].strip() or form["confirma"].strip()):
            faltando.append((destino, b["linha"]))
    return faltando
