"""Manutenção — rótulos, limites e apoio: tipos, status, prioridades e categorias de custo (com as cores das etiquetas), limites de horímetro e de quantidade, e as
pequenas funções que os outros módulos usam (datas, números, textos de horas).
"""

from datetime import date

from app.validacao import ANO_MAXIMO, ANO_MINIMO


# Uma leitura de horímetro que sobe mais que isto, de uma vez, só é gravada com a marcação "Confirmo esta leitura":
# é o jeito de pegar um número digitado com dígito a mais (2550 no lugar de 25,5) antes de ele entrar e travar o horímetro.
LIMITE_SALTO_HORIMETRO = 100.0  # horas


# num equipamento SEM quantidade total cadastrada, uma OS com mais peças que isto pede confirmação (um zero a mais parava o
# equipamento inteiro: uma OS de 99.999 peças bloqueava todos os contratos dele e inflava o "Aguardando manutenção" do Dashboard)
LIMITE_QUANTIDADE_SEM_TOTAL = 50


TIPOS_OS = {"preventiva": "Preventiva", "corretiva": "Corretiva", "inspecao": "Inspeção"}


STATUS_OS = {
    "aberta": "Aberta", "em_analise": "Em análise", "em_manutencao": "Em manutenção",
    "aguardando_peca": "Aguardando peça", "concluida": "Concluída", "cancelada": "Cancelada",
}


STATUS_FLUXO = ["aberta", "em_analise", "em_manutencao", "aguardando_peca", "concluida"]


STATUS_ABERTOS = ("aberta", "em_analise", "em_manutencao", "aguardando_peca")


PRIORIDADES = {"baixa": "Baixa", "media": "Média", "alta": "Alta", "urgente": "Urgente"}


CATEGORIAS_CUSTO = {
    "mao_de_obra": "Mão de obra", "pecas": "Peças", "servicos_externos": "Serviços externos",
    "transporte": "Transporte", "outros": "Outros",
}


SITUACAO_PLANO_LABELS = {
    "vencida": "Vencida", "proxima": "Próxima", "em_andamento": "Em andamento", "em_dia": "Em dia",
    "concluida": "Concluída", "inativo": "Inativo", "sem_leitura": "Sem leitura",
}


SITUACAO_FROTA_LABELS = {"em_manutencao": "Em manutenção", "aguardando_manutencao": "Aguardando manutenção"}


PILL_STATUS_OS = {
    "aberta": "pill-warn", "em_analise": "pill-info", "em_manutencao": "pill-info",
    "aguardando_peca": "pill-warn", "concluida": "pill-ok", "cancelada": "pill-muted",
}


PILL_SITUACAO_PLANO = {
    "vencida": "pill-bad", "proxima": "pill-warn", "em_andamento": "pill-info", "em_dia": "pill-ok",
    "concluida": "pill-ok", "inativo": "pill-muted", "sem_leitura": "pill-muted",
}


PILL_PRIORIDADE = {"baixa": "pill-muted", "media": "pill-info", "alta": "pill-warn", "urgente": "pill-bad"}


# ------------------------------------------------------------------ formatação --

def fmt_horas(v):
    """1245.0 -> '1.245 h', 1245.5 -> '1.245,5 h' (formato brasileiro)."""
    if v is None:
        return "—"
    v = float(v)
    texto = f"{v:,.0f}" if abs(v - round(v)) < 0.05 else f"{v:,.1f}"
    return texto.replace(",", "§").replace(".", ",").replace("§", ".") + " h"


def _fmt_num(v):
    v = float(v)
    texto = f"{v:,.0f}" if abs(v - round(v)) < 0.05 else f"{v:,.1f}"
    return texto.replace(",", "§").replace(".", ",").replace("§", ".")


def _plural(n, singular, plural):
    return singular if abs(n - 1) < 1e-9 else plural


def _hoje(hoje=None):
    return hoje or date.today().isoformat()


def _data(s):
    return date.fromisoformat(s[:10]) if s else None


def data_valida(texto):
    """Dia que existe no calendário e cai entre 2000 e 2100 (fora disso é ano digitado errado)."""
    try:
        return ANO_MINIMO <= date.fromisoformat((texto or "").strip()[:10]).year <= ANO_MAXIMO
    except ValueError:
        return False


def _passou_do_limite(valor, limite, rotulo, unidade):
    """Mensagem quando `valor` passa do `limite` (um zero a mais na digitação), ou None."""
    if valor is not None and valor > limite:
        return f"{rotulo} passa do limite de {limite:,} {unidade}. Confira se não sobrou algum zero.".replace(",", ".")
    return None


# ---------------------------------------------------------------- ordens de serviço --

def _ler_float(valor):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    try:
        v = float(str(valor).replace(",", "."))
    except ValueError:
        return "invalido"
    return v if v == v and v != float("inf") and v >= 0 else "invalido"


def _br(dia):
    """'AAAA-MM-DD' -> 'DD/MM/AAAA' (para as mensagens)."""
    return f"{dia[8:10]}/{dia[5:7]}/{dia[0:4]}"
