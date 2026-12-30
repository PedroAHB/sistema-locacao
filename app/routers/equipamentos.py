from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse

from app import manutencao as manut
from app.confirmacao import exigir_confirmacao
from app.database import get_connection
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.dinheiro import arredondar, finito
from app.validacao import (
    LIMITE_CODIGO, LIMITE_CONTATO, LIMITE_OBSERVACOES, LIMITE_QUANTIDADE_TOTAL, aviso_da_ordem_dos_precos, ler_decimal, ler_inteiro,
    TIPOS_PRECIFICACAO, validar_nome, validar_precos_do_equipamento, validar_tamanho, validar_teto, validar_textos, validar_tipo_precificacao,
)
from app.utils import (
    anotar_na_atividade, o_que_mudou, fmt_moeda, EQUIPAMENTO_STATUS_LABELS, base_ctx, redirect_msg, calcular_uso_equipamentos, status_atual_unidade, historico_unidade_equipamento, situacao_equipamentos, rotulo_da_situacao_do_equipamento,
    equipamento_com_mesmo_nome, categorias_dos_equipamentos, categoria_na_grafia_cadastrada, equipamento_em_cortesia, marcou, vinculos_do_equipamento, motivo_para_nao_excluir_equipamento, aviso_de_exclusao_do_equipamento,
    excluir_equipamento, numero_do_contrato, plural, marcar_pendencias_resolvidas, itens_abertos_sem_equipamento, ligar_itens_ao_equipamento, MOTIVO_ITEM_NAO_MAPEADO,
)

router = APIRouter(prefix="/equipamentos")

_CAMPOS_DO_EQUIPAMENTO = {"nome": "nome", "categoria": "categoria", "status": "situação", "tipo_precificacao": "tipo de precificação", "unidade": "unidade de medida", "preco_diaria": "diária",
                          "preco_semana": "semana", "preco_quinzena": "quinzena", "preco_mes": "mês", "preco_venda": "preço unitário", "quantidade_total": "quantidade total",
                          "valor_aquisicao": "valor de compra", "observacoes": "observações"}
_CAMPOS_DA_UNIDADE = {"patrimonio": "patrimônio", "observacoes": "observações", "horimetro_ativo": "horímetro"}
_UNIDADE_COM_O_EQUIPAMENTO = """SELECT u.patrimonio, u.observacoes, u.horimetro_ativo, u.ativo, e.nome AS equipamento
                                FROM equipamento_unidades u JOIN equipamentos e ON e.id=u.equipamento_id WHERE u.id=? AND u.equipamento_id=?"""


def _campo_em_texto(campo, valor):
    """O valor de um campo do equipamento ou da unidade como a Atividade o mostra."""
    if campo == "horimetro_ativo":
        return "sim" if valor else "não"
    if valor in ("", None):
        return "—"
    if campo.startswith("preco_") or campo == "valor_aquisicao":
        return fmt_moeda(valor)
    if campo == "status":
        return EQUIPAMENTO_STATUS_LABELS.get(valor, valor)
    return {"pacote_periodo": "pacote por período", "por_peca_dia": "por peça e por dia"}.get(valor, str(valor))

MENSAGEM_SEM_CATEGORIA = "Informe a categoria do equipamento: escolha uma da lista ou escreva uma nova."
LIMITE_DE_ITENS_DA_FILA = 100       # quantos itens da Fila de revisão o cadastro de equipamento novo pode ligar ao equipamento que cria


def _itens_da_fila(texto):
    """Os ids de itens de contrato que vieram no endereço do cadastro de equipamento novo ("12,13,14", da Fila de revisão): só números, sem repetir, até LIMITE_DE_ITENS_DA_FILA."""
    ids = [int(x) for x in (texto if isinstance(texto, str) else "").split(",") if x.strip().isdigit()]
    return list(dict.fromkeys(ids))[:LIMITE_DE_ITENS_DA_FILA]


def _ler_numeros(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, quantidade_total, valor_aquisicao):
    """Os campos numéricos chegam como texto: "abc" ou "2.5" na quantidade, "mil" no valor de aquisição ou um preço em texto
    davam erro 500 (int() e float() sem tratar) ou uma resposta crua em inglês (422). Agora viram uma mensagem simples e nada
    é gravado. Vírgula ou ponto nos preços; a quantidade é inteira. Campo em branco vira None. Retorna (mensagem, None) ou
    (None, {campo: valor}).."""
    lidos = {}
    for chave, rotulo, bruto in (("preco_diaria", "O preço da diária", preco_diaria), ("preco_semana", "O preço da semana", preco_semana),
                                 ("preco_quinzena", "O preço da quinzena", preco_quinzena), ("preco_mes", "O preço do mês", preco_mes),
                                 ("preco_venda", "O preço de venda", preco_venda), ("valor_aquisicao", "O valor de compra", valor_aquisicao)):
        erro, lidos[chave] = ler_decimal(bruto, rotulo)
        if erro:
            return erro, None
    erro, lidos["quantidade_total"] = ler_inteiro(quantidade_total, "A quantidade total", maximo=LIMITE_QUANTIDADE_TOTAL)
    if erro:
        return erro, None
    return None, lidos


def _passou_do_teto(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, valor_aquisicao):
    """Preços e valor de aquisição não passam de R$ 100 milhões (o mesmo teto do Financeiro): um zero a mais na digitação
    virava um preço que entrava na Calculadora e nas cobranças. Retorna a mensagem de erro, ou None."""
    for rotulo, valor in (("O preço da diária", preco_diaria), ("O preço da semana", preco_semana),
                          ("O preço da quinzena", preco_quinzena), ("O preço do mês", preco_mes),
                          ("O preço de venda", preco_venda), ("O valor de compra", valor_aquisicao)):
        erro = validar_teto(valor, rotulo)
        if erro:
            return erro
    return None


@router.get("", response_class=HTMLResponse)
def listar(request: Request, q: str = "", status: str = ""):
    from app.main import templates
    conn = get_connection()
    where = ["1=1"]
    params = []
    if q:
        where.append("(nome LIKE ? OR categoria LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    where_sql = " AND ".join(where)

    locacao_rows = conn.execute(
        f"SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND {where_sql} ORDER BY categoria, nome", params
    ).fetchall()
    venda_rows = conn.execute(
        f"SELECT * FROM equipamentos WHERE tipo_negocio='venda' AND {where_sql} ORDER BY categoria, nome", params
    ).fetchall()
    # quanto de cada equipamento está de fato em posse de cliente agora, somado em
    # todos os contratos abertos — mostrado ao lado da situação calculada
    uso_equipamentos = calcular_uso_equipamentos(conn)
    manutencao_por_equip = manut.resumo_equipamentos(conn)
    situacoes = situacao_equipamentos(conn)
    conn.close()

    # o status mostrado (e filtrado) é sempre a situação CALCULADA (disponível, parcial, alugado, em
    # manutenção...) — só "indisponível" e "inativo" são escolhidos à mão. Ver situacao_equipamentos.
    categorias = {}
    n_locacao = 0
    for r in locacao_rows:
        item = dict(r)
        info = manutencao_por_equip.get(r["id"])
        item["em_uso_agora"] = uso_equipamentos.get(r["id"], 0)
        item["cortesia"] = equipamento_em_cortesia(item)
        item["manutencao"] = info
        item["unidades_info"] = situacoes[r["id"]]
        item["status_efetivo"] = situacoes[r["id"]]["situacao"]
        item["situacao_rotulo"] = rotulo_da_situacao_do_equipamento(item["status_efetivo"], item["em_uso_agora"], info["bloqueadas"] if info else 0)
        if status and item["status_efetivo"] != status:
            continue
        n_locacao += 1
        categorias.setdefault(r["categoria"] or "Outros", []).append(item)
    venda = [dict(r, status_efetivo=r["status"]) for r in venda_rows if not status or r["status"] == status]

    ctx = base_ctx(request, "equipamentos")
    ctx.update({
        "categorias": categorias, "venda": venda, "q": q, "status": status,
        "total": n_locacao + len(venda),
    })
    return templates.TemplateResponse(request, "equipamentos_lista.html", ctx)


@router.get("/novo", response_class=HTMLResponse)
def novo_form(request: Request, nome: str = "", ligar: str = ""):
    """O cadastro de equipamento novo. Vindo da Fila de revisão ("Cadastrar como equipamento novo"), traz o nome já preenchido (`nome`) e os itens de contrato (`ligar`) que, ao salvar, passam a
    usar o equipamento criado: só entram os que ainda estão abertos na Fila e sem equipamento."""
    from app.main import templates
    ctx = base_ctx(request, "equipamentos")
    ctx["equip"] = None
    conn = get_connection()
    ctx["categorias"] = categorias_dos_equipamentos(conn)
    itens = itens_abertos_sem_equipamento(conn, _itens_da_fila(ligar))
    conn.close()
    ctx["prefill_nome"] = nome.strip()[:LIMITE_CONTATO * 2] if nome else ""
    ctx["ligar_ids"] = ",".join(str(i) for i, _d in itens)
    ctx["ligar_itens"] = itens
    return templates.TemplateResponse(request, "equipamentos_form.html", ctx)


@router.post("/novo")
def novo_salvar(
    nome: str = Form(""), categoria: str = Form(""), tipo_negocio: str = Form("locacao"),
    tipo_precificacao: str = Form(""),
    unidade: str = Form("unidade"), preco_diaria: str = Form(""), preco_semana: str = Form(""),
    preco_quinzena: str = Form(""), preco_mes: str = Form(""), preco_venda: str = Form("0"),
    quantidade_total: str = Form(""), valor_aquisicao: str = Form(""), ligar: str = Form(""), request: Request = None,
):
    # `ligar` vem do cadastro aberto pela Fila de revisão: os itens de contrato que passam a usar o equipamento criado
    ligar_ids = _itens_da_fila(ligar)
    volta_ao_formulario = "/equipamentos/novo" + (f"?{urlencode({'nome': nome.strip(), 'ligar': ','.join(str(i) for i in ligar_ids)})}" if ligar_ids else "")
    # categoria e (na locação) o tipo de precificação são obrigatórios; o acessório não tem tipo de precificação (o campo vem oculto)
    erro = (validar_nome(nome, "Informe o nome do equipamento.", "O nome")
            or validar_nome(categoria, MENSAGEM_SEM_CATEGORIA, "A categoria")
            or (validar_tipo_precificacao(tipo_precificacao) if tipo_negocio != "venda" else None)
            or validar_textos(("A unidade de medida", unidade, LIMITE_CONTATO)))
    if erro:
        return redirect_msg(volta_ao_formulario, erro, "danger")
    # os números chegam como texto (campo opcional em branco vira None); texto que não é número vira mensagem, não erro
    erro, lidos = _ler_numeros(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, quantidade_total, valor_aquisicao)
    if erro:
        return redirect_msg(volta_ao_formulario, erro, "danger")
    preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda = (
        lidos[k] or 0.0 for k in ("preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda"))
    quantidade_total_num, valor_aquisicao_num = lidos["quantidade_total"], lidos["valor_aquisicao"]
    if not finito(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, valor_aquisicao_num):
        return redirect_msg(volta_ao_formulario, "Digite os preços só com números, por exemplo 250,00.", "danger")
    if any(v < 0 for v in (preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda)):
        return redirect_msg(volta_ao_formulario, "Nenhum preço pode ser negativo.", "danger")
    erro_teto = _passou_do_teto(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, valor_aquisicao_num)
    if erro_teto:
        return redirect_msg(volta_ao_formulario, erro_teto, "danger")
    if quantidade_total_num is not None and quantidade_total_num < 0:
        return redirect_msg(volta_ao_formulario, "A quantidade total não pode ser negativa.", "danger")
    # preços em reais e centavos: mais que 2 casas são arredondadas (meio centavo sobe)
    preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda = (
        arredondar(v) for v in (preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda))
    valor_aquisicao_num = arredondar(valor_aquisicao_num) if valor_aquisicao_num is not None else None
    if valor_aquisicao_num is not None and valor_aquisicao_num < 0:
        return redirect_msg(volta_ao_formulario, "O valor de compra não pode ser negativo.", "danger")
    if tipo_negocio not in ("locacao", "venda"):
        tipo_negocio = "locacao"
    # os quatro preços chegam como foram lidos (None = em branco): 0 vale (cortesia), em branco não
    erro_precos = validar_precos_do_equipamento(tipo_negocio, lidos["preco_diaria"], lidos["preco_semana"], lidos["preco_quinzena"], lidos["preco_mes"], preco_venda)
    if erro_precos:
        return redirect_msg(volta_ao_formulario, erro_precos, "danger")

    conn = get_connection()
    duplicado = equipamento_com_mesmo_nome(conn, nome)
    categoria = categoria_na_grafia_cadastrada(conn, categoria)          # "cavaletes" fica "Cavaletes"; uma categoria nova passa a existir ao salvar
    if tipo_negocio == "venda":
        criado = conn.execute(
            """INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda,
                                          quantidade_total, valor_aquisicao, status)
               VALUES (?, ?, 'venda', ?, ?, NULL, ?, 'disponivel')""",      # (acessório não tem controle de estoque: sem quantidade total)
            (nome.strip(), categoria, unidade.strip() or "unidade", preco_venda, valor_aquisicao_num),
        )
    else:
        criado = conn.execute(
            """INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade,
                                          preco_diaria, preco_semana, preco_quinzena, preco_mes,
                                          quantidade_total, valor_aquisicao, status)
               VALUES (?, ?, 'locacao', ?, ?, ?, ?, ?, ?, ?, ?, 'disponivel')""",
            (nome.strip(), categoria, tipo_precificacao, unidade.strip() or "unidade", preco_diaria,
             preco_semana, preco_quinzena, preco_mes, quantidade_total_num, valor_aquisicao_num),
        )
    # vindo da Fila de revisão: os itens que ainda estão abertos e sem equipamento passam a usar o equipamento criado (e saem da Fila)
    ligados = itens_abertos_sem_equipamento(conn, ligar_ids)
    if ligados:
        ligar_itens_ao_equipamento(conn, [(i, criado.lastrowid) for i, _d in ligados], getattr(getattr(request, "state", None), "usuario", None), f"Cadastrado como equipamento novo “{nome.strip()}”")
    conn.commit()
    conn.close()
    anotar_na_atividade(request, "Equipamento cadastrado por %s: %s (id %s).", nome.strip(), criado.lastrowid)
    aviso_da_ordem = aviso_da_ordem_dos_precos(tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes) if tipo_negocio == "locacao" else None
    destino = "/equipamentos" if not ligados else "/pendencias?" + urlencode({"motivo": MOTIVO_ITEM_NAO_MAPEADO})
    complemento = f" e {plural(len(ligados), 'item da Fila de revisão ligado', 'itens da Fila de revisão ligados')} a ele" if ligados else ""
    if duplicado or aviso_da_ordem:
        texto = (f"Equipamento cadastrado{complemento}." if not duplicado else
                 f'Equipamento cadastrado{complemento}. Atenção: já existe um equipamento ativo chamado "{duplicado}". '
                 "Confira se não é o mesmo, cadastrado em duplicidade.")
        return redirect_msg(destino, f"{texto} {aviso_da_ordem}" if aviso_da_ordem else texto, "warning")
    return redirect_msg(destino, f"Equipamento cadastrado{complemento}.")


@router.get("/{equip_id}/editar", response_class=HTMLResponse)
def editar_form(request: Request, equip_id: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "equipamentos", equip_id)
    equip = conn.execute("SELECT * FROM equipamentos WHERE id=?", (equip_id,)).fetchone()
    if not equip:  # sem isto a tela abria como "Novo equipamento", e quem salvava criava um cadastro sem querer
        conn.close()
        return redirect_msg("/equipamentos", "Equipamento não encontrado. Volte à lista e abra de novo.", "danger")
    unidades_rows = conn.execute(
        "SELECT * FROM equipamento_unidades WHERE equipamento_id=? ORDER BY ativo DESC, patrimonio",
        (equip_id,),
    ).fetchall()
    bloqueios = manut.bloqueios(conn)
    unidades = [
        {"unidade": dict(u), "em_posse": status_atual_unidade(conn, u["patrimonio"]),
         "manutencao": bloqueios["unidades"].get(u["id"]), "versao": versao_do_registro(conn, "equipamento_unidades", u["id"])}
        for u in unidades_rows
    ]
    historico_manut = manut.historico(conn, equip_id) if equip else []
    custos_manut = manut.custos_resumo(conn, equipamento_id=equip_id)
    planos_manut = manut.planos_avaliados(conn, equipamento_id=equip_id) if equip else []
    os_abertas_manut = conn.execute(
        f"SELECT COUNT(*) c FROM manutencao_os WHERE equipamento_id=? AND status IN ({','.join('?' * len(manut.STATUS_ABERTOS))})",
        (equip_id, *manut.STATUS_ABERTOS),
    ).fetchone()["c"]
    vinculos = vinculos_do_equipamento(conn, equip_id)
    categorias = categorias_dos_equipamentos(conn)
    conn.close()
    ctx = base_ctx(request, "equipamentos")
    ctx["equip"] = equip
    ctx["categorias"] = categorias
    ctx["versao"] = versao
    ctx["unidades"] = unidades
    ctx.update({
        "historico_manut": historico_manut, "custos_manut": custos_manut, "planos_manut": planos_manut,
        "os_abertas_manut": os_abertas_manut, "manut_tipo": bloqueios["tipo"].get(equip_id),
        # botão Excluir: ou o motivo de não poder, ou o aviso da confirmação (o que sai junto)
        "motivo_nao_excluir": motivo_para_nao_excluir_equipamento(equip["nome"], vinculos),
        "aviso_exclusao": aviso_de_exclusao_do_equipamento(equip["nome"], vinculos),
    })
    return templates.TemplateResponse(request, "equipamentos_form.html", ctx)


@router.post("/{equip_id}/editar")
def editar_salvar(
    equip_id: int, nome: str = Form(""), categoria: str = Form(""), status: str = Form("disponivel"),
    tipo_precificacao: str = Form(""), unidade: str = Form("unidade"),
    preco_diaria: str = Form(""), preco_semana: str = Form(""), preco_quinzena: str = Form(""),
    preco_mes: str = Form(""), preco_venda: str = Form(""),
    quantidade_total: str = Form(""), valor_aquisicao: str = Form(""), observacoes: str = Form(""), versao: str = Form(""), request: Request = None,
):
    erro_texto = (validar_nome(nome, "Informe o nome do equipamento.", "O nome")
                  or validar_tamanho(observacoes, "O campo observações", LIMITE_OBSERVACOES)
                  or validar_nome(categoria, MENSAGEM_SEM_CATEGORIA, "A categoria")
                  or validar_textos(("A unidade de medida", unidade, LIMITE_CONTATO)))
    if erro_texto:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro_texto, "danger")
    # só "indisponível" e "inativo" são escolhidos à mão; qualquer outro valor significa "ativo" — a
    # situação (disponível, parcial, alugado, em manutenção) é calculada sozinha
    if status not in ("indisponivel", "inativo"):
        status = "disponivel"
    # mesmos campos opcionais do cadastro — ver comentário em novo_salvar
    erro, lidos = _ler_numeros(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, quantidade_total, valor_aquisicao)
    if erro:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro, "danger")
    preco_diaria, preco_semana, preco_quinzena, preco_mes = (
        lidos[k] or 0.0 for k in ("preco_diaria", "preco_semana", "preco_quinzena", "preco_mes"))
    preco_venda_num, quantidade_total_num, valor_aquisicao_num = lidos["preco_venda"], lidos["quantidade_total"], lidos["valor_aquisicao"]
    if not finito(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda_num, valor_aquisicao_num):
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Digite os preços só com números, por exemplo 250,00.", "danger")
    if any(v is not None and v < 0 for v in (preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda_num)):
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Nenhum preço pode ser negativo.", "danger")
    erro_teto = _passou_do_teto(preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda_num, valor_aquisicao_num)
    if erro_teto:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro_teto, "danger")
    if quantidade_total_num is not None and quantidade_total_num < 0:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "A quantidade total não pode ser negativa.", "danger")
    preco_diaria, preco_semana, preco_quinzena, preco_mes = (arredondar(v) for v in (preco_diaria, preco_semana, preco_quinzena, preco_mes))
    preco_venda_num = arredondar(preco_venda_num) if preco_venda_num is not None else None
    valor_aquisicao_num = arredondar(valor_aquisicao_num) if valor_aquisicao_num is not None else None
    if valor_aquisicao_num is not None and valor_aquisicao_num < 0:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "O valor de compra não pode ser negativo.", "danger")

    conn = get_connection()
    atual = conn.execute("SELECT * FROM equipamentos WHERE id=?", (equip_id,)).fetchone()
    if not atual:
        conn.close()
        return redirect_msg("/equipamentos", "Equipamento não encontrado. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "equipamentos", equip_id, versao):
        return recusa_de_edicao_simultanea(conn, f"/equipamentos/{equip_id}/editar", "Este equipamento")
    duplicado = equipamento_com_mesmo_nome(conn, nome, excluir_id=equip_id)
    categoria = categoria_na_grafia_cadastrada(conn, categoria)
    if atual["tipo_negocio"] == "venda":
        # o acessório não tem tipo de precificação (o campo vem oculto): fica o que já estava
        if tipo_precificacao not in TIPOS_PRECIFICACAO:
            tipo_precificacao = atual["tipo_precificacao"]
    else:
        erro_tipo = validar_tipo_precificacao(tipo_precificacao)
        if erro_tipo:
            conn.close()
            return redirect_msg(f"/equipamentos/{equip_id}/editar", erro_tipo, "danger")

    # o formulário só mostra os campos de preço do tipo de negócio deste item — os do
    # outro tipo chegam com valor em branco/zero e não devem sobrescrever o que já
    # estava salvo (era isso que apagava o preço de venda ao editar um item de locação,
    # e vice-versa)
    if atual["tipo_negocio"] == "venda":
        preco_diaria, preco_semana, preco_quinzena, preco_mes = (
            atual["preco_diaria"], atual["preco_semana"], atual["preco_quinzena"], atual["preco_mes"],
        )
        quantidade_total_num = None      # acessório não tem controle de estoque
    else:
        preco_venda_num = atual["preco_venda"]
    erro_precos = validar_precos_do_equipamento(atual["tipo_negocio"], lidos["preco_diaria"], lidos["preco_semana"], lidos["preco_quinzena"], lidos["preco_mes"],
                                                preco_venda_num)
    if erro_precos:
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro_precos, "danger")

    if atual["tipo_negocio"] == "locacao" and (
        atual["preco_diaria"] != preco_diaria or atual["preco_semana"] != preco_semana or
        atual["preco_quinzena"] != preco_quinzena or atual["preco_mes"] != preco_mes
    ):
        conn.execute(
            """INSERT INTO equipamento_preco_historico
               (equipamento_id, preco_diaria, preco_semana, preco_quinzena, preco_mes, vigente_desde)
               VALUES (?, ?, ?, ?, ?, date('now','localtime'))""",
            (equip_id, atual["preco_diaria"], atual["preco_semana"], atual["preco_quinzena"], atual["preco_mes"]),
        )
    if atual and atual["tipo_negocio"] == "venda" and atual["preco_venda"] != preco_venda_num:
        conn.execute(
            """INSERT INTO equipamento_preco_historico (equipamento_id, preco_venda, vigente_desde)
               VALUES (?, ?, date('now','localtime'))""",
            (equip_id, atual["preco_venda"]),
        )
        resolvido = conn.execute(
            "SELECT id FROM revisao_pendente WHERE entidade_tipo='equipamento' AND entidade_id=? AND resolvido=0",
            (equip_id,),
        ).fetchall()
        for r in resolvido:
            marcar_pendencias_resolvidas(conn, "id=?", (r["id"],))

    conn.execute(
        """UPDATE equipamentos SET nome=?, categoria=?, status=?, tipo_precificacao=?, unidade=?,
                                    preco_diaria=?, preco_semana=?, preco_quinzena=?, preco_mes=?, preco_venda=?,
                                    quantidade_total=?, valor_aquisicao=?, observacoes=?, atualizado_em=datetime('now','localtime')
           WHERE id=?""",
        (nome.strip(), categoria, status, tipo_precificacao, unidade.strip() or "unidade", preco_diaria,
         preco_semana, preco_quinzena, preco_mes, preco_venda_num, quantidade_total_num, valor_aquisicao_num,
         observacoes.strip() or None, equip_id),
    )
    mudou = o_que_mudou(atual, conn.execute("SELECT * FROM equipamentos WHERE id=?", (equip_id,)).fetchone(), _CAMPOS_DO_EQUIPAMENTO, _campo_em_texto)
    conn.commit()
    conn.close()
    if mudou:
        anotar_na_atividade(request, "Equipamento alterado por %s: %s (id %s); mudou: %s.", nome.strip(), equip_id, mudou)
    aviso_da_ordem = (aviso_da_ordem_dos_precos(tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes)
                      if atual["tipo_negocio"] == "locacao" else None)
    if duplicado or aviso_da_ordem:
        texto = ("Equipamento atualizado." if not duplicado else
                 f'Equipamento atualizado. Atenção: já existe outro equipamento ativo chamado "{duplicado}". '
                 "Confira se não é o mesmo, cadastrado em duplicidade.")
        return redirect_msg("/equipamentos", f"{texto} {aviso_da_ordem}" if aviso_da_ordem else texto, "warning")
    return redirect_msg("/equipamentos", "Equipamento atualizado.")


@router.post("/{equip_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def excluir(request: Request, equip_id: int, confirmar_exclusao: str = Form("")):
    conn = get_connection()
    erro, info = excluir_equipamento(conn, equip_id, confirmado=marcou(confirmar_exclusao))
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg("/equipamentos" if erro.startswith("Equipamento não") else f"/equipamentos/{equip_id}/editar", erro, "danger")
    conn.commit()
    conn.close()
    from app.main import logger
    v = info["vinculos"]
    logger.warning(
        "[ATIVIDADE] Equipamento %s (%s) excluído por %s, junto com %s, %s e %s.",
        equip_id, info["nome"], getattr(request.state, "usuario", None), plural(v["unidades"], "unidade", "unidades"),
        plural(v["planos"], "plano de manutenção", "planos de manutenção"), plural(v["precos"], "alteração de preço", "alterações de preço"),
    )
    return redirect_msg("/equipamentos", f'Equipamento "{info["nome"]}" excluído.')


@router.post("/{equip_id}/unidades/novo")
def unidade_nova(
    request: Request, equip_id: int, patrimonio: str = Form(...), observacoes: str = Form(""),
    horimetro_ativo: str = Form(""), horimetro_inicial: str = Form(""),
):
    patrimonio = patrimonio.strip()
    if not patrimonio:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Informe o número de patrimônio.", "danger")
    erro = validar_textos(("O número de patrimônio", patrimonio, LIMITE_CODIGO), ("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro, "danger")
    conn = get_connection()
    equipamento = conn.execute("SELECT nome FROM equipamentos WHERE id=?", (equip_id,)).fetchone()
    if not equipamento:
        conn.close()
        return redirect_msg("/equipamentos", "Equipamento não encontrado. Volte à lista e abra de novo.", "danger")
    if conn.execute("SELECT 1 FROM equipamento_unidades WHERE patrimonio=?", (patrimonio,)).fetchone():
        conn.close()
        return redirect_msg(
            f"/equipamentos/{equip_id}/editar", f'Já existe uma unidade cadastrada com o patrimônio "{patrimonio}".', "danger",
        )
    cur = conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, observacoes, horimetro_ativo) VALUES (?, ?, ?, ?)",
        (equip_id, patrimonio, observacoes.strip() or None, 1 if horimetro_ativo else 0),
    )
    if horimetro_ativo and horimetro_inicial.strip():
        erro, _ = manut.registrar_leitura(
            conn, cur.lastrowid, horimetro_inicial, origem="inicial", responsavel=getattr(request.state, "usuario", None)
        )
        if erro:
            conn.rollback()
            conn.close()
            return redirect_msg(f"/equipamentos/{equip_id}/editar", erro, "danger")
    conn.commit()
    conn.close()
    anotar_na_atividade(request, "Unidade cadastrada por %s: patrimônio %s, do equipamento %s.", patrimonio, equipamento["nome"])
    return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade cadastrada.")


@router.post("/{equip_id}/unidades/{unidade_id}/editar")
def unidade_editar(
    equip_id: int, unidade_id: int, patrimonio: str = Form(...), observacoes: str = Form(""),
    horimetro_ativo: str = Form(""), versao: str = Form(""), request: Request = None,
):
    patrimonio = patrimonio.strip()
    if not patrimonio:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Informe o número de patrimônio.", "danger")
    erro = validar_textos(("O número de patrimônio", patrimonio, LIMITE_CODIGO), ("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro, "danger")
    conn = get_connection()
    atual = conn.execute(
        _UNIDADE_COM_O_EQUIPAMENTO, (unidade_id, equip_id)
    ).fetchone()
    if not atual:
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "equipamento_unidades", unidade_id, versao):
        return recusa_de_edicao_simultanea(conn, f"/equipamentos/{equip_id}/editar", "Esta unidade")
    if conn.execute("SELECT 1 FROM equipamento_unidades WHERE patrimonio=? AND id!=?", (patrimonio, unidade_id)).fetchone():
        conn.close()
        return redirect_msg(
            f"/equipamentos/{equip_id}/editar", f'Já existe uma unidade cadastrada com o patrimônio "{patrimonio}".', "danger",
        )
    # O contrato guarda o número do patrimônio como TEXTO: trocar o número de uma unidade que está com um cliente
    # desliga a unidade do contrato, ela aparece livre e pode ser alugada de novo (a mesma unidade em dois
    # contratos). Enquanto ela estiver com um cliente, o número não muda; depois da devolução, muda.
    if atual["patrimonio"] != patrimonio:
        em_posse = status_atual_unidade(conn, atual["patrimonio"])
        if em_posse:
            conn.close()
            contrato = numero_do_contrato(em_posse)
            return redirect_msg(
                f"/equipamentos/{equip_id}/editar",
                f'A unidade "{atual["patrimonio"]}" está com um cliente (contrato {contrato}) — '
                "registre a devolução antes de mudar o número. Se ela não vai mais voltar, inative-a e cadastre outra.",
                "danger",
            )
    conn.execute(
        """UPDATE equipamento_unidades SET patrimonio=?, observacoes=?, horimetro_ativo=?,
                                            atualizado_em=datetime('now','localtime')
           WHERE id=? AND equipamento_id=?""",
        (patrimonio, observacoes.strip() or None, 1 if horimetro_ativo else 0, unidade_id, equip_id),
    )
    mudou = o_que_mudou(atual, conn.execute(_UNIDADE_COM_O_EQUIPAMENTO, (unidade_id, equip_id)).fetchone(), _CAMPOS_DA_UNIDADE, _campo_em_texto)
    conn.commit()
    conn.close()
    if mudou:
        anotar_na_atividade(request, "Unidade alterada por %s: patrimônio %s, do equipamento %s; mudou: %s.", patrimonio, atual["equipamento"], mudou)
    return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade atualizada.")


@router.post("/{equip_id}/unidades/{unidade_id}/horimetro")
def unidade_atualizar_horimetro(request: Request, equip_id: int, unidade_id: int, horimetro_atual: float = Form(...),
                                confirmar_leitura: str = Form("")):
    """Atualização rápida da leitura do horímetro (a que se repete no dia a dia, a cada
    devolução, por exemplo) — grava no histórico de leituras junto com a data de hoje e
    quem fez. A tela completa (data, observação, histórico) fica na página da unidade.
    Só aceita valor maior ou igual ao já registrado: horímetro só soma, nunca volta atrás
    — um valor menor quase sempre é erro de digitação, não uma leitura real."""
    conn = get_connection()
    unidade = conn.execute(
        "SELECT id FROM equipamento_unidades WHERE id=? AND equipamento_id=?", (unidade_id, equip_id)
    ).fetchone()
    if not unidade:
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    erro, _ = manut.registrar_leitura(
        conn, unidade_id, horimetro_atual, responsavel=getattr(request.state, "usuario", None),
        confirmou=marcou(confirmar_leitura),
    )
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", erro, "danger")
    conn.commit()
    conn.close()
    return redirect_msg(f"/equipamentos/{equip_id}/editar", "Horímetro atualizado.")


@router.post("/{equip_id}/unidades/{unidade_id}/inativar")
def unidade_inativar(equip_id: int, unidade_id: int, request: Request = None):
    conn = get_connection()
    row = conn.execute(
        _UNIDADE_COM_O_EQUIPAMENTO, (unidade_id, equip_id)
    ).fetchone()
    if not row:
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    novo = 0 if row["ativo"] else 1
    conn.execute(
        "UPDATE equipamento_unidades SET ativo=?, atualizado_em=datetime('now','localtime') WHERE id=?",
        (novo, unidade_id),
    )
    conn.commit()
    conn.close()
    anotar_na_atividade(request, f"Unidade {'reativada' if novo else 'inativada'} por %s: patrimônio %s, do equipamento %s.", row["patrimonio"], row["equipamento"])
    return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade reativada." if novo else "Unidade inativada.")


@router.post("/{equip_id}/unidades/{unidade_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def unidade_excluir(request: Request, equip_id: int, unidade_id: int):
    """Remove o cadastro da unidade individual. O histórico dela (contratos e
    trocas onde já foi usada) não é perdido — ele vive nos próprios contratos, ligado
    só pelo texto do patrimônio (ver historico_unidade_equipamento), então
    cadastrar de novo o mesmo patrimônio faz esse histórico reaparecer; as ordens de
    serviço antigas também continuam (guardam uma cópia do patrimônio), mas as leituras
    de horímetro e os planos preventivos da unidade são apagados junto. Não deixa
    excluir se a unidade estiver com um cliente agora ou com uma OS em aberto."""
    conn = get_connection()
    unidade = conn.execute(
        """SELECT u.patrimonio, e.nome AS equipamento, (SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id=u.id) AS leituras,
                  (SELECT COUNT(*) FROM manutencao_planos WHERE unidade_id=u.id) AS planos
           FROM equipamento_unidades u JOIN equipamentos e ON e.id=u.equipamento_id WHERE u.id=? AND u.equipamento_id=?""", (unidade_id, equip_id)
    ).fetchone()
    if not unidade:
        conn.close()
        return redirect_msg(f"/equipamentos/{equip_id}/editar", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    patrimonio = unidade["patrimonio"]
    os_aberta = conn.execute(
        f"SELECT numero FROM manutencao_os WHERE unidade_id=? AND status IN ({','.join('?' * len(manut.STATUS_ABERTOS))}) LIMIT 1",
        (unidade_id, *manut.STATUS_ABERTOS),
    ).fetchone()
    if os_aberta:
        conn.close()
        return redirect_msg(
            f"/equipamentos/{equip_id}/editar",
            f'A unidade "{patrimonio}" tem a ordem de serviço {os_aberta["numero"]} em aberto — '
            "conclua ou cancele a OS antes de excluir.",
            "danger",
        )
    em_posse = status_atual_unidade(conn, patrimonio)
    if em_posse:
        conn.close()
        contrato = numero_do_contrato(em_posse)
        return redirect_msg(
            f"/equipamentos/{equip_id}/editar",
            f'A unidade "{patrimonio}" está com um cliente (contrato {contrato}) — '
            "registre a devolução antes de excluir.",
            "danger",
        )
    conn.execute("DELETE FROM equipamento_unidades WHERE id=? AND equipamento_id=?", (unidade_id, equip_id))
    conn.commit()
    conn.close()
    from app.main import logger
    logger.warning(
        "[ATIVIDADE] Unidade excluída por %s: patrimônio %s do equipamento %s, junto com %s e %s.", getattr(request.state, "usuario", None), patrimonio, unidade["equipamento"],
        plural(unidade["leituras"], "leitura de horímetro", "leituras de horímetro"), plural(unidade["planos"], "plano de manutenção", "planos de manutenção"),
    )
    return redirect_msg(f"/equipamentos/{equip_id}/editar", f'Unidade "{patrimonio}" excluída.')


@router.get("/{equip_id}/unidades/{unidade_id}", response_class=HTMLResponse)
def unidade_detalhe(request: Request, equip_id: int, unidade_id: int):
    from app.main import templates
    conn = get_connection()
    equip = conn.execute("SELECT * FROM equipamentos WHERE id=?", (equip_id,)).fetchone()
    unidade = conn.execute(
        "SELECT * FROM equipamento_unidades WHERE id=? AND equipamento_id=?", (unidade_id, equip_id)
    ).fetchone()
    if not equip or not unidade:
        conn.close()
        return redirect_msg("/equipamentos", "Unidade não encontrada. Volte à lista e abra de novo.", "danger")
    historico = historico_unidade_equipamento(conn, unidade["patrimonio"])
    # manutenção desta unidade: status, horímetro (leituras + horas desde a última
    # manutenção), planos preventivos, histórico e custos — tudo calculado na hora
    bloqueio = manut.bloqueios(conn)["unidades"].get(unidade_id)
    resumo_h = manut.resumo_horimetro(conn, unidade) if unidade["horimetro_ativo"] else None
    leituras = manut.leituras_unidade(conn, unidade_id, limite=15) if unidade["horimetro_ativo"] else []
    ultima_leitura, leitura_anterior = manut.ultima_leitura(conn, unidade_id) if unidade["horimetro_ativo"] else (None, None)
    uso_campo = manut.resumo_uso_em_campo(conn, unidade)  # a base de uso de quem não tem horímetro
    planos = manut.planos_avaliados(conn, unidade_id=unidade_id)
    for pl in planos:
        pl["limite_texto"] = manut._limite_texto(pl["avaliacao"])
    historico_manut = manut.historico(conn, equip_id, unidade_id)
    custos_manut = manut.custos_resumo(conn, unidade_id=unidade_id)
    os_abertas = conn.execute(
        f"SELECT COUNT(*) c FROM manutencao_os WHERE unidade_id=? AND status IN ({','.join('?' * len(manut.STATUS_ABERTOS))})",
        (unidade_id, *manut.STATUS_ABERTOS),
    ).fetchone()["c"]
    conn.close()
    ctx = base_ctx(request, "equipamentos")
    ctx.update({
        "equip": equip, "unidade": unidade, "historico": historico, "bloqueio": bloqueio, "resumo_h": resumo_h,
        "leituras": leituras, "ultima_leitura": ultima_leitura, "leitura_anterior": leitura_anterior,
        "uso_campo": uso_campo, "planos": planos, "historico_manut": historico_manut,
        "custos_manut": custos_manut,
        "os_abertas": os_abertas, "usuario_padrao": getattr(request.state, "usuario", None) or "",
        "hoje": date.today().isoformat(),
    })
    return templates.TemplateResponse(request, "equipamento_unidade_detalhe.html", ctx)
