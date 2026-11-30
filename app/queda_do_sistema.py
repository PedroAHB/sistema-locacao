"""Aviso na tela de que o sistema foi encerrado sem aviso e abriu de novo (achado DUR-08 do teste de durabilidade de 16/10/2026).

O run.py já grava a "batida de vida" (data/logs/vivo.json) e, ao abrir, escreve no servidor.log que o sistema anterior "parou SEM AVISO". Isso ninguém lê. Aqui a queda
vira um aviso no Dashboard, com o botão "Entendi", para quem estava lançando algo naquela hora conferir se o lançamento foi salvo.

Quando AVISA (e só então, para o aviso não virar rotina e ser ignorado):
- o Iniciar Sistema de Locacao.bat abriu o sistema de novo sozinho (opção --reinicio) porque o anterior sumiu ou parou por erro; ou
- o sistema anterior sumiu sem passar por nenhum aviso e este abriu em até 15 minutos (alguém o abriu de novo logo).
Quando NÃO avisa: a janela foi fechada, a pessoa saiu do Windows ou o Windows desligou (isso fica no registro como encerramento normal); o computador ficou desligado
horas ou dias (não há como saber se foi de propósito); ou o reinício foi planejado (quem atualiza o sistema cria o arquivo data/logs/reinicio_planejado antes de reiniciar).

O aviso fica na tabela config (chave `queda_do_sistema`, uma lista de até 5 ocorrências) e some quando alguém marca "Entendi", ou sozinho depois de 7 dias.
"""
import json
import logging
import time
from datetime import datetime, timedelta

from app.database import get_connection, gravar_config

CHAVE = "queda_do_sistema"
ARQUIVO_DO_REINICIO_PLANEJADO = "reinicio_planejado"
VALIDADE_DO_MARCADOR_MINUTOS = 10       # o marcador de reinício planejado vale por 10 minutos; depois é só uma sobra e é jogado fora
JANELA_DE_REABERTURA_MINUTOS = 15       # sem o .bat: o sistema só conta como "caiu e voltou" se abriu de novo até este tempo depois da última batida
VALIDADE_DO_AVISO_DIAS = 7
MAXIMO_GUARDADO = 5
FORMATO = "%Y-%m-%d %H:%M:%S"
ESTADO_QUE_PAROU_POR_ERRO = "encerrado: o servidor parou"

logger = logging.getLogger("locacao")


def _data(texto):
    try:
        return datetime.strptime(texto or "", FORMATO)
    except (TypeError, ValueError):
        return None


def _quando(texto):
    d = _data(texto)
    return f"{d:%d/%m/%Y} às {d:%H:%M}" if d else None


def consumir_reinicio_planejado(pasta_dos_logs, agora=None):
    """True se quem reiniciou o sistema avisou antes (arquivo reinicio_planejado, com menos de 10 minutos). O arquivo é apagado de qualquer jeito: vale uma vez só."""
    alvo = pasta_dos_logs / ARQUIVO_DO_REINICIO_PLANEJADO
    try:
        idade = (agora if agora is not None else time.time()) - alvo.stat().st_mtime
    except OSError:
        return False
    try:
        alvo.unlink()
    except OSError:
        pass
    return -60 <= idade <= VALIDADE_DO_MARCADOR_MINUTOS * 60       # a hora do arquivo pode vir alguns instantes à frente da do programa


def avaliar(anterior, sumiu_sem_aviso, reinicio, agora, planejado=False):
    """A ocorrência a avisar ({"ultima_resposta", "voltou", "motivo"}) ou None. `anterior` é a batida de vida do sistema que estava aberto antes (ou None),
    `sumiu_sem_aviso` diz que o processo dele não existia mais com o estado ainda "rodando", `reinicio` que o .bat abriu este de novo sozinho."""
    if planejado:
        return None
    anterior = anterior or {}
    estado = anterior.get("estado") or ""
    ultima = _data(anterior.get("batida"))
    if reinicio:
        if estado.startswith("encerrado:") and estado != ESTADO_QUE_PAROU_POR_ERRO:
            return None             # janela fechada, logoff, desligamento ou Ctrl+C: foi de propósito
        motivo = "parou" if estado == ESTADO_QUE_PAROU_POR_ERRO else "encerrado"
    elif sumiu_sem_aviso and ultima and timedelta(0) <= agora - ultima <= timedelta(minutes=JANELA_DE_REABERTURA_MINUTOS):
        motivo = "encerrado"
    else:
        return None
    return {"ultima_resposta": anterior.get("batida") if ultima else None, "voltou": agora.strftime(FORMATO), "motivo": motivo}


def descrever(ocorrencia):
    """A frase de uma ocorrência, para a tela e para a Atividade."""
    antes, voltou = _quando(ocorrencia.get("ultima_resposta")), _quando(ocorrencia.get("voltou"))
    como = "parou por um erro" if ocorrencia.get("motivo") == "parou" else "foi encerrado sem aviso"
    if antes:
        return f"O sistema {como}: a última vez que respondeu foi em {antes} e ele voltou em {voltou}."
    return f"O sistema {como} e voltou em {voltou}."


def guardar(conn, ocorrencia):
    """Soma a ocorrência às que ainda não foram vistas (as 5 mais recentes). Sem commit: quem chama fecha a gravação."""
    lista = lido(conn) + [ocorrencia]
    gravar_config(conn, CHAVE, json.dumps(lista[-MAXIMO_GUARDADO:], ensure_ascii=False))


def lido(conn):
    linha = conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE,)).fetchone()
    try:
        lista = json.loads(linha[0]) if linha and linha[0] else []
    except ValueError:
        return []
    return [o for o in lista if isinstance(o, dict) and _data(o.get("voltou"))] if isinstance(lista, list) else []


def pendentes(conn, agora=None):
    """As ocorrências ainda não vistas e com menos de 7 dias, da mais recente para a mais antiga: [{"frase", "voltou"}, ...]."""
    limite = (agora or datetime.now()) - timedelta(days=VALIDADE_DO_AVISO_DIAS)
    return [{"frase": descrever(o), "voltou": o["voltou"]} for o in reversed(lido(conn)) if _data(o["voltou"]) >= limite]


def dispensar(conn):
    """Marca como visto: apaga o aviso. Devolve quantas ocorrências foram dispensadas. Sem commit."""
    quantas = len(lido(conn))
    conn.execute("DELETE FROM config WHERE chave=?", (CHAVE,))
    return quantas


def anotar_ao_abrir(anterior, sumiu_sem_aviso, reinicio, pasta_dos_logs, agora=None):
    """Chamado pelo run.py a cada abertura do sistema: decide, guarda o aviso para o Dashboard e escreve na Atividade. Devolve a ocorrência anotada ou None."""
    agora = agora or datetime.now()
    planejado = consumir_reinicio_planejado(pasta_dos_logs)
    ocorrencia = avaliar(anterior, sumiu_sem_aviso, reinicio, agora, planejado)
    if planejado:
        logger.info("[BANCO] reinício planejado (atualização): sem aviso de queda no Dashboard.")
    if not ocorrencia:
        return None
    conn = get_connection()
    try:
        guardar(conn, ocorrencia)
        conn.commit()
    finally:
        conn.close()
    logger.warning("[ATIVIDADE] %s Quem estava lançando algo nesse momento deve conferir se o lançamento foi salvo.", descrever(ocorrencia))
    return ocorrencia
