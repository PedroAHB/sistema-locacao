"""Trava do tamanho das funções (Fase 6): nenhuma função de app/ passa de 120 linhas. Uma função grande esconde decisões, é difícil de ler e de testar por partes e
cresce a cada "só mais um caso". As que já passavam do limite estão em EXCECOES com o tamanho de hoje: não podem CRESCER, e quando uma é dividida sai da lista (a lista só encolhe).

Rodar com:
    python -m unittest tests.test_tamanho_das_funcoes
"""
import ast
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

LIMITE = 120
# "arquivo::função": linhas (o tamanho que tinha quando a exceção foi aberta). A lista terminou vazia na Fase 6 (as 11 funções grandes foram divididas). Só abra
# uma exceção aqui se dividir for pior que deixar como está, e diga por quê; ela não pode crescer e sai da lista quando a função for dividida.
EXCECOES = {
}


def tamanhos(raiz):
    """{"arquivo::função": linhas} de toda função de app/ (a migração da planilha, que só roda por linha de comando, fica de fora)."""
    saida = {}
    for p in sorted((raiz / "app").rglob("*.py")):
        if "migration" in p.as_posix():
            continue
        for no in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                saida[f"{p.relative_to(raiz).as_posix()}::{no.name}"] = no.end_lineno - no.lineno + 1
    return saida


class TestTamanhoDasFuncoes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tamanhos = tamanhos(RAIZ)

    def test_nenhuma_funcao_nova_passa_do_limite(self):
        novas = {f: n for f, n in self.tamanhos.items() if n > LIMITE and f not in EXCECOES}
        self.assertEqual(novas, {}, f"função com mais de {LIMITE} linhas: divida em partes menores (ou, se não der, justifique em EXCECOES)")

    def test_as_que_ja_eram_grandes_nao_crescem(self):
        cresceram = {f: (EXCECOES[f], self.tamanhos[f]) for f in EXCECOES if f in self.tamanhos and self.tamanhos[f] > EXCECOES[f]}
        self.assertEqual(cresceram, {}, "uma função que já passava do limite cresceu (tamanho da lista, tamanho de agora)")

    def test_a_lista_so_encolhe(self):
        sobrou = [f for f in EXCECOES if f not in self.tamanhos or self.tamanhos[f] <= LIMITE]
        self.assertEqual(sobrou, [], "estas funções já cabem no limite (ou deixaram de existir): tire-as de EXCECOES")

    def test_o_medidor_conta_as_linhas_da_funcao(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            app = Path(pasta) / "app"
            app.mkdir()
            (app / "a.py").write_text("def pequena():\n    return 1\n\n\nasync def grande():\n" + "    x = 1\n" * 130 + "    return x\n", encoding="utf-8")
            achados = tamanhos(Path(pasta))
        self.assertEqual(achados["app/a.py::pequena"], 2)
        self.assertEqual(achados["app/a.py::grande"], 132)


if __name__ == "__main__":
    unittest.main()
