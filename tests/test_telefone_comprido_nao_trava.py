"""Um telefone malfeito não pode travar o sistema (auditoria de 28/12/2026): com muitos "(" sem fechar, separar a anotação "(vivo)" levava um tempo que crescia com
o cubo do tamanho (2.000 letras seguravam o programa inteiro por 6 s, para todos, e de novo a cada abertura da ficha se o texto fosse gravado). Agora o tempo
cresce junto com o tamanho, o resultado é o mesmo de antes e o cadastro recusa telefone com mais de LIMITE_TELEFONE caracteres.

Rodar com:
    python -m unittest discover -s tests
"""
import random
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import partes_telefone, ultimos_digitos_do_telefone, validar_email
from app.validacao import LIMITE_TELEFONE, separar_anotacoes, validar_telefone
from tools.limpeza import limpeza

REGRA_ANTIGA = re.compile(r"\(([^)]*[A-Za-zÀ-ÿ][^)]*)\)")      # certa no resultado, lenta no texto malfeito


class TestTelefoneComprido(unittest.TestCase):
    def test_o_tempo_nao_explode_em_nenhum_lugar_que_le_telefone(self):
        n = 50_000
        textos = ("12345678" + "(a" * n, "12345678" + "(" * n, "(a" * n + ")", "(1" * n + ")12345678", "(1)" * n, "(a)" * n)
        for funcao in (partes_telefone, ultimos_digitos_do_telefone, limpeza.telefone_padronizado, limpeza.digitos_do_telefone, validar_telefone):
            for texto in textos:
                antes = time.perf_counter()
                funcao(texto)
                self.assertLess(time.perf_counter() - antes, 2, f"{funcao.__name__} com {texto[:12]}…")

    def test_o_resultado_e_o_mesmo_da_regra_antiga(self):
        sorteio = random.Random(28)
        casos = ["", "(19) 99999.1234 (Paulo)", "(19) 99999-0000 (oi) (esposa)", "((19) 9 (a))", "(a", "a)", "()", "(12)(b)", "(é) 1", "(Ana (tia)) 3221-4455"]
        casos += ["".join(sorteio.choice("()()a1é -÷") for _ in range(sorteio.randint(1, 14))) for _ in range(20_000)]
        for texto in casos:
            self.assertEqual(separar_anotacoes(texto), (REGRA_ANTIGA.sub(" ", texto), REGRA_ANTIGA.findall(texto)), texto)

    def test_o_cadastro_recusa_o_telefone_comprido_demais(self):
        no_limite = "(19) 99999-0000 (" + "a" * (LIMITE_TELEFONE - 18) + ")"
        self.assertEqual(len(no_limite), LIMITE_TELEFONE)
        self.assertIsNone(validar_telefone(no_limite))
        self.assertIn(f"o máximo é {LIMITE_TELEFONE}", validar_telefone(no_limite + "a"))

    def test_o_email_do_fornecedor_tem_limite_e_nao_trava(self):
        antes = time.perf_counter()
        erro = validar_email("a@" + "." * 50_000 + "@")          # a conferência do formato relia o texto a partir de cada ponto
        self.assertLess(time.perf_counter() - antes, 2)
        self.assertIn("o máximo é 254", erro)
        self.assertIsNone(validar_email("a" * 242 + "@empresa.com"))         # 254, o maior endereço que existe
        self.assertIn("está com 255 caracteres", validar_email("a" * 243 + "@empresa.com"))
        self.assertIn("não parece um e-mail", validar_email("contato@empresa"))


if __name__ == "__main__":
    unittest.main()
