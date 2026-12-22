"""Trava da Fase 6: as telas (app/templates/) não levam JavaScript dentro do HTML.

O JavaScript mora em app/static/js/ e a tela só aponta para ele (`<script src="/static/js/x.js">`). O que o servidor precisa passar ao JavaScript (listas de equipamentos, valores
do contrato...) vai num bloco de dados `<script id="dados-da-pagina" type="application/json">` — dados, não código —, e o que antes era onclick/onchange/onsubmit dentro das telas
virou atributos `data-` que o `base.js` entende (`data-envia-ao-mudar`, `data-confirma`, `data-confirma-modelo`).

Por quê: um arquivo de JavaScript se lê, se testa e se corrige num lugar só (a conta do valor de um item existia em duas telas); e sem código dentro do HTML o sistema fica pronto
para a proteção CSP (o navegador só executa JavaScript que vem dos arquivos do próprio sistema, o que barra scripts injetados).

O que este arquivo garante:
- nenhuma tela tem bloco <script> com código, atributo de evento (onclick...) ou endereço javascript:;
- todo <script src="/static/js/..."> aponta para um arquivo que existe, e todo arquivo .js é usado por alguma tela;
- os arquivos .js não têm marcas do Jinja (`{{`, `{%`) — o que vinha do servidor passou para o bloco de dados — e têm sintaxe válida (com o Node, se estiver instalado);
- cada chave que o JavaScript lê do bloco de dados existe no bloco da tela, e nenhuma chave do bloco fica sem uso;
- o que o `base.js` entende por atributo está lá (a pergunta antes de enviar e o "enviar ao mudar").

Rodar com:
    python -m unittest tests.test_javascript_fora_das_telas
"""
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_js import JS, TEMPLATES, js, problemas_do_javascript

NODE = shutil.which("node")


def _telas():
    return sorted(TEMPLATES.rglob("*.html"))


class TestTelasSemJavaScriptDentro(unittest.TestCase):
    def test_nenhuma_tela_tem_codigo_javascript_atributo_de_evento_ou_endereco_javascript(self):
        for tela in _telas():
            with self.subTest(tela=tela.name):
                self.assertEqual(problemas_do_javascript(tela.read_text(encoding="utf-8"), validar_json=False), [])

    def test_o_conferidor_acusa_o_que_a_fase_6_tirou_das_telas(self):
        self.assertTrue(problemas_do_javascript("<script>alert(1)</script>"))
        self.assertTrue(problemas_do_javascript('<button onclick="x()">a</button>'))
        self.assertTrue(problemas_do_javascript('<select onchange="this.form.submit()"></select>'))
        self.assertTrue(problemas_do_javascript('<a href="javascript:x()">a</a>'))
        self.assertTrue(problemas_do_javascript('<script type="application/json">{"a": }</script>'))
        self.assertEqual(problemas_do_javascript('<script src="/static/js/x.js"></script><script type="application/json">{"a": 1}</script>'), [])
        self.assertEqual(problemas_do_javascript('<p>fonte de dados "não é onclick"</p>'), [])

    def test_todo_script_aponta_para_um_arquivo_que_existe_e_todo_arquivo_e_usado(self):
        usados = set()
        for tela in _telas():
            for nome in re.findall(r'<script\s+src="/static/js/([\w.\-]+)"', tela.read_text(encoding="utf-8")):
                usados.add(nome)
                self.assertTrue((JS / nome).exists(), f"{tela.name} carrega /static/js/{nome}, que não existe")
        existentes = {p.name for p in JS.glob("*.js")}
        self.assertEqual(sorted(existentes - usados), [], "arquivo .js que nenhuma tela carrega")


class TestArquivosJavaScript(unittest.TestCase):
    def test_nenhum_arquivo_tem_marcas_do_jinja(self):
        for arquivo in sorted(JS.glob("*.js")):
            texto = arquivo.read_text(encoding="utf-8")
            with self.subTest(arquivo=arquivo.name):
                self.assertNotIn("{{", texto, "o que vem do servidor vai no bloco 'dados-da-pagina' da tela, não dentro do .js")
                self.assertNotIn("{%", texto)

    @unittest.skipUnless(NODE, "o Node não está instalado neste computador: a sintaxe dos arquivos .js só pode ser conferida onde ele existe")
    def test_todos_os_arquivos_tem_sintaxe_valida(self):
        for arquivo in sorted(JS.glob("*.js")):
            with self.subTest(arquivo=arquivo.name):
                r = subprocess.run([NODE, "--check", str(arquivo)], capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr[:400])


class TestBlocoDeDadosDaPagina(unittest.TestCase):
    @staticmethod
    def _chaves_do_bloco(texto):
        m = re.search(r'<script id="dados-da-pagina" type="application/json">(.*?)</script>', texto, re.S)
        return set(re.findall(r'"(\w+)"\s*:', m.group(1))) if m else None

    def test_as_chaves_que_o_javascript_le_sao_as_que_a_tela_manda(self):
        verificadas = 0
        for tela in _telas():
            texto = tela.read_text(encoding="utf-8")
            chaves = self._chaves_do_bloco(texto)
            if chaves is None:
                continue
            lidas = set()
            for nome in re.findall(r'<script\s+src="/static/js/([\w.\-]+)"', texto):
                lidas |= set(re.findall(r"\bDADOS(?:_DA_PAGINA)?\.(\w+)", js(nome)))
            with self.subTest(tela=tela.name):
                self.assertEqual(sorted(lidas - chaves), [], "o JavaScript lê uma chave que a tela não manda")
                self.assertEqual(sorted(chaves - lidas), [], "a tela manda uma chave que nenhum JavaScript lê")
            verificadas += 1
        self.assertGreaterEqual(verificadas, 6)

    def test_cada_tela_manda_no_maximo_um_bloco_de_dados(self):
        for tela in _telas():
            self.assertLessEqual(tela.read_text(encoding="utf-8").count('id="dados-da-pagina"'), 1, tela.name)


class TestComportamentosPorAtributo(unittest.TestCase):
    def test_o_base_js_entende_os_atributos_que_as_telas_usam(self):
        base = js("base.js")
        for trecho in ("data-envia-ao-mudar", "dataset.confirma", "dataset.confirmaModelo", "form.submit()", "perguntar(mensagem", "}, true);"):
            self.assertIn(trecho, base)
        # a pergunta vem na fase de captura: antes do "Salvando..." e do "manter o digitado", que só agem se o envio não foi cancelado
        self.assertRegex(base, r"(?s)addEventListener\('submit', function\(ev\)\{\s*var form = ev\.target;\s*if\(!\(form instanceof HTMLFormElement\)\) return;\s*if\(form\.dataset\.respondido\) return;[^\n]*\s*var botao = ev\.submitter;.*?if\(!mensagem\) return;.*?ev\.preventDefault\(\);\s*ev\.stopImmediatePropagation\(\);\s*perguntar\(mensagem,.*?marcarComoConfirmado\(form\);\s*reenviar\(form, botao\);\s*\}\);\s*\}, true\);")

    def test_o_modelo_de_confirmacao_usa_um_campo_que_o_formulario_tem(self):
        achados = 0
        for tela in _telas():
            texto = tela.read_text(encoding="utf-8")
            for m in re.finditer(r'data-confirma-modelo="([^"]*)"', texto):
                for campo in re.findall(r"\{(\w+)\}", m.group(1)):
                    achados += 1
                    self.assertIn(f'name="{campo}"', texto, f"{tela.name}: o modelo usa {{{campo}}} e a tela não tem esse campo")
        self.assertGreaterEqual(achados, 1)

    def test_todo_campo_de_periodo_dos_filtros_tem_quem_o_escute(self):
        for tela, arquivo in (("financeiro.html", "financeiro-periodo.js"), ("locacoes_lista.html", "locacoes-lista.js")):
            self.assertIn("data-filtro-periodo", (TEMPLATES / tela).read_text(encoding="utf-8"))
            self.assertIn("[data-filtro-periodo]", js(arquivo))


if __name__ == "__main__":
    unittest.main()
