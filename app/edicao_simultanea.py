"""Aviso de edição simultânea: duas pessoas, em dois computadores, abrem o mesmo registro para editar; quem salva por último NÃO apaga em silêncio o que a outra salvou.

Como funciona: ao abrir a tela de edição, o sistema calcula uma "versão" do registro (um código curto que só muda quando muda algum dos campos que aquela tela
edita) e a deixa escondida no formulário (campo `versao`). Ao salvar, dentro da mesma gravação, o sistema calcula a versão de novo: se for outra, alguém mexeu
no registro enquanto a tela estava aberta, e nada é gravado: a pessoa volta para a tela de edição, já com os dados atuais, e um aviso explica. Formulário sem o
campo (uma tela aberta antes desta função existir, um programa de teste) salva como sempre salvou.

Cada tela compara só o que ela mesma grava (COLUNAS) mais, quando edita junto uma lista (os itens de um contrato, as movimentações de um relatório), essa lista
(FILHOS). Valores calculados pelo sistema (valor calculado, preços guardados) ficam de fora: eles mudam sozinhos quando outra coisa é corrigida e não são
"o que a pessoa editou".
"""
import hashlib

from app.utils import devolvido_ao_cliente, pago_a_mais_do_contrato, redirect_msg

# tabela -> as colunas do próprio registro que a tela de edição grava
COLUNAS = {
    "clientes": ("nome", "apelido", "tipo_pessoa", "cpf_cnpj", "inscricao_identidade", "endereco", "cidade", "uf", "cep", "observacoes"),
    "fornecedores": ("razao_social", "nome_fantasia", "cnpj_cpf", "telefone", "email", "endereco", "categoria", "observacoes"),
    "equipamentos": ("nome", "categoria", "status", "tipo_precificacao", "unidade", "preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda",
                     "quantidade_total", "valor_aquisicao", "observacoes"),
    "equipamento_unidades": ("patrimonio", "observacoes", "horimetro_ativo"),
    "contas_receber": ("descricao", "valor", "vencimento", "forma_pagamento"),
    "contas_pagar": ("descricao", "valor", "vencimento", "categoria"),
    "movimentacoes": ("tipo", "valor", "data", "categoria", "descricao", "forma_pagamento", "responsavel"),
    "manutencao_planos": ("nome", "intervalo_horas", "intervalo_meses", "intervalo_dias_campo", "data_limite", "aviso_horas", "aviso_dias", "base_horimetro",
                          "base_data", "observacoes"),
    "manutencao_os": ("prioridade", "problema", "causa", "servico_realizado", "pecas_utilizadas", "responsavel", "oficina", "fornecedor_id", "data_prevista",
                      "observacoes"),
    "locacoes": ("cliente_id", "numero_contrato", "data_hora_inicio", "data_devolucao_prevista", "endereco_evento", "entrega", "desconto", "acrescimo", "frete", "acessorios", "observacoes"),
    "relatorios_devolucao": ("tipo", "numero", "data_hora_devolucao", "condicao_equipamentos", "responsavel_recebimento", "observacoes", "valor_pago", "forma_pagamento", "quem_pagou",
                             "parte_outra_forma", "outra_forma_pagamento", "valor_manual",
                             "data_hora_prevista_termino", "causa_provavel", "servico_realizado", "pecas_utilizadas", "resultado", "com_defeito"),
}

# tabela -> consultas das listas que a mesma tela edita junto (cada uma recebe o id do registro)
FILHOS = {
    "locacoes": (("SELECT id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, numero_controle, troca_relatorio_id "
                  "FROM locacao_itens WHERE locacao_id=? ORDER BY id"),
                 "SELECT equipamento_id, quantidade, valor_unitario FROM locacao_acessorios WHERE locacao_id=? ORDER BY id"),
    "relatorios_devolucao": (("SELECT locacao_item_id, quantidade, periodo, equipamento_substituto_id, quantidade_substituta, patrimonio_retirado, patrimonio_novo, motivo "
                              "FROM relatorio_movimentacoes WHERE relatorio_id=? ORDER BY id"),
                             "SELECT equipamento_id, quantidade, valor_unitario FROM locacao_acessorios WHERE relatorio_id=? ORDER BY id"),
}


def versao_do_registro(conn, tabela, ident):
    """O código da versão atual do registro (vazio se ele não existe)."""
    colunas = COLUNAS[tabela]
    linha = conn.execute(f"SELECT {', '.join(colunas)} FROM {tabela} WHERE id=?", (ident,)).fetchone()
    if linha is None:
        return ""
    partes = [tuple(linha)]
    for consulta in FILHOS.get(tabela, ()):
        partes.append([tuple(r) for r in conn.execute(consulta, (ident,)).fetchall()])
    return hashlib.sha1(repr(partes).encode("utf-8")).hexdigest()[:16]


def alterado_por_outra_pessoa(conn, tabela, ident, versao_recebida):
    """True se o registro mudou desde que a tela de edição foi aberta. Sem o código no formulário, nunca barra (ver a explicação no começo deste arquivo)."""
    if not isinstance(versao_recebida, str) or not versao_recebida.strip():       # (sem o campo: o valor padrão do FastAPI, quando a rota é chamada direto, não é um texto)
        return False
    versao_recebida = versao_recebida.strip()
    atual = versao_do_registro(conn, tabela, ident)
    return atual != "" and versao_recebida != atual         # registro que sumiu: quem decide é a mensagem de "não encontrado" da própria rota


# ------------------------------------------------------------------------------------------ pagamento e devolução repetidos (DUR-09)
# Um pagamento não muda as colunas que a tela de EDIÇÃO da conta compara (descrição, valor, vencimento, forma), por isso a tela de pagamento tem a sua própria versão:
# ela muda quando um pagamento entra ou sai. Caso real: o computador dormiu (ou a rede caiu) no meio do envio, o navegador mostrou erro, a pessoa abriu a tela de novo e
# mandou outra vez — com um código de envio novo, porque a página é nova. Se o primeiro envio acabou sendo gravado depois de a tela ser aberta, a versão mudou e o
# segundo envio é recusado em vez de pagar de novo.
_PAGAMENTOS_DA_CONTA = {"contas_receber": ("conta_receber_id", "entrada"), "contas_pagar": ("conta_pagar_id", "saida")}


def versao_do_pagamento(conn, tabela, ident):
    """O código da situação de pagamento da conta (vazio se ela não existe): o que já foi pago, a situação e cada pagamento lançado nela."""
    coluna, tipo = _PAGAMENTOS_DA_CONTA[tabela]
    conta = conn.execute(f"SELECT valor, valor_pago, status FROM {tabela} WHERE id=?", (ident,)).fetchone()
    if conta is None:
        return ""
    pagamentos = [tuple(p) for p in conn.execute(
        f"SELECT id, valor FROM movimentacoes WHERE {coluna}=? AND tipo=? ORDER BY id", (ident, tipo)).fetchall()]
    return hashlib.sha1(repr((tuple(conta), pagamentos)).encode("utf-8")).hexdigest()[:16]


def versao_da_devolucao(conn, locacao_id):
    """O código da situação do pagamento a mais do contrato: quanto falta devolver e cada devolução já lançada."""
    saidas = [tuple(r) for r in conn.execute(
        "SELECT id, valor FROM movimentacoes WHERE likelihood(locacao_id=?, 0.0001) AND tipo='saida' ORDER BY id", (locacao_id,)).fetchall()]
    return hashlib.sha1(repr((pago_a_mais_do_contrato(conn, locacao_id), devolvido_ao_cliente(conn, locacao_id), saidas)).encode("utf-8")).hexdigest()[:16]


def mudou_desde_a_tela(versao_recebida, versao_atual):
    """True se a tela de pagamento (ou de devolução) foi aberta antes de a situação mudar. Sem o código no formulário (tela aberta antes desta função existir, programa de
    teste), nunca barra; registro que sumiu também não: quem decide é a mensagem de "não encontrado" da própria rota."""
    if not isinstance(versao_recebida, str) or not versao_recebida.strip():
        return False
    return versao_atual != "" and versao_recebida.strip() != versao_atual


def recusa_de_pagamento_repetido(conn, tabela, ident, tela_do_pagamento, lista):
    """A resposta para um pagamento enviado com a tela velha: nada é gravado. Se a conta já está paga, vai para a lista com o aviso de que o pagamento anterior foi
    registrado; senão volta para a tela de pagamento, que já mostra os pagamentos lançados e o que ainda falta. Aviso amarelo: não é erro da pessoa."""
    conn.rollback()
    conta = conn.execute(f"SELECT status FROM {tabela} WHERE id=?", (ident,)).fetchone()
    conn.close()
    if conta and conta["status"] in ("pago", "cancelado"):
        return redirect_msg(lista, "Esta conta já foi paga: o pagamento anterior foi registrado (talvez num envio que ficou sem resposta). Nada foi gravado de novo.", "warning")
    return redirect_msg(
        tela_do_pagamento, "A situação desta conta mudou depois que a tela de pagamento foi aberta: um pagamento pode ter sido registrado agora há pouco (por você, num envio que "
                           "ficou sem resposta, ou por outra pessoa). Nada foi gravado agora. Confira os pagamentos já registrados abaixo e refaça só se ainda faltar.", "warning")


def recusa_de_devolucao_repetida(conn, destino):
    """O mesmo para a devolução do dinheiro pago a mais ao cliente enviada com a tela velha."""
    conn.rollback()
    conn.close()
    return redirect_msg(
        destino, "O pagamento a mais deste contrato mudou depois que a tela foi aberta: uma devolução pode ter sido registrada agora há pouco (por você, num envio que ficou "
                 "sem resposta, ou por outra pessoa). Nada foi gravado agora. Confira abaixo o que já foi devolvido e refaça só se ainda faltar.", "warning")


def recusa_de_edicao_simultanea(conn, destino, este_registro):
    """A resposta para quem tentou salvar um registro que outra pessoa mudou: desfaz o que estiver pendente e volta para a tela de edição, que mostra os dados atuais.
    `este_registro` é a frase que abre o aviso ("Este cliente", "Esta conta"...). O aviso é amarelo de propósito: o texto digitado não volta sozinho para o formulário
    (só voltaria depois de uma recusa vermelha), senão a pessoa apagaria sem ver o que a outra mudou."""
    conn.rollback()
    conn.close()
    return redirect_msg(
        destino, f"{este_registro} foi alterado por outra pessoa enquanto você editava. Nada foi gravado. A tela abaixo mostra os dados atuais: confira e refaça a sua "
                 "alteração, se ainda for necessária.", "warning")
