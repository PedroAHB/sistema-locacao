"""Restaurar um backup do banco de dados, no computador onde o sistema fica (computador novo, ou o de sempre com o banco com problema).

Uso: dê duplo clique em "Restaurar Backup.bat" (na pasta Ferramentas, dentro da pasta do sistema), com o sistema FECHADO (a janela preta). Ele mostra os backups, pergunta qual usar
(ou aceita o caminho de um arquivo, por exemplo o do pendrive), CONFERE o escolhido (arquivo inteiro e selo de conferência) e troca o banco pelo dele.

Faz os passos que dão trabalho e que o passo a passo manual esquecia: o banco de agora NÃO é apagado (fica na pasta data com o nome locacao_com_problema_AAAAMMDD_HHMMSS.db) e os
arquivos auxiliares dele (locacao.db-wal e locacao.db-shm) vão junto, para não ficarem ao lado do banco restaurado (um desses arquivos esquecidos estraga a restauração: o banco
fica "malformed" ou traz dados misturados do banco velho). Os usuários e as senhas voltam a ser os do backup; a cópia baixada ou levada no pendrive não tem as senhas, e aí ele diz para
criar senhas novas no "Redefinir Senha.bat".

Opções (para quem sabe usar a linha de comando): --arquivo CAMINHO usa esse arquivo sem perguntar qual; --sim não pergunta a confirmação.
"""
import argparse
import datetime
import http.client
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import backup as backups  # noqa: E402
from app import database  # noqa: E402

PORTA_DO_SISTEMA = 8740
QUANTOS_MOSTRAR = 10
SUFIXOS_DO_BANCO = ("", "-wal", "-shm", "-journal")
TIPOS = (("antes-", "feito antes de uma atualização do programa"), ("manual", "feito pelo botão Gerar backup agora"), ("pendrive", "cópia para o pendrive"), ("exportacao", "exportado para levar a outro computador"),
         ("pre_importacao", "guardado antes de importar outro backup"), ("ao-fechar", "feito ao fechar o sistema"))


class RestauroRecusado(Exception):
    """Um motivo que a pessoa entende para não restaurar (a mensagem é mostrada como está). Nada foi alterado, ou o que foi alterado já foi desfeito."""


def tipo_do_backup(nome):
    for inicio, texto in TIPOS:
        if f"locacao_{inicio}" in nome:
            return texto
    return "automático (feito pelo sistema)"


def quando_do_backup(arquivo):
    """A data e a hora do backup: pelo carimbo no nome do arquivo e, se não tiver, pela data do arquivo."""
    import re
    m = re.search(r"(\d{8})_(\d{6})(?:\.db)?$", Path(arquivo).stem)
    if m:
        try:
            return datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    return datetime.datetime.fromtimestamp(Path(arquivo).stat().st_mtime)


def listar_backups(pasta, quantidade=QUANTOS_MOSTRAR):
    """Os backups (.db) da pasta, do mais novo ao mais velho."""
    pasta = Path(pasta)
    if not pasta.is_dir():
        return []
    return sorted((p for p in pasta.glob("*.db") if p.is_file()), key=quando_do_backup, reverse=True)[:quantidade]


def situacao_do_backup(arquivo):
    """(pode_usar, texto) do arquivo: inteiro, com as tabelas do sistema, sem nada que não seja dele e com o selo de conferência batendo. Um backup de versão antiga (sem selo) pode ser usado, com o aviso."""
    arquivo = Path(arquivo)
    if not arquivo.is_file():
        return False, "o arquivo não existe"
    if not backups.arquivo_integro(arquivo):
        return False, "DANIFICADO: não passou na conferência de integridade (não use)"
    if not backups._tem_as_tabelas_do_sistema(arquivo):
        return False, "não parece um backup deste sistema (faltam as tabelas principais)"
    de_fora = backups.objetos_de_fora_do_esquema(arquivo)
    if de_fora:
        return False, f"ALTERADO: tem partes que não são do sistema ({', '.join(de_fora[:3])}) (não use)"
    estado, _detalhe = backups.conferir_selo(arquivo)
    if estado == "nao_confere":
        return False, "ALTERADO: o selo de conferência não bate com o conteúdo (não use)"
    if estado == "ilegivel":
        return False, "DANIFICADO: alguma tabela não pode ser lida por inteiro (não use)"
    if estado == "sem_selo":
        return True, "ok (é de uma versão antiga e não tem selo: só a estrutura foi conferida)"
    return True, "ok (inteiro e com o selo conferido)"


def sistema_aberto(porta=None):
    """O sistema está de pé neste computador agora? (Pergunta ao /saude; trocar o banco com ele aberto é pedir problema.)"""
    porta = int(porta or os.environ.get("LOCACAO_PORTA") or PORTA_DO_SISTEMA)
    try:
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=1.5)
        try:
            c.request("GET", "/saude")
            r = c.getresponse()
            return json.loads(r.read().decode("utf-8", "replace")).get("sistema") == "locacao"
        finally:
            c.close()
    except (OSError, ValueError, http.client.HTTPException):
        return False


def _nome_do_antigo(banco, carimbo):
    return banco.with_name(f"locacao_com_problema_{carimbo}.db")


def _desfazer(movidos):
    """Devolve ao lugar o que já tinha sido guardado. Devolve a lista do que NÃO foi possível devolver (vazia se tudo voltou)."""
    ficaram = []
    for origem, destino in reversed(movidos):
        try:
            os.replace(destino, origem)
        except OSError:
            ficaram.append(destino)
    return ficaram


def _situacao_depois_de_desfazer(ficaram, guardado):
    """A frase final de uma recusa: a verdade sobre o banco de antes (voltou ao lugar, ou ficou guardado com outro nome)."""
    if not ficaram:
        return "Nada foi alterado."
    return (f"Atenção: não consegui devolver o banco de antes ao lugar. Ele está guardado, inteiro, na pasta data com o nome {guardado.name}: para voltar a usá-lo, "
            "renomeie esse arquivo para locacao.db.")


def restaurar(arquivo, banco=None, agora=None):
    """Troca o banco por `arquivo`. Devolve {"guardado": Path do banco anterior (ou None se não havia), "quando": data e hora do backup, "selo": situação do selo}.
    Levanta RestauroRecusado se não deu (e desfaz o que já tinha mexido). Passos: confere o backup; copia para um arquivo ao lado do banco, confere a cópia e apaga dela os logins; guarda o banco de
    agora e os arquivos auxiliares dele (-wal, -shm) com o mesmo nome novo; coloca a cópia no lugar do banco."""
    arquivo = Path(arquivo)
    banco = Path(banco) if banco else database.DB_PATH
    pode, texto = situacao_do_backup(arquivo)
    if not pode:
        raise RestauroRecusado(f"Não vou usar este arquivo: {texto}.")
    banco.parent.mkdir(parents=True, exist_ok=True)
    copia = banco.with_name(banco.name + ".restaurando")
    for sufixo in SUFIXOS_DO_BANCO:                                  # uma tentativa anterior que parou no meio
        Path(str(copia) + sufixo).unlink(missing_ok=True)
    try:
        shutil.copyfile(arquivo, copia)
        backups.gravar_no_disco(copia)
    except OSError as erro:
        copia.unlink(missing_ok=True)
        if getattr(erro, "errno", None) == 28 or getattr(erro, "winerror", None) in (39, 112):
            raise RestauroRecusado("O computador está sem espaço para copiar o backup. Libere espaço e tente de novo. Nada foi alterado.") from erro
        raise RestauroRecusado(f"Não consegui copiar o backup para a pasta do sistema ({erro}). Nada foi alterado.") from erro
    pode_copia, texto_copia = situacao_do_backup(copia)
    if not pode_copia:
        copia.unlink(missing_ok=True)
        raise RestauroRecusado(f"A cópia do backup saiu com defeito ({texto_copia}). Nada foi alterado: tente de novo ou use outro backup.")
    selo = backups.conferir_selo(copia)[0]
    try:                                                             # depois de conferir o selo: apagar os logins muda o conteúdo da cópia
        conn = sqlite3.connect(copia)
        try:
            backups.apagar_os_logins(conn)
        finally:
            conn.close()
        backups.gravar_no_disco(copia)
    except (OSError, sqlite3.Error) as erro:
        for sufixo in SUFIXOS_DO_BANCO:
            Path(str(copia) + sufixo).unlink(missing_ok=True)
        raise RestauroRecusado(f"Não consegui preparar a cópia do backup ({erro}). Nada foi alterado.") from erro

    carimbo = (agora or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
    guardado = _nome_do_antigo(banco, carimbo)
    numero = 2
    while any(Path(str(guardado) + sufixo).exists() for sufixo in SUFIXOS_DO_BANCO):             # nunca por cima de um banco que já foi guardado antes
        guardado = _nome_do_antigo(banco, f"{carimbo}_{numero}")
        numero += 1
    movidos = []                                                      # [(de, para)] para poder desfazer
    try:
        for sufixo in SUFIXOS_DO_BANCO:
            origem = Path(str(banco) + sufixo)
            if origem.exists():
                destino = Path(str(guardado) + sufixo)
                os.replace(origem, destino)
                movidos.append((origem, destino))
        os.replace(copia, banco)
    except OSError as erro:
        situacao = _situacao_depois_de_desfazer(_desfazer(movidos), guardado)
        copia.unlink(missing_ok=True)
        if isinstance(erro, PermissionError) or getattr(erro, "winerror", None) in (5, 32, 33):
            raise RestauroRecusado("O arquivo do banco está em uso por outro programa (o sistema aberto, um antivírus ou um programa de cópia de segurança). Feche-o e tente de novo. "
                                   f"{situacao}") from erro
        raise RestauroRecusado(f"Não consegui trocar o banco ({erro}). {situacao}") from erro
    if not backups.arquivo_integro(banco):                           # não deveria acontecer: a cópia foi conferida; mas se acontecer, volta ao que era
        banco.unlink(missing_ok=True)
        ficaram = _desfazer(movidos)
        raise RestauroRecusado("Depois da troca o banco não passou na conferência. "
                               + ("Voltei ao banco que havia antes: nada foi alterado." if not ficaram else _situacao_depois_de_desfazer(ficaram, guardado)))
    return {"guardado": guardado if movidos else None, "quando": quando_do_backup(arquivo), "selo": selo}


def _tamanho_em_texto(arquivo):
    return f"{Path(arquivo).stat().st_size / 1_000_000:.1f} MB".replace(".", ",")


def escolher(backups_da_pasta, pedido, situacoes, saida):
    """O backup escolhido: o número da lista, o caminho de um arquivo, ou (vazio) o mais novo que está ok. None se não deu."""
    pedido = (pedido or "").strip().strip('"').strip("'")
    if not pedido:
        for arquivo in backups_da_pasta:
            if situacoes[arquivo][0]:
                return arquivo
        return None
    if pedido.isdigit() and 1 <= int(pedido) <= len(backups_da_pasta):
        return backups_da_pasta[int(pedido) - 1]
    caminho = Path(pedido)
    if caminho.is_file():
        return caminho
    saida(f"Não achei esse arquivo: {pedido}")
    return None


def principal(argv=None, entrada=input, saida=print, banco=None, pasta_de_backups=None):
    """Devolve 0 se restaurou e 1 se não restaurou (e diz o porquê). Ctrl+C (ou a janela sem teclado) cancela sem alterar nada."""
    try:
        return _restaurar(argv, entrada, saida, banco, pasta_de_backups)
    except (KeyboardInterrupt, EOFError):
        saida("\nCancelado. Nada foi alterado.")
        return 1


def _restaurar(argv, entrada, saida, banco, pasta_de_backups):
    ap = argparse.ArgumentParser(description="Troca o banco de dados do sistema pelo de um backup.")
    ap.add_argument("--arquivo", default="", help="o arquivo de backup a usar (se não for dado, o script mostra a lista e pergunta)")
    ap.add_argument("--sim", action="store_true", help="não pergunta a confirmação")
    args = ap.parse_args(argv)
    banco = Path(banco) if banco else database.DB_PATH
    pasta = Path(pasta_de_backups) if pasta_de_backups else backups.BACKUP_DIR

    saida("=" * 60)
    saida(" Restaurar um backup")
    saida("=" * 60)
    if sistema_aberto():
        saida("O sistema está aberto neste computador. Feche a janela preta dele (e espere ela sumir) e abra este arquivo de novo.")
        return 1

    lista = listar_backups(pasta)
    situacoes = {}
    if args.arquivo:
        escolhido = Path(args.arquivo.strip().strip('"'))
        if not escolhido.is_file():
            saida(f"Não achei esse arquivo: {escolhido}")
            return 1
    else:
        if lista:
            saida(f"Os {len(lista)} backups mais novos da pasta {pasta} (conferindo cada um...):")
            for i, arquivo in enumerate(lista, 1):
                situacoes[arquivo] = situacao_do_backup(arquivo)
                q = quando_do_backup(arquivo)
                saida(f"  {i}) {q:%d/%m/%Y %H:%M}  {_tamanho_em_texto(arquivo):>8}  {tipo_do_backup(arquivo.name)} — {situacoes[arquivo][1]}")
        else:
            saida(f"Não achei backups na pasta {pasta}.")
        saida("")
        saida("Se o backup está num pendrive ou HD externo, digite o caminho completo do arquivo (dica: arraste o arquivo para esta janela).")
        pedido = entrada("Digite o número do backup, ou o caminho do arquivo, ou aperte Enter para usar o mais novo que está ok: ")
        escolhido = escolher(lista, pedido, situacoes, saida)
        if escolhido is None:
            saida("Não escolhi nenhum backup. Nada foi alterado.")
            return 1

    pode, texto = situacoes.get(escolhido) or situacao_do_backup(escolhido)
    quando = quando_do_backup(escolhido)
    saida("")
    saida(f"Backup escolhido: {escolhido.name}")
    saida(f"  Feito em {quando:%d/%m/%Y às %H:%M} ({_tamanho_em_texto(escolhido)}): {texto}")
    if not pode:
        saida("Este backup não pode ser usado. Nada foi alterado.")
        return 1
    sem_senha = backups.contas_sem_senha(escolhido)
    if sem_senha:
        saida("  Este backup é uma cópia que saiu do computador e, por segurança, NÃO traz as senhas: depois de restaurar será preciso criar uma senha nova para cada usuário.")
    saida("")
    saida("Isto troca os dados de agora pelos deste backup. Nada é apagado: o banco de agora fica na pasta data com o nome locacao_com_problema_(data e hora).db.")
    saida(f"Tudo o que foi lançado DEPOIS de {quando:%d/%m/%Y às %H:%M} precisa ser lançado de novo.")
    if not args.sim and entrada("Digite SIM para trocar: ").strip().lower() != "sim":
        saida("Cancelado. Nada foi alterado.")
        return 1

    try:
        resultado = restaurar(escolhido, banco)
    except RestauroRecusado as erro:
        saida("")
        saida(str(erro))
        return 1
    saida("")
    saida("Pronto: o backup foi colocado no lugar do banco.")
    if resultado["guardado"]:
        saida(f"O banco que havia antes foi guardado como {resultado['guardado'].name} (na pasta data).")
    if sem_senha:
        saida(f"Este backup não traz as senhas. Antes de entrar, abra o Redefinir Senha.bat (nesta mesma pasta) e crie uma senha nova para: {', '.join(sem_senha)}.")
    else:
        saida("Os usuários e as senhas são os do backup. Por segurança, todos precisam entrar de novo com a senha.")
    saida("Agora abra o sistema (Iniciar Sistema de Locacao.bat), entre e confira os dados.")
    saida(f"Lembre: o que foi lançado depois de {resultado['quando']:%d/%m/%Y às %H:%M} precisa ser lançado de novo.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
