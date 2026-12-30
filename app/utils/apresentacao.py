"""Como o sistema mostra as coisas: formatação de moeda e datas (filtros dos templates e dos CSV), rótulos em português dos status, endereço de rede local, filtros
de período, mensagens (flash), ordenação de tabelas, leitura do log de atividade e o contexto comum de todas as páginas (base_ctx). Fica aqui, e não em
app/main.py, para que qualquer módulo — e os testes — use sem carregar o aplicativo inteiro.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
from datetime import date, timedelta
from fastapi.responses import RedirectResponse
from pathlib import Path
from urllib.parse import urlencode

from app.database import get_connection, leitura_somente


# O número que identifica um contrato: o do contrato, senão o que veio da planilha antiga, senão o que o sistema deu (LOC-000123). É UMA regra só — telas, buscas,
# relatórios e mensagens usam estas duas funções, e nenhuma escreve a ordem por conta própria. Sem nenhum dos três, as telas mostram um traço.
CAMPOS_DO_NUMERO = ("numero_contrato", "numero_original", "numero_sistema")
SEM_NUMERO = "—"


def numero_do_contrato(contrato, vazio=SEM_NUMERO):
    """O número do contrato para mostrar (filtro `numero_do_contrato` dos templates também). `contrato` é uma linha do banco, um dicionário ou None."""
    chaves = contrato.keys() if hasattr(contrato, "keys") else ()
    for campo in CAMPOS_DO_NUMERO:
        if campo in chaves and contrato[campo]:
            return contrato[campo]
    return vazio


def numero_do_contrato_sql(alias="l", vazio=None):
    """O mesmo número, como trecho de SQL (`alias` = o apelido da tabela locacoes na consulta; "" se ela não tem apelido). Com `vazio`, o texto que sai quando o
    contrato não tem nenhum dos três; sem `vazio` sai NULL (use onde a ligação com o contrato é opcional, ou para ordenar)."""
    prefixo = f"{alias}." if alias else ""
    campos = [prefixo + c for c in CAMPOS_DO_NUMERO] + ([f"'{vazio}'"] if vazio else [])
    return f"COALESCE({', '.join(campos)})"


# formatação para tela e relatórios (usadas como filtros dos templates e nos CSV): ficam aqui, e não em
# app/main.py, para que qualquer módulo — e os testes — as use sem carregar o aplicativo inteiro
def fmt_moeda(v):
    if v is None:
        return "—"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    s = f"{v:,.2f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return f"R$ {s}"


def fmt_inteiro(v):
    """2500 -> '2.500': o número inteiro com ponto de milhar, como se escreve no Brasil ('—' se não for número)."""
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return "—"
    return f"{n:,}".replace(",", ".")


def fmt_decimal(v, casas=1, inteiro_se_exato=False):
    """50.0 -> '50,0' e 1245.5 -> '1.245,5' (vírgula decimal e ponto de milhar). Com `inteiro_se_exato`, 3.0 vira '3' e 2.5 continua '2,5'."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if inteiro_se_exato and abs(v - round(v)) < 10 ** -casas / 2:
        casas = 0
    return f"{v:,.{casas}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def plural(n, singular, plural_):
    """'1 contrato', '3 contratos', '2.500 clientes': o número (com ponto de milhar) e a palavra no singular só quando é exatamente 1."""
    try:
        um = float(n) == 1
    except (TypeError, ValueError):
        um = False
    return f"{fmt_inteiro(n)} {singular if um else plural_}"


def fmt_data(v):
    if not v:
        return "—"
    s = str(v)
    if len(s) >= 10 and s[4] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s


def fmt_data_hora(v):
    if not v:
        return "—"
    s = str(v)
    try:
        data, hora = s.split(" ")
        return f"{fmt_data(data)} {hora[:5]}"
    except ValueError:
        return s


def intervalo_periodo(periodo, periodo_inicio, periodo_fim):
    """Traduz o filtro de período (relativo a hoje) em um intervalo de datas
    'YYYY-MM-DD' — compartilhado por qualquer filtro de listagem que tenha esse
    seletor (Locações, Contas a receber/pagar), sempre com as mesmas opções
    (hoje/semana/mês/personalizado)."""
    hoje = date.today()
    if periodo == "hoje":
        return hoje.isoformat(), hoje.isoformat()
    if periodo == "semana":
        inicio = hoje - timedelta(days=hoje.weekday())  # segunda-feira desta semana
        fim = inicio + timedelta(days=6)  # domingo
        return inicio.isoformat(), fim.isoformat()
    if periodo == "mes":
        inicio = hoje.replace(day=1)
        prox_mes = date(hoje.year + 1, 1, 1) if hoje.month == 12 else date(hoje.year, hoje.month + 1, 1)
        return inicio.isoformat(), (prox_mes - timedelta(days=1)).isoformat()
    if periodo == "personalizado":
        return (periodo_inicio.strip() or None), (periodo_fim.strip() or None)
    return None, None


def lan_ip() -> str:
    """Descobre o endereço IP deste computador na rede local — o mesmo endereço que
    outros computadores da empresa usam para acessar o sistema pelo navegador.
    Não envia nenhum dado pela rede: só pergunta ao sistema operacional qual seria
    a rota de saída, sem precisar de internet."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def endereco_rede_local(request) -> str:
    """Endereço que outros computadores da empresa usam para acessar o sistema pelo navegador —
    reaproveitado pelo Dashboard e por Configurações, para não haver risco dos dois mostrarem
    endereços diferentes se um for atualizado sem o outro."""
    porta = request.url.port or 8740
    return f"http://{lan_ip()}:{porta}"


STATUS_LABELS = {
    "andamento": ("Em andamento", "pill-info"),
    "devolvido_parcial": ("Devolvido parcial", "pill-warn"),
    "pendente": ("Pendente de devolução", "pill-warn"),
    "encerrado": ("Devolvido", "pill-ok"),
    "devolvido_danificado": ("Devolvido danificado", "pill-warn"),
    "nao_devolvido": ("Não devolvido", "pill-bad"),
    "nao_aplicavel": ("Não aplicável", "pill-muted"),
}


FINANCEIRO_PILL = {
    "nao_aplicavel": "pill-muted",
    "pago": "pill-ok",
    "pendente": "pill-warn",
    "parcial": "pill-info",  # diferente de "pendente" (pill-warn) — senão os dois ficam com a mesma cor
    "cortesia": "pill-muted",  # decisão administrativa (nada a cobrar), como "não aplicável" — libera o azul pro "parcial"
    "nao_recebido": "pill-bad",
}


# textos em português (com acento e maiúscula) para os valores brutos salvos no banco —
# sem isso, telas mostravam o valor cru da coluna direto ("nao_aplicavel", "disponivel"),
# que não é como uma pessoa não-técnica reconheceria a informação

FINANCEIRO_LABELS = {
    "nao_aplicavel": "Não aplicável",
    "pago": "Pago",
    "pendente": "Pendente",
    "parcial": "Parcial",
    "cortesia": "Cortesia",
    "nao_recebido": "Não recebido",
}


EQUIPAMENTO_STATUS_LABELS = {
    "disponivel": "Disponível",
    "parcial": "Parcial",           # na lista de Equipamentos o motivo vem junto (rotulo_da_situacao_do_equipamento)
    "alugado": "Alugado",
    "manutencao": "Em manutenção",
    "aguardando_manutencao": "Aguardando manutenção",
    "indisponivel": "Indisponível",
    "inativo": "Inativo",
}


def rotulo_da_situacao_do_equipamento(situacao, em_uso=0, bloqueadas=0):
    """O texto da situação de um equipamento na lista de Equipamentos. "Parcial" vale para parte em uso OU parte parada em manutenção (e ainda sobra), então o texto diz o motivo
    (COR-09 da revisão geral de 10/11/2026): "Parcial (em uso)", "Parcial (1 em manutenção)" ou "Parcial (em uso, 1 em manutenção)". `em_uso` = peças com cliente agora e
    `bloqueadas` = peças paradas por ordem de serviço. As outras situações usam o nome de sempre."""
    nome = EQUIPAMENTO_STATUS_LABELS.get(situacao, situacao)
    if situacao != "parcial":
        return nome
    motivos = (["em uso"] if em_uso else []) + ([f"{bloqueadas} em manutenção"] if bloqueadas else [])
    return f"{nome} ({', '.join(motivos)})" if motivos else nome


CONTA_STATUS_LABELS = {
    "aberto": "Pendente",
    "pago": "Pago",
    "vencido": "Vencido",
    "parcial": "Parcial",
    "cancelado": "Cancelado",
}


ENTIDADE_TIPO_LABELS = {
    "cliente": "Cliente",
    "locacao": "Contrato",
    "locacao_item": "Item de contrato",
    "fornecedor": "Fornecedor",
    "equipamento": "Equipamento",
}


def marcou(valor) -> bool:
    """A caixa de confirmação (ex.: "Confirmo esta leitura") veio marcada? Só vale texto não vazio: quem chama a
    rota direto, sem mandar o campo, deixa o valor padrão do formulário, que não conta como marcado."""
    return isinstance(valor, str) and bool(valor.strip())


def pagina_valida(pagina, total, tamanho):
    """A página pedida na lista, dentro do que existe: de 1 até a última (um número de página enorme, ou 0, ou negativo, não dá erro nem lista
    vazia: abre a primeira ou a última página)."""
    ultima = max(1, -(-int(total) // tamanho))
    return max(1, min(int(pagina), ultima))


# Os avisos ("Salvo", "Recusado...") viajam no endereço (?msg=...&tipo=...). Sem mais nada, qualquer link montado à mão mostraria uma frase falsa dentro do sistema ("Sistema bloqueado,
# ligue para..."). Por isso o sistema ASSINA o aviso que ele mesmo cria (`sig`): só mostra o aviso quem tem a assinatura certa. A chave nasce quando o sistema abre e não sai da memória:
# um link guardado de uma sessão anterior simplesmente não mostra aviso (a tela abre normal).
_CHAVE_DOS_AVISOS = secrets.token_bytes(32)


def _assinatura_do_aviso(msg, tipo):
    return hmac.new(_CHAVE_DOS_AVISOS, f"{tipo}\n{msg}".encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def url_com_aviso(url: str, msg: str, tipo: str = "success", **extra_params):
    """O endereço `url` com o aviso (e a assinatura dele) na consulta."""
    params = {"msg": msg, "tipo": tipo, "sig": _assinatura_do_aviso(msg, tipo), **extra_params}
    return f"{url}{'&' if '?' in url else '?'}{urlencode(params)}"


def redirect_msg(url: str, msg: str, tipo: str = "success", **extra_params):
    return RedirectResponse(url=url_com_aviso(url, msg, tipo, **extra_params), status_code=303)


def flash_ctx(request):
    """O aviso do endereço, só se a assinatura confere (ver _CHAVE_DOS_AVISOS); caso contrário, nenhum aviso."""
    q = request.query_params
    msg, tipo = q.get("msg"), q.get("tipo", "success")
    # em bytes: comparar texto com letra acentuada (um "sig=é" montado à mão) daria erro
    if msg and hmac.compare_digest(q.get("sig", "").encode("utf-8"), _assinatura_do_aviso(msg, tipo).encode("utf-8")):
        return {"msg": msg, "tipo": tipo}
    return None


def json_para_tela(dado):
    r"""O dado em JSON para ir DENTRO de uma tela (num bloco <script type="application/json"> ou numa conta do Jinja): `<`, `>` e `&` viram \u003c, \u003e e \u0026 (o JSON continua valendo e o texto lido é o mesmo), então nenhum texto
    digitado (um nome de equipamento "<!--<script>", por exemplo) consegue fechar o bloco nem abrir outro dentro dele. Proteger só o "</" não bastava."""
    return json.dumps(dado).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


_COMECO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_NAO_E_FORMULA = re.compile(r"^(-|[+-]?\d+([.,]\d+)*%?)$")      # um traço sozinho, ou um número escrito como texto ("-1.234,50", "12%")
# no meio do texto, depois de um separador: = sempre; + - e @ só quando o pedaço tem cara de fórmula (senão "Rua A, -3", "Ana, +55 (38)..." e "Loja, @maria" ganhariam um apóstrofo)
_FORMULA_NO_MEIO = re.compile(r"""([,;\t\r\n"] *)(?==|[+@-][^,;\t\r\n"]*(?:[^\W\d_]\d*\(|[|]|![$A-Za-z]))""")


def celula_de_csv(valor):
    """O valor de uma célula de CSV sem o risco de "fórmula": o Excel e o LibreOffice executam uma célula de texto que começa com = + - @ (ou tabulação), então um
    nome de cliente digitado como `=HYPERLINK(...)` viraria um ataque ao abrir o relatório. Esses textos ganham um apóstrofo na frente (a planilha mostra o resto
    como texto). O mesmo vale depois de uma vírgula (ou outro separador) no meio do texto: um programa que separa as colunas por vírgula começaria uma célula ali. Números, de verdade
    ou escritos como número, não mudam."""
    if not isinstance(valor, str):
        return valor
    formula = valor.startswith(_COMECO_DE_FORMULA) and not _NAO_E_FORMULA.match(valor)
    return ("'" if formula else "") + _FORMULA_NO_MEIO.sub(r"\1'", valor)


def resolver_ordenacao(request, colunas: dict, padrao: str, direcao_padrao: str = "asc", chave: str = "ordenar"):
    """Lê ?ordenar=&direcao= da URL (ou ?<chave>=/?direcao_<chave>= quando há mais de
    uma tabela ordenável na mesma página), valida contra um allowlist de colunas
    (nunca monta ORDER BY com nome de coluna vindo direto do usuário) e devolve
    (expressao_sql_order_by, ordenar_ativo, direcao_ativa) para a rota usar.

    `colunas` é {chave_usada_na_url: "expressão SQL segura"}."""
    campo_direcao = "direcao" if chave == "ordenar" else f"direcao_{chave}"
    ordenar = request.query_params.get(chave, "")
    direcao = request.query_params.get(campo_direcao, "")
    if ordenar not in colunas:
        ordenar = padrao
        direcao = direcao_padrao
    if direcao not in ("asc", "desc"):
        direcao = direcao_padrao
    sql_direcao = "ASC" if direcao == "asc" else "DESC"
    expressao = colunas[ordenar]
    return f"{expressao} {sql_direcao}", ordenar, direcao


def th_sort(request, campo: str, label: str, ordenar: str, direcao: str, chave: str = "ordenar"):
    """Gera um cabeçalho de tabela clicável para ordenação — primeiro clique
    ordena crescente, clicar de novo na mesma coluna inverte para decrescente.
    `chave` deve bater com a usada em resolver_ordenacao quando há mais de uma
    tabela ordenável na mesma página (ex.: contas a receber x contas a pagar)."""
    from markupsafe import Markup, escape

    campo_direcao = "direcao" if chave == "ordenar" else f"direcao_{chave}"
    nova_direcao = "desc" if (ordenar == campo and direcao == "asc") else "asc"
    params = dict(request.query_params)
    params[chave] = campo
    params[campo_direcao] = nova_direcao
    params.pop("pagina", None)
    href = "?" + urlencode(params)
    seta = ""
    if ordenar == campo:
        seta = " ▲" if direcao == "asc" else " ▼"
    return Markup(f'<a href="{escape(href)}" class="th-sort">{escape(label)}{seta}</a>')


_PADRAO_LINHA_ATIVIDADE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \w+ \[ATIVIDADE\] (.*)$")


_PADRAO_USUARIO_NA_MENSAGEM = re.compile(r" por (.+?)(?=:| com )")


# quem fez, num lugar fixo no começo da linha (desde 29/12/2026): "[ATIVIDADE] [por: Fulano] Contrato 12 excluído…"; "[por: ]" quando foi o próprio sistema. Quem lê só acredita nele:
# o nome tirado do meio do texto (acima) só vale para as linhas antigas, porque um número de contrato ou uma descrição digitada podia imitar " por outra pessoa:"
_PADRAO_DE_QUEM_FEZ = re.compile(r"^\[por: ([^\]]*)\] (.*)$")


def com_quem_fez(mensagem, usuario=None):
    """A mensagem "[ATIVIDADE] …" com quem fez no lugar fixo. O nome só entra se a própria mensagem diz que foi essa pessoa: um aviso do sistema (backup que falhou, por exemplo)
    não fica no nome de quem estava com a tela aberta."""
    quem = usuario if usuario and re.search(rf" por {re.escape(usuario)}(?!\w)", mensagem) else ""
    return mensagem.replace("[ATIVIDADE] ", f"[ATIVIDADE] [por: {quem.replace(']', ')')}] ", 1)


def usuario_do_pedido(request):
    """Quem fez o pedido (o nome vem do login), ou None quando a função da rota é chamada sem pedido (nos testes)."""
    return getattr(getattr(request, "state", None), "usuario", None)


def anotar_na_atividade(request, texto, *args):
    """Uma linha na Atividade do sistema, com quem fez (o primeiro %s do texto é sempre o nome)."""
    from app.main import logger
    logger.warning("[ATIVIDADE] " + texto, usuario_do_pedido(request), *args)


def o_que_mudou(antes, depois, campos, em_texto=None):
    """"endereço, CEP": os campos (coluna → nome) que mudaram entre as duas leituras do cadastro, ou "" se nenhum. Só o nome do campo, porque o dado antigo de uma pessoa não deve ficar
    guardado para sempre na Atividade; com `em_texto` (coluna, valor) o campo leva também de quanto para quanto. Vazio e nulo são a mesma coisa."""
    mudaram = [c for c in campos if antes[c] != depois[c] and not (antes[c] in ("", None) and depois[c] in ("", None))]
    return ", ".join(campos[c] + (f" {em_texto(c, antes[c])} → {em_texto(c, depois[c])}" if em_texto else "") for c in mudaram)


LIMITE_ATIVIDADE_RECENTE = 200


def arquivo_da_atividade(pasta_dos_logs):
    """Onde ficam os registros da Atividade: data/logs/atividade.log, só deles e sem apagar nada. Até 29/12/2026 eles ficavam no app.log, junto dos erros; na primeira
    vez, o que ainda está nos app.log é copiado para cá, do mais antigo para o mais novo (os app.log não mudam)."""
    pasta = Path(pasta_dos_logs)
    destino = pasta / "atividade.log"
    if destino.exists():
        return destino
    linhas = []
    for antigo in [*(pasta / f"app.log.{n}" for n in range(5, 0, -1)), pasta / "app.log"]:
        if antigo.exists():
            with antigo.open("r", encoding="utf-8", errors="replace") as f:
                linhas += [linha.rstrip("\n") + "\n" for linha in f if _PADRAO_LINHA_ATIVIDADE.match(linha.rstrip("\n"))]
    if linhas:
        provisorio = pasta / "atividade.log.tmp"          # só vira o arquivo de verdade depois de completo: uma queda no meio não deixa meio histórico
        provisorio.write_text("".join(linhas), encoding="utf-8")
        os.replace(provisorio, destino)
    return destino


def ler_atividade_recente(caminho_log, limite=LIMITE_ATIVIDADE_RECENTE, desde=None):
    """Lê as ações sensíveis já registradas em data/logs/atividade.log (as marcadas com o prefixo
    "[ATIVIDADE]" — ver logger.warning em app/routers/locacoes.py e financeiro.py), mais recente
    primeiro, limitado às últimas `limite` linhas (sem paginação — é um atalho de consulta rápida,
    não um relatório). 'usuario' vem do lugar fixo no começo da linha (ver com_quem_fez). Nas linhas de
    antes disso é uma extração aproximada de dentro do texto ("... por <usuário>..."); quando a mensagem
    não bate com esse padrão, fica None e a mensagem inteira continua disponível do mesmo jeito.
    `desde` ("AAAA-MM-DD HH:MM:SS"), quando informado, esconde o que é anterior (o registro "começou limpo" a partir daquela hora; o arquivo de log não é apagado).
    Arquivo ainda inexistente (sistema recém-instalado, sem nenhuma ação sensível ainda) devolve uma
    lista vazia. Retorna [{"data_hora", "usuario", "mensagem", "usuario_certo": veio do lugar fixo}]."""
    caminho_log = Path(caminho_log)
    if not caminho_log.exists():
        return []
    linhas = []
    with caminho_log.open("r", encoding="utf-8", errors="replace") as f:
        for linha in f:
            m = _PADRAO_LINHA_ATIVIDADE.match(linha.rstrip("\n"))
            if not m:
                continue
            data_hora, mensagem = m.groups()
            if desde and data_hora < desde:
                continue
            quem_fez = _PADRAO_DE_QUEM_FEZ.match(mensagem)
            if quem_fez:
                mensagem = quem_fez.group(2)
            usuario_m = quem_fez or _PADRAO_USUARIO_NA_MENSAGEM.search(mensagem)
            linhas.append({
                "data_hora": data_hora,
                "usuario": (usuario_m.group(1) or None) if usuario_m else None,
                "mensagem": mensagem,
                "usuario_certo": bool(quem_fez),
            })
    linhas.reverse()
    return linhas[:limite]


def filtrar_atividade(linhas, pessoa="", busca="", inicio=None, fim=None):
    """As linhas da Atividade (ver ler_atividade_recente) que combinam com TODOS os filtros dados (MEL-12 da revisão geral de 10/11/2026); a ordem é a de entrada.
    `pessoa`: quem fez, pelo lugar fixo da linha; nas linhas antigas, vale a que tem esse usuário extraído ou que diz "por <nome>" (a extração é aproximada, ver _PADRAO_USUARIO_NA_MENSAGEM: "admin" não pega "admina").
    `busca`: um trecho do texto da linha, sem diferenciar maiúscula de minúscula. `inicio` e `fim` ('AAAA-MM-DD', os dois dias inclusive): o dia em que a ação aconteceu."""
    pessoa, busca = (pessoa or "").strip(), (busca or "").strip().lower()
    cita_a_pessoa = re.compile(rf"(?<!\w)por {re.escape(pessoa)}(?!\w)", re.IGNORECASE) if pessoa else None
    encontradas = []
    for linha in linhas:
        dia = linha["data_hora"][:10]
        if (inicio and dia < inicio) or (fim and dia > fim):
            continue
        if busca and busca not in linha["mensagem"].lower():
            continue
        if cita_a_pessoa and (linha["usuario"] or "").lower() != pessoa.lower() and (linha.get("usuario_certo") or not cita_a_pessoa.search(linha["mensagem"])):
            continue
        encontradas.append(linha)
    return encontradas


def base_ctx(request, active: str):
    from app.manutencao import contagem_alertas

    with leitura_somente():   # só lê: não pode esperar na fila de quem grava
        conn = get_connection()
    try:
        pendentes_count = conn.execute(
            "SELECT COUNT(*) c FROM revisao_pendente WHERE resolvido=0"
        ).fetchone()["c"]
        manutencao_alertas = contagem_alertas(conn)
    finally:
        conn.close()
    return {
        "request": request,
        "active": active,
        "flash": flash_ctx(request),
        "pendentes_count": pendentes_count,
        "manutencao_alertas": manutencao_alertas,
        "usuario_logado": getattr(request.state, "usuario", None),
    }
