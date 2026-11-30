"""Teste do PASSO 2.7 do plano visual (Fase 2 — Sistema de design): estado de carregamento.

Um script já existia em base.html fazendo algo parecido (desabilitar o botão e mostrar
"Enviando..."), mas não pedia o método do formulário (rodava até em buscas GET), usava
o rótulo "Enviando..." em vez de "Salvando...", e não preservava nome/valor de um botão
de envio nem restaurava o botão ao voltar pelo histórico do navegador (bfcache). Este
passo ajusta esse script para os critérios pedidos, sem duplicar um segundo script:

- só trava em formulários method="post" (nunca busca/filtro, que é GET);
- respeita ev.defaultPrevented — um confirm() cancelado ou a validação do próprio
  navegador não deixam o botão travado (o evento nem chega a acontecer de verdade);
- troca o rótulo por "Salvando..." e desabilita o botão que efetivamente disparou o
  envio (event.submitter), nunca impedindo o submit em si;
- se esse botão tiver name (usado pelo servidor para diferenciar a ação), o valor é
  preservado num campo oculto antes de desabilitar — um controle desabilitado não
  entra no envio do formulário;
- volta pelo histórico (evento pageshow, inclusive bfcache) restaura qualquer botão
  que tenha ficado travado.

Só verifica a estrutura do script em base.html — sem tocar em rota, cálculo ou texto
de negócio (o comportamento em si também foi conferido ao vivo no navegador, na cópia
isolada do banco).

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from tests.ajuda_js import ler_tela
from pathlib import Path

BASE_HTML = Path(__file__).resolve().parent.parent / "app" / "templates" / "base.html"


class TestScriptDeCarregamento(unittest.TestCase):
    def setUp(self):
        self.html = ler_tela("base.html")
        m = re.search(r"// feedback visual em qualquer formulário POST.*?\n\(function\(\)\{(.*?)\n\}\)\(\);", self.html, re.S)
        self.assertIsNotNone(m, "não achei o bloco do script de estado de carregamento em base.html")
        self.script = m.group(1)

    def test_so_trava_formularios_post(self):
        self.assertIn("form.method.toLowerCase() !== 'post'", self.script)

    def test_respeita_defaultprevented(self):
        self.assertIn("ev.defaultPrevented", self.script)

    def test_rotulo_e_salvando(self):
        self.assertIn("'Salvando...'", self.script)
        self.assertNotIn("'Enviando...'", self.script)

    def test_usa_o_botao_que_disparou_o_envio(self):
        self.assertIn("ev.submitter", self.script)

    def test_preserva_name_value_do_botao_em_campo_oculto(self):
        self.assertIn("if(btn.name){", self.script)
        self.assertIn("type = 'hidden'", self.script)
        self.assertIn("oculto.name = btn.name", self.script)
        self.assertIn("oculto.value = btn.value", self.script)

    def test_restaura_no_pageshow(self):
        self.assertIn("addEventListener('pageshow'", self.script)
        self.assertIn("[disabled][data-texto-original]", self.script)

    def test_mantem_a_rede_de_seguranca_por_timeout(self):
        # continua existindo um timeout como segunda rede de segurança (ex.: erro de
        # rede em que a página nem troca nem volta) — o pageshow cobre voltar pelo
        # histórico, não uma falha silenciosa na mesma página
        self.assertIn("setTimeout(function(){ if(btn.disabled) restaurar(btn); }, 8000);", self.script)

    def test_login_nao_foi_tocado(self):
        # login.html não estende base.html (tela sem sessão, autocontida) — mantém o
        # próprio feedback local ("Entrando..."), fora do escopo deste passo
        login = ler_tela("login.html")
        self.assertIn("'Entrando...'", login)


if __name__ == "__main__":
    unittest.main()
