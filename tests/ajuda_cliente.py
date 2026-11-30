"""Dados de cliente de teste que já vêm completos (tipo, CPF e endereço, que o cadastro passou a exigir em 19/11/2026). Não é um teste: o nome não começa com "test", então o unittest não o coleta.

    from tests.ajuda_cliente import cpf_de_teste, dados_do_cliente
    dados = dados_do_cliente("Maria Teste", cidade="Campinas")        # nome, tipo_pessoa PF, cpf_cnpj válido e diferente a cada chamada, endereco
"""
import itertools

_contador = itertools.count(1)


def cpf_de_teste(n=None):
    """Um CPF de 11 números com os dígitos verificadores certos (para o cadastro não avisar de dígito errado), diferente a cada chamada, ou o do número `n`."""
    base = [int(c) for c in f"{(n if n is not None else next(_contador)) + 100000000:09d}"[-9:]]
    if len(set(base)) == 1:                                      # 111.111.111 e parecidos: o cadastro estranha
        base[-1] = (base[-1] + 1) % 10
    numeros = list(base)
    for peso_inicial in (10, 11):
        soma = sum(d * p for d, p in zip(numeros, range(peso_inicial, 1, -1)))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    return "".join(str(d) for d in numeros)


def dados_do_cliente(nome, **extra):
    """O que o formulário de cliente manda quando está completo: tipo, CPF/CNPJ e endereço preenchidos (o resto é o que cada teste acrescentar)."""
    dados = {"nome": nome, "tipo_pessoa": "PF", "cpf_cnpj": cpf_de_teste(), "endereco": "Rua das Flores, 100"}
    dados.update(extra)
    return dados


def cpf_gravado(conn, cliente_id):
    """O CPF/CNPJ que o cliente já tem gravado (vazio se não tem): o teste que EDITA um cliente o manda de volta, porque o cadastro não deixa apagar o que já existe."""
    linha = conn.execute("SELECT cpf_cnpj FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    return (linha[0] if linha else None) or ""
