"""A agenda do Dashboard ("Hoje e amanhã"): o que sai e o que volta hoje e amanhã, o que já está atrasado e as contas que vencem hoje.

Só lê, e não calcula valor nenhum. Entram os contratos criados no sistema (os migrados da planilha não têm prazo); a situação de cada um vem da mesma
definição de sempre (`status_efetivo_sql`), para a agenda nunca discordar da lista de Contratos nem do cartão "Contratos pendentes de devolução".
"""
from datetime import date, timedelta

from app.dinheiro import centavos, reais
from app.utils.apresentacao import plural
from app.utils.contratos import status_efetivo_sql
from app.validacao import dias_desde

DIAS_DA_AGENDA = 2          # hoje e amanhã
LIMITE_DE_ATRASADOS = 8     # linhas de atrasados no quadro; a lista inteira está em "Contratos pendentes de devolução" e no documento Devoluções vencidas

# o que o contrato diz sobre como o equipamento chega ao cliente e volta (ver MODOS_DE_ENTREGA em app/validacao.py): a etiqueta e a cor de cada caso
ETIQUETA_DA_ENTREGA = {"entrega": ("Entregar na obra", "pill-info"), "retirada": ("Cliente vem buscar", "pill-muted"), None: ("Entrega não informada", "pill-muted")}
ETIQUETA_DA_RETIRADA = {"entrega": ("Recolher na obra", "pill-info"), "retirada": ("Cliente devolve na loja", "pill-muted"), None: ("Entrega não informada", "pill-muted")}


def _contratos(conn, condicao, parametros, ordem):
    """Os contratos do sistema que cumprem `condicao`, com o cliente, a situação de hoje e um resumo dos itens ("20 × Cavaletes, 1 × Roçadeira").
    Quem pede uma situação de contrato aberto (em andamento, pendente, devolvido parcial) põe `l.status_operacional = 'aberto'` à frente: sem isso o SQLite calcula a situação de TODOS os
    contratos já encerrados (o que cresce com o histórico: 250 ms a 20 mil contratos) em vez de partir dos poucos que estão abertos (35 ms); o resultado é o mesmo."""
    return conn.execute(
        f"""SELECT l.id, l.numero_contrato, l.numero_original, l.numero_sistema, l.entrega, l.endereco_evento, l.data_hora_inicio, l.data_devolucao_prevista,
                   c.nome AS cliente_nome, ({status_efetivo_sql('l')}) AS situacao,
                   (SELECT GROUP_CONCAT(li.quantidade || ' × ' || li.descricao_original, ', ') FROM locacao_itens li
                     WHERE li.locacao_id = l.id AND li.quantidade > 0) AS itens
            FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id
            WHERE l.origem = 'sistema' AND {condicao}
            ORDER BY {ordem}""",
        parametros,
    ).fetchall()


def _quando(data_hora, hoje):
    """"Hoje 08:00" ou "Amanhã 14:00" para a data e hora gravadas ("2026-10-22 08:00")."""
    return ("Hoje " if (data_hora or "")[:10] == hoje.isoformat() else "Amanhã ") + (data_hora or "")[11:16]


def _linha(contrato, quando, etiquetas):
    etiqueta, classe = etiquetas.get(contrato["entrega"] or None, etiquetas[None])
    return dict(contrato, quando=quando, etiqueta=etiqueta, etiqueta_classe=classe,
                mostrar_endereco=bool(contrato["endereco_evento"]) and contrato["entrega"] != "retirada")


def _entregas(conn, hoje, depois_de_amanha):
    """Contratos abertos que começam hoje ou amanhã: o que sai da loja."""
    contratos = _contratos(conn, "l.status_operacional = 'aberto' AND l.data_hora_inicio >= ? AND l.data_hora_inicio < ?",
                           (hoje.isoformat(), depois_de_amanha.isoformat()), "l.data_hora_inicio, l.id")
    return [_linha(c, _quando(c["data_hora_inicio"], hoje), ETIQUETA_DA_ENTREGA) for c in contratos]


def _retiradas(conn, hoje, depois_de_amanha):
    """Contratos com o prazo hoje ou amanhã e equipamento ainda com o cliente: o que volta para a loja. Quem já devolveu tudo não entra."""
    contratos = _contratos(
        conn, f"l.status_operacional = 'aberto' AND l.data_devolucao_prevista >= ? AND l.data_devolucao_prevista < ? AND ({status_efetivo_sql('l')}) IN ('andamento', 'pendente', 'devolvido_parcial')",
        (hoje.isoformat(), depois_de_amanha.isoformat()), "l.data_devolucao_prevista, l.id")
    return [_linha(c, _quando(c["data_devolucao_prevista"], hoje), ETIQUETA_DA_RETIRADA) for c in contratos]


def _atrasados(conn, hoje):
    """Contratos com o prazo vencido ANTES de hoje e equipamento ainda com o cliente (os do dia de hoje estão em Retiradas, para ninguém aparecer duas vezes).
    Os mais atrasados primeiro, e os dias contam por data, como no Dashboard e nos relatórios. Retorna (as primeiras linhas, quantos são no total)."""
    contratos = _contratos(
        conn, f"l.status_operacional = 'aberto' AND ({status_efetivo_sql('l')}) IN ('pendente', 'devolvido_parcial') AND l.data_devolucao_prevista < ?",
        (hoje.isoformat(),), "l.data_devolucao_prevista, l.id")
    linhas = []
    for c in contratos[:LIMITE_DE_ATRASADOS]:
        dias = dias_desde(c["data_devolucao_prevista"], hoje) or 1       # o prazo é de antes de hoje: pelo menos 1 dia
        linhas.append(_linha(c, plural(dias, "dia", "dias") + " de atraso", ETIQUETA_DA_RETIRADA))
    return linhas, len(contratos)


def _contas_de_hoje(conn, hoje):
    """Contas a receber que vencem hoje e ainda têm saldo (pelo saldo, valor menos o já pago, como em todo o sistema)."""
    contas = []
    for c in conn.execute(
        """SELECT cr.id, cr.valor, cr.valor_pago, cr.descricao, cr.locacao_id, c.nome AS cliente_nome
           FROM contas_receber cr LEFT JOIN clientes c ON c.id = cr.cliente_id
           WHERE cr.status IN ('aberto', 'parcial') AND cr.vencimento = ? ORDER BY cr.id""",
        (hoje.isoformat(),),
    ).fetchall():
        saldo = max(centavos(c["valor"]) - centavos(c["valor_pago"]), 0)
        if saldo > 0:
            contas.append(dict(c, saldo=reais(saldo)))
    return contas


def agenda_do_dia(conn, hoje=None):
    """O quadro "Hoje e amanhã" do Dashboard: {"entregas", "retiradas", "atrasados", "atrasados_total", "atrasados_a_mais", "contas", "vazia"}."""
    hoje = hoje or date.today()
    depois_de_amanha = hoje + timedelta(days=DIAS_DA_AGENDA)
    entregas, retiradas = _entregas(conn, hoje, depois_de_amanha), _retiradas(conn, hoje, depois_de_amanha)
    atrasados, atrasados_total = _atrasados(conn, hoje)
    contas = _contas_de_hoje(conn, hoje)
    return {
        "entregas": entregas, "retiradas": retiradas, "atrasados": atrasados, "atrasados_total": atrasados_total,
        "atrasados_a_mais": atrasados_total - len(atrasados), "contas": contas,
        "vazia": not (entregas or retiradas or atrasados_total or contas),
    }
