"""Migrações numeradas do banco de dados.

Uma "migração" é uma mudança no banco que se faz UMA vez e fica registrada: o número da última já feita fica dentro do próprio arquivo do banco (`PRAGMA user_version`).
Ao abrir o sistema, ou ao importar um backup, as migrações de número maior que o do arquivo rodam em ordem; cada uma é tudo-ou-nada (se der erro no meio, o que ela
fez é desfeito, o número não avança e o sistema não abre com o banco pela metade).

- Até a versão 4 é o "legado": colunas e tabelas novas (`ensure_schema_upgrades` e `schema.sql`, que rodam inteiros em toda abertura e são seguros de repetir) e a
  o recálculo da cobrança das devoluções (versão 3). Isso não mudou.
- Da versão 5 em diante, cada mudança nova de dados ou de tabela entra aqui como a próxima da lista de `migracoes()`, com um número, um título que diz o que muda e uma
  função que recebe a conexão e é segura de repetir (se alguém a rodar de novo, não faz nada de novo). Nunca mude o número nem o que uma migração já publicada faz:
  corrija com uma migração nova. Os bancos que já passaram dela não a rodam outra vez, e os que ainda não passaram (um backup antigo) a rodam como ela era.
"""
import logging
from collections import namedtuple

_log = logging.getLogger("locacao")

Migracao = namedtuple("Migracao", "numero titulo funcao")
VERSAO_DO_LEGADO = 4        # o `user_version` que o banco já tinha antes de as migrações serem numeradas aqui


def migracoes():
    """A lista, em ordem, de TODAS as migrações numeradas (a partir da 5). É função, e não lista pronta, porque as migrações moram em database.py, que importa este módulo."""
    from app import database as bd
    return [
        Migracao(5, "tirar do fim do endereço a cidade que já está no campo Cidade (clientes migrados)", bd._tirar_cidade_repetida_do_endereco),
        Migracao(6, "passar o CEP escrito no fim do endereço para o campo CEP (clientes migrados)", bd._tirar_cep_de_dentro_do_endereco),
        Migracao(7, "trocar a palavra None por (em branco) nos detalhes da Fila de revisão", bd._tirar_none_das_pendencias),
        Migracao(8, "mandar para a Fila de revisão os contratos migrados sem nenhum item", bd._mandar_contratos_sem_itens_para_a_fila),
        Migracao(9, "deixar os acessórios (preço único) sem preço de locação, sem tipo de cobrança e sem quantidade total", bd._arrumar_dados_dos_acessorios),
        Migracao(10, "guardar de qual contrato é a devolução de dinheiro pago a mais ao cliente (coluna locacao_id do Caixa)", bd._ligar_devolucoes_ao_contrato),
    ]


def versao_atual():
    """O número da última migração: é o que um banco totalmente em dia guarda em `user_version`."""
    return migracoes()[-1].numero


def versao_do_banco(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def aplicar_migracoes(conn, lista=None):
    """Roda, em ordem, as migrações de número maior que o do banco. Cada uma é tudo-ou-nada: BEGIN, a função, o novo `user_version` e COMMIT juntos; se a função falha, ROLLBACK,
    o número fica onde estava e o erro sobe. Devolve os números aplicados agora. Um banco de uma versão MAIS NOVA que a deste sistema não é tocado (só avisa no log)."""
    lista = migracoes() if lista is None else lista
    versao = versao_do_banco(conn)
    if lista and versao > lista[-1].numero:
        _log.warning("[BANCO] o banco está na versão %s, mais nova que a deste sistema (%s): nenhuma migração foi aplicada.", versao, lista[-1].numero)
        return []
    aplicadas = []
    for m in lista:
        if m.numero <= versao:
            continue
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN")
        try:
            m.funcao(conn)
            conn.execute(f"PRAGMA user_version = {int(m.numero)}")
            conn.commit()
        except BaseException:
            conn.rollback()
            _log.error("[BANCO] a migração %s (%s) falhou: o banco ficou na versão %s.", m.numero, m.titulo, versao_do_banco(conn))
            raise
        _log.info("[BANCO] migração %s aplicada: %s", m.numero, m.titulo)
        aplicadas.append(m.numero)
    return aplicadas
