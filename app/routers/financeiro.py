from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse

from app.confirmacao import exigir_confirmacao
from app.database import ate_alguem_gravar, get_connection, lembrar
from app.edicao_simultanea import (
    alterado_por_outra_pessoa, mudou_desde_a_tela, recusa_de_edicao_simultanea, recusa_de_pagamento_repetido, versao_do_pagamento, versao_do_registro,
)
from app.caixa import buscar_lancamento, dados_da_conta, editar_lancamento, excluir_lancamento, resumo_do_caixa
from app.dinheiro import arredondar, centavos, excede, quitado, reais
from app.validacao import LIMITE_NOME, ler_inteiro, validar_data, validar_data_hora, validar_forma_pagamento, validar_textos, validar_valor
from app.utils import (
    base_ctx, redirect_msg, resolver_ordenacao, intervalo_periodo, total_em_aberto, lancar_conta_do_contrato, registrar_recebimento_do_contrato,
    editar_conta_do_contrato, cancelar_conta_do_contrato, contratos_com_pagamento_a_mais, valor_livre_do_contrato, fmt_moeda, FINANCEIRO_LABELS, calcular_financeiro_locacao,
    composicao_valor_contrato, valor_exibicao_locacao, excluir_conta_a_receber, recebido_na_conta, fmt_data, fmt_data_hora, SEM_NUMERO,
    numero_do_contrato_sql, lancar_entrada_no_caixa, pagina_valida,
)

router = APIRouter(prefix="/financeiro")
ID_MAXIMO = 2**63 - 1       # o maior número que o banco guarda; um id maior que isso não é de ninguém
PAGE_SIZE = 40              # linhas por página nas três listas (a receber, a pagar e o caixa); os totais do topo são sempre os da lista inteira

COLUNAS_RECEBER = {
    # "_padrao" nunca é clicável — só define a ordem inicial (em aberto primeiro,
    # depois por vencimento mais próximo); o "ASC" do padrão da função se aplica
    # ao trecho final (cr.vencimento), então não mude direcao_padrao aqui sem
    # conferir a query gerada.
    "_padrao": "(cr.status IN ('aberto','parcial')) DESC, cr.vencimento",
    "cliente": "c.nome", "descricao": "cr.descricao", "valor": "cr.valor",
    "vencimento": "cr.vencimento", "status": "cr.status",
}
COLUNAS_PAGAR = {
    "_padrao": "(cp.status IN ('aberto','parcial')) DESC, cp.vencimento",
    "fornecedor": "f.razao_social", "descricao": "cp.descricao", "valor": "cp.valor",
    "vencimento": "cp.vencimento", "status": "cp.status",
}
COLUNAS_MOVIMENTACOES = {
    "data": "data", "tipo": "tipo", "categoria": "categoria", "descricao": "descricao", "valor": "valor",
}


def _filtro_das_contas(alias, colunas_de_busca, q, status, periodo, periodo_inicio, periodo_fim):
    """O WHERE (e os parâmetros) da lista de contas a receber (alias "cr") ou a pagar (alias "cp"): busca livre nas colunas dadas + situação +
    período sobre o vencimento (a data que importa pra saber o que está por vencer/venceu) — o mesmo padrão de filtro já usado em Locações."""
    where = ["1=1"]
    params = []
    if q:
        where.append("(" + " OR ".join(f"{coluna} LIKE ?" for coluna in colunas_de_busca) + ")")
        params += [f"%{q}%"] * len(colunas_de_busca)
    if status == "vencido":
        # só conta com saldo: a mesma regra do Dashboard e da Inadimplência (uma conta sem nada a receber não está "vencida"); o saldo é conferido em centavos, como no resto
        where.append(f"{alias}.status IN ('aberto','parcial') AND {alias}.vencimento < date('now','localtime') AND ROUND(({alias}.valor - {alias}.valor_pago) * 100) > 0")
    elif status:
        where.append(f"{alias}.status = ?")
        params.append(status)
    inicio, fim = intervalo_periodo(periodo, periodo_inicio, periodo_fim)
    if inicio:
        where.append(f"{alias}.vencimento >= ?")
        params.append(inicio)
    if fim:
        where.append(f"{alias}.vencimento <= ?")
        params.append(fim)
    return " AND ".join(where), params


def _filtro_do_caixa(inicio, fim):
    """O WHERE (e os parâmetros) da lista do caixa para um período ('AAAA-MM-DD', os dois dias entram; sem nenhum, tudo): só o DIA do lançamento conta, porque um pagamento de conta guarda a hora junto
    e o último dia do período não pode perdê-lo (a mesma regra de resumo_do_caixa)."""
    onde, parametros = ["1 = 1"], []
    if inicio:
        onde.append("substr(data, 1, 10) >= ?")
        parametros.append(inicio)
    if fim:
        onde.append("substr(data, 1, 10) <= ?")
        parametros.append(fim)
    return " AND ".join(onde), parametros


def _rotulo_do_periodo_do_caixa(inicio, fim):
    """Como o quadro "Resumo do caixa" chama o período da lista, (nome da linha, datas): ("Tudo, desde o começo", "") sem filtro, ou ("Período da lista", "01/03/2026 a 31/03/2026")."""
    if inicio and fim:
        return "Período da lista", f"{fmt_data(inicio)} a {fmt_data(fim)}"
    if inicio:
        return "Período da lista", f"a partir de {fmt_data(inicio)}"
    if fim:
        return "Período da lista", f"até {fmt_data(fim)}"
    return "Tudo, desde o começo", ""


def _resumo_da_aba_caixa(conn, inicio, fim):
    """O quadro "Resumo do caixa" (MEL-07 da revisão geral de 10/11/2026), três linhas (nome, datas, resumo): entradas, saídas e saldo de hoje, deste mês e do período da lista (ou desde o começo); hoje e este mês não mudam com o filtro."""
    hoje = date.today()
    inicio_do_mes, fim_do_mes = intervalo_periodo("mes", "", "")
    return [
        ("Hoje", fmt_data(hoje.isoformat()), resumo_do_caixa(conn, hoje.isoformat(), hoje.isoformat())),
        ("Este mês", hoje.strftime("%m/%Y"), resumo_do_caixa(conn, inicio_do_mes, fim_do_mes)),
        (*_rotulo_do_periodo_do_caixa(inicio, fim), resumo_do_caixa(conn, inicio, fim)),
    ]


def _movimentacoes_do_caixa(conn, order_mov, limite, deslocamento, inicio=None, fim=None):
    """Uma página do fluxo de caixa (`limite` linhas a partir de `deslocamento`) do período pedido (sem período, tudo), cada linha com o seu vínculo (de onde vem)."""
    # fluxo de caixa = lançamentos manuais + cada pagamento registrado num relatório de contrato
    # (ver a view v_fluxo_caixa em schema.sql) — o caixa nunca deixa de fora o que foi recebido
    onde, parametros = _filtro_do_caixa(inicio, fim)
    movimentacoes = [dict(r) for r in conn.execute(
        f"SELECT * FROM v_fluxo_caixa WHERE {onde} ORDER BY {order_mov} NULLS LAST, id DESC LIMIT ? OFFSET ?", [*parametros, limite, deslocamento]).fetchall()]
    # de onde vem cada linha: lançamento avulso, pagamento de uma conta (ambos se editam aqui) ou o "valor pago" de um
    # relatório de contrato (id negativo na view: se corrige no relatório)
    ids = [m["id"] for m in movimentacoes if m["id"] > 0]
    ligadas = {}
    if ids:
        ligadas = {r["id"]: r for r in conn.execute(
            f"SELECT id, conta_receber_id, conta_pagar_id FROM movimentacoes WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()}
    for m in movimentacoes:
        if m["id"] < 0:
            m["vinculo"], m["relatorio_id"] = "relatorio", -m["id"]
        else:
            r = ligadas.get(m["id"])
            m["vinculo"] = "conta_receber" if r and r["conta_receber_id"] else ("conta_pagar" if r and r["conta_pagar_id"] else "avulso")
    return movimentacoes


@ate_alguem_gravar
def _contratos_com_valor_livre(conn):
    """Os contratos que ainda têm valor sem conta própria: o formulário de nova conta pode ligar a conta a um deles."""
    contratos_livres = []
    for c in conn.execute(
        f"""SELECT l.id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS numero, l.cliente_id, cl.nome AS cliente_nome,
                  l.status_financeiro, cr.valor AS conta_valor, cr.valor_pago AS conta_valor_pago
           FROM contas_receber cr JOIN locacoes l ON l.id = cr.locacao_id LEFT JOIN clientes cl ON cl.id = l.cliente_id
           WHERE cr.automatica = 1 AND cr.status <> 'cancelado' AND cr.valor > cr.valor_pago ORDER BY l.id DESC"""
    ).fetchall():
        # a mesma conta de valor_livre_do_contrato (o que falta receber na conta automática), com a conta já lida aqui: sem uma consulta por contrato
        livre = reais(max(centavos(c["conta_valor"]) - centavos(c["conta_valor_pago"]), 0))
        if livre > 0 and c["status_financeiro"] not in ("cortesia", "nao_aplicavel", "nao_recebido"):
            contratos_livres.append({"id": c["id"], "numero": c["numero"], "cliente_id": c["cliente_id"],
                                     "cliente_nome": c["cliente_nome"] or "—", "livre": livre})
    return contratos_livres


@router.get("", response_class=HTMLResponse)
def index(
    request: Request, tab: str = "receber", locacao_id: str = "",
    q_receber: str = "", status_receber: str = "", periodo_receber: str = "",
    periodo_inicio_receber: str = "", periodo_fim_receber: str = "",
    q_pagar: str = "", status_pagar: str = "", periodo_pagar: str = "",
    periodo_inicio_pagar: str = "", periodo_fim_pagar: str = "", pagina: int = 1,
    periodo_mov: str = "", periodo_inicio_mov: str = "", periodo_fim_mov: str = "",
):
    from app.main import templates
    conn = get_connection()

    order_receber, ord_receber, dir_receber = resolver_ordenacao(
        request, COLUNAS_RECEBER, padrao="_padrao", chave="ord_receber")
    order_pagar, ord_pagar, dir_pagar = resolver_ordenacao(
        request, COLUNAS_PAGAR, padrao="_padrao", chave="ord_pagar")
    order_mov, ord_mov, dir_mov = resolver_ordenacao(
        request, COLUNAS_MOVIMENTACOES, padrao="data", direcao_padrao="desc", chave="ord_mov")

    where_receber_sql, params_receber = _filtro_das_contas(
        "cr", ("c.nome", "cr.descricao"), q_receber, status_receber, periodo_receber, periodo_inicio_receber, periodo_fim_receber)
    where_pagar_sql, params_pagar = _filtro_das_contas(
        "cp", ("f.razao_social", "cp.descricao", "cp.categoria"), q_pagar, status_pagar, periodo_pagar, periodo_inicio_pagar, periodo_fim_pagar)

    # só a lista da aba aberta é lida (a tela mostra uma aba por vez; com anos de contas, ler as três pesava segundos), e só a página pedida dela: com anos de movimento
    # a tela chegava a 14 MB. O total da lista (com os filtros) decide quantas páginas existem; os totais do topo não dependem da página.
    if tab == "receber":
        total_da_lista = conn.execute(
            f"SELECT COUNT(*) FROM contas_receber cr LEFT JOIN clientes c ON c.id = cr.cliente_id WHERE {where_receber_sql}", params_receber).fetchone()[0]
    elif tab == "pagar":
        total_da_lista = conn.execute(
            f"SELECT COUNT(*) FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id = cp.fornecedor_id WHERE {where_pagar_sql}", params_pagar).fetchone()[0]
    else:
        inicio_mov, fim_mov = intervalo_periodo(periodo_mov, periodo_inicio_mov, periodo_fim_mov)
        onde_mov, parametros_mov = _filtro_do_caixa(inicio_mov, fim_mov)
        total_da_lista = lembrar(conn, ("lancamentos_do_caixa", onde_mov, *parametros_mov),
                                 lambda: conn.execute(f"SELECT COUNT(*) FROM v_fluxo_caixa WHERE {onde_mov}", parametros_mov).fetchone()[0])
    pagina = pagina_valida(pagina, total_da_lista, PAGE_SIZE)
    deslocamento = (pagina - 1) * PAGE_SIZE
    receber = conn.execute(
        f"""SELECT cr.*, c.nome AS cliente_nome,
                   l.numero_contrato, l.numero_original, l.numero_sistema
            FROM (SELECT cr.id FROM contas_receber cr LEFT JOIN clientes c ON c.id = cr.cliente_id LEFT JOIN locacoes l ON l.id = cr.locacao_id
                  WHERE {where_receber_sql} ORDER BY {order_receber} NULLS LAST, cr.id LIMIT ? OFFSET ?) pagina
            JOIN contas_receber cr ON cr.id = pagina.id        -- primeiro escolhe a página, só pelos números das contas; as linhas inteiras são lidas só para ela
            LEFT JOIN clientes c ON c.id = cr.cliente_id
            LEFT JOIN locacoes l ON l.id = cr.locacao_id
            ORDER BY {order_receber} NULLS LAST, cr.id""",
        [*params_receber, PAGE_SIZE, deslocamento],
    ).fetchall() if tab == "receber" else []
    pagar = conn.execute(
        f"""SELECT cp.*, f.razao_social AS fornecedor_nome,
                   (SELECT o.id FROM manutencao_custos mc JOIN manutencao_os o ON o.id = mc.os_id
                    WHERE mc.conta_pagar_id = cp.id LIMIT 1) AS os_id,
                   (SELECT o.numero FROM manutencao_custos mc JOIN manutencao_os o ON o.id = mc.os_id
                    WHERE mc.conta_pagar_id = cp.id LIMIT 1) AS os_numero
            FROM contas_pagar cp
            LEFT JOIN fornecedores f ON f.id = cp.fornecedor_id
            WHERE {where_pagar_sql}
            ORDER BY {order_pagar} NULLS LAST, cp.id
            LIMIT ? OFFSET ?""",
        [*params_pagar, PAGE_SIZE, deslocamento],
    ).fetchall() if tab == "pagar" else []
    na_aba_caixa = tab not in ("receber", "pagar")
    movimentacoes = _movimentacoes_do_caixa(conn, order_mov, PAGE_SIZE, deslocamento, inicio_mov, fim_mov) if na_aba_caixa else []
    resumo_do_periodo = _resumo_da_aba_caixa(conn, inicio_mov, fim_mov) if na_aba_caixa else []

    # o que falta receber/pagar é o SALDO (valor menos o já pago) — mesma conta do Dashboard
    resumo_receber = total_em_aberto(conn, "receber")
    resumo_pagar = total_em_aberto(conn, "pagar")
    desde_o_comeco = resumo_do_caixa(conn)                # os cartões do topo: sempre desde o começo (o recorte por período é o quadro da aba Caixa)

    fornecedores = conn.execute("SELECT id, razao_social FROM fornecedores WHERE ativo=1 ORDER BY razao_social").fetchall()
    contratos_livres = _contratos_com_valor_livre(conn) if tab == "receber" else []
    pagamentos_a_mais = contratos_com_pagamento_a_mais(conn) if tab == "receber" else []
    conn.close()
    prefill = int(locacao_id) if locacao_id.strip().isdigit() else None
    # o começo do endereço de "anterior" e "próxima": a aba, os filtros e a ordem de agora, sem a página (a seção "?...&pagina=N" do modelo)
    base_qs = urlencode([(chave, valor) for chave, valor in request.query_params.multi_items() if chave not in ("pagina", "msg", "tipo", "sig")])

    ctx = base_ctx(request, "financeiro")
    ctx.update({
        "tab": tab, "receber": receber, "pagar": pagar, "movimentacoes": movimentacoes,
        "pagina": pagina, "total_paginas": max(1, -(-total_da_lista // PAGE_SIZE)), "total_da_lista": total_da_lista, "base_qs": base_qs,
        "resumo_receber": resumo_receber, "resumo_pagar": resumo_pagar,
        "entradas": desde_o_comeco["entradas"], "saldo": desde_o_comeco["saldo"],
        "resumo_do_caixa": resumo_do_periodo, "periodo_mov": periodo_mov, "periodo_inicio_mov": periodo_inicio_mov, "periodo_fim_mov": periodo_fim_mov,
        "caixa_filtrado": bool(na_aba_caixa and (inicio_mov or fim_mov)),
        "ord_receber": ord_receber, "dir_receber": dir_receber,
        "ord_pagar": ord_pagar, "dir_pagar": dir_pagar,
        "ord_mov": ord_mov, "dir_mov": dir_mov,
        "fornecedores": fornecedores, "now": date.today().isoformat(),
        "contratos_livres": contratos_livres, "locacao_prefill": prefill, "pagamentos_a_mais": pagamentos_a_mais,
        "total_a_mais": reais(sum(centavos(p["valor"]) for p in pagamentos_a_mais)),
        "q_receber": q_receber, "status_receber": status_receber, "periodo_receber": periodo_receber,
        "periodo_inicio_receber": periodo_inicio_receber, "periodo_fim_receber": periodo_fim_receber,
        "q_pagar": q_pagar, "status_pagar": status_pagar, "periodo_pagar": periodo_pagar,
        "periodo_inicio_pagar": periodo_inicio_pagar, "periodo_fim_pagar": periodo_fim_pagar,
        "status_conta_opcoes": ["aberto", "parcial", "vencido", "pago", "cancelado"],
    })
    return templates.TemplateResponse(request, "financeiro.html", ctx)


@router.post("/receber/novo")
def receber_novo(
    cliente_id: str = Form(""), descricao: str = Form(""), valor: float = Form(...),
    vencimento: str = Form(""), forma_pagamento: str = Form(""), locacao_id: str = Form(""),
):
    # valor e vencimento valem aqui, antes de qualquer caminho (conta avulsa ou de contrato): data que não existe
    # ("31/12/2026" digitado à mão) gravava uma conta que nunca vence, porque o vencimento é comparado como texto
    erro = validar_valor(valor)
    if not erro:
        erro, vencimento = validar_data(vencimento, "O vencimento")
    if not erro:
        erro, forma_pagamento = validar_forma_pagamento(forma_pagamento)
    erro = erro or validar_textos(("A descrição", descricao, LIMITE_NOME))
    if erro:
        return redirect_msg("/financeiro?tab=receber", erro, "danger")
    valor = arredondar(valor)
    if locacao_id.strip().isdigit():
        # outra conta a receber do MESMO contrato: o cliente é o do contrato e o valor sai do que ainda não tem conta
        conn = get_connection()
        erro, _ = lancar_conta_do_contrato(conn, int(locacao_id), valor, vencimento, descricao, forma_pagamento)
        if erro:
            conn.rollback()
        else:
            conn.commit()
        conn.close()
        return redirect_msg(
            f"/financeiro?tab=receber&locacao_id={int(locacao_id)}" if erro else "/financeiro?tab=receber",
            erro or "Conta a receber do contrato lançada. O contrato agora tem mais de uma conta: o valor saiu da conta automática.",
            "danger" if erro else "success",
        )
    if not cliente_id.strip().isdigit():
        return redirect_msg("/financeiro?tab=receber", "Escolha o cliente da conta a receber.", "danger")
    cliente_id = int(cliente_id)
    conn = get_connection()
    # o cliente tem de existir (um pedido de outro lugar, ou uma tela aberta há muito tempo, mandava um número que não é de ninguém e dava erro)
    if cliente_id > ID_MAXIMO or not conn.execute("SELECT 1 FROM clientes WHERE id=?", (cliente_id,)).fetchone():
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Cliente não encontrado: escolha o cliente da conta a receber na lista.", "danger")
    conn.execute(
        """INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, forma_pagamento, status)
           VALUES (?, ?, ?, ?, ?, 'aberto')""",
        (cliente_id, descricao.strip() or None, valor, vencimento, forma_pagamento),
    )
    conn.commit()
    conn.close()
    return redirect_msg("/financeiro?tab=receber", "Conta a receber lançada.")


def _pagamentos_ja_registrados(conn, tabela, cid):
    """Os últimos pagamentos lançados numa conta (do mais recente para o mais antigo): a tela de pagamento os mostra para quem ficou sem resposta ao registrar um
    conferir se ele entrou antes de lançar de novo."""
    coluna, tipo = ("conta_receber_id", "entrada") if tabela == "contas_receber" else ("conta_pagar_id", "saida")
    return [dict(p) for p in conn.execute(
        f"SELECT data, valor, forma_pagamento, responsavel FROM movimentacoes WHERE {coluna}=? AND tipo=? ORDER BY data DESC, id DESC LIMIT 10", (cid, tipo)).fetchall()]


@router.get("/receber/{cid}/pagamento", response_class=HTMLResponse)
def receber_pagamento_form(request: Request, cid: int):
    """Tela de registrar pagamento: mostra de onde vem o valor da conta (itens do contrato, quando
    ligada a um) e o formulário com valor, quem pagou, forma de pagamento e data/hora — em vez do
    formulário mínimo (só o valor) que ficava embutido na linha da lista."""
    from app.main import templates
    conn = get_connection()
    conta = conn.execute(
        """SELECT cr.*, c.nome AS cliente_nome, l.numero_contrato, l.numero_original, l.numero_sistema
           FROM contas_receber cr
           LEFT JOIN clientes c ON c.id=cr.cliente_id
           LEFT JOIN locacoes l ON l.id=cr.locacao_id
           WHERE cr.id=?""",
        (cid,),
    ).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if conta["status"] in ("pago", "cancelado"):
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Esta conta já está paga ou cancelada.", "danger")
    composicao = financeiro = valor_contrato = None
    if conta["locacao_id"]:
        locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (conta["locacao_id"],)).fetchone()
        financeiro = calcular_financeiro_locacao(conn, conta["locacao_id"])
        valor_contrato = valor_exibicao_locacao(conn, locacao)
        composicao = composicao_valor_contrato(conn, locacao, valor_contrato)
    saldo = reais(centavos(conta["valor"]) - centavos(conta["valor_pago"]))
    versao = versao_do_pagamento(conn, "contas_receber", cid)
    pagamentos = _pagamentos_ja_registrados(conn, "contas_receber", cid)
    conn.close()
    ctx = base_ctx(request, "financeiro")
    ctx.update({"conta": conta, "tipo": "receber", "saldo": saldo, "composicao": composicao, "financeiro": financeiro, "valor_contrato": valor_contrato,
                "versao": versao, "pagamentos": pagamentos})
    return templates.TemplateResponse(request, "financeiro_pagamento.html", ctx)


@router.post("/receber/{cid}/pagamento")
def receber_pagamento(
    cid: int, valor: float = Form(...), forma_pagamento: str = Form(""),
    responsavel: str = Form(""), data_hora: str = Form(""), versao: str = Form(""),
):
    # substitui o antigo "Marcar pago" (tudo ou nada) — cada clique soma ao que já
    # foi pago, então também cobre o caso comum de quitar tudo de uma vez
    voltar = f"/financeiro/receber/{cid}/pagamento"
    erro = validar_valor(valor, "O valor do pagamento")
    if not erro:
        erro, data_fmt = validar_data_hora(data_hora, "A data do pagamento")
    if not erro:
        erro, forma_pagamento = validar_forma_pagamento(forma_pagamento)
    erro = erro or validar_textos(("O nome de quem pagou", responsavel, LIMITE_NOME))
    if erro:
        return redirect_msg(voltar, erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    conta = conn.execute("SELECT * FROM contas_receber WHERE id=?", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if mudou_desde_a_tela(versao, versao_do_pagamento(conn, "contas_receber", cid)):
        return recusa_de_pagamento_repetido(conn, "contas_receber", cid, voltar, "/financeiro?tab=receber")
    if conta["locacao_id"]:
        # conta de um contrato: o pagamento (inteiro ou de uma parte) entra no caixa e no pagamento do contrato,
        # que passa a Parcial ou Pago sozinho
        erro = registrar_recebimento_do_contrato(conn, cid, valor, forma_pagamento, responsavel, data_fmt)
        if erro:
            conn.rollback()
            conn.close()
            return redirect_msg(voltar, erro, "danger")
        situacao = conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (conta["locacao_id"],)).fetchone()[0]
        conn.commit()
        conn.close()
        return redirect_msg(
            "/financeiro?tab=receber",
            f"Pagamento de {fmt_moeda(valor)} registrado. Situação do contrato: {FINANCEIRO_LABELS.get(situacao, situacao)}.",
        )
    if conta["status"] in ("pago", "cancelado"):
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Esta conta já está paga ou cancelada.", "danger")
    novo_pago = reais(centavos(conta["valor_pago"]) + centavos(valor))
    if excede(novo_pago, conta["valor"]):
        conn.close()
        return redirect_msg(voltar, "O valor pago não pode ultrapassar o valor da conta.", "danger")
    novo_status = "pago" if quitado(novo_pago, conta["valor"]) else "parcial"
    conn.execute(
        "UPDATE contas_receber SET valor_pago=?, status=?, pagamento=COALESCE(?, date('now','localtime')) WHERE id=?",
        (novo_pago, novo_status, (data_fmt or "")[:10] or None, cid),
    )
    lancar_entrada_no_caixa(conn, valor, data_fmt, conta["descricao"] or "Recebimento", forma_pagamento,
                            (responsavel or "").strip() or None, conta["cliente_id"], cid)
    conn.commit()
    conn.close()
    return redirect_msg("/financeiro?tab=receber", "Pagamento registrado.")


@router.get("/receber/{cid}/editar", response_class=HTMLResponse)
def receber_editar_form(request: Request, cid: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "contas_receber", cid)
    conta = conn.execute(
        """SELECT cr.*, c.nome AS cliente_nome, l.numero_contrato, l.numero_original, l.numero_sistema
           FROM contas_receber cr
           LEFT JOIN clientes c ON c.id=cr.cliente_id
           LEFT JOIN locacoes l ON l.id=cr.locacao_id
           WHERE cr.id=?""",
        (cid,),
    ).fetchone()
    livre = valor_livre_do_contrato(conn, conta["locacao_id"]) if conta and conta["locacao_id"] else 0.0
    # o que já entrou no caixa por esta conta: excluí-la apaga esse dinheiro do caixa (aviso no botão Excluir)
    recebido = recebido_na_conta(conn, cid) if conta else 0.0
    conn.close()
    if not conta:
        return redirect_msg("/financeiro?tab=receber", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    ctx = base_ctx(request, "financeiro")
    ctx.update({"conta": conta, "tipo": "receber", "voltar": "/financeiro?tab=receber", "livre": livre, "recebido": recebido, "versao": versao})
    return templates.TemplateResponse(request, "financeiro_editar.html", ctx)


def _registrar_edicao_da_conta(request, conn, lado, cid, antes):
    """A linha da Atividade de uma conta editada (`lado` = "receber" ou "pagar"): o que mudou, de quanto para quanto. `antes` é a linha lida antes de gravar; salvar sem mudar nada não escreve."""
    depois = conn.execute(f"SELECT * FROM contas_{lado} WHERE id=?", (cid,)).fetchone()
    campos = ("valor", "vencimento", "descricao", "forma_pagamento" if lado == "receber" else "categoria")
    mudancas = [f"{_NOME_DO_CAMPO[c]} {_texto_do_campo(c, antes[c])} → {_texto_do_campo(c, depois[c])}" for c in campos if (antes[c] or None) != (depois[c] or None)]
    if mudancas:
        from app.main import logger
        logger.warning("[ATIVIDADE] Conta a %s %s editada por %s: %s.", lado, cid, getattr(request.state, "usuario", None), "; ".join(mudancas))


@router.post("/receber/{cid}/editar")
def receber_editar_salvar(
    request: Request, cid: int, descricao: str = Form(""), valor: float = Form(...),
    vencimento: str = Form(""), forma_pagamento: str = Form(""), versao: str = Form(""),
):
    erro = validar_valor(valor)
    if not erro:
        erro, vencimento = validar_data(vencimento, "O vencimento")
    erro = erro or validar_textos(("A descrição", descricao, LIMITE_NOME))
    if erro:
        return redirect_msg(f"/financeiro/receber/{cid}/editar", erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    conta = conn.execute(
        "SELECT valor, valor_pago, status, descricao, locacao_id, forma_pagamento, vencimento FROM contas_receber WHERE id=?", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "contas_receber", cid, versao):
        return recusa_de_edicao_simultanea(conn, f"/financeiro/receber/{cid}/editar", "Esta conta")
    # uma forma antiga que já estava na conta (de antes da lista de quatro) pode ficar como está
    erro, forma_pagamento = validar_forma_pagamento(forma_pagamento, conta["forma_pagamento"])
    if erro:
        conn.close()
        return redirect_msg(f"/financeiro/receber/{cid}/editar", erro, "danger")
    if conta["locacao_id"]:
        # conta de um contrato: o valor pode mudar (para dividir o contrato em mais de uma conta) dentro das
        # regras de editar_conta_do_contrato; a conta automática continua seguindo o contrato no resto
        automatica_antes = conn.execute("SELECT automatica, valor FROM contas_receber WHERE id=?", (cid,)).fetchone()
        erro = editar_conta_do_contrato(conn, cid, valor, vencimento, descricao, forma_pagamento)
        if erro:
            conn.rollback()
            conn.close()
            return redirect_msg(f"/financeiro/receber/{cid}/editar", erro, "danger")
        dividiu = automatica_antes["automatica"] and centavos(valor) < centavos(automatica_antes["valor"])
        conn.commit()
        _registrar_edicao_da_conta(request, conn, "receber", cid, conta)
        conn.close()
        return redirect_msg(
            "/financeiro?tab=receber",
            "Conta dividida: ela agora vale o valor novo e o restante do contrato ficou numa nova conta." if dividiu
            else "Conta atualizada.",
        )
    if centavos(valor) < centavos(conta["valor_pago"]):
        conn.close()
        return redirect_msg(f"/financeiro/receber/{cid}/editar", "O valor não pode ser menor que o já pago nesta conta.", "danger")
    # o valor pode mudar pra mais ou pra menos (dentro do já pago) — o status precisa acompanhar,
    # senão uma conta editada depois de "Paga" pode ficar presa em "Pago" com saldo devedor de novo
    if conta["status"] == "cancelado":
        novo_status = "cancelado"
    else:
        pago = conta["valor_pago"] or 0
        novo_status = "pago" if quitado(pago, valor) else ("parcial" if centavos(pago) > 0 else "aberto")
    conn.execute(
        "UPDATE contas_receber SET descricao=?, valor=?, vencimento=?, forma_pagamento=?, status=? WHERE id=?",
        (descricao.strip() or None, valor, vencimento, forma_pagamento, novo_status, cid),
    )
    conn.commit()
    _registrar_edicao_da_conta(request, conn, "receber", cid, conta)
    conn.close()
    return redirect_msg("/financeiro?tab=receber", "Conta atualizada.")


@router.post("/receber/{cid}/excluir", dependencies=[Depends(exigir_confirmacao)])
def receber_excluir(request: Request, cid: int, confirmar_exclusao: str = Form("")):
    conn = get_connection()
    erro, info = excluir_conta_a_receber(conn, cid, confirmar_com_recebimento=bool(confirmar_exclusao.strip()))
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(
            "/financeiro?tab=receber" if erro.startswith("Conta não") else f"/financeiro/receber/{cid}/editar", erro, "danger",
        )
    conn.commit()
    conn.close()
    recebido = info["recebido"]
    apagado = f"{fmt_moeda(recebido)} de recebimento apagado do caixa (confirmado explicitamente); " if centavos(recebido) > 0 else ""
    from app.main import logger
    logger.warning("[ATIVIDADE] Conta a receber %s excluída por %s: %sera de %s, do cliente %s (%s).", cid, getattr(request.state, "usuario", None), apagado,
                   fmt_moeda(info["valor"]), info["cliente"] or SEM_NUMERO, info["descricao"] or "sem descrição")
    if centavos(recebido) > 0:
        return redirect_msg("/financeiro?tab=receber", f"Conta excluída. {fmt_moeda(recebido)} de recebimento saíram do caixa.")
    return redirect_msg("/financeiro?tab=receber", "Conta a receber excluída.")


def _registrar_cancelamento(request, lado, cid, conta):
    """A linha da Atividade de uma conta cancelada (`lado` = "receber" ou "pagar"; `conta` = a linha lida antes de cancelar)."""
    from app.main import logger
    logger.warning("[ATIVIDADE] Conta a %s %s cancelada por %s: era de %s, de %s (%s).", lado, cid, getattr(request.state, "usuario", None),
                   fmt_moeda(conta["valor"]), conta["quem"] or SEM_NUMERO, conta["descricao"] or "sem descrição")


@router.post("/receber/{cid}/cancelar", dependencies=[Depends(exigir_confirmacao)])
def receber_cancelar(request: Request, cid: int):
    conn = get_connection()
    conta = conn.execute("""SELECT cr.valor_pago, cr.locacao_id, cr.valor, cr.descricao, c.nome AS quem FROM contas_receber cr
                            LEFT JOIN clientes c ON c.id=cr.cliente_id WHERE cr.id=?""", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if conta["locacao_id"]:
        erro = cancelar_conta_do_contrato(conn, cid)
        if erro:
            conn.rollback()
            conn.close()
            return redirect_msg("/financeiro?tab=receber", erro, "danger")
        conn.commit()
        conn.close()
        _registrar_cancelamento(request, "receber", cid, conta)
        return redirect_msg("/financeiro?tab=receber", "Conta cancelada. O valor voltou para a conta automática do contrato.")
    if (conta["valor_pago"] or 0) > 0:
        conn.close()
        return redirect_msg("/financeiro?tab=receber", "Não é possível cancelar uma conta que já recebeu pagamento.", "danger")
    conn.execute("UPDATE contas_receber SET status='cancelado' WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    _registrar_cancelamento(request, "receber", cid, conta)
    return redirect_msg("/financeiro?tab=receber", "Conta cancelada.")


@router.post("/pagar/novo")
def pagar_novo(
    fornecedor_id: str = Form(""), descricao: str = Form(""), valor: float = Form(...),
    vencimento: str = Form(""), categoria: str = Form(""),
):
    # fornecedor é opcional (ex.: aluguel do escritório, sem fornecedor cadastrado) — a
    # opção padrão do formulário já é "nenhum", então precisa chegar como texto e não
    # como int direto no Form, senão travava com erro 422 nesse caso normal de uso
    erro = validar_valor(valor)
    if not erro:
        erro, vencimento = validar_data(vencimento, "O vencimento")
    erro = erro or validar_textos(("A descrição", descricao, LIMITE_NOME), ("A categoria", categoria, LIMITE_NOME))
    fornecedor_id_num = None
    if not erro:
        erro, fornecedor_id_num = ler_inteiro(fornecedor_id, "O fornecedor")
    if erro:
        return redirect_msg("/financeiro?tab=pagar", erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    # o fornecedor, quando escolhido, tem de existir (0, -1 e números que não são de ninguém davam erro)
    if fornecedor_id_num is not None and (fornecedor_id_num > ID_MAXIMO or not conn.execute("SELECT 1 FROM fornecedores WHERE id=?", (fornecedor_id_num,)).fetchone()):
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Fornecedor não encontrado: escolha o fornecedor da conta a pagar na lista.", "danger")
    conn.execute(
        """INSERT INTO contas_pagar (fornecedor_id, descricao, valor, vencimento, categoria, status)
           VALUES (?, ?, ?, ?, ?, 'aberto')""",
        (fornecedor_id_num, descricao.strip() or None, valor, vencimento, categoria.strip() or None),
    )
    conn.commit()
    conn.close()
    return redirect_msg("/financeiro?tab=pagar", "Conta a pagar lançada.")


@router.get("/pagar/{cid}/pagamento", response_class=HTMLResponse)
def pagar_pagamento_form(request: Request, cid: int):
    """Mesma tela de "registrar pagamento" das contas a receber (valor, quem pagou, forma de
    pagamento e data/hora), em vez do formulário mínimo (só o valor) que ficava embutido na
    linha da lista — os dois fluxos alimentam o mesmo Caixa."""
    from app.main import templates
    conn = get_connection()
    conta = conn.execute(
        "SELECT cp.*, f.razao_social AS fornecedor_nome FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id=cp.fornecedor_id WHERE cp.id=?",
        (cid,),
    ).fetchone()
    versao = versao_do_pagamento(conn, "contas_pagar", cid)
    pagamentos = _pagamentos_ja_registrados(conn, "contas_pagar", cid)
    conn.close()
    if not conta:
        return redirect_msg("/financeiro?tab=pagar", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if conta["status"] in ("pago", "cancelado"):
        return redirect_msg("/financeiro?tab=pagar", "Esta conta já está paga ou cancelada.", "danger")
    saldo = reais(centavos(conta["valor"]) - centavos(conta["valor_pago"]))
    ctx = base_ctx(request, "financeiro")
    ctx.update({"conta": conta, "tipo": "pagar", "saldo": saldo, "composicao": None, "financeiro": None, "valor_contrato": None, "versao": versao, "pagamentos": pagamentos})
    return templates.TemplateResponse(request, "financeiro_pagamento.html", ctx)


@router.post("/pagar/{cid}/pagamento")
def pagar_pagamento(
    cid: int, valor: float = Form(...), forma_pagamento: str = Form(""),
    responsavel: str = Form(""), data_hora: str = Form(""), versao: str = Form(""),
):
    voltar = f"/financeiro/pagar/{cid}/pagamento"
    erro = validar_valor(valor, "O valor do pagamento")
    if not erro:
        erro, data_fmt = validar_data_hora(data_hora, "A data do pagamento")
    if not erro:
        erro, forma_pagamento = validar_forma_pagamento(forma_pagamento)
    erro = erro or validar_textos(("O nome de quem pagou", responsavel, LIMITE_NOME))
    if erro:
        return redirect_msg(voltar, erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    conta = conn.execute("SELECT * FROM contas_pagar WHERE id=?", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if mudou_desde_a_tela(versao, versao_do_pagamento(conn, "contas_pagar", cid)):
        return recusa_de_pagamento_repetido(conn, "contas_pagar", cid, voltar, "/financeiro?tab=pagar")
    if conta["status"] in ("pago", "cancelado"):
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Esta conta já está paga ou cancelada.", "danger")
    novo_pago = reais(centavos(conta["valor_pago"]) + centavos(valor))
    if excede(novo_pago, conta["valor"]):
        conn.close()
        return redirect_msg(voltar, "O valor pago não pode ultrapassar o valor da conta.", "danger")
    novo_status = "pago" if quitado(novo_pago, conta["valor"]) else "parcial"
    conn.execute(
        "UPDATE contas_pagar SET valor_pago=?, status=?, pagamento=COALESCE(?, date('now','localtime')) WHERE id=?",
        (novo_pago, novo_status, (data_fmt or "")[:10] or None, cid),
    )
    conn.execute(
        """INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel,
                                       relacionado_tipo, relacionado_id, conta_pagar_id)
           VALUES ('saida', ?, COALESCE(?, datetime('now','localtime')), ?, ?, ?, ?, 'fornecedor', ?, ?)""",
        (valor, data_fmt, conta["categoria"] or "Despesa", conta["descricao"] or "Pagamento",
         forma_pagamento, (responsavel or "").strip() or None, conta["fornecedor_id"], cid),
    )
    conn.commit()
    conn.close()
    return redirect_msg("/financeiro?tab=pagar", "Pagamento registrado.")


@router.get("/pagar/{cid}/editar", response_class=HTMLResponse)
def pagar_editar_form(request: Request, cid: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "contas_pagar", cid)
    conta = conn.execute(
        "SELECT cp.*, f.razao_social AS fornecedor_nome FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id=cp.fornecedor_id WHERE cp.id=?",
        (cid,),
    ).fetchone()
    conn.close()
    if not conta:
        return redirect_msg("/financeiro?tab=pagar", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    ctx = base_ctx(request, "financeiro")
    ctx.update({"conta": conta, "tipo": "pagar", "voltar": "/financeiro?tab=pagar", "versao": versao})
    return templates.TemplateResponse(request, "financeiro_editar.html", ctx)


@router.post("/pagar/{cid}/editar")
def pagar_editar_salvar(
    request: Request, cid: int, descricao: str = Form(""), valor: float = Form(...),
    vencimento: str = Form(""), categoria: str = Form(""), versao: str = Form(""),
):
    erro = validar_valor(valor)
    if not erro:
        erro, vencimento = validar_data(vencimento, "O vencimento")
    erro = erro or validar_textos(("A descrição", descricao, LIMITE_NOME), ("A categoria", categoria, LIMITE_NOME))
    if erro:
        return redirect_msg(f"/financeiro/pagar/{cid}/editar", erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    conta = conn.execute("SELECT valor, valor_pago, status, descricao, vencimento, categoria FROM contas_pagar WHERE id=?", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "contas_pagar", cid, versao):
        return recusa_de_edicao_simultanea(conn, f"/financeiro/pagar/{cid}/editar", "Esta conta")
    if centavos(valor) < centavos(conta["valor_pago"]):
        conn.close()
        return redirect_msg(f"/financeiro/pagar/{cid}/editar", "O valor não pode ser menor que o já pago nesta conta.", "danger")
    # mesma lógica de receber_editar_salvar: recalcular o status a partir do novo valor,
    # senão uma conta editada depois de "Pago" pode ficar presa nesse status com saldo devedor
    if conta["status"] == "cancelado":
        novo_status = "cancelado"
    else:
        pago = conta["valor_pago"] or 0
        novo_status = "pago" if quitado(pago, valor) else ("parcial" if centavos(pago) > 0 else "aberto")
    conn.execute(
        "UPDATE contas_pagar SET descricao=?, valor=?, vencimento=?, categoria=?, status=? WHERE id=?",
        (descricao.strip() or None, valor, vencimento, categoria.strip() or None, novo_status, cid),
    )
    conn.commit()
    _registrar_edicao_da_conta(request, conn, "pagar", cid, conta)
    conn.close()
    return redirect_msg("/financeiro?tab=pagar", "Conta atualizada.")


@router.post("/pagar/{cid}/cancelar", dependencies=[Depends(exigir_confirmacao)])
def pagar_cancelar(request: Request, cid: int):
    conn = get_connection()
    conta = conn.execute("SELECT cp.valor_pago, cp.valor, cp.descricao, f.razao_social AS quem FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id=cp.fornecedor_id WHERE cp.id=?", (cid,)).fetchone()
    if not conta:
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Conta não encontrada. Volte à lista e abra de novo.", "danger")
    if (conta["valor_pago"] or 0) > 0:
        conn.close()
        return redirect_msg("/financeiro?tab=pagar", "Não é possível cancelar uma conta que já recebeu pagamento.", "danger")
    conn.execute("UPDATE contas_pagar SET status='cancelado' WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    _registrar_cancelamento(request, "pagar", cid, conta)
    return redirect_msg("/financeiro?tab=pagar", "Conta cancelada.")


@router.post("/movimentacao/novo")
def movimentacao_novo(
    request: Request, tipo: str = Form(...), valor: float = Form(...), data: str = Form(""),
    categoria: str = Form(""), descricao: str = Form(""),
):
    erro = None if tipo in ("entrada", "saida") else "Escolha se o lançamento é uma entrada ou uma saída."
    if not erro:
        erro = validar_valor(valor)
    if not erro:
        erro, data = validar_data(data, "A data do lançamento")
    erro = erro or validar_textos(("A categoria", categoria, LIMITE_NOME), ("A descrição", descricao, LIMITE_NOME))
    if erro:
        return redirect_msg("/financeiro?tab=movimentacoes", erro, "danger")
    valor = arredondar(valor)
    conn = get_connection()
    lancamento = conn.execute(
        "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES (?, ?, ?, ?, ?)",
        (tipo, valor, data, categoria.strip() or None, descricao.strip() or None),
    ).lastrowid
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning("[ATIVIDADE] Lançamento %s do caixa registrado por %s: %s.", lancamento, getattr(request.state, "usuario", None),
                   _resumo_do_lancamento({"tipo": tipo, "valor": valor, "data": data, "descricao": descricao.strip(), "vinculo": "avulso"}))
    return redirect_msg("/financeiro?tab=movimentacoes", "Lançamento registrado no caixa.")


VOLTAR_AO_CAIXA = "/financeiro?tab=movimentacoes"
_NOME_DO_CAMPO = {"valor": "valor", "data": "data", "tipo": "tipo", "categoria": "categoria", "descricao": "descrição",
                  "forma_pagamento": "forma de pagamento", "responsavel": "quem pagou", "vencimento": "vencimento"}


def _texto_do_campo(campo, valor):
    if campo == "valor":
        return fmt_moeda(valor)
    if campo in ("data", "vencimento") and valor:
        return fmt_data_hora(valor) if len(valor or "") > 10 else fmt_data(valor)
    if campo == "tipo":
        return "entrada" if valor == "entrada" else "saída"
    return valor or "—"


def _resumo_do_lancamento(m):
    """'entrada de R$ 75,00 de 10/09/2026 (Venda de sucata), pagamento da conta a receber 12' — para o log."""
    texto = f"{'entrada' if m['tipo'] == 'entrada' else 'saída'} de {fmt_moeda(m['valor'])} de {_texto_do_campo('data', m['data'])}"
    if m.get("descricao"):
        texto += f" ({m['descricao']})"
    if m["vinculo"] == "conta_receber":
        texto += f", pagamento da conta a receber {m['conta_receber_id']}"
    elif m["vinculo"] == "conta_pagar":
        texto += f", pagamento da conta a pagar {m['conta_pagar_id']}"
    return texto


@router.get("/movimentacao/{lancamento_id}/editar", response_class=HTMLResponse)
def movimentacao_editar_form(request: Request, lancamento_id: int):
    from app.main import templates
    conn = get_connection()
    if lancamento_id < 0:
        # o "valor pago" digitado num relatório de contrato aparece no Caixa, mas é do relatório: corrige-se lá
        relatorio = conn.execute("SELECT id, locacao_id FROM relatorios_devolucao WHERE id=?", (-lancamento_id,)).fetchone()
        conn.close()
        if relatorio:
            return redirect_msg(
                f"/locacoes/{relatorio['locacao_id']}/relatorio/{relatorio['id']}",
                "Este pagamento foi lançado no relatório do contrato: corrija o valor pago aqui, no relatório.", "warning")
        return redirect_msg(VOLTAR_AO_CAIXA, "Lançamento não encontrado. Volte à lista e abra de novo.", "danger")
    versao = versao_do_registro(conn, "movimentacoes", lancamento_id)
    m = buscar_lancamento(conn, lancamento_id)
    conta = dados_da_conta(conn, m) if m else None
    conn.close()
    if not m:
        return redirect_msg(VOLTAR_AO_CAIXA, "Lançamento não encontrado. Volte à lista e abra de novo.", "danger")
    ctx = base_ctx(request, "financeiro")
    ctx.update({"m": m, "conta": conta, "versao": versao})
    return templates.TemplateResponse(request, "financeiro_movimentacao_editar.html", ctx)


@router.post("/movimentacao/{lancamento_id}/editar")
def movimentacao_editar_salvar(
    request: Request, lancamento_id: int, tipo: str = Form(""), valor: float = Form(...), data: str = Form(""),
    categoria: str = Form(""), descricao: str = Form(""), forma_pagamento: str = Form(""), responsavel: str = Form(""),
    motivo: str = Form(""), versao: str = Form(""),
):
    destino = f"/financeiro/movimentacao/{lancamento_id}/editar"
    conn = get_connection()
    if alterado_por_outra_pessoa(conn, "movimentacoes", lancamento_id, versao):
        return recusa_de_edicao_simultanea(conn, destino, "Este lançamento")
    erro, info = editar_lancamento(conn, lancamento_id, tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, motivo)
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(VOLTAR_AO_CAIXA if erro.startswith("Lançamento não") else destino, erro, "danger")
    if not info["mudancas"]:
        conn.close()
        return redirect_msg(VOLTAR_AO_CAIXA, "Nada foi alterado neste lançamento.", "warning")
    conn.commit()
    conn.close()
    from app.main import logger
    mudancas = "; ".join(
        f"{_NOME_DO_CAMPO[c]} {_texto_do_campo(c, antes)} → {_texto_do_campo(c, depois)}" for c, antes, depois in info["mudancas"])
    logger.warning(
        "[ATIVIDADE] Lançamento %s do caixa (%s) corrigido por %s: %s. Motivo: %s.",
        lancamento_id, _resumo_do_lancamento(info["lancamento"]), getattr(request.state, "usuario", None), mudancas, info["motivo"],
    )
    aviso = " A conta foi recalculada." if info["vinculo"] != "avulso" and any(c == "valor" for c, _, _ in info["mudancas"]) else ""
    return redirect_msg(VOLTAR_AO_CAIXA, "Lançamento corrigido." + aviso)


@router.post("/movimentacao/{lancamento_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def movimentacao_excluir(request: Request, lancamento_id: int, motivo: str = Form("")):
    conn = get_connection()
    erro, info = excluir_lancamento(conn, lancamento_id, motivo)
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(
            VOLTAR_AO_CAIXA if erro.startswith("Lançamento não") else f"/financeiro/movimentacao/{lancamento_id}/editar", erro, "danger")
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning(
        "[ATIVIDADE] Lançamento %s do caixa (%s) excluído por %s. Motivo: %s.",
        lancamento_id, _resumo_do_lancamento(info["lancamento"]), getattr(request.state, "usuario", None), info["motivo"],
    )
    if info["vinculo"] != "avulso":
        return redirect_msg(VOLTAR_AO_CAIXA, "Lançamento excluído. O pagamento da conta foi desfeito e a conta foi recalculada.")
    return redirect_msg(VOLTAR_AO_CAIXA, "Lançamento excluído do caixa.")
