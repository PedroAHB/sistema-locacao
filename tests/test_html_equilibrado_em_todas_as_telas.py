"""COD-02 da análise do frontend de 16/11/2026: a trava de "HTML equilibrado" vale para TODA tela, não só para a Fila de revisão.

Em 12/11/2026 um `</div>` ficou faltando no cabeçalho da Fila e o resto da página passou a ficar dentro dele (a tela abriu com a metade vazia); os testes de conteúdo não viram, porque o texto estava
todo lá. A leitura tag por tag nasceu só para a Fila (`tests/test_fila_html_equilibrado.py`). A análise rodou a mesma leitura nas 157 telas do ensaio: 0 problema, 0 formulário dentro de formulário,
0 identificador repetido. Então a trava estendida passa limpa hoje, e daqui em diante qualquer tela com tag sem par falha.

O que mudou:
- o leitor mora em `tests/ajuda_html.py` (`problemas_de_estrutura`); ele lê a página INTEIRA (menu, conteúdo e rodapé, de `<body>` a `</body>`), acusa tag sem par, `</tag>` a mais, formulário dentro
  de formulário (o navegador ignora o de dentro: o botão "salvar" some) e cabeçalho de página com o resto da tela dentro;
- `tests/test_abertura_de_todas_as_telas.py` chama o leitor em cada endereço HTML que abre (mais de 150, com os dados completos e com filtros);
- o identificador repetido já era conferido ali (`problemas_de_rotulos`), na mesma passada.

Fica de fora, por precisar de um navegador de verdade: a largura da página (rolar de lado). Isso a análise mediu no Edge; não existe em teste automático.

Rodar com:
    python -m unittest tests.test_html_equilibrado_em_todas_as_telas
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_html import estrutura_da_pagina, problemas_de_estrutura

RAIZ = Path(__file__).resolve().parent.parent
PAGINA = '<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/x.css"><title>t</title></head><body>{}</body></html>'


class TestOLeitorAcusaOsDefeitos(unittest.TestCase):
    """O leitor tem de acusar cada defeito de verdade, senão a trava nas telas não vale nada."""

    def test_pagina_certa_passa(self):
        corpo = PAGINA.format('<aside><nav><a href="/">x</a></nav></aside><main id="conteudo"><div class="page-head"><div><h1>t</h1></div><div class="page-actions"><a>b</a></div></div>'
                              '<form><input><select><option>1<option>2</select></form><svg><path d="m"/></svg></main><script>var a = "<div>";</script>')
        self.assertEqual(problemas_de_estrutura(corpo), [])

    def test_acusa_a_div_que_nunca_fecha(self):
        achado = problemas_de_estrutura(PAGINA.format('<main id="conteudo"><div><p>oi</p></main>'))
        self.assertTrue(achado)

    def test_acusa_a_div_a_mais(self):
        achado = problemas_de_estrutura(PAGINA.format('<main id="conteudo"><p>oi</p></div></main>'))
        self.assertTrue(any("não combina" in f for f in achado), achado)

    def test_acusa_tag_fechada_fora_de_ordem(self):
        achado = problemas_de_estrutura(PAGINA.format('<main id="conteudo"><div><p>oi</div></p></main>'))
        self.assertTrue(achado)

    def test_acusa_formulario_dentro_de_formulario(self):
        achado = problemas_de_estrutura(PAGINA.format('<main id="conteudo"><form><div><form><input></form></div></form></main>'))
        self.assertEqual(len(achado), 1)
        self.assertIn("dentro de outro formulário", achado[0])

    def test_dois_formularios_lado_a_lado_passam(self):
        self.assertEqual(problemas_de_estrutura(PAGINA.format('<main id="conteudo"><form><input></form><form><input></form></main>')), [])

    def test_acusa_o_cabecalho_com_o_resto_da_tela_dentro(self):
        """O defeito de 12/11: o `</div>` que faltava deixou a busca e os filtros dentro do `.page-head`."""
        achado = problemas_de_estrutura(PAGINA.format('<main id="conteudo"><div class="page-head"><div><h1>t</h1></div><form></form><div id="busca"></div></div></main>'))
        self.assertTrue(any("filhos demais" in f for f in achado), achado)
        self.assertTrue(any("formulário ficou dentro do cabeçalho" in f for f in achado), achado)

    def test_le_o_menu_e_o_rodape_tambem_nao_so_o_conteudo(self):
        achado = problemas_de_estrutura(PAGINA.format('<aside><nav><a href="/">x</a></aside><main id="conteudo"><p>ok</p></main>'))
        self.assertTrue(achado)
        self.assertEqual(estrutura_da_pagina("<p>sem body</p>").erros, [])

    def test_o_conteudo_de_script_e_o_de_atributo_nao_confundem_o_leitor(self):
        corpo = PAGINA.format('<main id="conteudo"><div data-x="&lt;div&gt;" title="<b>"><script type="application/json">{"a": "</div>"}</script></div></main>')
        self.assertEqual(problemas_de_estrutura(corpo), [])


class TestATravaEstaLigada(unittest.TestCase):
    def test_o_teste_de_abertura_chama_o_leitor_em_cada_tela(self):
        abertura = (RAIZ / "tests" / "test_abertura_de_todas_as_telas.py").read_text(encoding="utf-8")
        self.assertIn("from tests.ajuda_html import problemas_de_estrutura", abertura)
        self.assertEqual(len(re.findall(r"problemas_de_estrutura\(corpo\), \[\]", abertura)), 1)
        # a chamada fica DENTRO do ramo "é HTML", junto das outras conferências de cada tela
        trecho = abertura.split('if tipo.startswith("text/html"):', 1)[1].split("self.assertGreaterEqual(total, 100)", 1)[0]
        self.assertIn("problemas_de_estrutura(corpo)", trecho)

    def test_a_fila_continua_usando_o_mesmo_leitor(self):
        fila = (RAIZ / "tests" / "test_fila_html_equilibrado.py").read_text(encoding="utf-8")
        self.assertIn("from tests.ajuda_html import", fila)
        self.assertNotIn("class Estrutura(", fila)                               # só existe um leitor

    def test_o_readme_explica_a_trava(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**HTML equilibrado em toda tela**")[1].split("\n- **")[0]
        for esperado in ("COD-02", "tests/ajuda_html.py", "problemas_de_estrutura", "formulário dentro de formulário", "tests/test_html_equilibrado_em_todas_as_telas.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
