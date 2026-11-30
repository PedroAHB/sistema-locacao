"""Teste do PASSO 2.6 do plano visual (Fase 2 — Sistema de design): botões.

Decisão do usuário para este passo: os botões "+ Novo ..." continuam cinza claro
(.btn-accent) como destaque de criação — não migram para o azul-marinho
(.btn-primary). Por isso o cinza claro continua existindo como uma 4ª variante
deliberada, ao lado de .btn-primary (azul-marinho), .btn-ghost (contorno,
usado como secundário) e .btn-danger (vermelho).

- .btn entre 40 e 44px de altura (min-height:40px, sem exceder 44 no uso comum);
  .btn-sm com no mínimo 34px;
- .btn-accent (cinza claro) só para ABRIR ou COMEÇAR algo novo ("+ Novo ...") — e, desde o PAD-04
  (17/11/2026), nunca num botão que grava o formulário (tests/test_cor_do_botao.py) —
  "Cancelar" nunca é vermelho nem cinza claro, sempre .btn-ghost; "Excluir"/"Inativar" (e
  "Remover", que por baixo é uma exclusão) continuam vermelhos;
- estados: hover em todas as 4 variantes (inclusive .btn-danger, que não tinha),
  active e focus já eram compartilhados por todo `.btn` e continuam;
- corrigido de passagem: .erro-card e .login-card (e o menu de busca de cliente
  em calculadora.html/financeiro.html, montado por JS) ainda referenciavam as
  variáveis antigas --radius/--shadow (removidas no passo 2.4) — raio e sombra
  dessas telas estavam quebrados (var() para uma variável que não existe mais
  é ignorado pelo navegador); agora usam --r-lg/--r-md/--shadow-card/--shadow-pop.
- corrigido de passagem: texto branco sobre --navy no tema escuro (#4C6FE5)
  media 4.46:1 de contraste — abaixo dos 4.5:1 exigidos. --navy no escuro
  precisa ficar mais claro para continuar legível como TEXTO/link num fundo
  escuro, mas isso mesmo o deixa fraco como FUNDO sob texto branco. Um token
  novo, --navy-solid (só usado como fundo sólido atrás de texto branco —
  .btn-primary e a etapa "atual" da OS), é mais escuro no tema escuro para
  cobrir os dois casos sem conflito.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de
negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"


class TestTamanhosDeBotao(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _min_height(self, regra):
        """O min-height em px, escrito direto ou pelo token (--h-controle: 44 px; --h-controle-sm: 36 px; PAD-02 e PAD-03 da análise de 16/11/2026)."""
        mm = re.search(r"min-height:(?:(\d+)px|var\(--(h-controle(?:-sm)?)\))", regra)
        if mm is None:
            return None
        if mm.group(1):
            return int(mm.group(1))
        return int(re.search(r"--" + mm.group(2) + r":(\d+)px", self.css).group(1))

    def test_btn_tem_altura_minima_entre_40_e_44(self):
        m = re.search(r"^\.btn\{([^}]*)\}", self.css, re.M)
        self.assertIsNotNone(m)
        altura = self._min_height(m.group(1).replace(" ", ""))
        self.assertIsNotNone(altura, "· .btn precisa de min-height")
        self.assertGreaterEqual(altura, 40)
        self.assertLessEqual(altura, 44)

    def test_btn_sm_tem_altura_minima_de_36(self):
        """Era 34 (um botão de formulário saía com 34 px e um link com 36 px, 2 px desencontrados lado a lado): PAD-02."""
        m = re.search(r"\.btn-sm\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        altura = self._min_height(m.group(1).replace(" ", ""))
        self.assertIsNotNone(altura, "· .btn-sm precisa de min-height")
        self.assertGreaterEqual(altura, 36)


class TestEstadosDeBotao(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_as_quatro_variantes_tem_hover(self):
        for seletor in (".btn-primary", ".btn-accent", ".btn-ghost", ".btn-danger"):
            self.assertIn(f"{seletor}:hover", self.css, f"falta hover em {seletor}")

    def test_active_e_disabled_continuam_compartilhados(self):
        self.assertIn(".btn:active{filter:brightness(.92);}", self.css.replace(" ", ""))
        self.assertIn(".btn:disabled{opacity:.6;cursor:default;}", self.css.replace(" ", ""))

    def test_foco_do_btn_continua_no_grupo_compartilhado(self):
        self.assertRegex(self.css, r"\.btn:focus-visible,")


class TestSomenteExcluirEInativarSaoVermelhos(unittest.TestCase):
    """'Cancelar' nunca é vermelho nem cinza claro — sempre contorno (.btn-ghost)."""

    def test_nenhum_cancelar_usa_danger_ou_accent(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            texto = arquivo.read_text(encoding="utf-8")
            for m in re.finditer(r'class="btn[^"]*"[^>]*>\s*Cancelar\b', texto):
                self.assertNotIn("btn-danger", m.group(0), f"{arquivo.name}: Cancelar em vermelho")
                self.assertNotIn("btn-accent", m.group(0), f"{arquivo.name}: Cancelar em cinza claro")

    def test_marcar_como_nao_devolvido_nao_e_mais_vermelho(self):
        texto = (TEMPLATES_DIR / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('class="btn btn-ghost" type="submit">Marcar como não devolvido', texto)


class TestAccentReservadoParaCriacao(unittest.TestCase):
    """Ações que não criam nada novo (entrar, voltar, salvar edição, concluir)
    não usam mais o cinza claro de destaque de criação."""

    def test_entrar_e_voltar_ao_inicio_sao_primarios(self):
        login = (TEMPLATES_DIR / "login.html").read_text(encoding="utf-8")
        erro = (TEMPLATES_DIR / "erro.html").read_text(encoding="utf-8")
        self.assertIn('class="btn btn-primary" type="submit">Entrar', login)
        self.assertIn('class="btn btn-primary" href="/">Voltar ao início', erro)

    def test_concluir_os_e_salvar_plano_sao_primarios(self):
        os_detalhe = (TEMPLATES_DIR / "manutencao_os_detalhe.html").read_text(encoding="utf-8")
        plano_form = (TEMPLATES_DIR / "manutencao_plano_form.html").read_text(encoding="utf-8")
        self.assertIn('class="btn btn-primary u-fit" type="submit">Concluir OS', os_detalhe)         # u-fit = width:fit-content (antes escrito no style; PAD-01)
        self.assertIn('class="btn btn-primary" type="submit">Salvar plano', plano_form)

    def test_o_botao_de_gravar_tem_a_mesma_cor_ao_criar_e_ao_editar(self):
        """Antes o botão da Calculadora e do relatório trocava de cor com o texto (cinza claro "Gerar contrato", azul "Salvar alterações"); desde o PAD-04 (17/11/2026) é azul nos dois casos."""
        calc = (TEMPLATES_DIR / "calculadora.html").read_text(encoding="utf-8")
        novo_relatorio = (TEMPLATES_DIR / "locacoes_relatorio_novo.html").read_text(encoding="utf-8")
        self.assertIn('<button class="btn btn-primary" type="submit">{{ "Salvar alterações" if locacao else "Gerar contrato" }}</button>', calc)
        self.assertIn('<button class="btn btn-primary" type="submit">{{ "Salvar alterações" if relatorio else "Salvar relatório" }}</button>', novo_relatorio)


class TestVariaveisAntigasCorrigidas(unittest.TestCase):
    def test_nenhum_template_referencia_radius_ou_shadow_antigos(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn("var(--radius)", texto, f"{arquivo.name} ainda usa --radius")
            self.assertNotRegex(texto, r"var\(--shadow\)(?!-)", msg=f"{arquivo.name} ainda usa --shadow")


def _luminancia(rgb):
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(rgb1, rgb2):
    l1, l2 = _luminancia(rgb1), _luminancia(rgb2)
    claro, escuro = max(l1, l2), min(l1, l2)
    return (claro + 0.05) / (escuro + 0.05)


def _hex_para_rgb(hexcolor):
    hexcolor = hexcolor.lstrip("#")
    return tuple(int(hexcolor[i:i + 2], 16) for i in (0, 2, 4))


class TestContrasteDoBotaoPrimarioNoEscuro(unittest.TestCase):
    """texto branco sobre --navy no escuro (#4C6FE5) media 4.46:1 — abaixo do
    exigido. --navy-solid precisa garantir >=4.5:1 com branco nos dois temas."""

    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _valor_do_token(self, bloco_regex, token):
        m = re.search(bloco_regex, self.css, re.S)
        self.assertIsNotNone(m)
        mm = re.search(re.escape(token) + r":(#[0-9A-Fa-f]{6})", m.group(0))
        self.assertIsNotNone(mm, f"não achei {token}")
        return mm.group(1)

    def test_navy_solid_passa_4_5_com_branco_nos_dois_temas(self):
        for bloco_regex in (r":root\{.*?\n\}", r':root\[data-theme="dark"\]\{.*?\n\}'):
            valor = self._valor_do_token(bloco_regex, "--navy-solid")
            contraste = _contraste((255, 255, 255), _hex_para_rgb(valor))
            self.assertGreaterEqual(contraste, 4.5, f"--navy-solid {valor} só dá {contraste:.2f}:1 com branco")

    def test_btn_primary_e_etapa_atual_usam_navy_solid(self):
        self.assertRegex(self.css, r"\.btn-primary\{background:var\(--navy-solid\)")
        self.assertRegex(self.css, r"\.os-etapa\.atual\{background:var\(--navy-solid\)")


if __name__ == "__main__":
    unittest.main()
