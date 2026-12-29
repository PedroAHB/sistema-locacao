"""Telas e ações do módulo de Manutenção: painel, ordens de serviço, planos
preventivos, leituras de horímetro e indicadores. As regras vivem em app/manutencao/;
aqui só recebe o formulário, chama a regra e volta para a tela certa."""
from datetime import date, timedelta

from fastapi import APIRouter, Form, Request, Depends
from fastapi.responses import HTMLResponse

from app import manutencao as m
from app.confirmacao import conferir_confirmacao, exigir_confirmacao
from app.database import get_connection
from app.dinheiro import somar
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.manutencao.base import fmt_horas
from app.utils import base_ctx, fmt_moeda, plural, redirect_msg, json_para_tela, marcou, pagina_valida, SEM_NUMERO, numero_do_contrato_sql

router = APIRouter(prefix="/manutencao")
PAGE_SIZE = 30

SUGESTOES_PLANO = ["Troca de óleo", "Revisão geral", "Inspeção geral", "Lubrificação", "Troca de filtro", "Troca de correia"]


def _usuario(request):
    return getattr(request.state, "usuario", None)


def _quantos_e_quanto(valores, singular, plural_):
    """'2 custos (R$ 300,00)', para as linhas da Atividade."""
    return f"{plural(len(valores), singular, plural_)} ({fmt_moeda(somar(valores))})"


def _int(valor):
    try:
        return int(valor) if str(valor or "").strip() else None
    except ValueError:
        return None


# número que chega num campo de seleção ou escondido: texto que não é número era jogado fora em silêncio (a OS abria sem
# o fornecedor, por exemplo); agora vira mensagem
_CAMPOS_COM_NUMERO = (("fornecedor_id", "Fornecedor inválido."), ("unidade_id", "Unidade inválida. Escolha uma das opções da lista."), ("plano_id", "Plano inválido. Escolha uma das opções da lista."),
                      ("locacao_id", "Contrato inválido. Escolha uma das opções da lista."), ("relatorio_id", "Relatório inválido. Escolha uma das opções da lista."), ("origem_os", "Ordem de serviço de origem inválida. Escolha uma das opções da lista."))


def _equipamentos_locacao(conn):
    return conn.execute(
        "SELECT id, nome, categoria FROM equipamentos WHERE tipo_negocio='locacao' AND status != 'inativo' ORDER BY categoria, nome"
    ).fetchall()


def _unidades_json(conn):
    """Unidades ativas de cada equipamento (para o seletor dinâmico dos formulários)."""
    bloqueios = m.bloqueios(conn)["unidades"]
    por_equip = {}
    for u in conn.execute(
        "SELECT * FROM equipamento_unidades WHERE ativo=1 ORDER BY equipamento_id, patrimonio"
    ).fetchall():
        por_equip.setdefault(u["equipamento_id"], []).append({
            "id": u["id"], "patrimonio": u["patrimonio"], "horimetro_ativo": bool(u["horimetro_ativo"]),
            "horimetro_atual": u["horimetro_atual"],
            "parada": (bloqueios[u["id"]]["numero"] if u["id"] in bloqueios else None),
        })
    return json_para_tela(por_equip)


# ------------------------------------------------------------------------ painel --

@router.get("", response_class=HTMLResponse)
def painel(request: Request):
    from app.main import templates
    conn = get_connection()
    resumo = m.resumo_dashboard(conn)
    conn.close()
    ctx = base_ctx(request, "manutencao")
    ctx.update({"resumo": resumo})
    return templates.TemplateResponse(request, "manutencao_painel.html", ctx)


# ------------------------------------------------------------- ordens de serviço --

@router.get("/os", response_class=HTMLResponse)
def os_lista(request: Request, q: str = "", status: str = "abertas", tipo: str = "", prioridade: str = "",
             equipamento_id: str = "", pagina: int = 1):
    from app.main import templates
    conn = get_connection()
    where, params = ["1=1"], []
    if status == "abertas":
        where.append(f"o.status IN ({','.join('?' * len(m.STATUS_ABERTOS))})")
        params += list(m.STATUS_ABERTOS)
    elif status in m.STATUS_OS:
        where.append("o.status=?")
        params.append(status)
    if tipo in m.TIPOS_OS:
        where.append("o.tipo=?")
        params.append(tipo)
    if prioridade in m.PRIORIDADES:
        where.append("o.prioridade=?")
        params.append(prioridade)
    if _int(equipamento_id):
        where.append("o.equipamento_id=?")
        params.append(_int(equipamento_id))
    if q.strip():
        like = f"%{q.strip()}%"
        where.append("(o.numero LIKE ? OR e.nome LIKE ? OR o.patrimonio LIKE ? OR o.problema LIKE ? OR o.responsavel LIKE ?)")
        params += [like] * 5
    w = " AND ".join(where)
    total = conn.execute(
        f"SELECT COUNT(*) c FROM manutencao_os o JOIN equipamentos e ON e.id=o.equipamento_id WHERE {w}", params
    ).fetchone()["c"]
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    linhas = conn.execute(
        f"{m.SQL_OS_COM_CUSTO} WHERE {w} ORDER BY o.id DESC LIMIT ? OFFSET ?",
        [*params, PAGE_SIZE, (pagina - 1) * PAGE_SIZE],
    ).fetchall()
    equipamentos = conn.execute(
        "SELECT DISTINCT e.id, e.nome FROM equipamentos e JOIN manutencao_os o ON o.equipamento_id=e.id ORDER BY e.nome"
    ).fetchall()
    conn.close()
    ctx = base_ctx(request, "manutencao")
    ctx.update({
        "linhas": linhas, "total": total, "pagina": pagina, "paginas": max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
        "q": q, "status": status, "tipo": tipo, "prioridade": prioridade,
        "equipamento_id": _int(equipamento_id), "equipamentos": equipamentos,
    })
    return templates.TemplateResponse(request, "manutencao_os_lista.html", ctx)


@router.get("/os/nova", response_class=HTMLResponse)
def os_nova_form(request: Request, equipamento_id: str = "", unidade_id: str = "", tipo: str = "corretiva",
                 plano_id: str = "", locacao_id: str = "", relatorio_id: str = "", problema: str = "",
                 origem_os: str = ""):
    from app.main import templates
    conn = get_connection()
    plano = None
    if _int(plano_id):
        plano = conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (_int(plano_id),)).fetchone()
        if plano:
            equipamento_id, unidade_id, tipo = str(plano["equipamento_id"]), str(plano["unidade_id"] or ""), "preventiva"
    contexto_locacao = None
    contexto_relatorio = None
    if _int(relatorio_id):
        contexto_relatorio = conn.execute(
            "SELECT r.id, r.numero, r.tipo, r.locacao_id FROM relatorios_devolucao r WHERE r.id=?", (_int(relatorio_id),)
        ).fetchone()
        if contexto_relatorio:
            locacao_id = str(contexto_relatorio["locacao_id"])
    if _int(locacao_id):
        contexto_locacao = conn.execute(
            f"""SELECT l.id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS numero, c.nome AS cliente_nome
               FROM locacoes l LEFT JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?""",
            (_int(locacao_id),),
        ).fetchone()
    origem = None
    if _int(origem_os):
        origem = conn.execute("SELECT id, numero FROM manutencao_os WHERE id=?", (_int(origem_os),)).fetchone()
    planos = [dict(p) for p in conn.execute(
        "SELECT id, equipamento_id, unidade_id, nome FROM manutencao_planos WHERE ativo=1 ORDER BY nome"
    ).fetchall()]
    fornecedores = conn.execute(
        "SELECT id, COALESCE(NULLIF(nome_fantasia,''), razao_social) AS nome FROM fornecedores WHERE ativo=1 ORDER BY 2"
    ).fetchall()
    ctx = base_ctx(request, "manutencao")
    sem_total = [r["id"] for r in conn.execute(
        "SELECT id FROM equipamentos WHERE tipo_negocio='locacao' AND (quantidade_total IS NULL OR quantidade_total=0)").fetchall()]
    ctx.update({
        "sem_total_json": json_para_tela(sem_total),
        "equipamentos": _equipamentos_locacao(conn), "unidades_json": _unidades_json(conn),
        "planos_json": json_para_tela(planos), "fornecedores": fornecedores,
        "form": {
            "equipamento_id": _int(equipamento_id), "unidade_id": _int(unidade_id), "tipo": tipo if tipo in m.TIPOS_OS else "corretiva",
            "plano_id": plano["id"] if plano else None, "problema": problema,
            "locacao_id": _int(locacao_id) if contexto_locacao else None,
            "relatorio_id": _int(relatorio_id) if contexto_relatorio else None,
        },
        "contexto_locacao": contexto_locacao, "contexto_relatorio": contexto_relatorio, "origem_os": origem,
        "hoje": date.today().isoformat(), "usuario_padrao": _usuario(request) or "",
    })
    conn.close()
    return templates.TemplateResponse(request, "manutencao_os_form.html", ctx)


@router.post("/os/nova")
def os_nova_salvar(
    request: Request, equipamento_id: int = Form(...), unidade_id: str = Form(""), quantidade: str = Form("1"),
    tipo: str = Form(...), plano_id: str = Form(""), prioridade: str = Form("media"), problema: str = Form(""),
    causa: str = Form(""), responsavel: str = Form(""), fornecedor_id: str = Form(""), data_abertura: str = Form(""),
    data_prevista: str = Form(""), horimetro_abertura: str = Form(""), locacao_id: str = Form(""),
    relatorio_id: str = Form(""), observacoes: str = Form(""), origem_os: str = Form(""),
    confirmar_leitura: str = Form(""), confirmar_quantidade: str = Form(""),
):
    brutos = {"fornecedor_id": fornecedor_id, "unidade_id": unidade_id, "plano_id": plano_id, "locacao_id": locacao_id,
              "relatorio_id": relatorio_id, "origem_os": origem_os}
    for campo, mensagem in _CAMPOS_COM_NUMERO:
        if brutos[campo].strip() and _int(brutos[campo]) is None:
            return redirect_msg(f"/manutencao/os/nova?equipamento_id={equipamento_id}&tipo={tipo}", mensagem, "danger")
    conn = get_connection()
    obs = observacoes
    if _int(origem_os):
        anterior = conn.execute("SELECT numero FROM manutencao_os WHERE id=?", (_int(origem_os),)).fetchone()
        if anterior:
            obs = (f"Aberta a partir da {anterior['numero']}. " + (observacoes or "")).strip()
    erro, os_id = m.criar_os(
        conn, equipamento_id, tipo, unidade_id=_int(unidade_id), quantidade=quantidade, plano_id=_int(plano_id),
        prioridade=prioridade, problema=problema, causa=causa, responsavel=responsavel or _usuario(request),
        fornecedor_id=_int(fornecedor_id), data_abertura=data_abertura, data_prevista=data_prevista,
        horimetro_abertura=horimetro_abertura, locacao_id=_int(locacao_id), relatorio_id=_int(relatorio_id),
        observacoes=obs, usuario=_usuario(request), confirmou_leitura=marcou(confirmar_leitura),
        confirmou_quantidade=marcou(confirmar_quantidade),
    )
    if erro:
        conn.rollback()
        conn.close()
        voltar = f"/manutencao/os/nova?equipamento_id={equipamento_id}&unidade_id={unidade_id}&tipo={tipo}"
        if _int(locacao_id):
            voltar += f"&locacao_id={_int(locacao_id)}"
        if _int(relatorio_id):
            voltar += f"&relatorio_id={_int(relatorio_id)}"
        return redirect_msg(voltar, erro, "danger")
    conn.commit()
    conn.close()
    # abertura no futuro é aceita (o campo do navegador limita a hoje, mas uma data digitada passa), com aviso
    if (data_abertura or "").strip()[:10] > date.today().isoformat():
        return redirect_msg(f"/manutencao/os/{os_id}", "Ordem de serviço aberta. A data de abertura ainda não chegou; confira se está certa.", "warning")
    return redirect_msg(f"/manutencao/os/{os_id}", "Ordem de serviço aberta.")


@router.get("/os/{os_id}", response_class=HTMLResponse)
def os_detalhe(request: Request, os_id: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "manutencao_os", os_id)
    os_row = conn.execute(
        """SELECT o.*, e.nome AS equipamento_nome, p.nome AS plano_nome
           FROM manutencao_os o JOIN equipamentos e ON e.id=o.equipamento_id
           LEFT JOIN manutencao_planos p ON p.id=o.plano_id WHERE o.id=?""",
        (os_id,),
    ).fetchone()
    if not os_row:
        conn.close()
        return redirect_msg("/manutencao/os", "Ordem de serviço não encontrada. Volte à lista e abra de novo.", "danger")
    unidade = None
    resumo_h = None
    if os_row["unidade_id"]:
        unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (os_row["unidade_id"],)).fetchone()
        if unidade and unidade["horimetro_ativo"]:
            resumo_h = m.resumo_horimetro(conn, unidade)
    locacao = relatorio = None
    if os_row["locacao_id"]:
        locacao = conn.execute(
            f"""SELECT l.id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS numero,
                      c.nome AS cliente_nome, c.id AS cliente_id
               FROM locacoes l LEFT JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?""",
            (os_row["locacao_id"],),
        ).fetchone()
    if os_row["relatorio_id"]:
        relatorio = conn.execute("SELECT id, numero, tipo FROM relatorios_devolucao WHERE id=?", (os_row["relatorio_id"],)).fetchone()
    custos, custo_total = m.custos_da_os(conn, os_id)
    fornecedores = conn.execute(
        "SELECT id, COALESCE(NULLIF(nome_fantasia,''), razao_social) AS nome FROM fornecedores WHERE ativo=1 ORDER BY 2"
    ).fetchall()
    ctx = base_ctx(request, "manutencao")
    ctx.update({
        "os": os_row, "versao": versao, "unidade": unidade, "resumo_h": resumo_h, "locacao": locacao, "relatorio": relatorio,
        "custos": custos, "custo_total": custo_total, "trilha": m.historico_status_os(conn, os_id),
        "fornecedores": fornecedores, "hoje": date.today().isoformat(),
        "aberta": os_row["status"] in m.STATUS_ABERTOS,
    })
    conn.close()
    return templates.TemplateResponse(request, "manutencao_os_detalhe.html", ctx)


@router.post("/os/{os_id}/editar")
def os_editar(
    os_id: int, prioridade: str = Form(""), problema: str = Form(""), causa: str = Form(""),
    servico_realizado: str = Form(""), pecas_utilizadas: str = Form(""), responsavel: str = Form(""),
    fornecedor_id: str = Form(""), data_prevista: str = Form(""), observacoes: str = Form(""), versao: str = Form(""),
):
    conn = get_connection()
    if alterado_por_outra_pessoa(conn, "manutencao_os", os_id, versao):
        return recusa_de_edicao_simultanea(conn, f"/manutencao/os/{os_id}", "Esta ordem de serviço")
    erro = m.atualizar_os(
        conn, os_id, prioridade=prioridade, problema=problema, causa=causa, servico_realizado=servico_realizado,
        pecas_utilizadas=pecas_utilizadas, responsavel=responsavel, fornecedor_id=fornecedor_id,
        data_prevista=data_prevista, observacoes=observacoes,
    )
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    return redirect_msg(f"/manutencao/os/{os_id}", erro or "Ordem de serviço atualizada.", "danger" if erro else "success")


@router.post("/os/{os_id}/status")
def os_status(request: Request, os_id: int, novo_status: str = Form(...), nota: str = Form(""), confirmado: str = Form("")):
    if novo_status == "cancelada":
        conferir_confirmacao(confirmado)         # cancelar a OS pede a confirmação também no servidor (COD-05); as outras trocas de situação não
    conn = get_connection()
    erro = m.mudar_status(conn, os_id, novo_status, _usuario(request), nota)
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    msg = erro or f"Situação alterada para {m.STATUS_OS.get(novo_status, novo_status)}."
    return redirect_msg(f"/manutencao/os/{os_id}", msg, "danger" if erro else "success")


@router.post("/os/{os_id}/concluir")
def os_concluir(
    request: Request, os_id: int, servico_realizado: str = Form(""), data_conclusao: str = Form(""),
    horimetro_conclusao: str = Form(""), nota: str = Form(""), confirmar_leitura: str = Form(""),
):
    conn = get_connection()
    erro = m.concluir_os(conn, os_id, servico_realizado, data_conclusao, horimetro_conclusao, _usuario(request), nota,
                         confirmou_leitura=marcou(confirmar_leitura))
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    return redirect_msg(
        f"/manutencao/os/{os_id}", erro or "OS concluída — o equipamento foi liberado para novos contratos.",
        "danger" if erro else "success",
    )


@router.post("/os/{os_id}/custos")
def os_custo_novo(
    os_id: int, categoria: str = Form(...), valor: str = Form(...), descricao: str = Form(""),
    gerar_conta: str = Form(""), fornecedor_id: str = Form(""), vencimento: str = Form(""),
):
    conn = get_connection()
    erro = m.adicionar_custo(
        conn, os_id, categoria, valor, descricao, gerar_conta=bool(gerar_conta),
        fornecedor_id=_int(fornecedor_id), vencimento=vencimento,
    )
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    ok = "Custo lançado e conta a pagar gerada no Financeiro." if gerar_conta else "Custo lançado."
    return redirect_msg(f"/manutencao/os/{os_id}", erro or ok, "danger" if erro else "success")


@router.post("/os/{os_id}/custos/{custo_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def os_custo_excluir(request: Request, os_id: int, custo_id: int):
    conn = get_connection()
    sai = m.o_que_sai_com_a_exclusao(conn, os_id, custo_id)
    erro = m.remover_custo(conn, os_id, custo_id)
    if not erro:
        conn.commit()
    conn.close()
    if not erro:
        from app.main import logger
        custo = sai["custos"][0]
        logger.warning("[ATIVIDADE] Custo de %s da ordem de serviço %s excluído por %s: %s%s.", fmt_moeda(custo["valor"]), sai["numero"], _usuario(request),
                       custo["descricao"] or m.CATEGORIAS_CUSTO[custo["categoria"]], f", junto com {_quantos_e_quanto(sai['contas'], 'conta a pagar', 'contas a pagar')}" if sai["contas"] else "")
    return redirect_msg(f"/manutencao/os/{os_id}", erro or "Custo excluído.", "danger" if erro else "success")


@router.post("/os/{os_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def os_excluir(request: Request, os_id: int):
    conn = get_connection()
    sai = m.o_que_sai_com_a_exclusao(conn, os_id)
    erro = m.excluir_os(conn, os_id)
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(f"/manutencao/os/{os_id}", erro, "danger")
    conn.commit()
    conn.close()
    from app.main import logger
    junto = [_quantos_e_quanto([c["valor"] for c in sai["custos"]], "custo", "custos")] if sai["custos"] else []
    junto += [_quantos_e_quanto(sai["contas"], "conta a pagar", "contas a pagar")] if sai["contas"] else []
    logger.warning("[ATIVIDADE] Ordem de serviço %s excluída por %s: %s%s.", sai["numero"], _usuario(request), sai["equipamento"],
                   ", junto com " + " e ".join(junto) if junto else "")
    return redirect_msg("/manutencao/os", "Ordem de serviço excluída.")


# ---------------------------------------------------------------------- planos --

@router.get("/planos", response_class=HTMLResponse)
def planos_lista(request: Request, situacao: str = "", q: str = ""):
    from app.main import templates
    conn = get_connection()
    planos = m.planos_avaliados(conn)
    conn.close()
    if q.strip():
        alvo = q.strip().lower()
        planos = [p for p in planos if alvo in f"{p['equipamento_nome']} {p['patrimonio'] or ''} {p['nome']}".lower()]
    contagem = {}
    for p in planos:
        contagem[p["avaliacao"]["situacao"]] = contagem.get(p["avaliacao"]["situacao"], 0) + 1
    if situacao:
        planos = [p for p in planos if p["avaliacao"]["situacao"] == situacao]
    ordem = {"vencida": 0, "proxima": 1, "em_andamento": 2, "sem_leitura": 3, "em_dia": 4, "concluida": 5, "inativo": 6}
    planos.sort(key=lambda p: (ordem.get(p["avaliacao"]["situacao"], 9), p["equipamento_nome"], p["nome"]))
    for p in planos:
        p["limite_texto"] = m._limite_texto(p["avaliacao"])
    ctx = base_ctx(request, "manutencao")
    ctx.update({"planos": planos, "situacao": situacao, "q": q, "contagem": contagem})
    return templates.TemplateResponse(request, "manutencao_planos.html", ctx)


def _plano_form_ctx(conn, request, plano=None, equipamento_id=None, unidade_id=None):
    ctx = base_ctx(request, "manutencao")
    ctx.update({
        "plano": plano, "equipamentos": _equipamentos_locacao(conn), "unidades_json": _unidades_json(conn),
        "sugestoes": SUGESTOES_PLANO, "hoje": date.today().isoformat(),
        "sel_equipamento": equipamento_id, "sel_unidade": unidade_id,
    })
    return ctx


@router.get("/planos/novo", response_class=HTMLResponse)
def plano_novo_form(request: Request, equipamento_id: str = "", unidade_id: str = ""):
    from app.main import templates
    conn = get_connection()
    uid = _int(unidade_id)
    eid = _int(equipamento_id)
    if uid and not eid:
        u = conn.execute("SELECT equipamento_id FROM equipamento_unidades WHERE id=?", (uid,)).fetchone()
        eid = u["equipamento_id"] if u else None
    ctx = _plano_form_ctx(conn, request, equipamento_id=eid, unidade_id=uid)
    conn.close()
    return templates.TemplateResponse(request, "manutencao_plano_form.html", ctx)


@router.get("/planos/{plano_id}/editar", response_class=HTMLResponse)
def plano_editar_form(request: Request, plano_id: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "manutencao_planos", plano_id)
    plano = conn.execute(
        """SELECT p.*, e.nome AS equipamento_nome, u.patrimonio FROM manutencao_planos p
           JOIN equipamentos e ON e.id=p.equipamento_id LEFT JOIN equipamento_unidades u ON u.id=p.unidade_id
           WHERE p.id=?""",
        (plano_id,),
    ).fetchone()
    if not plano:
        conn.close()
        return redirect_msg("/manutencao/planos", "Plano não encontrado. Volte à lista e abra de novo.", "danger")
    ctx = _plano_form_ctx(conn, request, plano=plano)
    ctx["versao"] = versao
    conn.close()
    return templates.TemplateResponse(request, "manutencao_plano_form.html", ctx)


def _salvar_plano(request, plano_id, equipamento_id, unidade_id, nome, horas, meses, data_limite, base_h, base_data,
                  aviso_h, aviso_d, observacoes, voltar_erro, dias_campo="", versao=""):
    conn = get_connection()
    if plano_id and alterado_por_outra_pessoa(conn, "manutencao_planos", plano_id, versao):
        return recusa_de_edicao_simultanea(conn, voltar_erro, "Este plano")
    erro, pid = m.salvar_plano(
        conn, plano_id, equipamento_id, _int(unidade_id), nome, horas, meses, data_limite, base_h, base_data, aviso_h,
        aviso_d, observacoes, intervalo_dias_campo=dias_campo,
    )
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(voltar_erro, erro, "danger")
    unidade_pagina = conn.execute("SELECT unidade_id, equipamento_id FROM manutencao_planos WHERE id=?", (pid,)).fetchone()
    conn.commit()
    conn.close()
    destino = (f"/equipamentos/{unidade_pagina['equipamento_id']}/unidades/{unidade_pagina['unidade_id']}"
               if unidade_pagina["unidade_id"] else "/manutencao/planos")
    return redirect_msg(destino, "Plano preventivo salvo.")


@router.post("/planos/novo")
def plano_novo_salvar(
    request: Request, equipamento_id: int = Form(...), unidade_id: str = Form(""), nome: str = Form(""),
    intervalo_horas: str = Form(""), intervalo_meses: str = Form(""), data_limite: str = Form(""),
    base_horimetro: str = Form(""), base_data: str = Form(""), aviso_horas: str = Form(""),
    aviso_dias: str = Form(""), observacoes: str = Form(""), intervalo_dias_campo: str = Form(""),
):
    voltar = f"/manutencao/planos/novo?equipamento_id={equipamento_id}&unidade_id={unidade_id}"
    return _salvar_plano(request, None, equipamento_id, unidade_id, nome, intervalo_horas, intervalo_meses,
                         data_limite, base_horimetro, base_data, aviso_horas, aviso_dias, observacoes, voltar,
                         intervalo_dias_campo)


@router.post("/planos/{plano_id}/editar")
def plano_editar_salvar(
    request: Request, plano_id: int, nome: str = Form(""), intervalo_horas: str = Form(""),
    intervalo_meses: str = Form(""), data_limite: str = Form(""), base_horimetro: str = Form(""),
    base_data: str = Form(""), aviso_horas: str = Form(""), aviso_dias: str = Form(""), observacoes: str = Form(""),
    intervalo_dias_campo: str = Form(""), versao: str = Form(""),
):
    return _salvar_plano(request, plano_id, 0, "", nome, intervalo_horas, intervalo_meses, data_limite, base_horimetro,
                         base_data, aviso_horas, aviso_dias, observacoes, f"/manutencao/planos/{plano_id}/editar",
                         intervalo_dias_campo, versao)


@router.post("/planos/{plano_id}/inativar")
def plano_inativar(plano_id: int):
    conn = get_connection()
    row = conn.execute("SELECT ativo FROM manutencao_planos WHERE id=?", (plano_id,)).fetchone()
    if not row:
        conn.close()
        return redirect_msg("/manutencao/planos", "Plano não encontrado. Volte à lista e abra de novo.", "danger")
    novo = 0 if row["ativo"] else 1
    conn.execute("UPDATE manutencao_planos SET ativo=?, atualizado_em=datetime('now','localtime') WHERE id=?", (novo, plano_id))
    conn.commit()
    conn.close()
    return redirect_msg("/manutencao/planos", "Plano reativado." if novo else "Plano inativado (não gera mais avisos).")


@router.post("/planos/{plano_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def plano_excluir(request: Request, plano_id: int):
    conn = get_connection()
    plano = conn.execute("""SELECT p.nome, e.nome AS equipamento, u.patrimonio FROM manutencao_planos p JOIN equipamentos e ON e.id=p.equipamento_id
                            LEFT JOIN equipamento_unidades u ON u.id=p.unidade_id WHERE p.id=?""", (plano_id,)).fetchone()
    cur = conn.execute("DELETE FROM manutencao_planos WHERE id=?", (plano_id,))
    conn.commit()
    conn.close()
    if plano and cur.rowcount:
        from app.main import logger
        logger.warning("[ATIVIDADE] Plano de manutenção excluído por %s: %s (%s%s).", _usuario(request), plano["nome"], plano["equipamento"],
                       f", unidade {plano['patrimonio']}" if plano["patrimonio"] else "")
    return redirect_msg("/manutencao/planos", "Plano excluído." if cur.rowcount else "Plano não encontrado. Volte à lista e abra de novo.",
                        "success" if cur.rowcount else "danger")


# ------------------------------------------------------------------- horímetro --

@router.post("/unidades/{unidade_id}/leitura")
def leitura_nova(
    request: Request, unidade_id: int, leitura: str = Form(...), data_leitura: str = Form(""),
    responsavel: str = Form(""), observacoes: str = Form(""), confirmar_leitura: str = Form(""),
):
    conn = get_connection()
    unidade = conn.execute("SELECT id, equipamento_id FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()
    if not unidade:
        conn.close()
        return redirect_msg("/equipamentos", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    destino = f"/equipamentos/{unidade['equipamento_id']}/unidades/{unidade_id}"
    erro, _ = m.registrar_leitura(
        conn, unidade_id, leitura.replace(",", "."), data_leitura or None, responsavel or _usuario(request), observacoes,
        confirmou=marcou(confirmar_leitura),
    )
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    return redirect_msg(destino, erro or "Leitura do horímetro registrada.", "danger" if erro else "success")


@router.post("/unidades/{unidade_id}/leitura/corrigir")
def leitura_corrigir(request: Request, unidade_id: int, leitura: str = Form(...), confirmar_leitura: str = Form("")):
    """Troca o valor da última leitura do horímetro (ver manutencao.corrigir_ultima_leitura)."""
    conn = get_connection()
    unidade = conn.execute("SELECT id, equipamento_id FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()
    if not unidade:
        conn.close()
        return redirect_msg("/equipamentos", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    destino = f"/equipamentos/{unidade['equipamento_id']}/unidades/{unidade_id}"
    erro, dados = m.corrigir_ultima_leitura(
        conn, unidade_id, leitura.replace(",", "."), _usuario(request), confirmou=marcou(confirmar_leitura),
    )
    if erro:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    if erro:
        return redirect_msg(destino, erro, "danger")
    return redirect_msg(
        destino, f"Última leitura corrigida: de {fmt_horas(dados['antiga'])} para {fmt_horas(dados['nova'])}. O horímetro atual já é o novo valor."
    )


# ----------------------------------------------------------------- indicadores --

@router.get("/indicadores", response_class=HTMLResponse)
def indicadores(request: Request, periodo: str = "12"):
    from app.main import templates
    desde = None
    if periodo in ("3", "6", "12"):
        desde = (date.today() - timedelta(days=int(periodo) * 30)).isoformat()
    conn = get_connection()
    ind = m.indicadores(conn, desde=desde)
    conn.close()
    ctx = base_ctx(request, "manutencao")
    ctx.update({"ind": ind, "periodo": periodo, "desde": desde})
    return templates.TemplateResponse(request, "manutencao_indicadores.html", ctx)
