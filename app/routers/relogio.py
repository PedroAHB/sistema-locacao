from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.relogio import TOLERANCIA_DO_RELOGIO_MINUTOS, agora_em_milissegundos

router = APIRouter()


@router.get("/relogio.json")
def relogio():
    """A hora do servidor e a diferença que o sistema aceita, para a faixa de aviso de todas as telas (app/static/js/relogio.js): o navegador compara o relógio dele com este e, se passar
    da tolerância, avisa que um dos dois está errado. Abre só com login (como as outras telas) e nunca vai para o cache: uma hora guardada compararia o relógio com o passado."""
    return JSONResponse({"agora": agora_em_milissegundos(), "tolerancia_minutos": TOLERANCIA_DO_RELOGIO_MINUTOS}, headers={"Cache-Control": "no-store"})
