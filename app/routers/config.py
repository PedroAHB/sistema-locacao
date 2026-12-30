import errno
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, Response

from app.backup import (
    BASE_DIR, BACKUP_DIR, MANTER_DIAS, INTERVALO_PERIODICO_HORAS, MANTER_MANUAIS, criar_backup, criar_backup_manual, copia_sem_senhas, arquivo_integro, conferir_selo, copiar_extras_para_pasta,
    copiar_para_pasta, gravar_no_disco, marcar_copia_externa, mesma_unidade_do_sistema, objetos_de_fora_do_esquema, pasta_deste_computador, servico_de_sincronizacao_da_pasta,
)
from app.database import (
    get_connection, gravacoes_paradas, leituras_paradas, atualizar_esquema_do_arquivo, ler_acessos_do_banco, levar_acessos_para_o_arquivo, DB_PATH, DATA_DIR,
)
from app.utils import anotar_na_atividade, o_que_mudou, base_ctx, redirect_msg, endereco_rede_local, filtrar_atividade, intervalo_periodo, ler_atividade_recente
from app.utils.apresentacao import LIMITE_ATIVIDADE_RECENTE
from app.validacao import LIMITE_CONTATO, LIMITE_ENDERECO, LIMITE_NOME, aviso_de_documento, validar_textos
from app.versao import versao_do_sistema

LOG_PATH = DATA_DIR / "logs" / "atividade.log"
logger = logging.getLogger("locacao")

router = APIRouter(prefix="/config")


def _usuario(request):
    """Quem fez o pedido (o nome vem do login), ou None quando a função é chamada sem pedido (nos testes)."""
    return getattr(getattr(request, "state", None), "usuario", None)

CHAVE_PASTA_DA_COPIA = "pasta_copia_backup"       # última pasta usada em "Copiar backup para pendrive" (guardada em config)
CHAVE_DATA_DA_COPIA = "copia_backup_ultima"       # quando foi a última cópia bem-sucedida para essa pasta

TABELAS_ESPERADAS = ["clientes", "locacoes", "equipamentos", "usuarios", "config"]
LIMITE_IMPORTACAO_BYTES = 500 * 1024 * 1024  # 500MB — bem acima de qualquer banco real, só para barrar arquivo errado


@router.get("", response_class=HTMLResponse)
def index(request: Request):
    from app.main import templates
    conn = get_connection()
    config = {row["chave"]: row["valor"] for row in conn.execute("SELECT * FROM config").fetchall()}
    conn.close()

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backups = sorted(BACKUP_DIR.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    backups_info = [
        {"nome": b.name, "tamanho_mb": round(b.stat().st_size / 1024 / 1024, 2),
         "data": datetime.fromtimestamp(b.stat().st_mtime).strftime("%d/%m/%Y %H:%M")}
        for b in backups
    ]

    endereco_rede = endereco_rede_local(request)

    ctx = base_ctx(request, "config")
    ctx.update({
        "config": config, "backups": backups_info, "db_path": str(DB_PATH),
        "endereco_rede": endereco_rede, "versao": versao_do_sistema()["texto"],
        "backup_intervalo_horas": INTERVALO_PERIODICO_HORAS, "backup_manter_dias": MANTER_DIAS, "backup_manter_manuais": MANTER_MANUAIS,
        "pasta_da_copia": config.get(CHAVE_PASTA_DA_COPIA, ""), "data_da_copia": config.get(CHAVE_DATA_DA_COPIA, ""),
        "pasta_sincronizada": servico_de_sincronizacao_da_pasta(),
    })
    return templates.TemplateResponse(request, "config.html", ctx)


_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")


@router.get("/atividade", response_class=HTMLResponse)
def atividade(request: Request, pessoa: str = "", busca: str = "", periodo: str = "", periodo_inicio: str = "", periodo_fim: str = ""):
    """Ações sensíveis já registradas no log (exclusão de contrato/conta com dinheiro já
    registrado, contrato marcado como não devolvido, ajustes manuais do pagamento, troca do valor pago de um relatório...) — sem precisar abrir o arquivo de texto.
    Link dentro de Configurações (não um item próprio no menu), para não confundir o dia a dia. Filtra por pessoa, por período e por um trecho do texto (MEL-12 da
    revisão geral de 10/11/2026); a tela mostra as LIMITE_ATIVIDADE_RECENTE mais recentes das que combinam e diz quantas são."""
    from app.main import templates
    ctx = base_ctx(request, "config")
    conn = get_connection()
    marco = conn.execute("SELECT valor FROM config WHERE chave='atividade_desde'").fetchone()
    pessoas = [r["nome_usuario"] for r in conn.execute("SELECT nome_usuario FROM usuarios ORDER BY nome_usuario COLLATE NOCASE").fetchall()]
    conn.close()
    # só vale uma data que já passou: uma no futuro esconderia tudo, de todos
    ctx["desde"] = marco["valor"] if marco and str(marco["valor"]) <= datetime.now().strftime("%Y-%m-%d %H:%M:%S") else None
    pessoa = pessoa if pessoa in pessoas else ""                      # só as pessoas que a tela oferece: um nome inventado no endereço vale "todas"
    inicio, fim = intervalo_periodo(periodo, periodo_inicio, periodo_fim)
    inicio, fim = (inicio if inicio and _DIA.fullmatch(inicio) else None), (fim if fim and _DIA.fullmatch(fim) else None)
    registradas = ler_atividade_recente(LOG_PATH, limite=None, desde=ctx["desde"])
    encontradas = filtrar_atividade(registradas, pessoa, busca, inicio, fim)
    ctx.update({
        "linhas": encontradas[:LIMITE_ATIVIDADE_RECENTE], "total_encontradas": len(encontradas), "total_registradas": len(registradas), "limite": LIMITE_ATIVIDADE_RECENTE,
        "pessoas": pessoas, "pessoa": pessoa, "busca": busca.strip(), "periodo": periodo, "periodo_inicio": periodo_inicio, "periodo_fim": periodo_fim,
        "filtrado": bool(pessoa or busca.strip() or inicio or fim),
    })
    return templates.TemplateResponse(request, "config_atividade.html", ctx)


@router.post("/empresa")
def salvar_empresa(
    empresa_nome: str = Form(""), empresa_endereco: str = Form(""),
    empresa_telefone: str = Form(""), empresa_cnpj: str = Form(""), request: Request = None,
):
    erro = (None if empresa_nome.strip() else "Informe o nome da empresa.") or validar_textos(
        ("O nome da empresa", empresa_nome, LIMITE_NOME), ("O endereço", empresa_endereco, LIMITE_ENDERECO),
        ("O telefone", empresa_telefone, LIMITE_CONTATO), ("O CNPJ", empresa_cnpj, LIMITE_CONTATO))
    if erro:
        return redirect_msg("/config", erro, "danger")
    conn = get_connection()
    valores = {
        "empresa_nome": empresa_nome.strip(), "empresa_endereco": empresa_endereco.strip(),
        "empresa_telefone": empresa_telefone.strip(), "empresa_cnpj": empresa_cnpj.strip(),
    }
    antes = dict.fromkeys(valores) | {c["chave"]: c["valor"] for c in conn.execute("SELECT chave, valor FROM config")}
    for chave, valor in valores.items():
        conn.execute(
            "INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (chave, valor),
        )
    conn.commit()
    conn.close()
    mudou = o_que_mudou(antes, valores, {"empresa_nome": "nome", "empresa_endereco": "endereço", "empresa_telefone": "telefone", "empresa_cnpj": "CNPJ"})
    if mudou:
        anotar_na_atividade(request, "Dados da empresa alterados por %s; mudou: %s.", mudou)
    aviso = aviso_de_documento(empresa_cnpj)
    if aviso:
        return redirect_msg("/config", f"Dados da empresa atualizados. {aviso}", "warning")
    return redirect_msg("/config", "Dados da empresa atualizados.")


MENSAGEM_BACKUP_FALHOU = (
    "Não foi possível criar o backup agora (o disco está cheio, ou o banco estava ocupado?). Nada foi alterado nos seus "
    "dados. Tente de novo em instantes; se continuar, avise quem cuida do sistema. Detalhe técnico, para quem cuida do sistema: {detalhe}"
)


@router.post("/backup")
def gerar_backup(request: Request = None):
    try:
        destino = criar_backup_manual("manual")
    except (OSError, sqlite3.Error) as erro:
        logger.error("[ATIVIDADE] Backup manual falhou (%s): %s", type(erro).__name__, erro)
        return redirect_msg("/config", MENSAGEM_BACKUP_FALHOU.format(detalhe=erro), "danger")
    logger.warning("[ATIVIDADE] Backup manual criado por %s: %s.", _usuario(request), destino.name)
    return redirect_msg("/config", f"Backup criado: {destino.name}")


def _baixar_sem_senhas(arquivo):
    """A resposta que entrega um backup para fora do computador: a cópia sem as senhas e sem os logins abertos, com o mesmo nome do arquivo da lista."""
    with copia_sem_senhas(arquivo) as copia:
        conteudo = copia.read_bytes()
    return Response(conteudo, media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(arquivo.name)}"})


@router.post("/exportar")
def exportar_banco(request: Request = None):
    """Cria um backup NA HORA e baixa esse arquivo, para o usuário levar a outro computador (por
    pendrive, por exemplo) sem precisar de rede. O arquivo contém tudo o que foi lançado até o clique:
    entregar o último backup que já existia (automático, de até algumas horas antes) faria quem muda de
    computador perder o trabalho feito desde então. O arquivo baixado sai sem as senhas; a cópia completa fica também na lista de backups, com
    "exportacao" no nome, e sai pela poda normal de MANTER_DIAS dias ou pelo limite das cópias manuais (MANTER_MANUAIS)."""
    try:
        destino = criar_backup_manual("exportacao")
        resposta = _baixar_sem_senhas(destino)
    except (OSError, sqlite3.Error) as erro:
        logger.error("[ATIVIDADE] Exportação de backup falhou (%s): %s", type(erro).__name__, erro)
        return redirect_msg("/config", MENSAGEM_BACKUP_FALHOU.format(detalhe=erro), "danger")
    logger.warning("[ATIVIDADE] Cópia completa do banco exportada para levar a outro computador por %s: %s.", _usuario(request), destino.name)
    _marcar_copia_externa()
    return resposta


@router.post("/copiar-para-pasta")
def copiar_backup_para_pasta(request: Request, pasta: str = Form("")):
    """Segunda cópia, fora da pasta do sistema: cria um backup novo agora e o copia para a pasta escolhida (pendrive, HD externo ou outro
    disco DESTE computador — nunca rede ou nuvem, por decisão da empresa), conferindo a cópia lá. Só manual: a pessoa escolhe a pasta e
    clica; a pasta fica lembrada para a próxima vez. A cada clique entra um arquivo novo, com data e hora no nome; o sistema nunca apaga
    nada da pasta de destino."""
    pasta = (pasta or "").strip().strip('"')
    if not pasta:
        return redirect_msg("/config", "Informe a pasta do pendrive ou do HD externo (por exemplo E:\\Backups).", "danger")
    if not pasta_deste_computador(pasta):
        return redirect_msg(
            "/config", "Escreva a pasta começando pela letra do disco (por exemplo E:\\Backups). Esta cópia é só para um pendrive, HD externo ou outro disco deste computador — "
            "pastas de rede não são aceitas, nem uma letra que aponta para a rede.", "danger")
    destino = Path(pasta)
    if not destino.is_dir():
        return redirect_msg(
            "/config", f"Não encontrei a pasta {pasta}. Confira se o pendrive está conectado e se a letra do disco e o nome da pasta estão certos.", "danger")
    if {DATA_DIR.resolve(), BASE_DIR.resolve()} & {destino.resolve(), *destino.resolve().parents}:
        return redirect_msg("/config", "Escolha uma pasta fora da pasta do sistema: uma cópia dentro dela não protege contra perder o computador.", "danger")
    try:
        copiado = copiar_para_pasta(destino)
    except (OSError, sqlite3.Error) as erro:
        logger.error("[ATIVIDADE] Cópia do backup para %s falhou (%s): %s", pasta, type(erro).__name__, erro)
        return redirect_msg(
            "/config",
            f"Não foi possível copiar o backup para {pasta} (o pendrive está cheio, protegido ou foi retirado?). "
            f"Nada foi alterado nos seus dados. Detalhe técnico, para quem cuida do sistema: {erro}", "danger")
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    conn = get_connection()
    for chave, valor in ((CHAVE_PASTA_DA_COPIA, str(pasta)), (CHAVE_DATA_DA_COPIA, agora)):
        conn.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (chave, valor))
    if not mesma_unidade_do_sistema(destino):          # no mesmo disco do sistema não protege: o aviso dos 30 dias continua
        marcar_copia_externa(conn)
    conn.commit()
    conn.close()
    extras = copiar_extras_para_pasta(destino)          # o programa (ZIP) e o roteiro COMO RECUPERAR.txt: com o backup, dá para recuperar tudo sozinho
    complemento = f" Também foram colocados na pasta: {', '.join(extras)}." if extras else ""
    logger.warning("[ATIVIDADE] Backup copiado para %s por %s.%s", copiado, getattr(request.state, "usuario", None), f" Também copiados: {', '.join(extras)}." if extras else "")
    if mesma_unidade_do_sistema(destino):
        return redirect_msg(
            "/config",
            f"Backup copiado para {copiado}, mas essa pasta está no mesmo disco do sistema: se este computador for perdido, a cópia vai junto. "
            f"Para proteger de verdade, use um pendrive ou HD externo.{complemento}", "warning")
    return redirect_msg("/config", f"Backup copiado e conferido em {copiado}.{complemento}")


def _marcar_copia_externa():
    """Quem baixou um backup leva a cópia para fora (o aviso do Dashboard pede pendrive ou Google Drive): conta como cópia externa. Nunca atrapalha o download."""
    try:
        conn = get_connection()
        try:
            marcar_copia_externa(conn)
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as erro:
        logger.error("[ATIVIDADE] Não foi possível anotar a data da cópia baixada (%s): %s", type(erro).__name__, erro)


@router.get("/pecas", response_class=HTMLResponse)
def guia_de_pecas(request: Request):
    """O Guia de peças (IDE-04 da análise do frontend de 16/11/2026): cada botão, etiqueta, aviso, cartão, campo e tabela do sistema desenhado uma vez do jeito certo, com o CSS de verdade
    (o mesmo style.css, nos dois temas), para servir de régua a quem cria ou mexe numa tela. Link dentro de Configurações (não um item do menu), como a Atividade do sistema. Só mostra:
    nenhum botão da tela faz nada e ela não lê nem grava dado nenhum."""
    from app.main import templates
    return templates.TemplateResponse(request, "config_pecas.html", base_ctx(request, "config"))


@router.get("/backups/{nome}/baixar")
def baixar_backup(nome: str, request: Request = None):
    caminho = BACKUP_DIR / Path(nome).name
    if caminho.parent.resolve() != BACKUP_DIR.resolve() or caminho.suffix != ".db" or not caminho.is_file():
        return redirect_msg("/config", "Arquivo de backup não encontrado.", "danger")
    try:
        resposta = _baixar_sem_senhas(caminho)
    except (OSError, sqlite3.Error) as erro:
        logger.error("[ATIVIDADE] Download do backup %s falhou (%s): %s", caminho.name, type(erro).__name__, erro)
        return redirect_msg("/config", f"Não foi possível baixar este backup. Escolha outro da lista ou gere um novo. Detalhe técnico, para quem cuida do sistema: {erro}", "danger")
    logger.warning("[ATIVIDADE] Backup baixado por %s: %s.", _usuario(request), caminho.name)
    _marcar_copia_externa()
    return resposta


def _importacao_recusada(request, motivo, mensagem):
    """Uma importação que não foi adiante (o banco atual não foi tocado): fica no registro de atividade com o motivo, e a pessoa vê a mensagem."""
    logger.warning("[ATIVIDADE] Importação de backup recusada por %s: %s.", _usuario(request), motivo)
    return redirect_msg("/config", mensagem, "danger")


_arquivo_integro = arquivo_integro  # (nome antigo, mantido: a conferência vive em app/backup.py e vale para backups criados e importados)

ERROS_DO_WINDOWS_ARQUIVO_EM_USO = (5, 32, 33)       # acesso negado, arquivo em uso por outro processo, trecho do arquivo bloqueado
ERROS_DO_WINDOWS_DISCO_CHEIO = (39, 112)
FRASE_SEM_ESPACO = "O computador está sem espaço. Libere espaço (apague arquivos que não usa e esvazie a Lixeira) e tente de novo."
FRASE_NADA_IMPORTADO = "Nada foi importado e os seus dados atuais continuam como estavam."


def _sem_espaco(erro):
    return getattr(erro, "errno", None) == errno.ENOSPC or getattr(erro, "winerror", None) in ERROS_DO_WINDOWS_DISCO_CHEIO


def _em_uso_por_outro_programa(erro):
    return isinstance(erro, PermissionError) or getattr(erro, "winerror", None) in ERROS_DO_WINDOWS_ARQUIVO_EM_USO


def _detalhe_do_erro(erro):
    """O erro do Windows por inteiro, para o registro da Atividade (a tela só mostra a frase da causa)."""
    return f"{type(erro).__name__}, errno={getattr(erro, 'errno', None)}, winerror={getattr(erro, 'winerror', None)}: {erro}"


def _mensagem_de_erro_de_arquivo(erro, o_que):
    """A frase da tela para um erro de arquivo durante a importação, pela CAUSA: falta de espaço ou arquivo em uso por outro programa (antes uma frase só culpava "outros computadores"
    por qualquer falha, e a causa real não ia para o registro)."""
    if _sem_espaco(erro):
        return f"{FRASE_SEM_ESPACO} {FRASE_NADA_IMPORTADO}"
    if _em_uso_por_outro_programa(erro):
        return ("Outro programa está usando o arquivo do banco neste momento (um antivírus, um programa de cópia de segurança ou um visualizador de banco de dados). "
                f"Feche-o, espere alguns segundos e tente de novo; se continuar, reinicie o computador. {FRASE_NADA_IMPORTADO}")
    return f"Não foi possível {o_que}. {FRASE_NADA_IMPORTADO} Se continuar, avise quem cuida do sistema (o detalhe está em Configurações, Atividade)."


def _apagar_sobra_da_importacao(caminho):
    for sufixo in ("", "-journal", "-wal", "-shm"):
        try:
            Path(str(caminho) + sufixo).unlink(missing_ok=True)
        except OSError:
            pass


def _levar_o_diario_para_o_banco():
    """Antes de trocar o arquivo do banco: passa tudo o que está no diário de gravações (-wal) para o arquivo principal e esvazia o diário, para que nenhuma gravação
    fique só no diário. True se deu certo; False se alguém está usando o banco e o diário não pôde ser esvaziado (a importação então não segue)."""
    for _ in range(8):
        try:
            conn = sqlite3.connect(DB_PATH, timeout=2)
            try:
                ocupado = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
            finally:
                conn.close()
            if not ocupado:
                return True
        except sqlite3.Error:
            pass
        time.sleep(0.3)
    return False


class AcessosMudaram(Exception):
    """Outro programa (Redefinir Senha.bat) mudou os usuários do banco no meio da importação: a troca desfaria essa mudança."""


def _trocar_o_arquivo_do_banco(novo, destino, tentativas=5, espera=0.5, acessos=None):
    """A troca em si: `novo` (já inteiro, gravado no disco, na mesma pasta de `destino`) passa a ser o banco. É uma troca de nome atômica: quem olha vê o banco
    antigo inteiro ou o novo inteiro, nunca um arquivo pela metade (mesmo que o computador desligue neste instante). No Windows a troca falha se OUTRO programa estiver com o
    arquivo aberto (um antivírus costuma soltar em poucos segundos): tenta de novo algumas vezes antes de desistir.
    `acessos`: os usuários que o arquivo novo leva; se os do banco já não são esses, levanta AcessosMudaram e nada é trocado."""
    for tentativa in range(tentativas):
        try:
            with leituras_paradas():
                if acessos is not None and ler_acessos_do_banco(destino) != acessos:
                    raise AcessosMudaram
                os.replace(novo, destino)
                for sufixo in ("-wal", "-shm"):      # sobras do banco anterior (o diário dele já estava vazio), antes de alguém abrir o novo
                    try:
                        Path(str(destino) + sufixo).unlink(missing_ok=True)
                    except OSError:
                        pass
            return
        except OSError as erro:
            if tentativa == tentativas - 1 or not _em_uso_por_outro_programa(erro):
                raise
            time.sleep(espera)


def _recusa_do_selo(request, situacao):
    """A resposta para um backup cujo selo de conferência não bate (app/backup.py): alterado depois de criado, ou com alguma tabela que não pode ser lida por inteiro."""
    if situacao == "ilegivel":
        return _importacao_recusada(
            request, "alguma tabela do backup não pode ser lida por inteiro (ilegivel)",
            "O arquivo escolhido foi alterado ou está danificado por dentro: uma parte dele não pode ser lida. "
            f"{FRASE_NADA_IMPORTADO} Use outro backup (a lista de Configurações mostra os que o sistema fez) ou gere um novo no computador de origem.",
        )
    return _importacao_recusada(
        request, f"o selo de conferência do backup não bate ({situacao})",
        "O arquivo escolhido foi alterado ou está danificado por dentro: o selo de conferência que o próprio sistema gravou nele não bate com o conteúdo. "
        f"{FRASE_NADA_IMPORTADO} Use outro backup (a lista de Configurações mostra os que o sistema fez) ou gere um novo no computador de origem.",
    )


def _trocar_pelo_arquivo_importado(caminho_tmp, request, acessos):
    """O arquivo novo é escrito AO LADO do banco (mesma pasta) e só então trocado por cima: o banco ao vivo nunca é esvaziado e reescrito no lugar, então uma queda de energia no meio
    deixa o banco antigo inteiro ou o novo inteiro (antes o arquivo era copiado por cima e podia ficar pela metade). Devolve a resposta de recusa, ou None se a troca foi feita."""
    novo = DB_PATH.with_name(DB_PATH.name + ".novo")
    try:
        shutil.copyfile(caminho_tmp, novo)
        gravar_no_disco(novo)
        _trocar_o_arquivo_do_banco(novo, DB_PATH, acessos=acessos)
    except AcessosMudaram:
        return _importacao_recusada(
            request, "uma senha ou um usuário mudou durante a importação",
            f"Uma senha foi trocada neste computador enquanto o backup era importado. {FRASE_NADA_IMPORTADO} Tente de novo.",
        )
    except OSError as erro:
        return _importacao_recusada(
            request, f"não foi possível substituir o arquivo do banco ({_detalhe_do_erro(erro)})",
            _mensagem_de_erro_de_arquivo(erro, "substituir o banco agora"),
        )
    finally:
        try:
            novo.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def _substituir_o_banco(caminho_tmp, request, acessos):
    """Do fim das gravações até a troca (ver gravacoes_paradas): fecha o que estava sendo gravado, atualiza os usuários do arquivo se algum mudou desde `acessos` (os que ele já leva),
    guarda a cópia de segurança e troca. Devolve a resposta de recusa, ou None se a troca foi feita."""
    if not DB_PATH.exists():
        return _trocar_pelo_arquivo_importado(caminho_tmp, request, None)
    with gravacoes_paradas():
        if not _levar_o_diario_para_o_banco():
            return _importacao_recusada(
                request, "o banco atual está em uso e as últimas gravações não puderam ser fechadas no arquivo",
                "Não foi possível preparar a troca agora: tem alguém gravando no sistema. Nada foi importado e os seus dados atuais continuam como estavam. "
                "Tente de novo daqui a instantes.",
            )
        try:
            agora = ler_acessos_do_banco(DB_PATH)
            if agora is not None and agora != acessos:          # uma senha trocada, um login ou um "sair" enquanto o arquivo era conferido
                levar_acessos_para_o_arquivo(caminho_tmp, agora)
            criar_backup(prefixo="pre_importacao")
        except (OSError, sqlite3.Error):
            logger.exception("Importação recusada: não foi possível guardar a cópia de segurança do banco atual")
            return _importacao_recusada(
                request, "não foi possível guardar a cópia de segurança do banco atual",
                "Não foi possível guardar a cópia de segurança dos dados atuais (o disco está cheio?). "
                "Nada foi importado e os seus dados atuais continuam como estavam.",
            )
        return _trocar_pelo_arquivo_importado(caminho_tmp, request, agora)


_uma_importacao_por_vez = threading.Lock()


@router.post("/importar")
def importar_banco(arquivo: UploadFile = File(...), confirmar: str = Form(""), request: Request = None):
    """Uma importação por vez, fora da fila dos outros pedidos (um `def` comum): as telas continuam abrindo enquanto o arquivo é conferido."""
    if not confirmar.strip():
        return redirect_msg("/config", "Marque a confirmação para importar um backup.", "danger")
    if not _uma_importacao_por_vez.acquire(blocking=False):
        return _importacao_recusada(request, "já havia outra importação em andamento",
                                    "Outra importação de backup está em andamento. Este arquivo não foi importado. Espere a outra terminar e confira os dados antes de tentar de novo.")
    try:
        return _importar(arquivo, request)
    finally:
        _uma_importacao_por_vez.release()


def _importar(arquivo, request):
    """Substitui o banco de dados atual por um arquivo importado (ex.: exportado
    de outro computador) — ação irreversível, por isso: exige a confirmação
    explícita, valida que o arquivo é realmente um banco do Sistema de Locação antes de tocar em qualquer coisa, confere se o arquivo não está danificado
    (PRAGMA integrity_check), leva o arquivo ao esquema desta versão do sistema (um backup antigo não
    precisa de reinício para funcionar) e faz um backup de segurança do estado atual logo antes de
    substituir. Tudo isso acontece ANTES da troca: se qualquer etapa falhar, o banco atual continua
    exatamente como estava."""
    tamanho = arquivo.file.seek(0, os.SEEK_END)          # medido sem ler: o arquivo nunca vai inteiro para a memória
    arquivo.file.seek(0)
    if tamanho > LIMITE_IMPORTACAO_BYTES:
        return _importacao_recusada(request, f"arquivo grande demais ({tamanho} bytes)", "Arquivo grande demais para ser um backup deste sistema.")
    comeco = arquivo.file.read(100)
    arquivo.file.seek(0)
    if len(comeco) < 100 or not comeco.startswith(b"SQLite format 3\x00"):
        return _importacao_recusada(request, "o arquivo não é um banco SQLite", "O arquivo escolhido não é um backup deste sistema. Escolha um arquivo .db feito pelo próprio sistema.")

    caminho_tmp = Path(tempfile.gettempdir()) / f"locacao_importacao_{uuid.uuid4().hex}.db"
    try:
        with caminho_tmp.open("wb") as copia:
            shutil.copyfileobj(arquivo.file, copia)
    except OSError as erro:
        _apagar_sobra_da_importacao(caminho_tmp)          # a cópia pela metade não fica na pasta temporária (justo quando o disco está cheio)
        return _importacao_recusada(request, f"não foi possível gravar a cópia temporária do arquivo ({_detalhe_do_erro(erro)})",
                                    _mensagem_de_erro_de_arquivo(erro, "preparar o arquivo escolhido"))

    try:
        try:
            conn_teste = sqlite3.connect(caminho_tmp)
            try:
                tabelas = {r[0] for r in conn_teste.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            finally:
                conn_teste.close()
        except sqlite3.Error:
            return _importacao_recusada(request, "o arquivo não abriu como banco SQLite", "O arquivo escolhido não é um backup deste sistema. Escolha um arquivo .db feito pelo próprio sistema.")
        faltando = [t for t in TABELAS_ESPERADAS if t not in tabelas]
        if faltando:
            return _importacao_recusada(
                request, f"faltam as tabelas {', '.join(faltando)}",
                f"O arquivo não parece ser um banco de dados do Sistema de Locação "
                f"(faltam as tabelas: {', '.join(faltando)}).",
            )
        de_fora = objetos_de_fora_do_esquema(caminho_tmp)
        if de_fora:
            return _importacao_recusada(
                request, f"o arquivo tem partes que não são do sistema ({', '.join(de_fora[:5])})",
                f"O arquivo escolhido tem partes que o sistema não reconhece ({', '.join(de_fora[:3])}). "
                "Por segurança, não foi importado e os seus dados atuais continuam como estavam. Use um backup que o próprio sistema gerou.",
            )

        if not _arquivo_integro(caminho_tmp):
            return _importacao_recusada(
                request, "o arquivo está danificado (falhou na verificação de integridade)",
                "O arquivo escolhido está danificado (não passou na verificação de integridade) e não foi "
                "importado. Os seus dados atuais continuam como estavam. Gere outro backup no computador de "
                "origem e tente de novo.",
            )

        # o selo de conferência (app/backup.py): o backup criado por esta versão traz, dentro dele, o resumo do conteúdo; se o arquivo foi alterado depois, ou alguma tabela não pode ser
        # lida por inteiro, não entra. Backup de uma versão antiga não tem selo: entra, só com a estrutura conferida, e a tela avisa.
        situacao_do_selo, _detalhe_do_selo = conferir_selo(caminho_tmp, recusar_binario=True)
        if situacao_do_selo in ("nao_confere", "ilegivel"):
            return _recusa_do_selo(request, situacao_do_selo)

        # prepara o arquivo importado para esta versão do sistema ANTES de trocar: um backup antigo ganha as
        # colunas e tabelas novas na hora (sem depender de reiniciar), e se isso falhar o banco atual não foi tocado.
        # Os usuários, as senhas e as sessões de HOJE passam para o arquivo importado: um backup antigo (ou de outro
        # computador) não recria usuários com senhas novas nem desconecta quem está usando. Também ficam os de hoje os
        # valores deste computador (CONFIG_DESTE_COMPUTADOR em app/database.py): o arquivo não esconde a Atividade.
        try:
            acessos = ler_acessos_do_banco(DB_PATH)
            atualizar_esquema_do_arquivo(caminho_tmp, acessos=acessos)
        except Exception:
            logger.exception("Importação recusada: não foi possível atualizar o esquema do arquivo escolhido")
            return _importacao_recusada(
                request, "não foi possível preparar o arquivo para esta versão do sistema",
                "Não foi possível preparar o arquivo escolhido para esta versão do sistema. Nada foi importado "
                "e os seus dados atuais continuam como estavam.",
            )

        recusa = _substituir_o_banco(caminho_tmp, request, acessos)
        if recusa is not None:
            return recusa
    finally:
        for sufixo in ("", "-journal", "-wal", "-shm"):
            Path(str(caminho_tmp) + sufixo).unlink(missing_ok=True)

    logger.warning(
        "[ATIVIDADE] Banco de dados SUBSTITUÍDO por um arquivo importado por %s: %.80r (%d bytes). A cópia de segurança do banco anterior foi guardada antes da troca.",
        _usuario(request), arquivo.filename, tamanho)
    if situacao_do_selo == "sem_selo":
        return redirect_msg(
            "/config",
            "Backup importado. Atenção: ele é de uma versão antiga e não tem o selo de conferência, então só a estrutura dele pôde ser conferida (os backups novos já trazem o selo). "
            "Feche o sistema (a janela preta) e abra de novo agora, para garantir que os dados novos sejam carregados corretamente.",
            "warning",
        )
    return redirect_msg(
        "/config",
        "Backup importado com sucesso! Feche o sistema (a janela preta) e abra de novo agora, "
        "para garantir que os dados novos sejam carregados corretamente.",
    )
