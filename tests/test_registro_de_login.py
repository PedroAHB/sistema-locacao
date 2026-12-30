"""Testes: as entradas no sistema, as senhas erradas e os bloqueios aparecem na tela Atividade.

- a senha digitada nunca é escrita, nem o texto digitado no lugar do usuário quando ele não é de ninguém (pode ser a senha, digitada no campo errado);
- durante o bloqueio nada é escrito: o arquivo da Atividade nunca é apagado e o login abre sem senha, então ninguém pode enchê-lo tentando.

Rodar com:
    python -m unittest tests.test_registro_de_login
"""
import sys
import unittest
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth  # noqa: E402
import app.main as main_mod  # noqa: E402
from app.utils import filtrar_atividade, ler_atividade_recente  # noqa: E402
from tests.test_login_com_senha_de_teste import APARELHO, SENHA_ADMIN, _Base  # noqa: E402

ERRADA = "segredo-digitado-errado"


class TestRegistroDeLogin(_Base):
    def _linhas(self, *tentativas):
        """As linhas que essas tentativas (usuário, senha) escreveram na Atividade, da mais antiga para a mais nova."""
        arquivo = main_mod.LOG_DIR / "atividade.log"
        antes = len(ler_atividade_recente(arquivo, limite=None))
        for usuario, senha in tentativas:
            self._login(usuario, senha)
        linhas = ler_atividade_recente(arquivo, limite=None)
        return linhas[:len(linhas) - antes][::-1]

    def test_a_entrada_diz_quem_e_de_que_aparelho(self):
        linhas = self._linhas(("admin", SENHA_ADMIN))
        self.assertEqual([(l["usuario"], l["mensagem"]) for l in linhas], [("admin", f"Entrada no sistema por admin, do aparelho {APARELHO}.")])
        self.assertEqual(filtrar_atividade(linhas, pessoa="admin"), linhas)
        self.assertIn(linhas[0]["mensagem"], unescape(self._pedido("GET", "/config/atividade").corpo))

    def test_a_senha_errada_diz_a_conta_e_nunca_a_senha(self):
        (linha,) = self._linhas(("ADMIN", ERRADA))
        self.assertEqual(linha["mensagem"], f"Senha errada na conta admin, do aparelho {APARELHO}.")
        self.assertIsNone(linha["usuario"])                          # quem errou pode não ser essa pessoa
        self.assertNotIn(ERRADA, (main_mod.LOG_DIR / "atividade.log").read_text(encoding="utf-8"))

    def test_o_que_foi_digitado_no_lugar_do_usuario_nao_e_escrito(self):
        (linha,) = self._linhas((SENHA_ADMIN, "x"))
        self.assertEqual(linha["mensagem"], f"Tentativa de entrar com um usuário que não existe ou está desativado, do aparelho {APARELHO}.")

    def test_o_quinto_erro_diz_que_bloqueou_e_depois_disso_nada_e_escrito(self):
        linhas = self._linhas(*[("admin", ERRADA)] * auth.LIMITE_TENTATIVAS, ("admin", ERRADA), ("admin", SENHA_ADMIN))
        self.assertEqual(len(linhas), auth.LIMITE_TENTATIVAS)
        self.assertRegex(linhas[-1]["mensagem"], rf"^Senha errada na conta admin, do aparelho {APARELHO}\. Login bloqueado nesse aparelho por (30|29) segundos\.$")
        self.assertNotIn("bloqueado", linhas[-2]["mensagem"])

    def test_nome_vazio_ou_comprido_demais_nao_escreve(self):
        self.assertEqual(self._linhas((" ", "x"), ("y" * (auth.MAXIMO_DO_NOME + 1), "x")), [])


if __name__ == "__main__":
    unittest.main()
