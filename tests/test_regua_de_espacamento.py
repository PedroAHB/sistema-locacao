"""Teste do PASSO 2.3 do plano visual (Fase 2 — Sistema de design): régua de espaçamento.

- 6 variáveis --sp-1 a --sp-6 (4/8/12/16/24/32px) definidas no :root;
- os 25 valores soltos de padding/margin/gap que existiam no CSS (incluindo 7, 9, 11,
  17, 22) foram migrados para elas — só ficam de fora as exceções documentadas:
  o "gap:1px" dos KPIs (linha-fina, não é ritmo visual) e valores maiores que
  qualquer token (40px/60px do respiro no rodapé da página, 50px do estado vazio);
- .grid-2/.grid-3/.grid-4 usam a mesma régua, e os 16px entre cards da tela de
  relatório (passo 1.1) continuam exatamente 16px (--sp-4), sem mudar.

Só verifica a estrutura do CSS, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"


class TestTokensDeEspacamento(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def test_seis_tokens_definidos_no_root(self):
        raiz = re.search(r":root\{([^}]*)\}", self.css, re.S)
        self.assertIsNotNone(raiz)
        bloco = raiz.group(1).replace(" ", "")
        for nome, valor in (
            ("--sp-1", "4px"), ("--sp-2", "8px"), ("--sp-3", "12px"),
            ("--sp-4", "16px"), ("--sp-5", "24px"), ("--sp-6", "32px"),
        ):
            self.assertIn(f"{nome}:{valor}", bloco, f"{nome} não está {valor} no :root")


class TestValoresSoltosForamMigrados(unittest.TestCase):
    """Toda declaração de padding/margin/gap deve usar var(--sp-*), 0, auto ou uma
    das exceções documentadas — nenhum número solto de ritmo visual deve sobrar."""

    EXCECOES = {"1px", "-1px", "40px", "60px", "50px", "22px"}      # 22px: a largura do botão grande (.btn-lg) da tela de relatório

    def test_nenhum_valor_solto_fora_das_excecoes(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        padroes = re.finditer(
            r"(?<![\w-])((?:padding|margin)(?:-(?:top|bottom|left|right))?|gap)\s*:\s*([^;{}]+);",
            css,
        )
        sobrando = []
        for m in padroes:
            prop, valor = m.group(1), m.group(2)
            for tok in re.findall(r"-?\d+(?:\.\d+)?px", valor):
                if tok not in self.EXCECOES:
                    sobrando.append((prop, valor, tok))
        self.assertEqual(sobrando, [], f"valores fora da régua e fora das exceções: {sobrando}")


class TestOutrosArquivosCssNaRegua(unittest.TestCase):
    """PAD-10 da análise do frontend de 16/11/2026: o teste acima só lia o style.css, e a tela de entrada e a de erro (login.css e erro.css, carregados junto com o style.css) usavam
    espaços de 5, 6, 11, 14, 18, 20, 22 e 36 px. Agora os dois usam só os tokens da régua (--sp-N) e este teste os lê; a folha do Resumo (documento-folha.css) imita a página impressa
    e é a única exceção, escrita no próprio arquivo e aqui."""

    PASTA = CSS_PATH.parent
    NA_REGUA = ("login.css", "erro.css")
    FORA_DA_REGUA = {"documento-folha.css": "imita a página impressa do Resumo de Locação (A4, Calibri, medidas em pontos, papel branco): tem as próprias medidas e cores"}

    EXCECOES_DESTES = {"1px", "-1px"}            # só a linha fina: as outras exceções do style.css (40, 50, 60 e o 22 px da largura do botão grande) NÃO valem para estas telas

    def test_login_e_erro_usam_so_a_regua(self):
        for nome in self.NA_REGUA:
            css = (self.PASTA / nome).read_text(encoding="utf-8")
            sobrando = []
            for m in re.finditer(r"(?<![\w-])((?:padding|margin)(?:-(?:top|bottom|left|right))?|gap)\s*:\s*([^;{}]+);", css):
                for tok in re.findall(r"-?\d+(?:\.\d+)?px", m.group(2)):
                    if tok not in self.EXCECOES_DESTES:
                        sobrando.append((m.group(1), m.group(2), tok))
            self.assertEqual(sobrando, [], f"{nome}: espaço fora da régua {sobrando}")

    def test_o_readme_traz_a_regua_dos_arquivos_de_css(self):
        readme = (CSS_PATH.parent.parent.parent.parent / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Régua de espaços em todos os arquivos de CSS**")[1].split("\n- **")[0]
        for esperado in ("login.css", "erro.css", "documento-folha.css", "tests/test_regua_de_espacamento.py"):
            self.assertIn(esperado, trecho)

    def test_login_e_erro_usam_os_tokens_na_tela_de_entrada(self):
        css = (self.PASTA / "login.css").read_text(encoding="utf-8")
        self.assertIn("padding:var(--sp-6); width:100%; max-width:360px;", css)
        self.assertIn("margin-top:calc(var(--sp-3) * -1);", css)                       # o aviso de "voltar" colado na frase de cima (era -12px)
        self.assertIn("padding:var(--sp-6); max-width:420px;", (self.PASTA / "erro.css").read_text(encoding="utf-8"))

    def test_a_folha_do_resumo_e_a_unica_excecao_e_diz_por_que(self):
        for nome in self.FORA_DA_REGUA:
            cabecalho = (self.PASTA / nome).read_text(encoding="utf-8").split("*/", 1)[0]
            self.assertIn("FORA do style.css e da régua", cabecalho, nome)

    def test_todo_arquivo_css_esta_numa_das_listas(self):
        """Um arquivo CSS novo tem de entrar na régua (e neste teste) ou ser uma exceção escrita."""
        existentes = {c.name for c in self.PASTA.glob("*.css")}
        self.assertEqual(sorted(existentes - {"style.css", *self.NA_REGUA, *self.FORA_DA_REGUA}), [], "arquivo CSS fora das duas listas do teste da régua")
        self.assertEqual(sorted({"style.css", *self.NA_REGUA, *self.FORA_DA_REGUA} - existentes), [], "a lista cita um arquivo CSS que não existe mais")


class TestGridsUsamAMesmaRegua(unittest.TestCase):
    def test_grid_2_3_4_usam_sp_4(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        for seletor in (".grid-2", ".grid-3", ".grid-4"):
            m = re.search(re.escape(seletor) + r"\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"não achei {seletor}")
            self.assertIn("gap:0var(--sp-4)", m.group(1).replace(" ", ""))

    def test_espacamento_entre_cards_do_relatorio_continua_16px(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        m = re.search(r"\.grid-valor-comparativo\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        self.assertIn("gap:var(--sp-4)", m.group(1).replace(" ", ""))
        m2 = re.search(r"\.valor-comparativo\{([^}]*)\}", css)
        self.assertIsNotNone(m2)
        self.assertIn("margin:var(--sp-4)0", m2.group(1).replace(" ", ""))


class TestExcecaoDaTabelaDeEquipamentosPreservaDiferenca(unittest.TestCase):
    """padding lateral menor num quadro médio (até 1160 px) — se os dois virassem o
    mesmo token, a régua teria apagado esse ajuste responsivo por acidente."""

    def test_padding_lateral_estreito_e_menor_que_o_padrao(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        base = re.search(r"\n  \.tabela-cartao th, \.table-wrap \.tabela-cartao tbody td\{([^}]*)\}", css)
        estreito = re.search(
            r"\(max-width:1160px\)\{\.table-wrap \.tabela-equipamentos th, \.table-wrap \.tabela-equipamentos tbody td\{([^}]*)\}\}",
            css,
        )
        self.assertIsNotNone(base)
        self.assertIsNotNone(estreito)
        self.assertIn("--sp-3", base.group(1))
        self.assertIn("--sp-2", estreito.group(1))
        self.assertNotEqual(base.group(1), estreito.group(1))


if __name__ == "__main__":
    unittest.main()
