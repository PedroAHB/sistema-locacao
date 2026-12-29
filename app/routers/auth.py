from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import COOKIE_SESSAO, DURACAO_SESSAO, LoginOcupado, autenticar, criar_sessao, encerrar_sessao, segundos_bloqueado
from app.seguranca import destino_depois_do_login

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, erro: str = "", espera: int = 0, volta: str = ""):
    from app.main import templates
    # `volta` é a tela que a pessoa queria abrir quando o sistema pediu o login (MEL-11): só segue adiante se for um endereço deste sistema (ver destino_depois_do_login)
    return templates.TemplateResponse(request, "login.html", {"request": request, "erro": erro, "espera": espera, "volta": destino_depois_do_login(volta)})


@router.post("/login")
def login_confirmar(request: Request, nome_usuario: str = Form(...), senha: str = Form(...), volta: str = Form("")):
    volta = destino_depois_do_login(volta)             # conferida de novo aqui: o campo do formulário não é de confiança (nunca um endereço de outro site)
    de_novo = f"&volta={quote(volta, safe='')}" if volta else ""      # errou a senha ou foi bloqueado: a tela do login continua sabendo para onde voltar
    aparelho = request.client.host if request.client else ""
    espera = segundos_bloqueado(nome_usuario, aparelho)
    if espera > 0:
        return RedirectResponse(url=f"/login?erro=bloqueado&espera={espera}{de_novo}", status_code=303)
    try:
        usuario = autenticar(nome_usuario, senha, aparelho)
    except LoginOcupado:
        return RedirectResponse(url=f"/login?erro=ocupado{de_novo}", status_code=303)
    if not usuario:
        return RedirectResponse(url=f"/login?erro=1{de_novo}", status_code=303)
    token = criar_sessao(usuario)
    resposta = RedirectResponse(url=volta or "/", status_code=303)
    resposta.set_cookie(
        COOKIE_SESSAO, token, httponly=True, samesite="lax", max_age=DURACAO_SESSAO,
    )
    return resposta


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE_SESSAO)
    if token:
        encerrar_sessao(token)
    resposta = RedirectResponse(url="/login", status_code=303)
    resposta.delete_cookie(COOKIE_SESSAO)
    return resposta
