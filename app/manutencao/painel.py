"""Manutenção — painel: resumo para o Dashboard, contagem de alertas do menu e indicadores.
"""

from datetime import timedelta

from app.dinheiro import arredondar, centavos, reais, somar
from app.manutencao.base import STATUS_ABERTOS, _data, _hoje
from app.manutencao.disponibilidade import bloqueios
from app.manutencao.planos import atencao
from app.manutencao.ordens import SQL_OS_COM_CUSTO, custos_por_categoria


DIAS_LIBERADO_RECENTE = 30


# --------------------------------------------------------- painel e indicadores --

def resumo_dashboard(conn, hoje=None):
    """Números do painel de Manutenção e da seção do Dashboard."""
    hoje_iso = _hoje(hoje)
    bl = bloqueios(conn, hoje_iso)
    em_manutencao = (sum(1 for i in bl["unidades"].values() if i["situacao"] == "em_manutencao")
                     + sum(t["em_manutencao"] for t in bl["tipo"].values()))
    aguardando = (sum(1 for i in bl["unidades"].values() if i["situacao"] == "aguardando_manutencao")
                  + sum(t["aguardando"] for t in bl["tipo"].values()))
    lista_atencao = atencao(conn, hoje_iso)
    vencidas = sum(1 for p in lista_atencao if p["avaliacao"]["situacao"] == "vencida")
    proximas = sum(1 for p in lista_atencao if p["avaliacao"]["situacao"] == "proxima")
    programadas = conn.execute(
        """SELECT COUNT(*) c FROM manutencao_os WHERE status='aberta' AND tipo IN ('preventiva','inspecao')
           AND data_prevista IS NOT NULL AND data_prevista > ?""",
        (hoje_iso,),
    ).fetchone()["c"]
    limite = (_data(hoje_iso) - timedelta(days=DIAS_LIBERADO_RECENTE)).isoformat()
    liberados = set()
    for o in conn.execute(
        """SELECT unidade_id, equipamento_id FROM manutencao_os WHERE status='concluida'
           AND tipo IN ('preventiva','corretiva') AND data_conclusao >= ?""",
        (limite,),
    ).fetchall():
        if o["unidade_id"]:
            if o["unidade_id"] not in bl["unidades"]:
                liberados.add(("u", o["unidade_id"]))
        elif o["equipamento_id"] not in bl["tipo"]:
            liberados.add(("e", o["equipamento_id"]))
    placeholders = ",".join("?" * len(STATUS_ABERTOS))
    os_abertas = conn.execute(
        f"SELECT COUNT(*) c FROM manutencao_os WHERE status IN ({placeholders})", STATUS_ABERTOS
    ).fetchone()["c"]
    os_recentes = conn.execute(
        f"""SELECT o.*, e.nome AS equipamento_nome FROM manutencao_os o JOIN equipamentos e ON e.id=o.equipamento_id
            WHERE o.status IN ({placeholders})
            ORDER BY CASE o.prioridade WHEN 'urgente' THEN 0 WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, o.id DESC
            LIMIT 6""",
        STATUS_ABERTOS,
    ).fetchall()
    return {
        "em_manutencao": em_manutencao, "aguardando": aguardando, "vencidas": vencidas, "proximas": proximas,
        "programadas": programadas, "liberados": len(liberados), "os_abertas": os_abertas,
        "atencao": lista_atencao, "os_recentes": os_recentes,
    }


def contagem_alertas(conn, hoje=None):
    """Número mostrado na barra lateral: manutenções vencidas + próximas."""
    return len(atencao(conn, hoje))


def indicadores(conn, desde=None, hoje=None):
    """Indicadores de gestão da frota. `desde` ('YYYY-MM-DD') limita as OS pela data de abertura."""
    where, params = ["o.status != 'cancelada'"], []
    if desde:
        where.append("o.data_abertura >= ?")
        params.append(desde)
    w = " AND ".join(where)
    os_rows = conn.execute(f"{SQL_OS_COM_CUSTO} WHERE {w}", params).fetchall()

    def novo(nome, patrimonio=None):
        return {"nome": nome, "patrimonio": patrimonio, "n_os": 0, "n_corretivas": 0, "n_preventivas": 0,
                "n_inspecoes": 0, "custo": 0.0, "dias": [], "ultima": None}

    por_equip, por_unidade = {}, {}
    todos_dias = []
    for o in os_rows:
        alvos = [(por_equip, o["equipamento_id"], o["equipamento_nome"], None)]
        if o["unidade_id"]:
            alvos.append((por_unidade, o["unidade_id"], o["equipamento_nome"], o["patrimonio"]))
        for dic, chave, nome, patr in alvos:
            r = dic.setdefault(chave, novo(nome, patr))
            r["n_os"] += 1
            r["n_corretivas"] += o["tipo"] == "corretiva"
            r["n_preventivas"] += o["tipo"] == "preventiva"
            r["n_inspecoes"] += o["tipo"] == "inspecao"
            r["custo"] += o["custo_total"]
            if o["status"] == "concluida" and o["data_conclusao"]:
                dias = max((_data(o["data_conclusao"]) - _data(o["data_abertura"])).days, 0)
                r["dias"].append(dias)
            if not r["ultima"] or o["data_abertura"] > r["ultima"]:
                r["ultima"] = o["data_abertura"]
        if o["status"] == "concluida" and o["data_conclusao"]:
            todos_dias.append(max((_data(o["data_conclusao"]) - _data(o["data_abertura"])).days, 0))

    for dic in (por_equip, por_unidade):
        for r in dic.values():
            r["custo"] = arredondar(r["custo"])
            r["tempo_medio"] = round(sum(r["dias"]) / len(r["dias"]), 1) if r["dias"] else None

    horas_entre = {}
    for o in os_rows:
        if o["unidade_id"] and o["status"] == "concluida" and o["tipo"] in ("preventiva", "corretiva") \
                and o["horimetro_conclusao"] is not None:
            horas_entre.setdefault(o["unidade_id"], []).append((o["data_conclusao"], o["id"], o["horimetro_conclusao"]))
    todas_diferencas = []
    for uid, lista in horas_entre.items():
        lista.sort()
        difs = [b[2] - a[2] for a, b in zip(lista, lista[1:]) if b[2] >= a[2]]
        if difs and uid in por_unidade:
            por_unidade[uid]["horas_entre"] = round(sum(difs) / len(difs), 1)
            todas_diferencas.extend(difs)

    custo_categoria = custos_por_categoria(conn, w, params)

    # o dinheiro da manutenção vive no Financeiro (contas a pagar, categoria Manutenção): aqui só se lê
    hoje_iso = _hoje(hoje)
    saldos = [
        (max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0), c["vencimento"])
        for c in conn.execute(
            "SELECT valor, valor_pago, vencimento FROM contas_pagar WHERE categoria = 'Manutenção' AND status IN ('aberto', 'parcial')"
        ).fetchall()
    ]
    a_pagar = {
        "n": sum(1 for s, _ in saldos if s > 0), "saldo": reais(sum(s for s, _ in saldos)),
        "vencido": reais(sum(s for s, v in saldos if v and v < hoje_iso)),
    }

    lista_atencao = atencao(conn, hoje)
    equipamentos = sorted(por_equip.values(), key=lambda r: (-r["custo"], -r["n_os"], r["nome"]))
    unidades = sorted(por_unidade.values(), key=lambda r: (-r["custo"], -r["n_os"], r["nome"]))
    return {
        "por_equipamento": equipamentos, "por_unidade": unidades,
        "mais_problemas": sorted([r for r in equipamentos if r["n_corretivas"]], key=lambda r: (-r["n_corretivas"], r["nome"]))[:8],
        "maior_custo": [r for r in equipamentos if r["custo"] > 0][:8],
        "tempo_medio_dias": round(sum(todos_dias) / len(todos_dias), 1) if todos_dias else None,
        "horas_entre_media": round(sum(todas_diferencas) / len(todas_diferencas), 1) if todas_diferencas else None,
        "custo_total": somar(custo_categoria.values()), "custo_categoria": custo_categoria, "a_pagar": a_pagar,
        "n_os": len(os_rows), "n_concluidas": len(todos_dias),
        "vencidas": [p for p in lista_atencao if p["avaliacao"]["situacao"] == "vencida"],
        "proximas": [p for p in lista_atencao if p["avaliacao"]["situacao"] == "proxima"],
    }
