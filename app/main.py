import logging
import mimetypes
import re
import sqlite3
import time
from contextvars import ContextVar
from decimal import InvalidOperation
from logging.handlers import RotatingFileHandler
from pathlib import Path

from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import MutableHeaders
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from app import manutencao as manutencao_mod
from app.auth import COOKIE_SESSAO, usuario_da_sessao
from app.database import (
    init_db, otimizar_banco, DATA_DIR, iniciar_controle_de_conexoes, encerrar_controle_de_conexoes,
    marcar_pedido_de_gravacao, desmarcar_pedido_de_gravacao, marcar_envio_do_pedido, desmarcar_envio_do_pedido, EnvioRepetido,
    registrar_destino_do_envio, destino_do_envio, codigo_do_envio_atual, leitura_somente,
)
from app.confirmacao import ConfirmacaoAusente, MENSAGEM_DE_CONFIRMACAO_AUSENTE
from app.erros_do_banco import classificar as classificar_erro_do_banco, deve_avisar_na_atividade
from app.seguranca import acesso_de_fora_da_rede, arquivo_pedido_de_fora, cabecalhos_da_resposta, chamado_por_nome_de_fora, endereco_do_login, TextoInvalido, conferir_textos_do_formulario, limite_do_pedido, pedido_de_outro_site
from app.utils import (
    arquivo_da_atividade, com_quem_fez, th_sort, url_com_aviso, FINANCEIRO_PILL, FINANCEIRO_LABELS, EQUIPAMENTO_STATUS_LABELS, CONTA_STATUS_LABELS,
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
# no terminal, que ninguém olha no dia a dia; guarda os últimos arquivos (até ~40MB
# no total) para dar pra investigar depois de o sistema já ter sido fechado. As ações
# da tela Atividade ficam em outro arquivo, atividade.log, que nunca apaga nada
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
_MAIOR_ATIVIDADE = 4_000
# quantos arquivos antigos de cada registro ficam guardados (os números estão também no README, em "Registros (logs), saúde e versão"); juntos, no máximo ~90 MB
COPIAS_DO_REGISTRO_DE_ERROS = 20
COPIAS_DO_REGISTRO_DE_ACESSO = 50
_QUEBRAS_DE_LINHA = re.compile(r"[\r\n\x0b\x0c\x85\u2028\u2029]+")


class _AtividadeEmUmaLinha(logging.Filter):
    """A tela Atividade lê o log linha por linha: uma quebra de linha dentro de um nome ou de uma mensagem (de um cadastro antigo, por exemplo) partiria
    a linha em duas e deixaria uma delas com cara de outra ação. Nas linhas de [ATIVIDADE] a quebra vira espaço e o texto comprido demais é cortado (os erros com
    traceback não mudam)."""

    def filter(self, record):
        mensagem = record.getMessage()
        if "[ATIVIDADE]" in mensagem:
            uma_linha = _QUEBRAS_DE_LINHA.sub(" ", mensagem)
            if len(uma_linha) > _MAIOR_ATIVIDADE:
                uma_linha = uma_linha[:_MAIOR_ATIVIDADE] + "… (texto cortado)"
            if uma_linha != mensagem:
                record.msg, record.args = uma_linha, None
        return True


_FORMATO_DO_LOG = "%(asctime)s %(levelname)s %(message)s"
_usuario_do_pedido = ContextVar("usuario_do_pedido", default=None)          # quem está logado no pedido em andamento (ver PorteiroDoSistema._atender)


class _FormatoDaAtividade(logging.Formatter):
    """Põe quem fez no lugar fixo do começo da linha, de onde a tela Atividade lê o nome (ver com_quem_fez)."""

    def formatMessage(self, record):
        record.message = com_quem_fez(record.message, getattr(record, "quem", None) or _usuario_do_pedido.get())
        return super().formatMessage(record)


def _e_da_atividade(record):
    return record.getMessage().startswith("[ATIVIDADE]")


_manipulador_do_log = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=2_000_000, backupCount=COPIAS_DO_REGISTRO_DE_ERROS, encoding="utf-8")
_manipulador_do_log.addFilter(lambda record: not _e_da_atividade(record))
# sem rodízio: os registros da Atividade ficam para sempre (decisão do dono, 29/12/2026), e nenhum erro nem pedido recusado os empurra para fora.
# shortcut: a tela lê o arquivo inteiro a cada abertura; passar para uma tabela do banco se ele chegar a uns 50 MB (perto de 300 mil ações)
_manipulador_da_atividade = logging.FileHandler(arquivo_da_atividade(LOG_DIR), encoding="utf-8")
_manipulador_da_atividade.addFilter(_e_da_atividade)
_manipulador_da_atividade.addFilter(_AtividadeEmUmaLinha())
_manipulador_da_atividade.setFormatter(_FormatoDaAtividade(_FORMATO_DO_LOG))
logging.basicConfig(level=logging.INFO, format=_FORMATO_DO_LOG, handlers=[_manipulador_do_log, _manipulador_da_atividade])
logger = logging.getLogger("locacao")

# registro de ACESSO: uma linha por pedido (quando, método, endereço sem a busca, resposta, quem, quanto demorou, de que computador), em arquivo próprio
# (data/logs/acesso.log) para não empurrar os erros para fora do app.log. Não guarda o que foi digitado nem a consulta
# do endereço (uma busca pode ter nome de cliente). Serve para investigar uma queda ou uma tela lenta.
acesso_log = logging.getLogger("locacao.acesso")
acesso_log.setLevel(logging.INFO)
acesso_log.propagate = False
if not acesso_log.handlers:
    _manipulador_de_acesso = RotatingFileHandler(LOG_DIR / "acesso.log", maxBytes=1_000_000, backupCount=COPIAS_DO_REGISTRO_DE_ACESSO, encoding="utf-8")
    _manipulador_de_acesso.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    acesso_log.addHandler(_manipulador_de_acesso)


class SessaoEncerrada(Exception):
    """A sessão deixou de valer enquanto o envio chegava (ver conferir_a_sessao_de_novo)."""


async def conferir_a_sessao_de_novo(request: Request):
    """A entrada (_conferir_entrada) confere a sessão quando o pedido COMEÇA a chegar. Um envio segurado aberto terminaria de chegar, e gravaria, depois de a senha ser
    trocada ou de a pessoa sair. Por isso, no pedido que grava, a sessão é conferida outra vez aqui: com o formulário já lido inteiro, logo antes da rota."""
    if request.method not in METODOS_QUE_GRAVAM or getattr(request.state, "usuario", None) is None:
        return
    with leitura_somente():
        if usuario_da_sessao(request.cookies.get(COOKIE_SESSAO)) is None:
            raise SessaoEncerrada


# sem /docs, /redoc e /openapi.json: a lista técnica de todas as rotas do sistema não precisa estar à mostra (e só abriria depois do login, de qualquer forma)
app = FastAPI(title="Sistema de Locação", docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(conferir_textos_do_formulario), Depends(conferir_a_sessao_de_novo)])


class _ArquivosEstaticos(StaticFiles):
    """O Windows recusa alguns caracteres em nome de arquivo (< > : | ? *) com um erro próprio; para quem pediu, é só um arquivo que não existe (404)."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except (OSError, ValueError):
            raise HTTPException(404) from None


app.mount("/static", _ArquivosEstaticos(directory=str(BASE_DIR / "static")), name="static")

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
    logger.exception("Erro não tratado em %s %s", request.method, _endereco_para_o_log(request))
    return templates.TemplateResponse(request, "erro.html", {"request": request}, status_code=500)


def _responder_problema_do_banco(request, exc, problema):
    """Pedido de tela: a página de erro com a causa e o que fazer. Pedido que grava: volta para a tela de origem com o aviso (e diz que nada foi
    gravado). O detalhe do SQLite vai para o registro; na tela Atividade a causa aparece uma vez a cada 10 minutos, não a cada clique."""
    logger.error("Banco de dados (%s) em %s %s: %s: %s", problema.chave, request.method, _endereco_para_o_log(request), type(exc).__name__, exc)
    if deve_avisar_na_atividade(problema):
        logger.error("[ATIVIDADE] %s: o sistema não conseguiu usar o arquivo do banco de dados (%s).", problema.titulo, problema.chave)
    if request.method in ("GET", "HEAD"):
        resposta = templates.TemplateResponse(
            request, "erro.html", {"request": request, "titulo": problema.titulo, "texto": problema.texto}, status_code=problema.status)
        if problema.status == 503:
            resposta.headers["Retry-After"] = "10"
        return resposta
    return _voltar_com_mensagem(request, problema.curto)


_CAMINHOS_SEM_LOGIN = ("/static/", "/favicon.ico")
_SEM_REGISTRO_DE_ACESSO = ("/static/", "/favicon.ico", "/saude")      # arquivos e o vigia do sistema não entram no registro
METODOS_QUE_GRAVAM = ("POST", "PUT", "PATCH", "DELETE")
_CODIGO_DE_ENVIO = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_LIMITE_DO_CORPO_PARA_CODIGO = 1_000_000


async def _codigo_de_envio(request):
    """(código, corpo): o código único do formulário enviado (campo oculto "envio_id"), ou None: só formulário comum (não o de arquivo), de tamanho normal e
    com um código de formato válido; e o corpo lido aqui (None se não foi preciso ler), que a rota recebe de volta (ver _devolver_o_corpo)."""
    if request.method != "POST" or not request.headers.get("content-type", "").lower().startswith("application/x-www-form-urlencoded"):
        return None, None
    try:
        if int(request.headers.get("content-length") or 0) > _LIMITE_DO_CORPO_PARA_CODIGO:
            return None, None
    except ValueError:
        return None, None
    corpo = await request.body()
    codigos = parse_qs(corpo.decode("utf-8", "ignore")).get("envio_id")
    codigo = (codigos[-1] if codigos else "").strip()
    return (codigo if _CODIGO_DE_ENVIO.match(codigo) else None), corpo


def _recusar_pedido_de_outro_site(request):
    """O pedido de gravação ou de arquivo veio de uma página de outro endereço (ver pedido_de_outro_site e arquivo_pedido_de_fora): nada é feito. Quem usa o sistema normalmente nunca vê isto."""
    logger.warning("Pedido recusado: %s %s veio de outro site (origem %.80r)", request.method, _endereco_para_o_log(request), request.headers.get("origin") or request.headers.get("referer"))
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


def _recusar_nome_de_fora(request):
    """O sistema foi chamado por um nome da internet (ver chamado_por_nome_de_fora em app/seguranca.py): nada é mostrado nem feito. O registro guarda cada nome uma vez só."""
    nome = request.headers.get("host")
    if nome not in _ENDERECOS_DE_FORA_JA_AVISADOS and len(_ENDERECOS_DE_FORA_JA_AVISADOS) < 200:
        _ENDERECOS_DE_FORA_JA_AVISADOS.add(nome)
        logger.warning("Acesso recusado: o sistema foi chamado pelo nome %.80r, que não é deste computador (ver APELIDOS_DO_COMPUTADOR em app/seguranca.py)", nome)
    return templates.TemplateResponse(
        request, "erro.html", {"request": request, "titulo": "Endereço não reconhecido",
                               "texto": "Abra o sistema pelo endereço de sempre, o que aparece em Configurações, em “Acesso de outros computadores”."},
        status_code=403)


def _devolver_o_corpo(corpo, receive):
    """Um `receive` que entrega de novo o corpo do formulário já lido por _codigo_de_envio, para a rota o ler como se fosse a primeira vez."""
    entregue = False

    async def receber():
        nonlocal entregue
        if not entregue:
            entregue = True
            return {"type": "http.request", "body": corpo, "more_body": False}
        return await receive()

    return receber


async def _recusar_pedido_grande_demais(request, tamanho, limite):
    """O corpo anunciado passa do limite da tela (ver limite_do_pedido). Sem login, a recusa sai na hora. Quem está logado tem o resto do envio recebido e jogado fora, sem guardar nada:
    se a resposta saísse antes, o navegador ainda estaria enviando e mostraria "conexão interrompida" no lugar do aviso."""
    logger.warning("Pedido recusado: %s %.200s com %d bytes (o limite é %d)", request.method, request.url.path, tamanho, limite)
    if getattr(request.state, "usuario", None) is None:
        return PlainTextResponse("Pedido grande demais.", status_code=413)
    while (await request.receive()).get("more_body"):
        pass
    return _voltar_com_mensagem(request, f"O envio tem {tamanho / 1_048_576:.0f} MB e passa do limite desta tela ({limite // 1_048_576} MB). Nada foi gravado.")


class PorteiroDoSistema:
    """O que vale para TODO pedido, numa passada só (antes eram cinco camadas de @app.middleware, e cada uma criava uma tarefa e uma fila a mais por pedido). De fora para dentro:

    1. cabeçalhos de segurança em toda resposta, inclusive nos redirecionamentos e nos erros tratados;
    2. conexões do banco: cada rota abre o banco com get_connection() e o fecha na mão. Se ela der erro depois do primeiro INSERT ou UPDATE, a conexão ficava aberta com a gravação pela
       metade e TODAS as outras gravações falhavam com "database is locked" (de 100 segundos a mais de 5 minutos). O que sobrou aberto é desfeito e fechado ANTES de a resposta sair;
    3. registro de acesso: uma linha em data/logs/acesso.log por pedido (ver acesso_log), inclusive o que foi mandado para o login;
    4. login (_conferir_entrada): todas as telas exigem estar logado, exceto a própria tela de login e os arquivos estáticos (CSS/logo). Sem isso, qualquer pessoa na rede local
       conseguiria ver/editar/apagar todos os dados sem senha nenhuma;
    5. tamanho do pedido (limite_do_pedido): o corpo que passa do limite é cortado enquanto chega, antes de encher a memória ou o disco, inclusive quando não diz o tamanho;
    6. 'no-cache' nos arquivos de /static: sem isso o navegador os guarda por tempo indefinido e quem já usou o sistema pode não ver uma atualização visual. 'no-cache' não desliga o
       cache — só obriga o navegador a confirmar com o servidor a cada vez (rápido, resposta 304 se nada mudou) antes de reusar o que já tem guardado."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        inicio = time.perf_counter()
        request = Request(scope, receive)
        estatico = request.url.path.startswith("/static/")
        lista, marca = iniciar_controle_de_conexoes()
        pedido = {"envio": None, "encerrado": False}

        def encerrar(status):
            if not pedido["encerrado"]:
                pedido["encerrado"] = True
                try:
                    _registrar_acesso(request, status, inicio)
                finally:
                    encerrar_controle_de_conexoes(lista, marca)

        async def enviar(mensagem):
            if mensagem["type"] == "http.response.start":
                cabecalhos = MutableHeaders(scope=mensagem)
                if estatico:
                    cabecalhos["Cache-Control"] = "no-cache"
                if mensagem["status"] == 413:
                    cabecalhos["Connection"] = "close"        # sem isto o servidor continuaria recebendo (e jogando fora) o resto do pedido recusado
                # o envio deu certo e a gravação guardou o código: lembra para onde ele redirecionou, para um envio repetido mostrar o mesmo resultado
                envio, destino = pedido["envio"], cabecalhos.get("location")
                if envio and envio["gravado"] and destino and mensagem["status"] in (301, 302, 303, 307, 308):
                    await run_in_threadpool(registrar_destino_do_envio, envio["token"], destino)
                encerrar(mensagem["status"])
                for nome, valor in cabecalhos_da_resposta().items():
                    cabecalhos.setdefault(nome, valor)
            await send(mensagem)

        async def seguir(scope, receive, send):
            if getattr(request.state, "usuario", None) is None:       # login, /saude e arquivos: não gravam nem têm código de envio
                await self.app(scope, receive, send)
            else:
                await self._atender(Request(scope, receive), scope, receive, send, pedido)

        try:
            recusa = _conferir_entrada(request)
            if recusa is None:
                limite, tamanho = limite_do_pedido(request.url.path, getattr(request.state, "usuario", None) is not None), request.headers.get("content-length", "")
                if tamanho.isdecimal() and int(tamanho) > limite:
                    recusa = await _recusar_pedido_grande_demais(request, int(tamanho), limite)
            if recusa is not None:
                await recusa(scope, receive, enviar)
            else:
                await RequestBodyLimitMiddleware(seguir, limite)(scope, receive, enviar)
        finally:
            encerrar(500)

    async def _atender(self, request, scope, receive, enviar, pedido):
        # pedido que grava: a conexão da rota já abre a transação de escrita (ver database._pedido_de_gravacao)
        marca = marcar_pedido_de_gravacao(request.method in METODOS_QUE_GRAVAM)
        _usuario_do_pedido.set(getattr(request.state, "usuario", None))
        marca_envio = None
        try:
            codigo, corpo = await _codigo_de_envio(request)
            marca_envio, pedido["envio"] = marcar_envio_do_pedido(codigo)
            await self.app(scope, receive if corpo is None else _devolver_o_corpo(corpo, receive), enviar)
        finally:
            if marca_envio is not None:
                desmarcar_envio_do_pedido(marca_envio)
            desmarcar_pedido_de_gravacao(marca)


def _conferir_entrada(request):
    """A resposta que barra o pedido (fora da rede, nome de fora, outro site, sem login, banco com problema), ou None se ele segue. Quem está logado fica em request.state.usuario."""
    caminho = request.url.path
    if acesso_de_fora_da_rede(request):
        return _recusar_acesso_de_fora_da_rede(request)
    if chamado_por_nome_de_fora(request):
        return _recusar_nome_de_fora(request)
    if pedido_de_outro_site(request) if request.method in METODOS_QUE_GRAVAM else arquivo_pedido_de_fora(request):
        return _recusar_pedido_de_outro_site(request)
    if caminho in ("/login", "/saude") or caminho.startswith(_CAMINHOS_SEM_LOGIN):
        return None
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
    return None


def _endereco_para_o_log(request):
    """O endereço pedido, com os espaços e os caracteres especiais no formato %XX (quem está na rede escolhe esse texto, mesmo sem senha) e no máximo 200 letras."""
    return quote(request.url.path)[:200]


def _registrar_acesso(request, status, inicio):
    caminho = request.url.path
    if caminho.startswith(_SEM_REGISTRO_DE_ACESSO):
        return
    ms = int((time.perf_counter() - inicio) * 1000)
    usuario = getattr(request.state, "usuario", None) or "-"
    origem = request.client.host if request.client else "-"
    caminho = _endereco_para_o_log(request)
    acesso_log.info("%s %s %s %s %dms %s", request.method, caminho, status, usuario, ms, origem)
    if ms >= 2000:
        logger.warning("Resposta lenta: %s %s levou %d ms (%s)", request.method, caminho, ms, usuario)


app.add_middleware(PorteiroDoSistema)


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
    logger.warning("Número grande demais em %s %.200s: %s", request.method, request.url.path, exc)
    if request.method == "GET":
        return _voltar_com_mensagem(request, "Registro não encontrado.", "danger", _lista_da_area(request))
    return _voltar_com_mensagem(request, "Um dos números informados é grande demais. Confira o formulário e tente de novo. Nada foi gravado.")


# o mesmo para uma conta com número grande demais para o formato do dinheiro (26 dígitos num valor pago ou numa quantidade): erro de conta, não do banco
app.add_exception_handler(InvalidOperation, numero_grande_demais)


@app.exception_handler(SessaoEncerrada)
async def sessao_encerrada(request: Request, exc: SessaoEncerrada):
    return RedirectResponse(url=endereco_do_login(request), status_code=303)


@app.exception_handler(TextoInvalido)
async def texto_invalido(request: Request, exc: TextoInvalido):
    """Um campo do formulário veio com quebra de linha onde o campo é de uma linha só, ou com caractere de controle (um nulo, um "retorno de carro", um inversor
    de sentido do texto), que estragam telas, planilhas e o registro de atividade. Nada é gravado; a pessoa volta para a tela com o aviso."""
    logger.warning("Texto recusado em %s %.200s (campo %.60r)", request.method, request.url.path, exc.args[0] if exc.args else "")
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
    logger.warning("Conflito do banco em %s %.200s: %s", request.method, request.url.path, exc)
    return _voltar_com_mensagem(
        request, "Não foi possível gravar: já existe um registro com esses dados (um número já usado, por exemplo), ou um cadastro ligado a ele "
                 "deixou de existir. Confira, recarregue a tela e tente de novo. Nada foi gravado.")
