"""Faturamento: quanto foi cobrado (e quanto entrou no caixa), por mês e por equipamento.

Segue as regras de cobrança do sistema: a cobrança de um contrato nasce na DEVOLUÇÃO (a remessa só entrega),
pelos dias reais e pelos preços combinados — então "faturado" é o que foi cobrado nas devoluções, na data em
que elas foram lançadas (um contrato de agosto devolvido em setembro entra em setembro). Contratos em cortesia
ou "não aplicável" não têm nada a cobrar e ficam de fora. Contratos migrados da planilha não têm valor.

Tudo é calculado na hora, em centavos (app/dinheiro.py); nada é guardado."""
from app.database import ate_alguem_gravar
from app.dinheiro import centavos, centavos_sql, reais, somar
from app.utils import TIPOS_COBRADOS, calcular_valores_devolucoes, cobranca_do_nao_devolvido, fmt_moeda, movimentacao_que_leva_os_extras, valor_relatorio
from app.utils.cobranca import contratos_em_lote, linhas_do_contrato
from app.validacao import data_do_banco

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro",
         "Novembro", "Dezembro"]


def rotulo_do_mes(ano_mes):
    """'2026-09' -> 'Setembro/2026'. Um texto que não é um mês volta como veio (nunca derruba a tela)."""
    try:
        ano, mes = ano_mes.split("-")
        return f"{MESES[int(mes) - 1]}/{ano}"
    except (ValueError, IndexError, AttributeError):
        return str(ano_mes)


def _mes_da_data(texto):
    """'2026-09-15' (com ou sem hora) -> '2026-09'; data que não existe -> None."""
    dia = data_do_banco(texto)
    return f"{dia.year:04d}-{dia.month:02d}" if dia else None


def ratear(total, pesos):
    """Divide `total` (reais) entre as partes na proporção dos `pesos` (reais), em centavos, sem sobrar nem
    faltar um centavo: o que sobra do arredondamento vai para as partes de maior resto. Sem peso nenhum
    (tudo zero), divide por igual. Retorna a lista de valores em reais, na mesma ordem."""
    total_c = centavos(total)
    pesos_c = [max(centavos(p), 0) for p in pesos]
    if not pesos_c:
        return []
    soma = sum(pesos_c)
    if soma == 0:
        pesos_c, soma = [1] * len(pesos_c), len(pesos_c)
    partes = [total_c * p // soma for p in pesos_c]
    restos = sorted(range(len(pesos_c)), key=lambda i: (-(total_c * pesos_c[i] % soma), i))
    for i in restos[: total_c - sum(partes)]:
        partes[i] += 1
    return [reais(p) for p in partes]


def _acessorios_do_contrato(conn, locacao_id, total):
    """Os acessórios (itens de preço único) de um contrato, um por linha: {equipamento_id, nome, categoria, quantidade, valor}. Se a soma deles não bate com o total gravado no contrato
    (dado antigo, de antes da regra), a diferença vira uma linha "Acessórios sem detalhe", para o total do relatório nunca ficar errado."""
    linhas = [
        {"equipamento_id": r["equipamento_id"], "nome": r["nome"] or r["descricao"] or "Acessório", "categoria": "Acessórios",
         "quantidade": r["quantidade"] or 0, "valor": r["valor_total"] or 0}
        for r in linhas_do_contrato(
            conn, "acessorios",
            """SELECT la.locacao_id, la.equipamento_id, la.descricao, la.quantidade, la.valor_total, e.nome
               FROM locacao_acessorios la LEFT JOIN equipamentos e ON e.id = la.equipamento_id
               WHERE {onde} ORDER BY la.id""", "la.locacao_id", locacao_id)
    ]
    resto = centavos(total) - sum(centavos(l["valor"]) for l in linhas)
    if resto != 0:
        linhas.append({"equipamento_id": None, "nome": "Acessórios sem detalhe", "categoria": "Acessórios", "quantidade": 0, "valor": reais(resto)})
    return linhas


def _extras_do_contrato(conn, locacao_id, cache):
    """O que o contrato soma por cima das máquinas: `basicos` = frete + acréscimo − desconto, `acessorios` = a lista de _acessorios_do_contrato e `aplicados` = {movimentação: quanto
    de extras ela carrega} (a conta das devoluções, calcular_valores_devolucoes: tudo isso entra uma vez só, numa movimentação só); e `troca` = {movimentação: quanto dela são os dias da
    peça que saiu numa troca por OUTRO equipamento}, que a conta soma na primeira cobrança do substituto mas não é preço dele. Contrato sem extra nem troca por outro equipamento não precisa
    da conta. Fica em `cache`, porque um contrato com várias devoluções pergunta mais de uma vez."""
    if locacao_id in cache:
        return cache[locacao_id]
    c = next(iter(linhas_do_contrato(conn, "extras", "SELECT id AS locacao_id, frete, acrescimo, desconto, acessorios FROM locacoes WHERE {onde}", "id", locacao_id)), None)
    basicos = reais(centavos(c["frete"] or 0) + centavos(c["acrescimo"] or 0) - centavos(c["desconto"] or 0)) if c else 0.0
    total_acessorios = (c["acessorios"] or 0) if c else 0.0
    extras = {"basicos": basicos, "acessorios": [], "aplicados": {}, "repassado": {}, "troca": {}}
    tem_extras = centavos(basicos) != 0 or centavos(total_acessorios) != 0
    tem_troca = bool(linhas_do_contrato(conn, "trocas", "SELECT DISTINCT locacao_id FROM locacao_itens WHERE {onde} AND troca_relatorio_id IS NOT NULL", "locacao_id", locacao_id))
    # desconto maior que frete + acréscimo: pode ter sobrado desconto que a devolução que o leva não comportou e foi abater outra (COR-12); só a conta completa sabe
    pode_sobrar_desconto = centavos(basicos) < 0
    if tem_troca or pode_sobrar_desconto:
        calculo = calcular_valores_devolucoes(conn, locacao_id)
        extras["aplicados"], extras["troca"], extras["repassado"] = calculo["extras_aplicados"], calculo["saida_da_troca"], calculo["desconto_repassado"]
        if extras["aplicados"]:
            # o que a movimentação que leva os extras levou de fato (o desconto pode ter sido limitado ao que ela cobra), sem os acessórios, que vêm à parte
            extras["basicos"] = reais(centavos(next(iter(extras["aplicados"].values()))) - centavos(total_acessorios))
    elif tem_extras:
        # sem troca por outro equipamento não há "dias da peça que saiu": só falta saber QUAL movimentação leva os extras (a mesma regra da conta das devoluções, sem refazer
        # a cobrança de cada devolução, que é o que pesa)
        chave = movimentacao_que_leva_os_extras(conn, locacao_id)
        if chave is not None:
            extras["aplicados"] = {chave: reais(centavos(basicos) + centavos(total_acessorios))}
    if tem_extras:
        extras["acessorios"] = _acessorios_do_contrato(conn, locacao_id, total_acessorios)
    cache[locacao_id] = extras
    return extras


def _separar_os_extras(conn, relatorio, movs, valor, cache):
    """Marca em cada movimentação `valor_maquina` (o valor dela, SÓ dela: sem o frete, acréscimo, desconto e acessórios que o contrato soma na movimentação que os carrega, e sem os dias da
    peça que saiu numa troca por outro equipamento, que a conta soma na primeira cobrança do substituto) e devolve (frete, acessórios, ajuste, troca) desta devolução: o frete/acréscimo/
    desconto do contrato, os acessórios dele, a diferença de quando alguém digitou à mão o valor da devolução (`valor` menos a conta automática) e os dias das peças trocadas. Assim,
    máquinas + extras + troca + ajuste = o valor da devolução, sem perder nem inventar centavo."""
    extras = _extras_do_contrato(conn, relatorio["locacao_id"], cache)
    for m in movs:
        if extras["troca"]:
            m["valor_troca"] = reais(centavos(extras["troca"].get(m["mov_id"], 0)))
            m["valor_maquina"] = reais(centavos(m["valor_calculado"] or 0) - centavos(m["valor_troca"]))
        else:       # contrato sem troca por outro equipamento (o comum): nada a tirar, e a conta de centavos é a que mais se repete aqui
            m["valor_troca"] = 0.0
            m["valor_maquina"] = reais(centavos(m["valor_calculado"] or 0))
    portadora = next((m for m in movs if m["mov_id"] in extras["aplicados"]), None)
    frete, acessorios = 0.0, []
    if portadora is not None:
        portadora["valor_maquina"] = reais(centavos(portadora["valor_maquina"]) - centavos(extras["aplicados"][portadora["mov_id"]]))
        frete, acessorios = extras["basicos"], extras["acessorios"]
    for m in movs:                  # o desconto que não coube na movimentação que o leva e abateu esta: sai do valor da máquina e entra, negativo, em frete/desconto
        abatido = extras["repassado"].get(m["mov_id"], 0)
        if abatido:
            m["valor_maquina"] = reais(centavos(m["valor_maquina"]) + centavos(abatido))
            frete = reais(centavos(frete) - centavos(abatido))
    ajuste = reais(centavos(valor) - centavos(somar(m["valor_calculado"] or 0 for m in movs))) if relatorio["valor_manual"] is not None else 0.0
    return frete, acessorios, ajuste, reais(sum(centavos(m["valor_troca"]) for m in movs)) if extras["troca"] else 0.0


def _nao_devolvidos_cobrados(conn, inicio="", fim="", com_extras=True):
    """O equipamento que NÃO voltou, nos contratos marcados como "Não devolvido": cobrado no dia da marcação (ver cobranca_do_nao_devolvido), então entra no faturamento do mês
    dessa data. Cada contrato vira UMA entrada, do mesmo formato das devoluções (relatorio_id None, `nao_devolvido` True, quantidade 0 nas movimentações: a peça não foi
    devolvida), com o frete, o acréscimo, o desconto e os acessórios quando foram cobrados junto. Cortesia e não aplicável não têm o que cobrar."""
    where = ["l.origem = 'sistema'", "l.status_operacional = 'encerrado'", "l.encerramento_automatico = 0", "l.data_devolucao_real IS NOT NULL",
             "l.status_financeiro NOT IN ('cortesia', 'nao_aplicavel')"]
    params = []
    if inicio:
        where.append("substr(l.data_devolucao_real, 1, 10) >= ?")
        params.append(inicio)
    if fim:
        where.append("substr(l.data_devolucao_real, 1, 10) <= ?")
        params.append(fim)
    entradas = []
    for c in conn.execute(f"SELECT l.id, l.numero_contrato, l.data_devolucao_real FROM locacoes l WHERE {' AND '.join(where)} ORDER BY l.data_devolucao_real, l.id", params).fetchall():
        nd = cobranca_do_nao_devolvido(conn, c["id"])
        if not nd["por_item"]:
            continue
        movimentos, acessorios = [], []
        if com_extras:
            itens = {r["id"]: r for r in conn.execute(
                """SELECT li.id, li.equipamento_id, e.nome, e.categoria FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id WHERE li.locacao_id = ?""",
                (c["id"],)).fetchall()}
            for item_id, v in nd["por_item"].items():
                item = itens.get(item_id)
                movimentos.append({"mov_id": None, "relatorio_id": None, "locacao_item_id": item_id, "quantidade": 0, "valor_calculado": v["valor"], "valor_maquina": v["valor"],
                                   "valor_troca": 0.0, "equipamento_id": item["equipamento_id"] if item else None,
                                   "equipamento_nome": item["nome"] if item else None, "equipamento_categoria": item["categoria"] if item else None})
            if centavos(nd["acessorios"]) != 0:
                acessorios = _acessorios_do_contrato(conn, c["id"], nd["acessorios"])
        entradas.append({"relatorio_id": None, "numero": f"contrato {c['numero_contrato'] or c['id']} (não devolvido)", "locacao_id": c["id"],
                         "data": (c["data_devolucao_real"] or "")[:10], "valor": nd["total"], "frete": nd["basicos"] if com_extras else 0.0, "acessorios": acessorios,
                         "troca": 0.0, "ajuste": 0.0, "movimentos": movimentos, "nao_devolvido": True})
    return entradas


def _devolucoes_cobradas(conn, inicio="", fim="", com_extras=True):
    """Devoluções (parciais e totais) de contratos do sistema com cobrança, na janela de datas, cada uma com o valor final (respeita o valor manual do relatório, quando houver) e as
    movimentações, cada uma com o valor só da máquina (valor_maquina) — o frete/acréscimo/desconto, os acessórios, os dias das peças trocadas por outro equipamento e o ajuste do valor
    digitado à mão vêm à parte, em `frete`, `acessorios`, `troca` e `ajuste`. Lista de dicts: relatorio_id, numero, locacao_id, data, valor, frete, acessorios, troca, ajuste, movimentos.
    `com_extras=False` pula essa separação e as movimentações (quem só precisa do valor da devolução, como o faturamento por mês, não as paga): `frete`, `acessorios`, `troca`, `ajuste` e
    `movimentos` voltam vazios."""
    where = [f"r.tipo IN ({','.join('?' * len(TIPOS_COBRADOS))})", "l.origem = 'sistema'",
             "l.status_financeiro NOT IN ('cortesia', 'nao_aplicavel')"]
    params = list(TIPOS_COBRADOS)
    if inicio:
        where.append("substr(r.data_hora_devolucao, 1, 10) >= ?")
        params.append(inicio)
    if fim:
        where.append("substr(r.data_hora_devolucao, 1, 10) <= ?")
        params.append(fim)
    juncao = f"""FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
                 WHERE {' AND '.join(where)}"""
    relatorios = conn.execute(
        f"""SELECT r.id, r.numero, r.locacao_id, r.tipo, r.valor_manual, r.data_hora_devolucao
            {juncao} ORDER BY r.data_hora_devolucao, r.id""",
        params,
    ).fetchall()
    if not relatorios:
        return _nao_devolvidos_cobrados(conn, inicio, fim, com_extras)
    if not com_extras:       # só o valor de cada devolução: a soma das movimentações já sai pronta do banco (a mesma conta de valor_relatorio)
        somas = dict(conn.execute(
            f"""SELECT rm.relatorio_id, SUM({centavos_sql("rm.valor_calculado")}) FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
                JOIN relatorio_movimentacoes rm ON rm.relatorio_id = r.id JOIN locacao_itens li ON li.id = rm.locacao_item_id
                WHERE {' AND '.join(where)} GROUP BY rm.relatorio_id""", params).fetchall())
        return [{"relatorio_id": r["id"], "numero": r["numero"], "locacao_id": r["locacao_id"], "data": (r["data_hora_devolucao"] or "")[:10],
                 "valor": r["valor_manual"] if r["valor_manual"] is not None else reais(somas.get(r["id"]) or 0),
                 "frete": 0.0, "acessorios": [], "troca": 0.0, "ajuste": 0.0, "movimentos": []} for r in relatorios] + _nao_devolvidos_cobrados(conn, inicio, fim, com_extras)
    # as movimentações vêm pela mesma junção e pelos mesmos filtros, e não por uma lista de ids: com 5 anos de contratos a lista passava dos 32.766 valores que o SQLite aceita
    movs_por_relatorio = {}
    for m in conn.execute(
        f"""SELECT rm.id AS mov_id, rm.relatorio_id, rm.locacao_item_id, rm.quantidade, rm.valor_calculado, li.equipamento_id,
                   e.nome AS equipamento_nome, e.categoria AS equipamento_categoria
            FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
            JOIN relatorio_movimentacoes rm ON rm.relatorio_id = r.id
            JOIN locacao_itens li ON li.id = rm.locacao_item_id
            LEFT JOIN equipamentos e ON e.id = li.equipamento_id
            WHERE {' AND '.join(where)} ORDER BY rm.id""",
        params,
    ).fetchall():
        movs_por_relatorio.setdefault(m["relatorio_id"], []).append(dict(m))
    resultado, cache = [], {}
    with contratos_em_lote(conn, len(relatorios), com_o_contrato=True):
        for r in relatorios:
            movs = movs_por_relatorio.get(r["id"], [])
            valor = valor_relatorio(r, movs)
            frete, acessorios, ajuste, troca = _separar_os_extras(conn, r, movs, valor, cache)
            resultado.append({"relatorio_id": r["id"], "numero": r["numero"], "locacao_id": r["locacao_id"], "data": (r["data_hora_devolucao"] or "")[:10],
                              "valor": valor, "frete": frete, "acessorios": acessorios, "troca": troca, "ajuste": ajuste, "movimentos": movs})
    return resultado + _nao_devolvidos_cobrados(conn, inicio, fim, com_extras)


def faturamento_por_mes(conn, inicio="", fim="", avisos=None):
    """Por mês (mais recente primeiro): quantas devoluções e contratos, quanto foi FATURADO (cobrado nas
    devoluções do mês) e quanto foi RECEBIDO (entradas do caixa no mês, de qualquer origem). Lista de dicts:
    mes ('AAAA-MM'), rotulo, devolucoes, contratos, faturado, recebido.

    Uma linha com data que não existe (dado ruim gravado antes de o Financeiro validar datas) não entra na conta e
    não derruba a tela: ela é descrita em `avisos` (uma lista, quando quem chama passa uma), como
    "Caixa: Aluguel (R$ 500,00), data "lixo"", para a tela mostrar "lançamento com data inválida"."""
    linhas, ignorados = _faturamento_por_mes(conn, inicio, fim)
    if avisos is not None:
        avisos.extend(ignorados)
    return [dict(l) for l in linhas]


@ate_alguem_gravar
def _faturamento_por_mes(conn, inicio, fim):
    """A conta de faturamento_por_mes: (linhas, avisos)."""
    meses, avisos = {}, []

    def _mes(chave):
        return meses.setdefault(chave, {"mes": chave, "devolucoes": 0, "contratos": set(), "faturado": [], "recebido": []})

    for d in _devolucoes_cobradas(conn, inicio, fim, com_extras=False):
        chave = _mes_da_data(d["data"])
        if not chave:
            avisos.append(f'Relatório {d["numero"] or "#" + str(d["relatorio_id"])} (devolução de {fmt_moeda(d["valor"])}), '
                     f'data "{d["data"] or "em branco"}"')
            continue
        m = _mes(chave)
        if not d.get("nao_devolvido"):       # o equipamento que não voltou é faturado, mas não conta como devolução
            m["devolucoes"] += 1
        m["contratos"].add(d["locacao_id"])
        m["faturado"].append(d["valor"])
    where, params = ["tipo = 'entrada'"], []
    if inicio:
        where.append("data >= ?")
        params.append(inicio)
    if fim:
        where.append("data <= ?")
        params.append(fim)
    for e in conn.execute(
        f"SELECT data, valor, descricao FROM v_fluxo_caixa WHERE {' AND '.join(where)} ORDER BY id", params
    ).fetchall():
        chave = _mes_da_data(e["data"])
        if not chave:
            avisos.append(f'Caixa: {e["descricao"] or "lançamento sem descrição"} (entrada de {fmt_moeda(e["valor"])}), '
                     f'data "{e["data"] or "em branco"}"')
            continue
        _mes(chave)["recebido"].append(e["valor"])
    return [
        {"mes": k, "rotulo": rotulo_do_mes(k), "devolucoes": m["devolucoes"], "contratos": len(m["contratos"]),
         "faturado": somar(m["faturado"]), "recebido": somar(m["recebido"])}
        for k, m in sorted(meses.items(), reverse=True)
    ], avisos


def _linha_do_faturamento(tipo, equipamento_id, nome, categoria, contratos, pecas, valores):
    return {"tipo": tipo, "equipamento_id": equipamento_id, "nome": nome, "categoria": categoria, "contratos": len(contratos), "pecas": pecas, "faturado": somar(valores)}


@ate_alguem_gravar
def faturamento_por_equipamento(conn, inicio="", fim=""):
    """O que cada equipamento rendeu nas devoluções da janela, com o valor SÓ dele (o da diária ou do pacote, pelos dias reais): em quantos contratos, quantas peças devolvidas e quanto foi
    cobrado. O que o contrato soma por cima não pertence a nenhuma máquina e vem em linhas separadas, no fim: cada acessório (categoria "Acessórios"), "Frete, acréscimos e descontos dos
    contratos", "Dias das peças trocadas por outro equipamento" (a troca por outro equipamento cobra os dias da peça que saiu junto com a primeira cobrança da que entrou: esse custo é da
    peça que saiu, não do substituto) e "Ajustes de valor digitados à mão" (a diferença entre o valor que alguém digitou numa devolução e o que o sistema calculou). A soma de todas as linhas
    é o faturado do mês (o mesmo total do faturamento por mês). Lista de dicts: tipo ("equipamento", "acessorio", "frete", "troca" ou "ajuste"), equipamento_id, nome, categoria, contratos, pecas (None nas
    linhas que não são máquina), faturado, percentual (da soma de todas as linhas)."""
    maquinas, acessorios = {}, {}
    frete, trocas, ajustes = ({"contratos": set(), "valores": []} for _ in range(3))
    for d in _devolucoes_cobradas(conn, inicio, fim):
        for m in d["movimentos"]:
            g = maquinas.setdefault(m["equipamento_id"], {"nome": m["equipamento_nome"] or "Sem equipamento no catálogo", "categoria": m["equipamento_categoria"] or "",
                                                            "contratos": set(), "pecas": 0, "valores": []})
            g["contratos"].add(d["locacao_id"])
            g["pecas"] += m["quantidade"] or 0
            g["valores"].append(m["valor_maquina"])
        for a in d["acessorios"]:
            g = acessorios.setdefault(a["equipamento_id"] if a["equipamento_id"] is not None else a["nome"],
                                      {"equipamento_id": a["equipamento_id"], "nome": a["nome"], "contratos": set(), "valores": []})
            g["contratos"].add(d["locacao_id"])
            g["valores"].append(a["valor"])
        for destino, valor in ((frete, d["frete"]), (trocas, d["troca"]), (ajustes, d["ajuste"])):
            if centavos(valor) != 0:
                destino["contratos"].add(d["locacao_id"])
                destino["valores"].append(valor)
    linhas = sorted((_linha_do_faturamento("equipamento", k, g["nome"], g["categoria"], g["contratos"], g["pecas"], g["valores"]) for k, g in maquinas.items()),
                    key=lambda l: (-centavos(l["faturado"]), l["nome"]))
    linhas += sorted((_linha_do_faturamento("acessorio", g["equipamento_id"], g["nome"], "Acessórios", g["contratos"], None, g["valores"]) for g in acessorios.values()),
                     key=lambda l: (-centavos(l["faturado"]), l["nome"]))
    if frete["valores"]:
        linhas.append(_linha_do_faturamento("frete", None, "Frete, acréscimos e descontos dos contratos", "", frete["contratos"], None, frete["valores"]))
    if trocas["valores"]:
        linhas.append(_linha_do_faturamento("troca", None, "Dias das peças trocadas por outro equipamento", "", trocas["contratos"], None, trocas["valores"]))
    if ajustes["valores"]:
        linhas.append(_linha_do_faturamento("ajuste", None, "Ajustes de valor digitados à mão", "", ajustes["contratos"], None, ajustes["valores"]))
    total_c = sum(centavos(l["faturado"]) for l in linhas)
    for l in linhas:
        l["percentual"] = round(centavos(l["faturado"]) * 100 / total_c, 1) if total_c else 0.0
    return linhas
