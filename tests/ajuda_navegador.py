"""Ponte entre os testes em Python e o "navegador de mentira" (tests/ajuda_navegador.js, que roda no Node). Não é um teste: o nome não começa com "test", então o unittest não o coleta.

COD-04 da análise do frontend de 16/11/2026: 12 dos 27 scripts das telas não tinham nenhum teste, e uma mudança num deles podia quebrar sem ninguém ver (os 198 endereços abriam sem erro no
console, mas o que o script FAZ depois de aberta a tela não era conferido). Aqui o teste pega o HTML de uma tela já montada pelo servidor (o de verdade, com os dados), roda nele os .js que a
tela carrega e conduz uma pessoa de mentira: clica, digita, escolhe, aperta Esc. O que o script faz fica registrado para o teste conferir.

    from tests.ajuda_navegador import precisa_de_node, rodar_na_tela

    @precisa_de_node
    class TestX(BaseComServidor):
        def test_y(self):
            r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, '''
                const botao = document.getElementById('sidebar-toggle');
                nav.clicar(botao);
                return {aberto: document.getElementById('sidebar').classList.contains('open')};
            ''')
            self.assertTrue(r["aberto"])

O cenário é o corpo de uma função assíncrona com `nav`, `document` e `window`; devolve dados simples (vira JSON). Se um script der erro, `rodar_na_tela` falha o teste (a menos que `erros_esperados=True`).
Sem o Node.js o teste é pulado (o sistema em si não precisa do Node).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
JS = RAIZ / "app" / "static" / "js"
DRIVER = Path(__file__).resolve().parent / "ajuda_navegador.js"

precisa_de_node = unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o navegador de mentira")


def rodar_na_tela(html, cenario, scripts=(), url="http://127.0.0.1:8740/pagina", respostas=None, confirmar=None, opcoes=None, erros_esperados=False, scripts_da_tela=True):
    """Roda `cenario` (corpo de função assíncrona em JavaScript) numa página de mentira montada com `html`.

    scripts: arquivos de app/static/js/ a carregar ALÉM dos que a própria tela carrega (`scripts_da_tela=True`), na ordem; use `scripts_da_tela=False` com `scripts=[...]` para uma tela mínima.
    respostas: lista de (começo do endereço, resposta[, o que o pedido tem de ter]) para o `fetch` dos scripts; a resposta é um objeto (vira JSON) ou {"status": 500, "corpo": ...}
      (também {"status": 0, "tipo": "opaqueredirect"}, {"pendente": True} para a que nunca chega e {"erro": True} para a rede caída); o terceiro item, como {"redirect": "manual"}, só casa com
      o pedido que leva essa opção no fetch.
    confirmar: True/False, o que a janela de confirmação responde (padrão: OK).
    Devolve o que o cenário devolveu; falha o teste se o cenário ou um script deu erro."""
    pedido = {"html": html, "url": url, "pastaDosScripts": str(JS), "scripts": list(scripts), "dosScriptsDaTela": bool(scripts_da_tela), "cenario": cenario,
              "respostas": respostas or [], "opcoes": opcoes or {}}
    if confirmar is not None:
        pedido["confirmar"] = confirmar
    saida = subprocess.run(["node", str(DRIVER)], input=json.dumps(pedido), capture_output=True, encoding="utf-8", timeout=120)
    assert saida.returncode == 0, f"o navegador de mentira caiu: {saida.stderr[-1500:]}"
    r = json.loads(saida.stdout)
    assert r["falha"] is None, f"o cenário deu erro: {r['falha']}"
    if not erros_esperados:
        assert r["erros"] == [], f"um script deu erro: {r['erros']}"
    resultado = r["resultado"]
    if isinstance(resultado, dict):
        resultado = {**resultado}
    return resultado


def pagina_minima(corpo="", cabeca=""):
    """Uma página de HTML mínima (para testar um trecho sem montar uma tela inteira)."""
    return f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">{cabeca}</head><body>{corpo}</body></html>'
