"""Manutenção — ordens de serviço (OS): criar, editar, mudar o status, concluir, excluir, custos (e a conta a pagar de cada custo) e o histórico.
"""

from app.dinheiro import arredondar, somar
from app.validacao import LIMITE_NOME, LIMITE_OBSERVACOES, LIMITE_QUANTIDADE_TOTAL, validar_data, validar_textos, validar_valor
from app.manutencao.base import (
    CATEGORIAS_CUSTO, LIMITE_QUANTIDADE_SEM_TOTAL, PRIORIDADES, STATUS_ABERTOS, STATUS_OS, TIPOS_OS, _br, _hoje, _ler_float, data_valida,
)
from app.manutencao.horimetro import registrar_leitura


def _conferir_pedido_da_os(conn, equipamento_id, tipo, prioridade, quantidade, problema, causa, responsavel, oficina, observacoes):
    """As primeiras conferências ao abrir uma OS: tipo, prioridade, equipamento, quantidade digitada e tamanho dos textos. Devolve (erro, equipamento)."""
    if tipo not in TIPOS_OS:
        return "Tipo de manutenção inválido. Escolha uma das opções da lista.", None
    if prioridade not in PRIORIDADES:
        return "Prioridade inválida. Escolha uma das opções da lista.", None
    equip = conn.execute("SELECT * FROM equipamentos WHERE id=?", (equipamento_id,)).fetchone()
    if not equip:
        return "Equipamento não encontrado. Volte à lista e abra de novo.", None
    # a quantidade digitada é conferida mesmo quando a OS é de uma unidade (que vale sempre 1): antes "abc" ou -1 viravam 1 em silêncio
    try:
        quantidade_pedida = int(str(quantidade).strip() or 1)
    except (TypeError, ValueError):
        return "Quantidade inválida. Digite um número inteiro, por exemplo 2.", None
    if quantidade_pedida < 1:
        return "A quantidade em manutenção deve ser de pelo menos 1.", None
    if quantidade_pedida > LIMITE_QUANTIDADE_TOTAL:
        return f"A quantidade passa do limite de {LIMITE_QUANTIDADE_TOTAL:,}. Confira se não sobrou algum zero.".replace(",", "."), None
    erro = validar_textos(
        ("O problema", problema, LIMITE_OBSERVACOES), ("A causa", causa, LIMITE_OBSERVACOES), ("O responsável", responsavel, LIMITE_NOME),
        ("A oficina", oficina, LIMITE_NOME), ("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return erro, None
    return None, equip


def _unidade_e_quantidade_da_os(conn, equip, equipamento_id, unidade_id, quantidade, confirmou_quantidade):
    """A unidade da OS (vale 1 peça) ou, em equipamento sem unidades individuais, a quantidade de peças. Devolve (erro, unidade, quantidade)."""
    if unidade_id:
        unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()
        if not unidade or unidade["equipamento_id"] != equipamento_id:
            return "Unidade não pertence a este equipamento.", None, None
        return None, unidade, 1
    n_ativas = conn.execute(
        "SELECT COUNT(*) c FROM equipamento_unidades WHERE equipamento_id=? AND ativo=1", (equipamento_id,)
    ).fetchone()["c"]
    if n_ativas:
        return "Este equipamento tem unidades individuais cadastradas — escolha qual unidade (patrimônio) vai para manutenção.", None, None
    try:
        quantidade = int(quantidade or 1)
    except (TypeError, ValueError):
        return "Quantidade inválida. Digite um número inteiro, por exemplo 2.", None, None
    if quantidade < 1:
        return "A quantidade em manutenção deve ser de pelo menos 1.", None, None
    if not equip["quantidade_total"] and quantidade > LIMITE_QUANTIDADE_SEM_TOTAL and not confirmou_quantidade:
        return (f"{quantidade:,}".replace(",", ".") + f" peças é muito para um equipamento sem quantidade total cadastrada "
                f"(acima de {LIMITE_QUANTIDADE_SEM_TOTAL} o sistema pede confirmação): uma OS assim tira o equipamento inteiro do aluguel. "
                'Confira o número; se estiver certo, marque "Confirmo a quantidade" e abra a OS de novo. '
                "Cadastrar a quantidade total do equipamento evita este aviso."), None, None
    return None, None, quantidade


def _plano_e_problema_da_os(conn, equipamento_id, unidade_id, plano_id, tipo, problema):
    """Um plano preventivo escolhido faz a OS ser 'preventiva'; sem problema digitado, o texto vem do plano (ou 'Inspeção' / 'Manutenção preventiva'). Devolve (erro, tipo, problema)."""
    plano = None
    if plano_id:
        plano = conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (plano_id,)).fetchone()
        if not plano or plano["equipamento_id"] != equipamento_id or (plano["unidade_id"] and plano["unidade_id"] != unidade_id):
            return "O plano preventivo escolhido não é deste equipamento/unidade.", tipo, problema
        tipo = "preventiva"
    problema = (problema or "").strip()
    if not problema:
        if tipo == "corretiva":
            return "Descreva o problema que aconteceu.", tipo, problema
        problema = plano["nome"] if plano else ("Inspeção" if tipo == "inspecao" else "Manutenção preventiva")
    return None, tipo, problema


def _datas_da_os(data_abertura, data_prevista, hoje):
    """Devolve (erro, data de abertura, data prevista ou None)."""
    abertura = (data_abertura or _hoje(hoje)).strip()[:10]
    if not data_valida(abertura):
        return "Data de abertura inválida. Escolha o dia no calendário.", None, None
    prevista = (data_prevista or "").strip()[:10] or None
    if prevista and not data_valida(prevista):
        return "Data prevista inválida. Escolha o dia no calendário.", None, None
    if prevista and prevista < abertura:
        return (f"A data prevista ({_br(prevista)}) não pode ser antes da abertura ({_br(abertura)}). "
                "Confira as duas datas."), None, None
    return None, abertura, prevista


def _contrato_da_os(conn, locacao_id, relatorio_id):
    """O contrato e o relatório a que a OS pode estar ligada: o relatório traz o contrato dele. Devolve (erro, locacao_id)."""
    if relatorio_id:
        rel = conn.execute("SELECT id, locacao_id FROM relatorios_devolucao WHERE id=?", (relatorio_id,)).fetchone()
        if not rel:
            return "Relatório não encontrado. Volte à lista e abra de novo.", None
        locacao_id = locacao_id or rel["locacao_id"]
        if rel["locacao_id"] != locacao_id:
            return "O relatório não pertence a esse contrato.", None
    if locacao_id and not conn.execute("SELECT 1 FROM locacoes WHERE id=?", (locacao_id,)).fetchone():
        return "Contrato não encontrado. Volte à lista e abra de novo.", None
    return None, locacao_id


def _horimetro_da_abertura(unidade, horimetro_abertura):
    """O horímetro da unidade ao abrir a OS: o digitado, ou o último conhecido. Devolve (erro, horímetro ou None)."""
    horimetro_digitado = str(horimetro_abertura if horimetro_abertura is not None else "").strip()
    if horimetro_digitado and not (unidade and unidade["horimetro_ativo"]):
        # antes o número era jogado fora e a OS abria como se nada tivesse sido digitado
        return ("Este equipamento (ou unidade) não controla horímetro: deixe o campo do horímetro em branco, "
                'ou ligue "Controlar horímetro" na unidade, em Equipamentos.'), None
    if unidade and unidade["horimetro_ativo"]:
        digitado = _ler_float(horimetro_abertura)
        if digitado == "invalido":
            try:
                negativo = float(horimetro_digitado.replace(",", ".")) < 0
            except ValueError:
                negativo = False
            return ("O horímetro não pode ser negativo." if negativo else "Horímetro inválido. Digite só números, por exemplo 1250."), None
        return None, digitado if digitado is not None else unidade["horimetro_atual"]
    return None, None


def criar_os(conn, equipamento_id, tipo, unidade_id=None, quantidade=1, plano_id=None, prioridade="media",
             problema=None, causa=None, responsavel=None, oficina=None, data_abertura=None,
             data_prevista=None, horimetro_abertura=None, locacao_id=None, relatorio_id=None,
             observacoes=None, usuario=None, hoje=None, fornecedor_id=None, confirmou_leitura=False,
             confirmou_quantidade=False):
    """Abre uma Ordem de Serviço. Retorna (erro, os_id). `fornecedor_id` liga a OS a um fornecedor/oficina
    do cadastro de Fornecedores (o texto livre `oficina` só sobrou para as OS antigas).

    Valores que antes eram ignorados em silêncio agora são recusados com mensagem: horímetro digitado para um
    equipamento (ou unidade) sem controle de horímetro, e data prevista anterior à abertura. Num equipamento sem
    quantidade total cadastrada, mais de LIMITE_QUANTIDADE_SEM_TOTAL peças pedem confirmação (`confirmou_quantidade`).

    As conferências vêm em ordem (a primeira que falha dá a mensagem): pedido, unidade/quantidade, fornecedor, plano e problema, datas, contrato/relatório e horímetro."""
    erro, equip = _conferir_pedido_da_os(conn, equipamento_id, tipo, prioridade, quantidade, problema, causa, responsavel, oficina, observacoes)
    if erro:
        return erro, None
    erro, unidade, quantidade = _unidade_e_quantidade_da_os(conn, equip, equipamento_id, unidade_id, quantidade, confirmou_quantidade)
    if erro:
        return erro, None

    if fornecedor_id and not conn.execute("SELECT 1 FROM fornecedores WHERE id=?", (fornecedor_id,)).fetchone():
        return "Fornecedor não encontrado. Volte à lista e abra de novo.", None

    erro, tipo, problema = _plano_e_problema_da_os(conn, equipamento_id, unidade_id, plano_id, tipo, problema)
    if erro:
        return erro, None
    erro, abertura, prevista = _datas_da_os(data_abertura, data_prevista, hoje)
    if erro:
        return erro, None
    erro, locacao_id = _contrato_da_os(conn, locacao_id, relatorio_id)
    if erro:
        return erro, None
    erro, h_abertura = _horimetro_da_abertura(unidade, horimetro_abertura)
    if erro:
        return erro, None

    cur = conn.execute(
        """INSERT INTO manutencao_os (equipamento_id, unidade_id, patrimonio, quantidade, tipo, plano_id, prioridade,
                                       status, problema, causa, responsavel, oficina, fornecedor_id, data_abertura,
                                       data_prevista, horimetro_abertura, locacao_id, relatorio_id, observacoes)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'aberta', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (equipamento_id, unidade_id or None, unidade["patrimonio"] if unidade else None, quantidade, tipo,
         plano_id or None, prioridade, problema, (causa or "").strip() or None, (responsavel or "").strip() or None,
         None if fornecedor_id else ((oficina or "").strip() or None), fornecedor_id or None, abertura, prevista,
         h_abertura, locacao_id or None, relatorio_id or None, (observacoes or "").strip() or None),
    )
    os_id = cur.lastrowid
    numero_os = f"OS-{os_id:06d}"
    conn.execute("UPDATE manutencao_os SET numero=? WHERE id=?", (numero_os, os_id))
    conn.execute(
        "INSERT INTO manutencao_os_historico (os_id, status, usuario, nota) VALUES (?, 'aberta', ?, 'OS aberta')",
        (os_id, usuario),
    )
    # horímetro informado acima da última leitura vira leitura de verdade
    if unidade and unidade["horimetro_ativo"] and h_abertura is not None and (
        unidade["horimetro_atual"] is None or h_abertura > unidade["horimetro_atual"]
    ):
        erro, _ = registrar_leitura(conn, unidade_id, h_abertura, abertura, responsavel or usuario,
                                    f"Leitura ao abrir a {numero_os}", origem="os", os_id=os_id, hoje=hoje,
                                    confirmou=confirmou_leitura)
        if erro:
            conn.execute("DELETE FROM manutencao_os WHERE id=?", (os_id,))
            return erro, None
    return None, os_id


CAMPOS_EDITAVEIS_OS = ["prioridade", "problema", "causa", "servico_realizado", "pecas_utilizadas",
                       "responsavel", "oficina", "fornecedor_id", "data_prevista", "observacoes"]


def atualizar_os(conn, os_id, **campos):
    os_row = conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
    if not os_row:
        return "Ordem de serviço não encontrada. Volte à lista e abra de novo."
    novos = {}
    for k, v in campos.items():
        if k not in CAMPOS_EDITAVEIS_OS:
            continue
        v = str(v if v is not None else "").strip() or None
        novos[k] = v
    erro = validar_textos(*(
        (rotulo, novos.get(campo), limite) for campo, rotulo, limite in (
            ("problema", "O problema", LIMITE_OBSERVACOES), ("causa", "A causa", LIMITE_OBSERVACOES),
            ("servico_realizado", "O serviço realizado", LIMITE_OBSERVACOES), ("pecas_utilizadas", "As peças utilizadas", LIMITE_OBSERVACOES),
            ("responsavel", "O responsável", LIMITE_NOME), ("oficina", "A oficina", LIMITE_NOME), ("observacoes", "O campo observações", LIMITE_OBSERVACOES))))
    if erro:
        return erro
    if novos.get("fornecedor_id"):
        try:
            novos["fornecedor_id"] = int(novos["fornecedor_id"])
        except ValueError:
            return "Fornecedor inválido. Escolha um da lista."
        if not conn.execute("SELECT 1 FROM fornecedores WHERE id=?", (novos["fornecedor_id"],)).fetchone():
            return "Fornecedor não encontrado. Volte à lista e abra de novo."
        novos["oficina"] = None  # o texto antigo da oficina dá lugar ao vínculo com o cadastro
    if "prioridade" in novos:
        if novos["prioridade"] is None:
            novos.pop("prioridade")
        elif novos["prioridade"] not in PRIORIDADES:
            return "Prioridade inválida. Escolha uma das opções da lista."
    if novos.get("data_prevista") and not data_valida(novos["data_prevista"]):
        return "Data prevista inválida. Escolha o dia no calendário."
    if novos.get("data_prevista") and os_row["data_abertura"] and novos["data_prevista"][:10] < os_row["data_abertura"][:10]:
        return (f"A data prevista ({_br(novos['data_prevista'][:10])}) não pode ser antes da abertura "
                f"({_br(os_row['data_abertura'][:10])}). Confira as duas datas.")
    if "problema" in novos and not novos["problema"]:
        if os_row["tipo"] == "corretiva":
            return "Descreva o problema que aconteceu."
        novos["problema"] = os_row["problema"]
    if not novos:
        return None
    conn.execute(
        f"UPDATE manutencao_os SET {', '.join(k + '=?' for k in novos)}, atualizado_em=datetime('now','localtime') WHERE id=?",
        [*novos.values(), os_id],
    )
    return None


def _registrar_status(conn, os_id, status, usuario=None, nota=None):
    conn.execute(
        "INSERT INTO manutencao_os_historico (os_id, status, usuario, nota) VALUES (?, ?, ?, ?)",
        (os_id, status, usuario, (nota or "").strip() or None),
    )


def mudar_status(conn, os_id, novo_status, usuario=None, nota=None):
    """Move a OS entre os status abertos, cancela ou reabre. Concluir tem função
    própria (concluir_os) porque exige o serviço realizado. Retorna erro ou None."""
    os_row = conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
    if not os_row:
        return "Ordem de serviço não encontrada. Volte à lista e abra de novo."
    if novo_status not in STATUS_OS:
        return "Situação inválida. Escolha uma das opções da lista."
    erro = validar_textos(("A nota", nota, LIMITE_OBSERVACOES))
    if erro:
        return erro
    if novo_status == "concluida":
        return "Para concluir use o botão Concluir, que pede o serviço realizado."
    if os_row["status"] == novo_status:
        return "A OS já está nessa situação."
    if os_row["status"] in ("concluida", "cancelada") and novo_status != "aberta":
        return "Esta OS já foi encerrada — reabra antes de mudar a situação."
    if os_row["status"] in ("concluida", "cancelada"):
        conn.execute(
            """UPDATE manutencao_os SET status='aberta', data_conclusao=NULL, horimetro_conclusao=NULL,
                                         atualizado_em=datetime('now','localtime') WHERE id=?""",
            (os_id,),
        )
        _registrar_status(conn, os_id, "aberta", usuario, nota or "OS reaberta")
        return None
    conn.execute(
        "UPDATE manutencao_os SET status=?, atualizado_em=datetime('now','localtime') WHERE id=?", (novo_status, os_id)
    )
    _registrar_status(conn, os_id, novo_status, usuario, nota)
    return None


def concluir_os(conn, os_id, servico_realizado, data_conclusao=None, horimetro_conclusao=None, usuario=None,
                nota=None, hoje=None, confirmou_leitura=False):
    """Conclui a OS: o equipamento é liberado automaticamente (deixa de bloquear
    locações). Retorna erro ou None."""
    os_row = conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
    if not os_row:
        return "Ordem de serviço não encontrada. Volte à lista e abra de novo."
    if os_row["status"] not in STATUS_ABERTOS:
        return "Só é possível concluir uma OS que ainda está em aberto."
    servico = (servico_realizado or "").strip() or (os_row["servico_realizado"] or "")
    if not servico:
        return "Informe o serviço realizado para concluir a OS."
    erro = validar_textos(("O serviço realizado", servico, LIMITE_OBSERVACOES), ("A nota", nota, LIMITE_OBSERVACOES))
    if erro:
        return erro
    conclusao = (data_conclusao or _hoje(hoje)).strip()[:10]
    if not data_valida(conclusao):
        return "Data de conclusão inválida. Escolha o dia no calendário."
    if conclusao > _hoje(hoje):
        return "A data de conclusão não pode ser no futuro."
    if conclusao < os_row["data_abertura"]:
        return "A conclusão não pode ser antes da abertura da OS."

    h_conclusao = None
    if os_row["unidade_id"]:
        unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (os_row["unidade_id"],)).fetchone()
        if unidade and unidade["horimetro_ativo"]:
            digitado = _ler_float(horimetro_conclusao)
            if digitado == "invalido":
                return "Horímetro inválido. Digite só números, por exemplo 1250."
            h_conclusao = digitado if digitado is not None else unidade["horimetro_atual"]
            if digitado is not None:
                erro, _ = registrar_leitura(
                    conn, unidade["id"], digitado, conclusao, os_row["responsavel"] or usuario,
                    f"Leitura ao concluir a {os_row['numero']}", origem="os", os_id=os_id, hoje=hoje,
                    confirmou=confirmou_leitura,
                )
                if erro:
                    return erro
    conn.execute(
        """UPDATE manutencao_os SET status='concluida', data_conclusao=?, horimetro_conclusao=?, servico_realizado=?,
                                     atualizado_em=datetime('now','localtime') WHERE id=?""",
        (conclusao, h_conclusao, servico, os_id),
    )
    _registrar_status(conn, os_id, "concluida", usuario, nota or "OS concluída — equipamento liberado")
    return None


def o_que_sai_com_a_exclusao(conn, os_id, custo_id=None):
    """Para a linha da Atividade, lido antes de apagar: a OS com o equipamento, os custos dela (ou só o `custo_id`) e o valor das contas a pagar que saem junto. None se a OS não existe."""
    os_row = conn.execute("SELECT o.numero, e.nome AS equipamento FROM manutencao_os o JOIN equipamentos e ON e.id=o.equipamento_id WHERE o.id=?", (os_id,)).fetchone()
    if not os_row:
        return None
    custos = conn.execute(
        """SELECT c.valor, c.descricao, c.categoria, p.valor AS conta_valor FROM manutencao_custos c LEFT JOIN contas_pagar p ON p.id=c.conta_pagar_id
           WHERE c.os_id=? AND (? IS NULL OR c.id=?)""", (os_id, custo_id, custo_id)).fetchall()
    return {"numero": os_row["numero"], "equipamento": os_row["equipamento"], "custos": custos, "contas": [c["conta_valor"] for c in custos if c["conta_valor"] is not None]}


def excluir_os(conn, os_id):
    os_row = conn.execute("SELECT status FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
    if not os_row:
        return "Ordem de serviço não encontrada. Volte à lista e abra de novo."
    if os_row["status"] not in ("aberta", "cancelada"):
        return "Só dá para excluir uma OS aberta (ainda sem andamento) ou cancelada — as demais fazem parte do histórico do equipamento."
    custos = conn.execute("SELECT * FROM manutencao_custos WHERE os_id=?", (os_id,)).fetchall()
    for custo in custos:  # antes de apagar qualquer coisa: uma conta já paga trava a exclusão
        if _conta_do_custo_paga(conn, custo):
            return _MSG_CONTA_PAGA
    for custo in custos:
        _apagar_conta_do_custo(conn, custo)
    conn.execute("DELETE FROM manutencao_os WHERE id=?", (os_id,))
    return None


_MSG_CONTA_PAGA = (
    "A conta a pagar deste custo já tem pagamento registrado — o custo não pode ser removido. "
    "Ajuste ou cancele o que for preciso no Financeiro."
)


def _conta_do_custo_paga(conn, custo):
    if not custo["conta_pagar_id"]:
        return False
    conta = conn.execute("SELECT valor_pago FROM contas_pagar WHERE id=?", (custo["conta_pagar_id"],)).fetchone()
    return bool(conta and (conta["valor_pago"] or 0) > 0)


def _apagar_conta_do_custo(conn, custo):
    """A conta a pagar nasceu do custo: se o custo sai e ela nunca recebeu pagamento, ela sai junto."""
    if custo["conta_pagar_id"]:
        conn.execute("DELETE FROM contas_pagar WHERE id=?", (custo["conta_pagar_id"],))


def adicionar_custo(conn, os_id, categoria, valor, descricao=None, gerar_conta=False, fornecedor_id=None, vencimento=None):
    """Lança um custo na OS. Com `gerar_conta`, o custo de peça ou serviço externo também vira uma CONTA A
    PAGAR no Financeiro (fornecedor, valor e vencimento) — o pagamento passa a ser registrado lá, e o custo
    da manutenção nunca mais some da vista do caixa. Sem `fornecedor_id`, vale o fornecedor da própria OS.
    Retorna a mensagem de erro, ou None."""
    os_row = conn.execute("SELECT numero, fornecedor_id FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
    if not os_row:
        return "Ordem de serviço não encontrada. Volte à lista e abra de novo."
    if categoria not in CATEGORIAS_CUSTO:
        return "Categoria de custo inválida. Escolha uma das opções da lista."
    erro = validar_textos(("A descrição do custo", descricao, LIMITE_NOME))
    if erro:
        return erro
    v = _ler_float(valor)
    if v is None or v == "invalido":
        return "Informe um valor válido (zero ou maior)."
    if v > 0:
        erro_valor = validar_valor(v, "O valor do custo")   # o teto de R$ 100 milhões (zero continua valendo: custo sem valor)
        if erro_valor:
            return erro_valor
    descricao = (descricao or "").strip() or None
    conta_id = None
    if gerar_conta:
        if v <= 0:
            return "Uma conta a pagar precisa de um valor maior que zero."
        fornecedor_id = fornecedor_id or os_row["fornecedor_id"]
        if not fornecedor_id:
            return "Escolha o fornecedor da conta a pagar (ou cadastre-o em Fornecedores)."
        if not conn.execute("SELECT 1 FROM fornecedores WHERE id=?", (fornecedor_id,)).fetchone():
            return "Fornecedor não encontrado. Volte à lista e abra de novo."
        erro_data, vencimento = validar_data(vencimento, "O vencimento da conta a pagar")
        if erro_data:
            return erro_data
        texto = f"{os_row['numero']} — {CATEGORIAS_CUSTO[categoria]}" + (f": {descricao}" if descricao else "")
        conta_id = conn.execute(
            """INSERT INTO contas_pagar (fornecedor_id, descricao, valor, vencimento, categoria, status)
               VALUES (?, ?, ?, ?, 'Manutenção', 'aberto')""",
            (fornecedor_id, texto, arredondar(v), vencimento),
        ).lastrowid
    conn.execute(
        "INSERT INTO manutencao_custos (os_id, categoria, descricao, valor, conta_pagar_id) VALUES (?, ?, ?, ?, ?)",
        (os_id, categoria, descricao, arredondar(v), conta_id),
    )
    return None


def remover_custo(conn, os_id, custo_id):
    custo = conn.execute("SELECT * FROM manutencao_custos WHERE id=? AND os_id=?", (custo_id, os_id)).fetchone()
    if not custo:
        return "Custo não encontrado. Volte à lista e abra de novo."
    if _conta_do_custo_paga(conn, custo):
        return _MSG_CONTA_PAGA
    _apagar_conta_do_custo(conn, custo)
    conn.execute("DELETE FROM manutencao_custos WHERE id=?", (custo_id,))
    return None


def custos_da_os(conn, os_id):
    """Custos da OS, cada um com a situação da conta a pagar gerada para ele (quando há): o quanto foi
    pago e o vencimento vivem na conta, no Financeiro — aqui só se lê."""
    linhas = conn.execute(
        """SELECT c.*, cp.status AS conta_status, cp.valor_pago AS conta_valor_pago, cp.vencimento AS conta_vencimento,
                  COALESCE(NULLIF(f.nome_fantasia, ''), f.razao_social) AS conta_fornecedor
           FROM manutencao_custos c
           LEFT JOIN contas_pagar cp ON cp.id = c.conta_pagar_id
           LEFT JOIN fornecedores f ON f.id = cp.fornecedor_id
           WHERE c.os_id=? ORDER BY c.id""",
        (os_id,),
    ).fetchall()
    return linhas, somar(c["valor"] for c in linhas)


def historico_status_os(conn, os_id):
    return conn.execute("SELECT * FROM manutencao_os_historico WHERE os_id=? ORDER BY id", (os_id,)).fetchall()


# ------------------------------------------------- histórico / custos por equipamento --

def historico(conn, equipamento_id, unidade_id=None):
    """Linha do tempo de manutenção de um equipamento (todas as unidades) ou de uma
    unidade: ordens de serviço (com problema, serviço, peças, custo e horímetro) e
    leituras de horímetro, da mais recente para a mais antiga."""
    filtro_os, params_os = "o.equipamento_id=?", [equipamento_id]
    filtro_h, params_h = "u.equipamento_id=?", [equipamento_id]
    if unidade_id:
        filtro_os += " AND o.unidade_id=?"
        params_os.append(unidade_id)
        filtro_h += " AND u.id=?"
        params_h.append(unidade_id)
    eventos = []
    for o in conn.execute(
        f"""SELECT o.*, COALESCE(NULLIF(f.nome_fantasia, ''), f.razao_social) AS fornecedor_nome,
                   (SELECT COALESCE(SUM(c.valor),0) FROM manutencao_custos c WHERE c.os_id=o.id) AS custo_total
            FROM manutencao_os o LEFT JOIN fornecedores f ON f.id = o.fornecedor_id WHERE {filtro_os}""",
        params_os,
    ).fetchall():
        eventos.append({"tipo": "os", "quando": o["data_abertura"], "ordem": o["id"], "os": dict(o)})
    for h in conn.execute(
        f"""SELECT h.*, u.patrimonio FROM horimetro_leituras h JOIN equipamento_unidades u ON u.id=h.unidade_id
            WHERE {filtro_h} AND h.origem != 'os'""",
        params_h,
    ).fetchall():
        eventos.append({"tipo": "leitura", "quando": h["data_leitura"], "ordem": h["id"], "leitura": dict(h)})
    eventos.sort(key=lambda e: (e["quando"], e["ordem"]), reverse=True)
    return eventos


# as OS com o nome do equipamento e o custo total (a soma dos custos de cada uma); quem usa completa com `WHERE ...` (e ORDER BY / LIMIT, se quiser)
SQL_OS_COM_CUSTO = """SELECT o.*, e.nome AS equipamento_nome,
                   (SELECT COALESCE(SUM(c.valor),0) FROM manutencao_custos c WHERE c.os_id=o.id) AS custo_total
            FROM manutencao_os o JOIN equipamentos e ON e.id=o.equipamento_id"""


def custos_por_categoria(conn, onde, params):
    """{categoria: valor} do que as OS escolhidas por `onde` (um trecho de WHERE sobre `o`, a tabela manutencao_os) custaram, com todas as categorias (0,0 se nada)."""
    por_categoria = {c: 0.0 for c in CATEGORIAS_CUSTO}
    for r in conn.execute(
        f"""SELECT c.categoria, SUM(c.valor) v FROM manutencao_custos c JOIN manutencao_os o ON o.id=c.os_id
            WHERE {onde} GROUP BY c.categoria""",
        params,
    ).fetchall():
        por_categoria[r["categoria"]] = arredondar(r["v"])
    return por_categoria


def custos_resumo(conn, equipamento_id=None, unidade_id=None):
    """Quanto a manutenção já custou (OS não canceladas): total, por categoria e por nº de OS."""
    where, params = ["o.status != 'cancelada'"], []
    if equipamento_id:
        where.append("o.equipamento_id=?")
        params.append(equipamento_id)
    if unidade_id:
        where.append("o.unidade_id=?")
        params.append(unidade_id)
    w = " AND ".join(where)
    n_os = conn.execute(f"SELECT COUNT(*) c FROM manutencao_os o WHERE {w}", params).fetchone()["c"]
    por_categoria = custos_por_categoria(conn, w, params)
    return {"total": somar(por_categoria.values()), "n_os": n_os, "por_categoria": por_categoria}


def os_do_contexto(conn, locacao_id=None, relatorio_id=None):
    """OS abertas a partir de um contrato ou de um relatório (rastreabilidade)."""
    where, params = [], []
    if locacao_id:
        where.append("o.locacao_id=?")
        params.append(locacao_id)
    if relatorio_id:
        where.append("o.relatorio_id=?")
        params.append(relatorio_id)
    if not where:
        return []
    return conn.execute(
        f"""SELECT o.*, e.nome AS equipamento_nome FROM manutencao_os o
            JOIN equipamentos e ON e.id = o.equipamento_id WHERE {' AND '.join(where)} ORDER BY o.id DESC""",
        params,
    ).fetchall()

TIPOS_DE_TROCA = ("troca_parcial", "troca_total")


def unidade_do_atalho(conn, tipo_do_relatorio, mov):
    """O número da unidade (máquina) que o atalho "Abrir manutenção" de uma movimentação do relatório deve ligar à OS, ou None: se o patrimônio dela (o que saiu, na troca; o do item, nos outros
    tipos) bate com uma unidade cadastrada do equipamento, a OS já nasce ligada a ela. `mov` precisa de patrimonio_retirado, item_numero_controle e item_equipamento_id."""
    patrimonio = mov["patrimonio_retirado"] if tipo_do_relatorio in TIPOS_DE_TROCA else mov["item_numero_controle"]
    if not patrimonio or not mov["item_equipamento_id"]:
        return None
    unidade = conn.execute("SELECT id FROM equipamento_unidades WHERE patrimonio=? AND equipamento_id=?", (patrimonio, mov["item_equipamento_id"])).fetchone()
    return unidade["id"] if unidade else None


def atalhos_de_manutencao_do_relatorio(conn, locacao_id, relatorio_id):
    """Os links "Abrir manutenção" de um relatório que voltou com defeito, um por equipamento, para a faixa que aparece logo depois de salvá-lo (MEL-05 da revisão geral de 10/11/2026): lista de
    {equipamento, patrimonio (ou None), url}. É o mesmo endereço do botão "Abrir manutenção" da ficha do relatório. Vem vazia se o relatório não existe, não é deste contrato, é remessa
    (a remessa só entrega), não tem a marca "com defeito" ou o contrato não é do sistema; e quem já tem uma OS aberta a partir deste relatório não é oferecido de novo."""
    relatorio = conn.execute(
        """SELECT r.id, r.tipo, r.com_defeito FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
           WHERE r.id=? AND r.locacao_id=? AND l.origem='sistema'""", (relatorio_id, locacao_id)).fetchone()
    if not relatorio or not relatorio["com_defeito"] or relatorio["tipo"] == "remessa":
        return []
    ja_abertas = {o["equipamento_id"] for o in os_do_contexto(conn, relatorio_id=relatorio_id)}
    atalhos = []
    for mov in conn.execute(
        """SELECT rm.patrimonio_retirado, li.equipamento_id AS item_equipamento_id, li.numero_controle AS item_numero_controle, e.nome AS equipamento_nome
           FROM relatorio_movimentacoes rm JOIN locacao_itens li ON li.id = rm.locacao_item_id JOIN equipamentos e ON e.id = li.equipamento_id
           WHERE rm.relatorio_id=? ORDER BY rm.id""", (relatorio_id,)).fetchall():
        if mov["item_equipamento_id"] in ja_abertas:
            continue
        unidade_id = unidade_do_atalho(conn, relatorio["tipo"], mov)
        alvo = f"equipamento_id={mov['item_equipamento_id']}" + (f"&unidade_id={unidade_id}" if unidade_id else "") + f"&locacao_id={locacao_id}&relatorio_id={relatorio_id}"
        patrimonio = conn.execute("SELECT patrimonio FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()["patrimonio"] if unidade_id else None
        atalhos.append({"equipamento": mov["equipamento_nome"], "patrimonio": patrimonio, "url": f"/manutencao/os/nova?{alvo}&tipo=corretiva"})
    return atalhos
