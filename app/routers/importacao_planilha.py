"""Telas da importação por planilha (Configurações → Importar planilha): baixar a planilha modelo, conferir o arquivo enviado e confirmar a importação.

O arquivo enviado na conferência fica guardado em data/importacoes/<código>.xlsx até a confirmação (o código vai escondido no formulário); a confirmação lê o MESMO
arquivo de novo, faz um backup do banco e só então grava. Arquivos esquecidos (conferidos e nunca confirmados) somem depois de VALIDADE_HORAS, e só os GUARDADAS mais novos ficam. As regras da importação
moram em app/importacao.py.
"""
import logging
import re
import secrets
import time

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from app import database
from app.backup import criar_backup
from app.database import get_connection
from app.exportacao import XLSX_TIPO
from app.importacao import LIMITE_DO_ARQUIVO_BYTES, PlanilhaInvalida, conferir, gerar_modelo, importar, ler_planilha
from app.utils import base_ctx, plural, redirect_msg

router = APIRouter(prefix="/config/importar-planilha")
logger = logging.getLogger("locacao")
VOLTAR = "/config/importar-planilha"
_CODIGO = re.compile(r"^[0-9a-f]{32}$")
VALIDADE_HORAS = 24
GUARDADAS = 5
LIMITE_DE_PROBLEMAS_NA_TELA = 300


def _pasta():
    pasta = database.DATA_DIR / "importacoes"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _apagar_os_esquecidos():
    limite = time.time() - VALIDADE_HORAS * 3600
    try:
        da_mais_nova = sorted(((a.stat().st_mtime, a) for a in _pasta().glob("*.xlsx")), reverse=True)
        for posicao, (quando, arquivo) in enumerate(da_mais_nova):
            if posicao >= GUARDADAS or quando < limite:
                arquivo.unlink()
    except OSError:            # outra pessoa conferindo ou importando ao mesmo tempo: a próxima conferência limpa
        pass


def _usuario(request):
    return getattr(getattr(request, "state", None), "usuario", None)


@router.get("", response_class=HTMLResponse)
def tela(request: Request):
    from app.main import templates
    return templates.TemplateResponse(request, "config_importar_planilha.html", base_ctx(request, "config"))


@router.get("/modelo.xlsx")
def modelo():
    return Response(gerar_modelo(), media_type=XLSX_TIPO, headers={"Content-Disposition": 'attachment; filename="modelo-de-importacao.xlsx"'})


@router.post("/conferir", response_class=HTMLResponse)
def conferir_planilha(request: Request, arquivo: UploadFile = File(...)):
    from app.main import templates
    conteudo = arquivo.file.read(LIMITE_DO_ARQUIVO_BYTES + 1)
    try:
        planilha = ler_planilha(conteudo)
    except PlanilhaInvalida as erro:
        return redirect_msg(VOLTAR, str(erro), "danger")
    conn = get_connection()
    conn.rollback()            # a conferência só lê: solta a vez de gravar, para os outros poderem salvar enquanto uma planilha grande é conferida
    try:
        resultado = conferir(planilha, conn)
    finally:
        conn.close()
    codigo = secrets.token_hex(16)
    (_pasta() / f"{codigo}.xlsx").write_bytes(conteudo)
    _apagar_os_esquecidos()
    novos = resultado.contagens["equipamentos_novos"] + resultado.contagens["clientes_novos"] + resultado.contagens["contratos_novos"]
    ctx = base_ctx(request, "config")
    ctx.update({"r": resultado, "c": resultado.contagens, "codigo": codigo, "nome_do_arquivo": (arquivo.filename or "planilha.xlsx")[:120], "tem_novos": novos > 0,
                "problemas": resultado.problemas[:LIMITE_DE_PROBLEMAS_NA_TELA], "total_de_problemas": len(resultado.problemas),
                "limite_de_problemas": LIMITE_DE_PROBLEMAS_NA_TELA, "graves": len(resultado.graves), "avisos": len(resultado.avisos)})
    return templates.TemplateResponse(request, "config_importar_planilha_conferencia.html", ctx)


@router.post("/confirmar")
def confirmar(request: Request, codigo: str = Form("")):
    arquivo = _pasta() / f"{codigo}.xlsx" if _CODIGO.fullmatch(codigo or "") else None
    if arquivo is None or not arquivo.exists():
        return redirect_msg(VOLTAR, "A conferência não vale mais (passou do prazo, já foi importada ou há conferências mais novas). Envie a planilha de novo.", "danger")
    try:
        planilha = ler_planilha(arquivo.read_bytes())
    except PlanilhaInvalida as erro:
        return redirect_msg(VOLTAR, str(erro), "danger")
    try:
        backup = criar_backup("antes-importacao")
    except Exception as erro:            # disco cheio, pasta sem permissão: sem backup não se importa
        logger.error("[ATIVIDADE] Importação de planilha cancelada: o backup falhou (%s): %s", type(erro).__name__, erro)
        return redirect_msg(VOLTAR, "Nada foi importado: não consegui fazer o backup antes da importação. Confira o espaço no disco e tente de novo.", "danger")
    conn = get_connection()
    try:
        resultado = importar(planilha, conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    arquivo.unlink(missing_ok=True)
    c = resultado.contagens
    logger.warning("[ATIVIDADE] Planilha importada por %s: %d equipamentos, %d clientes, %d contratos e %d itens; %d para a Fila de revisão (backup antes: %s).",
                   _usuario(request), c["equipamentos_novos"], c["clientes_novos"], c["contratos_novos"], c["itens"], c["pendencias"], backup.name)
    texto = (f"Importação feita: {plural(c['equipamentos_novos'], 'equipamento', 'equipamentos')}, {plural(c['clientes_novos'], 'cliente', 'clientes')} e {plural(c['contratos_novos'], 'contrato', 'contratos')}. "
             f"Backup de antes: {backup.name}.")
    if c["pendencias"]:
        return redirect_msg(VOLTAR, texto + f" {plural(c['pendencias'], 'item foi', 'itens foram')} para a Fila de revisão.", "warning")
    return redirect_msg(VOLTAR, texto)
