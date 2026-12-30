from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, JSONResponse

from app.confirmacao import exigir_confirmacao
from app.database import get_connection
from app.dinheiro import centavos, reais, somar
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.relatorios_dados import equipamentos_com_o_cliente
from app.utils import (
    anotar_na_atividade, o_que_mudou, ultimos_digitos_do_telefone, base_ctx, redirect_msg, saldos_a_receber_dos_contratos, sql_com_defeito, status_efetivo_sql, STATUS_LABELS, resolver_ordenacao, valores_de_exibicao,
    salvar_telefone, partes_telefone, formatar_telefone, link_whatsapp, validar_documento, validar_cep, formatar_cep,
    validar_inscricao_identidade,
    saldo_receber_por_cliente, cadastro_com_mesmo_documento, pagina_valida, marcou, marcar_pendencias_resolvidas, uniao_do_cadastro_que_saiu,
)
from app.utils.cadastros import digitos_da_busca, formatar_documento, sem_pontuacao_sql

from app.validacao import (
    LIMITE_ENDERECO, LIMITE_MOTIVO, LIMITE_NOME, LIMITE_OBSERVACOES, aviso_de_documento, validar_dados_obrigatorios_do_cliente, validar_nome, validar_tamanho, validar_telefone,
    validar_tipo_pessoa, validar_uf,
)

router = APIRouter(prefix="/clientes")
PAGE_SIZE = 40


def _texto_do_apelido(apelido):
    """O apelido que chegou do formulário: o texto sem as pontas em branco ("" quando a pessoa deixou em branco), ou None quando o formulário NÃO mandou o campo (uma tela
    aberta antes de o campo existir, um programa que não o conhece; quem chama a rota direto, como os testes, recebe o padrão do Form como objeto). None quer dizer "não mexa":
    só quem manda o campo, mesmo vazio, decide trocar ou apagar o apelido (clientes importados de planilha podem vir com ele)."""
    return apelido.strip() if isinstance(apelido, str) else None


def _validar_texto_do_cliente(nome, endereco, cidade, observacoes, apelido=None):
    """Nome (obrigatório, não vale só espaços) e tamanho dos textos livres. Retorna a mensagem de erro, ou None."""
    return (validar_nome(nome, "Informe o nome do cliente.", "O nome")
            or validar_tamanho(_texto_do_apelido(apelido) or "", "O apelido", LIMITE_NOME)
            or validar_tamanho(endereco, "O endereço", LIMITE_ENDERECO)
            or validar_tamanho(cidade, "A cidade", LIMITE_ENDERECO)
            or validar_tamanho(observacoes, "O campo observações", LIMITE_OBSERVACOES))

_CAMPOS_DO_CLIENTE = {"nome": "nome", "apelido": "apelido", "tipo_pessoa": "tipo", "cpf_cnpj": "CPF/CNPJ", "inscricao_identidade": "inscrição/identidade", "endereco": "endereço", "cep": "CEP",
                      "cidade": "cidade", "uf": "UF", "observacoes": "observações"}

COLUNAS_ORDENAVEIS = {
    "nome": "c.nome",
    "documento": "c.cpf_cnpj",
    "cidade": "c.cidade",
    "locacoes": "n_locacoes",
}

# A busca da lista (nome, documento, apelido ou telefone) vale para a lista, para o filtro "Inativos que devem" e para o aviso da lista de ativos. "Deve" é o saldo de
# saldo_receber_por_cliente: só conta aberta ou parcial, valor menos o já pago. O filtro faz essa conta em SQL (CONDICAO_DEVE); o aviso usa o próprio saldo_receber_por_cliente,
# a mesma conta da coluna "Valores a receber" — o teste confere que os dois falam dos mesmos clientes. Uma busca só de números acha o CPF/CNPJ com ou sem pontos
# (digitos_da_busca); os valores dos ? saem de parametros_da_busca, na mesma ordem.
CONDICAO_DA_BUSCA = (f"(c.nome LIKE ? OR c.cpf_cnpj LIKE ? OR {sem_pontuacao_sql('c.cpf_cnpj')} LIKE ? OR c.apelido LIKE ? "
                     "OR EXISTS (SELECT 1 FROM cliente_telefones t WHERE t.cliente_id = c.id AND t.telefone LIKE ?))")
CONDICAO_DEVE = ("c.id IN (SELECT cliente_id FROM contas_receber WHERE cliente_id IS NOT NULL AND status IN ('aberto', 'parcial') "
                 "AND ROUND((valor - valor_pago) * 100) > 0)")
FILTROS_QUE_JA_MOSTRAM_OS_INATIVOS = ("todos", "inativo", "inativo_deve", "pendente")


def parametros_da_busca(q):
    """Os valores dos ? de CONDICAO_DA_BUSCA, na ordem: nome, CPF/CNPJ como gravado, CPF/CNPJ sem pontos (só numa busca de números), apelido e telefone."""
    like = f"%{q}%"
    return [like, like, digitos_da_busca(q), like, like]


def _inativos_que_devem(conn, saldos, q, filtro):
    """O aviso da lista de ativos: quantos clientes inativos ainda têm conta a receber e quanto devem ao todo — gente que a lista "Ativos" esconde, mas cuja dívida está no
    Financeiro e no Dashboard. Com uma busca na tela conta só os que combinam com ela. Retorna {"quantidade", "total"}, ou None quando a lista já mostra os inativos
    (Todos, Inativos, Inativos que devem, Revisão pendente) ou quando nenhum inativo deve."""
    if filtro in FILTROS_QUE_JA_MOSTRAM_OS_INATIVOS:
        return None
    sql = "SELECT c.id FROM clientes c WHERE c.ativo=0"
    params = []
    if q:
        sql += f" AND {CONDICAO_DA_BUSCA}"
        params = parametros_da_busca(q)
    devedores = [r["id"] for r in conn.execute(sql, params).fetchall() if saldos.get(r["id"], 0) > 0]
    if not devedores:
        return None
    return {"quantidade": len(devedores), "total": somar(saldos[i] for i in devedores)}


@router.get("/buscar.json")
def buscar_json(q: str = ""):
    conn = get_connection()
    if not q or len(q) < 2:
        rows = []
    else:
        like = f"%{q}%"
        rows = conn.execute(           # o campo de escolher cliente (contrato novo, conta a receber): busca de números acha o CPF/CNPJ com ou sem pontos
            f"""SELECT id, nome, apelido, cpf_cnpj FROM clientes
               WHERE ativo=1 AND (nome LIKE ? OR apelido LIKE ? OR cpf_cnpj LIKE ? OR {sem_pontuacao_sql('cpf_cnpj')} LIKE ?)
               ORDER BY nome LIMIT 15""",
            (like, like, like, digitos_da_busca(q)),
        ).fetchall()
    conn.close()
    return JSONResponse([dict(r) for r in rows])


def _quem_ja_tem_o_documento(achado, outro=""):
    """O pedaço da mensagem que diz quem já tem o CPF/CNPJ: um cadastro ativo ou um com restrição."""
    situacao = "com restrição (não alugar novamente)" if achado.get("restrito") else "ativo"
    return f'já existe {outro or "um"} cadastro {situacao} com o mesmo CPF/CNPJ — "{achado["nome"]}". '


@router.get("/documento-repetido.json")
def documento_repetido_json(cpf_cnpj: str = "", excluir: str = ""):
    """O aviso do CPF/CNPJ repetido ANTES de salvar (MEL-10 da revisão geral de 10/11/2026): a tela de cadastro pergunta aqui se OUTRO cliente ativo, ou com restrição, já tem este documento.
    `excluir` é o número do próprio cadastro, na edição (ele não conta contra si mesmo). Só avisa: quem decide é a pessoa, porque homônimos legítimos existem."""
    excluir = excluir.strip()
    excluir_id = int(excluir) if excluir.isascii() and excluir.isdigit() and len(excluir) <= 12 else None          # lixo na consulta vale como "ninguém a ignorar", nunca como erro
    conn = get_connection()
    try:
        achado = cadastro_com_mesmo_documento(conn, cpf_cnpj, excluir_id)
    finally:
        conn.close()
    return JSONResponse({"repetido": True, **achado} if achado else {"repetido": False})


@router.get("", response_class=HTMLResponse)
def listar(request: Request, q: str = "", filtro: str = "", pagina: int = 1):
    from app.main import templates
    conn = get_connection()

    where = ["1=1"]
    params = []
    if q:
        where.append(CONDICAO_DA_BUSCA)
        params += parametros_da_busca(q)
    if filtro == "pendente":
        where.append("c.status_revisao='pendente'")
    elif filtro == "inativo":
        where.append("c.ativo=0")
    elif filtro == "inativo_deve":
        where.append(f"c.ativo=0 AND {CONDICAO_DEVE}")
    elif filtro != "todos":                                                       # "Todos" não separa ativo de inativo; qualquer outro valor cai na lista de ativos
        where.append("c.ativo=1")

    order_by, ordenar, direcao = resolver_ordenacao(request, COLUNAS_ORDENAVEIS, padrao="nome", direcao_padrao="asc")

    where_sql = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) c FROM clientes c WHERE {where_sql}", params).fetchone()["c"]
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    offset = (pagina - 1) * PAGE_SIZE
    rows = conn.execute(
        f"""SELECT c.*, (SELECT COUNT(*) FROM locacoes l WHERE l.cliente_id=c.id) AS n_locacoes
            FROM clientes c WHERE {where_sql} ORDER BY {order_by} NULLS LAST LIMIT ? OFFSET ?""",
        params + [PAGE_SIZE, offset],
    ).fetchall()

    # "Valores a receber" = saldo das contas a receber em aberto de cada cliente (valor menos o já
    # pago) — a mesma conta do Dashboard e do Financeiro (app/utils/contas_do_contrato.py:total_em_aberto)
    saldos = saldo_receber_por_cliente(conn)
    linhas = []
    for c in rows:
        row = dict(c)
        row["a_receber"] = saldos.get(row["id"], 0)
        linhas.append(row)
    aviso_inativos = _inativos_que_devem(conn, saldos, q, filtro)
    conn.close()

    ctx = base_ctx(request, "clientes")
    ctx.update({
        "rows": linhas, "q": q, "filtro": filtro, "pagina": pagina,
        "total": total, "total_paginas": max(1, -(-total // PAGE_SIZE)),
        "ordenar": ordenar, "direcao": direcao, "aviso_inativos": aviso_inativos,
    })
    return templates.TemplateResponse(request, "clientes_lista.html", ctx)


@router.get("/novo", response_class=HTMLResponse)
def novo_form(request: Request):
    from app.main import templates
    ctx = base_ctx(request, "clientes")
    ctx["cliente"] = None
    return templates.TemplateResponse(request, "clientes_form.html", ctx)


@router.post("/novo")
def novo_salvar(
    nome: str = Form(""), tipo_pessoa: str = Form("PENDENTE"), cpf_cnpj: str = Form(""),
    endereco: str = Form(""), cidade: str = Form(""), uf: str = Form(""),
    telefone: str = Form(""), observacoes: str = Form(""), cep: str = Form(""), inscricao_identidade: str = Form(""), apelido: str = Form(None), request: Request = None,
):
    erro = (_validar_texto_do_cliente(nome, endereco, cidade, observacoes, apelido) or validar_dados_obrigatorios_do_cliente(tipo_pessoa, cpf_cnpj, endereco)
            or validar_tipo_pessoa(tipo_pessoa) or validar_documento(cpf_cnpj, tipo_pessoa) or validar_cep(cep) or validar_inscricao_identidade(inscricao_identidade)
            or validar_telefone(telefone))
    if not erro:
        erro, uf = validar_uf(uf)
    if erro:
        return redirect_msg("/clientes/novo", erro, "danger")
    conn = get_connection()
    duplicado = cadastro_com_mesmo_documento(conn, cpf_cnpj)
    cur = conn.execute(
        """INSERT INTO clientes (tipo_pessoa, nome, nome_original, apelido, cpf_cnpj, inscricao_identidade, endereco, cidade, uf, cep,
                                  observacoes, status_revisao, origem)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmado', 'sistema')""",
        (tipo_pessoa, nome.strip(), nome.strip(), _texto_do_apelido(apelido) or None, formatar_documento(cpf_cnpj), inscricao_identidade.strip() or None,
         endereco.strip() or None, cidade.strip() or None, uf.strip() or None, formatar_cep(cep),
         observacoes.strip() or None),
    )
    cliente_id = cur.lastrowid
    if telefone.strip():
        salvar_telefone(conn, cliente_id, telefone)
    conn.commit()
    conn.close()
    anotar_na_atividade(request, "Cliente cadastrado por %s: %s (id %s).", nome.strip(), cliente_id)
    aviso_do_documento = aviso_de_documento(cpf_cnpj)
    if duplicado or aviso_do_documento:
        texto = ("Cliente cadastrado." if not duplicado else
                 f"Cliente cadastrado. Atenção: {_quem_ja_tem_o_documento(duplicado)}"
                 "Confira se não é a mesma pessoa antes de continuar.")
        return redirect_msg(f"/clientes/{cliente_id}", f"{texto} {aviso_do_documento}" if aviso_do_documento else texto, "warning")
    return redirect_msg(f"/clientes/{cliente_id}", "Cliente cadastrado.")


@router.get("/{cliente_id}", response_class=HTMLResponse)
def detalhe(request: Request, cliente_id: int, pagina: int = 1):
    from app.main import templates
    conn = get_connection()
    cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not cliente:
        conn.close()
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")

    telefones_rows = conn.execute("SELECT * FROM cliente_telefones WHERE cliente_id=?", (cliente_id,)).fetchall()
    total_locacoes = conn.execute(
        "SELECT COUNT(*) c FROM locacoes WHERE cliente_id=?", (cliente_id,)
    ).fetchone()["c"]
    pagina = pagina_valida(pagina, total_locacoes, PAGE_SIZE)
    offset = (pagina - 1) * PAGE_SIZE
    # subquery (não JOIN) para não duplicar linhas de locações com vários relatórios
    locacoes = conn.execute(
        f"""SELECT l.*, (SELECT numero FROM relatorios_devolucao WHERE locacao_id=l.id ORDER BY id DESC LIMIT 1) AS numero_relatorio,
                  ({status_efetivo_sql('l')}) AS status_efetivo, ({sql_com_defeito('l')}) AS com_defeito
           FROM locacoes l
           WHERE l.cliente_id=? ORDER BY l.data_evento DESC, l.id DESC LIMIT ? OFFSET ?""",
        (cliente_id, PAGE_SIZE, offset),
    ).fetchall()
    contas = conn.execute(
        "SELECT * FROM contas_receber WHERE cliente_id=? ORDER BY vencimento DESC LIMIT 100", (cliente_id,)
    ).fetchall()
    pendencias = conn.execute(
        "SELECT * FROM revisao_pendente WHERE entidade_tipo='cliente' AND entidade_id=? AND resolvido=0",
        (cliente_id,),
    ).fetchall()
    uniao = uniao_do_cadastro_que_saiu(conn, cliente_id)         # este cadastro foi unido a outro pela Fila de revisão? a ficha avisa e oferece desfazer
    # saldo (valor menos o já pago) — a mesma conta de total_em_aberto/saldo_receber_por_cliente, já
    # usada na lista de Clientes; somar o valor cheio das contas (sem descontar valor_pago) mostrava
    # aqui um "em aberto" maior do que o real para qualquer cliente com pagamento parcial
    total_aberto = saldo_receber_por_cliente(conn).get(cliente_id, 0.0)
    # MEL-01 (revisão geral de 10/11/2026): o que ele tem agora (a mesma conta do documento "Equipamentos em campo") e, em cada contrato do histórico, o valor mostrado na lista de
    # Contratos e o que falta receber; a conta lançada à parte, sem contrato, não cai em nenhuma linha e vai numa nota (para as linhas fecharem com o cartão Financeiro)
    com_o_cliente = equipamentos_com_o_cliente(conn, cliente_id)
    valores = valores_de_exibicao(conn, locacoes)
    pendentes = saldos_a_receber_dos_contratos(conn, [l["id"] for l in locacoes])
    pendente_sem_contrato = reais(sum(
        max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0) for c in conn.execute(
            "SELECT valor, valor_pago FROM contas_receber WHERE cliente_id=? AND locacao_id IS NULL AND status IN ('aberto', 'parcial')", (cliente_id,)).fetchall()))
    conn.close()

    locacoes_linhas = []
    for l in locacoes:
        sistema = l["origem"] == "sistema"
        valor = valores.get(l["id"])
        locacoes_linhas.append({"row": l, "status_label": STATUS_LABELS.get(l["status_efetivo"], (l["status_operacional"], "pill-muted")),
                                # contrato antigo (da planilha) quase nunca tem valor nem conta a receber: "—"; se tiver conta em aberto, o pendente aparece (senão a soma não fecha com o cartão
                                # Financeiro). No contrato do sistema, R$ 0,00 é um valor de verdade (cortesia)
                                "valor": valor if (sistema and valor is not None) or valor else None,
                                "pendente": pendentes.get(l["id"])})

    telefones = []
    for t in telefones_rows:
        local, ddd, local_fmt, nota = partes_telefone(t["telefone"])
        telefones.append({
            "id": t["id"],
            "texto": t["telefone"],
            "whatsapp": link_whatsapp(ddd, local),
            # telefone sem a nota embutida (pra preencher o campo de edição do número
            # separado do campo "pessoa") — sem número reconhecível, edita o texto cru
            "numero_edit": formatar_telefone(ddd, local_fmt, None) if local_fmt else t["telefone"],
            "pessoa": nota or "",
        })

    ctx = base_ctx(request, "clientes")
    ctx.update({
        "cliente": cliente, "telefones": telefones, "locacoes_linhas": locacoes_linhas,
        "contas": contas, "pendencias": pendencias, "total_aberto": total_aberto, "uniao": uniao,
        "com_o_cliente": com_o_cliente, "pendente_sem_contrato": pendente_sem_contrato,
        "total_locacoes": total_locacoes, "pagina": pagina,
        "total_paginas": max(1, -(-total_locacoes // PAGE_SIZE)),
    })
    return templates.TemplateResponse(request, "clientes_detalhe.html", ctx)


@router.get("/{cliente_id}/editar", response_class=HTMLResponse)
def editar_form(request: Request, cliente_id: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "clientes", cliente_id)      # antes de ler o cadastro: se mudar no meio, o aviso sobra (nunca falta)
    cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    conn.close()
    if not cliente:  # sem isto a tela abria como "Novo cliente", e quem salvava criava um cadastro sem querer
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")
    ctx = base_ctx(request, "clientes")
    ctx["cliente"] = cliente
    ctx["versao"] = versao
    return templates.TemplateResponse(request, "clientes_form.html", ctx)


@router.post("/{cliente_id}/editar")
def editar_salvar(
    cliente_id: int, nome: str = Form(""), tipo_pessoa: str = Form("PENDENTE"),
    cpf_cnpj: str = Form(""), endereco: str = Form(""), cidade: str = Form(""), uf: str = Form(""),
    observacoes: str = Form(""), cep: str = Form(""), inscricao_identidade: str = Form(""), versao: str = Form(""), apelido: str = Form(None), request: Request = None,
):
    erro = (_validar_texto_do_cliente(nome, endereco, cidade, observacoes, apelido) or validar_tipo_pessoa(tipo_pessoa)
            or validar_documento(cpf_cnpj, tipo_pessoa) or validar_cep(cep) or validar_inscricao_identidade(inscricao_identidade))
    if not erro:
        erro, uf = validar_uf(uf)
    if erro:
        return redirect_msg(f"/clientes/{cliente_id}/editar", erro, "danger")
    cpf_cnpj_novo = formatar_documento(cpf_cnpj)          # com a pontuação de sempre, como os que vieram da planilha
    conn = get_connection()
    atual = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not atual:
        conn.close()
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")
    erro_obrigatorio = validar_dados_obrigatorios_do_cliente(tipo_pessoa, cpf_cnpj, endereco, atual)      # o que o cliente já tem não se apaga (o que ele não tinha, pode continuar em branco)
    if erro_obrigatorio:
        conn.close()
        return redirect_msg(f"/clientes/{cliente_id}/editar", erro_obrigatorio, "danger")
    if alterado_por_outra_pessoa(conn, "clientes", cliente_id, versao):
        return recusa_de_edicao_simultanea(conn, f"/clientes/{cliente_id}/editar", "Este cliente")
    duplicado = cadastro_com_mesmo_documento(conn, cpf_cnpj, excluir_id=cliente_id)
    # salvar o cadastro NÃO mexe na restrição nem no "ativo": a restrição vem da planilha ou é colocada sozinha
    # (aplicar_restricao_por_financeiro), e inativar/reativar é o botão vermelho no fim deste formulário
    apelido_novo = _texto_do_apelido(apelido)
    apelido_final = atual["apelido"] if apelido_novo is None else (apelido_novo or None)          # sem o campo no formulário, o apelido gravado fica como está
    conn.execute(
        """UPDATE clientes SET nome=?, apelido=?, tipo_pessoa=?, cpf_cnpj=?, inscricao_identidade=?, endereco=?, cidade=?, uf=?,
                                cep=?, observacoes=?, status_revisao='confirmado', atualizado_em=datetime('now','localtime')
           WHERE id=?""",
        (nome.strip(), apelido_final, tipo_pessoa, cpf_cnpj_novo, inscricao_identidade.strip() or None, endereco.strip() or None,
         cidade.strip() or None, uf.strip() or None, formatar_cep(cep), observacoes.strip() or None, cliente_id),
    )
    # cadastrar o CPF/CNPJ que faltava resolve a pendência de migração "sem CPF/CNPJ com múltiplas
    # grafias de nome" sozinha — mesmo padrão já usado em equipamentos.editar_salvar para o preço de venda
    if atual and not atual["cpf_cnpj"] and cpf_cnpj_novo:
        marcar_pendencias_resolvidas(conn, "entidade_tipo='cliente' AND entidade_id=?", (cliente_id,))
    mudou = o_que_mudou(atual, conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone(), _CAMPOS_DO_CLIENTE)
    conn.commit()
    conn.close()
    if mudou:
        anotar_na_atividade(request, "Cliente alterado por %s: %s (id %s); mudou: %s.", nome.strip(), cliente_id, mudou)
    aviso_do_documento = aviso_de_documento(cpf_cnpj)
    if duplicado or aviso_do_documento:
        texto = ("Dados atualizados." if not duplicado else
                 f"Dados atualizados. Atenção: {_quem_ja_tem_o_documento(duplicado, 'outro')}"
                 "Confira se não é a mesma pessoa.")
        return redirect_msg(f"/clientes/{cliente_id}", f"{texto} {aviso_do_documento}" if aviso_do_documento else texto, "warning")
    return redirect_msg(f"/clientes/{cliente_id}", "Dados atualizados.")


@router.post("/{cliente_id}/inativar")
def inativar(cliente_id: int, request: Request = None):
    conn = get_connection()
    row = conn.execute("SELECT nome, ativo FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not row:
        conn.close()
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")
    novo = 0 if row["ativo"] else 1
    conn.execute("UPDATE clientes SET ativo=? WHERE id=?", (novo, cliente_id))
    conn.commit()
    conn.close()
    anotar_na_atividade(request, f"Cliente {'reativado' if novo else 'inativado'} por %s: %s (id %s).", row["nome"], cliente_id)
    return redirect_msg(f"/clientes/{cliente_id}", "Cliente reativado." if novo else "Cliente inativado.")


@router.post("/{cliente_id}/liberar-restricao")
def liberar_restricao(request: Request, cliente_id: int, motivo: str = Form(""), reativar: str = Form("")):
    """Tira a restrição ("não alugar novamente") do cliente: a restrição entra sozinha (contrato não recebido ou não devolvido) ou veio da planilha, e o cliente que voltou a
    ser bom pagador precisa poder ser liberado (decisão do dono em 13/10/2026). O motivo é obrigatório e fica na Atividade, com quem liberou e qual era a restrição. Com
    `reativar`, o cliente também volta a ser ativo (a restrição automática o tinha inativado); sem, continua como estava e o botão Reativar da ficha faz isso depois."""
    voltar = f"/clientes/{cliente_id}"
    motivo = " ".join((motivo or "").split())
    if not motivo:
        return redirect_msg(voltar, "Explique o motivo da liberação: ele é obrigatório e fica registrado.", "danger")
    if len(motivo) > LIMITE_MOTIVO:
        return redirect_msg(voltar, f"O motivo está com {len(motivo)} caracteres; o máximo é {LIMITE_MOTIVO}. Escreva de forma mais curta.", "danger")
    conn = get_connection()
    cliente = conn.execute("SELECT id, nome, ativo, restricao, restricao_motivo FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not cliente:
        conn.close()
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")
    if not cliente["restricao"]:
        conn.close()
        return redirect_msg(voltar, "Este cliente não tem restrição.", "warning")
    reativa = marcou(reativar) and not cliente["ativo"]
    conn.execute(
        "UPDATE clientes SET restricao=0, restricao_motivo=NULL, ativo=?, atualizado_em=datetime('now','localtime') WHERE id=?",
        (1 if (reativa or cliente["ativo"]) else 0, cliente_id),
    )
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning(
        "[ATIVIDADE] Restrição do cliente %s (id %s) liberada por %s. Restrição anterior: %s. Motivo da liberação: %s.%s",
        cliente["nome"], cliente_id, getattr(request.state, "usuario", None), cliente["restricao_motivo"] or "sem motivo registrado", motivo,
        " Cliente reativado." if reativa else "",
    )
    texto = "Restrição liberada."
    if reativa:
        texto += " O cliente foi reativado."
    elif not cliente["ativo"]:
        texto += " O cliente continua inativo: use Reativar para ele voltar a alugar."
    return redirect_msg(voltar, texto)


def _telefone_nao_encontrado(conn, cliente_id, telefone_id=None):
    """Resposta de "não encontrado" das rotas de telefone, ou None se o cliente (e o telefone, quando informado) existem.
    Sem isto, mexer num telefone que outro computador já apagou dizia "Telefone removido" ou "atualizado" sem ter feito nada."""
    if not conn.execute("SELECT 1 FROM clientes WHERE id=?", (cliente_id,)).fetchone():
        conn.close()
        return redirect_msg("/clientes", "Cliente não encontrado. Volte à lista e abra de novo.", "danger")
    if telefone_id is not None and not conn.execute(
        "SELECT 1 FROM cliente_telefones WHERE id=? AND cliente_id=?", (telefone_id, cliente_id)
    ).fetchone():
        conn.close()
        return redirect_msg(f"/clientes/{cliente_id}", "Telefone não encontrado. Volte à lista e abra de novo.", "danger")
    return None


def _anotar_telefone(request, o_que, conn, cliente_id, telefone):
    nome = conn.execute("SELECT nome FROM clientes WHERE id=?", (cliente_id,)).fetchone()["nome"]
    anotar_na_atividade(request, f"Telefone {o_que} por %s: final %s, do cliente %s (id %s).", (ultimos_digitos_do_telefone(telefone) or telefone.strip())[-4:], nome, cliente_id)


@router.post("/{cliente_id}/telefone")
def add_telefone(cliente_id: int, telefone: str = Form(...), pessoa: str = Form(""), request: Request = None):
    if not telefone.strip():
        return redirect_msg(f"/clientes/{cliente_id}", "Informe um telefone.", "danger")
    erro = validar_telefone(telefone) or validar_tamanho(pessoa, "O nome de quem atende o telefone", LIMITE_NOME)
    if erro:
        return redirect_msg(f"/clientes/{cliente_id}", erro, "danger")
    conn = get_connection()
    nao_encontrado = _telefone_nao_encontrado(conn, cliente_id)
    if nao_encontrado:
        return nao_encontrado
    salvar_telefone(conn, cliente_id, telefone, pessoa)
    conn.commit()
    _anotar_telefone(request, "incluído", conn, cliente_id, telefone)
    conn.close()
    return redirect_msg(f"/clientes/{cliente_id}", "Telefone adicionado.")


@router.post("/{cliente_id}/telefone/{telefone_id}/editar")
def editar_telefone(cliente_id: int, telefone_id: int, telefone: str = Form(...), pessoa: str = Form(""), request: Request = None):
    if not telefone.strip():
        return redirect_msg(f"/clientes/{cliente_id}", "Informe um telefone.", "danger")
    erro = validar_telefone(telefone) or validar_tamanho(pessoa, "O nome de quem atende o telefone", LIMITE_NOME)
    if erro:
        return redirect_msg(f"/clientes/{cliente_id}", erro, "danger")
    conn = get_connection()
    nao_encontrado = _telefone_nao_encontrado(conn, cliente_id, telefone_id)
    if nao_encontrado:
        return nao_encontrado
    _, ddd, local_fmt, nota_embutida = partes_telefone(telefone)
    nota = pessoa.strip() or nota_embutida
    final = formatar_telefone(ddd, local_fmt, nota) if local_fmt else telefone.strip()
    mudou = conn.execute("UPDATE cliente_telefones SET telefone=? WHERE id=? AND cliente_id=? AND telefone<>?", (final, telefone_id, cliente_id, final)).rowcount
    conn.commit()
    if mudou:
        _anotar_telefone(request, "alterado", conn, cliente_id, telefone)
    conn.close()
    return redirect_msg(f"/clientes/{cliente_id}", "Telefone atualizado.")


@router.post("/{cliente_id}/telefone/{telefone_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def excluir_telefone(request: Request, cliente_id: int, telefone_id: int):
    conn = get_connection()
    nao_encontrado = _telefone_nao_encontrado(conn, cliente_id, telefone_id)
    if nao_encontrado:
        return nao_encontrado
    apagado = conn.execute("SELECT t.telefone, c.nome FROM cliente_telefones t JOIN clientes c ON c.id=t.cliente_id WHERE t.id=?", (telefone_id,)).fetchone()
    conn.execute("DELETE FROM cliente_telefones WHERE id=? AND cliente_id=?", (telefone_id, cliente_id))
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning("[ATIVIDADE] Telefone excluído por %s: final %s, do cliente %s (id %s).", getattr(request.state, "usuario", None), (apagado["telefone"] or "")[-4:], apagado["nome"], cliente_id)
    return redirect_msg(f"/clientes/{cliente_id}", "Telefone excluído.")
