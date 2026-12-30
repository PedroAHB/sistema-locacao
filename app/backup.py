"""Backup automático do banco de dados — sempre local (copia para data/backups/,
neste mesmo computador/HD; nunca envia nada pela rede ou para nuvem, por decisão
da empresa). Roda sozinho: uma cópia sempre que o sistema é aberto (se a última
já não for recente) e outra periodicamente enquanto ele fica em uso. Cada cópia é
conferida (PRAGMA integrity_check) logo depois de criada, e uma falha nunca derruba
o sistema nem para a rotina: é registrada na Atividade e tentada de novo."""
import contextlib
import ctypes
import functools
import hashlib
import itertools
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from app.database import DB_PATH, DATA_DIR, SCHEMA_PATH, get_connection, gravar_config, otimizar_banco
from app.relogio import TOLERANCIA_DO_RELOGIO_MINUTOS      # backup com data até 10 minutos à frente do relógio ainda é "de agora" (a mesma tolerância do login e da faixa de aviso)
from app.versao import versao_do_sistema

logger = logging.getLogger("locacao")

BASE_DIR = Path(__file__).resolve().parent.parent      # a pasta do sistema (onde ficam app, Ferramentas, run.py...)

BACKUP_DIR = DATA_DIR / "backups"
INTERVALO_PERIODICO_HORAS = 2      # (era 4; o achado REC-04 da avaliação de recuperação de desastre de 21/10/2026: criar um backup leva 0,03 s e ocupa 8 MB) e mais um ao fechar o sistema
CHAVE_DO_SELO = "selo_do_backup"      # a linha da tabela config, DENTRO de cada backup, com o resumo de todo o conteúdo (ver selar_backup)
LIMITE_DO_SELO_AO_FECHAR_BYTES = 150 * 1024 * 1024      # ao fechar o Windows dá uns 5 segundos: um banco maior que isto faz o backup do fechamento sem o selo (ler tudo levaria tempo demais)
NOME_DO_ROTEIRO = "COMO RECUPERAR.txt"      # o roteiro para o dono recuperar sozinho: fica na pasta do sistema e vai junto com o backup para o pendrive
MANTER_DIAS = 30
MANTER_MINIMO = 5  # nunca apaga os N backups mais recentes, mesmo que "velhos" pela data
COPIAS_MANUAIS = ("manual", "exportacao", "pendrive")      # o começo do nome das cópias feitas pelos botões de Configurações
MANTER_MANUAIS = 30  # destas ficam só as mais novas: clicar sem parar enchia o disco. As automáticas não entram nesta conta
SEGUNDOS_PARA_REAPROVEITAR = 60  # outro clique dentro deste tempo, sem nada novo no banco, devolve a cópia que acabou de ser feita
ESPERA_NOVA_TENTATIVA_MINUTOS = 15  # depois de uma falha, tenta de novo neste intervalo...
TENTATIVAS_APOS_FALHA = 3  # ...até este número de vezes; depois volta ao ritmo normal (INTERVALO_PERIODICO_HORAS)
AVISAR_BACKUP_VELHO_HORAS = 12  # o Dashboard avisa em vermelho quando o último backup é mais velho que isto
SUFIXO_PARCIAL = ".parcial"  # o backup é escrito com este final e só ganha o nome de backup (.db) depois de conferido: uma queda no meio nunca deixa um .db pela metade
PASTA_DOS_INCOMPLETOS = "incompletos"  # backups que uma queda deixou pela metade (de versões antigas ou parciais) vão para cá, fora da lista
TABELAS_DO_SISTEMA = ("clientes", "locacoes", "equipamentos")  # um arquivo sem elas é um banco vazio, não um backup (um banco vazio passa no integrity_check)
MAXIMO_APAGADOS_POR_RODADA = 25  # a poda nunca apaga mais que isto de uma vez: se algo estiver errado, o estrago tem limite


# programas que copiam sozinhos o que está dentro da sua pasta: início do nome da pasta (em minúsculas) → como a pessoa chama o programa
_PASTAS_QUE_SINCRONIZAM = (
    ("onedrive", "OneDrive"), ("dropbox", "Dropbox"), ("google drive", "Google Drive"), ("googledrive", "Google Drive"), ("icloud", "iCloud"),
    ("nextcloud", "Nextcloud"), ("owncloud", "ownCloud"), ("pcloud", "pCloud"), ("megasync", "MEGA"),
)


class BackupDanificado(sqlite3.DatabaseError):
    """A cópia foi criada, mas não passou na conferência de integridade: ela é apagada (um backup ruim nunca fica na lista
    como se fosse bom). Subclasse de sqlite3.DatabaseError para entrar em todo `except sqlite3.Error` que já existe."""


def arquivo_integro(caminho):
    """True se o SQLite confirma que o arquivo está inteiro (PRAGMA integrity_check devolve só "ok").
    Um arquivo que nem chega a abrir para a verificação também conta como danificado."""
    try:
        conn = sqlite3.connect(caminho)
        try:
            resultado = [linha[0] for linha in conn.execute("PRAGMA integrity_check").fetchall()]
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return resultado == ["ok"]


def _sql_sem_espacos_a_mais(sql):
    return " ".join((sql or "").split())


@functools.cache
def _gatilhos_e_visoes_do_sistema():
    """{(tipo, nome): texto} dos gatilhos e das visões que o próprio esquema do sistema (app/schema.sql) cria num banco novo."""
    conn = sqlite3.connect(":memory:")
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        return {(tipo, nome): _sql_sem_espacos_a_mais(sql)
                for tipo, nome, sql in conn.execute("SELECT type, name, sql FROM sqlite_master WHERE type IN ('trigger', 'view')")}
    finally:
        conn.close()


def _ligacoes_automaticas(conn):
    """{(tabela, coluna, tabela ligada, coluna ligada, ao mudar, ao apagar)} das ligações entre tabelas que mudam ou apagam linhas sozinhas (ON UPDATE / ON DELETE)."""
    return {(tabela.lower(), de.lower(), para.lower(), str(coluna).lower(), ao_mudar, ao_apagar)
            for tabela, de, para, coluna, ao_mudar, ao_apagar in conn.execute(
                """SELECT m.name, f."from", f."table", f."to", f.on_update, f.on_delete FROM sqlite_master m, pragma_foreign_key_list(m.name) f
                   WHERE m.type = 'table' AND (f.on_update != 'NO ACTION' OR f.on_delete != 'NO ACTION')""")}


@functools.cache
def _ligacoes_automaticas_do_sistema():
    conn = sqlite3.connect(":memory:")
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        return _ligacoes_automaticas(conn)
    finally:
        conn.close()


def objetos_de_fora_do_esquema(caminho):
    """O que o arquivo `caminho` tem que NÃO é do sistema e poderia mexer sozinho nos dados: gatilhos e visões (de um nome que o sistema não tem, ou de um nome dele mas com outro
    conteúdo), tabelas com regras automáticas que as do sistema não têm e qualquer parte de tipo desconhecido (o SQLite roda um gatilho cujo tipo está escrito "TRIGGER").
    Lista vazia = tudo certo. Um gatilho é um "programinha" que o banco roda sozinho quando um dado entra ou muda; num backup de outra origem, um gatilho
    escondido poderia mexer nos valores depois da importação. A visão do caixa (v_fluxo_caixa) o sistema apaga e refaz a cada abertura, então o conteúdo dela
    não importa. Uma tabela a mais, sem regra automática, não impede (a ferramenta de limpeza cria uma). Cada item sai escrito para a pessoa ler (ex.: "gatilho trg_x")."""
    do_sistema = _gatilhos_e_visoes_do_sistema()
    conn = sqlite3.connect(caminho)
    conn.text_factory = lambda texto: texto.decode("utf-8", "replace")       # um nome ilegível também tem de aparecer na lista
    try:
        achados = []
        tabelas_com_outra_ligacao = {ligacao[0] for ligacao in _ligacoes_automaticas(conn) - _ligacoes_automaticas_do_sistema()}
        for tipo, nome, sql in conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name"):
            rotulo = {"trigger": "gatilho ", "view": "visão ", "table": "tabela "}.get(tipo, "parte desconhecida ") + str(nome)[:40]
            if tipo == "index":
                continue
            if tipo == "table":
                texto = _sql_sem_espacos_a_mais(sql).lower()
                # nenhuma versão do sistema usou tabela virtual nem ON CONFLICT dentro de uma tabela (que apaga o registro repetido sem avisar)
                if str(nome).lower() in tabelas_com_outra_ligacao or not texto.startswith("create table ") or "conflict" in texto:
                    achados.append(rotulo + " (com regras que não são do sistema)")
            elif (tipo, nome) not in do_sistema:
                achados.append(rotulo)
            elif tipo == "trigger" and _sql_sem_espacos_a_mais(sql) != do_sistema[(tipo, nome)]:
                achados.append(rotulo + " (com outro conteúdo)")
        return achados
    finally:
        conn.close()


def _resumo_do_conteudo(conn, recusar_binario=False):
    """(sha256, nº de linhas) de TODO o conteúdo do banco: cada tabela inteira, na ordem da chave, menos a linha do próprio selo. Lê tudo: um texto que o SQLite não consegue
    decodificar (um byte estragado dentro de um nome, de um CPF...) levanta sqlite3.Error aqui, e é por isso que o integrity_check sozinho não basta. Com
    `recusar_binario`, um dado binário também: o sistema só guarda texto e número, e as telas que esperam um texto dariam erro."""
    h = hashlib.sha256()
    linhas = 0
    for (tabela,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
        h.update(f"\x00{tabela}\x00".encode("utf-8"))
        nome = '"' + tabela.replace('"', '""') + '"'
        filtro = f" WHERE chave != '{CHAVE_DO_SELO}'" if tabela == "config" else ""
        try:
            cursor = conn.execute(f"SELECT * FROM {nome}{filtro} ORDER BY rowid")
        except sqlite3.OperationalError:       # tabela sem rowid
            cursor = conn.execute(f"SELECT * FROM {nome}{filtro} ORDER BY 1, 2")
        for linha in cursor:
            if recusar_binario and any(isinstance(valor, bytes) for valor in linha):
                raise sqlite3.DataError("dado binário no lugar de texto")
            h.update(repr(tuple(linha)).encode("utf-8"))
            linhas += 1
    return h.hexdigest(), linhas


def selar_backup(caminho):
    """Dá ao backup o SELO DE CONFERÊNCIA: lê todas as tabelas inteiras e grava, na tabela config DO PRÓPRIO BACKUP, o resumo (SHA-256) de tudo o que leu. O selo viaja junto com o arquivo
    (para o pendrive, para outro computador, para a tela Importar Backup) e permite perceber depois um byte trocado dentro dos dados, que o integrity_check do SQLite não vê (na avaliação de
    21/10/2026, 36% dos bytes trocados ao acaso passavam despercebidos: um CPF virou "XPF" e o backup foi importado "com sucesso"). De passagem tira o diário (-wal/-shm) da cópia: abrir um
    backup só para ler (pendrive protegido, outro programa) não cria arquivo nenhum ao lado dele. Devolve o selo; sqlite3.Error se algum texto não pode ser lido."""
    conn = sqlite3.connect(caminho)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        resumo, linhas = _resumo_do_conteudo(conn)
        selo = f"sha256:{resumo}:{linhas}"
        gravar_config(conn, CHAVE_DO_SELO, selo)
        conn.commit()
        return selo
    finally:
        conn.close()


def conferir_selo(caminho, recusar_binario=False):
    """(situação, detalhe) do selo de um arquivo de backup: "confere" (o conteúdo é o de quando o backup foi criado), "sem_selo" (backup de uma versão antiga, ou o do fechamento de um banco
    muito grande: dá para ler inteiro, mas não dá para saber se foi alterado), "nao_confere" (o arquivo foi alterado depois de criado) ou "ilegivel" (alguma tabela não pôde nem ser lida). Abre o arquivo só para ler e sem mexer nele.
    `recusar_binario` (só na tela Importar Backup, a porta de entrada): um dado binário também conta como "ilegivel". Nas cópias do próprio sistema não: uma cópia nunca pode faltar por isso."""
    try:
        conn = sqlite3.connect(f"file:{quote(Path(caminho).as_posix(), safe='/:')}?immutable=1", uri=True)
        try:
            guardado = conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_DO_SELO,)).fetchone()
            resumo, linhas = _resumo_do_conteudo(conn, recusar_binario)       # também sem selo: um arquivo que não se deixa ler inteiro, importado, faria falhar todos os backups seguintes
        finally:
            conn.close()
    except sqlite3.Error as erro:
        return "ilegivel", f"alguma tabela não pôde ser lida por inteiro ({type(erro).__name__})"       # a mensagem do SQLite traz o texto do dado ilegível: não se repassa
    if not guardado:
        return "sem_selo", ""
    if guardado[0] == f"sha256:{resumo}:{linhas}":
        return "confere", ""
    return "nao_confere", "o conteúdo do arquivo não é mais o de quando o backup foi criado"


def apagar_os_logins(conn):
    """Tira do arquivo aberto em `conn` os logins guardados: um backup restaurado não pode reabrir um login que já tinha sido encerrado (decisão do dono, 29/12/2026)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessoes'").fetchone():
        conn.execute("DELETE FROM sessoes")
        conn.commit()


def _nome_livre(prefixo, timestamp):
    """(nome, destino, parcial) de um backup novo. O nome só vai até o segundo: se outro backup do mesmo segundo já o usa, este ganha um número (antes da data, que continua no fim),
    para nunca ficar por cima dele. Criar o .parcial aqui reserva o nome para quem chegou primeiro."""
    for numero in itertools.count(1):
        nome = "_".join(parte for parte in ("locacao", prefixo, str(numero) if numero > 1 else None, timestamp) if parte) + ".db"
        destino, parcial = BACKUP_DIR / nome, BACKUP_DIR / (nome + SUFIXO_PARCIAL)
        try:
            parcial.touch(exist_ok=False)
        except FileExistsError:
            continue
        if not destino.exists():
            return nome, destino, parcial
        _apagar_copia(parcial)


def criar_backup(prefixo=None, com_selo=True):
    """Copia o banco de dados atual para data/backups/, com timestamp no nome.
    Mesma função usada pelo botão manual (Configurações) e pelas rotinas automáticas.
    Usa a API de backup do SQLite (não um shutil.copy2 do arquivo bruto) — necessário
    porque o banco roda em modo WAL, onde as escritas mais recentes podem estar só no
    arquivo -wal ao lado; uma cópia de arquivo simples poderia sair sem elas.
    Depois de criada, a cópia é conferida (integrity_check): se estiver danificada, é apagada e a
    função levanta BackupDanificado — nunca devolve o caminho de um backup que não presta.

    `prefixo`, quando informado, marca o motivo do backup no próprio nome do
    arquivo (ex.: "pre_importacao"), para diferenciar na lista de um backup
    periódico comum. Cada backup recebe o selo de conferência (selar_backup), que lê todas as
    tabelas inteiras: um texto ilegível descarta o backup, como um arquivo danificado. Os logins
    abertos não vão no backup (apagar_os_logins); no banco em uso eles continuam."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    # escrito no .parcial; só vira .db no fim, já conferido (uma queda no meio deixa só um .parcial, que a abertura separa)
    nome, destino, parcial = _nome_livre(prefixo, timestamp)
    origem_conn = sqlite3.connect(DB_PATH)
    try:
        destino_conn = sqlite3.connect(parcial)
        try:
            origem_conn.backup(destino_conn)
            apagar_os_logins(destino_conn)
            if not com_selo:       # o banco em uso guarda o selo do último backup importado ou restaurado: na cópia, ele diria que o backup foi alterado
                destino_conn.execute("DELETE FROM config WHERE chave=?", (CHAVE_DO_SELO,))
                destino_conn.commit()
        finally:
            destino_conn.close()
    except Exception:
        _apagar_copia(parcial)  # cópia pela metade (disco cheio, banco travado...) não fica na lista
        raise
    finally:
        origem_conn.close()
    if not arquivo_integro(parcial) or not _tem_as_tabelas_do_sistema(parcial):
        _apagar_copia(parcial)
        raise BackupDanificado(f"O backup {nome} não passou na conferência de integridade e foi descartado.")
    if com_selo:
        try:
            selar_backup(parcial)
        except sqlite3.Error as erro:
            _apagar_copia(parcial)
            raise BackupDanificado(f"O backup {nome} não passou na leitura completa das tabelas ({erro}) e foi descartado.") from erro
        if not arquivo_integro(parcial):
            _apagar_copia(parcial)
            raise BackupDanificado(f"O backup {nome} não passou na conferência de integridade depois de selado e foi descartado.")
    try:
        gravar_no_disco(parcial)
        os.replace(parcial, destino)   # a troca de nome é atômica: o .db existe inteiro ou não existe
    except OSError:
        _apagar_copia(parcial)
        raise
    _apagar_copia(parcial, e_o_arquivo=False)
    return destino


_TRAVA_DAS_COPIAS_MANUAIS = threading.Lock()       # uma por vez: dois cliques juntos não podem descartar um a cópia do outro


def _selo_guardado(caminho):
    conn = sqlite3.connect(f"file:{quote(Path(caminho).as_posix(), safe='/:')}?immutable=1", uri=True)
    try:
        return conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_DO_SELO,)).fetchone()
    finally:
        conn.close()


def criar_backup_manual(prefixo):
    """O backup de um clique (`prefixo` é um de COPIAS_MANUAIS), com limite para não encher o disco: se há menos de um minuto o mesmo botão fez uma cópia com o mesmo conteúdo (o selo é
    igual), a nova é descartada e vale aquela; e só as MANTER_MANUAIS mais novas ficam guardadas. A do pendrive é sempre nova: cada clique põe lá um arquivo a mais."""
    with _TRAVA_DAS_COPIAS_MANUAIS:
        nova = criar_backup(prefixo=prefixo)
        try:
            datas = {a: a.stat().st_mtime for tipo in COPIAS_MANUAIS for a in BACKUP_DIR.glob(f"locacao_{tipo}_*.db")}
            outras = sorted((a for a in datas if a != nova), key=datas.get, reverse=True)
            if prefixo != "pendrive":
                for outra in outras:
                    if outra.name.startswith(f"locacao_{prefixo}_") and 0 <= datas[nova] - datas[outra] < SEGUNDOS_PARA_REAPROVEITAR and _selo_guardado(outra) == _selo_guardado(nova):
                        _apagar_copia(nova)
                        return outra
            for velha in outras[MANTER_MANUAIS - 1:][-MAXIMO_APAGADOS_POR_RODADA:]:
                _apagar_copia(velha)
        except (OSError, sqlite3.Error):          # o backup já está feito: a arrumação das outras cópias não pode estragar o clique
            logger.exception("Não foi possível arrumar as cópias manuais antigas")
        return nova


@contextlib.contextmanager
def copia_sem_senhas(origem):
    """O arquivo que pode SAIR deste computador (baixado, ou copiado para o pendrive): uma cópia do backup `origem` sem as senhas embaralhadas e sem os logins abertos (decisão do dono,
    29/12/2026). O backup da pasta continua completo, para restaurar aqui mesmo. O VACUUM reescreve o arquivo: sem ele o texto apagado continuaria nas páginas livres. A cópia só recebe
    selo novo se o do original confere; um backup que não confere levanta BackupDanificado, em vez de sair como bom. Usar com `with`: a cópia é apagada no fim."""
    origem = Path(origem)
    situacao = conferir_selo(origem)[0]
    if situacao in ("nao_confere", "ilegivel"):
        raise BackupDanificado(f"O backup {origem.name} não passou na conferência ({situacao}).")
    copia = BACKUP_DIR / f"{origem.stem}_{uuid.uuid4().hex[:8]}{SUFIXO_PARCIAL}"      # .parcial: fora da lista, e separado na abertura se uma queda o deixar para trás
    try:
        de = sqlite3.connect(f"file:{quote(origem.as_posix(), safe='/:')}?immutable=1", uri=True)
        para = sqlite3.connect(copia)
        try:
            de.backup(para)
            para.execute("PRAGMA journal_mode=DELETE")
            if para.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='usuarios'").fetchone():
                para.execute("UPDATE usuarios SET senha_hash=''")
                para.commit()
            apagar_os_logins(para)
            para.execute("VACUUM")
        finally:
            para.close()
            de.close()
        if situacao == "confere":
            selar_backup(copia)
        if not arquivo_integro(copia):
            raise BackupDanificado(f"A cópia do backup {origem.name} não passou na conferência de integridade.")
        yield copia
    finally:
        _apagar_copia(copia)


def contas_sem_senha(caminho):
    """Os usuários ativos que ficaram sem senha num arquivo de backup: é uma cópia que saiu do computador (ver copia_sem_senhas). Só lê o arquivo."""
    conn = sqlite3.connect(f"file:{quote(Path(caminho).as_posix(), safe='/:')}?immutable=1", uri=True)
    try:
        return [linha[0] for linha in conn.execute("SELECT nome_usuario FROM usuarios WHERE senha_hash='' AND ativo=1 ORDER BY id")]
    except sqlite3.Error:          # backup antigo, de antes da tabela de usuários
        return []
    finally:
        conn.close()


def gravar_no_disco(caminho):
    """Força o arquivo já escrito a ir para o disco antes de ganhar o nome definitivo."""
    with open(caminho, "rb+") as f:
        f.flush()
        os.fsync(f.fileno())


def _tem_as_tabelas_do_sistema(caminho):
    """O arquivo tem as tabelas principais do sistema? Um banco vazio (o que sobra de um backup interrompido) passa na conferência de integridade, mas não é backup."""
    try:
        conn = sqlite3.connect(caminho)
        try:
            tabelas = {linha[0] for linha in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return all(t in tabelas for t in TABELAS_DO_SISTEMA)


def _apagar_copia(caminho, e_o_arquivo=True):
    for sufixo in (("",) if e_o_arquivo else ()) + ("-journal", "-wal", "-shm"):
        try:
            Path(str(caminho) + sufixo).unlink(missing_ok=True)
        except OSError:
            pass


def separar_backups_incompletos():
    """Na abertura do sistema: o que uma queda deixou pela metade na pasta de backups vai para backups/incompletos (não é apagado): arquivos .parcial e
    qualquer .db que tenha um diário (-journal) ao lado, sinal de gravação interrompida (um backup terminado nunca tem diário). Devolve os nomes separados."""
    sobra = DB_PATH.with_name(DB_PATH.name + ".novo")      # cópia do arquivo de uma importação que a queda interrompeu (o arquivo importado a pessoa ainda tem)
    if sobra.exists():
        try:
            sobra.unlink()
            logger.warning("[ATIVIDADE] Sobra de uma importação de backup interrompida removida da pasta data (%s).", sobra.name)
        except OSError:
            logger.exception("Não foi possível remover a sobra da importação %s", sobra.name)
    if not BACKUP_DIR.exists():
        return []
    suspeitos = [f for f in BACKUP_DIR.glob("*" + SUFIXO_PARCIAL)]
    suspeitos += [f for f in BACKUP_DIR.glob("*.db") if Path(str(f) + "-journal").exists()]
    separados = []
    destino = BACKUP_DIR / PASTA_DOS_INCOMPLETOS
    for arquivo in suspeitos:
        try:
            destino.mkdir(exist_ok=True)
            for sufixo in ("", "-journal", "-wal", "-shm"):
                origem = Path(str(arquivo) + sufixo)
                if origem.exists():
                    alvo = destino / origem.name
                    if alvo.exists():
                        alvo = destino / f"{int(time.time())}_{origem.name}"
                    shutil.move(str(origem), str(alvo))
            separados.append(arquivo.name)
        except OSError:
            logger.exception("Não foi possível separar o backup incompleto %s", arquivo.name)
    if separados:
        logger.warning("[ATIVIDADE] Backups que ficaram pela metade depois de uma interrupção foram separados na pasta backups\\%s (%d %s): %s.",
                       PASTA_DOS_INCOMPLETOS, len(separados), "arquivo" if len(separados) == 1 else "arquivos", ", ".join(separados[:5]))
    return separados


def ultimo_backup_que_abre():
    """O backup mais recente que abre e tem as tabelas do sistema (procura nos 15 mais novos), ou None. Serve para dizer à pessoa qual arquivo usar quando o
    banco principal estiver danificado e o sistema não abrir."""
    if not BACKUP_DIR.exists():
        return None
    for arquivo in sorted(BACKUP_DIR.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)[:15]:
        if arquivo_integro(arquivo) and _tem_as_tabelas_do_sistema(arquivo) and conferir_selo(arquivo)[0] not in ("nao_confere", "ilegivel"):
            return arquivo
    return None


def podar_backups():
    """Remove backups com mais de MANTER_DIAS dias, sempre preservando ao menos os
    MANTER_MINIMO mais recentes (mesmo que velhos) — evita a pasta crescer sem
    limite, sem correr o risco de ficar sem nenhum backup guardado."""
    if not BACKUP_DIR.exists():
        return
    arquivos = sorted(BACKUP_DIR.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    if len(arquivos) <= MANTER_MINIMO:
        return
    datas = [a.stat().st_mtime for a in arquivos]
    prazo = MANTER_DIAS * 86400
    # A idade de um backup NÃO é medida pelo relógio de agora (um relógio errado apagaria tudo de uma vez), e sim pelo backup mais novo do mesmo
    # "período". Dois backups seguidos com mais de MANTER_DIAS de diferença separam períodos (o computador ficou parado, ou o relógio pulou):
    # cada período guarda os seus últimos MANTER_DIAS dias, e o que veio antes de um pulo do relógio fica inteiro.
    referencia = datas[0]
    velhos = []
    for i, (arquivo, data) in enumerate(zip(arquivos, datas)):
        if i and datas[i - 1] - data > prazo:
            referencia = data
        if i >= MANTER_MINIMO and referencia - data > prazo:
            velhos.append(arquivo)
    apagados = 0
    for arquivo in reversed(velhos):           # os mais antigos primeiro
        if apagados >= MAXIMO_APAGADOS_POR_RODADA:
            break
        _apagar_copia(arquivo)
        apagados += 1
    if apagados >= 10:
        _registrar_limpeza_grande(apagados)


def _registrar_limpeza_grande(apagados):
    """Deixa na Atividade uma limpeza que apagou 10 backups ou mais de uma vez. Isso é normal depois de um fim de semana com o computador desligado (a limpeza mede a idade
    pelo backup mais novo, então tudo o que acabou de passar de 30 dias sai junto), por isso a linha só informa quantos foram. O pedido para conferir o relógio só aparece
    quando há motivo: backup com data do futuro (backups_com_data_do_futuro), a mesma conferência que acende o aviso amarelo do Dashboard (COR-06 da revisão geral de 10/11/2026)."""
    do_futuro = backups_com_data_do_futuro()
    if not do_futuro:
        logger.warning("[ATIVIDADE] Limpeza dos backups: %d backups com mais de %d dias apagados.", apagados, MANTER_DIAS)
        return
    logger.warning("[ATIVIDADE] A limpeza dos backups apagou %d backups com mais de %d dias e há %s com data do futuro: confira a data e a hora do computador.",
                   apagados, MANTER_DIAS, "1 backup" if do_futuro == 1 else f"{do_futuro} backups")


def backup_se_necessario(intervalo_minimo_horas=1):
    """Só cria um novo backup se o mais recente já existente tiver mais de
    `intervalo_minimo_horas` — evita empilhar backups repetidos quando o sistema
    é aberto e fechado várias vezes seguidas no mesmo dia."""
    if not DB_PATH.exists():
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    idade = idade_do_ultimo_backup()     # só conta backup com data possível: o de data do futuro (relógio errado) não segura o backup novo
    if idade is not None and idade < timedelta(hours=intervalo_minimo_horas):
        return
    criar_backup()
    podar_backups()


def servico_de_sincronizacao_da_pasta(pasta=None):
    """O nome do programa de nuvem (OneDrive, Dropbox, Google Drive...) dentro de cuja pasta fica a pasta de dados, ou None. Esses programas
    copiam o arquivo do banco sozinhos enquanto o sistema grava, e uma cópia tirada no meio de uma gravação pode sair estragada (achado DUR-05:
    2 de 183 cópias feitas por um programa de fora não abriam). O Histórico de Arquivos do Windows e os antivírus não deixam rastro no caminho,
    por isso o aviso da tela de Configurações também fala deles. Só olha o caminho: não abre nem lê nada."""
    pasta = Path(pasta) if pasta is not None else DATA_DIR
    caminhos = {pasta}
    try:
        caminhos.add(pasta.resolve())      # um atalho (junção) para dentro do OneDrive também conta
    except OSError:
        pass
    for caminho in caminhos:
        for parte in caminho.parts:
            nome = parte.lower()
            if nome == "mega":
                return "MEGA"
            for inicio, programa in _PASTAS_QUE_SINCRONIZAM:
                if nome.startswith(inicio):
                    return programa
    return None


def backup_ao_abrir():
    """O backup da abertura do sistema, protegido: se falhar (disco cheio, banco ocupado), registra na Atividade e o sistema abre
    do mesmo jeito — a rotina periódica tenta de novo. Devolve True se não houve erro."""
    programa = servico_de_sincronizacao_da_pasta()
    if programa:
        logger.warning(
            "[ATIVIDADE] A pasta de dados do sistema está dentro da pasta do %s, que copia arquivos sozinho enquanto o sistema está aberto: uma "
            "cópia tirada no meio de uma gravação pode sair estragada. Mova a pasta para fora dele (ver Configurações, quadro Backup).", programa)
    try:
        separar_backups_incompletos()
    except Exception as erro:  # noqa: BLE001 — separar o que sobrou de uma queda nunca impede o sistema de abrir
        logger.error("[ATIVIDADE] Não foi possível separar backups incompletos na abertura: %s", erro)
    try:
        backup_se_necessario()
        return True
    except Exception as erro:  # noqa: BLE001 — nada de backup pode impedir o sistema de abrir
        logger.error("[ATIVIDADE] Backup da abertura do sistema falhou: %s", erro)
        return False


def _datas_dos_backups():
    if not BACKUP_DIR.exists():
        return []
    return [p.stat().st_mtime for p in BACKUP_DIR.glob("*.db")]


def _limite_do_futuro():
    return datetime.now() + timedelta(minutes=TOLERANCIA_DO_RELOGIO_MINUTOS)


def ultimo_backup():
    """O momento (datetime) do backup mais recente que pode ser de verdade, ou None. Backup com data do futuro (o relógio do computador esteve errado)
    não conta: ele esconderia a falta de um backup de verdade."""
    limite = _limite_do_futuro()
    datas = [datetime.fromtimestamp(d) for d in _datas_dos_backups()]
    datas = [d for d in datas if d <= limite]
    return max(datas) if datas else None


def idade_do_ultimo_backup():
    """Quanto tempo faz que a pasta de backups recebeu o arquivo mais recente com data possível (timedelta), ou None se não há nenhum."""
    ultimo = ultimo_backup()
    return None if ultimo is None else datetime.now() - ultimo


def backups_com_data_do_futuro():
    """Quantos backups têm data à frente do relógio de agora: o relógio do Windows está atrasado, ou estava adiantado quando eles foram feitos."""
    limite = _limite_do_futuro()
    return sum(1 for d in _datas_dos_backups() if datetime.fromtimestamp(d) > limite)


def backup_atrasado(limite_horas=None):
    """True quando não há nenhum backup, ou o mais recente tem mais de `limite_horas` (padrão AVISAR_BACKUP_VELHO_HORAS): é o que o
    Dashboard mostra em vermelho."""
    idade = idade_do_ultimo_backup()
    return idade is None or idade > timedelta(hours=limite_horas or AVISAR_BACKUP_VELHO_HORAS)


# Cópia FORA deste computador (AUD-15 da auditoria de 08/12/2026): os backups automáticos ficam no mesmo disco do sistema e se perdem junto com ele.
# Baixar um backup ou copiá-lo para um pendrive marca a data; passados DIAS_COPIA_EXTERNA dias, o Dashboard pede uma cópia nova (pendrive ou Google Drive).
DIAS_COPIA_EXTERNA = 30
CHAVE_COPIA_EXTERNA = "copia_externa_ultima"          # data (AAAA-MM-DD) da última cópia levada para fora, guardada em config
_CHAVE_COPIA_PARA_PASTA = "copia_backup_ultima"       # "dd/mm/aaaa hh:mm" da cópia para pendrive (app/routers/config.py), de antes desta chave existir


def marcar_copia_externa(conn):
    """Grava hoje como a data da última cópia externa. Sem commit: quem chama fecha a gravação."""
    gravar_config(conn, CHAVE_COPIA_EXTERNA, datetime.now().date().isoformat())


def ultima_copia_externa():
    """A data (date) da última cópia levada para fora deste computador, ou None se nunca houve. Data no futuro não conta: calaria o aviso para sempre."""
    conn = get_connection()
    try:
        linhas = dict(conn.execute("SELECT chave, valor FROM config WHERE chave IN (?, ?)", (CHAVE_COPIA_EXTERNA, _CHAVE_COPIA_PARA_PASTA)).fetchall())
    finally:
        conn.close()
    for chave, formato in ((CHAVE_COPIA_EXTERNA, "%Y-%m-%d"), (_CHAVE_COPIA_PARA_PASTA, "%d/%m/%Y %H:%M")):
        try:
            data = datetime.strptime(linhas[chave], formato).date()
        except (KeyError, TypeError, ValueError):
            continue
        if data <= _limite_do_futuro().date():
            return data
    return None


def copia_externa_atrasada():
    """True quando nunca houve cópia externa ou a última tem mais de DIAS_COPIA_EXTERNA dias."""
    ultima = ultima_copia_externa()
    return ultima is None or (datetime.now().date() - ultima).days > DIAS_COPIA_EXTERNA


def rodada_de_backup(esperar=None):
    """Uma rodada da rotina periódica: cria o backup e poda os velhos. Se a criação falhar (banco ocupado, disco cheio, cópia
    danificada...), registra o erro na Atividade e tenta de novo a cada ESPERA_NOVA_TENTATIVA_MINUTOS, até TENTATIVAS_APOS_FALHA vezes;
    depois desiste desta rodada (a próxima vem no ritmo normal). Falha ao PODAR não repete o backup, que já deu certo. Devolve True se
    o backup foi criado."""
    esperar = esperar or time.sleep
    for tentativa in range(1 + TENTATIVAS_APOS_FALHA):
        try:
            criar_backup()
        except Exception as erro:  # noqa: BLE001 — a rotina nunca pode morrer por um erro do banco ou do disco
            restantes = TENTATIVAS_APOS_FALHA - tentativa
            logger.error(
                "[ATIVIDADE] Backup automático falhou (%s): %s. %s", type(erro).__name__, erro,
                f"Nova tentativa em {ESPERA_NOVA_TENTATIVA_MINUTOS} minutos." if restantes else "Sem mais tentativas agora; a próxima rodada vem no horário normal.",
            )
            if restantes:
                esperar(ESPERA_NOVA_TENTATIVA_MINUTOS * 60)
            continue
        try:
            podar_backups()
        except Exception as erro:  # noqa: BLE001
            logger.error("[ATIVIDADE] Backup criado, mas a limpeza dos backups antigos falhou (%s): %s", type(erro).__name__, erro)
        otimizar_banco()      # aproveita a rodada: estatísticas do SQLite em dia (nunca derruba a rotina)
        return True
    return False


def backup_ao_fechar(minimo_de_minutos=2):
    """Um backup na hora de fechar o sistema (a janela fechada, o Windows desligando, Ctrl+C): o que foi lançado desde o último backup fica guardado mesmo que o computador seja desligado em
    seguida (ele é desligado toda noite). Pula se já houve um backup nos últimos `minimo_de_minutos` minutos. Nunca levanta erro: o fechamento não pode ser atrapalhado. Devolve True se criou."""
    try:
        if not DB_PATH.exists():
            return False
        idade = idade_do_ultimo_backup()
        if idade is not None and idade < timedelta(minutes=minimo_de_minutos):
            return False
        criar_backup(prefixo="ao-fechar", com_selo=DB_PATH.stat().st_size < LIMITE_DO_SELO_AO_FECHAR_BYTES)
        return True
    except Exception as erro:  # noqa: BLE001 — nada de backup pode atrapalhar o fechamento
        logger.error("[ATIVIDADE] Backup ao fechar o sistema falhou (%s): %s", type(erro).__name__, erro)
        return False


def iniciar_backup_periodico(intervalo_horas=INTERVALO_PERIODICO_HORAS):
    """Roda em segundo plano enquanto o sistema estiver aberto, criando um backup
    novo a cada `intervalo_horas` — além do backup já feito na abertura do sistema."""
    def loop():
        while True:
            time.sleep(intervalo_horas * 3600)
            rodada_de_backup()
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()


def copiar_para_pasta(pasta):
    """Cria um backup NOVO agora (prefixo "pendrive") e o copia, sem as senhas (copia_sem_senhas), para `pasta` (pendrive, HD externo, outro disco), conferindo a cópia
    lá (mesmo tamanho e integrity_check). Devolve o caminho do arquivo copiado. Em qualquer falha apaga o que ficou pela metade na
    pasta de destino e levanta o erro (OSError, sqlite3.Error ou BackupDanificado)."""
    origem = criar_backup_manual("pendrive")
    destino = Path(pasta) / origem.name
    try:
        with copia_sem_senhas(origem) as copia:
            tamanho = copia.stat().st_size
            shutil.copyfile(copia, destino)
        if destino.stat().st_size != tamanho or not arquivo_integro(destino) or conferir_selo(destino)[0] != "confere":
            raise BackupDanificado(f"A cópia em {destino} não passou na conferência (tamanho, integridade e selo) e foi apagada.")
    except Exception:
        _apagar_copia(destino)
        raise
    return destino


def _arquivos_do_programa():
    """Os arquivos do programa que vão no ZIP do pendrive: o que faz o sistema abrir (app, Ferramentas, tools, run.py, README e as peças), sem os dados, sem o ambiente (.venv) e sem o Git."""
    base = BASE_DIR
    for pasta in ("app", "Ferramentas", "tools"):
        for arquivo in sorted((base / pasta).rglob("*")):
            if arquivo.is_file() and "__pycache__" not in arquivo.parts and arquivo.suffix != ".pyc":
                yield arquivo
    for nome in ("run.py", "README.md", "requirements.txt", "requirements-lock.txt", NOME_DO_ROTEIRO):
        if (base / nome).is_file():
            yield base / nome


def copiar_extras_para_pasta(pasta):
    """Junto com o backup, leva para a pasta do pendrive o que falta para recuperar tudo sozinho: o PROGRAMA (um ZIP por versão, criado só se ainda não existe lá) e o roteiro COMO RECUPERAR.txt
    (sempre o mais novo). Nada é apagado da pasta. Uma falha aqui nunca derruba a cópia do backup: vai para o registro e a função devolve só o que deu certo (lista de nomes)."""
    copiados = []
    try:
        roteiro = BASE_DIR / NOME_DO_ROTEIRO
        if roteiro.is_file():
            shutil.copyfile(roteiro, Path(pasta) / NOME_DO_ROTEIRO)
            copiados.append(NOME_DO_ROTEIRO)
    except OSError as erro:
        logger.warning("[ATIVIDADE] O roteiro %s não foi copiado para %s: %s", NOME_DO_ROTEIRO, pasta, erro)
    try:
        versao = versao_do_sistema()["codigo"] or datetime.now().strftime("%Y%m%d")
        alvo = Path(pasta) / f"programa_locacao_{versao}.zip"
        if not alvo.exists():
            parcial = alvo.with_name(alvo.name + SUFIXO_PARCIAL)
            _apagar_copia(parcial)
            try:
                with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    for arquivo in _arquivos_do_programa():
                        z.write(arquivo, "locacao/" + arquivo.relative_to(BASE_DIR).as_posix())
                with zipfile.ZipFile(parcial) as z:
                    if z.testzip() is not None:
                        raise BackupDanificado("o ZIP do programa saiu com defeito")
                os.replace(parcial, alvo)
            except Exception:
                _apagar_copia(parcial)
                raise
            copiados.append(alvo.name)
    except (OSError, zipfile.BadZipFile, BackupDanificado) as erro:
        logger.warning("[ATIVIDADE] O programa (ZIP) não foi copiado para %s: %s", pasta, erro)
    return copiados


def pasta_deste_computador(pasta):
    """True se o texto `pasta` começa pela letra de um disco ("E:\\Backups") e essa letra não é de uma pasta da rede. Não toca na pasta: só perguntar se uma pasta de rede existe já faz o
    Windows se apresentar, com o usuário dele, ao outro computador. Aceitar só a letra (e não recusar "\\\\") pega todos os jeitos de escrever: "/\\servidor", "\\\\?\\UNC\\servidor"..."""
    return bool(re.fullmatch(r"[A-Za-z]:([\\/].*)?", pasta)) and ctypes.windll.kernel32.GetDriveTypeW(pasta[:2] + "\\") != 4       # 4 = DRIVE_REMOTE


def mesma_unidade_do_sistema(pasta):
    """True se `pasta` está no mesmo disco/unidade (letra) que o banco do sistema: a cópia ali não protege contra perder o computador."""
    return os.path.splitdrive(os.path.abspath(str(pasta)))[0].lower() == os.path.splitdrive(os.path.abspath(str(DB_PATH)))[0].lower()
