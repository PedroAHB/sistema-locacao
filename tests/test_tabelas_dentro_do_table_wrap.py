"""Teste do PASSO 1.1 do plano visual (Fase 1 — eliminar a rolagem horizontal da página):

- todas as tabelas "de lista" que estavam fora de .table-wrap passam a estar dentro dele
  (Dashboard: Clientes com maior volume/faturamento e Fila de revisão; Configurações: Backups
  salvos; Contrato: resumo de valores e Dados originais preservados);
- o table{min-width:560px} global vira .table-wrap table{min-width:560px} — só as tabelas de
  lista carregam esse piso, não as pequenas tabelas de resumo (.compacta, .tabela-igual-espacada),
  que continuam de fora de propósito (não precisam rolar, precisam encolher);
- os filhos diretos de .grid-2/.grid-3/.grid-4 ganham min-width:0, para uma tabela dentro deles
  não empurrar a página inteira para o lado.

Só verifica a estrutura (HTML/CSS), sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"
CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"


def _tabela_apos_titulo_esta_no_wrap(html, titulo):
    """Confere se, entre o texto `titulo` (o <h2>/rótulo do card) e a próxima <table>, existe
    um <div class="table-wrap"> abrindo — ou seja, a tabela daquele card ficou dentro dele."""
    pos_titulo = html.index(titulo)
    pos_table = html.index("<table", pos_titulo)
    return re.search(r'<div class="table-wrap[ "]', html[pos_titulo:pos_table]) is not None          # (pode ter peça u-* junto, como "table-wrap u-mt-3")


def _tabela_com_conteudo_esta_no_wrap(html, conteudo_da_tabela):
    """Confere se `conteudo_da_tabela` (um texto que já está DENTRO da tabela, sem cabeçalho
    de card antes) fica depois do <div class="table-wrap"> mais próximo e antes do </div> dele."""
    pos = html.index(conteudo_da_tabela)
    pos_wrap = max(m.start() for m in re.finditer(r'<div class="table-wrap[ "]', html[:pos]))
    pos_table = html.index("<table", pos_wrap)
    # nada de </table> (fim da tabela) entre o wrap e o conteúdo — senão o wrap é de outra tabela
    return pos_table < pos and "</table>" not in html[pos_wrap:pos]


class TestTabelasAgoraDentroDoTableWrap(unittest.TestCase):
    def test_dashboard_clientes_com_maior_volume(self):
        html = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_apos_titulo_esta_no_wrap(html, "Clientes com maior volume"))

    def test_dashboard_clientes_com_maior_faturamento(self):
        html = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_apos_titulo_esta_no_wrap(html, "Clientes com maior faturamento"))

    def test_dashboard_fila_de_revisao(self):
        html = (TEMPLATES_DIR / "dashboard.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_apos_titulo_esta_no_wrap(html, "Fila de revisão"))

    def test_config_backups_salvos(self):
        html = (TEMPLATES_DIR / "config.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_apos_titulo_esta_no_wrap(html, "Backups salvos"))

    def test_locacoes_detalhe_resumo_de_valores(self):
        html = (TEMPLATES_DIR / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_com_conteudo_esta_no_wrap(html, "Subtotal dos itens"))

    def test_locacoes_detalhe_dados_originais(self):
        html = (TEMPLATES_DIR / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertTrue(_tabela_com_conteudo_esta_no_wrap(html, "Endereço do evento"))


class TestRegraDeMinWidthPorContexto(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_table_generico_nao_tem_mais_min_width_fixo(self):
        # a regra "table{...}" (sem seletor antes) não pode mais trazer min-width:560px direto
        m = re.search(r"(?<![.\w-])table\{[^}]*\}", self.css)
        self.assertIsNotNone(m, "regra base de table sumiu do CSS")
        self.assertNotIn("min-width", m.group(0))

    def test_table_wrap_table_tem_o_piso_de_560px(self):
        m = re.search(r"\.table-wrap\s+table\{[^}]*\}", self.css)
        self.assertIsNotNone(m, "falta a regra .table-wrap table{...}")
        self.assertIn("min-width:560px", m.group(0))

    def test_tabelas_de_resumo_continuam_sem_piso_fixo(self):
        self.assertIn("min-width:0", re.search(r"\.tabela-igual-espacada\{[^}]*\}", self.css).group(0))
        # regra "table.compacta{...}" isolada, no início da linha (não ".subcard table.compacta{...}", que é outra regra)
        m = re.search(r"^table\.compacta\{[^}]*\}", self.css, re.M)
        self.assertIsNotNone(m, "falta a regra table.compacta{...}")
        self.assertIn("min-width:0", m.group(0))

    def test_filhos_dos_grids_ganham_min_width_zero(self):
        m = re.search(r"\.grid-2>\*,\s*\.grid-3>\*,\s*\.grid-4>\*\{[^}]*\}", self.css)
        self.assertIsNotNone(m, "falta a regra .grid-2>*, .grid-3>*, .grid-4>*{...}")
        self.assertIn("min-width:0", m.group(0))

    def test_tabela_de_equipamentos_mantem_seu_proprio_piso(self):
        # tabela grande e de verdade — continua com o próprio min-width, maior que o padrão (860 px: num quadro menor que 900 ela vira cartões)
        self.assertIn("min-width:860px", re.search(r"table\.tabela-equipamentos\{[^}]*\}", self.css).group(0))


class _Tabelas(HTMLParser):
    """As <table> de um modelo que NÃO estão dentro de um .table-wrap (a classe delas)."""

    VAZIOS = {"input", "br", "hr", "img", "meta", "link", "source", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pilha, self.soltas = [], []

    def handle_starttag(self, tag, attrs):
        if tag in self.VAZIOS:
            return
        classes = (dict(attrs).get("class") or "").split()
        if tag == "table" and not any("table-wrap" in c for _t, c in self.pilha):
            self.soltas.append(classes)
        self.pilha.append((tag, classes))

    def handle_endtag(self, tag):
        if tag in self.VAZIOS:
            return
        while self.pilha:
            if self.pilha.pop()[0] == tag:
                break


def _soltas_do(caminho):
    p = _Tabelas()
    p.feed(caminho.read_text(encoding="utf-8"))
    return p.soltas


class TestTabelaSoltaSoDeResumo(unittest.TestCase):
    """PAD-09 da análise do frontend de 16/11/2026: "28 tabelas fora da caixa que deixa rolar" (o 28 contava cada tela aberta; nos modelos são 8). A regra do sistema é toda tabela de LISTA dentro
    de .table-wrap; as de RESUMO (`.compacta`: rótulo e valor ou barras; `.tabela-igual-espacada`: as do Valor contratado/calculado do relatório, que no celular viram cartões, DEF-03) ficam fora
    de propósito, porque precisam encolher e não rolar (o .table-wrap lhes daria o piso de 560 px). Medido no navegador a 320, 360, 390 e 1440 px: só uma passava do cartão (a de barras de
    "Maior custo" a 320 px, por causa do piso de 80 px da barra) e foi corrigida. Esta trava escreve a exceção: só essas classes, só nestes modelos, e nada de tabela nova solta."""

    DE_RESUMO = {"compacta", "tabela-igual-espacada"}
    LIMITE_POR_MODELO = {"financeiro_pagamento.html": 2, "locacoes_relatorio_novo.html": 2, "manutencao_indicadores.html": 3, "manutencao_os_detalhe.html": 1,
                          "config_pecas.html": 1,                     # (o Guia de peças mostra uma .compacta de amostra)
                          "config_importar_planilha_conferencia.html": 1}   # (o resumo "O que vai entrar" da importação por planilha: rótulo e números)

    def test_toda_tabela_solta_e_de_resumo(self):
        soltas_de_lista = []
        for caminho in sorted(TEMPLATES_DIR.glob("*.html")):
            for classes in _soltas_do(caminho):
                if not (set(classes) & self.DE_RESUMO):
                    soltas_de_lista.append((caminho.name, " ".join(classes) or "sem classe"))
        self.assertEqual(soltas_de_lista, [], "tabela de lista fora do .table-wrap (só .compacta e .tabela-igual-espacada podem ficar de fora)")

    def test_nenhum_modelo_ganha_tabela_solta(self):
        for caminho in sorted(TEMPLATES_DIR.glob("*.html")):
            n = len(_soltas_do(caminho))
            limite = self.LIMITE_POR_MODELO.get(caminho.name, 0)
            self.assertLessEqual(n, limite, f"{caminho.name}: {n} tabelas fora do .table-wrap e o limite é {limite} (ponha a nova dentro de um <div class=\"table-wrap\">)")

    def test_o_limite_acompanha_a_descida(self):
        folgas = {c.name: (self.LIMITE_POR_MODELO.get(c.name, 0), len(_soltas_do(c))) for c in TEMPLATES_DIR.glob("*.html") if len(_soltas_do(c)) < self.LIMITE_POR_MODELO.get(c.name, 0)}
        self.assertEqual(folgas, {}, "baixe o número em LIMITE_POR_MODELO")

    def test_a_barra_de_custo_encolhe_no_celular(self):
        """A 320 px o piso de 80 px da .barra-custo fazia a tabela de barras (Manutenção → Indicadores) passar 16 px do cartão; até 400 px o piso cai para 40 px."""
        css = CSS_PATH.read_text(encoding="utf-8").replace(" ", "")
        self.assertIn(".barra-custo{height:8px;", css)
        self.assertIn("min-width:80px", re.search(r"\.barra-custo\{[^}]*\}", css).group(0))
        self.assertIn("@media(max-width:480px){.barra-custo{min-width:40px;}}", css)

    def test_o_readme_traz_a_regra_das_tabelas(self):
        readme = (CSS_PATH.parent.parent.parent.parent / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Tabelas**")[1].split("\n- **")[0]
        for esperado in (".table-wrap", ".compacta", ".tabela-igual-espacada", "tests/test_tabelas_dentro_do_table_wrap.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
