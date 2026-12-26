"""Os dados dos relatórios de Documentos que não são só uma tabela do banco: contratos antigos em aberto, equipamentos em campo, devoluções vencidas, vendas de acessórios e contas a pagar.

Cada função só LÊ o banco (nunca grava) e devolve listas de dicts com os valores crus; quem monta a tela, o CSV, o Excel e o PDF é app/routers/relatorios.py e relatorios_operacao.py.
Contratos migrados da planilha ("antigos") não têm valor nem controle de peça por peça: ficam em seções à parte, sem total em R$. Dinheiro sempre em centavos (app/dinheiro.py)."""
import json
import re
import unicodedata
from datetime import date, datetime

from app.database import ate_alguem_gravar
from app.dinheiro import centavos, reais, somar
from app.utils import calcular_saldo_locacao, calcular_valores_devolucoes, fmt_moeda, numero_do_contrato_sql, status_efetivo_sql, telefones_do_cliente
from app.utils.cadastros import telefones_cadastrados
from app.utils.cobranca import contratos_em_lote
from app.utils.contratos import ids_dos_contratos_nao_devolvidos
from app.validacao import data_do_banco, dias_desde

SITUACOES_DE_PAGAMENTO_EM_ABERTO = ("nao_recebido", "pendente", "parcial")      # os que contam como "contrato antigo com pagamento em aberto"
DIAS_A_VENCER = 7                                                              # a seção "a vencer" das contas a pagar
MAXIMO_DE_ITENS_NO_TEXTO = 6


def _telefones(conn, cliente_id, cache):
    """Os telefones do cliente (com o link do WhatsApp quando dá), buscados uma vez por cliente."""
    if not cache:
        cache["todos"] = telefones_cadastrados(conn)
    if cliente_id not in cache:
        cache[cliente_id] = telefones_do_cliente(conn, cliente_id, cache["todos"])
    return cache[cliente_id]


def _texto_dos_itens(pares):
    """[(quantidade, nome)] como "2x Roçadeira; 10x Cavalete" (até MAXIMO_DE_ITENS_NO_TEXTO; o resto vira "e mais N")."""
    textos = [f"{q}x {nome}" for q, nome in pares]
    if len(textos) > MAXIMO_DE_ITENS_NO_TEXTO:
        textos = textos[:MAXIMO_DE_ITENS_NO_TEXTO] + [f"e mais {len(textos) - MAXIMO_DE_ITENS_NO_TEXTO}"]
    return "; ".join(textos)


# ------------------------------------------------------------------------------------------------------------------ busca por texto nos clientes
def sem_acento(texto):
    """O texto em minúsculas e sem acento (José = jose = JOSÉ), para a busca achar mesmo quando quem digita não acerta o acento."""
    return unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii").casefold()


def _so_digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def _data_br(iso):
    dia = data_do_banco(iso)
    return dia.strftime("%d/%m/%Y") if dia else ""


def _campos_de_busca_do_cliente(c):
    """O que a busca olha em um cliente (`c` = dict com nome, apelido, nome_original, tipo_pessoa, cpf_cnpj, cidade, ativo, restricao, restricao_motivo, telefones (texto), ultimo_contrato, n_locacoes):
    (textos, exatos). `textos` = os campos em que a palavra pode estar em qualquer pedaço (sem acento e sem maiúscula; o documento e os telefones também só pelos números, e a data do último
    contrato nos dois jeitos, 2025-07-20 e 20/07/2025); `exatos` = os campos em que a palavra tem de ser a inteira (a situação, a restrição e a quantidade de contratos: "ativo" não pode
    achar "inativo"). Tudo já normalizado."""
    textos = [c["nome"], c.get("apelido"), c.get("nome_original"), c.get("tipo_pessoa"), c.get("cpf_cnpj"), c.get("cidade"), c.get("restricao_motivo"), c.get("telefones"),
              c.get("ultimo_contrato"), _data_br(c.get("ultimo_contrato"))]
    normalizados = [sem_acento(t) for t in textos if t]
    normalizados += [d for d in (_so_digitos(c.get("cpf_cnpj")), _so_digitos(c.get("telefones"))) if d]
    exatos = {"inativo", "inativos"} if not c.get("ativo") else {"ativo", "ativos"}
    exatos.add("sim" if c.get("restricao") else "nao")
    exatos.add(str(c.get("n_locacoes") or 0))
    return normalizados, exatos


def cliente_combina_com_a_busca(c, busca):
    """True quando o cliente combina com o texto da busca: cada palavra do texto (separadas por espaço) tem de aparecer em ALGUM campo (ver _campos_de_busca_do_cliente); as palavras
    se somam, então "silva centro" acha quem tem Silva e Centro, cada uma onde estiver. Busca em branco combina com todos."""
    palavras = sem_acento(busca).split()
    if not palavras:
        return True
    textos, exatos = _campos_de_busca_do_cliente(c)
    for palavra in palavras:
        digitos = _so_digitos(palavra)
        if palavra in exatos or any(palavra in t for t in textos):
            continue
        if len(digitos) >= 3 and any(digitos in t for t in textos if t.isdigit()):          # CPF/CNPJ e telefone também pelos números, sem ponto, traço, parêntese nem barra
            continue
        return False
    return True


# ------------------------------------------------------------------------------------------------------------------ contratos antigos
@ate_alguem_gravar
def contratos_antigos_em_aberto(conn):
    """Contratos migrados da planilha com o pagamento "Não recebido", "Pendente" ou "Parcial", os mais recentes primeiro. Eles não têm valor registrado: a lista mostra quem e quando, não
    quanto. Lista de dicts: cliente_id, cliente, contrato_id, contrato, data, status, telefones."""
    telefones, linhas = {}, []
    for r in conn.execute(
        f"""SELECT l.id, l.cliente_id, l.data_evento, l.status_financeiro, cl.nome AS cliente, {numero_do_contrato_sql("l")} AS contrato
            FROM locacoes l LEFT JOIN clientes cl ON cl.id = l.cliente_id
            WHERE l.origem != 'sistema' AND l.status_financeiro IN ({','.join('?' * len(SITUACOES_DE_PAGAMENTO_EM_ABERTO))})
            ORDER BY l.data_evento DESC NULLS LAST, l.id DESC""", SITUACOES_DE_PAGAMENTO_EM_ABERTO).fetchall():
        linhas.append({"cliente_id": r["cliente_id"], "cliente": r["cliente"] or "—", "contrato_id": r["id"], "contrato": r["contrato"] or "—", "data": r["data_evento"],
                       "status": r["status_financeiro"], "telefones": _telefones(conn, r["cliente_id"], telefones) if r["cliente_id"] else []})
    return linhas


@ate_alguem_gravar
def contratos_antigos_nao_devolvidos(conn, cliente_id=None):
    """Contratos migrados marcados como "equipamento não devolvido" (ficaram com o cliente e a planilha nunca registrou a volta), os mais recentes primeiro. Lista de dicts: cliente_id, cliente,
    contrato_id, contrato, data, itens (texto: "2x Cavalete; 1x Roçadeira"), telefones. Com `cliente_id`, só os desse cliente (a ficha dele)."""
    telefones, linhas = {}, []
    for r in conn.execute(
        f"""SELECT l.id, l.cliente_id, l.data_evento, cl.nome AS cliente, {numero_do_contrato_sql("l")} AS contrato
            FROM locacoes l LEFT JOIN clientes cl ON cl.id = l.cliente_id
            WHERE l.origem != 'sistema' AND l.equipamento_nao_devolvido = 1 AND (? IS NULL OR l.cliente_id = ?)
            ORDER BY l.data_evento DESC NULLS LAST, l.id DESC""", (cliente_id, cliente_id)).fetchall():
        itens = conn.execute(
            """SELECT li.quantidade, COALESCE(e.nome, li.descricao_original, 'Item sem nome') AS nome
               FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id WHERE li.locacao_id = ? ORDER BY li.id""", (r["id"],)).fetchall()
        linhas.append({"cliente_id": r["cliente_id"], "cliente": r["cliente"] or "—", "contrato_id": r["id"], "contrato": r["contrato"] or "—", "data": r["data_evento"],
                       "itens": _texto_dos_itens([(i["quantidade"], i["nome"]) for i in itens]),
                       "telefones": _telefones(conn, r["cliente_id"], telefones) if r["cliente_id"] else []})
    return linhas


# ------------------------------------------------------------------------------------------------------------------ equipamentos em campo
def _contratos_com_equipamento_fora(conn, situacoes, agora=None, cliente_id=None):
    """Os contratos do sistema em uma das `situacoes` (a definição única de situação, status_efetivo_sql), com o cliente. Com `agora` ('AAAA-MM-DD HH:MM'), só os de prazo já vencido.
    Com `cliente_id`, só os desse cliente."""
    where, params = "l.origem = 'sistema'", []
    if cliente_id is None:
        # um contrato encerrado só pode ter equipamento fora se está em "Não devolvido" (a lista já é conhecida) ou "Não aplicável": a situação, que é a conta cara, nem é calculada nos outros
        where += " AND (l.status_operacional <> 'encerrado' OR l.situacao_manual = 'nao_aplicavel' OR l.id IN (SELECT value FROM json_each(?)))"
        params.append(json.dumps(ids_dos_contratos_nao_devolvidos(conn)))
    where += f" AND ({status_efetivo_sql('l')}) IN ({','.join('?' * len(situacoes))})"
    params += situacoes
    if agora:
        where += " AND l.data_devolucao_prevista < ?"
        params.append(agora)
    if cliente_id is not None:
        where += " AND l.cliente_id = ?"
        params.append(cliente_id)
    return conn.execute(
        f"""SELECT l.id, l.cliente_id, l.data_hora_inicio, l.data_devolucao_prevista, cl.nome AS cliente, {numero_do_contrato_sql("l")} AS contrato,
                   ({status_efetivo_sql("l")}) AS situacao
            FROM locacoes l LEFT JOIN clientes cl ON cl.id = l.cliente_id WHERE {where} ORDER BY l.id""", params).fetchall()


def _saida_das_pecas(lotes, inicio_do_contrato):
    """Quando saiu a peça mais antiga que ainda está com o cliente: o dia do contrato, de uma remessa ou de uma troca (cada lote de `lotes_em_campo` traz o seu). Sem lote (contrato sem
    a conta de lotes), vale o início do contrato."""
    datas = [l["inicio"] for l in lotes or [] if l["restante"] > 0 and l["inicio"]]
    return min(datas, key=lambda d: d[:16].replace("T", " ")) if datas else inicio_do_contrato


def equipamentos_em_campo(conn, hoje=None, cliente_id=None):
    """O que está com clientes AGORA nos contratos feitos no sistema (em andamento, com prazo vencido, com devolução parcial ou marcados como não devolvidos — nestes o equipamento ficou
    com o cliente de vez): (detalhe, resumo). detalhe = uma linha por contrato e equipamento, a mais antiga em campo primeiro: cliente_id, cliente, locacao_id, contrato, situacao,
    equipamento_id, equipamento, quantidade, saida, prazo, dias_em_campo. `saida` é o dia em que saiu a peça mais antiga que ainda está com o cliente (o contrato, uma remessa ou uma troca) e
    `dias_em_campo` conta dela. resumo = uma linha por equipamento, o que mais está em campo primeiro: equipamento_id, equipamento, pecas, contratos. Com `cliente_id`, só os contratos
    desse cliente (a ficha dele, MEL-01 da revisão geral de 10/11/2026): a conta é a mesma, só o filtro muda."""
    hoje = hoje or date.today()
    detalhe = []
    # "Não aplicável" (ajuste manual) sai dos avisos de atraso, mas a peça que os relatórios mostram com o cliente continua em campo (decisão do dono em 05/11/2026)
    for c in _contratos_com_equipamento_fora(conn, ("andamento", "pendente", "devolvido_parcial", "nao_devolvido", "nao_aplicavel"), cliente_id=cliente_id):
        itens, _total = calcular_saldo_locacao(conn, c["id"])
        lotes = calcular_valores_devolucoes(conn, c["id"])["lotes_em_campo"] if any(i["em_posse"] > 0 for i in itens) else {}
        for item in itens:
            if item["em_posse"] > 0:
                saida = _saida_das_pecas(lotes.get(item["item_id"]), c["data_hora_inicio"])
                detalhe.append({"cliente_id": c["cliente_id"], "cliente": c["cliente"] or "—", "locacao_id": c["id"], "contrato": c["contrato"] or "—", "situacao": c["situacao"],
                                "equipamento_id": item["equipamento_id"], "equipamento": item["nome"] or "Item sem nome", "quantidade": item["em_posse"],
                                "saida": (saida or "")[:10] or None, "prazo": (c["data_devolucao_prevista"] or "")[:10] or None,
                                "dias_em_campo": dias_desde(saida, hoje)})
    detalhe.sort(key=lambda d: (-(d["dias_em_campo"] if d["dias_em_campo"] is not None else -1), d["cliente"], d["equipamento"]))
    grupos = {}
    for d in detalhe:
        g = grupos.setdefault(d["equipamento_id"] if d["equipamento_id"] is not None else d["equipamento"],
                              {"equipamento_id": d["equipamento_id"], "equipamento": d["equipamento"], "pecas": 0, "contratos": set()})
        g["pecas"] += d["quantidade"]
        g["contratos"].add(d["locacao_id"])
    resumo = sorted(({"equipamento_id": g["equipamento_id"], "equipamento": g["equipamento"], "pecas": g["pecas"], "contratos": len(g["contratos"])} for g in grupos.values()),
                    key=lambda g: (-g["pecas"], g["equipamento"]))
    return detalhe, resumo


def equipamentos_com_o_cliente(conn, cliente_id, hoje=None):
    """O quadro "Com o cliente agora" da ficha do cliente (MEL-01 da revisão geral de 10/11/2026): o que está com ELE, pela mesma conta do documento "Equipamentos em campo". Devolve um dict:
    linhas (uma por contrato e equipamento, o prazo mais antigo primeiro e quem não tem prazo por último: equipamento, quantidade, locacao_id, contrato, prazo (AAAA-MM-DD ou None),
    dias_atraso (0 quando ainda está no prazo)), pecas (a soma das quantidades), contratos (quantos contratos), antigos (os contratos da planilha marcados como "equipamento não devolvido":
    contrato_id, contrato, itens — o sistema não tem a peça por peça deles, por isso ficam à parte e não entram na soma)."""
    hoje = hoje or date.today()
    detalhe, _resumo = equipamentos_em_campo(conn, hoje, cliente_id=cliente_id)
    linhas = [{"equipamento": d["equipamento"], "quantidade": d["quantidade"], "locacao_id": d["locacao_id"], "contrato": d["contrato"], "prazo": d["prazo"],
               "dias_atraso": dias_desde(d["prazo"], hoje) or 0} for d in detalhe]
    linhas.sort(key=lambda l: (l["prazo"] is None, l["prazo"] or "", l["contrato"], l["equipamento"]))
    antigos = [{"contrato_id": a["contrato_id"], "contrato": a["contrato"], "itens": a["itens"]} for a in contratos_antigos_nao_devolvidos(conn, cliente_id)]
    return {"linhas": linhas, "pecas": sum(l["quantidade"] for l in linhas), "contratos": len({l["locacao_id"] for l in linhas}), "antigos": antigos}


def devolucoes_vencidas(conn, agora=None, hoje=None):
    """Contratos do sistema com o prazo vencido e equipamento ainda com o cliente (inclui os que já devolveram só uma parte e os marcados como não devolvidos), os mais atrasados
    primeiro: uma linha por contrato. Lista de dicts: cliente_id, cliente, telefones, locacao_id, contrato, prazo, dias_atraso, situacao ("pendente", "devolvido_parcial" ou
    "nao_devolvido"), falta_voltar (texto "2x Roçadeira; 10x Cavalete")."""
    hoje = hoje or date.today()
    agora = agora or datetime.now().strftime("%Y-%m-%d %H:%M")
    telefones, linhas = {}, []
    for c in _contratos_com_equipamento_fora(conn, ("pendente", "devolvido_parcial", "nao_devolvido"), agora):
        itens, _total = calcular_saldo_locacao(conn, c["id"])
        faltam = [(i["em_posse"], i["nome"] or "Item sem nome") for i in itens if i["em_posse"] > 0]
        linhas.append({"cliente_id": c["cliente_id"], "cliente": c["cliente"] or "—", "telefones": _telefones(conn, c["cliente_id"], telefones) if c["cliente_id"] else [],
                       "locacao_id": c["id"], "contrato": c["contrato"] or "—", "prazo": (c["data_devolucao_prevista"] or "")[:10] or None,
                       "dias_atraso": dias_desde(c["data_devolucao_prevista"], hoje) or 0, "situacao": c["situacao"], "falta_voltar": _texto_dos_itens(faltam)})
    return sorted(linhas, key=lambda l: (-l["dias_atraso"], l["cliente"], l["locacao_id"]))


# ------------------------------------------------------------------------------------------------------------------ vendas de acessórios
def vendas_de_acessorios(conn, inicio="", fim=""):
    """Os acessórios (itens de preço único) que entraram em contratos e remessas: (vendas, resumo). A data da venda é a da remessa que entregou o acessório (ou, se veio no contrato, a
    data do contrato); `cobranca` diz se o valor do acessório já entrou numa devolução cobrada do contrato ("Cobrado"), se ainda não ("A cobrar") ou se o contrato é cortesia/não aplicável
    ("Sem cobrança"). "Cobrado" segue a conta da cobrança (calcular_valores_devolucoes), a mesma do Faturamento por equipamento: os acessórios saem uma vez só, junto com o frete, na devolução
    que leva o 1º item do contrato — mesmo que o acessório tenha sido entregue DEPOIS dela (numa remessa), e não antes, quando só voltou outro item.
    vendas = mais recentes primeiro: data, cliente_id, cliente, locacao_id, contrato, acessorio, quantidade, valor_unitario, valor, cobranca. resumo = por acessório, o de mais valor
    primeiro: acessorio, quantidade, valor, vendas."""
    data_da_venda = "COALESCE(substr(r.data_hora_devolucao, 1, 10), l.data_evento, substr(l.data_hora_inicio, 1, 10))"
    where, params = ["1 = 1"], []
    if inicio:
        where.append(f"{data_da_venda} >= ?")
        params.append(inicio)
    if fim:
        where.append(f"{data_da_venda} <= ?")
        params.append(fim)
    cobrou_os_extras = {}       # contrato -> algum relatório dele já levou o frete e os acessórios?

    def ja_cobrado(locacao_id):
        if locacao_id not in cobrou_os_extras:
            cobrou_os_extras[locacao_id] = bool(calcular_valores_devolucoes(conn, locacao_id)["extras_aplicados"])
        return cobrou_os_extras[locacao_id]
    vendas = []
    linhas = conn.execute(
        f"""SELECT la.locacao_id, la.quantidade, la.valor_unitario, la.valor_total, COALESCE(e.nome, la.descricao) AS acessorio, {data_da_venda} AS data,
                   l.cliente_id, cl.nome AS cliente, l.status_financeiro, {numero_do_contrato_sql("l")} AS contrato
            FROM locacao_acessorios la
            JOIN locacoes l ON l.id = la.locacao_id
            LEFT JOIN clientes cl ON cl.id = l.cliente_id
            LEFT JOIN equipamentos e ON e.id = la.equipamento_id
            LEFT JOIN relatorios_devolucao r ON r.id = la.relatorio_id
            WHERE {' AND '.join(where)} ORDER BY data DESC, la.id DESC""", params).fetchall()
    with contratos_em_lote(conn, len(linhas), com_o_contrato=True):
        cobrancas = ["Sem cobrança" if r["status_financeiro"] in ("cortesia", "nao_aplicavel") else "Cobrado" if ja_cobrado(r["locacao_id"]) else "A cobrar" for r in linhas]
    for r, cobranca in zip(linhas, cobrancas):
        vendas.append({"data": r["data"], "cliente_id": r["cliente_id"], "cliente": r["cliente"] or "—", "locacao_id": r["locacao_id"], "contrato": r["contrato"] or "—",
                       "acessorio": r["acessorio"] or "Acessório", "quantidade": r["quantidade"], "valor_unitario": r["valor_unitario"], "valor": r["valor_total"], "cobranca": cobranca})
    grupos = {}
    for v in vendas:
        g = grupos.setdefault(v["acessorio"], {"acessorio": v["acessorio"], "quantidade": 0, "valores": [], "vendas": 0})
        g["quantidade"] += v["quantidade"]
        g["valores"].append(v["valor"])
        g["vendas"] += 1
    resumo = sorted(({"acessorio": g["acessorio"], "quantidade": g["quantidade"], "valor": somar(g["valores"]), "vendas": g["vendas"]} for g in grupos.values()),
                    key=lambda g: (-centavos(g["valor"]), g["acessorio"]))
    return vendas, resumo


# ------------------------------------------------------------------------------------------------------------------ contas a pagar
def contas_a_pagar(conn, hoje=None, dias=DIAS_A_VENCER, avisos=None):
    """As contas a pagar em aberto ou parciais, pelo SALDO (o valor menos o já pago): (vencidas, a_vencer). Vencidas = vencimento antes de hoje, as mais atrasadas primeiro; a vencer = do
    dia de hoje até daqui a `dias` dias, as que vencem primeiro. Lista de dicts: fornecedor, descricao, categoria, vencimento, dias (de atraso, ou até vencer), valor, pago, saldo.
    Uma conta com vencimento que não existe (dado ruim de antes da validação) fica de fora e é descrita em `avisos`, quando quem chama passa uma lista."""
    hoje = hoje or date.today()
    vencidas, a_vencer = [], []
    for c in conn.execute(
        """SELECT cp.descricao, cp.categoria, cp.valor, cp.valor_pago, cp.vencimento, f.razao_social AS fornecedor
           FROM contas_pagar cp LEFT JOIN fornecedores f ON f.id = cp.fornecedor_id WHERE cp.status IN ('aberto', 'parcial')""").fetchall():
        saldo = reais(centavos(c["valor"]) - centavos(c["valor_pago"]))
        if saldo <= 0:
            continue
        vencimento = data_do_banco(c["vencimento"])
        if vencimento is None:
            if avisos is not None:
                avisos.append(f'Conta a pagar {c["descricao"] or "sem descrição"} ({c["fornecedor"] or "sem fornecedor"}, saldo de {fmt_moeda(saldo)}), vencimento "{c["vencimento"]}"')
            continue
        linha = {"fornecedor": c["fornecedor"] or "Sem fornecedor", "descricao": c["descricao"] or "", "categoria": c["categoria"] or "", "vencimento": c["vencimento"],
                 "valor": c["valor"], "pago": c["valor_pago"], "saldo": saldo}
        if vencimento < hoje:
            vencidas.append({**linha, "dias": (hoje - vencimento).days})
        elif (vencimento - hoje).days <= dias:
            a_vencer.append({**linha, "dias": (vencimento - hoje).days})
    vencidas.sort(key=lambda l: (-l["dias"], -centavos(l["saldo"]), l["fornecedor"]))
    a_vencer.sort(key=lambda l: (l["dias"], -centavos(l["saldo"]), l["fornecedor"]))
    return vencidas, a_vencer
