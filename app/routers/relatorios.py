import csv
import io
import logging
from datetime import date, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

from app import exportacao, relatorios_dados
from app.database import ate_alguem_gravar, get_connection, lembrar
from app.dinheiro import centavos, reais, somar
from app.faturamento import faturamento_por_equipamento, faturamento_por_mes
from app.validacao import data_do_banco, data_do_filtro
from app.utils import (
    base_ctx, status_efetivo_sql, STATUS_LABELS, FINANCEIRO_LABELS, valores_de_exibicao, fmt_data, fmt_moeda, plural, telefones_do_cliente, pagina_valida,
    numero_do_contrato, numero_do_contrato_sql, celula_de_csv, partes_telefone, formatar_telefone, redirect_msg,
)
from app.utils.cadastros import digitos_da_busca, sem_pontuacao_sql, telefones_cadastrados
from app.utils.contratos import SQL_SALDOS

logger = logging.getLogger("locacao")
router = APIRouter(prefix="/relatorios")
PAGE_SIZE = 100     # linhas por página nos relatórios longos (Contratos por período e Clientes); o arquivo (CSV, Excel ou PDF) sai sempre completo
FORMATOS_DE_ARQUIVO = ("csv", "xlsx", "pdf")
NOMES_DOS_FORMATOS = {"csv": "CSV", "xlsx": "Excel", "pdf": "PDF"}
SITUACOES_DO_CLIENTE = [("todos", "Todos"), ("ativos", "Ativos"), ("inativos", "Inativos")]
RESTRICOES_DO_CLIENTE = [("todos", "Todos"), ("com", "Só com restrição"), ("sem", "Sem restrição")]
SITUACOES_DO_CONTRATO = [("", "Todas")] + [(chave, rotulo) for chave, (rotulo, _pill) in STATUS_LABELS.items()]       # as mesmas da lista de Contratos
PAGAMENTOS_DO_CONTRATO = [("", "Todos")] + [(chave, FINANCEIRO_LABELS[chave]) for chave in ("pago", "pendente", "parcial", "nao_recebido", "cortesia", "nao_aplicavel")]
LINHAS_POR_PAGINA = 40          # linhas por página nas listas longas da tela (Inadimplência, Equipamentos em campo); o arquivo (CSV, Excel ou PDF) sai sempre completo
LINHAS_DA_SECAO_NA_TELA = 100       # uma seção longa (os contratos antigos) mostra só as primeiras na tela; o arquivo traz todas


def csv_response(headers, rows, filename):
    buf = io.StringIO()
    buf.write("﻿")  # BOM para abrir corretamente acentos no Excel
    writer = csv.writer(buf, delimiter=";")
    writer.writerow([celula_de_csv(c) for c in headers])
    writer.writerows([celula_de_csv(c) for c in linha] for linha in rows)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _usuario(request):
    """Quem fez o pedido (o nome vem do login), ou None quando a função é chamada sem pedido (nos testes)."""
    return getattr(getattr(request, "state", None), "usuario", None)


def _url_do_arquivo(caminho, **filtros):
    """O endereço do CSV de um relatório com os filtros dele (a tela troca "formato=csv" por xlsx e pdf nos outros dois itens do menu Exportar)."""
    return caminho + "?" + urlencode({"formato": "csv", **filtros})


def _consulta_das_paginas(filtros):
    """O começo do endereço de "próxima página" e "anterior": só os filtros preenchidos, seguidos de "&" (sem nenhum, vazio)."""
    preenchidos = {nome: valor for nome, valor in filtros.items() if valor}
    return urlencode(preenchidos) + "&" if preenchidos else ""


def _fatia_da_pagina(linhas, pagina):
    """A página pedida de uma lista longa na tela, LINHAS_POR_PAGINA por vez: (linhas da página, número da página, total de páginas). Uma página que não existe (0, negativa,
    enorme) abre a primeira ou a última, como nas outras listas."""
    pagina = pagina_valida(pagina, len(linhas), LINHAS_POR_PAGINA)
    return linhas[(pagina - 1) * LINHAS_POR_PAGINA:pagina * LINHAS_POR_PAGINA], pagina, max(1, -(-len(linhas) // LINHAS_POR_PAGINA))


def _escolha(valor, opcoes, padrao):
    """O valor de um filtro de escolha, ou o padrão quando vem algo que não é uma das opções (um endereço mexido à mão nunca derruba a tela)."""
    return valor if valor in dict(opcoes) else padrao


def _rotulo(opcoes, valor):
    return dict(opcoes).get(valor, valor)


def _vazio(filtrado, com_filtro, sem_filtro):
    """A mensagem de quando a lista não tem nada: uma diz o que fazer com os filtros, a outra explica por que ainda não há nada."""
    return com_filtro if filtrado else sem_filtro


def _secao_da_tela(titulo, descricao, colunas, colunas_num, linhas, rodape=None, vazio=""):
    return {"titulo": titulo, "descricao": descricao, "colunas": colunas, "colunas_num": colunas_num, "linhas": linhas, "rodape": rodape, "vazio": vazio}


def _texto_do_periodo(inicio="", fim=""):
    """O período do relatório por extenso, para o título do Excel/PDF."""
    de, ate = exportacao.texto_exibido(inicio, "data"), exportacao.texto_exibido(fim, "data")
    if de and ate:
        return f"Período: {de} a {ate}"
    if de:
        return f"Período: a partir de {de}"
    if ate:
        return f"Período: até {ate}"
    return "Período: todas as datas"


def entregar_arquivo(request, formato, tabela, csv_cabecalhos, csv_linhas):
    """Entrega o relatório inteiro (nunca só a página da tela) no formato pedido: "csv" (as colunas e linhas de CSV, com vírgula decimal e sem "R$", que o Excel em português lê como
    número), "xlsx" (Excel, com números e datas de verdade) ou "pdf" (A4 na horizontal). O nome do arquivo leva a data (clientes_2026-10-08.pdf) e cada exportação fica registrada na
    Atividade (quem, quando, qual relatório, formato, quantas linhas; o conteúdo não). Se a biblioteca do formato não estiver instalada neste computador, volta para a tela do relatório
    com uma mensagem clara em vez de uma página de erro."""
    usuario = _usuario(request)
    nome = exportacao.nome_do_arquivo(tabela.arquivo, formato)
    if formato == "csv":
        resposta = csv_response(csv_cabecalhos, csv_linhas, nome)
    else:
        try:
            if formato == "xlsx":
                conteudo, tipo = exportacao.gerar_xlsx(tabela, dados_da_empresa(), usuario or ""), exportacao.XLSX_TIPO
            else:
                conteudo, tipo = exportacao.gerar_pdf(tabela, dados_da_empresa(), usuario or ""), exportacao.PDF_TIPO
        except exportacao.BibliotecaAusente as erro:
            logger.error("[ATIVIDADE] Exportação em %s não gerada para %s: falta a biblioteca %s neste computador (rode Ferramentas\\Preparar Ambiente.bat).",
                         NOMES_DOS_FORMATOS[formato], usuario, erro)
            voltar = [(chave, valor) for chave, valor in request.query_params.multi_items() if chave not in ("formato", "msg", "tipo", "sig")]
            return redirect_msg(request.url.path + ("?" + urlencode(voltar) if voltar else ""),
                                f"Não foi possível gerar o arquivo em {NOMES_DOS_FORMATOS[formato]}: falta uma peça do programa ({erro}) neste computador. "
                                "Peça a quem cuida do sistema para rodar o Preparar Ambiente; o CSV continua funcionando.", "danger")
        resposta = Response(content=conteudo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"'})
    # a pessoa vem logo depois de "Exportação em X por": o nome do relatório (que pode ter " por " dentro, como "Contratos por período") só aparece depois dos dois-pontos
    logger.warning('[ATIVIDADE] Exportação em %s por %s: relatório "%s"%s, %s, arquivo %s.', NOMES_DOS_FORMATOS[formato], usuario, tabela.titulo,
                   (" (" + "; ".join(tabela.filtros)[:400] + ")") if tabela.filtros else "", plural(tabela.quantidade(), "linha", "linhas"), nome)
    return resposta


def dados_da_empresa():
    """Nome, CNPJ, endereço e telefone de Configurações → Dados da empresa, para o cabeçalho das telas de relatório (os arquivos CSV não levam). Campo em branco fica
    de fora; sem nenhum dado salvo, devolve None e a tela não mostra cabeçalho."""
    conn = get_connection()
    try:
        config = {r["chave"]: (r["valor"] or "").strip() for r in conn.execute("SELECT chave, valor FROM config WHERE chave LIKE 'empresa_%'").fetchall()}
    finally:
        conn.close()
    telefone = config.get("empresa_telefone", "")
    # com 8 a 13 números é um telefone de verdade e sai no formato do sistema; qualquer outro texto (um ramal, por exemplo) sai como foi digitado
    chave, ddd, local, nota = partes_telefone(telefone) if 8 <= sum(c.isdigit() for c in telefone) <= 13 else (None, None, "", None)
    empresa = {"nome": config.get("empresa_nome", ""), "cnpj": config.get("empresa_cnpj", ""), "endereco": config.get("empresa_endereco", ""),
               "telefone": formatar_telefone(ddd, local, nota) if chave else telefone}
    return empresa if any(empresa.values()) else None


def _tela_da_tabela(request, ctx):
    """Mostra a tela de relatório em tabela (relatorio_tabela.html) com o cabeçalho da empresa."""
    from app.main import templates
    ctx["empresa"] = dados_da_empresa()
    return templates.TemplateResponse(request, "relatorio_tabela.html", ctx)


@router.get("", response_class=HTMLResponse)
def index(request: Request):
    from app.main import templates
    ctx = base_ctx(request, "relatorios")
    return templates.TemplateResponse(request, "relatorios.html", ctx)


COLUNAS_DOS_CLIENTES = [("Nome", "texto"), ("Tipo", "texto"), ("CPF/CNPJ", "texto"), ("Cidade", "texto"), ("Situação", "texto"), ("Restrição", "texto"),
                        ("Motivo da restrição", "texto"), ("Telefone(s)", "texto"), ("Último contrato", "data"), ("Contratos", "inteiro")]


@ate_alguem_gravar
def _clientes_do_relatorio(conn, onde):
    return conn.execute(
        f"""SELECT c.id, c.nome, c.apelido, c.nome_original, c.tipo_pessoa, c.cpf_cnpj, c.cidade, c.ativo, c.restricao, c.restricao_motivo,
                  l.ultimo_contrato, COALESCE(l.n_locacoes, 0) n_locacoes
           FROM clientes c LEFT JOIN (SELECT cliente_id, MAX(data_evento) ultimo_contrato, COUNT(*) n_locacoes FROM locacoes GROUP BY cliente_id) l ON l.cliente_id = c.id
           WHERE {onde} ORDER BY c.nome""").fetchall()


@router.get("/clientes")
def clientes(request: Request, formato: str = "html", pagina: int = 1, situacao: str = "todos", restricao: str = "todos", busca: str = ""):
    situacao, restricao = _escolha(situacao, SITUACOES_DO_CLIENTE, "todos"), _escolha(restricao, RESTRICOES_DO_CLIENTE, "todos")
    busca = " ".join(busca.split())[:200]
    onde = ["1 = 1"]
    if situacao != "todos":
        onde.append("c.ativo = " + ("1" if situacao == "ativos" else "0"))
    if restricao != "todos":
        onde.append("c.restricao = " + ("1" if restricao == "com" else "0"))
    onde = " AND ".join(onde)
    conn = get_connection()
    rows = _clientes_do_relatorio(conn, onde)
    telefones = telefones_cadastrados(conn)
    conn.close()
    if busca:        # a busca olha todas as colunas (ver relatorios_dados.cliente_combina_com_a_busca); a lista é pequena (alguns milhares), então o filtro é feito aqui
        rows = [r for r in rows if relatorios_dados.cliente_combina_com_a_busca({**dict(r), "telefones": " / ".join(telefones.get(r["id"], []))}, busca)]
    total = len(rows)
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    if formato not in FORMATOS_DE_ARQUIVO:                       # o arquivo vai inteiro; só a tela é paginada
        rows = rows[(pagina - 1) * PAGE_SIZE:pagina * PAGE_SIZE]
    filtrado = bool(busca) or (situacao, restricao) != ("todos", "todos")
    vazio = _vazio(filtrado, "Nenhum cliente com esses filtros. Mude a situação ou a restrição, ou clique em Limpar filtros.", "Ainda não há clientes cadastrados.")
    if busca:
        vazio = f"Nenhum cliente encontrado para \"{busca}\" com esses filtros. Mude o texto da busca, a situação ou a restrição, ou clique em Limpar filtros."
    dados = [(r["nome"], r["tipo_pessoa"], r["cpf_cnpj"], r["cidade"], "Ativo" if r["ativo"] else "Inativo", "Sim" if r["restricao"] else "Não", r["restricao_motivo"],
              " / ".join(telefones.get(r["id"], [])), r["ultimo_contrato"], r["n_locacoes"]) for r in rows]
    if formato in FORMATOS_DE_ARQUIVO:
        tabela = exportacao.Tabela("Clientes", COLUNAS_DOS_CLIENTES, dados, "clientes", vazio=vazio,
                                   filtros=([f"Busca: {busca}"] if busca else []) + [f"Situação: {_rotulo(SITUACOES_DO_CLIENTE, situacao)}", f"Restrição: {_rotulo(RESTRICOES_DO_CLIENTE, restricao)}"])
        return entregar_arquivo(request, formato, tabela, [nome for nome, _ in COLUNAS_DOS_CLIENTES], [(*d[:8], fmt_data(d[8]) if d[8] else "", d[9]) for d in dados])
    filtros = {"busca": busca, "situacao": situacao, "restricao": restricao}
    ctx = base_ctx(request, "relatorios")
    ctx.update({"titulo": "Clientes", "titulo_da_aba": "Relatório de clientes",     # a aba não pode repetir a da lista de clientes (PAD-08); o título na tela, o cartão e os arquivos seguem "Clientes"
                "colunas": [nome for nome, _ in COLUNAS_DOS_CLIENTES], "colunas_num": ["Contratos"],
                "linhas": [(d[0], d[1], d[2] or "—", d[3] or "—", d[4], d[5], d[6] or "—", d[7] or "—", fmt_data(d[8]), d[9]) for d in dados],
                "campos": [{"nome": "busca", "rotulo": "Buscar", "valor": busca, "dica": "nome, CPF/CNPJ, cidade, telefone, motivo da restrição, data..."},
                           {"nome": "situacao", "rotulo": "Situação", "valor": situacao, "opcoes": SITUACOES_DO_CLIENTE},
                           {"nome": "restricao", "rotulo": "Restrição", "valor": restricao, "opcoes": RESTRICOES_DO_CLIENTE}],
                "limpar": "/relatorios/clientes" if filtrado else None, "vazio": vazio,
                "export": _url_do_arquivo("/relatorios/clientes", **filtros),
                "total": total, "pagina": pagina, "total_paginas": max(1, -(-total // PAGE_SIZE)), "base_qs": _consulta_das_paginas(filtros)})
    return _tela_da_tabela(request, ctx)


def _filtro_dos_contratos(inicio="", fim="", cliente="", situacao="", pagamento=""):
    """O WHERE (e os valores) do relatório de contratos: o período (pela data do contrato), parte do nome, apelido ou CPF/CNPJ do cliente, a situação do contrato (a definição
    única, status_efetivo_sql) e o pagamento. Filtro em branco não filtra."""
    where = ["1=1"]
    params = []
    if inicio:
        where.append("l.data_evento >= ?")
        params.append(inicio)
    if fim:
        where.append("l.data_evento <= ?")
        params.append(fim)
    if cliente:
        barra = chr(92)
        parte = "%" + cliente.replace(barra, barra * 2).replace("%", barra + "%").replace("_", barra + "_") + "%"
        where.append(f"(c.nome LIKE ? ESCAPE '{barra}' OR c.apelido LIKE ? ESCAPE '{barra}' OR c.cpf_cnpj LIKE ? ESCAPE '{barra}' "
                     f"OR {sem_pontuacao_sql('c.cpf_cnpj')} LIKE ?)")           # CPF/CNPJ digitado com ou sem pontos acha do mesmo jeito
        params += [parte, parte, parte, digitos_da_busca(cliente)]
    if situacao:
        where.append(f"({status_efetivo_sql('l')}) = ?")
        params.append(situacao)
    if pagamento:
        where.append("l.status_financeiro = ?")
        params.append(pagamento)
    return " AND ".join(where), params


def contar_locacoes_periodo(conn, inicio="", fim="", cliente="", situacao="", pagamento=""):
    where, params = _filtro_dos_contratos(inicio, fim, cliente, situacao, pagamento)
    return conn.execute(f"SELECT COUNT(*) FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id WHERE {where}", params).fetchone()[0]


def linhas_locacoes_periodo(conn, inicio="", fim="", limite=None, deslocamento=0, data_crua=False, cliente="", situacao="", pagamento=""):
    """Linhas do documento "Contratos por período", com as MESMAS regras da lista de Contratos: o número
    do contrato (ou o original/do sistema), a situação do contrato numa só definição (status_efetivo_sql),
    o financeiro por extenso e o valor a mostrar (o realizado, quando o contrato já foi devolvido — ver
    valor_exibicao_locacao). Assim a tela, o CSV e a lista sempre batem. Retorna [(data, cliente, número,
    situação, financeiro, valor)], com o valor ainda numérico (None nas locações antigas, sem valor).
    `limite` e `deslocamento` cortam uma página (a tela); sem `limite` vem tudo (o arquivo). `data_crua` devolve a data como está no banco (AAAA-MM-DD), para o Excel.
    `cliente`, `situacao` e `pagamento` filtram (ver _filtro_dos_contratos).
    A última lista pedida fica guardada (só ela, que pode ter milhares de linhas) enquanto ninguém grava e o minuto não muda, porque a situação depende da hora: é a mesma lista a cada página
    e no arquivo. Quem recebe só lê."""
    ultima = lembrar(conn, "ultima_lista_de_contratos", dict)
    pedido = (datetime.now().strftime("%Y-%m-%d %H:%M"), inicio, fim, limite, deslocamento, data_crua, cliente, situacao, pagamento)
    if pedido not in ultima:
        linhas = _ler_linhas_locacoes_periodo(conn, inicio, fim, limite, deslocamento, data_crua, cliente, situacao, pagamento)
        ultima.clear()
        ultima[pedido] = linhas
    return ultima[pedido]


def _ler_linhas_locacoes_periodo(conn, inicio, fim, limite, deslocamento, data_crua, cliente, situacao, pagamento):
    where, params = _filtro_dos_contratos(inicio, fim, cliente, situacao, pagamento)
    corte = ""
    if limite is not None:
        corte = " LIMIT ? OFFSET ?"
        params = params + [limite, deslocamento]
    # com período, poucos contratos: a situação é calculada em cada um; sem ele é o histórico inteiro, e as somas de todos saem de uma vez (SQL_SALDOS)
    saldos, juncao, situacao_sql = ("", "", status_efetivo_sql("l")) if inicio or fim else (f"WITH {SQL_SALDOS}", "LEFT JOIN saldos s ON s.locacao_id = l.id", status_efetivo_sql("l", saldos="s"))
    rows = conn.execute(
        f"""{saldos} SELECT l.id, l.data_evento, l.numero_contrato, l.numero_original, l.numero_sistema, l.origem, l.status_operacional, l.encerramento_automatico, l.status_financeiro,
                   l.valor_total, c.nome AS cliente_nome, ({situacao_sql}) AS status_efetivo
            FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id {juncao}
            WHERE {where} ORDER BY l.data_evento DESC NULLS LAST, l.id DESC{corte}""",
        params,
    ).fetchall()
    valores = valores_de_exibicao(conn, rows)       # o valor mostrado de cada contrato, de uma vez (não contrato a contrato)
    return [
        (
            (r["data_evento"] if data_crua else fmt_data(r["data_evento"])), r["cliente_nome"] or "—",
            numero_do_contrato(r),
            STATUS_LABELS.get(r["status_efetivo"], (r["status_operacional"],))[0],
            FINANCEIRO_LABELS.get(r["status_financeiro"], r["status_financeiro"]),
            valores[r["id"]],
        )
        for r in rows
    ]


def totais_dos_contratos(linhas):
    """Os totais de uma lista de linhas_locacoes_periodo: quantos contratos, o valor total (só dos que têm valor), quantos estão sem valor e, por situação do contrato, quantos, quanto e
    quantos desses têm valor. {"quantidade", "valor", "com_valor", "sem_valor", "por_situacao": [(situação, quantidade, valor, com_valor)]} — as situações na ordem da lista de
    Contratos, e só as que têm contrato."""
    com_valor = [l[5] for l in linhas if l[5] is not None]
    por_situacao = {}
    for l in linhas:
        g = por_situacao.setdefault(l[3], [0, []])
        g[0] += 1
        if l[5] is not None:
            g[1].append(l[5])
    ordem = [rotulo for _chave, (rotulo, _pill) in STATUS_LABELS.items()]
    situacoes = sorted(por_situacao, key=lambda r: (ordem.index(r) if r in ordem else len(ordem), r))
    return {"quantidade": len(linhas), "valor": somar(com_valor), "com_valor": len(com_valor), "sem_valor": len(linhas) - len(com_valor),
            "por_situacao": [(r, por_situacao[r][0], somar(por_situacao[r][1]), len(por_situacao[r][1])) for r in situacoes]}


def _tabela_dos_contratos(linhas, inicio, fim, filtros_extras=(), vazio=""):
    """"Contratos por período" para o Excel e o PDF (a data crua do banco e o valor como número): a lista com o total no fim e o resumo por situação do contrato como seção.
    Contrato migrado da planilha antiga não tem valor: a célula fica em branco e a nota explica."""
    colunas = [("Data", "data"), ("Cliente", "texto"), ("Número", "texto"), ("Situação", "texto"), ("Financeiro", "texto"), ("Valor", "moeda")]
    t = totais_dos_contratos(linhas)
    notas = []
    if t["sem_valor"]:
        notas.append(f"{plural(t['sem_valor'], 'contrato', 'contratos')} sem valor registrado (contratos migrados da planilha antiga, que não tinha o valor): a célula do valor fica em branco e o total soma só os que têm valor.")
    rodape = ("Total", plural(t['quantidade'], 'contrato', 'contratos'), None, None, None, t["valor"] if t["com_valor"] else None) if linhas else None
    resumo = exportacao.Secao("Resumo por situação do contrato", [("Situação do contrato", "texto"), ("Contratos", "inteiro"), ("Valor", "moeda")],
                              [(r, n, v if com_valor else None) for r, n, v, com_valor in t["por_situacao"]],
                              rodape=("Total", t["quantidade"], t["valor"] if t["com_valor"] else None) if linhas else None,
                              vazio="Nenhum contrato para resumir.")
    return exportacao.Tabela("Contratos por período", colunas, linhas, "contratos", rodape=rodape, filtros=[_texto_do_periodo(inicio, fim), *filtros_extras], notas=notas,
                             secoes=[resumo], vazio=vazio, registros=len(linhas))


def _milhar(n):
    return f"{int(n):,}".replace(",", ".")


@router.get("/locacoes")
def locacoes(request: Request, inicio: str = "", fim: str = "", formato: str = "html", pagina: int = 1, cliente: str = "", situacao: str = "", pagamento: str = ""):
    inicio, fim, cliente = data_do_filtro(inicio), data_do_filtro(fim), cliente.strip()
    situacao, pagamento = _escolha(situacao, SITUACOES_DO_CONTRATO, ""), _escolha(pagamento, PAGAMENTOS_DO_CONTRATO, "")
    conn = get_connection()
    linhas = linhas_locacoes_periodo(conn, inicio, fim, data_crua=(formato in ("xlsx", "pdf")), cliente=cliente, situacao=situacao, pagamento=pagamento)      # tudo: os totais são do filtro inteiro
    conn.close()
    total = len(linhas)
    filtrado = bool(inicio or fim or cliente or situacao or pagamento)
    vazio = _vazio(filtrado, "Nenhum contrato encontrado com esses filtros. Amplie o período ou clique em Limpar filtros.", "Ainda não há contratos cadastrados.")
    colunas = ["Data", "Cliente", "Número", "Situação", "Financeiro", "Valor"]
    if formato in FORMATOS_DE_ARQUIVO:
        # no CSV o valor vai com vírgula decimal e sem "R$", para o Excel em português ler como número
        linhas_csv = [(*l[:5], "" if l[5] is None else f"{l[5]:.2f}".replace(".", ",")) for l in linhas] if formato == "csv" else []
        extras = [f"{rotulo}: {valor}" for rotulo, valor in (("Cliente", cliente), ("Situação", _rotulo(SITUACOES_DO_CONTRATO, situacao) if situacao else ""),
                                                            ("Pagamento", _rotulo(PAGAMENTOS_DO_CONTRATO, pagamento) if pagamento else "")) if valor]
        return entregar_arquivo(request, formato, _tabela_dos_contratos(linhas, inicio, fim, extras, vazio), colunas, linhas_csv)
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    t = totais_dos_contratos(linhas)
    resumo = [("Contratos", _milhar(t["quantidade"])), ("Valor total", fmt_moeda(t["valor"]) if t["com_valor"] else "—")]
    if t["sem_valor"]:
        resumo.append(("Sem valor registrado", plural(t['sem_valor'], 'contrato', 'contratos')))
    resumo += [(rotulo, _milhar(n)) for rotulo, n, _valor, _com_valor in t["por_situacao"]]
    filtros = {"inicio": inicio, "fim": fim, "cliente": cliente, "situacao": situacao, "pagamento": pagamento}
    ctx = base_ctx(request, "relatorios")
    ctx.update({
        "titulo": "Contratos por período", "periodo": True, "inicio": inicio, "fim": fim,
        "campos": [{"nome": "cliente", "rotulo": "Cliente", "valor": cliente, "dica": "parte do nome, apelido ou CPF/CNPJ"},
                   {"nome": "situacao", "rotulo": "Situação do contrato", "valor": situacao, "opcoes": SITUACOES_DO_CONTRATO},
                   {"nome": "pagamento", "rotulo": "Pagamento", "valor": pagamento, "opcoes": PAGAMENTOS_DO_CONTRATO}],
        "limpar": "/relatorios/locacoes" if filtrado else None, "resumo": resumo, "vazio": vazio,
        "colunas": colunas, "colunas_num": ["Valor"],
        "linhas": [(*l[:5], fmt_moeda(l[5])) for l in linhas[(pagina - 1) * PAGE_SIZE:pagina * PAGE_SIZE]],
        "rodape": ["Total do filtro (todas as páginas)", plural(t['quantidade'], 'contrato', 'contratos'), "", "", "", fmt_moeda(t["valor"]) if t["com_valor"] else "—"],
        "export": _url_do_arquivo("/relatorios/locacoes", **filtros),
        "total": total, "pagina": pagina, "total_paginas": max(1, -(-total // PAGE_SIZE)), "base_qs": _consulta_das_paginas(filtros),
    })
    return _tela_da_tabela(request, ctx)


SEM_EQUIPAMENTO = "(sem equipamento no catálogo)"
MINIMO_PARA_LINHA_PROPRIA = 10      # uma descrição sem equipamento com tantas ocorrências (ou mais) ganha a própria linha; as raras somam em "Outros"


@ate_alguem_gravar
def itens_mais_alugados(conn):
    """O ranking de "Equipamentos mais alugados": [(nome, categoria, vezes)], do mais alugado para o menos. `vezes` é o número de CONTRATOS que levaram o equipamento: um contrato
    conta uma vez, mesmo que o equipamento esteja em mais de uma linha dele (remessa, troca do mesmo equipamento). Os itens migrados da planilha que
    nunca foram associados a um equipamento do catálogo (talhadeira, ponteira, martelo rompedor...) NÃO somem do ranking: cada descrição com
    MINIMO_PARA_LINHA_PROPRIA contratos ou mais aparece com a própria linha, marcada SEM_EQUIPAMENTO, e as raras somam em "Outros sem
    equipamento". Nada é mapeado nem alterado nos dados: é só uma forma de mostrar."""
    ranking = [(r["nome"], r["categoria"] or "—", r["c"]) for r in conn.execute(
        """SELECT e.nome, e.categoria, COUNT(DISTINCT li.locacao_id) c FROM locacao_itens li
           JOIN equipamentos e ON e.id = li.equipamento_id
           GROUP BY e.id ORDER BY c DESC""").fetchall()]
    outros, quantas = 0, 0
    for r in conn.execute(
        """SELECT lower(trim(COALESCE(descricao_original, ''))) d, COUNT(DISTINCT locacao_id) c FROM locacao_itens
           WHERE equipamento_id IS NULL GROUP BY d ORDER BY c DESC, d""").fetchall():
        if r["c"] >= MINIMO_PARA_LINHA_PROPRIA:
            nome = (r["d"][:1].upper() + r["d"][1:]) if r["d"] else "(descrição em branco)"
            ranking.append((nome, SEM_EQUIPAMENTO, r["c"]))
        else:
            outros += r["c"]
            quantas += 1
    if outros:
        ranking.append((f"Outros sem equipamento ({quantas} descrições)", SEM_EQUIPAMENTO, outros))
    return sorted(ranking, key=lambda linha: -linha[2])


VAZIO_DOS_MAIS_ALUGADOS = "Ainda não há equipamentos em contratos. O ranking aparece quando houver contratos com itens."
NOTA_DA_CONTAGEM = "\"Vezes alugado\" é o número de contratos: cada contrato conta uma vez por equipamento, mesmo que ele apareça em mais de uma linha (remessa ou troca do mesmo equipamento)."


@router.get("/equipamentos-mais-alugados")
def equipamentos_mais_alugados(request: Request, formato: str = "html"):
    conn = get_connection()
    rows = itens_mais_alugados(conn)
    conn.close()
    sem_equipamento = (f"As linhas marcadas {SEM_EQUIPAMENTO} são itens migrados da planilha antiga que não foram associados a um equipamento do "
                       "catálogo (cada descrição com 10 contratos ou mais tem a sua linha; as raras somam em \"Outros sem equipamento\").")
    if formato in FORMATOS_DE_ARQUIVO:
        colunas = [("Equipamento", "texto"), ("Categoria", "texto"), ("Vezes alugado", "inteiro")]
        notas = [NOTA_DA_CONTAGEM] + ([sem_equipamento] if any(r[1] == SEM_EQUIPAMENTO for r in rows) else [])
        return entregar_arquivo(request, formato, exportacao.Tabela("Equipamentos mais alugados", colunas, rows, "equipamentos_mais_alugados", vazio=VAZIO_DOS_MAIS_ALUGADOS,
                                                                    notas=notas),
                                [nome for nome, _ in colunas], rows)
    ctx = base_ctx(request, "relatorios")
    ctx.update({"titulo": "Equipamentos mais alugados", "colunas": ["Equipamento", "Categoria", "Vezes alugado"],
                "descricao": f"{NOTA_DA_CONTAGEM} {sem_equipamento}", "vazio": VAZIO_DOS_MAIS_ALUGADOS,
                "linhas": rows,
                "export": "/relatorios/equipamentos-mais-alugados?formato=csv"})
    return _tela_da_tabela(request, ctx)


def _virgula(valor):
    """Valor em reais para o CSV em português: vírgula decimal, sem 'R$' (o Excel lê como número)."""
    return "" if valor is None else f"{valor:.2f}".replace(".", ",")


def linhas_inadimplencia(conn, hoje=None, avisos=None):
    """Quem cobrar: as contas a receber já vencidas (em aberto ou parciais), pelo SALDO que falta — não pelo
    valor cheio — e pelo vencimento atual da conta (que acompanha renovações e mudanças de prazo do contrato),
    com o contrato, os telefones e o WhatsApp do cliente. As mais atrasadas primeiro. Lista de dicts: cliente_id,
    cliente, contrato_id, contrato, descricao, saldo, vencimento, dias_atraso, telefones.

    Uma conta com vencimento que não existe (dado ruim de antes da validação) não derruba o relatório: fica de fora e
    é descrita em `avisos` (uma lista, quando quem chama passa uma)."""
    hoje = hoje or date.today().isoformat()
    linhas, telefones, cadastrados = [], {}, telefones_cadastrados(conn)
    for c in conn.execute(
        f"""SELECT cr.id, cr.cliente_id, cr.descricao, cr.valor, cr.valor_pago, cr.vencimento, cr.locacao_id,
                  cl.nome AS cliente, {numero_do_contrato_sql("l")} AS contrato
           FROM contas_receber cr JOIN clientes cl ON cl.id = cr.cliente_id LEFT JOIN locacoes l ON l.id = cr.locacao_id
           WHERE cr.status IN ('aberto', 'parcial') AND cr.vencimento < ?""",
        (hoje,),
    ).fetchall():
        saldo = reais(centavos(c["valor"]) - centavos(c["valor_pago"]))
        if saldo <= 0:
            continue
        vencimento = data_do_banco(c["vencimento"])
        if vencimento is None:
            if avisos is not None:
                avisos.append(f'Conta a receber de {c["cliente"]} ({fmt_moeda(saldo)}), vencimento "{c["vencimento"]}"')
            continue
        if c["cliente_id"] not in telefones:
            telefones[c["cliente_id"]] = telefones_do_cliente(conn, c["cliente_id"], cadastrados)
        linhas.append({
            "cliente_id": c["cliente_id"], "cliente": c["cliente"], "contrato_id": c["locacao_id"], "contrato": c["contrato"],
            "descricao": c["descricao"], "saldo": saldo, "vencimento": c["vencimento"],
            "dias_atraso": (date.fromisoformat(hoje) - vencimento).days,
            "telefones": telefones[c["cliente_id"]],
        })
    return sorted(linhas, key=lambda l: (-l["dias_atraso"], -centavos(l["saldo"]), l["cliente"]))


DESCRICAO_DA_INADIMPLENCIA = "Contas vencidas pelo saldo que falta receber e pelo vencimento atual da conta (renovar o contrato move o vencimento)."
VAZIO_DA_INADIMPLENCIA = ("Nenhuma conta vencida: todas as contas a receber lançadas no sistema estão em dia (ou ainda não há contas lançadas). "
                          "Veja abaixo os contratos antigos da planilha com pagamento pendente.")
TITULO_DOS_ANTIGOS = "Contratos antigos com pagamento pendente"
COLUNAS_DOS_ANTIGOS = [("Cliente", "texto"), ("Contrato", "texto"), ("Data do contrato", "data"), ("Situação", "texto"), ("Telefone", "texto"), ("WhatsApp", "link")]
VAZIO_DOS_ANTIGOS = "Nenhum contrato antigo com pagamento pendente."


def _notas_dos_avisos(avisos):
    """O aviso de lançamentos com data inválida (que ficaram fora da conta) como nota do Excel/PDF; a tela mostra o mesmo aviso em destaque."""
    if not avisos:
        return []
    return [f"{plural(len(avisos), 'lançamento com data inválida ficou', 'lançamentos com data inválida ficaram')} de fora desta conta: " + "; ".join(avisos[:10]) + (f"; e mais {len(avisos) - 10}." if len(avisos) > 10 else ".")]


def _secao_dos_antigos(antigos):
    """A seção "Contratos antigos com pagamento em aberto" da Inadimplência, para o Excel e o PDF (valores crus)."""
    linhas = [(a["cliente"], a["contrato"], a["data"], FINANCEIRO_LABELS.get(a["status"], a["status"]), " / ".join(t["texto"] for t in a["telefones"]),
               [t["whatsapp"] for t in a["telefones"] if t["whatsapp"]]) for a in antigos]
    return exportacao.Secao(TITULO_DOS_ANTIGOS, COLUNAS_DOS_ANTIGOS, linhas, vazio=VAZIO_DOS_ANTIGOS, notas=[_descricao_dos_antigos(antigos)], aba="Contratos antigos pendentes")


def _descricao_dos_antigos(antigos):
    por_situacao = {}
    for a in antigos:
        por_situacao[a["status"]] = por_situacao.get(a["status"], 0) + 1
    contagem = ", ".join(f"{FINANCEIRO_LABELS[k]}: {_milhar(por_situacao[k])}" for k in relatorios_dados.SITUACOES_DE_PAGAMENTO_EM_ABERTO if k in por_situacao)
    return ("Contratos da planilha antiga marcados com pagamento pendente" + (f" ({contagem})" if contagem else "") + ". Eles não têm valor registrado, por isso não há total em R$. "
            "Os mais recentes primeiro.")


@router.get("/inadimplencia")
def inadimplencia(request: Request, formato: str = "html", pagina: int = 1):
    conn = get_connection()
    avisos = []
    linhas = linhas_inadimplencia(conn, avisos=avisos)
    antigos = relatorios_dados.contratos_antigos_em_aberto(conn)
    conn.close()
    total = reais(sum(centavos(l["saldo"]) for l in linhas))
    if formato in FORMATOS_DE_ARQUIVO:
        colunas = [("Cliente", "texto"), ("Contrato", "texto"), ("Descrição", "texto"), ("Telefone", "texto"), ("WhatsApp", "link"), ("Saldo pendente", "moeda"),
                   ("Vencimento", "data"), ("Dias em atraso", "inteiro")]
        base = [(l["cliente"], l["contrato"] or "", l["descricao"] or "", " / ".join(t["texto"] for t in l["telefones"]),
                 [t["whatsapp"] for t in l["telefones"] if t["whatsapp"]], l["saldo"], l["vencimento"], l["dias_atraso"]) for l in linhas]
        linhas_csv = []
        if formato == "csv":
            # um arquivo só, com uma coluna no fim dizendo de onde veio a linha; o saldo vai com vírgula decimal e sem "R$" e o vencimento por extenso
            linhas_csv = [(*b[:4], " / ".join(b[4]), _virgula(b[5]), fmt_data(b[6]), b[7], "Conta a receber") for b in base]
            linhas_csv += [(a["cliente"], a["contrato"], f"Contrato de {fmt_data(a['data'])}: {FINANCEIRO_LABELS.get(a['status'], a['status'])}", " / ".join(t["texto"] for t in a["telefones"]),
                            " / ".join(t["whatsapp"] for t in a["telefones"] if t["whatsapp"]), "", "", "", "Contrato antigo") for a in antigos]
        rodape = ("Total em atraso", plural(len(linhas), 'conta', 'contas'), "", "", None, total, None, None) if linhas else None
        tabela = exportacao.Tabela("Inadimplência", colunas, base, "inadimplencia", rodape=rodape, notas=[DESCRICAO_DA_INADIMPLENCIA] + _notas_dos_avisos(avisos),
                                   secoes=[_secao_dos_antigos(antigos)], vazio=VAZIO_DA_INADIMPLENCIA)
        return entregar_arquivo(request, formato, tabela, [nome for nome, _ in colunas] + ["Origem"], linhas_csv)
    ctx = base_ctx(request, "relatorios")
    mostrados = antigos[:LINHAS_DA_SECAO_NA_TELA]
    aviso_do_corte = f" A tela mostra os {LINHAS_DA_SECAO_NA_TELA} primeiros de {_milhar(len(antigos))}; o CSV, o Excel e o PDF trazem todos." if len(antigos) > LINHAS_DA_SECAO_NA_TELA else ""
    da_pagina, pagina, total_paginas = _fatia_da_pagina(linhas, pagina)       # a tela mostra uma página das contas vencidas; o total do rodapé e os arquivos são da lista inteira
    ctx.update({
        "titulo": "Inadimplência", "avisos": avisos,
        "total": len(linhas), "pagina": pagina, "total_paginas": total_paginas, "base_qs": "",
        "descricao": f"{DESCRICAO_DA_INADIMPLENCIA} Clique no telefone com WhatsApp para abrir a conversa.",
        "vazio": VAZIO_DA_INADIMPLENCIA,
        "colunas": ["Cliente", "Contrato", "Descrição", "Telefone", "WhatsApp", "Saldo pendente", "Vencimento", "Dias em atraso"],
        "colunas_num": ["Saldo pendente", "Dias em atraso"],
        "linhas": [(
            {"texto": l["cliente"], "href": f"/clientes/{l['cliente_id']}"},
            {"texto": l["contrato"], "href": f"/locacoes/{l['contrato_id']}"} if l["contrato_id"] and l["contrato"] else "—",
            l["descricao"] or "—",
            {"links": [{"texto": t["texto"]} for t in l["telefones"]]},
            {"links": [{"texto": "Abrir conversa", "href": t["whatsapp"], "externo": True} for t in l["telefones"] if t["whatsapp"]]},
            fmt_moeda(l["saldo"]), fmt_data(l["vencimento"]), l["dias_atraso"]) for l in da_pagina],
        "rodape": ["Total em atraso", plural(len(linhas), 'conta', 'contas'), "", "", "", fmt_moeda(total), "", ""],
        "secoes": [_secao_da_tela(
            f"{TITULO_DOS_ANTIGOS} ({_milhar(len(antigos))})", _descricao_dos_antigos(antigos) + aviso_do_corte,
            [nome for nome, _ in COLUNAS_DOS_ANTIGOS], [],
            [({"texto": a["cliente"], "href": f"/clientes/{a['cliente_id']}"} if a["cliente_id"] else a["cliente"], {"texto": a["contrato"], "href": f"/locacoes/{a['contrato_id']}"},
              fmt_data(a["data"]), FINANCEIRO_LABELS.get(a["status"], a["status"]), {"links": [{"texto": t["texto"]} for t in a["telefones"]]},
              {"links": [{"texto": "Abrir conversa", "href": t["whatsapp"], "externo": True} for t in a["telefones"] if t["whatsapp"]]}) for a in mostrados],
            vazio=VAZIO_DOS_ANTIGOS)],
        "export": "/relatorios/inadimplencia?formato=csv",
    })
    return _tela_da_tabela(request, ctx)


VAZIO_DO_FATURAMENTO = ("Ainda não há devoluções cobradas no sistema. O faturamento nasce na devolução dos equipamentos dos contratos feitos aqui; "
                        "os contratos antigos da planilha não têm valor e não entram nesta conta.")
VAZIO_DO_FATURAMENTO_NO_PERIODO = ("Nenhuma devolução cobrada neste período. Amplie as datas ou limpe o filtro. Lembre que o faturamento nasce na devolução dos equipamentos "
                                   "e que os contratos antigos da planilha não têm valor e não entram nesta conta.")


@router.get("/faturamento")
def faturamento(request: Request, inicio: str = "", fim: str = "", formato: str = "html"):
    inicio, fim = data_do_filtro(inicio), data_do_filtro(fim)
    conn = get_connection()
    avisos = []     # lançamentos com data inválida: ficam fora da conta e são listados no aviso da tela
    meses = faturamento_por_mes(conn, inicio, fim, avisos)
    conn.close()
    total_faturado = reais(sum(centavos(m["faturado"]) for m in meses))
    total_recebido = reais(sum(centavos(m["recebido"]) for m in meses))
    colunas = ["Mês", "Devoluções", "Contratos", "Faturado", "Recebido no caixa"]
    descricao = ("Faturado = o que foi cobrado nas devoluções do mês (pela data da devolução, seguindo os dias reais e os preços "
                 "combinados; contratos em cortesia ou não aplicáveis ficam de fora). Recebido = entradas do caixa no mês.")
    vazio = VAZIO_DO_FATURAMENTO_NO_PERIODO if (inicio or fim) else VAZIO_DO_FATURAMENTO
    if formato in FORMATOS_DE_ARQUIVO:
        tipos = ["texto", "inteiro", "inteiro", "moeda", "moeda"]
        linhas_arquivo = [(m["rotulo"], m["devolucoes"], m["contratos"], m["faturado"], m["recebido"]) for m in meses]
        linhas_csv = [(*b[:3], _virgula(b[3]), _virgula(b[4])) for b in linhas_arquivo] if formato == "csv" else []
        rodape = ("Total", sum(m["devolucoes"] for m in meses), None, total_faturado, total_recebido) if meses else None
        tabela = exportacao.Tabela("Faturamento por mês", list(zip(colunas, tipos)), linhas_arquivo, "faturamento_por_mes", rodape=rodape, vazio=vazio,
                                   filtros=[_texto_do_periodo(inicio, fim)], notas=[descricao] + _notas_dos_avisos(avisos))
        return entregar_arquivo(request, formato, tabela, colunas, linhas_csv)
    ctx = base_ctx(request, "relatorios")
    ctx.update({
        "titulo": "Faturamento por mês", "periodo": True, "inicio": inicio, "fim": fim, "avisos": avisos,
        "descricao": descricao, "vazio": vazio,
        "colunas": colunas, "colunas_num": ["Devoluções", "Contratos", "Faturado", "Recebido no caixa"],
        "linhas": [(m["rotulo"], m["devolucoes"], m["contratos"], fmt_moeda(m["faturado"]), fmt_moeda(m["recebido"])) for m in meses],
        "rodape": ["Total", sum(m["devolucoes"] for m in meses), "", fmt_moeda(total_faturado), fmt_moeda(total_recebido)],
        "export": _url_do_arquivo("/relatorios/faturamento", inicio=inicio, fim=fim),
    })
    return _tela_da_tabela(request, ctx)


@router.get("/faturamento-equipamentos")
def faturamento_equipamentos(request: Request, inicio: str = "", fim: str = "", formato: str = "html"):
    inicio, fim = data_do_filtro(inicio), data_do_filtro(fim)
    conn = get_connection()
    linhas = faturamento_por_equipamento(conn, inicio, fim)
    conn.close()
    total = reais(sum(centavos(l["faturado"]) for l in linhas))
    pecas = sum(l["pecas"] or 0 for l in linhas)
    colunas = ["Equipamento", "Categoria", "Contratos", "Peças devolvidas", "Faturado", "% do total"]
    descricao = ("O que cada equipamento rendeu nas devoluções do período, com o valor SÓ dele (pelos dias reais e pelos preços combinados). Cada acessório vem na sua linha, e o que o "
                 "contrato soma por cima das máquinas (frete, acréscimos e descontos), os dias das peças trocadas por outro equipamento (a troca cobra os dias da peça que saiu junto com a "
                 "primeira cobrança da que entrou) e os ajustes de valor digitados à mão aparecem em linhas à parte, no fim. A soma de tudo é o mesmo total do faturamento por mês.")
    vazio = VAZIO_DO_FATURAMENTO_NO_PERIODO if (inicio or fim) else VAZIO_DO_FATURAMENTO
    if formato in FORMATOS_DE_ARQUIVO:
        tipos = ["texto", "texto", "inteiro", "inteiro", "moeda", "percentual"]
        linhas_arquivo = [(l["nome"], l["categoria"], l["contratos"], l["pecas"], l["faturado"], l["percentual"]) for l in linhas]
        linhas_csv = [(*b[:3], "" if b[3] is None else b[3], _virgula(b[4]), f"{b[5]:.1f}".replace(".", ",")) for b in linhas_arquivo] if formato == "csv" else []
        rodape = ("Total", "", None, pecas, total, 100.0) if linhas else None
        tabela = exportacao.Tabela("Faturamento por equipamento", list(zip(colunas, tipos)), linhas_arquivo, "faturamento_por_equipamento", rodape=rodape, vazio=vazio,
                                   filtros=[_texto_do_periodo(inicio, fim)], notas=[descricao])
        return entregar_arquivo(request, formato, tabela, colunas, linhas_csv)
    ctx = base_ctx(request, "relatorios")
    ctx.update({
        "titulo": "Faturamento por equipamento", "periodo": True, "inicio": inicio, "fim": fim,
        "descricao": descricao, "vazio": vazio,
        "colunas": colunas, "colunas_num": ["Contratos", "Peças devolvidas", "Faturado", "% do total"],
        "linhas": [(l["nome"], l["categoria"] or "—", l["contratos"], "—" if l["pecas"] is None else l["pecas"], fmt_moeda(l["faturado"]),
                    f"{l['percentual']:.1f}%".replace(".", ",")) for l in linhas],
        "rodape": ["Total", "", "", pecas, fmt_moeda(total), "100%" if linhas else ""],
        "export": _url_do_arquivo("/relatorios/faturamento-equipamentos", inicio=inicio, fim=fim),
    })
    return _tela_da_tabela(request, ctx)
