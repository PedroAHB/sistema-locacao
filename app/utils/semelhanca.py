"""Semelhança entre textos escritos à mão, para a Fila de revisão (melhoria 2 da análise de 12/11/2026): sugerir o equipamento do catálogo que mais se parece com o texto de um item da
planilha antiga ("Platafoas metálicas" parece "Plataforma Metálica") e juntar grafias parecidas do mesmo texto ("Plataforas metálicas" e "Plateformas metálicas").

Só texto e conta: nada aqui mexe em banco nem decide nada. Quem usa a sugestão mostra o candidato e a pessoa confirma; o sistema nunca liga sozinho.
O número pesa de propósito: "Guincho manual de 2 toneladas" lembra "Guincho 1 Tonelada", mas é outro equipamento; a sugestão sai com um aviso dos números que não batem.
"""
import re
import unicodedata
from difflib import SequenceMatcher

LIMITE_DA_SUGESTAO = 0.70          # abaixo disso o equipamento não é sugerido (nos testes, só os que de fato se parecem passam; "Suportes" não vira "Policorte")
LIMITE_DO_BEM_PARECIDO = 0.85      # a partir daqui a sugestão sai como "bem parecido"
LIMITE_DO_GRUPO = 0.86             # grafias com esta semelhança, ou mais, e os mesmos números, formam um grupo só
LIMITE_DE_TEXTOS_COMPARADOS = 1000 # o quadro "Mesmo texto" compara só os textos mais frequentes: com dezenas de milhares a Fila parava o sistema
LIMITE_DE_CONTAS_CUIDADOSAS = 10_000                # a conta demorada (ratio) de um agrupamento só; o normal são poucas centenas
LIMITE_DE_SUGESTOES = 2            # o melhor candidato e, se houver, mais um
FOLGA_DO_SEGUNDO = 0.10            # o segundo candidato só aparece se tiver, no máximo, 0,10 de pontos a menos que o primeiro

_NUMERO = re.compile(r"\d+")


def palavras_do_texto(texto):
    """As palavras do texto sem acento, em minúsculas, sem sinais e com o plural de um "s" só tirado ("Brocas" vira "broca"): é a forma em que os textos são comparados."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn").lower()
    palavras = re.sub(r"[^a-z0-9]+", " ", sem_acento).split()
    return [p[:-1] if len(p) > 4 and p.endswith("s") else p for p in palavras]          # "brocas" vira "broca"; "plus" e "gás" não perdem o s


def numeros_do_texto(texto):
    """Os números que aparecem no texto, como texto ("2 toneladas" -> {"2"}; "6x100x160mm" -> {"6", "100", "160"})."""
    return set(_NUMERO.findall(texto or ""))


def pontos_de_semelhanca(a, b):
    """De 0 a 1, o quanto os dois textos se parecem: o maior entre a semelhança do texto inteiro e a de cada palavra da menor frase com a melhor palavra da outra (quem tem menos palavras
    é o que está sendo procurado dentro do outro), com um desconto quando o outro tem muitas palavras a mais."""
    pa, pb = palavras_do_texto(a), palavras_do_texto(b)
    if not pa or not pb:
        return 0.0
    inteiro = SequenceMatcher(None, " ".join(pa), " ".join(pb)).ratio()
    menor, maior = (pa, pb) if len(pa) <= len(pb) else (pb, pa)
    cobertura = _cobertura(menor, maior)
    if len(pa) == len(pb):                                       # com o mesmo número de palavras, nenhum dos dois é "o que está sendo procurado": vale o melhor dos dois lados
        cobertura = max(cobertura, _cobertura(maior, menor))
    return max(inteiro, cobertura * (0.7 + 0.3 * len(menor) / len(maior)))


def _cobertura(procuradas, no_outro):
    """A média, para cada palavra de `procuradas`, de quanto ela se parece com a palavra mais parecida de `no_outro`."""
    return sum(max(SequenceMatcher(None, w, v).ratio() for v in no_outro) for w in procuradas) / len(procuradas)


def numeros_em_conflito(a, b):
    """Um texto de aviso quando os DOIS textos trazem números e um não cabe no outro ("o texto fala em 2 e o equipamento em 1"); vazio quando não há conflito. Número só de um lado
    (o catálogo tem a medida e o texto não) ou um dentro do outro não é conflito."""
    na, nb = numeros_do_texto(a), numeros_do_texto(b)
    if na and nb and not (na <= nb or nb <= na):
        return f"o texto fala em {', '.join(sorted(na, key=int))} e o equipamento em {', '.join(sorted(nb, key=int))}"
    return ""


def sugerir(texto, opcoes, limite=LIMITE_DE_SUGESTOES):
    """Os equipamentos do catálogo que mais se parecem com `texto`, do mais parecido para o menos, no máximo `limite`. `opcoes` é uma lista de dicionários com "id", "rotulo" e "nome".
    Cada sugestão: {"id", "rotulo", "pontos", "forte" (bem parecido), "aviso" (números que não batem, ou "")}. Sem nenhum parecido o bastante, a lista vem vazia."""
    achados = []
    for o in opcoes:
        pontos = pontos_de_semelhanca(texto, o["nome"])
        if pontos >= LIMITE_DA_SUGESTAO:
            aviso = numeros_em_conflito(texto, o["nome"])
            achados.append({"id": o["id"], "rotulo": o["rotulo"], "pontos": round(pontos, 3), "forte": pontos >= LIMITE_DO_BEM_PARECIDO and not aviso, "aviso": aviso})
    achados.sort(key=lambda s: (-s["pontos"], s["rotulo"]))
    return [s for s in achados[:limite] if s["pontos"] >= achados[0]["pontos"] - FOLGA_DO_SEGUNDO]       # o segundo só sai quando está perto do primeiro: senão é ruído ("Escora Metálica" atrás de "Plataforma Metálica")


def agrupar_textos(textos):
    """Junta os textos que são a mesma coisa escrita de jeitos parecidos. `textos` é a lista dos textos diferentes, do mais frequente para o menos: o primeiro de cada grupo é o que o
    representa, e cada texto novo é comparado só com quem representa o grupo (sem encadear: A parecido com B e B com C não põe A com C). Textos com números diferentes nunca se juntam.
    Passando dos limites (LIMITE_DE_TEXTOS_COMPARADOS, LIMITE_DE_CONTAS_CUIDADOSAS), os textos menos frequentes ficam cada um no seu grupo, sem comparar.
    Retorna uma lista de grupos, cada um uma lista de textos com o representante primeiro."""
    grupos, por_numeros, contas = [], {}, 0
    for texto in textos[:LIMITE_DE_TEXTOS_COMPARADOS]:
        palavras = " ".join(palavras_do_texto(texto))
        mesmos_numeros = por_numeros.setdefault(frozenset(numeros_do_texto(texto)), [])
        for comparador, grupo in mesmos_numeros if contas < LIMITE_DE_CONTAS_CUIDADOSAS else ():
            comparador.set_seq1(palavras)
            if comparador.real_quick_ratio() < LIMITE_DO_GRUPO or comparador.quick_ratio() < LIMITE_DO_GRUPO:       # nunca dão menos que ratio(): quem não passa aqui não passaria lá
                continue
            contas += 1
            if comparador.ratio() >= LIMITE_DO_GRUPO:
                grupo.append(texto)
                break
        else:
            grupos.append([texto])
            mesmos_numeros.append((SequenceMatcher(None, "", palavras), grupos[-1]))
    return grupos + [[texto] for texto in textos[LIMITE_DE_TEXTOS_COMPARADOS:]]
