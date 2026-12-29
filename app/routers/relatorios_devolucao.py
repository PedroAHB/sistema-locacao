"""Relatórios do contrato: remessa, devolução (parcial e total), troca (parcial e total) e assistência técnica — formulário, simulação do valor, ficha, edição e
exclusão, com as regras de estoque, patrimônio, horímetro, cronologia e cobrança de cada tipo. As rotas continuam sob /locacoes/{id}/relatorio/... (mesmo
prefixo do contrato, em app/routers/locacoes.py).
"""

from dataclasses import dataclass
from fastapi import APIRouter, Form, Query, Request, Depends
from fastapi.responses import HTMLResponse, JSONResponse

from app import manutencao as manut
from app.confirmacao import exigir_confirmacao
from app.database import get_connection
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.dinheiro import arredondar, centavos, excede, finito, reais, somar
from app.utils import (
    AJUDA_DOS_TIPOS_RELATORIO, PERIODOS, TIPOS_COBRADOS, TIPOS_RELATORIO, aviso_de_parcelas_acima_do_contrato, base_ctx, calcular_financeiro_locacao, calcular_saldo_locacao,
    acessorios_do_contrato, acessorios_para_a_calculadora, contrato_totalmente_devolvido, gravar_acessorios_da_remessa, ler_acessorios_do_formulario,
    pagamento_registrado_no_contrato, recusa_parcelas_acima_do_contrato, valor_do_contrato_com,
    calcular_valores_devolucoes, composicao_valor_contrato, equip_json_com_uso, equipamentos_com_unidades, fmt_data_hora, fmt_moeda, json_para_tela, marcou,
    rebaixar_total_sem_cobertura, recalcular_valor_total_contrato, recalcular_valores_devolucoes, redirect_msg, registrar_excecao_de_estoque,
    snapshot_precos, unidades_para_selecao, validar_cronologia_dos_relatorios, validar_estoque, validar_patrimonios, mapa_patrimonios_em_posse, verificar_restricao_do_cliente,
    somar_excecao_de_restricao, MOTIVO_MINIMO_EXCECAO, valor_disponivel_para_pagamento,
    valor_exibicao_locacao, valor_pago_no_contrato, valor_realizado_do_contrato, valor_relatorio, SEM_NUMERO, numero_do_contrato_sql,
    locacao_com_cliente,
)
from app.validacao import (
    DIAS_A_FRENTE_DO_RELATORIO, LIMITE_CODIGO, LIMITE_ENDERECO, LIMITE_NOME, LIMITE_OBSERVACOES, data_ainda_nao_chegou, data_alem_do_limite, data_anterior,
    ultimo_dia_sem_confirmar, validar_data_hora, validar_forma_pagamento, validar_teto, validar_textos,
)


router = APIRouter(prefix="/locacoes")


def _erro_nos_textos_do_relatorio(numero_relatorio, responsavel_recebimento, condicao_equipamentos, observacoes, motivo, causa_provavel,
                                  servico_realizado, pecas_utilizadas, resultado, **listas):
    """Tamanho dos textos livres de um relatório (novo ou corrigido): número até 40 caracteres, responsável 120, motivo 200, os textos
    longos 500; as listas de códigos por item (patrimônios, número de controle, período...) até 40 cada. Retorna a mensagem, ou None."""
    erro = validar_textos(
        ("O número do relatório", numero_relatorio, LIMITE_CODIGO), ("O nome de quem recebeu", responsavel_recebimento, LIMITE_NOME),
        ("A condição dos equipamentos", condicao_equipamentos, LIMITE_OBSERVACOES), ("O campo observações", observacoes, LIMITE_OBSERVACOES),
        ("O motivo", motivo, LIMITE_ENDERECO), ("A causa provável", causa_provavel, LIMITE_OBSERVACOES),
        ("O serviço realizado", servico_realizado, LIMITE_OBSERVACOES), ("As peças utilizadas", pecas_utilizadas, LIMITE_OBSERVACOES),
        ("O resultado", resultado, LIMITE_OBSERVACOES),
    )
    if erro:
        return erro
    rotulos = {"periodo": "O período", "equipamento_substituto_id": "O equipamento substituto", "patrimonio_retirado": "O patrimônio retirado",
               "patrimonio_novo": "O patrimônio novo", "novo_periodo": "O período do item novo", "novo_numero_controle": "O número de controle",
               "horimetro_leitura": "A leitura do horímetro"}
    for nome, valores in listas.items():
        for valor in (valores if isinstance(valores, (list, tuple)) else []):
            erro = validar_textos((rotulos[nome], valor, LIMITE_CODIGO))
            if erro:
                return erro
    return None


_POE_OU_TIRA = {"remessa": 1, "devolucao_parcial": -1, "devolucao_total": -1, "troca_parcial": -1, "troca_total": -1}       # a assistência não põe nem tira


def _efeito_nas_linhas(tipo, movimentos):
    """Quantas peças o relatório põe (+) ou tira (-) em cada linha do contrato: {id do item: peças}."""
    efeito = {}
    for m in movimentos:
        efeito[m["item_id"]] = efeito.get(m["item_id"], 0) + _POE_OU_TIRA.get(tipo, 0) * (m["quantidade"] or 0)
    return efeito


def _efeito_no_estoque(equipamento_do_item, tipo, movimentos, itens_novos=()):
    """Quantas peças de cada equipamento o relatório põe (+) ou tira (-) das mãos do cliente ({equipamento_id: peças}): as linhas do contrato, os equipamentos
    novos da remessa e, na troca, o que entra no lugar (por um do mesmo equipamento, dá zero). `equipamento_do_item` é {id do item: equipamento_id}."""
    partes = [(equipamento_do_item.get(item_id), qtd) for item_id, qtd in _efeito_nas_linhas(tipo, movimentos).items()]
    partes += [(equip["id"], qtd) for equip, qtd, *_resto in itens_novos]
    if tipo in ("troca_parcial", "troca_total"):
        partes += [(m.get("equipamento_substituto_id") or equipamento_do_item.get(m["item_id"]), m.get("quantidade_substituta") or m["quantidade"] or 0) for m in movimentos]
    efeito = {}
    for eq, qtd in partes:
        if eq:
            efeito[eq] = efeito.get(eq, 0) + qtd
    return efeito


def _aumento(depois, antes):
    """O que passa a estar a mais com o cliente, comparando os dois efeitos: {chave: peças}. Igual ou menor não aparece."""
    return {k: depois.get(k, 0) - antes.get(k, 0) for k in {**antes, **depois} if depois.get(k, 0) > antes.get(k, 0)}


def _numero_do_contrato(locacao_id):
    """O número do contrato para a Atividade (conexão própria, depois da gravação)."""
    conn = get_connection()
    try:
        r = conn.execute(f"SELECT {numero_do_contrato_sql('', SEM_NUMERO)} n FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
        return r["n"] if r else f"#{locacao_id}"
    finally:
        conn.close()


def _id_do_relatorio_com_defeito(locacao_id, f):
    """O número do relatório que acabou de ser gravado, quando ele voltou com defeito (e não é remessa, que só entrega); senão None. Vai no endereço da ficha do contrato para a faixa de depois de
    salvar oferecer "Abrir manutenção" (MEL-05 da revisão geral de 10/11/2026). Conexão própria, depois da gravação."""
    if not marcou(f.com_defeito) or f.tipo == "remessa":
        return None
    conn = get_connection()
    try:
        achado = conn.execute("SELECT id FROM relatorios_devolucao WHERE numero=? AND locacao_id=? AND com_defeito=1", (f.numero_relatorio, locacao_id)).fetchone()
        return achado["id"] if achado else None
    finally:
        conn.close()


def _relatorio_gravado(conn, relatorio_id):
    """(tipo, movimentos) de um relatório como está no banco: é o "antes" de uma correção ou exclusão. Relatório novo (None): nada."""
    if relatorio_id is None:
        return "", []
    tipo = conn.execute("SELECT tipo FROM relatorios_devolucao WHERE id=?", (relatorio_id,)).fetchone()["tipo"]
    return tipo, [
        {"item_id": r["locacao_item_id"], "quantidade": r["quantidade"], "equipamento_substituto_id": r["equipamento_substituto_id"],
         "quantidade_substituta": r["quantidade_substituta"]}
        for r in conn.execute("SELECT * FROM relatorio_movimentacoes WHERE relatorio_id=?", (relatorio_id,)).fetchall()]


def _erro_na_unidade_que_vai(conn, locacao_id, linhas, numeros):
    """A unidade cadastrada (patrimônio) de uma linha que recebe peça não pode estar com outro cliente agora, nem em outra linha deste contrato. `linhas`: ids dos
    itens; `numeros`: {id do item: patrimônio}. O texto livre no número de controle, que não é uma unidade cadastrada, não é conferido. Retorna a mensagem, ou None."""
    unidades = {r["patrimonio"] for r in conn.execute("SELECT patrimonio FROM equipamento_unidades").fetchall()}
    linhas = [i for i in linhas if numeros.get(i) in unidades]
    if not linhas:
        return None
    ocupadas = mapa_patrimonios_em_posse(conn)
    com_o_cliente = {s["item_id"] for s in calcular_saldo_locacao(conn, locacao_id)[0] if s["em_posse"] > 0}
    for item_id in linhas:
        posse = ocupadas.get(numeros[item_id])
        if posse and posse["locacao_id"] != locacao_id:
            return f'A unidade "{numeros[item_id]}" já está com o cliente {posse["cliente_nome"] or "—"} no contrato {posse["numero_contrato"]}.'
        if posse and item_id not in com_o_cliente:
            return f'A unidade "{numeros[item_id]}" já está com o cliente em outra linha deste contrato.'
    return None


def _conferir_o_que_vai_para_o_cliente(conn, voltar, locacao_id, relatorio_id, tipo, movimentos, itens_novos, confirmou, motivo):
    """O que passa a estar A MAIS com o cliente (numa remessa ou troca nova, ou ao corrigir ou excluir um relatório, em relação ao que ele já tinha feito) tem de
    existir para ir: a unidade não pode estar com outro cliente, a peça não pode estar parada por manutenção e a quantidade tem de caber no estoque livre. A unidade
    que está em outro lugar é sempre recusada, e a remessa de peça parada também; passar do estoque, ou desfazer a devolução de uma peça que parou depois, segue com
    a exceção confirmada (caixa e motivo). Excluir é o relatório sem tipo e sem movimentos.
    Retorna (resposta de recusa ou None, o aumento por equipamento, exceção confirmada ou None)."""
    itens = {r["id"]: r for r in conn.execute("SELECT id, equipamento_id, numero_controle FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()}
    equipamento_do_item = {i: r["equipamento_id"] for i, r in itens.items()}
    tipo_antes, movimentos_antes = _relatorio_gravado(conn, relatorio_id)
    linhas = _aumento(_efeito_nas_linhas(tipo, movimentos), _efeito_nas_linhas(tipo_antes, movimentos_antes))
    erro = _erro_na_unidade_que_vai(conn, locacao_id, linhas, {i: r["numero_controle"] for i, r in itens.items()})
    parada = None if erro else manut.validar_disponibilidade(conn, [(itens[i]["equipamento_id"], itens[i]["numero_controle"]) for i in linhas])
    if erro or (parada and tipo == "remessa"):
        return redirect_msg(voltar, erro or parada, "danger"), None, None

    pedir_excecao = voltar + ("&" if "?" in voltar else "?") + "estoque=1"
    motivo = " ".join(_so_texto(motivo).split())
    if parada and not (confirmou and len(motivo) >= MOTIVO_MINIMO_EXCECAO):
        return redirect_msg(
            pedir_excecao, f"{parada} Isto põe a peça de volta com o cliente. Para seguir mesmo assim, marque a confirmação e escreva o motivo "
                           f"(pelo menos {MOTIVO_MINIMO_EXCECAO} letras).", "danger"), None, None
    aumento = _aumento(_efeito_no_estoque(equipamento_do_item, tipo, movimentos, itens_novos), _efeito_no_estoque(equipamento_do_item, tipo_antes, movimentos_antes))
    erro, excecao = validar_estoque(conn, aumento, confirmou, motivo)
    if erro:
        return redirect_msg(pedir_excecao, erro, "danger"), None, None
    if parada:
        excecao = {"texto": "; ".join(t for t in (parada.rstrip("."), excecao and excecao["texto"]) if t), "motivo": motivo}
    return None, aumento, excecao


def _conferir_restricao_da_remessa(conn, voltar, locacao, f, relatorio_id, aumento, usuario):
    """Remessa para cliente com restrição pede a mesma autorização, com motivo, de um contrato novo; ao corrigir uma remessa, só se ela passa a levar mais
    equipamento. Retorna (resposta de recusa ou None, exceção autorizada ou None)."""
    if f.tipo != "remessa" or not (relatorio_id is None or aumento):
        return None, None
    erro, excecao = verificar_restricao_do_cliente(conn, locacao["cliente_id"], marcou(f.excecao_restricao), _so_texto(f.excecao_motivo), usuario)
    if erro:
        return redirect_msg(voltar + ("&" if "?" in voltar else "?") + "restricao=1", erro, "danger"), None
    return None, excecao


def _ler_valor(texto):
    """Valor em reais digitado num formulário (vazio = None), já arredondado a 2 casas. "nan" e "inf", que o
    campo ainda deixa passar, viram valor inválido (-1), recusado logo em seguida como negativo."""
    texto = (texto or "").strip()
    if not texto:
        return None
    try:
        v = float(texto.replace(",", "."))
    except ValueError:
        return -1.0
    return arredondar(v) if finito(v) else -1.0


def _checar_numero_em_uso(conn, relatorio_id, numero_relatorio):
    """Retorna a mensagem de erro se o número de relatório já pertencer a outro
    relatório (de qualquer contrato), ou None se estiver livre para usar."""
    em_uso = conn.execute(
        "SELECT id FROM relatorios_devolucao WHERE numero=? AND id IS NOT ?", (numero_relatorio, relatorio_id)
    ).fetchone()
    if em_uso:
        return f'O número de relatório "{numero_relatorio}" já está em uso.'
    return None


_QUEM_SE_MOVIMENTA = {
    "devolucao_parcial": "A devolução", "devolucao_total": "A devolução", "remessa": "A remessa",
    "troca_parcial": "A troca", "troca_total": "A troca", "assistencia_tecnica": "A assistência técnica",
}


AVISO_DATA_FUTURA = "A data do relatório ainda não chegou; confira se está certa."


def _validar_datas_do_relatorio(tipo, data_hora, data_hora_prevista_termino, data_inicio_contrato):
    """Data e hora do relatório (e o término previsto da remessa): têm de ser dias que existem, com o ano entre 2000 e
    2100, e o relatório não pode ser anterior ao início do contrato. Data no futuro é aceita, com aviso (decisão do dono
    do sistema: o relatório registra o que já aconteceu, mas a pessoa pode estar lançando antes).
    Retorna (erro, data_hora, término previsto, aviso) já no formato do banco."""
    erro, data_hora_fmt = validar_data_hora(data_hora, "A data do relatório")
    if erro:
        return erro, None, None, None
    if data_hora_fmt and data_anterior(data_hora_fmt, data_inicio_contrato):
        quem = _QUEM_SE_MOVIMENTA.get(tipo, "O relatório")
        return (f"{quem} não pode ser antes do início do contrato, que foi em {fmt_data_hora(data_inicio_contrato)}. "
                "Confira a data e a hora."), None, None, None
    erro, termino = validar_data_hora(data_hora_prevista_termino, "O término previsto")
    if erro:
        return erro, None, None, None
    aviso = AVISO_DATA_FUTURA if data_ainda_nao_chegou(data_hora_fmt) else None
    return None, data_hora_fmt, termino, aviso


def _dados_para_os_movimentos(conn, locacao_id, eh_remessa, eh_troca):
    """O que a montagem dos movimentos lê do banco: os preços do catálogo de hoje (remessa), o catálogo completo (troca), o patrimônio de cada
    item do contrato e os equipamentos cujas unidades são cadastradas. Retorna (dados_itens, equipamentos_cache, numeros_itens, com_unidades)."""
    # preços do catálogo de hoje, guardados na remessa (a cobrança da devolução usa esses)
    dados_itens = {
        r["id"]: dict(r)
        for r in conn.execute(
            """SELECT li.id, e.tipo_precificacao, e.preco_diaria, e.preco_semana, e.preco_quinzena, e.preco_mes
               FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
               WHERE li.locacao_id=?""",
            (locacao_id,),
        ).fetchall()
    } if eh_remessa else {}
    # catálogo completo, para o que entra no lugar numa troca (precisa do nome e dos preços dele
    # para virar um item de contrato de verdade — ver o comentário de novos_itens_substitutos em _montar_movimentos)
    equipamentos_cache = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM equipamentos").fetchall()} if eh_troca else {}
    # patrimônio de cada item do contrato e equipamentos cujas unidades são cadastradas
    numeros_itens = {
        r["id"]: r["numero_controle"]
        for r in conn.execute("SELECT id, numero_controle FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()
    }
    return dados_itens, equipamentos_cache, numeros_itens, equipamentos_com_unidades(conn)


def _erro_no_item_do_movimento(saldo, item_id, qtd, periodo_item, eh_remessa, relatorio_id_excluir, numeros_itens, com_unidades):
    """As recusas de um item do relatório, na ordem: item que não é do contrato, quantidade acima do que está em posse, remessa sem período e
    remessa de mais uma peça de uma unidade individual (patrimônio). Retorna a mensagem, ou None."""
    if not saldo:
        return "Item inválido. Recarregue a página e tente de novo."
    if not eh_remessa and qtd > saldo["em_posse"]:
        sufixo = " (sem este relatório)" if relatorio_id_excluir else ""
        return (
            f'"{saldo["nome"]}": só há {saldo["em_posse"]} com o cliente{sufixo} — '
            f'não é possível movimentar {qtd}.'
        )
    if eh_remessa and periodo_item not in PERIODOS:
        return f'"{saldo["nome"]}": selecione o período da remessa.'
    if eh_remessa and numeros_itens.get(item_id) and saldo["equipamento_id"] in com_unidades and saldo["contratado"] + qtd > 1:
        # a unidade individual (patrimônio) não se multiplica: mais uma unidade é uma linha nova
        return (
            f'"{saldo["nome"]}": a unidade {numeros_itens[item_id]} já é uma linha do contrato e cada unidade vai '
            'em uma linha própria. Para alugar mais uma, use "Adicionar equipamento novo" e escolha o patrimônio.'
        )
    return None


def _conferir_a_troca_do_item(conn, relatorio_id_excluir, saldo, item_id, qtd, substituto_id, patrim_retirado, patrim_novo, numeros_itens, equipamentos_cache):
    """Uma troca: o que entra no lugar não pode estar parado por manutenção e o patrimônio retirado tem de ser uma unidade cadastrada do item.
    Retorna (mensagem de recusa ou None, patrimônio retirado, linha da unidade que entra — para validar junto com as outras —, item de contrato a criar
    para o que entra no lugar ou None)."""
    # o que entra no lugar não pode estar parado por manutenção (a unidade que já
    # constava neste relatório, se estiver sendo editado, passa)
    ja_registrados = set()
    if relatorio_id_excluir:
        ja_registrados = {
            r["patrimonio_novo"] for r in conn.execute(
                "SELECT patrimonio_novo FROM relatorio_movimentacoes WHERE relatorio_id=? AND patrimonio_novo IS NOT NULL",
                (relatorio_id_excluir,),
            ).fetchall()
        }
    bloqueio = manut.validar_disponibilidade(
        conn, [(substituto_id or saldo["equipamento_id"], patrim_novo)], ignorar_patrimonios=ja_registrados,
    )
    if bloqueio:
        return bloqueio, patrim_retirado, None, None
    # o patrimônio retirado, se digitado, é uma unidade cadastrada do equipamento do item; em branco
    # vale o patrimônio do próprio item. O que entra no lugar é conferido junto, depois do laço
    if patrim_retirado and saldo["equipamento_id"] is not None:
        cadastradas = {
            r["patrimonio"] for r in conn.execute(
                "SELECT patrimonio FROM equipamento_unidades WHERE equipamento_id=?", (saldo["equipamento_id"],)
            ).fetchall()
        }
        if cadastradas and patrim_retirado not in cadastradas:
            return f'O patrimônio retirado "{patrim_retirado}" não está cadastrado em "{saldo["nome"]}".', patrim_retirado, None, None
    patrim_retirado = patrim_retirado or numeros_itens.get(item_id) or ""
    linha_nova_unidade = {"equipamento_id": substituto_id or saldo["equipamento_id"], "numero": patrim_novo, "quantidade": qtd}
    novo_item = None
    equip_substituto = equipamentos_cache.get(substituto_id or saldo["equipamento_id"])
    if equip_substituto:
        novo_item = {
            "equipamento_id": equip_substituto["id"], "descricao_original": equip_substituto["nome"],
            "quantidade": qtd, "numero_controle": patrim_novo or None,
            "precos_json": snapshot_precos(equip_substituto),
            "item_original_id": item_id,   # o item do contrato que saiu nesta troca (a cobrança do substituto depende dele)
        }
    return None, patrim_retirado, linha_nova_unidade, novo_item


def _erro_no_total_do_tipo(tipo, movimentos, saldo_por_item):
    """"Devolução total" tem de deixar nada em posse no contrato inteiro; "Troca total" nada do item trocado. Retorna a mensagem, ou None."""
    if tipo == "devolucao_total":
        movidos = {m["item_id"]: m["quantidade"] for m in movimentos}
        for item_id, saldo in saldo_por_item.items():
            if saldo["em_posse"] - movidos.get(item_id, 0) != 0:
                return (
                    "Ainda sobraria equipamento com o cliente com essas quantidades — "
                    'use "Devolução parcial" em vez de "Devolução total".'
                )

    if tipo == "troca_total":
        # "Total" é por item trocado (ao contrário de "Devolução total", que é do contrato inteiro):
        # sobrar em posse do que esta troca deveria zerar é sinal de que devia ser "Troca parcial"
        for m in movimentos:
            saldo = saldo_por_item[m["item_id"]]
            if saldo["em_posse"] - m["quantidade"] != 0:
                return (
                    f'"{saldo["nome"]}": ainda sobraria {saldo["em_posse"] - m["quantidade"]} com o '
                    'cliente com essa quantidade — use "Troca parcial" em vez de "Troca total".'
                )
    return None


def _montar_movimentos(
    conn, locacao_id, relatorio_id_excluir, tipo, data_hora_fmt, motivo,
    locacao_item_id, quantidade, periodo, equipamento_substituto_id, patrimonio_retirado, patrimonio_novo,
):
    """Valida as quantidades contra o saldo atual (desconsiderando o próprio relatório
    quando for uma edição) e monta a lista de movimentos prontos para gravar, cada um
    já com seu valor calculado segundo a regra do tipo:

    - remessa: só registra a ENTREGA — não cobra nada agora. Guarda o período previsto e
      uma foto dos preços do catálogo de hoje; a cobrança nasce na devolução, pelos dias
      que o equipamento realmente ficar com o cliente (ver calcular_valores_devolucoes);
    - devolução (parcial/total): o que vem do contrato original mantém o preço travado
      nele, rateado pelos dias corridos desde o início; o que veio de remessa é cobrado
      pela faixa de preço dos dias que ficou com o cliente;
    - troca e assistência técnica: não geram valor automático — a troca não altera o
      valor da locação por padrão, e eventual custo extra (dano, peça, etc.) é
      lançado à parte, em "valor pago".

    Retorna (erro, movimentos, valor_total_calculado, novos_itens_substitutos). Quando `erro` não é
    None, os outros valores vêm vazios/zero e nada deve ser gravado. `novos_itens_substitutos` (só
    troca) é a lista de itens de contrato a criar para o que entra no lugar — ver _criar_substitutos_de_troca."""
    saldo_itens, _ = calcular_saldo_locacao(conn, locacao_id, excluir_relatorio_id=relatorio_id_excluir)
    saldo_por_item = {s["item_id"]: s for s in saldo_itens}

    eh_remessa = tipo == "remessa"
    eh_troca = tipo in ("troca_parcial", "troca_total")
    eh_assistencia = tipo == "assistencia_tecnica"
    eh_motivo_aplicavel = eh_troca or eh_assistencia

    dados_itens, equipamentos_cache, numeros_itens, com_unidades = _dados_para_os_movimentos(conn, locacao_id, eh_remessa, eh_troca)
    linhas_novas_unidades = []  # troca: unidades que entram no lugar, validadas todas juntas depois do laço
    # troca: um item de contrato novo por movimento com substituto — sem isso, o que entra no lugar não
    # existe em canto nenhum do sistema (nem no saldo deste contrato, nem na disponibilidade do catálogo),
    # e um equipamento por quantidade (sem unidade cadastrada) aparece disponível mesmo já estando com o
    # cliente. Só é criado depois que toda validação (inclusive a confirmação de valor pago) já passou.
    novos_itens_substitutos = []

    movimentos = []
    for i, (item_id, qtd) in enumerate(zip(locacao_item_id, quantidade)):
        if qtd <= 0:
            continue
        saldo = saldo_por_item.get(item_id)
        periodo_item = periodo[i].strip() if i < len(periodo) else ""
        erro = _erro_no_item_do_movimento(saldo, item_id, qtd, periodo_item, eh_remessa, relatorio_id_excluir, numeros_itens, com_unidades)
        if erro:
            return erro, [], 0, []

        substituto_id = None
        if eh_troca and i < len(equipamento_substituto_id) and equipamento_substituto_id[i].strip():
            substituto_id = int(equipamento_substituto_id[i])
        patrim_retirado = patrimonio_retirado[i].strip() if (eh_troca and i < len(patrimonio_retirado)) else ""
        patrim_novo = patrimonio_novo[i].strip() if (eh_troca and i < len(patrimonio_novo)) else ""

        if eh_troca:
            erro, patrim_retirado, linha_nova_unidade, novo_item = _conferir_a_troca_do_item(
                conn, relatorio_id_excluir, saldo, item_id, qtd, substituto_id, patrim_retirado, patrim_novo, numeros_itens, equipamentos_cache)
            if erro:
                return erro, [], 0, []
            linhas_novas_unidades.append(linha_nova_unidade)
            if novo_item:
                novos_itens_substitutos.append(novo_item)

        movimentos.append({
            "item_id": item_id, "quantidade": qtd, "periodo": periodo_item if eh_remessa else None,
            "equipamento_substituto_id": substituto_id,
            "quantidade_substituta": qtd if substituto_id else None,
            "patrimonio_retirado": patrim_retirado or None, "patrimonio_novo": patrim_novo or None,
            "motivo": motivo.strip() if (eh_motivo_aplicavel and motivo.strip()) else None,
            "precos_json": snapshot_precos(dados_itens.get(item_id, {})) if eh_remessa else None,
            "valor_calculado": None,  # remessa, troca e assistência não cobram aqui; devolução, logo abaixo
        })

    if linhas_novas_unidades:
        # a unidade que entra no lugar passa a estar com o cliente: tem de ser cadastrada, do equipamento
        # certo e livre (o que este relatório já registrava, se estiver sendo editado, não conta contra ele)
        erro_patrimonio = validar_patrimonios(conn, linhas_novas_unidades, ignorar_relatorio_id=relatorio_id_excluir)
        if erro_patrimonio:
            return erro_patrimonio, [], 0, []

    erro = _erro_no_total_do_tipo(tipo, movimentos, saldo_por_item)
    if erro:
        return erro, [], 0, []

    if tipo in TIPOS_COBRADOS and movimentos:
        # a cobrança de uma devolução depende das anteriores (o que sai primeiro é o contrato
        # original, depois cada remessa), então é calculada com o contrato todo, sem este relatório
        valores = calcular_valores_devolucoes(
            conn, locacao_id, excluir_relatorio_id=relatorio_id_excluir,
            extra={"tipo": tipo, "data_hora": data_hora_fmt, "movimentos": movimentos},
        )["por_movimento"]
        for i, m in enumerate(movimentos):
            m["valor_calculado"] = valores.get(("extra", i))

    valor_total = somar(m["valor_calculado"] or 0 for m in movimentos)
    return None, movimentos, valor_total, novos_itens_substitutos


def _validar_itens_novos_remessa(conn, locacao_id, novo_equipamento_id, nova_quantidade, novo_periodo, novo_numero_controle):
    """Só para Remessa: valida equipamentos do catálogo que ainda não fazem parte deste
    contrato — o caso do cliente que só tinha 1 rompedor e, numa remessa, aluga também
    um gerador. Não escreve nada no banco; retorna (erro, itens_validos), cada item
    válido como (equip_dict, quantidade, periodo, numero_controle), prontos para virar
    uma nova linha de locacao_itens quando a movimentação for de fato gravada (só depois
    que toda a validação passar, inclusive a confirmação de valor pago)."""
    ja_no_contrato = {
        r["equipamento_id"]
        for r in conn.execute("SELECT DISTINCT equipamento_id FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()
    }
    equipamentos_cache = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND status != 'inativo'").fetchall()
    }
    # equipamento com unidades cadastradas: cada unidade é uma linha própria, então o mesmo equipamento
    # pode entrar de novo (com outro patrimônio); a regra de "linha única" vale só para o que é por quantidade
    com_unidades = equipamentos_com_unidades(conn)
    vistos = set()
    itens = []
    for i, (eq_id, qtd) in enumerate(zip(novo_equipamento_id, nova_quantidade)):
        if qtd <= 0:
            continue
        equip = equipamentos_cache.get(eq_id)
        if not equip:
            return "Equipamento novo inválido. Escolha um da lista.", []
        if eq_id in ja_no_contrato and eq_id not in com_unidades:
            return (
                f'"{equip["nome"]}" já faz parte deste contrato — use a linha dele na tabela '
                'de equipamentos acima, em vez de adicionar como novo.',
                [],
            )
        if eq_id in vistos and eq_id not in com_unidades:
            return f'"{equip["nome"]}" foi adicionado mais de uma vez nos equipamentos novos.', []
        vistos.add(eq_id)
        periodo_item = novo_periodo[i].strip() if i < len(novo_periodo) else ""
        if periodo_item not in PERIODOS:
            return f'"{equip["nome"]}": selecione o período.', []
        numero = (novo_numero_controle[i].strip() or None) if i < len(novo_numero_controle) else None
        itens.append((equip, qtd, periodo_item, numero))
    # o patrimônio tem de ser uma unidade cadastrada, do equipamento certo e livre — inclusive das
    # unidades que este mesmo contrato já tem (não se aluga duas vezes a mesma unidade)
    erro_patrimonio = validar_patrimonios(
        conn, [{"equipamento_id": equip["id"], "numero": numero, "quantidade": qtd} for equip, qtd, _p, numero in itens]
    )
    if erro_patrimonio:
        return erro_patrimonio, []
    # equipamento/unidade parado por manutenção não pode ser incluído no contrato
    bloqueio = manut.validar_disponibilidade(conn, [(equip["id"], numero) for equip, _q, _p, numero in itens])
    if bloqueio:
        return bloqueio, []
    return None, itens


def _criar_itens_novos_e_anexar(conn, locacao_id, itens_novos, movimentos):
    """Cria a linha de locacao_itens para cada equipamento novo (quantidade = a trazida
    por esta remessa, já que é a origem dele no contrato) e anexa o movimento
    correspondente à lista `movimentos`, com o item_id recém-criado. Só deve ser chamada
    depois que toda a validação (inclusive a confirmação de valor pago) já passou."""
    for equip, qtd, per, numero in itens_novos:
        cur = conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade,
                                           periodo, valor_unitario, valor_calculado, numero_controle, precos_json)
               VALUES (?, ?, ?, 0, ?, ?, 0, ?, ?)""",
            (locacao_id, equip["id"], equip["nome"], per, equip.get(f"preco_{per}"), numero, snapshot_precos(equip)),
        )
        movimentos.append({
            "item_id": cur.lastrowid, "quantidade": qtd, "periodo": per,
            "equipamento_substituto_id": None, "quantidade_substituta": None,
            "patrimonio_retirado": None, "patrimonio_novo": None, "motivo": None,
            "precos_json": snapshot_precos(equip),
            "valor_calculado": None,  # a remessa só entrega — a cobrança nasce na devolução
        })


def _criar_substitutos_de_troca(conn, locacao_id, novos_itens_substitutos, relatorio_id=None):
    """Cria a linha de locacao_itens para cada equipamento entregue como substituto numa troca — já
    com a quantidade contratada (em posse), sem nenhuma movimentação própria: a troca em si (já gravada
    no relatório) é o que explica a entrada. Sem isso, o que entra no lugar não existe em canto nenhum
    do saldo do contrato nem da disponibilidade do catálogo (achado de auditoria: equipamento por
    quantidade, sem unidade cadastrada, ficava fora da conta e parecia mais disponível do que estava).

    `relatorio_id` é o relatório da troca: o item guarda ele e o item que saiu (`item_original_id`), porque a
    cobrança do substituto depende disso — o mesmo equipamento continua a cobrança do item original (sem custo
    extra) e um equipamento diferente é cobrado a partir do dia da troca (ver calcular_valores_devolucoes).

    Só é chamada ao CRIAR um relatório novo, nunca ao editar um já existente — criar de novo a cada
    edição duplicaria o item; e não há hoje um jeito de identificar com segurança qual item uma edição
    deveria atualizar em vez de criar (sobretudo se esse item já foi devolvido à parte, por outro
    relatório). Editar o substituto de uma troca já lançada continua sem esse rastreamento, por ora."""
    for s in novos_itens_substitutos:
        conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade,
                                           numero_controle, precos_json, troca_relatorio_id, troca_item_original_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (locacao_id, s["equipamento_id"], s["descricao_original"], s["quantidade"],
             s["numero_controle"], s["precos_json"], relatorio_id, s.get("item_original_id") if relatorio_id else None),
        )


def _anexar_patrimonio_dos_itens(conn, locacao_id, saldo_itens):
    """Põe em cada item do saldo o patrimônio (unidade) dele — para a tela sugerir o que sai numa
    troca, e para saber se dá pra atualizar o horímetro dessa unidade direto no relatório."""
    numeros = {
        r["id"]: r["numero_controle"]
        for r in conn.execute("SELECT id, numero_controle FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()
    }
    unidades = {
        r["patrimonio"]: dict(r)
        for r in conn.execute("SELECT patrimonio, horimetro_ativo, horimetro_atual FROM equipamento_unidades").fetchall()
    }
    for item in saldo_itens:
        numero = numeros.get(item["item_id"])
        item["numero_controle"] = numero
        unidade = unidades.get(numero) if numero else None
        item["horimetro_ativo"] = bool(unidade["horimetro_ativo"]) if unidade else False
        item["horimetro_atual"] = unidade["horimetro_atual"] if unidade else None


def _atualizar_horimetros_do_relatorio(conn, locacao_id, tipo, locacao_item_id, horimetro_leitura, responsavel,
                                       confirmou=False):
    """Atualiza o horímetro das unidades dos itens deste relatório, quando informado no formulário —
    reaproveita manut.registrar_leitura (o mesmo mecanismo do cadastro de equipamentos e do "Atualizar
    horímetro" na tela do equipamento), então a tela de Equipamentos já reflete sozinha. Não vale para
    remessa: o equipamento ainda não voltou de uso nenhum para o cliente conferir as horas."""
    if tipo == "remessa" or not horimetro_leitura:
        return None
    numeros = {
        r["id"]: r["numero_controle"]
        for r in conn.execute("SELECT id, numero_controle FROM locacao_itens WHERE locacao_id=?", (locacao_id,)).fetchall()
    }
    for i, item_id in enumerate(locacao_item_id):
        leitura = horimetro_leitura[i].strip() if i < len(horimetro_leitura) else ""
        if not leitura:
            continue
        numero = numeros.get(item_id)
        unidade = conn.execute(
            "SELECT id, horimetro_ativo FROM equipamento_unidades WHERE patrimonio=?", (numero,)
        ).fetchone() if numero else None
        if not unidade or not unidade["horimetro_ativo"]:
            continue
        erro, _ = manut.registrar_leitura(conn, unidade["id"], leitura, responsavel=responsavel, confirmou=confirmou)
        if erro:
            return erro
    return None


@router.get("/{locacao_id}/relatorio/novo", response_class=HTMLResponse)
def relatorio_novo_form(request: Request, locacao_id: int, tipo: str = ""):
    from app.main import templates
    conn = get_connection()
    locacao = locacao_com_cliente(conn, locacao_id)
    if not locacao or locacao["origem"] != "sistema":
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo." if not locacao else "Este contrato veio da planilha antiga e não recebe relatórios, remessas nem pagamentos.", "danger")
    saldo_itens, _ = calcular_saldo_locacao(conn, locacao_id)
    equipamentos = conn.execute(
        "SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND status != 'inativo' ORDER BY categoria, nome"
    ).fetchall()
    # aqui NÃO exclui a própria locação da soma de uso: a remessa só adiciona a
    # quantidade nova em cima do que o contrato já tem, então o aviso precisa levar
    # em conta o que este mesmo contrato já está usando agora
    equip_json = equip_json_com_uso(conn, equipamentos)
    _anexar_patrimonio_dos_itens(conn, locacao_id, saldo_itens)
    unidades_json = json_para_tela(unidades_para_selecao(conn))
    # contexto do contrato para o usuário saber quanto lançar em "valor pago" — sem isso,
    # a tela não dizia nem o valor combinado nem o que já tinha sido pago (ver 5.6/relatório)
    financeiro = calcular_financeiro_locacao(conn, locacao_id)
    valor_contrato = valor_exibicao_locacao(conn, locacao)
    composicao = composicao_valor_contrato(conn, locacao, valor_contrato)
    acessorios = acessorios_para_a_calculadora(conn, locacao_id)      # os acessórios que a remessa pode entregar
    conn.close()
    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "tem_acessorios": bool(acessorios), "acessorios_json": json_para_tela(acessorios), "acessorios_da_remessa_json": "[]",
        "locacao": locacao, "saldo_itens": saldo_itens,
        "tipos_relatorio": TIPOS_RELATORIO, "ajuda_dos_tipos": AJUDA_DOS_TIPOS_RELATORIO, "equipamentos": equipamentos, "periodos": PERIODOS,
        "equip_json": equip_json, "unidades_json": unidades_json,
        "tipo_inicial": tipo if tipo in TIPOS_RELATORIO else "",  # tipo já escolhido pelo link (?tipo=...)
        "financeiro": financeiro, "valor_contrato": valor_contrato, "composicao_valor": composicao,
        "limite_sem_confirmar": ultimo_dia_sem_confirmar(DIAS_A_FRENTE_DO_RELATORIO), "dias_a_frente": DIAS_A_FRENTE_DO_RELATORIO,
    })
    return templates.TemplateResponse(request, "locacoes_relatorio_novo.html", ctx)


def _o_que_a_tela_mostra_depois(conn, locacao_id, relatorio_id, tipo, movimentos, valor_referencia):
    """Os números do quadro "Valor pago no relatório" da tela, para a conferência ao salvar usar os MESMOS (COR-03 da revisão geral de 10/11/2026): o "em aberto" soma o que os outros
    relatórios do contrato já valem, mais o valor deste, menos tudo que já foi pago (a prévia em /relatorio/simular faz a mesma conta). Devolve (valor do contrato depois deste
    relatório, em aberto depois dele). O primeiro só existe quando o relatório deixa nada com o cliente (aí o contrato passa a valer o realizado, com este relatório, que pode
    passar do combinado pelos dias de atraso); com o contrato ainda aberto vale o combinado e vem None. Os dois vêm None para o que a tela não calcula (remessa, troca,
    assistência técnica, contrato antigo). `relatorio_id` é o relatório que está sendo corrigido: o valor antigo dele sai da conta."""
    if tipo not in TIPOS_COBRADOS or not movimentos:
        return None, None
    contrato = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not contrato or contrato["origem"] != "sistema":
        return None, None
    com_este = somar([valor_realizado_do_contrato(conn, locacao_id, relatorio_id), valor_referencia or 0])
    em_aberto = reais(max(centavos(com_este) - centavos(valor_pago_no_contrato(conn, locacao_id, relatorio_id)), 0))
    _itens, em_posse = calcular_saldo_locacao(conn, locacao_id, excluir_relatorio_id=relatorio_id)
    deixa_nada_com_o_cliente = em_posse - sum(m["quantidade"] for m in movimentos) <= 0
    return (com_este if deixa_nada_com_o_cliente else None), em_aberto


def _validar_valor_pago(conn, request, voltar, numero_relatorio, locacao_id, valor_pago_num, valor_referencia,
                        confirmar_valor_pago, excluir_relatorio_id=None, valor_do_contrato_depois=None, em_aberto_depois=None):
    """Confere o valor pago de um relatório contra dois tetos, com o mesmo rigor em cada um:

    - o CONTRATO INTEIRO (valor_disponivel_para_pagamento, somando o que já foi pago em outros
      relatórios e no Financeiro) é recusa definitiva, sem confirmação — a mesma regra do Financeiro
      (registrar_recebimento_do_contrato). Isso era uma confirmação contornável até esta correção, o
      que reabria exatamente a inconsistência que esse teto existe para evitar (valor pago maior que o
      total do contrato, já vista em produção): bastava marcar a caixa para estourar o contrato mesmo
      assim. Uma correção legítima (ex.: um valor lançado errado em outro relatório ou no Financeiro)
      se resolve corrigindo aquele outro lançamento, não contornando este teto;
    - o que esta movimentação por si só cobra (`valor_referencia`) continua aceitando confirmação — é
      um ajuste mais comum (ex.: cobrança combinada à parte) e não risca dessincronizar o contrato como
      um todo, então o valor da confirmação aqui é maior que o risco.

    Os dois tetos acompanham o que a TELA mostra como "em aberto" (_o_que_a_tela_mostra_depois): quando este relatório deixa nada com o cliente, o contrato passa a valer o
    realizado com ele (`valor_do_contrato_depois`), que pode passar do combinado; e pagar o que ainda falta do contrato (`em_aberto_depois`, que traz também o que relatórios
    anteriores deixaram sem pagar) não pede a confirmação de "maior que o valor deste relatório". Acima do que a tela mostra, nada muda.

    Retorna a resposta de redirecionamento com o erro, ou None se pode seguir."""
    if valor_pago_num is None:
        return None
    disponivel_contrato = valor_disponivel_para_pagamento(conn, locacao_id, excluir_relatorio_id)
    if valor_do_contrato_depois is not None:
        pago_antes = valor_pago_no_contrato(conn, locacao_id, excluir_relatorio_id)
        disponivel_contrato = reais(max(centavos(disponivel_contrato), centavos(valor_do_contrato_depois) - centavos(pago_antes)))
    if excede(valor_pago_num, disponivel_contrato):
        return redirect_msg(
            voltar,
            f"O valor pago ({fmt_moeda(valor_pago_num)}) passa do que ainda falta no contrato inteiro "
            f"({fmt_moeda(disponivel_contrato)}), contando o que já foi pago em outros relatórios e no "
            "Financeiro. Corrija o valor deste relatório ou o dos outros lançamentos antes de continuar.",
            "danger",
        )
    if not valor_referencia:
        return None
    limite = reais(max(centavos(valor_referencia), centavos(em_aberto_depois or 0)))          # o valor do relatório, ou o que a tela mostra em aberto se for maior
    if not excede(valor_pago_num, limite):
        return None
    if not confirmar_valor_pago.strip():
        frase = (f"é maior que o valor devido deste relatório ({fmt_moeda(valor_referencia)})" if centavos(limite) == centavos(valor_referencia)
                 else f"é maior que o que falta pagar neste contrato com este relatório ({fmt_moeda(limite)})")
        return redirect_msg(
            voltar,
            f"O valor pago ({fmt_moeda(valor_pago_num)}) {frase}. Marque a confirmação para registrar assim mesmo.",
            "danger",
        )
    from app.main import logger
    logger.warning(
        "Valor pago acima do devido deste relatório, confirmado por %s no relatório %s do contrato %s: "
        "pago=R$%.2f devido=R$%.2f",
        getattr(request.state, "usuario", None), numero_relatorio, locacao_id,
        valor_pago_num, limite,
    )
    return None


@dataclass
class _Formulario:
    """O que a pessoa preencheu no formulário do relatório (novo ou corrigido), do jeito que chegou. As duas rotas (salvar e corrigir) montam este objeto e
    repassam às conferências que são exatamente as mesmas nas duas."""
    tipo: str
    numero_relatorio: str
    data_hora: str
    data_hora_prevista_termino: str
    responsavel_recebimento: str
    condicao_equipamentos: str
    observacoes: str
    motivo: str
    valor_pago: str
    valor_manual: str
    confirmar_valor_pago: str
    causa_provavel: str
    servico_realizado: str
    pecas_utilizadas: str
    resultado: str
    locacao_item_id: list
    quantidade: list
    periodo: list
    equipamento_substituto_id: list
    patrimonio_retirado: list
    patrimonio_novo: list
    novo_equipamento_id: list
    nova_quantidade: list
    novo_periodo: list
    novo_numero_controle: list
    acessorio_id: list
    acessorio_qtd: list
    acessorio_linha: list
    horimetro_leitura: list
    confirmar_leitura: str
    confirmar_estoque: str
    motivo_estoque: str
    confirmar_data_distante: str = ""
    com_defeito: str = ""
    forma_pagamento: str = ""
    quem_pagou: str = ""
    parte_outra_forma: str = ""
    outra_forma_pagamento: str = ""
    excecao_restricao: str = ""
    excecao_motivo: str = ""


def _so_texto(valor):
    """O texto de um campo do formulário, sem as pontas em branco. Quem chama a rota direto (os testes) recebe o padrão do Form como objeto, que vale em branco."""
    return valor.strip() if isinstance(valor, str) else ""


def _pagamento_do_formulario(f, valor_pago_num):
    """Como o valor pago do relatório foi pago, já conferido (COR-05): a forma de pagamento, quem pagou e, se o pagamento foi dividido ("parte em dinheiro, parte em
    PIX"), a fatia paga na outra forma e qual é ela. O "valor pago" continua sendo o TOTAL: a fatia sai dele e a primeira forma fica com o resto, por isso todas as contas do
    contrato seguem somando só o valor pago. Forma, nome e fatia sem valor pago são recusados (senão a pessoa acharia que o pagamento foi registrado). Retorna
    (mensagem de recusa ou None, forma, quem pagou, fatia, forma da fatia); sem pagamento nenhum, tudo vazio."""
    nada = (None, None, None, None)
    quem = _so_texto(f.quem_pagou)
    erro = validar_textos(("O nome de quem pagou", quem, LIMITE_NOME))
    erro_forma, forma = validar_forma_pagamento(_so_texto(f.forma_pagamento))
    erro_outra, outra = validar_forma_pagamento(_so_texto(f.outra_forma_pagamento))
    erro = erro or erro_forma or erro_outra
    fatia = _ler_valor(_so_texto(f.parte_outra_forma))
    if not erro and fatia is not None and fatia < 0:
        erro = "A parte paga de outra forma não pode ser negativa."
    fatia = fatia or None                                                       # "0" vale em branco
    if erro:
        return (erro, *nada)
    if not valor_pago_num:
        if forma or quem or fatia or outra:
            return ("Você informou como o pagamento foi feito (a forma, quem pagou ou a parte paga de outra forma), mas não colocou o valor pago. "
                    "Preencha o valor pago ou deixe esses campos em branco.", *nada)
        return None, *nada
    if fatia and not outra:
        return ("Você informou a parte paga de outra forma, mas não escolheu qual é a forma. Escolha a forma ou deixe a parte em branco.", *nada)
    if outra and not fatia:
        return ("Você escolheu uma outra forma de pagamento, mas não informou quanto foi pago nela. Informe o valor ou deixe a forma em branco.", *nada)
    if fatia and centavos(fatia) >= centavos(valor_pago_num):
        return (f"A parte paga de outra forma ({fmt_moeda(fatia)}) precisa ser menor que o valor pago ({fmt_moeda(valor_pago_num)}): o que sobra fica na primeira forma.", *nada)
    if fatia and forma == outra:
        return (f"As duas formas de pagamento são a mesma ({forma}). Some os valores e use só a primeira linha.", *nada)
    return None, forma, quem or None, fatia, outra


def _conferir_o_formulario(voltar, f):
    """Valores e textos do formulário, antes de abrir o banco: valor pago e valor manual (não negativos; o manual dentro do teto) e o tamanho dos textos.
    A remessa não tem valor próprio (só entrega, a cobrança nasce na devolução): valor informado à mão só vale nos demais tipos.
    Retorna (resposta de recusa ou None, valor pago, valor manual)."""
    valor_pago_num = _ler_valor(f.valor_pago)
    valor_manual_num = None if f.tipo == "remessa" else _ler_valor(f.valor_manual)
    if (valor_pago_num is not None and valor_pago_num < 0) or (valor_manual_num is not None and valor_manual_num < 0):
        return redirect_msg(voltar, "O valor pago e o valor manual não podem ser negativos.", "danger"), None, None
    erro_teto = validar_teto(valor_manual_num, "O valor manual do relatório")
    if erro_teto:
        return redirect_msg(voltar, erro_teto, "danger"), None, None
    erro_texto = _erro_nos_textos_do_relatorio(
        f.numero_relatorio, f.responsavel_recebimento, f.condicao_equipamentos, f.observacoes, f.motivo, f.causa_provavel, f.servico_realizado,
        f.pecas_utilizadas, f.resultado, periodo=f.periodo, equipamento_substituto_id=f.equipamento_substituto_id,
        patrimonio_retirado=f.patrimonio_retirado, patrimonio_novo=f.patrimonio_novo, novo_periodo=f.novo_periodo,
        novo_numero_controle=f.novo_numero_controle, horimetro_leitura=f.horimetro_leitura)
    erro_texto = erro_texto or validar_textos(("O motivo da exceção", _so_texto(f.excecao_motivo), LIMITE_ENDERECO))
    if erro_texto:
        return redirect_msg(voltar, erro_texto, "danger"), None, None
    erro_pagamento = _pagamento_do_formulario(f, valor_pago_num)[0]
    if erro_pagamento:
        return redirect_msg(voltar, erro_pagamento, "danger"), None, None
    return None, valor_pago_num, valor_manual_num


def _conferir_o_cabecalho_do_relatorio(conn, voltar, f, locacao, relatorio_id):
    """O tipo, o número, a data e o término previsto do relatório, na ordem (a primeira que falha dá a mensagem). `relatorio_id` é o do relatório que
    está sendo corrigido (None num relatório novo): o número dele não conta como "em uso". Retorna (resposta de recusa ou None, data e hora,
    término previsto, aviso de data no futuro)."""
    if f.tipo not in TIPOS_RELATORIO:
        return redirect_msg(voltar, "Tipo de relatório inválido. Escolha uma das opções da lista.", "danger"), None, None, None
    if not f.numero_relatorio:
        return redirect_msg(voltar, "Informe o número do relatório.", "danger"), None, None, None
    if not (f.data_hora or "").replace("T", " ").strip():
        return redirect_msg(voltar, "Informe a data e a hora do relatório.", "danger"), None, None, None
    erro, data_hora_fmt, data_hora_termino_fmt, aviso_data = _validar_datas_do_relatorio(
        f.tipo, f.data_hora, f.data_hora_prevista_termino, locacao["data_hora_inicio"])
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None
    if (data_hora_fmt and data_alem_do_limite(data_hora_fmt, DIAS_A_FRENTE_DO_RELATORIO) and not marcou(f.confirmar_data_distante)
            and not _e_a_data_ja_gravada(conn, relatorio_id, data_hora_fmt)):
        quem = _QUEM_SE_MOVIMENTA.get(f.tipo, "O relatório")
        return redirect_msg(
            voltar,
            f"{quem} ({fmt_data_hora(data_hora_fmt)}) está com a data mais de {DIAS_A_FRENTE_DO_RELATORIO} dias à frente de hoje. Confira o dia, o mês e o ano. "
            "Se a data está certa, salve de novo e confirme na janela que aparece.",
            "danger"), None, None, None
    erro = _checar_numero_em_uso(conn, relatorio_id, f.numero_relatorio)
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None
    return None, data_hora_fmt, data_hora_termino_fmt, aviso_data


def _e_a_data_ja_gravada(conn, relatorio_id, data_hora_fmt):
    """Ao corrigir um relatório, a data que ele já tinha (confirmada na vez em que foi lançado) não pede confirmação de novo: dá para corrigir o resto sem ser barrado por ela."""
    if relatorio_id is None:
        return False
    gravada = conn.execute("SELECT data_hora_devolucao FROM relatorios_devolucao WHERE id=?", (relatorio_id,)).fetchone()
    return bool(gravada and (gravada["data_hora_devolucao"] or "")[:16] == data_hora_fmt[:16])


def _montar_o_pedido_do_relatorio(conn, voltar, locacao_id, relatorio_id, f, data_hora_fmt):
    """Os movimentos do relatório (conferidos contra o saldo, cada um com o seu valor) e os equipamentos novos de uma remessa. Ao corrigir, o próprio
    relatório (`relatorio_id`) sai da conta do saldo. Retorna (resposta de recusa ou None, movimentos, valor total calculado, itens substitutos de uma
    troca a criar, equipamentos novos da remessa, acessórios da remessa)."""
    erro, movimentos, valor_total_calculado, novos_itens_substitutos = _montar_movimentos(
        conn, locacao_id, relatorio_id, f.tipo, data_hora_fmt, f.motivo,
        f.locacao_item_id, f.quantidade, f.periodo, f.equipamento_substituto_id, f.patrimonio_retirado, f.patrimonio_novo,
    )
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None, None, None

    erro, itens_novos = (
        _validar_itens_novos_remessa(conn, locacao_id, f.novo_equipamento_id, f.nova_quantidade, f.novo_periodo, f.novo_numero_controle)
        if f.tipo == "remessa" else (None, [])
    )
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None, None, None

    # os acessórios (preço único) só existem na remessa: nos outros tipos o relatório não leva nenhum
    erro, acessorios, _total = (
        ler_acessorios_do_formulario(conn, f.acessorio_id, f.acessorio_qtd, f.acessorio_linha, locacao_id, relatorio_id) if f.tipo == "remessa" else (None, [], 0))
    if erro:
        return redirect_msg(voltar, erro, "danger"), None, None, None, None, None

    if not movimentos and not itens_novos and not acessorios:
        return redirect_msg(voltar, "Informe a quantidade de ao menos um equipamento.", "danger"), None, None, None, None, None
    return None, movimentos, valor_total_calculado, novos_itens_substitutos, itens_novos, acessorios


def _conferir_cronologia_e_valor_pago(conn, request, voltar, locacao_id, relatorio_id, f, data_hora_fmt, movimentos, valor_pago_num, valor_referencia):
    """O que falta conferir antes de gravar, na ordem: a cronologia dos relatórios do contrato e o valor pago. Retorna a resposta de recusa, ou None."""
    # um item não pode sair antes de chegar (troca, remessa): pelas datas e horas, nunca pela ordem em que os relatórios foram digitados
    # (ao corrigir, o relatório com a data nova é que conta, nem este nem os outros relatórios do contrato)
    erro = validar_cronologia_dos_relatorios(
        conn, locacao_id, extra={"tipo": f.tipo, "data_hora": data_hora_fmt, "numero": f.numero_relatorio, "movimentos": movimentos},
        excluir_relatorio_id=relatorio_id)
    if erro:
        return redirect_msg(voltar, erro, "danger")
    contrato_depois, em_aberto_depois = (
        _o_que_a_tela_mostra_depois(conn, locacao_id, relatorio_id, f.tipo, movimentos, valor_referencia) if valor_pago_num is not None else (None, None))
    return _validar_valor_pago(
        conn, request, voltar, f.numero_relatorio, locacao_id, valor_pago_num, valor_referencia, f.confirmar_valor_pago, excluir_relatorio_id=relatorio_id,
        valor_do_contrato_depois=contrato_depois, em_aberto_depois=em_aberto_depois)


def _campos_do_relatorio(f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt):
    """Os 18 campos do relatório na ordem das colunas (do tipo ao resultado, "com defeito" e, por último, os quatro do pagamento: forma, quem pagou, fatia paga em outra
    forma e qual é ela): são os mesmos ao criar e ao corrigir. A remessa só entrega equipamento, então nunca "volta com defeito"."""
    return (f.tipo, f.numero_relatorio, data_hora_fmt, f.condicao_equipamentos.strip() or None,
            f.responsavel_recebimento.strip() or None, f.observacoes.strip() or None,
            valor_pago_num, valor_manual_num, data_hora_termino_fmt,
            f.causa_provavel.strip() or None, f.servico_realizado.strip() or None,
            f.pecas_utilizadas.strip() or None, f.resultado.strip() or None, 1 if marcou(f.com_defeito) and f.tipo != "remessa" else 0,
            *_pagamento_do_formulario(f, valor_pago_num)[1:])


def _gravar_as_movimentacoes(conn, relatorio_id, movimentos):
    for m in movimentos:
        conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, periodo,
                                                      equipamento_substituto_id, quantidade_substituta,
                                                      patrimonio_retirado, patrimonio_novo, motivo, valor_calculado,
                                                      precos_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (relatorio_id, m["item_id"], m["quantidade"], m["periodo"],
             m["equipamento_substituto_id"], m["quantidade_substituta"],
             m["patrimonio_retirado"], m["patrimonio_novo"], m["motivo"], m["valor_calculado"],
             m.get("precos_json")),
        )


def _atualizar_os_horimetros(conn, request, voltar, locacao_id, f):
    """Atualiza o horímetro das unidades quando informado no formulário. Se a leitura é recusada, desfaz o que já foi gravado e devolve a resposta de recusa (ou None)."""
    erro = _atualizar_horimetros_do_relatorio(
        conn, locacao_id, f.tipo, f.locacao_item_id, f.horimetro_leitura, getattr(request.state, "usuario", None),
        confirmou=marcou(f.confirmar_leitura),
    )
    if erro:
        conn.rollback()
        return redirect_msg(voltar, erro, "danger")
    return None


def _recalcular_o_contrato_do_relatorio(conn, locacao_id, corrigindo):
    """Depois de gravar: ao corrigir, a Devolução total que ficou sem cobrir tudo vira Parcial; depois a cobrança das devoluções (uma depende das anteriores),
    o valor total do contrato e as parcelas lançadas à mão. Retorna (aviso da Devolução total rebaixada ou None, aviso das parcelas ou None)."""
    aviso = rebaixar_total_sem_cobertura(conn, locacao_id) if corrigindo else None
    recalcular_valores_devolucoes(conn, locacao_id)  # uma devolução depende das anteriores
    recalcular_valor_total_contrato(conn, locacao_id)
    return aviso, aviso_de_parcelas_acima_do_contrato(conn, locacao_id)


def _registrar_a_excecao_de_estoque_do_relatorio(request, f, locacao_id, excecao_estoque):
    """Passou do estoque com a exceção confirmada: fica na Atividade (depois da gravação)."""
    if excecao_estoque:
        registrar_excecao_de_estoque(
            getattr(request.state, "usuario", None), f"Relatório {f.numero_relatorio} do contrato {_numero_do_contrato(locacao_id)}", excecao_estoque)


def _recusa_se_os_acessorios_baixaram_o_contrato(conn, voltar, locacao_id, variacao):
    """Tirar acessórios de uma remessa (corrigindo ou excluindo) baixa o valor do contrato: o novo valor não pode ficar abaixo do que já foi pago nem das parcelas lançadas
    à mão. Se ficar, desfaz o que foi gravado e devolve a resposta de recusa (quem chama fecha a conexão); senão, None."""
    if centavos(variacao) >= 0:
        return None
    contrato = conn.execute("SELECT valor_original, status_operacional FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    novo_total = valor_do_contrato_com(conn, locacao_id, contrato["valor_original"] or 0)
    pago = pagamento_registrado_no_contrato(conn, locacao_id)
    if excede(pago, novo_total):
        conn.rollback()
        return redirect_msg(
            voltar, f"Este contrato já tem {fmt_moeda(pago)} de pagamento registrado, e sem estes acessórios o valor ({fmt_moeda(novo_total)}) ficaria abaixo disso. "
                    "Corrija o valor pago no relatório ou no Financeiro antes.", "danger")
    if not contrato_totalmente_devolvido(conn, locacao_id, contrato["status_operacional"]):
        erro_parcelas = recusa_parcelas_acima_do_contrato(conn, locacao_id, novo_total, "editar")
        if erro_parcelas:
            conn.rollback()
            return redirect_msg(voltar, erro_parcelas, "danger")
    return None


def _aviso_da_cobranca_dos_acessorios(conn, locacao_id, variacao, realizado_antes):
    """Acessório novo entra na cobrança da devolução que leva o 1º item do contrato (a primeira devolução cobrada que o traz): se ela já foi lançada, o valor dela sobe. Diz isso (ou None, se nada mudou)."""
    if realizado_antes is None or centavos(variacao) <= 0:
        return None
    depois = valor_realizado_do_contrato(conn, locacao_id)
    if centavos(depois) == centavos(realizado_antes):
        return None
    return (f"Os acessórios entram na cobrança da devolução que leva o 1º item do contrato, que já foi lançada: o valor realizado do contrato passou de {fmt_moeda(realizado_antes)} "
            f"para {fmt_moeda(depois)}.")


def _gravar_o_relatorio_novo(conn, locacao_id, f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt, itens_novos, movimentos,
                             novos_itens_substitutos, acessorios=()):
    """Cria o relatório com os equipamentos novos da remessa, os acessórios dela, os substitutos da troca e as movimentações (sem confirmar: quem chama dá o commit).
    Retorna a variação, em reais, do valor dos acessórios do contrato."""
    cur = conn.execute(
        """INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao,
                                              condicao_equipamentos, responsavel_recebimento, observacoes,
                                              finalizado, valor_pago, valor_manual,
                                              data_hora_prevista_termino, causa_provavel, servico_realizado,
                                              pecas_utilizadas, resultado, com_defeito,
                                              forma_pagamento, quem_pagou, parte_outra_forma, outra_forma_pagamento)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (locacao_id, *_campos_do_relatorio(f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt)),
    )
    relatorio_id = cur.lastrowid

    _criar_itens_novos_e_anexar(conn, locacao_id, itens_novos, movimentos)
    _criar_substitutos_de_troca(conn, locacao_id, novos_itens_substitutos, relatorio_id)
    _gravar_as_movimentacoes(conn, relatorio_id, movimentos)
    return gravar_acessorios_da_remessa(conn, locacao_id, relatorio_id, acessorios)


@router.post("/{locacao_id}/relatorio/novo")
def relatorio_novo_salvar(
    request: Request,
    locacao_id: int, tipo: str = Form(...), numero_relatorio: str = Form(...),
    data_hora: str = Form(...), responsavel_recebimento: str = Form(""),
    condicao_equipamentos: str = Form(""), observacoes: str = Form(""),
    motivo: str = Form(""), valor_pago: str = Form(""), valor_manual: str = Form(""),
    data_hora_prevista_termino: str = Form(""), confirmar_valor_pago: str = Form(""),
    causa_provavel: str = Form(""), servico_realizado: str = Form(""),
    pecas_utilizadas: str = Form(""), resultado: str = Form(""),
    locacao_item_id: list[int] = Form([]), quantidade: list[int] = Form([]),
    periodo: list[str] = Form([]), equipamento_substituto_id: list[str] = Form([]),
    patrimonio_retirado: list[str] = Form([]), patrimonio_novo: list[str] = Form([]),
    novo_equipamento_id: list[int] = Form([]), nova_quantidade: list[int] = Form([]),
    novo_periodo: list[str] = Form([]), novo_numero_controle: list[str] = Form([]),
    acessorio_id: list[str] = Form([]), acessorio_qtd: list[str] = Form([]), acessorio_linha: list[str] = Form([]),
    horimetro_leitura: list[str] = Form([]), confirmar_leitura: str = Form(""),
    confirmar_estoque: str = Form(""), motivo_estoque: str = Form(""), confirmar_data_distante: str = Form(""), com_defeito: str = Form(""),
    forma_pagamento: str = Form(""), quem_pagou: str = Form(""), parte_outra_forma: str = Form(""), outra_forma_pagamento: str = Form(""),
    excecao_restricao: str = Form(""), excecao_motivo: str = Form(""),
):
    voltar = f"/locacoes/{locacao_id}/relatorio/novo"
    f = _Formulario(
        tipo=tipo, numero_relatorio=numero_relatorio.strip(), data_hora=data_hora, data_hora_prevista_termino=data_hora_prevista_termino,
        responsavel_recebimento=responsavel_recebimento, condicao_equipamentos=condicao_equipamentos, observacoes=observacoes, motivo=motivo,
        valor_pago=valor_pago, valor_manual=valor_manual, confirmar_valor_pago=confirmar_valor_pago, causa_provavel=causa_provavel,
        servico_realizado=servico_realizado, pecas_utilizadas=pecas_utilizadas, resultado=resultado, locacao_item_id=locacao_item_id,
        quantidade=quantidade, periodo=periodo, equipamento_substituto_id=equipamento_substituto_id, patrimonio_retirado=patrimonio_retirado,
        patrimonio_novo=patrimonio_novo, novo_equipamento_id=novo_equipamento_id, nova_quantidade=nova_quantidade, novo_periodo=novo_periodo,
        novo_numero_controle=novo_numero_controle, acessorio_id=acessorio_id, acessorio_qtd=acessorio_qtd, acessorio_linha=acessorio_linha,
        horimetro_leitura=horimetro_leitura, confirmar_leitura=confirmar_leitura, confirmar_estoque=confirmar_estoque, motivo_estoque=motivo_estoque,
        confirmar_data_distante=confirmar_data_distante, com_defeito=com_defeito,
        forma_pagamento=forma_pagamento, quem_pagou=quem_pagou, parte_outra_forma=parte_outra_forma, outra_forma_pagamento=outra_forma_pagamento,
        excecao_restricao=excecao_restricao, excecao_motivo=excecao_motivo,
    )
    resposta, valor_pago_num, valor_manual_num = _conferir_o_formulario(voltar, f)
    if resposta is not None:
        return resposta

    conn = get_connection()
    locacao = conn.execute("SELECT origem, cliente_id, data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        conn.close()
        return redirect_msg("/locacoes", "Contrato não encontrado. Volte à lista e abra de novo." if not locacao else "Este contrato veio da planilha antiga e não recebe relatórios, remessas nem pagamentos.", "danger")
    resposta, data_hora_fmt, data_hora_termino_fmt, aviso_data = _conferir_o_cabecalho_do_relatorio(conn, voltar, f, locacao, None)
    if resposta is not None:
        conn.close()
        return resposta
    resposta, movimentos, valor_total_calculado, novos_itens_substitutos, itens_novos, acessorios = _montar_o_pedido_do_relatorio(
        conn, voltar, locacao_id, None, f, data_hora_fmt)
    if resposta is not None:
        conn.close()
        return resposta

    usuario = getattr(request.state, "usuario", None)
    resposta, aumento, excecao_estoque = _conferir_o_que_vai_para_o_cliente(
        conn, f"{voltar}?tipo={tipo}", locacao_id, None, tipo, movimentos, itens_novos, marcou(confirmar_estoque), motivo_estoque)
    if resposta is None:
        resposta, excecao_restrito = _conferir_restricao_da_remessa(conn, f"{voltar}?tipo={tipo}", locacao, f, None, aumento, usuario)
    if resposta is not None:
        conn.close()
        return resposta

    valor_referencia = valor_manual_num if valor_manual_num is not None else valor_total_calculado
    resposta = _conferir_cronologia_e_valor_pago(conn, request, voltar, locacao_id, None, f, data_hora_fmt, movimentos, valor_pago_num, valor_referencia)
    if resposta is not None:
        conn.close()
        return resposta

    variacao = _gravar_o_relatorio_novo(conn, locacao_id, f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt, itens_novos, movimentos,
                                        novos_itens_substitutos, acessorios)
    resposta = _atualizar_os_horimetros(conn, request, voltar, locacao_id, f)
    if resposta is not None:
        conn.close()
        return resposta
    if excecao_restrito:
        somar_excecao_de_restricao(conn, locacao_id, excecao_restrito, f"remessa {f.numero_relatorio}")

    realizado_antes = valor_realizado_do_contrato(conn, locacao_id) if centavos(variacao) > 0 else None
    _, aviso_parcelas = _recalcular_o_contrato_do_relatorio(conn, locacao_id, corrigindo=False)
    aviso_acessorios = _aviso_da_cobranca_dos_acessorios(conn, locacao_id, variacao, realizado_antes)
    conn.commit()
    conn.close()
    _registrar_a_excecao_de_estoque_do_relatorio(request, f, locacao_id, excecao_estoque)
    avisos = [a for a in (aviso_data, aviso_parcelas, aviso_acessorios) if a]
    # relatório que voltou com defeito: o endereço leva o número dele e a ficha do contrato oferece "Abrir manutenção" dentro da faixa (MEL-05); a mensagem em si não muda
    extras = {"manutencao": _id_do_relatorio_com_defeito(locacao_id, f)}
    extras = {k: v for k, v in extras.items() if v}
    if avisos:
        return redirect_msg(f"/locacoes/{locacao_id}", "Relatório registrado. " + " ".join(avisos), "warning", **extras)
    return redirect_msg(f"/locacoes/{locacao_id}", "Relatório registrado.", **extras)


# precisa vir ANTES de "/relatorio/{relatorio_id}" — senão "simular" seria lido como um relatorio_id
@router.get("/{locacao_id}/relatorio/simular")
def relatorio_simular(
    locacao_id: int, tipo: str = "", data_hora: str = "", relatorio_id_excluir: int = 0,
    locacao_item_id: list[int] = Query([]), quantidade: list[int] = Query([]), periodo: list[str] = Query([]),
):
    """Calcula, sem gravar nada, quanto esta movimentação vai cobrar com os dados que estão no
    formulário agora — para a tela mostrar, por item, o "Valor calculado" ao lado do "Valor
    contratado" (ver a tabela em locacoes_relatorio_novo.html), antes de o usuário salvar."""
    vazio = JSONResponse({"valor": None, "itens": []})
    erro_data, data_hora_fmt = validar_data_hora(data_hora, "A data do relatório")
    if erro_data or tipo not in TIPOS_RELATORIO or not data_hora_fmt:
        return vazio      # data que não existe: sem prévia (ao salvar, a tela mostra a mensagem)
    conn = get_connection()
    locacao = conn.execute(
        "SELECT origem, desconto, acrescimo, frete, acessorios FROM locacoes WHERE id=?", (locacao_id,)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema":
        conn.close()
        return vazio
    movimentos = [
        {"item_id": iid, "quantidade": qtd, "periodo": (periodo[i] if i < len(periodo) else None)}
        for i, (iid, qtd) in enumerate(zip(locacao_item_id, quantidade)) if qtd and qtd > 0
    ]
    if not movimentos:
        conn.close()
        return JSONResponse({"valor": 0.0, "itens": []})
    nomes = {
        r["id"]: r["nome"]
        for r in conn.execute(
            """SELECT li.id, COALESCE(e.nome, li.descricao_original) AS nome
               FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
               WHERE li.locacao_id=?""",
            (locacao_id,),
        ).fetchall()
    }
    resultado = calcular_valores_devolucoes(
        conn, locacao_id, extra={"tipo": tipo, "data_hora": data_hora_fmt, "movimentos": movimentos},
        excluir_relatorio_id=relatorio_id_excluir or None,
    )
    # valor já realizado pelos OUTROS relatórios (o que está sendo editado sai da conta, porque o valor
    # dele é o recalculado aqui) e tudo que já foi pago no contrato — para o card "Valor pago no relatório"
    realizado_outros = valor_realizado_do_contrato(conn, locacao_id, relatorio_id_excluir or None)
    pago = valor_pago_no_contrato(conn, locacao_id)
    conn.close()
    chaves = [("extra", i) for i in range(len(movimentos))]
    valores = [resultado["por_movimento"].get(c) for c in chaves]
    if any(v is None for v in valores):
        # tipo sem cobrança automática (remessa, troca, assistência técnica) — nada a mostrar
        return vazio
    # o período mostrado é a faixa que realmente venceu no cálculo (sempre a mais barata pelos dias
    # decorridos — ver valor_por_dias), não o período contratado originalmente nem o do formulário.
    # "valor" é só o do equipamento: o valor calculado da movimentação já traz o frete, o acréscimo, os acessórios e o
    # desconto do contrato somados no item que os carrega (Devolução total) — eles saem daqui em colunas
    # próprias e "total" fecha a conta, igual ao "Valor contratado" (senão seriam contados duas vezes).
    # o desconto é limitado ao que o contrato cobra (COR-12): na movimentação que leva os extras vai só o que coube nela, e o resto aparece nas movimentações que o abatem
    extras, repassado = resultado["extras_aplicados"], resultado["desconto_repassado"]
    itens = []
    for mov, c, total in zip(movimentos, chaves, valores):
        carrega = c in extras
        desconto = reais(centavos(locacao["frete"] or 0) + centavos(locacao["acrescimo"] or 0) + centavos(locacao["acessorios"] or 0) - centavos(extras[c])) if carrega else repassado.get(c, 0)
        itens.append({
            "nome": nomes.get(mov["item_id"], "—"),
            "periodo": resultado["periodos_aplicados"].get(c),
            "valor": reais(centavos(total) - centavos(extras.get(c, 0)) + centavos(repassado.get(c, 0))),
            "desconto": desconto,
            "acrescimo": (locacao["acrescimo"] or 0) if carrega else 0,
            "frete": (locacao["frete"] or 0) if carrega else 0,
            "acessorios": (locacao["acessorios"] or 0) if carrega else 0,
            "total": total,
        })
    valor_total = somar(valores)
    # "em aberto" pelo valor CALCULADO (não pelo contratado): o que os relatórios do contrato já valem,
    # mais esta movimentação, menos tudo que já foi pago — nunca negativo (pode ter pago adiantado)
    em_aberto = reais(max(centavos(realizado_outros) + centavos(valor_total) - centavos(pago), 0))
    return JSONResponse({"valor": valor_total, "itens": itens, "pago": pago, "em_aberto": em_aberto})


@router.get("/{locacao_id}/relatorio/{relatorio_id}", response_class=HTMLResponse)
def relatorio_ver(request: Request, locacao_id: int, relatorio_id: int):
    from app.main import templates
    conn = get_connection()
    locacao = locacao_com_cliente(conn, locacao_id)
    relatorio = conn.execute(
        "SELECT * FROM relatorios_devolucao WHERE id=? AND locacao_id=?", (relatorio_id, locacao_id)
    ).fetchone()
    if not locacao or not relatorio:
        conn.close()
        return redirect_msg("/locacoes", "Relatório não encontrado. Volte à lista e abra de novo.", "danger")
    movimentacoes = [dict(r) for r in conn.execute(
        """SELECT rm.*, li.descricao_original, li.equipamento_id AS item_equipamento_id,
                  li.numero_controle AS item_numero_controle, e.nome AS equipamento_nome, es.nome AS substituto_nome
           FROM relatorio_movimentacoes rm
           LEFT JOIN locacao_itens li ON li.id = rm.locacao_item_id
           LEFT JOIN equipamentos e ON e.id = li.equipamento_id
           LEFT JOIN equipamentos es ON es.id = rm.equipamento_substituto_id
           WHERE rm.relatorio_id=?""",
        (relatorio_id,),
    ).fetchall()]
    # atalho para abrir inspeção/manutenção do equipamento que voltou: se o patrimônio
    # digitado bate com uma unidade cadastrada, a OS já nasce ligada a ela
    for mov in movimentacoes:
        mov["manut_unidade_id"] = manut.unidade_do_atalho(conn, relatorio["tipo"], mov)     # a mesma regra da faixa que oferece "Abrir manutenção" logo depois de salvar (MEL-05)
    os_relatorio = manut.os_do_contexto(conn, relatorio_id=relatorio_id)
    # como cada devolução foi calculada (dias em campo e faixa de preço) e, para remessa,
    # quanto já foi cobrado do que ela entregou (nasce na devolução, pelos dias em campo)
    cobranca = calcular_valores_devolucoes(conn, locacao_id)
    explicacoes = {mov_id: texto for mov_id, texto in cobranca["explicacoes"].items() if isinstance(mov_id, int)}
    remessa_cobrada = cobranca["remessa_por_relatorio"].get(relatorio_id, 0) if relatorio["tipo"] == "remessa" else 0
    acessorios = acessorios_do_contrato(conn, locacao_id, relatorio_id) if relatorio["tipo"] == "remessa" else []
    conn.close()
    valor_total = valor_relatorio(relatorio, movimentacoes)
    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "remessa_cobrada": remessa_cobrada, "explicacoes": explicacoes, "acessorios": acessorios,
        "locacao": locacao, "relatorio": relatorio, "movimentacoes": movimentacoes,
        "tipo_label": TIPOS_RELATORIO.get(relatorio["tipo"], relatorio["tipo"]), "valor_total": valor_total,
        "os_relatorio": os_relatorio,
    })
    return templates.TemplateResponse(request, "locacoes_relatorio_detalhe.html", ctx)


@router.get("/{locacao_id}/relatorio/{relatorio_id}/editar", response_class=HTMLResponse)
def relatorio_editar_form(request: Request, locacao_id: int, relatorio_id: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "relatorios_devolucao", relatorio_id)
    locacao = locacao_com_cliente(conn, locacao_id)
    relatorio = conn.execute(
        "SELECT * FROM relatorios_devolucao WHERE id=? AND locacao_id=?", (relatorio_id, locacao_id)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema" or not relatorio:
        conn.close()
        return redirect_msg("/locacoes", "Relatório não encontrado. Volte à lista e abra de novo.", "danger")

    # saldo como se este relatório não existisse — é o teto real para reeditar as quantidades
    saldo_itens, _ = calcular_saldo_locacao(conn, locacao_id, excluir_relatorio_id=relatorio_id)
    movs_atuais = {
        row["locacao_item_id"]: row
        for row in conn.execute(
            """SELECT locacao_item_id, quantidade, periodo, equipamento_substituto_id,
                      patrimonio_retirado, patrimonio_novo
               FROM relatorio_movimentacoes WHERE relatorio_id=?""",
            (relatorio_id,),
        ).fetchall()
    }
    for item in saldo_itens:
        mov = movs_atuais.get(item["item_id"])
        item["quantidade_atual"] = mov["quantidade"] if mov else 0
        item["periodo_atual"] = mov["periodo"] if mov else None
        item["substituto_atual"] = mov["equipamento_substituto_id"] if mov else None
        item["patrimonio_retirado_atual"] = mov["patrimonio_retirado"] if mov else ""
        item["patrimonio_novo_atual"] = mov["patrimonio_novo"] if mov else ""
    motivo_row = conn.execute(
        "SELECT motivo FROM relatorio_movimentacoes WHERE relatorio_id=? AND motivo IS NOT NULL LIMIT 1",
        (relatorio_id,),
    ).fetchone()
    equipamentos = conn.execute(
        "SELECT * FROM equipamentos WHERE tipo_negocio='locacao' AND status != 'inativo' ORDER BY categoria, nome"
    ).fetchall()
    equip_json = equip_json_com_uso(conn, equipamentos)
    _anexar_patrimonio_dos_itens(conn, locacao_id, saldo_itens)
    # o que este relatório já registrava conta como livre para ele (senão não daria para reabri-lo)
    unidades_json = json_para_tela(unidades_para_selecao(conn, excluir_relatorio_id=relatorio_id))
    financeiro = calcular_financeiro_locacao(conn, locacao_id)
    valor_contrato = valor_exibicao_locacao(conn, locacao)
    composicao = composicao_valor_contrato(conn, locacao, valor_contrato)
    acessorios = acessorios_para_a_calculadora(conn, locacao_id)
    da_remessa = [dict(a) for a in acessorios_do_contrato(conn, locacao_id, relatorio_id)]       # o que esta remessa já entregou (editável)
    conn.close()
    ctx = base_ctx(request, "locacoes")
    ctx.update({
        "tem_acessorios": bool(acessorios), "acessorios_json": json_para_tela(acessorios), "acessorios_da_remessa_json": json_para_tela(da_remessa),
        "locacao": locacao, "relatorio": relatorio, "saldo_itens": saldo_itens, "versao": versao,
        "tipos_relatorio": TIPOS_RELATORIO, "ajuda_dos_tipos": AJUDA_DOS_TIPOS_RELATORIO, "equipamentos": equipamentos, "periodos": PERIODOS,
        "motivo_atual": motivo_row["motivo"] if motivo_row else "", "equip_json": equip_json,
        "unidades_json": unidades_json, "financeiro": financeiro, "valor_contrato": valor_contrato,
        "composicao_valor": composicao,
        "limite_sem_confirmar": ultimo_dia_sem_confirmar(DIAS_A_FRENTE_DO_RELATORIO), "dias_a_frente": DIAS_A_FRENTE_DO_RELATORIO,
    })
    return templates.TemplateResponse(request, "locacoes_relatorio_novo.html", ctx)


def _desfazer_a_troca_se_o_tipo_mudou(conn, voltar, relatorio_id, tipo):
    """Trocar o tipo de uma Troca para outro tipo desfaz a troca: o equipamento que tinha entrado no lugar sai
    junto (mesma regra de excluir o relatório), a não ser que ele já tenha movimentação em outro relatório. Retorna a resposta de recusa, ou None."""
    tipo_antigo = conn.execute("SELECT tipo FROM relatorios_devolucao WHERE id=?", (relatorio_id,)).fetchone()["tipo"]
    if tipo_antigo in ("troca_parcial", "troca_total") and tipo not in ("troca_parcial", "troca_total"):
        usados = _substitutos_ja_usados(conn, relatorio_id)
        if usados:
            return redirect_msg(voltar, _recusa_troca_com_substituto_usado(usados, edicao=True), "danger")
        conn.execute("DELETE FROM locacao_itens WHERE troca_relatorio_id=?", (relatorio_id,))
    return None


def _gravar_o_relatorio_corrigido(conn, locacao_id, relatorio_id, f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt, itens_novos,
                                  movimentos, acessorios=()):
    """Substitui as movimentações antigas pelas novas e atualiza o relatório, dentro da mesma transação (quem chama confirma). Os acessórios da remessa também são
    trocados pelos do formulário (sem nenhum, ou se o tipo deixou de ser remessa, saem). Retorna a variação, em reais, do valor dos acessórios do contrato."""
    # novos_itens_substitutos (troca) é ignorado ao corrigir de propósito — ver o comentário de
    # _criar_substitutos_de_troca sobre por que editar não recria/atualiza esse item
    conn.execute("DELETE FROM relatorio_movimentacoes WHERE relatorio_id=?", (relatorio_id,))
    conn.execute(
        """UPDATE relatorios_devolucao SET tipo=?, numero=?, data_hora_devolucao=?, condicao_equipamentos=?,
                                            responsavel_recebimento=?, observacoes=?, valor_pago=?,
                                            valor_manual=?, data_hora_prevista_termino=?, causa_provavel=?,
                                            servico_realizado=?, pecas_utilizadas=?, resultado=?, com_defeito=?,
                                            forma_pagamento=?, quem_pagou=?, parte_outra_forma=?, outra_forma_pagamento=?,
                                            atualizado_em=datetime('now','localtime')
           WHERE id=? AND locacao_id=?""",
        (*_campos_do_relatorio(f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt), relatorio_id, locacao_id),
    )
    _criar_itens_novos_e_anexar(conn, locacao_id, itens_novos, movimentos)
    _gravar_as_movimentacoes(conn, relatorio_id, movimentos)
    return gravar_acessorios_da_remessa(conn, locacao_id, relatorio_id, acessorios)


def _recusa_se_o_saldo_ficou_negativo(conn, voltar, locacao_id):
    """Só confirma a correção se o saldo de TODOS os itens do contrato continuar consistente depois — protege contra editar um relatório do qual
    relatórios posteriores já dependiam (ex.: reduzir a quantidade de uma remessa que já foi parcialmente devolvida depois). Se ficou negativo,
    desfaz o que foi gravado e devolve a resposta de recusa; senão, None."""
    saldo_final, _ = calcular_saldo_locacao(conn, locacao_id)
    inconsistentes = [s for s in saldo_final if s["em_posse"] < 0]
    if not inconsistentes:
        return None
    conn.rollback()
    nomes = ", ".join(f'"{s["nome"]}"' for s in inconsistentes)
    return redirect_msg(
        voltar,
        f"Não é possível salvar: isso deixaria o saldo de {nomes} negativo, porque relatórios "
        "posteriores já dependem das quantidades atuais deste relatório. Ajuste ou exclua esses "
        "relatórios primeiro.",
        "danger",
    )


@router.post("/{locacao_id}/relatorio/{relatorio_id}/editar")
def relatorio_editar_salvar(
    request: Request,
    locacao_id: int, relatorio_id: int, tipo: str = Form(...), numero_relatorio: str = Form(...),
    data_hora: str = Form(...), responsavel_recebimento: str = Form(""),
    condicao_equipamentos: str = Form(""), observacoes: str = Form(""),
    motivo: str = Form(""), valor_pago: str = Form(""), valor_manual: str = Form(""),
    data_hora_prevista_termino: str = Form(""), confirmar_valor_pago: str = Form(""),
    causa_provavel: str = Form(""), servico_realizado: str = Form(""),
    pecas_utilizadas: str = Form(""), resultado: str = Form(""),
    locacao_item_id: list[int] = Form([]), quantidade: list[int] = Form([]),
    periodo: list[str] = Form([]), equipamento_substituto_id: list[str] = Form([]),
    patrimonio_retirado: list[str] = Form([]), patrimonio_novo: list[str] = Form([]),
    novo_equipamento_id: list[int] = Form([]), nova_quantidade: list[int] = Form([]),
    novo_periodo: list[str] = Form([]), novo_numero_controle: list[str] = Form([]),
    acessorio_id: list[str] = Form([]), acessorio_qtd: list[str] = Form([]), acessorio_linha: list[str] = Form([]),
    horimetro_leitura: list[str] = Form([]), confirmar_leitura: str = Form(""),
    confirmar_estoque: str = Form(""), motivo_estoque: str = Form(""), versao: str = Form(""), confirmar_data_distante: str = Form(""), com_defeito: str = Form(""),
    forma_pagamento: str = Form(""), quem_pagou: str = Form(""), parte_outra_forma: str = Form(""), outra_forma_pagamento: str = Form(""),
    excecao_restricao: str = Form(""), excecao_motivo: str = Form(""),
):
    voltar = f"/locacoes/{locacao_id}/relatorio/{relatorio_id}/editar"
    f = _Formulario(
        tipo=tipo, numero_relatorio=numero_relatorio.strip(), data_hora=data_hora, data_hora_prevista_termino=data_hora_prevista_termino,
        responsavel_recebimento=responsavel_recebimento, condicao_equipamentos=condicao_equipamentos, observacoes=observacoes, motivo=motivo,
        valor_pago=valor_pago, valor_manual=valor_manual, confirmar_valor_pago=confirmar_valor_pago, causa_provavel=causa_provavel,
        servico_realizado=servico_realizado, pecas_utilizadas=pecas_utilizadas, resultado=resultado, locacao_item_id=locacao_item_id,
        quantidade=quantidade, periodo=periodo, equipamento_substituto_id=equipamento_substituto_id, patrimonio_retirado=patrimonio_retirado,
        patrimonio_novo=patrimonio_novo, novo_equipamento_id=novo_equipamento_id, nova_quantidade=nova_quantidade, novo_periodo=novo_periodo,
        novo_numero_controle=novo_numero_controle, acessorio_id=acessorio_id, acessorio_qtd=acessorio_qtd, acessorio_linha=acessorio_linha,
        horimetro_leitura=horimetro_leitura, confirmar_leitura=confirmar_leitura, confirmar_estoque=confirmar_estoque, motivo_estoque=motivo_estoque,
        confirmar_data_distante=confirmar_data_distante, com_defeito=com_defeito,
        forma_pagamento=forma_pagamento, quem_pagou=quem_pagou, parte_outra_forma=parte_outra_forma, outra_forma_pagamento=outra_forma_pagamento,
        excecao_restricao=excecao_restricao, excecao_motivo=excecao_motivo,
    )
    resposta, valor_pago_num, valor_manual_num = _conferir_o_formulario(voltar, f)
    if resposta is not None:
        return resposta

    conn = get_connection()
    locacao = conn.execute(f"SELECT origem, cliente_id, data_hora_inicio, {numero_do_contrato_sql('', f'#{locacao_id}')} AS numero FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    relatorio_existe = conn.execute(
        "SELECT id, numero, valor_pago FROM relatorios_devolucao WHERE id=? AND locacao_id=?", (relatorio_id, locacao_id)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema" or not relatorio_existe:
        conn.close()
        return redirect_msg("/locacoes", "Relatório não encontrado. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "relatorios_devolucao", relatorio_id, versao):
        return recusa_de_edicao_simultanea(conn, voltar, "Este relatório")
    resposta, data_hora_fmt, data_hora_termino_fmt, aviso_data = _conferir_o_cabecalho_do_relatorio(conn, voltar, f, locacao, relatorio_id)
    if resposta is not None:
        conn.close()
        return resposta
    resposta, movimentos, valor_total_calculado, _novos_itens_substitutos, itens_novos, acessorios = _montar_o_pedido_do_relatorio(
        conn, voltar, locacao_id, relatorio_id, f, data_hora_fmt)
    if resposta is not None:
        conn.close()
        return resposta

    usuario = getattr(request.state, "usuario", None)
    resposta, aumento, excecao_estoque = _conferir_o_que_vai_para_o_cliente(
        conn, voltar, locacao_id, relatorio_id, tipo, movimentos, itens_novos, marcou(confirmar_estoque), motivo_estoque)
    if resposta is None:
        resposta, excecao_restrito = _conferir_restricao_da_remessa(conn, voltar, locacao, f, relatorio_id, aumento, usuario)
    if resposta is not None:
        conn.close()
        return resposta

    valor_referencia = valor_manual_num if valor_manual_num is not None else valor_total_calculado
    resposta = _conferir_cronologia_e_valor_pago(conn, request, voltar, locacao_id, relatorio_id, f, data_hora_fmt, movimentos, valor_pago_num, valor_referencia)
    if resposta is None:
        resposta = _desfazer_a_troca_se_o_tipo_mudou(conn, voltar, relatorio_id, tipo)
    if resposta is not None:
        conn.close()
        return resposta

    variacao = _gravar_o_relatorio_corrigido(conn, locacao_id, relatorio_id, f, valor_pago_num, valor_manual_num, data_hora_fmt, data_hora_termino_fmt, itens_novos,
                                             movimentos, acessorios)
    resposta = _recusa_se_o_saldo_ficou_negativo(conn, voltar, locacao_id)
    if resposta is None:
        resposta = _recusa_se_os_acessorios_baixaram_o_contrato(conn, voltar, locacao_id, variacao)
    if resposta is None:
        resposta = _atualizar_os_horimetros(conn, request, voltar, locacao_id, f)
    if resposta is not None:
        conn.close()
        return resposta
    if excecao_restrito:
        somar_excecao_de_restricao(conn, locacao_id, excecao_restrito, f"remessa {f.numero_relatorio}")

    realizado_antes = valor_realizado_do_contrato(conn, locacao_id) if centavos(variacao) > 0 else None
    aviso, aviso_parcelas = _recalcular_o_contrato_do_relatorio(conn, locacao_id, corrigindo=True)
    aviso_acessorios = _aviso_da_cobranca_dos_acessorios(conn, locacao_id, variacao, realizado_antes)
    conn.commit()
    conn.close()
    _registrar_a_excecao_de_estoque_do_relatorio(request, f, locacao_id, excecao_estoque)
    _registrar_a_troca_do_valor_pago(request, locacao["numero"], relatorio_existe, valor_pago_num)
    avisos = [a for a in (aviso, aviso_data, aviso_parcelas, aviso_acessorios) if a]
    if avisos:
        return redirect_msg(f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", "Relatório atualizado. " + " ".join(avisos), "warning")
    return redirect_msg(f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", "Relatório atualizado.")


def _registrar_a_troca_do_valor_pago(request, numero_do_contrato, relatorio, valor_novo):
    """Corrigir um relatório pode trocar o valor pago dele, e com ele o que o contrato tem de recebido e o caixa: quando o valor mudou, a Atividade guarda quem trocou, de quanto para quanto
    (MEL-12 da revisão geral de 10/11/2026). `relatorio` é a linha de ANTES da correção (numero, valor_pago); `valor_novo` é o que o formulário trouxe (None = em branco = nada pago)."""
    antes, depois = centavos(relatorio["valor_pago"]), centavos(valor_novo)
    if antes == depois:
        return
    from app.main import logger
    logger.warning("[ATIVIDADE] Valor pago do relatório %s do contrato %s alterado por %s: de %s para %s.", relatorio["numero"], numero_do_contrato, getattr(getattr(request, "state", None), "usuario", None),
                   fmt_moeda(reais(antes)), fmt_moeda(reais(depois)))


def _substitutos_ja_usados(conn, relatorio_id):
    """Equipamentos que entraram no contrato por esta troca e já aparecem na movimentação de OUTRO relatório
    (por exemplo, já foram devolvidos). Apagar o item sem olhar isso apagaria essas devoluções em silêncio
    (locacao_itens → relatorio_movimentacoes é ON DELETE CASCADE)."""
    return conn.execute(
        """SELECT li.id, COALESCE(e.nome, li.descricao_original) AS nome
           FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
           WHERE li.troca_relatorio_id = ?
             AND EXISTS (SELECT 1 FROM relatorio_movimentacoes rm WHERE rm.locacao_item_id = li.id AND rm.relatorio_id <> ?)""",
        (relatorio_id, relatorio_id),
    ).fetchall()


def _recusa_troca_com_substituto_usado(usados, edicao=False):
    nomes = ", ".join(f'"{u["nome"]}"' for u in usados)
    acao = "mudar o tipo desta troca" if edicao else "excluir esta troca"
    return (f"Não é possível {acao}: o equipamento que entrou no lugar ({nomes}) já aparece em outro relatório, "
            "por exemplo uma devolução. Exclua ou ajuste esses relatórios primeiro.")


@router.post("/{locacao_id}/relatorio/{relatorio_id}/excluir", dependencies=[Depends(exigir_confirmacao)])
def relatorio_excluir(locacao_id: int, relatorio_id: int, request: Request = None, confirmar_exclusao: str = Form(""),
                      confirmar_estoque: str = Form(""), motivo_estoque: str = Form("")):
    """Exclui um relatório. Um relatório com pagamento registrado (o "valor pago" dele) só é excluído com confirmação explícita, como o contrato e a conta a receber: o pagamento
    sai do caixa junto, e a exclusão fica na Atividade com o nome de quem a fez (COR-04 da revisão geral de 10/11/2026). A tela manda a confirmação depois da pergunta com o valor.
    Excluir uma devolução ou uma troca põe a peça de volta com o cliente: confere antes se ela ainda está livre (ver _conferir_o_que_vai_para_o_cliente)."""
    confirmar_exclusao = confirmar_exclusao if isinstance(confirmar_exclusao, str) else ""        # quem chama a função direto (testes) recebe o padrão do Form como objeto
    conn = get_connection()
    locacao = conn.execute("SELECT origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    relatorio = conn.execute(
        "SELECT id, numero, valor_pago, tipo, data_hora_devolucao FROM relatorios_devolucao WHERE id=? AND locacao_id=?", (relatorio_id, locacao_id)
    ).fetchone()
    if not locacao or locacao["origem"] != "sistema" or not relatorio:
        conn.close()
        return redirect_msg("/locacoes", "Relatório não encontrado. Volte à lista e abra de novo.", "danger")
    pago = reais(centavos(relatorio["valor_pago"] or 0))
    if pago > 0 and not confirmar_exclusao.strip():
        conn.close()
        return redirect_msg(
            f"/locacoes/{locacao_id}/relatorio/{relatorio_id}",
            f"Este relatório tem {fmt_moeda(pago)} de pagamento registrado — excluí-lo apagaria esse recebimento do caixa. Se o valor foi lançado por engano, corrija o valor pago "
            "em Editar; se quiser mesmo assim excluir o relatório e apagar esse pagamento do caixa, confirme a exclusão.", "danger",
        )

    usados = _substitutos_ja_usados(conn, relatorio_id)
    if usados:
        conn.close()
        return redirect_msg(
            f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", _recusa_troca_com_substituto_usado(usados), "danger",
        )
    # excluir este relatório (uma remessa, uma troca) não pode deixar um relatório posterior mexendo num item que ainda não chegou
    erro_cronologia = validar_cronologia_dos_relatorios(conn, locacao_id, excluir_relatorio_id=relatorio_id)
    if erro_cronologia:
        conn.close()
        return redirect_msg(f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", erro_cronologia, "danger")
    recusa, _, excecao_estoque = _conferir_o_que_vai_para_o_cliente(
        conn, f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", locacao_id, relatorio_id, "", [], [], marcou(confirmar_estoque), motivo_estoque)
    if recusa is not None:
        conn.close()
        return recusa
    # os acessórios que esta remessa entregou saem do contrato junto com ela (o valor do contrato acompanha)
    variacao = gravar_acessorios_da_remessa(conn, locacao_id, relatorio_id, [])
    recusa = _recusa_se_os_acessorios_baixaram_o_contrato(conn, f"/locacoes/{locacao_id}/relatorio/{relatorio_id}", locacao_id, variacao)
    if recusa is not None:
        conn.close()
        return recusa
    # o equipamento que entrou no lugar sai junto com a troca (senão ficaria no contrato como "em posse", em dobro)
    conn.execute("DELETE FROM locacao_itens WHERE troca_relatorio_id=?", (relatorio_id,))
    conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (relatorio_id,))  # cascade cuida das movimentações

    saldo_final, _ = calcular_saldo_locacao(conn, locacao_id)
    inconsistentes = [s for s in saldo_final if s["em_posse"] < 0]
    if inconsistentes:
        conn.rollback()
        conn.close()
        nomes = ", ".join(f'"{s["nome"]}"' for s in inconsistentes)
        return redirect_msg(
            f"/locacoes/{locacao_id}/relatorio/{relatorio_id}",
            f"Não é possível excluir: isso deixaria o saldo de {nomes} negativo, porque relatórios "
            "posteriores já dependem das quantidades deste relatório. Exclua ou ajuste esses relatórios primeiro.",
            "danger",
        )

    aviso = rebaixar_total_sem_cobertura(conn, locacao_id)  # a Devolução total que ficou sem cobrir tudo vira Parcial
    recalcular_valores_devolucoes(conn, locacao_id)  # as devoluções seguintes podem mudar de faixa
    recalcular_valor_total_contrato(conn, locacao_id)
    aviso_parcelas = aviso_de_parcelas_acima_do_contrato(conn, locacao_id)
    conn.commit()
    conn.close()
    if excecao_estoque:
        registrar_excecao_de_estoque(getattr(getattr(request, "state", None), "usuario", None),
                                     f"Exclusão do relatório {relatorio['numero']} do contrato {_numero_do_contrato(locacao_id)}", excecao_estoque)
    from app.main import logger
    detalhe = (f" com {fmt_moeda(pago)} de pagamento já registrado (confirmado explicitamente)." if pago > 0
               else f": {TIPOS_RELATORIO.get(relatorio['tipo'], relatorio['tipo'])} de {fmt_data_hora(relatorio['data_hora_devolucao'])}, sem pagamento registrado.")
    logger.warning("[ATIVIDADE] Relatório %s do contrato %s excluído por %s%s", relatorio["numero"], _numero_do_contrato(locacao_id),
                   getattr(getattr(request, "state", None), "usuario", None), detalhe)
    texto = "Relatório excluído." + (f" {fmt_moeda(pago)} de recebimento saíram do caixa." if pago > 0 else "")
    avisos = [a for a in (aviso, aviso_parcelas) if a]
    if avisos:
        return redirect_msg(f"/locacoes/{locacao_id}", texto + " " + " ".join(avisos), "warning")
    return redirect_msg(f"/locacoes/{locacao_id}", texto)
