"""Cadastros de clientes, fornecedores e equipamentos: normalização e validação de documento (CPF/CNPJ), inscrição, CEP, e-mail e telefone, detecção de cadastro
repetido, telefones do cliente e a exclusão de um equipamento (com o que o impede).
"""

import re
import unicodedata

from app.database import ate_alguem_gravar
from app.utils.apresentacao import plural
from app.validacao import LIMITE_EMAIL, separar_anotacoes, validar_tamanho


def normalizar_documento(cpf_cnpj):
    """Só os dígitos do CPF/CNPJ (sem pontuação), ou None se vazio."""
    if not cpf_cnpj:
        return None
    digitos = re.sub(r"\D", "", cpf_cnpj)
    return digitos or None


def classificar_documentos_duplicados(documentos):
    """Decide o que fazer com um grupo de cadastros de mesmo nome, dado os
    documentos (CPF/CNPJ) de cada um — regra definida explicitamente pelo
    usuário em 2026-09-15, usada tanto para saneamento do banco já existente
    quanto (automaticamente) em toda migração futura de planilha:

    - CPF é a identidade real da pessoa: dois CPFs diferentes são duas
      pessoas diferentes, mesmo com nome idêntico — mesmo que os números
      pareçam um erro de digitação (não tentamos adivinhar isso). O mesmo
      vale para dois CNPJs diferentes.
    - Documento ausente não conta como "diferente" — pode ser preenchido a
      partir de outro cadastro do mesmo grupo.
    - A única mistura tratada como MESMA pessoa é CPF + CNPJ juntos: nesse
      caso o CNPJ é a pessoa jurídica dela, e prevalece como documento do
      cadastro final.

    Retorna um de:
      "MESCLAR"                — mesmo documento (ou só um preenchido)
      "MESCLAR_CNPJ_PREVALECE" — CPF de um lado e CNPJ do outro
      "PESSOAS_DIFERENTES"     — dois CPFs (ou dois CNPJs) diferentes entre si
    """
    valores = {normalizar_documento(d) for d in documentos if normalizar_documento(d)}
    if len(valores) <= 1:
        return "MESCLAR"
    tem_cnpj = any(len(v) == 14 for v in valores)
    tem_cpf = any(len(v) == 11 for v in valores)
    if tem_cnpj and tem_cpf and len(valores) == 2:
        return "MESCLAR_CNPJ_PREVALECE"
    return "PESSOAS_DIFERENTES"


def cadastro_com_mesmo_documento(conn, cpf_cnpj, excluir_id=None):
    """{"id", "nome"} de outro cliente ATIVO com o mesmo CPF/CNPJ (mesma normalização usada na migração — só os
    dígitos), ou None. O cliente com restrição ("não alugar novamente") conta mesmo inativo, vem primeiro e traz
    "restrito": True; só não conta o cadastro que saiu numa união (vale o que ficou). A tela de cadastro usa o id para o link "Abrir esse cadastro" do aviso que vem ANTES de
    salvar (MEL-10 da revisão geral de 10/11/2026)."""
    doc = normalizar_documento(cpf_cnpj)
    if not doc:
        return None
    for r in conn.execute(
        """SELECT id, nome, cpf_cnpj, restricao FROM clientes c WHERE cpf_cnpj IS NOT NULL AND id IS NOT ?
           AND (ativo=1 OR (restricao=1 AND NOT EXISTS (SELECT 1 FROM uniao_clientes u WHERE u.removido_id=c.id AND u.desfeito_em IS NULL)))
           ORDER BY restricao DESC, id""",
        (excluir_id,),
    ).fetchall():
        if normalizar_documento(r["cpf_cnpj"]) == doc:
            return {"id": r["id"], "nome": r["nome"], **({"restrito": True} if r["restricao"] else {})}
    return None


def cliente_com_mesmo_documento(conn, cpf_cnpj, excluir_id=None):
    """Nome de outro cliente ATIVO com o mesmo CPF/CNPJ, ou None. Usado para avisar (nunca bloquear) de uma
    possível duplicidade ao cadastrar/editar um cliente do dia a dia: homônimos legítimos existem, então isso
    nunca impede salvar."""
    achado = cadastro_com_mesmo_documento(conn, cpf_cnpj, excluir_id)
    return achado["nome"] if achado else None


def fornecedor_com_mesmo_documento(conn, cnpj_cpf, excluir_id=None):
    """Mesma ideia de cliente_com_mesmo_documento, para fornecedores ATIVOS (campo cnpj_cpf)."""
    doc = normalizar_documento(cnpj_cpf)
    if not doc:
        return None
    for r in conn.execute(
        "SELECT id, razao_social, nome_fantasia, cnpj_cpf FROM fornecedores WHERE ativo=1 AND cnpj_cpf IS NOT NULL AND id IS NOT ?",
        (excluir_id,),
    ).fetchall():
        if normalizar_documento(r["cnpj_cpf"]) == doc:
            return r["nome_fantasia"] or r["razao_social"]
    return None


def equipamento_com_mesmo_nome(conn, nome, excluir_id=None):
    """Nome (o mesmo, na grafia já cadastrada) de outro equipamento ATIVO com o nome igual (sem diferença
    de maiúsculas/espaços nas pontas), ou None — equipamentos não têm documento, então a checagem de
    duplicidade aqui é por nome. Só avisa, nunca bloqueia."""
    alvo = (nome or "").strip().casefold()
    if not alvo:
        return None
    for r in conn.execute(
        "SELECT id, nome FROM equipamentos WHERE ativo=1 AND id IS NOT ?", (excluir_id,)
    ).fetchall():
        if (r["nome"] or "").strip().casefold() == alvo:
            return r["nome"]
    return None


def _chave_da_categoria(texto):
    """A categoria sem acento, sem diferença de maiúscula e com os espaços do meio contados uma vez só: duas grafias com a mesma chave são a MESMA categoria."""
    sem_acento = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii")
    return " ".join(sem_acento.casefold().split())


def categorias_dos_equipamentos(conn):
    """As categorias já usadas nos equipamentos, uma por categoria (se a mesma foi escrita de dois jeitos, vale o jeito mais usado), em ordem alfabética sem acento. É a lista de
    sugestões do campo Categoria do formulário de equipamento."""
    grafias = {}
    for r in conn.execute("SELECT TRIM(categoria) AS c, COUNT(*) AS n FROM equipamentos WHERE TRIM(COALESCE(categoria, '')) <> '' GROUP BY TRIM(categoria)").fetchall():
        grafias.setdefault(_chave_da_categoria(r["c"]), []).append((-r["n"], r["c"]))
    escolhidas = [min(g)[1] for g in grafias.values()]               # a mais usada; empate: a primeira em ordem alfabética
    return sorted(escolhidas, key=lambda c: (_chave_da_categoria(c), c))


def categoria_na_grafia_cadastrada(conn, texto):
    """O que gravar no campo Categoria: o texto com os espaços arrumados ou, se já existe uma categoria igual (sem diferença de acento, maiúscula ou espaço), a grafia que já está
    cadastrada — assim "cavaletes" não vira uma segunda categoria ao lado de "Cavaletes". Categoria nova entra como foi digitada: ela passa a existir ao salvar o equipamento e aparece
    nas sugestões das próximas vezes (não há cadastro de categorias à parte). Em branco: None."""
    limpo = " ".join(str(texto or "").split())
    if not limpo:
        return None
    chave = _chave_da_categoria(limpo)
    for existente in categorias_dos_equipamentos(conn):
        if _chave_da_categoria(existente) == chave:
            return existente
    return limpo


def _com_numero(n, singular, plural_):
    return plural(n, singular, plural_)


def _lista_em_texto(partes):
    """['a', 'b', 'c'] -> 'a, b e c'."""
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


def vinculos_do_equipamento(conn, equip_id):
    """O que está ligado a um equipamento, em números. `contratos` (itens e acessórios de contrato), `trocas` (relatórios em que ele entrou
    no lugar de outro equipamento) e `os` (ordens de serviço) são HISTÓRICO: excluir o equipamento o perderia ou o deixaria
    sem ligação. O resto (`unidades`, `leituras` de horímetro, `planos` de manutenção e `precos` alterados) é só do próprio
    cadastro e sai junto com ele."""
    def contar(consulta):
        return conn.execute(consulta, (equip_id,)).fetchone()[0]
    return {
        "contratos": conn.execute(      # itens de contrato e acessórios (preço único) do contrato, cada contrato uma vez só
            "SELECT COUNT(*) FROM (SELECT locacao_id FROM locacao_itens WHERE equipamento_id=? UNION SELECT locacao_id FROM locacao_acessorios WHERE equipamento_id=?)",
            (equip_id, equip_id)).fetchone()[0],
        "trocas": contar("SELECT COUNT(DISTINCT relatorio_id) FROM relatorio_movimentacoes WHERE equipamento_substituto_id=?"),
        "os": contar("SELECT COUNT(*) FROM manutencao_os WHERE equipamento_id=?"),
        "unidades": contar("SELECT COUNT(*) FROM equipamento_unidades WHERE equipamento_id=?"),
        "leituras": contar(
            "SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id IN (SELECT id FROM equipamento_unidades WHERE equipamento_id=?)"),
        "planos": contar("SELECT COUNT(*) FROM manutencao_planos WHERE equipamento_id=?"),
        "precos": contar("SELECT COUNT(*) FROM equipamento_preco_historico WHERE equipamento_id=?"),
    }


def motivo_para_nao_excluir_equipamento(nome, vinculos):
    """Por que o equipamento não pode ser excluído (texto para a tela), ou None se pode. Quem já foi alugado, trocado ou
    mandado para a manutenção fica: o que se faz com ele é marcar como Inativo, que o tira dos contratos novos e guarda o histórico."""
    motivos = []
    if vinculos["contratos"]:
        motivos.append(f"aparece em {_com_numero(vinculos['contratos'], 'contrato', 'contratos')}")
    if vinculos["trocas"]:
        motivos.append(f"entrou no lugar de outro equipamento em {_com_numero(vinculos['trocas'], 'troca', 'trocas')}")
    if vinculos["os"]:
        motivos.append(f"tem {_com_numero(vinculos['os'], 'ordem de serviço', 'ordens de serviço')} de manutenção")
    if not motivos:
        return None
    return (f'Não dá para excluir "{nome}": {_lista_em_texto(motivos)}. Excluí-lo apagaria esse histórico. '
            'Se só quer parar de usar, mude a situação dele para "Inativo" e salve.')


def aviso_de_exclusao_do_equipamento(nome, vinculos):
    """Texto da confirmação do botão Excluir (equipamento que pode ser excluído): o que sai junto com ele."""
    juntos = []
    if vinculos["unidades"]:
        texto = _com_numero(vinculos["unidades"], "unidade cadastrada", "unidades cadastradas")
        if vinculos["leituras"]:
            texto += f" (com {_com_numero(vinculos['leituras'], 'leitura de horímetro', 'leituras de horímetro')})"
        juntos.append(texto)
    if vinculos["planos"]:
        juntos.append(_com_numero(vinculos["planos"], "plano de manutenção", "planos de manutenção"))
    if vinculos["precos"]:
        juntos.append(_com_numero(vinculos["precos"], "alteração de preço no histórico", "alterações de preço no histórico"))
    texto = f'Excluir "{nome}" permanentemente? Ele não está em nenhum contrato nem ordem de serviço, então nenhum histórico se perde.'
    if juntos:
        texto += f" Serão apagados junto: {_lista_em_texto(juntos)}."
    return texto + ' Essa ação não pode ser desfeita. Se só quer parar de usar, prefira mudar a situação para "Inativo". Excluir mesmo assim?'


def excluir_equipamento(conn, equip_id, confirmado=False):
    """Exclui um equipamento de vez (diferente de Inativo, que o deixa na lista). Retorna (erro, info): `erro` é a mensagem
    (ou None) e `info` = {"nome", "vinculos"}.

    - equipamento com histórico (itens de contrato, trocas, ordens de serviço) NÃO se exclui: o contrato ficaria sem a ligação com ele
      e as ordens de serviço e seus custos seriam apagadas junto;
    - o resto do cadastro sai com ele: unidades, leituras de horímetro, planos de manutenção, histórico de preço e os itens dele na
      Fila de revisão;
    - só vale com a confirmação marcada (`confirmado`), que o botão da tela já manda."""
    equip = conn.execute("SELECT id, nome FROM equipamentos WHERE id=?", (equip_id,)).fetchone()
    if not equip:
        return "Equipamento não encontrado. Volte à lista e abra de novo.", None
    vinculos = vinculos_do_equipamento(conn, equip_id)
    motivo = motivo_para_nao_excluir_equipamento(equip["nome"], vinculos)
    if motivo:
        return motivo, None
    if not confirmado:
        return "Confirme a exclusão pelo botão Excluir, na tela do equipamento.", None
    conn.execute("DELETE FROM revisao_pendente WHERE entidade_tipo='equipamento' AND entidade_id=?", (equip_id,))
    conn.execute("DELETE FROM equipamentos WHERE id=?", (equip_id,))
    return None, {"nome": equip["nome"], "vinculos": vinculos}


_RE_TELEFONE_DDD = re.compile(r"\((\d{2,3})\)")


_RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validar_documento(cpf_cnpj: str, tipo_pessoa: str = "PENDENTE"):
    """Validação leve de CPF/CNPJ — só confere a quantidade de dígitos (11 para
    CPF, 14 para CNPJ), não o dígito verificador. Documento vazio é sempre válido
    (o campo é opcional). Retorna a mensagem de erro, ou None se estiver ok."""
    digitos = re.sub(r"\D", "", cpf_cnpj or "")
    if not digitos:
        if (cpf_cnpj or "").strip():      # preenchido, mas sem nenhum número ("abcdefghijk"): não é um documento
            return (f'O CPF/CNPJ "{" ".join(cpf_cnpj.split())[:30]}" não tem nenhum número. '
                    "Digite só os números (11 para CPF, 14 para CNPJ) ou deixe em branco.")
        return None
    if tipo_pessoa == "PF" and len(digitos) != 11:
        return f'CPF "{cpf_cnpj}" deveria ter 11 números (tem {len(digitos)}).'
    if tipo_pessoa == "PJ" and len(digitos) != 14:
        return f'CNPJ "{cpf_cnpj}" deveria ter 14 números (tem {len(digitos)}).'
    if tipo_pessoa not in ("PF", "PJ") and len(digitos) not in (11, 14):
        return f'"{cpf_cnpj}" não parece um CPF (11 números) nem um CNPJ (14 números) válido.'
    return None


def digitos_verificadores_conferem(cpf_cnpj):
    """True se os dígitos verificadores do CPF (11 números) ou do CNPJ (14) conferem, False se não conferem, None se não tem 11 nem 14 números (ou são todos iguais). É só uma PISTA para a
    pessoa decidir qual de dois documentos parecidos está certo (na união de cadastros): o cadastro não recusa documento por isso, a validação do sistema só conta os dígitos."""
    d = normalizar_documento(cpf_cnpj)
    if not d or len(d) not in (11, 14) or len(set(d)) == 1:
        return None
    numeros = [int(x) for x in d]
    if len(numeros) == 11:
        for posicao in (9, 10):
            soma = sum(numeros[k] * (posicao + 1 - k) for k in range(posicao))
            if (soma * 10 % 11) % 10 != numeros[posicao]:
                return False
        return True
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for posicao, p in ((12, pesos), (13, [6] + pesos)):
        resto = sum(numeros[k] * p[k] for k in range(posicao)) % 11
        if numeros[posicao] != (0 if resto < 2 else 11 - resto):
            return False
    return True


LIMITE_INSCRICAO_IDENTIDADE = 40


def validar_inscricao_identidade(texto: str):
    """Inscrição estadual / identidade é opcional e de texto livre (cada estado escreve a inscrição de um jeito, e o RG
    pode ter letras, pontos, hífen e o órgão emissor). Só limita o tamanho, para não estragar o cabeçalho da ficha do
    cliente. Retorna a mensagem de erro, ou None se estiver ok."""
    n = len((texto or "").strip())
    if n > LIMITE_INSCRICAO_IDENTIDADE:
        return (f"Inscrição estadual / identidade está com {n} caracteres; o máximo é {LIMITE_INSCRICAO_IDENTIDADE}. "
                "Escreva só o número (e o órgão, se quiser).")
    return None


def validar_cep(cep: str):
    """CEP vazio é sempre válido (o campo é opcional). Só confere a quantidade de números — 8, com ou sem
    hífen e pontos —, não se o CEP existe. Retorna a mensagem de erro, ou None se estiver ok."""
    texto = (cep or "").strip()
    if not texto:
        return None
    digitos = re.sub(r"\D", "", texto)
    if len(digitos) != 8:
        return f'CEP "{texto}" deveria ter 8 números (tem {len(digitos)}), por exemplo 13010-000.'
    return None


def formatar_cep(cep: str):
    """O CEP é guardado sempre no mesmo formato, 00000-000: "13010000", "13.010-000" e "13010-000" viram
    "13010-000". Vazio (ou com quantidade errada de números, o que validar_cep já recusa) vira None."""
    digitos = re.sub(r"\D", "", cep or "")
    return f"{digitos[:5]}-{digitos[5:]}" if len(digitos) == 8 else None


def formatar_documento(texto):
    """O CPF/CNPJ do cliente é guardado com a pontuação de sempre, igual aos que vieram da planilha: 11 números viram 000.000.000-00 e 14 viram
    00.000.000/0000-00 ("52998224725" e "529.982.247-25" ficam iguais). Outra quantidade de números (que validar_documento já recusa) fica como foi
    digitada; vazio vira None."""
    texto = (texto or "").strip()
    digitos = re.sub(r"\D", "", texto)
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    if len(digitos) == 14:
        return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    return texto or None


# Uma busca que só tem números e sinais de telefone ou documento (dígitos, espaço, parênteses, ponto, traço, barra, +) e pelo menos 3 dígitos procura também no telefone e no
# CPF/CNPJ SEM a pontuação (MEL-02 da revisão geral de 10/11/2026). Com qualquer letra ("R008-2", "BET-01") nunca procura aí: traria clientes à toa.
SO_NUMEROS_E_SINAIS = re.compile(r"[\d\s().\-/+]+")
MINIMO_DE_DIGITOS = 3


def sem_pontuacao_sql(coluna):
    """A coluna como SQL, sem os sinais de documento e de telefone (. - / ( ) espaço +): 11.222.333/0001-81 vira 11222333000181 e (19) 99628-1234 vira 19996281234."""
    for sinal in (".", "-", "/", "(", ")", " ", "+"):
        coluna = f"REPLACE({coluna}, '{sinal}', '')"
    return coluna


def digitos_da_busca(q):
    """'%<só os números>%' quando a busca tem só números e sinais de documento ou telefone e pelo menos 3 números ("529.982.247-25", "52998224725"); senão
    None. Comparado (LIKE) com sem_pontuacao_sql da coluna do CPF/CNPJ, acha o documento gravado com ou sem pontos; None numa comparação LIKE nunca acerta."""
    q = (q or "").strip()
    digitos = re.sub(r"\D", "", q)
    if q and SO_NUMEROS_E_SINAIS.fullmatch(q) and len(digitos) >= MINIMO_DE_DIGITOS:
        return f"%{digitos}%"
    return None


def validar_email(email: str):
    """E-mail vazio é sempre válido (campo opcional). Só confere o formato
    básico (algo@algo.algo), não se o endereço existe de fato. O tamanho é conferido antes do formato: um texto enorme travava o sistema."""
    if not email or not email.strip():
        return None
    erro = validar_tamanho(email, "O e-mail", LIMITE_EMAIL)
    if erro:
        return erro
    if not _RE_EMAIL.match(email.strip()):
        return f'"{email}" não parece um e-mail válido.'
    return None


def partes_telefone(bruto: str):
    """Decompõe um telefone em texto livre (formato solto da planilha original) em
    (chave, ddd, local_fmt, nota). `chave` identifica o número em si — ignora o DDD
    (variação de área é quase sempre erro de digitação, não um número diferente) e
    normaliza o 9º dígito do celular (ex.: "9876.5432" e "99876.5432" são o mesmo
    número, só que um foi digitado no formato antigo de 8 dígitos) — para permitir
    reconhecer duplicatas mesmo com essas variações. `chave` vem None quando o texto
    não tem dígitos suficientes para ser um telefone de fato (ex.: só um nome)."""
    bruto = (bruto or "").strip()
    if not bruto:
        return None, None, "", None

    resto, anotacoes = separar_anotacoes(bruto)
    notas = [n.strip() for n in anotacoes if n.strip()]
    ddd_match = _RE_TELEFONE_DDD.search(resto)
    ddd = ddd_match.group(1)[:2] if ddd_match else None
    resto = _RE_TELEFONE_DDD.sub(" ", resto)
    digitos = re.sub(r"\D", "", resto)

    if not ddd and len(digitos) in (10, 11):
        ddd, digitos = digitos[:2], digitos[2:]

    local = digitos
    if len(local) == 8 and local[0] in "6789":
        local = "9" + local  # celular antigo sem o 9º dígito

    nota = ", ".join(dict.fromkeys(notas)) or None
    if not local:
        return None, ddd, "", nota

    if len(local) == 9:
        local_fmt = f"{local[:5]}-{local[5:]}"
    elif len(local) == 8:
        local_fmt = f"{local[:4]}-{local[4:]}"
    else:
        local_fmt = local

    return local, ddd, local_fmt, nota


def formatar_telefone(ddd, local_fmt, nota):
    base = f"({ddd}) {local_fmt}" if ddd else local_fmt
    return f"{base} ({nota})" if nota else base


def link_whatsapp(ddd, local):
    """Monta o link wa.me para abrir uma conversa direta no WhatsApp com o número.
    Só gera o link quando dá pra montar o número completo com confiança: precisa do
    DDD (sem ele não tem como completar o número) e de um celular de 9 dígitos —
    telefone fixo (8 dígitos) não tem WhatsApp, então nesses casos não vira link."""
    if not ddd or not local or len(local) != 9:
        return None
    return f"https://wa.me/55{ddd}{local}"


def ultimos_digitos_do_telefone(texto):
    """Os 8 últimos dígitos do número, sem a anotação entre parênteses ("(vivo)", "(Paulo)") e sem o DDD nem o 9 a mais: serve para reconhecer o mesmo telefone escrito de jeitos diferentes
    ("(19) 99900-2639" e "(19) 9900-2639" são o mesmo). None quando o texto não tem 8 dígitos. É a mesma regra da limpeza dos dados (tools/limpeza, digitos_do_telefone)."""
    numero = re.sub(r"\D", "", separar_anotacoes(texto or "")[0])
    return numero[-8:] if len(numero) >= 8 else None


@ate_alguem_gravar
def telefones_cadastrados(conn):
    """{cliente: [telefone, ...]} de todos, na ordem do cadastro: para uma lista com muitos clientes não perguntar um por um (ver telefones_do_cliente)."""
    todos = {}
    for r in conn.execute("SELECT cliente_id, telefone FROM cliente_telefones ORDER BY id").fetchall():
        todos.setdefault(r["cliente_id"], []).append(r["telefone"])
    return todos


def telefones_do_cliente(conn, cliente_id, cadastrados=None):
    """Telefones de um cliente, na ordem em que foram cadastrados: [{"texto", "whatsapp"}] — `whatsapp` é o
    link wa.me quando o número é um celular com DDD (o mesmo link da ficha do cliente), senão None. `cadastrados` = telefones_cadastrados(conn), quando quem chama vai perguntar por muitos."""
    telefones = []
    textos = ([r["telefone"] for r in conn.execute("SELECT telefone FROM cliente_telefones WHERE cliente_id=? ORDER BY id", (cliente_id,)).fetchall()]
              if cadastrados is None else cadastrados.get(cliente_id, ()))
    for texto in textos:
        chave, ddd, _local_fmt, _nota = partes_telefone(texto)
        telefones.append({"texto": texto, "whatsapp": link_whatsapp(ddd, chave)})
    return telefones


def linhas_dos_telefones(conn, cliente_id):
    """Os telefones do cliente como linhas (id, telefone), na ordem em que foram cadastrados (a consulta mora aqui e é usada por salvar_telefone e pela união de cadastros)."""
    return conn.execute("SELECT id, telefone FROM cliente_telefones WHERE cliente_id=? ORDER BY id", (cliente_id,)).fetchall()


def salvar_telefone(conn, cliente_id: int, bruto: str, pessoa: str = None):
    """Insere um telefone para o cliente — mas se já existir um equivalente (mesmo
    número, ignorando variação de DDD e do 9º dígito), mescla no registro existente
    em vez de criar uma entrada duplicada, combinando as notas (nome/operadora) de
    ambos quando houver. `pessoa`, quando informado, tem prioridade sobre uma nota
    que porventura já venha embutida no texto digitado (ex.: "(esposa)")."""
    bruto = (bruto or "").strip()
    if not bruto:
        return
    pessoa = (pessoa or "").strip() or None
    chave, ddd, local_fmt, nota_embutida = partes_telefone(bruto)
    nota = pessoa or nota_embutida
    if chave is None:
        texto = f"{bruto} ({pessoa})" if pessoa else bruto
        conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", (cliente_id, texto))
        return
    for row in linhas_dos_telefones(conn, cliente_id):
        e_chave, e_ddd, _, e_nota = partes_telefone(row["telefone"])
        if e_chave == chave:
            notas_combinadas = ", ".join(dict.fromkeys(n for n in [e_nota, nota] if n)) or None
            final = formatar_telefone(ddd or e_ddd, local_fmt, notas_combinadas)
            conn.execute("UPDATE cliente_telefones SET telefone=? WHERE id=?", (final, row["id"]))
            return
    conn.execute(
        "INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)",
        (cliente_id, formatar_telefone(ddd, local_fmt, nota)),
    )
