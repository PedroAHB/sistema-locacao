"""Resumo de Locação (aba Documentos): o histórico de um cliente em um documento do Word. A pessoa escolhe o cliente, marca os contratos e, dentro de cada contrato do sistema, os relatórios
(remessa, devolução, troca...) que quer no documento; o documento descreve cada contrato com os equipamentos, o valor e os relatórios, e termina com a soma de todos.

Os números são os MESMOS da ficha do contrato (nada é calculado de outro jeito aqui): o valor é `valor_exibicao_locacao`, o pago e o pendente são os de `calcular_financeiro_locacao`, a
quantidade e o valor de cada item são os da tabela "Itens" da ficha, e os relatórios vêm de `_historico_do_contrato`. Contrato antigo (migrado da planilha) não tem valor em reais: entra com
datas e equipamentos, aparece como "sem valor" e fica fora da soma em reais. Os relatórios antigos da planilha são documentos soltos (não pertencem a um contrato) e vão num grupo à parte.

Duas partes: `buscar_clientes` e `documentos_do_cliente` alimentam a tela de escolha; `montar_resumo` confere a escolha e reúne os dados; `documento_do_resumo` escreve o Word.
"""
import json
import re
from datetime import datetime

from app.dinheiro import centavos, reais, somar
from app.documento_word import FUNDO_DA_FAIXA, Celula, Documento, T
from app.relatorios_dados import sem_acento
from app.utils import (
    FINANCEIRO_LABELS, STATUS_LABELS, _NOME_PERIODO, acessorios_do_contrato, calcular_financeiro_locacao, calcular_saldo_locacao, calcular_valores_devolucoes, fmt_data, fmt_data_hora,
    fmt_moeda, item_em_cortesia, numero_do_contrato, plural, status_efetivo_sql, telefones_do_cliente, valor_exibicao_locacao, valor_realizado_do_contrato, valores_de_exibicao, TIPOS_RELATORIO,
)
from app.validacao import dias_desde, rotulo_do_modo_de_entrega

LIMITE_DE_CLIENTES_NA_BUSCA = 30
LIMITE_DO_TEXTO_DA_BUSCA = 200         # caracteres: cada palavra é procurada em cada cliente (o mesmo corte do relatório de clientes)
LIMITE_DE_CONTRATOS = 500              # na tela e no documento: um cliente com mais que isso estreita pelo período
LIMITE_DO_RESUMO_DOS_ITENS = 110       # caracteres da lista de equipamentos que aparece na tela de escolha
LIMITE_DA_DESCRICAO = 300              # caracteres da descrição de um contrato na soma final
LIMITE_DO_VALOR_CURTO = 38             # acima disso o valor de um fato (endereço, obra) ocupa a linha inteira do documento
LIMITE_DE_TELEFONES = 3                # os telefones que o documento mostra; os outros viram "(+N)" (um cliente tem 14 e ocupava quatro linhas)
LIMITE_DO_NOME_NO_CABECALHO = 55       # o nome do cliente no cabeçalho de toda página; mais comprido que isso quebrava o cabeçalho em duas linhas
PAGAMENTOS_EM_ABERTO = ("pendente", "parcial", "nao_recebido")      # os pagamentos por fazer nos registros antigos
DATA_DO_CONTRATO = "COALESCE(substr(l.data_hora_inicio, 1, 10), l.data_evento)"
ITEM_SEM_NOME = "Item sem nome"        # o mesmo texto do relatório Devoluções vencidas, para o item da planilha antiga sem descrição
NOME_DO_ITEM = f"COALESCE(NULLIF(TRIM(e.nome), ''), NULLIF(TRIM(li.descricao_original), ''), '{ITEM_SEM_NOME}')"       # o nome do item como o SQL deve ler (e = equipamentos, li = locacao_itens)


class EscolhaInvalida(Exception):
    """A escolha da tela não serve (cliente que não existe, nada marcado, marcado demais): o texto é a mensagem para a pessoa."""


# ------------------------------------------------------------------------------------------------------------------------ tela de escolha
def buscar_clientes(conn, texto):
    """Os clientes que combinam com o texto (nome, apelido ou CPF/CNPJ, sem diferença de acento ou maiúscula; várias palavras somam), com quantos contratos cada um tem, em ordem de nome.
    Devolve (lista dos primeiros, quantos combinaram). Texto vazio: nenhum."""
    texto = " ".join(str(texto or "").split())[:LIMITE_DO_TEXTO_DA_BUSCA]
    palavras = sem_acento(texto).split()
    digitos = "".join(c for c in texto if c.isdigit())
    if not palavras:
        return [], 0
    achados = []
    for c in conn.execute("SELECT id, nome, apelido, cpf_cnpj, cidade, ativo FROM clientes ORDER BY nome").fetchall():
        alvo = sem_acento(f"{c['nome']} {c['apelido'] or ''} {c['cpf_cnpj'] or ''}")
        if all(p in alvo for p in palavras) or (len(digitos) >= 4 and digitos in "".join(ch for ch in str(c["cpf_cnpj"] or "") if ch.isdigit())):
            achados.append(dict(c))
    primeiros = achados[:LIMITE_DE_CLIENTES_NA_BUSCA]
    if primeiros:
        contagem = dict(conn.execute(f"SELECT cliente_id, COUNT(*) FROM locacoes WHERE cliente_id IN ({','.join('?' * len(primeiros))}) GROUP BY cliente_id",
                                     [c["id"] for c in primeiros]).fetchall())
        for c in primeiros:
            c["contratos"] = contagem.get(c["id"], 0)
    return primeiros, len(achados)


def _resumo_dos_itens(conn, ids):
    """{id do contrato: "20 × Cavaletes, 1 × Roçadeira"} (a primeira parte da lista, para a tela de escolha). A quantidade é a da ficha do contrato: a da linha mais o que chegou em remessas
    (o item que veio todo numa remessa tem 0 na linha do contrato e não pode aparecer como "0 ×")."""
    if not ids:
        return {}
    por_contrato = {}
    for r in conn.execute(
        f"""SELECT li.locacao_id, {NOME_DO_ITEM} AS nome,
                   li.quantidade + COALESCE((SELECT SUM(rm.quantidade) FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
                                             WHERE rm.locacao_item_id = li.id AND r.tipo = 'remessa'), 0) AS quantidade
            FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id WHERE li.locacao_id IN ({','.join('?' * len(ids))}) ORDER BY li.id""", ids).fetchall():
        por_contrato.setdefault(r["locacao_id"], []).append(f"{r['quantidade']} × {r['nome']}")
    return {i: _cortar(", ".join(itens), LIMITE_DO_RESUMO_DOS_ITENS) for i, itens in por_contrato.items()}


def _formas_da_data(valor):
    """A data como a pessoa pode digitar na busca: 01/09/2026, 2026-09-01 e, havendo hora, 08:00."""
    if not valor:
        return ""
    texto = str(valor)
    return f"{fmt_data(texto[:10])} {texto[:10]}" + (f" {texto[11:16]}" if len(texto) > 10 else "")


def _formas_do_valor(valor):
    """O valor como se digita na busca: 1.377,50, 1377,50 e 1377.50."""
    if valor is None:
        return ""
    return f"{fmt_moeda(valor)} {valor:.2f}".replace("R$ ", "") + f" {valor:.2f}".replace(".", ",")


def _digitos_do_cep(endereco):
    """O CEP do endereço da obra só com números ("CEP: 13.020-000" vira "13020000"), para achar o CEP digitado sem ponto e traço; vazio se o endereço não tem CEP."""
    achado = re.search(r"CEP:?\s*([\d.\-]+)", endereco or "")
    return re.sub(r"\D", "", achado.group(1)) if achado else ""


def _texto_da_busca(*partes):
    """O que a busca da tela procura num contrato ou relatório antigo: tudo o que a linha mostra (e as datas e os valores em mais de uma forma), sem acento nem maiúscula. A tela filtra no
    navegador, sem ir ao servidor a cada letra."""
    return " ".join(sem_acento(" ".join(str(p) for p in partes if p)).split())


def _cortar(texto, limite):
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip(", ") + "…"


def _linhas_do_cliente(conn, cliente_id, inicio="", fim=""):
    filtros, params = ["l.cliente_id = ?"], [cliente_id]
    if inicio:
        filtros.append(f"{DATA_DO_CONTRATO} >= ?")
        params.append(inicio)
    if fim:
        filtros.append(f"{DATA_DO_CONTRATO} <= ?")
        params.append(fim)
    return conn.execute(
        f"""SELECT l.*, {DATA_DO_CONTRATO} AS data_ref, ({status_efetivo_sql('l')}) AS situacao_efetiva FROM locacoes l
            WHERE {' AND '.join(filtros)} ORDER BY data_ref DESC, l.id DESC""", params).fetchall()


def _e_relatorio_antigo(linha):
    return linha["origem"] == "migrado" and linha["tipo_documento"] == "relatorio"


def documentos_do_cliente(conn, cliente_id, inicio="", fim=""):
    """O que a tela de escolha mostra de um cliente: {"cliente", "contratos", "relatorios_antigos", "total", "cortado"}. Cada contrato traz seu número, datas, situação, resumo dos itens, o valor
    (só os do sistema) e a lista de relatórios dele; mais novos primeiro. Passando de LIMITE_DE_CONTRATOS, `cortado` diz quantos ficaram de fora (a pessoa estreita pelo período)."""
    cliente = conn.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,)).fetchone()
    if cliente is None:
        return None
    linhas = _linhas_do_cliente(conn, cliente_id, inicio, fim)
    contratos = [l for l in linhas if not _e_relatorio_antigo(l)]
    antigos = [l for l in linhas if _e_relatorio_antigo(l)]
    cortado = max(len(contratos) - LIMITE_DE_CONTRATOS, 0) + max(len(antigos) - LIMITE_DE_CONTRATOS, 0)
    contratos, antigos = contratos[:LIMITE_DE_CONTRATOS], antigos[:LIMITE_DE_CONTRATOS]
    itens = _resumo_dos_itens(conn, [l["id"] for l in contratos + antigos])
    valores = valores_de_exibicao(conn, contratos)
    ids = [l["id"] for l in contratos]
    relatorios = {}
    if ids:
        for r in conn.execute(f"SELECT id, locacao_id, tipo, numero, data_hora_devolucao FROM relatorios_devolucao WHERE locacao_id IN ({','.join('?' * len(ids))}) "
                              "ORDER BY data_hora_devolucao, id", ids).fetchall():
            relatorios.setdefault(r["locacao_id"], []).append(dict(r, tipo_label=TIPOS_RELATORIO.get(r["tipo"], r["tipo"])))
    return {
        "cliente": dict(cliente), "total": len(linhas), "cortado": cortado,
        "contratos": [_linha_de_contrato(l, itens, valores, relatorios) for l in contratos],
        "relatorios_antigos": [_linha_de_antigo(l, itens) for l in antigos],
    }


def _linha_de_antigo(l, itens):
    numero = numero_do_contrato(l)
    return {"id": l["id"], "numero": numero, "data": l["data_ref"], "itens": itens.get(l["id"], ""),
            "busca": _texto_da_busca(numero, _formas_da_data(l["data_ref"]), itens.get(l["id"], ""), "antigo relatorio")}


def _linha_de_contrato(l, itens, valores, relatorios):
    numero, obra, situacao = numero_do_contrato(l), l["endereco_evento"] or "", STATUS_LABELS.get(l["situacao_efetiva"], (l["situacao_efetiva"],))[0]
    valor = valores.get(l["id"]) if l["origem"] == "sistema" else None
    lista = relatorios.get(l["id"], [])
    busca = _texto_da_busca(numero, _formas_da_data(l["data_ref"]), "prazo " + _formas_da_data(l["data_devolucao_prevista"]) if l["data_devolucao_prevista"] else "", situacao,
                            FINANCEIRO_LABELS.get(l["status_financeiro"], ""), "sem valor" if valor is None else _formas_do_valor(valor), obra, _digitos_do_cep(obra), itens.get(l["id"], ""),
                            "antigo" if l["origem"] != "sistema" else "", *(f"{r['numero']} {r['tipo_label']} {_formas_da_data(r['data_hora_devolucao'])}" for r in lista))
    return {"id": l["id"], "numero": numero, "data": l["data_ref"], "previsto": l["data_devolucao_prevista"], "obra": obra, "situacao": situacao, "antigo": l["origem"] != "sistema",
            "itens": itens.get(l["id"], ""), "valor": valor, "relatorios": lista, "busca": busca}


# ------------------------------------------------------------------------------------------------------------------------ reunir os dados
def _ids(valores):
    """Os números da lista da tela, sem repetir e sem o que não é número."""
    saida = {}                             # guarda a ordem e acha o repetido na hora (numa lista, milhares de números viravam segundos)
    for v in valores or []:
        try:
            saida[int(v)] = None
        except (TypeError, ValueError):
            continue
    return list(saida)


def montar_resumo(conn, cliente_id, contratos, relatorios=(), antigos=(), agora=None):
    """Confere a escolha e reúne tudo o que o documento diz. `contratos`, `relatorios` e `antigos` são listas de números vindos da tela: só valem os que são DESTE cliente (um número de outro
    cliente, ou de um relatório de contrato que não foi marcado, é ignorado). Recusa (EscolhaInvalida) cliente inexistente, nada marcado e mais contratos que o limite.
    `agora` é o momento da geração (o valor "se devolvido hoje" dos contratos em atraso); sem ele, vale a hora de agora."""
    agora = agora or datetime.now()
    cliente = conn.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,)).fetchone()
    if cliente is None:
        raise EscolhaInvalida("Cliente não encontrado. Escolha o cliente de novo.")
    contratos, relatorios, antigos = _ids(contratos), set(_ids(relatorios)), _ids(antigos)
    if not contratos and not antigos:
        raise EscolhaInvalida("Marque pelo menos um contrato ou um relatório antigo para o resumo.")
    if len(contratos) > LIMITE_DE_CONTRATOS or len(antigos) > LIMITE_DE_CONTRATOS:
        raise EscolhaInvalida(f"Marque no máximo {LIMITE_DE_CONTRATOS} contratos por documento (use o período para dividir).")
    linhas = {l["id"]: l for l in _linhas_do_cliente(conn, cliente_id)}
    escolhidos = sorted((linhas[i] for i in contratos if i in linhas and not _e_relatorio_antigo(linhas[i])), key=lambda l: (l["data_ref"] or "", l["id"]))
    soltos = sorted((linhas[i] for i in antigos if i in linhas and _e_relatorio_antigo(linhas[i])), key=lambda l: (l["data_ref"] or "", l["id"]))
    if not escolhidos and not soltos:
        raise EscolhaInvalida("Nenhum dos itens marcados é deste cliente. Escolha de novo.")
    blocos = [_dados_do_contrato(conn, l, relatorios, agora) for l in escolhidos]
    return {"cliente": dict(cliente), "telefones": [t["texto"] for t in telefones_do_cliente(conn, cliente_id)], "contratos": blocos,
            "antigos": [_dados_do_antigo(conn, l) for l in soltos], "equipamentos": _soma_dos_equipamentos(blocos), "n_relatorios": sum(len(b["relatorios"]) for b in blocos) + len(soltos),
            "periodo": _periodo(escolhidos + soltos)}


def _intervalo(de, ate):
    """"01/09/2026 a 16/09/2026"; um dia só (ou só uma das pontas) mostra a data uma vez."""
    de, ate = fmt_data(de), fmt_data(ate)
    return de if de == ate else f"{de} a {ate}"


def _periodo(linhas):
    """(primeira data, última data) dos contratos e relatórios escolhidos; a última é a da devolução (ou o prazo, se ainda não voltou)."""
    datas = [l["data_ref"] for l in linhas if l["data_ref"]]
    fins = [f for f in ((l["data_devolucao_real"] or l["data_devolucao_prevista"] or l["data_ref"] or "")[:10] for l in linhas) if f]
    return (min(datas) if datas else None, max(fins) if fins else None)


def _texto_do_preco(item):
    """O preço do item no contrato, como foi combinado: "R$ 340,00 por quinzena" (pacote), "R$ 1,00 por peça/dia" (taxa por peça e por dia), "cortesia" (não é cobrado) ou nada, no item que
    veio numa remessa e só ganha valor na devolução."""
    if item_em_cortesia(item["precos_json"]):
        return "cortesia"
    unitario = item["valor_unitario"]
    if not unitario:
        return None
    try:
        tipo = (json.loads(item["precos_json"]) or {}).get("tipo_precificacao") if item["precos_json"] else None
    except ValueError:
        tipo = None
    if tipo == "por_peca_dia":
        return f"{fmt_moeda(unitario)} por peça/dia"
    periodo = _NOME_PERIODO.get(item["periodo"])
    return f"{fmt_moeda(unitario)} por {periodo[0]}" if periodo else fmt_moeda(unitario)


def _itens_do_contrato(conn, l, cobranca=None):
    """Os itens como a ficha do contrato mostra: nome, quantidade contratada (já com o que veio em remessas) e valor (já com a parte cobrada das remessas devolvidas). `origem` diz o que o item é
    além de um item assinado: "remessa" (veio numa remessa e só é cobrado na devolução) ou "troca" (entrou no lugar de outro e não tem valor próprio); `bruto` é o valor do item sem as remessas."""
    linhas = [dict(r) for r in conn.execute(
        f"""SELECT li.*, {NOME_DO_ITEM} AS nome FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
            WHERE li.locacao_id = ? ORDER BY li.id""", (l["id"],)).fetchall()]
    if l["origem"] != "sistema":
        return [{"nome": it["nome"], "quantidade": it["quantidade"], "periodo": None, "preco": None, "valor": None, "bruto": 0, "origem": None, "controle": it["numero_controle"]} for it in linhas]
    saldo = {s["item_id"]: s for s in calcular_saldo_locacao(conn, l["id"])[0]}
    remessa = (cobranca or calcular_valores_devolucoes(conn, l["id"]))["remessa_por_item"]
    return [{"nome": it["nome"], "quantidade": saldo[it["id"]]["contratado"] if it["id"] in saldo else it["quantidade"],
             "periodo": (_NOME_PERIODO[it["periodo"]][0] if it["periodo"] in _NOME_PERIODO else None), "preco": _texto_do_preco(it), "controle": it["numero_controle"],
             "bruto": it["valor_calculado"] or 0, "origem": "troca" if it["troca_relatorio_id"] else ("remessa" if not it["quantidade"] else None),
             "valor": reais(centavos(it["valor_calculado"] or 0) + centavos(remessa.get(it["id"], 0)))} for it in linhas]


def _composicao_do_contrato(l, itens, renovacoes, remessas_cobradas):
    """A conta do contrato como a ficha mostra, linha a linha: itens, desconto (−), acréscimo, frete, acessórios, renovações e remessas já cobradas (+), até o valor combinado
    (locacoes.valor_total). `remessas_cobradas` = [(número do relatório, valor)] só das que já foram cobradas. Devolve ([(texto, valor com sinal)], valor combinado)."""
    linhas = [("Itens do contrato", _moeda(somar(it["bruto"] for it in itens)))]
    for rotulo, valor, sinal in (("Desconto", l["desconto"], "− "), ("Acréscimo", l["acrescimo"], "+ "), ("Frete", l["frete"], "+ "), ("Acessórios", l["acessorios"], "+ ")):
        if valor:
            linhas.append((rotulo, sinal + _moeda(valor)))
    for r in renovacoes:
        nome = _NOME_PERIODO.get(r["periodo"], (r["periodo"], r["periodo"]))
        linhas.append((f"Renovação por {plural(r['vezes'], nome[0], nome[1])}, até {fmt_data(r['data_nova'])}", "+ " + _moeda(r["valor"])))
    for numero, valor in remessas_cobradas:
        linhas.append((f"Remessa {numero}, cobrada na devolução", "+ " + _moeda(valor)))
    return linhas, _moeda(l["valor_total"])


def _detalhes_do_relatorio(h):
    """As linhas que explicam o relatório além dos itens: troca (motivo e patrimônios que saíram e entraram) e assistência técnica (causa, serviço, peças e resultado)."""
    r = h["relatorio"]
    linhas = []
    if r["tipo"] in ("troca_parcial", "troca_total"):
        for m in h["movimentacoes"]:
            if m["motivo"]:
                linhas.append(f"Motivo: {m['motivo']}")
            if m["patrimonio_retirado"] or m["patrimonio_novo"]:
                linhas.append(f"Patrimônio: {m['patrimonio_retirado'] or '—'} → {m['patrimonio_novo'] or '—'}")
    if r["tipo"] == "assistencia_tecnica":
        for rotulo, campo in (("Causa provável", "causa_provavel"), ("Serviço realizado", "servico_realizado"), ("Peças utilizadas", "pecas_utilizadas"), ("Resultado", "resultado")):
            if r[campo]:
                linhas.append(f"{rotulo}: {r[campo]}")
    return linhas


def _valor_se_devolvido_hoje(conn, l, agora, pago):
    """Contrato com o prazo vencido e equipamento ainda com o cliente: quanto ele valeria se TODO o equipamento que falta voltasse agora. O valor combinado fica abaixo do real, porque a
    devolução é cobrada pelos dias de verdade; é a mesma conta da prévia do relatório de devolução (uma devolução total de hoje) somada ao que os relatórios já cobraram. Devolve
    {"valor", "pendente"}, ou None quando o contrato está no prazo, não tem equipamento fora ou a conta não se faz. O valor pode ficar ABAIXO do combinado: o equipamento
    trocado não está mais com o cliente, então a devolução de hoje não o cobra, e o contrato o conta inteiro."""
    agora_texto = agora.strftime("%Y-%m-%d %H:%M")
    if l["situacao_efetiva"] not in ("pendente", "devolvido_parcial") or not l["data_devolucao_prevista"] or l["data_devolucao_prevista"] >= agora_texto:
        return None
    saldo = calcular_saldo_locacao(conn, l["id"])[0]
    movimentos = [{"item_id": s["item_id"], "quantidade": s["em_posse"], "periodo": None} for s in saldo if s["em_posse"] > 0]
    if not movimentos:
        return None
    resultado = calcular_valores_devolucoes(conn, l["id"], extra={"tipo": "devolucao_total", "data_hora": agora_texto, "movimentos": movimentos})
    valores = [resultado["por_movimento"].get(("extra", i)) for i in range(len(movimentos))]
    if any(v is None for v in valores):
        return None
    valor = reais(centavos(valor_realizado_do_contrato(conn, l["id"])) + centavos(somar(valores)))
    return {"valor": valor, "pendente": reais(max(centavos(valor) - centavos(pago or 0), 0))}


def _dados_do_contrato(conn, l, relatorios_marcados, agora):
    from app.routers.locacoes import _historico_do_contrato          # a mesma conta dos relatórios que a ficha do contrato usa (fica no módulo da ficha)
    sistema = l["origem"] == "sistema"
    financeiro = calcular_financeiro_locacao(conn, l["id"]) if sistema else None
    cobranca = calcular_valores_devolucoes(conn, l["id"]) if sistema else None
    todos = conn.execute("SELECT * FROM relatorios_devolucao WHERE locacao_id = ? ORDER BY criado_em, id", (l["id"],)).fetchall() if sistema else []
    historico = [h for h in _historico_do_contrato(conn, l, todos) if h["relatorio"]["id"] in relatorios_marcados] if todos else []
    historico.sort(key=lambda h: (h["relatorio"]["data_hora_devolucao"] or "", h["relatorio"]["id"]))
    acessorios = [dict(a) for a in acessorios_do_contrato(conn, l["id"])] if sistema and l["acessorios"] else []
    renovacoes = [dict(r) for r in conn.execute("SELECT * FROM locacao_renovacoes WHERE locacao_id = ? ORDER BY id", (l["id"],)).fetchall()] if sistema else []
    itens = _itens_do_contrato(conn, l, cobranca)
    numeros = {r["id"]: r["numero"] for r in todos}
    cobradas = [(numeros[rid], v) for rid, v in (cobranca["remessa_por_relatorio"].items() if cobranca else []) if v and rid in numeros]
    nao_devolvido = (cobranca["nao_devolvido"] if cobranca and l["situacao_efetiva"] == "nao_devolvido" else None) or {}
    return {
        "id": l["id"], "numero": numero_do_contrato(l), "sistema": sistema, "inicio": l["data_hora_inicio"] or l["data_evento"], "previsto": l["data_devolucao_prevista"],
        "devolvido": l["data_devolucao_real"], "obra": l["endereco_evento"] or "", "entrega": rotulo_do_modo_de_entrega(l["entrega"]),
        "situacao": STATUS_LABELS.get(l["situacao_efetiva"], (l["situacao_efetiva"],))[0], "situacao_chave": l["situacao_efetiva"], "pagamento": FINANCEIRO_LABELS.get(l["status_financeiro"], ""),
        "pagamento_chave": l["status_financeiro"],
        "itens": itens, "acessorios": acessorios, "renovacoes": renovacoes, "composicao": _composicao_do_contrato(l, itens, renovacoes, cobradas) if sistema else None,
        "valor": valor_exibicao_locacao(conn, l) if sistema else None, "valor_assinado": l["valor_total"] if sistema else None, "pago": financeiro["valor_pago"] if financeiro else None,
        "pendente": financeiro["valor_em_aberto"] if financeiro else None, "devolvido_ao_cliente": financeiro["devolvido_ao_cliente"] if financeiro else 0,
        "pago_a_mais": financeiro["pago_a_mais"] if financeiro else 0, "nao_devolvido": nao_devolvido.get("total") or None, "nao_devolvido_com_extras": bool(nao_devolvido.get("extras")),
        "relatorios": [_dados_do_relatorio(h, acessorios) for h in historico], "relatorios_fora": max(len(todos) - len(historico), 0),
        "se_devolvido_hoje": _valor_se_devolvido_hoje(conn, l, agora, financeiro["valor_pago"]) if financeiro else None,
    }


def _dados_do_relatorio(h, acessorios=()):
    """Um relatório para o documento: os itens (e os acessórios que a remessa entregou), o que explica o relatório (troca, assistência), o valor cobrado e se ele foi combinado à mão."""
    r = h["relatorio"]
    itens = []
    for m in h["movimentacoes"]:
        texto = f"{m['quantidade']} × {m['equipamento_nome'] or m['descricao_original'] or ITEM_SEM_NOME}"
        itens.append(texto + (f" (substituído por {m['quantidade_substituta']} × {m['substituto_nome']})" if m["substituto_nome"] else ""))
    itens += [f"{a['quantidade']} × {a['descricao']} (acessório)" for a in acessorios if a["relatorio_id"] == r["id"]]
    valor = h["valor"] if h["valor"] else (0.0 if h["valor_zero"] else None)
    return {"numero": r["numero"], "tipo": h["tipo_label"], "tipo_chave": r["tipo"], "data": r["data_hora_devolucao"], "itens": itens, "detalhes": _detalhes_do_relatorio(h), "valor": valor,
            "manual": r["valor_manual"] is not None and r["tipo"] != "remessa", "cortesia": h["valor_zero"] == "cortesia", "pago": r["valor_pago"] or 0,
            "situacao_do_pagamento": h["status_pagamento"][0] if h["status_pagamento"] else ""}


def _dados_do_antigo(conn, l):
    itens = [(it["nome"], it["quantidade"]) for it in conn.execute(
        f"""SELECT {NOME_DO_ITEM} AS nome, li.quantidade FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
            WHERE li.locacao_id = ? ORDER BY li.id""", (l["id"],)).fetchall()]
    return {"numero": numero_do_contrato(l), "data": l["data_ref"], "obra": l["endereco_evento"] or "", "itens": itens, "pagamento": FINANCEIRO_LABELS.get(l["status_financeiro"], ""),
            "pagamento_chave": l["status_financeiro"]}


def _soma_dos_equipamentos(blocos):
    """{equipamento: (quantidade total, em quantos contratos)} somando os itens dos contratos marcados (os relatórios antigos não entram: não são equipamento novo, são uma devolução)."""
    soma = {}
    for b in blocos:
        for it in b["itens"]:
            quantidade, contratos = soma.get(it["nome"], (0, set()))
            soma[it["nome"]] = (quantidade + (it["quantidade"] or 0), contratos | {b["id"]})
    return sorted(((nome, q, len(c)) for nome, (q, c) in soma.items()), key=lambda x: (-x[1], x[0]))


# ------------------------------------------------------------------------------------------------------------------------ o documento do Word
def _moeda(v):
    return fmt_moeda(v) if v is not None else "—"


def _descricao_dos_itens(itens):
    return _cortar(", ".join(f"{it['quantidade']} × {it['nome']}" for it in itens) or "sem itens registrados", LIMITE_DA_DESCRICAO)


def _quando(valor):
    """Data (só dia) ou data e hora, como a pessoa lê; vazio quando não há."""
    if not valor:
        return ""
    return fmt_data(valor) if len(str(valor)) <= 10 else fmt_data_hora(valor)


def _tabela_de_fatos(doc, pares):
    """Os fatos "rótulo / valor" de um bloco, dois por linha; o que está em branco fica de fora e o valor comprido (endereço, obra) ganha a linha inteira."""
    cinza = lambda rotulo: T(rotulo, cor="595959")
    linhas, espera = [], None
    for rotulo, valor in [(r, v) for r, v in pares if v]:
        if len(str(valor)) > LIMITE_DO_VALOR_CURTO:
            if espera:
                linhas.append([cinza(espera[0]), espera[1], Celula("", ocupa=2)])
                espera = None
            linhas.append([cinza(rotulo), Celula(valor, ocupa=3)])
        elif espera:
            linhas.append([cinza(espera[0]), espera[1], cinza(rotulo), valor])
            espera = None
        else:
            espera = (rotulo, valor)
    if espera:
        linhas.append([cinza(espera[0]), espera[1], Celula("", ocupa=2)])
    if linhas:
        doc.tabela([("", 13, "left"), ("", 37, "left"), ("", 13, "left"), ("", 37, "left")], linhas, com_cabecalho=False, bordas=False, manter_com_proximo=True)


def referencia_do_resumo(cliente_id, agora):
    """O número de referência do documento (RL-1669-202611021430): o cliente e o minuto em que foi gerado. Vai no documento e no registro da Atividade, para achar de volta quando o cliente ligar."""
    return f"RL-{cliente_id}-{agora.strftime('%Y%m%d%H%M')}"


def _em_atraso(b, agora):
    """O contrato do sistema com o prazo vencido e equipamento ainda com o cliente ("Pendente de devolução", "Não devolvido" ou devolvido parcial): a mesma regra do relatório Devoluções
    vencidas. O "Não devolvido" de prazo ainda por vir não está em atraso."""
    return b.get("situacao_chave") in ("pendente", "nao_devolvido", "devolvido_parcial") and bool(b["previsto"]) and b["previsto"] < agora.strftime("%Y-%m-%d %H:%M")


def _totais(resumo, agora):
    """As contas do documento, feitas UMA vez: o quadro "Em números" e a soma final usam as mesmas. Só contrato do sistema tem valor. `pendente_hoje` é o pendente se o equipamento em atraso
    voltasse agora (o dos demais contratos não muda); `antigos_pendentes` e `relatorios_antigos_pendentes` contam os registros da planilha com pagamento por fazer (sem valor)."""
    sistema = [b for b in resumo["contratos"] if b["sistema"]]
    antigos = [b for b in resumo["contratos"] if not b["sistema"]]
    return {"sistema": sistema, "antigos": antigos, "valor": somar(b["valor"] for b in sistema), "pago": somar(b["pago"] for b in sistema), "pendente": somar(b["pendente"] for b in sistema),
            "pendente_hoje": somar((b.get("se_devolvido_hoje") or {}).get("pendente", b["pendente"]) for b in sistema), "em_atraso": sum(1 for b in sistema if _em_atraso(b, agora)),
            "antigos_pendentes": sum(1 for b in antigos if b.get("pagamento_chave") in PAGAMENTOS_EM_ABERTO),
            "relatorios_antigos_pendentes": sum(1 for a in resumo["antigos"] if a.get("pagamento_chave") in PAGAMENTOS_EM_ABERTO)}


def _diferenca_do_atraso(a_mais):
    """O que a diferença entre o valor de hoje e o combinado quer dizer, entre parênteses: a mais (pelos dias de atraso) ou a menos."""
    if a_mais > 0:
        return f" ({_moeda(a_mais)} a mais que o combinado, pelos dias de atraso)"
    if a_mais < 0:
        return f" ({_moeda(-a_mais)} a menos que o combinado)"
    return ""


def _quadro_em_numeros(doc, resumo, totais):
    """O resultado na primeira página: quantos contratos, em que período, o que está em atraso e, com contrato do sistema, o valor, o pago e o pendente. Os registros antigos com pagamento por
    fazer (sem valor) ganham uma faixa própria; e, havendo contrato em atraso, uma nota diz quanto o pendente seria com o equipamento devolvido hoje."""
    de, ate = resumo["periodo"]
    periodo = _intervalo(de, ate) if de or ate else "—"
    conteudo = plural(len(resumo["contratos"]), "contrato", "contratos") + (f" e {plural(resumo['n_relatorios'], 'relatório', 'relatórios')}" if resumo["n_relatorios"] else "")
    if totais["sistema"]:
        terceiro = ("Devolução em atraso", plural(totais["em_atraso"], "contrato", "contratos") if totais["em_atraso"] else "Nenhuma")
    else:
        terceiro = ("Valores", "Sem valor registrado")
    caixas = [[("Contratos", conteudo), ("Período", periodo), terceiro]]
    if totais["sistema"]:
        caixas.append([("Valor dos contratos", _moeda(totais["valor"])), ("Pago", _moeda(totais["pago"])), ("Pendente", _moeda(totais["pendente"]))])
    linhas = [[Celula([T(rotulo, tamanho=15, cor="595959"), T("\n" + valor, negrito=True, tamanho=24)], fundo=FUNDO_DA_FAIXA) for rotulo, valor in linha] for linha in caixas]
    contratos_antigos, relatorios_antigos = totais["antigos_pendentes"], totais["relatorios_antigos_pendentes"]
    if contratos_antigos or relatorios_antigos:
        partes = [plural(n, um, varios) for n, um, varios in ((contratos_antigos, "contrato", "contratos"), (relatorios_antigos, "relatório", "relatórios")) if n]
        linhas.append([Celula([T("Pagamento pendente nos registros antigos", tamanho=15, cor="595959"), T("\n" + " e ".join(partes) + " (sem valor registrado)", negrito=True, tamanho=24)],
                              fundo=FUNDO_DA_FAIXA, ocupa=3)])
    doc.titulo("Em números", 3)
    doc.tabela([("", 1), ("", 1), ("", 1)], linhas, com_cabecalho=False, bordas=False)
    a_mais = reais(centavos(totais["pendente_hoje"]) - centavos(totais["pendente"]))
    if a_mais:
        doc.paragrafo(f"Com o equipamento em atraso devolvido hoje, o pendente seria {_moeda(totais['pendente_hoje'])}{_diferenca_do_atraso(a_mais)}.", tamanho=17, cor="595959")


def _telefones(lista):
    """Os primeiros telefones do cliente (LIMITE_DE_TELEFONES) e, se há mais, "(+N)"."""
    return ", ".join(lista[:LIMITE_DE_TELEFONES]) + (f" (+{len(lista) - LIMITE_DE_TELEFONES})" if len(lista) > LIMITE_DE_TELEFONES else "")


def _bloco_do_cliente(doc, resumo, empresa, agora):
    c = resumo["cliente"]
    endereco = ", ".join(p for p in (c["endereco"], " - ".join(p for p in (c["cidade"], c["uf"]) if p), c["cep"]) if p)
    doc.titulo("Resumo de Locação", 0)
    if empresa:
        doc.paragrafo(" · ".join(p for p in (empresa["nome"], f"CNPJ {empresa['cnpj']}" if empresa["cnpj"] else "", empresa["endereco"], empresa["telefone"]) if p), tamanho=17, cor="595959", depois=160)
    _tabela_de_fatos(doc, [("Cliente", c["nome"]), ("CPF/CNPJ", c["cpf_cnpj"] or ""), ("Endereço", endereco), ("Telefone", _telefones(resumo["telefones"])),
                           ("Posição em", agora.strftime("%d/%m/%Y às %H:%M")), ("Referência", referencia_do_resumo(c["id"], agora))])


def _historico_anterior(doc, totais, antigos):
    """Os contratos e relatórios anteriores ao sistema (sem valor, sem relatórios do sistema) numa tabela só, uma linha cada, em vez de um bloco inteiro por contrato. O pagamento por fazer
    (pendente, parcial, não recebido) sai em negrito: é o que mais importa ali e não tem valor para mostrar."""
    doc.titulo("Histórico anterior ao sistema", 1)
    aviso = "Registros anteriores ao sistema atual: constam apenas as datas e os equipamentos."
    if totais["antigos_pendentes"] or totais["relatorios_antigos_pendentes"]:
        aviso += " Pagamento em negrito: pendente, parcial ou não recebido."
    doc.paragrafo(aviso, tamanho=17, cor="595959", manter_com_proximo=True)

    def pagamento(item):
        texto = item["pagamento"] or "—"
        return T(texto, negrito=True) if item.get("pagamento_chave") in PAGAMENTOS_EM_ABERTO else texto
    if totais["antigos"]:
        linhas = []
        for b in totais["antigos"]:
            descricao = [_descricao_dos_itens(b["itens"])] + ([T("\nObra: " + b["obra"], tamanho=15, cor="595959")] if b["obra"] else [])
            linhas.append([b["numero"], _quando(b["inicio"]) or "—", descricao, pagamento(b)])
        doc.tabela([("Contrato", 17, "left"), ("Data", 13, "left"), ("Equipamentos", 54, "left"), ("Pagamento", 16, "left")], linhas)
    if antigos:
        doc.titulo("Relatórios antigos", 3)
        doc.tabela([("Relatório", 22, "left"), ("Data", 13, "left"), ("Equipamentos", 51, "left"), ("Pagamento", 14, "left")],
                   [[a["numero"], fmt_data(a["data"]), _cortar(", ".join(f"{q} × {n}" for n, q in a["itens"]) or "sem itens registrados", LIMITE_DA_DESCRICAO), pagamento(a)] for a in antigos])


def _nome_com_controle(it):
    return [it["nome"]] + ([T(f"  (controle {it['controle']})", tamanho=15, cor="595959")] if it.get("controle") else [])


def _tabela_dos_itens(doc, b):
    colunas = [("Equipamento", 30, "left"), ("Qtd.", 8, "right"), ("Período", 12, "left"), ("Preço", 28, "left"), ("Valor contratado", 22, "right")]
    linhas = [[_nome_com_controle(it), str(it["quantidade"]), it["periodo"] or "—", it["preco"] or "—", _valor_do_item(it)] for it in b["itens"]]
    if linhas:
        doc.tabela(colunas, linhas, manter_com_proximo=True)
    else:
        doc.paragrafo("Nenhum item registrado neste contrato.", cor="595959")
    if b["acessorios"]:
        doc.tabela([("Acessório (preço único)", 46, "left"), ("Qtd.", 9, "right"), ("Preço", 17, "right"), ("Valor", 16, "right")],
                   [[a["descricao"] + (f" (remessa {a['relatorio_numero']})" if a["relatorio_numero"] else ""), str(a["quantidade"]), _moeda(a["valor_unitario"]), _moeda(a["valor_total"])]
                    for a in b["acessorios"]], manter_com_proximo=True)


def _valor_do_item(it):
    """O valor do item: o de remessa que ainda não voltou diz "na devolução" (é lá que ele é cobrado) e o que entrou numa troca não tem valor próprio."""
    if it["origem"] == "troca":
        return "—"
    if it["origem"] == "remessa" and not it["valor"]:
        return "na devolução"
    return _moeda(it["valor"])


def _valores_do_contrato(doc, b):
    linhas, combinado = b["composicao"]
    if len(linhas) > 1:
        doc.tabela([("", 72, "left"), ("", 28, "right")], [[T(texto, cor="595959"), valor] for texto, valor in linhas], total=["Valor combinado", combinado], com_cabecalho=False, bordas=False,
                   tamanho=17, manter_com_proximo=True)
    if b["valor_assinado"] is not None and abs(b["valor"] - b["valor_assinado"]) > 0.004:
        doc.paragrafo(f"Valor cobrado pelos dias em que o equipamento ficou com o cliente (o contrato foi assinado por {_moeda(b['valor_assinado'])}).", tamanho=18, cor="595959", depois=40,
                      manter_com_proximo=True)
    if b["nao_devolvido"]:
        extras = " (com o frete, acréscimo, desconto e acessórios do contrato)" if b["nao_devolvido_com_extras"] else ""
        doc.paragrafo(f"Equipamento não devolvido: cobrado pelos dias até a marcação do contrato, {_moeda(b['nao_devolvido'])} no total{extras}.", tamanho=18, cor="595959", depois=40,
                      manter_com_proximo=True)
    doc.tabela([("Valor do contrato", 1, "right"), ("Pago", 1, "right"), ("Pendente", 1, "right")], [[_moeda(b["valor"]), _moeda(b["pago"]), _moeda(b["pendente"])]])
    hoje = b.get("se_devolvido_hoje")
    if hoje:
        a_mais = reais(centavos(hoje["valor"]) - centavos(b["valor"]))
        doc.paragrafo([T("Se o equipamento voltar hoje: ", negrito=True), T(f"valor {_moeda(hoje['valor'])}; pendente {_moeda(hoje['pendente'])}"
                                                                            + _diferenca_do_atraso(a_mais), negrito=True)], tamanho=18, depois=40)
    if b["devolvido_ao_cliente"]:
        doc.paragrafo(f"Dinheiro devolvido ao cliente: {_moeda(b['devolvido_ao_cliente'])} (já descontado do pago).", tamanho=17, cor="595959", depois=40)
    if b["pago_a_mais"]:
        doc.paragrafo(f"Pago a mais, a devolver ao cliente: {_moeda(b['pago_a_mais'])}.", tamanho=17, cor="595959", depois=40)


def _tabela_dos_relatorios(doc, b):
    if b["relatorios"]:
        doc.titulo("Relatórios deste contrato", 3)
        linhas = []
        for r in b["relatorios"]:
            itens = [("\n".join(r["itens"]) or "sem itens registrados")] + [T("\n" + d, tamanho=15, cor="595959") for d in r["detalhes"]]
            if r["tipo_chave"] == "remessa":
                valor = T("na devolução", cor="595959")
            elif r["cortesia"]:
                valor = "cortesia"
            else:
                valor = _moeda(r["valor"]) if r["valor"] is not None else "—"
                if r["manual"]:
                    valor = [valor, T("\nvalor combinado à mão", tamanho=15, cor="595959")]
            linhas.append([r["numero"], r["tipo"], _quando(r["data"]) or "—", itens, valor, _moeda(r["pago"]) if r["pago"] else "—"])
        doc.tabela([("Relatório", 12, "left"), ("Tipo", 18, "left"), ("Data", 16, "left"), ("Itens do relatório", 26, "left"), ("Valor cobrado", 15, "right"), ("Pago", 13, "right")], linhas)
    if b["relatorios_fora"]:
        doc.paragrafo(f"{plural(b['relatorios_fora'], 'relatório deste contrato não foi marcado', 'relatórios deste contrato não foram marcados')} para este documento; o valor do contrato inclui "
                      f"{'ele' if b['relatorios_fora'] == 1 else 'todos'}.", tamanho=17, cor="595959")


def _titulo_do_contrato(b):
    """"Contrato 0042 — Devolvido"; um número que já começa com "Contrato" não repete a palavra."""
    numero = str(b["numero"])
    return f"{numero if numero.lower().startswith('contrato') else 'Contrato ' + numero} — {b['situacao']}"


def _aviso_de_atraso(doc, b, agora):
    """O atraso em destaque, em texto (sai igual na impressão em preto e branco): "DEVOLUÇÃO EM ATRASO: 8 dias (o prazo era 25/10/2026)", ou "o prazo venceu hoje (02/11/2026 08:00)" quando
    o prazo é de hoje (como o Dashboard, que escreve "hoje"). Só contrato com prazo vencido e equipamento com o cliente."""
    if not _em_atraso(b, agora):
        return
    dias = dias_desde(b["previsto"], agora.date())
    if dias is None:
        return
    quando = f"{plural(dias, 'dia', 'dias')} (o prazo era {fmt_data(b['previsto'])})" if dias else f"o prazo venceu hoje ({_quando(b['previsto'])})"
    doc.paragrafo([T("DEVOLUÇÃO EM ATRASO: ", negrito=True, cor="9C0006"), T(quando, negrito=True)], depois=60, manter_com_proximo=True)


def _bloco_do_contrato(doc, b, agora):
    doc.titulo(_titulo_do_contrato(b), 2)
    _aviso_de_atraso(doc, b, agora)
    _tabela_de_fatos(doc, [("Início", _quando(b["inicio"])), ("Previsto", _quando(b["previsto"])), ("Devolvido", _quando(b["devolvido"])), ("Pagamento", b["pagamento"]),
                           ("Entrega", b["entrega"]), ("Obra", b["obra"])])
    _tabela_dos_itens(doc, b)
    _valores_do_contrato(doc, b)
    _tabela_dos_relatorios(doc, b)


def _periodo_do_contrato(b):
    fim = b["devolvido"] or b["previsto"]
    return _intervalo(b["inicio"], fim) if b["inicio"] and fim else fmt_data(b["inicio"])


def _soma_final(doc, resumo, totais):
    doc.titulo("Resumo geral", 1)
    sistema, antigos = totais["sistema"], totais["antigos"]
    if sistema:
        linhas = [[b["numero"], _periodo_do_contrato(b), _descricao_dos_itens(b["itens"]), _moeda(b["valor"]), _moeda(b["pago"]), _moeda(b["pendente"])] for b in sistema]
        if antigos:
            linhas.append([Celula(f"Histórico anterior ao sistema: {plural(len(antigos), 'contrato', 'contratos')}, sem valor registrado", ocupa=3), "—", "—", "—"])
        total = [Celula(f"Soma de {plural(len(sistema), 'contrato', 'contratos')}", ocupa=3), _moeda(totais["valor"]), _moeda(totais["pago"]), _moeda(totais["pendente"])]
        doc.tabela([("Contrato", 13, "left"), ("Período", 21, "left"), ("Descrição", 30, "left"), ("Valor", 12, "right"), ("Pago", 12, "right"), ("Pendente", 12, "right")], linhas, total=total)
    if antigos:
        doc.paragrafo(f"{plural(len(antigos), 'contrato anterior ao sistema não tem', 'contratos anteriores ao sistema não têm')} valor registrado e fica fora da soma em reais.", tamanho=17, cor="595959")
    if resumo["equipamentos"]:
        doc.titulo("Equipamentos somados", 3)
        doc.tabela([("Equipamento", 64, "left"), ("Quantidade", 18, "right"), ("Contratos", 18, "right")], [[n, str(q), str(c)] for n, q, c in resumo["equipamentos"]])
    if resumo["antigos"]:
        doc.paragrafo(f"Mais {plural(len(resumo['antigos']), 'relatório anterior ao sistema', 'relatórios anteriores ao sistema')} neste documento, sem valor e fora da soma.", tamanho=17, cor="595959")


def _ciencia_do_cliente(doc, resumo, empresa):
    """O fecho do documento que vai para o cliente: a frase de que ele é informativo e o campo de ciência (data e assinatura)."""
    telefone = (empresa or {}).get("telefone")
    doc.titulo("Informações importantes", 3)
    doc.paragrafo("Este resumo é informativo e não substitui os contratos e relatórios assinados. Os valores são os registrados no sistema na posição indicada no início do documento; "
                  "em caso de dúvida ou divergência, vale o que está nos contratos." + (f" Dúvidas: {telefone}." if telefone else ""), tamanho=17, cor="595959", manter_com_proximo=True)
    doc.titulo("Ciência do cliente", 3)
    doc.paragrafo("Ciente das informações deste resumo.", manter_com_proximo=True)
    doc.paragrafo("Data: ____ / ____ / ________", antes=240, manter_com_proximo=True)
    doc.paragrafo("_" * 54, antes=520, depois=0, manter_com_proximo=True)
    doc.paragrafo(f"{resumo['cliente']['nome']}: nome e assinatura", tamanho=17, cor="595959")


def documento_do_resumo(resumo, empresa=None, usuario="", agora=None, para_o_cliente=False):
    """O Word pronto (em bytes); ver construir_documento."""
    return construir_documento(resumo, empresa, usuario, agora, para_o_cliente).para_bytes()


def construir_documento(resumo, empresa=None, usuario="", agora=None, para_o_cliente=False):
    """O documento montado (um `Documento`, de onde saem o Word, o PDF e a prévia em HTML, sempre iguais): o cliente e o quadro "Em números" na primeira página, o histórico antigo numa tabela, cada
    contrato do sistema com os relatórios marcados e a soma final. `empresa` é o dicionário de Configurações (ou None); `agora` é o momento da geração (a "posição" dos valores e o número de
    referência); `para_o_cliente` acrescenta no fim a frase informativa e o campo de ciência do cliente."""
    agora = agora or datetime.now()
    cliente = resumo["cliente"]["nome"]
    totais = _totais(resumo, agora)
    doc = Documento(f"Resumo de Locação — {cliente}", autor=usuario, cabecalho_esquerda=(empresa or {}).get("nome") or "Sistema de Locação",
                    cabecalho_direita=f"Resumo de Locação — {_cortar(cliente, LIMITE_DO_NOME_NO_CABECALHO)}", rodape_esquerda=f"Emitido em {agora.strftime('%d/%m/%Y às %H:%M')}" + (f" por {usuario}" if usuario else ""), agora=agora)
    _bloco_do_cliente(doc, resumo, empresa, agora)
    _quadro_em_numeros(doc, resumo, totais)
    if totais["antigos"] or resumo["antigos"]:
        _historico_anterior(doc, totais, resumo["antigos"])
    if totais["sistema"] and (totais["antigos"] or resumo["antigos"]):
        doc.titulo("Contratos do sistema", 1)
    for b in totais["sistema"]:
        _bloco_do_contrato(doc, b, agora)
    _soma_final(doc, resumo, totais)
    if para_o_cliente:
        _ciencia_do_cliente(doc, resumo, empresa)
    return doc
