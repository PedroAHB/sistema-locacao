"""Tira o RETRATO do comportamento do sistema: rotas, nomes públicos, HTML de todas as telas (banco real em CÓPIA e uma semente com dados do sistema novo),
arquivos estáticos, cobrança em centenas de cenários e, se pedido, a suíte de testes. Serve para provar que uma refatoração não mudou nada (ver comparar.py
e antes_depois.py). Nada aqui toca o banco da empresa: o real só é lido (API de backup do SQLite, somente leitura) e tudo roda em cópias, numa pasta temporária.

    python tools/retrato/retratar.py --codigo . --saida PASTA [--banco-real data/locacao.db | --sem-real] [--cenarios 700] [--com-suite] [--bancos PASTA_DE_BANCOS]

O retrato pode ter DADOS PESSOAIS (o HTML das telas do banco real): guarde-o em data/ (que o Git ignora) e apague quando acabar (--limpar no antes_depois)."""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CAPTURAR = AQUI / "capturar.py"
PYTHON = sys.executable           # o Python que roda as capturas (--python troca: para retratar o código com OUTRO ambiente, como o .venv)


_TEMP_DOS_FILHOS = None


def temp_dos_filhos():
    """Cada processo filho sobe o sistema numa pasta temporária que tem uma CÓPIA do banco; no Windows o próprio filho não consegue apagá-la (um arquivo de log
    ainda aberto a segura). Por isso todos usam como "pasta temporária" uma só, criada aqui, que main() apaga depois que os filhos já terminaram."""
    global _TEMP_DOS_FILHOS
    if _TEMP_DOS_FILHOS is None:
        _TEMP_DOS_FILHOS = tempfile.mkdtemp(prefix="retrato_exec_")
    return _TEMP_DOS_FILHOS


def apagar_temporarias():
    if _TEMP_DOS_FILHOS:
        sys.path.insert(0, str(AQUI))
        from ajuda import apagar_pasta
        apagar_pasta(_TEMP_DOS_FILHOS)


def rodar(*args, saida_para=None):
    """Roda o capturar.py num processo próprio. Devolve o texto de saída; levanta erro se falhar."""
    cmd = [PYTHON, str(CAPTURAR), *map(str, args)]
    pasta = temp_dos_filhos()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "TEMP": pasta, "TMP": pasta, "TMPDIR": pasta})
    if r.returncode != 0:
        raise SystemExit(f"FALHOU: {' '.join(cmd[2:])}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""


def git(codigo, *args):
    r = subprocess.run(["git", "-C", str(codigo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def preparar_bancos(codigo, pasta_bancos, banco_real, log):
    """Cópia congelada do banco real e a semente (real + dados do sistema novo). Se já existirem na pasta, são reaproveitadas: assim o ANTES e o DEPOIS
    de uma mudança usam EXATAMENTE os mesmos dados."""
    pasta_bancos = Path(pasta_bancos)
    pasta_bancos.mkdir(parents=True, exist_ok=True)
    real, semente = pasta_bancos / "real.db", pasta_bancos / "semente.db"
    if banco_real and not real.exists():
        sys.path.insert(0, str(AQUI))
        from ajuda import copiar_banco
        log(f"copiando o banco real (somente leitura) para {real.name}…")
        copiar_banco(banco_real, real)
    if not semente.exists():
        log("criando a semente (dados do sistema novo, pelas próprias rotas)…")
        args = ["--codigo", codigo, "--modo", "semear", "--saida", semente]
        if real.exists():
            args += ["--banco", real]
        log("  " + rodar(*args))
    return (real if real.exists() else None), semente


def main():
    try:
        _principal()
    finally:
        apagar_temporarias()


def _principal():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo", default=".", help="pasta do código a retratar (padrão: a pasta atual)")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--banco-real", help="arquivo locacao.db da empresa (só é lido)")
    ap.add_argument("--sem-real", action="store_true", help="não usar o banco real (só a semente sobre um banco novo)")
    ap.add_argument("--bancos", help="pasta com real.db e semente.db congelados (criados se faltarem)")
    ap.add_argument("--cenarios", type=int, default=700)
    ap.add_argument("--semente-aleatoria", type=int, default=20261005)
    ap.add_argument("--com-suite", action="store_true", help="roda também tests/rodar_tudo.py (leva alguns minutos)")
    ap.add_argument("--python", help="o python.exe que roda tudo (padrão: o que está rodando este comando), por exemplo o do .venv")
    a = ap.parse_args()
    global PYTHON
    if a.python:
        PYTHON = str(Path(a.python).resolve())
    sys.stdout.reconfigure(encoding="utf-8")
    codigo = Path(a.codigo).resolve()
    saida = Path(a.saida).resolve()
    saida.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    def log(t):
        print(f"[{time.time() - t0:6.1f}s] {t}", flush=True)

    banco_real = None if a.sem_real else (Path(a.banco_real) if a.banco_real else None)
    if not a.sem_real and not banco_real and not (a.bancos and (Path(a.bancos) / "real.db").exists()):
        raise SystemExit("Diga --banco-real ARQUIVO (o locacao.db da empresa, só é lido), ou --sem-real, ou --bancos com um real.db congelado.")
    pasta_bancos = Path(a.bancos) if a.bancos else saida / "_bancos"
    real, semente = preparar_bancos(codigo, pasta_bancos, banco_real, log)

    meta = {"data": datetime.date.today().isoformat(), "hora": datetime.datetime.now().strftime("%H:%M:%S"), "codigo": str(codigo),
            "codigo_commit": (git(codigo, "rev-parse", "--short", "HEAD") or "?") + (" (com mudanças não gravadas)" if git(codigo, "status", "--porcelain", "--", "app", "tests") else ""),
            "python": sys.version.split()[0], "cenarios": a.cenarios, "usou_banco_real": bool(real)}
    (saida / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    log("rotas…")
    log("  " + rodar("--codigo", codigo, "--modo", "rotas", "--saida", saida / "rotas.json"))
    log("nomes públicos…")
    log("  " + rodar("--codigo", codigo, "--modo", "nomes", "--saida", saida / "nomes.json"))
    if real:
        log("telas do banco real (cópia)…")
        log("  " + rodar("--codigo", codigo, "--modo", "telas", "--banco", real, "--saida", saida / "real"))
    log("telas da semente…")
    log("  " + rodar("--codigo", codigo, "--modo", "telas", "--banco", semente, "--saida", saida / "semente"))
    log(f"cobrança ({a.cenarios} cenários)…")
    log("  " + rodar("--codigo", codigo, "--modo", "cobranca", "--banco", semente, "--cenarios", a.cenarios, "--semente", a.semente_aleatoria, "--saida", saida / "cobranca"))
    if a.com_suite:
        log("suíte de testes (alguns minutos)…")
        r = subprocess.run([PYTHON, str(codigo / "tests" / "rodar_tudo.py")], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(codigo))
        txt = r.stdout
        m = re.search(r"TESTES:\s*([\d.]+)\s+rodados em\s+(\d+)\s*s.*?(\d+) falha\(s\), (\d+) erro\(s\)", txt)
        c = re.search(r"COBERTURA:.*?=\s*([\d.,]+)%", txt)
        suite = {"testes": int(m.group(1).replace(".", "")) if m else None, "segundos": int(m.group(2)) if m else None, "falhas": int(m.group(3)) if m else None,
                 "erros": int(m.group(4)) if m else None, "cobertura": float(c.group(1).replace(",", ".")) if c else None, "codigo_de_saida": r.returncode}
        (saida / "suite.json").write_text(json.dumps(suite, indent=1), encoding="utf-8")
        log("  " + json.dumps(suite))
    log(f"retrato pronto em {saida}")


if __name__ == "__main__":
    main()
