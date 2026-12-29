"""Redefinir a senha de um usuário, no computador onde o sistema fica (para quem esqueceu a senha de agora).

Uso: dê duplo clique em "Redefinir Senha.bat" (na pasta Ferramentas, dentro da pasta do sistema). Ele mostra os usuários, pergunta qual, pede a senha nova duas vezes (ela NÃO aparece
na tela enquanto você digita) e grava. Funciona com o sistema aberto ou fechado. Quem estava com essa conta aberta em algum computador é desconectado e
precisa entrar de novo com a senha nova.

Só mexe na senha de um usuário que já existe: não cria usuário, não apaga nada e nunca mostra nem guarda a senha em texto (só o hash, como o login).
Cada redefinição fica anotada na tela Atividade (Configurações). Se a conta estava bloqueada por tentativas erradas, o bloqueio acaba sozinho em poucos
minutos (ou ao reiniciar o sistema).

Opções (para quem sabe usar a linha de comando): --usuario NOME pula a pergunta do usuário.
"""
import argparse
import datetime
import getpass
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import database  # noqa: E402
from app.auth import MINIMO_SENHA, problema_na_senha_nova, redefinir_senha  # noqa: E402
from app.utils.apresentacao import arquivo_da_atividade  # noqa: E402

TENTATIVAS_DA_SENHA = 3


def listar_usuarios():
    """[(nome_usuario, ativo)] do banco em uso (nunca cria o banco: ver principal)."""
    conn = database.get_connection()
    try:
        return [(r["nome_usuario"], bool(r["ativo"])) for r in conn.execute("SELECT nome_usuario, ativo FROM usuarios ORDER BY id").fetchall()]
    finally:
        conn.close()


def anotar_na_atividade(nome_usuario, encerradas):
    """Uma linha no registro da Atividade, no mesmo formato que o sistema usa, para a tela Atividade mostrar. Nunca atrapalha a troca: se não der para escrever, só segue."""
    agora = datetime.datetime.now()
    linha = (f"{agora:%Y-%m-%d %H:%M:%S},{agora.microsecond // 1000:03d} WARNING [ATIVIDADE] [por: ] Senha de {nome_usuario} redefinida pelo Redefinir Senha.bat, no "
             f"computador do sistema: {encerradas} sessão(ões) da conta encerrada(s).\n")
    try:
        pasta = database.DATA_DIR / "logs"
        pasta.mkdir(parents=True, exist_ok=True)
        with open(arquivo_da_atividade(pasta), "a", encoding="utf-8") as f:
            f.write(linha)
    except OSError:
        pass


def escolher_usuario(usuarios, pedido, entrada, saida):
    """O usuário pelo nome (sem diferenciar maiúscula) ou pelo número da lista. None se a pessoa não escolheu um que exista."""
    nomes = [n for n, _ in usuarios]
    if not pedido:
        saida("Usuários do sistema:")
        for i, (nome, ativo) in enumerate(usuarios, 1):
            saida(f"  {i}) {nome}" + ("" if ativo else "   (conta desativada: a senha muda, mas ela continua desativada)"))
        pedido = entrada("Qual usuário? Digite o número ou o nome: ")
    pedido = (pedido or "").strip()
    if pedido.isdigit() and 1 <= int(pedido) <= len(nomes):
        return nomes[int(pedido) - 1]
    for nome in nomes:
        if nome.lower() == pedido.lower():
            return nome
    return None


def pedir_senha_nova(nome_usuario, ler_senha, saida):
    """Pede a senha nova duas vezes, até TENTATIVAS_DA_SENHA vezes. None se a pessoa desistiu ou errou todas."""
    for _ in range(TENTATIVAS_DA_SENHA):
        nova = ler_senha("Senha nova (não aparece na tela): ")
        problema = problema_na_senha_nova(nova, nome_usuario)
        if problema:
            saida(problema)
            continue
        if ler_senha("Repita a senha nova: ") != nova:
            saida("As duas senhas são diferentes. Vamos de novo.")
            continue
        return nova
    return None


def principal(argv=None, entrada=input, ler_senha=getpass.getpass, saida=print):
    """Devolve 0 se a senha foi redefinida e 1 se não foi (e diz o porquê). Ctrl+C (ou a janela sem teclado) cancela sem alterar nada."""
    try:
        return _redefinir(argv, entrada, ler_senha, saida)
    except (KeyboardInterrupt, EOFError):
        saida("\nCancelado. Nada foi alterado.")
        return 1


def _redefinir(argv, entrada, ler_senha, saida):
    ap = argparse.ArgumentParser(description="Redefine a senha de um usuário do sistema.")
    ap.add_argument("--usuario", default="", help="nome do usuário (se não for dado, o script pergunta)")
    args = ap.parse_args(argv)

    if not database.DB_PATH.exists():          # sem este teste o sqlite criaria um banco vazio no lugar
        saida(f"Não encontrei o banco de dados do sistema ({database.DB_PATH}). Rode este arquivo de dentro da pasta do sistema.")
        return 1
    usuarios = listar_usuarios()
    if not usuarios:
        saida("O banco não tem nenhum usuário. Abra o sistema uma vez (Iniciar Sistema de Locacao.bat) para ele criar as contas, e rode este arquivo de novo.")
        return 1
    nome = escolher_usuario(usuarios, args.usuario, entrada, saida)
    if not nome:
        saida("Não existe esse usuário. Nada foi alterado.")
        return 1
    nova = pedir_senha_nova(nome, ler_senha, saida)
    if nova is None:
        saida(f"Não consegui uma senha nova válida (pelo menos {MINIMO_SENHA} caracteres, as duas iguais). Nada foi alterado.")
        return 1
    encerradas = redefinir_senha(nome, nova)
    if encerradas is None:
        saida("Não encontrei a conta no banco. Nada foi alterado.")
        return 1
    anotar_na_atividade(nome, encerradas)
    saida(f"Pronto. A senha de {nome} foi trocada" + (f" e {encerradas} acesso(s) aberto(s) com essa conta foi(ram) encerrado(s)." if encerradas else "."))
    saida("Entre no sistema com a senha nova.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
