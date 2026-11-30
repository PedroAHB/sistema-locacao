"""A confirmação de quem apaga ou cancela vale também no servidor (COD-05 da análise do frontend de 16/11/2026).

Antes, a pergunta "Confirma o cancelamento desta conta?" só existia no JavaScript da tela (`data-confirma`, em `base.js`). Se o script não carregasse (rede ruim, arquivo bloqueado, navegador
antigo), o botão "Cancelar conta" ou "Excluir" gravava direto, sem pergunta nenhuma.

Agora o servidor só faz a ação de apagar ou cancelar se o pedido trouxer o campo `confirmado` com o valor `1`. Quem põe esse campo é o `base.js`, DEPOIS de a pessoa responder OK na janela de
confirmação; um clique sem script chega sem o campo, o servidor não faz nada e volta para a tela com o aviso de que a ação não foi confirmada. (Não é uma proteção contra um programa mal-intencionado,
que poderia mandar o campo sozinho; é a pergunta que não pode ser pulada por um defeito no navegador.)

Como usar numa rota nova que apaga, cancela ou desfaz (endereço terminado em /excluir, /cancelar ou /desfazer): `dependencies=[Depends(exigir_confirmacao)]` no decorador e `data-confirma` no
formulário da tela. Um teste (`tests/test_confirmacao_no_servidor.py`) falha se uma rota assim ficar sem a exigência.
"""
from fastapi import Form

CAMPO_DE_CONFIRMACAO = "confirmado"
MENSAGEM_DE_CONFIRMACAO_AUSENTE = ("Nada foi feito: a ação não foi confirmada. Clique no botão de novo e responda OK na janela que aparece. "
                                   "Se a janela não aparecer, recarregue a página (Ctrl + F5) e tente outra vez.")


class ConfirmacaoAusente(Exception):
    """O pedido de apagar, cancelar ou desfazer chegou sem o campo de confirmação; o servidor volta para a tela de onde veio, com o aviso, e não faz nada."""


def conferir_confirmacao(confirmado):
    """Levanta ConfirmacaoAusente se `confirmado` não é "1". Para as rotas que só às vezes pedem a confirmação (ex.: a troca de situação da OS, só quando é Cancelada)."""
    if (confirmado or "").strip() != "1":
        raise ConfirmacaoAusente()


def exigir_confirmacao(confirmado: str = Form("")):
    """Dependência das rotas que apagam, cancelam ou desfazem: `dependencies=[Depends(exigir_confirmacao)]`."""
    conferir_confirmacao(confirmado)
