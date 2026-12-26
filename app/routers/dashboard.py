from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app import agenda, queda_do_sistema

from app import manutencao as manut
from app.backup import backup_atrasado, backups_com_data_do_futuro, copia_externa_atrasada, ultima_copia_externa, ultimo_backup, AVISAR_BACKUP_VELHO_HORAS, DIAS_COPIA_EXTERNA
from app.database import ate_alguem_gravar, get_connection
from app.validacao import dias_desde
from app.utils import (
    base_ctx, endereco_rede_local, contar_equipamentos_disponiveis, status_efetivo_sql, total_em_aberto, total_vencido,
    valores_de_exibicao, STATUS_LABELS, redirect_msg, quantos_nao_devolvidos_vencidos,
)

router = APIRouter()

MESES_PT = ["", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]

# As cores dos gráficos de partes são variáveis do style.css (--st-*, --eq-*): cada uma tem um tom no tema claro e outro no escuro, e a tela só aplica o nome.
CORES_STATUS = {
    "andamento": "var(--st-andamento)", "devolvido_parcial": "var(--st-parcial)", "pendente": "var(--st-pendente)",
    "encerrado": "var(--st-encerrado)", "devolvido_danificado": "var(--st-danificado)", "nao_devolvido": "var(--st-nao-devolvido)",
    "nao_aplicavel": "var(--st-nao-aplicavel)",
}
# ordem das fatias nas pizzas por situação: do que está em curso ao que já terminou
ORDEM_STATUS = ["andamento", "pendente", "devolvido_parcial", "encerrado", "devolvido_danificado", "nao_devolvido", "nao_aplicavel"]
# peças por equipamento: o mais alugado no azul-marinho e os outros em degraus de cinza (não são categorias que precisem de cor própria)
PALETA_EQUIP = [f"var(--eq-{i})" for i in range(1, 9)]
COR_OUTROS = "var(--eq-outros)"


NUM_MESES_TENDENCIA = 12


def _mes_menos(ano, mes, n):
    """(ano, mês) que fica n meses antes de (ano, mês) — sem depender de biblioteca
    de datas pra aritmética de mês (date() não aceita mês 0 ou 13 diretamente)."""
    indice = (ano * 12 + (mes - 1)) - n
    return indice // 12, indice % 12 + 1


def _fatias_pizza(itens):
    """itens: lista de dicts com 'valor' e 'cor'. Preenche 'pct' em cada item e devolve
    também a string CSS conic-gradient já pronta, para o template só aplicar no style."""
    total = sum(i["valor"] for i in itens) or 1
    acumulado = 0.0
    partes = []
    for item in itens:
        pct = item["valor"] / total * 100
        partes.append(f'{item["cor"]} {acumulado:.3f}% {(acumulado + pct):.3f}%')
        item["pct"] = round(pct, 1)
        acumulado += pct
    return "conic-gradient(" + ", ".join(partes) + ")"


def _numeros_do_painel(conn):
    """Os números dos cartões do topo: clientes ativos, o que falta receber (e a parte vencida), equipamentos disponíveis, contratos e o resumo da manutenção."""
    total_clientes = conn.execute("SELECT COUNT(*) c FROM clientes WHERE ativo=1").fetchone()["c"]
    # o que falta receber é o SALDO das contas a receber em aberto (valor menos o já pago) — a mesma
    # conta do Financeiro (app/utils/contas_do_contrato.py:total_em_aberto). Contas de contratos "cortesia" ou "não
    # aplicável" são canceladas e ficam de fora; migradas da planilha não têm valor, então não entram.
    locacoes_a_receber = total_em_aberto(conn, "receber")
    # a parte disso que já passou do vencimento — é o que dá para cobrar hoje
    vencido_valor, vencido_n = total_vencido(conn, "receber")
    # alugar peças não tira o equipamento da contagem: só deixa de ser "disponível" quando
    # tem unidades com nº de patrimônio cadastradas e todas estão alugadas (ou em
    # manutenção), ou quando o status manual/uma OS o deixa totalmente parado — a regra
    # completa está em contar_equipamentos_disponiveis (app/utils/)
    equip_disp, total_equip = contar_equipamentos_disponiveis(conn)
    resumo_manutencao = manut.resumo_dashboard(conn)

    total_locacoes = conn.execute("SELECT COUNT(*) c FROM locacoes").fetchone()["c"]
    locacoes_abertas = conn.execute("SELECT COUNT(*) c FROM locacoes WHERE status_operacional='aberto'").fetchone()["c"]
    locacoes_sistema = conn.execute("SELECT COUNT(*) c FROM locacoes WHERE origem='sistema'").fetchone()["c"]
    return {
        "total_clientes": total_clientes, "locacoes_a_receber": locacoes_a_receber,
        "total_equip": total_equip, "equip_disp": equip_disp,
        "total_locacoes": total_locacoes, "locacoes_abertas": locacoes_abertas,
        "locacoes_sistema": locacoes_sistema,
        "vencido_valor": vencido_valor, "vencido_n": vencido_n,
        "manutencao": resumo_manutencao,
    }


@ate_alguem_gravar
def _rankings_de_volume(conn):
    """Os equipamentos mais alugados e os clientes com mais contratos (os 6 primeiros de cada)."""
    top_equip = conn.execute(
        """SELECT e.nome, COUNT(DISTINCT li.locacao_id) c FROM locacao_itens li
           JOIN equipamentos e ON e.id = li.equipamento_id
           GROUP BY e.id ORDER BY c DESC LIMIT 6"""
    ).fetchall()
    max_equip = max([r["c"] for r in top_equip], default=1)

    top_clientes = conn.execute(
        """SELECT c.id, c.nome, COUNT(*) c_loc FROM locacoes l
           JOIN clientes c ON c.id = l.cliente_id
           GROUP BY c.id ORDER BY c_loc DESC LIMIT 6"""
    ).fetchall()
    return {"top_equip": top_equip, "max_equip": max_equip, "top_clientes": top_clientes}


def _janela_do_mes(hoje):
    """Do primeiro dia deste mês até o primeiro dia do próximo (limite superior exclusivo), nunca uma janela fixa de 30 dias (meses com
    28/29/30/31 dias devem contar por completo). O limite exclusivo evita precisar de substr() nas comparações — comparar a coluna direto
    (sem envolver em função) é o que permite ao SQLite usar um índice nela. Devolve as duas datas em texto ISO."""
    inicio = hoje.replace(day=1).isoformat()
    proximo = (date(hoje.year + 1, 1, 1) if hoje.month == 12 else date(hoje.year, hoje.month + 1, 1)).isoformat()
    return inicio, proximo


def _pizza_por_status(contagens):
    """De {situação: quantos} para (fatias, css da pizza ou None, total), na ordem de ORDEM_STATUS."""
    itens = [{"label": STATUS_LABELS[s][0], "valor": contagens[s], "cor": CORES_STATUS[s]}
             for s in ORDEM_STATUS if contagens.get(s)]
    return itens, (_fatias_pizza(itens) if itens else None), sum(i["valor"] for i in itens)


def _pizza_iniciados(conn, mes_inicio_iso, proximo_mes_inicio_iso):
    """Card 1 — "Contratos iniciados em <mês>": DATA DE INÍCIO no mês (qualquer origem), por situação hoje. A situação vem sempre de
    app/utils/contratos.py:status_efetivo_sql — a mesma da lista de Locações, da ficha do cliente e da tela do contrato."""
    status_expr = status_efetivo_sql("l")
    return _pizza_por_status({
        r["situacao"]: r["c"] for r in conn.execute(
            f"""SELECT ({status_expr}) AS situacao, COUNT(*) c
                FROM locacoes l
                WHERE l.data_evento >= ? AND l.data_evento < ?
                GROUP BY situacao""",
            (mes_inicio_iso, proximo_mes_inicio_iso),
        ).fetchall()
    })


def _pizza_previstos(conn, mes_inicio_iso, proximo_mes_inicio_iso):
    """Card 2 — "Término previsto em <mês>": TÉRMINO PREVISTO no mês, por situação hoje. Só contratos do
    sistema têm data de término previsto (as locações migradas da planilha não têm)."""
    status_expr = status_efetivo_sql("l")
    return _pizza_por_status({
        r["situacao"]: r["c"] for r in conn.execute(
            f"""SELECT ({status_expr}) AS situacao, COUNT(*) c
                FROM locacoes l
                WHERE l.origem='sistema' AND l.data_devolucao_prevista IS NOT NULL
                  AND l.data_devolucao_prevista >= ? AND l.data_devolucao_prevista < ?
                GROUP BY situacao""",
            (mes_inicio_iso, proximo_mes_inicio_iso),
        ).fetchall()
    })


@ate_alguem_gravar
def _pizza_devolvidos(conn, mes_inicio_iso, proximo_mes_inicio_iso):
    """Card 3 — "Devolvidos em <mês>": DATA REAL do relatório de devolução total no mês (não o prazo
    previsto), separando os que voltaram no prazo dos que voltaram depois dele."""
    devolvidos = {
        r["chave"]: r["c"] for r in conn.execute(
            """SELECT CASE WHEN l.data_devolucao_prevista IS NULL OR r.data_hora_devolucao <= l.data_devolucao_prevista
                           THEN 'no_prazo' ELSE 'depois_do_prazo' END AS chave,
                      COUNT(DISTINCT l.id) c
               FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
               WHERE r.tipo='devolucao_total' AND l.origem='sistema'
                 AND r.data_hora_devolucao >= ? AND r.data_hora_devolucao < ?
               GROUP BY chave""",
            (mes_inicio_iso, proximo_mes_inicio_iso),
        ).fetchall()
    }
    pizza = [i for i in (
        {"label": "No prazo", "valor": devolvidos.get("no_prazo", 0), "cor": CORES_STATUS["encerrado"]},
        {"label": "Depois do prazo", "valor": devolvidos.get("depois_do_prazo", 0), "cor": CORES_STATUS["pendente"]},
    ) if i["valor"]]
    return pizza, (_fatias_pizza(pizza) if pizza else None), sum(i["valor"] for i in pizza)


@ate_alguem_gravar
def _pizza_equipamentos(conn, mes_inicio_iso, proximo_mes_inicio_iso):
    """Card 4 — "Peças em contratos iniciados em <mês>": mesmo critério do card 1 (data de início no
    mês), somando as peças, por equipamento
    específico — não por categoria. "Cavaletes" e "Plataformas Metálicas" são itens
    diferentes dentro da mesma categoria ("Cavaletes"), e antes ficavam somados numa
    única fatia por categoria, escondendo qual equipamento foi alugado de fato.
    li.quantidade sozinho não basta: um item trazido por remessa nasce com
    quantidade=0 na linha original (a quantidade real fica em
    relatorio_movimentacoes, tipo='remessa') — sem somar isso aqui, esse item some
    do gráfico inteiro (era o que dava a fatia zerada corrigida antes). Soma junto,
    igual já é feito para o valor em locacoes.py."""
    equip_mes = conn.execute(
        """SELECT COALESCE(e.nome, li.descricao_original, 'Outros') grupo,
                  SUM(li.quantidade + COALESCE(remessa.qtd_extra, 0)) qtd
           FROM locacao_itens li
           JOIN locacoes l ON l.id = li.locacao_id
           LEFT JOIN equipamentos e ON e.id = li.equipamento_id
           LEFT JOIN (
               SELECT rm.locacao_item_id, SUM(rm.quantidade) AS qtd_extra
               FROM relatorio_movimentacoes rm
               JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
               WHERE r.tipo = 'remessa'
               GROUP BY rm.locacao_item_id
           ) remessa ON remessa.locacao_item_id = li.id
           WHERE l.data_evento >= ? AND l.data_evento < ?
           GROUP BY grupo HAVING SUM(li.quantidade + COALESCE(remessa.qtd_extra, 0)) > 0
           ORDER BY qtd DESC""",
        (mes_inicio_iso, proximo_mes_inicio_iso),
    ).fetchall()
    pizza = [
        {"label": r["grupo"], "valor": r["qtd"], "cor": PALETA_EQUIP[i % len(PALETA_EQUIP)]}
        for i, r in enumerate(equip_mes[:6])
    ]
    resto_equip = sum(r["qtd"] for r in equip_mes[6:])
    if resto_equip:
        pizza.append({"label": "Outros", "valor": resto_equip, "cor": COR_OUTROS})
    return pizza, (_fatias_pizza(pizza) if pizza else None), sum(i["valor"] for i in pizza)


def _pizzas_do_mes(conn, hoje):
    """Os quatro gráficos de pizza do mês atual, cada um com UM critério escrito no próprio título (antes cada um usava um: início,
    término previsto ou "em andamento")."""
    inicio, proximo = _janela_do_mes(hoje)
    iniciados, previstos = _pizza_iniciados(conn, inicio, proximo), _pizza_previstos(conn, inicio, proximo)
    devolvidos, equip = _pizza_devolvidos(conn, inicio, proximo), _pizza_equipamentos(conn, inicio, proximo)
    return {
        "mes_label": f"{MESES_PT[hoje.month]}/{hoje.year}",
        "pizza_iniciados": iniciados[0], "pizza_iniciados_css": iniciados[1], "pizza_iniciados_total": iniciados[2],
        "pizza_previstos": previstos[0], "pizza_previstos_css": previstos[1], "pizza_previstos_total": previstos[2],
        "pizza_devolvidos": devolvidos[0], "pizza_devolvidos_css": devolvidos[1], "pizza_devolvidos_total": devolvidos[2],
        "pizza_equip": equip[0], "pizza_equip_css": equip[1], "pizza_equip_total": equip[2],
    }


def _pendencias_do_painel(conn, hoje):
    """As últimas pendências de revisão e os contratos com devolução pendente."""
    ultimas_pendencias = conn.execute(
        "SELECT entidade_tipo, motivo, detalhes, criado_em FROM revisao_pendente "
        "WHERE resolvido=0 ORDER BY id DESC LIMIT 6"
    ).fetchall()

    # "Devolução pendente": o prazo terminou e ainda há equipamento com o cliente. A situação vem sempre da definição oficial (status_efetivo_sql, a mesma de Locações, da ficha do
    # cliente e da tela do contrato): "Pendente de devolução" quando nada voltou ainda e "Devolvido parcial" quando já voltou uma parte. As duas entram aqui — é a mesma lista do
    # relatório Devoluções vencidas, só sem os contratos marcados como não devolvidos — e a coluna Situação diz qual é qual, para a contagem não parecer outra classificação do contrato.
    status_expr = status_efetivo_sql("l")
    contratos_pendentes_devolucao = conn.execute(
        f"""SELECT l.id, l.numero_contrato, l.numero_original, l.numero_sistema,
                  (SELECT numero FROM relatorios_devolucao WHERE locacao_id=l.id ORDER BY id DESC LIMIT 1) AS numero_relatorio,
                  c.nome AS cliente_nome, l.entrega, l.endereco_evento, l.data_devolucao_prevista, ({status_expr}) AS situacao,
                  (SELECT GROUP_CONCAT(quantidade || ' × ' || descricao_original, ', ') FROM locacao_itens WHERE locacao_id=l.id AND quantidade > 0) AS itens
           FROM locacoes l
           LEFT JOIN clientes c ON c.id = l.cliente_id
           WHERE l.origem='sistema' AND l.status_operacional='aberto' AND ({status_expr}) IN ('pendente', 'devolvido_parcial')
             AND l.data_devolucao_prevista < strftime('%Y-%m-%d %H:%M','now','localtime')
           ORDER BY l.data_devolucao_prevista"""
    ).fetchall()
    # os dias de atraso contam por DATA (dias_desde), como no relatório Devoluções vencidas e na cobrança: prazo de ontem às 20 h, visto hoje às 10 h, é 1 dia (antes eram 24 horas cheias: 0)
    contratos_pendentes_devolucao = [dict(agenda.com_etiqueta(c, agenda.ETIQUETA_DA_RETIRADA), status_label=STATUS_LABELS[c["situacao"]], dias_atraso=dias_desde(c["data_devolucao_prevista"], hoje) or 0) for c in contratos_pendentes_devolucao]
    return {"ultimas_pendencias": ultimas_pendencias, "contratos_pendentes_devolucao": contratos_pendentes_devolucao}


@ate_alguem_gravar
def _tendencia_mensal(conn, hoje):
    """Tendência de locações por mês (últimos 12) — por número de contratos, não por
    faturamento: praticamente todo o histórico é migrado da planilha e nunca teve
    valor monetário registrado (valor_total fica NULL), então um gráfico de receita
    ficaria zerado em quase todos os meses e esconderia a sazonalidade real que a
    contagem de contratos já mostra bem."""
    tendencia_mensal = []
    for n in range(NUM_MESES_TENDENCIA - 1, -1, -1):
        ano_m, mes_m = _mes_menos(hoje.year, hoje.month, n)
        inicio_m = date(ano_m, mes_m, 1).isoformat()
        fim_m = (date(ano_m + 1, 1, 1) if mes_m == 12 else date(ano_m, mes_m + 1, 1)).isoformat()
        qtd = conn.execute(
            "SELECT COUNT(*) c FROM locacoes WHERE data_evento >= ? AND data_evento < ?", (inicio_m, fim_m)
        ).fetchone()["c"]
        tendencia_mensal.append({"label": f"{MESES_PT[mes_m][:3]}/{ano_m % 100:02d}", "valor": qtd})
    max_tendencia = max((m["valor"] for m in tendencia_mensal), default=0) or 1
    return {"tendencia_mensal": tendencia_mensal, "max_tendencia": max_tendencia}


@ate_alguem_gravar
def _top_faturamento(conn):
    """Ranking de faturamento por cliente — complementa "maior volume" (que ordena por
    quantidade de locações). Só contratos criados no sistema têm valor monetário
    (migrados nunca tiveram), então isso naturalmente só reflete esses contratos por
    enquanto — vai se preenchendo conforme mais forem lançados no sistema, mesma
    lógica já usada na coluna "Valores a receber" da lista de Clientes. Cortesia fica
    de fora (não é faturamento de verdade — nada foi cobrado)."""
    faturamento_por_cliente = {}
    contratos = conn.execute(
        "SELECT id, cliente_id, origem, status_operacional, encerramento_automatico, valor_total FROM locacoes "
        "WHERE origem='sistema' AND cliente_id IS NOT NULL AND status_financeiro != 'cortesia'"
    ).fetchall()
    valores = valores_de_exibicao(conn, contratos)       # o valor mostrado de cada contrato, de uma vez (não contrato a contrato)
    for row in contratos:
        valor = valores[row["id"]] or 0
        if valor > 0:
            faturamento_por_cliente[row["cliente_id"]] = faturamento_por_cliente.get(row["cliente_id"], 0) + valor
    top_faturamento_ids = sorted(faturamento_por_cliente.items(), key=lambda kv: kv[1], reverse=True)[:6]
    top_faturamento = []
    if top_faturamento_ids:
        ids = [cid for cid, _ in top_faturamento_ids]
        nomes = {
            r["id"]: r["nome"]
            for r in conn.execute(f"SELECT id, nome FROM clientes WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        }
        top_faturamento = [{"id": cid, "nome": nomes.get(cid, "—"), "valor": valor} for cid, valor in top_faturamento_ids]
    return {"top_faturamento": top_faturamento}


def _situacao_do_backup():
    """Quando foi o último backup e se ele está atrasado: o backup automático tem de acontecer a cada poucas horas, e sem backup, ou com o
    último velho demais, o Dashboard avisa em vermelho."""
    ultimo = ultimo_backup()      # só conta backup com data possível: o de data do futuro (relógio errado) não faz o painel dizer que está tudo em dia
    return {"ultimo_backup": ultimo.strftime("%d/%m/%Y às %H:%M") if ultimo else None, "backup_atrasado": backup_atrasado(),
            "backup_aviso_horas": AVISAR_BACKUP_VELHO_HORAS, "backups_do_futuro": backups_com_data_do_futuro(),
            "copia_externa_atrasada": copia_externa_atrasada(), "ultima_copia_externa": ultima_copia_externa(), "dias_copia_externa": DIAS_COPIA_EXTERNA}


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    from app.main import templates
    conn = get_connection()
    hoje = date.today()
    ctx = base_ctx(request, "dashboard")
    ctx.update(_numeros_do_painel(conn))
    ctx.update(_rankings_de_volume(conn))
    ctx.update(_pizzas_do_mes(conn, hoje))
    ctx.update(_pendencias_do_painel(conn, hoje))
    ctx.update(_tendencia_mensal(conn, hoje))
    ctx.update(_top_faturamento(conn))
    ctx["agenda"] = agenda.agenda_do_dia(conn, hoje)
    # o documento Devoluções vencidas junta à tabela de pendentes os contratos marcados como "Não devolvido" (MEL-15): a tela diz quantos são, para os dois totais não parecerem discordar.
    # Fica aqui, e não em _pendencias_do_painel, porque usa a lista dos Não devolvidos que o indicador de equipamentos (_numeros_do_painel) já calculou neste pedido: sem ela seria uma
    # nova varredura dos contratos encerrados, que cresce com o histórico (OTM-01).
    ctx["nao_devolvidos_no_relatorio"] = quantos_nao_devolvidos_vencidos(conn)
    ctx["queda_do_sistema"] = queda_do_sistema.pendentes(conn)
    conn.close()
    ctx.update(_situacao_do_backup())
    ctx["endereco_rede"] = endereco_rede_local(request)
    return templates.TemplateResponse(request, "dashboard.html", ctx)


@router.post("/queda-do-sistema/entendi")
def queda_entendi(request: Request):
    """Marca o aviso de que o sistema foi encerrado sem aviso como visto: ele some do Dashboard (ver app/queda_do_sistema.py)."""
    conn = get_connection()
    quantas = queda_do_sistema.dispensar(conn)
    conn.commit()
    conn.close()
    if quantas:
        from app.main import logger
        logger.warning("[ATIVIDADE] Aviso de que o sistema foi encerrado sem aviso marcado como visto por %s (%s).", getattr(request.state, "usuario", None), "1 ocorrência" if quantas == 1 else f"{quantas} ocorrências")
    return redirect_msg("/", "Aviso marcado como visto.")
