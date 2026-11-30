"""Tira o retrato de DOIS códigos com os MESMOS dados e compara. É o comando de uma refatoração:

    python tools/retrato/antes_depois.py ANTES DEPOIS --banco-real data/locacao.db [--cenarios 700] [--com-suite] [--limpar] [--ignorar-telas REGEX] [--esperar-nome REGEX] [--ignorar-estaticos REGEX] [--ignorar-trecho REGEX] [--python-antes PY] [--python-depois PY]

ANTES e DEPOIS podem ser: um commit, branch ou etiqueta do Git (vira uma pasta temporária, apagada no fim), "." (a pasta de trabalho atual, com o que estiver
nela) ou o caminho de uma pasta com o sistema. Exemplo antes de dividir o utils.py:

    python tools/retrato/antes_depois.py main . --banco-real data/locacao.db

O banco real só é lido (cópia pela API de backup do SQLite) e a produção não é tocada. Sai com código 0 se nada que importa mudou e 1 se mudou."""
import argparse
import datetime
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
from comparar import comparar, imprimir  # noqa: E402


def git(raiz, *args):
    r = subprocess.run(["git", "-C", str(raiz), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} falhou: {r.stderr.strip()}")
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("antes")
    ap.add_argument("depois")
    ap.add_argument("--banco-real")
    ap.add_argument("--sem-real", action="store_true")
    ap.add_argument("--saida", help="pasta dos retratos (padrão: data/retratos/AAAAMMDD_HHMMSS na pasta da ferramenta, ou uma pasta temporária)")
    ap.add_argument("--cenarios", type=int, default=700)
    ap.add_argument("--com-suite", action="store_true")
    ap.add_argument("--python-antes", help="python.exe do ANTES (padrão: o que roda este comando)")
    ap.add_argument("--python-depois", help="python.exe do DEPOIS (padrão: o que roda este comando): é assim que se prova uma troca de biblioteca")
    ap.add_argument("--limpar", action="store_true", help="apaga os retratos no fim (eles têm dados pessoais do banco real)")
    ap.add_argument("--ignorar-telas", action="append", default=[])
    ap.add_argument("--esperar-nome", action="append", default=[], help="regex de 'modulo.nome' que você quis tirar ou mudar")
    ap.add_argument("--ignorar-estaticos", action="append", default=[], help="regex de arquivos estáticos que você quis mudar")
    ap.add_argument("--ignorar-trecho", action="append", default=[], help="regex de um pedaço de HTML que você quis mudar em muitas telas (ex.: um link novo no menu)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    raiz = Path(git(AQUI, "rev-parse", "--show-toplevel"))
    agora = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if a.saida:
        saida = Path(a.saida).resolve()
    elif (raiz / "data").is_dir():
        saida = raiz / "data" / "retratos" / agora
    else:
        saida = Path(tempfile.mkdtemp(prefix="retratos_"))
    saida.mkdir(parents=True, exist_ok=True)
    temporarias = []

    def resolver(ref):
        p = Path(ref)
        if ref == ".":
            return raiz
        if p.is_dir() and (p / "app" / "main.py").exists():
            return p.resolve()
        pasta = Path(tempfile.mkdtemp(prefix="codigo_"))
        pasta.rmdir()
        git(raiz, "worktree", "add", "--detach", str(pasta), ref)
        temporarias.append(pasta)
        return pasta

    try:
        codigo_a, codigo_d = resolver(a.antes), resolver(a.depois)
        print(f"ANTES : {a.antes} -> {codigo_a}\nDEPOIS: {a.depois} -> {codigo_d}\nSaída : {saida}\n", flush=True)
        comum = ["--cenarios", str(a.cenarios), "--bancos", str(saida / "_bancos")]
        comum += ["--sem-real"] if a.sem_real else (["--banco-real", a.banco_real] if a.banco_real else [])
        if a.com_suite:
            comum += ["--com-suite"]
        # o ANTES cria os bancos congelados; o DEPOIS reaproveita os mesmos
        for rotulo, codigo in (("antes", codigo_a), ("depois", codigo_d)):
            print(f"=== retrato {rotulo.upper()} ===", flush=True)
            python = (a.python_antes if rotulo == "antes" else a.python_depois) or sys.executable
            r = subprocess.run([sys.executable, str(AQUI / "retratar.py"), "--codigo", str(codigo), "--saida", str(saida / rotulo), "--python", python, *comum])
            if r.returncode != 0:
                raise SystemExit(f"o retrato do {rotulo} falhou")
        print("\n=== comparação ===", flush=True)
        rel, resumo = comparar(saida / "antes", saida / "depois", a.ignorar_telas, a.esperar_nome, a.ignorar_estaticos, a.ignorar_trecho)
        texto = imprimir(rel, resumo)
        print(texto)
        (saida / "comparacao.txt").write_text(texto, encoding="utf-8")
        codigo_saida = 1 if rel.erros else 0
    finally:
        for p in temporarias:
            subprocess.run(["git", "-C", str(raiz), "worktree", "remove", "--force", str(p)], capture_output=True)
        subprocess.run(["git", "-C", str(raiz), "worktree", "prune"], capture_output=True)
        if a.limpar:
            shutil.rmtree(saida, ignore_errors=True)
            try:
                if saida.parent.name == "retratos":
                    saida.parent.rmdir()          # a pasta data/retratos some junto, se ficou vazia
            except OSError:
                pass
            print(f"\nretratos apagados ({saida})")
        else:
            print(f"\nRetratos guardados em {saida} (têm dados pessoais do banco real: apague quando não precisar mais)")
    sys.exit(codigo_saida)


if __name__ == "__main__":
    main()
