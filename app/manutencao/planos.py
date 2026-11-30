"""Manutenção — planos preventivos: situação de cada plano (por horímetro, dias em campo ou meses), o que pede atenção e a gravação do plano.
"""

from app.utils import _add_meses
from app.validacao import (
    LIMITE_INTERVALO_DIAS, LIMITE_INTERVALO_HORAS, LIMITE_INTERVALO_MESES, LIMITE_NOME, LIMITE_OBSERVACOES, validar_horimetro, validar_textos,
)
from app.manutencao.base import STATUS_ABERTOS, _data, _fmt_num, _hoje, _ler_float, _passou_do_limite, _plural, data_valida, fmt_horas
from app.manutencao.horimetro import ultima_manutencao_concluida


# ------------------------------------------------------------ planos preventivos --

_ORDEM_SITUACAO = {"vencida": 3, "proxima": 2, "em_dia": 1, "sem_leitura": 0}


def _mensagem_criterio(c):
    faltam = c["faltam"]
    if c["tipo"] == "campo":
        if faltam > 0:
            return f"Faltam {faltam} {_plural(faltam, 'dia', 'dias')} em campo para a manutenção."
        if faltam == 0:
            return "A unidade chegou ao limite de dias em campo."
        return f"Vencida há {-faltam} {_plural(-faltam, 'dia', 'dias')} em campo."
    if c["tipo"] == "horas":
        if faltam > 0:
            return f"Faltam {_fmt_num(faltam)} {_plural(faltam, 'hora', 'horas')} para a manutenção."
        if abs(faltam) < 1e-9:
            return "O horímetro chegou ao limite da manutenção."
        return f"Vencida há {_fmt_num(-faltam)} {_plural(-faltam, 'hora', 'horas')}."
    if faltam > 0:
        return f"Faltam {faltam} {_plural(faltam, 'dia', 'dias')} para a manutenção."
    if faltam == 0:
        return "A manutenção vence hoje."
    return f"Vencida há {-faltam} {_plural(-faltam, 'dia', 'dias')}."


def avaliar_plano(conn, plano, hoje=None):
    """Situação de um plano preventivo, sempre calculada na hora. Cada critério
    (horímetro, dias em campo, tempo, data) dá um limite; vale o que estiver pior. Referência
    ('última manutenção'): a última OS concluída ligada ao plano, ou a base informada
    ao criar o plano se ainda nenhuma foi concluída. "Dias em campo" conta os dias em que a
    unidade esteve com clientes desde essa referência (ver utils.dias_em_campo) — a base de uso
    para quem não tem horímetro."""
    plano = dict(plano)
    hoje_d = _data(_hoje(hoje))
    unidade = None
    horimetro_atual = None
    if plano["unidade_id"]:
        unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (plano["unidade_id"],)).fetchone()
        if unidade and unidade["horimetro_ativo"]:
            horimetro_atual = unidade["horimetro_atual"]

    ultima_os = conn.execute(
        "SELECT * FROM manutencao_os WHERE plano_id=? AND status='concluida' ORDER BY data_conclusao DESC, id DESC LIMIT 1",
        (plano["id"],),
    ).fetchone()
    os_aberta = conn.execute(
        f"SELECT * FROM manutencao_os WHERE plano_id=? AND status IN ({','.join('?' * len(STATUS_ABERTOS))}) ORDER BY id DESC LIMIT 1",
        (plano["id"], *STATUS_ABERTOS),
    ).fetchone()

    ref_h, ref_data = plano["base_horimetro"], _data(plano["base_data"])
    if ultima_os:
        h_os = ultima_os["horimetro_conclusao"] if ultima_os["horimetro_conclusao"] is not None else ultima_os["horimetro_abertura"]
        if h_os is not None:
            ref_h = h_os
        ref_data = _data(ultima_os["data_conclusao"]) or ref_data

    aviso_h = plano["aviso_horas"]
    if aviso_h is None and plano["intervalo_horas"]:
        aviso_h = max(round(plano["intervalo_horas"] * 0.1, 1), 1.0)
    aviso_d = plano["aviso_dias"] if plano["aviso_dias"] is not None else 30

    criterios = []
    if plano["intervalo_horas"]:
        c = {"tipo": "horas", "referencia": ref_h, "atual": horimetro_atual, "limite": None, "faltam": None}
        if ref_h is None or horimetro_atual is None:
            c["situacao"] = "sem_leitura"
        else:
            c["limite"] = ref_h + plano["intervalo_horas"]
            c["faltam"] = c["limite"] - horimetro_atual
            c["situacao"] = "vencida" if c["faltam"] <= 0 else ("proxima" if c["faltam"] <= aviso_h else "em_dia")
            c["mensagem"] = _mensagem_criterio(c)
        criterios.append(c)
    dias_campo = None
    if plano.get("intervalo_dias_campo") and unidade:
        from app.utils import dias_em_campo

        dias_campo = dias_em_campo(conn, unidade["patrimonio"], ref_data.isoformat() if ref_data else None, hoje)
        limite_campo = plano["intervalo_dias_campo"]
        faltam_campo = limite_campo - dias_campo
        aviso_campo = max(round(limite_campo * 0.1), 1)
        c = {"tipo": "campo", "referencia": ref_data.isoformat() if ref_data else None, "atual": dias_campo,
             "limite": limite_campo, "faltam": faltam_campo,
             "situacao": "vencida" if faltam_campo <= 0 else ("proxima" if faltam_campo <= aviso_campo else "em_dia")}
        c["mensagem"] = _mensagem_criterio(c)
        criterios.append(c)
    if plano["intervalo_meses"] and ref_data:
        limite = _add_meses(ref_data, plano["intervalo_meses"])
        dias = (limite - hoje_d).days
        c = {"tipo": "tempo", "limite": limite.isoformat(), "faltam": dias,
             "situacao": "vencida" if dias < 0 else ("proxima" if dias <= aviso_d else "em_dia")}
        c["mensagem"] = _mensagem_criterio(c)
        criterios.append(c)
    data_limite_atendida = False
    if plano["data_limite"]:
        if ultima_os:
            data_limite_atendida = True
        else:
            dias = (_data(plano["data_limite"]) - hoje_d).days
            c = {"tipo": "data", "limite": plano["data_limite"][:10], "faltam": dias,
                 "situacao": "vencida" if dias < 0 else ("proxima" if dias <= aviso_d else "em_dia")}
            c["mensagem"] = _mensagem_criterio(c)
            criterios.append(c)

    avaliaveis = [c for c in criterios if c["situacao"] != "sem_leitura"]
    principal = max(avaliaveis, key=lambda c: _ORDEM_SITUACAO[c["situacao"]]) if avaliaveis else None
    if not plano["ativo"]:
        situacao = "inativo"
    elif os_aberta:
        situacao = "em_andamento"
    elif not criterios and data_limite_atendida:
        situacao = "concluida"
    elif criterios and not avaliaveis:
        situacao = "sem_leitura"
    elif principal:
        situacao = principal["situacao"]
    else:
        situacao = "em_dia"

    return {
        "situacao": situacao, "criterios": criterios, "principal": principal,
        "mensagem": principal["mensagem"] if principal else ("Informe/atualize o horímetro desta unidade." if situacao == "sem_leitura" else ""),
        "ultima_os": ultima_os, "os_aberta": os_aberta, "referencia_horimetro": ref_h, "dias_em_campo": dias_campo,
        "referencia_data": ref_data.isoformat() if ref_data else None, "horimetro_atual": horimetro_atual,
        "horas_desde_ultima": (horimetro_atual - ref_h) if (horimetro_atual is not None and ref_h is not None) else None,
    }


def resumo_uso_em_campo(conn, unidade, hoje=None):
    """Uso da unidade pelos contratos — o que vale no lugar do horímetro: dias em campo desde sempre e desde
    a última manutenção concluída (preventiva ou corretiva). Calculado na hora."""
    from app.utils import dias_em_campo

    ultima = ultima_manutencao_concluida(conn, unidade["id"])
    desde = ultima["data_conclusao"][:10] if ultima and ultima["data_conclusao"] else None
    return {
        "total": dias_em_campo(conn, unidade["patrimonio"], None, hoje),
        "desde_ultima": dias_em_campo(conn, unidade["patrimonio"], desde, hoje) if desde else None,
        "ultima_manutencao": ultima,
    }


def planos_avaliados(conn, hoje=None, equipamento_id=None, unidade_id=None, so_ativos=False):
    where, params = ["1=1"], []
    if equipamento_id:
        where.append("p.equipamento_id=?")
        params.append(equipamento_id)
    if unidade_id:
        where.append("p.unidade_id=?")
        params.append(unidade_id)
    if so_ativos:
        where.append("p.ativo=1 AND (u.id IS NULL OR u.ativo=1)")
    linhas = conn.execute(
        f"""SELECT p.*, e.nome AS equipamento_nome, u.patrimonio AS patrimonio
            FROM manutencao_planos p
            JOIN equipamentos e ON e.id = p.equipamento_id
            LEFT JOIN equipamento_unidades u ON u.id = p.unidade_id
            WHERE {' AND '.join(where)} ORDER BY e.nome, u.patrimonio, p.nome""",
        params,
    ).fetchall()
    resultado = []
    for p in linhas:
        item = dict(p)
        item["avaliacao"] = avaliar_plano(conn, p, hoje)
        resultado.append(item)
    return resultado


def _equipamento_e_unidade_do_plano(conn, plano_id, equipamento_id, unidade_id):
    """Ao editar, o plano mantém o equipamento e a unidade que já tinha. Devolve (erro, plano existente ou None, equipamento_id, unidade_id, unidade ou None)."""
    existente = None
    if plano_id:
        existente = conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (plano_id,)).fetchone()
        if not existente:
            return "Plano não encontrado. Volte à lista e abra de novo.", None, equipamento_id, unidade_id, None
        equipamento_id, unidade_id = existente["equipamento_id"], existente["unidade_id"]
    if not conn.execute("SELECT 1 FROM equipamentos WHERE id=?", (equipamento_id,)).fetchone():
        return "Equipamento não encontrado. Volte à lista e abra de novo.", existente, equipamento_id, unidade_id, None
    unidade = None
    if unidade_id:
        unidade = conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()
        if not unidade or unidade["equipamento_id"] != equipamento_id:
            return "Unidade não pertence a este equipamento.", existente, equipamento_id, unidade_id, None
    elif conn.execute(
        "SELECT 1 FROM equipamento_unidades WHERE equipamento_id=? AND ativo=1", (equipamento_id,)
    ).fetchone():
        return "Este equipamento tem unidades individuais cadastradas — escolha a unidade (patrimônio) deste plano.", existente, equipamento_id, unidade_id, None
    return None, existente, equipamento_id, unidade_id, unidade


def _intervalos_do_plano(unidade, intervalo_horas, intervalo_meses, intervalo_dias_campo, data_limite):
    """Os critérios do plano (a cada X horas, X meses, X dias em campo e/ou uma data) conferidos um a um. Devolve (erro, horas, meses, dias_campo, data limite)."""
    horas = _ler_float(intervalo_horas)
    if horas == "invalido":
        return "Intervalo em horas inválido. Digite só números, por exemplo 250.", None, None, None, None
    if horas is not None and horas <= 0:
        return "O intervalo em horas deve ser maior que zero.", None, None, None, None
    erro = _passou_do_limite(horas, LIMITE_INTERVALO_HORAS, "O intervalo em horas", "h")
    if erro:
        return erro, None, None, None, None
    meses = None
    if str(intervalo_meses or "").strip():
        try:
            meses = int(str(intervalo_meses).strip())
        except ValueError:
            return "Intervalo em meses inválido (use número inteiro).", None, None, None, None
        if meses <= 0:
            return "O intervalo em meses deve ser maior que zero.", None, None, None, None
        erro = _passou_do_limite(meses, LIMITE_INTERVALO_MESES, "O intervalo em meses", "meses")
        if erro:
            return erro, None, None, None, None
    dias_campo = None
    if str(intervalo_dias_campo or "").strip():
        try:
            dias_campo = int(str(intervalo_dias_campo).strip())
        except ValueError:
            return "Intervalo em dias em campo inválido (use número inteiro).", None, None, None, None
        if dias_campo <= 0:
            return "O intervalo em dias em campo deve ser maior que zero.", None, None, None, None
        erro = _passou_do_limite(dias_campo, LIMITE_INTERVALO_DIAS, "O intervalo em dias em campo", "dias")
        if erro:
            return erro, None, None, None, None
        if not unidade:
            return "Plano por dias em campo precisa de uma unidade — escolha o patrimônio.", None, None, None, None
    limite = (data_limite or "").strip()[:10] or None
    if limite and not data_valida(limite):
        return "Data limite inválida. Escolha o dia no calendário.", None, None, None, None
    if horas is None and meses is None and not limite and dias_campo is None:
        return "Escolha pelo menos um critério: a cada X horas, a cada X dias em campo, a cada X meses ou uma data.", None, None, None, None
    if horas is not None:
        if not unidade:
            return "Plano por horímetro precisa de uma unidade com horímetro — escolha o patrimônio.", None, None, None, None
        if not unidade["horimetro_ativo"]:
            return 'Ative o controle de horímetro nesta unidade (em "Editar") antes de criar um plano por horas.', None, None, None, None
    return None, horas, meses, dias_campo, limite


def _base_do_plano(existente, unidade, horas, base_horimetro, base_data, hoje):
    """De onde a contagem do plano começa: o horímetro e a data da última manutenção. Devolve (erro, horímetro base, data base)."""
    base_h = _ler_float(base_horimetro)
    if base_h == "invalido":
        return "Horímetro da última manutenção inválido. Digite só números, por exemplo 1000.", None, None
    erro = validar_horimetro(base_h, "O horímetro da última manutenção")
    if erro:
        return erro, None, None
    if horas is not None and base_h is None:
        base_h = (existente["base_horimetro"] if existente else None)
        if base_h is None:
            base_h = unidade["horimetro_atual"] if unidade["horimetro_atual"] is not None else 0.0
    data_base = (base_data or (existente["base_data"] if existente else None) or _hoje(hoje)).strip()[:10]
    if not data_valida(data_base):
        return "Data da última manutenção inválida. Escolha o dia no calendário.", None, None
    if data_base > _hoje(hoje):
        return "A data da última manutenção não pode ser no futuro.", None, None
    return None, base_h, data_base


def _avisos_do_plano(aviso_horas, aviso_dias):
    """Com quanta antecedência o plano começa a avisar. Devolve (erro, aviso em horas, aviso em dias)."""
    av_h = _ler_float(aviso_horas)
    if av_h == "invalido":
        return "Aviso em horas inválido. Digite só números, por exemplo 25.", None, None
    erro = _passou_do_limite(av_h, LIMITE_INTERVALO_HORAS, "O aviso em horas", "h")
    if erro:
        return erro, None, None
    av_d = None
    if str(aviso_dias or "").strip():
        try:
            av_d = int(str(aviso_dias).strip())
        except ValueError:
            return "Aviso em dias inválido (use número inteiro).", None, None
        if av_d < 0:
            return "Aviso em dias inválido. Digite só números, por exemplo 30.", None, None
        erro = _passou_do_limite(av_d, LIMITE_INTERVALO_DIAS, "O aviso em dias", "dias")
        if erro:
            return erro, None, None
    return None, av_h, av_d


def salvar_plano(conn, plano_id, equipamento_id, unidade_id, nome, intervalo_horas=None, intervalo_meses=None,
                 data_limite=None, base_horimetro=None, base_data=None, aviso_horas=None, aviso_dias=None,
                 observacoes=None, hoje=None, intervalo_dias_campo=None):
    """Cria (plano_id=None) ou edita um plano preventivo. Ao editar, equipamento e
    unidade não mudam (OS já ligadas ao plano dependem deles). Retorna (erro, plano_id).
    As conferências vêm em ordem (a primeira que falha dá a mensagem): nome, equipamento e unidade, critérios, base da contagem e avisos."""
    nome = (nome or "").strip()
    if not nome:
        return "Dê um nome ao plano (ex.: Troca de óleo).", None
    erro = validar_textos(("O nome do plano", nome, LIMITE_NOME), ("O campo observações", observacoes, LIMITE_OBSERVACOES))
    if erro:
        return erro, None
    erro, existente, equipamento_id, unidade_id, unidade = _equipamento_e_unidade_do_plano(conn, plano_id, equipamento_id, unidade_id)
    if erro:
        return erro, None
    erro, horas, meses, dias_campo, limite = _intervalos_do_plano(unidade, intervalo_horas, intervalo_meses, intervalo_dias_campo, data_limite)
    if erro:
        return erro, None
    erro, base_h, data_base = _base_do_plano(existente, unidade, horas, base_horimetro, base_data, hoje)
    if erro:
        return erro, None
    erro, av_h, av_d = _avisos_do_plano(aviso_horas, aviso_dias)
    if erro:
        return erro, None
    obs = (observacoes or "").strip() or None

    if existente:
        conn.execute(
            """UPDATE manutencao_planos SET nome=?, intervalo_horas=?, intervalo_meses=?, intervalo_dias_campo=?, data_limite=?,
                      aviso_horas=?, aviso_dias=?, base_horimetro=?, base_data=?, observacoes=?,
                      atualizado_em=datetime('now','localtime')
               WHERE id=?""",
            (nome, horas, meses, dias_campo, limite, av_h, av_d, base_h, data_base, obs, plano_id),
        )
        return None, plano_id
    cur = conn.execute(
        """INSERT INTO manutencao_planos (equipamento_id, unidade_id, nome, intervalo_horas, intervalo_meses, intervalo_dias_campo,
                                           data_limite, aviso_horas, aviso_dias, base_horimetro, base_data, observacoes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (equipamento_id, unidade_id or None, nome, horas, meses, dias_campo, limite, av_h, av_d, base_h, data_base, obs),
    )
    return None, cur.lastrowid


def _limite_texto(avaliacao):
    principal = avaliacao["principal"]
    if not principal:
        return "—"
    if principal["tipo"] == "horas":
        return fmt_horas(principal["limite"])
    if principal["tipo"] == "campo":
        return f"{principal['limite']} {_plural(principal['limite'], 'dia', 'dias')} em campo"
    return "/".join(reversed(principal["limite"].split("-")))


def atencao(conn, hoje=None):
    """Planos preventivos que exigem atenção agora (vencidos e próximos), do mais
    urgente ao menos — alimenta a lista do Dashboard e do painel de Manutenção."""
    itens = []
    for p in planos_avaliados(conn, hoje, so_ativos=True):
        av = p["avaliacao"]
        if av["situacao"] not in ("vencida", "proxima"):
            continue
        p["limite_texto"] = _limite_texto(av)
        itens.append(p)
    itens.sort(key=lambda p: (-_ORDEM_SITUACAO[p["avaliacao"]["situacao"]], p["avaliacao"]["principal"]["faltam"]))
    return itens
