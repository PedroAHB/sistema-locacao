"""Manutenção — "bloqueia locação": a regra única (_SQL_BLOQUEANTE) do que segura uma unidade ou um equipamento, o resumo por equipamento, a checagem na hora de
alugar e os patrimônios bloqueados.
"""

from app.manutencao.base import _hoje


STATUS_EM_MANUTENCAO = ("em_analise", "em_manutencao", "aguardando_peca")


# Uma OS "segura" (bloqueia) a unidade/equipamento para novas locações quando:
# está em análise/manutenção/aguardando peça, OU ainda está apenas "aberta" — com a
# única exceção da preventiva/inspeção agendada para uma data futura.
_SQL_BLOQUEANTE = """(o.status IN ('em_analise','em_manutencao','aguardando_peca')
    OR (o.status = 'aberta' AND NOT (o.tipo IN ('preventiva','inspecao')
        AND o.data_prevista IS NOT NULL AND o.data_prevista > ?)))"""


# --------------------------------------------------- bloqueio / status da frota --

def bloqueios(conn, hoje=None):
    """Quem está parado por manutenção agora. Retorna:
      {"unidades": {unidade_id: info}, "tipo": {equipamento_id: {...quantidades...}}}
    onde info tem a OS responsável e a 'situacao' ('em_manutencao' ou
    'aguardando_manutencao'). 'tipo' cobre equipamento sem unidades individuais
    cadastradas (OS por quantidade)."""
    linhas = conn.execute(
        f"SELECT o.* FROM manutencao_os o WHERE {_SQL_BLOQUEANTE}", (_hoje(hoje),)
    ).fetchall()
    por_unidade, por_tipo = {}, {}
    for o in linhas:
        situacao = "em_manutencao" if o["status"] in STATUS_EM_MANUTENCAO else "aguardando_manutencao"
        info = {
            "os_id": o["id"], "numero": o["numero"], "status": o["status"], "situacao": situacao,
            "equipamento_id": o["equipamento_id"], "quantidade": o["quantidade"],
        }
        if o["unidade_id"]:
            atual = por_unidade.get(o["unidade_id"])
            if not atual or (atual["situacao"] == "aguardando_manutencao" and situacao == "em_manutencao"):
                por_unidade[o["unidade_id"]] = info
        else:
            d = por_tipo.setdefault(o["equipamento_id"], {"em_manutencao": 0, "aguardando": 0, "os": []})
            d["em_manutencao" if situacao == "em_manutencao" else "aguardando"] += o["quantidade"]
            d["os"].append(info)
    return {"unidades": por_unidade, "tipo": por_tipo}


def resumo_equipamentos(conn, hoje=None, _bl=None):
    """Por equipamento: quantas unidades/peças estão paradas e se ele está TODO
    indisponível para locação. {equipamento_id: {...}} — só traz quem tem algo parado.
    Capacidade = quantidade_total do catálogo, ou o nº de unidades ativas cadastradas;
    sem nenhuma das duas (a maioria hoje), qualquer item parado já conta como o
    equipamento inteiro parado."""
    bl = _bl or bloqueios(conn, hoje)
    unidade_equip = {r["id"]: r["equipamento_id"] for r in conn.execute(
        "SELECT id, equipamento_id FROM equipamento_unidades").fetchall()}
    ativas = {r["equipamento_id"]: r["n"] for r in conn.execute(
        "SELECT equipamento_id, COUNT(*) n FROM equipamento_unidades WHERE ativo=1 GROUP BY equipamento_id").fetchall()}
    totais = {r["id"]: r["quantidade_total"] for r in conn.execute("SELECT id, quantidade_total FROM equipamentos").fetchall()}

    resultado = {}
    for uid, info in bl["unidades"].items():
        eid = unidade_equip.get(uid)
        if eid is None:
            continue
        r = resultado.setdefault(eid, {"em_manutencao": 0, "aguardando": 0, "numeros": []})
        r["em_manutencao" if info["situacao"] == "em_manutencao" else "aguardando"] += 1
        r["numeros"].append(info["numero"])
    for eid, t in bl["tipo"].items():
        r = resultado.setdefault(eid, {"em_manutencao": 0, "aguardando": 0, "numeros": []})
        r["em_manutencao"] += t["em_manutencao"]
        r["aguardando"] += t["aguardando"]
        r["numeros"].extend(i["numero"] for i in t["os"])
    for eid, r in resultado.items():
        r["bloqueadas"] = r["em_manutencao"] + r["aguardando"]
        capacidade = totais.get(eid) if totais.get(eid) is not None else (ativas.get(eid) or None)
        r["total_bloqueado"] = r["bloqueadas"] > 0 and (capacidade is None or r["bloqueadas"] >= capacidade)
        r["situacao"] = "em_manutencao" if r["em_manutencao"] else "aguardando_manutencao"
    return resultado


def validar_disponibilidade(conn, itens, ignorar_patrimonios=(), ignorar_equipamentos=(), hoje=None):
    """Regra 'equipamento em manutenção não pode ser alugado'. `itens` é uma lista de
    (equipamento_id, numero_controle). Retorna a mensagem de erro do primeiro item
    bloqueado, ou None. `ignorar_*` deixam passar o que já fazia parte do contrato
    que está sendo editado (senão não daria mais para ajustar datas de um contrato
    cuja unidade quebrou depois de alugada)."""
    bl = bloqueios(conn, hoje)
    if not bl["unidades"] and not bl["tipo"]:
        return None
    resumo = resumo_equipamentos(conn, hoje, _bl=bl)
    for equipamento_id, numero in itens:
        numero = (numero or "").strip()
        if numero:
            unidade = conn.execute(
                "SELECT id, patrimonio FROM equipamento_unidades WHERE patrimonio=?", (numero,)
            ).fetchone()
            if unidade:
                info = bl["unidades"].get(unidade["id"])
                if info and numero not in ignorar_patrimonios:
                    return (
                        f'A unidade "{unidade["patrimonio"]}" está em manutenção ({info["numero"]}) '
                        "e não pode ser alugada agora."
                    )
                continue
        if equipamento_id in ignorar_equipamentos:
            continue
        info_eq = resumo.get(equipamento_id)
        if info_eq and info_eq["total_bloqueado"]:
            nome = conn.execute("SELECT nome FROM equipamentos WHERE id=?", (equipamento_id,)).fetchone()
            return (
                f'"{nome["nome"] if nome else equipamento_id}" está em manutenção '
                f'({", ".join(info_eq["numeros"])}) e não está disponível para novos contratos.'
            )
    return None


def patrimonios_bloqueados(conn, hoje=None):
    """{patrimônio: número da OS} das unidades paradas agora — usado pela Calculadora
    para avisar na hora, digitando o número de controle."""
    bl = bloqueios(conn, hoje)
    if not bl["unidades"]:
        return {}
    marcas = ",".join("?" * len(bl["unidades"]))
    return {
        r["patrimonio"]: bl["unidades"][r["id"]]["numero"]
        for r in conn.execute(
            f"SELECT id, patrimonio FROM equipamento_unidades WHERE id IN ({marcas})", list(bl["unidades"])
        ).fetchall()
    }


def anexar_manutencao_ao_catalogo(conn, itens, hoje=None):
    """Acrescenta 'em_manutencao' e 'bloqueado_manutencao' a cada equipamento de uma
    lista de dicts — para o JS das telas de locação (Calculadora/Remessa) descontar o
    que está parado da disponibilidade e sinalizar equipamento indisponível."""
    resumo = resumo_equipamentos(conn, hoje)
    for item in itens:
        info = resumo.get(item["id"])
        item["em_manutencao"] = info["bloqueadas"] if info else 0
        item["bloqueado_manutencao"] = bool(info and info["total_bloqueado"])
    return itens
