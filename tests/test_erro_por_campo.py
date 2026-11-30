"""Teste do PASSO 3.1 do plano visual (Fase 3 — Formulários e tabelas): erro por campo.

- CSS: campo inválido (:user-invalid, e [aria-invalid="true"] para navegadores sem
  :user-invalid) ganha borda vermelha e fundo levemente avermelhado. São regras SEPARADAS
  de propósito — numa lista com vírgula, um navegador que não conhece :user-invalid
  descartaria a lista inteira, inclusive a parte do aria-invalid;
- .campo-erro (a mensagem embaixo do campo) usa o vermelho de erro do tema, com
  contraste >= 4.5:1 sobre as superfícies onde aparece, nos dois temas;
- script em base.html: ouve "invalid" (na captura, porque esse evento não borbulha),
  cancela o balão nativo, mostra a mensagem em português abaixo do campo, marca
  aria-invalid/aria-describedby, limpa ao corrigir (input/change) e acompanha o
  :user-invalid ao sair do campo (focusout). Não muda nenhuma validação nem rota:
  erro do servidor continua na faixa flash do topo.

Só verifica a estrutura do CSS/HTML (o comportamento em si foi conferido ao vivo no
navegador, na cópia isolada do banco).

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

RAIZ = Path(__file__).resolve().parent.parent
CSS_PATH = RAIZ / "app" / "static" / "css" / "style.css"
BASE_HTML = RAIZ / "app" / "templates" / "base.html"
TEMPLATES_DIR = RAIZ / "app" / "templates"


def _luminancia(rgb):
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(hex1, hex2):
    def rgb(h):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    l1, l2 = _luminancia(rgb(hex1)), _luminancia(rgb(hex2))
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


class TestEstiloDoCampoInvalido(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")
        # sem os comentários: um comentário logo antes de uma regra viraria "parte do seletor"
        self.css_sem_comentarios = re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)

    def _regras_com(self, trecho):
        return [m for m in re.finditer(r"([^{}]+)\{([^}]*)\}", self.css_sem_comentarios) if trecho in m.group(1)]

    def test_user_invalid_e_aria_invalid_em_regras_separadas(self):
        for m in self._regras_com(":user-invalid"):
            self.assertNotIn("aria-invalid", m.group(1), "lista com :user-invalid e aria-invalid juntos")
        for m in self._regras_com('[aria-invalid="true"]'):
            self.assertNotIn(":user-invalid", m.group(1), "lista com :user-invalid e aria-invalid juntos")

    def test_campo_invalido_tem_borda_vermelha_e_fundo_avermelhado(self):
        for seletor in ('input:user-invalid, select:user-invalid, textarea:user-invalid',
                        'input[aria-invalid="true"], select[aria-invalid="true"], textarea[aria-invalid="true"]'):
            m = re.search(re.escape(seletor) + r"\{([^}]*)\}", self.css)
            self.assertIsNotNone(m, f"não achei a regra {seletor}")
            regra = m.group(1).replace(" ", "")
            self.assertIn("border-color:var(--bad-fg)", regra)
            self.assertIn("background:var(--bad-bg)", regra)

    def test_mensagem_usa_o_vermelho_de_erro(self):
        m = re.search(r"\.campo-erro\{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn("color:var(--bad-fg)", m.group(1).replace(" ", ""))


class TestContrasteDaMensagem(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text(encoding="utf-8")

    def _token(self, bloco_regex, token):
        bloco = re.search(bloco_regex, self.css, re.S)
        self.assertIsNotNone(bloco)
        m = re.search(re.escape(token) + r":(#[0-9A-Fa-f]{6})", bloco.group(0))
        self.assertIsNotNone(m, f"não achei {token}")
        return m.group(1)

    def test_contraste_minimo_nos_dois_temas(self):
        claro = r":root\{.*?\n\}"
        escuro = r':root\[data-theme="dark"\]\{.*?\n\}'
        for nome, bloco in (("claro", claro), ("escuro", escuro)):
            erro = self._token(bloco, "--bad-fg")
            for fundo in ("--surface", "--surface-2"):
                c = _contraste(erro, self._token(bloco, fundo))
                self.assertGreaterEqual(c, 4.5, f"mensagem de erro sobre {fundo} no tema {nome}: {c:.2f}:1")
            c_texto = _contraste(self._token(bloco, "--text"), self._token(bloco, "--bad-bg"))
            self.assertGreaterEqual(c_texto, 4.5, f"texto digitado sobre o fundo do erro no tema {nome}: {c_texto:.2f}:1")


class TestScriptDeErroPorCampo(unittest.TestCase):
    def setUp(self):
        html = ler_tela("base.html")
        m = re.search(r"// erro por campo: quando o navegador barra.*?\n\(function\(\)\{(.*?)\n\}\)\(\);", html, re.S)
        self.assertIsNotNone(m, "não achei o bloco do script de erro por campo em base.html")
        self.script = m.group(1)

    def test_ouve_invalid_na_captura_e_cancela_o_balao_nativo(self):
        self.assertTrue(
            re.search(r"addEventListener\('invalid',\s*function\(ev\)\{.*?\},\s*true\);", self.script, re.S),
            "o ouvinte de 'invalid' precisa estar na fase de captura (terceiro argumento true)",
        )
        self.assertIn("ev.preventDefault()", self.script)

    def test_marca_aria_invalid_e_describedby_e_role_alert(self):
        self.assertIn("setAttribute('aria-invalid', 'true')", self.script)
        self.assertIn("aria-describedby", self.script)
        self.assertIn("setAttribute('role', 'alert')", self.script)

    def test_limpa_ao_corrigir_e_acompanha_o_user_invalid(self):
        self.assertIn("addEventListener('input', atualizar)", self.script)
        self.assertIn("addEventListener('change', atualizar)", self.script)
        self.assertIn("addEventListener('focusout'", self.script)
        self.assertIn(":user-invalid", self.script)
        # navegador sem :user-invalid lança erro de sintaxe no matches() — não pode quebrar a página
        self.assertRegex(self.script, r"try \{ if\(el\.matches\(':user-invalid'\)\).*?catch\(e\)")

    def test_mensagens_em_portugues_para_cada_tipo_de_erro(self):
        for texto in (
            "Preencha este campo.",
            "Escolha uma opção da lista.",
            "Marque esta caixinha para continuar.",
            "Escolha um arquivo.",
            "Digite um e-mail válido, como nome@empresa.com.",
            "Digite pelo menos ",
            "O valor mínimo é ",
            "O valor máximo é ",
            "Digite um número inteiro",
            "casas decimais.",
        ):
            self.assertIn(texto, self.script)

    def test_erro_personalizado_da_pagina_e_mantido_como_esta(self):
        self.assertIn("if(v.customError) return el.validationMessage;", self.script)

    def test_nao_mexe_na_validacao(self):
        # nada de setCustomValidity/novalidate/checkValidity: as regras continuam as do HTML
        self.assertNotIn("setCustomValidity", self.script)
        self.assertNotIn("novalidate", self.script)
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            self.assertNotIn("novalidate", arquivo.read_text(encoding="utf-8"), f"{arquivo.name} tem novalidate")

    def test_script_de_carregamento_do_passo_2_7_continua_la(self):
        html = ler_tela("base.html")
        self.assertIn("'Salvando...'", html)
        self.assertIn("addEventListener('pageshow'", html)


if __name__ == "__main__":
    unittest.main()
