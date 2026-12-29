import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from app.auth import COOKIE_SESSAO, MAXIMO_SENHA, MINIMO_SENHA, por_cookie_da_sessao, trocar_senha
from app.utils import base_ctx, redirect_msg

logger = logging.getLogger("locacao")

router = APIRouter(prefix="/conta")


@router.get("", response_class=HTMLResponse)
def index(request: Request):
    """Minha conta: por ora, só a troca da própria senha."""
    from app.main import templates
    ctx = base_ctx(request, "conta")
    ctx.update({"minimo_senha": MINIMO_SENHA, "maximo_senha": MAXIMO_SENHA})
    return templates.TemplateResponse(request, "conta.html", ctx)


@router.post("/senha")
def trocar(request: Request, senha_atual: str = Form(""), nova_senha: str = Form(""), confirmar_senha: str = Form("")):
    """Troca a senha de quem está logado. Nenhuma senha vai para o endereço, para o registro de acesso ou para o log de atividade."""
    usuario = getattr(request.state, "usuario", None)
    resultado = trocar_senha(usuario, senha_atual, nova_senha, confirmar_senha, request.cookies.get(COOKIE_SESSAO),
                             request.client.host if request.client else "")
    if resultado.erro:
        if resultado.atual_errada:
            logger.warning("[ATIVIDADE] Troca de senha recusada (a senha atual estava errada) por %s.", usuario)
        return redirect_msg("/conta", resultado.erro, "danger")
    logger.warning("[ATIVIDADE] Senha trocada por %s: na tela Minha conta; %s.", usuario,
                   "1 outra sessão da conta encerrada" if resultado.encerradas == 1 else f"{resultado.encerradas} outras sessões da conta encerradas")
    aviso = "Senha trocada. Use a senha nova na próxima vez que entrar."
    if resultado.encerradas:
        aviso = f"Senha trocada. Os outros acessos abertos com a conta {usuario} ({resultado.encerradas}) foram encerrados: neles será preciso entrar de novo com a senha nova."
    resposta = redirect_msg("/conta", aviso)
    por_cookie_da_sessao(resposta, resultado.token)
    return resposta
