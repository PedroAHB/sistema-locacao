from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.database import get_connection
from app.versao import versao_do_sistema

router = APIRouter()


@router.get("/saude")
def saude():
    """Só diz se o sistema está de pé e abre o banco: serve ao reinício automático (run.py confere se o sistema já está no ar antes de subir outro) e a quem
    quiser vigiar o sistema. É a ÚNICA rota, além do login e dos arquivos estáticos, que abre sem login, e por isso não devolve dado nenhum: só "ok", o
    nome do sistema e a versão (o código curto do Git)."""
    try:
        conn = get_connection()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        ok = True
    except Exception:  # noqa: BLE001 — qualquer falha ao abrir o banco vira "fora do ar", nunca um erro 500
        ok = False
    return JSONResponse({"ok": ok, "sistema": "locacao", "versao": versao_do_sistema()["texto"]}, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})
