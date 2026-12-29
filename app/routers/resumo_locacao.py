"""Resumo de Locação (aba Documentos): a tela para escolher o cliente, os contratos e os relatórios, a prévia do documento e o download em Word ou PDF. A conta e o texto do documento ficam em
app/resumo_locacao.py; o gerador do Word, em app/documento_word.py; a prévia em HTML e o PDF, em app/documento_saidas.py. Cada documento baixado fica registrado na Atividade (quem, quando,
cliente, quantos contratos e relatórios, formato); a prévia não, porque nada é entregue."""
import logging
import re
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app import exportacao, resumo_locacao
from app.database import get_connection, leitura_somente
from app.documento_word import TIPO_DOCX
from app.relatorios_dados import sem_acento
from app.routers.relatorios import _usuario, dados_da_empresa
from app.seguranca import LIMITE_DE_CAMPOS_DO_FORMULARIO
from app.utils import base_ctx, marcou, plural, redirect_msg
from app.validacao import data_do_filtro as _data

logger = logging.getLogger("locacao")
router = APIRouter(prefix="/relatorios/resumo-de-locacao")
CAMINHO = "/relatorios/resumo-de-locacao"
FORMATOS = {"docx": ("Word", TIPO_DOCX), "pdf": ("PDF", exportacao.PDF_TIPO)}


def _endereco_da_tela(cliente=0, inicio="", fim="", busca=""):
    consulta = {k: v for k, v in (("cliente", cliente or ""), ("inicio", inicio), ("fim", fim), ("busca", busca)) if v}
    return CAMINHO + ("?" + urlencode(consulta) if consulta else "")


@router.get("", response_class=HTMLResponse)
def escolher(request: Request, busca: str = "", cliente: int = 0, inicio: str = "", fim: str = ""):
    from app.main import templates
    busca, inicio, fim = busca.strip(), _data(inicio), _data(fim)
    ctx = base_ctx(request, "relatorios")
    ctx.update({"busca": busca, "inicio": inicio, "fim": fim, "dados": None, "clientes": None, "achados": 0, "limite": resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA})
    conn = get_connection()
    try:
        if cliente:
            ctx["dados"] = resumo_locacao.documentos_do_cliente(conn, cliente, inicio, fim)
            if ctx["dados"] is None:
                return redirect_msg(CAMINHO, "Cliente não encontrado. Procure de novo.", "danger")
        elif busca:
            ctx["clientes"], ctx["achados"] = resumo_locacao.buscar_clientes(conn, busca)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "resumo_locacao.html", ctx)


@router.get("/clientes.json")
def clientes_da_busca(busca: str = ""):
    """As sugestões da caixa de busca de cliente, enquanto a pessoa digita: {"clientes": [...], "achados": quantos combinaram}. Os mesmos clientes (e a mesma regra de acento, apelido e CPF/CNPJ)
    da busca da tela, inclusive os inativos, que a lista de clientes do contrato não mostra."""
    conn = get_connection()
    try:
        clientes, achados = resumo_locacao.buscar_clientes(conn, busca.strip())
    finally:
        conn.close()
    campos = ("id", "nome", "apelido", "cpf_cnpj", "cidade", "ativo", "contratos")
    return JSONResponse({"clientes": [{c: cliente.get(c) for c in campos} for cliente in clientes], "achados": achados})


def _nome_do_arquivo(cliente, extensao="docx"):
    """resumo_de_locacao_construtora-exemplo_2026-11-02.docx: o nome do cliente sem acento e só com letras, números e traço."""
    nome = re.sub(r"[^a-z0-9]+", "_", sem_acento(cliente)).strip("_")[:50] or "cliente"
    return exportacao.nome_do_arquivo(f"resumo_de_locacao_{nome}", extensao)


async def _escolha_da_tela(request):
    """O que a tela enviou: (cliente, {"contrato", "relatorio", "antigo"}, início, fim, documento para o cliente?), ou None quando veio mais campo que o limite (com o limite maior que o
    padrão: uma escolha grande chega inteira)."""
    try:
        formulario = await request.form(max_fields=LIMITE_DE_CAMPOS_DO_FORMULARIO)       # (já lido pela conferência de textos de todo formulário, com o mesmo limite)
    except Exception:       # noqa: BLE001  (mais campos que o limite, ou corpo torto)
        return None
    try:
        cliente = int(formulario.get("cliente") or 0)
    except ValueError:
        cliente = 0
    escolha = {nome: formulario.getlist(nome) for nome in ("contrato", "relatorio", "antigo")}
    return cliente, escolha, _data(formulario.get("inicio")), _data(formulario.get("fim")), marcou(formulario.get("para_o_cliente"))


@leitura_somente()          # vem num POST, mas só lê: não espera quem grava nem segura a gravação dos outros
def _documento_da_escolha(request, cliente, escolha, para_o_cliente):
    """(documento, resumo, agora, usuário) da escolha; levanta EscolhaInvalida quando ela não serve. A mesma hora serve às contas (valor se devolvido hoje), ao documento e ao registro."""
    agora = datetime.now()
    conn = get_connection()
    try:
        conn.execute("BEGIN")          # todas as contas veem o banco do mesmo instante, mesmo se alguém gravar no meio
        resumo = resumo_locacao.montar_resumo(conn, cliente, escolha["contrato"], escolha["relatorio"], escolha["antigo"], agora)
    finally:
        conn.close()
    usuario = _usuario(request)
    return resumo_locacao.construir_documento(resumo, dados_da_empresa(), usuario or "", agora, para_o_cliente=para_o_cliente), resumo, agora, usuario


def _tela_grande_demais():
    return redirect_msg(CAMINHO, "A escolha ficou grande demais para enviar de uma vez. Use o período (De e Até) para dividir em partes menores.", "danger")


@router.post("/documento")
async def documento(request: Request):
    """Gera o documento em Word com a escolha da tela (fora do laço principal: a conta e o arquivo levam alguns décimos de segundo)."""
    lido = await _escolha_da_tela(request)
    if lido is None:
        return _tela_grande_demais()
    return await run_in_threadpool(_gerar_documento, request, *lido, "docx")


@router.post("/documento/pdf")
async def documento_em_pdf(request: Request):
    """O mesmo documento em PDF (A4 em pé)."""
    lido = await _escolha_da_tela(request)
    if lido is None:
        return _tela_grande_demais()
    return await run_in_threadpool(_gerar_documento, request, *lido, "pdf")


@router.post("/previa")
async def previa(request: Request):
    """A prévia: o documento da escolha da tela em HTML (a "folha"), sem registrar nada. Escolha que não serve volta como {"erro": texto} (400), para a tela mostrar a mensagem no lugar."""
    lido = await _escolha_da_tela(request)
    if lido is None:
        return JSONResponse({"erro": "A escolha ficou grande demais para a prévia. Use o período (De e Até) para dividir em partes menores."}, status_code=400)
    cliente, escolha, _inicio, _fim, para_o_cliente = lido
    return await run_in_threadpool(_gerar_previa, request, cliente, escolha, para_o_cliente)


def _gerar_previa(request, cliente, escolha, para_o_cliente):
    try:
        doc, *_resto = _documento_da_escolha(request, cliente, escolha, para_o_cliente)
    except resumo_locacao.EscolhaInvalida as erro:
        return JSONResponse({"erro": str(erro)}, status_code=400)
    return HTMLResponse(doc.para_html(), headers={"Cache-Control": "no-store"})


def _gerar_documento(request, cliente, escolha, inicio, fim, para_o_cliente, formato):
    nome_do_formato, tipo = FORMATOS[formato]
    try:
        doc, resumo, agora, usuario = _documento_da_escolha(request, cliente, escolha, para_o_cliente)
    except resumo_locacao.EscolhaInvalida as erro:
        return redirect_msg(_endereco_da_tela(cliente, inicio, fim), str(erro), "danger")
    try:
        conteudo = doc.para_pdf() if formato == "pdf" else doc.para_bytes()
    except exportacao.BibliotecaAusente as erro:
        logger.error("[ATIVIDADE] Resumo de Locação em %s não gerado para %s: falta a biblioteca %s neste computador (rode Ferramentas\\Preparar Ambiente.bat).", nome_do_formato, usuario, erro)
        return redirect_msg(_endereco_da_tela(cliente, inicio, fim), f"Não foi possível gerar o arquivo em {nome_do_formato}: falta uma peça do programa ({erro}) neste computador. "
                            "Peça a quem cuida do sistema para rodar o Preparar Ambiente; o Word continua funcionando.", "danger")
    nome = _nome_do_arquivo(resumo["cliente"]["nome"], formato)
    logger.warning('[ATIVIDADE] Resumo de Locação gerado por %s: cliente "%s", %s e %s, referência %s, arquivo %s.', usuario, resumo["cliente"]["nome"],
                   plural(len(resumo["contratos"]), "contrato", "contratos"), plural(resumo["n_relatorios"], "relatório", "relatórios"),
                   resumo_locacao.referencia_do_resumo(resumo["cliente"]["id"], agora), nome)
    return Response(content=conteudo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"'})
