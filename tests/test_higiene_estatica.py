"""Trava de higiene do código: o que sobra e ninguém usa (import, variável solta ou constante) derruba este teste. É a análise que fiz à mão na revisão do código
(ver o relatório "Revisão de código e stack"), agora automática e escrita só com a biblioteca padrão (módulo ast): nada para instalar.

O que ela barra, em app/:
- IMPORT que o próprio módulo não usa (e que nenhum outro módulo importa dele de volta). Para um import de propósito, ponha `# noqa` na mesma linha;
- VARIÁVEL de função que recebe valor e nunca é lida. Se vem de desempacotar uma tupla, use `_` ou um nome com `_` na frente;
- CONSTANTE de módulo (NOME = valor) que nenhum módulo, template ou teste cita.
Parâmetros de função ficam de fora de propósito (há casos legítimos, como assinaturas que precisam combinar). Exceções raras vão em EXCECOES, com o motivo."""
import ast
import re
import textwrap
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "app"

# (módulo, nome) -> motivo. Vazio de propósito: qualquer entrada nova precisa de uma boa razão escrita aqui.
EXCECOES = {}
NOMES_LIVRES = {"router", "app", "logger", "templates", "__all__"}


def _nome_do_modulo(caminho):
    return ".".join(Path(caminho).relative_to(RAIZ).with_suffix("").parts)


def _importados(arvore):
    """[(nome visível, linha, módulo de origem ou None)] de todos os imports do código (inclusive os dentro de funções)."""
    achados = []
    for no in ast.walk(arvore):
        if isinstance(no, ast.ImportFrom):
            if no.module == "__future__":
                continue
            for a in no.names:
                if a.name != "*":
                    achados.append((a.asname or a.name, no.lineno, no.module, a.name))
        elif isinstance(no, ast.Import):
            for a in no.names:
                achados.append(((a.asname or a.name).split(".")[0], no.lineno, None, None))
    return achados


def _usados(arvore):
    usados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Name) and isinstance(no.ctx, ast.Load):
            usados.add(no.id)
        elif isinstance(no, ast.Attribute):
            base = no
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                usados.add(base.id)
        elif isinstance(no, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in no.targets):
            usados.update(e.value for e in ast.walk(no.value) if isinstance(e, ast.Constant) and isinstance(e.value, str))
    return usados


def importados_de_outros_modulos(modulos):
    """{(módulo, nome)} que algum módulo importa de outro (`from app.utils import nome`): um import "sem uso" que serve de ponte continua valendo."""
    pontes = set()
    for codigo in modulos.values():
        for _, _, origem, nome in _importados(ast.parse(codigo)):
            if origem and nome:
                pontes.add((origem, nome))
    return pontes


def imports_sem_uso(codigo, modulo="", pontes=frozenset()):
    arvore = ast.parse(codigo)
    linhas = codigo.splitlines()
    usados = _usados(arvore)
    saida = []
    for nome, linha, _origem, nome_original in _importados(arvore):
        if nome in usados or "noqa" in linhas[linha - 1] or (modulo, nome_original or nome) in pontes or (modulo, nome) in pontes:
            continue
        saida.append((nome, linha))
    return saida


def variaveis_sem_uso(codigo):
    """[(função, variável, linha)] de variáveis que recebem valor dentro de uma função e nunca são lidas (nem em função interna)."""
    saida = []
    for fn in ast.walk(ast.parse(codigo)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        gravadas, lidas, livres = {}, set(), set()
        for no in ast.walk(fn):
            if isinstance(no, ast.Name):
                if isinstance(no.ctx, ast.Store):
                    gravadas.setdefault(no.id, no.lineno)
                else:
                    lidas.add(no.id)
            elif isinstance(no, (ast.Global, ast.Nonlocal)):
                livres.update(no.names)
        for nome, linha in gravadas.items():
            if nome not in lidas and nome not in livres and not nome.startswith("_"):
                saida.append((fn.name, nome, linha))
    return saida


def constantes_sem_uso(modulos, texto_de_fora=""):
    """[(módulo, nome, linha)] de constantes de módulo que nenhum módulo (nem texto de template/teste) cita."""
    palavras_de_fora = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", texto_de_fora))
    arvores = {m: ast.parse(c) for m, c in modulos.items()}
    citados = set(palavras_de_fora)
    for arvore in arvores.values():
        for no in ast.walk(arvore):
            if isinstance(no, ast.Name) and isinstance(no.ctx, ast.Load):
                citados.add(no.id)
            elif isinstance(no, ast.Attribute):
                citados.add(no.attr)
            elif isinstance(no, ast.Constant) and isinstance(no.value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", no.value):
                citados.add(no.value)
    saida = []
    for modulo, arvore in arvores.items():
        for no in arvore.body:
            alvos = no.targets if isinstance(no, ast.Assign) else ([no.target] if isinstance(no, ast.AnnAssign) else [])
            for t in alvos:
                if isinstance(t, ast.Name) and t.id not in NOMES_LIVRES and not (t.id.startswith("__") and t.id.endswith("__")) and t.id not in citados:
                    saida.append((modulo, t.id, no.lineno))
    return saida


class OsDetectoresFuncionam(unittest.TestCase):
    """Sem isto, a trava poderia estar muda sem ninguém saber."""

    def test_import_sem_uso(self):
        codigo = textwrap.dedent("""\
            import os
            import json
            from a import b, c  # noqa
            from a import d
            print(json.dumps({}))
            """)
        self.assertEqual([n for n, _ in imports_sem_uso(codigo)], ["os", "d"])

    def test_import_usado_so_em_atributo_e_import_dentro_de_funcao(self):
        codigo = textwrap.dedent("""\
            import os.path
            def f():
                import sys
                return os.path.join("a", "b")
            """)
        self.assertEqual([n for n, _ in imports_sem_uso(codigo)], ["sys"])

    def test_import_que_serve_de_ponte_para_outro_modulo_vale(self):
        modulos = {"app.a": "from app.b import x\n", "app.c": "from app.a import x\nprint(x)\n"}
        pontes = importados_de_outros_modulos(modulos)
        self.assertEqual(imports_sem_uso(modulos["app.a"], "app.a", pontes), [])
        self.assertEqual([n for n, _ in imports_sem_uso(modulos["app.a"], "app.a")], ["x"])

    def test_variavel_sem_uso_inclusive_de_tupla(self):
        codigo = textwrap.dedent("""\
            def f(linhas):
                total = 0
                a, b = linhas
                usada = 1
                _ignorada = 2
                for i, (x, y) in enumerate(linhas):
                    total += x
                def interna():
                    return usada
                return interna, a
            """)
        # `total` só recebe (+=) e `y`, `i`, `b` nunca são lidos; `usada` é lida na função interna
        self.assertEqual(sorted(v for _, v, _ in variaveis_sem_uso(codigo)), ["b", "i", "total", "y"])

    def test_constante_sem_uso(self):
        modulos = {"app.a": "USADA = 1\nSOBRA = 2\nPOR_TEXTO = 3\nPOR_STRING = 4\nrouter = None\n", "app.b": "from app.a import USADA\nprint(USADA, getattr(m, 'POR_STRING'))\n"}
        achadas = [n for _, n, _ in constantes_sem_uso(modulos, texto_de_fora="{{ POR_TEXTO }}")]
        self.assertEqual(achadas, ["SOBRA"])


class OCodigoDoSistemaNaoDeixaSobra(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modulos = {_nome_do_modulo(p): p.read_text(encoding="utf-8") for p in sorted(APP.rglob("*.py")) if p.name != "__init__.py"}

    def test_nenhum_import_sem_uso(self):
        pontes = importados_de_outros_modulos(self.modulos)
        achados = [f"{m}:{linha} import {nome}" for m, codigo in self.modulos.items() for nome, linha in imports_sem_uso(codigo, m, pontes) if (m, nome) not in EXCECOES]
        self.assertEqual(achados, [], "import sem uso (tire-o, ou ponha # noqa se for de propósito)")

    def test_nenhuma_variavel_solta(self):
        achados = [f"{m}:{linha} variável {v} em {f}()" for m, codigo in self.modulos.items() for f, v, linha in variaveis_sem_uso(codigo) if (m, v) not in EXCECOES]
        self.assertEqual(achados, [], "variável que recebe valor e nunca é lida (tire-a; se vem de uma tupla, use _)")

    def test_nenhuma_constante_sem_uso(self):
        fora = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in list((APP / "templates").glob("*.html")) + list((APP / "static").rglob("*.js")) + sorted((RAIZ / "tests").glob("*.py")))
        achados = [f"{m}:{linha} constante {n}" for m, n, linha in constantes_sem_uso(self.modulos, fora) if (m, n) not in EXCECOES]
        self.assertEqual(achados, [], "constante que nenhum módulo, template ou teste cita (tire-a)")


if __name__ == "__main__":
    unittest.main()
