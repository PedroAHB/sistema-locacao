"""Editar e excluir lançamentos do Caixa (aba Caixa de Contas e caixa).

Três tipos de linha aparecem no Caixa (a view v_fluxo_caixa, ver schema.sql):

- LANÇAMENTO AVULSO (tabela movimentacoes, sem conta): o que se lança à mão na aba Caixa. Tudo pode ser corrigido
  (tipo, valor, data, categoria, descrição) e ele pode ser excluído;
- PAGAMENTO DE CONTA (tabela movimentacoes, ligado a uma conta a receber ou a pagar): nasce ao registrar um pagamento
  na conta. Pode mudar valor, data e hora, forma de pagamento e quem pagou (o tipo segue a conta). Como o lançamento
  É o pagamento da conta, mudar ou excluir recalcula a conta (o que já foi pago, a data do pagamento e a situação:
  aberto, parcial ou pago) e, se a conta é de um contrato, o pagamento e a situação do contrato também;
- PAGAMENTO NO RELATÓRIO do contrato (o "valor pago" digitado no relatório de devolução): não é lançamento do Caixa
  (é lido do relatório). Não se edita aqui: o botão leva ao relatório, onde esse valor é corrigido.

Toda alteração ou exclusão exige um MOTIVO (app/validacao.py: validar_motivo); quem chama registra no log de atividades
quem mexeu, o que mudou e o motivo. Valor e data seguem as mesmas regras do passo 2.2 (app/validacao.py).

Cada função recebe a conexão, não grava commit (quem chama faz commit ou rollback) e devolve (mensagem de erro, info).
"""
from app.database import ate_alguem_gravar
from app.dinheiro import arredondar, centavos, quitado, reais, somar
from app.utils import (
    _contrato_aceita_conta, fmt_moeda, numero_do_contrato_sql, pago_a_mais_do_contrato, sincronizar_conta_receber_contrato, valor_disponivel_para_pagamento,
)
from app.validacao import (
    LIMITE_NOME, validar_data, validar_data_hora, validar_forma_pagamento, validar_motivo, validar_textos, validar_valor,
)

_CONTAS = {
    "conta_receber": ("contas_receber", "conta_receber_id", "entrada", "receber"),
    "conta_pagar": ("contas_pagar", "conta_pagar_id", "saida", "pagar"),
}


@ate_alguem_gravar
def resumo_do_caixa(conn, inicio=None, fim=None):
    """Entradas, saídas e saldo do caixa (a view v_fluxo_caixa: lançamentos e pagamentos dos relatórios de contrato), em reais, centavo por centavo: {"entradas", "saidas", "saldo"}. Com `inicio` e/ou
    `fim` ('AAAA-MM-DD', os dois dias entram), só o que caiu nesse período; sem nenhum, desde o começo. Só o DIA do lançamento conta (um pagamento de conta guarda a hora junto: o último dia
    do período não pode perdê-lo). É a única conta de "entradas" e "saldo" do Financeiro: os cartões do topo e o quadro "Resumo do caixa" da aba Caixa (MEL-07 da revisão geral de 10/11/2026)."""
    onde, parametros = ["1 = 1"], []
    if inicio:
        onde.append("substr(data, 1, 10) >= ?")
        parametros.append(inicio)
    if fim:
        onde.append("substr(data, 1, 10) <= ?")
        parametros.append(fim)
    somas = {"entrada": 0, "saida": 0}
    for linha in conn.execute(
        f"SELECT tipo, COALESCE(SUM(CAST(ROUND(valor * 100) AS INTEGER)), 0) AS centavos FROM v_fluxo_caixa WHERE {' AND '.join(onde)} GROUP BY tipo", parametros
    ).fetchall():
        somas[linha["tipo"]] = linha["centavos"]
    return {"entradas": reais(somas["entrada"]), "saidas": reais(somas["saida"]), "saldo": reais(somas["entrada"] - somas["saida"])}


def buscar_lancamento(conn, lancamento_id):
    """O lançamento do caixa (linha de movimentacoes) como dict, com `vinculo`: 'avulso', 'conta_receber' ou
    'conta_pagar'. None se não existe (o pagamento de um relatório de contrato não é uma movimentação)."""
    linha = conn.execute("SELECT * FROM movimentacoes WHERE id=?", (lancamento_id,)).fetchone()
    if not linha:
        return None
    m = dict(linha)
    m["vinculo"] = "conta_receber" if m["conta_receber_id"] else ("conta_pagar" if m["conta_pagar_id"] else "avulso")
    return m


def dados_da_conta(conn, lancamento):
    """A conta de um pagamento de conta, para a tela de edição explicar de onde vem o lançamento; None se avulso."""
    if lancamento["vinculo"] == "conta_receber":
        c = conn.execute(
            f"""SELECT cr.id, cr.descricao, cr.valor, cr.valor_pago, cr.status, cr.locacao_id, cl.nome AS parte,
                      {numero_do_contrato_sql("l")} AS contrato
               FROM contas_receber cr LEFT JOIN clientes cl ON cl.id = cr.cliente_id LEFT JOIN locacoes l ON l.id = cr.locacao_id
               WHERE cr.id=?""", (lancamento["conta_receber_id"],)).fetchone()
    elif lancamento["vinculo"] == "conta_pagar":
        c = conn.execute(
            """SELECT cp.id, cp.descricao, cp.valor, cp.valor_pago, cp.status, NULL AS locacao_id, f.razao_social AS parte,
                      NULL AS contrato
               FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id = cp.fornecedor_id WHERE cp.id=?""",
            (lancamento["conta_pagar_id"],)).fetchone()
    else:
        return None
    return dict(c) if c else None


def _recebido_nas_outras(conn, lancamento):
    """O que a conta do lançamento recebeu (ou pagou) nos OUTROS pagamentos dela, em reais."""
    _, coluna, tipo, _ = _CONTAS[lancamento["vinculo"]]
    return somar(
        r["valor"] for r in conn.execute(
            f"SELECT valor FROM movimentacoes WHERE {coluna}=? AND tipo=? AND id<>?",
            (lancamento[coluna], tipo, lancamento["id"])).fetchall()
    )


def _refazer_a_conta(conn, lancamento):
    """Depois de mudar ou excluir o pagamento de uma conta: o que ela já pagou, a data do último pagamento e a situação
    saem de novo dos pagamentos que sobraram. Conta de contrato também recalcula o contrato."""
    tabela, coluna, tipo, _ = _CONTAS[lancamento["vinculo"]]
    conta_id = lancamento[coluna]
    conta = conn.execute(f"SELECT valor, status{', locacao_id' if tabela == 'contas_receber' else ''} FROM {tabela} WHERE id=?",
                         (conta_id,)).fetchone()
    if not conta:
        return
    pagamentos = conn.execute(f"SELECT valor, data FROM movimentacoes WHERE {coluna}=? AND tipo=?", (conta_id, tipo)).fetchall()
    total = somar(p["valor"] for p in pagamentos)
    ultimo = max(((p["data"] or "")[:10] for p in pagamentos), default="") or None
    locacao_id = conta["locacao_id"] if tabela == "contas_receber" else None
    if locacao_id:
        # conta de contrato: o que foi pago e a situação saem do contrato inteiro (ver sincronizar_conta_receber_contrato)
        conn.execute(f"UPDATE {tabela} SET pagamento=? WHERE id=?", (ultimo, conta_id))
        sincronizar_conta_receber_contrato(conn, locacao_id)
        return
    if conta["status"] == "cancelado":
        situacao = "cancelado"
    else:
        situacao = "pago" if (pagamentos and quitado(total, conta["valor"])) else ("parcial" if centavos(total) > 0 else "aberto")
    conn.execute(f"UPDATE {tabela} SET valor_pago=?, status=?, pagamento=? WHERE id=?", (total, situacao, ultimo, conta_id))


def editar_lancamento(conn, lancamento_id, tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, motivo):
    """Corrige um lançamento do caixa. Num lançamento AVULSO valem tipo, valor, data (AAAA-MM-DD), categoria e
    descrição; num PAGAMENTO DE CONTA valem valor, data e hora (AAAA-MM-DDTHH:MM), forma de pagamento e quem pagou.
    Retorna (erro, info): `info` = {"lancamento": como era, "mudancas": [(campo, antes, depois)], "vinculo"}; sem
    nenhuma mudança, não grava nada e `mudancas` vem vazia."""
    m = buscar_lancamento(conn, lancamento_id)
    if not m:
        return "Lançamento não encontrado. Volte à lista e abra de novo.", None
    erro, motivo = validar_motivo(motivo)
    if erro:
        return erro, None
    erro = validar_valor(valor)
    if erro:
        return erro, None
    novo = {"valor": arredondar(valor)}
    if m["vinculo"] == "avulso":
        if tipo not in ("entrada", "saida"):
            return "Escolha se o lançamento é uma entrada ou uma saída.", None
        erro, dia = validar_data(data, "A data do lançamento")
        erro = erro or validar_textos(("A categoria", categoria, LIMITE_NOME), ("A descrição", descricao, LIMITE_NOME))
        if erro:
            return erro, None
        novo.update({"tipo": tipo, "data": dia, "categoria": (categoria or "").strip() or None,
                     "descricao": (descricao or "").strip() or None})
        if m["locacao_id"]:      # a saída que devolve ao cliente dinheiro pago a mais num contrato: continua saída e dentro do que o contrato tem a devolver
            erro = _conferir_a_devolucao_ao_cliente(conn, m, tipo, novo["valor"])
            if erro:
                return erro, None
    else:
        erro, momento = validar_data_hora(data, "A data do pagamento")
        if not erro and not momento:
            erro = "Informe a data e a hora do pagamento."
        if not erro:
            erro, forma_pagamento = validar_forma_pagamento(forma_pagamento, m["forma_pagamento"])
        erro = erro or validar_textos(("O nome de quem pagou", responsavel, LIMITE_NOME))
        if erro:
            return erro, None
        novo.update({"data": momento, "forma_pagamento": forma_pagamento,
                     "responsavel": (responsavel or "").strip() or None})
        if centavos(novo["valor"]) != centavos(m["valor"]):      # só o valor mexe na conta e no contrato
            erro = _conferir_o_valor_do_pagamento(conn, m, novo["valor"])
            if erro:
                return erro, None

    mudancas = [(campo, m[campo], depois) for campo, depois in novo.items() if _diferente(campo, m[campo], depois)]
    info = {"lancamento": m, "mudancas": mudancas, "vinculo": m["vinculo"], "motivo": motivo}
    if not mudancas:
        return None, info
    conn.execute(
        f"UPDATE movimentacoes SET {', '.join(f'{campo}=?' for campo, _, _ in mudancas)} WHERE id=?",
        [depois for _, _, depois in mudancas] + [lancamento_id],
    )
    if m["vinculo"] != "avulso":
        _refazer_a_conta(conn, m)
    elif m["locacao_id"]:
        sincronizar_conta_receber_contrato(conn, m["locacao_id"])      # a devolução mudou o que o contrato tem de pago
    return None, info


def _conferir_a_devolucao_ao_cliente(conn, m, tipo, valor):
    """Uma saída ligada a um contrato é a devolução de dinheiro pago a mais (registrar_devolucao_ao_cliente): segue sendo saída e não passa do que o contrato tem a
    mais para devolver, contando esta devolução como se não existisse."""
    if tipo != "saida":
        return "Esta saída é a devolução ao cliente de dinheiro pago a mais num contrato, por isso continua sendo saída. Para desfazê-la, exclua o lançamento."
    pode = reais(centavos(pago_a_mais_do_contrato(conn, m["locacao_id"])) + centavos(m["valor"]))
    if centavos(valor) > centavos(pode):
        return (f"O valor passa do que o contrato tem a mais para devolver: esta devolução pode ir até {fmt_moeda(pode)}. "
                "Se o cliente recebeu mais, o contrato passa a ter dinheiro a menos do que vale.")
    return None


def _momento(texto):
    """'AAAA-MM-DD' vale meia-noite do dia; data e hora ficam até os minutos (os segundos de um pagamento registrado
    sem data não contam como mudança)."""
    texto = texto or ""
    return texto + " 00:00" if len(texto) == 10 else texto[:16]


def _diferente(campo, antes, depois):
    if campo == "valor":
        return centavos(antes) != centavos(depois)
    if campo == "data":
        return _momento(antes) != _momento(depois)
    return (antes or None) != (depois or None)


def _conferir_o_valor_do_pagamento(conn, m, valor):
    """O novo valor de um pagamento de conta não pode fazer a conta (nem o contrato dela) passar do que vale."""
    tabela, coluna, _tipo, nome = _CONTAS[m["vinculo"]]
    conta = conn.execute(
        f"SELECT valor{', locacao_id' if tabela == 'contas_receber' else ''} FROM {tabela} WHERE id=?", (m[coluna],)).fetchone()
    if not conta:
        return None
    if tabela == "contas_receber" and conta["locacao_id"]:
        erro, _ = _contrato_aceita_conta(conn, conta["locacao_id"])
        if erro:
            return erro
        # o que o contrato ainda comporta, já contando este pagamento como se não existisse
        disponivel = reais(centavos(valor_disponivel_para_pagamento(conn, conta["locacao_id"])) + centavos(m["valor"]))
        if centavos(valor) > centavos(disponivel):
            return (f"O valor passa do que o contrato comporta: este pagamento pode ir até {fmt_moeda(disponivel)}, "
                    "contando o que já foi pago em relatórios e em outras contas dele.")
    outros = _recebido_nas_outras(conn, m)
    cabe = reais(max(centavos(conta["valor"]) - centavos(outros), 0))
    if centavos(valor) > centavos(cabe):
        verbo = "receber" if nome == "receber" else "pagar"
        return (f"O valor passa do que a conta comporta: este pagamento pode ir até {fmt_moeda(cabe)} "
                f"(a conta vale {fmt_moeda(conta['valor'])} e os outros pagamentos dela somam {fmt_moeda(outros)}). "
                f"Para {verbo} mais, aumente o valor da conta primeiro.")
    return None


def excluir_lancamento(conn, lancamento_id, motivo):
    """Exclui um lançamento do caixa de vez. Num pagamento de conta, o pagamento é desfeito: a conta volta a ficar em
    aberto ou parcial (e o contrato dela é recalculado). Retorna (erro, info) com info = {"lancamento", "vinculo",
    "motivo"}."""
    m = buscar_lancamento(conn, lancamento_id)
    if not m:
        return "Lançamento não encontrado. Volte à lista e abra de novo.", None
    erro, motivo = validar_motivo(motivo)
    if erro:
        return erro, None
    conn.execute("DELETE FROM movimentacoes WHERE id=?", (lancamento_id,))
    if m["vinculo"] != "avulso":
        _refazer_a_conta(conn, m)
    elif m["locacao_id"]:
        sincronizar_conta_receber_contrato(conn, m["locacao_id"])      # excluir a devolução ao cliente: o pagamento a mais volta a aparecer no contrato
    return None, {"lancamento": m, "vinculo": m["vinculo"], "motivo": motivo}
