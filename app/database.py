import atexit
import functools
import contextvars
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from contextlib import contextmanager

from app.migracoes import aplicar_migracoes

BASE_DIR = Path(__file__).resolve().parent.parent
# A pasta dos dados (banco, backups, registro) é a pasta "data" do sistema. A variável de ambiente LOCACAO_DADOS aponta outra: é o que os testes usam
# (tests/__init__.py e tests/rodar_tudo.py) para NUNCA tocar o banco real, nem ao abrir o sistema (que cria o banco e faz backup ao ser importado).
DATA_DIR = Path(os.environ["LOCACAO_DADOS"]) if os.environ.get("LOCACAO_DADOS") else BASE_DIR / "data"
DB_PATH = DATA_DIR / "locacao.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

_log = logging.getLogger("locacao")

# Conexões abertas durante o pedido HTTP em andamento (None = fora de um pedido, como na abertura do sistema, nas
# migrações e nos scripts). O middleware de app/main.py abre a lista no começo do pedido e, no fim, fecha o que sobrou
# aberto, mesmo quando a rota deu erro no meio e nunca chegou ao conn.close(). A lista é um objeto só, compartilhado
# com as rotas (que rodam em outras threads, com uma cópia do contexto): o que elas acrescentam aparece para quem a criou.
_conexoes_do_pedido = contextvars.ContextVar("conexoes_do_pedido", default=None)

# O pedido em andamento grava (POST...)? Então a conexão que a rota abre já começa a transação de escrita (BEGIN IMMEDIATE). Sem isso, duas
# rotas que conferem um saldo e depois gravam (pagamento, por exemplo) liam o mesmo saldo ao mesmo tempo e as duas gravavam: numa conta de
# R$ 100 entraram até 7 pagamentos de R$ 100 no Caixa. Com o bloqueio no começo, o segundo pedido espera o primeiro terminar e então vê o saldo
# já atualizado. O middleware de app/main.py liga isto só depois de conferir o login.
_pedido_de_gravacao = contextvars.ContextVar("pedido_de_gravacao", default=False)


def marcar_pedido_de_gravacao(grava):
    """Liga (True) ou desliga o modo de gravação para as conexões abertas daqui em diante neste pedido. Devolve o token para desfazer."""
    return _pedido_de_gravacao.set(bool(grava))


def desmarcar_pedido_de_gravacao(token):
    try:
        _pedido_de_gravacao.reset(token)
    except ValueError:  # o token veio de outro contexto: pelo menos desliga
        _pedido_de_gravacao.set(False)


@contextmanager
def leitura_somente():
    """Dentro do bloco, as conexões abrem só para ler, mesmo num pedido que grava (por exemplo, para montar o menu): quem só lê não pode
    esperar na fila de quem grava, nem segurar a gravação da própria rota."""
    marca = _pedido_de_gravacao.set(False)
    try:
        yield
    finally:
        desmarcar_pedido_de_gravacao(marca)


# Código de envio do pedido em andamento (ver a tabela envios_processados em schema.sql): um dicionário compartilhado entre o middleware e a
# rota, com o código (`token`), se já foi reivindicado (`reivindicado`) e se ficou gravado (`gravado`: a gravação do pedido o guardou).
_envio_do_pedido = contextvars.ContextVar("envio_do_pedido", default=None)
VALIDADE_DO_ENVIO_SEGUNDOS = 24 * 3600


class EnvioRepetido(Exception):
    """O código de envio deste pedido já foi usado por um envio que deu certo. `destino` é para onde aquele envio redirecionou (ou None)."""

    def __init__(self, destino=None):
        super().__init__("envio repetido")
        self.destino = destino


def marcar_envio_do_pedido(token):
    """Registra o código de envio do pedido (None = sem código, sem proteção). Devolve (token para desfazer, estado)."""
    estado = {"token": token, "reivindicado": False, "gravado": False} if token else None
    return _envio_do_pedido.set(estado), estado


def codigo_do_envio_atual():
    """Código de envio do pedido em andamento, ou None."""
    estado = _envio_do_pedido.get()
    return estado["token"] if estado else None


def desmarcar_envio_do_pedido(marca):
    try:
        _envio_do_pedido.reset(marca)
    except ValueError:
        _envio_do_pedido.set(None)


def _reivindicar_envio(conn):
    """Chamada logo depois de abrir a transação de escrita do pedido: guarda o código de envio (na mesma transação da gravação). Se já estava
    guardado, é um envio repetido: desfaz a transação e levanta EnvioRepetido. Só a primeira conexão do pedido reivindica."""
    estado = _envio_do_pedido.get()
    if not estado or estado["reivindicado"]:
        return
    estado["reivindicado"] = True
    agora = int(time.time())
    try:
        conn.execute("DELETE FROM envios_processados WHERE criado_em < ?", (agora - VALIDADE_DO_ENVIO_SEGUNDOS,))
        novo = conn.execute("INSERT OR IGNORE INTO envios_processados (token, criado_em) VALUES (?, ?)", (estado["token"], agora)).rowcount
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):    # banco ainda sem a tabela (arquivo antigo): segue sem a proteção
            return
        raise
    if novo:
        estado["gravado"] = True
        return
    linha = conn.execute("SELECT destino FROM envios_processados WHERE token=?", (estado["token"],)).fetchone()
    conn.rollback()
    raise EnvioRepetido(linha["destino"] if linha else None)


def registrar_destino_do_envio(token, destino):
    """Guarda para onde o envio redirecionou, para o envio repetido mostrar o mesmo resultado. Conexão própria, depois do pedido."""
    conn = sqlite3.connect(DB_PATH, factory=ConexaoDoSistema)
    try:
        conn.execute("UPDATE envios_processados SET destino=? WHERE token=? AND destino IS NULL", (destino, token))
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def destino_do_envio(token, esperar_segundos=0.0):
    """Destino já registrado para o código (None se não houver). Com `esperar_segundos`, espera o primeiro envio terminar de registrá-lo."""
    limite = time.time() + esperar_segundos
    while True:
        conn = sqlite3.connect(DB_PATH)
        try:
            linha = conn.execute("SELECT destino FROM envios_processados WHERE token=?", (token,)).fetchone()
        except sqlite3.Error:
            linha = None
        finally:
            conn.close()
        if (linha and linha[0]) or time.time() >= limite:
            return linha[0] if linha else None
        time.sleep(0.05)


# A IMPORTAÇÃO DE UM BACKUP TROCA O ARQUIVO DO BANCO (app/routers/config.py) com o sistema em uso. Da cópia de segurança até a troca ninguém grava: o que fosse gravado nesse meio-tempo
# iria para o arquivo que sai e se perderia, com a pessoa vendo "salvo". As telas continuam abrindo; só no instante da troca (milésimos) elas também esperam, porque o Windows não troca
# um arquivo aberto. Vale para este programa: outro que grave no banco (Redefinir Senha.bat) é percebido na hora da troca, pela conferência dos usuários.
ESPERA_DA_IMPORTACAO_SEGUNDOS = 5
BANCO_SENDO_IMPORTADO = "database is locked (importacao de backup em andamento)"      # app/erros_do_banco.py tem a frase para a tela
_gravacoes_liberadas, _leituras_liberadas = threading.Event(), threading.Event()
_gravacoes_liberadas.set()
_leituras_liberadas.set()
_trocas_do_banco = {"feitas": 0}


@contextmanager
def gravacoes_paradas():
    """Dentro do bloco ninguém começa a gravar. Quem já tinha começado termina: quem chama espera por eles (é o que faz o wal_checkpoint)."""
    _gravacoes_liberadas.clear()
    try:
        yield
    finally:
        _gravacoes_liberadas.set()


@contextmanager
def leituras_paradas():
    """Dentro do bloco ninguém abre o banco, nem para ler: é o instante da troca do arquivo. Se o bloco termina sem erro, a troca foi feita."""
    _leituras_liberadas.clear()
    try:
        esvaziar_reserva()          # as conexões de leitura guardadas também seguram o arquivo
        yield
        _trocas_do_banco["feitas"] += 1
    finally:
        _leituras_liberadas.set()


def _esperar_a_importacao():
    """Quem vai gravar espera a importação terminar. Se ela demora, ou se os dados foram trocados durante a espera (a gravação era para os de antes), nada é gravado e a tela avisa."""
    antes = _trocas_do_banco["feitas"]
    if not _gravacoes_liberadas.is_set() and (not _gravacoes_liberadas.wait(ESPERA_DA_IMPORTACAO_SEGUNDOS) or _trocas_do_banco["feitas"] != antes):
        raise sqlite3.OperationalError(BANCO_SENDO_IMPORTADO)


class ConexaoDoSistema(sqlite3.Connection):
    """A conexão de um pedido: a do sqlite3, com uma `memoria` onde a conta que se repete no mesmo pedido guarda a resposta (ver ids_dos_contratos_nao_devolvidos). Cada pedido abre a
    sua conexão, então a memória nasce vazia e morre com ele; quem a usa confere `total_changes` para não devolver resposta de antes de uma gravação do próprio pedido."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.memoria = {}
        self.guardado = {}
        self.ja_gravava = False         # começou a transação antes de as gravações pararem (ver get_connection)

    def commit(self):
        """Grava, menos enquanto um backup é importado (ver gravacoes_paradas): aí só quem já tinha começado termina. É aqui que param o login e o "sair", que gravam por uma conexão comum."""
        if self.in_transaction and not self.ja_gravava and not _gravacoes_liberadas.is_set():
            self.rollback()
            raise sqlite3.OperationalError(BANCO_SENDO_IMPORTADO)
        self.ja_gravava = False
        super().commit()

    def close(self):
        """Fecha. A conexão que gravou passa antes o diário (-wal) para o arquivo do banco: era o que o SQLite fazia sozinho quando a última conexão fechava, e com a reserva
        (abaixo) quase nunca há "última". Assim o arquivo do banco continua completo logo depois de cada gravação."""
        try:
            if self.total_changes and not self.in_transaction:
                self.execute("PRAGMA wal_checkpoint(PASSIVE)")      # PASSIVE: não espera nem segura ninguém
        except sqlite3.Error:
            pass
        super().close()


# A RESERVA DE CONEXÕES DE LEITURA. Abrir o banco custa de 1,5 a 2,5 ms (o SQLite relê a lista de tabelas, índices e gatilhos) e cada tela o abria três vezes: era quase metade do
# tempo de uma tela comum. Os pedidos que só leem agora emprestam uma conexão já aberta e a devolvem no close(). Quem grava continua com uma conexão nova, só dela.
MAXIMO_NA_RESERVA = 4
DESCANSO_DA_RESERVA_SEGUNDOS = 60      # sem pedido nenhum por este tempo, a reserva fecha tudo e o arquivo do banco fica livre, como antes
MAXIMO_DE_CONTAS_GUARDADAS = 60
_reserva = []                          # [(caminho do banco, conexão)]; append e pop de lista são atômicos
_estado_da_reserva = {"geracao": 0, "ultimo_uso": 0.0, "vigia": None}


def _sem_conexao(*_args, **_kwargs):
    raise sqlite3.ProgrammingError("Cannot operate on a closed database.")


class ConexaoEmprestada:
    """Uma conexão da reserva emprestada a um pedido. Para quem usa é uma conexão comum: tem a sua própria `memoria` (vazia a cada empréstimo) e depois do close() recusa qualquer uso."""

    def __init__(self, caminho, real):
        self._caminho, self._real, self._geracao = caminho, real, _estado_da_reserva["geracao"]
        self._mudancas = real.total_changes
        self.memoria = {}
        self.execute = real.execute            # direto, sem intermediário: é o que mais se chama

    def lembrar(self, chave, conta):
        """O resultado de `conta()`, guardado na conexão de verdade enquanto NINGUÉM grava no banco (ver lembrar, abaixo)."""
        real = self._real
        if real.in_transaction or real.total_changes != self._mudancas:       # este próprio pedido gravou: nada de guardar
            return conta()
        versao = real.execute("PRAGMA data_version").fetchone()[0]            # muda quando outra conexão grava; lida ANTES da conta: gravação no meio dela já invalida o que se guardou
        if real.guardado.get("versao") != versao:
            real.guardado = {"versao": versao}
        elif len(real.guardado) > MAXIMO_DE_CONTAS_GUARDADAS:                 # muitos filtros diferentes sem ninguém gravar: recomeça, para a memória não crescer sem fim
            real.guardado = {"versao": versao}
        guardado = real.guardado                # este dicionário, e não o que uma conta de dentro possa ter posto no lugar: o resultado fica na versão em que começou
        if chave not in guardado:
            guardado[chave] = conta()
        return guardado[chave]

    def __getattr__(self, nome):               # o resto (commit, rollback, in_transaction, create_function...) é o da conexão de verdade
        real = self.__dict__.get("_real")
        return getattr(real, nome) if real is not None else _sem_conexao()

    def close(self, devolver=True):
        real, self._real, self.execute = self._real, None, _sem_conexao
        if real is None:
            return
        if real.in_transaction:
            real.rollback()
        if real.total_changes != self._mudancas or not devolver or self._geracao != _estado_da_reserva["geracao"] or len(_reserva) >= MAXIMO_NA_RESERVA:
            real.close()
            return
        _estado_da_reserva["ultimo_uso"] = time.monotonic()
        _reserva.append((self._caminho, real))
        if self._geracao != _estado_da_reserva["geracao"]:      # a reserva foi esvaziada neste instante
            esvaziar_reserva()
        _ligar_vigia_da_reserva()


def lembrar(conn, chave, conta):
    """As contas que passam pelo histórico INTEIRO (o realizado de cada contrato, quem não devolveu, os mais alugados) só mudam quando alguém grava: numa conexão da reserva o resultado
    fica guardado até a próxima gravação, de quem for (o SQLite avisa pelo data_version). Em qualquer outra conexão, e no pedido que grava, a conta é feita na hora, como sempre.
    `chave` leva tudo de que a conta depende além do banco (o mês, por exemplo). Quem usa o resultado não pode alterá-lo."""
    guardar = getattr(conn, "lembrar", None)
    return guardar(chave, conta) if guardar else conta()


def ate_alguem_gravar(conta):
    """Decorador: `conta(conn, ...)` passa a ser guardada por lembrar, uma resposta para cada conjunto de argumentos. Só para conta que depende do banco e dos argumentos, nunca da hora."""
    @functools.wraps(conta)
    def da_memoria(conn, *args, **kwargs):
        return lembrar(conn, (conta.__module__, conta.__name__, args, tuple(sorted(kwargs.items()))), lambda: conta(conn, *args, **kwargs))
    return da_memoria


def esvaziar_reserva():
    """Fecha as conexões da reserva; as que estão emprestadas são fechadas de verdade quando voltarem. Quem troca o arquivo do banco chama antes (o Windows não troca arquivo aberto)."""
    _estado_da_reserva["geracao"] += 1
    while _reserva:
        try:
            _reserva.pop()[1].close()
        except (IndexError, sqlite3.Error):
            pass


atexit.register(esvaziar_reserva)


def _ligar_vigia_da_reserva():
    if _estado_da_reserva["vigia"] is None:
        _estado_da_reserva["vigia"] = threading.Thread(target=_vigiar_a_reserva, name="reserva-de-conexoes", daemon=True)
        _estado_da_reserva["vigia"].start()


def _vigiar_a_reserva():
    while True:
        time.sleep(DESCANSO_DA_RESERVA_SEGUNDOS / 4)
        if _reserva and time.monotonic() - _estado_da_reserva["ultimo_uso"] >= DESCANSO_DA_RESERVA_SEGUNDOS:
            esvaziar_reserva()


def _da_reserva(caminho):
    while _reserva:
        try:
            de_onde, conn = _reserva.pop()
        except IndexError:
            return None
        if de_onde == caminho:
            return conn
        conn.close()
    return None


def _abrir_conexao(caminho):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # timeout=5 (padrão do módulo sqlite3) já faz o SQLite esperar até 5s antes de
    # desistir com "database is locked" — importante porque o app é acessado por
    # mais de um computador ao mesmo tempo pela rede (ver lan_ip em app/utils/apresentacao.py).
    # WAL permite leituras acontecerem enquanto uma escrita está em andamento, em
    # vez do modo padrão (delete), que bloqueia leitores durante toda escrita —
    # reduz bastante a chance de dois usuários trombarem num "database is locked".
    # check_same_thread=False: a rota abre e usa a conexão numa thread, mas quem a fecha, se a rota der erro no meio, é
    # o middleware, em outra thread. O uso é sempre em sequência (a rota termina antes), nunca duas threads ao mesmo tempo.
    conn = sqlite3.connect(caminho, check_same_thread=False, factory=ConexaoDoSistema)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_connection() -> sqlite3.Connection:
    lista, grava, caminho = _conexoes_do_pedido.get(), _pedido_de_gravacao.get(), str(DB_PATH)
    if grava:
        _esperar_a_importacao()
    elif not _leituras_liberadas.is_set():
        _leituras_liberadas.wait(ESPERA_DA_IMPORTACAO_SEGUNDOS)
    if lista is not None and not grava:
        conn = ConexaoEmprestada(caminho, _da_reserva(caminho) or _abrir_conexao(caminho))
    else:
        conn = _abrir_conexao(caminho)
    if lista is not None:
        lista.append(conn)
    if grava:
        # espera até 5 s por quem estiver gravando; se não der, "database is locked" (a conexão já está na lista: o middleware a fecha)
        conn.execute("BEGIN IMMEDIATE")
        if not _gravacoes_liberadas.is_set():       # a importação começou enquanto esta conexão esperava a vez
            conn.rollback()
            raise sqlite3.OperationalError(BANCO_SENDO_IMPORTADO)
        conn.ja_gravava = True
        _reivindicar_envio(conn)
    return conn


def iniciar_controle_de_conexoes():
    """Começa a anotar as conexões abertas por get_connection() neste pedido. Devolve (lista, token), para
    encerrar_controle_de_conexoes."""
    lista = []
    return lista, _conexoes_do_pedido.set(lista)


def fechar_conexoes(conexoes):
    """Desfaz o que ficou pendente e fecha cada conexão que ainda estiver aberta. Uma conexão que a rota já fechou é
    ignorada; um erro ao fechar uma não impede de fechar as outras. Devolve quantas estavam com uma gravação pela
    metade (descartada agora)."""
    desfeitas = 0
    for conn in conexoes:
        try:
            pendente = conn.in_transaction  # levanta ProgrammingError se a rota já fechou a conexão
        except sqlite3.ProgrammingError:
            continue
        if pendente:
            desfeitas += 1
            try:
                conn.rollback()
            except sqlite3.Error:
                pass  # o close() logo abaixo descarta a gravação do mesmo jeito
        try:
            if isinstance(conn, ConexaoEmprestada):
                conn.close(devolver=False)      # a rota não a fechou (deu erro no meio): não volta para a reserva
            else:
                conn.close()
        except sqlite3.Error:
            pass
    return desfeitas


def encerrar_controle_de_conexoes(lista, token):
    """Fim do pedido: fecha o que sobrou aberto e deixa de anotar. Se alguma rota largou uma gravação pela metade,
    registra no log (é o sinal de que a rota deu erro no meio)."""
    try:
        desfeitas = fechar_conexoes(lista)
    finally:
        try:
            _conexoes_do_pedido.reset(token)
        except ValueError:  # o token veio de outro contexto: pelo menos deixa de anotar
            _conexoes_do_pedido.set(None)
    if desfeitas:
        _log.warning("Uma gravação ficou pela metade e foi desfeita ao fim do pedido (conexão fechada pelo sistema).")
    return desfeitas


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# colunas que guardam dinheiro (reais e centavos), por tabela
COLUNAS_DINHEIRO = {
    "equipamentos": ["preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda", "valor_aquisicao"],
    "locacoes": ["valor_total", "valor_original", "desconto", "acrescimo", "frete", "acessorios"],
    "locacao_itens": ["valor_unitario", "valor_calculado"],
    "locacao_acessorios": ["valor_unitario", "valor_total"],
    "relatorios_devolucao": ["valor_pago", "valor_manual"],
    "relatorio_movimentacoes": ["valor_calculado"],
    "locacao_renovacoes": ["valor"],
    "contas_receber": ["valor", "valor_pago"],
    "contas_pagar": ["valor", "valor_pago"],
    "movimentacoes": ["valor"],
    "manutencao_custos": ["valor"],
}


def _table_exists(conn, table):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def gravar_config(conn, chave, valor):
    """Grava (ou troca) um valor da tabela config. Sem commit: quem chama fecha a gravação."""
    conn.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (chave, valor))


def _add_column_if_missing(conn, table, column, coltype):
    if not _table_exists(conn, table):
        return
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")


def _migrar_relatorios_multiplos(conn):
    """Antes, 1 locação só podia ter 1 relatório (locacao_id era UNIQUE). Agora um
    contrato pode ter vários relatórios ao longo da vida (remessa extra, devolução
    parcial, troca, assistência técnica...) — isso exige recriar a tabela sem o
    UNIQUE, já que o SQLite não permite remover uma constraint com ALTER TABLE.
    Roda só uma vez por banco (detecta pela ausência da coluna `tipo`, que não
    existia antes desta mudança). O relatório que já existia vira 'devolucao_total'
    — era exatamente isso que ele já significava no modelo antigo."""
    if not _table_exists(conn, "relatorios_devolucao"):
        return
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(relatorios_devolucao)").fetchall()}
    if "tipo" in cols:
        return  # já migrado

    conn.execute("""
        CREATE TABLE relatorios_devolucao_novo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
            tipo TEXT NOT NULL DEFAULT 'devolucao_total' CHECK (tipo IN
                ('remessa','devolucao_total','devolucao_parcial','troca_parcial','troca_total','assistencia_tecnica')),
            numero TEXT NOT NULL UNIQUE,
            data_hora_devolucao TEXT,
            condicao_equipamentos TEXT,
            responsavel_recebimento TEXT,
            observacoes TEXT,
            pendencias TEXT,
            finalizado INTEGER NOT NULL DEFAULT 0,
            criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("""
        INSERT INTO relatorios_devolucao_novo
            (id, locacao_id, tipo, numero, data_hora_devolucao, condicao_equipamentos,
             responsavel_recebimento, observacoes, pendencias, finalizado, criado_em, atualizado_em)
        SELECT id, locacao_id, 'devolucao_total', numero, data_hora_devolucao, condicao_equipamentos,
               responsavel_recebimento, observacoes, pendencias, finalizado, criado_em, atualizado_em
        FROM relatorios_devolucao
    """)
    conn.execute("DROP TABLE relatorios_devolucao")
    conn.execute("ALTER TABLE relatorios_devolucao_novo RENAME TO relatorios_devolucao")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_relatorios_devolucao_numero ON relatorios_devolucao(numero)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_relatorios_devolucao_locacao ON relatorios_devolucao(locacao_id)")


def _backfill_movimentacoes_legado(conn):
    """Relatórios que já existiam antes desta mudança nunca tiveram linhas em
    relatorio_movimentacoes (essa tabela não existia). Sem isso, o saldo de
    equipamentos os trataria como se nada tivesse sido devolvido, mesmo já
    finalizados. Preenche 1 linha por item do contrato, com a quantidade toda
    contratada — era exatamente o que 'finalizado=1' significava no modelo antigo
    (devolução completa).

    Roda UMA vez por banco: só na abertura em que a tabela relatorio_movimentacoes ainda
    não existia, que é quando existem relatórios antigos sem linhas. E só preenche
    devoluções totais, o que a migração dos relatórios antigos (_migrar_relatorios_multiplos)
    faz com todos eles. Depois disso, um relatório sem linhas é de hoje, feito de propósito
    — a remessa só de acessório, sem equipamento nenhum —, e completá-lo com todos os itens
    do contrato (como esta rotina fazia a cada abertura) dobrava as peças com o cliente,
    reabria contrato devolvido e mudava o valor (COR-01 da revisão geral de 10/11/2026)."""
    tabela_ja_existia = _table_exists(conn, "relatorio_movimentacoes")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS relatorio_movimentacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            relatorio_id INTEGER NOT NULL REFERENCES relatorios_devolucao(id) ON DELETE CASCADE,
            locacao_item_id INTEGER NOT NULL REFERENCES locacao_itens(id) ON DELETE CASCADE,
            quantidade INTEGER NOT NULL CHECK (quantidade > 0),
            equipamento_substituto_id INTEGER REFERENCES equipamentos(id) ON DELETE SET NULL,
            quantidade_substituta INTEGER,
            motivo TEXT,
            criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )
    """)
    if tabela_ja_existia:
        return
    orfaos = conn.execute("""
        SELECT r.id AS relatorio_id, r.locacao_id
        FROM relatorios_devolucao r
        WHERE r.finalizado = 1
          AND r.tipo = 'devolucao_total'
          AND NOT EXISTS (SELECT 1 FROM relatorio_movimentacoes rm WHERE rm.relatorio_id = r.id)
    """).fetchall()
    for orfao in orfaos:
        itens = conn.execute(
            "SELECT id, quantidade FROM locacao_itens WHERE locacao_id=?", (orfao["locacao_id"],)
        ).fetchall()
        for item in itens:
            conn.execute(
                "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)",
                (orfao["relatorio_id"], item["id"], item["quantidade"]),
            )


def _senha_inicial(nome_usuario: str, variavel_ambiente: str) -> str:
    """Senha de um usuário fixo, usada só na 1ª execução (quando a tabela usuarios
    está vazia e essas contas são criadas). Lê da variável de ambiente indicada, se
    definida; senão gera uma senha aleatória e mostra uma única vez no terminal —
    nunca fica um valor fixo gravado no código/repositório."""
    senha = os.environ.get(variavel_ambiente, "").strip()
    if senha:
        return senha
    senha = secrets.token_urlsafe(9)
    print("=" * 60)
    print(f" Senha inicial gerada para o usuário '{nome_usuario}':")
    print(f"   {senha}")
    print(" Anote agora — ela não será mostrada de novo.")
    print(f" (Para definir a sua própria, use a variável de ambiente {variavel_ambiente}.)")
    print("=" * 60)
    return senha


def _colunas_novas_dos_contratos_e_relatorios(conn):
    """Colunas que bancos antigos ainda não têm: contratos, clientes, itens, relatórios e movimentações."""
    _add_column_if_missing(conn, "locacoes", "numero_contrato", "TEXT")
    _add_column_if_missing(conn, "locacoes", "situacao_manual", "TEXT")          # ajuste manual da situação do contrato (NULL = automática; 'nao_aplicavel')
    _add_column_if_missing(conn, "clientes", "cep", "TEXT")
    _add_column_if_missing(conn, "clientes", "inscricao_identidade", "TEXT")
    _add_column_if_missing(conn, "locacoes", "data_hora_inicio", "TEXT")
    _add_column_if_missing(conn, "locacoes", "frete", "REAL NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "locacoes", "acessorios", "REAL NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "locacao_acessorios", "relatorio_id", "INTEGER REFERENCES relatorios_devolucao(id) ON DELETE CASCADE")
    _add_column_if_missing(conn, "equipamentos", "valor_aquisicao", "REAL")
    _add_column_if_missing(conn, "locacao_itens", "numero_controle", "TEXT")
    _add_column_if_missing(conn, "locacao_itens", "precos_json", "TEXT")
    _add_column_if_missing(conn, "locacao_itens", "troca_relatorio_id", "INTEGER REFERENCES relatorios_devolucao(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "locacao_itens", "troca_item_original_id", "INTEGER REFERENCES locacao_itens(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "relatorios_devolucao", "valor_pago", "REAL")
    # como o pagamento do relatório foi feito (COR-05): a forma, quem pagou e, se foi dividido, a fatia paga na outra forma (valor_pago segue sendo o total)
    _add_column_if_missing(conn, "relatorios_devolucao", "forma_pagamento", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "quem_pagou", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "parte_outra_forma", "REAL")
    _add_column_if_missing(conn, "relatorios_devolucao", "outra_forma_pagamento", "TEXT")
    _add_column_if_missing(conn, "relatorio_movimentacoes", "valor_calculado", "REAL")
    _add_column_if_missing(conn, "relatorios_devolucao", "valor_manual", "REAL")
    _add_column_if_missing(conn, "relatorios_devolucao", "data_hora_prevista_termino", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "causa_provavel", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "servico_realizado", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "pecas_utilizadas", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "resultado", "TEXT")
    _add_column_if_missing(conn, "relatorios_devolucao", "com_defeito", "INTEGER NOT NULL DEFAULT 0")          # 1 = algum equipamento deste relatório voltou com defeito (situação "Devolvido danificado")
    _add_column_if_missing(conn, "relatorio_movimentacoes", "periodo", "TEXT")
    _add_column_if_missing(conn, "relatorio_movimentacoes", "patrimonio_retirado", "TEXT")
    _add_column_if_missing(conn, "relatorio_movimentacoes", "patrimonio_novo", "TEXT")
    _add_column_if_missing(conn, "relatorio_movimentacoes", "precos_json", "TEXT")
    _add_column_if_missing(conn, "locacoes", "valor_original", "REAL")
    _add_column_if_missing(conn, "locacoes", "equipamento_nao_devolvido", "INTEGER NOT NULL DEFAULT 0")
    # contrato encerrado pelo próprio sistema (todo o equipamento voltou) — o único que pode reabrir sozinho
    _add_column_if_missing(conn, "locacoes", "encerramento_automatico", "INTEGER NOT NULL DEFAULT 0")
    # como o equipamento chega ao cliente ('entrega', 'retirada' ou NULL): só alimenta a agenda do Dashboard
    _add_column_if_missing(conn, "locacoes", "entrega", "TEXT")


def _trocar_o_vocabulario_antigo(conn):
    """Dados que mudaram de significado: 'perda' virou campo próprio, 'alugado' e 'em manutenção' deixaram de ser status, restrição tira o cliente dos ativos."""
    if _table_exists(conn, "locacoes"):
        # "perda" deixou de ser uma opção de status financeiro — as locações migradas que
        # ainda tinham esse valor (o único sinal que a planilha antiga guardava para
        # equipamento não devolvido) passam a carregar esse fato no novo campo dedicado,
        # e o financeiro delas vira 'não recebido' como qualquer outra inadimplência.
        # Idempotente: sem linhas com status_financeiro='perda' sobrando, não faz nada.
        conn.execute("UPDATE locacoes SET equipamento_nao_devolvido=1 WHERE status_financeiro='perda'")
        conn.execute("UPDATE locacoes SET status_financeiro='nao_recebido' WHERE status_financeiro='perda'")
        # mesma limpeza no motivo de restrição do cliente, gravado quando essas locações
        # ainda eram 'perda' (aplicar_restricao_por_financeiro só grava o motivo 1 vez,
        # então sem isso o texto antigo ficaria preso mesmo depois da migração acima)
        conn.execute(
            "UPDATE clientes SET restricao_motivo=? WHERE restricao_motivo=?",
            ("Locação com pagamento não recebido", "Locação com perda/prejuízo do equipamento"),
        )
        # vocabulário único: "contrato" (e não "locação") — o motivo gravado nos clientes acompanha
        conn.execute(
            "UPDATE clientes SET restricao_motivo=? WHERE restricao_motivo=?",
            ("Contrato com pagamento não recebido", "Locação com pagamento não recebido"),
        )
    if _table_exists(conn, "revisao_pendente"):
        # o mesmo vale para o motivo que a migração da planilha gravou na Fila de revisão (COR-07 da revisão geral de 10/11/2026): só o texto do motivo muda, nos abertos e
        # nos resolvidos. Idempotente: sem linhas com o texto antigo, não faz nada.
        conn.execute(
            "UPDATE revisao_pendente SET motivo=? WHERE motivo=?",
            ("Contrato migrado com pendência", "Locação migrada com pendência"),
        )
    if _table_exists(conn, "equipamentos"):
        # "Alugado" e "Em manutenção" deixaram de ser status digitados: a situação do equipamento
        # (disponível, parcial, alugado, em manutenção) é calculada do uso e das ordens de serviço —
        # ver situacao_equipamentos. Quem ainda tinha um deles volta para "disponível" (automático).
        # Idempotente: sem linhas com esses valores, não faz nada.
        conn.execute("UPDATE equipamentos SET status='disponivel' WHERE status IN ('alugado', 'manutencao')")
    if _table_exists(conn, "clientes"):
        # cliente com restrição (não alugar novamente) sai da lista de ativos junto —
        # de agora em diante isso já acontece sozinho (ver aplicar_restricao_por_financeiro
        # e clientes.editar_salvar); isso aqui só alcança quem já estava restrito antes
        # dessa mudança. Idempotente: sem restrito ainda ativo sobrando, não faz nada.
        conn.execute("UPDATE clientes SET ativo=0 WHERE restricao=1 AND ativo=1")


def _colunas_de_excecao_manutencao_e_responsavel(conn):
    """Colunas da exceção de restrição, da manutenção ligada ao Financeiro e do responsável pela movimentação."""
    _add_column_if_missing(conn, "locacoes", "excecao_restricao_por", "TEXT")
    _add_column_if_missing(conn, "locacoes", "excecao_restricao_motivo", "TEXT")
    _add_column_if_missing(conn, "locacoes", "excecao_restricao_em", "TEXT")
    # manutenção ligada ao Financeiro: a oficina vira um fornecedor cadastrado e o custo de peça ou
    # serviço externo pode gerar a conta a pagar
    _add_column_if_missing(conn, "manutencao_os", "fornecedor_id", "INTEGER REFERENCES fornecedores(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "manutencao_custos", "conta_pagar_id", "INTEGER REFERENCES contas_pagar(id) ON DELETE SET NULL")
    _add_column_if_missing(conn, "manutencao_planos", "intervalo_dias_campo",
                           "INTEGER CHECK (intervalo_dias_campo IS NULL OR intervalo_dias_campo > 0)")
    # quem pagou/recebeu esta movimentação específica — ao lado de forma_pagamento (já existia, mas
    # nunca era preenchido ao registrar um pagamento, só quando a conta era criada)
    _add_column_if_missing(conn, "movimentacoes", "responsavel", "TEXT")


def _colunas_da_fila_de_revisao(conn):
    """Quando e por quem cada item da Fila de revisão foi resolvido: sem isso um "resolvido" não tinha volta nem rastro. Os já resolvidos ficam sem data e sem nome (o sistema não guardava)."""
    _add_column_if_missing(conn, "revisao_pendente", "resolvido_em", "TEXT")
    _add_column_if_missing(conn, "revisao_pendente", "resolvido_por", "TEXT")
    _add_column_if_missing(conn, "revisao_pendente", "decisao", "TEXT")           # o que foi decidido ao resolver (ligado a um equipamento, é acessório, histórico antigo...)


def _ligar_oficina_ao_fornecedor(conn):
    """OS antigas com a oficina digitada à mão ganham o vínculo com o fornecedor cadastrado."""
    if _table_exists(conn, "manutencao_os") and _table_exists(conn, "fornecedores"):
        # OS antigas com a oficina digitada à mão: se o nome bate com um fornecedor cadastrado, ganham o
        # vínculo. Idempotente: só olha OS ainda sem fornecedor, e o que não bate continua como texto.
        conn.execute("""
            UPDATE manutencao_os SET fornecedor_id = (
                SELECT f.id FROM fornecedores f
                WHERE lower(trim(f.razao_social)) = lower(trim(manutencao_os.oficina))
                   OR lower(trim(COALESCE(f.nome_fantasia, ''))) = lower(trim(manutencao_os.oficina))
                ORDER BY f.id LIMIT 1)
            WHERE fornecedor_id IS NULL AND oficina IS NOT NULL AND trim(oficina) <> ''
        """)


def _contas_e_centavos(conn):
    """Contas a receber e a pagar (valor pago, conta automática) e o arredondamento de todo dinheiro para centavos."""
    _add_column_if_missing(conn, "contas_receber", "valor_pago", "REAL NOT NULL DEFAULT 0")
    # um contrato passa a poder ter várias contas a receber: a que o sistema gera sozinho é marcada como
    # "automática" (as que já existiam ligadas a um contrato eram todas assim). Idempotente.
    if _table_exists(conn, "contas_receber") and "automatica" not in {
        row["name"] for row in conn.execute("PRAGMA table_info(contas_receber)").fetchall()
    }:
        conn.execute("ALTER TABLE contas_receber ADD COLUMN automatica INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE contas_receber SET automatica = 1 WHERE locacao_id IS NOT NULL")
    _add_column_if_missing(conn, "contas_pagar", "valor_pago", "REAL NOT NULL DEFAULT 0")
    if _table_exists(conn, "contas_receber"):
        conn.execute("UPDATE contas_receber SET valor_pago = valor WHERE status='pago' AND valor_pago = 0")
    if _table_exists(conn, "contas_pagar"):
        conn.execute("UPDATE contas_pagar SET valor_pago = valor WHERE status='pago' AND valor_pago = 0")
    # dinheiro: todo valor guardado tem exatamente 2 casas (centavos). Idempotente — só toca o que sobrou
    # com mais casas (erro de decimal de uma conta antiga); ver app/dinheiro.py
    for tabela, colunas in COLUNAS_DINHEIRO.items():
        if not _table_exists(conn, tabela):
            continue
        existentes = {row["name"] for row in conn.execute(f"PRAGMA table_info({tabela})").fetchall()}
        for coluna in colunas:
            if coluna in existentes:
                conn.execute(
                    f"UPDATE {tabela} SET {coluna} = ROUND({coluna}, 2) WHERE {coluna} IS NOT NULL AND {coluna} <> ROUND({coluna}, 2)"
                )


CHAVE_CONFERENCIA_DOS_CONTRATOS = "conferencia_dos_contratos"      # config: o código da versão (commit) que fez a última conferência completa do valor dos contratos


def _codigo_da_versao():
    """O código curto do commit em uso (app/versao.py); vazio quando não há Git."""
    from app.versao import versao_do_sistema
    return versao_do_sistema()["codigo"]


def _conferencia_dos_contratos_ja_feita(conn, versao):
    if not _table_exists(conn, "config"):
        return False
    linha = conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_CONFERENCIA_DOS_CONTRATOS,)).fetchone()
    return bool(linha) and linha[0] == versao


def _valores_dos_contratos(conn):
    """Valor original, renovações e o recálculo do valor dos contratos (e das devoluções, uma vez só, ao passar pela versão 3)."""
    if _table_exists(conn, "locacoes"):
        conn.execute("UPDATE locacoes SET valor_original = valor_total WHERE valor_original IS NULL")
        # o recálculo abaixo soma as renovações do contrato, então a tabela delas precisa existir
        # antes dele (o schema.sql só roda depois deste passo)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS locacao_renovacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
                periodo TEXT NOT NULL CHECK (periodo IN ('diaria','semana','quinzena','mes')),
                vezes INTEGER NOT NULL DEFAULT 1,
                data_anterior TEXT,
                data_nova TEXT NOT NULL,
                valor REAL NOT NULL DEFAULT 0,
                usuario TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
        """)
        # traz o valor_total de contratos já existentes para o novo modelo (valor_original +
        # remessas + renovações), caso já tenham alguma remessa registrada de antes desta mudança
        from app.utils import recalcular_valor_total_contrato, recalcular_valores_devolucoes
        from app.utils.cobranca import contratos_em_lote
        # versão 1 da regra de cobrança: os dias da devolução passaram a ser contados pela DATA, sem olhar
        # a hora. Versão 3: frete, acréscimo e desconto do contrato passaram a entrar junto com o 1º item do
        # contrato (na primeira devolução cobrada que o traz, Total ou Parcial), não só na Devolução total. A
        # cobrança de cada devolução já lançada foi gravada pela regra antiga, então é recalculada uma única vez
        # (quem guarda "já fiz" é o PRAGMA user_version do próprio arquivo do banco).
        if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
            for row in conn.execute("SELECT id FROM locacoes WHERE origem='sistema'").fetchall():
                recalcular_valores_devolucoes(conn, row["id"])
            conn.execute("PRAGMA user_version = 3")
        # a cada VERSÃO nova do sistema o valor de cada contrato do sistema é conferido (a regra de cobrança pode ter mudado), mas "atualizado em" só muda quando alguém
        # mexe nele. Na mesma versão não há o que conferir de novo: todo lugar que mexe num contrato já o recalcula na hora, e com anos de contratos a conferência levava
        # segundos a cada abertura do sistema (8 s com 20 mil contratos). Sem Git (versão desconhecida) confere sempre, como antes.
        versao = _codigo_da_versao()
        if not (versao and _conferencia_dos_contratos_ja_feita(conn, versao)):
            contratos = conn.execute("SELECT id FROM locacoes WHERE origem='sistema'").fetchall()
            with contratos_em_lote(conn, len(contratos)):
                for row in contratos:
                    recalcular_valor_total_contrato(conn, row["id"], registrar_atualizacao=False)
            if versao and _table_exists(conn, "config"):
                conn.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                             (CHAVE_CONFERENCIA_DOS_CONTRATOS, versao))


def _unidades_individuais(conn):
    """Tabela das unidades (patrimônios) dos equipamentos e as colunas do horímetro."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS equipamento_unidades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipamento_id INTEGER NOT NULL REFERENCES equipamentos(id) ON DELETE CASCADE,
            patrimonio TEXT NOT NULL,
            observacoes TEXT,
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_equipamento_unidades_patrimonio ON equipamento_unidades(patrimonio)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_equipamento_unidades_equipamento ON equipamento_unidades(equipamento_id)")
    _add_column_if_missing(conn, "equipamento_unidades", "horimetro_ativo", "INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "equipamento_unidades", "horimetro_atual", "REAL")
    _add_column_if_missing(conn, "equipamento_unidades", "horimetro_atualizado_em", "TEXT")


def _usuarios_iniciais(conn, criar_usuarios_iniciais):
    """Tabela de usuários e, num banco sem nenhum, o usuário inicial "admin" (a senha vem do ambiente LOCACAO_SENHA_ADMIN ou é sorteada e mostrada uma vez)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_usuario TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL,
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )
    """)
    if criar_usuarios_iniciais and not conn.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone():
        from app.auth import hash_senha
        conn.execute(
            "INSERT INTO usuarios (nome_usuario, senha_hash) VALUES (?, ?)",
            ("admin", hash_senha(_senha_inicial("admin", "LOCACAO_SENHA_ADMIN"))),
        )


def _indices_dos_contratos(conn):
    """Índices da tabela de contratos (número do contrato, situação financeira, devolução prevista, origem)."""
    if _table_exists(conn, "locacoes"):
        conn.execute("CREATE INDEX IF NOT EXISTS idx_locacoes_numero_contrato ON locacoes(numero_contrato)")
        conn.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_locacoes_numero_contrato_unico ON locacoes(numero_contrato)
               WHERE origem='sistema' AND numero_contrato IS NOT NULL AND numero_contrato <> ''"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_locacoes_status_financeiro ON locacoes(status_financeiro)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_locacoes_devolucao_prevista ON locacoes(data_devolucao_prevista)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_locacoes_origem_status_op ON locacoes(origem, status_operacional)")


def ensure_schema_upgrades(conn, criar_usuarios_iniciais=True):
    """Aplica alterações de esquema em bancos já existentes, sem perder dados.
    CREATE TABLE/INDEX IF NOT EXISTS (via schema.sql) não altera tabelas já criadas —
    colunas novas em tabelas existentes precisam de ALTER TABLE explícito, feito aqui
    de forma idempotente (verifica antes de adicionar). Em uma instalação nova, as
    tabelas ainda não existem — schema.sql cria tudo já com as colunas certas."""
    # a coluna da devolução ao cliente vem ANTES de tudo: o recálculo dos contratos logo abaixo (_valores_dos_contratos) usa as contas do dinheiro do contrato, que a leem
    _ligar_devolucoes_ao_contrato(conn)
    _colunas_novas_dos_contratos_e_relatorios(conn)
    _trocar_o_vocabulario_antigo(conn)
    _colunas_de_excecao_manutencao_e_responsavel(conn)
    _colunas_da_fila_de_revisao(conn)
    _ligar_oficina_ao_fornecedor(conn)
    _contas_e_centavos(conn)
    _valores_dos_contratos(conn)
    _unidades_individuais(conn)
    _usuarios_iniciais(conn, criar_usuarios_iniciais)
    _migrar_relatorios_multiplos(conn)
    if _table_exists(conn, "relatorios_devolucao") and _table_exists(conn, "locacao_itens"):
        _backfill_movimentacoes_legado(conn)
    _indices_dos_contratos(conn)
    conn.commit()


def _backfill_leituras_horimetro(conn):
    """Antes do módulo de Manutenção o horímetro guardava só a leitura atual, sem
    histórico. Para cada unidade que já tem uma leitura registrada e ainda nenhuma
    linha em horimetro_leituras, cria a leitura 'inicial' a partir do que já
    existe — nunca inventa valor: só copia o que o usuário já tinha digitado."""
    if not (_table_exists(conn, "horimetro_leituras") and _table_exists(conn, "equipamento_unidades")):
        return
    conn.execute(
        """INSERT INTO horimetro_leituras (unidade_id, leitura, data_leitura, origem, observacoes)
           SELECT u.id, u.horimetro_atual, COALESCE(substr(u.horimetro_atualizado_em, 1, 10), date('now','localtime')),
                  'inicial', 'Leitura já registrada antes do histórico de horímetro existir'
           FROM equipamento_unidades u
           WHERE u.horimetro_atual IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM horimetro_leituras h WHERE h.unidade_id = u.id)"""
    )


CHAVE_CIDADE_FORA_DO_ENDERECO = "migracao_cidade_fora_do_endereco"
LIMITE_PARA_ARRUMAR_O_ENDERECO = 500          # um texto maior que isto (só num arquivo estragado ou feito de propósito) fica como está: procurar nele poderia parar o sistema


def _tirar_cidade_repetida_do_endereco(conn):
    """A migração da planilha guardou o endereço completo ("Rua das Acácias, 45, Jardim Primavera, Campinas") e ainda
    preencheu a cidade ("Campinas") a partir dele: a cidade aparecia duas vezes, na ficha e na edição do cliente.
    Uma vez só (quem guarda "já fiz" é a chave da tabela config), tira do fim do endereço dos clientes migrados a
    cidade que já está no campo Cidade. Nada se perde: a cidade continua no campo próprio.

    Só mexe quando o endereço TERMINA com "<separador> cidade" e sobra texto depois de tirá-la. Ficam como estão: endereço
    que é só a cidade, cidade no meio do texto (seguida de UF e CEP, por exemplo), cidade escrita sem separador e clientes
    cadastrados no sistema (o que a pessoa digitou não é mexido)."""
    if not (_table_exists(conn, "clientes") and _table_exists(conn, "config")):
        return
    if conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,)).fetchone():
        return
    for c in conn.execute(
        "SELECT id, endereco, cidade FROM clientes WHERE origem='migrado' AND endereco IS NOT NULL AND cidade IS NOT NULL"
    ).fetchall():
        palavras = c["cidade"].split()
        if not palavras or len(c["endereco"]) > LIMITE_PARA_ARRUMAR_O_ENDERECO or len(c["cidade"]) > LIMITE_PARA_ARRUMAR_O_ENDERECO:
            continue
        fim = re.search(r"[,;/\-–]\s*" + r"\s+".join(re.escape(p) for p in palavras) + r"\s*$", c["endereco"], re.IGNORECASE)
        if not fim:
            continue
        novo = c["endereco"][:fim.start()].rstrip().rstrip(" ,;/-–")
        if len(novo) >= 3:
            conn.execute("UPDATE clientes SET endereco=? WHERE id=?", (novo, c["id"]))
    conn.execute(
        "INSERT INTO config (chave, valor) VALUES (?, '1') ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
        (CHAVE_CIDADE_FORA_DO_ENDERECO,),
    )


CHAVE_CEP_FORA_DO_ENDERECO = "migracao_cep_fora_do_endereco"
# "..., SP, CEP: 13.020-000", "... SP CEP: 30123-456", "..., CEP: 10.234.567" (o CEP escrito de vários jeitos, depois do rótulo CEP)
_RE_CEP_ROTULADO_NO_FIM = re.compile(r"(?:^|[\s,;\-–])CEP(?:\s*:)?(?P<numero>[\d.\-\s]*\d)\s*$", re.IGNORECASE)          # um só trecho aceita os espaços: com dois, muitos espaços seguidos levavam minutos
# "..., SP, 18.040-471" (sem o rótulo, mas no formato de CEP e separado por vírgula)
_RE_CEP_SOLTO_NO_FIM = re.compile(r"[,;]\s*(?P<numero>\d{2}\.\d{3}-\d{3}|\d{5}-\d{3})\s*$")


def _cep_no_fim_do_endereco(endereco):
    """Se o endereço TERMINA com um CEP, devolve (endereço sem ele, "00000-000"); senão None. O CEP tem de ter 8 números
    (com pontos, hífen ou espaços do jeito que foi digitado); um número com outra quantidade de dígitos depois do rótulo CEP
    (um CPF digitado no lugar, um CEP com 7 dígitos) não é tocado, nem um CEP no meio do texto, seguido de outras
    informações, nem quando sobraria um endereço vazio."""
    for padrao in (_RE_CEP_ROTULADO_NO_FIM, _RE_CEP_SOLTO_NO_FIM):
        achado = padrao.search(endereco)
        if not achado:
            continue
        digitos = re.sub(r"\D", "", achado.group("numero"))
        resto = endereco[:achado.start()].rstrip(" ,;-–")
        if len(digitos) != 8 or len(resto) < 3:
            return None
        return resto, f"{digitos[:5]}-{digitos[5:]}"
    return None


def _tirar_cep_de_dentro_do_endereco(conn):
    """A migração da planilha deixou o CEP escrito no fim do endereço ("Rua A, 10, Campinas, SP, CEP: 13.015-000"). Uma
    vez só (quem guarda "já fiz" é a chave da tabela config), passa esse CEP para o campo CEP dos clientes migrados,
    no formato 00000-000, e o tira do endereço. Nunca sobrescreve um CEP que já esteja preenchido e não mexe em cliente
    cadastrado no sistema."""
    if not (_table_exists(conn, "clientes") and _table_exists(conn, "config")):
        return
    if conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_CEP_FORA_DO_ENDERECO,)).fetchone():
        return
    for c in conn.execute(
        "SELECT id, endereco FROM clientes WHERE origem='migrado' AND endereco IS NOT NULL AND (cep IS NULL OR TRIM(cep)='')"
    ).fetchall():
        achado = _cep_no_fim_do_endereco(c["endereco"]) if len(c["endereco"]) <= LIMITE_PARA_ARRUMAR_O_ENDERECO else None
        if achado:
            conn.execute("UPDATE clientes SET endereco=?, cep=? WHERE id=?", (achado[0], achado[1], c["id"]))
    conn.execute(
        "INSERT INTO config (chave, valor) VALUES (?, '1') ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
        (CHAVE_CEP_FORA_DO_ENDERECO,),
    )


CHAVE_NONE_NAS_PENDENCIAS = "migracao_none_nas_pendencias"


def _tirar_none_das_pendencias(conn):
    """A migração da planilha gravou valor vazio como a palavra None nos detalhes da Fila de revisão ("prefixo do número não
    reconhecido: None"), e ela aparecia assim na tela inicial e em Pendências. Uma vez só (quem guarda "já fiz" é a chave da
    tabela config), troca ": None" por ": (em branco)" nesses textos. Mexe só nos detalhes, só onde o None vem logo depois
    de dois pontos e termina a palavra, e nunca em mais nada."""
    if not (_table_exists(conn, "revisao_pendente") and _table_exists(conn, "config")):
        return
    if conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_NONE_NAS_PENDENCIAS,)).fetchone():
        return
    for p in conn.execute("SELECT id, detalhes FROM revisao_pendente WHERE detalhes LIKE '%: None%'").fetchall():
        novo = re.sub(r": None\b", ": (em branco)", p["detalhes"])
        if novo != p["detalhes"]:
            conn.execute("UPDATE revisao_pendente SET detalhes=? WHERE id=?", (novo, p["id"]))
    conn.execute(
        "INSERT INTO config (chave, valor) VALUES (?, '1') ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
        (CHAVE_NONE_NAS_PENDENCIAS,),
    )


CHAVE_SEM_ITENS_NA_FILA = "migracao_sem_itens_na_fila"
MOTIVO_SEM_ITENS = "Contrato migrado sem nenhum item"


def _mandar_contratos_sem_itens_para_a_fila(conn):
    """Uma vez só (quem guarda "já fiz" é a chave da tabela config): todo contrato migrado da planilha que não tem NENHUM item e ainda não está
    na Fila de revisão ganha uma pendência "Contrato migrado sem nenhum item" e o selo de revisão, para a pessoa conferir um a um (resolver ou
    excluir). Só acrescenta: não apaga nem muda valor nenhum, e não mexe nos que já estão na Fila (como o contrato totalmente vazio)."""
    if not all(_table_exists(conn, t) for t in ("locacoes", "locacao_itens", "revisao_pendente", "config")):
        return
    if conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_SEM_ITENS_NA_FILA,)).fetchone():
        return
    for c in conn.execute(
        """SELECT l.id FROM locacoes l
           WHERE l.origem='migrado' AND NOT EXISTS (SELECT 1 FROM locacao_itens i WHERE i.locacao_id=l.id)
             AND NOT EXISTS (SELECT 1 FROM revisao_pendente p WHERE p.entidade_tipo='locacao' AND p.entidade_id=l.id AND p.resolvido=0)
           ORDER BY l.id""").fetchall():
        conn.execute(
            "INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('locacao', ?, ?, ?)",
            (c["id"], MOTIVO_SEM_ITENS, "A planilha não trazia nenhum item (material) neste contrato."),
        )
        conn.execute("UPDATE locacoes SET status_revisao='pendente' WHERE id=?", (c["id"],))      # (sem mexer em "atualizado em")
    conn.execute(
        "INSERT INTO config (chave, valor) VALUES (?, '1') ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (CHAVE_SEM_ITENS_NA_FILA,))


def _arrumar_dados_dos_acessorios(conn):
    """Os acessórios (ponteiras, talhadeiras e brocas: equipamentos.tipo_negocio='venda') têm PREÇO ÚNICO, sem diária, semana, quinzena nem mês. Quatro brocas
    vieram do cadastro inicial com preços de locação 0,00, o tipo de cobrança "pacote por período" e quantidade 1; as outras quatro estavam sem nada disso. Deixa
    todos iguais: sem preço de locação, sem tipo de cobrança e sem quantidade total (acessório não tem controle de estoque). Só mexe onde há algo para tirar e nunca
    no preço de venda. Segura de repetir (na segunda vez não sobra nada para tirar)."""
    if not _table_exists(conn, "equipamentos"):
        return
    conn.execute(
        """UPDATE equipamentos SET preco_diaria=NULL, preco_semana=NULL, preco_quinzena=NULL, preco_mes=NULL, tipo_precificacao=NULL, quantidade_total=NULL
           WHERE tipo_negocio='venda' AND (preco_diaria IS NOT NULL OR preco_semana IS NOT NULL OR preco_quinzena IS NOT NULL OR preco_mes IS NOT NULL
                                           OR tipo_precificacao IS NOT NULL OR quantidade_total IS NOT NULL)""")


def _ligar_devolucoes_ao_contrato(conn):
    """Uma saída do Caixa que devolve ao cliente dinheiro pago a mais num contrato (achado DUR-07 do teste de durabilidade) guarda de qual contrato é, na coluna
    movimentacoes.locacao_id. Cria a coluna nos bancos que ainda não a têm (os novos já nascem com ela, em schema.sql) e o índice que a procura. As saídas que já
    existem ficam como estão: nenhuma foi uma devolução ligada a contrato. Segura de repetir. Roda também no começo de ensure_schema_upgrades, antes do recálculo dos
    contratos, que já consulta a coluna: uma coluna que as contas do contrato leem precisa existir antes desse recálculo, não só na migração."""
    if not _table_exists(conn, "movimentacoes"):
        return
    _add_column_if_missing(conn, "movimentacoes", "locacao_id", "INTEGER REFERENCES locacoes(id) ON DELETE SET NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_movimentacoes_locacao ON movimentacoes(locacao_id)")


def _aplicar_esquema(conn, criar_usuarios_iniciais=True):
    """Tudo o que a abertura do sistema aplica a um banco: colunas novas em tabelas já existentes, tabelas
    e índices novos (schema.sql), os preenchimentos de dados antigos e as migrações numeradas (app/migracoes.py)
    que o banco ainda não passou. `criar_usuarios_iniciais=False` não cria os
    usuário admin (com senha nova) num banco sem usuários: quem pede isso põe os usuários certos em seguida."""
    ensure_schema_upgrades(conn, criar_usuarios_iniciais)  # adiciona colunas novas em tabelas já existentes, antes de tudo
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    if conn.execute("PRAGMA user_version").fetchone()[0] < 4:
        conn.execute("PRAGMA user_version = 4")     # 4 = índices nas chaves estrangeiras e gatilhos que recusam valor negativo (fim do schema.sql)
    _backfill_leituras_horimetro(conn)
    aplicar_migracoes(conn)           # as migrações numeradas (a partir da 5): só as que este banco ainda não passou; ver app/migracoes.py
    conn.commit()


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    _aplicar_esquema(conn)
    conn.close()


def otimizar_banco():
    """PRAGMA optimize: o SQLite atualiza sozinho as estatísticas que usa para escolher o caminho das consultas (só quando vale a pena; é
    rápido). Roda ao abrir o sistema e depois de cada backup periódico. Uma falha (banco ocupado, por exemplo) nunca derruba nada: vai
    para o log. Devolve True se rodou."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=5)
        try:
            conn.execute("PRAGMA optimize")
        finally:
            conn.close()
        return True
    except sqlite3.Error as erro:
        _log.warning("PRAGMA optimize não rodou (%s): %s", type(erro).__name__, erro)
        return False


# Valores de `config` que dizem respeito a ESTE computador, e não aos dados da empresa: desde quando a tela Atividade mostra e quando foi a última cópia para fora.
# Um arquivo importado não os troca: com uma data escolhida, ele esconderia a Atividade de todos ou calaria o aviso de que falta cópia.
CONFIG_DESTE_COMPUTADOR = ("atividade_desde", "copia_externa_ultima", "copia_backup_ultima")


def ler_acessos_do_banco(caminho):
    """Os usuários (com o hash das senhas), as sessões de login e os valores CONFIG_DESTE_COMPUTADOR de um banco, para levá-los a outro arquivo (ver
    atualizar_esquema_do_arquivo). Devolve None se o banco não tem usuário nenhum: aí não há o que manter."""
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    try:
        if not _table_exists(conn, "usuarios"):
            return None
        usuarios = [dict(r) for r in conn.execute("SELECT * FROM usuarios ORDER BY id").fetchall()]
        if not usuarios:
            return None
        ddl = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='usuarios'").fetchone()["sql"]
        sessoes = [dict(r) for r in conn.execute("SELECT * FROM sessoes").fetchall()] if _table_exists(conn, "sessoes") else []
        config = [tuple(r) for r in conn.execute("SELECT chave, valor FROM config") if r["chave"] in CONFIG_DESTE_COMPUTADOR] if _table_exists(conn, "config") else []
        return {"usuarios": usuarios, "usuarios_ddl": ddl, "sessoes": sessoes, "config": config}
    finally:
        conn.close()


def _gravar_acessos(conn, acessos):
    """Põe no banco `conn` os usuários, as sessões e os valores deste computador de `acessos` no lugar dos que ele tinha."""
    conn.execute("DROP TABLE IF EXISTS usuarios")
    conn.execute(acessos["usuarios_ddl"])
    for u in acessos["usuarios"]:
        colunas = ", ".join(u)
        conn.execute(f"INSERT INTO usuarios ({colunas}) VALUES ({', '.join('?' * len(u))})", tuple(u.values()))
    conn.execute("DELETE FROM sessoes")
    for s in acessos["sessoes"]:
        colunas = ", ".join(s)
        conn.execute(f"INSERT INTO sessoes ({colunas}) VALUES ({', '.join('?' * len(s))})", tuple(s.values()))
    conn.executemany("DELETE FROM config WHERE chave=?", [(chave,) for chave in CONFIG_DESTE_COMPUTADOR])
    for chave, valor in acessos["config"]:
        gravar_config(conn, chave, valor)
    conn.commit()


def levar_acessos_para_o_arquivo(caminho, acessos):
    """Põe os `acessos` (de ler_acessos_do_banco) num arquivo que já está no esquema de hoje."""
    conn = sqlite3.connect(caminho)
    try:
        _gravar_acessos(conn, acessos)
    finally:
        conn.close()


def atualizar_esquema_do_arquivo(caminho, acessos=None):
    """Leva um arquivo de banco qualquer (por exemplo, um backup ANTIGO, de antes de colunas e tabelas
    novas) ao esquema desta versão do sistema, com exatamente o que init_db faz ao abrir — só que sobre
    o arquivo indicado, sem tocar no banco em uso. Usado na importação de backup: o arquivo é preparado
    ANTES de substituir o banco, então uma falha aqui deixa o banco atual como estava.

    `acessos` (de ler_acessos_do_banco) são os usuários, senhas e sessões do banco em uso: passam para o arquivo no lugar dos
    que ele tiver, e ele não recria usuários com senhas novas. Sem `acessos`, o arquivo fica com os usuários que já tem (e, se
    não tiver nenhum, ganha os iniciais, como na primeira abertura do sistema)."""
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _aplicar_esquema(conn, criar_usuarios_iniciais=acessos is None)
        if acessos is not None:
            _gravar_acessos(conn, acessos)
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Banco inicializado em {DB_PATH}")
