"""Preço e cobrança: períodos (diária, semana, quinzena, mês), valor de um item, dias cobrados, cobrança das devoluções (inclusive o substituto de uma troca), preço
gravado no contrato e valores de uma renovação.
"""

import calendar
import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from fractions import Fraction
from functools import lru_cache

from app.dinheiro import arredondar, centavos, multiplicar, reais, somar
from app.utils.apresentacao import fmt_data, fmt_moeda


PERIODOS = ["diaria", "semana", "quinzena", "mes"]


def calcular_valor_item(equip: dict, quantidade: int, periodo: str) -> float:
    """Valor de `quantidade` unidades de um equipamento por um período fechado
    (diária/semana/quinzena/mês), usando o preço atual do catálogo — a mesma
    lógica usada para calcular uma locação nova na Calculadora. Usado tanto lá
    quanto para o valor de uma Remessa (que é tratada como uma mini-locação
    nova dentro do contrato, não como uma devolução)."""
    preco = equip.get(f"preco_{periodo}")
    if preco is None:
        return 0.0
    if equip["tipo_precificacao"] == "por_peca_dia":
        return multiplicar(preco, quantidade, PERIODO_DIAS[periodo])
    return multiplicar(preco, quantidade)


PERIODO_DIAS = {"diaria": 1, "semana": 7, "quinzena": 15, "mes": 30}

_PRECOS_DE_LOCACAO = ("preco_diaria", "preco_semana", "preco_quinzena", "preco_mes")


def _quatro_precos_em_zero(precos):
    """Os quatro preços de locação preenchidos e todos em 0 — a definição única de cortesia. Preço vazio (None) não é 0: é preço não cadastrado."""
    return all(precos.get(c) is not None and precos.get(c) == 0 for c in _PRECOS_DE_LOCACAO)


def equipamento_em_cortesia(equip):
    """O equipamento de locação com os quatro preços em 0 (decisão do dono em 12/10/2026): não é cobrado e só entra nos contratos para controlar a quantidade. Preço vazio
    (None) não é 0: é equipamento sem preço cadastrado. `equip` é uma linha do catálogo (equipamentos) ou um dicionário com as colunas dele."""
    try:
        if equip["tipo_negocio"] != "locacao":
            return False
        return _quatro_precos_em_zero({c: equip[c] for c in _PRECOS_DE_LOCACAO})
    except (KeyError, IndexError):           # linha sem as colunas do catálogo: não dá para dizer que é cortesia
        return False


def item_em_cortesia(precos_json):
    """O item de um contrato foi levado em cortesia: os quatro preços da foto gravada nele (`locacao_itens.precos_json`, ver snapshot_precos) estão em 0. Sem foto, ou foto que
    não se lê, não dá para dizer que é cortesia — e vale a data em que o item entrou, não o catálogo de hoje."""
    try:
        precos = json.loads(precos_json) if precos_json else None
    except ValueError:
        precos = None
    return isinstance(precos, dict) and _quatro_precos_em_zero(precos)


_NOME_PERIODO = {"diaria": ("diária", "diárias"), "semana": ("semana", "semanas"),
                 "quinzena": ("quinzena", "quinzenas"), "mes": ("mês", "meses")}


_CHAVES_PRECO = ("tipo_precificacao", "preco_diaria", "preco_semana", "preco_quinzena", "preco_mes")


# tipos de relatório que tiram equipamento do "em posse" do cliente, na ordem em que
# consomem as remessas/contrato original (a mais antiga primeiro). A assistência técnica NÃO está aqui: o equipamento
# fica com o cliente (o técnico conserta na obra) e o aluguel segue contando até a devolução (decisão do dono, 10/11/2026, COR-02)
_TIPOS_CONSUMO = ("devolucao_parcial", "devolucao_total", "troca_parcial", "troca_total")


# desses, os que geram cobrança automática (a troca não gera; a assistência técnica nem tira equipamento do cliente)
TIPOS_COBRADOS = ("devolucao_parcial", "devolucao_total")


@lru_cache(maxsize=65536)     # as mesmas datas se repetem muito (cada devolução volta aqui várias vezes) e o strptime é caro; o datetime não muda
def _para_datetime(texto):
    formato = "%Y-%m-%d %H:%M" if len(texto) > 10 else "%Y-%m-%d"
    return datetime.strptime(texto[:16], formato)


def dias_cobrados(data_inicio, data_fim):
    """Dias que contam na cobrança de uma devolução: a diferença entre a DATA da devolução e a
    DATA da entrega, sem olhar a hora (entregue dia 20, devolvido dia 21 = 1 dia, seja às 8h ou às
    23h; o dia seguinte só conta quando a data seguinte chega). Mínimo de 1 dia."""
    if not data_inicio or not data_fim:
        return 1
    dias = (_para_datetime(data_fim).date() - _para_datetime(data_inicio).date()).days
    return max(dias, 1)


def _add_meses(d, n, dia=None):
    """`d` mais `n` meses; ajusta para o último dia do mês quando ele for mais curto (ex.: 31/01 +
    1 mês = 28/02 ou 29/02, conforme o ano). `dia` troca o dia do mês de partida (a âncora de uma
    renovação, ver novo_termino_da_renovacao): com dia=31, 28/02 + 1 mês = 31/03."""
    indice = d.month - 1 + n
    ano, mes = d.year + indice // 12, indice % 12 + 1
    return date(ano, mes, min(dia or d.day, calendar.monthrange(ano, mes)[1]))


def _meses_e_sobra(data_inicio, data_fim):
    """Quantos meses de CALENDÁRIO cheios cabem entre as duas datas — mesmo dia do mês seguinte,
    ajustado nos meses mais curtos (ver _add_meses) — e quantos dias sobram depois do último mês
    cheio. Base de valor_por_dias para a faixa "mês", que ao contrário de semana/quinzena não é um
    número fixo de dias (28 a 31, dependendo do mês)."""
    inicio, fim = _para_datetime(data_inicio).date(), _para_datetime(data_fim).date()
    meses = max((fim.year - inicio.year) * 12 + fim.month - inicio.month, 0)
    if meses and _add_meses(inicio, meses) > fim:
        meses -= 1
    return meses, (fim - _add_meses(inicio, meses)).days


def valor_por_dias(precos, quantidade, dias, data_inicio=None, data_fim=None, retornar_periodo=False):
    """Cobrança de `quantidade` unidades que ficaram `dias` dias com o cliente. Retorna
    (valor, explicação em texto) — ou (valor, texto, periodo) com `retornar_periodo=True`, quando
    quem chama também precisa saber QUAL faixa venceu (ex.: mostrar na tela qual período foi usado).

    É sempre a opção de MENOR valor entre as faixas de preço (diária, semana, quinzena, mês):
    - até os dias da faixa, paga a faixa cheia (sem ratear pelos dias: 4 dias de um equipamento
      alugado por semana pagam 1 semana, não 4 diárias; 1 dia paga 1 diária, não a semana ÷ 7);
    - passando dos dias da faixa, paga as faixas cheias e cada dia que sobrar a preço da faixa
      ÷ dias dela (ex.: 9 dias = 1 semana + 2 dias a semana ÷ 7).
    Assim 20 dias de uma roçadeira pagam o mês (mais barato que quinzena + 5 dias a quinzena ÷ 15),
    e 11 dias de cavaletes pagam a quinzena cheia (mais barata que semana + 4 dias a semana ÷ 7).
    O período que o cliente contratou não entra na conta: vale o que ele realmente usou.

    A faixa "mês" é a única que não tem um número fixo de dias no calendário real (28 a 31) — por
    isso, quando `data_inicio`/`data_fim` são informadas, ela é contada pelo calendário (mesmo dia
    do mês seguinte — ver _meses_e_sobra), não por um bloco fixo de 30 dias: um contrato de 21/08 a
    21/09 (31 dias corridos, porque agosto tem 31 dias) paga exatamente 1 mês, nunca "1 mês + 1
    dia" só porque aquele mês em especial teve mais dias. Sem as datas, cai no bloco fixo de 30
    dias (compatível com quem só tem a contagem de dias, não as datas)."""
    resultado = _melhor_faixa(tuple(precos.items()), quantidade, max(int(dias), 1), _meses_e_sobra(data_inicio, data_fim) if (data_inicio and data_fim) else None)
    return resultado if retornar_periodo else resultado[:2]


@lru_cache(maxsize=65536, typed=True)     # a mesma máquina pelos mesmos dias volta a cada relatório e a cada tela, e a conta exata em frações é cara
def _melhor_faixa(precos, quantidade, dias, meses_calendario):
    """A conta de valor_por_dias: (valor, explicação, período). `precos` = os pares do dicionário de preços; `meses_calendario` = (meses, sobra) ou None."""
    precos, melhor = dict(precos), None
    for periodo, tamanho in PERIODO_DIAS.items():
        preco_faixa = calcular_valor_item(precos, quantidade, periodo)  # a faixa cheia, já com a quantidade
        if not preco_faixa:
            continue  # faixa sem preço cadastrado
        faixa = Fraction(repr(preco_faixa))  # frações exatas: a comparação entre faixas não sofre erro de decimal
        singular, plural = _NOME_PERIODO[periodo]
        if periodo == "mes" and meses_calendario is not None:
            inteiras, sobra = meses_calendario
            cabe_na_faixa = inteiras == 0
        else:
            inteiras, sobra = divmod(dias, tamanho)
            cabe_na_faixa = dias <= tamanho
        if cabe_na_faixa:
            valor, texto = faixa, f"1 {singular}"
        else:
            valor = inteiras * faixa + sobra * faixa / tamanho
            texto = f"{inteiras} {singular if inteiras == 1 else plural}"
            if sobra:
                texto += f" + {sobra} dia{'s' if sobra > 1 else ''} ({singular} ÷ {tamanho})"
        if melhor is None or valor <= melhor[0]:  # empate: fica a faixa maior
            melhor = (valor, texto, periodo)
    if melhor is None:
        # os quatro preços em 0 é cortesia de propósito (não falta preço): a explicação diz isso
        texto = "cortesia (equipamento sem cobrança)" if _quatro_precos_em_zero(precos) else "sem preço cadastrado"
        return 0.0, texto, None
    return arredondar(melhor[0]), melhor[1], melhor[2]


def snapshot_precos(equip):
    """Preços do catálogo (as 4 faixas + tipo de precificação) guardados no item ou na remessa,
    para a cobrança da devolução usar os preços da data, mesmo que o catálogo mude depois."""
    return json.dumps({c: equip.get(c) for c in _CHAVES_PRECO})


@lru_cache(maxsize=4096)
def _precos_da_foto(precos_json):       # o mesmo texto volta em milhares de itens; quem recebe só lê
    return json.loads(precos_json)


def _precos_gravados(precos_json, item, periodo_combinado=None, valor_combinado=None):
    """Preços gravados no item/remessa. Sem foto dos preços (registros antigos), usa o catálogo
    de hoje — mas mantendo o preço combinado da faixa contratada, que está gravado no item."""
    if precos_json:
        try:
            return _precos_da_foto(precos_json)
        except ValueError:
            pass
    precos = {c: item.get(c) for c in _CHAVES_PRECO}
    if periodo_combinado in PERIODO_DIAS and valor_combinado is not None:
        precos[f"preco_{periodo_combinado}"] = valor_combinado
    return precos


def _lotes_do_substituto(substituto, item_original, consumidos, data_da_troca, precos_do_substituto):
    """Lotes (desde quando e a que preço cada unidade é cobrada) do item que ENTROU NO LUGAR de outro numa Troca:

    - o MESMO equipamento do item que saiu não gera cobrança à parte: ele continua a do item original, com o
      mesmo preço e o mesmo início das unidades que saíram (`consumidos`: os lotes que a troca tirou do item
      original, já na ordem em que a devolução os consome) — trocar uma roçadeira por outra igual não muda o que
      o cliente paga nem faz a contagem de dias recomeçar;
    - um equipamento DIFERENTE é um item novo acrescentado ao contrato: pelos preços dele e contado a partir do
      dia da troca (a entrega do substituto, como numa remessa). E, como a troca em si não cobra nada, os dias em
      que a peça que saiu ficou com o cliente (do início dela até o dia da troca, pelos preços dela) são cobrados
      também: voltam em `saidas`, para somar na primeira cobrança do substituto.

    `consumidos` é uma lista de {"q", "lote"} e vai sendo consumida (vários substitutos da mesma troca dividem o
    que o item original perdeu). Cada lote volta com uma "nota" que a explicação da cobrança mostra.
    Retorna (lotes, saidas); `saidas` é uma lista de {"valor", "texto", "item_id", "remessa_relatorio_id"}."""
    quantidade = substituto["quantidade"] or 0
    mesmo_equipamento = (substituto["equipamento_id"] is not None
                         and substituto["equipamento_id"] == item_original.get("equipamento_id"))
    lotes, saidas = [], []
    if mesmo_equipamento:
        for c in consumidos:
            if quantidade <= 0:
                break
            q = min(quantidade, c["q"])
            if q <= 0:
                continue
            c["q"] -= q
            quantidade -= q
            lotes.append({
                "origem": "troca", "restante": q, "inicio": c["lote"]["inicio"], "precos": c["lote"]["precos"],
                "nota": f"troca sem custo extra: vale o item original, contado desde {fmt_data(c['lote']['inicio'])}",
            })
    if quantidade > 0:
        # equipamento diferente (ou o que sobrou sem item original para continuar): item novo, a partir da troca
        lotes.append({
            "origem": "troca", "restante": quantidade, "inicio": data_da_troca, "precos": precos_do_substituto,
            "nota": f"item novo da troca de {fmt_data(data_da_troca)}, contado desde esse dia",
        })
    if not mesmo_equipamento:
        falta = substituto["quantidade"] or 0
        for c in consumidos:
            if falta <= 0:
                break
            q = min(falta, c["q"])
            if q <= 0:
                continue
            c["q"] -= q
            falta -= q
            lote = c["lote"]
            dias = dias_cobrados(lote["inicio"], data_da_troca)
            valor, texto = valor_por_dias(lote["precos"], q, dias, lote["inicio"], data_da_troca)
            saidas.append({
                "valor": valor, "item_id": item_original["id"],
                "remessa_relatorio_id": lote.get("relatorio_id") if lote["origem"] == "remessa" else None,
                "texto": (f"{q} un. que saiu na troca de {fmt_data(data_da_troca)}: {dias} dia{'s' if dias > 1 else ''} → {texto} "
                          f"(contados desde {fmt_data(lote['inicio'])})"),
            })
    return lotes, saidas


MINIMO_PARA_O_LOTE = 200       # abaixo disso, perguntar contrato a contrato sai mais barato que ler o histórico inteiro


@contextmanager
def contratos_em_lote(conn, quantos, com_o_contrato=False):
    """Dentro do bloco, as linhas de que a cobrança e o saldo de cada contrato precisam (linhas_do_contrato) são lidas UMA vez para todos os contratos, e não uma vez por contrato: a conta
    é a mesma, só as consultas é que não se repetem. Para quem vai percorrer muitos (`quantos`) SEM gravar itens nem relatórios no meio;
    `com_o_contrato=True` guarda também a linha do contrato em si (quem não grava nada nela)."""
    memoria = getattr(conn, "memoria", None)
    if memoria is None or quantos < MINIMO_PARA_O_LOTE or "lote" in memoria:
        yield
        return
    memoria["lote"] = {"com_o_contrato": com_o_contrato}
    try:
        yield
    finally:
        del memoria["lote"]


def linhas_do_contrato(conn, nome, sql, coluna, locacao_id, antes=()):
    """As linhas de UM contrato: `sql` com `{onde}` no lugar do filtro pela `coluna` do contrato (e com locacao_id entre as colunas). Num contratos_em_lote elas saem da leitura única,
    guardada com o `nome` (None = nunca, para a consulta que ignora um relatório). `antes` = os valores dos "?" que vêm antes do contrato."""
    lote = getattr(conn, "memoria", {}).get("lote") if nome else None
    if lote is None:
        return conn.execute(sql.replace("{onde}", f"{coluna} = ?"), (*antes, locacao_id)).fetchall()
    if nome not in lote:
        por_contrato = lote[nome] = {}
        for linha in conn.execute(sql.replace("{onde}", "1 = 1"), antes).fetchall():
            por_contrato.setdefault(linha["locacao_id"], []).append(linha)
    return lote[nome].get(locacao_id, [])


def _carregar_itens(conn, locacao_id):
    """Os itens do contrato (com os preços do catálogo, para os registros antigos sem foto dos preços) e os preços gravados em cada um.
    Devolve (itens por id, preços originais por id)."""
    itens = {
        r["id"]: dict(r)
        for r in linhas_do_contrato(
            conn, "itens",
            """SELECT li.locacao_id, li.id, li.equipamento_id, li.quantidade, li.periodo, li.valor_unitario, li.precos_json,
                      e.tipo_precificacao, e.preco_diaria, e.preco_semana, e.preco_quinzena, e.preco_mes
               FROM locacao_itens li LEFT JOIN equipamentos e ON e.id = li.equipamento_id
               WHERE {onde} ORDER BY li.id""", "li.locacao_id", locacao_id)
    }
    precos_originais = {
        iid: _precos_gravados(item["precos_json"], item, item["periodo"], item["valor_unitario"])
        for iid, item in itens.items()
    }
    return itens, precos_originais


def _eventos_do_contrato(conn, locacao_id, extra, excluir_relatorio_id):
    """As movimentações dos relatórios do contrato (e as do relatório simulado em `extra`, se houver) na ordem em que aconteceram:
    na mesma hora, a entrega (remessa) vem antes da devolução."""
    eventos = [
        dict(r, chave=r["mov_id"])
        for r in linhas_do_contrato(
            conn, "eventos" if excluir_relatorio_id is None else None,
            """SELECT r.locacao_id, rm.id AS mov_id, rm.locacao_item_id AS item_id, rm.quantidade, rm.periodo, rm.precos_json,
                      r.id AS relatorio_id, r.tipo, r.data_hora_devolucao AS data_hora
               FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id = rm.relatorio_id
               WHERE r.id IS NOT ? AND {onde}""", "r.locacao_id", locacao_id, (excluir_relatorio_id,))
    ]
    for i, mov in enumerate(extra["movimentos"] if extra else []):
        eventos.append({
            "mov_id": None, "item_id": mov["item_id"], "quantidade": mov["quantidade"], "periodo": mov.get("periodo"),
            "precos_json": mov.get("precos_json"), "relatorio_id": None, "tipo": extra["tipo"],
            "data_hora": extra["data_hora"], "chave": ("extra", i),
        })
    eventos.sort(key=lambda e: (e["data_hora"] or "", 0 if e["tipo"] == "remessa" else 1,
                                e["relatorio_id"] if e["relatorio_id"] is not None else 10**12, e["mov_id"] or 0))
    return eventos


def _substitutos_da_troca(conn, locacao_id):
    """Os itens criados por uma Troca: (relatório da troca, item que saiu) -> os itens que entraram no lugar."""
    substitutos = {}
    for s in linhas_do_contrato(
        conn, "substitutos",
        """SELECT locacao_id, id, equipamento_id, quantidade, troca_relatorio_id, troca_item_original_id FROM locacao_itens
           WHERE {onde} AND troca_relatorio_id IS NOT NULL AND troca_item_original_id IS NOT NULL ORDER BY id""", "locacao_id", locacao_id):
        substitutos.setdefault((s["troca_relatorio_id"], s["troca_item_original_id"]), []).append(dict(s))
    return substitutos


def _chave_que_leva_os_extras(itens, eventos):
    """QUAL movimentação leva frete, acréscimo e desconto: a do 1º item do contrato na primeira devolução cobrada que o traz (mesmo Parcial,
    mesmo sobrando outro equipamento); se esse item nunca sair por devolução, o relatório que FECHA o contrato (Total, ou o que deixa nada
    mais com o cliente, ou a última devolução cobrada). Devolve a chave da movimentação (ou None, se nenhuma devolução é cobrada)."""
    saldo_por_item = {iid: item["quantidade"] or 0 for iid, item in itens.items()}
    fecha_em, relatorios_cobrados = {}, []
    for ev in eventos:
        if ev["item_id"] not in saldo_por_item:
            continue
        if ev["tipo"] == "remessa":
            saldo_por_item[ev["item_id"]] += ev["quantidade"]
        elif ev["tipo"] in _TIPOS_CONSUMO:
            saldo_por_item[ev["item_id"]] -= ev["quantidade"]
            if ev["tipo"] in TIPOS_COBRADOS:
                if not relatorios_cobrados or relatorios_cobrados[-1][0] != ev["relatorio_id"]:
                    relatorios_cobrados.append((ev["relatorio_id"], []))
                relatorios_cobrados[-1][1].append(ev)
        else:
            continue
        fecha_em[ev["relatorio_id"]] = all(v <= 0 for v in saldo_por_item.values())
    contrato_zerado = all(v <= 0 for v in saldo_por_item.values())
    primeiro_item = min(itens) if itens else None
    for posicao, (relatorio, movs) in enumerate(relatorios_cobrados):
        do_primeiro_item = next((m for m in movs if m["item_id"] == primeiro_item), None)
        fecha_o_contrato = (
            movs[0]["tipo"] == "devolucao_total" or fecha_em.get(relatorio)
            or (contrato_zerado and posicao == len(relatorios_cobrados) - 1)
        )
        if do_primeiro_item is not None or fecha_o_contrato:
            return (do_primeiro_item or movs[0])["chave"]
    return None


def _somar_na_remessa(remessa_por_relatorio, remessa_por_item, relatorio_id, item_id, valor):
    """Soma `valor` no que já foi cobrado da remessa (por relatório da remessa e por item)."""
    remessa_por_relatorio[relatorio_id] = somar([remessa_por_relatorio.get(relatorio_id, 0), valor])
    remessa_por_item[item_id] = somar([remessa_por_item.get(item_id, 0), valor])


def _tirar_dos_lotes(fila, ev, cobrado, remessa_por_relatorio, remessa_por_item):
    """Tira da fila de lotes do item o que o relatório devolveu (o lote mais antigo primeiro) e, se a devolução é cobrada, cobra cada parte
    pelos dias em que ficou com o cliente. Devolve (faltando, total, partes da explicação, última faixa aplicada, lotes consumidos):
    `faltando` é o que não achou lote (data fora de ordem); `consumidos`, os lotes que o relatório tirou (a troca passa o preço e o início deles ao substituto)."""
    faltando, total, partes, periodo_aplicado = ev["quantidade"], 0.0, [], None
    consumidos = []
    for lote in fila:
        if faltando <= 0:
            break
        if lote["restante"] <= 0:
            continue
        q = min(faltando, lote["restante"])
        lote["restante"] -= q
        faltando -= q
        consumidos.append({"q": q, "lote": lote})
        if not cobrado:
            continue
        dias = dias_cobrados(lote["inicio"], ev["data_hora"])
        valor, texto, periodo_aplicado = valor_por_dias(lote["precos"], q, dias, lote["inicio"], ev["data_hora"], retornar_periodo=True)
        nota = f" ({lote['nota']})" if lote.get("nota") else ""
        partes.append(f"{q} un.: {dias} dia{'s' if dias > 1 else ''} → {texto}{nota}")
        total = somar([total, valor])
        if lote["origem"] == "remessa":
            _somar_na_remessa(remessa_por_relatorio, remessa_por_item, lote["relatorio_id"], ev["item_id"], valor)
    return faltando, total, partes, periodo_aplicado, consumidos


def _passar_aos_substitutos(ev, item, consumidos, substitutos, precos_originais, filas, pendentes_da_saida):
    """Uma troca tirou `consumidos` do item: os itens que entraram no lugar ganham os lotes deles (ver _lotes_do_substituto) e, se for outro
    equipamento, ficam devendo os dias da peça que saiu (`pendentes_da_saida`, cobrados na primeira cobrança do substituto). Se a peça que saiu já
    era substituta e ainda devia os dias da que ela substituiu, essa dívida segue com o primeiro que entrou, quando não sobra nenhuma dela com o cliente."""
    entraram = [s for s in substitutos.get((ev["relatorio_id"], ev["item_id"]), []) if s["id"] in filas]
    if entraram and ev["item_id"] in pendentes_da_saida and not any(l["restante"] > 0 for l in filas[ev["item_id"]]):
        pendentes_da_saida.setdefault(entraram[0]["id"], []).extend(pendentes_da_saida.pop(ev["item_id"]))
    for s in entraram:
        novos, saidas = _lotes_do_substituto(s, item, consumidos, ev["data_hora"], precos_originais[s["id"]])
        if saidas:
            pendentes_da_saida.setdefault(s["id"], []).extend(saidas)
        # (uma remessa do próprio substituto, se já entrou na fila, continua lá)
        filas[s["id"]] = novos + [l for l in filas[s["id"]] if l["origem"] == "remessa"]


def _cobrar_o_que_faltou(ev, faltando, inicio_contrato, precos_do_item, total, partes):
    """Datas fora de ordem (devolução com data anterior à entrega): não perde a cobrança, trata o que sobrou pela regra do contrato original.
    Acrescenta a explicação em `partes`. Devolve (novo total, faixa aplicada)."""
    dias = dias_cobrados(inicio_contrato, ev["data_hora"])
    valor, texto, periodo_aplicado = valor_por_dias(precos_do_item, faltando, dias, inicio_contrato, ev["data_hora"], retornar_periodo=True)
    partes.append(f"{faltando} un.: {dias} dia{'s' if dias > 1 else ''} → {texto}")
    return somar([total, valor]), periodo_aplicado


def _cobrar_a_saida_da_troca(pendentes, total, partes, remessa_por_relatorio, remessa_por_item):
    """Troca por OUTRO equipamento: os dias da peça que saiu entram na primeira cobrança do substituto (uma vez só). Devolve o novo total."""
    for p in pendentes:
        total = somar([total, p["valor"]])
        partes.append(p["texto"])
        if p["remessa_relatorio_id"] is not None:
            _somar_na_remessa(remessa_por_relatorio, remessa_por_item, p["remessa_relatorio_id"], p["item_id"], p["valor"])
    return total


def _repartir_o_desconto_que_nao_coube(por_movimento, explicacoes, extras_aplicados, ordem_cobrada, chave_portadora, extras_basicos):
    """O desconto do contrato fica LIMITADO ao que o contrato cobra (COR-12 da revisão geral de 10/11/2026, decisão do dono): nenhuma devolução cobra menos que zero. Quando a devolução que
    leva o frete, o acréscimo, o desconto e os acessórios cobra menos que o desconto (o 1º item é cortesia, ou é barato e voltou cedo), o valor dela fica em zero e o que do desconto não
    coube é abatido nas outras devoluções cobradas, primeiro nas seguintes e depois nas anteriores, até acabar o desconto ou acabar o que elas cobram. Assim o cliente tem o desconto
    combinado inteiro sempre que o contrato cobra o bastante. Muda `por_movimento`, `explicacoes` e `extras_aplicados` (o da devolução que leva os extras passa a ser o que ela de fato
    levou). Devolve ({movimentação: desconto abatido nela}, desconto que não achou onde ser abatido ainda)."""
    repassado = {}
    valor_da_portadora = por_movimento.get(chave_portadora)
    if chave_portadora is None or valor_da_portadora is None or centavos(valor_da_portadora) >= 0:
        return repassado, 0.0
    falta = -centavos(valor_da_portadora)
    por_movimento[chave_portadora] = 0.0
    extras_aplicados[chave_portadora] = reais(centavos(extras_aplicados[chave_portadora]) + falta)
    antes = f"frete/acréscimo/desconto do contrato: {fmt_moeda(extras_basicos)}"
    depois = f"frete/acréscimo/desconto do contrato: {fmt_moeda(reais(centavos(extras_basicos) + falta))} (o desconto foi limitado ao que esta devolução cobra)"
    explicacoes[chave_portadora] = explicacoes[chave_portadora].replace(antes, depois)
    posicao = ordem_cobrada.index(chave_portadora)
    for chave in ordem_cobrada[posicao + 1:] + ordem_cobrada[:posicao]:
        valor = centavos(por_movimento[chave])
        abate = min(falta, valor) if valor > 0 else 0
        if abate <= 0:
            continue
        por_movimento[chave] = reais(valor - abate)
        repassado[chave] = reais(abate)
        frase = f"desconto do contrato abatido aqui: {fmt_moeda(reais(abate))} (não coube na devolução que o leva)"
        explicacoes[chave] = "; ".join(x for x in (explicacoes[chave], frase) if x)
        falta -= abate
        if falta <= 0:
            break
    return repassado, reais(falta)


def _cobranca_do_nao_devolvido(contrato, filas, pendentes_da_saida, chave_portadora, extras_basicos, acessorios, extras_do_contrato, sobra_do_desconto=0.0):
    """O que o equipamento que NÃO voltou custa, no contrato marcado como "Não devolvido" (encerrado à mão com equipamento ainda com o cliente): cada lote que sobrou na fila é
    cobrado pelos dias do início dele até o dia da marcação (`data_devolucao_real`), pela opção mais barata de faixas (valor_por_dias) — como se tivesse voltado nesse dia —
    e, quando nenhuma devolução cobrada levou o frete, o acréscimo, o desconto e os acessórios do contrato (chave_portadora é None), eles entram aqui, uma vez só, com o desconto limitado ao
    que o equipamento que ficou custa; e o desconto que não coube na devolução que o levou (`sobra_do_desconto`) abate o que ficou, até acabar um dos dois. Os dias
    de uma peça que saiu numa troca por outro equipamento e ainda não foram cobrados (pendentes_da_saida) entram junto, no item que trocou. Não mexe em `valor_total`: quem
    mostra o valor de um contrato encerrado é o realizado (ver valor_realizado_do_contrato).
    Retorna {"total", "por_item": {item_id: {"valor", "quantidade", "explicacao"}}, "extras", "basicos", "acessorios", "data"}; tudo zerado quando o contrato não é desse tipo."""
    vazio = {"total": 0.0, "por_item": {}, "extras": 0.0, "basicos": 0.0, "acessorios": 0.0, "data": None}
    if not contrato or contrato["origem"] != "sistema" or contrato["status_operacional"] != "encerrado" or contrato["encerramento_automatico"]:
        return vazio
    data = contrato["data_devolucao_real"]
    if not data:
        return vazio
    por_item = {}
    for item_id, fila in filas.items():
        partes, valor_item, quantidade = [], 0.0, 0
        for lote in fila:
            if lote["restante"] <= 0:
                continue
            dias = dias_cobrados(lote["inicio"], data)
            valor, texto = valor_por_dias(lote["precos"], lote["restante"], dias, lote["inicio"], data)
            nota = f" ({lote['nota']})" if lote.get("nota") else ""
            partes.append(f"{lote['restante']} un.: {dias} dia{'s' if dias > 1 else ''} → {texto}{nota}")
            valor_item = somar([valor_item, valor])
            quantidade += lote["restante"]
        if not quantidade:
            continue
        for saida in pendentes_da_saida.get(item_id, []):
            valor_item = somar([valor_item, saida["valor"]])
            partes.append(saida["texto"])
        por_item[item_id] = {"valor": valor_item, "quantidade": quantidade, "explicacao": "; ".join(partes)}
    if not por_item:
        return vazio
    leva_os_extras = chave_portadora is None
    valores = somar(v["valor"] for v in por_item.values())
    extras = extras_do_contrato if leva_os_extras else 0.0
    if leva_os_extras and centavos(extras) < 0 and centavos(valores) + centavos(extras) < 0:
        extras = reais(-centavos(valores))                    # o desconto fica limitado ao que o equipamento que ficou custa
    elif not leva_os_extras and centavos(sobra_do_desconto) > 0:
        extras = -reais(min(centavos(sobra_do_desconto), centavos(valores)))      # o que sobrou do desconto na devolução que o levou abate o que ficou
    total = somar([valores, extras])
    basicos = reais(centavos(extras) - centavos(acessorios or 0)) if leva_os_extras else extras
    return {"total": total, "por_item": por_item, "extras": extras, "data": data,
            "basicos": basicos, "acessorios": (acessorios or 0.0) if leva_os_extras else 0.0}


def calcular_valores_devolucoes(conn, locacao_id, extra=None, excluir_relatorio_id=None):
    """Cobrança de cada devolução do contrato — sempre recalculada na hora a partir dos
    relatórios, nunca dependendo da ordem em que foram lançados. Regras:

    - a remessa só registra a ENTREGA: não cobra nada quando é lançada;
    - o que o cliente devolve sai primeiro do que foi contratado originalmente e depois das
      remessas, da mais antiga para a mais nova (PEPS);
    - cada parte devolvida é cobrada pelos dias em que ficou com o cliente (desde o início do
      contrato, ou desde a entrega da remessa), pela opção de menor valor entre as faixas de preço
      — ver valor_por_dias — usando os preços gravados no item ou na remessa;
    - frete, acréscimo, desconto e acessórios do contrato (que não são preço de nenhum item, então nenhuma
      devolução os cobraria sozinha) entram inteiros, UMA vez só, atrelados ao 1º item do contrato —
      é assim que a tela do contrato os mostra: saem junto com a primeira devolução cobrada (Total ou
      Parcial) que traz esse item, mesmo que ainda sobre outro equipamento com o cliente. Devolver só
      um item de trás não os leva. Se o 1º item sair do cliente de outro jeito (troca, assistência),
      saem no relatório que FECHA o contrato: a Devolução total, ou o que deixa nada mais com o cliente
      (ou, se o contrato só zerar por troca/assistência, a última devolução cobrada). Assim a linha de
      cada item devolvido bate com a do "Valor contratado" e o valor realizado fecha com o contrato;
    - o item que ENTRA NO LUGAR de outro numa troca (ver _lotes_do_substituto): o mesmo equipamento continua a
      cobrança do item original (mesmo preço, mesmo início: sem custo extra); um equipamento diferente é cobrado
      pelos preços dele a partir do dia da troca, MAIS os dias em que a peça que saiu ficou com o cliente (do início
      dela até a troca, pelos preços dela), somados na primeira cobrança do substituto (se o substituto também for trocado, passam
      para o que entrou no lugar dele). A explicação da cobrança diz qual dia foi usado. Item de troca de antes desta regra (sem a ligação com o relatório da troca) segue como era:
      desde o início do contrato.

    `extra` simula um relatório ainda não gravado ({"tipo", "data_hora", "movimentos": [{item_id,
    quantidade, periodo}]}) e `excluir_relatorio_id` ignora um relatório existente (edição).

    Retorna {"por_movimento": {id_da_movimentacao ou ("extra", i): valor ou None} — já com frete,
    acréscimo e desconto somados na movimentação que os carrega,
    "extras_aplicados": {mesma chave: frete + acréscimo − desconto + acessórios que esse valor inclui} — só existe
    para a movimentação que os carrega (a do 1º item do contrato, ver acima), para quem precisa separar o
    valor do equipamento dos extras do contrato sem refazer a regra. O desconto é limitado ao que a movimentação cobra (nenhuma cobra menos que zero): o que não coube
    sai daqui e entra em "desconto_repassado",
    "desconto_repassado": {chave de outra movimentação: desconto do contrato abatido nela} — o que não coube na que leva os extras (ver _repartir_o_desconto_que_nao_coube),
    "desconto_sem_onde_abater": o desconto que não coube em nenhuma devolução cobrada (abate o equipamento que não voltou, se o contrato for marcado assim; senão fica sem valer),
    "saida_da_troca": {mesma chave: quanto desse valor são os dias da peça que SAIU numa troca por outro equipamento (a cobrança dela soma na primeira cobrança do substituto)} — só
    para a movimentação que a carrega; serve para separar o valor do equipamento que está na linha do relatório do custo da peça que ele substituiu,
    "lotes_em_campo": {id_do_item: [{"restante", "inicio"}]} — as unidades que ainda estão com o cliente, cada lote com o dia em que saiu (a data do contrato, da remessa ou da troca),
    "explicacoes": {mesma chave: como o valor foi calculado},
    "remessa_por_relatorio": {id_da_remessa: cobrado até agora},
    "remessa_por_item": {id_do_item: cobrado até agora},
    "original_restante": {id_do_item: quantos do contrato original ainda estão com o cliente},
    "precos_originais": {id_do_item: preços gravados},
    "nao_devolvido": {"total", "por_item", "extras", "basicos", "acessorios", "data"} — o que o equipamento que NÃO voltou custa, quando o contrato foi marcado como "Não devolvido"
    (cobrado pelos dias até a marcação, mais o frete, acréscimo, desconto e acessórios se nenhuma devolução cobrada os levou); zerado nos demais contratos}."""
    com_o_contrato = getattr(conn, "memoria", {}).get("lote", {}).get("com_o_contrato")
    contrato = next(iter(linhas_do_contrato(
        conn, "contrato" if com_o_contrato else None,
        """SELECT id AS locacao_id, data_hora_inicio, frete, desconto, acrescimo, acessorios, origem, status_operacional, encerramento_automatico, data_devolucao_real
           FROM locacoes WHERE {onde}""", "id", locacao_id)), None)
    inicio_contrato = contrato["data_hora_inicio"] if contrato else None
    # frete + acréscimo − desconto + acessórios (preço único, ficam com o cliente): entram uma única vez, numa única movimentação (nunca por
    # item, e nunca duas vezes) — qual, ver _chave_que_leva_os_extras
    extras_basicos = reais(centavos(contrato["frete"] or 0) + centavos(contrato["acrescimo"] or 0) - centavos(contrato["desconto"] or 0)) if contrato else 0.0
    acessorios = (contrato["acessorios"] or 0) if contrato else 0.0
    extras_do_contrato = reais(centavos(extras_basicos) + centavos(acessorios))
    itens, precos_originais = _carregar_itens(conn, locacao_id)
    eventos = _eventos_do_contrato(conn, locacao_id, extra, excluir_relatorio_id)
    filas = {
        item_id: [{"origem": "original", "restante": item["quantidade"] or 0, "inicio": inicio_contrato,
                   "precos": precos_originais[item_id]}]
        for item_id, item in itens.items()
    }
    por_movimento, explicacoes, periodos_aplicados, remessa_por_relatorio, remessa_por_item = {}, {}, {}, {}, {}
    extras_aplicados, saida_da_troca, ordem_cobrada = {}, {}, []
    substitutos = _substitutos_da_troca(conn, locacao_id)
    pendentes_da_saida = {}   # substituto -> cobrança dos dias da peça que saiu, à espera da primeira cobrança dele
    chave_portadora = _chave_que_leva_os_extras(itens, eventos)
    for ev in eventos:
        item = itens.get(ev["item_id"])
        if item is None:
            continue
        if ev["tipo"] == "remessa":
            filas[ev["item_id"]].append({
                "origem": "remessa", "restante": ev["quantidade"], "inicio": ev["data_hora"],
                "relatorio_id": ev["relatorio_id"], "precos": _precos_gravados(ev["precos_json"], item),
            })
            por_movimento[ev["chave"]] = None  # entrega: sem cobrança
            continue
        if ev["tipo"] not in _TIPOS_CONSUMO:
            continue
        cobrado = ev["tipo"] in TIPOS_COBRADOS
        faltando, total, partes, periodo_aplicado, consumidos = _tirar_dos_lotes(
            filas[ev["item_id"]], ev, cobrado, remessa_por_relatorio, remessa_por_item)
        if ev["tipo"] in ("troca_parcial", "troca_total") and ev["relatorio_id"] is not None:
            _passar_aos_substitutos(ev, item, consumidos, substitutos, precos_originais, filas, pendentes_da_saida)
        if cobrado and faltando > 0:
            total, periodo_aplicado = _cobrar_o_que_faltou(ev, faltando, inicio_contrato, precos_originais[ev["item_id"]], total, partes)
        if cobrado and ev["item_id"] in pendentes_da_saida:
            pendentes = pendentes_da_saida.pop(ev["item_id"])
            saida_da_troca[ev["chave"]] = somar(p["valor"] for p in pendentes)
            total = _cobrar_a_saida_da_troca(pendentes, total, partes, remessa_por_relatorio, remessa_por_item)
        if cobrado and ev["chave"] == chave_portadora:
            extras_aplicados[ev["chave"]] = extras_do_contrato
            if centavos(extras_do_contrato) != 0:
                total = somar([total, extras_do_contrato])
                if centavos(extras_basicos) != 0:
                    partes.append(f"frete/acréscimo/desconto do contrato: {fmt_moeda(extras_basicos)}")
                if centavos(acessorios) != 0:
                    partes.append(f"acessórios do contrato: {fmt_moeda(acessorios)}")
        if cobrado:
            por_movimento[ev["chave"]] = arredondar(total)
            ordem_cobrada.append(ev["chave"])
            explicacoes[ev["chave"]] = "; ".join(partes)
            # quando o item vem de mais de um lote (ex.: original + remessa) com faixas diferentes,
            # fica a última faixa aplicada — só para exibição na tela; a cobrança em si soma todas certinho
            periodos_aplicados[ev["chave"]] = periodo_aplicado
    # o desconto não pode levar nenhuma devolução abaixo de zero: o que não coube na que o leva abate as outras (ver _repartir_o_desconto_que_nao_coube)
    desconto_repassado, desconto_sem_onde_abater = _repartir_o_desconto_que_nao_coube(por_movimento, explicacoes, extras_aplicados, ordem_cobrada, chave_portadora, extras_basicos)
    return {"por_movimento": por_movimento, "explicacoes": explicacoes, "periodos_aplicados": periodos_aplicados,
            "extras_aplicados": extras_aplicados, "saida_da_troca": saida_da_troca,
            "desconto_repassado": desconto_repassado, "desconto_sem_onde_abater": desconto_sem_onde_abater,
            "lotes_em_campo": {iid: [{"restante": l["restante"], "inicio": l["inicio"]} for l in fila if l["restante"] > 0] for iid, fila in filas.items()},
            "remessa_por_relatorio": remessa_por_relatorio, "remessa_por_item": remessa_por_item,
            # o equipamento que não voltou, no contrato marcado como "Não devolvido": cobrado pelos dias até a marcação (ver _cobranca_do_nao_devolvido)
            "nao_devolvido": _cobranca_do_nao_devolvido(contrato, filas, pendentes_da_saida, chave_portadora, extras_basicos, acessorios, extras_do_contrato, desconto_sem_onde_abater),
            # o que do contrato ORIGINAL ainda está com o cliente (a devolução sai primeiro dele)
            "original_restante": {iid: sum(l["restante"] for l in fila if l["origem"] != "remessa") for iid, fila in filas.items()},
            "precos_originais": precos_originais}


def movimentacao_que_leva_os_extras(conn, locacao_id):
    """O id da movimentação que leva o frete, o acréscimo, o desconto e os acessórios do contrato — a MESMA escolha de calcular_valores_devolucoes (que é quem decide), sem refazer
    a cobrança de cada devolução. Serve a quem só precisa separar os extras do valor das máquinas (o faturamento por equipamento). None se nenhuma devolução é cobrada."""
    itens, _ = _carregar_itens(conn, locacao_id)
    return _chave_que_leva_os_extras(itens, _eventos_do_contrato(conn, locacao_id, None, None))


def contar_devolucoes_cobradas(conn, locacao_id):
    """Quantas devoluções (parcial ou total) o contrato já tem lançadas: são elas que geram cobrança, e o valor de cada uma depende do início e das anteriores."""
    return conn.execute(
        f"SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=? AND tipo IN ({','.join('?' * len(TIPOS_COBRADOS))})",
        (locacao_id, *TIPOS_COBRADOS),
    ).fetchone()[0]


def recalcular_valores_devolucoes(conn, locacao_id):
    """Regrava relatorio_movimentacoes.valor_calculado das devoluções (e zera o das remessas,
    que não cobram na entrega) a partir de calcular_valores_devolucoes. Chamado sempre que um
    relatório do contrato é criado, editado ou excluído, ou o contrato em si é editado — a
    cobrança de uma devolução depende das anteriores, então não dá para calcular só a nova."""
    resultado = calcular_valores_devolucoes(conn, locacao_id)
    for mov_id, valor in resultado["por_movimento"].items():
        conn.execute("UPDATE relatorio_movimentacoes SET valor_calculado=? WHERE id=?", (valor, mov_id))


def valor_relatorio(relatorio, movimentacoes):
    """Valor final de um relatório: o valor calculado automaticamente para cada
    movimentação (soma de relatorio_movimentacoes.valor_calculado — None para
    tipos que não geram cobrança automática, como troca e assistência técnica),
    a menos que o usuário tenha sobrescrito manualmente (valor_manual). A remessa
    nunca tem valor: só registra a entrega, a cobrança nasce na devolução."""
    if "tipo" in relatorio.keys() and relatorio["tipo"] == "remessa":
        return 0
    if relatorio["valor_manual"] is not None:
        return relatorio["valor_manual"]
    return somar((m["valor_calculado"] or 0) for m in movimentacoes)


def valor_do_contrato_com(conn, locacao_id, valor_original, sem_renovacao_id=None):
    """O valor que o contrato passa a ter com `valor_original` (o que foi assinado na Calculadora): esse valor, mais o que as
    remessas já cobraram e mais cada renovação, menos a `sem_renovacao_id`, se for pedido (para saber como o contrato ficaria
    sem ela). É a conta de recalcular_valor_total_contrato, separada para dar para conferir ANTES de gravar."""
    total_remessas = somar(calcular_valores_devolucoes(conn, locacao_id)["remessa_por_relatorio"].values())
    total_renovacoes = somar(r["valor"] for r in conn.execute(
        "SELECT valor FROM locacao_renovacoes WHERE locacao_id=? AND id IS NOT ?", (locacao_id, sem_renovacao_id)).fetchall())
    return somar([valor_original, total_remessas, total_renovacoes])


def novo_termino_da_renovacao(termino, periodo, vezes, ancora_dia=None):
    """O término de um contrato depois de renovar `vezes` períodos: 'AAAA-MM-DD HH:MM' (a hora do término fica). Diária, semana e quinzena somam 1, 7 e 15 dias; o MÊS é
    de calendário, o mesmo que a cobrança na devolução usa (_meses_e_sobra): 15/02 + 1 mês = 15/03, e 31/01 + 1 mês = 28/02, o último dia do mês quando ele é mais curto.
    `ancora_dia` é o dia do mês a que as renovações seguidas de mês voltam quando o mês tem esse dia (ver dia_de_ancora_da_renovacao): com âncora 31, 28/02 + 1 mês = 31/03, e o
    dia não escorrega depois de um mês curto. Vale para a conta de várias vezes de uma vez também: 31/01 + 3 meses = 30/04. Mesma conta da prévia em contrato-renovacao.js."""
    inicio = datetime.strptime(termino[:16], "%Y-%m-%d %H:%M")
    if periodo == "mes":
        novo = datetime.combine(_add_meses(inicio.date(), vezes, ancora_dia), inicio.time())
    else:
        novo = inicio + timedelta(days=PERIODO_DIAS[periodo] * vezes)
    return novo.strftime("%Y-%m-%d %H:%M")


def dia_de_ancora_da_renovacao(conn, locacao_id, termino_atual):
    """O dia do mês do término ORIGINAL, quando o término de agora veio de renovações de MÊS seguidas (cada uma começando onde a anterior terminou, até o término de agora): é o dia
    a que a próxima renovação de mês volta (31/01 -> 28/02 -> 31/03). Sem renovação de mês encadeada até o término de agora (nenhuma renovação, uma renovação de outro período no
    meio, ou o término mudado à mão em "Editar"), não há âncora: None, e vale o dia do próprio término."""
    ancora, esperado = None, termino_atual
    for r in conn.execute("SELECT periodo, data_anterior, data_nova FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC", (locacao_id,)).fetchall():
        if r["periodo"] != "mes" or not r["data_anterior"] or r["data_nova"] != esperado:
            break
        ancora, esperado = int(r["data_anterior"][8:10]), r["data_anterior"]
    return ancora


def _itens_da_renovacao(conn, locacao_id):
    """O que uma renovação cobra: (início do contrato, [(preços gravados, quantidade)]) do que o cliente ainda tem do contrato ORIGINAL. As remessas ficam de fora: são cobradas na
    devolução, pelos dias reais."""
    calc = calcular_valores_devolucoes(conn, locacao_id)
    inicio = conn.execute("SELECT data_hora_inicio FROM locacoes WHERE id=?", (locacao_id,)).fetchone()
    return (inicio[0] if inicio else None), [(calc["precos_originais"][iid], restante) for iid, restante in calc["original_restante"].items() if restante > 0]


def _custos_ate(inicio, itens, termino):
    """O que a devolução cobraria de cada item (em centavos) se o contrato fosse devolvido em `termino`: pelos dias desde o início do contrato e pela opção de menor valor."""
    return [centavos(valor_por_dias(precos, quantidade, dias_cobrados(inicio, termino), inicio, termino)[0]) for precos, quantidade in itens]


def _a_mais(antes, depois):
    return reais(sum(max(d - a, 0) for a, d in zip(antes, depois)))


def valor_da_renovacao(conn, locacao_id, termino_atual, novo_termino):
    """O que a renovação cobra: o que a DEVOLUÇÃO cobraria a mais se o contrato fosse devolvido em `novo_termino` em vez de em `termino_atual`, do que o cliente ainda tem do contrato
    original (decisão do dono, achado DAT-02 do teste de datas de 19/10/2026). É a mesma regra da devolução ("vale sempre o menor valor"), por isso devolver no novo término cobra
    exatamente o contratado: renovar 1 semana depois de 1 mês de uma roçadeira (mês R$ 430, semana R$ 270) cobra os 7 dias a preço do mês, R$ 100,33, e não a semana cheia. Antes a
    renovação cobrava a faixa cheia (R$ 270) e a devolução cobrava pelo uso real (R$ 100,33): o valor final sempre foi o da devolução, e o contrato mostrava R$ 169,67 a mais."""
    inicio, itens = _itens_da_renovacao(conn, locacao_id)
    return _a_mais(_custos_ate(inicio, itens, termino_atual), _custos_ate(inicio, itens, novo_termino))


def calcular_renovacao(conn, locacao_id, termino_atual, periodo, vezes):
    """O novo término e a cobrança de renovar `vezes` períodos a partir de `termino_atual`: (novo término 'AAAA-MM-DD HH:MM', valor). É a conta da rota de renovar e da prévia da
    tela do contrato (que a pede ao servidor a cada escolha: a conta é a mesma nos dois, sem uma segunda cópia no navegador)."""
    novo = novo_termino_da_renovacao(termino_atual, periodo, vezes, dia_de_ancora_da_renovacao(conn, locacao_id, termino_atual))
    return novo, valor_da_renovacao(conn, locacao_id, termino_atual, novo)
