"""Dinheiro sem erro de centavos.

O banco guarda os valores como número decimal (REAL), e o número decimal do computador não representa
0,10 nem 0,20 exatamente: somar 10 vezes R$ 0,10 dá 0,9999999999999999, e arredondar 2,675 com round()
dá 2,67 em vez de 2,68. Para nunca depender disso, TODA conta com dinheiro neste sistema é feita em
CENTAVOS INTEIROS (ou em frações exatas, nos preços por dia), e o resultado volta para reais já
arredondado para 2 casas, da forma que se arredonda dinheiro (meio centavo sobe).

- centavos(v)        valor em reais (float, int, str, Decimal, Fraction) -> inteiro em centavos
- reais(c)           centavos -> valor em reais com 2 casas
- arredondar(v)      valor em reais arredondado a 2 casas (meio centavo sobe)
- somar(valores)     soma em centavos
- multiplicar(*f)    produto exato dos fatores (preço x quantidade x dias...), arredondado ao fim
- quitado(pago, devido)   pago cobre o devido (comparação exata, em centavos)
- excede(pago, devido)    pago passa do devido
- finito(*valores)   nenhum valor é "nan" ou infinito (o que um formulário ainda deixa passar)
"""
import math
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction


def _decimal(valor):
    if valor is None:
        return Decimal(0)
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, Fraction):
        return Decimal(valor.numerator) / Decimal(valor.denominator)
    if isinstance(valor, float):
        if not math.isfinite(valor):
            raise ValueError("valor inválido")
        return Decimal(repr(valor))  # a forma mais curta que volta ao mesmo número: 0,1 + 0,2 -> 0.30000000000000004
    return Decimal(str(valor).strip().replace(",", "."))


def centavos_pelo_decimal(valor):
    """A conta de referência de centavos(), por Decimal — vale para qualquer tipo e para qualquer número de casas."""
    return int((_decimal(valor) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def centavos(valor):
    """Valor em reais -> inteiro em centavos, com meio centavo subindo. None vale zero.

    Dois atalhos que dão exatamente o mesmo número que centavos_pelo_decimal, só sem a conta de Decimal (é a conta mais repetida do sistema: uma tela de relatório a faz
    centenas de milhares de vezes): o inteiro, e o float cuja forma mais curta (repr) já tem no máximo duas casas e não usa notação científica — aí os centavos são os próprios
    dígitos. O que tem mais casas (0,30000000000000004), vem como texto, Decimal, Fraction ou não é número continua pela conta de Decimal, que sabe arredondar."""
    tipo = type(valor)
    if tipo is int and -10**15 < valor < 10**15:       # fora disso a conta de Decimal (28 dígitos) recusa, e continua recusando
        return valor * 100
    if tipo is float:
        texto = repr(valor)
        negativo = texto[0] == "-"
        if negativo:
            texto = texto[1:]
        inteira, ponto, fracao = texto.partition(".")
        if ponto and len(fracao) <= 2 and inteira.isdecimal() and fracao.isdecimal():
            c = int(inteira) * 100 + int(fracao.ljust(2, "0"))
            return -c if negativo else c
    return centavos_pelo_decimal(valor)


def centavos_sql(coluna):
    """centavos() dentro do SQL, para somar no banco sem trazer linha por linha. Vale para as colunas de dinheiro das tabelas, que guardam no máximo duas casas
    (ver COLUNAS_DINHEIRO em app/database.py, conferidas a cada abertura)."""
    return f"CAST(ROUND({coluna} * 100) AS INTEGER)"


def reais(cent):
    """Inteiro em centavos -> valor em reais (com 2 casas)."""
    return cent / 100


def arredondar(valor):
    return reais(centavos(valor))


def somar(valores):
    return reais(sum(centavos(v) for v in valores))


def multiplicar(*fatores):
    """Produto exato dos fatores, arredondado a 2 casas só no fim (nunca no meio da conta)."""
    produto = Fraction(1)
    for f in fatores:
        produto *= Fraction(_decimal(f))
    return arredondar(produto)


def quitado(pago, devido):
    return centavos(pago) >= centavos(devido)


def excede(pago, devido):
    return centavos(pago) > centavos(devido)


def finito(*valores):
    return all(v is None or math.isfinite(float(v)) for v in valores)
