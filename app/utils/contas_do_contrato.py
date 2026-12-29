"""O dinheiro do contrato: valor realizado e exibido, contas a receber (uma ou várias por contrato), recebimentos, parcelas, saldo, vencimentos, contrato marcado
como não devolvido e exclusão de contrato ou de conta a receber.
"""

import json
from datetime import date, datetime

from app.database import ate_alguem_gravar, lembrar
from app.dinheiro import arredondar, centavos, centavos_sql, excede, quitado, reais, somar
from app.utils.apresentacao import FINANCEIRO_LABELS, fmt_moeda, numero_do_contrato
from app.utils.cobranca import calcular_valores_devolucoes, recalcular_valores_devolucoes, valor_do_contrato_com, valor_relatorio, contar_devolucoes_cobradas, item_em_cortesia
from app.utils.contratos import (
    acessorios_do_contrato, aplicar_restricao_por_financeiro, calcular_saldo_locacao, contrato_totalmente_devolvido, sincronizar_encerramento,
)


# ajustes manuais do status financeiro de um contrato do sistema — os demais (pago, parcial, pendente)
# são calculados dos pagamentos, ver sincronizar_conta_receber_contrato
STATUS_FINANCEIRO_MANUAIS = ("cortesia", "nao_aplicavel", "nao_recebido")

# categoria da saída do Caixa que devolve ao cliente o dinheiro pago a mais num contrato (ver registrar_devolucao_ao_cliente)
CATEGORIA_DEVOLUCAO_AO_CLIENTE = "Devolução ao cliente"


def lancar_entrada_no_caixa(conn, valor, data, descricao, forma_pagamento, responsavel, cliente_id, conta_receber_id):
    """Registra no Caixa o que entrou numa conta a receber (categoria "Locação", ligada ao cliente e à conta). `data` vazia vale "agora". Quem chama já conferiu e
    arredondou o valor e limpou os textos; esta função só grava (sem commit: quem chama fecha a transação)."""
    conn.execute(
        """INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel,
                                       relacionado_tipo, relacionado_id, conta_receber_id)
           VALUES ('entrada', ?, COALESCE(?, datetime('now','localtime')), 'Locação', ?, ?, ?, 'cliente', ?, ?)""",
        (valor, data, descricao, forma_pagamento, responsavel, cliente_id, conta_receber_id),
    )


# Quase nenhuma linha do Caixa tem contrato (só a devolução ao cliente), e por isso as estatísticas do SQLite dizem que o índice não separa nada: ele lia o Caixa INTEIRO a cada
# contrato. A dica (likelihood: "quase nenhuma linha passa") não muda o resultado, só faz ele usar o índice.
DO_CONTRATO_NO_CAIXA = "likelihood({0}locacao_id = ?, 0.0001)"


def devolvido_ao_cliente(conn, locacao_id):
    """O dinheiro que o contrato já devolveu ao cliente: as saídas do Caixa ligadas a ele (ver registrar_devolucao_ao_cliente)."""
    return somar(r["valor"] for r in conn.execute(f"SELECT valor FROM movimentacoes WHERE {DO_CONTRATO_NO_CAIXA.format('')} AND tipo='saida'", (locacao_id,)).fetchall())


def pagamento_registrado_no_contrato(conn, locacao_id):
    """Quanto já foi pago neste contrato: o "valor pago" dos relatórios dele mais o que entrou pelo
    Financeiro nas contas a receber dele (ver calcular_financeiro_locacao)."""
    return calcular_financeiro_locacao(conn, locacao_id)["valor_pago"]


def excluir_locacao(conn, locacao_id, confirmar_com_pagamento=False):
    """Exclui um contrato. Retorna a mensagem de erro, ou None se excluiu.

    - contrato com pagamento registrado só é excluído com confirmação explícita
      (`confirmar_com_pagamento`): o pagamento some do caixa junto, e sem essa confirmação a exclusão
      é recusada — o uso comum é corrigir o valor pago no relatório antes, ou marcar o contrato como
      "Cortesia"/"Não aplicável" (Situação do contrato) em vez de excluir; a confirmação existe para quem
      mesmo assim precisa desfazer um contrato lançado por engano, com pagamento e tudo. "Some do caixa"
      vale para as duas origens do pagamento: o "valor pago" dos relatórios sai com eles (apagados em
      cascata) e o que entrou pelo Financeiro nas contas a receber do contrato (as entradas de
      movimentacoes ligadas a elas) é APAGADO aqui, do mesmo jeito que excluir_conta_a_receber faz;
    - a conta a receber espelhada do contrato é CANCELADA junto (senão, sem o contrato, ela ficaria aberta
      como uma dívida "fantasma", editável e baixável como conta manual)."""
    if not conn.execute("SELECT 1 FROM locacoes WHERE id=?", (locacao_id,)).fetchone():
        return "Contrato não encontrado. Volte à lista e abra de novo."
    devolvido = devolvido_ao_cliente(conn, locacao_id)
    pago = reais(centavos(pagamento_registrado_no_contrato(conn, locacao_id)) + centavos(devolvido))      # o que entrou, mesmo que parte já tenha voltado ao cliente
    if pago > 0 and not confirmar_com_pagamento:
        sobre_devolucao = f" (e {fmt_moeda(devolvido)} já devolvidos ao cliente, que também sairiam do caixa)" if centavos(devolvido) > 0 else ""
        return (
            f"Este contrato tem {fmt_moeda(pago)} de pagamento registrado{sobre_devolucao} — excluí-lo apagaria esse recebimento do "
            "caixa. Se o pagamento foi lançado por engano, corrija o valor pago no relatório antes; se o contrato "
            'foi cancelado, marque-o como "Cortesia" ou "Não aplicável" (Situação do contrato) ou encerre-o. Se '
            "quiser mesmo assim excluir o contrato e apagar esse pagamento do caixa, marque a confirmação abaixo."
        )
    # locacao_itens e relatorios_devolucao têm ON DELETE CASCADE; revisao_pendente referencia locação/itens
    # por id sem FK (entidade genérica) — limpa manualmente para não deixar pendências órfãs.
    item_ids = [r["id"] for r in conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()]
    conn.execute("DELETE FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=?", (locacao_id,))
    if item_ids:
        marcas = ",".join("?" * len(item_ids))
        conn.execute(f"DELETE FROM revisao_pendente WHERE entidade_tipo='locacao_item' AND entidade_id IN ({marcas})", item_ids)
    # o dinheiro que entrou pelo Financeiro em QUALQUER conta a receber do contrato sai do caixa junto (a mesma
    # soma que pagamento_registrado_no_contrato confere acima); só entradas: saídas e movimentações que não são
    # dessas contas ficam como estão. Sem isso, o contrato e a conta sumiam mas a entrada ficava no caixa.
    conn.execute(
        "DELETE FROM movimentacoes WHERE tipo='entrada' AND conta_receber_id IN "
        "(SELECT id FROM contas_receber WHERE locacao_id=?)",
        (locacao_id,),
    )
    # e a devolução ao cliente de dinheiro desse contrato também: sem o recebimento, a saída ficaria no caixa sem explicação
    conn.execute("DELETE FROM movimentacoes WHERE tipo='saida' AND locacao_id=?", (locacao_id,))
    conn.execute(
        "UPDATE contas_receber SET status='cancelado', valor_pago=0, descricao=COALESCE(descricao, 'Contrato') || ' (contrato excluído)' "
        "WHERE locacao_id=? AND status <> 'cancelado'",
        (locacao_id,),
    )
    conn.execute("DELETE FROM locacoes WHERE id=?", (locacao_id,))
    return None


def recalcular_cobranca_do_contrato(conn, locacao_id):
    """Recalcula a cobrança de TODAS as devoluções já lançadas do contrato (o valor de cada uma depende da
    data de início e das devoluções anteriores) e devolve (n, antes, depois): quantas devoluções cobradas o
    contrato tem e o valor realizado antes e depois — para a tela poder avisar quando mudou."""
    n = contar_devolucoes_cobradas(conn, locacao_id)
    antes = calcular_financeiro_locacao(conn, locacao_id)["valor_realizado"]
    recalcular_valores_devolucoes(conn, locacao_id)
    return n, antes, calcular_financeiro_locacao(conn, locacao_id)["valor_realizado"]


def valor_realizado_do_contrato(conn, locacao_id, excluir_relatorio_id=None):
    """Soma do valor de cada relatório do contrato (valor_relatorio: o calculado de cada movimentação,
    ou o valor_manual quando definido), mais — no contrato marcado como "Não devolvido" — o que o equipamento que não voltou custa (cobranca_do_nao_devolvido).
    `excluir_relatorio_id` ignora UM relatório — o que está sendo editado, para trocar o valor dele pelo recalculado na tela."""
    relatorios = conn.execute(
        "SELECT id, tipo, valor_manual FROM relatorios_devolucao WHERE locacao_id=? AND id IS NOT ?",
        (locacao_id, excluir_relatorio_id),
    ).fetchall()
    movs_por_relatorio = {}
    for m in conn.execute(
        """SELECT rm.relatorio_id, rm.valor_calculado FROM relatorio_movimentacoes rm
           JOIN relatorios_devolucao r ON r.id = rm.relatorio_id WHERE r.locacao_id=?""",
        (locacao_id,),
    ).fetchall():
        movs_por_relatorio.setdefault(m["relatorio_id"], []).append(m)
    realizado = somar(valor_relatorio(r, movs_por_relatorio.get(r["id"], [])) for r in relatorios)
    return somar([realizado, cobranca_do_nao_devolvido(conn, locacao_id, excluir_relatorio_id)["total"]])


def cobranca_do_nao_devolvido(conn, locacao_id, excluir_relatorio_id=None):
    """O que o equipamento que NÃO voltou custa (ver _cobranca_do_nao_devolvido em cobranca.py): só o contrato marcado como "Não devolvido" (encerrado à mão, com peça
    ainda com o cliente) tem isso; nos demais, tudo zerado e sem refazer a conta de cobrança. Entra no valor realizado do contrato, na conta a receber e no faturamento."""
    c = conn.execute("SELECT origem, status_operacional, encerramento_automatico FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not c or c["origem"] != "sistema" or c["status_operacional"] != "encerrado" or c["encerramento_automatico"]:
        return {"total": 0.0, "por_item": {}, "extras": 0.0, "basicos": 0.0, "acessorios": 0.0, "data": None}
    return calcular_valores_devolucoes(conn, locacao_id, excluir_relatorio_id=excluir_relatorio_id)["nao_devolvido"]


def calcular_financeiro_locacao(conn, locacao_id):
    """Resumo financeiro do contrato, consolidado a partir dos relatórios já
    registrados — nunca armazenado, sempre somado na hora. Cada relatório entra
    com o valor de `valor_relatorio()` (respeita valor_manual quando definido),
    não só a soma bruta das movimentações.

    `valor_em_aberto` é o saldo das contas a receber do contrato (ver
    saldo_a_receber_do_contrato) — NÃO "valor_realizado menos valor_pago". A conta a
    receber nasce pelo valor do CONTRATO (valor_exibicao_locacao), não pelo que já foi
    calculado nos relatórios; um cliente pode pagar adiantado, antes de qualquer
    devolução — nesse caso valor_realizado ainda é 0, e "realizado − pago" ficaria
    negativo (bug real, já visto em produção), quando na verdade não falta nada
    receber. Sem nenhuma conta cadastrada (ex.: contrato fora do fluxo normal), fica 0."""
    valor_realizado = valor_realizado_do_contrato(conn, locacao_id)
    pago_relatorios = somar(
        r["valor_pago"] or 0
        for r in conn.execute("SELECT valor_pago FROM relatorios_devolucao WHERE locacao_id=?", (locacao_id,)).fetchall()
    )
    # reaproveita valor_pago_no_contrato (relatórios + Financeiro) em vez de repetir aqui a mesma
    # query de movimentacoes/contas_receber — o financeiro pago é o que sobra do total
    valor_pago = valor_pago_no_contrato(conn, locacao_id)
    pago_financeiro = somar([valor_pago, -pago_relatorios])
    return {
        "valor_realizado": valor_realizado,
        "valor_pago": valor_pago,
        "valor_pago_relatorios": pago_relatorios,
        "valor_pago_financeiro": pago_financeiro,
        "valor_em_aberto": saldo_a_receber_do_contrato(conn, locacao_id),
        "pago_a_mais": pago_a_mais_do_contrato(conn, locacao_id, pago=valor_pago, realizado=valor_realizado),
        "devolvido_ao_cliente": devolvido_ao_cliente(conn, locacao_id),
    }


def valor_pago_no_contrato(conn, locacao_id, excluir_relatorio_id=None):
    """Quanto já foi pago no contrato inteiro, somando os relatórios (campo "valor pago" de cada um) e
    o que entrou pelo Financeiro em qualquer conta a receber dele, MENOS o que já foi devolvido ao cliente
    (devolvido_ao_cliente): é o dinheiro que o contrato tem de fato. É a mesma soma de
    calcular_financeiro_locacao()["valor_pago"], mas podendo ignorar UM relatório específico
    (`excluir_relatorio_id`) para reavaliar o valor pago dele sem contar a própria contribuição antiga."""
    pago_relatorios = somar(
        r["valor_pago"] or 0 for r in conn.execute(
            "SELECT valor_pago FROM relatorios_devolucao WHERE locacao_id=? AND id IS NOT ?",
            (locacao_id, excluir_relatorio_id),
        ).fetchall()
    )
    pago_financeiro = somar(
        m["valor"] for m in conn.execute(
            """SELECT m.valor FROM movimentacoes m JOIN contas_receber c ON c.id = m.conta_receber_id
               WHERE c.locacao_id=? AND m.tipo='entrada'""", (locacao_id,)).fetchall()
    )
    return reais(max(centavos(somar([pago_relatorios, pago_financeiro])) - centavos(devolvido_ao_cliente(conn, locacao_id)), 0))


def pago_a_mais_do_contrato(conn, locacao_id, pago=None, realizado=None):
    """Quanto o cliente pagou além do que o contrato vale, e ainda não foi devolvido: o pago (já sem o que voltou ao cliente) menos o valor do contrato. Só nasce
    quando o contrato é devolvido por inteiro antes do prazo depois de o cliente já ter pago (o valor passa a ser o realizado, menor que o assinado) — todo outro
    caminho recusa um pagamento acima do contrato. Nunca é guardado: sai da conta de agora, então some sozinho quando o valor sobe de novo ou quando a devolução é
    registrada (registrar_devolucao_ao_cliente). Contrato de cortesia ou não aplicável não tem o que devolver. `pago` e `realizado` aceitam o que quem chama já calculou."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao or locacao["origem"] != "sistema" or locacao["status_financeiro"] in ("cortesia", "nao_aplicavel"):
        return 0.0
    valor = valor_exibicao_locacao(conn, locacao, realizado=realizado) or 0.0
    pago = valor_pago_no_contrato(conn, locacao_id) if pago is None else pago
    return reais(max(centavos(pago) - centavos(valor), 0))


def lancamentos_do_contrato(conn, locacao_id, limite=15):
    """Os últimos pagamentos e devoluções do contrato, do mais recente para o mais antigo: o que entrou pelas contas dele (Financeiro), o "valor pago" dos relatórios e o que
    voltou ao cliente. Lista de {"data", "tipo" ("entrada" ou "saida"), "valor", "origem", "forma", "quem"}. Serve para quem ficou sem resposta ao lançar um pagamento
    conferir se ele entrou antes de lançar de novo. O pagamento de um relatório traz a forma e quem pagou que foram informados nele (COR-05); se foi dividido ("parte em dinheiro,
    parte em PIX"), vira duas linhas: a fatia paga na outra forma e o resto na primeira — as duas somam o valor pago do relatório."""
    linhas = conn.execute(
        f"""SELECT m.data AS data, 'entrada' AS tipo, m.valor AS valor, 'Financeiro' AS origem, m.forma_pagamento AS forma, m.responsavel AS quem, m.id AS ordem, 0 AS fatia
           FROM movimentacoes m JOIN contas_receber c ON c.id = m.conta_receber_id WHERE c.locacao_id = ? AND m.tipo = 'entrada'
           UNION ALL
           SELECT m.data, 'saida', m.valor, 'Devolução ao cliente', m.forma_pagamento, m.responsavel, m.id, 0
           FROM movimentacoes m WHERE {DO_CONTRATO_NO_CAIXA.format("m.")} AND m.tipo = 'saida'
           UNION ALL
           SELECT COALESCE(r.data_hora_devolucao, r.criado_em), 'entrada', ROUND(r.valor_pago - COALESCE(r.parte_outra_forma, 0), 2), 'No relatório ' || r.numero,
                  r.forma_pagamento, r.quem_pagou, -r.id, 0
           FROM relatorios_devolucao r WHERE r.locacao_id = ? AND r.valor_pago > 0
           UNION ALL
           SELECT COALESCE(r.data_hora_devolucao, r.criado_em), 'entrada', r.parte_outra_forma, 'No relatório ' || r.numero, r.outra_forma_pagamento, r.quem_pagou, -r.id, 1
           FROM relatorios_devolucao r WHERE r.locacao_id = ? AND r.valor_pago > 0 AND r.parte_outra_forma > 0
           ORDER BY data DESC, ordem DESC, fatia LIMIT ?""",
        (locacao_id, locacao_id, locacao_id, locacao_id, limite),
    ).fetchall()
    return [{k: l[k] for k in ("data", "tipo", "valor", "origem", "forma", "quem")} for l in linhas]


@ate_alguem_gravar
def contratos_com_pagamento_a_mais(conn):
    """Os contratos que têm pagamento a mais para devolver ao cliente (ver pago_a_mais_do_contrato), do maior valor para o menor: lista de
    {"id", "numero", "cliente", "valor"}. Uma consulta separa os candidatos — o pago (sem o que já voltou ao cliente) passa de tudo o que o contrato tem em conta a
    receber, ou o contrato foi todo dividido em contas à mão e tem pago — e só neles a conta exata é refeita: contrato sem pagamento a mais custa só a consulta.
    Cada soma é feita uma vez para todos os contratos (e não uma vez por contrato): o tempo cresce com o histórico, e não com o quadrado dele."""
    candidatos = conn.execute(
        """WITH nos_relatorios AS MATERIALIZED (SELECT locacao_id, SUM(valor_pago) AS v FROM relatorios_devolucao GROUP BY locacao_id),
                no_financeiro AS MATERIALIZED (SELECT c.locacao_id, SUM(m.valor) AS v FROM movimentacoes m JOIN contas_receber c ON c.id = m.conta_receber_id
                                               WHERE m.tipo = 'entrada' AND c.locacao_id IS NOT NULL GROUP BY c.locacao_id),
                devolvido AS MATERIALIZED (SELECT locacao_id, SUM(valor) AS v FROM movimentacoes WHERE tipo = 'saida' AND locacao_id IS NOT NULL GROUP BY locacao_id),
                contas AS MATERIALIZED (SELECT locacao_id, SUM(valor) AS v, MAX(automatica = 1 AND valor > 0) AS tem_automatica
                                        FROM contas_receber WHERE status <> 'cancelado' AND locacao_id IS NOT NULL GROUP BY locacao_id),
                pagos AS MATERIALIZED (SELECT l.id, l.numero_contrato, l.numero_original, l.numero_sistema, l.cliente_id,
                                              COALESCE(r.v, 0) + COALESCE(f.v, 0) - COALESCE(d.v, 0) AS pago
                                       FROM locacoes l LEFT JOIN nos_relatorios r ON r.locacao_id = l.id LEFT JOIN no_financeiro f ON f.locacao_id = l.id
                                       LEFT JOIN devolvido d ON d.locacao_id = l.id
                                       WHERE l.origem = 'sistema' AND l.status_financeiro NOT IN ('cortesia', 'nao_aplicavel'))
           SELECT p.id, p.numero_contrato, p.numero_original, p.numero_sistema, cl.nome AS cliente
           FROM pagos p LEFT JOIN contas c ON c.locacao_id = p.id LEFT JOIN clientes cl ON cl.id = p.cliente_id
           WHERE p.pago > 0.004 AND (p.pago > COALESCE(c.v, 0) + 0.004 OR NOT COALESCE(c.tem_automatica, 0))"""
    ).fetchall()
    achados = []
    for c in candidatos:
        a_mais = pago_a_mais_do_contrato(conn, c["id"])
        if centavos(a_mais) > 0:
            achados.append({"id": c["id"], "numero": numero_do_contrato(c), "cliente": c["cliente"] or "—", "valor": a_mais})
    return sorted(achados, key=lambda a: (-centavos(a["valor"]), a["id"]))


def registrar_devolucao_ao_cliente(conn, locacao_id, valor, forma_pagamento=None, responsavel=None, data_hora=None):
    """Devolve ao cliente (parte do) dinheiro que ele pagou a mais no contrato: lança uma SAÍDA no Caixa ligada ao contrato (movimentacoes.locacao_id) e refaz a conta
    do contrato. O pagamento original não é mexido — o Caixa fica com a entrada e a saída, como no dinheiro de verdade. O valor vai de R$ 0,01 até o que foi pago
    a mais (pago_a_mais_do_contrato). `forma_pagamento`, `responsavel` (quem devolveu) e `data_hora` (None = agora) já vêm conferidos. Retorna a mensagem de erro, ou None.
    Sem commit: quem chama fecha a transação."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        return "Contrato não encontrado. Volte à lista e abra de novo."
    if locacao["origem"] != "sistema":
        return "Só contratos criados no sistema têm devolução de dinheiro registrada."
    a_mais = pago_a_mais_do_contrato(conn, locacao_id)
    if centavos(a_mais) <= 0:
        return "Este contrato não tem pagamento a mais para devolver."
    if centavos(valor) <= 0:
        return "O valor da devolução precisa ser maior que zero."
    if excede(valor, a_mais):
        return f"O valor passa do que foi pago a mais neste contrato ({fmt_moeda(a_mais)})."
    conn.execute(
        """INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, relacionado_tipo, relacionado_id, locacao_id)
           VALUES ('saida', ?, COALESCE(?, datetime('now','localtime')), ?, ?, ?, ?, 'cliente', ?, ?)""",
        (arredondar(valor), (data_hora or "").strip() or None, CATEGORIA_DEVOLUCAO_AO_CLIENTE, f"Devolução ao cliente — contrato {numero_do_contrato(locacao)}",
         (forma_pagamento or "").strip() or None, (responsavel or "").strip() or None, locacao["cliente_id"], locacao_id),
    )
    sincronizar_conta_receber_contrato(conn, locacao_id)
    return None


def valor_disponivel_para_pagamento(conn, locacao_id, excluir_relatorio_id=None):
    """Quanto ainda pode ser registrado como pago neste contrato, no total — o valor dele (ver
    valor_exibicao_locacao) menos tudo que já foi pago em qualquer canal (relatórios e Financeiro,
    juntos). É o teto que impede a SOMA dos pagamentos — em relatórios e no Financeiro — de passar do
    valor do contrato; sem isso, cada canal só se protegia contra si mesmo e a soma dos dois podia
    superar o contrato inteiro (visto em produção: valor pago maior que o valor total e o realizado,
    com "em aberto" zerado). Nunca fica negativo."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        return 0.0
    valor_contrato = valor_exibicao_locacao(conn, locacao)
    pago = valor_pago_no_contrato(conn, locacao_id, excluir_relatorio_id)
    return reais(max(centavos(valor_contrato) - centavos(pago), 0))


def composicao_valor_contrato(conn, locacao, valor_contrato):
    """Os itens (com valor) e desconto/acréscimo/frete/acessórios que compõem o contrato, e o que foi somado
    depois dele (remessas cobradas, renovações) — para a tela de relatório e a de registrar
    pagamento explicarem de onde vem o "R$ ... combinados" sem precisar abrir a tela do contrato
    para ver a mesma conta."""
    itens = conn.execute(
        """SELECT COALESCE(e.nome, li.descricao_original) AS nome, li.valor_calculado, li.periodo
           FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
           WHERE li.locacao_id=? ORDER BY li.id""",
        (locacao["id"],),
    ).fetchall()
    # o "combinado" é o assinado: locacoes.valor_total (o valor da Calculadora mais as remessas cobradas e as renovações), e as linhas abaixo somam
    # exatamente ele. Num contrato já todo devolvido, valor_contrato é o realizado, pelos dias em que o equipamento ficou com o cliente: menor que o
    # assinado quando voltou antes do prazo, maior quando ficou mais. Antes as linhas somavam o assinado e o total mostrava o realizado com o nome de
    # "Contrato combinado" (devolveu antes: R$ 407,80 nas linhas e "R$ 317,80" no total). Agora o realizado vem à parte, em "cobrado_pelos_dias".
    assinado = locacao["valor_total"] if locacao["valor_total"] is not None else valor_contrato
    extra = reais(max(centavos(assinado) - centavos(locacao["valor_original"] or 0), 0))
    cobrado_pelos_dias = valor_contrato if centavos(valor_contrato) != centavos(assinado) else None
    desconto, acrescimo, frete = locacao["desconto"] or 0, locacao["acrescimo"] or 0, locacao["frete"] or 0
    acessorios = locacao["acessorios"] or 0
    # desconto, acréscimo, frete e acessórios são do contrato inteiro: aparecem (e somam) só na 1ª linha
    ajuste = centavos(frete) + centavos(acrescimo) - centavos(desconto) + centavos(acessorios)
    linhas = []
    for i, it in enumerate(itens):
        linha = dict(it)
        linha["total"] = reais(centavos(it["valor_calculado"] or 0) + (ajuste if i == 0 else 0))
        linhas.append(linha)
    return {"itens": linhas, "extra": extra, "assinado": assinado, "cobrado_pelos_dias": cobrado_pelos_dias,
            "desconto": desconto, "acrescimo": acrescimo, "frete": frete, "acessorios": acessorios,
            "acessorios_itens": [dict(a) for a in acessorios_do_contrato(conn, locacao["id"])] if acessorios else []}


def valor_exibicao_locacao(conn, locacao, realizado=None):
    """Valor a mostrar para uma locação: o total assinado originalmente, a menos que
    o contrato já tenha uma devolução total registrada (ou já esteja encerrado) —
    nesse caso mostra o valor realmente realizado (soma dos relatórios), que pode
    ser menor que o total quando há devolução antecipada (ver
    calcular_financeiro_locacao). Locações migradas nunca entram nessa conta — só
    contratos criados no sistema têm relatórios. `realizado` aceita o valor realizado que quem chama já calculou."""
    if locacao["origem"] != "sistema":
        return locacao["valor_total"]
    if contrato_totalmente_devolvido(conn, locacao["id"], locacao["status_operacional"]):
        # só o realizado interessa aqui (é o mesmo número de calcular_financeiro_locacao()["valor_realizado"], sem o resto do resumo financeiro)
        return valor_realizado_do_contrato(conn, locacao["id"]) if realizado is None else realizado
    return locacao["valor_total"]


MINIMO_PARA_CALCULAR_EM_LOTE = 200       # abaixo disso, contrato a contrato sai mais barato que ler os relatórios de todos
MINIMO_PARA_LER_TODOS = 2000             # abaixo disso, ler só os relatórios destes contratos sai mais barato que os da empresa inteira
_SO_ESTES = "AND r.locacao_id IN (SELECT value FROM json_each(?))"


def valores_de_exibicao(conn, locacoes):
    """{id: valor_exibicao_locacao(conn, locacao)} para uma lista de linhas de `locacoes` (com id, origem, status_operacional e valor_total). O mesmo valor, contrato a contrato,
    só que sem a bateria de consultas de cada um: a lista inteira de contratos do sistema (uma tela de Dashboard, um relatório de cinco anos) levava segundos. O realizado de TODOS os
    contratos é somado de uma vez no banco (_realizado_dos_relatorios); o saldo em posse, de quem tem Devolução total sem estar encerrado (poucos), continua contrato a contrato."""
    locacoes = list(locacoes)
    sistema = [l for l in locacoes if l["origem"] == "sistema"]
    if len(sistema) < MINIMO_PARA_CALCULAR_EM_LOTE:
        return {l["id"]: valor_exibicao_locacao(conn, l) for l in locacoes}
    todos = len(sistema) >= MINIMO_PARA_LER_TODOS                   # a ficha de um cliente de 300 contratos não lê os relatórios da empresa inteira
    ids = None if todos else json.dumps([l["id"] for l in sistema])
    com_total = lembrar(conn, ("contratos_com_devolucao_total", ids), lambda: {r[0] for r in conn.execute(
        f"SELECT DISTINCT r.locacao_id FROM relatorios_devolucao r WHERE r.tipo = 'devolucao_total' {_SO_ESTES if ids else ''}", [ids] if ids else []).fetchall()})
    resolvidos = set()
    for l in sistema:
        if l["status_operacional"] == "encerrado":
            resolvidos.add(l["id"])
        elif l["id"] in com_total:
            itens, _ = calcular_saldo_locacao(conn, l["id"])
            if not any(i["em_posse"] > 0 for i in itens):
                resolvidos.add(l["id"])
    realizados = lembrar(conn, ("realizado_dos_contratos", ids), lambda: _realizado_dos_relatorios(conn, ids))
    valores = {}
    for l in locacoes:
        if l["id"] in resolvidos:
            centavos_do_contrato = realizados.get(l["id"], 0)
            if _encerrado_a_mao(l):         # "Não devolvido": o que não voltou também é cobrado (poucos contratos: a conta é feita um a um)
                centavos_do_contrato += lembrar(conn, ("nao_devolvido", l["id"]), lambda: centavos(cobranca_do_nao_devolvido(conn, l["id"])["total"]))
            valores[l["id"]] = reais(centavos_do_contrato)
        else:
            valores[l["id"]] = l["valor_total"]
    return valores


def _realizado_dos_relatorios(conn, ids=None):
    """{contrato: centavos} do que os relatórios de cada contrato somam: a mesma conta de somar(valor_relatorio(...)), feita no banco para todos de uma vez (ou só para os `ids`,
    uma lista em JSON)."""
    if ids:
        return dict(conn.execute(
            f"""SELECT r.locacao_id, SUM(CASE WHEN r.tipo = 'remessa' THEN 0 WHEN r.valor_manual IS NOT NULL THEN {centavos_sql("r.valor_manual")}
                    ELSE COALESCE((SELECT SUM({centavos_sql("m.valor_calculado")}) FROM relatorio_movimentacoes m WHERE m.relatorio_id = r.id), 0) END)
                FROM relatorios_devolucao r WHERE 1 = 1 {_SO_ESTES} GROUP BY r.locacao_id""", (ids,)).fetchall())
    return dict(conn.execute(
        f"""SELECT r.locacao_id, SUM(CASE WHEN r.tipo = 'remessa' THEN 0 WHEN r.valor_manual IS NOT NULL THEN {centavos_sql("r.valor_manual")} ELSE COALESCE(m.total, 0) END)
            FROM relatorios_devolucao r LEFT JOIN (SELECT relatorio_id, SUM({centavos_sql("valor_calculado")}) AS total FROM relatorio_movimentacoes GROUP BY relatorio_id) m
                 ON m.relatorio_id = r.id GROUP BY r.locacao_id""").fetchall())


def _encerrado_a_mao(locacao):
    """O contrato foi encerrado por uma pessoa (e não pelo sistema, quando tudo voltou)? Linha sem a coluna (consulta enxuta) vale "sim": quem decide é a conta de cada um."""
    try:
        return locacao["status_operacional"] == "encerrado" and not locacao["encerramento_automatico"]
    except (KeyError, IndexError):
        return True


def parcelas_lancadas_a_mao(conn, locacao_id):
    """Soma das contas a receber do contrato lançadas à mão (as parcelas), sem as canceladas. A conta automática é o que sobra do
    valor do contrato depois delas (ver sincronizar_conta_receber_contrato), então elas não podem passar do valor do contrato."""
    return somar(r["valor"] for r in conn.execute(
        "SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=0 AND status <> 'cancelado'", (locacao_id,)).fetchall())


def recusa_parcelas_acima_do_contrato(conn, locacao_id, valor_do_contrato, acao):
    """Mensagem de recusa quando o contrato, com `valor_do_contrato`, ficaria abaixo das parcelas já lançadas (None se couber).
    `acao`: "editar" ou "desfazer". Contrato em Cortesia ou Não aplicável não tem o que cobrar: as parcelas dele já saem sozinhas."""
    status = conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if status and status["status_financeiro"] in ("cortesia", "nao_aplicavel"):
        return None
    parcelas = parcelas_lancadas_a_mao(conn, locacao_id)
    if centavos(parcelas) > centavos(valor_do_contrato):
        if acao == "desfazer":
            return (f"Desfazer esta renovação deixaria o contrato em {fmt_moeda(valor_do_contrato)}, abaixo dos {fmt_moeda(parcelas)} "
                    "lançados em contas à parte (parcelas). Ajuste ou cancele as parcelas no Financeiro antes.")
        return (f"Este contrato tem {fmt_moeda(parcelas)} lançados em contas à parte (parcelas), e o novo valor ({fmt_moeda(valor_do_contrato)}) "
                "ficaria abaixo disso. Ajuste ou cancele as parcelas no Financeiro antes de reduzir o contrato.")
    # a conta principal (automática) fica com o que sobra depois das parcelas: não pode ficar com menos do que já recebeu
    if centavos(parcelas) > 0:
        principal = conn.execute("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1 AND status <> 'cancelado'", (locacao_id,)).fetchone()
        recebido = somar([
            recebido_na_conta(conn, principal["id"]) if principal else 0,
            somar(r["valor_pago"] or 0 for r in conn.execute("SELECT valor_pago FROM relatorios_devolucao WHERE locacao_id=?", (locacao_id,)).fetchall()),
        ])
        sobra = reais(centavos(valor_do_contrato) - centavos(parcelas))
        if centavos(recebido) > centavos(sobra):
            return (f"A conta principal do contrato já recebeu {fmt_moeda(recebido)}, e depois das parcelas lançadas à parte ({fmt_moeda(parcelas)}) o "
                    f"{'valor que o contrato ficaria' if acao == 'desfazer' else 'novo valor'} ({fmt_moeda(valor_do_contrato)}) deixaria só {fmt_moeda(sobra)} para ela. "
                    "Ajuste as parcelas ou o valor recebido no Financeiro antes.")
    return None


def aviso_de_parcelas_acima_do_contrato(conn, locacao_id):
    """Frase de aviso (ou None) para depois de um relatório criado, corrigido ou excluído: uma devolução antecipada, por exemplo, pode
    baixar o valor do contrato para menos do que já foi parcelado. O relatório vale (o fato já aconteceu); a pessoa é avisada para ajustar."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao or locacao["origem"] != "sistema" or locacao["status_financeiro"] in ("cortesia", "nao_aplicavel"):
        return None
    valor = valor_exibicao_locacao(conn, locacao) or 0
    parcelas = parcelas_lancadas_a_mao(conn, locacao_id)
    if centavos(parcelas) <= centavos(valor):
        return None
    return (f"Atenção: as contas lançadas à parte (parcelas) somam {fmt_moeda(parcelas)}, mais que o valor do contrato "
            f"({fmt_moeda(valor)}). Ajuste ou cancele as parcelas no Financeiro.")


def recalcular_valor_total_contrato(conn, locacao_id, registrar_atualizacao=True):
    """Lança no contrato o que as Remessas já cobraram e as Renovações: recalcula
    locacoes.valor_total = valor_original (o que foi assinado na Calculadora,
    nunca mexido por remessa) + a cobrança das remessas já devolvidas (a remessa
    só entrega; o valor dela nasce na devolução — ver calcular_valores_devolucoes)
    + o valor de cada renovação (locacao_renovacoes).
    Chamado sempre que um relatório é criado/editado/excluído, e também
    quando o contrato em si é editado na Calculadora (redefinindo valor_original).
    Sempre recalcula do zero — nunca soma/subtrai incrementalmente — para nunca
    correr risco de dessincronizar.

    Também é o ponto central usado para manter a conta a receber espelhada do
    contrato em dia (ver sincronizar_conta_receber_contrato) e o encerramento automático do contrato
    (ver sincronizar_encerramento) — chamar esta função de qualquer lugar novo que mude o valor, o
    financeiro ou o saldo de equipamentos do contrato já cobre isso de graça, sem precisar lembrar de
    sincronizar à parte.

    `registrar_atualizacao` (padrão True) diz se o contrato ganha um novo "atualizado em": é o que acontece quando alguém
    mexe nele (relatório criado, editado ou excluído, contrato editado). O recálculo que o sistema faz sozinho ao ligar passa
    False: ele só confere o valor, e regravar a data a cada início fazia o campo deixar de dizer quando o contrato foi
    realmente mexido pela última vez. O encerramento automático e a conta a receber continuam sendo conferidos nos dois casos."""
    # primeiro o encerramento: a conta a receber abaixo depende de o contrato estar encerrado ou não
    sincronizar_encerramento(conn, locacao_id)
    locacao = conn.execute("SELECT valor_original FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if locacao is None or locacao["valor_original"] is None:
        return
    novo_total = valor_do_contrato_com(conn, locacao_id, locacao["valor_original"])
    if registrar_atualizacao:
        conn.execute(
            "UPDATE locacoes SET valor_total=?, atualizado_em=datetime('now','localtime') WHERE id=?",
            (novo_total, locacao_id),
        )
    else:
        conn.execute("UPDATE locacoes SET valor_total=? WHERE id=?", (novo_total, locacao_id))
    sincronizar_conta_receber_contrato(conn, locacao_id)


@ate_alguem_gravar
def total_em_aberto(conn, tipo):
    """O que ainda falta receber ('receber') ou pagar ('pagar'): a soma do SALDO (valor menos o já pago)
    das contas em aberto ou parciais. É a única conta usada pelo Dashboard, pelo Financeiro e pelo
    relatório de Inadimplência — contas geradas por contrato e lançadas à mão entram do mesmo jeito, e
    conta cancelada (cortesia, não aplicável) fica de fora. Pagamento a mais não abate outras contas."""
    tabela = {"receber": "contas_receber", "pagar": "contas_pagar"}[tipo]
    contas = conn.execute(f"SELECT valor, valor_pago FROM {tabela} WHERE status IN ('aberto', 'parcial')").fetchall()
    return reais(sum(max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0) for c in contas))


def total_vencido(conn, tipo="receber", hoje=None):
    """Quanto já VENCEU (vencimento antes de hoje) e ainda não foi pago: (saldo total, nº de contas em atraso).
    Mesma conta do filtro "Vencido" do Financeiro e do relatório de Inadimplência: só contas em aberto ou
    parciais, pelo saldo (valor menos o já pago), sem contar conta quitada nem cancelada."""
    tabela = {"receber": "contas_receber", "pagar": "contas_pagar"}[tipo]
    contas = conn.execute(
        f"SELECT valor, valor_pago FROM {tabela} WHERE status IN ('aberto', 'parcial') AND vencimento < ?",
        ((hoje or date.today().isoformat()),),
    ).fetchall()
    saldos = [max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0) for c in contas]
    return reais(sum(saldos)), sum(1 for s in saldos if s > 0)


@ate_alguem_gravar
def saldo_receber_por_cliente(conn):
    """{cliente_id: saldo a receber} — mesma conta de total_em_aberto, agrupada por cliente."""
    saldos = {}
    for c in conn.execute(
        "SELECT cliente_id, valor, valor_pago FROM contas_receber WHERE status IN ('aberto', 'parcial') AND cliente_id IS NOT NULL"
    ).fetchall():
        saldos[c["cliente_id"]] = saldos.get(c["cliente_id"], 0) + max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0)
    return {cliente: reais(cent) for cliente, cent in saldos.items()}


def acompanhar_vencimento(conn, locacao_id, data_antiga, data_nova):
    """Quando o término previsto do contrato muda (renovação ou edição), o vencimento da conta a
    receber dele acompanha — senão a conta aparece vencida em Inadimplência mesmo com o contrato
    dentro do prazo. Só mexe se o vencimento ainda seguia o término (ou ficou antes do novo término):
    um vencimento ajustado à mão para uma data posterior é respeitado."""
    if not data_nova:
        return
    nova = data_nova[:10]
    antiga = (data_antiga or "")[:10]
    conta = conn.execute(
        "SELECT id, vencimento FROM contas_receber WHERE locacao_id=? AND automatica=1 AND status IN ('aberto', 'parcial')",
        (locacao_id,),
    ).fetchone()
    if conta and (conta["vencimento"] == antiga or conta["vencimento"] < nova):
        conn.execute("UPDATE contas_receber SET vencimento=? WHERE id=?", (nova, conta["id"]))


def recebido_na_conta(conn, conta_id):
    """Quanto já foi recebido numa conta a receber pelo Financeiro: a soma das entradas do caixa ligadas a ela."""
    return somar(
        r["valor"] for r in conn.execute(
            "SELECT valor FROM movimentacoes WHERE conta_receber_id=? AND tipo='entrada'", (conta_id,)).fetchall()
    )


def valor_livre_do_contrato(conn, locacao_id):
    """Quanto do contrato ainda NÃO tem conta própria: o que falta receber na conta automática (o valor dela
    menos o já pago). É o teto para lançar outra conta a receber do mesmo contrato."""
    conta = conn.execute(
        "SELECT valor, valor_pago FROM contas_receber WHERE locacao_id=? AND automatica=1 AND status <> 'cancelado'",
        (locacao_id,),
    ).fetchone()
    return reais(max(centavos(conta["valor"]) - centavos(conta["valor_pago"]), 0)) if conta else 0.0


def contrato_so_de_cortesia(conn, locacao_id):
    """O contrato tem itens, TODOS levados em cortesia (os quatro preços em 0 na foto gravada no item, ver item_em_cortesia — inclusive os que chegaram por remessa ou por
    troca), e nenhum frete, acréscimo ou acessório, que são cobrados. Contrato sem item não é de cortesia: ainda não há o que dizer."""
    extras = conn.execute("SELECT frete, acrescimo, acessorios FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not extras or any(centavos(extras[c] or 0) > 0 for c in ("frete", "acrescimo", "acessorios")):
        return False
    fotos = [r["precos_json"] for r in conn.execute("SELECT precos_json FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()]
    return bool(fotos) and all(item_em_cortesia(f) for f in fotos)


def zero_decidido(locacao):
    """O valor a cobrar do contrato (que já se sabe estar em R$ 0,00) é zero por DECISÃO de quem o lançou, e não por falta de preço (COR-10 da revisão geral de 10/11/2026): o
    contrato tem valor assinado e foi a devolução que saiu a R$ 0,00 (valor manual 0 num contrato encerrado), ou o desconto levou o total a zero (o sistema só deixa passar
    um desconto de 100% com confirmação). Sem valor assinado e sem desconto, o zero é "nada calculado" — um item cobrado que não tem preço para o período — e o contrato
    continua pendente de propósito, para alguém notar (decisão de 12/10/2026). `locacao` = a linha de `locacoes`."""
    return centavos(locacao["valor_total"] or 0) > 0 or centavos(locacao["desconto"] or 0) > 0


def sincronizar_conta_receber_contrato(conn, locacao_id):
    """Mantém as contas a receber do contrato em dia com o financeiro dele. Só existe para contratos criados
    no sistema (os migrados da planilha nunca tiveram esse controle).

    Um contrato tem UMA conta automática (gerada sozinha na criação) e, se a pessoa quiser, outras contas
    lançadas à mão (parcelas: por exemplo, o cliente paga uma parte agora e o resto depois). A conta
    automática é sempre o que sobra: o valor do contrato menos o valor das outras contas — assim o "a receber"
    do contrato continua igual ao valor dele, seja em uma conta ou em várias.

    O pagamento do contrato é a soma do que foi lançado nos relatórios ("valor pago") e do que entrou pelo
    Financeiro em qualquer conta dele; a situação (Pago, Parcial, Pendente) sai desse total contra o valor
    do contrato — uma única fonte da verdade. Só Cortesia, Não aplicável e Não recebido são ajuste manual."""
    locacao = conn.execute(
        # * completo porque valor_exibicao_locacao/contrato_totalmente_devolvido
        # esperam a linha inteira da locação, não só um subconjunto de colunas
        """SELECT * FROM locacoes WHERE id=?""",
        (locacao_id,),
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        return

    valor = valor_exibicao_locacao(conn, locacao) or 0.0
    pago_total = calcular_financeiro_locacao(conn, locacao_id)["valor_pago"]
    manual = locacao["status_financeiro"] if locacao["status_financeiro"] in STATUS_FINANCEIRO_MANUAIS else None
    # contrato só de equipamento em cortesia e sem frete, acréscimo ou acessório (total R$ 0,00), ou que chegou a R$ 0,00 por decisão de quem o lançou (zero_decidido): não há o
    # que receber, então a conta de R$ 0,00 fica quitada — no lugar de ficar "Em aberto" (e depois "Vencida") sem como pagar. Contrato de item COBRADO com valor 0 por falta de
    # preço (nada calculado ainda) continua pendente.
    sem_cobranca = centavos(valor) == 0 and (contrato_so_de_cortesia(conn, locacao_id) or zero_decidido(locacao))

    parcelas = conn.execute(
        "SELECT id, valor FROM contas_receber WHERE locacao_id=? AND automatica=0 AND status <> 'cancelado' ORDER BY id",
        (locacao_id,),
    ).fetchall()
    if manual in ("cortesia", "nao_aplicavel"):
        # nada a cobrar: as contas lançadas à mão que ainda não receberam nada também saem
        for p in parcelas:
            if centavos(recebido_na_conta(conn, p["id"])) == 0:
                conn.execute("UPDATE contas_receber SET status='cancelado' WHERE id=?", (p["id"],))
        parcelas = [p for p in parcelas if centavos(recebido_na_conta(conn, p["id"])) > 0]

    # as outras contas do contrato: valor_pago e status saem do que entrou pelo Financeiro em cada uma
    pago_parcelas = 0
    for p in parcelas:
        recebido = recebido_na_conta(conn, p["id"])
        pago_parcelas += centavos(recebido)
        conn.execute(
            "UPDATE contas_receber SET valor_pago=?, status=? WHERE id=?",
            (recebido, "pago" if quitado(recebido, p["valor"]) else ("parcial" if centavos(recebido) > 0 else "aberto"), p["id"]),
        )
    saldo_valor = reais(max(centavos(valor) - centavos(somar(p["valor"] for p in parcelas)), 0))

    if manual in ("cortesia", "nao_aplicavel"):
        status, valor_pago = "cancelado", 0.0
    elif manual == "nao_recebido":
        # sinal explícito de "nada foi recebido" (equipamento não devolvido) — não usa
        # a comparação genérica de valor_pago/valor abaixo, porque um contrato fechado
        # sem nenhum relatório registrado teria valor_realizado=0 e bateria "0 pago de
        # 0 devido" como se estivesse quitado, o que é o oposto do que aconteceu (a conta só fecha quando o contrato inteiro é de cortesia: não havia o que receber)
        status, valor_pago = ("pago" if sem_cobranca else "aberto"), 0.0
    else:
        # situação do CONTRATO: o total pago contra o valor dele
        cobre = quitado(pago_total, valor) and (centavos(valor) > 0 or centavos(pago_total) > 0 or sem_cobranca)
        situacao = "pago" if cobre else ("parcial" if centavos(pago_total) > 0 else "aberto")
        # a conta automática fica com o que sobrou do pago depois das outras contas — nunca mais do
        # que ela própria vale, mesmo sem parcelas (sem esse teto, um contrato pago a mais nos dois
        # canais somados podia gravar valor_pago > valor na própria conta automática)
        valor_pago = reais(max(centavos(pago_total) - pago_parcelas, 0))
        valor_pago = reais(min(centavos(valor_pago), centavos(saldo_valor)))
        cobre_conta = quitado(valor_pago, saldo_valor) and (centavos(saldo_valor) > 0 or centavos(valor_pago) > 0 or sem_cobranca)
        status = "pago" if cobre_conta else ("parcial" if centavos(valor_pago) > 0 else "aberto")
    # o status financeiro do contrato acompanha o total pago — a não ser que tenha um ajuste manual
    if manual:
        novo_status_financeiro = manual
    else:
        novo_status_financeiro = {"pago": "pago", "parcial": "parcial", "aberto": "pendente"}[situacao]
    if locacao["status_financeiro"] != novo_status_financeiro:
        conn.execute("UPDATE locacoes SET status_financeiro=? WHERE id=?", (novo_status_financeiro, locacao_id))

    numero = numero_do_contrato(locacao)
    descricao = f"Contrato {numero}" + (" — saldo" if parcelas else "")

    existente = conn.execute("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", (locacao_id,)).fetchone()
    if parcelas and centavos(saldo_valor) == 0 and centavos(valor_pago) == 0 and manual is None:
        # o contrato inteiro já foi separado em contas próprias: a automática não tem mais o que cobrar
        if existente and centavos(recebido_na_conta(conn, existente["id"])) == 0:
            conn.execute("DELETE FROM contas_receber WHERE id=?", (existente["id"],))
        elif existente:
            conn.execute("UPDATE contas_receber SET valor=0, valor_pago=0, status='pago', descricao=? WHERE id=?", (descricao, existente["id"]))
        return
    if existente:
        # nunca sobrescreve o vencimento aqui — se alguém ajustou manualmente a data
        # de cobrança no Financeiro, essa mudança sozinha (valor/status) não deve
        # desfazer isso
        conn.execute(
            "UPDATE contas_receber SET cliente_id=?, descricao=?, valor=?, valor_pago=?, status=? WHERE id=?",
            (locacao["cliente_id"], descricao, saldo_valor, valor_pago, status, existente["id"]),
        )
    else:
        vencimento = (locacao["data_devolucao_prevista"] or "")[:10] or datetime.now().strftime("%Y-%m-%d")
        conn.execute(
            """INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, valor_pago, vencimento, status)
               VALUES (?, ?, 1, ?, ?, ?, ?, ?)""",
            (locacao["cliente_id"], locacao_id, descricao, saldo_valor, valor_pago, vencimento, status),
        )


# ------------------------------------------------ várias contas a receber para um mesmo contrato --

def _contrato_aceita_conta(conn, locacao_id):
    """(erro, locacao): o contrato existe, foi criado no sistema e não está marcado como cortesia, não
    aplicável ou não recebido (nesses, o financeiro é decidido à mão e não se lança conta nem pagamento)."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        return "Só contratos criados no sistema têm contas a receber próprias.", None
    if locacao["status_financeiro"] in STATUS_FINANCEIRO_MANUAIS:
        rotulo = FINANCEIRO_LABELS.get(locacao["status_financeiro"], locacao["status_financeiro"])
        return (
            f'O contrato está marcado como "{rotulo}". Volte o ajuste manual para "Automático" '
            "(na Situação do contrato) antes de lançar contas ou pagamentos por ele.",
            None,
        )
    return None, locacao


def lancar_conta_do_contrato(conn, locacao_id, valor, vencimento, descricao=None, forma_pagamento=None):
    """Lança outra conta a receber para o mesmo contrato (uma parcela): o valor sai do que ainda não tem
    conta própria e a conta automática encolhe na mesma medida. Retorna (erro, conta_id)."""
    erro, locacao = _contrato_aceita_conta(conn, locacao_id)
    if erro:
        return erro, None
    if not (vencimento or "").strip():
        return "Informe o vencimento da conta.", None
    if centavos(valor) <= 0:
        return "O valor precisa ser maior que zero.", None
    livre = valor_livre_do_contrato(conn, locacao_id)
    if centavos(valor) > centavos(livre):
        return (
            f"O contrato só tem {fmt_moeda(livre)} ainda sem conta própria — uma nova conta não pode passar disso. "
            "Diminua o valor, ou o valor de outra conta do contrato antes.",
            None,
        )
    numero = numero_do_contrato(locacao)
    conta_id = conn.execute(
        """INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, valor_pago, vencimento, forma_pagamento, status)
           VALUES (?, ?, 0, ?, ?, 0, ?, ?, 'aberto')""",
        (locacao["cliente_id"], locacao_id, (descricao or "").strip() or f"Contrato {numero} — parcela",
         arredondar(valor), vencimento.strip(), (forma_pagamento or "").strip() or None),
    ).lastrowid
    sincronizar_conta_receber_contrato(conn, locacao_id)
    return None, conta_id


def registrar_recebimento_do_contrato(conn, conta_id, valor, forma_pagamento=None, responsavel=None, data_hora=None):
    """Pagamento (inteiro ou de uma parte) numa conta a receber ligada a um contrato: entra no caixa e no
    pagamento do contrato, que passa a Parcial ou Pago sozinho. `forma_pagamento`, `responsavel` (quem
    pagou) e `data_hora` (quando pagou; None = agora) ficam gravados nesta movimentação específica — uma
    conta pode receber mais de um pagamento ao longo do tempo, cada um com os seus. Retorna a mensagem de
    erro, ou None."""
    conta = conn.execute("SELECT * FROM contas_receber WHERE id=? AND locacao_id IS NOT NULL", (conta_id,)).fetchone()
    if not conta:
        return "Conta não encontrada. Volte à lista e abra de novo."
    erro, _ = _contrato_aceita_conta(conn, conta["locacao_id"])
    if erro:
        return erro
    if conta["status"] in ("pago", "cancelado"):
        return "Esta conta já está paga ou cancelada."
    if centavos(valor) <= 0:
        return "O valor do pagamento precisa ser maior que zero."
    saldo = reais(centavos(conta["valor"]) - centavos(conta["valor_pago"]))
    if excede(valor, saldo):
        return f"O valor passa do que falta receber nesta conta ({fmt_moeda(saldo)})."
    # trava extra, além do saldo desta conta: a SOMA do que já foi pago no contrato inteiro (nesta
    # conta, em outra conta dele ou no campo "valor pago" de um relatório) mais este pagamento não
    # pode passar do valor do contrato — sem isso, um relatório pago à parte podia deixar esta conta
    # com saldo "livre" que, somado ao que o relatório já cobriu, estourava o contrato
    disponivel = valor_disponivel_para_pagamento(conn, conta["locacao_id"])
    if excede(valor, disponivel):
        return (
            f"O valor passa do que falta no contrato inteiro ({fmt_moeda(disponivel)}), contando o que já "
            "foi pago em relatórios e em outras contas dele."
        )
    lancar_entrada_no_caixa(conn, arredondar(valor), (data_hora or "").strip() or None, conta["descricao"] or "Recebimento",
                            (forma_pagamento or "").strip() or None, (responsavel or "").strip() or None, conta["cliente_id"], conta_id)
    conn.execute(
        "UPDATE contas_receber SET pagamento=COALESCE(?, date('now','localtime')) WHERE id=?",
        ((data_hora or "").strip()[:10] or None, conta_id),
    )
    sincronizar_conta_receber_contrato(conn, conta["locacao_id"])
    return None


def editar_conta_do_contrato(conn, conta_id, valor, vencimento, descricao=None, forma_pagamento=None):
    """Edita uma conta a receber de contrato. Retorna a mensagem de erro, ou None.

    - conta lançada à mão: valor, descrição, vencimento e forma de pagamento; o valor pode subir só até o que
      o contrato ainda não tem em conta própria, e nunca abaixo do que já foi recebido nela;
    - conta automática: vencimento e forma de pagamento. O valor só pode DIMINUIR (para dividir): a conta
      editada vira uma conta própria com o valor novo e o restante nasce numa nova conta automática."""
    conta = conn.execute("SELECT * FROM contas_receber WHERE id=? AND locacao_id IS NOT NULL", (conta_id,)).fetchone()
    if not conta:
        return "Conta não encontrada. Volte à lista e abra de novo."
    if not (vencimento or "").strip():
        return "Informe o vencimento da conta."
    if centavos(valor) <= 0:
        return "O valor precisa ser maior que zero."
    forma = (forma_pagamento or "").strip() or None
    if conta["status"] == "cancelado":
        return "Conta cancelada não pode ser editada."
    if centavos(valor) < centavos(conta["valor_pago"]):
        return f"O valor não pode ser menor que o já pago nesta conta ({fmt_moeda(conta['valor_pago'])})."
    if conta["automatica"]:
        if centavos(valor) > centavos(conta["valor"]):
            return (
                "O valor desta conta é o que falta receber do contrato, então não pode aumentar por aqui — para "
                "cobrar mais, altere o contrato. Ele pode diminuir: o restante vira uma nova conta."
            )
        erro, _ = _contrato_aceita_conta(conn, conta["locacao_id"])
        if erro and centavos(valor) < centavos(conta["valor"]):
            return erro
        conn.execute("UPDATE contas_receber SET vencimento=?, forma_pagamento=? WHERE id=?", (vencimento.strip(), forma, conta_id))
        if centavos(valor) < centavos(conta["valor"]):
            # divide: esta conta passa a ser uma conta própria (com o que já recebeu) e o restante volta a ser automático
            conn.execute(
                "UPDATE contas_receber SET automatica=0, valor=?, descricao=? WHERE id=?",
                (arredondar(valor), (descricao or "").strip() or f"{conta['descricao']} — parcela", conta_id),
            )
    else:
        acrescimo = centavos(valor) - centavos(conta["valor"])
        if acrescimo > centavos(valor_livre_do_contrato(conn, conta["locacao_id"])):
            return (
                f"O contrato só tem {fmt_moeda(valor_livre_do_contrato(conn, conta['locacao_id']))} ainda sem conta "
                "própria — o valor desta conta não pode subir além disso."
            )
        conn.execute(
            "UPDATE contas_receber SET valor=?, descricao=?, vencimento=?, forma_pagamento=? WHERE id=?",
            (arredondar(valor), (descricao or "").strip() or conta["descricao"], vencimento.strip(), forma, conta_id),
        )
    sincronizar_conta_receber_contrato(conn, conta["locacao_id"])
    return None


def saldos_a_receber_dos_contratos(conn, locacao_ids):
    """{id do contrato: o que ainda falta receber dele} para uma lista de contratos, numa consulta só: a soma do saldo (valor menos o já pago) das contas a receber de cada um em aberto
    ou parciais — a conta de total_em_aberto e de saldo_receber_por_cliente, agora por contrato. Contrato sem conta em aberto não aparece no resultado (vale 0). É o "Pendente" do
    histórico da ficha do cliente (MEL-01 da revisão geral de 10/11/2026)."""
    ids = list(dict.fromkeys(locacao_ids))
    saldos = {}
    for inicio in range(0, len(ids), 500):                 # em pedaços: o SQLite limita a quantidade de "?" de uma consulta
        pedaco = ids[inicio:inicio + 500]
        for c in conn.execute(
            f"SELECT locacao_id, valor, valor_pago FROM contas_receber WHERE status IN ('aberto', 'parcial') AND locacao_id IN ({','.join('?' * len(pedaco))})", pedaco
        ).fetchall():
            saldos[c["locacao_id"]] = saldos.get(c["locacao_id"], 0) + max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0)
    return {contrato: reais(cent) for contrato, cent in saldos.items() if cent > 0}


def saldo_a_receber_do_contrato(conn, locacao_id):
    """Quanto ainda falta receber do contrato: a soma do saldo das contas a receber dele em aberto ou parciais."""
    return saldos_a_receber_dos_contratos(conn, [locacao_id]).get(locacao_id, reais(0))


def marcar_nao_devolvido(conn, locacao_id):
    """Declara que o equipamento que continua com o cliente depois do prazo não vai voltar — o ÚNICO
    encerramento que ainda é uma decisão de uma pessoa (o contrato que teve tudo devolvido se encerra
    sozinho, ver sincronizar_encerramento). Só vale com o prazo vencido e equipamento ainda com o cliente.
    O contrato fica "Não devolvido", o pagamento "Não recebido" e o cliente é marcado com restrição
    ("não alugar novamente"). O equipamento que ficou com o cliente é COBRADO, pelos dias do início até este dia (a opção mais barata de faixas, como numa devolução), junto
    com o frete, o acréscimo, o desconto e os acessórios do contrato se nenhuma devolução os levou (decisão do dono em 13/10/2026; ver cobranca_do_nao_devolvido).
    Retorna (erro, info) com info = {"em_posse": quantidade que ficou com o cliente, "cobrado": o que foi cobrado do que não voltou}."""
    locacao = conn.execute(
        "SELECT origem, cliente_id, status_operacional, data_devolucao_prevista, situacao_manual FROM locacoes WHERE id=?", (locacao_id,)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        return "Contrato não encontrado. Volte à lista e abra de novo.", None
    if locacao["situacao_manual"]:
        return ("Este contrato está com a situação ajustada como Não aplicável. Volte o ajuste para Automático (na tela do contrato, em Situação) "
                "para poder marcar o equipamento como não devolvido."), None
    if locacao["status_operacional"] == "encerrado":
        return "Este contrato já está encerrado.", None
    _, em_posse = calcular_saldo_locacao(conn, locacao_id)
    if em_posse <= 0:
        return "Todo o equipamento já voltou do cliente — não há o que marcar como não devolvido.", None
    prevista = locacao["data_devolucao_prevista"]
    if not prevista or prevista >= datetime.now().strftime("%Y-%m-%d %H:%M"):
        return (
            "O prazo do contrato ainda não venceu — só depois do término previsto dá para marcar o equipamento como "
            "não devolvido. Se o cliente vai ficar mais tempo, renove o contrato.",
            None,
        )
    conn.execute(
        """UPDATE locacoes SET status_operacional='encerrado', encerramento_automatico=0, status_financeiro='nao_recebido',
                                data_devolucao_real=datetime('now','localtime'),
                                status_revisao='confirmado', atualizado_em=datetime('now','localtime')
           WHERE id=?""",
        (locacao_id,),
    )
    aplicar_restricao_por_financeiro(conn, locacao["cliente_id"], "nao_recebido")
    recalcular_valor_total_contrato(conn, locacao_id)  # mantém as contas a receber em dia
    return None, {"em_posse": em_posse, "cobrado": cobranca_do_nao_devolvido(conn, locacao_id)["total"]}


def cancelar_conta_do_contrato(conn, conta_id):
    """Cancela uma conta lançada à mão para um contrato (o valor volta para a conta automática). A automática
    não se cancela (segue o contrato) e conta que já recebeu pagamento também não. Retorna o erro, ou None."""
    conta = conn.execute("SELECT * FROM contas_receber WHERE id=? AND locacao_id IS NOT NULL", (conta_id,)).fetchone()
    if not conta:
        return "Conta não encontrada. Volte à lista e abra de novo."
    if conta["automatica"]:
        return (
            "Esta conta foi gerada automaticamente pelo contrato — para cancelá-la, marque o contrato como "
            "cortesia ou não aplicável (na Situação do contrato)."
        )
    if centavos(recebido_na_conta(conn, conta_id)) > 0 or centavos(conta["valor_pago"]) > 0:
        return "Não é possível cancelar uma conta que já recebeu pagamento."
    conn.execute("UPDATE contas_receber SET status='cancelado' WHERE id=?", (conta_id,))
    sincronizar_conta_receber_contrato(conn, conta["locacao_id"])
    return None


def excluir_conta_a_receber(conn, conta_id, confirmar_com_recebimento=False):
    """Exclui uma conta a receber de vez (diferente de cancelar, que a deixa na lista como "Cancelado").
    Retorna (erro, info): `erro` é a mensagem (ou None) e `info` = {"recebido": quanto saiu do caixa, "valor", "descricao", "cliente": os da conta, para a Atividade}.

    - o que a conta já recebeu pelo Financeiro (as entradas do caixa ligadas a ela) é APAGADO do caixa
      junto — o dinheiro "desaparece" do fluxo de caixa e dos totais de entrada. Por isso, conta com
      recebimento só é excluída com confirmação explícita (`confirmar_com_recebimento`);
    - a conta AUTOMÁTICA de um contrato não se exclui: ela é o que falta receber dele e seria recriada na
      próxima atualização do contrato (para removê-la, exclua o contrato ou marque-o como cortesia);
    - conta de contrato lançada à mão (parcela): ao sair, o valor dela volta para a conta automática."""
    conta = conn.execute("SELECT cr.*, c.nome AS cliente_nome FROM contas_receber cr LEFT JOIN clientes c ON c.id=cr.cliente_id WHERE cr.id=?", (conta_id,)).fetchone()
    if not conta:
        return "Conta não encontrada. Volte à lista e abra de novo.", None
    if conta["locacao_id"] and conta["automatica"]:
        return (
            "Esta conta foi gerada automaticamente pelo contrato e acompanha o valor dele — ela não pode ser excluída. "
            "Para tirá-la da lista, exclua o contrato ou marque-o como Cortesia ou Não aplicável (Situação do contrato).",
            None,
        )
    recebido = recebido_na_conta(conn, conta_id)
    if centavos(recebido) > 0 and not confirmar_com_recebimento:
        return (
            f"Esta conta já recebeu {fmt_moeda(recebido)} — excluí-la apagaria esse dinheiro do caixa da empresa. "
            "Marque a confirmação para excluir mesmo assim.",
            None,
        )
    conn.execute("DELETE FROM movimentacoes WHERE conta_receber_id=? AND tipo='entrada'", (conta_id,))
    conn.execute("DELETE FROM contas_receber WHERE id=?", (conta_id,))
    if conta["locacao_id"]:
        sincronizar_conta_receber_contrato(conn, conta["locacao_id"])
    return None, {"recebido": recebido, "valor": conta["valor"], "descricao": conta["descricao"], "cliente": conta["cliente_nome"]}
