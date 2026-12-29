"""Contratos (locações): lista com filtros, ficha do contrato, edição do número original, da data e dos equipamentos dos itens, mudança de status, exclusão,
contrato marcado como não devolvido e renovação. Os relatórios do contrato (remessa, devolução, troca e assistência técnica) ficam em
app/routers/relatorios_devolucao.py, com as mesmas rotas /locacoes/{id}/relatorio/...
"""

from datetime import datetime
from fastapi import APIRouter, Form, Request, Depends
from fastapi.responses import HTMLResponse

from app import manutencao as manut
from app.confirmacao import exigir_confirmacao
from app.database import get_connection
from app.edicao_simultanea import mudou_desde_a_tela, recusa_de_devolucao_repetida, versao_da_devolucao
from app.dinheiro import arredondar, quitado, somar
from app.utils import (
    FINANCEIRO_LABELS, FINANCEIRO_MOTIVO_RESTRICAO, gravar_data_do_contrato_migrado, gravar_numero_do_contrato_migrado, ligar_itens_ao_equipamento, PERIODO_DIAS, acessorios_do_contrato, _NOME_PERIODO, STATUS_FINANCEIRO_MANUAIS, STATUS_LABELS, TIPOS_RELATORIO,
    acompanhar_vencimento, aplicar_restricao_por_financeiro, base_ctx, calcular_financeiro_locacao,
    calcular_saldo_locacao, calcular_valores_devolucoes, contrato_totalmente_devolvido, excluir_locacao, fmt_moeda, intervalo_periodo, item_em_cortesia, plural,
    lancamentos_do_contrato, marcar_nao_devolvido, pagamento_registrado_no_contrato, pagina_valida, recalcular_valor_total_contrato, recusa_parcelas_acima_do_contrato,
    registrar_devolucao_ao_cliente, redirect_msg, resolver_ordenacao, sql_com_defeito, status_do_contrato, status_efetivo_sql, validar_data_do_contrato_antigo,
    valor_do_contrato_com, valor_exibicao_locacao, valores_de_exibicao, valor_relatorio, calcular_renovacao, numero_do_contrato_sql,
    devolvido_ao_cliente, fmt_data_hora, locacao_com_cliente, numero_do_contrato,
)
from app.validacao import (
    LIMITE_CODIGO, LIMITE_NOME, LIMITE_OBSERVACOES, texto_de_varias_linhas, validar_data_hora, validar_forma_pagamento, validar_textos, validar_valor,
)


router = APIRouter(prefix="/locacoes")


PAGE_SIZE = 40


STATUS_FINANCEIRO_OPCOES = [
    # "perda" não existe mais como opção — um contrato com equipamento não devolvido
    # vira "não recebido" automaticamente ao ser marcado como não devolvido (ver marcar_nao_devolvido), e as
    # locações migradas que tinham "perda" foram convertidas para "não recebido"
    # (o fato de não ter sido devolvido ficou em locacao.equipamento_nao_devolvido).
    "nao_aplicavel", "pago", "pendente", "parcial", "cortesia", "nao_recebido",
]


_ULTIMO_RELATORIO_NUMERO = "(SELECT numero FROM relatorios_devolucao WHERE locacao_id=l.id ORDER BY id DESC LIMIT 1)"


# todos os números de relatório do contrato (remessa, devolução parcial/total, troca,
# assistência etc.), concatenados na ordem de lançamento — só existe linha em
# relatorios_devolucao para locações origem='sistema', então para as migradas da
# planilha isso já vem naturalmente vazio, sem precisar filtrar por origem aqui.
_TODOS_RELATORIOS_NUMEROS = (
    "(SELECT GROUP_CONCAT(numero, ', ') FROM "
    "(SELECT numero FROM relatorios_devolucao WHERE locacao_id=l.id ORDER BY id))"
)


COLUNAS_ORDENAVEIS = {
    "data": "l.data_evento",
    "cliente": "c.nome",
    "contrato": numero_do_contrato_sql("l"),
    "relatorio": _ULTIMO_RELATORIO_NUMERO,
    "valor": "l.valor_total",
}


@router.get("", response_class=HTMLResponse)
def listar(
    request: Request, q: str = "", status_operacional: str = "", status_financeiro: str = "",
    origem: str = "", periodo: str = "", periodo_inicio: str = "", periodo_fim: str = "",
    obra: str = "", pagina: int = 1,
):
    from app.main import templates
    conn = get_connection()

    # situação do contrato: uma única definição (app/utils/contratos.py:status_efetivo_sql), a mesma da tela
    # do contrato, da ficha do cliente e do Dashboard — em SQL para poder filtrar e paginar
    status_expr = status_efetivo_sql("l")

    where = ["1=1"]
    params = []
    if q:
        # também busca pela descrição original do item (o texto digitado no contrato, não o nome do
        # catálogo) — assim "rompedor" acha o contrato mesmo que o item nunca tenha sido mapeado a um
        # equipamento do catálogo (locação migrada, ou descrição livre)
        where.append(
            "(c.nome LIKE ? OR l.numero_original LIKE ? OR l.numero_sistema LIKE ? OR l.numero_contrato LIKE ? "
            "OR EXISTS (SELECT 1 FROM relatorios_devolucao r2 WHERE r2.locacao_id=l.id AND r2.numero LIKE ?) "
            "OR EXISTS (SELECT 1 FROM locacao_itens li2 WHERE li2.locacao_id=l.id AND li2.descricao_original LIKE ?))"
        )
        like = f"%{q}%"
        params += [like, like, like, like, like, like]
    if origem:
        where.append("l.origem=?")
        params.append(origem)
    if obra:
        where.append("l.endereco_evento LIKE ?")
        params.append(f"%{obra}%")
    if status_operacional:
        where.append(f"({status_expr}) = ?")
        params.append(status_operacional)
    if status_financeiro:
        where.append("l.status_financeiro = ?")
        params.append(status_financeiro)
    intervalo_inicio, intervalo_fim = intervalo_periodo(periodo, periodo_inicio, periodo_fim)
    if intervalo_inicio:
        where.append("l.data_evento >= ?")
        params.append(intervalo_inicio)
    if intervalo_fim:
        where.append("l.data_evento <= ?")
        params.append(intervalo_fim)

    order_by, ordenar, direcao = resolver_ordenacao(request, COLUNAS_ORDENAVEIS, padrao="data", direcao_padrao="desc")

    where_sql = " AND ".join(where)
    base_from = "FROM locacoes l LEFT JOIN clientes c ON c.id=l.cliente_id"
    total = conn.execute(f"SELECT COUNT(*) c {base_from} WHERE {where_sql}", params).fetchone()["c"]
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    offset = (pagina - 1) * PAGE_SIZE
    colunas_da_lista = f"""l.*, c.nome AS cliente_nome, {_TODOS_RELATORIOS_NUMEROS} AS numeros_relatorios,
                   ({status_expr}) AS status_efetivo, ({sql_com_defeito('l')}) AS com_defeito,
                   (SELECT COUNT(*) FROM locacao_itens li WHERE li.locacao_id=l.id) n_itens"""
    if ordenar == "valor":
        # o valor MOSTRADO de um contrato devolvido por inteiro é o realizado (valor_exibicao_locacao, calculado em Python), não o locacoes.valor_total:
        # ordenar pelo guardado deixava o maior valor mostrado em qualquer lugar da lista, e a ordem mudava de página para página. Aqui ordena pelo
        # mesmo valor que aparece na tela (sem valor, como nos contratos migrados, sempre no fim) e só então corta a página.
        candidatos = conn.execute(
            f"SELECT l.id, l.origem, l.status_operacional, l.encerramento_automatico, l.valor_total {base_from} WHERE {where_sql}", params).fetchall()
        valores = valores_de_exibicao(conn, candidatos)       # o valor mostrado de todos os candidatos, de uma vez (não contrato a contrato)
        sentido = -1 if direcao == "desc" else 1
        ordem = sorted(valores, key=lambda i: (valores[i] is None, sentido * (valores[i] or 0), -i))[offset:offset + PAGE_SIZE]
        posicao = {i: n for n, i in enumerate(ordem)}
        rows = conn.execute(
            f"SELECT {colunas_da_lista} {base_from} WHERE l.id IN ({','.join('?' * len(ordem))})", ordem).fetchall() if ordem else []
        rows = sorted(rows, key=lambda r: posicao[r["id"]])
    else:
        rows = conn.execute(
            f"""SELECT {colunas_da_lista}
                {base_from}
                WHERE {where_sql}
                ORDER BY {order_by} NULLS LAST, l.id DESC LIMIT ? OFFSET ?""",
            params + [PAGE_SIZE, offset],
        ).fetchall()

    linhas = []
    for r in rows:
        row = dict(r)
        # contrato com devolução total registrada (ou já encerrado): o valor a
        # mostrar passa a ser o realizado de fato em vez do total assinado
        # originalmente — ver valor_exibicao_locacao
        row["valor_total"] = valor_exibicao_locacao(conn, row)
        linhas.append({
            "row": row,
            "status_label": STATUS_LABELS.get(row["status_efetivo"], (row["status_operacional"], "pill-muted")),
        })
    conn.close()

    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "linhas": linhas, "q": q, "status_operacional": status_operacional,
        "status_financeiro": status_financeiro, "status_financeiro_opcoes": STATUS_FINANCEIRO_OPCOES,
        "origem": origem, "periodo": periodo, "periodo_inicio": periodo_inicio, "periodo_fim": periodo_fim,
        "obra": obra, "pagina": pagina,
        "total": total, "total_paginas": max(1, -(-total // PAGE_SIZE)),
        "ordenar": ordenar, "direcao": direcao,
    })
    return templates.TemplateResponse(request, "locacoes_lista.html", ctx)


def _historico_do_contrato(conn, locacao, relatorios):
    """Uma entrada por relatório do contrato, para a tabela do Financeiro e o Histórico da ficha: o relatório, as movimentações, o rótulo do tipo, o valor, a situação do
    pagamento e, na devolução que vale R$ 0,00, `valor_zero` ("cortesia" quando só voltou peça de equipamento em cortesia; "zero" nos demais casos)."""
    historico = []
    for r in relatorios:
        movs = conn.execute(
            """SELECT rm.*, li.descricao_original, li.precos_json AS item_precos_json, e.nome AS equipamento_nome,
                      es.nome AS substituto_nome
               FROM relatorio_movimentacoes rm
               LEFT JOIN locacao_itens li ON li.id = rm.locacao_item_id
               LEFT JOIN equipamentos e ON e.id = li.equipamento_id
               LEFT JOIN equipamentos es ON es.id = rm.equipamento_substituto_id
               WHERE rm.relatorio_id=?""",
            (r["id"],),
        ).fetchall()
        valor_rel = valor_relatorio(r, movs)
        pago_relatorio = r["valor_pago"] or 0
        if not valor_rel:
            status_pagamento = None  # troca, assistência técnica, ou nada calculado ainda
        elif quitado(pago_relatorio, valor_rel):
            status_pagamento = ("Pago", "pill-ok")
        elif pago_relatorio > 0:
            status_pagamento = ("Parcial", "pill-warn")
        elif contrato_totalmente_devolvido(conn, locacao["id"], locacao["status_operacional"]):
            # contrato já com tudo devolvido (ou encerrado): a movimentação em si está
            # concluída (só falta cobrar) — "Pendente" sugeriria que algo ainda está
            # por fazer aqui, o que confunde ao lado do contrato já mostrando
            # "Devolvido" no topo. O valor ainda não pago continua visível ao lado
            # ("Pago: R$0,00") e no card Financeiro do contrato — nada é escondido.
            status_pagamento = ("Fechado", "pill-muted")
        else:
            status_pagamento = ("Pendente", "pill-bad")      # dinheiro que falta é "Pendente" (PAD-07; "em aberto" fica para contrato e OS)
        # devolução que vale R$ 0,00: a tela escreve o zero (e "cortesia" quando só voltou peça de equipamento em cortesia) em vez de um "—", que parece "não calculado"
        valor_zero = None
        if r["tipo"] in ("devolucao_parcial", "devolucao_total") and not valor_rel:
            valor_zero = "cortesia" if movs and all(item_em_cortesia(m["item_precos_json"]) for m in movs) else "zero"
        historico.append({
            "relatorio": r, "movimentacoes": movs, "tipo_label": TIPOS_RELATORIO.get(r["tipo"], r["tipo"]),
            "valor": valor_rel, "valor_zero": valor_zero, "status_pagamento": status_pagamento,
        })
    return historico


@router.get("/{locacao_id}", response_class=HTMLResponse)
def detalhe(request: Request, locacao_id: int):
    from app.main import templates
    conn = get_connection()
    locacao = conn.execute(
        "SELECT l.*, c.nome AS cliente_nome, c.id AS cliente_id FROM locacoes l "
        "LEFT JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?", (locacao_id,)
    ).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")

    itens = conn.execute(
        """SELECT li.*, e.nome AS equipamento_nome FROM locacao_itens li
           LEFT JOIN equipamentos e ON e.id=li.equipamento_id WHERE li.locacao_id=?""",
        (locacao_id,),
    ).fetchall()
    acessorios = acessorios_do_contrato(conn, locacao_id) if locacao["acessorios"] else []     # (só contratos do sistema têm)
    pendencias = conn.execute(
        "SELECT * FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=? AND resolvido=0",
        (locacao_id,),
    ).fetchall()
    relatorios = conn.execute(
        "SELECT * FROM relatorios_devolucao WHERE locacao_id=? ORDER BY criado_em, id",
        (locacao_id,),
    ).fetchall()
    saldo_itens, saldo_total_em_posse = calcular_saldo_locacao(conn, locacao_id) if locacao["origem"] == "sistema" else ([], 0)

    # mesmo caso da quantidade: o valor de um item trazido por remessa também não
    # está em locacao_itens.valor_calculado (nasce 0/NULL ali). A remessa só entrega:
    # o que ela custa nasce na devolução, pelos dias que o equipamento ficou com o
    # cliente — então aqui entra só o que já foi cobrado de remessas devolvidas
    # (ver calcular_valores_devolucoes; somar o valor cru das movimentações entraria
    # em conflito com "Subtotal dos itens" logo abaixo, que soma o valor_calculado cru).
    cobranca_remessas = calcular_valores_devolucoes(conn, locacao_id) if locacao["origem"] == "sistema" else {
        "remessa_por_item": {}, "remessa_por_relatorio": {}, "nao_devolvido": None}
    valor_remessa_por_item = cobranca_remessas["remessa_por_item"]

    # "quantidade" em locacao_itens é só o que foi assinado originalmente — itens
    # trazidos por uma remessa nascem com 0 aqui (o resto vem de relatorio_movimentacoes,
    # ver calcular_saldo_locacao). Pra mostrar a quantidade contratada de verdade na
    # tabela de Itens (ex.: a Roçadeira trazida via remessa, e não zerada), usa o
    # "contratado" já calculado no saldo em vez do valor bruto da coluna.
    saldo_por_item_id = {s["item_id"]: s for s in saldo_itens}
    itens = [dict(it) for it in itens]
    for it in itens:
        saldo = saldo_por_item_id.get(it["id"])
        it["quantidade_contratada"] = saldo["contratado"] if saldo else it["quantidade"]
        it["valor_total_item"] = (it["valor_calculado"] or 0) + valor_remessa_por_item.get(it["id"], 0)

    historico = _historico_do_contrato(conn, locacao, relatorios)
    financeiro = calcular_financeiro_locacao(conn, locacao_id) if locacao["origem"] == "sistema" else None
    lancamentos = lancamentos_do_contrato(conn, locacao_id) if locacao["origem"] == "sistema" else []
    versao_devolucao = versao_da_devolucao(conn, locacao_id) if locacao["origem"] == "sistema" else ""
    # as contas a receber do contrato (a automática e as que foram lançadas à mão para dividi-lo)
    contas_contrato = conn.execute(
        """SELECT id, descricao, valor, valor_pago, vencimento, status, automatica FROM contas_receber
           WHERE locacao_id=? AND status <> 'cancelado' ORDER BY automatica DESC, id""", (locacao_id,)
    ).fetchall() if locacao["origem"] == "sistema" else []
    valor_exibicao = valor_exibicao_locacao(conn, locacao)
    # contrato migrado da planilha: o equipamento de cada item pode ser escolhido/corrigido no catálogo
    equipamentos_catalogo = conn.execute("SELECT id, nome, categoria FROM equipamentos ORDER BY nome").fetchall() if locacao["origem"] == "migrado" else []
    os_contrato = manut.os_do_contexto(conn, locacao_id=locacao_id)
    # MEL-05: logo depois de salvar um relatório que voltou com defeito, a faixa do aviso oferece "Abrir manutenção" (o endereço leva o número do relatório; só vale com o aviso assinado do sistema)
    pedido_de_oferta = request.query_params.get("manutencao", "")
    oferta_de_manutencao = manut.atalhos_de_manutencao_do_relatorio(conn, locacao_id, int(pedido_de_oferta)) if (
        pedido_de_oferta.isascii() and pedido_de_oferta.isdigit() and len(pedido_de_oferta) <= 12) else []
    renovacoes = conn.execute(
        "SELECT * FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id", (locacao_id,)
    ).fetchall() if locacao["origem"] == "sistema" else []
    efetivo = status_do_contrato(conn, locacao_id)  # a mesma definição da lista e do Dashboard
    # etiqueta "com defeito": só enquanto a situação ainda não é "Devolvido danificado" (que já diz isso)
    etiqueta_de_defeito = efetivo != "devolvido_danificado" and conn.execute("SELECT 1 FROM relatorios_devolucao WHERE locacao_id=? AND com_defeito=1 LIMIT 1", (locacao_id,)).fetchone() is not None
    conn.close()
    # "Marcar como não devolvido" só existe com o prazo vencido e equipamento ainda com o cliente
    # (as mesmas regras de marcar_nao_devolvido); o resto do encerramento é automático
    pode_marcar_nao_devolvido = bool(
        locacao["origem"] == "sistema" and locacao["status_operacional"] != "encerrado" and saldo_total_em_posse > 0 and not locacao["situacao_manual"]
        and locacao["data_devolucao_prevista"] and locacao["data_devolucao_prevista"] < datetime.now().strftime("%Y-%m-%d %H:%M")
    )

    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "os_contrato": os_contrato, "remessa_cobrada": cobranca_remessas["remessa_por_relatorio"], "nao_devolvido": cobranca_remessas["nao_devolvido"],
        "renovacoes": renovacoes,
        "periodo_nomes": _NOME_PERIODO,
        "locacao": locacao, "itens": itens, "acessorios": acessorios, "pendencias": pendencias, "historico": historico,
        "saldo_itens": saldo_itens, "saldo_total_em_posse": saldo_total_em_posse, "financeiro": financeiro,
        "contas_contrato": contas_contrato, "status_label": STATUS_LABELS.get(efetivo, (locacao["status_operacional"], "pill-muted")), "etiqueta_de_defeito": etiqueta_de_defeito,
        "lancamentos": lancamentos, "versao_devolucao": versao_devolucao,
        "valor_exibicao": valor_exibicao, "pode_marcar_nao_devolvido": pode_marcar_nao_devolvido,
        "equipamentos_catalogo": equipamentos_catalogo, "hoje_iso": datetime.now().strftime("%Y-%m-%d"),
        "oferta_de_manutencao": oferta_de_manutencao if ctx.get("flash") else [],        # sem o aviso assinado, o número sozinho no endereço não mostra nada
    })
    return templates.TemplateResponse(request, "locacoes_detalhe.html", ctx)


@router.post("/{locacao_id}/numero_original")
def atualizar_numero_original(locacao_id: int, numero_original: str = Form(...)):
    """Corrige o número/identificação de uma locação migrada da planilha — para erros
    de digitação/importação (ex.: 'xxxxxx' em vez do número real)."""
    numero_original = numero_original.strip()
    erro_texto = validar_textos(("O número", numero_original, LIMITE_CODIGO))
    if erro_texto:
        return redirect_msg(f"/locacoes/{locacao_id}", erro_texto, "danger")
    conn = get_connection()
    locacao = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    if locacao["origem"] != "migrado":
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", "Este campo só pode ser editado em contratos migrados da planilha.", "danger")
    if not numero_original:
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", "Informe o número ou a identificação do contrato.", "danger")
    gravar_numero_do_contrato_migrado(conn, locacao_id, numero_original)       # também tira da Fila de revisão o que dependia do número
    conn.commit()
    conn.close()
    return redirect_msg(f"/locacoes/{locacao_id}", "Número atualizado.")


@router.post("/{locacao_id}/observacoes")
def atualizar_observacoes(locacao_id: int, observacoes: str = Form("")):
    """Observações avulsas de um contrato migrado da planilha, escritas na própria ficha (ele não abre na Calculadora). Contrato do sistema tem o campo no formulário da
    Calculadora (Editar). Texto em branco limpa as observações."""
    observacoes = texto_de_varias_linhas(observacoes)
    erro = validar_textos(("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return redirect_msg(f"/locacoes/{locacao_id}", erro, "danger")
    conn = get_connection()
    locacao = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    if locacao["origem"] != "migrado":
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", "Neste contrato as observações são editadas pelo botão Editar do contrato.", "danger")
    conn.execute("UPDATE locacoes SET observacoes=?, atualizado_em=datetime('now','localtime') WHERE id=?", (observacoes.strip() or None, locacao_id))
    conn.commit()
    conn.close()
    return redirect_msg(f"/locacoes/{locacao_id}", "Observações salvas.")


@router.post("/{locacao_id}/data")
def atualizar_data(locacao_id: int, data_evento: str = Form("")):
    """Corrige a data de um contrato migrado da planilha (erro de importação, como "data ilegível" na fila de revisão).
    Só vale para contratos migrados; a data nova tem de ser uma data que existe, sem ser futura. Corrigir a data também
    tira da fila de revisão o problema "data ilegível/implausível" desse contrato."""
    conn = get_connection()
    locacao = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    if locacao["origem"] != "migrado":
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", "A data só pode ser corrigida aqui em contratos migrados da planilha.", "danger")
    erro, data_iso = validar_data_do_contrato_antigo(data_evento)
    if erro:
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", erro, "danger")
    gravar_data_do_contrato_migrado(conn, locacao_id, data_iso)               # também tira da Fila de revisão "Contrato sem data" e "Ano do contrato destoa"
    conn.commit()
    conn.close()
    return redirect_msg(f"/locacoes/{locacao_id}", "Data atualizada.")


@router.post("/{locacao_id}/equipamentos")
def atualizar_equipamentos_dos_itens(
    locacao_id: int, item_id: list[int] = Form([]), equipamento_id: list[str] = Form([]),
):
    """Mapeia (ou corrige) o equipamento do catálogo de cada item de um contrato migrado da planilha — o "Item não mapeado
    ao catálogo" da fila de revisão. Só vale para contratos migrados. Confere tudo antes de gravar qualquer coisa; item que
    passa a ter equipamento sai da fila de revisão."""
    conn = get_connection()
    locacao = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    voltar = f"/locacoes/{locacao_id}"
    if locacao["origem"] != "migrado":
        conn.close()
        return redirect_msg(voltar, "O equipamento dos itens só pode ser corrigido aqui em contratos migrados da planilha.", "danger")
    if len(item_id) != len(equipamento_id):
        conn.close()
        return redirect_msg(voltar, "Não foi possível ler a lista de itens. Recarregue a página e tente de novo.", "danger")
    atuais = {r["id"]: r["equipamento_id"] for r in conn.execute("SELECT id, equipamento_id FROM locacao_itens WHERE locacao_id=?", (locacao_id,))}
    catalogo = {r["id"] for r in conn.execute("SELECT id FROM equipamentos")}
    mudancas = []
    for iid, escolhido in zip(item_id, equipamento_id):
        if iid not in atuais:
            conn.close()
            return redirect_msg(voltar, "Um dos itens não pertence a este contrato. Recarregue a página e tente de novo.", "danger")
        escolhido = escolhido.strip()
        novo = int(escolhido) if escolhido.isdigit() else None
        if escolhido and novo not in catalogo:
            conn.close()
            return redirect_msg(voltar, "Um dos equipamentos escolhidos não existe no catálogo. Recarregue a página e tente de novo.", "danger")
        if novo != atuais[iid]:
            mudancas.append((iid, novo))
    ligar_itens_ao_equipamento(conn, mudancas)
    conn.commit()
    conn.close()
    if not mudancas:
        return redirect_msg(voltar, "Nenhum equipamento foi alterado.")
    return redirect_msg(voltar, "Equipamento atualizado." if len(mudancas) == 1 else f"Equipamentos atualizados ({len(mudancas)} itens).")


@router.post("/{locacao_id}/status")
def atualizar_status(
    locacao_id: int, status_financeiro: str = Form(...), status_operacional: str = Form(None),
    confirmar_ajuste: str = Form(""), situacao_manual: str = Form(None), request: Request = None,
):
    # só os valores que a tela oferece: um texto qualquer respondia "Status atualizado" sem mudar nada
    # ("automatico" não é gravado: é o pedido de voltar a calcular pelos pagamentos, que só a ficha do contrato do sistema oferece)
    if status_financeiro not in STATUS_FINANCEIRO_OPCOES and status_financeiro != "automatico":
        return redirect_msg(f"/locacoes/{locacao_id}", "Situação de pagamento inválida. Escolha uma das opções da lista.", "danger")
    if isinstance(status_operacional, str) and status_operacional and status_operacional not in ("aberto", "encerrado"):
        return redirect_msg(f"/locacoes/{locacao_id}", "Situação do contrato inválida. Escolha uma das opções da lista.", "danger")
    situacao_manual = situacao_manual if isinstance(situacao_manual, str) else None          # quem chama a função direto, sem o campo, recebe o padrão do Form (um objeto): vale como "sem o campo"
    if situacao_manual is not None and situacao_manual not in ("", "automatico", "nao_aplicavel"):
        return redirect_msg(f"/locacoes/{locacao_id}", "Ajuste da situação do contrato inválido. Escolha uma das opções da lista.", "danger")
    conn = get_connection()
    locacao = conn.execute(
        f"SELECT origem, status_operacional, status_financeiro, cliente_id, situacao_manual, {numero_do_contrato_sql('', f'#{locacao_id}')} AS numero FROM locacoes WHERE id=?", (locacao_id,)
    ).fetchone()
    if not locacao:
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    if status_financeiro == "automatico" and locacao["origem"] != "sistema":
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}", "Situação de pagamento inválida. Escolha uma das opções da lista.", "danger")
    # Para locações criadas no sistema, o status operacional só muda via finalização do
    # relatório de devolução — o prazo vencer não encerra o contrato sozinho.
    novo_status_operacional = locacao["status_operacional"]
    if locacao["origem"] == "migrado" and status_operacional:
        novo_status_operacional = status_operacional
    # Contrato do sistema: só Cortesia, Não aplicável e Não recebido são ajustes manuais. Pago, Parcial
    # e Pendente são calculados dos pagamentos dos relatórios (sincronizar_conta_receber_contrato, logo
    # abaixo) — qualquer outro valor enviado aqui significa "automático".
    if locacao["origem"] == "sistema" and status_financeiro not in STATUS_FINANCEIRO_MANUAIS:
        status_financeiro = "pendente"
    # Cortesia/Não aplicável zeram o "valor pago" exibido na conta a receber (sincronizar_conta_receber_contrato)
    # — se já existe dinheiro de fato recebido (relatórios + Financeiro), esse ajuste precisa de confirmação
    # explícita, senão vira um jeito fácil (por engano ou não) de esconder que um cliente pagou.
    pago = 0
    if locacao["origem"] == "sistema" and status_financeiro in ("cortesia", "nao_aplicavel"):
        pago = calcular_financeiro_locacao(conn, locacao_id)["valor_pago"]
        if pago > 0 and not confirmar_ajuste.strip():
            conn.close()
            return redirect_msg(
                f"/locacoes/{locacao_id}",
                f"Este contrato já tem {fmt_moeda(pago)} de pagamento registrado (nos relatórios ou no "
                "Financeiro). Marque a confirmação para ajustar mesmo assim — o valor recebido não some "
                "do Caixa, mas deixa de aparecer nesta tela como pagamento do contrato.",
                "danger",
            )
    # ajuste manual da situação: sem o campo (formulário antigo) fica como estava; "Automático" volta a calcular pelos prazos e relatórios
    nova_situacao_manual = locacao["situacao_manual"] if situacao_manual is None else ("nao_aplicavel" if situacao_manual == "nao_aplicavel" else None)
    conn.execute(
        """UPDATE locacoes SET status_operacional=?, status_financeiro=?, situacao_manual=?,
                                status_revisao='confirmado', atualizado_em=datetime('now','localtime')
           WHERE id=?""",
        (novo_status_operacional, status_financeiro, nova_situacao_manual, locacao_id),
    )
    aplicar_restricao_por_financeiro(conn, locacao["cliente_id"], status_financeiro)
    recalcular_valor_total_contrato(conn, locacao_id)  # mantém a conta a receber espelhada em dia
    # voltar de "Não recebido" NÃO tira a restrição que essa marcação criou (decisão do usuário: manter e avisar);
    # quem decide liberar o cliente é a pessoa, pela ficha dele
    aviso = None
    if locacao["status_financeiro"] == "nao_recebido" and status_financeiro != "nao_recebido":
        cliente = conn.execute(
            "SELECT nome, restricao, restricao_motivo, ativo FROM clientes WHERE id=?", (locacao["cliente_id"],)
        ).fetchone()
        if cliente and cliente["restricao"] and cliente["restricao_motivo"] == FINANCEIRO_MOTIVO_RESTRICAO["nao_recebido"]:
            aviso = (f'O cliente "{cliente["nome"]}" continua com restrição ("{cliente["restricao_motivo"]}")'
                     f'{" e inativo" if not cliente["ativo"] else ""}. Para liberar, abra a ficha dele em Clientes.')
    conn.commit()
    conn.close()
    _registrar_o_ajuste_manual(request, locacao, status_financeiro, novo_status_operacional, nova_situacao_manual, pago)
    if aviso:
        return redirect_msg(f"/locacoes/{locacao_id}", f"Situação atualizada. {aviso}", "warning")
    return redirect_msg(f"/locacoes/{locacao_id}", "Situação atualizada.")


def _registrar_o_ajuste_manual(request, locacao, status_financeiro, status_operacional, nova_situacao_manual, pago):
    """No contrato da planilha antiga, o pagamento e a situação são sempre escolhidos por uma pessoa: toda mudança fica registrada. No contrato do sistema,
    Cortesia, Não aplicável e Não recebido são ajustes feitos por uma PESSOA (os outros valores do pagamento são calculados dos relatórios) e tiram o contrato do faturamento: cada mudança
    deixa uma linha na Atividade com quem fez e de qual valor para qual (MEL-12 da revisão geral de 10/11/2026). O mesmo vale para o ajuste da situação do contrato para Não aplicável.
    `pago` é o que o contrato já tinha de pagamento registrado quando o ajuste (Cortesia ou Não aplicável) foi confirmado; 0 se não tinha."""
    from app.main import logger
    usuario = getattr(getattr(request, "state", None), "usuario", None)
    antes, depois = locacao["status_financeiro"], status_financeiro
    if antes != depois and (locacao["origem"] == "migrado" or antes in STATUS_FINANCEIRO_MANUAIS or depois in STATUS_FINANCEIRO_MANUAIS):
        confirmado = f" O contrato já tinha {fmt_moeda(pago)} de pagamento registrado e o ajuste foi confirmado." if pago else ""
        logger.warning("[ATIVIDADE] Pagamento do contrato %s ajustado por %s: de %s para %s.%s", locacao["numero"], usuario, FINANCEIRO_LABELS.get(antes, antes), FINANCEIRO_LABELS.get(depois, depois), confirmado)
    if locacao["status_operacional"] != status_operacional:
        rotulo = {"aberto": "Aberto", "encerrado": "Devolvido"}         # os nomes da ficha do contrato da planilha
        logger.warning("[ATIVIDADE] Situação do contrato %s ajustada por %s: de %s para %s.", locacao["numero"], usuario,
                       rotulo.get(locacao["status_operacional"], locacao["status_operacional"]), rotulo.get(status_operacional, status_operacional))
    if (locacao["situacao_manual"] or None) != (nova_situacao_manual or None):
        rotulo = {None: "Automático", "nao_aplicavel": "Não aplicável"}
        logger.warning("[ATIVIDADE] Situação do contrato %s ajustada por %s: de %s para %s.", locacao["numero"], usuario,
                       rotulo.get(locacao["situacao_manual"] or None, locacao["situacao_manual"]), rotulo.get(nova_situacao_manual or None, nova_situacao_manual))


@router.post("/{locacao_id}/devolucao-ao-cliente")
def devolucao_ao_cliente(
    request: Request, locacao_id: int, valor: float = Form(...), forma_pagamento: str = Form(""), responsavel: str = Form(""), data_hora: str = Form(""),
    versao: str = Form(""),
):
    """O cliente pagou mais do que o contrato passou a valer (devolveu o equipamento antes do prazo): registra a devolução do dinheiro a ele — uma saída no Caixa
    ligada ao contrato. O aviso "Pago a mais" da ficha e do Financeiro some quando tudo foi devolvido (ver registrar_devolucao_ao_cliente)."""
    voltar = f"/locacoes/{locacao_id}"
    erro = validar_valor(valor, "O valor da devolução")
    if not erro:
        erro, data_fmt = validar_data_hora(data_hora, "A data da devolução")
    if not erro:
        erro, forma_pagamento = validar_forma_pagamento(forma_pagamento)
    erro = erro or validar_textos(("O nome de quem devolveu", responsavel, LIMITE_NOME))
    if erro:
        return redirect_msg(voltar, erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    if mudou_desde_a_tela(versao, versao_da_devolucao(conn, locacao_id)):
        return recusa_de_devolucao_repetida(conn, voltar)
    erro = registrar_devolucao_ao_cliente(conn, locacao_id, valor, forma_pagamento, responsavel, data_fmt)
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg("/locacoes" if erro.startswith("Contrato não") else voltar, erro, "danger")
    restante = calcular_financeiro_locacao(conn, locacao_id)["pago_a_mais"]
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning("[ATIVIDADE] Devolução de %s ao cliente registrada no contrato %s por %s (pago a mais que ainda falta devolver: %s).",
                   fmt_moeda(valor), locacao_id, getattr(request.state, "usuario", None), fmt_moeda(restante))
    resto = f" Ainda falta devolver {fmt_moeda(restante)}." if restante else " O contrato não tem mais pagamento a mais."
    return redirect_msg(voltar, f"Devolução de {fmt_moeda(valor)} ao cliente registrada; a saída está no Caixa.{resto}")


def _resumo_do_contrato_a_excluir(conn, locacao_id, pago):
    """O que sai com o contrato, para a linha da Atividade: o que entrou e o que voltou ao cliente, o número, o cliente, o valor e as peças ainda na rua. É lido antes de apagar."""
    contrato = locacao_com_cliente(conn, locacao_id)
    if contrato is None:
        return ""
    devolvido = devolvido_ao_cliente(conn, locacao_id)
    entrou = somar([pago, devolvido])         # `pago` já desconta o que voltou ao cliente
    texto = ""
    if entrou > 0:
        texto = f" com {fmt_moeda(entrou)} de pagamento já registrado" + (f" e {fmt_moeda(devolvido)} devolvidos ao cliente" if devolvido > 0 else "") + " (confirmado explicitamente)"
    texto += f": número {numero_do_contrato(contrato)}, cliente {contrato['cliente_nome'] or 'sem cadastro'}, valor de {fmt_moeda(valor_exibicao_locacao(conn, contrato) or 0)}"
    em_posse = calcular_saldo_locacao(conn, locacao_id)[1] if contrato["origem"] == "sistema" else 0       # no contrato da planilha antiga o saldo não é acompanhado
    return texto + (f", {plural(em_posse, 'equipamento', 'equipamentos')} ainda com o cliente." if em_posse > 0 else ".")


@router.post("/{locacao_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def excluir(request: Request, locacao_id: int, confirmar_exclusao: str = Form("")):
    conn = get_connection()
    pago_antes = pagamento_registrado_no_contrato(conn, locacao_id)
    resumo = _resumo_do_contrato_a_excluir(conn, locacao_id, pago_antes)
    erro = excluir_locacao(conn, locacao_id, confirmar_com_pagamento=bool(confirmar_exclusao.strip()))
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg("/locacoes" if erro.startswith("Contrato não") else f"/locacoes/{locacao_id}", erro, "danger")
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning("[ATIVIDADE] Contrato %s excluído por %s%s", locacao_id, getattr(request.state, "usuario", None), resumo)
    if pago_antes > 0:
        return redirect_msg("/locacoes", f"Contrato excluído. {fmt_moeda(pago_antes)} de recebimento saíram do caixa.")
    return redirect_msg("/locacoes", "Contrato excluído.")


@router.post("/{locacao_id}/nao-devolvido")
def marcar_contrato_nao_devolvido(request: Request, locacao_id: int):
    """O contrato que teve tudo devolvido se encerra sozinho (ver sincronizar_encerramento); esta é a única
    forma manual de encerrar: declarar que o equipamento que ficou com o cliente depois do prazo não vai voltar
    (ver marcar_nao_devolvido)."""
    conn = get_connection()
    erro, info = marcar_nao_devolvido(conn, locacao_id)
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg("/locacoes" if erro.startswith("Contrato não") else f"/locacoes/{locacao_id}", erro, "danger")
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning(
        "[ATIVIDADE] Contrato %s marcado como não devolvido por %s: %s com o cliente, cobrados em %s.",
        locacao_id, getattr(request.state, "usuario", None), plural(info["em_posse"], "equipamento", "equipamentos"), fmt_moeda(info["cobrado"]),
    )
    return redirect_msg(
        f"/locacoes/{locacao_id}",
        "Contrato marcado como não devolvido: o equipamento que ficou com o cliente foi cobrado pelos dias até hoje"
        + (f" ({fmt_moeda(info['cobrado'])} no total, com o frete e os acessórios, se ainda não tinham sido cobrados)" if info["cobrado"] else "")
        + ", o pagamento ficou como Não recebido e o cliente foi marcado com restrição.",
    )


@router.get("/{locacao_id}/renovar/previa")
def previa_da_renovacao(locacao_id: int, periodo: str = "", vezes: int = 1):
    """O novo término e a cobrança de uma renovação que ainda não foi confirmada, para a prévia da tela do contrato: {"termino", "valor"}. A mesma conta de renovar_contrato
    (calcular_renovacao); não grava nada. O que a renovação recusaria volta como {"termino": None, "valor": None, "erro": o motivo}, sempre com status 200 (como a prévia de
    relatorio/simular: a tela mostra o motivo no lugar da prévia)."""
    def sem_previa(motivo):
        return {"termino": None, "valor": None, "erro": motivo}

    if periodo not in PERIODO_DIAS or not 1 <= vezes <= 60:
        return sem_previa("Escolha o período e de 1 a 60 vezes.")
    conn = get_connection()
    try:
        locacao = conn.execute("SELECT origem, status_operacional, data_devolucao_prevista, data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
        if not locacao or locacao["origem"] != "sistema":
            return sem_previa("Contrato não encontrado. Volte à lista e abra de novo.")
        base = locacao["data_devolucao_prevista"] or locacao["data_hora_inicio"]
        if locacao["status_operacional"] == "encerrado" or not base:
            return sem_previa("Este contrato já foi encerrado, por isso não pode ser renovado.")
        termino, valor = calcular_renovacao(conn, locacao_id, base, periodo, vezes)
    finally:
        conn.close()
    return {"termino": termino, "valor": valor}


@router.post("/{locacao_id}/renovar")
def renovar_contrato(request: Request, locacao_id: int, periodo: str = Form(...), vezes: int = Form(1)):
    """Renovação: escolhe o período (diária, semana, quinzena ou mês) e quantos. O término previsto
    avança esse tempo a partir do término atual, a cobrança correspondente ao que o cliente ainda tem
    do contrato original é lançada no valor do contrato (as remessas são cobradas na devolução, pelos
    dias reais) e o vencimento da conta a receber acompanha o novo término. Fica registrada em
    locacao_renovacoes e a mais recente pode ser desfeita. Só vale para contratos criados no sistema
    e ainda abertos (para antecipar ou corrigir a data, o caminho continua sendo "Editar")."""
    voltar = f"/locacoes/{locacao_id}"
    if periodo not in PERIODO_DIAS:
        return redirect_msg(voltar, "Escolha o período da renovação.", "danger")
    if not 1 <= vezes <= 60:
        return redirect_msg(voltar, "Informe de 1 a 60 períodos.", "danger")
    conn = get_connection()
    locacao = conn.execute(
        "SELECT origem, status_operacional, data_devolucao_prevista, data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo.", "danger")
    if locacao["status_operacional"] == "encerrado":
        conn.close()
        return redirect_msg(voltar, "Contrato já encerrado — não há o que renovar.", "danger")
    base = locacao["data_devolucao_prevista"] or locacao["data_hora_inicio"]
    if not base:
        conn.close()
        return redirect_msg(voltar, "O contrato não tem término previsto para renovar.", "danger")

    nova, valor = calcular_renovacao(conn, locacao_id, base, periodo, vezes)
    conn.execute(
        """INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_anterior, data_nova, valor, usuario)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (locacao_id, periodo, vezes, base, nova, valor, getattr(request.state, "usuario", None)),
    )
    conn.execute(
        "UPDATE locacoes SET data_devolucao_prevista=?, atualizado_em=datetime('now','localtime') WHERE id=?",
        (nova, locacao_id),
    )
    acompanhar_vencimento(conn, locacao_id, base, nova)
    recalcular_valor_total_contrato(conn, locacao_id)  # soma a renovação e atualiza a conta a receber
    conn.commit()
    conn.close()

    mensagem = f"Contrato renovado até {fmt_data_hora(nova)}."
    mensagem += (f" Cobrança lançada: {fmt_moeda(valor)} (o que a devolução cobraria a mais até o novo término); o vencimento da conta a receber acompanhou o novo término."
                 if valor else " Nenhuma cobrança a mais: até o novo término a devolução cobra o mesmo valor (ou não há nada do contrato original com o cliente); o vencimento acompanhou o novo término.")
    return redirect_msg(voltar, mensagem)


@router.post("/{locacao_id}/renovacoes/{renovacao_id}/desfazer", dependencies=[Depends(exigir_confirmacao)])
def desfazer_renovacao(request: Request, locacao_id: int, renovacao_id: int):
    """Desfaz a renovação MAIS RECENTE (e só ela, e só enquanto o contrato está aberto e o término
    ainda é o que ela definiu): volta o término anterior, tira a cobrança e o vencimento acompanha."""
    voltar = f"/locacoes/{locacao_id}"
    conn = get_connection()
    locacao = conn.execute(
        "SELECT origem, status_operacional, data_devolucao_prevista, valor_original, numero_contrato, numero_original, numero_sistema FROM locacoes WHERE id=?", (locacao_id,)
    ).fetchone()
    ultima = conn.execute(
        "SELECT * FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", (locacao_id,)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema" or not ultima:
        conn.close()
        return redirect_msg("/locacoes", "Renovação não encontrada. Volte à lista e abra de novo.", "danger")
    if ultima["id"] != renovacao_id:
        conn.close()
        return redirect_msg(voltar, "Só a renovação mais recente pode ser desfeita.", "danger")
    if locacao["status_operacional"] == "encerrado":
        conn.close()
        return redirect_msg(voltar, "Contrato já encerrado — a renovação não pode mais ser desfeita.", "danger")
    if locacao["data_devolucao_prevista"] != ultima["data_nova"]:
        conn.close()
        return redirect_msg(voltar, "O término do contrato foi alterado depois desta renovação — ajuste a data em \"Editar\".", "danger")
    # sem esta renovação o contrato vale menos: as parcelas lançadas à mão não podem ficar acima disso
    erro_parcelas = recusa_parcelas_acima_do_contrato(
        conn, locacao_id, valor_do_contrato_com(conn, locacao_id, locacao["valor_original"], sem_renovacao_id=renovacao_id), "desfazer")
    if erro_parcelas:
        conn.close()
        return redirect_msg(voltar, erro_parcelas, "danger")
    if ultima["data_anterior"]:
        conn.execute(
            "UPDATE locacoes SET data_devolucao_prevista=?, atualizado_em=datetime('now','localtime') WHERE id=?",
            (ultima["data_anterior"], locacao_id),
        )
        acompanhar_vencimento(conn, locacao_id, ultima["data_nova"], ultima["data_anterior"])
    conn.execute("DELETE FROM locacao_renovacoes WHERE id=?", (renovacao_id,))
    recalcular_valor_total_contrato(conn, locacao_id)
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning("[ATIVIDADE] Renovação do contrato %s desfeita por %s: número %s, cobrança de %s retirada; o término voltou de %s para %s (quem renovou: %s).",
                   locacao_id, getattr(request.state, "usuario", None), numero_do_contrato(locacao), fmt_moeda(ultima["valor"] or 0), fmt_data_hora(ultima["data_nova"]),
                   fmt_data_hora(ultima["data_anterior"]), ultima["usuario"] or SEM_NUMERO)
    return redirect_msg(voltar, "Renovação desfeita — término e cobrança voltaram ao que eram antes.")
