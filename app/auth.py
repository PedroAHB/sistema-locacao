"""Login do sistema — contas fixas (sem autocadastro). A sessão fica guardada no banco (tabela `sessoes`),
e por isso reiniciar o sistema NÃO desconecta ninguém: quem estava logado continua logado, até a sessão
vencer (15 dias, o mesmo prazo do cookie) ou alguém sair. Do token da sessão só o hash (SHA-256) vai para o
banco, então nem uma cópia do banco ou do backup permite entrar com a sessão de alguém. Senha nunca é
guardada em texto puro: só um hash com sal (PBKDF2, biblioteca padrão do Python, sem dependência nova).
Quem sabe a senha a troca na tela "Minha conta" (trocar_senha); quem a esqueceu usa o "Redefinir Senha.bat" no computador do sistema (redefinir_senha)."""
import hashlib
import logging
import math
import secrets
import sqlite3
import threading
import time
from collections import namedtuple

from app.database import get_connection
from app.relogio import TOLERANCIA_DO_RELOGIO_MINUTOS

logger = logging.getLogger("locacao")

_ITERACOES = 600_000          # OWASP Password Storage Cheat Sheet para PBKDF2-HMAC-SHA256 (AUD-05 da auditoria de 08/12/2026)
_ITERACOES_ANTIGAS = 200_000  # hash no formato antigo "sal:hash" (sem o número gravado): ainda vale e é regravado no novo na próxima entrada certa
COOKIE_SESSAO = "locacao_sessao"
DURACAO_SESSAO = 60 * 60 * 24 * 15  # segundos (15 dias, decisão do dono em 30/12/2026; antes eram 7) — vale também para o cookie (max_age)
_TOLERANCIA_DO_RELOGIO = TOLERANCIA_DO_RELOGIO_MINUTOS * 60       # segundos: um login criado até 10 minutos "à frente" do relógio de agora ainda é de agora

# Bloqueio de tentativas de login — mesmo padrão do dicionário de sessões acima
# (em memória, local, sem biblioteca nova). Vale por APARELHO (decisão do dono, 28/12/2026): errar a senha de alguém num computador não deixa essa pessoa de fora
# nos outros. Duas contagens: (nome em minúsculas, endereço do aparelho) e (None, endereço), que soma todos os nomes tentados ali.
# -> {"falhas": int, "bloqueado_ate": timestamp epoch | None, "ultima": timestamp epoch}. Some sozinho se o processo reiniciar, o que é aceitável pelo mesmo motivo das sessões.
_TENTATIVAS_FALHAS = {}
_TRAVA_DAS_TENTATIVAS = threading.RLock()
LIMITE_TENTATIVAS = 5  # tentativas erradas livres antes de começar a bloquear
LIMITE_POR_APARELHO = 20  # o mesmo, somando todos os nomes tentados no aparelho
INTERVALOS_BLOQUEIO = [30, 120, 600]  # segundos: 30s, depois 2min, depois 10min (fica no último)
ESQUECER_DEPOIS = 30 * 60  # segundos sem errar para a contagem recomeçar do zero
MAXIMO_DE_REGISTROS = 1000  # passou disto, saem os vencidos e, se não bastar, o mais antigo
MAXIMO_DO_NOME = 100  # nome de usuário maior que isto não é de ninguém: é recusado antes de qualquer conta
_VAGAS_PARA_CONFERIR = threading.BoundedSemaphore(4)  # quantas senhas são conferidas ao mesmo tempo (cada uma ocupa um núcleo do computador por uma fração de segundo)
ESPERA_POR_VAGA = 3  # segundos


class LoginOcupado(Exception):
    """Há senhas demais sendo conferidas agora: a pessoa tenta de novo em alguns segundos (não conta como erro)."""


def _chaves_das_tentativas(nome_usuario: str, aparelho: str):
    return ((nome_usuario or "").strip().lower(), aparelho), (None, aparelho)


def segundos_bloqueado(nome_usuario: str, aparelho: str = "") -> int:
    """Quantos segundos faltam até esse usuário poder tentar de novo nesse aparelho — 0 se não
    estiver bloqueado no momento. Não distingue usuário existente de inexistente
    (evita também um jeito de descobrir por tentativa e erro quais nomes de
    usuário existem no sistema)."""
    estados = [_TENTATIVAS_FALHAS.get(chave) for chave in _chaves_das_tentativas(nome_usuario, aparelho)]
    return max([0, *(round(e["bloqueado_ate"] - time.time()) for e in estados if e and e["bloqueado_ate"])])


def _registrar_falha(nome_usuario: str, aparelho: str = ""):
    agora = time.time()
    with _TRAVA_DAS_TENTATIVAS:
        for chave, limite in zip(_chaves_das_tentativas(nome_usuario, aparelho), (LIMITE_TENTATIVAS, LIMITE_POR_APARELHO)):
            estado = _TENTATIVAS_FALHAS.get(chave)
            if not estado or agora - estado["ultima"] > ESQUECER_DEPOIS:
                _abrir_espaco_para_mais_um(agora)
                estado = _TENTATIVAS_FALHAS[chave] = {"falhas": 0, "bloqueado_ate": None}
            estado["falhas"] += 1
            estado["ultima"] = agora
            if estado["falhas"] >= limite:
                estado["bloqueado_ate"] = agora + INTERVALOS_BLOQUEIO[min(estado["falhas"] - limite, len(INTERVALOS_BLOQUEIO) - 1)]


def _abrir_espaco_para_mais_um(agora):
    if len(_TENTATIVAS_FALHAS) < MAXIMO_DE_REGISTROS:
        return
    for chave in [c for c, e in _TENTATIVAS_FALHAS.items() if agora - e["ultima"] > ESQUECER_DEPOIS]:
        del _TENTATIVAS_FALHAS[chave]
    while len(_TENTATIVAS_FALHAS) >= MAXIMO_DE_REGISTROS:
        del _TENTATIVAS_FALHAS[min(_TENTATIVAS_FALHAS, key=lambda c: _TENTATIVAS_FALHAS[c]["ultima"])]


def _reservar_tentativa(nome_usuario: str, aparelho: str) -> bool:
    """Conta a tentativa como erro ANTES de conferir a senha (o acerto apaga a conta): vários pedidos ao mesmo tempo não passam do limite. False = está bloqueado."""
    with _TRAVA_DAS_TENTATIVAS:
        if segundos_bloqueado(nome_usuario, aparelho) > 0:
            return False
        _registrar_falha(nome_usuario, aparelho)
        return True


def _registrar_sucesso(nome_usuario: str, aparelho: str = ""):
    with _TRAVA_DAS_TENTATIVAS:
        for chave in _chaves_das_tentativas(nome_usuario, aparelho):
            _TENTATIVAS_FALHAS.pop(chave, None)


def hash_senha(senha: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(salt), _ITERACOES)
    return f"pbkdf2_sha256${_ITERACOES}${salt}${h.hex()}"


def hash_desatualizado(hash_salvo: str) -> bool:
    """O hash está no formato antigo ou com menos voltas que as de hoje (aí é regravado no login certo)."""
    return not (hash_salvo or "").startswith(f"pbkdf2_sha256${_ITERACOES}$")


# um "hash" de mentira (sal válido, resultado que nenhuma senha produz), só para gastar o mesmo tempo quando o usuário digitado não existe
_HASH_SEM_USUARIO = f"pbkdf2_sha256${_ITERACOES}$00112233445566778899aabbccddeeff$" + "0" * 64


def _confere_hash(senha: str, hash_salvo: str) -> bool:
    """A senha bate com o hash guardado? A resposta "não" dá sempre o mesmo trabalho (_ITERACOES voltas), seja qual for o hash: o tempo não entrega que a conta existe."""
    voltas_feitas = 0
    try:
        if hash_salvo.startswith("pbkdf2_sha256$"):
            _, voltas, salt, h_hex = hash_salvo.split("$")
            voltas = int(voltas)
            if not 1 <= voltas <= _ITERACOES:      # um número gigante gravado no banco não pode travar o login
                raise ValueError("voltas demais")
        else:
            (salt, h_hex), voltas = hash_salvo.split(":"), _ITERACOES_ANTIGAS
        h = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(salt), voltas)
        voltas_feitas = voltas
        if secrets.compare_digest(h.hex(), h_hex):
            return True
    except (ValueError, AttributeError, TypeError):          # hash estragado: vale como senha errada
        pass
    if voltas_feitas < _ITERACOES:
        hashlib.pbkdf2_hmac("sha256", b"", b"", _ITERACOES - voltas_feitas)
    return False


def autenticar(nome_usuario: str, senha: str, aparelho: str = ""):
    """Confere usuário/senha contra o banco. Retorna (nome do usuário, hash da senha conferida)
    se bater, ou None. O nome vem com a grafia salva (ex.: 'admin'); o hash vai para criar_sessao, que
    só abre a sessão se a senha ainda for essa (ela pode mudar enquanto esta conta demorada roda).

    Antes de tudo, confere o bloqueio por tentativas erradas (ver segundos_bloqueado)
    — enquanto bloqueado, nem chega a consultar o banco/conferir o hash, então uma
    enxurrada de tentativas durante o bloqueio não custa CPU nenhuma. Levanta LoginOcupado
    se há senhas demais sendo conferidas neste instante."""
    nome_usuario = (nome_usuario or "").strip()
    if not nome_usuario or not senha or len(nome_usuario) > MAXIMO_DO_NOME:
        return None
    if segundos_bloqueado(nome_usuario, aparelho) > 0:
        return None
    if not _VAGAS_PARA_CONFERIR.acquire(timeout=ESPERA_POR_VAGA):
        raise LoginOcupado
    try:
        return _conferir_senha(nome_usuario, senha, aparelho)
    finally:
        _VAGAS_PARA_CONFERIR.release()


def _conferir_senha(nome_usuario, senha, aparelho):
    conn = get_connection()
    row = conn.execute(
        "SELECT nome_usuario, senha_hash FROM usuarios WHERE nome_usuario=? COLLATE NOCASE AND ativo=1",
        (nome_usuario,),
    ).fetchone()
    conn.close()
    if not _reservar_tentativa(nome_usuario, aparelho):
        return None
    if not row:
        # usuário que não existe: faz a mesma conta de senha que faria para um que existe, para a resposta não demorar menos e entregar quais nomes existem
        _confere_hash(senha, _HASH_SEM_USUARIO)
    if row and _confere_hash(senha, row["senha_hash"]):
        _registrar_sucesso(nome_usuario, aparelho)
        vigente = row["senha_hash"]
        if hash_desatualizado(vigente):
            novo = hash_senha(senha)          # antes de abrir a gravação: a conta do PBKDF2 não segura o banco travado
            try:
                conn = get_connection()
                try:
                    regravou = conn.execute("UPDATE usuarios SET senha_hash=? WHERE nome_usuario=? AND senha_hash=?", (novo, row["nome_usuario"], vigente)).rowcount
                    conn.commit()
                    if regravou:
                        vigente = novo
                finally:
                    conn.close()
            except sqlite3.Error:
                pass          # banco ocupado: a pessoa entra do mesmo jeito e o hash é regravado no próximo login
        return row["nome_usuario"], vigente
    _anotar_senha_errada(nome_usuario, row, aparelho)
    return None


def _anotar_senha_errada(nome_usuario, row, aparelho):
    """A linha da tela Atividade. Nunca leva a senha, nem o que foi digitado no lugar do usuário quando não é de ninguém (pode ser a senha, no campo errado). Só escreve quando
    a senha foi mesmo conferida: durante o bloqueio, nada, para ninguém encher de fora um arquivo que não é apagado."""
    espera = segundos_bloqueado(nome_usuario, aparelho)
    logger.warning("[ATIVIDADE] %s, do aparelho %s.%s",
                   f"Senha errada na conta {row['nome_usuario']}" if row else "Tentativa de entrar com um usuário que não existe ou está desativado", aparelho,
                   f" Login bloqueado nesse aparelho por {texto_de_espera(espera)}." if espera else "")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def criar_sessao(nome_usuario: str, hash_conferido=None):
    """Abre uma sessão para o usuário e devolve o token (que vai só no cookie). Com `hash_conferido` (de autenticar; o login sempre
    manda), só abre se a senha gravada ainda for essa: None = a senha mudou enquanto era conferida. As vencidas de todo mundo
    são apagadas de passagem, para a tabela não crescer."""
    token = secrets.token_hex(32)
    agora = int(time.time())
    conn = get_connection()
    # vencidas de todo mundo, inclusive as abertas quando o prazo ainda era maior que o de hoje, e as criadas com data do futuro (o relógio estava errado: ver usuario_da_sessao)
    conn.execute("DELETE FROM sessoes WHERE expira_em <= ? OR criado_em + ? <= ? OR criado_em > ?", (agora, DURACAO_SESSAO, agora, agora + _TOLERANCIA_DO_RELOGIO))
    abriu = conn.execute(
        """INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) SELECT ?, ?, ?, ?
           WHERE ? IS NULL OR EXISTS (SELECT 1 FROM usuarios WHERE nome_usuario=? AND ativo=1 AND senha_hash=?)""",
        (_hash_token(token), nome_usuario, agora, agora + DURACAO_SESSAO, hash_conferido, nome_usuario, hash_conferido),
    ).rowcount
    conn.commit()
    conn.close()
    return token if abriu else None


def por_cookie_da_sessao(resposta, token):
    resposta.set_cookie(COOKIE_SESSAO, token, httponly=True, samesite="lax", max_age=DURACAO_SESSAO)


def usuario_da_sessao(token: str):
    """Nome do usuário dono da sessão, ou None se o token não existe, venceu ou o usuário foi desativado."""
    if not token:
        return None
    agora = int(time.time())
    # vale o menor entre o prazo gravado e "15 dias desde o login": uma sessão aberta quando o prazo era de 30 dias
    # (ainda com data de vencimento lá na frente) também deixa de valer depois de 15 dias. E um login criado com data do FUTURO não vale: o relógio do computador estava adiantado
    # quando a pessoa entrou e, corrigido o relógio, ele valeria por quase o tempo do adiantamento (1 ano de relógio adiantado = 1 ano de login). A pessoa entra de novo uma vez.
    conn = get_connection()
    linha = conn.execute(
        """SELECT s.usuario FROM sessoes s
           JOIN usuarios u ON u.nome_usuario = s.usuario COLLATE NOCASE AND u.ativo = 1
           WHERE s.token_hash = ? AND s.expira_em > ? AND s.criado_em + ? > ? AND s.criado_em <= ?""",
        (_hash_token(token), agora, DURACAO_SESSAO, agora, agora + _TOLERANCIA_DO_RELOGIO),
    ).fetchone()
    conn.close()
    return linha["usuario"] if linha else None


def encerrar_sessao(token: str):
    conn = get_connection()
    conn.execute("DELETE FROM sessoes WHERE token_hash = ?", (_hash_token(token),))
    conn.commit()
    conn.close()


# ------------------------------------------------------------------------------------------ trocar a senha
MINIMO_SENHA = 8
MAXIMO_SENHA = 128   # PBKDF2 cobra o mesmo por qualquer tamanho, mas um texto gigante não é senha de ninguém
# as mais fáceis de adivinhar (comparadas em minúsculas); uma senha de um caractere só também é recusada
_SENHAS_FACEIS = frozenset({
    "12345678", "123456789", "1234567890", "87654321", "11111111", "00000000", "abcd1234", "abc12345", "qwertyui", "qwerty123", "password", "password1",
    "senha123", "senha1234", "senha12345", "mudar123", "mudar@123", "locacao", "locacao1", "locacao123", "locacao@123",
})

ResultadoTroca = namedtuple("ResultadoTroca", "erro atual_errada encerradas token", defaults=(None,))   # erro: texto para a tela (None = trocou); encerradas: sessões fechadas; token: o da sessão nova


def texto_de_espera(segundos: int) -> str:
    """"30 segundos" ou "2 minutos" ("1 minuto"): o mesmo jeito de dizer do aviso de bloqueio da tela de login."""
    if segundos >= 60:
        minutos = math.ceil(segundos / 60)
        return f"{minutos} minuto" + ("" if minutos == 1 else "s")
    return f"{segundos} segundo" + ("" if segundos == 1 else "s")


def problema_na_senha_nova(senha_nova: str, nome_usuario: str = ""):
    """O que impede essa senha de ser usada (texto para a pessoa), ou None se serve. Vale para a tela "Minha conta" e para o script offline."""
    if not senha_nova:
        return "Digite a nova senha."
    try:
        senha_nova.encode("utf-8")
    except UnicodeEncodeError:
        return "A nova senha tem um caractere que o sistema não consegue guardar. Use letras, números e símbolos comuns."
    if any(ord(c) < 32 or ord(c) == 127 for c in senha_nova):
        return "A nova senha não pode ter caracteres de controle (como Enter ou Tab)."
    if len(senha_nova) < MINIMO_SENHA:
        return f"A nova senha precisa ter pelo menos {MINIMO_SENHA} caracteres."
    if len(senha_nova) > MAXIMO_SENHA:
        return f"A nova senha pode ter no máximo {MAXIMO_SENHA} caracteres."
    if senha_nova != senha_nova.strip():
        return "A nova senha não pode começar nem terminar com espaço."
    if nome_usuario and senha_nova.lower() == nome_usuario.strip().lower():
        return "A nova senha não pode ser igual ao nome de usuário."
    if senha_nova.lower() in _SENHAS_FACEIS or len(set(senha_nova)) == 1:
        return "Essa senha é fácil demais de adivinhar. Escolha outra, misturando letras e números."
    return None


def _gravar_senha_nova(nome_usuario: str, senha_nova: str, hash_conferido=None, token_atual=None, token_novo=None):
    """Grava o hash da senha nova e apaga as sessões abertas dessa conta: quem estava com a senha antiga em outro computador, ou quem a descobriu,
    perde o acesso. A sessão do `token_atual`, se houver, continua, mas passa a ser a do `token_novo`: uma cópia do cookie antigo deixa de valer.
    Com `hash_conferido`, só grava se a senha de agora ainda for a que foi conferida (outra troca pode ter terminado antes).
    Devolve quantas sessões foram encerradas, ou None se não gravou (a conta não existe ou a senha dela já era outra)."""
    novo_hash = hash_senha(senha_nova)          # antes de abrir a gravação: a conta do PBKDF2 não segura o banco travado
    conn = get_connection()
    try:
        conta = conn.execute("SELECT nome_usuario FROM usuarios WHERE nome_usuario=? COLLATE NOCASE", ((nome_usuario or "").strip(),)).fetchone()
        if not conta:
            return None
        if not conn.execute("UPDATE usuarios SET senha_hash=? WHERE nome_usuario=? AND senha_hash=COALESCE(?, senha_hash)",
                            (novo_hash, conta["nome_usuario"], hash_conferido)).rowcount:
            return None
        manter = _hash_token(token_novo) if token_atual and token_novo else ""
        if manter:
            conn.execute("UPDATE sessoes SET token_hash=? WHERE token_hash=? AND usuario=? COLLATE NOCASE", (manter, _hash_token(token_atual), conta["nome_usuario"]))
        apagadas = conn.execute("DELETE FROM sessoes WHERE usuario=? COLLATE NOCASE AND token_hash<>?", (conta["nome_usuario"], manter)).rowcount
        conn.commit()
        return apagadas
    finally:
        conn.close()


def trocar_senha(nome_usuario: str, senha_atual: str, senha_nova: str, confirmacao: str, token_atual=None, aparelho: str = ""):
    """A própria pessoa troca a senha (tela "Minha conta"). Confere a senha atual com o mesmo bloqueio por tentativas do login (errar a atual 5 vezes
    bloqueia a conta por um tempo nesse aparelho, para quem pegou um computador aberto não descobrir a senha por aqui). Ao trocar, as outras sessões da conta são
    encerradas; quem trocou (`token_atual`) continua dentro, com o token novo que vai no ResultadoTroca devolvido."""
    if not senha_atual or not senha_nova or not confirmacao:
        return ResultadoTroca("Preencha a senha atual, a nova senha e a confirmação.", False, 0)
    if senha_nova != confirmacao:
        return ResultadoTroca("A nova senha e a confirmação são diferentes. Digite as duas de novo.", False, 0)
    problema = problema_na_senha_nova(senha_nova, nome_usuario)
    if problema:
        return ResultadoTroca(problema, False, 0)
    espera = segundos_bloqueado(nome_usuario, aparelho)
    if espera > 0:
        return ResultadoTroca(f"Muitas tentativas erradas seguidas. Aguarde {texto_de_espera(espera)} e tente de novo.", False, 0)
    try:
        conferido = autenticar(nome_usuario, senha_atual, aparelho)
        if not conferido:
            return ResultadoTroca("A senha atual está incorreta.", True, 0)
    except LoginOcupado:
        return ResultadoTroca("Muita gente entrando ao mesmo tempo. Espere alguns segundos e tente de novo.", False, 0)
    if senha_nova == senha_atual:
        return ResultadoTroca("A nova senha precisa ser diferente da atual.", False, 0)
    token_novo = secrets.token_hex(32)
    encerradas = _gravar_senha_nova(nome_usuario, senha_nova, conferido[1], token_atual, token_novo)
    if encerradas is None:
        return ResultadoTroca("A senha desta conta mudou enquanto você fazia a troca. Nada foi alterado agora: entre de novo com a senha mais nova.", False, 0)
    return ResultadoTroca(None, False, encerradas, token_novo)


def redefinir_senha(nome_usuario: str, senha_nova: str):
    """Redefine a senha SEM conferir a de agora: é o que o script offline (Redefinir Senha.bat, no computador do sistema) faz quando alguém esqueceu a
    senha. Encerra todas as sessões da conta. Devolve quantas foram encerradas, ou None se a conta não existe. Quem chama confere as regras da senha
    nova (problema_na_senha_nova)."""
    return _gravar_senha_nova(nome_usuario, senha_nova)
