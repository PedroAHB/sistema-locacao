"""Relatórios de Documentos sobre a operação do dia a dia: equipamentos em campo agora, devoluções vencidas, vendas de acessórios e contas a pagar vencidas.

Mesmo desenho dos outros relatórios (app/routers/relatorios.py): a tela, e o CSV, o Excel e o PDF pelo menu Exportar, com o cabeçalho da empresa e cada exportação registrada na Atividade. Os dados
vêm de app/relatorios_dados.py (que só lê o banco). Os contratos antigos (migrados da planilha) não têm controle de peça nem de valor: ficam numa seção à parte."""
from fastapi import APIRouter, Request

from app import exportacao, relatorios_dados
from app.database import get_connection
from app.dinheiro import somar
from app.routers.relatorios import (
    FORMATOS_DE_ARQUIVO, LINHAS_DA_SECAO_NA_TELA, LINHAS_POR_PAGINA, _fatia_da_pagina, _milhar, _secao_da_tela, _tela_da_tabela, _texto_do_periodo, _url_do_arquivo, _virgula, entregar_arquivo,
)
from app.utils import STATUS_LABELS, base_ctx, fmt_data, fmt_moeda, plural
from app.validacao import data_do_filtro

router = APIRouter(prefix="/relatorios")

TITULO_DOS_NAO_DEVOLVIDOS = "Contratos antigos não devolvidos"
VAZIO_DOS_NAO_DEVOLVIDOS = "Nenhum contrato antigo marcado como equipamento não devolvido."
DESCRICAO_DOS_NAO_DEVOLVIDOS = ("Contratos da planilha antiga em que o equipamento ficou com o cliente e a volta nunca foi registrada. A planilha não controlava peça por peça: "
                                "a lista mostra os itens como estavam escritos no contrato. Os mais recentes primeiro.")
COLUNAS_DOS_NAO_DEVOLVIDOS = [("Cliente", "texto"), ("Contrato", "texto"), ("Data do contrato", "data"), ("Itens do contrato", "texto"), ("Telefone", "texto"), ("WhatsApp", "link")]


def _rotulo_da_situacao(codigo):
    """A situação do contrato por extenso (Em andamento, Devolvido parcial, Não devolvido...), a mesma das outras telas."""
    return STATUS_LABELS.get(codigo, (codigo,))[0]


def _cliente(id_, nome):
    return {"texto": nome, "href": f"/clientes/{id_}"} if id_ else nome


def _contrato(id_, numero):
    return {"texto": numero, "href": f"/locacoes/{id_}"} if id_ else numero


def _telefones_na_tela(telefones):
    return {"links": [{"texto": t["texto"]} for t in telefones]}, {"links": [{"texto": "Abrir conversa", "href": t["whatsapp"], "externo": True} for t in telefones if t["whatsapp"]]}


def _telefone_e_zap(telefones):
    """O texto dos telefones e a lista de endereços do WhatsApp, para os arquivos."""
    return " / ".join(t["texto"] for t in telefones), [t["whatsapp"] for t in telefones if t["whatsapp"]]


def _secao_dos_nao_devolvidos(antigos):
    """A seção "Contratos antigos não devolvidos" nos arquivos (valores crus)."""
    linhas = [(a["cliente"], a["contrato"], a["data"], a["itens"], *_telefone_e_zap(a["telefones"])) for a in antigos]
    return exportacao.Secao(TITULO_DOS_NAO_DEVOLVIDOS, COLUNAS_DOS_NAO_DEVOLVIDOS, linhas, vazio=VAZIO_DOS_NAO_DEVOLVIDOS, notas=[DESCRICAO_DOS_NAO_DEVOLVIDOS], aba="Antigos não devolvidos")


def _secao_dos_nao_devolvidos_na_tela(antigos):
    mostrados = antigos[:LINHAS_DA_SECAO_NA_TELA]
    corte = f" A tela mostra os {LINHAS_DA_SECAO_NA_TELA} primeiros de {_milhar(len(antigos))}; o CSV, o Excel e o PDF trazem todos." if len(antigos) > LINHAS_DA_SECAO_NA_TELA else ""
    linhas = [(_cliente(a["cliente_id"], a["cliente"]), _contrato(a["contrato_id"], a["contrato"]), fmt_data(a["data"]), a["itens"] or "—", *_telefones_na_tela(a["telefones"]))
              for a in mostrados]
    return _secao_da_tela(f"{TITULO_DOS_NAO_DEVOLVIDOS} ({_milhar(len(antigos))})", DESCRICAO_DOS_NAO_DEVOLVIDOS + corte, [nome for nome, _ in COLUNAS_DOS_NAO_DEVOLVIDOS], [],
                          linhas, vazio=VAZIO_DOS_NAO_DEVOLVIDOS)


def _responder(request, formato, tabela, csv_cabecalhos, csv_linhas, tela):
    """Entrega o arquivo no formato pedido, ou a tela (`tela` = o que a tela mostra, em dicionário; só é montada pela rota quando a pessoa pediu a tela)."""
    if formato in FORMATOS_DE_ARQUIVO:
        return entregar_arquivo(request, formato, tabela, csv_cabecalhos, csv_linhas() if formato == "csv" else [])
    ctx = base_ctx(request, "relatorios")
    ctx.update(tela())
    return _tela_da_tabela(request, ctx)


# ------------------------------------------------------------------------------------------------------------------ equipamentos em campo agora
VAZIO_EM_CAMPO = ("Nenhum equipamento em campo agora nos contratos feitos no sistema: tudo o que foi alugado já voltou, ou ainda não há contratos feitos aqui "
                  "(os contratos antigos da planilha não controlam as peças; veja a seção dos contratos antigos não devolvidos).")


VAZIO_DO_DETALHE_EM_CAMPO = "Nenhum contrato do sistema com equipamento em campo."
NOTA_DA_SAIDA = "Saída = o dia em que saiu a peça mais antiga que ainda está com o cliente (o do contrato ou o da remessa que a levou); os dias em campo contam dela."


@router.get("/equipamentos-em-campo")
def equipamentos_em_campo(request: Request, formato: str = "html", pagina: int = 1):
    conn = get_connection()
    detalhe, resumo = relatorios_dados.equipamentos_em_campo(conn)
    antigos = relatorios_dados.contratos_antigos_nao_devolvidos(conn)
    conn.close()
    pecas = sum(r["pecas"] for r in resumo)
    colunas_resumo = [("Equipamento", "texto"), ("Peças em campo", "inteiro"), ("Contratos", "inteiro")]
    colunas_detalhe = [("Cliente", "texto"), ("Contrato", "texto"), ("Situação", "texto"), ("Equipamento", "texto"), ("Com o cliente", "inteiro"), ("Saída", "data"),
                       ("Prazo previsto", "data"), ("Dias em campo", "inteiro")]
    secao_detalhe = exportacao.Secao("Detalhe por contrato", colunas_detalhe,
                                     [(d["cliente"], d["contrato"], _rotulo_da_situacao(d["situacao"]), d["equipamento"], d["quantidade"], d["saida"], d["prazo"], d["dias_em_campo"])
                                      for d in detalhe],
                                     rodape=("Total", None, None, None, pecas, None, None, None) if detalhe else None, vazio=VAZIO_DO_DETALHE_EM_CAMPO,
                                     notas=[NOTA_DA_SAIDA])
    tabela = exportacao.Tabela("Equipamentos em campo agora", colunas_resumo, [(r["equipamento"], r["pecas"], r["contratos"]) for r in resumo], "equipamentos_em_campo",
                               rodape=("Total", pecas, None) if resumo else None, secoes=[secao_detalhe, _secao_dos_nao_devolvidos(antigos)], vazio=VAZIO_EM_CAMPO,
                               filtros=["Situação de agora: o que está com clientes neste momento"], registros=len(detalhe) + len(antigos))

    def csv():
        linhas = [(d["cliente"], d["contrato"], _rotulo_da_situacao(d["situacao"]), d["equipamento"], d["quantidade"], fmt_data(d["saida"]) if d["saida"] else "",
                   fmt_data(d["prazo"]) if d["prazo"] else "", "" if d["dias_em_campo"] is None else d["dias_em_campo"], "Contrato do sistema") for d in detalhe]
        return linhas + [(a["cliente"], a["contrato"], "Não devolvido", a["itens"], "", fmt_data(a["data"]), "", "", "Contrato antigo") for a in antigos]

    def tela():
        # o detalhe por contrato é a lista longa: a tela mostra uma página dele (o resumo por equipamento é curto); o total do rodapé e os arquivos são da lista inteira
        da_pagina, pagina_atual, total_paginas = _fatia_da_pagina(detalhe, pagina)
        paginado = total_paginas > 1
        secao_do_detalhe = _secao_da_tela(
            "Detalhe por contrato",
            (f"{plural(len(detalhe), 'linha', 'linhas')}: a tela mostra {LINHAS_POR_PAGINA} por página; o CSV, o Excel e o PDF trazem todas." if paginado else ""),
            [nome for nome, _ in colunas_detalhe], ["Com o cliente", "Dias em campo"],
            [(_cliente(d["cliente_id"], d["cliente"]), _contrato(d["locacao_id"], d["contrato"]), _rotulo_da_situacao(d["situacao"]), d["equipamento"], d["quantidade"],
              fmt_data(d["saida"]), fmt_data(d["prazo"]), "—" if d["dias_em_campo"] is None else d["dias_em_campo"]) for d in da_pagina],
            ["Total (todas as páginas)" if paginado else "Total", "", "", "", pecas, "", "", ""], VAZIO_DO_DETALHE_EM_CAMPO)
        secao_do_detalhe.update({"pagina": pagina_atual, "total_paginas": total_paginas, "base_qs": ""})
        return {
            "titulo": "Equipamentos em campo agora", "vazio": VAZIO_EM_CAMPO, "total": len(detalhe) + len(antigos),
            "descricao": f"O que está com clientes neste momento nos contratos feitos no sistema: {plural(pecas, 'peça', 'peças')} em {plural(len({d['locacao_id'] for d in detalhe}), 'contrato', 'contratos')}, "
                         f"inclusive os marcados como não devolvidos. Primeiro o resumo por equipamento, depois cada contrato (a saída mais antiga primeiro). {NOTA_DA_SAIDA}",
            "colunas": [nome for nome, _ in colunas_resumo], "colunas_num": ["Peças em campo", "Contratos"],
            "linhas": [(r["equipamento"], r["pecas"], r["contratos"]) for r in resumo], "rodape": ["Total", pecas, ""],
            "secoes": [secao_do_detalhe, _secao_dos_nao_devolvidos_na_tela(antigos)],
            "export": "/relatorios/equipamentos-em-campo?formato=csv",
        }
    return _responder(request, formato, tabela, [nome for nome, _ in colunas_detalhe] + ["Origem"], csv, tela)


# ------------------------------------------------------------------------------------------------------------------ devoluções vencidas
VAZIO_DAS_DEVOLUCOES = "Nenhuma devolução vencida: nenhum contrato feito no sistema está com o prazo vencido e equipamento ainda com o cliente."


@router.get("/devolucoes-vencidas")
def devolucoes_vencidas(request: Request, formato: str = "html"):
    conn = get_connection()
    linhas = relatorios_dados.devolucoes_vencidas(conn)
    antigos = relatorios_dados.contratos_antigos_nao_devolvidos(conn)
    conn.close()
    colunas = [("Cliente", "texto"), ("Telefone", "texto"), ("WhatsApp", "link"), ("Contrato", "texto"), ("Prazo previsto", "data"), ("Dias de atraso", "inteiro"),
               ("Situação", "texto"), ("Falta voltar", "texto")]

    dados = [(l["cliente"], *_telefone_e_zap(l["telefones"]), l["contrato"], l["prazo"], l["dias_atraso"], _rotulo_da_situacao(l["situacao"]), l["falta_voltar"]) for l in linhas]
    tabela = exportacao.Tabela("Devoluções vencidas", colunas, dados, "devolucoes_vencidas", secoes=[_secao_dos_nao_devolvidos(antigos)], vazio=VAZIO_DAS_DEVOLUCOES,
                               filtros=["Contratos com o prazo vencido e equipamento ainda com o cliente"])

    def csv():
        base = [(d[0], d[1], " / ".join(d[2]), d[3], fmt_data(d[4]) if d[4] else "", d[5], d[6], d[7], "Contrato do sistema") for d in dados]
        for a in antigos:
            telefone, zap = _telefone_e_zap(a["telefones"])
            base.append((a["cliente"], telefone, " / ".join(zap), a["contrato"], "", "", "Não devolvido", a["itens"], "Contrato antigo"))
        return base

    def tela():
        return {
            "titulo": "Devoluções vencidas", "vazio": VAZIO_DAS_DEVOLUCOES,
            "descricao": "Contratos do sistema com o prazo vencido e equipamento ainda com o cliente (inclui os que já devolveram só uma parte e os marcados como não devolvidos), os mais atrasados primeiro. "
                         "Clique no telefone com WhatsApp para abrir a conversa.",
            "colunas": [nome for nome, _ in colunas], "colunas_num": ["Dias de atraso"],
            "linhas": [(_cliente(l["cliente_id"], l["cliente"]), *_telefones_na_tela(l["telefones"]), _contrato(l["locacao_id"], l["contrato"]), fmt_data(l["prazo"]), l["dias_atraso"],
                        _rotulo_da_situacao(l["situacao"]), l["falta_voltar"] or "—") for l in linhas],
            "secoes": [_secao_dos_nao_devolvidos_na_tela(antigos)], "export": "/relatorios/devolucoes-vencidas?formato=csv",
        }
    cabecalhos_do_csv = [nome for nome, _ in colunas] + ["Origem"]
    return _responder(request, formato, tabela, cabecalhos_do_csv, csv, tela)


# ------------------------------------------------------------------------------------------------------------------ vendas de acessórios
VAZIO_DAS_VENDAS = ("Ainda não há acessórios vendidos. Eles aparecem aqui quando um contrato ou uma remessa leva itens de preço único (broca, ponteira...).")
VAZIO_DAS_VENDAS_NO_PERIODO = "Nenhum acessório vendido neste período. Amplie as datas ou limpe o filtro."


@router.get("/vendas-de-acessorios")
def vendas_de_acessorios(request: Request, inicio: str = "", fim: str = "", formato: str = "html"):
    inicio, fim = data_do_filtro(inicio), data_do_filtro(fim)
    conn = get_connection()
    vendas, resumo = relatorios_dados.vendas_de_acessorios(conn, inicio, fim)
    conn.close()
    quantidade = sum(v["quantidade"] for v in vendas)
    valor = somar(v["valor"] for v in vendas)
    vazio = VAZIO_DAS_VENDAS_NO_PERIODO if (inicio or fim) else VAZIO_DAS_VENDAS
    colunas_resumo = [("Acessório", "texto"), ("Quantidade", "inteiro"), ("Valor", "moeda"), ("Vendas", "inteiro")]
    colunas_vendas = [("Data", "data"), ("Cliente", "texto"), ("Contrato", "texto"), ("Acessório", "texto"), ("Quantidade", "inteiro"), ("Valor unitário", "moeda"),
                      ("Total", "moeda"), ("Cobrança", "texto")]
    secao = exportacao.Secao("Vendas", colunas_vendas, [(v["data"], v["cliente"], v["contrato"], v["acessorio"], v["quantidade"], v["valor_unitario"], v["valor"], v["cobranca"])
                                                       for v in vendas],
                             rodape=("Total", None, None, None, quantidade, None, valor, None) if vendas else None, vazio=vazio,
                             notas=["Cobrança: \"Cobrado\" quando o valor do acessório já entrou numa devolução cobrada do contrato (ele sai uma vez só, junto com o frete, na devolução que leva o 1º item do contrato); "
                                   "\"A cobrar\" quando ainda não; \"Sem cobrança\" nos contratos em cortesia."])
    tabela = exportacao.Tabela("Vendas de acessórios", colunas_resumo, [(r["acessorio"], r["quantidade"], r["valor"], r["vendas"]) for r in resumo], "vendas_de_acessorios",
                               rodape=("Total", quantidade, valor, len(vendas)) if vendas else None, filtros=[_texto_do_periodo(inicio, fim)], secoes=[secao], vazio=vazio,
                               registros=len(vendas))

    def csv():
        return [(fmt_data(v["data"]) if v["data"] else "", v["cliente"], v["contrato"], v["acessorio"], v["quantidade"], _virgula(v["valor_unitario"]), _virgula(v["valor"]),
                 v["cobranca"]) for v in vendas]

    def tela():
        return {
            "titulo": "Vendas de acessórios", "periodo": True, "inicio": inicio, "fim": fim, "vazio": vazio, "total": len(vendas),
            "descricao": "Itens de preço único (broca, ponteira...) que entraram em contratos e remessas, pela data da entrega ao cliente (a do contrato ou a da remessa). "
                         "Primeiro o resumo por acessório, depois cada venda.",
            "colunas": [nome for nome, _ in colunas_resumo], "colunas_num": ["Quantidade", "Valor", "Vendas"],
            "linhas": [(r["acessorio"], r["quantidade"], fmt_moeda(r["valor"]), r["vendas"]) for r in resumo], "rodape": ["Total", quantidade, fmt_moeda(valor), len(vendas)],
            "secoes": [_secao_da_tela("Vendas", "", [nome for nome, _ in colunas_vendas], ["Quantidade", "Valor unitário", "Total"],
                                      [(fmt_data(v["data"]), _cliente(v["cliente_id"], v["cliente"]), _contrato(v["locacao_id"], v["contrato"]), v["acessorio"], v["quantidade"],
                                        fmt_moeda(v["valor_unitario"]), fmt_moeda(v["valor"]), v["cobranca"]) for v in vendas],
                                      ["Total", "", "", "", quantidade, "", fmt_moeda(valor), ""], vazio)],
            "export": _url_do_arquivo("/relatorios/vendas-de-acessorios", inicio=inicio, fim=fim),
        }
    return _responder(request, formato, tabela, [nome for nome, _ in colunas_vendas], csv, tela)


# ------------------------------------------------------------------------------------------------------------------ contas a pagar vencidas
VAZIO_DAS_CONTAS_A_PAGAR = "Nenhuma conta a pagar vencida: tudo em dia (ou ainda não há contas a pagar lançadas em Financeiro)."
VAZIO_A_VENCER = f"Nenhuma conta a pagar vence nos próximos {relatorios_dados.DIAS_A_VENCER} dias."


def _total_das_contas(contas, rotulo):
    return (rotulo, plural(len(contas), 'conta', 'contas'), None, None, None, somar(c["valor"] for c in contas), somar(c["pago"] for c in contas), somar(c["saldo"] for c in contas))


@router.get("/contas-a-pagar-vencidas")
def contas_a_pagar_vencidas(request: Request, formato: str = "html"):
    conn = get_connection()
    avisos = []
    vencidas, a_vencer = relatorios_dados.contas_a_pagar(conn, avisos=avisos)
    conn.close()
    nome_da_secao = f"A vencer nos próximos {relatorios_dados.DIAS_A_VENCER} dias"
    colunas = [("Fornecedor", "texto"), ("Descrição", "texto"), ("Categoria", "texto"), ("Vencimento", "data"), ("Dias em atraso", "inteiro"), ("Valor", "moeda"),
               ("Já pago", "moeda"), ("Saldo", "moeda")]
    colunas_a_vencer = [(nome if nome != "Dias em atraso" else "Dias para vencer", tipo) for nome, tipo in colunas]

    def linha(c):
        return (c["fornecedor"], c["descricao"], c["categoria"], c["vencimento"], c["dias"], c["valor"], c["pago"], c["saldo"])
    notas = ["Saldo = o valor da conta menos o que já foi pago. Só entram contas pendentes ou parcialmente pagas."]
    if avisos:
        notas.append(f"{plural(len(avisos), 'conta com vencimento inválido ficou', 'contas com vencimento inválido ficaram')} de fora: " + "; ".join(avisos[:10]) + (f"; e mais {len(avisos) - 10}." if len(avisos) > 10 else "."))
    secao = exportacao.Secao(nome_da_secao, colunas_a_vencer, [linha(c) for c in a_vencer], rodape=_total_das_contas(a_vencer, "Total a vencer") if a_vencer else None, vazio=VAZIO_A_VENCER)
    tabela = exportacao.Tabela("Contas a pagar vencidas", colunas, [linha(c) for c in vencidas], "contas_a_pagar_vencidas",
                               rodape=_total_das_contas(vencidas, "Total em atraso") if vencidas else None, notas=notas, secoes=[secao], vazio=VAZIO_DAS_CONTAS_A_PAGAR)

    def csv():
        def linha_csv(c, situacao):
            return (c["fornecedor"], c["descricao"], c["categoria"], fmt_data(c["vencimento"]), situacao, _virgula(c["valor"]), _virgula(c["pago"]), _virgula(c["saldo"]))
        return ([linha_csv(c, f"Vencida há {plural(c['dias'], 'dia', 'dias')}") for c in vencidas]
                + [linha_csv(c, "Vence hoje" if c["dias"] == 0 else f"Vence em {plural(c['dias'], 'dia', 'dias')}") for c in a_vencer])

    def tela():
        def linhas_da_tela(contas):
            return [(c["fornecedor"], c["descricao"] or "—", c["categoria"] or "—", fmt_data(c["vencimento"]), c["dias"], fmt_moeda(c["valor"]), fmt_moeda(c["pago"]),
                     fmt_moeda(c["saldo"])) for c in contas]

        def total_da_tela(contas, rotulo):
            t = _total_das_contas(contas, rotulo)
            return [t[0], t[1], "", "", "", fmt_moeda(t[5]), fmt_moeda(t[6]), fmt_moeda(t[7])]
        numericas = ["Dias em atraso", "Valor", "Já pago", "Saldo"]
        return {
            "titulo": "Contas a pagar vencidas", "avisos": avisos, "vazio": VAZIO_DAS_CONTAS_A_PAGAR, "total": len(vencidas),
            "descricao": "Contas a pagar já vencidas, pelo saldo que falta pagar, as mais atrasadas primeiro. Logo abaixo, as que vencem nos próximos "
                         f"{relatorios_dados.DIAS_A_VENCER} dias.",
            "colunas": [nome for nome, _ in colunas], "colunas_num": numericas, "linhas": linhas_da_tela(vencidas),
            "rodape": total_da_tela(vencidas, "Total em atraso") if vencidas else None,
            "secoes": [_secao_da_tela(nome_da_secao, "", [nome for nome, _ in colunas_a_vencer], ["Dias para vencer", "Valor", "Já pago", "Saldo"], linhas_da_tela(a_vencer),
                                      total_da_tela(a_vencer, "Total a vencer") if a_vencer else None, VAZIO_A_VENCER)],
            "export": "/relatorios/contas-a-pagar-vencidas?formato=csv",
        }
    cabecalhos = ["Fornecedor", "Descrição", "Categoria", "Vencimento", "Situação", "Valor", "Já pago", "Saldo"]
    return _responder(request, formato, tabela, cabecalhos, csv, tela)
