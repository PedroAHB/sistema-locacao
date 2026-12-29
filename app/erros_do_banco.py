"""Erros do arquivo do banco que a pessoa consegue resolver — traduzidos em frases simples (achado DUR-06 do teste de durabilidade de 16/10/2026).

Antes, disco cheio, arquivo preso por outro programa, pasta só de leitura e banco danificado viravam todos a mesma página "Algo deu errado", sem
dizer a causa nem o que fazer. Aqui cada causa tem a sua frase. O detalhe técnico (a mensagem em inglês do SQLite) vai só para o registro.
"""
import sqlite3
import threading
import time
from collections import namedtuple

# titulo e texto: a página (pedido de tela); curto: o aviso que volta para a tela de origem (pedido que grava, ou seja, um formulário)
Problema = namedtuple("Problema", "chave status titulo texto curto")

_DISCO_CHEIO = Problema(
    "disco_cheio", 507, "O computador está sem espaço",
    "O disco do computador onde o sistema guarda os dados está cheio, por isso o sistema não consegue gravar. O que você acabou de fazer não foi "
    "gravado; o que já estava gravado continua lá. Libere espaço (apague arquivos que não usa mais, esvazie a Lixeira ou passe fotos e vídeos para um "
    "pendrive) e tente de novo.",
    "O disco do computador está cheio e o sistema não conseguiu gravar. Nada foi gravado. Libere espaço no computador (apague arquivos que "
    "não usa, esvazie a Lixeira) e tente de novo.")

_OCUPADO = Problema(
    "ocupado", 503, "O sistema está ocupado",
    "O arquivo do banco de dados está em uso por outro programa neste instante (uma cópia de segurança, o antivírus ou outra janela do sistema). "
    "Espere alguns segundos e tente de novo. Se continuar, reinicie o computador e avise quem cuida do sistema.",
    "O banco de dados está em uso por outro programa neste instante. Nada foi gravado. Espere alguns segundos e tente de novo.")

_IMPORTANDO = Problema(
    "importando", 503, "Um backup está sendo importado",
    "Um backup está sendo importado neste momento e os dados do sistema vão ser trocados. O que você acabou de fazer não foi gravado. Espere a importação "
    "terminar, abra a tela de novo e confira os dados antes de tentar outra vez.",
    "Um backup está sendo importado neste momento e os dados do sistema vão ser trocados. Nada foi gravado. Espere a importação terminar, abra a tela de novo e "
    "confira os dados antes de tentar outra vez.")

_INACESSIVEL = Problema(
    "inacessivel", 503, "O sistema não consegue usar o banco de dados",
    "O arquivo do banco de dados não pôde ser aberto nem gravado. Pode estar bloqueado por outro programa (antivírus, cópia de segurança, "
    "Histórico de Arquivos), numa pasta que só deixa ler, ou o disco ou pendrive onde ele fica falhou. O que você acabou de fazer não foi gravado. "
    "Tente de novo daqui a pouco; se continuar, avise quem cuida do sistema (as cópias de segurança estão na pasta data\\backups).",
    "O sistema não conseguiu usar o arquivo do banco de dados (bloqueado por outro programa, pasta só de leitura ou disco com falha). "
    "Nada foi gravado. Tente de novo daqui a pouco; se continuar, avise quem cuida do sistema.")

_DANIFICADO = Problema(
    "danificado", 500, "O banco de dados está danificado",
    "O sistema encontrou um problema no arquivo do banco de dados. Pare de usar o sistema e avise quem cuida dele agora: as cópias de segurança "
    "estão na pasta data\\backups e o passo a passo para voltar a uma delas está no README (seção 6, \"Como restaurar um backup\"). "
    "Não apague nada da pasta data.",
    "O banco de dados está danificado. Pare de usar o sistema e avise quem cuida dele agora: há cópias de segurança na pasta data\\backups.")

# trecho da mensagem do SQLite (em minúsculas) → problema; a ordem importa: o mais grave primeiro
_PELA_MENSAGEM = (
    (("malformed", "not a database", "file is encrypted"), _DANIFICADO),
    (("database or disk is full", "disk is full"), _DISCO_CHEIO),
    (("importacao de backup",), _IMPORTANDO),
    (("is locked", "database is busy", "busy"), _OCUPADO),
    (("unable to open database file", "readonly database", "read-only", "disk i/o error", "cannot open"), _INACESSIVEL),
)


def classificar(erro):
    """O Problema que explica o erro do SQLite à pessoa, ou None quando o erro não é de arquivo/disco (aí vale a página de erro de sempre)."""
    if not isinstance(erro, sqlite3.DatabaseError) or isinstance(erro, (sqlite3.IntegrityError, sqlite3.ProgrammingError)):
        return None
    texto = str(erro).lower()
    for trechos, problema in _PELA_MENSAGEM:
        if any(t in texto for t in trechos):
            return problema
    return None


# a mesma causa se repete a cada clique; na tela Atividade ela aparece uma vez a cada 10 minutos (o registro técnico sai sempre, no app.log)
_INTERVALO_DO_AVISO = 600
_ultimo_aviso = {}
_trava = threading.Lock()


def deve_avisar_na_atividade(problema, agora=None):
    """True na primeira vez de cada causa e depois uma vez a cada 10 minutos."""
    agora = time.monotonic() if agora is None else agora
    with _trava:
        anterior = _ultimo_aviso.get(problema.chave)
        if anterior is not None and agora - anterior < _INTERVALO_DO_AVISO:
            return False
        _ultimo_aviso[problema.chave] = agora
        return True
