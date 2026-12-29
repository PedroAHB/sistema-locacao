"""Linha de comando da limpeza dos dados reais (ver limpeza.py). Por padrão só SIMULA: roda tudo numa CÓPIA do banco e mostra o que mudaria, sem tocar nos dados.

    python tools/limpeza/executar.py --dados data                       # simula (nada muda); escreve as listas em data/limpeza_simulada
    python tools/limpeza/executar.py --dados data --aplicar             # faz backup do banco e aplica de verdade
    python tools/limpeza/executar.py --dados data --desfazer 20261007_1830   # desfaz um lote já aplicado

`--dados` é a pasta de dados do sistema (a que tem locacao.db e logs). Os passos podem ser escolhidos com --passos (separados por vírgula).
"""
import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from tools.limpeza import limpeza  # noqa: E402

DESCRICAO = {
    "contrato_vazio": "contrato vazio apagado",
    "documentos": "documentos preenchidos (CPF/CNPJ válido do texto da planilha)",
    "telefones": "telefones com a escrita padronizada",
    "fila_clientes": "itens novos na Fila (clientes)",
    "fila_contratos": "itens novos na Fila (contratos)",
    "fila_ruido": "itens novos na Fila (ruído da planilha)",
    "atividade": "registro de atividade começa limpo",
}


def _abrir(caminho):
    conn = sqlite3.connect(caminho, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _copia_do_banco(origem):
    destino = Path(tempfile.mkdtemp(prefix="limpeza_")) / "copia.db"
    de, para = sqlite3.connect(origem), sqlite3.connect(destino)
    de.backup(para)
    de.close()
    para.close()
    return destino


def _mostrar(resumos, titulo):
    print(f"\n=== {titulo} ===")
    for passo, r in resumos.items():
        detalhes = ", ".join(f"{k}: {v}" for k, v in r.items() if k != "mudancas" and not str(k).startswith("_"))
        print(f"- {DESCRICAO[passo]}: {r['mudancas']}" + (f"  ({detalhes})" if detalhes else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Limpeza dos dados reais (simula por padrão).")
    ap.add_argument("--dados", required=True, help="pasta de dados do sistema (com locacao.db)")
    ap.add_argument("--aplicar", action="store_true", help="aplica de verdade (faz backup antes)")
    ap.add_argument("--desfazer", metavar="LOTE", help="desfaz um lote já aplicado")
    ap.add_argument("--passos", default=",".join(limpeza.PASSOS))
    a = ap.parse_args(argv)
    dados = Path(a.dados).resolve()
    banco = dados / "locacao.db"
    if not banco.exists():
        raise SystemExit(f"Não achei {banco}")
    passos = [p.strip() for p in a.passos.split(",") if p.strip()]
    desconhecidos = set(passos) - set(limpeza.PASSOS)
    if desconhecidos:
        raise SystemExit(f"Passo desconhecido: {', '.join(sorted(desconhecidos))}")

    if a.desfazer:
        conn = _abrir(banco)
        conn.execute("BEGIN IMMEDIATE")
        limpeza.preparar(conn)
        n = limpeza.desfazer(conn, a.desfazer)
        conn.commit()
        conn.close()
        print(f"Lote {a.desfazer}: {n} registro(s) voltaram ao que eram.")
        return 0

    lote = datetime.now().strftime("%Y%m%d_%H%M")
    if not a.aplicar:
        copia = _copia_do_banco(banco)
        listas = dados / "limpeza_simulada"
        conn = _abrir(copia)
        conn.execute("BEGIN IMMEDIATE")
        resumos = limpeza.executar(conn, lote, passos, listas=listas)
        conn.rollback()
        conn.close()
        shutil.rmtree(copia.parent, ignore_errors=True)
        _mostrar(resumos, "SIMULAÇÃO (nada foi alterado)")
        print(f"\nListas para conferir: {listas}")
        return 0

    backups = dados / "backups"
    backups.mkdir(exist_ok=True)
    backup = backups / f"locacao_antes-limpeza-dos-dados_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    de, para = sqlite3.connect(banco), sqlite3.connect(backup)
    de.backup(para)
    de.close()
    para.close()
    print(f"Backup: {backup}")
    listas = dados / "limpeza"
    conn = _abrir(banco)
    conn.execute("BEGIN IMMEDIATE")
    try:
        resumos = limpeza.executar(conn, lote, passos, listas=listas)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if "atividade" in passos:
        for nome in ("app", "atividade"):
            log = dados / "logs" / f"{nome}.log"
            if log.exists():
                arquivo = dados / "logs" / "arquivo"
                arquivo.mkdir(exist_ok=True)
                shutil.copyfile(log, arquivo / f"{nome}_ate_{lote}.log")
    _mostrar(resumos, f"APLICADO (lote {lote})")
    (listas / f"resumo_{lote}.json").write_text(json.dumps(resumos, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nListas para conferir: {listas}\nPara desfazer: python tools/limpeza/executar.py --dados \"{dados}\" --desfazer {lote}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
