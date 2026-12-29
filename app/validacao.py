"""Valor e data do Financeiro (contas a receber, contas a pagar, caixa e custos de manutenção).

O que o formulário deixa passar e o banco aceitaria sem reclamar: "31/12/2026" digitado à mão num campo de data,
"2026-02-30" (um dia que não existe) e R$ 1 quatrilhão no valor. Uma conta com vencimento assim nunca vence (o
sistema compara datas como texto) e uma data ruim no caixa derrubava o "Faturamento por mês". Tudo que entra no
Financeiro passa por aqui primeiro:

- validar_valor(valor, rotulo)      maior que zero e até R$ 100 milhões
- validar_teto(valor, rotulo)       só o teto de R$ 100 milhões (campo que pode ficar em branco ou em zero: preços de
                                    equipamento, valor de aquisição, valor manual do relatório)
- validar_data(texto, rotulo)       dia que existe de verdade, com o ano entre 2000 e 2100
- validar_data_hora(texto, rotulo)  o mesmo para o campo de data e hora do pagamento (vazio = agora)
- data_do_banco(texto)              lê com tolerância uma data que já está no banco (None se não existir)
- data_anterior(a, b)               a data/hora "a" vem antes da "b"? (quando uma delas só tem o dia, compara só o dia)
- data_ainda_nao_chegou(texto)      a data/hora é depois de agora? (só o dia, se não tiver hora)
- data_alem_do_limite(texto, dias)  o dia está mais de `dias` dias à frente de hoje? (pede confirmação: relatório 30 dias, início de contrato 1 ano)
- ultimo_dia_sem_confirmar(dias)    o último dia que ainda vale sem confirmação ('AAAA-MM-DD'): a tela usa o mesmo dia que o servidor
- validar_motivo(texto)             o motivo de corrigir ou excluir um lançamento do caixa (obrigatório, até 200 letras)
- validar_nome(texto, informe, rotulo)   nome obrigatório (não vale só espaços) e até 120 caracteres: cliente, equipamento,
                                    fornecedor
- texto_de_varias_linhas(texto)    o texto de um <textarea>: quebra de linha conta 1 caractere (CRLF vira LF); o que não é texto vira ""
- validar_tamanho(texto, rotulo, limite) texto livre com limite: endereço e cidade até 200, observações até 500
- validar_textos(*campos)           vários textos de uma vez, cada um (rótulo, texto, limite): devolve o primeiro erro
- validar_uf(texto)                 uma das 27 siglas de estado (ou em branco): (mensagem de erro, sigla em maiúscula)
- validar_horimetro(leitura, rotulo) leitura de horímetro até 200.000 h
- validar_telefone(texto)           de 8 a 13 números (letras de anotação, como "(Paulo)", continuam permitidas), em até 150 caracteres
- separar_anotacoes(texto)          tira do telefone as anotações entre parênteses: (texto sem elas, [anotações])
- cpf_valido(digitos), cnpj_valido(digitos)   a conta do dígito verificador (só os números)
- aviso_de_documento(texto)         a frase de aviso quando um CPF ou CNPJ completo tem o dígito errado (só avisa, nunca recusa), ou None
- validar_forma_pagamento(texto, atual)  Boleto, Dinheiro, PIX ou TED (ou em branco): (mensagem de erro, forma já no padrão)
- validar_tipo_pessoa(tipo)         PF, PJ ou PENDENTE
- validar_dados_obrigatorios_do_cliente(tipo, cpf_cnpj, endereco, atual)  cliente novo: tipo (PF ou PJ), CPF/CNPJ e endereço obrigatórios; cliente que já existe: não apaga o que já tinha
- validar_tipo_precificacao(tipo)   pacote_periodo ou por_peca_dia
- validar_precos_do_equipamento(...)  equipamento de locação com os quatro preços preenchidos (todos maiores que zero, ou os quatro em 0 = cortesia); acessório com o preço dele
- aviso_da_ordem_dos_precos(...)    a frase de aviso quando os preços não seguem a ordem esperada do jeito de cobrar (só avisa), ou None
- ler_inteiro(texto, rotulo)        número inteiro de um campo de texto: (mensagem de erro, valor); vazio = (None, None)
- ler_decimal(texto, rotulo)        número com vírgula ou ponto de um campo de texto: (mensagem de erro, valor)

Cada validador devolve a mensagem de erro em português simples (para a tela); quem chama decide para onde voltar.
"""
import re
from datetime import date, datetime, timedelta

from app.dinheiro import centavos, finito

TETO_VALOR = 100_000_000          # R$ 100 milhões: acima disso, quase certo que sobrou um zero
TETO_FRETE_E_ACRESCIMO = 1_000_000  # R$ 1 milhão: frete e acréscimo de um contrato (o maior frete real é de algumas centenas)
ANO_MINIMO = 2000
ANO_MAXIMO = 2100
DIAS_A_FRENTE_DO_RELATORIO = 30                 # a data de um relatório (devolução, remessa, troca, assistência) até 30 dias à frente de hoje vale só com o aviso; além disso pede confirmação
DIAS_A_FRENTE_DO_INICIO_DO_CONTRATO = 365       # o início de um contrato até 1 ano à frente de hoje (reserva) vale sem pedir nada; além disso pede confirmação
LIMITE_MOTIVO = 200
FORMAS_DE_PAGAMENTO = ("Boleto", "Dinheiro", "PIX", "TED")     # as únicas que as telas oferecem, na ordem da lista
MODOS_DE_ENTREGA = (("entrega", "Entregamos na obra"), ("retirada", "Cliente retira na loja"))     # como o equipamento chega ao cliente e volta (a chave é o que fica gravado)
LIMITE_NOME = 120               # o maior nome que existe hoje tem 104
LIMITE_ENDERECO = 200           # endereço e cidade (o maior endereço que existe hoje tem 152)
LIMITE_OBSERVACOES = 500        # o maior texto de observações que existe hoje tem 302
LIMITE_CODIGO = 40              # número de contrato, de relatório, patrimônio, número de controle
LIMITE_EMAIL = 254              # o maior endereço de e-mail que existe
LIMITE_CONTATO = 30             # telefone e CNPJ dos dados da empresa, unidade de medida
LIMITE_HORIMETRO = 200_000      # horas: um motor dura algumas dezenas de milhares; acima disso, sobrou um zero
LIMITE_INTERVALO_HORAS = 20_000     # plano de manutenção "a cada X horas"
LIMITE_INTERVALO_MESES = 60         # plano "a cada X meses" (5 anos)
LIMITE_INTERVALO_DIAS = 1_825       # plano "a cada X dias em campo" e avisos em dias (5 anos)
UFS = ("AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR",
       "SC", "SP", "SE", "TO")
TELEFONE_MINIMO = 8             # fixo sem DDD
TELEFONE_MAXIMO = 13            # +55 com DDD e o 9º dígito
LIMITE_TELEFONE = 150           # o número mais a anotação entre parênteses (o nome de quem atende vai até LIMITE_NOME)
LIMITE_QUANTIDADE_TOTAL = 1_000_000
TIPOS_PESSOA = ("PF", "PJ", "PENDENTE")
TIPOS_PRECIFICACAO = ("pacote_periodo", "por_peca_dia")

# O limite de tamanho de cada campo de texto das telas, pelo `name` do campo (COD-08 da análise do frontend de 16/11/2026). É o MESMO que o servidor aplica ao gravar (README 9.1): a tela passa a
# barrar a digitação no limite (`maxlength`), e o servidor continua recusando, com a frase certa, o que chegar além dele. Os modelos pedem o número por aqui:
# `maxlength="{{ limite_do_campo('descricao') }}"`; um campo de texto novo entra nesta tabela (ou, se o servidor não limita, na lista de exceções de tests/test_limite_dos_campos.py).
LIMITE_POR_CAMPO = {
    **dict.fromkeys(("nome", "apelido", "razao_social", "nome_fantasia", "categoria", "descricao", "responsavel", "responsavel_recebimento", "quem_pagou", "pessoa", "empresa_nome",
                     "obra_bairro", "obra_cidade"), LIMITE_NOME),
    **dict.fromkeys(("endereco", "cidade", "empresa_endereco", "obra_rua"), LIMITE_ENDERECO),
    **dict.fromkeys(("motivo", "motivo_estoque", "excecao_motivo"), LIMITE_MOTIVO),
    **dict.fromkeys(("observacoes", "problema", "causa", "causa_provavel", "servico_realizado", "pecas_utilizadas", "condicao_equipamentos", "resultado"), LIMITE_OBSERVACOES),
    **dict.fromkeys(("numero_contrato", "numero_controle", "novo_numero_controle", "numero_original", "numero_relatorio", "patrimonio", "patrimonio_novo", "patrimonio_retirado"), LIMITE_CODIGO),
    **dict.fromkeys(("empresa_telefone", "empresa_cnpj", "unidade"), LIMITE_CONTATO),
    "telefone": LIMITE_TELEFONE, "email": LIMITE_EMAIL,
}


def limite_do_campo(nome):
    """O limite de caracteres do campo de texto `nome` (ver LIMITE_POR_CAMPO). Nome que não está na tabela levanta KeyError: o modelo não pode pedir um limite que o servidor não tem."""
    return LIMITE_POR_CAMPO[nome]


_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATA_HORA = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$")


def _moeda(valor):
    return "R$ " + f"{valor:,.2f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _sem_artigo(rotulo):
    """'O vencimento' -> 'o vencimento' (para frases como "Informe o vencimento.")."""
    return rotulo[:1].lower() + rotulo[1:]


def _passou_do_teto(rotulo):
    return f"{rotulo} passa do limite de {_moeda(TETO_VALOR)}. Confira se não sobrou algum zero."


def validar_teto(valor, rotulo="O valor"):
    """Só o teto, para campo que pode ficar em branco ou em zero (preço de equipamento, valor de aquisição, valor manual
    de relatório): vazio, zero e até R$ 100 milhões passam; acima disso, quase certo que sobrou um zero. Retorna a
    mensagem de erro, ou None."""
    if valor is None:
        return None
    try:
        if float(valor) > TETO_VALOR + 1:          # antes de converter para centavos: 1e30 nem cabe na conta
            return _passou_do_teto(rotulo)
        if centavos(valor) > TETO_VALOR * 100:
            return _passou_do_teto(rotulo)
    except (ValueError, ArithmeticError):
        return f"{rotulo} precisa ser um número válido."
    return None


def validar_valor(valor, rotulo="O valor"):
    """Valor em reais: maior que zero e até o teto. Retorna a mensagem de erro, ou None."""
    passou = _passou_do_teto(rotulo)
    try:
        if valor is None or not finito(valor):
            return f"{rotulo} precisa ser maior que zero."
        if float(valor) > TETO_VALOR + 1:          # antes de converter para centavos: 1e30 nem cabe na conta
            return passou
        if centavos(valor) <= 0:
            return f"{rotulo} precisa ser maior que zero."
        if centavos(valor) > TETO_VALOR * 100:
            return passou
    except (ValueError, ArithmeticError):
        return f"{rotulo} precisa ser um número válido."
    return None


def _dia(texto):
    """'AAAA-MM-DD' que existe no calendário -> date; qualquer outra coisa -> None."""
    if not _DATA.match(texto):
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def validar_data(texto, rotulo="A data"):
    """Data de conta ou lançamento, como sai do campo de data (AAAA-MM-DD): tem de existir de verdade e cair entre
    2000 e 2100 (fora disso é ano digitado errado). Retorna (mensagem de erro, None) ou (None, "AAAA-MM-DD")."""
    texto = (texto or "").strip()
    if not texto:
        return f"Informe {_sem_artigo(rotulo)}.", None
    dia = _dia(texto)
    if dia is None:
        return f"{rotulo} não é uma data válida. Escolha o dia, o mês e o ano no calendário.", None
    if not ANO_MINIMO <= dia.year <= ANO_MAXIMO:
        return f"{rotulo} está com o ano {dia.year}; o ano precisa estar entre {ANO_MINIMO} e {ANO_MAXIMO}. Confira o ano.", None
    return None, dia.isoformat()


def validar_data_hora(texto, rotulo="A data do pagamento"):
    """Data e hora do campo 'datetime-local' (AAAA-MM-DDTHH:MM) ou só a data. Vazio vale "agora": (None, None).
    Retorna (mensagem de erro, None) ou (None, "AAAA-MM-DD HH:MM" / "AAAA-MM-DD")."""
    texto = (texto or "").strip()
    if not texto:
        return None, None
    m = _DATA_HORA.match(texto)
    if not m:
        erro, dia = validar_data(texto, rotulo)
        return erro, dia
    erro, dia = validar_data(m.group(1), rotulo)
    if erro:
        return erro, None
    hora, minuto = int(m.group(2)), int(m.group(3))
    if hora > 23 or minuto > 59:
        return f"{rotulo} está com uma hora que não existe. Confira a hora e os minutos.", None
    return None, f"{dia} {hora:02d}:{minuto:02d}"


def data_do_banco(texto):
    """Lê o dia de uma data que já está gravada ('AAAA-MM-DD', com ou sem hora depois). Uma data que não existe (dado
    ruim que entrou antes das validações) volta None em vez de derrubar a tela: quem calcula por data ignora a linha
    e avisa."""
    if texto is None:
        return None
    return _dia(str(texto).strip()[:10])


def data_do_filtro(texto):
    """A data de um filtro do endereço (AAAA-MM-DD), ou vazio quando o endereço foi mexido à mão e não é uma data de verdade: o texto digitado não vai para a tela nem para a Atividade."""
    dia = data_do_banco(texto)
    return dia.isoformat() if dia else ""


def dias_desde(texto, hoje):
    """Quantos dias se passaram, POR DATA (a hora do dia não conta), de uma data gravada até `hoje` (nunca negativo); None se a data não existe. É a conta de todo "dias de atraso" e
    "dias em campo" das telas, a mesma da cobrança (dias_cobrados): um prazo de ontem às 20 h já é 1 dia de atraso hoje às 10 h, nas telas e na conta."""
    dia = data_do_banco(texto)
    return None if dia is None else max((hoje - dia).days, 0)


def data_anterior(a, b):
    """True se a data/hora "a" ('AAAA-MM-DD HH:MM' ou só 'AAAA-MM-DD') vem ANTES da "b". Quando uma das duas só tem o dia,
    compara só o dia (um relatório do mesmo dia do início do contrato não é "antes")."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    if len(a) <= 10 or len(b) <= 10:
        return a[:10] < b[:10]
    return a[:16] < b[:16]


def data_ainda_nao_chegou(texto, agora=None):
    """True se a data/hora ('AAAA-MM-DD HH:MM' ou só 'AAAA-MM-DD') é depois de agora. `agora` só existe para os testes."""
    texto = (texto or "").strip()
    if not texto:
        return False
    agora = agora or datetime.now()
    if len(texto) <= 10:
        return texto[:10] > agora.strftime("%Y-%m-%d")
    return texto[:16] > agora.strftime("%Y-%m-%d %H:%M")


def ultimo_dia_sem_confirmar(dias, hoje=None):
    """O último dia ('AAAA-MM-DD') que ainda vale sem pedir confirmação quando a regra é "até `dias` dias à frente de hoje". `hoje` só existe para os testes."""
    return ((hoje or date.today()) + timedelta(days=dias)).isoformat()


def data_alem_do_limite(texto, dias, hoje=None):
    """True se o DIA da data/hora ('AAAA-MM-DD', com ou sem hora) está mais de `dias` dias à frente de hoje (a hora do dia não conta). É o que pede a confirmação da pessoa: o ano
    digitado errado (2028 em vez de 2026) virava uma cobrança enorme e um contrato encerrado, com só um aviso depois de gravar (achado DAT-04 do teste de datas de 19/10/2026)."""
    dia = data_do_banco(texto)
    return dia is not None and dia.isoformat() > ultimo_dia_sem_confirmar(dias, hoje)


def _resumo(texto, tamanho=30):
    """O começo do texto digitado, para a mensagem (o campo pode ter vindo com centenas de letras)."""
    texto = " ".join((texto or "").split())
    return texto if len(texto) <= tamanho else texto[:tamanho].rstrip() + "…"


def texto_de_varias_linhas(texto):
    """O texto de uma caixa de várias linhas (<textarea>) como o sistema o guarda e confere: cada quebra de linha vale UM caractere (o navegador manda CRLF, dois, e a caixa
    com maxlength conta um só: sem isto um texto de 500 caracteres com quebras era recusado). Valor que não é texto (chamada direta, sem formulário) vira em branco."""
    if not isinstance(texto, str):
        return ""
    return texto.replace("\r\n", "\n").replace("\r", "\n")


def validar_tamanho(texto, rotulo, limite):
    """Texto livre com limite de tamanho: acima dele a gravação é recusada com a mensagem (nada é cortado em silêncio).
    Retorna a mensagem de erro, ou None."""
    if not isinstance(texto, str):      # em branco (None); e, nos testes que chamam a rota direto, o valor padrão do Form
        return None
    n = len(texto.strip())
    if n > limite:
        return f"{rotulo} está com {n} caracteres; o máximo é {limite}. Escreva de forma mais curta."
    return None


def validar_textos(*campos):
    """Vários textos livres de uma vez: cada campo é (rótulo, texto, limite). Devolve a mensagem do PRIMEIRO que passa do limite, ou None.
    Ex.: validar_textos(("A descrição", descricao, LIMITE_NOME), ("As observações", obs, LIMITE_OBSERVACOES))."""
    for rotulo, texto, limite in campos:
        erro = validar_tamanho(texto, rotulo, limite)
        if erro:
            return erro
    return None


def validar_uf(texto, rotulo="A UF"):
    """Sigla de estado: uma das 27 (maiúscula ou minúscula) ou em branco (o campo é opcional). Retorna (mensagem de erro, None) ou
    (None, sigla em maiúscula, ou "" se veio em branco)."""
    uf = (texto or "").strip().upper()
    if not uf:
        return None, ""
    if uf not in UFS:
        return f"{rotulo} \"{_resumo(texto, 10)}\" não é uma sigla de estado. Use a sigla do estado, por exemplo SP.", None
    return None, uf


def validar_horimetro(leitura, rotulo="A leitura do horímetro"):
    """Teto de uma leitura de horímetro (LIMITE_HORIMETRO horas): acima disso, quase certo que sobrou um zero. Recebe número ou
    None. Retorna a mensagem de erro, ou None."""
    if leitura is not None and leitura > LIMITE_HORIMETRO:
        lido = f"{leitura:,.1f}".replace(",", "§").replace(".", ",").replace("§", ".")
        limite = f"{LIMITE_HORIMETRO:,}".replace(",", ".")
        return f"{rotulo} ({lido} h) passa do limite de {limite} h. Confira se não sobrou algum zero."
    return None


def validar_nome(texto, informe, rotulo="O nome"):
    """Nome obrigatório de cliente, equipamento ou fornecedor: um campo só com espaços (o "required" do navegador aceita)
    deixava o registro em branco nas listas e nas buscas. `informe` é a frase para o campo vazio ("Informe o nome do
    cliente."). Retorna a mensagem de erro, ou None."""
    if not (texto or "").strip():
        return informe
    return validar_tamanho(texto, rotulo, LIMITE_NOME)


_RE_PARENTESES = re.compile(r"\(([^)]*)\)")
_RE_LETRA = re.compile(r"[A-Za-zÀ-ÿ]")


def separar_anotacoes(texto):
    """O telefone sem as anotações entre parênteses que têm letra, como "(vivo)" (cada uma vira um espaço; o DDD entre parênteses fica), e a lista delas.
    Só procura até o último ")": sem isso, um texto com muitos "(" sem fechar era relido inteiro a partir de cada um e travava o sistema."""
    anotacoes = []

    def tirar(achado):
        if not _RE_LETRA.search(achado[1]):
            return achado[0]
        anotacoes.append(achado[1])
        return " "

    fim = texto.rfind(")") + 1
    return _RE_PARENTESES.sub(tirar, texto[:fim]) + texto[fim:], anotacoes


def validar_telefone(texto):
    """Telefone digitado: conta só os números, de 8 a 13 (fixo sem DDD até +55 com DDD e o 9º dígito); as letras de
    anotação junto do número, como "(19) 99999.1122 (Paulo)", continuam permitidas. Dois telefones no mesmo campo
    passam de 13 números: cada um vai no seu. Retorna a mensagem de erro, ou None."""
    texto = (texto or "").strip()
    if not texto:
        return None
    n = sum(c.isdigit() for c in texto)
    visto = _resumo(texto)
    if n == 0:
        return f'O telefone "{visto}" não tem nenhum número. Digite o telefone com DDD, por exemplo (19) 99999-0000.'
    if n < TELEFONE_MINIMO:
        return (f'O telefone "{visto}" tem só {n} número{"" if n == 1 else "s"}; um telefone tem de {TELEFONE_MINIMO} a '
                f"{TELEFONE_MAXIMO}. Confira, com o DDD, por exemplo (19) 99999-0000.")
    if n > TELEFONE_MAXIMO:
        return (f'O telefone "{visto}" tem {n} números; o máximo é {TELEFONE_MAXIMO}. '
                "Se são dois telefones, cadastre cada um separado.")
    return validar_tamanho(texto, "O telefone", LIMITE_TELEFONE)


def cpf_valido(digitos):
    """O CPF (só os 11 números) passa na conta do dígito verificador? Sequência repetida (111.111.111-11) não vale."""
    if len(digitos) != 11 or not digitos.isdigit() or len(set(digitos)) == 1:
        return False
    for n in (9, 10):
        if (sum(int(digitos[i]) * (n + 1 - i) for i in range(n)) * 10 % 11) % 10 != int(digitos[n]):
            return False
    return True


def cnpj_valido(digitos):
    """O CNPJ (só os 14 números) passa na conta dos dois dígitos verificadores? Sequência repetida não vale."""
    if len(digitos) != 14 or not digitos.isdigit() or len(set(digitos)) == 1:
        return False
    for n, pesos in ((12, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)), (13, (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))):
        resto = sum(int(digitos[i]) * pesos[i] for i in range(n)) % 11
        if (0 if resto < 2 else 11 - resto) != int(digitos[n]):
            return False
    return True


def aviso_de_documento(texto):
    """Só AVISA (nunca recusa) quando um CPF ou CNPJ completo tem o dígito verificador errado: o cadastro é salvo do mesmo jeito, e a frase de
    aviso pede para conferir o documento. Documento em branco, ou sem a quantidade de números de um CPF (11) ou de um CNPJ (14), não dá aviso aqui
    (a quantidade errada já é recusada por validar_documento). Retorna a frase, ou None."""
    digitos = re.sub(r"\D", "", texto or "")
    if len(digitos) == 11 and not cpf_valido(digitos):
        nome = "CPF"
    elif len(digitos) == 14 and not cnpj_valido(digitos):
        nome = "CNPJ"
    else:
        return None
    return (f'O {nome} "{_resumo(texto)}" parece estar com algum número errado (o dígito final não confere). '
            "Ele foi salvo mesmo assim; confira o documento quando puder.")


def validar_forma_pagamento(texto, atual=None):
    """Forma de pagamento de uma conta ou de um pagamento: uma das quatro da lista (boleto, dinheiro, PIX ou TED) ou em
    branco (o campo é opcional). Aceita maiúscula ou minúscula e devolve a forma escrita do jeito da lista ("pix" vira
    "PIX"). `atual` é o que já estava gravado ao corrigir um registro: uma forma antiga que não está mais na lista
    (como "Cartão de crédito") pode continuar como está, para o valor ou a data poderem ser corrigidos sem trocá-la.
    Retorna (mensagem de erro, None) ou (None, forma)."""
    forma = (texto or "").strip()
    if not forma:
        return None, None
    for conhecida in FORMAS_DE_PAGAMENTO:
        if forma.casefold() == conhecida.casefold():
            return None, conhecida
    if atual and forma == str(atual).strip():
        return None, forma
    return "Escolha a forma de pagamento entre as da lista: boleto, dinheiro, PIX ou TED.", None


def validar_modo_de_entrega(texto):
    """Como o equipamento chega ao cliente: "entrega" (a loja leva até a obra e recolhe), "retirada" (o cliente busca e devolve na loja) ou em branco (não informado;
    o campo é opcional). Só alimenta a agenda do Dashboard. Valor que não é texto (chamada direta, sem formulário) vale em branco. Retorna (mensagem de erro, None) ou
    (None, a chave, ou None quando em branco)."""
    chave = texto.strip().casefold() if isinstance(texto, str) else ""
    if not chave:
        return None, None
    for conhecida, _rotulo in MODOS_DE_ENTREGA:
        if chave == conhecida:
            return None, conhecida
    return "Escolha como o equipamento vai e volta: entregamos na obra ou o cliente retira na loja (ou deixe em branco).", None


def rotulo_do_modo_de_entrega(chave):
    """O texto de um modo de entrega para mostrar ("entrega" vira "Entregamos na obra"); vazio quando não foi informado."""
    return dict(MODOS_DE_ENTREGA).get(chave or "", "")


def validar_tipo_pessoa(tipo):
    """O tipo de pessoa do cadastro de cliente tem de ser um dos da lista (a tela só oferece estes, mas um pedido de outro
    lugar mandava "XX" e o banco recusava com erro). Retorna a mensagem de erro, ou None."""
    if tipo not in TIPOS_PESSOA:
        return "Escolha o tipo de pessoa: pessoa física, pessoa jurídica ou não informado."
    return None


def validar_dados_obrigatorios_do_cliente(tipo_pessoa, cpf_cnpj, endereco, atual=None):
    """Tipo de pessoa (física ou jurídica), CPF/CNPJ e endereço são obrigatórios no cadastro do cliente (pedido do dono, 19/11/2026).

    Cliente NOVO (`atual` vazio): os três são exigidos; "não informado" não vale como tipo. Cliente que já existe (`atual` = a linha gravada, com tipo_pessoa, cpf_cnpj e endereco): o que ele
    JÁ TEM não pode ser apagado (nem o tipo voltar para "não informado"), mas o que ele não tinha continua podendo ficar em branco: muitos clientes antigos da planilha não têm
    um dos três, e exigir tudo na edição travaria até corrigir um telefone ou um apelido desses cadastros. Só confere se há o que foi pedido; o formato do número e o tamanho do texto são
    de outros validadores. Retorna a mensagem de erro em português simples, ou None."""
    def tem(texto):
        return bool((texto or "").strip())

    novo = atual is None
    if novo or atual["tipo_pessoa"] in ("PF", "PJ"):
        if tipo_pessoa not in ("PF", "PJ"):
            return ("Escolha o tipo de pessoa: pessoa física ou pessoa jurídica." if novo else
                    "Este cliente já tem o tipo de pessoa cadastrado: escolha pessoa física ou pessoa jurídica (não dá para voltar para \"não informado\").")
    if (novo or tem(atual["cpf_cnpj"])) and not tem(cpf_cnpj):
        return ("Informe o CPF ou o CNPJ do cliente." if novo else
                "Este cliente já tem CPF/CNPJ cadastrado: não dá para deixar em branco. Se o número estiver errado, digite o certo.")
    if (novo or tem(atual["endereco"])) and not tem(endereco):
        return ("Informe o endereço do cliente." if novo else
                "Este cliente já tem endereço cadastrado: não dá para deixar em branco. Se estiver errado, digite o certo.")
    return None


def validar_precos_do_equipamento(tipo_negocio, preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda):
    """Um equipamento de locação precisa dos QUATRO preços (diária, semana, quinzena e mês) preenchidos, e um acessório, do preço dele (maior que zero). Em branco (None) não vale:
    é campo não preenchido. O 0 vale, mas só nos quatro de uma vez: os quatro em 0 são um equipamento em CORTESIA (não é cobrado e só entra nos contratos para controlar a
    quantidade — decisão do dono em 12/10/2026); misturar 0 com preço seria um período de graça por engano e é recusado. Retorna a mensagem de erro, ou None."""
    if tipo_negocio == "venda":
        if not (preco_venda or 0) > 0:
            return "Informe o preço do acessório (maior que zero): sem preço ele entraria no contrato cobrando R$ 0,00."
        return None
    precos = (("diária", preco_diaria), ("semana", preco_semana), ("quinzena", preco_quinzena), ("mês", preco_mes))

    def quais(nomes):
        return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]
    em_branco = [nome for nome, v in precos if v is None or v == ""]
    if em_branco:
        return (f"Preencha os quatro preços de locação (diária, semana, quinzena e mês). Para um equipamento em cortesia (que não é cobrado), "
                f"preencha os quatro com 0. Falta: {quais(em_branco)}.")
    zerados = [nome for nome, v in precos if not v > 0]
    if zerados and len(zerados) < len(precos):
        return (f"Os quatro preços de locação precisam ser maiores que zero, ou os quatro iguais a 0 (equipamento em cortesia, que não é cobrado). "
                f"Está em 0: {quais(zerados)}.")
    return None


def aviso_da_ordem_dos_precos(tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes):
    """Só AVISA (o equipamento é salvo do mesmo jeito) quando os preços não seguem a ordem esperada do jeito de cobrar. Pacote fechado por período: diária, semana,
    quinzena e mês nunca diminuem (o pacote maior não custa menos que o menor). Taxa por peça e por dia: a taxa nunca aumenta da diária para o mês. Preço zerado
    (período que a empresa não oferece) fica de fora da conta. Retorna a frase de aviso, ou None."""
    precos = [(nome, v) for nome, v in (("diária", preco_diaria), ("semana", preco_semana), ("quinzena", preco_quinzena), ("mês", preco_mes)) if (v or 0) > 0]
    por_peca = tipo_precificacao == "por_peca_dia"
    for (nome_a, a), (nome_b, b) in zip(precos, precos[1:]):
        if (b > a) if por_peca else (b < a):
            esperado = ("a taxa por peça e por dia deve ir diminuindo da diária para o mês" if por_peca
                        else "diária, semana, quinzena e mês devem ir aumentando")
            return (f"Atenção: os preços não seguem a ordem esperada ({nome_b} {'maior' if por_peca else 'menor'} que {nome_a}): {esperado}. "
                    "Salvei do jeito que está; confira se não houve engano.")
    return None


def validar_tipo_precificacao(tipo):
    """Como o equipamento é cobrado: pacote fechado por período ou taxa por peça e por dia. Qualquer outro texto era
    gravado no equipamento e depois confundia a cobrança. Retorna a mensagem de erro, ou None."""
    if tipo not in TIPOS_PRECIFICACAO:
        return "Escolha como o equipamento é cobrado: pacote fechado por período ou taxa por peça e por dia."
    return None


def ler_inteiro(texto, rotulo, maximo=None):
    """Número inteiro de um campo que chega como texto (vazio = campo opcional em branco). "abc" e "2.5" dão a mensagem
    em vez de um erro. Aceita também um número já pronto (quem chama a rota direto, nos testes). Retorna
    (mensagem de erro, None) ou (None, valor)."""
    if isinstance(texto, int) and not isinstance(texto, bool):
        valor = texto
    else:
        bruto = ("" if texto is None else str(texto)).strip()
        if not bruto:
            return None, None
        if not re.fullmatch(r"[+-]?\d+", bruto):
            return f"{rotulo} precisa ser um número inteiro, por exemplo 10.", None
        valor = int(bruto)
    if maximo is not None and valor > maximo:
        return f"{rotulo} passa do limite de {maximo:,}. Confira se não sobrou algum zero.".replace(",", "."), None
    return None, valor


def ler_decimal(texto, rotulo):
    """Número com vírgula ou ponto de um campo que chega como texto (vazio = None). "abc" ou "1.500,50" dão a mensagem
    em vez de um erro (o ponto de milhar não vale: escreva 1500,50). "nan" e "inf" passam e são barrados logo depois,
    junto com os outros valores inválidos. Aceita também um número já pronto. Retorna (mensagem de erro, None) ou
    (None, valor)."""
    if isinstance(texto, (int, float)) and not isinstance(texto, bool):
        return None, float(texto)
    bruto = ("" if texto is None else str(texto)).strip()
    if not bruto:
        return None, None
    try:
        return None, float(bruto.replace(",", "."))
    except ValueError:
        return f"{rotulo} precisa ser um número, por exemplo 60,50.", None


def validar_motivo(texto):
    """Motivo de corrigir ou excluir um lançamento do caixa: obrigatório, em uma linha só (quebras de linha e espaços
    repetidos viram um espaço) e até 200 caracteres. Retorna (mensagem de erro, None) ou (None, texto limpo)."""
    texto = " ".join((texto or "").split())
    if not texto:
        return "Explique o motivo: ele é obrigatório para corrigir ou excluir um lançamento do caixa.", None
    if len(texto) > LIMITE_MOTIVO:
        return (f"O motivo está com {len(texto)} caracteres; o máximo é {LIMITE_MOTIVO}. "
                "Escreva de forma mais curta."), None
    return None, texto
