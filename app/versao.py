"""Versão do sistema, para mostrar em Configurações e na rota /saude: o código curto do último commit do Git e a data dele. Quem instalou por ZIP (sem a
pasta .git) vê "instalação sem Git". É calculada uma vez e guardada (chamar o Git a cada tela seria desperdício)."""
import functools
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


@functools.lru_cache(maxsize=1)
def versao_do_sistema():
    """{"codigo": "714ba25", "data": "05/10/2026", "texto": "714ba25 de 05/10/2026"}; sem Git, codigo e data ficam vazios."""
    try:
        extras = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        r = subprocess.run(["git", "-C", str(BASE_DIR), "log", "-1", "--format=%h|%cs"], capture_output=True, text=True, encoding="utf-8", timeout=5, **extras)
        if r.returncode == 0 and "|" in r.stdout:
            codigo, data = r.stdout.strip().split("|", 1)
            ano, mes, dia = data.split("-")
            return {"codigo": codigo, "data": f"{dia}/{mes}/{ano}", "texto": f"{codigo} de {dia}/{mes}/{ano}"}
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {"codigo": "", "data": "", "texto": "instalação sem Git"}
