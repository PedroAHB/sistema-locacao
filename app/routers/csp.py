import json
import logging
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import Response

logger = logging.getLogger("locacao")

router = APIRouter()

LIMITE_DO_AVISO_BYTES = 8_192           # um aviso de verdade tem poucas centenas de letras
AVISOS_POR_MINUTO = 30                  # o que passar disto, num mesmo minuto, é ignorado (um defeito de tela pode avisar centenas de vezes)
MAXIMO_DE_AVISOS_DIFERENTES = 300       # quantos avisos diferentes ficam lembrados enquanto o sistema está aberto

_ja_avisados = set()
_instantes = []


def _sem_consulta(endereco) -> str:
    """O endereço sem o que vem depois do `?` e do `#`: a consulta de uma tela pode ter o nome de um cliente ou uma mensagem, e isso nunca vai para o registro."""
    try:
        partes = urlsplit(str(endereco or ""))
    except ValueError:                  # um endereço malfeito ("http://[") não é erro do sistema
        return "(endereço malfeito)"
    origem = f"{partes.scheme}://{partes.netloc}" if partes.netloc else ""
    return (origem + partes.path)[:200] or str(endereco or "")[:40]


def _cabe_mais_um_aviso(agora) -> bool:
    _instantes[:] = [t for t in _instantes if agora - t < 60]
    if len(_instantes) >= AVISOS_POR_MINUTO:
        return False
    _instantes.append(agora)
    return True


@router.post("/csp-relatorio")
async def receber_aviso_da_trava_de_conteudo(request: Request):
    """Para onde o navegador manda o aviso "isto seria bloqueado" da trava de conteúdo (ver app/seguranca.py: POLITICA_DE_CONTEUDO). Só vira uma linha [CSP] no
    registro (data/logs/app.log), sem a consulta do endereço, cortada em tamanho, uma vez para cada defeito diferente. Quem estiver logado pode mandar; nada
    é gravado no banco e nada do que chega é executado nem mostrado."""
    try:
        corpo = (await request.body())[:LIMITE_DO_AVISO_BYTES]        # (o pedido inteiro já chega limitado: ver limite_do_pedido em app/seguranca.py)
    except RuntimeError:        # um corpo mandado como formulário já foi lido pela conferência dos campos de texto: não é um aviso de verdade
        return Response(status_code=204)
    try:
        aviso = json.loads(corpo.decode("utf-8", "replace")).get("csp-report", {})
        campos = (aviso.get("effective-directive") or aviso.get("violated-directive") or "?", aviso.get("blocked-uri") or "?", aviso.get("document-uri") or "?",
                  aviso.get("source-file") or "", aviso.get("line-number") or 0)
    except (ValueError, AttributeError, RecursionError):
        return Response(status_code=204)
    diretiva, bloqueado, tela, arquivo, linha = campos
    if not isinstance(linha, int):
        linha = 0
    chave = (str(diretiva)[:60], _sem_consulta(bloqueado), _sem_consulta(tela), _sem_consulta(arquivo), linha)
    if chave not in _ja_avisados and len(_ja_avisados) < MAXIMO_DE_AVISOS_DIFERENTES and _cabe_mais_um_aviso(time.time()):
        _ja_avisados.add(chave)
        logger.warning("[CSP] %.60r: %.100r em %.150r (arquivo %.150r, linha %d)", *chave)
    return Response(status_code=204)
