import logging
import mimetypes
import re
import sqlite3
import time
from decimal import InvalidOperation
from logging.handlers import RotatingFileHandler
from pathlib import Path

from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import manutencao as manutencao_mod
from app.auth import COOKIE_SESSAO, usuario_da_sessao
from app.database import (
    init_db, otimizar_banco, DATA_DIR, iniciar_controle_de_conexoes, encerrar_controle_de_conexoes,
    marcar_pedido_de_gravacao, desmarcar_pedido_de_gravacao, marcar_envio_do_pedido, desmarcar_envio_do_pedido, EnvioRepetido,
    registrar_destino_do_envio, destino_do_envio, codigo_do_envio_atual,
)
from app.confirmacao import ConfirmacaoAusente, MENSAGEM_DE_CONFIRMACAO_AUSENTE
from app.erros_do_banco import classificar as classificar_erro_do_banco, deve_avisar_na_atividade
from app.seguranca import acesso_de_fora_da_rede, cabecalhos_da_resposta, endereco_do_login, TextoInvalido, conferir_textos_do_formulario, pedido_de_outro_site
from app.utils import (
    th_sort, url_com_aviso, FINANCEIRO_PILL, FINANCEIRO_LABELS, EQUIPAMENTO_STATUS_LABELS, CONTA_STATUS_LABELS,
    ENTIDADE_TIPO_LABELS, fmt_moeda, fmt_inteiro, fmt_decimal, plural, fmt_data, fmt_data_hora, numero_do_contrato,
)
from app.validacao import FORMAS_DE_PAGAMENTO, MODOS_DE_ENTREGA, limite_do_campo, rotulo_do_modo_de_entrega

BASE_DIR = Path(__file__).resolve().parent

# o Windows nem sempre conhece ".woff2" e o servidor então entrega a fonte como texto puro; declarar o tipo certo
# faz o arquivo da fonte (static/fonts/) sair como "font/woff2" em qualquer computador
mimetypes.add_type("font/woff2", ".woff2")
# o mesmo vale para o JavaScript (static/js/): um computador com o registro do Windows estragado entregaria ".js" como texto e o navegador não executaria
mimetypes.add_type("text/javascript", ".js")

# log local (nunca sai deste computador) — sem isso, um erro inesperado só aparecia
# no terminal, que ninguém olha no dia a dia; guarda os últimos arquivos (até ~10MB
# no total) para dar pra investigar depois de o sistema já ter sido fechado
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
_QUEBRAS_DE_LINHA = re.compile(r"[\r\n\x0b\x0c\x85\u2028\u2029]+")


class _AtividadeEmUmaLinha(logging.Filter):
    """A tela Atividade lê o log linha por linha: uma quebra de linha dentro de um nome ou de uma mensagem (de um cadastro antigo, por exemplo) partiria
    a linha em duas e deixaria uma delas com cara de outra ação. Nas linhas de [ATIVIDADE] a quebra vira espaço (os erros com traceback não mudam)."""

    def filter(self, record):
        mensagem = record.getMessage()
        if "[ATIVIDADE]" in mensagem and _QUEBRAS_DE_LINHA.search(mensagem):
            record.msg, record.args = _QUEBRAS_DE_LINHA.sub(" ", mensagem), None
        return True


_manipulador_do_log = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
_manipulador_do_log.addFilter(_AtividadeEmUmaLinha())
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[_manipulador_do_log])
logger = logging.getLogger("locacao")

# registro de ACESSO: uma linha por pedido (quando, método, endereço sem a busca, resposta, quem, quanto demorou, de que computador), em arquivo próprio
# (data/logs/acesso.log) para não empurrar para fora do app.log as ações sensíveis que a tela Atividade lê. Não guarda o que foi digitado nem a consulta
# do endereço (uma busca pode ter nome de cliente). Serve para investigar uma queda ou uma tela lenta.
acesso_log = logging.getLogger("locacao.acesso")
acesso_log.setLevel(logging.INFO)
acesso_log.propagate = False
if not acesso_log.handlers:
    _manipulador_de_acesso = RotatingFileHandler(LOG_DIR / "acesso.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    _manipulador_de_acesso.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    acesso_log.addHandler(_manipulador_de_acesso)

# sem /docs, /redoc e /openapi.json: a lista técnica de todas as rotas do sistema não precisa estar à mostra (e só abriria depois do login, de qualquer forma)
app = FastAPI(title="Sistema de Locação", docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(conferir_textos_do_formulario)])
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.exception_handler(Exception)
async def erro_interno(request: Request, exc: Exception):
    """Rede de segurança contra qualquer erro não previsto — sem isso, quem usa o
    sistema veria a página de erro crua do Python/FastAPI (traceback em inglês),
    algo que não ajuda ninguém não-técnico a entender o que fazer. O detalhe do
    erro vai só para o log, nunca para a tela. Erro do arquivo do banco que a pessoa
    consegue resolver (disco cheio, arquivo preso por outro programa, banco danificado)
    tem a sua própria frase: ver app/erros_do_banco.py."""
    problema = classificar_erro_do_banco(exc)
    if problema:
        return _responder_problema_do_banco(request, exc, problema)
    logger.exception("Erro não tratado em %s %s", request.method, request.url.path)
    return templates.TemplateResponse(request, "erro.html", {"request": request}, status_code=500)


def _responder_problema_do_banco(request, exc, problema):
    """Pedido de tela: a página de erro com a causa e o que fazer. Pedido que grava: volta para a tela de origem com o aviso (e diz que nada foi
    gravado). O detalhe do SQLite vai para o registro; na tela Atividade a causa aparece uma vez a cada 10 minutos, não a cada clique."""
    logger.error("Banco de dados (%s) em %s %s: %s: %s", problema.chave, request.method, request.url.path, type(exc).__name__, exc)
    if deve_avisar_na_atividade(problema):
        logger.error("[ATIVIDADE] %s: o sistema não conseguiu usar o arquivo do banco de dados (%s).", problema.titulo, problema.chave)
    if request.method in ("GET", "HEAD"):
        resposta = templates.TemplateResponse(
            request, "erro.html", {"request": request, "titulo": problema.titulo, "texto": problema.texto}, status_code=problema.status)
        if problema.status == 503:
            resposta.headers["Retry-After"] = "10"
        return resposta
    return _voltar_com_mensagem(request, problema.curto)


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    """Sem isso, o navegador guarda CSS/JS/imagens em cache por tempo indefinido
    (o servidor não manda Cache-Control) e quem já usou o sistema antes pode não ver
    uma atualização visual até fechar e abrir o navegador de novo. 'no-cache' não
    desliga o cache — só obriga o navegador a confirmar com o servidor a cada vez
    (rápido, response 304 se nada mudou) antes de reusar o que já tem guardado."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


_CAMINHOS_SEM_LOGIN = ("/static/", "/favicon.ico")
_SEM_REGISTRO_DE_ACESSO = ("/static/", "/favicon.ico", "/saude")      # arquivos e o vigia do sistema não entram no registro
METODOS_QUE_GRAVAM = ("POST", "PUT", "PATCH", "DELETE")
_CODIGO_DE_ENVIO = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_LIMITE_DO_CORPO_PARA_CODIGO = 1_000_000


async def _codigo_de_envio(request):
    """Código único do formulário enviado (campo oculto "envio_id"), ou None: só formulário comum (não o de arquivo), de tamanho normal e
    com um código de formato válido. O corpo lido aqui continua disponível para a rota."""
    if request.method != "POST" or not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        return None
    try:
        if int(request.headers.get("content-length") or 0) > _LIMITE_DO_CORPO_PARA_CODIGO:
            return None
    except ValueError:
        return None
    corpo = await request.body()
    codigos = parse_qs(corpo.decode("utf-8", "ignore")).get("envio_id")
    codigo = (codigos[-1] if codigos else "").strip()
    return codigo if _CODIGO_DE_ENVIO.match(codigo) else None


def _recusar_pedido_de_outro_site(request):
    """O pedido de gravação veio de uma página de outro endereço (ver pedido_de_outro_site): nada é feito. Quem usa o sistema normalmente nunca vê isto."""
    logger.warning("Pedido recusado: %s %s veio de outro site (origem %.80r)", request.method, request.url.path, request.headers.get("origin"))
    return templates.TemplateResponse(
        request, "erro.html", {"request": request, "titulo": "Pedido recusado",
                               "texto": "Este pedido não saiu de uma tela do sistema, por isso nada foi feito. Abra o sistema pelo endereço de sempre e tente de novo."},
        status_code=403)


_ENDERECOS_DE_FORA_JA_AVISADOS = set()


def _recusar_acesso_de_fora_da_rede(request):
    """Quem pediu está fora da rede local (ver SO_REDE_LOCAL em app/seguranca.py): nada é mostrado nem feito. O registro guarda cada endereço de fora uma vez só."""
    endereco = request.client.host if request.client else None
    if endereco not in _ENDERECOS_DE_FORA_JA_AVISADOS and len(_ENDERECOS_DE_FORA_JA_AVISADOS) < 200:
        _ENDERECOS_DE_FORA_JA_AVISADOS.add(endereco)
        logger.warning("Acesso recusado: o endereço %.60r está fora da rede local", endereco)
    return templates.TemplateResponse(
        request, "erro.html", {"request": request, "titulo": "Acesso só pela rede da empresa",
                               "texto": "Este sistema só abre para os computadores da mesma rede (Wi-Fi ou cabo) do computador onde ele está instalado."},
        status_code=403)


@app.middleware("http")
async def exigir_login(request: Request, call_next):
    """Todas as telas exigem estar logado, exceto a própria tela de login e os
    arquivos estáticos (CSS/logo). Sem isso, qualquer pessoa na rede local
    conseguiria ver/editar/apagar todos os dados sem senha nenhuma."""
    caminho = request.url.path
    if acesso_de_fora_da_rede(request):
        return _recusar_acesso_de_fora_da_rede(request)
    if request.method in METODOS_QUE_GRAVAM and pedido_de_outro_site(request):
        return _recusar_pedido_de_outro_site(request)
    if caminho in ("/login", "/saude") or caminho.startswith(_CAMINHOS_SEM_LOGIN):
        return await call_next(request)
    try:
        usuario = usuario_da_sessao(request.cookies.get(COOKIE_SESSAO))
    except sqlite3.DatabaseError as erro:
        # a primeira consulta de todo pedido é esta (a conferência do login): com o arquivo do banco preso ou o disco cheio é aqui que o erro aparece. A resposta sai daqui, sem deixar
        # o erro subir até o servidor (que a mandaria e logo reabriria o erro, e a conexão podia cair antes de a pessoa ler a frase): ver app/erros_do_banco.py
        problema = classificar_erro_do_banco(erro)
        if problema is None:
            raise
        return _responder_problema_do_banco(request, erro, problema)
    if not usuario:
        return RedirectResponse(url=endereco_do_login(request), status_code=303)       # com a tela que a pessoa queria abrir, para voltar a ela depois de entrar (MEL-11)
    request.state.usuario = usuario
    # pedido que grava: a conexão da rota já abre a transação de escrita (ver database._pedido_de_gravacao)
    marca = marcar_pedido_de_gravacao(request.method in METODOS_QUE_GRAVAM)
    marca_envio, envio = marcar_envio_do_pedido(await _codigo_de_envio(request))
    try:
        resposta = await call_next(request)
        # o envio deu certo e a gravação guardou o código: lembra para onde ele redirecionou, para um envio repetido mostrar o mesmo resultado
        destino = resposta.headers.get("location")
        if envio and envio["gravado"] and destino and resposta.status_code in (301, 302, 303, 307, 308):
            await run_in_threadpool(registrar_destino_do_envio, envio["token"], destino)
        return resposta
    finally:
        desmarcar_envio_do_pedido(marca_envio)
        desmarcar_pedido_de_gravacao(marca)


@app.middleware("http")
async def registrar_acesso(request: Request, call_next):
    """Uma linha em data/logs/acesso.log por pedido (ver acesso_log). Fica por fora de exigir_login, então também registra o que foi mandado para o login."""
    inicio = time.perf_counter()
    status = 500
    try:
        resposta = await call_next(request)
        status = resposta.status_code
        return resposta
    finally:
        caminho = request.url.path
        if not caminho.startswith(_SEM_REGISTRO_DE_ACESSO):
            ms = int((time.perf_counter() - inicio) * 1000)
            usuario = getattr(request.state, "usuario", None) or "-"
            origem = request.client.host if request.client else "-"
            acesso_log.info("%s %s %s %s %dms %s", request.method, caminho, status, usuario, ms, origem)
            if ms >= 2000:
                logger.warning("Resposta lenta: %s %s levou %d ms (%s)", request.method, caminho, ms, usuario)


# declarado por último = o mais de fora: cobre também as consultas do login (exigir_login acima)
@app.middleware("http")
async def fechar_conexoes_do_pedido(request: Request, call_next):
    """Cada rota abre o banco com get_connection() e o fecha na mão. Se ela der erro depois do primeiro INSERT ou
    UPDATE, a conexão ficava aberta com a gravação pela metade e TODAS as outras gravações do sistema falhavam com
    "database is locked" (de 100 segundos a mais de 5 minutos, até o Python se livrar da conexão sozinho). Aqui, ao fim
    de todo pedido, dê certo ou dê erro, o que sobrou aberto é desfeito e fechado."""
    lista, token = iniciar_controle_de_conexoes()
    try:
        return await call_next(request)
    finally:
        encerrar_controle_de_conexoes(lista, token)


# declarado depois de todos = o mais de fora: os cabeçalhos de segurança saem em toda resposta, inclusive nos redirecionamentos e nos erros tratados
@app.middleware("http")
async def cabecalhos_de_seguranca(request: Request, call_next):
    resposta = await call_next(request)
    for nome, valor in cabecalhos_da_resposta().items():
        resposta.headers.setdefault(nome, valor)
    return resposta


templates.env.filters["moeda"] = fmt_moeda
templates.env.filters["data"] = fmt_data
templates.env.filters["milhar"] = fmt_inteiro
templates.env.filters["decimal"] = fmt_decimal
templates.env.filters["plural"] = plural
templates.env.filters["data_hora"] = fmt_data_hora
templates.env.filters["horas"] = manutencao_mod.fmt_horas
templates.env.filters["numero_do_contrato"] = numero_do_contrato
templates.env.globals["th_sort"] = th_sort
templates.env.globals["limite_do_campo"] = limite_do_campo       # maxlength dos campos de texto (COD-08): o mesmo número que o servidor aplica
templates.env.globals["formas_de_pagamento"] = FORMAS_DE_PAGAMENTO
templates.env.globals["modos_de_entrega"] = MODOS_DE_ENTREGA
templates.env.filters["modo_de_entrega"] = rotulo_do_modo_de_entrega
templates.env.globals["financeiro_pill"] = FINANCEIRO_PILL
templates.env.globals["financeiro_labels"] = FINANCEIRO_LABELS
templates.env.globals["equipamento_status_labels"] = EQUIPAMENTO_STATUS_LABELS
templates.env.globals["conta_status_labels"] = CONTA_STATUS_LABELS
templates.env.globals["entidade_tipo_labels"] = ENTIDADE_TIPO_LABELS
templates.env.globals["manut"] = manutencao_mod  # rótulos/cores de OS, planos e status de frota

init_db()  # idempotente: cria o banco na 1ª execução, ou aplica upgrades de esquema nas seguintes

from app.backup import backup_ao_abrir, iniciar_backup_periodico  # noqa: E402

backup_ao_abrir()  # 1 backup ao abrir o sistema, se o último já não for recente (uma falha é registrada e o sistema abre do mesmo jeito)
otimizar_banco()  # estatísticas do SQLite em dia (PRAGMA optimize; uma falha só vai para o log)
iniciar_backup_periodico()  # e mais um a cada poucas horas enquanto ficar aberto

from app.routers import (  # noqa: E402
    auth, dashboard, clientes, locacoes, equipamentos, calculadora,
    fornecedores, financeiro, relatorios, pendencias, config as config_router, busca,
    manutencao as manutencao_router, saude, conta, relatorios_devolucao, relatorios_operacao, csp, relogio, resumo_locacao, pendencias_unir, importacao_planilha,
)

# o cabeçalho que só aparece no papel (base.html): nome, endereço e telefone de Configurações → Dados da empresa, os mesmos dos Documentos. Fica aqui, depois do import das rotas.
templates.env.globals["dados_da_empresa"] = relatorios.dados_da_empresa

app.include_router(auth.router)
app.include_router(saude.router)
app.include_router(relogio.router)
app.include_router(csp.router)
app.include_router(conta.router)
app.include_router(dashboard.router)
app.include_router(clientes.router)
app.include_router(locacoes.router)
app.include_router(relatorios_devolucao.router)       # os relatórios do contrato: mesmo prefixo /locacoes, logo depois das rotas do contrato
app.include_router(equipamentos.router)
app.include_router(calculadora.router)
app.include_router(fornecedores.router)
app.include_router(financeiro.router)
app.include_router(relatorios.router)
app.include_router(relatorios_operacao.router)          # equipamentos em campo, devoluções vencidas, vendas de acessórios e contas a pagar vencidas (mesmo prefixo /relatorios)
app.include_router(resumo_locacao.router)               # Resumo de Locação: o histórico de um cliente em um documento do Word (mesmo prefixo /relatorios)
app.include_router(pendencias.router)
app.include_router(pendencias_unir.router)              # unir cadastros de clientes repetidos a partir da Fila de revisão (mesmo prefixo /pendencias)
app.include_router(config_router.router)
app.include_router(importacao_planilha.router)          # Configurações → Importar planilha (catálogo, clientes e locações de uma planilha do Excel)
app.include_router(busca.router)
app.include_router(manutencao_router.router)


MENSAGEM_DE_TELA_QUE_NAO_EXISTE = "Essa tela não existe. Você está na tela inicial."


def _e_pedido_de_tela(request):
    """Só o endereço de uma TELA (GET ou HEAD, fora de /static e sem extensão de arquivo no fim) conta como "digitou ou colou um endereço errado". Imagem, script, JSON, CSV e qualquer
    POST que não existe têm de dar 404 de verdade: o desvio para a tela inicial escondia o erro (um script que faltasse abria o Dashboard no lugar dele)."""
    if request.method not in ("GET", "HEAD"):
        return False
    caminho = request.url.path
    return not caminho.startswith("/static/") and "." not in caminho.rstrip("/").rsplit("/", 1)[-1]


@app.exception_handler(404)
async def not_found(request: Request, exc):
    """Endereço de tela que não existe: a tela inicial com um aviso amarelo (PAD-11 da análise do frontend de 16/11/2026; antes o desvio era sem mensagem e a pessoa não entendia por que
    caiu ali). Um cliente ou contrato que não existe é outra coisa: cada rota o recusa com o "não encontrado" dela."""
    if _e_pedido_de_tela(request):
        return RedirectResponse(url=url_com_aviso("/", MENSAGEM_DE_TELA_QUE_NAO_EXISTE, "warning"), status_code=303)
    return PlainTextResponse("Não encontrado.", status_code=404)


def _origem_do_pedido(request):
    """A tela de onde o pedido veio, para voltar a ela com uma mensagem: o caminho do Referer (nunca um endereço de outro site: só se o
    Referer for deste mesmo servidor) com a consulta que ela tinha, sem mensagens antigas. Sem Referer utilizável, a lista da área do
    pedido (o primeiro trecho do endereço, ex.: /financeiro) ou a tela inicial."""
    referer = urlsplit(request.headers.get("referer") or "")
    if referer.path and (not referer.netloc or referer.netloc == request.headers.get("host")):
        caminho = "/" + referer.path.lstrip("/")        # "//outro-site" viraria um endereço de fora
        consulta = urlencode([(k, v) for k, v in parse_qsl(referer.query) if k not in ("msg", "tipo", "sig")])
        return caminho + (f"?{consulta}" if consulta else "")
    return _lista_da_area(request)


def _lista_da_area(request):
    """A lista da área do pedido: o primeiro trecho do endereço (/financeiro, /clientes...) ou a tela inicial."""
    primeiro = request.url.path.strip("/").split("/")[0]
    return f"/{primeiro}" if primeiro else "/"


def _voltar_com_mensagem(request, mensagem, tipo="danger", destino=None):
    destino = destino or _origem_do_pedido(request)
    return RedirectResponse(url=url_com_aviso(destino, mensagem, tipo), status_code=303)


@app.exception_handler(ConfirmacaoAusente)
async def confirmacao_ausente(request: Request, exc: ConfirmacaoAusente):
    """Apagar, cancelar ou desfazer sem o campo `confirmado` (o `base.js` o põe depois do OK da janela de confirmação): nada é feito e a pessoa volta para a tela de onde veio, com o aviso (COD-05)."""
    return _voltar_com_mensagem(request, MENSAGEM_DE_CONFIRMACAO_AUSENTE, "danger")


@app.exception_handler(EnvioRepetido)
async def envio_repetido(request: Request, exc: EnvioRepetido):
    """O mesmo formulário chegou duas vezes (clique duplo, Enter duplo): nada é gravado de novo e a pessoa vê o resultado do primeiro envio. Se
    o primeiro ainda está terminando, espera um pouco pelo destino dele; sem destino, volta para a tela de onde veio com um aviso."""
    destino = exc.destino
    if not destino:
        codigo = codigo_do_envio_atual()
        destino = await run_in_threadpool(destino_do_envio, codigo, 3.0) if codigo else None
    if not destino:
        return _voltar_com_mensagem(request, "Este envio já foi registrado. Nada foi gravado de novo.", "warning")
    return RedirectResponse(url=destino, status_code=303)


@app.exception_handler(RequestValidationError)
async def campo_invalido(request: Request, exc: RequestValidationError):
    """Campo vazio ou com valor que não é do tipo esperado (um número que veio como "abc", um campo obrigatório que não veio), fora do
    formulário do navegador — que já valida antes. Em vez do JSON técnico em inglês, volta para a tela de onde veio com uma frase simples.
    As respostas .json (as buscas da tela) continuam em JSON."""
    if request.url.path.endswith(".json"):
        return await request_validation_exception_handler(request, exc)
    if request.url.path == "/login":      # a tela de login não mostra mensagens soltas: usuário ou senha em branco é "usuário ou senha incorretos"
        return RedirectResponse(url="/login?erro=1", status_code=303)
    mensagem = "Algum campo ficou em branco ou com valor inválido. Confira o formulário e tente de novo."
    if request.method != "GET":
        return _voltar_com_mensagem(request, mensagem + " Nada foi gravado.")
    erros = exc.errors()
    if any(erro["loc"][:1] == ("path",) for erro in erros):      # "/clientes/abc": o número do registro não é número, ou seja, esse registro não existe
        return _voltar_com_mensagem(request, "Registro não encontrado.", "danger", _lista_da_area(request))
    # valor ruim na consulta do endereço: abre a mesma tela, sem a consulta. Se faltou um valor que a tela exige, sem a consulta ela falharia de novo e
    # o navegador ficaria num laço de redirecionamentos: então vai para a lista da área
    destino = _lista_da_area(request) if any(erro["type"] == "missing" for erro in erros) else request.url.path
    return _voltar_com_mensagem(request, mensagem, "danger", destino)


@app.exception_handler(OverflowError)
async def numero_grande_demais(request: Request, exc: OverflowError):
    """Um número com 20 dígitos no endereço ou no formulário não cabe no banco (SQLite guarda até 9 quintilhões) e dava erro 500. Um endereço assim
    é um registro que não existe: abre a lista da área com "não encontrado", como qualquer outro número que não existe; num formulário, volta para a
    tela com a mensagem."""
    logger.warning("Número grande demais em %s %s: %s", request.method, request.url.path, exc)
    if request.method == "GET":
        return _voltar_com_mensagem(request, "Registro não encontrado.", "danger", _lista_da_area(request))
    return _voltar_com_mensagem(request, "Um dos números informados é grande demais. Confira o formulário e tente de novo. Nada foi gravado.")


# o mesmo para uma conta com número grande demais para o formato do dinheiro (26 dígitos num valor pago ou numa quantidade): erro de conta, não do banco
app.add_exception_handler(InvalidOperation, numero_grande_demais)


@app.exception_handler(TextoInvalido)
async def texto_invalido(request: Request, exc: TextoInvalido):
    """Um campo do formulário veio com quebra de linha onde o campo é de uma linha só, ou com caractere de controle (um nulo, um "retorno de carro", um inversor
    de sentido do texto), que estragam telas, planilhas e o registro de atividade. Nada é gravado; a pessoa volta para a tela com o aviso."""
    logger.warning("Texto recusado em %s %s (campo %.60r)", request.method, request.url.path, exc.args[0] if exc.args else "")
    if request.url.path == "/login":
        return RedirectResponse(url="/login?erro=1", status_code=303)
    return _voltar_com_mensagem(
        request, "Um dos campos tem uma quebra de linha ou um caractere invisível que o sistema não aceita (pode ter vindo de um texto copiado). "
                 "Apague o campo e digite de novo. Nada foi gravado.")


@app.exception_handler(sqlite3.DatabaseError)
async def problema_do_banco(request: Request, exc: sqlite3.DatabaseError):
    """Erro do SQLite que não é de dado repetido (esse tem o tratador abaixo): disco cheio, arquivo preso, banco danificado. Quando o erro não é de
    arquivo ou disco, cai na página de erro de sempre."""
    return await erro_interno(request, exc)


@app.exception_handler(sqlite3.IntegrityError)
async def conflito_do_banco(request: Request, exc: sqlite3.IntegrityError):
    """Rede de segurança do banco: um número repetido que escapou da conferência (dois pedidos no mesmo instante) ou um cadastro ligado que deixou
    de existir. O banco já recusou e protegeu os dados; aqui a pessoa vê uma mensagem em vez da página de erro."""
    logger.warning("Conflito do banco em %s %s: %s", request.method, request.url.path, exc)
    return _voltar_com_mensagem(
        request, "Não foi possível gravar: já existe um registro com esses dados (um número já usado, por exemplo), ou um cadastro ligado a ele "
                 "deixou de existir. Confira, recarregue a tela e tente de novo. Nada foi gravado.")
