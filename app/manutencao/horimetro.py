"""Manutenção — horímetro: gravar a leitura de uma unidade (com a confirmação de um salto grande), corrigir a última, listar as leituras e resumir.
"""

import logging

from app.validacao import LIMITE_NOME, LIMITE_OBSERVACOES, validar_horimetro, validar_textos
from app.manutencao.base import LIMITE_SALTO_HORIMETRO, _hoje, data_valida, fmt_horas


_log = logging.getLogger("locacao")


# ------------------------------------------------------------------- horímetro --

def _aviso_de_salto(leitura, referencia):
    return (f'A leitura de {fmt_horas(leitura)} está {fmt_horas(leitura - referencia)} acima da última ({fmt_horas(referencia)}). '
            'Se estiver certa, marque "Confirmo esta leitura" e grave de novo.')


def registrar_leitura(conn, unidade_id, leitura, data_leitura=None, responsavel=None, observacoes=None,
                      origem="manual", os_id=None, hoje=None, confirmou=False):
    """Registra uma leitura do horímetro e mantém equipamento_unidades.horimetro_atual
    (a leitura mais recente) em sincronia. O horímetro só soma: leitura menor que a
    já registrada é quase sempre erro de digitação. Uma leitura mais de LIMITE_SALTO_HORIMETRO horas acima da
    última só entra com `confirmou` (a marcação "Confirmo esta leitura" do formulário). Retorna (erro, leitura_id)."""
    unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()
    if not unidade:
        return "Unidade não encontrada. Volte à lista e abra de novo.", None
    if not unidade["horimetro_ativo"]:
        return 'Ative o controle de horímetro nesta unidade (em "Editar") antes de registrar leituras.', None
    try:
        leitura = float(leitura)
    except (TypeError, ValueError):
        return "Informe a leitura do horímetro (só números).", None
    if leitura != leitura or leitura < 0:
        return "O horímetro não pode ser negativo.", None
    erro = validar_horimetro(leitura) or validar_textos(("O nome de quem leu", responsavel, LIMITE_NOME), ("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return erro, None
    data = (data_leitura or _hoje(hoje)).strip()[:10]
    if not data_valida(data):
        return "Data da leitura inválida. Escolha o dia no calendário.", None
    if data > _hoje(hoje):
        return "A data da leitura não pode ser no futuro.", None
    anterior = conn.execute("SELECT MAX(leitura) m FROM horimetro_leituras WHERE unidade_id=?", (unidade_id,)).fetchone()["m"]
    referencias = [x for x in (anterior, unidade["horimetro_atual"]) if x is not None]
    if referencias and leitura < max(referencias):
        return f"A leitura não pode ser menor que a atual ({fmt_horas(max(referencias))}) — o horímetro só aumenta.", None
    if referencias and leitura - max(referencias) > LIMITE_SALTO_HORIMETRO and not confirmou:
        return _aviso_de_salto(leitura, max(referencias)), None
    cur = conn.execute(
        """INSERT INTO horimetro_leituras (unidade_id, leitura, data_leitura, responsavel, observacoes, origem, os_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (unidade_id, leitura, data, (responsavel or "").strip() or None, (observacoes or "").strip() or None,
         origem, os_id),
    )
    conn.execute(
        """UPDATE equipamento_unidades SET horimetro_atual=?, horimetro_atualizado_em=datetime('now','localtime'),
                                            atualizado_em=datetime('now','localtime') WHERE id=?""",
        (leitura, unidade_id),
    )
    return None, cur.lastrowid


def ultima_leitura(conn, unidade_id):
    """(última, anterior): a leitura mais alta da unidade (é o horímetro atual; em empate, a lançada por último) e a que
    vem logo abaixo dela. None onde não existe."""
    linhas = conn.execute(
        "SELECT * FROM horimetro_leituras WHERE unidade_id=? ORDER BY leitura DESC, id DESC LIMIT 2", (unidade_id,)
    ).fetchall()
    return (linhas[0] if linhas else None), (linhas[1] if len(linhas) > 1 else None)


def _data_br(texto):
    return f"{texto[8:10]}/{texto[5:7]}/{texto[:4]}" if texto and len(texto) >= 10 else (texto or "")


def corrigir_ultima_leitura(conn, unidade_id, leitura, responsavel=None, confirmou=False, hoje=None):
    """Troca o valor da ÚLTIMA leitura do horímetro (a mais alta: a que vale como horímetro atual) por um número
    corrigido, para o erro de digitação que, de outro jeito, travaria o horímetro (ele só soma). Só a última: as
    anteriores não mudam. O valor novo não pode ficar abaixo da leitura anterior (o horímetro nunca diminui por
    leitura nova) e, se passar de LIMITE_SALTO_HORIMETRO horas acima dela, pede `confirmou`. Atualiza o horímetro
    atual da unidade e, se a leitura veio de uma ordem de serviço, o horímetro guardado nela (a referência dos planos
    preventivos). Registra quem corrigiu, o valor antigo e o novo no log de atividade e na própria leitura.
    Retorna (erro, {"antiga", "nova"})."""
    unidade = conn.execute(
        "SELECT u.*, e.nome AS equipamento_nome FROM equipamento_unidades u JOIN equipamentos e ON e.id = u.equipamento_id "
        "WHERE u.id=?", (unidade_id,)
    ).fetchone()
    if not unidade:
        return "Unidade não encontrada. Volte à lista e abra de novo.", None
    if not unidade["horimetro_ativo"]:
        return 'Ative o controle de horímetro nesta unidade (em "Editar") antes de corrigir leituras.', None
    ultima, anterior = ultima_leitura(conn, unidade_id)
    if not ultima:
        return "Esta unidade ainda não tem leitura para corrigir.", None
    try:
        nova = float(leitura)
    except (TypeError, ValueError):
        return "Informe a leitura do horímetro (só números).", None
    if nova != nova or nova in (float("inf"), float("-inf")):
        return "Informe a leitura do horímetro (só números).", None
    if nova < 0:
        return "O horímetro não pode ser negativo.", None
    erro = validar_horimetro(nova) or validar_textos(("O nome de quem corrigiu", responsavel, LIMITE_NOME))
    if erro:
        return erro, None
    if anterior is not None and nova < anterior["leitura"]:
        return (f"A leitura corrigida não pode ser menor que a leitura anterior ({fmt_horas(anterior['leitura'])}, "
                f"de {_data_br(anterior['data_leitura'])}) — o horímetro só aumenta."), None
    antiga = ultima["leitura"]
    if nova == antiga:
        return f"A última leitura já é {fmt_horas(nova)}: não há o que corrigir.", None
    if anterior is not None and nova - anterior["leitura"] > LIMITE_SALTO_HORIMETRO and not confirmou:
        return _aviso_de_salto(nova, anterior["leitura"]), None
    quem = (responsavel or "").strip() or "sem identificação"
    nota = f"Corrigida de {fmt_horas(antiga)} para {fmt_horas(nova)} por {quem} em {_data_br(_hoje(hoje))}."
    observacoes = f"{ultima['observacoes']} | {nota}" if ultima["observacoes"] else nota
    conn.execute("UPDATE horimetro_leituras SET leitura=?, observacoes=? WHERE id=?", (nova, observacoes, ultima["id"]))
    conn.execute(
        """UPDATE equipamento_unidades SET horimetro_atual=?, horimetro_atualizado_em=datetime('now','localtime'),
                                            atualizado_em=datetime('now','localtime') WHERE id=?""",
        (nova, unidade_id),
    )
    if ultima["os_id"]:  # a leitura nasceu numa OS: o horímetro guardado nela acompanha (é a referência dos planos)
        conn.execute("UPDATE manutencao_os SET horimetro_abertura=? WHERE id=? AND horimetro_abertura=?", (nova, ultima["os_id"], antiga))
        conn.execute("UPDATE manutencao_os SET horimetro_conclusao=? WHERE id=? AND horimetro_conclusao=?", (nova, ultima["os_id"], antiga))
    _log.warning(
        "[ATIVIDADE] Horímetro da unidade %s (%s) corrigido por %s: última leitura de %s para %s.",
        unidade["patrimonio"], unidade["equipamento_nome"], quem, fmt_horas(antiga), fmt_horas(nova),
    )
    return None, {"antiga": antiga, "nova": nova}


def leituras_unidade(conn, unidade_id, limite=None):
    sql = "SELECT * FROM horimetro_leituras WHERE unidade_id=? ORDER BY data_leitura DESC, id DESC"
    if limite:
        sql += f" LIMIT {int(limite)}"
    return conn.execute(sql, (unidade_id,)).fetchall()


def ultima_manutencao_concluida(conn, unidade_id):
    """A última OS preventiva ou corretiva concluída da unidade (a que zera a contagem de horas e de dias em campo), ou None."""
    return conn.execute(
        """SELECT * FROM manutencao_os WHERE unidade_id=? AND status='concluida' AND tipo IN ('preventiva','corretiva')
           ORDER BY data_conclusao DESC, id DESC LIMIT 1""",
        (unidade_id,),
    ).fetchone()


def resumo_horimetro(conn, unidade):
    """Situação do horímetro de uma unidade, com as horas usadas desde a última
    manutenção concluída (preventiva ou corretiva) calculadas na hora."""
    ultima = ultima_manutencao_concluida(conn, unidade["id"])
    referencia = None
    if ultima:
        referencia = ultima["horimetro_conclusao"] if ultima["horimetro_conclusao"] is not None else ultima["horimetro_abertura"]
    atual = unidade["horimetro_atual"]
    return {
        "atual": atual, "atualizado_em": unidade["horimetro_atualizado_em"],
        "ultima_manutencao": ultima, "referencia": referencia,
        "horas_desde_ultima": (atual - referencia) if (atual is not None and referencia is not None) else None,
    }
