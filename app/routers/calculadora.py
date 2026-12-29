import sqlite3

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse

from app import manutencao as manut
from app.database import get_connection
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.dinheiro import arredondar, centavos, excede, somar
from app.validacao import (
    DIAS_A_FRENTE_DO_INICIO_DO_CONTRATO, LIMITE_CODIGO, LIMITE_ENDERECO, LIMITE_NOME, LIMITE_OBSERVACOES, data_alem_do_limite, data_anterior, texto_de_varias_linhas,
    ultimo_dia_sem_confirmar, validar_data_hora, validar_modo_de_entrega, validar_textos, validar_uf,
)
from app.utils import (
    base_ctx, redirect_msg, json_para_tela, PERIODOS, calcular_valor_item, recalcular_valor_total_contrato, snapshot_precos, recalcular_cobranca_do_contrato,
    equip_json_com_uso, calcular_saldo_locacao, acompanhar_vencimento, validar_patrimonios, unidades_para_selecao, verificar_restricao_do_cliente, gravar_excecao_de_restricao, somar_excecao_de_restricao,
    aplicar_restricao_por_financeiro,
    validar_valores_do_contrato, DESCONTO_ALTO_PERCENTUAL, pagamento_registrado_no_contrato, fmt_moeda, fmt_data_hora, valor_do_contrato_com,
    recusa_parcelas_acima_do_contrato, contrato_totalmente_devolvido, marcou, validar_estoque, registrar_excecao_de_estoque,
    contar_devolucoes_cobradas, locacao_com_cliente, acessorios_do_contrato, acessorios_para_a_calculadora, ler_acessorios_do_formulario, gravar_acessorios,
)

router = APIRouter(prefix="/calculadora")


def _aviso_cliente_inativo(cliente) -> str:
    """Cliente inativo não recebe contrato novo: primeiro se reativa o cliente (botão Reativar, na ficha dele)."""
    return f'"{cliente["nome"]}" está inativo. Reative o cliente para alugar.'


def _validar_datas_do_contrato(data_hora_inicio, data_hora_termino_prevista):
    """Início e término previsto do contrato: têm de ser dias que existem, com o ano entre 2000 e 2100 (o campo de
    data do navegador impede 30/02, mas uma data colada ou um pedido de outro lugar passava, e depois a devolução do
    contrato dava erro). Campo vazio volta None: quem chama já avisa "informe a data". Retorna
    (mensagem de erro, início, término) ou (None, início, término) já no formato do banco."""
    erro, inicio = validar_data_hora(data_hora_inicio, "O início do contrato")
    if erro:
        return erro, None, None
    erro, termino = validar_data_hora(data_hora_termino_prevista, "O término previsto")
    if erro:
        return erro, None, None
    return None, inicio, termino


def _recusar_inicio_distante(voltar, inicio, confirmou, inicio_gravado=None):
    """O início do contrato mais de 1 ano à frente de hoje (quase sempre o ano digitado errado, 2062 em vez de 2026) só vale com a confirmação da pessoa. Ao editar, o início que o
    contrato já tinha não pede de novo. Retorna a resposta de recusa, ou None se pode seguir."""
    if not data_alem_do_limite(inicio, DIAS_A_FRENTE_DO_INICIO_DO_CONTRATO) or marcou(confirmou) or (inicio_gravado and inicio_gravado[:16] == inicio[:16]):
        return None
    return redirect_msg(
        voltar,
        f"O início do contrato ({fmt_data_hora(inicio)}) está mais de 1 ano à frente de hoje. Confira o ano. Se a data está certa, salve de novo e confirme na janela que aparece.",
        "danger")


def _montar_endereco_obra(rua, bairro, cidade, uf):
    """Junta os 4 subcampos do formulário num único texto salvo em locacoes.endereco_evento —
    sem mudar o banco, então a busca por "Obra/local" e qualquer tela que já usa esse campo
    continuam funcionando como antes."""
    rua, bairro, cidade, uf = (rua or "").strip(), (bairro or "").strip(), (cidade or "").strip(), (uf or "").strip()
    linha1 = ", ".join(p for p in (rua, bairro) if p)
    linha2 = "/".join(p for p in (cidade, uf) if p)
    return " — ".join(p for p in (linha1, linha2) if p) or None


def _dividir_endereco_obra(endereco):
    """O inverso de _montar_endereco_obra, para reabrir os 4 subcampos ao editar um contrato já
    salvo. Um endereço que não foi montado por esse formulário (texto livre antigo, ou de uma
    locação migrada) cai inteiro no campo "Rua e número", sem perder nada."""
    endereco = (endereco or "").strip()
    if not endereco:
        return {"rua": "", "bairro": "", "cidade": "", "uf": ""}
    linha1, separador, linha2 = endereco.partition(" — ")
    if not separador:
        return {"rua": endereco, "bairro": "", "cidade": "", "uf": ""}
    # rpartition, não partition: a rua (rua + número, ex. "Rua dos Ipês, 75") pode ter vírgula
    # própria — o bairro é que fica isolado depois da ÚLTIMA vírgula
    if ", " in linha1:
        rua, _, bairro = linha1.rpartition(", ")
    else:
        rua, bairro = linha1, ""
    cidade, _, uf = linha2.partition("/")
    return {"rua": rua.strip(), "bairro": bairro.strip(), "cidade": cidade.strip(), "uf": uf.strip()}


def _processar_itens(conn, equipamento_id, quantidade, periodo, numero_controle=None):
    """Recalcula os itens/valores no servidor a partir do catálogo atual — nunca
    confia em valores vindos do formulário. O número de controle (inventário/patrimônio
    do equipamento físico enviado) é sempre opcional, para qualquer tipo de item.

    Retorna (itens, subtotal, erro). Uma linha com equipamento que não existe é uma linha em branco e é ignorada; uma linha com equipamento e
    quantidade ou período inválidos RECUSA o contrato todo, dizendo qual é (antes a quantidade negativa sumia em silêncio e o período
    "abc" criava o item com valor R$ 0,00)."""
    equipamentos_cache = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM equipamentos").fetchall()}
    numero_controle = numero_controle or []
    subtotal = 0.0
    itens_calc = []
    for i, (eq_id, qtd, per) in enumerate(zip(equipamento_id, quantidade, periodo)):
        equip = equipamentos_cache.get(eq_id)
        if not equip:
            continue
        if qtd < 0:
            return [], 0.0, f'O item "{equip["nome"]}" está com a quantidade {qtd}; use um número inteiro de 1 em diante. Corrija e salve de novo.'
        if qtd == 0:
            continue  # quantidade zero: linha vazia
        if per not in PERIODOS:
            return [], 0.0, f'O item "{equip["nome"]}" está com um período inválido. Escolha diária, semana, quinzena ou mês e salve de novo.'
        valor = calcular_valor_item(equip, qtd, per)
        subtotal += valor
        numero = (numero_controle[i].strip() or None) if i < len(numero_controle) else None
        itens_calc.append((equip, qtd, per, valor, numero))
    return itens_calc, subtotal, None


def _validar_textos_do_contrato(numero_contrato, obra_rua, obra_bairro, obra_cidade, obra_uf, excecao_motivo, numero_controle, observacoes=""):
    """Tamanho dos textos do contrato (número até 40 caracteres, rua 200, bairro e cidade 120, motivo da exceção 200, observações 500, número de controle de
    cada item 40) e a UF da obra (uma das 27 siglas, ou em branco). Retorna (mensagem de erro, UF em maiúscula)."""
    erro = validar_textos(
        ("O número do contrato", numero_contrato, LIMITE_CODIGO), ("A rua e o número da obra", obra_rua, LIMITE_ENDERECO),
        ("O bairro da obra", obra_bairro, LIMITE_NOME), ("A cidade da obra", obra_cidade, LIMITE_NOME),
        ("O motivo da exceção", excecao_motivo, LIMITE_ENDERECO), ("O campo observações", observacoes, LIMITE_OBSERVACOES),
    )
    for numero in (numero_controle if isinstance(numero_controle, (list, tuple)) else []):
        erro = erro or validar_textos(("O número de controle", numero, LIMITE_CODIGO))
    if erro:
        return erro, None
    return validar_uf(obra_uf, "A UF da obra")


@router.get("", response_class=HTMLResponse)
def form(request: Request, cliente_id: int = None, locacao_id: int = None):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "locacoes", locacao_id) if locacao_id else ""      # antes de ler o contrato (ver a tela de cliente)

    cliente = None
    locacao = None
    itens = []
    devolucoes_cobradas = 0

    if locacao_id:
        locacao = locacao_com_cliente(conn, locacao_id)
        if not locacao or locacao["origem"] != "sistema":
            conn.close()
            return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo." if not locacao else "Este contrato veio da planilha antiga e só aceita correção de número, data e observações, na tela dele.", "danger")
        cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (locacao["cliente_id"],)).fetchone()
        protegidos = _itens_protegidos(conn, locacao_id)
        devolucoes_cobradas = contar_devolucoes_cobradas(conn, locacao_id)
        contratado = {s["item_id"]: s["contratado"] for s in calcular_saldo_locacao(conn, locacao_id)[0]}
        # protegido = já tem movimentação em relatório: aparece só para leitura; "contratado" inclui remessas
        itens = [
            dict(i, protegido=i["id"] in protegidos, contratado=contratado.get(i["id"], i["quantidade"]))
            for i in conn.execute("SELECT * FROM locacao_itens WHERE locacao_id=? ORDER BY id", (locacao_id,)).fetchall()
        ]
    elif cliente_id:
        cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
        if cliente and not cliente["ativo"]:
            conn.close()
            return redirect_msg(f"/clientes/{cliente_id}", _aviso_cliente_inativo(cliente), "danger")

    # catálogo de locação + qualquer equipamento já usado neste contrato (mesmo que tenha sido
    # inativado depois) — senão a linha dele cairia em outro equipamento sem ninguém perceber
    usados = sorted({i["equipamento_id"] for i in itens if i["equipamento_id"]})
    extra = f" OR id IN ({','.join('?' * len(usados))})" if usados else ""
    equipamentos = conn.execute(
        f"SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND (status != 'inativo'{extra}) ORDER BY categoria, nome",
        usados,
    ).fetchall()

    equip_json = equip_json_com_uso(conn, equipamentos, excluir_locacao_id=locacao_id)
    # acessórios (preço único): o catálogo para escolher e, ao editar, as linhas que o contrato já tem
    acessorios_catalogo = acessorios_para_a_calculadora(conn, locacao_id)
    acessorios_json = json_para_tela(acessorios_catalogo)
    acessorios_existentes_json = json_para_tela([dict(a) for a in acessorios_do_contrato(conn, locacao_id)] if locacao else [])
    parados_json = json_para_tela(manut.patrimonios_bloqueados(conn))
    # unidades (patrimônios) de cada equipamento, com quem está livre: alimenta a lista de escolha do
    # nº de patrimônio. Ao editar, as unidades do próprio contrato contam como livres para ele.
    unidades_json = json_para_tela(unidades_para_selecao(conn, excluir_locacao_id=locacao_id))
    conn.close()

    itens_json = json_para_tela(itens)

    # sem item próprio no menu (o acesso é pelo botão "+ Novo contrato" dentro de Contratos):
    # destaca "Contratos" como aba ativa enquanto o usuário está aqui
    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "equipamentos": equipamentos, "equip_json": equip_json, "cliente": cliente,
        "tem_acessorios": bool(acessorios_catalogo), "acessorios_json": acessorios_json, "acessorios_existentes_json": acessorios_existentes_json,
        "locacao": locacao, "itens_json": itens_json, "parados_json": parados_json,
        "unidades_json": unidades_json, "desconto_alto": DESCONTO_ALTO_PERCENTUAL, "limite_inicio_sem_confirmar": ultimo_dia_sem_confirmar(DIAS_A_FRENTE_DO_INICIO_DO_CONTRATO),
        "devolucoes_cobradas": devolucoes_cobradas,
        "obra": _dividir_endereco_obra(locacao["endereco_evento"] if locacao else None), "versao": versao,
    })
    return templates.TemplateResponse(request, "calculadora.html", ctx)


def _conferir_o_novo_contrato(conn, usuario, cliente_id, numero_contrato, data_hora_inicio, data_hora_termino_prevista, excecao_restricao, excecao_motivo,
                              confirmar_inicio_distante=""):
    """As conferências de um contrato novo, na ordem (a primeira que falha dá a mensagem): o cliente existe e está ativo, a restrição dele, o número
    do contrato, as datas e o número ainda livre. Retorna (resposta de recusa ou None, cliente, exceção de restrição, início, término previsto)."""
    cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not cliente:
        return redirect_msg("/calculadora", "Selecione um cliente válido antes de gerar o contrato.", "danger"), None, None, None, None

    # cliente inativo não recebe contrato novo (vem antes da restrição: um cliente restrito e inativo é reativado
    # primeiro e só então cai na autorização da exceção)
    if not cliente["ativo"]:
        return redirect_msg(f"/clientes/{cliente_id}", _aviso_cliente_inativo(cliente), "danger"), None, None, None, None

    # cliente com restrição só recebe contrato com uma exceção autorizada (registrada no contrato)
    erro_restricao, excecao = verificar_restricao_do_cliente(conn, cliente_id, bool(excecao_restricao), excecao_motivo, usuario)
    if erro_restricao:
        return redirect_msg(f"/calculadora?cliente_id={cliente_id}", erro_restricao, "danger"), None, None, None, None

    if not numero_contrato:
        return redirect_msg("/calculadora", "Número do contrato é obrigatório.", "danger"), None, None, None, None

    erro_data, inicio, termino_previsto = _validar_datas_do_contrato(data_hora_inicio, data_hora_termino_prevista)
    if erro_data:
        return redirect_msg("/calculadora", erro_data, "danger"), None, None, None, None

    if not inicio or not termino_previsto:
        return redirect_msg("/calculadora", "Informe a data/hora de início e o término previsto do contrato.", "danger"), None, None, None, None

    if termino_previsto <= inicio:
        return redirect_msg("/calculadora", "O término previsto deve ser depois do início.", "danger"), None, None, None, None

    recusa = _recusar_inicio_distante("/calculadora", inicio, confirmar_inicio_distante)
    if recusa is not None:
        return recusa, None, None, None, None

    contrato_em_uso = conn.execute(
        "SELECT id FROM locacoes WHERE origem='sistema' AND numero_contrato=?", (numero_contrato,)
    ).fetchone()
    if contrato_em_uso:
        return redirect_msg("/calculadora", f'O número de contrato "{numero_contrato}" já está em uso por outro contrato.', "danger"), None, None, None, None
    return None, cliente, excecao, inicio, termino_previsto


def _conferir_os_itens_do_novo_contrato(conn, cliente_id, equipamento_id, quantidade, periodo, numero_controle, confirmar_estoque, motivo_estoque):
    """Os itens de um contrato novo, na ordem: valores recalculados no servidor, patrimônio, manutenção e estoque livre.
    Retorna (resposta de recusa ou None, itens, subtotal, exceção de estoque)."""
    itens_calc, subtotal, erro_itens = _processar_itens(conn, equipamento_id, quantidade, periodo, numero_controle)
    if erro_itens:
        return redirect_msg("/calculadora", erro_itens, "danger"), None, None, None
    if not itens_calc:
        return redirect_msg("/calculadora", "Adicione ao menos um item válido.", "danger"), None, None, None

    # o patrimônio tem de ser uma unidade cadastrada, do equipamento certo e livre (não pode estar com
    # outro cliente nem repetido neste contrato)
    erro_patrimonio = validar_patrimonios(
        conn, [{"equipamento_id": eq["id"], "numero": numero, "quantidade": qtd} for eq, qtd, _p, _v, numero in itens_calc]
    )
    if erro_patrimonio:
        return redirect_msg("/calculadora", erro_patrimonio, "danger"), None, None, None

    # equipamento (ou unidade) parado por manutenção não pode entrar em locação nova
    bloqueio = manut.validar_disponibilidade(conn, [(eq["id"], numero) for eq, _q, _p, _v, numero in itens_calc])
    if bloqueio:
        return redirect_msg("/calculadora", bloqueio, "danger"), None, None, None

    # contrato acima do estoque livre: bloqueado, a não ser com a exceção confirmada (caixa + motivo), que fica registrada na Atividade
    pedidos = {}
    for eq, qtd, _p, _v, _n in itens_calc:
        pedidos[eq["id"]] = pedidos.get(eq["id"], 0) + qtd
    erro_estoque, excecao_estoque = validar_estoque(conn, pedidos, marcou(confirmar_estoque), motivo_estoque)
    if erro_estoque:
        return redirect_msg(f"/calculadora?cliente_id={cliente_id}&estoque=1", erro_estoque, "danger"), None, None, None
    return None, itens_calc, subtotal, excecao_estoque


def _gravar_o_novo_contrato(conn, cliente, cliente_id, numero_contrato, inicio, termino_previsto, endereco_evento, total, desconto, acrescimo, frete, excecao, itens_calc,
                            acessorios=(), observacoes=None, entrega=None):
    """Grava o contrato novo, os itens, os acessórios e a conta a receber dele (sem confirmar: quem chama dá o commit). Retorna (resposta de recusa ou None, id do contrato)."""
    try:
        cur = conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, tipo_documento, data_evento,
                                      data_hora_inicio, data_devolucao_prevista, endereco_evento, entrega, status_operacional,
                                      status_financeiro, valor_total, valor_original, desconto, acrescimo, frete,
                                      origem, status_revisao, excecao_restricao_por, excecao_restricao_motivo,
                                      excecao_restricao_em)
               VALUES (?, ?, 'contrato', ?, ?, ?, ?, ?, 'aberto', 'pendente', ?, ?, ?, ?, ?, 'sistema', 'confirmado', ?, ?, ?)""",
            (cliente_id, numero_contrato, inicio[:10], inicio, termino_previsto, endereco_evento, entrega,
             total, total, desconto or 0, acrescimo or 0, frete or 0,
             excecao["por"] if excecao else None, excecao["motivo"] if excecao else None, excecao["em"] if excecao else None),
        )
    except sqlite3.IntegrityError:
        # a checagem lá em cima (SELECT) não impede dois computadores gravando ao mesmo tempo o
        # mesmo número — quem chega por último cai aqui, protegido pelo índice único do banco
        conn.rollback()
        return redirect_msg("/calculadora", f'O número de contrato "{numero_contrato}" já está em uso por outro contrato.', "danger"), None
    locacao_id = cur.lastrowid
    if excecao:
        from app.main import logger
        logger.warning(
            "[ATIVIDADE] Exceção de restrição autorizada por %s: contrato %s, cliente %s (id %s). Motivo: %s",
            excecao["por"], numero_contrato, cliente["nome"], cliente_id, excecao["motivo"],
        )
    numero_sistema = f"LOC-{locacao_id:06d}"
    conn.execute("UPDATE locacoes SET numero_sistema=?, observacoes=? WHERE id=?", (numero_sistema, observacoes, locacao_id))

    for equip, qtd, per, valor, numero in itens_calc:
        conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo,
                                           valor_unitario, valor_calculado, numero_controle, precos_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (locacao_id, equip["id"], equip["nome"], qtd, per, equip.get(f"preco_{per}"), valor, numero,
             snapshot_precos(equip)),
        )
    if acessorios:
        gravar_acessorios(conn, locacao_id, acessorios)

    # gera a conta a receber espelhada no Financeiro assim que o contrato nasce
    # (ver sincronizar_conta_receber_contrato, chamada por dentro desta função)
    recalcular_valor_total_contrato(conn, locacao_id)
    return None, locacao_id


@router.post("/gerar")
def gerar(
    request: Request,
    cliente_id: int = Form(...),
    numero_contrato: str = Form(...),
    entrega: str = Form(""),
    obra_rua: str = Form(""), obra_bairro: str = Form(""), obra_cidade: str = Form(""), obra_uf: str = Form(""),
    data_hora_inicio: str = Form(...),
    data_hora_termino_prevista: str = Form(...),
    desconto: float = Form(0),
    acrescimo: float = Form(0),
    frete: float = Form(0),
    equipamento_id: list[int] = Form(...),
    quantidade: list[int] = Form(...),
    periodo: list[str] = Form(...),
    numero_controle: list[str] = Form([]),
    acessorio_id: list[str] = Form([]), acessorio_qtd: list[str] = Form([]),
    excecao_restricao: str = Form(""), excecao_motivo: str = Form(""), confirmar_desconto: str = Form(""),
    confirmar_estoque: str = Form(""), motivo_estoque: str = Form(""), observacoes: str = Form(""), confirmar_inicio_distante: str = Form(""),
):
    numero_contrato = numero_contrato.strip()
    observacoes = texto_de_varias_linhas(observacoes)
    erro_texto, obra_uf = _validar_textos_do_contrato(numero_contrato, obra_rua, obra_bairro, obra_cidade, obra_uf, excecao_motivo, numero_controle, observacoes)
    if erro_texto:
        return redirect_msg("/calculadora", erro_texto, "danger")
    erro_entrega, entrega = validar_modo_de_entrega(entrega)
    if erro_entrega:
        return redirect_msg("/calculadora", erro_entrega, "danger")
    endereco_evento = _montar_endereco_obra(obra_rua, obra_bairro, obra_cidade, obra_uf)

    conn = get_connection()
    usuario = getattr(request.state, "usuario", None)
    resposta, cliente, excecao, inicio, termino_previsto = _conferir_o_novo_contrato(
        conn, usuario, cliente_id, numero_contrato, data_hora_inicio, data_hora_termino_prevista, excecao_restricao, excecao_motivo, confirmar_inicio_distante)
    if resposta is not None:
        conn.close()
        return resposta
    resposta, itens_calc, subtotal, excecao_estoque = _conferir_os_itens_do_novo_contrato(
        conn, cliente_id, equipamento_id, quantidade, periodo, numero_controle, confirmar_estoque, motivo_estoque)
    if resposta is not None:
        conn.close()
        return resposta

    # acessórios (preço único): conferidos e calculados aqui, e somados ao valor dos itens para o desconto e o total
    erro_acessorios, acessorios, total_acessorios = ler_acessorios_do_formulario(conn, acessorio_id, acessorio_qtd)
    if erro_acessorios:
        conn.close()
        return redirect_msg(f"/calculadora?cliente_id={cliente_id}", erro_acessorios, "danger")
    # desconto, acréscimo e frete: nunca negativos, o total nunca abaixo de zero e desconto alto só com confirmação
    erro_valores, total = validar_valores_do_contrato(somar([subtotal, total_acessorios]), desconto, acrescimo, frete, bool(confirmar_desconto))
    if erro_valores:
        conn.close()
        return redirect_msg(f"/calculadora?cliente_id={cliente_id}", erro_valores, "danger")
    desconto, acrescimo, frete = arredondar(desconto or 0), arredondar(acrescimo or 0), arredondar(frete or 0)  # centavos

    resposta, locacao_id = _gravar_o_novo_contrato(
        conn, cliente, cliente_id, numero_contrato, inicio, termino_previsto, endereco_evento, total, desconto, acrescimo, frete, excecao, itens_calc, acessorios,
        observacoes.strip() or None, entrega=entrega)
    if resposta is not None:
        conn.close()
        return resposta
    conn.commit()
    conn.close()
    if excecao_estoque:
        registrar_excecao_de_estoque(usuario, f"Contrato {numero_contrato}", excecao_estoque)
    return redirect_msg(
        f"/locacoes/{locacao_id}",
        "Contrato gerado com sucesso. Remessas, devoluções e trocas são lançadas aqui na tela do contrato, em \"+ Novo relatório\".",
    )


def _itens_protegidos(conn, locacao_id):
    """Itens que a Calculadora não pode mudar: os que já têm movimentação em algum relatório
    (remessa, devolução, troca...) — os relatórios apontam para o id do item, e o que mudou por
    eles só se ajusta por outro relatório —, os que entraram numa troca (não têm movimentação própria, mas
    os dias da peça que saiu são cobrados neles) e os que perderam o equipamento do catálogo."""
    return {
        r["id"] for r in conn.execute(
            """SELECT li.id FROM locacao_itens li
               WHERE li.locacao_id=? AND (li.equipamento_id IS NULL OR li.troca_relatorio_id IS NOT NULL
                     OR EXISTS (SELECT 1 FROM relatorio_movimentacoes rm WHERE rm.locacao_item_id=li.id))""",
            (locacao_id,),
        ).fetchall()
    }


def linhas_para_validar_patrimonio(existentes, plano):
    """As linhas do plano de edição no formato de validar_patrimonios. Só é conferida a linha nova ou
    a que mudou de equipamento, de patrimônio ou de quantidade: a que ficou igual entra só na conta de
    duplicidade (um contrato antigo, com texto livre no patrimônio, continua editável)."""
    linhas = []
    for iid, c in plano["atualizar"]:
        antes = existentes[iid]
        mudou = (c["numero_controle"] != antes["numero_controle"] or c["equipamento_id"] != antes["equipamento_id"]
                 or c["quantidade"] != antes["quantidade"])
        linhas.append({"equipamento_id": c["equipamento_id"], "numero": c["numero_controle"],
                       "quantidade": c["quantidade"], "conferir": mudou})
    for c in plano["inserir"]:
        linhas.append({"equipamento_id": c["equipamento_id"], "numero": c["numero_controle"],
                       "quantidade": c["quantidade"], "conferir": True})
    for iid, numero in plano["numeros"].items():  # itens com movimentação: só o patrimônio pode mudar
        antes = existentes[iid]
        linhas.append({"equipamento_id": antes["equipamento_id"], "numero": numero, "quantidade": 1,
                       "conferir": numero != antes["numero_controle"]})
    return linhas


def planejar_edicao_itens(existentes, protegidos, equipamentos, linhas):
    """Decide o que fazer com cada item ao editar um contrato, sem gravar nada.

    - item protegido (com movimentação em relatório): fica exatamente como está; só o número de
      controle pode ser corrigido. Continua no contrato mesmo que a tela não o envie;
    - item existente com o mesmo equipamento e o mesmo período: MANTÉM O PREÇO COMBINADO no
      contrato (valor_unitario gravado); só a quantidade recalcula em cima desse preço;
    - item existente com equipamento ou período diferente, ou linha nova: preço do catálogo de hoje;
    - item existente não protegido que sumiu do formulário: removido.

    `existentes`: {id: dict(locacao_itens)}; `protegidos`: ids; `equipamentos`: {id: dict(equipamentos)};
    `linhas`: [{"item_id" (ou None), "equipamento_id", "quantidade", "periodo", "numero"}].
    Retorna (erro, plano). O plano traz `subtotal` (soma dos itens que ficam) e as operações
    `atualizar`, `inserir`, `numeros` e `remover`."""
    atualizar, inserir, numeros, vistos = [], [], {}, set()
    subtotal = 0.0
    disponibilidade = []
    for linha in linhas:
        iid = linha["item_id"]
        existente = existentes.get(iid) if iid is not None else None
        if iid is not None and existente is None:
            return "Um dos itens não pertence a este contrato — recarregue a página e tente de novo.", None
        if existente is not None and iid in vistos:
            continue
        if existente is not None and iid in protegidos:
            vistos.add(iid)
            numeros[iid] = linha["numero"]
            continue
        equip = equipamentos.get(linha["equipamento_id"])
        qtd, per = linha["quantidade"], linha["periodo"]
        if equip and qtd < 0:
            return f'O item "{equip["nome"]}" está com a quantidade {qtd}; use um número inteiro de 1 em diante. Corrija e salve de novo.', None
        if not equip or qtd <= 0:
            continue  # linha vazia: se era um item existente, sai do contrato
        if per not in PERIODOS:
            return "Período inválido em um dos itens.", None
        travar = (
            existente is not None and existente["equipamento_id"] == equip["id"]
            and existente["periodo"] == per and existente["valor_unitario"] is not None
        )
        if travar:
            preco = existente["valor_unitario"]
            if qtd == existente["quantidade"] and existente["valor_calculado"] is not None:
                valor = existente["valor_calculado"]
            else:
                valor = calcular_valor_item({"tipo_precificacao": equip["tipo_precificacao"], f"preco_{per}": preco}, qtd, per)
        else:
            preco = equip.get(f"preco_{per}")
            valor = calcular_valor_item(equip, qtd, per)
        subtotal += valor
        disponibilidade.append((equip["id"], linha["numero"]))
        campos = {"equipamento_id": equip["id"], "quantidade": qtd, "periodo": per,
                  "valor_unitario": preco, "valor_calculado": valor, "numero_controle": linha["numero"],
                  "descricao_original": (existente["descricao_original"] if travar else equip["nome"]),
                  "precos_json": (existente.get("precos_json") if travar else snapshot_precos(equip)),
                  "preco_mantido": bool(travar)}
        if existente is not None:
            vistos.add(iid)
            atualizar.append((iid, campos))
        else:
            inserir.append(campos)
    for iid in protegidos:
        if iid in existentes:
            subtotal += existentes[iid]["valor_calculado"] or 0
    remover = [iid for iid in existentes if iid not in vistos and iid not in protegidos]
    if not (atualizar or inserir or any(i in existentes for i in protegidos)):
        return "Adicione ao menos um item válido.", None
    return None, {"subtotal": arredondar(subtotal), "atualizar": atualizar, "inserir": inserir, "numeros": numeros,
                  "remover": remover, "disponibilidade": disponibilidade}


def _conferir_cliente_da_edicao(conn, locacao_id, cliente_id, voltar, excecao_restricao, excecao_motivo, usuario):
    """Ao editar: o contrato é do sistema e o cliente existe; trocar o contrato para outro cliente segue a mesma regra de um contrato novo (ativo, sem
    restrição ou com exceção). Retorna (resposta de recusa ou None, contrato, cliente, exceção de restrição, se trocou de cliente)."""
    locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo." if not locacao else "Este contrato veio da planilha antiga e só aceita correção de número, data e observações, na tela dele.", "danger"), None, None, None, None

    cliente = conn.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not cliente:
        return redirect_msg(voltar, "Selecione um cliente válido.", "danger"), None, None, None, None

    # trocar o contrato para outro cliente segue a mesma regra de um contrato novo; se o cliente é o mesmo,
    # vale o que já estava registrado (o contrato antigo não é barrado porque o cliente foi restrito depois);
    # levar MAIS equipamento é outra história: ver _conferir_restricao_no_aumento
    excecao = None
    trocou_de_cliente = cliente_id != locacao["cliente_id"]
    if trocou_de_cliente and not cliente["ativo"]:
        return redirect_msg(voltar, _aviso_cliente_inativo(cliente), "danger"), None, None, None, None
    if trocou_de_cliente:
        erro_restricao, excecao = verificar_restricao_do_cliente(conn, cliente_id, bool(excecao_restricao), excecao_motivo, usuario)
        if erro_restricao:
            return redirect_msg(voltar, erro_restricao, "danger"), None, None, None, None
    return None, locacao, cliente, excecao, trocou_de_cliente


def _conferir_datas_e_numero_da_edicao(conn, locacao_id, voltar, numero_contrato, data_hora_inicio, data_hora_termino_prevista, confirmar_inicio_distante=""):
    """Ao editar: o número do contrato, as datas (início antes do término, e não depois de um relatório já lançado) e o número ainda livre.
    Retorna (resposta de recusa ou None, início, término previsto)."""
    if not numero_contrato:
        return redirect_msg(voltar, "Número do contrato é obrigatório.", "danger"), None, None

    erro_data, inicio, termino_previsto = _validar_datas_do_contrato(data_hora_inicio, data_hora_termino_prevista)
    if erro_data:
        return redirect_msg(voltar, erro_data, "danger"), None, None

    if not inicio or not termino_previsto or termino_previsto <= inicio:
        return redirect_msg(voltar, "A data de início ou a de término não existe. Digite dia, mês e ano.", "danger"), None, None

    gravado = conn.execute("SELECT data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    recusa = _recusar_inicio_distante(voltar, inicio, confirmar_inicio_distante, gravado["data_hora_inicio"] if gravado else None)
    if recusa is not None:
        return recusa, None, None

    # o início não pode passar de um relatório que já foi lançado: a devolução ficaria antes do contrato começar
    primeiro_relatorio = conn.execute(
        """SELECT numero, data_hora_devolucao FROM relatorios_devolucao WHERE locacao_id=?
           ORDER BY data_hora_devolucao LIMIT 1""", (locacao_id,)).fetchone()
    if primeiro_relatorio and data_anterior(primeiro_relatorio["data_hora_devolucao"], inicio):
        return redirect_msg(
            voltar,
            f"O início do contrato ({fmt_data_hora(inicio)}) não pode ficar depois do relatório "
            f'"{primeiro_relatorio["numero"]}" ({fmt_data_hora(primeiro_relatorio["data_hora_devolucao"])}), que já foi '
            "lançado. Corrija a data desse relatório primeiro.",
            "danger",
        ), None, None

    contrato_em_uso = conn.execute(
        "SELECT id FROM locacoes WHERE origem='sistema' AND numero_contrato=? AND id != ?",
        (numero_contrato, locacao_id),
    ).fetchone()
    if contrato_em_uso:
        return redirect_msg(voltar, f'O número de contrato "{numero_contrato}" já está em uso por outro contrato.', "danger"), None, None
    return None, inicio, termino_previsto


def _plano_da_edicao(conn, locacao_id, voltar, equipamento_id, quantidade, periodo, numero_controle, item_id):
    """Lê os itens do contrato e as linhas do formulário e decide o que fazer com cada um (ver planejar_edicao_itens), sem gravar.
    Retorna (resposta de recusa ou None, itens que existem, ids dos protegidos, plano)."""
    existentes = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()}
    protegidos = _itens_protegidos(conn, locacao_id)
    equipamentos = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM equipamentos").fetchall()}
    linhas = [
        {
            "item_id": int(item_id[i]) if i < len(item_id) and item_id[i].strip().isdigit() else None,
            "equipamento_id": eq_id, "quantidade": qtd, "periodo": per,
            "numero": (numero_controle[i].strip() or None) if i < len(numero_controle) else None,
        }
        for i, (eq_id, qtd, per) in enumerate(zip(equipamento_id, quantidade, periodo))
    ]
    erro, plano = planejar_edicao_itens(existentes, protegidos, equipamentos, linhas)
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None
    return None, existentes, protegidos, plano


def _aumento_de_pecas(existentes, protegidos, plano):
    """Quantas peças a mais de cada equipamento o contrato passa a ter (em relação ao que está gravado): {equipamento_id: aumento}. Reduzir ou manter não aparece."""
    antes, depois = {}, {}
    for it in existentes.values():
        antes[it["equipamento_id"]] = antes.get(it["equipamento_id"], 0) + (it["quantidade"] or 0)
    for iid in protegidos:
        if iid in existentes:
            depois[existentes[iid]["equipamento_id"]] = depois.get(existentes[iid]["equipamento_id"], 0) + (existentes[iid]["quantidade"] or 0)
    for campos in [c for _i, c in plano["atualizar"]] + plano["inserir"]:
        depois[campos["equipamento_id"]] = depois.get(campos["equipamento_id"], 0) + campos["quantidade"]
    return {eq: q - antes.get(eq, 0) for eq, q in depois.items() if q > antes.get(eq, 0)}


def _conferir_restricao_no_aumento(conn, cliente_id, voltar, aumento, excecao_restricao, excecao_motivo, usuario):
    """Ao editar sem trocar de cliente: um cliente com restrição só leva MAIS equipamento com a autorização e o motivo, como num contrato novo; o resto da edição não
    pede nada. Retorna (resposta de recusa ou None, exceção autorizada ou None)."""
    if not aumento:
        return None, None
    erro, excecao = verificar_restricao_do_cliente(conn, cliente_id, marcou(excecao_restricao), excecao_motivo, usuario)
    return (redirect_msg(voltar + "&restricao=1", erro, "danger") if erro else None), excecao


def _conferir_estoque_patrimonio_e_manutencao(conn, locacao_id, voltar, existentes, protegidos, plano, confirmar_estoque, motivo_estoque):
    """Ao editar, na ordem: estoque livre (só o AUMENTO de peças), patrimônios e equipamentos parados por manutenção.
    Retorna (resposta de recusa ou None, exceção de estoque)."""
    # só o AUMENTO de peças de cada equipamento (em relação ao contrato como está) precisa caber no estoque livre de agora; reduzir ou manter
    # nunca é barrado. Acima do livre: bloqueado, a não ser com a exceção confirmada (caixa + motivo), registrada na Atividade.
    aumento = _aumento_de_pecas(existentes, protegidos, plano)
    erro_estoque, excecao_estoque = validar_estoque(conn, aumento, marcou(confirmar_estoque), motivo_estoque)
    if erro_estoque:
        return redirect_msg(voltar + "&estoque=1", erro_estoque, "danger"), None

    # o patrimônio tem de ser uma unidade cadastrada, do equipamento certo e livre; as unidades que já
    # eram deste contrato não contam contra ele mesmo
    erro_patrimonio = validar_patrimonios(
        conn, linhas_para_validar_patrimonio(existentes, plano), ignorar_locacao_id=locacao_id
    )
    if erro_patrimonio:
        return redirect_msg(voltar, erro_patrimonio, "danger"), None

    # equipamento/unidade parado por manutenção não entra no contrato — mas o que já era
    # dele antes desta edição passa (senão não dava mais para ajustar datas de um contrato
    # cuja unidade quebrou depois de alugada), menos o equipamento que está AUMENTANDO.
    # O item com relatório só muda de unidade: a nova é conferida se ele ainda está com o cliente
    numeros_novos = {iid: n for iid, n in plano["numeros"].items() if n != existentes[iid]["numero_controle"]}
    com_o_cliente = {s["item_id"] for s in calcular_saldo_locacao(conn, locacao_id)[0] if s["em_posse"] > 0} if numeros_novos else set()
    bloqueio = manut.validar_disponibilidade(
        conn, plano["disponibilidade"] + [(existentes[iid]["equipamento_id"], n) for iid, n in numeros_novos.items() if iid in com_o_cliente],
        ignorar_patrimonios={r["numero_controle"] for r in existentes.values() if r["numero_controle"]},
        ignorar_equipamentos={r["equipamento_id"] for r in existentes.values()} - set(aumento),
    )
    if bloqueio:
        return redirect_msg(voltar, bloqueio, "danger"), None
    return None, excecao_estoque


def _conferir_valores_da_edicao(conn, locacao, locacao_id, voltar, plano, desconto, acrescimo, frete, confirmar_desconto, acessorios_total=0.0):
    """Ao editar, o novo total: desconto, acréscimo e frete válidos, não menor que o já pago e que cabe nas parcelas lançadas à mão. Os acessórios (preço único) somam
    ao valor dos itens. Retorna (resposta de recusa ou None, novo total)."""
    erro_valores, total = validar_valores_do_contrato(
        somar([plano["subtotal"], acessorios_total]), desconto, acrescimo, frete, bool(confirmar_desconto), desconto_atual=locacao["desconto"] or 0
    )
    if erro_valores:
        return redirect_msg(voltar, erro_valores, "danger"), None
    # o novo total nunca pode ficar abaixo do que já foi pago — mesmo tipo de inconsistência que o teto
    # de pagamento existe para evitar (achado 11), só que por um terceiro caminho: editar o contrato pra
    # um valor menor "esconderia" a sobra sem deixar rastro (sincronizar_conta_receber_contrato marcaria
    # a conta como "Pago" sem mais nada a receber, mesmo tendo dinheiro sem explicação). Recusa direta,
    # sem confirmação — a correção certa é ajustar o pagamento em excesso antes, não o contrato.
    pago = pagamento_registrado_no_contrato(conn, locacao_id)
    if excede(pago, total):
        return redirect_msg(
            voltar,
            f"Este contrato já tem {fmt_moeda(pago)} de pagamento registrado, e o novo valor "
            f"({fmt_moeda(total)}) ficaria abaixo disso. Corrija o valor pago no relatório ou no Financeiro "
            "antes de reduzir o contrato para esse total.",
            "danger",
        ), None
    # as parcelas lançadas à mão (contas à parte) também não podem passar do novo valor do contrato; num contrato já devolvido por
    # inteiro o valor das contas é o realizado nos relatórios, que esta edição não muda
    if not contrato_totalmente_devolvido(conn, locacao_id, locacao["status_operacional"]):
        erro_parcelas = recusa_parcelas_acima_do_contrato(conn, locacao_id, valor_do_contrato_com(conn, locacao_id, total), "editar")
        if erro_parcelas:
            return redirect_msg(voltar, erro_parcelas, "danger"), None
    return None, total


def _atualizar_o_contrato(conn, locacao_id, voltar, cliente, cliente_id, numero_contrato, inicio, termino_previsto, endereco_evento,
                          total, desconto, acrescimo, frete, trocou_de_cliente, excecao, observacoes=None, entrega=None):
    """Grava os dados do contrato e, se o cliente mudou, leva junto a exceção de restrição e as contas a receber. Retorna a resposta de recusa
    (número de contrato já usado por outro computador ao mesmo tempo) ou None."""
    try:
        conn.execute(
            """UPDATE locacoes SET cliente_id=?, numero_contrato=?, data_evento=?, data_hora_inicio=?,
                                    data_devolucao_prevista=?, endereco_evento=?, entrega=?, valor_original=?, desconto=?,
                                    acrescimo=?, frete=?, observacoes=?, atualizado_em=datetime('now','localtime')
               WHERE id=?""",
            (cliente_id, numero_contrato, inicio[:10], inicio, termino_previsto, endereco_evento, entrega,
             total, desconto or 0, acrescimo or 0, frete or 0, observacoes, locacao_id),
        )
    except sqlite3.IntegrityError:
        # a checagem lá em cima (SELECT) não impede dois computadores gravando ao mesmo tempo o
        # mesmo número — quem chega por último cai aqui, protegido pelo índice único do banco
        conn.rollback()
        return redirect_msg(voltar, f'O número de contrato "{numero_contrato}" já está em uso por outro contrato.', "danger")
    if trocou_de_cliente:
        # a exceção autorizada valia para o cliente anterior: troca junto (ou sai, se o novo não tem restrição)
        gravar_excecao_de_restricao(conn, locacao_id, excecao)
        # todas as contas do contrato acompanham o cliente novo — a automática já seguiria sozinha
        # (sincronizar_conta_receber_contrato, mais abaixo), mas uma parcela lançada à mão continuava
        # presa ao cliente antigo, sumindo do saldo dele e aparecendo com o nome errado na Inadimplência
        conn.execute(
            "UPDATE contas_receber SET cliente_id=? WHERE locacao_id=? AND status <> 'cancelado'",
            (cliente_id, locacao_id),
        )
        if excecao:
            from app.main import logger
            logger.warning(
                "[ATIVIDADE] Exceção de restrição autorizada por %s: contrato %s passou para o cliente %s (id %s). Motivo: %s",
                excecao["por"], numero_contrato, cliente["nome"], cliente_id, excecao["motivo"],
            )
    elif excecao:
        somar_excecao_de_restricao(conn, locacao_id, excecao, "aumento do contrato")
    return None


def _gravar_os_itens_da_edicao(conn, locacao_id, existentes, plano):
    """Aplica o plano aos itens: corrige o número de controle dos protegidos, remove, atualiza e insere."""
    # itens com movimentação em relatório: só o número de controle pode ser corrigido
    for iid, numero in plano["numeros"].items():
        if numero != existentes[iid]["numero_controle"]:
            conn.execute("UPDATE locacao_itens SET numero_controle=? WHERE id=?", (numero, iid))
    if plano["remover"]:
        marcas = ",".join("?" * len(plano["remover"]))
        conn.execute(f"DELETE FROM locacao_itens WHERE locacao_id=? AND id IN ({marcas})", [locacao_id] + plano["remover"])
    for iid, c in plano["atualizar"]:
        conn.execute(
            """UPDATE locacao_itens SET equipamento_id=?, descricao_original=?, quantidade=?, periodo=?,
                                        valor_unitario=?, valor_calculado=?, numero_controle=?, precos_json=? WHERE id=?""",
            (c["equipamento_id"], c["descricao_original"], c["quantidade"], c["periodo"], c["valor_unitario"],
             c["valor_calculado"], c["numero_controle"], c["precos_json"], iid),
        )
    for c in plano["inserir"]:
        conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo,
                                           valor_unitario, valor_calculado, numero_controle, precos_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (locacao_id, c["equipamento_id"], c["descricao_original"], c["quantidade"], c["periodo"],
             c["valor_unitario"], c["valor_calculado"], c["numero_controle"], c["precos_json"]),
        )


def _mensagem_da_edicao(valor_antes, total, n_devolucoes, inicio_mudou, cobranca_antes, cobranca_depois):
    """O aviso de sucesso: diz se o valor do contrato mudou e se a cobrança das devoluções já lançadas foi recalculada."""
    mensagem = "Contrato atualizado com sucesso."
    if valor_antes is not None and centavos(total) != centavos(valor_antes):
        mensagem += f" O valor do contrato mudou de {fmt_moeda(valor_antes)} para {fmt_moeda(total)}."
    if n_devolucoes and (inicio_mudou or centavos(cobranca_antes) != centavos(cobranca_depois)):
        alvo = "da devolução já lançada" if n_devolucoes == 1 else f"das {n_devolucoes} devoluções já lançadas"
        mensagem += (
            f" A cobrança {alvo} foi recalculada"
            + (" com a nova data de início" if inicio_mudou else "")
            + (f": o valor realizado passou de {fmt_moeda(cobranca_antes)} para {fmt_moeda(cobranca_depois)}."
               if centavos(cobranca_antes) != centavos(cobranca_depois)
               else f" e continua {fmt_moeda(cobranca_depois)}.")
        )
    return mensagem


_CAMPOS_DA_EDICAO = (("numero_contrato", "número", str), ("data_hora_inicio", "início", fmt_data_hora), ("data_devolucao_prevista", "término previsto", fmt_data_hora),
                     ("desconto", "desconto", fmt_moeda), ("acrescimo", "acréscimo", fmt_moeda), ("frete", "frete", fmt_moeda), ("valor_original", "valor", fmt_moeda))


def _registrar_a_edicao(conn, usuario, antes):
    """A linha da Atividade da edição do contrato: o cliente, o número, as datas e os valores que mudaram, de quanto para quanto. `antes` é a linha do contrato lida antes de gravar.
    Salvar sem mudar nada disso não escreve."""
    depois = conn.execute("SELECT * FROM locacoes WHERE id=?", (antes["id"],)).fetchone()
    mudancas = []
    if antes["cliente_id"] != depois["cliente_id"]:
        nomes = {c["id"]: c["nome"] for c in conn.execute("SELECT id, nome FROM clientes WHERE id IN (?, ?)", (antes["cliente_id"], depois["cliente_id"]))}
        mudancas.append(f"cliente {nomes.get(antes['cliente_id'], 'sem cadastro')} → {nomes.get(depois['cliente_id'])}")
        if antes["excecao_restricao_em"]:
            mudancas.append(f"saiu a exceção de restrição do cliente anterior, autorizada por {antes['excecao_restricao_por']} ({antes['excecao_restricao_motivo']})")
    for campo, nome, texto in _CAMPOS_DA_EDICAO:
        de, para = (texto(linha[campo]) if linha[campo] is not None else "—" for linha in (antes, depois))
        if de != para:
            mudancas.append(f"{nome} {de} → {para}")
    if mudancas:
        from app.main import logger
        logger.warning("[ATIVIDADE] Contrato %s editado por %s: %s.", antes["numero_contrato"], usuario, "; ".join(mudancas))


@router.post("/{locacao_id}/editar")
def editar(
    request: Request,
    locacao_id: int,
    cliente_id: int = Form(...),
    numero_contrato: str = Form(...),
    entrega: str = Form(""),
    obra_rua: str = Form(""), obra_bairro: str = Form(""), obra_cidade: str = Form(""), obra_uf: str = Form(""),
    data_hora_inicio: str = Form(...),
    data_hora_termino_prevista: str = Form(...),
    desconto: float = Form(0),
    acrescimo: float = Form(0),
    frete: float = Form(0),
    equipamento_id: list[int] = Form(...),
    quantidade: list[int] = Form(...),
    periodo: list[str] = Form(...),
    numero_controle: list[str] = Form([]),
    item_id: list[str] = Form([]),
    acessorio_id: list[str] = Form([]), acessorio_qtd: list[str] = Form([]), acessorio_linha: list[str] = Form([]),
    excecao_restricao: str = Form(""), excecao_motivo: str = Form(""), confirmar_desconto: str = Form(""),
    confirmar_estoque: str = Form(""), motivo_estoque: str = Form(""), versao: str = Form(""), observacoes: str = Form(""), confirmar_inicio_distante: str = Form(""),
):
    voltar = f"/calculadora?locacao_id={locacao_id}"
    numero_contrato = numero_contrato.strip()
    observacoes = texto_de_varias_linhas(observacoes)
    erro_texto, obra_uf = _validar_textos_do_contrato(numero_contrato, obra_rua, obra_bairro, obra_cidade, obra_uf, excecao_motivo, numero_controle, observacoes)
    if erro_texto:
        return redirect_msg(voltar, erro_texto, "danger")
    erro_entrega, entrega = validar_modo_de_entrega(entrega)
    if erro_entrega:
        return redirect_msg(voltar, erro_entrega, "danger")
    endereco_evento = _montar_endereco_obra(obra_rua, obra_bairro, obra_cidade, obra_uf)

    conn = get_connection()
    if alterado_por_outra_pessoa(conn, "locacoes", locacao_id, versao):
        return recusa_de_edicao_simultanea(conn, voltar, "Este contrato")
    usuario = getattr(request.state, "usuario", None)
    resposta, locacao, cliente, excecao, trocou_de_cliente = _conferir_cliente_da_edicao(
        conn, locacao_id, cliente_id, voltar, excecao_restricao, excecao_motivo, usuario)
    if resposta is not None:
        conn.close()
        return resposta
    resposta, inicio, termino_previsto = _conferir_datas_e_numero_da_edicao(
        conn, locacao_id, voltar, numero_contrato, data_hora_inicio, data_hora_termino_prevista, confirmar_inicio_distante)
    if resposta is not None:
        conn.close()
        return resposta
    resposta, existentes, protegidos, plano = _plano_da_edicao(
        conn, locacao_id, voltar, equipamento_id, quantidade, periodo, numero_controle, item_id)
    if resposta is not None:
        conn.close()
        return resposta
    if not trocou_de_cliente:
        resposta, excecao = _conferir_restricao_no_aumento(
            conn, cliente_id, voltar, _aumento_de_pecas(existentes, protegidos, plano), excecao_restricao, excecao_motivo, usuario)
        if resposta is not None:
            conn.close()
            return resposta
    resposta, excecao_estoque = _conferir_estoque_patrimonio_e_manutencao(
        conn, locacao_id, voltar, existentes, protegidos, plano, confirmar_estoque, motivo_estoque)
    if resposta is not None:
        conn.close()
        return resposta
    erro_acessorios, acessorios, total_acessorios = ler_acessorios_do_formulario(conn, acessorio_id, acessorio_qtd, acessorio_linha, locacao_id)
    if erro_acessorios:
        conn.close()
        return redirect_msg(voltar, erro_acessorios, "danger")
    resposta, total = _conferir_valores_da_edicao(conn, locacao, locacao_id, voltar, plano, desconto, acrescimo, frete, confirmar_desconto, total_acessorios)
    if resposta is not None:
        conn.close()
        return resposta
    desconto, acrescimo, frete = arredondar(desconto or 0), arredondar(acrescimo or 0), arredondar(frete or 0)  # centavos
    valor_antes = locacao["valor_original"]
    inicio_mudou = (locacao["data_hora_inicio"] or "")[:16] != inicio[:16]

    resposta = _atualizar_o_contrato(conn, locacao_id, voltar, cliente, cliente_id, numero_contrato, inicio, termino_previsto, endereco_evento,
                                     total, desconto, acrescimo, frete, trocou_de_cliente, excecao,
                                     observacoes.strip() or None, entrega=entrega)
    if resposta is not None:
        conn.close()
        return resposta
    # o contrato não recebido restringe quem o assume, como restringiria se já fosse dele
    ficou_restrito = trocou_de_cliente and aplicar_restricao_por_financeiro(conn, cliente_id, locacao["status_financeiro"])
    _gravar_os_itens_da_edicao(conn, locacao_id, existentes, plano)
    gravar_acessorios(conn, locacao_id, acessorios)

    # a data de início pode ter mudado, e a cobrança das devoluções já lançadas depende dela: recalcula
    # tudo e guarda o antes/depois para avisar na mensagem
    n_devolucoes, cobranca_antes, cobranca_depois = recalcular_cobranca_do_contrato(conn, locacao_id)
    # o vencimento da conta a receber acompanha o término previsto, se ele mudou
    if locacao["data_devolucao_prevista"] != termino_previsto:
        acompanhar_vencimento(conn, locacao_id, locacao["data_devolucao_prevista"], termino_previsto)

    # valor_original acabou de ser redefinido — recalcula valor_total somando o que as
    # remessas já cobraram neste contrato (editar o contrato não deve fazer com que
    # elas "sumam" do valor total)
    recalcular_valor_total_contrato(conn, locacao_id)

    conn.commit()
    _registrar_a_edicao(conn, usuario, locacao)
    conn.close()
    if excecao_estoque:
        registrar_excecao_de_estoque(usuario, f"Contrato {numero_contrato}", excecao_estoque)
    mensagem = _mensagem_da_edicao(valor_antes, total, n_devolucoes, inicio_mudou, cobranca_antes, cobranca_depois)
    if ficou_restrito:
        return redirect_msg(f"/locacoes/{locacao_id}", f'{mensagem} O pagamento deste contrato está como não recebido, por isso "{cliente["nome"]}" ficou com restrição (não alugar novamente).', "warning")
    return redirect_msg(f"/locacoes/{locacao_id}", mensagem)
