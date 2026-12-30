"""Conferências de segurança que valem para o sistema inteiro, escritas aqui (e não em app/main.py) para os testes usarem sem carregar o aplicativo:

- cabeçalhos de segurança que o servidor manda em toda resposta;
- quem pode usar o sistema: só o próprio computador e os computadores da rede local (Wi-Fi ou cabo), nunca a internet;
- de onde veio o pedido que grava (um site de fora não pode mandar o navegador de quem está logado gravar coisas aqui);
- o que pode ser digitado num campo de formulário (sem caractere de controle, sem quebra de linha onde o campo é de uma linha só).
"""

import ipaddress
import re
from functools import cache
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from fastapi import Request

PASTA_DAS_TELAS = Path(__file__).resolve().parent / "templates"

# O que o navegador deve fazer com as telas: não deixar outro site embutir o sistema numa moldura (clique escondido), não "adivinhar" o tipo de um arquivo
# e só contar de que tela veio o pedido para o próprio sistema (o Referer que o sistema usa para voltar à tela de onde veio).
CABECALHOS_FIXOS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}

# A "trava de conteúdo" (CSP): o navegador só executa programa (JavaScript) que vem do próprio sistema, só carrega imagem, fonte e dado do próprio sistema, e
# só manda formulário para o próprio sistema. Assim, mesmo que um texto digitado conseguisse virar código numa tela, o navegador não o executaria.
# O estilo escrito dentro de um elemento (style="...") continua aceito: são centenas, e só mexem na aparência, não executam nada.
POLITICA_DE_CONTEUDO = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "style-src-attr 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "report-uri /csp-relatorio",
])

# Como a trava vale: "observar" (não bloqueia nada: o navegador só avisa ao sistema o que bloquearia, e o aviso vai para o registro, linhas [CSP]),
# "bloquear" (bloqueia de verdade; os avisos continuam indo para o registro) ou "desligada". Ligada em "bloquear" por decisão do dono em 07/10/2026. Se alguma
# tela deixar de funcionar por causa dela (linha [CSP] no registro, ou um botão que não responde), volte esta palavra para "observar" e reinicie o sistema.
MODO_DA_CSP = "bloquear"


def cabecalhos_da_resposta() -> dict:
    """Os cabeçalhos de segurança de toda resposta (ver CABECALHOS_FIXOS e POLITICA_DE_CONTEUDO). Que nenhum outro site embuta o sistema numa moldura vale sempre."""
    cabecalhos = dict(CABECALHOS_FIXOS)
    if MODO_DA_CSP == "bloquear":
        cabecalhos["Content-Security-Policy"] = "frame-ancestors 'none'; " + POLITICA_DE_CONTEUDO
    else:
        cabecalhos["Content-Security-Policy"] = "frame-ancestors 'none'"
        if MODO_DA_CSP == "observar":
            cabecalhos["Content-Security-Policy-Report-Only"] = POLITICA_DE_CONTEUDO
    return cabecalhos


# Só o próprio computador e os computadores da rede local (a da empresa, por Wi-Fi ou cabo) usam o sistema. Um endereço da internet é recusado mesmo que alguém
# abra a porta no roteador ou no Windows por engano. Troque para False só se um dia o sistema tiver de ser aberto de fora da rede (não recomendado).
SO_REDE_LOCAL = True


def endereco_de_rede_local(host) -> bool:
    """O endereço de quem está pedindo é do próprio computador ou de uma rede local (10.x, 172.16 a 172.31, 192.168.x, 169.254.x, e os equivalentes IPv6)?
    Um nome que não é endereço (o programa de teste) ou nenhum endereço (sem conexão de rede) não é alguém de fora e passa."""
    try:
        ip = ipaddress.ip_address(host)
    except (ValueError, TypeError):
        return True
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local


def acesso_de_fora_da_rede(request: Request) -> bool:
    """O pedido veio de um endereço fora da rede local (ver SO_REDE_LOCAL)?"""
    return SO_REDE_LOCAL and not endereco_de_rede_local(request.client.host if request.client else None)


# Nomes a mais pelos quais o computador do sistema é chamado na rede, quando têm ponto (ex.: "locacao.minhaempresa.lan"). Os sem ponto ("PC-DA-LOJA") já são aceitos.
APELIDOS_DO_COMPUTADOR = ()


def chamado_por_nome_de_fora(request: Request) -> bool:
    """O navegador chamou o sistema por um nome da internet? O dono de um site pode fazer o nome dele apontar para um computador da rede: a página dele, aberta por alguém daqui, passaria a
    falar com o sistema como se fosse a própria tela. Todo nome da internet tem ponto, então passam: endereço da rede local, nome sem ponto (o do computador, "localhost"), nome
    terminado em .local (só existe na rede) e os APELIDOS_DO_COMPUTADOR. Sem o cabeçalho Host não é um navegador, e o pedido segue."""
    endereco = request.headers.get("host")
    if endereco is None:
        return False
    try:
        nome = urlsplit("//" + endereco.strip()).hostname or ""
        ipaddress.ip_address(nome)
        return SO_REDE_LOCAL and not endereco_de_rede_local(nome)
    except ValueError:          # não é um endereço em números (ou é um torto, que não passa: os colchetes de "[::1" sem fechar)
        nome = endereco.strip().rpartition("@")[2].partition(":")[0].lower()
        return not re.fullmatch(r"[\w-]+", nome) and not re.fullmatch(r"[\w-]+\.local", nome) and nome not in {a.lower() for a in APELIDOS_DO_COMPUTADOR}


def pedido_de_outro_site(request: Request) -> bool:
    """O pedido veio de uma página de outro endereço? O navegador diz de onde o pedido saiu (cabeçalho Origin) e o sistema só aceita gravar quando é do
    próprio endereço dele. Sem o cabeçalho (programas simples, navegadores muito antigos) vale o aviso Sec-Fetch-Site, e sem nenhum dos dois o pedido passa:
    quem não é um navegador não pode ser enganado para agir em nome de ninguém."""
    origem = request.headers.get("origin")
    if origem is not None:
        return urlsplit(origem.strip()).netloc.lower() != (request.headers.get("host") or "").strip().lower()      # "null" e endereço torto não têm endereço
    return request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site"


def arquivo_pedido_de_fora(request: Request) -> bool:
    """O arquivo (exportação de relatório ou backup) foi pedido por uma página de outro endereço? Baixar fica na Atividade no nome de quem está logado, então o clique tem de sair de uma
    tela do sistema. Neste computador o navegador diz isso em Sec-Fetch-Site; pela rede (http) ele não manda esse aviso, e vale o Referer, que os links do sistema sempre levam. Navegador
    sem nenhum dos dois é recusado (a página de fora pode esconder o Referer); programa que não é navegador passa, como em pedido_de_outro_site."""
    if request.query_params.get("formato") not in ("csv", "xlsx", "pdf") and not re.fullmatch(r"/config/backups/[^/]+/baixar", request.url.path):
        return False
    de_onde = request.headers.get("sec-fetch-site")
    if de_onde is not None:
        return de_onde.strip().lower() not in ("same-origin", "none")       # none = endereço digitado ou favorito
    referer = request.headers.get("referer")
    if referer is not None:
        servidor = (request.headers.get("host") or "").strip().lower()
        return not referer.strip().lower().startswith((f"http://{servidor}/", f"https://{servidor}/"))
    return "text/html" in request.headers.get("accept", "").lower()


# Depois de entrar, a pessoa volta para a tela que estava abrindo (MEL-11 da revisão geral de 10/11/2026): a sessão venceu com o sistema aberto em outra tela, o clique leva ao login
# e, entrando, a tela certa abre em vez do Dashboard. O endereço de volta viaja no próprio endereço do login (?volta=...) e é conferido DE NOVO na hora de usar: o que vem
# na barra de endereço ou num formulário não é de confiança, e um endereço de outro site (ou um "//outro-site") nunca pode ser o destino.
LIMITE_DO_ENDERECO_DE_VOLTA = 1500
_ENDERECO_DO_PROPRIO_SISTEMA = re.compile(r"/(?!/)[A-Za-z0-9\-._~%!$&'()*+,;=:@/?]*")     # começa com UMA barra; só letras, números e os sinais de um endereço (sem espaço, barra invertida, aspas, # nem acento)
_NAO_VOLTA_PARA = ("/", "/login", "/logout")          # a tela inicial já é o padrão; o login e a saída não são telas de trabalho
_AVISOS_DO_ENDERECO = ("msg", "tipo", "sig")           # as mensagens ("Salvo...") não voltam junto: apareceriam de novo, fora de hora


def destino_depois_do_login(valor) -> str:
    """O endereço para onde mandar quem acabou de entrar: `valor` se for um endereço DESTE sistema (começa com uma barra só, sem endereço de outro site, sem caractere de
    controle nem barra invertida) e uma tela de trabalho (não o login nem a saída); senão, texto vazio (a pessoa vai para a tela inicial)."""
    if not isinstance(valor, str) or not valor or len(valor) > LIMITE_DO_ENDERECO_DE_VOLTA or not _ENDERECO_DO_PROPRIO_SISTEMA.fullmatch(valor):
        return ""
    caminho = valor.split("?", 1)[0]
    if caminho in _NAO_VOLTA_PARA or caminho.endswith(".json") or caminho.startswith("/login/") or caminho.startswith("/static/"):
        return ""
    return valor


def _e_navegacao_do_navegador(request: Request) -> bool:
    """O pedido é uma pessoa abrindo uma tela (clique num link, endereço digitado) e não uma consulta em segundo plano da própria tela (a conferência do relógio, as buscas)?
    O navegador diz isso em Sec-Fetch-Mode; sem esse cabeçalho (navegadores antigos) vale o Accept pedindo página."""
    modo = request.headers.get("sec-fetch-mode")
    if modo is not None:
        return modo.strip().lower() == "navigate"
    return "text/html" in request.headers.get("accept", "").lower()


def _tela_de_onde_veio(request: Request) -> tuple:
    """(caminho, consulta) da tela que a pessoa queria: o próprio endereço, quando ela abriu uma tela; o da tela onde estava (o Referer, só se for deste mesmo servidor), quando ela
    mandou um formulário. ('', '') se não há tela a lembrar (consulta em segundo plano, formulário sem Referer, Referer de outro site)."""
    if request.method == "GET":
        return (request.url.path, request.url.query) if _e_navegacao_do_navegador(request) else ("", "")
    referer = urlsplit(request.headers.get("referer") or "")
    mesmo_servidor = bool(referer.netloc) and referer.netloc.lower() == (request.headers.get("host") or "").strip().lower()
    return (referer.path, referer.query) if mesmo_servidor else ("", "")


def endereco_do_login(request: Request) -> str:
    """Para onde mandar quem não está logado: "/login" e, quando há uma tela a lembrar (ver _tela_de_onde_veio), "/login?volta=<essa tela>". A tela volta sem as mensagens
    antigas e escrita de novo (letras e números e os sinais de endereço), então o que sai daqui sempre passa em destino_depois_do_login."""
    caminho, consulta = _tela_de_onde_veio(request)
    if not caminho:
        return "/login"
    tela = quote(caminho, safe="/:@!$&'()*+,;=-._~")
    pares = [(chave, valor) for chave, valor in parse_qsl(consulta, keep_blank_values=True) if chave not in _AVISOS_DO_ENDERECO]
    tela += ("?" + urlencode(pares)) if pares else ""
    tela = destino_depois_do_login(tela)
    return f"/login?volta={quote(tela, safe='')}" if tela else "/login"


class TextoInvalido(Exception):
    """Um campo do formulário tem um caractere que o sistema não guarda (ver conferir_textos_do_formulario)."""


_PROIBIDOS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f  ‪-‮⁦-⁩]")      # controle, separadores de linha e inversores de sentido do texto
_QUEBRA_DE_LINHA = re.compile(r"[\n\r]")
_CAMPO_DE_VARIAS_LINHAS = re.compile(r"""<textarea\b[^>]*\bname=["']([^"'{}]+)["']""")


@cache
def campos_de_varias_linhas() -> frozenset:
    """Os nomes dos campos que as telas oferecem como caixa de texto de várias linhas (<textarea name="...">): só neles a quebra de linha é aceita."""
    nomes = set()
    for tela in PASTA_DAS_TELAS.rglob("*.html"):
        nomes.update(_CAMPO_DE_VARIAS_LINHAS.findall(tela.read_text(encoding="utf-8")))
    return frozenset(nomes)


def texto_aceito(nome: str, valor: str) -> bool:
    """O valor digitado no campo `nome` pode ser guardado? Nunca com caractere de controle (nulo, retorno, inversor de sentido: estragam telas, planilhas e o
    registro de atividade); quebra de linha só nas caixas de várias linhas. Campos de senha não entram: a senha só é conferida, nunca mostrada."""
    if "senha" in nome.lower():
        return True
    if _PROIBIDOS.search(valor):
        return False
    return nome in campos_de_varias_linhas() or not _QUEBRA_DE_LINHA.search(valor)


_MB = 1024 * 1024
LIMITE_SEM_LOGIN = 64 * 1024                 # a tela de login manda poucas centenas de letras
LIMITE_COMUM_DO_PEDIDO = 10 * _MB            # o maior formulário do sistema (milhares de caixas marcadas) não chega a 1 MB
_LIMITES_PROPRIOS = {                        # telas que recebem arquivo: o limite do arquivo, que a própria tela confere, com uma folga para o resto do formulário
    "/config/importar": 500 * _MB + LIMITE_SEM_LOGIN,
    "/config/importar-planilha/conferir": 20 * _MB + LIMITE_SEM_LOGIN,
    "/csp-relatorio": LIMITE_SEM_LOGIN,
}


def limite_do_pedido(caminho: str, logado: bool) -> int:
    """Quantos bytes o corpo de um pedido pode ter. Quem aplica é o PorteiroDoSistema (app/main.py), enquanto o pedido chega."""
    return _LIMITES_PROPRIOS.get(caminho, LIMITE_COMUM_DO_PEDIDO) if logado else LIMITE_SEM_LOGIN


LIMITE_DE_CAMPOS_DO_FORMULARIO = 20000       # o Starlette só aceita 1000 campos por formulário e responde 400 em inglês; uma tela com centenas de caixas marcadas (Resumo de Locação) passa disso


async def conferir_textos_do_formulario(request: Request):
    """Vale para todo formulário enviado (POST): recusa o envio inteiro, sem gravar nada, se algum campo de texto tem o que não pode ser guardado. É esta conferência que lê o
    formulário primeiro (e o guarda para a rota), por isso o limite de campos é o daqui."""
    if request.method != "POST" or not request.headers.get("content-type", "").lower().startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
        return
    try:
        formulario = await request.form(max_fields=LIMITE_DE_CAMPOS_DO_FORMULARIO)
    except Exception:       # noqa: BLE001  (corpo torto: quem decide o que fazer é a própria rota, como sempre foi)
        return
    for nome, valor in formulario.multi_items():
        if isinstance(valor, str) and not texto_aceito(nome, valor):
            raise TextoInvalido(nome)
