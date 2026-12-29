"""Criar um usuário novo, no computador onde o sistema fica (o sistema nasce só com o usuário "admin").

Uso: dê duplo clique em "Criar Usuario.bat" (na pasta Ferramentas, dentro da pasta do sistema). Ele mostra os usuários que já existem, pede o nome do novo
(só letras sem acento, números, ponto, hífen ou sublinhado, de 3 a 30) e a senha duas vezes (ela NÃO aparece na tela enquanto você digita) e grava.
Funciona com o sistema aberto ou fechado; a pessoa já pode entrar com o usuário novo.

Todos os usuários veem e fazem as mesmas coisas no sistema (não há perfis de acesso). Não apaga nem muda usuário nenhum e nunca mostra nem guarda a senha em
texto (só o hash, como o login). Cada usuário criado fica anotado na tela Atividade (Configurações). Para trocar a senha de quem esqueceu, use o Redefinir Senha.bat.

Opções (para quem sabe usar a linha de comando): --usuario NOME pula a pergunta do nome.
"""
import argparse
import datetime
import getpass
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import database  # noqa: E402
from app.auth import MINIMO_SENHA, hash_senha, problema_na_senha_nova  # noqa: E402
from app.utils.apresentacao import arquivo_da_atividade  # noqa: E402
from tools.redefinir_senha import listar_usuarios, pedir_senha_nova  # noqa: E402

NOME_VALIDO = re.compile(r"^[A-Za-z0-9._-]{3,30}$")


def problema_no_nome(nome, usuarios):
    """Mensagem do problema com o nome do usuário novo, ou None se pode criar."""
    if not NOME_VALIDO.fullmatch(nome or ""):
        return "O nome do usuário precisa ter de 3 a 30 caracteres, só letras sem acento, números, ponto, hífen ou sublinhado (sem espaço). Ex.: maria, joao.silva"
    if any(nome.lower() == existente.lower() for existente, _ in usuarios):
        return f"Já existe o usuário {nome}. Para trocar a senha dele, use o Redefinir Senha.bat."
    return None


def anotar_na_atividade(nome_usuario):
    """Uma linha no registro da Atividade, no mesmo formato que o sistema usa, para a tela Atividade mostrar. Nunca atrapalha a criação: se não der para escrever, só segue."""
    agora = datetime.datetime.now()
    linha = f"{agora:%Y-%m-%d %H:%M:%S},{agora.microsecond // 1000:03d} WARNING [ATIVIDADE] [por: ] Usuário {nome_usuario} criado pelo Criar Usuario.bat, no computador do sistema.\n"
    try:
        pasta = database.DATA_DIR / "logs"
        pasta.mkdir(parents=True, exist_ok=True)
        with open(arquivo_da_atividade(pasta), "a", encoding="utf-8") as f:
            f.write(linha)
    except OSError:
        pass


def principal(argv=None, entrada=input, ler_senha=getpass.getpass, saida=print):
    """Devolve 0 se o usuário foi criado e 1 se não foi (e diz o porquê). Ctrl+C (ou a janela sem teclado) cancela sem alterar nada."""
    try:
        return _criar(argv, entrada, ler_senha, saida)
    except (KeyboardInterrupt, EOFError):
        saida("\nCancelado. Nada foi alterado.")
        return 1


def _criar(argv, entrada, ler_senha, saida):
    ap = argparse.ArgumentParser(description="Cria um usuário novo no sistema.")
    ap.add_argument("--usuario", default="", help="nome do usuário novo (se não for dado, o script pergunta)")
    args = ap.parse_args(argv)

    if not database.DB_PATH.exists():          # sem este teste o sqlite criaria um banco vazio no lugar
        saida(f"Não encontrei o banco de dados do sistema ({database.DB_PATH}). Abra o sistema uma vez (Iniciar Sistema de Locacao.bat) e rode este arquivo de novo.")
        return 1
    usuarios = listar_usuarios()
    if usuarios:
        saida("Usuários que já existem: " + ", ".join(nome + ("" if ativo else " (desativado)") for nome, ativo in usuarios))
    nome = (args.usuario or entrada("Nome do usuário novo: ")).strip()
    problema = problema_no_nome(nome, usuarios)
    if problema:
        saida(problema)
        saida("Nada foi alterado.")
        return 1
    senha = pedir_senha_nova(nome, ler_senha, saida)
    if senha is None:
        saida(f"Não consegui uma senha válida (pelo menos {MINIMO_SENHA} caracteres, as duas iguais). Nada foi alterado.")
        return 1
    assert problema_na_senha_nova(senha, nome) is None
    conn = database.get_connection()
    try:
        if conn.execute("SELECT 1 FROM usuarios WHERE nome_usuario=? COLLATE NOCASE", (nome,)).fetchone():   # criado por outro nesse meio-tempo
            saida(f"Já existe o usuário {nome}. Nada foi alterado.")
            return 1
        conn.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES (?, ?)", (nome, hash_senha(senha)))
        conn.commit()
    finally:
        conn.close()
    anotar_na_atividade(nome)
    saida(f"Pronto. O usuário {nome} foi criado e já pode entrar no sistema.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
