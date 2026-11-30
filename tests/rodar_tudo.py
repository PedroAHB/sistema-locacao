"""Roda TODA a suíte de testes e imprime o relatório: quantos testes, quanto tempo, e a COBERTURA (quanto do código de app/ os testes realmente executam).

Uso (na pasta do sistema):
    python tests/rodar_tudo.py                    # roda tudo e mostra o relatório
    python tests/rodar_tudo.py --detalhe          # lista também os arquivos e as funções que nenhum teste executa
    python tests/rodar_tudo.py --faltam locacoes  # mostra, linha a linha, o que nenhum teste executa nos arquivos cujo nome contém "locacoes"
    python tests/rodar_tudo.py --minimo 90        # sai com erro se a cobertura ficar abaixo de 90% (para quem quiser barrar uma queda)
    python tests/rodar_tudo.py --sem-cobertura    # só os testes (mais rápido)
    python tests/rodar_tudo.py agenda envio       # só os arquivos de teste cujo nome contém "agenda" ou "envio"

SEGURANÇA: antes de importar qualquer coisa, aponta os dados do sistema (LOCACAO_DADOS) para uma pasta temporária e põe senhas só de teste. Importar o
sistema cria o banco, faz backup e grava o registro; aqui isso acontece na pasta temporária, nunca em data/ (o banco real).

A cobertura não instala nada: usa sys.monitoring (Python 3.12 em diante). Conta as linhas de código de app/ executadas ao menos uma vez durante a suíte (as
linhas de `if __name__ == "__main__"` ficam de fora). Sem sys.monitoring, roda só os testes e avisa.
"""
import argparse
import ast
import atexit
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA_DOS_TESTES = RAIZ / "tests"
APP = RAIZ / "app"


def _isolar_os_dados():
    """Aponta os dados do sistema para uma pasta temporária e põe senhas de teste. Tem de rodar ANTES de qualquer importação de app/."""
    pasta = tempfile.mkdtemp(prefix="locacao_testes_")
    atexit.register(shutil.rmtree, pasta, ignore_errors=True)
    os.environ["LOCACAO_DADOS"] = pasta
    os.environ.setdefault("LOCACAO_SENHA_ADMIN", "senha-so-de-teste-1")
    os.environ.setdefault("LOCACAO_SENHA_OPERADOR", "senha-so-de-teste-2")
    return pasta


class Cobertura:
    """Linhas de app/ executadas, por sys.monitoring."""

    def __init__(self):
        self.linhas = defaultdict(set)
        self.disponivel = hasattr(sys, "monitoring")
        self._ferramenta = None

    def iniciar(self):
        if not self.disponivel:
            return False
        mon = sys.monitoring
        try:
            mon.use_tool_id(mon.COVERAGE_ID, "locacao")
        except ValueError:                      # outra ferramenta de cobertura já está ligada
            self.disponivel = False
            return False
        prefixo, linhas = str(APP), self.linhas

        def ao_executar(codigo, numero):
            arquivo = codigo.co_filename
            if arquivo.startswith(prefixo):
                linhas[arquivo].add(numero)
            return mon.DISABLE                  # essa linha já foi vista: não precisa avisar de novo

        mon.register_callback(mon.COVERAGE_ID, mon.events.LINE, ao_executar)
        mon.set_events(mon.COVERAGE_ID, mon.events.LINE)
        self._ferramenta = mon.COVERAGE_ID
        return True

    def parar(self):
        if self._ferramenta is not None:
            mon = sys.monitoring
            mon.set_events(self._ferramenta, 0)
            mon.free_tool_id(self._ferramenta)
            self._ferramenta = None


def _linhas_de_codigo(codigo):
    achadas, pilha = set(), [codigo]
    while pilha:
        c = pilha.pop()
        achadas.update(n for _, _, n in c.co_lines() if n)
        pilha.extend(k for k in c.co_consts if isinstance(k, types.CodeType))
    return achadas


def _linhas_do_bloco_principal(arvore):
    """Linhas dentro de `if __name__ == "__main__":` (o que só roda quando o arquivo é executado direto)."""
    fora = set()
    for no in arvore.body:
        if isinstance(no, ast.If) and "__main__" in ast.unparse(no.test):
            fora.update(range(no.lineno, no.end_lineno + 1))
    return fora


def analisar(cobertura):
    """Por arquivo de app/: linhas de código, executadas, e as funções que nenhum teste executou. Devolve (resultado, total_codigo, total_executado)."""
    resultado = {}
    for arquivo in sorted(APP.rglob("*.py")):
        texto = arquivo.read_text(encoding="utf-8")
        arvore = ast.parse(texto)
        codigo = _linhas_de_codigo(compile(texto, str(arquivo), "exec")) - _linhas_do_bloco_principal(arvore)
        vistas = cobertura.linhas.get(str(arquivo), set()) & codigo
        nunca = []
        for no in ast.walk(arvore):
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                corpo = {n for n in codigo if no.lineno < n <= no.end_lineno}
                if corpo and not (corpo & vistas):
                    rota = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("get", "post") for d in no.decorator_list)
                    nunca.append((no.lineno, no.name, len(corpo), rota))
        resultado[str(arquivo.relative_to(RAIZ)).replace("\\", "/")] = {"codigo": len(codigo), "executadas": len(vistas), "nunca": sorted(nunca),
                                                                        "faltam": sorted(codigo - vistas), "linhas_do_arquivo": texto.splitlines()}
    return resultado, sum(v["codigo"] for v in resultado.values()), sum(v["executadas"] for v in resultado.values())


def _percentual(parte, total):
    return 100.0 * parte / total if total else 100.0


def imprimir_relatorio(resultado, total, executado, detalhe):
    print("\n" + "=" * 78)
    print(f"COBERTURA: {executado} de {total} linhas de código de app/ executadas pelos testes = {_percentual(executado, total):.1f}%")
    rotas_sem_teste = [(a, f) for a, v in resultado.items() for f in v["nunca"] if f[3]]
    funcoes_sem_teste = [(a, f) for a, v in resultado.items() for f in v["nunca"]]
    print(f"Rotas (telas e ações) que nenhum teste executa: {len(rotas_sem_teste)}   |   funções que nenhum teste executa: {len(funcoes_sem_teste)}")
    if detalhe or rotas_sem_teste:
        for arquivo, (linha, nome, tamanho, _rota) in rotas_sem_teste:
            print(f"   rota sem teste: {arquivo}:{linha} {nome} ({tamanho} linhas)")
    if detalhe:
        print("\nArquivos com mais linhas sem teste:")
        for arquivo, v in sorted(resultado.items(), key=lambda kv: kv[1]["codigo"] - kv[1]["executadas"], reverse=True)[:15]:
            print(f"   {arquivo:42s} {v['executadas']:5d}/{v['codigo']:5d}  {_percentual(v['executadas'], v['codigo']):5.1f}%   faltam {v['codigo'] - v['executadas']}")
        print("\nFunções que nenhum teste executa:")
        for arquivo, (linha, nome, tamanho, _rota) in funcoes_sem_teste:
            print(f"   {arquivo}:{linha} {nome} ({tamanho} linhas)")
    print("=" * 78)


def imprimir_o_que_falta(resultado, filtros):
    """Linha a linha: as linhas de código que nenhum teste executa, em blocos seguidos, nos arquivos cujo nome contém algum dos `filtros`."""
    for arquivo, v in resultado.items():
        if not any(f in arquivo for f in filtros) or not v["faltam"]:
            continue
        print(f"\n--- {arquivo}: {len(v['faltam'])} linha(s) sem teste")
        blocos, atual = [], []
        for n in v["faltam"]:
            if atual and n - atual[-1] > 3:
                blocos.append(atual)
                atual = []
            atual.append(n)
        if atual:
            blocos.append(atual)
        for bloco in blocos:
            print(f"  [{bloco[0]}-{bloco[-1]}] {v['linhas_do_arquivo'][bloco[0] - 1].strip()[:110]}")


def main():
    analisador = argparse.ArgumentParser(description="Roda toda a suíte de testes e mostra a cobertura.")
    analisador.add_argument("filtros", nargs="*", help="só os arquivos de teste cujo nome contém algum destes textos")
    analisador.add_argument("--sem-cobertura", action="store_true", help="não mede a cobertura")
    analisador.add_argument("--detalhe", action="store_true", help="lista arquivos e funções sem teste")
    analisador.add_argument("--faltam", nargs="+", metavar="ARQUIVO", help="mostra as linhas sem teste dos arquivos cujo nome contém algum destes textos")
    analisador.add_argument("--minimo", type=float, default=None, help="cobertura mínima em %%: abaixo disso sai com erro")
    argumentos = analisador.parse_args()

    _isolar_os_dados()
    sys.path.insert(0, str(RAIZ))
    cobertura = Cobertura()
    medindo = (not argumentos.sem_cobertura) and cobertura.iniciar()
    if not argumentos.sem_cobertura and not medindo:
        print("Aviso: este Python não tem sys.monitoring (3.12 ou mais novo); rodando só os testes, sem cobertura.")

    nomes = sorted(p.stem for p in PASTA_DOS_TESTES.glob("test_*.py") if not argumentos.filtros or any(f in p.stem for f in argumentos.filtros))
    if not nomes:
        print("Nenhum arquivo de teste encontrado para esse filtro.")
        return 2
    inicio = time.time()
    suite = unittest.defaultTestLoader.loadTestsFromNames([f"tests.{n}" for n in nomes])
    resultado = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, "w", encoding="utf-8")).run(suite)
    segundos = time.time() - inicio
    cobertura.parar()

    print(f"\nTESTES: {resultado.testsRun} rodados em {segundos:.0f} s ({len(nomes)} arquivos) — "
          f"{len(resultado.failures)} falha(s), {len(resultado.errors)} erro(s), {len(resultado.skipped)} ignorado(s)")
    for caso, rastro in resultado.failures + resultado.errors:
        print(f"\n--- {caso}\n{rastro}")
    saida = 0 if resultado.wasSuccessful() else 1

    if medindo:
        analise, total, executado = analisar(cobertura)
        imprimir_relatorio(analise, total, executado, argumentos.detalhe)
        if argumentos.faltam:
            imprimir_o_que_falta(analise, argumentos.faltam)
        if argumentos.minimo is not None and _percentual(executado, total) < argumentos.minimo:
            print(f"Cobertura abaixo do mínimo pedido ({argumentos.minimo:.1f}%).")
            saida = saida or 1
    return saida


if __name__ == "__main__":
    sys.exit(main())
