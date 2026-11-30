"""Ajuda dos testes de backup (selo, backup ao fechar, cópia para o pendrive, restaurar). Não é um teste: o nome não começa com "test".

    from tests.ajuda_backup import criar_banco, pasta_de_backups_de_teste

`criar_banco(caminho, clientes=N)` faz um banco do esquema atual (com as duas contas) e N clientes com texto; nunca toca o banco real.
`pasta_de_backups_de_teste(caso, banco)` faz app/backup.py usar `banco` e uma pasta de backups temporária, até o fim do teste `caso`; devolve a pasta.
"""
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest import mock

import app.backup as backup_mod
import app.database as database_mod

SENHAS_DE_TESTE = {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}


def criar_banco(caminho, clientes=0):
    caminho = Path(caminho)
    with mock.patch.dict(os.environ, SENHAS_DE_TESTE):
        database_mod.atualizar_esquema_do_arquivo(caminho)
    if clientes:
        conn = sqlite3.connect(caminho)
        conn.executemany("INSERT INTO clientes (nome, origem, observacoes) VALUES (?, 'sistema', ?)",
                         [(f"Cliente {i}", f"observacao longa e unica numero {i} do cliente de teste " * 3) for i in range(clientes)])
        conn.commit()
        conn.close()
    return caminho


def pasta_temporaria(caso):
    pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    caso.addCleanup(pasta.cleanup)
    return Path(pasta.name)


def pasta_de_backups_de_teste(caso, banco):
    pasta = Path(banco).parent / "backups"
    for alvo, valor in (("DB_PATH", Path(banco)), ("BACKUP_DIR", pasta)):
        patcher = mock.patch.object(backup_mod, alvo, valor)
        patcher.start()
        caso.addCleanup(patcher.stop)
    return pasta


def clientes(caminho):
    """Os nomes dos clientes de um arquivo de banco, em ordem (conexão fechada na hora)."""
    conn = sqlite3.connect(f"file:{Path(caminho).as_posix()}?immutable=1", uri=True)
    try:
        return [r[0] for r in conn.execute("SELECT nome FROM clientes ORDER BY id")]
    finally:
        conn.close()
