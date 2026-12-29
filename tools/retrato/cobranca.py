"""Cenários de COBRANÇA para o retrato: contratos gerados e depois mexidos por relatórios aleatórios (com semente fixa), pelas PRÓPRIAS rotas do sistema.
Cada cenário grava o que o sistema produziu (valores de cada item, de cada movimentação, do contrato e da conta a receber): o retrato guarda isso para
comparar o "antes" com o "depois" de uma mudança. Além disso, um modelo independente (a regra reescrita aqui, com frações exatas) confere cada devolução:
se o sistema e o modelo divergirem, o cenário sai com "problemas". Roda sobre uma semente criada por semear.py (cliente "AUD Cliente PF")."""
import calendar
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

TAM = {"diaria": 1, "semana": 7, "quinzena": 15, "mes": 30}
NOMES_PECA = ("Cavaletes", "Plataformas Metálicas", "Rodízios Giratórios", "Sapatas Ajustáveis")
NOMES_PACOTE = ("Compactador de Solo", "Compressor de Ar", "Escoras Metálicas", "Gerador Elétrico 3000W", "Transformador")


def centavos(f):
    """Arredonda uma fração para centavos (metade sobe)."""
    d = Decimal(f.numerator) / Decimal(f.denominator)
    return Fraction(int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)), 100)


def add_meses(d, n):
    i = d.month - 1 + n
    ano, mes = d.year + i // 12, i % 12 + 1
    return date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def meses_e_sobra(d0, d1):
    m = 0
    while add_meses(d0, m + 1) <= d1:
        m += 1
    return m, (d1 - add_meses(d0, m)).days


def custo(precos, qtd, d0, d1):
    """O que `qtd` unidades que ficaram de d0 a d1 pagam: a faixa mais barata (empate: a maior), pela regra documentada."""
    dias = max((d1 - d0).days, 1)
    melhor = None
    por_peca = precos["tipo_precificacao"] == "por_peca_dia"
    for faixa in ("diaria", "semana", "quinzena", "mes"):
        p = precos.get("preco_" + faixa)
        if not p:
            continue
        tam = TAM[faixa]
        cheia = Fraction(repr(p)) * qtd * (tam if por_peca else 1)
        if faixa == "mes":
            inteiras, sobra = meses_e_sobra(d0, d1)
            cabe = inteiras == 0
        else:
            inteiras, sobra = divmod(dias, tam)
            cabe = dias <= tam
        valor = cheia if cabe else inteiras * cheia + sobra * cheia / tam
        if melhor is None or valor <= melhor:
            melhor = valor
    return centavos(melhor) if melhor is not None else Fraction(0)


class Item:
    def __init__(self, eid, lotes, extra_devido=Fraction(0)):
        self.eid, self.lotes, self.extra = eid, lotes, extra_devido

    def em_posse(self):
        return sum(l["q"] for l in self.lotes)

    def consumir(self, q):
        """Tira q unidades pelo PEPS; devolve a lista de (qtd, lote) consumidos."""
        saiu = []
        while q > 0:
            lote = self.lotes[0]
            t = min(q, lote["q"])
            saiu.append((t, dict(lote)))
            lote["q"] -= t
            q -= t
            if lote["q"] == 0:
                self.lotes.pop(0)
        return saiu


def rel_form(tipo, numero, dh, mov=(), **extra):
    d = {"tipo": tipo, "numero_relatorio": numero, "data_hora": dh, "responsavel_recebimento": "O", "condicao_equipamentos": "", "observacoes": "", "motivo": "", "valor_pago": "",
         "valor_manual": "", "data_hora_prevista_termino": "", "confirmar_valor_pago": "", "causa_provavel": "", "servico_realizado": "", "pecas_utilizadas": "", "resultado": "",
         "locacao_item_id": [m[0] for m in mov], "quantidade": [m[1] for m in mov], "periodo": [m[2] if len(m) > 2 else "" for m in mov],
         "equipamento_substituto_id": [m[3] if len(m) > 3 else "" for m in mov], "patrimonio_retirado": ["" for _ in mov], "patrimonio_novo": ["" for _ in mov],
         "novo_equipamento_id": [], "nova_quantidade": [], "novo_periodo": [], "novo_numero_controle": [], "horimetro_leitura": [], "confirmar_leitura": ""}
    d.update(extra)
    return d


def rodar_cenarios(amb, n, semente):
    """Roda `n` cenários (semente fixa) e devolve a lista de registros, um por cenário. O banco volta ao estado congelado antes de cada um."""
    um, sql, pedido = amb.um, amb.sql, amb.pedido
    rnd = random.Random(semente)
    pool_peca = [x for x in (amb.id_do_equipamento(nm) for nm in NOMES_PECA) if x]
    pool_pacote = [x for x in (amb.id_do_equipamento(nm) for nm in NOMES_PACOTE) if x]
    precos = {e: dict(sql("SELECT tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes FROM equipamentos WHERE id=?", e)[0]) for e in pool_peca + pool_pacote}
    cli = um("SELECT id FROM clientes WHERE nome='AUD Cliente PF'")
    assert cli and pool_peca and pool_pacote, "a semente não está completa (cliente AUD ou catálogo ausente)"

    def data_hora(d, h=None):
        return f"{d.isoformat()}T{(h if h is not None else rnd.randint(8, 17)):02d}:00"

    def gerar_cenario():
        escolhas = rnd.sample(pool_peca + pool_pacote, rnd.choice([1, 1, 2, 3]))
        inicio = date(2026, 6, 1) + timedelta(days=rnd.randint(0, 75))
        itens = [{"eid": eid, "q": rnd.randint(1, 40) if eid in pool_peca else rnd.randint(1, 2), "periodo": rnd.choice(["diaria", "semana", "quinzena", "mes"])} for eid in escolhas]
        return inicio, itens

    def registro_do_banco(loc):
        """O que o sistema gravou para este contrato (sem ids que mudam de uma rodada para outra: só valores e ordem)."""
        return {
            "contrato": dict(sql("SELECT valor_total, valor_original, desconto, acrescimo, frete, status_operacional, status_financeiro, data_devolucao_prevista, data_devolucao_real IS NOT NULL AS devolvido "
                                 "FROM locacoes WHERE id=?", loc)[0]),
            "itens": [dict(r) for r in sql("SELECT equipamento_id, quantidade, periodo, valor_unitario, valor_calculado, troca_item_original_id IS NOT NULL AS eh_troca "
                                           "FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)],
            "relatorios": [dict(r) for r in sql("SELECT numero, tipo, data_hora_devolucao, valor_pago, valor_manual FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id", loc)],
            "movimentos": [dict(r) for r in sql("SELECT r.numero, m.quantidade, m.periodo, m.valor_calculado, m.equipamento_substituto_id, m.quantidade_substituta "
                                                "FROM relatorio_movimentacoes m JOIN relatorios_devolucao r ON r.id=m.relatorio_id WHERE r.locacao_id=? ORDER BY m.id", loc)],
            "contas": [dict(r) for r in sql("SELECT valor, valor_pago, status, vencimento, automatica FROM contas_receber WHERE locacao_id=? ORDER BY id", loc)],
            "caixa": [dict(r) for r in sql("SELECT tipo, valor, data, categoria FROM movimentacoes WHERE conta_receber_id IN (SELECT id FROM contas_receber WHERE locacao_id=?) ORDER BY id", loc)],
        }

    def um_cenario(i):
        amb.restaurar()
        ult = {"dia": None, "hora": 8}
        inicio, itens_c = gerar_cenario()
        fim_prev = inicio + timedelta(days=30)
        numero = f"ORC-{i:04d}"
        gerar_form = {"cliente_id": cli, "numero_contrato": numero, "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP", "data_hora_inicio": data_hora(inicio, 8),
                      "data_hora_termino_prevista": data_hora(fim_prev, 8), "desconto": "0", "acrescimo": "0", "frete": "0", "equipamento_id": [x["eid"] for x in itens_c],
                      "quantidade": [x["q"] for x in itens_c], "periodo": [x["periodo"] for x in itens_c], "numero_controle": ["" for _ in itens_c]}
        r = pedido("POST", "/calculadora/gerar", gerar_form)
        if r.tipo != "success":
            return {"cenario": i, "numero": numero, "erro_ao_gerar": r.msg}
        loc = um("SELECT id FROM locacoes WHERE numero_contrato=?", numero)
        ids_itens = [x["id"] for x in sql("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)]
        itens = [Item(x["eid"], [{"q": x["q"], "inicio": inicio, "precos": precos[x["eid"]]}]) for x in itens_c]
        vistos = set(ids_itens)
        esperado = []
        descricao = [f"início {inicio} itens {[(x['eid'], x['q'], x['periodo']) for x in itens_c]}"]
        dia = inicio
        n_eventos = rnd.randint(1, 5)
        relatorios = []
        for ev in range(n_eventos):
            dia = dia + timedelta(days=rnd.randint(0, 25 if ev else 12))
            posse = [(k, it.em_posse()) for k, it in enumerate(itens) if it.em_posse() > 0]
            if not posse:
                break
            ultimo = ev == n_eventos - 1
            tipos = ["devolucao_parcial", "devolucao_parcial", "remessa_existente", "remessa_nova", "assistencia_tecnica", "troca_igual", "troca_diferente"]
            tipo = "devolucao_total" if (ultimo and rnd.random() < 0.7) else rnd.choice(tipos)
            num = f"{numero}-R{ev + 1}"
            hora = rnd.randint(8, 17) if dia != ult["dia"] else rnd.randint(ult["hora"], 17)
            ult["dia"], ult["hora"] = dia, hora
            dh = data_hora(dia, hora)
            if tipo == "devolucao_total":
                form = rel_form("devolucao_total", num, dh, [(ids_itens[k], q) for k, q in posse])
                valores = []
                for (k, q) in posse:
                    v = Fraction(0)
                    for t, lote in itens[k].consumir(q):
                        v += custo(lote["precos"], t, lote["inicio"], dia)
                    v += itens[k].extra
                    itens[k].extra = Fraction(0)
                    valores.append((k, v))
                esperado.append((ev, valores))
            elif tipo == "devolucao_parcial":
                k, qmax = rnd.choice(posse)
                q = rnd.randint(1, qmax)
                form = rel_form("devolucao_parcial", num, dh, [(ids_itens[k], q)])
                v = Fraction(0)
                for t, lote in itens[k].consumir(q):
                    v += custo(lote["precos"], t, lote["inicio"], dia)
                v += itens[k].extra
                itens[k].extra = Fraction(0)
                esperado.append((ev, [(k, v)]))
            elif tipo == "assistencia_tecnica":
                k, qmax = rnd.choice(posse)
                q = rnd.randint(1, qmax)
                form = rel_form("assistencia_tecnica", num, dh, [(ids_itens[k], q)], causa_provavel="x", servico_realizado="y")      # só registra o conserto: o equipamento fica com o cliente
                esperado.append((ev, [(k, None)]))
            elif tipo == "remessa_existente":
                k = rnd.randrange(len(itens))
                q = rnd.randint(1, 10 if itens[k].eid in pool_peca else 1)
                per = rnd.choice(["diaria", "semana", "quinzena"])
                form = rel_form("remessa", num, dh, [(ids_itens[k], q, per)], data_hora_prevista_termino=data_hora(dia + timedelta(days=15), 9))
                itens[k].lotes.append({"q": q, "inicio": dia, "precos": precos[itens[k].eid]})
                esperado.append((ev, [(k, None)]))
            elif tipo == "remessa_nova":
                usados = {it.eid for it in itens}
                livres = [e for e in pool_peca + pool_pacote if e not in usados]
                if not livres:
                    continue
                eid = rnd.choice(livres)
                q = rnd.randint(1, 10 if eid in pool_peca else 1)
                form = rel_form("remessa", num, dh, [], novo_equipamento_id=[eid], nova_quantidade=[q], novo_periodo=[rnd.choice(["diaria", "semana"])], novo_numero_controle=[""],
                                data_hora_prevista_termino=data_hora(dia + timedelta(days=15), 9))
                itens.append(Item(eid, [{"q": q, "inicio": dia, "precos": precos[eid]}]))
                esperado.append((ev, []))
            else:
                k, qmax = rnd.choice(posse)
                q = rnd.randint(1, qmax)
                igual = tipo == "troca_igual"
                subst = itens[k].eid if igual else rnd.choice([e for e in pool_peca + pool_pacote if e != itens[k].eid])
                form = rel_form("troca_parcial", num, dh, [(ids_itens[k], q, "", subst)])
                saiu = itens[k].consumir(q)
                if igual:
                    novo = Item(subst, [{"q": t, "inicio": lote["inicio"], "precos": lote["precos"]} for t, lote in saiu])
                else:
                    extra = sum((custo(lote["precos"], t, lote["inicio"], dia) for t, lote in saiu), Fraction(0))
                    novo = Item(subst, [{"q": q, "inicio": dia, "precos": precos[subst]}], extra_devido=extra)
                if itens[k].extra and not itens[k].em_posse():      # troca encadeada: os dias ainda não cobrados da primeira peça seguem com a que entrou
                    novo.extra, itens[k].extra = novo.extra + itens[k].extra, Fraction(0)
                itens.append(novo)
                esperado.append((ev, [(k, None)]))
            r = pedido("POST", f"/locacoes/{loc}/relatorio/novo", form)
            descricao.append(f"{tipo} {dia} -> {r.tipo}: {r.msg[:90]}")
            if not (r.tipo == "success" or (r.tipo == "warning" and r.msg.startswith("Relatório registrado"))):
                return {"cenario": i, "numero": numero, "recusado": {"tipo": tipo, "msg": r.msg}, "descricao": descricao, "banco": registro_do_banco(loc)}
            relatorios.append((ev, num))
            todos = [x["id"] for x in sql("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)]
            for x in [x for x in todos if x not in vistos]:
                vistos.add(x)
                ids_itens.append(x)
        # confere com o modelo independente
        problemas = []
        for ev, valores in esperado:
            num = f"{numero}-R{ev + 1}"
            rid = um("SELECT id FROM relatorios_devolucao WHERE numero=?", num)
            for k, v in valores:
                if v is None:
                    continue
                got = [x["valor_calculado"] for x in sql("SELECT valor_calculado FROM relatorio_movimentacoes WHERE relatorio_id=? AND locacao_item_id=?", rid, ids_itens[k])]
                got_v = sum(Fraction(repr(g or 0)) for g in got)
                if centavos(got_v) != centavos(v):
                    problemas.append({"relatorio": num, "item_idx": k, "esperado": float(v), "sistema": float(got_v)})
        em_posse_total = sum(it.em_posse() for it in itens)
        st = um("SELECT status_operacional FROM locacoes WHERE id=?", loc)
        esperado_st = "encerrado" if em_posse_total == 0 and relatorios else "aberto"
        if st != esperado_st:
            problemas.append({"status": st, "esperado": esperado_st})
        contas = sql("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        realizado = sum((v for _, valores in esperado for _, v in valores if v is not None), Fraction(0))
        if esperado_st == "encerrado":
            total_tipo = um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=? AND tipo='devolucao_total'", loc)
            if total_tipo and contas and centavos(Fraction(repr(contas[0]["valor"]))) != centavos(realizado):
                problemas.append({"conta_encerrado": contas[0]["valor"], "esperado": float(realizado)})
        return {"cenario": i, "numero": numero, "problemas": problemas, "descricao": descricao, "status": st, "banco": registro_do_banco(loc)}

    return [um_cenario(i) for i in range(n)]


def resumo(registros):
    ok = sum(1 for r in registros if "problemas" in r and not r["problemas"])
    div = sum(1 for r in registros if r.get("problemas"))
    rec = sum(1 for r in registros if "erro_ao_gerar" in r or "recusado" in r)
    return {"cenarios": len(registros), "coincidem_com_o_modelo": ok, "divergem_do_modelo": div, "recusados_pelo_sistema": rec}
