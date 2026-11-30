"""Teste do PASSO 2.2 do plano visual (Fase 2 — Sistema de design): hierarquia de textos.

- .card h3 em 18px (--fs-lg) / peso 600 (era 15,5px/700 — quase do mesmo tamanho do corpo antes
  do passo 2.1, e com o mesmo peso "gritado" de tudo o mais que também era 700);
- .section-title e thead th viram UM padrão só: --fs-sm (14px) / peso 600 / caixa normal (nada de
  text-transform:uppercase) — antes eram dois estilos de rótulo parecidos, mas não iguais;
- só dois pesos de fonte no resto do sistema (400 e 600); 700 fica reservado a h1 e aos valores
  de KPI (.kpi .v, .manut-kpi .v) — todo font-weight:700 que não é um desses três vira 600, e o
  antigo font-weight:500 (nem 400 nem 600) desaparece.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"


class TestTituloDeCard(unittest.TestCase):
    def test_card_h2_e_18px_peso_600(self):
        """O título de cartão é de nível 2 (era h3 e pulava o nível 2; PAD-06, 17/11/2026): o tamanho e o peso vêm da regra, não da etiqueta, e a tela ficou igual."""
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"\.card h2\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("font-size:var(--fs-lg)", regra)
        self.assertIn("font-weight:600", regra)


class _Titulos(HTMLParser):
    """Os níveis dos títulos (h1 a h6) de um modelo, na ordem em que aparecem."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.niveis = []

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r"h[1-6]", tag):
            self.niveis.append(int(tag[1]))


MACRO = re.compile(r"\{%-?\s*macro\b.*?\{%-?\s*endmacro\s*-?%\}", re.S)


def _niveis_do_texto(texto):
    p = _Titulos()
    p.feed(texto)
    return p.niveis


def _niveis(caminho):
    """Os níveis dos títulos da tela, sem os dos {% macro %} (um macro fica escrito no começo do arquivo mas é desenhado mais abaixo, depois do título da tela: ver _niveis_dos_macros)."""
    return _niveis_do_texto(MACRO.sub("", caminho.read_text(encoding="utf-8")))


def _niveis_dos_macros(caminho):
    return [_niveis_do_texto(m.group(0)) for m in MACRO.finditer(caminho.read_text(encoding="utf-8"))]


class TestNiveisDeTituloSemSalto(unittest.TestCase):
    """PAD-06 (17/11/2026): o título da tela é de nível 1, o dos cartões de nível 2 e o subtítulo de dentro de um cartão de nível 3. Antes os cartões eram de nível 3 e pulavam o 2
    (o leitor de tela anunciava um nível que não existia). Para quem enxerga nada mudou: o tamanho e o peso vêm da classe."""

    def test_nenhuma_tela_pula_nivel(self):
        for caminho in sorted(TEMPLATES_DIR.glob("*.html")):
            niveis = _niveis(caminho)
            if not niveis or caminho.name.startswith("_"):
                continue
            self.assertEqual(niveis[0], 1, f"{caminho.name}: o primeiro título de uma tela é o de nível 1 {niveis}")
            for anterior, atual in zip(niveis, niveis[1:]):
                self.assertLessEqual(atual, anterior + 1, f"{caminho.name}: pula do nível {anterior} para o {atual} {niveis}")

    def test_o_pedaco_incluido_numa_tela_comeca_no_nivel_2(self):
        """Os modelos que começam com _ são incluídos dentro de uma tela que já tem o h1: o título de cartão deles é o de nível 2."""
        for caminho in sorted(TEMPLATES_DIR.glob("_*.html")):
            niveis = _niveis(caminho)
            if niveis:
                self.assertEqual(niveis[0], 2, f"{caminho.name}: {niveis}")
                for anterior, atual in zip(niveis, niveis[1:]):
                    self.assertLessEqual(atual, anterior + 1, f"{caminho.name}: {niveis}")

    def test_o_macro_que_desenha_um_cartao_comeca_no_nivel_2(self):
        achou = 0
        for caminho in sorted(TEMPLATES_DIR.glob("*.html")):
            for niveis in _niveis_dos_macros(caminho):
                if niveis:
                    achou += 1
                    self.assertEqual(niveis[0], 2, f"{caminho.name}: {niveis}")
                    for anterior, atual in zip(niveis, niveis[1:]):
                        self.assertLessEqual(atual, anterior + 1, f"{caminho.name}: {niveis}")
        self.assertGreaterEqual(achou, 1, "o teste não achou nenhum macro com título (o card_pizza do Dashboard tem um)")

    def test_so_os_niveis_1_2_e_3_estao_em_uso(self):
        for caminho in sorted(TEMPLATES_DIR.glob("*.html")):
            todos = _niveis_do_texto(caminho.read_text(encoding="utf-8"))
            self.assertEqual([n for n in todos if n > 3], [], f"{caminho.name}: título de nível 4 ou mais (hoje só existem os níveis 1, 2 e 3)")

    def test_o_css_do_titulo_de_cartao_acompanha_o_nivel_2(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        for antigo in (".card h3", ".card-cabecalho h3", ".card-linha h3", "a.card h3", ".fila-topo h3", ".titulo-com-ajuda h3"):
            self.assertNotIn(antigo + "{", css.replace(" {", "{"), f"a regra {antigo} sobrou: o título de cartão agora é h2")
            self.assertNotIn(antigo + "::", css, antigo)
        for novo in (".card h2{", ".card-cabecalho h2{", ".card-linha h2{", "a.card h2{", "a.card h2::after{", ".fila-topo h2{", ".titulo-com-ajuda h2{"):
            self.assertIn(novo, css.replace(" {", "{"), novo)

    def test_o_titulo_de_secao_fora_de_cartao_tem_a_regra_propria(self):
        """O título "Relatórios antigos da planilha" do Resumo de Locação não está dentro de um cartão: o h3 dele tinha o tamanho padrão do navegador (18,72 px, negrito 700); virou h2 e usa o tamanho
        e o peso do título de cartão (18 px, 600) escritos na própria classe."""
        css = CSS_PATH.read_text(encoding="utf-8")
        regra = re.search(r"\.rl-titulo\{([^}]*)\}", css).group(1).replace(" ", "")
        self.assertIn("font-size:var(--fs-lg)", regra)
        self.assertIn("font-weight:600", regra)
        self.assertIn('<h2 class="rl-titulo">', (TEMPLATES_DIR / "resumo_locacao.html").read_text(encoding="utf-8"))

    def test_o_readme_traz_a_regra_dos_niveis(self):
        readme = (CSS_PATH.parent.parent.parent.parent / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Níveis dos títulos**")[1].split("\n- **")[0]
        for esperado in ("h1", "h2", "h3", "tests/test_hierarquia_de_titulos.py"):
            self.assertIn(esperado, trecho)

    def test_o_subtitulo_de_dentro_do_cartao_e_h3_e_tem_a_propria_regra(self):
        """Os dois subtítulos (a agenda do Dashboard e o guia da Fila) eram h4; agora são h3 e continuam com a regra própria (e não herdam a do título de cartão)."""
        css = CSS_PATH.read_text(encoding="utf-8")
        self.assertIn(".agenda-bloco h3{", css)
        self.assertIn(".fila-grupo-guia h3{", css)
        self.assertNotIn(".agenda-bloco h4", css)
        self.assertNotIn(".fila-grupo-guia h4", css)


class TestSectionTitleETheadUnificados(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _regra(self, seletor):
        m = re.search(re.escape(seletor) + r"\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, f"não achei a regra {seletor}")
        return m.group(1).replace(" ", "")

    def test_section_title_e_thead_th_tem_o_mesmo_tamanho_e_peso(self):
        section = self._regra(".section-title")
        thead = self._regra("thead th")
        self.assertIn("font-size:var(--fs-sm)", section)
        self.assertIn("font-size:var(--fs-sm)", thead)
        self.assertIn("font-weight:600", section)
        self.assertIn("font-weight:600", thead)

    def test_nenhum_dos_dois_fica_em_caixa_alta(self):
        section = self._regra(".section-title")
        thead = self._regra("thead th")
        self.assertNotIn("text-transform:uppercase", section)
        self.assertNotIn("text-transform:uppercase", thead)


class TestPesosDaFonte(unittest.TestCase):
    """700 só em h1 e nos valores de KPI; nada de font-weight:500 (peso "no meio do caminho")."""

    def test_700_so_aparece_em_h1_e_kpi(self):
        ocorrencias = []
        for arquivo in [CSS_PATH] + list(TEMPLATES_DIR.glob("*.html")):
            texto = arquivo.read_text(encoding="utf-8")
            for m in re.finditer(r"font-weight:\s*700", texto):
                trecho = texto[max(0, m.start() - 80):m.start()]
                ocorrencias.append((arquivo.name, trecho[-60:]))
        permitido = lambda trecho: (
            "page-head h1" in trecho or ".kpi .v" in trecho or ".manut-kpi .v" in trecho
            or "erro-card h1" in trecho or "login-card h1" in trecho
        )
        nao_permitidas = [(arq, t) for arq, t in ocorrencias if not permitido(t)]
        self.assertEqual(nao_permitidas, [], f"font-weight:700 fora de h1/KPI: {nao_permitidas}")

    def test_font_weight_500_nao_existe_mais(self):
        for arquivo in [CSS_PATH] + list(TEMPLATES_DIR.glob("*.html")):
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn("font-weight:500", texto.replace(" ", ""), f"sobrou font-weight:500 em {arquivo.name}")

    def test_h1_e_valores_de_kpi_continuam_em_700(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        for seletor in (".page-head h1", ".kpi .v", ".manut-kpi .v"):
            m = re.search(re.escape(seletor) + r"\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"não achei {seletor}")
            self.assertIn("font-weight:700", m.group(1).replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
