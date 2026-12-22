"""IDE-04 da análise do frontend de 16/11/2026: o Guia de peças, uma tela dentro do sistema (Configurações → Guia de peças, `/config/pecas`) que mostra cada peça do jeito certo.

As peças do sistema são muito consistentes (botão, etiqueta, aviso, cartão, campo, tabela); o que faltava era um lugar que mostrasse cada uma com as classes certas. A biblioteca que existia
era uma seção de um card de análise, fora do sistema. Agora ela mora aqui, com o CSS de verdade (o mesmo style.css, nos dois temas), e estes testes a mantêm honesta:
- a tela abre, tem o link em Configurações e nada nela grava ou muda dado (nenhum formulário, nenhum botão que não seja `type="button"`, nenhum link que saia da tela);
- toda classe citada em `<code>` existe no style.css e toda peça `u-*` do CSS está explicada (peça nova sem explicação, ou classe que deixou de existir, falha);
- as medidas escritas (espaços, letras, alturas, cantos) são as do `:root`;
- as amostras usam as classes de verdade e a tela segue as regras do próprio sistema (sem `style=`, sem JavaScript dentro dela).

Rodar com:
    python -m unittest tests.test_guia_de_pecas
"""
import http.client
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_dados_completos import apontar_backups_para
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELO = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")
CARTOES = ("como-usar", "botoes", "campos", "etiquetas", "avisos", "janela", "barra-de-salvar", "transparencia", "cartao", "indicadores", "tabelas", "pecas-pequenas", "medidas", "palavras")


def _classes_citadas():
    return sorted(set(re.findall(r"<code>(\.[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*)</code>", MODELO)))


class TestAAberturaDoGuia(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))                     # a tela Configurações lista os backups: nunca os do banco real

    def test_abre_com_o_titulo_a_aba_e_todos_os_cartoes(self):
        r = self._pedido("GET", "/config/pecas")
        self.assertEqual(r.status, 200)
        self.assertIn("<h1>Guia de peças</h1>", r.corpo)
        self.assertRegex(r.corpo, r"<title>Guia de peças — ")
        for cartao in CARTOES:
            self.assertIn(f'id="{cartao}"', r.corpo, cartao)

    def test_o_menu_marca_configuracoes_como_a_tela_ativa(self):
        r = self._pedido("GET", "/config/pecas")
        self.assertRegex(r.corpo, r'class="nav-link active" href="/config"')

    def test_configuracoes_tem_o_link_para_o_guia(self):
        corpo = self._pedido("GET", "/config").corpo
        self.assertIn('href="/config/pecas"', corpo)
        self.assertIn("Abrir o guia de peças", corpo)

    def test_sem_login_vai_para_a_entrada(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/config/pecas")
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, (r.getheader("Location") or "").split("?")[0]), (303, "/login"))
        finally:
            conn.close()

    def test_a_tela_nao_grava_nada_e_nao_leva_para_fora(self):
        corpo = self._pedido("GET", "/config/pecas").corpo
        principal = corpo.split('id="conteudo"', 1)[1]
        self.assertNotIn("<form", principal)
        self.assertNotIn('type="submit"', principal)
        for botao in re.findall(r"<button\b[^>]*>", principal):
            self.assertIn('type="button"', botao, botao)
        for destino in re.findall(r'<a\b[^>]*href="([^"]*)"', principal):
            self.assertTrue(destino.startswith("#") or destino == "/config", f"link da amostra que sai da tela: {destino}")


class TestOGuiaFicaHonesto(unittest.TestCase):
    def test_toda_classe_citada_existe_no_css(self):
        citadas = _classes_citadas()
        self.assertGreaterEqual(len(citadas), 50)
        faltam = [c for c in citadas if not re.search(re.escape(c) + r"(?![\w-])", CSS)]
        self.assertEqual(faltam, [], "classe citada no Guia de peças que não existe mais no style.css")

    def test_toda_peca_u_do_css_esta_explicada_e_nenhuma_explicada_some(self):
        definidas = set(re.findall(r"\.(u-[a-z0-9-]+)\s*\{", CSS))
        explicadas = {c[1:] for c in _classes_citadas() if c.startswith(".u-")}
        self.assertEqual(sorted(definidas - explicadas), [], "peça u-* do style.css sem explicação no Guia de peças (acrescente a classe em <code> na tabela 'Peças pequenas')")
        self.assertEqual(sorted(explicadas - definidas), [], "peça u-* explicada no Guia que não existe no style.css")

    def test_as_medidas_escritas_sao_as_do_root(self):
        achadas = re.findall(r"<code>(--[a-z0-9-]+)</code> (\d+) px", MODELO)
        self.assertGreaterEqual(len(achadas), 16)
        for variavel, px in achadas:
            m = re.search(re.escape(variavel) + r":(\d+)px;", CSS)
            self.assertIsNotNone(m, f"{variavel} não existe no :root")
            self.assertEqual(m.group(1), px, f"{variavel}: o guia diz {px} px e o CSS tem {m.group(1)} px")

    def test_as_amostras_usam_as_classes_de_verdade(self):
        for trecho in ('class="btn btn-accent"', 'class="btn btn-primary"', 'class="btn btn-ghost"', 'class="btn btn-danger"', 'class="btn btn-primary btn-sm"', 'class="btn btn-accent btn-lg"',
                       'class="pill pill-ok"', 'class="pill pill-warn"', 'class="pill pill-bad"', 'class="pill pill-info"', 'class="pill pill-muted"',
                       'class="flash success"', 'class="flash warning"', 'class="flash danger"', 'class="card"', 'class="kpis', 'class="kpi accent"', 'class="table-wrap"', 'class="compacta"',
                       'class="page-head"', 'class="field"', 'class="form-grid"', 'class="req"', 'class="campo-erro"', 'class="rotulo-com-ajuda"',
                       'class="janela"', 'class="janela-titulo"', 'class="janela-botoes"', 'aria-busy="true"'):
            self.assertIn(trecho, MODELO, trecho)
        self.assertIn('{{ valor_do_indicador("R$ 1.277.690,67") }}', MODELO)             # o indicador longo mostra o tamanho que encolhe

    def test_a_tela_segue_as_regras_do_proprio_sistema(self):
        self.assertNotIn("style=", MODELO)                                                  # PAD-01: nada de estilo escrito na tela
        self.assertNotIn("<script", MODELO)                                                 # nada de JavaScript dentro da tela
        self.assertNotRegex(MODELO, r"\son[a-z]+=")
        niveis = [int(n) for n in re.findall(r"<h([1-6])\b", MODELO)]
        self.assertEqual(niveis[0], 1)
        self.assertEqual(sorted(set(niveis)), [1, 2])                                       # título da tela e um título por cartão, sem pular nível
        ids = re.findall(r'\sid="([^"]+)"', MODELO)
        self.assertEqual(len(ids), len(set(ids)), "id repetido")
        for rotulo in re.findall(r'<label for="([^"]+)"', MODELO):
            self.assertIn(f'id="{rotulo}"', MODELO, f"rótulo que aponta para um campo que não existe: {rotulo}")

    def test_o_readme_aponta_para_o_guia(self):
        self.assertIn("/config/pecas", README)
        trecho = README.split("**Guia de peças**")[1].split("\n- **")[0]
        for esperado in ("Configurações", "tests/test_guia_de_pecas.py", "régua"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
