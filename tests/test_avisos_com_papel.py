"""ACE-01 da análise do frontend de 16/11/2026: todo aviso tem o papel que o leitor de tela anuncia.

Medido: nenhum dos 16 avisos (.flash) das telas, de sucesso, erro e atenção, tinha papel de aviso. Quem não vê a tela não ficava sabendo que salvou, nem que deu erro. Agora:
- `role="alert"` nos avisos de erro (o vermelho, `.flash.danger`: recusa, login errado, atenção antes de importar um backup), que o leitor de tela lê na hora;
- `role="status"` nos demais (verde e amarelo), que o leitor lê com calma, sem interromper. Os dois avisos que já eram `role="alert"` por escolha (o relógio do computador errado e a queda do sistema sem
  aviso) continuam assim;
- o aviso que o servidor monta depois de uma ação (`base.html`, o tipo vem do endereço assinado) escolhe o papel pelo tipo: `alert` se for `danger`, `status` nos outros.
O que se vê na tela não muda. As amostras do Guia de peças levam o papel de verdade (para copiar) mas ficam escondidas do leitor de tela, para abrir o guia não anunciar três avisos.

Este teste confere os modelos, os avisos montados de verdade em cada tipo, a tela de entrada, o Guia de peças e o README; o teste que abre todas as telas (`test_abertura_de_todas_as_telas`) também confere
"todo aviso tem papel" em cada tela que abre.

Rodar com:
    python -m unittest tests.test_avisos_com_papel
"""
import http.client
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.apresentacao import url_com_aviso
from tests.ajuda_avisos import avisos_sem_papel
from tests.ajuda_dados_completos import apontar_backups_para
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
JS = sorted((RAIZ / "app" / "static" / "js").glob("*.js"))
README = (RAIZ / "README.md").read_text(encoding="utf-8")
BANNER = "role=\"{{ 'alert' if flash.tipo == 'danger' else 'status' }}\""


def _avisos(texto):
    return [t for t in re.findall(r"<[a-zA-Z][^>]*>", texto) if "flash" in (re.search(r'\sclass="([^"]*)"', t) or [None, ""])[1].split()]


class TestOAjudante(unittest.TestCase):
    def test_o_que_ele_aceita_e_o_que_recusa(self):
        self.assertEqual(avisos_sem_papel('<div class="flash danger" role="alert">x</div><div class="flash success" role="status">y</div><div class="flash warning faixa" role="alert">z</div>'), [])
        for ruim in ('<div class="flash danger">x</div>', '<div class="flash success">x</div>', '<div class="flash danger" role="status">x</div>', '<div class="flash warning" role="note">x</div>',
                     '<div class="flash {{ flash.tipo }}">x</div>', '<div class="flash {{ flash.tipo }}" role="status">x</div>'):
            self.assertEqual(len(avisos_sem_papel(ruim)), 1, ruim)
        self.assertEqual(avisos_sem_papel('<div class="flash {{ flash.tipo }}" role="' + "{{ 'alert' if flash.tipo == 'danger' else 'status' }}" + '">x</div>'), [])

    def test_so_conta_a_palavra_flash_inteira(self):
        self.assertEqual(avisos_sem_papel('<div class="flashy">a</div><div class="u-flash">b</div><span class="flash-x">c</span><div class="card">d</div>'), [])


class TestOsModelos(unittest.TestCase):
    def test_todo_aviso_dos_modelos_tem_papel(self):
        total = 0
        for caminho in MODELOS:
            texto = caminho.read_text(encoding="utf-8")
            total += len(_avisos(texto))
            self.assertEqual(avisos_sem_papel(texto), [], caminho.name)
        self.assertGreaterEqual(total, 19, "avisos achados nos modelos (se baixou muito, o teste deixou de enxergá-los)")

    def test_o_aviso_que_o_servidor_monta_escolhe_o_papel_pelo_tipo(self):
        base = (RAIZ / "app" / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn('<div class="flash {{ flash.tipo }}" ' + BANNER + ">", base)

    def test_nenhum_script_cria_aviso_sem_papel(self):
        """Hoje nenhum script monta um .flash (eles só escrevem dentro de um que já veio da tela, com o papel). Se um passar a montar, tem de dar o papel e mudar esta lista."""
        achados = {}
        for caminho in JS:
            for trecho in re.findall(r"""['"`][^'"`\n]*\bflash\b[^'"`\n]*['"`]""", caminho.read_text(encoding="utf-8")):
                achados.setdefault(caminho.name, []).append(trecho)
        self.assertEqual(achados, {"base.js": ["'.flash.danger'"]})


class TestNaTela(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))

    def _sem_cookie(self, caminho):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", caminho)
            r = conn.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def test_o_aviso_depois_de_uma_acao_tem_o_papel_do_tipo(self):
        for tipo, papel in (("danger", "alert"), ("success", "status"), ("warning", "status")):
            corpo = self._pedido("GET", url_com_aviso("/clientes", f"Aviso de teste {tipo}", tipo)).corpo
            self.assertIn(f'<div class="flash {tipo}" role="{papel}">', corpo, tipo)
            self.assertIn(f"Aviso de teste {tipo}", corpo)

    def test_aviso_sem_assinatura_continua_nao_aparecendo(self):
        corpo = self._pedido("GET", "/clientes?msg=forjado&tipo=danger&sig=errada").corpo
        self.assertNotIn('class="flash danger"', corpo)                                  # (o texto "forjado" ainda aparece nos links de ordenar, que repetem a consulta; o aviso não)
        self.assertEqual([a for a in _avisos(corpo) if "danger" in a], [])

    def test_o_aviso_do_relogio_continua_alert(self):
        corpo = self._pedido("GET", "/").corpo
        self.assertIn('id="faixa-relogio" class="flash warning faixa-relogio" role="alert"', corpo)

    def test_a_tela_de_entrada_avisa_o_erro_como_alert(self):
        status, corpo = self._sem_cookie("/login?erro=1")
        self.assertEqual(status, 200)
        self.assertRegex(corpo, r'<div class="flash danger" role="alert">Usuário ou senha incorretos\.</div>')
        status, corpo = self._sem_cookie("/login?erro=bloqueado&espera=90")
        self.assertRegex(corpo, r'<div class="flash danger" role="alert">\s*Muitas tentativas')
        self.assertEqual(avisos_sem_papel(corpo), [])

    def test_a_tela_de_entrada_sem_erro_nao_tem_aviso(self):
        self.assertEqual(_avisos(self._sem_cookie("/login")[1]), [])

    def test_as_telas_com_aviso_fixo_tem_papel(self):
        for caminho in ("/clientes", "/financeiro", "/config", "/config/pecas", "/equipamentos/novo"):
            corpo = self._pedido("GET", caminho).corpo
            self.assertEqual(avisos_sem_papel(corpo), [], caminho)


class TestOGuiaEOReadme(unittest.TestCase):
    def test_o_guia_diz_o_papel_de_cada_aviso_e_esconde_as_amostras_do_leitor_de_tela(self):
        guia = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
        self.assertIn('<code>role="alert"</code>', guia)
        self.assertIn('<code>role="status"</code>', guia)
        amostras = re.search(r'<div aria-hidden="true">\s*(<div class="flash success".*?)</div>\s*</div>', guia, re.S)
        self.assertIsNotNone(amostras, "as três amostras de aviso ficam dentro de um bloco aria-hidden")
        self.assertEqual(len(_avisos(amostras.group(1))), 3)

    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Todo aviso tem papel**")[1].split("\n- **")[0]
        for esperado in ('role="alert"', 'role="status"', "tests/test_avisos_com_papel.py", "tests/ajuda_avisos.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
