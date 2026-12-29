"""O contrato em si: validação dos valores e das datas, pendências de revisão da migração, restrição financeira do cliente, status operacional (em posse /
devolvido), cronologia dos relatórios, saldo de equipamentos em campo, devolução total e encerramento automático.
"""

import json
import logging
from datetime import date, datetime

from app.database import lembrar
from app.dinheiro import centavos, reais
from app.validacao import TETO_FRETE_E_ACRESCIMO, TETO_VALOR
from app.utils.apresentacao import fmt_data_hora, fmt_moeda
from app.utils.guia_da_revisao import MOTIVO_ANO_DESTOA, MOTIVO_SEM_DATA, MOTIVO_SEM_NUMERO
from app.utils.cobranca import _TIPOS_CONSUMO, linhas_do_contrato


FINANCEIRO_MOTIVO_RESTRICAO = {
    "nao_recebido": "Contrato com pagamento não recebido",
}


def locacao_com_cliente(conn, locacao_id):
    """O contrato (todas as colunas) com o nome do cliente em `cliente_nome` (e a restrição dele), ou None se o contrato não existe."""
    return conn.execute(
        "SELECT l.*, c.nome AS cliente_nome, c.restricao AS cliente_restricao, c.restricao_motivo AS cliente_restricao_motivo FROM locacoes l LEFT JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?",
        (locacao_id,),
    ).fetchone()


def aplicar_restricao_por_financeiro(conn, cliente_id, status_financeiro):
    """Marca o cliente com restrição automaticamente quando uma locação dele fica
    com status financeiro 'não recebido' — inadimplência já justifica a restrição,
    sem precisar de decisão manual. Não mexe em clientes que já estão restritos
    (preserva o motivo original deles). Um cliente restrito também sai da lista de
    ativos automaticamente — restrição significa "não alugar novamente", então não
    faz sentido continuar aparecendo como cliente ativo/disponível para nova locação.
    Retorna True quando o cliente passou a ter restrição agora."""
    if not cliente_id or status_financeiro not in FINANCEIRO_MOTIVO_RESTRICAO:
        return False
    cliente = conn.execute("SELECT restricao FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if cliente and not cliente["restricao"]:
        conn.execute(
            "UPDATE clientes SET restricao=1, restricao_motivo=?, ativo=0, atualizado_em=datetime('now','localtime') WHERE id=?",
            (FINANCEIRO_MOTIVO_RESTRICAO[status_financeiro], cliente_id),
        )
        return True
    return False


DESCONTO_ALTO_PERCENTUAL = 30  # desconto a partir dessa fatia do valor dos itens pede confirmação


def validar_valores_do_contrato(subtotal, desconto, acrescimo, frete, confirmou_desconto=False, desconto_atual=None):
    """Confere desconto, acréscimo e frete de um contrato ANTES de gravar. Retorna (erro, total).

    - nenhum dos três pode ser negativo (nem inválido: "nan", "inf");
    - frete e acréscimo não passam de TETO_FRETE_E_ACRESCIMO (R$ 1 milhão): um zero a mais na digitação virava um contrato
      de quatrilhões e uma conta a receber do mesmo tamanho;
    - o total nunca fica abaixo de zero: um desconto maior que o valor dos itens é quase sempre erro de
      digitação (R$ 5.000,00 em vez de R$ 50,00), e um contrato negativo distorce o financeiro;
    - desconto de DESCONTO_ALTO_PERCENTUAL% do valor dos itens, ou mais, só passa com confirmação. Na edição,
      um desconto que não mudou (`desconto_atual`) não pede confirmação de novo."""
    import math

    desconto, acrescimo, frete = desconto or 0, acrescimo or 0, frete or 0
    if not all(math.isfinite(v) for v in (desconto, acrescimo, frete)):
        return "Desconto, acréscimo e frete precisam ser valores válidos.", None
    # antes de converter para centavos: 1e30 nem cabe na conta (a conversão dava erro 500)
    for rotulo, valor, teto in (("O desconto", desconto, TETO_VALOR), ("O acréscimo", acrescimo, TETO_FRETE_E_ACRESCIMO), ("O frete", frete, TETO_FRETE_E_ACRESCIMO)):
        if valor > teto + 1:
            informado = fmt_moeda(valor) if valor < 1e12 else "um número enorme"     # 1e30 por extenso é só uma fileira de dígitos
            return (f"{rotulo} ({informado}) passa do limite de {fmt_moeda(teto)}. "
                    "Confira se não sobrou um zero a mais."), None
    # tudo em centavos inteiros: sem erro de arredondamento nem nas comparações
    c_sub, c_desc, c_acr, c_fre = centavos(subtotal), centavos(desconto), centavos(acrescimo), centavos(frete)
    if c_desc < 0 or c_acr < 0 or c_fre < 0:
        return "Desconto, acréscimo e frete não podem ser negativos.", None
    for rotulo, c_valor, valor in (("O acréscimo", c_acr, acrescimo), ("O frete", c_fre, frete)):
        if c_valor > TETO_FRETE_E_ACRESCIMO * 100:
            return (f"{rotulo} ({fmt_moeda(valor)}) passa do limite de {fmt_moeda(TETO_FRETE_E_ACRESCIMO)}. "
                    "Confira se não sobrou um zero a mais."), None
    c_total = c_sub - c_desc + c_acr + c_fre
    if c_total < 0:
        return (
            f"O desconto ({fmt_moeda(desconto)}) é maior que o valor do contrato ({fmt_moeda(reais(c_sub + c_acr + c_fre))}) "
            f"e o total ficaria negativo ({fmt_moeda(reais(c_total))}). Confira o desconto.",
            None,
        )
    mudou = desconto_atual is None or c_desc != centavos(desconto_atual)
    if c_desc > 0 and c_sub > 0 and mudou and c_desc * 100 >= DESCONTO_ALTO_PERCENTUAL * c_sub and not confirmou_desconto:
        return (
            f"O desconto de {fmt_moeda(desconto)} é {c_desc / c_sub * 100:.0f}% do valor dos itens "
            f"({fmt_moeda(subtotal)}). Confirme que o desconto está certo para salvar.",
            None,
        )
    return None, reais(c_total)


LIMITE_QUANTIDADE_ACESSORIO = 100_000     # quantidade de um acessório numa linha do contrato (acima disso, sobrou um zero)


def acessorios_do_contrato(conn, locacao_id, relatorio_id=None):
    """Os acessórios do contrato (linhas de locacao_acessorios), na ordem em que foram lançados, cada um com o número da remessa que o entregou (`relatorio_numero`,
    vazio se veio da Calculadora). Com `relatorio_id`, só os dessa remessa."""
    return conn.execute(
        """SELECT a.id, a.equipamento_id, a.descricao, a.quantidade, a.valor_unitario, a.valor_total, a.relatorio_id, r.numero AS relatorio_numero
           FROM locacao_acessorios a LEFT JOIN relatorios_devolucao r ON r.id = a.relatorio_id
           WHERE a.locacao_id=? AND (? IS NULL OR a.relatorio_id = ?) ORDER BY a.id""",
        (locacao_id, relatorio_id, relatorio_id)).fetchall()


def acessorios_para_a_calculadora(conn, locacao_id=None):
    """O que a Calculadora oferece em "Acessórios": os acessórios do catálogo (equipamentos de preço único) que estão em uso e têm preço, mais — ao editar um contrato —
    os que já estão nele, mesmo que tenham sido inativados depois (senão a linha dele cairia em outro acessório sem ninguém perceber). Lista de dicts: id, nome, preco."""
    usados = sorted({a["equipamento_id"] for a in acessorios_do_contrato(conn, locacao_id) if a["equipamento_id"]}) if locacao_id else []
    extra = f" OR id IN ({','.join('?' * len(usados))})" if usados else ""
    return [
        {"id": r["id"], "nome": r["nome"], "preco": r["preco_venda"], "inativo": r["status"] == "inativo" or not r["ativo"]}
        for r in conn.execute(
            f"""SELECT id, nome, preco_venda, status, ativo FROM equipamentos
                WHERE tipo_negocio='venda' AND ((status != 'inativo' AND ativo=1 AND preco_venda > 0){extra}) ORDER BY nome""", usados).fetchall()
    ]


def ler_acessorios_do_formulario(conn, acessorio_id, acessorio_qtd, acessorio_linha=None, locacao_id=None, relatorio_id=None):
    """Confere, no servidor, as linhas de acessórios que o formulário da Calculadora mandou (nunca confia nos valores da tela) e calcula o valor de cada uma.

    - linha em branco (sem acessório escolhido, ou quantidade zero) é ignorada; quantidade negativa ou acima de LIMITE_QUANTIDADE_ACESSORIO RECUSA tudo, dizendo qual é;
    - o acessório tem de existir no catálogo como item de preço único; um acessório inativo só vale se já estava neste contrato;
    - o preço é o do catálogo de hoje, MENOS na linha que já estava no contrato com o mesmo acessório (`acessorio_linha` traz o id da linha gravada): essa mantém o preço
      combinado, como os itens;
    - acessório sem preço (zero) não entra: custaria R$ 0,00.

    `relatorio_id`: as linhas são as de UMA remessa (o formulário do relatório): só as gravadas por ela contam como "já estava", para manter o preço combinado.

    Retorna (mensagem de erro ou None, linhas [{equipamento_id, descricao, quantidade, valor_unitario, valor_total, relatorio_id}], total)."""
    # (chamada direta, sem formulário, o valor padrão do FastAPI não é uma lista: vale como "nenhuma linha")
    acessorio_id, acessorio_qtd, acessorio_linha = (list(v) if isinstance(v, (list, tuple)) else [] for v in (acessorio_id, acessorio_qtd, acessorio_linha))
    antigas = {a["id"]: a for a in acessorios_do_contrato(conn, locacao_id, relatorio_id)} if locacao_id else {}
    catalogo = {r["id"]: r for r in conn.execute("SELECT id, nome, tipo_negocio, preco_venda, status, ativo FROM equipamentos WHERE tipo_negocio='venda'").fetchall()}
    linhas, total = [], 0
    for i, (bruto_id, bruto_qtd) in enumerate(zip(acessorio_id, acessorio_qtd)):
        bruto_id, bruto_qtd = str(bruto_id).strip(), str(bruto_qtd).strip()
        if not bruto_id or not bruto_id.isdigit() or int(bruto_id) == 0:
            continue
        try:
            qtd = int(bruto_qtd) if bruto_qtd else 0
        except ValueError:
            return "A quantidade de um acessório precisa ser um número inteiro (1 em diante).", [], 0
        acessorio = catalogo.get(int(bruto_id))
        if acessorio is None:
            return "Um dos acessórios escolhidos não existe mais no catálogo. Escolha de novo e salve.", [], 0
        if qtd < 0 or qtd > LIMITE_QUANTIDADE_ACESSORIO:
            milhar = lambda n: f"{n:,}".replace(",", ".")
            return (f'O acessório "{acessorio["nome"]}" está com a quantidade {milhar(qtd)}; use um número inteiro de 1 até '
                    f"{milhar(LIMITE_QUANTIDADE_ACESSORIO)} (ou apague a linha)."), [], 0
        if qtd == 0:
            continue
        antiga = antigas.get(int(acessorio_linha[i])) if i < len(acessorio_linha) and str(acessorio_linha[i]).strip().isdigit() else None
        mantem_preco = antiga is not None and antiga["equipamento_id"] == acessorio["id"]
        inativo = acessorio["status"] == "inativo" or not acessorio["ativo"]
        if inativo and acessorio["id"] not in {a["equipamento_id"] for a in antigas.values()}:        # o inativo só continua onde já estava
            return f'O acessório "{acessorio["nome"]}" está inativo e não entra em contrato novo.', [], 0
        preco = antiga["valor_unitario"] if mantem_preco else acessorio["preco_venda"]
        if not (preco or 0) > 0:
            return f'O acessório "{acessorio["nome"]}" está sem preço no catálogo. Cadastre o preço em Equipamentos antes de colocá-lo no contrato.', [], 0
        valor = reais(centavos(preco) * qtd)
        total += centavos(valor)
        linhas.append({"equipamento_id": acessorio["id"], "descricao": acessorio["nome"] if not mantem_preco else antiga["descricao"],
                       "quantidade": qtd, "valor_unitario": preco, "valor_total": valor, "relatorio_id": antiga["relatorio_id"] if antiga else None})
    if total > TETO_VALOR * 100:
        return f"Os acessórios somam mais de {fmt_moeda(TETO_VALOR)}: confira as quantidades.", [], 0
    return None, linhas, reais(total)


def gravar_acessorios(conn, locacao_id, linhas):
    """Troca os acessórios gravados do contrato pelas `linhas` (as de ler_acessorios_do_formulario) e guarda a soma em locacoes.acessorios. Quem chama dá o commit."""
    conn.execute("DELETE FROM locacao_acessorios WHERE locacao_id=?", (locacao_id,))
    for a in linhas:
        conn.execute(
            "INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total, relatorio_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (locacao_id, a["equipamento_id"], a["descricao"], a["quantidade"], a["valor_unitario"], a["valor_total"], a.get("relatorio_id")))
    conn.execute("UPDATE locacoes SET acessorios=? WHERE id=?", (reais(sum(centavos(a["valor_total"]) for a in linhas)), locacao_id))


def gravar_acessorios_da_remessa(conn, locacao_id, relatorio_id, linhas):
    """Troca os acessórios que UMA remessa entregou pelas `linhas` novas (vazia: tira todos) e acerta o contrato: a soma de locacoes.acessorios e o valor combinado
    (valor_original) sobem ou descem na mesma conta, como se o contrato tivesse sido editado na Calculadora. O resto do contrato não muda. Chamar ANTES de apagar a remessa,
    para o valor acompanhar. Quem chama dá o commit e recalcula o valor total e as devoluções. Retorna a variação em reais (positiva quando os acessórios aumentaram)."""
    contrato = conn.execute("SELECT acessorios, valor_original FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    antes = sum(centavos(r[0]) for r in conn.execute("SELECT valor_total FROM locacao_acessorios WHERE relatorio_id=?", (relatorio_id,)).fetchall())
    conn.execute("DELETE FROM locacao_acessorios WHERE relatorio_id=?", (relatorio_id,))
    for a in linhas:
        conn.execute(
            "INSERT INTO locacao_acessorios (locacao_id, equipamento_id, descricao, quantidade, valor_unitario, valor_total, relatorio_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (locacao_id, a["equipamento_id"], a["descricao"], a["quantidade"], a["valor_unitario"], a["valor_total"], relatorio_id))
    variacao = sum(centavos(a["valor_total"]) for a in linhas) - antes          # só o que ESTA remessa mudou: o resto do contrato não é tocado
    if variacao:
        novo_original = reais(centavos(contrato["valor_original"]) + variacao) if contrato["valor_original"] is not None else None
        conn.execute("UPDATE locacoes SET acessorios=?, valor_original=COALESCE(?, valor_original) WHERE id=?",
                     (reais(centavos(contrato["acessorios"] or 0) + variacao), novo_original, locacao_id))
    return reais(variacao)


# textos que a migração da planilha usou na fila de revisão (ver app/importacao.py); vários problemas do mesmo
# contrato ficam juntos numa pendência só, separados por "; "
PENDENCIA_DATA = "data ilegível/implausível no original"


PENDENCIA_CLIENTE = "cliente não identificado"


PENDENCIA_PREFIXO = "prefixo do número não reconhecido"


EM_BRANCO = "(em branco)"


def valor_do_original(valor):
    """O valor que veio da planilha, escrito para a Fila de revisão: entre aspas quando tem texto, "(em branco)" quando veio
    vazio. Antes um valor vazio saía como a palavra técnica None ("prefixo do número não reconhecido: None")."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return EM_BRANCO
    return repr(valor)


def detalhe_da_pendencia_da_locacao(data_pendente, data_original, cliente_id, tipo_documento, contrato_original):
    """O texto da pendência de um contrato migrado (vários problemas do mesmo contrato ficam juntos, separados por "; ").
    Usado pela migração da planilha e conferido por resolver_pendencia_da_locacao, que reconhece cada parte pelo começo."""
    motivos = []
    if data_pendente:
        motivos.append(f"{PENDENCIA_DATA}: {valor_do_original(data_original)}")
    if cliente_id is None:
        motivos.append(PENDENCIA_CLIENTE)
    if tipo_documento == "pendente":
        motivos.append(f"{PENDENCIA_PREFIXO}: {valor_do_original(contrato_original)}")
    return "; ".join(motivos)


def validar_data_do_contrato_antigo(texto, hoje=None):
    """Data de um contrato migrado da planilha, como sai do campo de data (AAAA-MM-DD): tem de existir de verdade, não pode
    ser futura e não pode ser anterior a 1990 (antes disso, quase sempre é erro de digitação do ano).
    Retorna (mensagem de erro, None) ou (None, "AAAA-MM-DD")."""
    hoje = hoje or date.today()
    texto = (texto or "").strip()
    if not texto:
        return "Informe a data do contrato.", None
    try:
        dia = datetime.strptime(texto, "%Y-%m-%d").date()
    except ValueError:
        return "Essa data não existe. Escolha o dia, o mês e o ano no calendário.", None
    if dia > hoje:
        return "A data do contrato não pode ser depois de hoje.", None
    if dia.year < 1990:
        return "A data parece antiga demais (antes de 1990). Confira o ano.", None
    return None, dia.isoformat()


def marcar_pendencias_resolvidas(conn, onde, parametros=(), usuario=None, decisao=None):
    """Marca como resolvidos os itens ABERTOS da Fila de revisão que combinam com `onde` (um trecho de SQL sobre revisao_pendente, com os `parametros`), guardando quando e por quem
    (`usuario`; vazio quando o item sai da fila porque o dado foi corrigido pela ficha) e, se houver, o que foi decidido (`decisao`, em palavras: "É acessório", "Ligado ao equipamento
    “X”"...). É por aqui que todo "resolvido" passa, para a aba Resolvidos poder mostrar e reabrir. Retorna quantos foram."""
    return conn.execute(
        f"UPDATE revisao_pendente SET resolvido=1, resolvido_em=datetime('now','localtime'), resolvido_por=?, decisao=? WHERE resolvido=0 AND ({onde})", [usuario, decisao, *parametros]).rowcount


def reabrir_pendencias_resolvidas(conn, ids):
    """Desfaz o "resolvido" dos itens `ids` da Fila de revisão: voltam a abrir (sem data nem nome de quem resolveu) e o contrato ou o cliente de cada um volta a ter o selo de revisão
    pendente. Só mexe nos que estão resolvidos. Retorna quantos foram reabertos."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return 0
    marcas = ",".join("?" * len(ids))
    resolvidas = conn.execute(f"SELECT id, entidade_tipo, entidade_id FROM revisao_pendente WHERE resolvido=1 AND id IN ({marcas})", ids).fetchall()
    if not resolvidas:
        return 0
    conn.execute(f"UPDATE revisao_pendente SET resolvido=0, resolvido_em=NULL, resolvido_por=NULL, decisao=NULL WHERE resolvido=1 AND id IN ({marcas})", ids)
    for p in resolvidas:
        if p["entidade_tipo"] == "cliente":
            conn.execute("UPDATE clientes SET status_revisao='pendente' WHERE id=?", (p["entidade_id"],))
        elif p["entidade_tipo"] == "locacao":
            conn.execute("UPDATE locacoes SET status_revisao='pendente' WHERE id=?", (p["entidade_id"],))
        elif p["entidade_tipo"] == "locacao_item":
            conn.execute("UPDATE locacoes SET status_revisao='pendente' WHERE id=(SELECT locacao_id FROM locacao_itens WHERE id=?)", (p["entidade_id"],))
    return len(resolvidas)


def resolver_pendencia_da_locacao(conn, locacao_id, prefixo, usuario=None):
    """Um problema da fila de revisão do contrato foi corrigido: tira dos detalhes da pendência a parte que começa com
    `prefixo` (ex.: PENDENCIA_DATA). Se era o único problema, a pendência é marcada como resolvida; se sobram outros
    (ex.: "cliente não identificado"), ela continua aberta só com o que falta."""
    for p in conn.execute(
        "SELECT id, detalhes FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=? AND resolvido=0", (locacao_id,)
    ).fetchall():
        partes = [x for x in (p["detalhes"] or "").split("; ") if x]
        restantes = [x for x in partes if not x.startswith(prefixo)]
        if len(restantes) == len(partes):
            continue
        if restantes:
            conn.execute("UPDATE revisao_pendente SET detalhes=? WHERE id=?", ("; ".join(restantes), p["id"]))
        else:
            marcar_pendencias_resolvidas(conn, "id=?", (p["id"],), usuario)


def resolver_pendencias_do_contrato(conn, locacao_id, partes=(), motivos=(), usuario=None):
    """Corrigir um dado do contrato tira da Fila de revisão tudo o que dependia dele, de qualquer lugar que a correção venha (a ficha ou a própria Fila): as `partes` (prefixos dentro da
    pendência "Contrato migrado com pendência", ver resolver_pendencia_da_locacao) e os `motivos` inteiros deste contrato; no fim, o selo de revisão do contrato é conferido. Antes, corrigir a
    data na ficha só limpava a parte da pendência composta e deixava "Contrato sem data" aberto, e corrigir o número não limpava nada (análise da Fila de 11/11/2026)."""
    for prefixo in partes:
        resolver_pendencia_da_locacao(conn, locacao_id, prefixo, usuario)
    for motivo in motivos:
        marcar_pendencias_resolvidas(conn, "entidade_tipo='locacao' AND entidade_id=? AND motivo=?", (locacao_id, motivo), usuario)
    atualizar_revisao_da_locacao(conn, locacao_id)


def gravar_data_do_contrato_migrado(conn, locacao_id, data_iso, usuario=None):
    """Grava a data (AAAA-MM-DD, já conferida) de um contrato migrado e tira da Fila o que dependia dela: a data ilegível, "Contrato sem data" e "Ano do contrato destoa dos vizinhos"."""
    conn.execute("UPDATE locacoes SET data_evento=?, atualizado_em=datetime('now','localtime') WHERE id=?", (data_iso, locacao_id))
    resolver_pendencias_do_contrato(conn, locacao_id, partes=(PENDENCIA_DATA,), motivos=(MOTIVO_SEM_DATA, MOTIVO_ANO_DESTOA), usuario=usuario)


def gravar_numero_do_contrato_migrado(conn, locacao_id, numero, usuario=None):
    """Grava o número (texto já conferido) de um contrato migrado e tira da Fila o que dependia dele: o prefixo não reconhecido e "Contrato sem número"."""
    conn.execute("UPDATE locacoes SET numero_original=?, atualizado_em=datetime('now','localtime') WHERE id=?", (numero, locacao_id))
    resolver_pendencias_do_contrato(conn, locacao_id, partes=(PENDENCIA_PREFIXO,), motivos=(MOTIVO_SEM_NUMERO,), usuario=usuario)


def ligar_itens_ao_equipamento(conn, mudancas, usuario=None, decisao=None):
    """Liga itens de contratos migrados a equipamentos do catálogo: `mudancas` = [(item_id, equipamento_id ou None)]. O item que passa a ter equipamento sai da Fila de revisão (qualquer motivo
    que ele tenha ali: "não mapeado", "descrição inválida"), e cada contrato atingido tem o selo de revisão conferido. A decisão escrita no item da Fila é `decisao` ou, sem ela, "Ligado ao
    equipamento “nome”". Retorna os ids dos contratos atingidos."""
    contratos, nomes = [], {}
    for item_id, equipamento_id in mudancas:
        conn.execute("UPDATE locacao_itens SET equipamento_id=? WHERE id=?", (equipamento_id, item_id))
        if equipamento_id is not None:
            if equipamento_id not in nomes:
                achado = conn.execute("SELECT nome FROM equipamentos WHERE id=?", (equipamento_id,)).fetchone()
                nomes[equipamento_id] = achado["nome"] if achado else ""
            marcar_pendencias_resolvidas(conn, "entidade_tipo='locacao_item' AND entidade_id=?", (item_id,), usuario, decisao or f"Ligado ao equipamento “{nomes[equipamento_id]}”")
        linha = conn.execute("SELECT locacao_id FROM locacao_itens WHERE id=?", (item_id,)).fetchone()
        if linha and linha["locacao_id"] not in contratos:
            contratos.append(linha["locacao_id"])
    for locacao_id in contratos:
        atualizar_revisao_da_locacao(conn, locacao_id)
    return contratos


def itens_abertos_sem_equipamento(conn, item_ids):
    """Dos itens de contrato `item_ids`, os que a Fila de revisão deixa ligar a um equipamento ou decidir (acessório, texto sem sentido): de contrato da planilha, ainda sem equipamento e com item
    aberto na Fila. Retorna [(id, descricao)], na ordem dos ids."""
    item_ids = list(dict.fromkeys(item_ids))
    if not item_ids:
        return []
    marcas = ",".join("?" * len(item_ids))
    return [(r["id"], r["descricao_original"]) for r in conn.execute(
        f"""SELECT li.id, li.descricao_original FROM locacao_itens li JOIN locacoes l ON l.id = li.locacao_id
            WHERE li.id IN ({marcas}) AND li.equipamento_id IS NULL AND l.origem='migrado'
              AND EXISTS (SELECT 1 FROM revisao_pendente p WHERE p.resolvido=0 AND p.entidade_tipo='locacao_item' AND p.entidade_id = li.id) ORDER BY li.id""", item_ids)]


def atualizar_revisao_da_locacao(conn, locacao_id):
    """Sem nenhuma pendência aberta (do contrato ou de um item dele), o contrato deixa de aparecer como "revisão pendente"."""
    abertas = conn.execute(
        """SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND (
               (entidade_tipo='locacao' AND entidade_id=?)
            OR (entidade_tipo='locacao_item' AND entidade_id IN (SELECT id FROM locacao_itens WHERE locacao_id=?)))""",
        (locacao_id, locacao_id),
    ).fetchone()[0]
    if abertas == 0:
        conn.execute("UPDATE locacoes SET status_revisao='confirmado' WHERE id=? AND status_revisao='pendente'", (locacao_id,))


def atualizar_revisao_do_cliente(conn, cliente_id):
    """Sem nenhuma pendência aberta, o cliente deixa de aparecer como "revisão pendente" (mesma regra do contrato)."""
    abertas = conn.execute(
        "SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND entidade_tipo='cliente' AND entidade_id=?", (cliente_id,)
    ).fetchone()[0]
    if abertas == 0:
        conn.execute("UPDATE clientes SET status_revisao='confirmado' WHERE id=? AND status_revisao='pendente'", (cliente_id,))


def atualizar_revisao_depois_de_resolver(conn, pendencias):
    """Chamada quando pendências da Fila de revisão são marcadas como resolvidas (botão Resolver, um ou em lote): `pendencias` são as
    linhas (entidade_tipo, entidade_id) que acabaram de ser resolvidas. Quando era a ÚLTIMA aberta do contrato (ou de um item dele) ou do
    cliente, o próprio cadastro passa a "confirmado" e some do selo e do filtro de pendentes das listas. Se ainda sobra outra pendência
    aberta, o selo continua."""
    contratos, clientes = set(), set()
    for p in pendencias:
        if p["entidade_tipo"] == "locacao":
            contratos.add(p["entidade_id"])
        elif p["entidade_tipo"] == "locacao_item":
            item = conn.execute("SELECT locacao_id FROM locacao_itens WHERE id=?", (p["entidade_id"],)).fetchone()
            if item:
                contratos.add(item["locacao_id"])
        elif p["entidade_tipo"] == "cliente":
            clientes.add(p["entidade_id"])
    for locacao_id in contratos:
        atualizar_revisao_da_locacao(conn, locacao_id)
    for cliente_id in clientes:
        atualizar_revisao_do_cliente(conn, cliente_id)


MOTIVO_MINIMO_EXCECAO = 5  # caracteres — "ok" não é um motivo


def verificar_restricao_do_cliente(conn, cliente_id, autorizou=False, motivo="", usuario=None):
    """Regra "não alugar novamente", conferida no servidor (a busca de clientes esconde quem tem
    restrição, mas isso não impede um contrato de chegar até aqui por outro caminho).

    Cliente sem restrição: passa direto. Com restrição: só passa com uma EXCEÇÃO AUTORIZADA — a
    autorização marcada e um motivo escrito — que fica registrada no contrato (quem, quando, por quê).
    Retorna (erro, excecao): `erro` é a mensagem (ou None) e `excecao` é None quando não há restrição,
    ou {"por", "motivo", "em"} quando a exceção foi autorizada."""
    cliente = conn.execute(
        "SELECT nome, restricao, restricao_motivo FROM clientes WHERE id=?", (cliente_id,)
    ).fetchone()
    if not cliente or not cliente["restricao"]:
        return None, None
    motivo = (motivo or "").strip()
    if not autorizou or len(motivo) < MOTIVO_MINIMO_EXCECAO:
        razao = f' ({cliente["restricao_motivo"]})' if cliente["restricao_motivo"] else ""
        return (
            f'"{cliente["nome"]}" está com restrição{razao} — não alugar novamente. Para alugar mesmo assim, '
            "marque a autorização e escreva o motivo da exceção (ele fica registrado no contrato).",
            None,
        )
    return None, {"por": (usuario or "").strip() or "—", "motivo": motivo, "em": datetime.now().strftime("%Y-%m-%d %H:%M")}


def gravar_excecao_de_restricao(conn, locacao_id, excecao):
    """Guarda no contrato quem autorizou, por quê e quando; sem exceção (None), apaga a que havia."""
    e = excecao or {}
    conn.execute("UPDATE locacoes SET excecao_restricao_por=?, excecao_restricao_motivo=?, excecao_restricao_em=? WHERE id=?", (e.get("por"), e.get("motivo"), e.get("em"), locacao_id))


def somar_excecao_de_restricao(conn, locacao_id, excecao, onde):
    """A autorização para um cliente restrito levar MAIS equipamento num contrato que já existe (remessa ou aumento do contrato). Junta-se à que o contrato
    já tinha, sem apagar quem autorizou antes, e vai para o registro do sistema. `onde` diz o que foi autorizado."""
    contrato = conn.execute(
        """SELECT l.excecao_restricao_em, l.excecao_restricao_motivo, l.numero_contrato, l.cliente_id, c.nome
           FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id WHERE l.id=?""", (locacao_id,)).fetchone()
    if contrato["excecao_restricao_em"]:
        conn.execute("UPDATE locacoes SET excecao_restricao_motivo=? WHERE id=?", (
            f'{contrato["excecao_restricao_motivo"]} · {onde}, em {excecao["em"]}, autorizada por {excecao["por"]}: {excecao["motivo"]}', locacao_id))
    else:
        gravar_excecao_de_restricao(conn, locacao_id, excecao)
    logging.getLogger("locacao").warning(
        "[ATIVIDADE] Exceção de restrição autorizada por %s: %s, contrato %s, cliente %s (id %s). Motivo: %s",
        excecao["por"], onde, contrato["numero_contrato"], contrato["nome"], contrato["cliente_id"], excecao["motivo"])


def sql_em_posse(alias="l"):
    """Expressão SQL: quantos equipamentos do contrato ainda estão com o cliente — o contratado,
    mais as remessas, menos o que já foi devolvido ou trocado. A assistência técnica não tira nada:
    o equipamento consertado na obra continua com o cliente. É a mesma conta de calcular_saldo_locacao,
    somada no contrato inteiro (uma linha por contrato, para poder filtrar, contar e paginar em SQL
    sem perder a precisão)."""
    return f"""(COALESCE((SELECT SUM(li.quantidade) FROM locacao_itens li WHERE li.locacao_id={alias}.id), 0)
        + COALESCE((SELECT SUM(CASE WHEN r.tipo = 'remessa' THEN rm.quantidade
                                    WHEN r.tipo IN ('devolucao_parcial','devolucao_total','troca_parcial','troca_total') THEN -rm.quantidade END)
                    FROM relatorios_devolucao r JOIN relatorio_movimentacoes rm ON rm.relatorio_id = r.id WHERE r.locacao_id={alias}.id), 0))"""


# Quanto de UM item (linha `li` de locacao_itens) está com o cliente, a conta de calcular_saldo_locacao em SQL. O "?" é o relatório a ignorar (None = nenhum).
SQL_EM_POSSE_DO_ITEM = """(li.quantidade + COALESCE((SELECT SUM(CASE WHEN r.tipo = 'remessa' THEN rm.quantidade
        WHEN r.tipo IN ('devolucao_parcial','devolucao_total','troca_parcial','troca_total') THEN -rm.quantidade END)
    FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id = rm.relatorio_id WHERE rm.locacao_item_id = li.id AND r.id IS NOT ?), 0))"""


def sql_devolvido(alias="l"):
    """Expressão SQL: quantos equipamentos já foram devolvidos (devolução parcial ou total) no contrato."""
    return f"""COALESCE((SELECT SUM(rm.quantidade) FROM relatorio_movimentacoes rm
                         JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
                         WHERE r.locacao_id={alias}.id AND r.tipo IN ('devolucao_parcial','devolucao_total')), 0)"""


# As mesmas contas de sql_em_posse, sql_devolvido e sql_com_defeito, para TODOS os contratos de uma vez: um SELECT que lista o histórico inteiro as repetia contrato a contrato. Entra como
# `WITH {SQL_SALDOS} SELECT ... FROM locacoes l LEFT JOIN saldos s ON s.locacao_id = l.id` e a situação sai de status_efetivo_sql("l", saldos="s").
SQL_SALDOS = """contratados AS MATERIALIZED (SELECT locacao_id, SUM(quantidade) AS q FROM locacao_itens GROUP BY locacao_id),
    movidos AS MATERIALIZED (SELECT r.locacao_id, 1 AS tem_relatorio, MAX(r.com_defeito = 1) AS com_defeito,
            COALESCE(SUM(CASE WHEN r.tipo = 'remessa' THEN rm.quantidade END), 0) AS remessas,
            COALESCE(SUM(CASE WHEN r.tipo IN ('devolucao_parcial','devolucao_total','troca_parcial','troca_total') THEN rm.quantidade END), 0) AS saidas,
            COALESCE(SUM(CASE WHEN r.tipo IN ('devolucao_parcial','devolucao_total') THEN rm.quantidade END), 0) AS devolvidos
        FROM relatorios_devolucao r LEFT JOIN relatorio_movimentacoes rm ON rm.relatorio_id = r.id GROUP BY r.locacao_id),
    saldos AS MATERIALIZED (SELECT x.id AS locacao_id, COALESCE(c.q, 0) + COALESCE(m.remessas, 0) - COALESCE(m.saidas, 0) AS em_posse, COALESCE(m.devolvidos, 0) AS devolvidos,
            COALESCE(m.com_defeito, 0) AS com_defeito, COALESCE(m.tem_relatorio, 0) AS tem_relatorio
        FROM locacoes x LEFT JOIN contratados c ON c.locacao_id = x.id LEFT JOIN movidos m ON m.locacao_id = x.id WHERE x.origem = 'sistema')"""


def sql_com_defeito(alias="l"):
    """Expressão SQL: 1 quando algum relatório do contrato foi marcado "algum equipamento voltou com defeito" (relatorios_devolucao.com_defeito). Com tudo devolvido vira a situação "Devolvido
    danificado" (status_efetivo_sql); enquanto ainda há equipamento com o cliente, só serve para a etiqueta "com defeito" das telas."""
    return f"EXISTS (SELECT 1 FROM relatorios_devolucao rd_d WHERE rd_d.locacao_id = {alias}.id AND rd_d.com_defeito = 1)"


def status_efetivo_sql(alias="l", saldos=None):
    """A ÚNICA definição da situação de um contrato, em SQL — usada por todas as telas (lista de
    Locações, Dashboard, ficha do cliente e tela do contrato) e nunca reimplementada em outro lugar,
    para que todas mostrem sempre a mesma coisa. Valores:

    - 'andamento': aberto e dentro do prazo;
    - 'pendente': aberto, prazo vencido e equipamento ainda com o cliente;
    - 'devolvido_parcial': aberto, já houve devolução e ainda sobra equipamento com o cliente
      (vale assim que a primeira devolução é lançada, esteja o prazo vencido ou não);
    - 'encerrado': nada mais com o cliente. Um contrato criado no sistema é encerrado SOZINHO assim que
      TODO o equipamento sai do cliente (devolvido ou trocado; a assistência técnica não tira nada do cliente) — ver sincronizar_encerramento,
      que grava status_operacional='encerrado'; aqui, com saldo zero e ao menos um relatório, já vale
      'encerrado' mesmo antes de isso ser gravado;
    - 'devolvido_danificado': igual ao 'encerrado' (tudo voltou), mas algum relatório do contrato foi marcado com defeito (sql_com_defeito). Enquanto ainda sobra equipamento com o
      cliente, a situação continua a de antes (pendente, devolvido parcial) e o defeito aparece só como a etiqueta "com defeito";
    - 'nao_devolvido': encerrado à mão (ver marcar_nao_devolvido) com equipamento ainda com o cliente;
    - 'nao_aplicavel': AJUSTE MANUAL (locacoes.situacao_manual), como o "Não aplicável" do pagamento: a pessoa diz que a informação do contrato se perdeu ou está em dúvida. Vale sobre todas as
      outras situações, de qualquer origem, até voltar para "Automático". Só muda a situação e os avisos de atraso: o saldo de equipamento e o estoque continuam os dos relatórios.

    Regra de negócio: o prazo vencer NUNCA encerra o contrato. Para contratos criados no sistema, o que
    decide é o saldo real (relatórios); locações migradas da planilha não têm relatórios, então usam o
    campo dedicado `equipamento_nao_devolvido`.

    `saldos` é o apelido da tabela de SQL_SALDOS na consulta, quando ela está lá (listas do histórico inteiro): a definição é esta mesma, só as somas já vêm prontas."""
    if saldos:
        em_posse, devolvido, com_defeito, tem_relatorio = f"{saldos}.em_posse", f"{saldos}.devolvidos", f"{saldos}.com_defeito", f"{saldos}.tem_relatorio"
    else:
        em_posse, devolvido, com_defeito = sql_em_posse(alias), sql_devolvido(alias), sql_com_defeito(alias)
        tem_relatorio = f"EXISTS (SELECT 1 FROM relatorios_devolucao rd WHERE rd.locacao_id = {alias}.id)"
    agora = "strftime('%Y-%m-%d %H:%M','now','localtime')"
    tudo_voltou = f"(CASE WHEN {com_defeito} THEN 'devolvido_danificado' ELSE 'encerrado' END)"       # contrato do sistema sem nada mais com o cliente
    return f"""CASE
        WHEN {alias}.situacao_manual = 'nao_aplicavel' THEN 'nao_aplicavel'
        WHEN {alias}.origem != 'sistema' THEN (
            CASE WHEN {alias}.status_operacional = 'encerrado' THEN
                     (CASE WHEN {alias}.equipamento_nao_devolvido = 1 THEN 'nao_devolvido' ELSE 'encerrado' END)
                 WHEN {alias}.data_devolucao_prevista < {agora} THEN 'pendente'
                 ELSE 'andamento' END)
        WHEN {alias}.status_operacional = 'encerrado' THEN
            (CASE WHEN {em_posse} > 0 THEN 'nao_devolvido' ELSE {tudo_voltou} END)
        WHEN {devolvido} > 0 AND {em_posse} > 0 THEN 'devolvido_parcial'
        WHEN {em_posse} <= 0 AND {tem_relatorio}
            THEN {tudo_voltou}
        WHEN {alias}.data_devolucao_prevista < {agora} THEN 'pendente'
        ELSE 'andamento' END"""


def status_do_contrato(conn, locacao_id):
    """Situação de UM contrato — avalia a mesma expressão de status_efetivo_sql. Retorna None se o
    contrato não existe."""
    linha = conn.execute(
        f"SELECT ({status_efetivo_sql('l')}) AS situacao FROM locacoes l WHERE l.id = ?", (locacao_id,)
    ).fetchone()
    return linha["situacao"] if linha else None


def ids_dos_contratos_nao_devolvidos(conn):
    """Os contratos criados no sistema na situação "Não devolvido" (a definição de status_efetivo_sql): encerrados à mão com equipamento ainda com o cliente. A peça deles não
    voltou, então segue fora do estoque — em uso na lista de Equipamentos e na Calculadora, e a unidade com patrimônio ocupada — até alguém lançar a devolução.

    A conta passa por todos os contratos encerrados e uma tela a pede mais de uma vez (o uso do estoque, o mapa dos patrimônios, as trocas em posse): dentro do mesmo pedido ela é feita
    uma vez só, e refeita se o próprio pedido gravou alguma coisa no meio."""
    memoria = getattr(conn, "memoria", None)
    versao = conn.total_changes
    if memoria is not None and memoria.get("nao_devolvidos", (None,))[0] == versao:
        return list(memoria["nao_devolvidos"][1])
    ids = lembrar(conn, "nao_devolvidos", lambda: [r["id"] for r in conn.execute(
        f"SELECT l.id FROM locacoes l WHERE l.origem = 'sistema' AND l.status_operacional = 'encerrado' AND ({status_efetivo_sql('l')}) = 'nao_devolvido' ORDER BY l.id"
    ).fetchall()])
    if memoria is not None:
        memoria["nao_devolvidos"] = (versao, ids)
    return list(ids)


def quantos_nao_devolvidos_vencidos(conn, agora=None):
    """Quantos contratos criados no sistema estão em "Não devolvido" com o prazo já vencido: são os que o documento Devoluções vencidas junta aos atrasados e que a contagem do
    Dashboard (pendente e devolvido parcial) não traz, por isso o total do documento é maior (MEL-15 da revisão geral de 10/11/2026). Parte da lista de ids_dos_contratos_nao_devolvidos,
    que o estoque já calcula, em vez de varrer os contratos de novo. `agora` ('AAAA-MM-DD HH:MM') é o instante de corte; sem ele vale o de agora."""
    ids = ids_dos_contratos_nao_devolvidos(conn)
    if not ids:
        return 0
    agora = agora or datetime.now().strftime("%Y-%m-%d %H:%M")
    return conn.execute(
        "SELECT COUNT(*) FROM locacoes WHERE id IN (SELECT value FROM json_each(?)) AND data_devolucao_prevista < ?", (json.dumps(ids), agora)
    ).fetchone()[0]


TIPOS_RELATORIO = {
    "remessa": "Remessa",
    "devolucao_total": "Devolução total",
    "devolucao_parcial": "Devolução parcial",
    "troca_parcial": "Troca parcial",
    "troca_total": "Troca total",
    "assistencia_tecnica": "Assistência técnica",
}

# A frase de ajuda que a tela do relatório mostra embaixo do campo "Tipo" (MEL-13 da revisão geral de 10/11/2026): o que o tipo faz com o equipamento e com a cobrança.
# Mora aqui, ao lado dos nomes, para um tipo novo não nascer sem explicação (tests/test_ajuda_dos_tipos_de_relatorio.py confere as chaves e lança cada tipo para conferir a promessa).
AJUDA_DOS_TIPOS_RELATORIO = {
    "remessa": "Mais equipamento vai para o cliente e passa a contar como com ele. Não cobra nada agora: a cobrança vem na devolução, pelos dias em que ficar com o cliente.",
    "devolucao_total": "Tudo o que ainda está com o cliente volta de uma vez. Cobra pelos dias de uso e o contrato fecha.",
    "devolucao_parcial": "Parte do equipamento volta do cliente. Cobra agora essa parte, pelos dias em que ficou com ele; o que sobrar continua com o cliente e o contrato segue aberto.",
    "troca_parcial": "Parte do equipamento é trocada por outro, no mesmo contrato: a peça sai e a substituta entra no lugar. Não cobra nada agora: os dias de uso entram na conta da devolução.",
    "troca_total": "Todo o equipamento de cada item trocado sai do cliente e outro entra no lugar, no mesmo contrato. Não cobra nada agora: os dias de uso entram na conta da devolução.",
    "assistencia_tecnica": "A assistência técnica só registra o conserto: o equipamento continua com o cliente, o aluguel segue contando e o contrato só fecha com a devolução.",
}


def violacoes_de_cronologia(conn, locacao_id, extra=None, excluir_relatorio_id=None):
    """Confere, pelas datas e horas, se em algum momento um item do contrato ficaria com saldo NEGATIVO: sairia (devolução, troca ou
    assistência) antes de chegar. Chega: no início do contrato (o que foi contratado), na remessa e na troca (o item que entra no lugar
    de outro). A ordem em que os relatórios foram digitados não importa, só a data e a hora de cada um; no mesmo minuto, o que chega
    vem antes do que sai.

    `extra` é um relatório ainda não gravado ({"tipo", "data_hora", "numero", "movimentos": [{item_id, quantidade}]}) e
    `excluir_relatorio_id` ignora um relatório existente (edição ou exclusão): mesma convenção de calcular_valores_devolucoes.
    Retorna uma lista de {"numero" (do relatório que tira o item; None é o `extra` sem número), "item_id", "nome", "quando", "chega_em",
    "chega_numero"}; `chega_em` é None quando não há nenhuma chegada depois (falta quantidade, e quem confere isso é o saldo)."""
    contrato = conn.execute("SELECT data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    inicio = ((contrato["data_hora_inicio"] if contrato else "") or "")[:16].replace("T", " ")
    itens = {
        r["id"]: dict(r) for r in conn.execute(
            """SELECT li.id, li.quantidade, li.troca_relatorio_id, COALESCE(e.nome, li.descricao_original) AS nome
               FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id WHERE li.locacao_id=?""",
            (locacao_id,)).fetchall()
    }
    relatorios = {
        r["id"]: dict(r) for r in conn.execute(
            "SELECT id, numero, tipo, data_hora_devolucao FROM relatorios_devolucao WHERE locacao_id=? AND id IS NOT ?",
            (locacao_id, excluir_relatorio_id)).fetchall()
    }
    eventos, some = [], set()      # (hora, ordem, numero, item_id, delta, exige); ordem 0 = chega, 1 = sai. `exige` é a quantidade que a assistência técnica pede de quem está com o cliente (delta 0)
    for iid, item in itens.items():
        troca = item["troca_relatorio_id"]
        if troca is None:
            if (item["quantidade"] or 0) > 0:
                eventos.append((inicio, 0, None, iid, item["quantidade"], 0))
        elif troca == excluir_relatorio_id:
            # o item que entrou por esta troca: com a troca corrigida chega na hora nova; excluída (ou virando outro tipo), ele sai junto
            if extra and extra["tipo"] in ("troca_parcial", "troca_total"):
                eventos.append((extra["data_hora"][:16], 0, extra.get("numero"), iid, item["quantidade"] or 0, 0))
            else:
                some.add(iid)
        elif troca in relatorios:
            eventos.append(((relatorios[troca]["data_hora_devolucao"] or "")[:16], 0, relatorios[troca]["numero"], iid, item["quantidade"] or 0, 0))
        else:
            some.add(iid)
    for m in conn.execute(
        """SELECT rm.relatorio_id, rm.locacao_item_id, rm.quantidade FROM relatorio_movimentacoes rm
           JOIN relatorios_devolucao r ON r.id = rm.relatorio_id WHERE r.locacao_id=? AND r.id IS NOT ?""",
        (locacao_id, excluir_relatorio_id),
    ).fetchall():
        rel = relatorios.get(m["relatorio_id"])
        if not rel or m["locacao_item_id"] in some:
            continue
        chega = rel["tipo"] == "remessa"
        conferir = rel["tipo"] == "assistencia_tecnica"          # o técnico só pode ir a um item que já está com o cliente, mas não o tira de lá
        eventos.append(((rel["data_hora_devolucao"] or "")[:16], 0 if chega else 1, rel["numero"], m["locacao_item_id"],
                        m["quantidade"] if chega else (0 if conferir else -m["quantidade"]), m["quantidade"] if conferir else 0))
    for mov in (extra["movimentos"] if extra else []):
        chega = extra["tipo"] == "remessa"
        conferir = extra["tipo"] == "assistencia_tecnica"
        if mov["item_id"] in some or (not chega and not conferir and extra["tipo"] not in _TIPOS_CONSUMO):
            continue
        eventos.append((extra["data_hora"][:16], 0 if chega else 1, extra.get("numero"), mov["item_id"],
                        mov["quantidade"] if chega else (0 if conferir else -mov["quantidade"]), mov["quantidade"] if conferir else 0))
    eventos.sort(key=lambda e: (e[0], e[1]))
    saldo, achados, vistos = {}, [], set()
    for i, (hora, _ordem, numero, item_id, delta, exige) in enumerate(eventos):
        saldo[item_id] = saldo.get(item_id, 0) + delta
        if saldo[item_id] - exige < 0 and (numero, item_id) not in vistos:
            vistos.add((numero, item_id))
            depois = [e for e in eventos[i + 1:] if e[3] == item_id and e[1] == 0 and e[4] > 0 and e[0] > hora]
            achados.append({
                "numero": numero, "item_id": item_id, "nome": itens.get(item_id, {}).get("nome") or "item", "quando": hora,
                "chega_em": depois[0][0] if depois else None, "chega_numero": depois[0][2] if depois else None,
            })
    return achados


def validar_cronologia_dos_relatorios(conn, locacao_id, extra=None, excluir_relatorio_id=None):
    """Mensagem de recusa (ou None) quando criar, corrigir ou excluir um relatório faria algum item sair antes de chegar, pelas datas e
    horas. Só conta o problema NOVO: um contrato que já estava inconsistente não trava a edição de outro relatório."""
    antes = {(v["numero"], v["item_id"]) for v in violacoes_de_cronologia(conn, locacao_id)}
    novas = [v for v in violacoes_de_cronologia(conn, locacao_id, extra, excluir_relatorio_id) if (v["numero"], v["item_id"]) not in antes]
    if not novas:
        return None
    v = novas[0]
    quem = "Este relatório" if (extra and v["numero"] == extra.get("numero")) else (f"O relatório {v['numero']}" if v["numero"] else "Um relatório")
    if v["chega_em"]:
        origem = f"relatório {v['chega_numero']}" if v["chega_numero"] else "contrato"
        return (f'{quem} mexe em "{v["nome"]}" em {fmt_data_hora(v["quando"])}, mas esse item só chega ao cliente em {fmt_data_hora(v["chega_em"])} '
                f"({origem}). Corrija a data e a hora para depois da chegada.")
    return (f'{quem} deixaria o saldo de "{v["nome"]}" negativo em {fmt_data_hora(v["quando"])}, pelas datas e horas dos relatórios do contrato. '
            "Confira a data e a hora.")


def calcular_saldo_locacao(conn, locacao_id, excluir_relatorio_id=None):
    """Saldo de equipamentos do contrato, por item, calculado a partir de
    locacao_itens + relatorio_movimentacoes (nunca armazenado — sempre recalculado
    na hora, para não correr risco de dessincronizar). Retorna uma lista de dicts
    (um por locacao_item) e o total em_posse somado de todos os itens.

    `excluir_relatorio_id`, quando informado, ignora as movimentações desse
    relatório no cálculo — usado para mostrar/validar "o saldo como se este
    relatório não existisse", ao editar ou excluir um relatório já registrado."""
    linhas = linhas_do_contrato(
        conn, "saldos" if excluir_relatorio_id is None else None,
        """SELECT li.locacao_id, li.id AS item_id, li.equipamento_id, li.descricao_original, li.quantidade AS contratado_inicial,
                  e.nome AS equipamento_nome,
                  COALESCE(SUM(CASE WHEN r.tipo='remessa' THEN rm.quantidade END), 0) AS remessa_extra,
                  COALESCE(SUM(CASE WHEN r.tipo IN ('devolucao_parcial','devolucao_total') THEN rm.quantidade END), 0) AS devolvido,
                  COALESCE(SUM(CASE WHEN r.tipo IN ('troca_parcial','troca_total') THEN rm.quantidade END), 0) AS trocado
           FROM locacao_itens li
           LEFT JOIN equipamentos e ON e.id = li.equipamento_id
           LEFT JOIN relatorio_movimentacoes rm ON rm.locacao_item_id = li.id
                  AND rm.relatorio_id IS NOT ?
           LEFT JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
           WHERE {onde}
           GROUP BY li.id
           ORDER BY li.id""", "li.locacao_id", locacao_id, (excluir_relatorio_id,))

    itens = []
    total_em_posse = 0
    for r in linhas:
        contratado = r["contratado_inicial"] + r["remessa_extra"]
        em_posse = contratado - r["devolvido"] - r["trocado"]       # a assistência técnica não entra: o equipamento consertado na obra continua com o cliente
        item = {
            "item_id": r["item_id"], "equipamento_id": r["equipamento_id"],
            "nome": r["equipamento_nome"] or r["descricao_original"],
            "contratado": contratado, "devolvido": r["devolvido"], "trocado": r["trocado"],
            "em_posse": em_posse,
        }
        itens.append(item)
        total_em_posse += em_posse
    return itens, total_em_posse


def contrato_totalmente_devolvido(conn, locacao_id, status_operacional):
    """Um contrato conta como "resolvido" (nada mais a devolver) assim que existe um
    relatório de Devolução total registrado — a devolução total já é o sinal real de que o cliente não
    está mais com nenhum equipamento — ou quando ele já está encerrado (sozinho, quando todo o
    equipamento voltou — ver sincronizar_encerramento —, ou marcado como não devolvido).

    A devolução total só vale enquanto não sobrar equipamento com o cliente: se sobrou (por exemplo, uma
    remessa lançada depois dela), o contrato não está resolvido e o valor a mostrar é o do contrato inteiro."""
    if status_operacional == "encerrado":
        return True
    tem_total = conn.execute(
        "SELECT 1 FROM relatorios_devolucao WHERE locacao_id=? AND tipo='devolucao_total' LIMIT 1",
        (locacao_id,),
    ).fetchone() is not None
    if not tem_total:
        return False
    itens, _ = calcular_saldo_locacao(conn, locacao_id)
    return not any(i["em_posse"] > 0 for i in itens)


def rebaixar_total_sem_cobertura(conn, locacao_id):
    """Depois de editar ou excluir um relatório: se existe uma Devolução total mas ainda sobra equipamento com o
    cliente, ela deixou de ser total — vira Devolução parcial (o contrato fica aberto, valendo o valor inteiro até
    devolver o que sobrou). Devolve a frase de aviso para a tela, ou None quando nada mudou. Não faz commit."""
    itens, _ = calcular_saldo_locacao(conn, locacao_id)
    sobras = [i for i in itens if i["em_posse"] > 0]
    if not sobras:
        return None
    totais = conn.execute(
        "SELECT id, numero FROM relatorios_devolucao WHERE locacao_id=? AND tipo='devolucao_total' ORDER BY id",
        (locacao_id,),
    ).fetchall()
    if not totais:
        return None
    conn.execute(
        """UPDATE relatorios_devolucao SET tipo='devolucao_parcial', atualizado_em=datetime('now','localtime')
           WHERE locacao_id=? AND tipo='devolucao_total'""",
        (locacao_id,),
    )
    quantidade = sum(i["em_posse"] for i in sobras)
    nomes = ", ".join(f'"{i["nome"]}"' for i in sobras)
    numeros = ", ".join(str(r["numero"]) for r in totais)
    rotulo, verbo = ("A devolução total", "virou") if len(totais) == 1 else ("As devoluções totais", "viraram")
    ficou, unidades = ("ficou", "unidade") if quantidade == 1 else ("ficaram", "unidades")
    return f"{rotulo} {numeros} {verbo} devolução parcial porque ainda {ficou} {quantidade} {unidades} com o cliente ({nomes}). O contrato continua aberto."


def sincronizar_encerramento(conn, locacao_id):
    """Encerra o contrato SOZINHO quando todo o equipamento sai do cliente (devolvido, trocado ou na
    assistência técnica) e há ao menos um relatório — e o reabre se voltar a haver equipamento com ele
    (nova remessa, relatório corrigido ou excluído, contrato editado). Não existe botão de fechar: o
    saldo dos relatórios é quem decide.

    - ao encerrar, `data_devolucao_real` é a data do último relatório e `encerramento_automatico` fica 1;
    - só reabre o que ELE mesmo encerrou (encerramento_automatico=1): um contrato marcado como "não
      devolvido" (ver marcar_nao_devolvido) ou encerrado antes desta regra continua encerrado;
    - só age em contratos criados no sistema (os migrados da planilha não têm relatórios).

    Recalcula do zero a cada chamada, nunca guarda estado incremental, e é chamada por
    recalcular_valor_total_contrato — que já roda a cada relatório criado, editado ou excluído e a cada
    edição do contrato."""
    locacao = conn.execute(
        "SELECT origem, status_operacional, encerramento_automatico, data_devolucao_real FROM locacoes WHERE id=?",
        (locacao_id,),
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        return
    _, em_posse = calcular_saldo_locacao(conn, locacao_id)
    n_relatorios, ultimo = conn.execute(
        "SELECT COUNT(*), MAX(data_hora_devolucao) FROM relatorios_devolucao WHERE locacao_id=?", (locacao_id,)
    ).fetchone()
    data_real = (ultimo or datetime.now().strftime("%Y-%m-%d %H:%M"))[:16]
    if locacao["status_operacional"] == "aberto":
        if em_posse <= 0 and n_relatorios > 0:
            conn.execute(
                """UPDATE locacoes SET status_operacional='encerrado', encerramento_automatico=1, data_devolucao_real=?,
                                       atualizado_em=datetime('now','localtime') WHERE id=?""",
                (data_real, locacao_id),
            )
    elif locacao["encerramento_automatico"]:
        if em_posse > 0:
            conn.execute(
                """UPDATE locacoes SET status_operacional='aberto', encerramento_automatico=0, data_devolucao_real=NULL,
                                       atualizado_em=datetime('now','localtime') WHERE id=?""",
                (locacao_id,),
            )
        elif locacao["data_devolucao_real"] != data_real:
            conn.execute("UPDATE locacoes SET data_devolucao_real=? WHERE id=?", (data_real, locacao_id))
