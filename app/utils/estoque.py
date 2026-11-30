"""Equipamentos em campo: uso por contrato, teto de estoque (e a exceção com motivo), patrimônios (unidades) em posse do cliente, situação do catálogo, histórico e
permanência de cada unidade.
"""

import logging
from datetime import date

from app.utils.cobranca import _TIPOS_CONSUMO, equipamento_em_cortesia
from app.utils.contratos import MOTIVO_MINIMO_EXCECAO, calcular_saldo_locacao, ids_dos_contratos_nao_devolvidos
from app.utils.apresentacao import SEM_NUMERO, numero_do_contrato_sql, json_para_tela


def calcular_uso_equipamentos(conn, excluir_locacao_id=None):
    """Quanto de cada equipamento do catálogo está de fato em posse de algum
    cliente agora — somado em TODOS os contratos do sistema ainda abertos, não só
    1 contrato de cada vez (diferente de calcular_saldo_locacao). Reaproveita essa
    mesma função (já testada) por contrato e soma em Python, em vez de escrever
    uma consulta nova que juntasse todos de uma vez — evita o risco de "fan-out"
    de JOIN (contar a mesma linha várias vezes) que existe nesse tipo de consulta.
    As peças de contrato marcado como "Não devolvido" também contam: elas não voltaram
    (decisão do dono em 12/10/2026), e o relatório "Equipamentos em campo" já as mostra.

    `excluir_locacao_id` tira um contrato específico da soma — usado ao editar um
    contrato existente na Calculadora, cujo formulário reenvia todos os itens dele
    de uma vez (senão a própria locação se contaria em dobro contra ela mesma).

    É o que torna o status do equipamento (disponível/alugado) e o indicador do
    Dashboard reais, em vez de um campo manual que nunca muda sozinho.
    Retorna {equipamento_id: quantidade_em_posse_agora}."""
    uso = {}
    contratos = [c["id"] for c in conn.execute("SELECT id FROM locacoes WHERE origem='sistema' AND status_operacional='aberto'").fetchall()]
    for contrato_id in contratos + ids_dos_contratos_nao_devolvidos(conn):
        if excluir_locacao_id is not None and contrato_id == excluir_locacao_id:
            continue
        itens, _ = calcular_saldo_locacao(conn, contrato_id)
        for item in itens:
            if item["equipamento_id"] is not None and item["em_posse"]:
                uso[item["equipamento_id"]] = uso.get(item["equipamento_id"], 0) + item["em_posse"]
    return uso


def equip_json_com_uso(conn, equipamentos, excluir_locacao_id=None):
    """O catálogo (ver equip_com_uso) serializado como JSON para as telas."""
    return json_para_tela(equip_com_uso(conn, equipamentos, excluir_locacao_id))


def equip_com_uso(conn, equipamentos, excluir_locacao_id=None):
    """O catálogo de equipamentos (lista de dicts) com 'em_uso_agora' anexado a
    cada item — usado pelos formulários (Calculadora, Remessa) para avisar em tempo
    real, sem bloquear o envio, quando a quantidade selecionada ultrapassa o que
    está livre.

    'quantidade_total_efetiva' é o teto usado para esse aviso: a 'quantidade_total'
    cadastrada no catálogo ou, quando ela não existe mas o equipamento tem unidades
    individuais (patrimônio) cadastradas, o número dessas unidades ativas — a mesma
    regra já usada em situacao_equipamentos para a coluna "Quantidade total" da lista
    de Equipamentos. Sem nenhuma das duas (a maioria dos itens ainda vindos da
    planilha antiga), fica None e não há como calcular excesso para esse item."""
    from app.manutencao import anexar_manutencao_ao_catalogo

    uso = calcular_uso_equipamentos(conn, excluir_locacao_id=excluir_locacao_id)
    n_unidades = {
        r["equipamento_id"]: r["c"] for r in conn.execute(
            "SELECT equipamento_id, COUNT(*) c FROM equipamento_unidades WHERE ativo = 1 GROUP BY equipamento_id"
        ).fetchall()
    }
    itens = []
    for e in equipamentos:
        item = dict(e)
        item["em_uso_agora"] = uso.get(e["id"], 0)
        item["cortesia"] = equipamento_em_cortesia(item)         # os quatro preços em 0: a Calculadora e a Remessa escrevem "(cortesia)" no nome
        item["quantidade_total_efetiva"] = item["quantidade_total"] or n_unidades.get(e["id"]) or None
        itens.append(item)
    # equipamento parado por manutenção: desconta da disponibilidade e é sinalizado na tela
    anexar_manutencao_ao_catalogo(conn, itens)
    return itens


def itens_acima_do_estoque(conn, pedidos, excluir_locacao_id=None):
    """Dos equipamentos de `pedidos` ({equipamento_id: quantidade pedida}), os que passam do que está LIVRE agora: a quantidade total do
    equipamento (a cadastrada, ou o número de unidades ativas) menos o que está em posse de clientes em contratos abertos e o que está parado
    por manutenção — a mesma conta que a Calculadora mostra em tela. Equipamento sem quantidade total nem unidades cadastradas não tem o que
    comparar e nunca entra aqui. Retorna [{"nome", "pedido", "livre", "total", "em_uso", "parado"}]."""
    pedidos = {eq: q for eq, q in (pedidos or {}).items() if q and q > 0}
    if not pedidos:
        return []
    equipamentos = conn.execute(
        f"SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND id IN ({','.join('?' * len(pedidos))})", list(pedidos)).fetchall()
    acima = []
    for e in equip_com_uso(conn, equipamentos, excluir_locacao_id):
        total = e["quantidade_total_efetiva"]
        if total is None:
            continue
        livre = total - (e["em_uso_agora"] or 0) - (e["em_manutencao"] or 0)
        if pedidos[e["id"]] > livre:
            acima.append({"nome": e["nome"], "pedido": pedidos[e["id"]], "livre": max(livre, 0), "total": total,
                          "em_uso": e["em_uso_agora"] or 0, "parado": e["em_manutencao"] or 0})
    return acima


def validar_estoque(conn, pedidos, confirmou=False, motivo="", excluir_locacao_id=None):
    """Contrato (novo, editado, remessa ou troca) acima do estoque livre é BLOQUEADO, a não ser com exceção confirmada: a caixa "Confirmo que
    passa do estoque" marcada e um motivo escrito (MOTIVO_MINIMO_EXCECAO letras). Retorna (mensagem de recusa, None) quando bloqueia,
    (None, {"texto", "motivo"}) quando passa com exceção (quem chama registra na Atividade) e (None, None) quando cabe no estoque."""
    acima = itens_acima_do_estoque(conn, pedidos, excluir_locacao_id)
    if not acima:
        return None, None
    def frase(i):
        parado = f", {i['parado']} em manutenção" if i["parado"] else ""
        return f'"{i["nome"]}": restam {i["livre"]} livres agora ({i["em_uso"]} em uso{parado} de {i["total"]}) e o pedido leva {i["pedido"]}'

    texto = "; ".join(frase(i) for i in acima)
    motivo = " ".join((motivo or "").split())
    if confirmou and len(motivo) >= MOTIVO_MINIMO_EXCECAO:
        return None, {"texto": texto, "motivo": motivo}
    if confirmou:
        return f"Passa do estoque ({texto}). Escreva o motivo (pelo menos {MOTIVO_MINIMO_EXCECAO} letras) para confirmar.", None
    return (f'Passa do estoque ({texto}). Para seguir mesmo assim, marque "Confirmo que passa do estoque" e escreva o motivo '
            f"(pelo menos {MOTIVO_MINIMO_EXCECAO} letras)."), None


def registrar_excecao_de_estoque(usuario, onde, excecao):
    """Fica na Atividade (Configurações): quem passou do estoque, onde, quanto e por quê."""
    logging.getLogger("locacao").warning(
        "[ATIVIDADE] %s passou do estoque com exceção confirmada por %s: %s. Motivo: %s.", onde, usuario, excecao["texto"], excecao["motivo"])


def _unidades_trocadas_em_posse(conn, excluir_relatorio_id=None):
    """Unidades entregues como SUBSTITUTAS numa troca (patrimonio_novo) e que ainda estão com o cliente:
    as de contratos ainda abertos que não foram retiradas de novo por outra troca do mesmo contrato.
    (A unidade que SAI numa troca já volta sozinha para a frota pelo saldo do item.) Como a unidade
    substituta não tem saldo próprio, ela fica com o cliente enquanto o contrato estiver aberto.
    Os contratos marcados como "Não devolvido" contam como abertos aqui: a peça não voltou, e a substituta que ficou lá também não.
    Retorna [{"patrimonio", "locacao_id"}]."""
    nao_devolvidos = ids_dos_contratos_nao_devolvidos(conn)
    ou_nao_devolvido = f"OR l.id IN ({','.join('?' * len(nao_devolvidos))})" if nao_devolvidos else ""
    return [
        dict(r) for r in conn.execute(
            f"""SELECT rm.patrimonio_novo AS patrimonio, r.locacao_id
               FROM relatorio_movimentacoes rm
               JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
               JOIN locacoes l ON l.id = r.locacao_id
               WHERE (l.status_operacional = 'aberto' {ou_nao_devolvido}) AND r.tipo IN ('troca_parcial', 'troca_total')
                 AND rm.patrimonio_novo IS NOT NULL AND rm.patrimonio_novo <> ''
                 AND r.id IS NOT ?
                 AND NOT EXISTS (
                     SELECT 1 FROM relatorio_movimentacoes rm2 JOIN relatorios_devolucao r2 ON r2.id = rm2.relatorio_id
                     WHERE r2.locacao_id = r.locacao_id AND rm2.patrimonio_retirado = rm.patrimonio_novo AND r2.id IS NOT ?)
               ORDER BY r.locacao_id, r.id""",
            (*nao_devolvidos, excluir_relatorio_id, excluir_relatorio_id),
        ).fetchall()
    ]


def mapa_patrimonios_em_posse(conn, excluir_locacao_id=None, excluir_relatorio_id=None):
    """{patrimonio: {"locacao_id", "numero_contrato", "cliente_nome"}} das unidades individuais que estão
    com algum cliente agora: as dos itens de contratos abertos que ainda têm saldo em posse (devolução,
    troca e assistência já descontadas) e as entregues como substitutas em trocas. Se a mesma unidade
    aparecer em mais de um contrato (dado antigo), vale o contrato mais recente.
    `excluir_locacao_id` tira um contrato (ao editá-lo) e `excluir_relatorio_id` ignora um relatório
    (ao editá-lo) — para não contar a unidade contra ela mesma."""
    por_locacao = {}
    abertos = [c["id"] for c in conn.execute("SELECT id FROM locacoes WHERE status_operacional = 'aberto' ORDER BY id").fetchall()]
    # o contrato "Não devolvido" também tem a unidade com o cliente (ver ids_dos_contratos_nao_devolvidos): vale o mais recente, como entre os abertos
    for contrato_id in sorted(set(abertos) | set(ids_dos_contratos_nao_devolvidos(conn))):
        if excluir_locacao_id is not None and contrato_id == excluir_locacao_id:
            continue
        itens, _ = calcular_saldo_locacao(conn, contrato_id, excluir_relatorio_id=excluir_relatorio_id)
        com_saldo = {i["item_id"] for i in itens if i["em_posse"] > 0}
        if not com_saldo:
            continue
        for linha in conn.execute(
            "SELECT id, numero_controle FROM locacao_itens WHERE locacao_id = ? AND numero_controle IS NOT NULL AND numero_controle <> ''",
            (contrato_id,),
        ).fetchall():
            if linha["id"] in com_saldo:
                por_locacao[linha["numero_controle"]] = contrato_id
    for troca in _unidades_trocadas_em_posse(conn, excluir_relatorio_id):
        if excluir_locacao_id is None or troca["locacao_id"] != excluir_locacao_id:
            por_locacao[troca["patrimonio"]] = troca["locacao_id"]
    if not por_locacao:
        return {}
    ids = sorted(set(por_locacao.values()))
    dados = {
        r["id"]: dict(r) for r in conn.execute(
            f"""SELECT l.id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS numero_contrato,
                       c.nome AS cliente_nome
                FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id
                WHERE l.id IN ({','.join('?' * len(ids))})""", ids).fetchall()
    }
    return {
        patrimonio: {"locacao_id": loc, "numero_contrato": dados[loc]["numero_contrato"], "cliente_nome": dados[loc]["cliente_nome"]}
        for patrimonio, loc in por_locacao.items()
    }


def patrimonios_em_posse(conn):
    """Conjunto dos patrimônios (unidades individuais) que estão com algum cliente agora — mesma regra
    de status_atual_unidade, para todas as unidades de uma vez."""
    return set(mapa_patrimonios_em_posse(conn))


def status_atual_unidade(conn, patrimonio):
    """Contrato aberto em que essa unidade individual (patrimônio) está com o cliente agora — ou None se
    não está com nenhum. Só conta se o item ainda tem saldo em posse: unidade já devolvida (ou trocada/
    enviada à assistência) num relatório não está mais com o cliente, mesmo que o contrato continue
    aberto por causa de outros itens; e a unidade entregue como substituta numa troca conta como estando
    com o cliente. Aproximado por natureza: só enxerga o que já foi registrado no contrato, mas todos os
    lugares que digitam um patrimônio agora o validam contra as unidades cadastradas (ver
    validar_patrimonios)."""
    posse = mapa_patrimonios_em_posse(conn).get(patrimonio)
    if not posse:
        return None
    return conn.execute(
        """SELECT l.id AS locacao_id, l.numero_contrato, l.numero_original, l.numero_sistema, c.nome AS cliente_nome
           FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id WHERE l.id = ?""",
        (posse["locacao_id"],),
    ).fetchone()


def equipamentos_com_unidades(conn):
    """Ids dos equipamentos que têm ao menos uma unidade (patrimônio) ativa cadastrada: neles cada
    unidade vai numa linha própria do contrato e o patrimônio é escolhido, não digitado."""
    return {r["equipamento_id"] for r in conn.execute(
        "SELECT DISTINCT equipamento_id FROM equipamento_unidades WHERE ativo = 1").fetchall()}


def unidades_para_selecao(conn, excluir_locacao_id=None, excluir_relatorio_id=None):
    """{equipamento_id: [{"patrimonio", "livre", "motivo"}]} das unidades ativas, para a lista de escolha
    nas telas: livre = não está com nenhum cliente e não está parada por manutenção; `motivo` diz por que
    não está (com qual cliente/contrato, ou em qual OS)."""
    from app import manutencao as manut

    ocupadas = mapa_patrimonios_em_posse(conn, excluir_locacao_id, excluir_relatorio_id)
    paradas = manut.bloqueios(conn)["unidades"]
    resultado = {}
    for u in conn.execute(
        """SELECT id, equipamento_id, patrimonio, horimetro_ativo, horimetro_atual
           FROM equipamento_unidades WHERE ativo = 1 ORDER BY patrimonio"""
    ).fetchall():
        posse, parada = ocupadas.get(u["patrimonio"]), paradas.get(u["id"])
        motivo = None
        if posse:
            motivo = f"com o cliente {posse['cliente_nome'] or '—'} (contrato {posse['numero_contrato']})"
        elif parada:
            motivo = f"em manutenção ({parada['numero']})"
        resultado.setdefault(u["equipamento_id"], []).append({
            "patrimonio": u["patrimonio"], "livre": motivo is None, "motivo": motivo,
            "horimetro_ativo": bool(u["horimetro_ativo"]), "horimetro_atual": u["horimetro_atual"],
        })
    return resultado


def validar_patrimonios(conn, linhas, ignorar_locacao_id=None, ignorar_relatorio_id=None):
    """Valida, no servidor, os números de patrimônio digitados/escolhidos. `linhas`: [{"equipamento_id",
    "numero", "quantidade", "conferir"}] — `conferir` False (linha antiga que não mudou) só entra na
    conta de duplicidade. Regras:

    - equipamento com unidades cadastradas: é obrigatório escolher uma delas (ativa, do próprio
      equipamento), uma por linha (quantidade 1);
    - patrimônio que pertence a outro equipamento é recusado, nos dois casos;
    - a unidade não pode estar com outro cliente agora (nem repetida no mesmo contrato).
    `ignorar_locacao_id` não conta as unidades do contrato que está sendo editado contra ele mesmo.
    Retorna a mensagem de erro, ou None se estiver tudo certo."""
    nomes = {r["id"]: r["nome"] for r in conn.execute("SELECT id, nome FROM equipamentos").fetchall()}
    registradas = {r["patrimonio"]: dict(r) for r in conn.execute(
        "SELECT id, equipamento_id, patrimonio, ativo FROM equipamento_unidades").fetchall()}
    ativas = {}
    for u in registradas.values():
        if u["ativo"]:
            ativas.setdefault(u["equipamento_id"], set()).add(u["patrimonio"])
    ocupadas = mapa_patrimonios_em_posse(conn, ignorar_locacao_id, ignorar_relatorio_id)
    vistos = set()
    for linha in linhas:
        numero = (linha.get("numero") or "").strip()
        eid = linha["equipamento_id"]
        nome = nomes.get(eid, "o equipamento")
        if numero and numero in vistos:
            return f'O patrimônio "{numero}" aparece mais de uma vez neste contrato.'
        if numero:
            vistos.add(numero)
        if not linha.get("conferir", True):
            continue
        do_equipamento = ativas.get(eid)
        registro = registradas.get(numero) if numero else None
        if do_equipamento:
            if not numero:
                return f'Escolha a unidade (nº de patrimônio) de "{nome}": ela tem unidades cadastradas.'
            if numero not in do_equipamento:
                if registro and registro["equipamento_id"] != eid:
                    return f'O patrimônio "{numero}" pertence a "{nomes.get(registro["equipamento_id"])}", não a "{nome}".'
                if registro and not registro["ativo"]:
                    return f'A unidade "{numero}" está inativa e não pode ser alugada.'
                return f'O patrimônio "{numero}" não está cadastrado em "{nome}" — escolha uma das unidades cadastradas.'
            if (linha.get("quantidade") or 1) != 1:
                return f'Cada unidade de "{nome}" vai em uma linha própria (quantidade 1).'
        elif registro and registro["equipamento_id"] != eid:
            return f'O patrimônio "{numero}" pertence a "{nomes.get(registro["equipamento_id"])}", não a "{nome}".'
        if numero and numero in ocupadas:
            posse = ocupadas[numero]
            return (f'A unidade "{numero}" já está com o cliente {posse["cliente_nome"] or "—"} '
                    f'no contrato {posse["numero_contrato"]}.')
    return None


def situacao_equipamentos(conn):
    """A situação de cada equipamento de locação, SEMPRE calculada (nunca digitada):

    - 'disponivel': nada em uso;
    - 'parcial': parte em uso ou parada por manutenção, e ainda sobra;
    - 'alugado': nada sobra — todas as unidades com patrimônio estão alugadas (ou, sem unidades, as peças
      em uso alcançam a quantidade total cadastrada);
    - 'manutencao' / 'aguardando_manutencao': o equipamento todo está parado por ordem de serviço;
    - 'indisponivel' e 'inativo': decisões manuais (o único status que ainda se escolhe à mão).
    Sem unidades cadastradas e sem quantidade total, não há como saber se tudo saiu; com peças em uso a
    situação é 'parcial'. Retorna {equipamento_id: {"situacao", "em_uso", "unidades", "unidades_alugadas",
    "unidades_livres", "total"}} — "total" é a quantidade que a empresa tem: a 'quantidade_total' do
    cadastro ou, sem ela, o nº de unidades ativas cadastradas; None quando nenhuma das duas existe."""
    from app import manutencao as manut

    unidades = {}
    for u in conn.execute("SELECT id, equipamento_id, patrimonio FROM equipamento_unidades WHERE ativo = 1").fetchall():
        unidades.setdefault(u["equipamento_id"], []).append(u)
    alugadas = patrimonios_em_posse(conn)
    bloqueios = manut.bloqueios(conn)
    parados = manut.resumo_equipamentos(conn, _bl=bloqueios)
    uso = calcular_uso_equipamentos(conn)

    resultado = {}
    for e in conn.execute("SELECT id, status, ativo, quantidade_total FROM equipamentos WHERE tipo_negocio = 'locacao'").fetchall():
        eid = e["id"]
        info = parados.get(eid)
        suas = unidades.get(eid, [])
        n_alugadas = sum(1 for u in suas if u["patrimonio"] in alugadas)
        n_paradas = sum(1 for u in suas if u["id"] in bloqueios["unidades"])
        livres = [u for u in suas if u["patrimonio"] not in alugadas and u["id"] not in bloqueios["unidades"]]
        if e["ativo"] == 0 or e["status"] == "inativo":
            situacao = "inativo"
        elif e["status"] == "indisponivel":
            situacao = "indisponivel"
        elif info and info["total_bloqueado"]:
            situacao = "manutencao" if info["em_manutencao"] else "aguardando_manutencao"
        elif suas:
            if livres:
                situacao = "parcial" if (n_alugadas or n_paradas) else "disponivel"
            elif n_alugadas:
                situacao = "alugado"
            else:
                situacao = "manutencao" if (info and info["em_manutencao"]) else "aguardando_manutencao"
        else:
            em_uso = uso.get(eid, 0)
            paradas_tipo = info["bloqueadas"] if info else 0
            if em_uso <= 0:
                situacao = "parcial" if paradas_tipo else "disponivel"
            elif e["quantidade_total"] is not None and em_uso + paradas_tipo >= e["quantidade_total"]:
                situacao = "alugado"
            else:
                situacao = "parcial"
        resultado[eid] = {"situacao": situacao, "em_uso": uso.get(eid, 0), "unidades": len(suas),
                          "unidades_alugadas": n_alugadas, "unidades_livres": len(livres),
                          "total": e["quantidade_total"] or len(suas) or None}
    return resultado


def contar_equipamentos_disponiveis(conn):
    """(disponíveis, total) do catálogo de locação, para o indicador do Dashboard: conta os equipamentos
    ativos cuja situação (ver situacao_equipamentos) é 'disponivel' ou 'parcial' — ou seja, com algo
    ainda livre. Alugar peças não tira o equipamento da contagem: ele só sai quando tem unidades com
    nº de patrimônio cadastradas e TODAS estão ocupadas, ou quando uma ordem de serviço ou o status
    manual o deixa totalmente parado. Equipamento sem unidades cadastradas continua disponível."""
    situacoes = situacao_equipamentos(conn)
    ativos = [r["id"] for r in conn.execute(
        "SELECT id FROM equipamentos WHERE tipo_negocio = 'locacao' AND ativo = 1").fetchall()]
    disponiveis = sum(1 for eid in ativos if situacoes[eid]["situacao"] in ("disponivel", "parcial"))
    return disponiveis, len(ativos)


def historico_unidade_equipamento(conn, patrimonio):
    """Status atual + histórico completo de uma unidade individual de equipamento
    (onde já foi enviada, e trocas em que entrou ou saiu), montado a partir de
    locacao_itens.numero_controle e relatorio_movimentacoes.patrimonio_retirado/
    patrimonio_novo — nunca armazenado, sempre calculado na hora a partir do texto
    que já é digitado em cada movimentação."""
    contratos = conn.execute(
        """SELECT l.id AS locacao_id, l.numero_contrato, l.numero_original, l.numero_sistema,
                  l.data_evento, l.status_operacional, c.nome AS cliente_nome, li.quantidade
           FROM locacao_itens li
           JOIN locacoes l ON l.id = li.locacao_id
           LEFT JOIN clientes c ON c.id = l.cliente_id
           WHERE li.numero_controle = ?
           ORDER BY l.data_evento DESC, l.id DESC""",
        (patrimonio,),
    ).fetchall()
    trocas = conn.execute(
        """SELECT rm.patrimonio_retirado, rm.patrimonio_novo, rm.motivo,
                  r.id AS relatorio_id, r.numero AS relatorio_numero, r.data_hora_devolucao, r.locacao_id,
                  l.numero_contrato, l.numero_original, l.numero_sistema, c.nome AS cliente_nome
           FROM relatorio_movimentacoes rm
           JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
           JOIN locacoes l ON l.id = r.locacao_id
           LEFT JOIN clientes c ON c.id = l.cliente_id
           WHERE rm.patrimonio_retirado = ? OR rm.patrimonio_novo = ?
           ORDER BY r.data_hora_devolucao DESC, r.id DESC""",
        (patrimonio, patrimonio),
    ).fetchall()
    return {
        "em_posse_de": status_atual_unidade(conn, patrimonio),
        "contratos": contratos,
        "trocas": trocas,
    }


def permanencias_da_unidade(conn, patrimonio):
    """Cada período em que a unidade (patrimônio) ficou com um cliente, nos contratos criados no sistema:
    lista de {"locacao_id", "inicio", "fim"} (datas; `fim` None = ainda com o cliente). É o que sustenta os
    planos de manutenção "a cada X dias em campo" — a base de uso de quem não tem horímetro.

    O período começa na data de início do contrato (ou da remessa que levou a unidade) e termina na data da
    devolução, troca ou assistência que a tirou do cliente; o que volta sai primeiro do contratado e depois
    das remessas, da mais antiga para a mais nova (a mesma regra da cobrança). A unidade entregue como
    substituta numa troca conta da data da troca até ser trocada de novo ou até o contrato ser encerrado (o
    sistema não registra a devolução da substituta à parte — é a mesma regra que a disponibilidade usa). Contratos migrados da planilha não entram: não têm devoluções
    registradas, então não dá para saber quando a unidade voltou."""
    def _d(texto):
        return date.fromisoformat(texto[:10]) if texto else None

    periodos = []
    for it in conn.execute(
        """SELECT li.id, li.locacao_id, li.quantidade, l.data_hora_inicio, l.status_operacional, l.data_devolucao_real
           FROM locacao_itens li JOIN locacoes l ON l.id = li.locacao_id
           WHERE li.numero_controle = ? AND l.origem = 'sistema' ORDER BY l.id, li.id""",
        (patrimonio,),
    ).fetchall():
        inicio_contrato = _d(it["data_hora_inicio"])
        if inicio_contrato is None:
            continue
        fila = [[inicio_contrato, it["quantidade"]]] if it["quantidade"] else []
        for ev in conn.execute(
            """SELECT rm.quantidade, r.tipo, r.data_hora_devolucao
               FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
               WHERE rm.locacao_item_id = ?
               ORDER BY r.data_hora_devolucao, CASE r.tipo WHEN 'remessa' THEN 0 ELSE 1 END, r.id, rm.id""",
            (it["id"],),
        ).fetchall():
            quando = _d(ev["data_hora_devolucao"])
            if ev["tipo"] == "remessa":
                fila.append([quando, ev["quantidade"]])
            elif ev["tipo"] in _TIPOS_CONSUMO:
                faltam = ev["quantidade"]
                while faltam > 0 and fila:
                    tirar = min(fila[0][1], faltam)
                    fila[0][1] -= tirar
                    faltam -= tirar
                    periodos.append({"locacao_id": it["locacao_id"], "inicio": fila[0][0], "fim": quando})
                    if fila[0][1] == 0:
                        fila.pop(0)
        if any(seg[1] > 0 for seg in fila):
            fim = None
            if it["status_operacional"] == "encerrado":
                fim = _d(it["data_devolucao_real"]) or inicio_contrato
            periodos += [{"locacao_id": it["locacao_id"], "inicio": seg[0], "fim": fim} for seg in fila if seg[1] > 0]

    for troca in conn.execute(
        """SELECT r.locacao_id, r.id AS relatorio_id, r.data_hora_devolucao, l.status_operacional, l.data_devolucao_real
           FROM relatorio_movimentacoes rm
           JOIN relatorios_devolucao r ON r.id = rm.relatorio_id JOIN locacoes l ON l.id = r.locacao_id
           WHERE rm.patrimonio_novo = ? AND r.tipo IN ('troca_parcial', 'troca_total') AND l.origem = 'sistema'
           ORDER BY r.data_hora_devolucao, r.id""",
        (patrimonio,),
    ).fetchall():
        retirada = conn.execute(
            """SELECT r.data_hora_devolucao FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
               WHERE r.locacao_id = ? AND rm.patrimonio_retirado = ?
                 AND (r.data_hora_devolucao > ? OR (r.data_hora_devolucao = ? AND r.id > ?))
               ORDER BY r.data_hora_devolucao, r.id LIMIT 1""",
            (troca["locacao_id"], patrimonio, troca["data_hora_devolucao"], troca["data_hora_devolucao"], troca["relatorio_id"]),
        ).fetchone()
        if retirada:
            fim = _d(retirada["data_hora_devolucao"])
        elif troca["status_operacional"] == "encerrado":
            fim = _d(troca["data_devolucao_real"]) or _d(troca["data_hora_devolucao"])
        else:
            fim = None  # a substituta segue com o cliente até o contrato ser encerrado (mesma regra da disponibilidade)
        periodos.append({"locacao_id": troca["locacao_id"], "inicio": _d(troca["data_hora_devolucao"]), "fim": fim})
    return periodos


def dias_em_campo(conn, patrimonio, desde=None, hoje=None):
    """Quantos dias a unidade (patrimônio) ficou com clientes, contados pela DATA (entregue dia 10, de volta
    dia 15 = 5 dias) entre `desde` (data 'AAAA-MM-DD'; vazio = desde sempre) e hoje. Períodos sobrepostos
    (dado antigo: a mesma unidade em dois contratos) contam uma vez só. Sempre calculado, nunca guardado."""
    hoje_d = date.fromisoformat(hoje[:10]) if hoje else date.today()
    desde_d = date.fromisoformat(desde[:10]) if desde else None
    faixas = []
    for p in permanencias_da_unidade(conn, patrimonio):
        inicio, fim = p["inicio"], min(p["fim"] or hoje_d, hoje_d)
        if desde_d and inicio < desde_d:
            inicio = desde_d
        if fim > inicio:
            faixas.append((inicio, fim))
    total, cobertos_ate = 0, None
    for inicio, fim in sorted(faixas):
        if cobertos_ate and inicio < cobertos_ate:
            inicio = cobertos_ate
        if fim > inicio:
            total += (fim - inicio).days
            cobertos_ate = fim
    return total
