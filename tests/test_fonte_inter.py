"""Teste da TROCA DE FONTE do sistema: de Segoe UI para Inter.

- a Inter (licença SIL OFL) fica em app/static/fonts/, com o OFL-Inter.txt ao lado, e é servida pelo próprio
  sistema: nenhuma fonte, link ou @import vem da internet (o sistema é local e funciona sem rede);
- o CSS declara a fonte (@font-face, uma fonte variável: um arquivo só, todos os pesos) e a usa no texto da página,
  nos títulos (h1 a h4) e no título editável; "Segoe UI" e a fonte do sistema ficam só como reserva;
- os algarismos seguem de largura fixa em todo o sistema (a Segoe UI já era assim; a Inter só faz isso quando pedido),
  para valores em R$, datas e telefones continuarem alinhando nas colunas;
- as três páginas com CSS (base, login e erro) pré-carregam o arquivo da fonte, para o texto não "piscar" de fonte;
- o servidor entrega o .woff2 como "font/woff2" mesmo no Windows, que nem sempre conhece a extensão;
- as abas (.tab) não quebram o texto ao meio: a Inter é ~8% mais larga e "Contas a pagar" quebrava no celular.

Só verifica a estrutura, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import mimetypes
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "app"
FONTES = APP / "static" / "fonts"
CSS = (APP / "static" / "css" / "style.css").read_text(encoding="utf-8")
# comentários não contam: o CSS explica a troca citando os nomes antigos
CSS_SEM_COMENTARIOS = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
PILHA = '"Inter", "Segoe UI", ui-sans-serif, system-ui, sans-serif'


def _regra(seletor):
    """O corpo da primeira regra CSS cujo seletor é exatamente `seletor` (sem espaços a mais)."""
    m = re.search(r"(?:^|})\s*" + re.escape(seletor) + r"\s*\{([^}]*)\}", CSS_SEM_COMENTARIOS)
    assert m, f"regra {seletor!r} não encontrada"
    return " ".join(m.group(1).split())


class TestArquivoDaFonte(unittest.TestCase):
    def test_o_arquivo_da_fonte_esta_no_sistema_e_e_comprimido(self):
        arquivo = FONTES / "Inter-Variable.woff2"
        self.assertTrue(arquivo.is_file())
        self.assertEqual(arquivo.read_bytes()[:4], b"wOF2")  # assinatura de um WOFF2
        self.assertTrue(100_000 < arquivo.stat().st_size < 450_000)      # o TTF tinha 876 KB; o WOFF2 da mesma letra, sem perda, tem 365 KB
        self.assertEqual([p.name for p in FONTES.glob("*.ttf")], [])         # e o antigo não fica sobrando no sistema

    def test_a_licenca_acompanha_a_fonte(self):
        texto = (FONTES / "OFL-Inter.txt").read_text(encoding="utf-8")
        self.assertIn("SIL Open Font License", texto)
        self.assertIn("Inter Project Authors", texto)

    def test_o_readme_cita_a_pasta_da_fonte(self):
        self.assertIn("static/fonts/", (RAIZ / "README.md").read_text(encoding="utf-8"))


class TestCssUsaAInter(unittest.TestCase):
    def test_declara_a_fonte_variavel_servida_pelo_proprio_sistema(self):
        m = re.search(r"@font-face\s*\{([^}]*)\}", CSS_SEM_COMENTARIOS)
        self.assertIsNotNone(m, "falta o @font-face")
        corpo = " ".join(m.group(1).split())
        self.assertIn('font-family:"Inter"', corpo)
        self.assertIn('src:url("/static/fonts/Inter-Variable.woff2") format("woff2")', corpo)
        self.assertIn("font-weight:100 900", corpo)  # variável: todos os pesos no mesmo arquivo
        self.assertIn("font-display:swap", corpo)

    def test_texto_da_pagina_titulos_e_titulo_editavel_usam_a_inter_com_reserva(self):
        self.assertIn(f"font-family:{PILHA}", _regra("body"))
        self.assertIn(f"font-family:{PILHA}", _regra("h1,h2,h3,h4"))
        self.assertIn(f"font-family:{PILHA}", _regra(".input-titulo"))

    def test_nao_sobrou_a_fonte_antiga_como_principal(self):
        self.assertNotIn("Segoe UI Semibold", CSS_SEM_COMENTARIOS)
        for m in re.finditer(r"font-family:([^;}]*)", CSS_SEM_COMENTARIOS):
            valor = m.group(1).strip()
            if valor.startswith("inherit") or valor.startswith('"Inter"') or valor == "var(--fonte-mono)":      # a letra de máquina da plaqueta (número de contrato e de patrimônio)
                continue
            self.fail(f"font-family que não é a Inter nem 'inherit': {valor!r}")

    def test_botoes_e_campos_continuam_herdando_a_fonte_da_pagina(self):
        self.assertIn("font-family:inherit", _regra("button"))

    def test_algarismos_de_largura_fixa_em_todo_o_sistema(self):
        self.assertIn("font-variant-numeric:tabular-nums", _regra("body"))

    def test_nada_de_fonte_vinda_da_internet(self):
        for arquivo in [APP / "static" / "css" / "style.css", *(APP / "templates").glob("*.html")]:
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn("fonts.googleapis", texto, arquivo.name)
            self.assertNotIn("fonts.gstatic", texto, arquivo.name)
            self.assertFalse(re.search(r"@import\s+url\(\s*['\"]?https?:", texto), arquivo.name)

    def test_o_tamanho_dos_textos_continua_na_escala_de_antes(self):
        # a troca de fonte não mexe na escala tipográfica nem na régua de espaçamento
        for token, valor in (("--fs-xs", "12px"), ("--fs-sm", "14px"), ("--fs-md", "16px"), ("--fs-lg", "18px"),
                             ("--fs-xl", "24px"), ("--fs-kpi", "28px"), ("--sp-1", "4px"), ("--sp-2", "8px"),
                             ("--sp-3", "12px"), ("--sp-4", "16px"), ("--sp-5", "24px"), ("--sp-6", "32px")):
            self.assertRegex(CSS_SEM_COMENTARIOS, re.escape(token) + r":" + re.escape(valor) + r"\s*;")


class TestPaginasPreCarregamAFonte(unittest.TestCase):
    def test_base_login_e_erro_pre_carregam_o_arquivo_antes_do_css(self):
        preload = '<link rel="preload" href="/static/fonts/Inter-Variable.woff2" as="font" type="font/woff2" crossorigin>'
        for nome in ("base.html", "login.html", "erro.html"):
            html = (APP / "templates" / nome).read_text(encoding="utf-8")
            self.assertEqual(html.count(preload), 1, nome)
            self.assertLess(html.index(preload), html.index('href="/static/css/style.css"'), nome)


class TestServidorEntregaAFonteComOTipoCerto(unittest.TestCase):
    def test_woff2_sai_como_font_woff2(self):
        import app.main  # noqa: F401  (registra o tipo ao ser importado)
        self.assertEqual(mimetypes.guess_type("Inter-Variable.woff2")[0], "font/woff2")

    def test_a_pasta_static_e_servida_e_tem_a_fonte(self):
        import app.main as main_mod
        montagem = [r for r in main_mod.app.routes if getattr(r, "path", "") == "/static"]
        self.assertEqual(len(montagem), 1)
        self.assertTrue((Path(montagem[0].app.directory) / "fonts" / "Inter-Variable.woff2").is_file())

    def test_a_fonte_e_publica_como_o_css_o_login_precisa_dela(self):
        fonte = Path(APP / "main.py").read_text(encoding="utf-8")
        self.assertIn('"/static/"', fonte)  # tudo em /static/ (inclusive as fontes) é servido sem login


class TestAbasNaoQuebramOTexto(unittest.TestCase):
    def test_aba_nao_quebra_linha_e_o_conjunto_de_abas_pode_descer_de_linha(self):
        self.assertIn("white-space:nowrap", _regra(".tab"))
        self.assertIn("flex-wrap:wrap", _regra(".tabs"))

    def test_no_celular_as_abas_ficam_um_pouco_mais_juntas(self):
        self.assertRegex(CSS_SEM_COMENTARIOS, r"@media \(max-width:480px\)\{\.tab\{padding-inline:var\(--sp-3\);\}\}")


if __name__ == "__main__":
    unittest.main()
