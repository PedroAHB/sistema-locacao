import ast
import re
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Form

from app.database import get_connection
from app.relatorios_dados import sem_acento
from app.utils import (
    base_ctx, redirect_msg, atualizar_revisao_depois_de_resolver, plural, pagina_valida, ENTIDADE_TIPO_LABELS, validar_data_do_contrato_antigo, gravar_data_do_contrato_migrado,
    gravar_numero_do_contrato_migrado, ligar_itens_ao_equipamento, guia_do_motivo, motivos_por_categoria, PENDENCIA_CLIENTE, PENDENCIA_DATA, PENDENCIA_PREFIXO, GUIA, CATEGORIAS,
    MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_SEM_DATA, MOTIVO_SEM_NUMERO, EM_BRANCO, marcar_pendencias_resolvidas, reabrir_pendencias_resolvidas, DECISOES_DO_ITEM, DECISAO_HISTORICO,
    sugerir, agrupar_textos, normalizar_documento, unioes_recentes, itens_abertos_sem_equipamento, ultimos_digitos_do_telefone, documentos_parecidos, documentos_permitem_unir,
)
from app.validacao import LIMITE_CODIGO, validar_textos

router = APIRouter(prefix="/pendencias")

PAGE_SIZE = 40            # itens por página da Fila de revisão (eram todos numa página só)
LIMITE_DO_MOTIVO = 200    # o maior motivo que o sistema escreve tem bem menos que isso; um texto maior no endereço não é um motivo
LIMITE_DA_BUSCA = 100
LIMITE_DOS_COMPARADOS = 4  # cadastros mostrados lado a lado (o do próprio item e os que o detalhe cita)
LIMITE_DOS_GRUPOS_DE_TEXTO = 30
ANO_MINIMO, ANO_MAXIMO = 1900, 2100
# como a lista se ordena DENTRO de cada motivo (os motivos seguem sempre a ordem do guia): o que a pessoa vê no seletor "Ordenar por"
ORDENS = {"": "Ordem do guia", "recentes": "Contratos mais recentes primeiro", "antigos": "Contratos mais antigos primeiro", "cliente": "Cliente, de A a Z"}
# o motivo "possível cliente duplicado" diz, no detalhe, quando os cadastros têm telefone em comum: esses são os mais prováveis e vêm primeiro (na ordem do guia)
_TEXTO_DO_TELEFONE_EM_COMUM = "%Eles têm telefone em comum%"

# a limpeza dos dados (tools/limpeza) cita outros cadastros e contratos no texto como [cliente:123] e [contrato:456]
_CITACAO = re.compile(r"\[(cliente|contrato):(\d{1,18})\]")          # até 18 dígitos: o maior número que cabe no banco; mais que isso não é uma citação, é texto da planilha

# de onde sai cada linha da tela: o item da fila, o item de contrato e o contrato dele, e o cliente (o próprio, ou o do contrato)
_DE = """FROM revisao_pendente p
    LEFT JOIN locacao_itens li ON p.entidade_tipo = 'locacao_item' AND li.id = p.entidade_id
    LEFT JOIN locacoes l ON l.id = (CASE p.entidade_tipo WHEN 'locacao_item' THEN li.locacao_id WHEN 'locacao' THEN p.entidade_id ELSE NULL END)
    LEFT JOIN clientes c ON c.id = (CASE p.entidade_tipo WHEN 'cliente' THEN p.entidade_id ELSE l.cliente_id END)"""
_FICHA = "(CASE p.entidade_tipo WHEN 'locacao_item' THEN 'l' || li.locacao_id WHEN 'locacao' THEN 'l' || p.entidade_id WHEN 'cliente' THEN 'c' || p.entidade_id ELSE p.entidade_tipo || p.entidade_id END)"
_ANO_DO_CONTRATO = "CAST(substr(l.data_evento, 1, 4) AS INTEGER)"

# a parte da pendência composta que outro item da mesma ficha já cobre: corrigir lá resolve as duas
_PARTE_REPETIDA = {"data": MOTIVO_SEM_DATA, "numero": MOTIVO_SEM_NUMERO}


def citacoes_para_links(detalhes, entidade_tipo, entidade_id):
    """(texto sem as marcas, links): "[cliente:123]" vira "cadastro 123" no texto, e cada cadastro ou contrato citado, fora o do próprio item (que já tem o seu link), vira um
    link ("ver cadastro 123", "ver contrato 456") para a pessoa conferir lado a lado."""
    links = []

    def trocar(m):
        tipo, ident = m.group(1), int(m.group(2))
        rotulo = f"cadastro {ident}" if tipo == "cliente" else f"contrato {ident}"
        proprio = (tipo == "cliente" and entidade_tipo == "cliente") or (tipo == "contrato" and entidade_tipo == "locacao")
        if not (proprio and ident == entidade_id) and ("ver " + rotulo) not in [r for r, _ in links]:
            links.append(("ver " + rotulo, f"/clientes/{ident}" if tipo == "cliente" else f"/locacoes/{ident}"))
        return rotulo
    return _CITACAO.sub(trocar, detalhes or ""), links


# ------------------------------------------------------------------------------------------------------------------ endereço da tela e campos de formulário
def _texto(valor):
    """O campo de formulário como texto: quem chama a função da rota direto (os testes) recebe o padrão do Form como objeto, e isso vale como campo em branco."""
    return valor if isinstance(valor, str) else ""


def _motivo_valido(valor):
    valor = _texto(valor).strip()
    return valor if 0 < len(valor) <= LIMITE_DO_MOTIVO else ""


def _busca_valida(valor):
    valor = _texto(valor).strip()
    return valor if 0 < len(valor) <= LIMITE_DA_BUSCA else ""


def _ano_valido(valor):
    """O ano do filtro (4 dígitos, entre 1900 e 2100) ou "" (um ano que não é ano vale como filtro em branco)."""
    valor = _texto(valor).strip()
    return valor if len(valor) == 4 and valor.isdigit() and ANO_MINIMO <= int(valor) <= ANO_MAXIMO else ""


def _anos_validos(de, ate):
    """(de, ate) como anos válidos ou "", na ordem certa: "de 2015 até 2012" vale como "de 2012 até 2015"."""
    de, ate = _ano_valido(de), _ano_valido(ate)
    return (ate, de) if de and ate and int(de) > int(ate) else (de, ate)


def _ordem_valida(valor):
    valor = _texto(valor).strip()
    return valor if valor and valor in ORDENS else ""


def url_da_fila(entidade="", motivo="", pagina=1, q="", situacao="", de="", ate="", ordem=""):
    """O endereço da Fila de revisão com o filtro, a busca, os anos, a ordem e a página (só vai no endereço o que não é o padrão: sem nada, é "/pendencias"). O filtro de tipo (cliente,
    contrato, item) se chama `entidade` no endereço porque `tipo` é a palavra que o aviso do sistema usa ("success", "danger"): com os dois no mesmo endereço, o aviso e o filtro se confundiam.
    `situacao` só vale "resolvidos" (a aba dos itens que já saíram da fila). `de` e `ate` são os anos do contrato (filtro por ano) e `ordem` uma das ORDENS."""
    pares = [("situacao", "resolvidos")] if situacao == "resolvidos" else []
    pares += [("entidade", entidade)] if entidade in ENTIDADE_TIPO_LABELS else []
    if _motivo_valido(motivo):
        pares.append(("motivo", _motivo_valido(motivo)))
    if _busca_valida(q):
        pares.append(("q", _busca_valida(q)))
    de, ate = _anos_validos(de, ate)
    pares += [("de", de)] if de else []
    pares += [("ate", ate)] if ate else []
    pares += [("ordem", _ordem_valida(ordem))] if _ordem_valida(ordem) else []
    try:
        pagina = int(pagina)
    except (TypeError, ValueError):
        pagina = 1
    if pagina > 1:
        pares.append(("pagina", pagina))
    return "/pendencias" + (f"?{urlencode(pares)}" if pares else "")


def _voltar_para_a_fila(entidade, motivo, pagina, q="", situacao="", de="", ate="", ordem=""):
    """Depois de uma ação, a pessoa volta para a mesma tela (o mesmo filtro, a mesma busca, os mesmos anos, a mesma ordem e a mesma página); a página que deixou de existir vira a última
    (ver pagina_valida na tela)."""
    return url_da_fila(_texto(entidade), _texto(motivo), _texto(pagina) or 1, _texto(q), _texto(situacao), _texto(de), _texto(ate), _texto(ordem))


def _usuario(request):
    """Quem fez o pedido (o nome vem do login), ou None quando a função da rota é chamada sem pedido (nos testes)."""
    return getattr(getattr(request, "state", None), "usuario", None)


def _atividade(request, texto, *args):
    """Uma linha na Atividade do sistema, com quem fez (o primeiro %s do texto é sempre o nome)."""
    from app.main import logger
    logger.warning("[ATIVIDADE] " + texto, _usuario(request), *args)


def _como(texto):
    """O padrão do LIKE para um trecho digitado (os sinais % e _ valem como letras comuns)."""
    return "%" + texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _descricao_dos_anos(de, ate):
    """Os anos do filtro em palavras: "contratos de 2010 a 2015", "contratos de 2015 ou antes", "contratos de 2020 em diante", "contratos de 2013"."""
    if de and ate:
        return f"contratos de {de}" if de == ate else f"contratos de {de} a {ate}"
    return f"contratos de {ate} ou antes" if ate else f"contratos de {de} em diante"


# ------------------------------------------------------------------------------------------------------------------ a consulta da lista
def _filtro(tipo, motivo, q, resolvidos=False, de="", ate=""):
    onde, params = ["p.resolvido=?"], [1 if resolvidos else 0]
    if tipo:
        onde.append("p.entidade_tipo=?")
        params.append(tipo)
    if motivo:
        onde.append("p.motivo=?")
        params.append(motivo)
    if q:
        como = _como(sem_acento(q))                       # sem diferença de acento nem de maiúscula (José = jose = JOSÉ): a função sem_acento é registrada na conexão da tela
        campos = ("p.motivo", "p.detalhes", "c.nome", "c.apelido", "l.numero_contrato", "l.numero_original", "l.numero_sistema", "li.descricao_original")
        onde.append("(" + " OR ".join(f"sem_acento({campo}) LIKE ? ESCAPE '\\'" for campo in campos) + ")")
        params += [como] * len(campos)
    if de:
        onde.append(f"{_ANO_DO_CONTRATO} >= ?")             # contrato sem data não tem ano: fica de fora de qualquer filtro por ano
        params.append(int(de))
    if ate:
        onde.append(f"{_ANO_DO_CONTRATO} <= ?")
        params.append(int(ate))
    return " AND ".join(onde), params


def _ordem_do_guia():
    """A ordem da tela: os grupos do guia (faltam, errados, repetidos, outros), dentro do grupo a ordem do guia, e os motivos que o guia não conhece por último."""
    ordem = {chave: i for i, (chave, _n, _f) in enumerate(CATEGORIAS)}
    peso = {motivo: ordem[g["categoria"]] * 100 + g["ordem"] for motivo, g in GUIA.items()}
    return "(CASE p.motivo " + " ".join("WHEN ? THEN ?" for _ in peso) + " ELSE 9999 END)", [x for motivo, p in peso.items() for x in (motivo, p)]


def _ordem_dentro_do_motivo(ordem):
    """(texto do ORDER BY, parâmetros) de como as linhas de UM motivo se ordenam. Sem ordem escolhida: os cadastros que têm telefone em comum primeiro (os mais prováveis de serem a mesma
    pessoa) e o mais novo primeiro. Com a ordem escolhida, vale ela (contrato sem data e cliente sem nome sempre por último)."""
    if ordem == "recentes":
        return "(l.data_evento IS NULL), l.data_evento DESC, p.id DESC", []
    if ordem == "antigos":
        return "(l.data_evento IS NULL), l.data_evento ASC, p.id DESC", []
    if ordem == "cliente":
        return "(c.nome IS NULL), sem_acento(c.nome), p.id DESC", []
    return "(CASE WHEN p.detalhes LIKE ? THEN 0 ELSE 1 END), p.id DESC", [_TEXTO_DO_TELEFONE_EM_COMUM]


def _itens_da_pagina(conn, onde, params, pagina, resolvidos=False, ordem=""):
    """As linhas da página, na ordem do guia (dentro do motivo, a `ordem` escolhida), com o nome ou o número do que cada uma é: de cliente, o nome dele; de contrato, o número e o cliente; de
    item de contrato, o item, o contrato e o cliente. Na aba Resolvidos a ordem é a de quando foi resolvido (o mais recente primeiro; os sem data, no fim). Retorna (linhas, total, página)."""
    total = conn.execute(f"SELECT COUNT(*) {_DE} WHERE {onde}", params).fetchone()[0]
    pagina = pagina_valida(pagina, total, PAGE_SIZE)
    if resolvidos:
        ordem_sql, parametros_da_ordem = "p.resolvido_em IS NULL, p.resolvido_em DESC, p.id DESC", []
    else:
        peso, parametros_do_peso = _ordem_do_guia()
        dentro, parametros_de_dentro = _ordem_dentro_do_motivo(ordem)
        ordem_sql, parametros_da_ordem = f"{peso}, p.motivo, {dentro}", parametros_do_peso + parametros_de_dentro
    linhas = conn.execute(
        f"""SELECT p.id, p.entidade_tipo, p.entidade_id, p.motivo, p.detalhes, p.resolvido_em, p.resolvido_por, p.decisao, l.id AS locacao_relacionada, l.origem AS contrato_origem, l.data_evento,
                   l.numero_contrato, l.numero_original, l.numero_sistema, c.id AS cliente_id, c.nome AS cliente_nome, li.descricao_original AS item_descricao,
                   li.equipamento_id AS item_equipamento_id, {_FICHA} AS ficha
            {_DE} WHERE {onde} ORDER BY {ordem_sql} LIMIT ? OFFSET ?""",
        params + parametros_da_ordem + [PAGE_SIZE, (pagina - 1) * PAGE_SIZE],            # na ordem em que os ? aparecem no texto: o filtro (WHERE), depois a ordem (ORDER BY), depois a página
    ).fetchall()
    return [dict(r) for r in linhas], total, pagina


def _resumo_por_motivo(conn, entidade):
    """Os motivos abertos com quantos itens cada um tem (só os do tipo escolhido, se houver), com o guia de cada um."""
    onde, params = ("resolvido=0 AND entidade_tipo=?", [entidade]) if entidade else ("resolvido=0", [])
    motivos = [dict(r) for r in conn.execute(
        f"SELECT motivo, COUNT(*) c, GROUP_CONCAT(DISTINCT entidade_tipo) tipos FROM revisao_pendente WHERE {onde} GROUP BY motivo", params).fetchall()]
    for m in motivos:
        m["guia"] = guia_do_motivo(m["motivo"])
        m["tipos_rotulo"] = ", ".join(ENTIDADE_TIPO_LABELS.get(t, t) for t in sorted((m["tipos"] or "").split(",")))
    return motivos


def _anos_da_fila(conn, tipo, motivo):
    """Os anos dos contratos que têm item aberto na fila (do tipo e do motivo escolhidos), com quantos itens cada ano tem: [(ano, itens)], do mais antigo para o mais novo."""
    onde, params = "p.resolvido=0 AND l.data_evento IS NOT NULL", []
    if tipo:
        onde, params = onde + " AND p.entidade_tipo=?", params + [tipo]
    if motivo:
        onde, params = onde + " AND p.motivo=?", params + [motivo]
    return [(r[0], r[1]) for r in conn.execute(f"SELECT {_ANO_DO_CONTRATO} AS ano, COUNT(*) {_DE} WHERE {onde} AND {_ANO_DO_CONTRATO} BETWEEN {ANO_MINIMO} AND {ANO_MAXIMO} GROUP BY ano ORDER BY ano", params)]


def _outros_problemas(conn, linhas):
    """Para cada linha, os outros motivos abertos da MESMA ficha (o mesmo contrato, contando os itens dele, ou o mesmo cliente): {id da linha: [motivo, ...]}, e a lista completa por ficha
    ({ficha: [(id, motivo)]}) para a tela saber quando uma parte da pendência composta já aparece em outro item."""
    fichas = sorted({r["ficha"] for r in linhas if r["ficha"]})
    if not fichas:
        return {}, {}
    marcas = ",".join("?" * len(fichas))
    achados = conn.execute(f"SELECT p.id, p.motivo, {_FICHA} AS ficha {_DE} WHERE p.resolvido=0 AND {_FICHA} IN ({marcas}) ORDER BY p.id", fichas).fetchall()
    por_ficha = {}
    for a in achados:
        por_ficha.setdefault(a["ficha"], []).append((a["id"], a["motivo"]))
    return {r["id"]: sorted({m for i, m in por_ficha.get(r["ficha"], []) if i != r["id"]}) for r in linhas}, por_ficha


def _dados_dos_clientes(conn, ids):
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    clientes = {r["id"]: dict(r) for r in conn.execute(
        f"""SELECT c.id, c.nome, c.cpf_cnpj, c.tipo_pessoa, c.cidade, c.ativo, (SELECT COUNT(*) FROM locacoes WHERE cliente_id = c.id) AS n_contratos,
                   (SELECT GROUP_CONCAT(telefone, ' / ') FROM cliente_telefones WHERE cliente_id = c.id) AS telefones
            FROM clientes c WHERE c.id IN ({marcas})""", sorted(ids)).fetchall()}
    for c in clientes.values():
        c["digitos_do_telefone"] = set()
    for t in conn.execute(f"SELECT cliente_id, telefone FROM cliente_telefones WHERE cliente_id IN ({marcas})", sorted(ids)):
        digitos = ultimos_digitos_do_telefone(t["telefone"])          # o mesmo telefone com e sem o 9 a mais conta como um só
        if digitos:
            clientes[t["cliente_id"]]["digitos_do_telefone"].add(digitos)
    return clientes


def _dados_dos_contratos(conn, ids):
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    return {r["id"]: dict(r) for r in conn.execute(
        f"""SELECT l.id, l.numero_contrato, l.numero_original, l.numero_sistema, l.data_evento, c.id AS cliente_id, c.nome AS cliente_nome,
                   (SELECT COUNT(*) FROM locacao_itens WHERE locacao_id = l.id) AS n_itens, (SELECT GROUP_CONCAT(descricao_original, ', ') FROM locacao_itens WHERE locacao_id = l.id) AS itens
            FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id WHERE l.id IN ({marcas})""", sorted(ids)).fetchall()}


def _cadastros_citados(linha):
    """Os cadastros (ou contratos) para comparar com a linha: o do próprio item e os que o detalhe cita, sem repetir e até LIMITE_DOS_COMPARADOS. Lista de ids, ou None se este motivo não compara."""
    tipo = guia_do_motivo(linha["motivo"])["comparar"]
    if not tipo:
        return None
    ids = [linha["entidade_id"]]
    for m in _CITACAO.finditer(linha["detalhes"] or ""):
        if m.group(1) == tipo and int(m.group(2)) not in ids:
            ids.append(int(m.group(2)))
    return ids[:LIMITE_DOS_COMPARADOS]


def _pistas_dos_cadastros(itens):
    """O que os cadastros comparados têm em comum, para a pessoa decidir mais rápido: "mesmo CPF/CNPJ" e "telefone em comum" (lista, pode vir vazia)."""
    pistas = []
    documentos = [normalizar_documento(c["cpf_cnpj"]) for c in itens if normalizar_documento(c["cpf_cnpj"])]
    if len(documentos) != len(set(documentos)):
        pistas.append("mesmo CPF/CNPJ")
    telefones = [t for c in itens for t in c["digitos_do_telefone"]]
    if len(telefones) != len(set(telefones)):
        pistas.append("telefone em comum")
    if any(documentos_parecidos(a["cpf_cnpj"], b["cpf_cnpj"]) for i, a in enumerate(itens) for b in itens[i + 1:]):
        pistas.append("CPF/CNPJ parecidos (erro de digitação?)")
    return pistas


def _mesma_pessoa_possivel(a, b):
    """False quando os dois cadastros têm CPF/CNPJ diferentes e nada parecidos (dois CPFs, ou dois CNPJs): são pessoas diferentes e o sistema não une (ver app/utils/uniao_de_clientes.py).
    Documentos parecidos (erro de digitação) deixam unir: a pessoa escolhe qual está certo."""
    return documentos_permitem_unir(a["cpf_cnpj"], b["cpf_cnpj"])


def _alertas_dos_cadastros(itens):
    """O que impede unir, em palavras: "CPF/CNPJ diferentes" quando algum par dos cadastros ativos comparados tem documentos que não combinam (lista, pode vir vazia)."""
    ativos = [c for c in itens if c["ativo"]]
    if any(not _mesma_pessoa_possivel(a, b) for i, a in enumerate(ativos) for b in ativos[i + 1:]):
        return ["CPF/CNPJ diferentes: o sistema não une pessoas com documentos diferentes (se um deles estiver errado, corrija em Editar cliente)"]
    return []


def _link_para_unir(manter, itens, voltar):
    """O endereço da tela de união que mantém o cadastro `manter` e une a ele os outros cadastros ativos comparados que podem ser a mesma pessoa (documento compatível); None quando não há
    nenhum para unir."""
    quem_fica = next((c for c in itens if c["id"] == manter), None)
    candidatos = [c for c in itens if c["id"] != manter and c["ativo"] and quem_fica and _mesma_pessoa_possivel(quem_fica, c)]
    escolhidos = []
    for c in candidatos:                                      # os que entram juntos também têm de combinar entre si (dois CNPJs bem diferentes não vão para o mesmo cadastro)
        if all(_mesma_pessoa_possivel(c, outro) for outro in escolhidos):
            escolhidos.append(c)
    outros = [c["id"] for c in escolhidos]
    if not outros:
        return None
    return "/pendencias/unir?" + urlencode([("manter", manter)] + [("unir", i) for i in outros] + [("voltar", voltar)])


def _comparacoes(conn, linhas, voltar="/pendencias"):
    """Para os motivos que comparam (os repetidos), os dados lado a lado de cada cadastro citado: o dicionário vai em `comparar` da linha ({"tipo", "itens", "proprio", "pistas", "unir"}), ou
    None. Nos cadastros de cliente, `pistas` diz o que eles têm em comum e `unir` leva ao endereço da tela de união de cada cadastro ativo (o que fica)."""
    quais = {r["id"]: _cadastros_citados(r) for r in linhas}
    clientes = _dados_dos_clientes(conn, {i for r in linhas if quais[r["id"]] and guia_do_motivo(r["motivo"])["comparar"] == "cliente" for i in quais[r["id"]]})
    contratos = _dados_dos_contratos(conn, {i for r in linhas if quais[r["id"]] and guia_do_motivo(r["motivo"])["comparar"] == "contrato" for i in quais[r["id"]]})
    for r in linhas:
        tipo = guia_do_motivo(r["motivo"])["comparar"]
        r["comparar"] = None
        if tipo and quais[r["id"]]:
            fonte = clientes if tipo == "cliente" else contratos
            itens = [fonte[i] for i in quais[r["id"]] if i in fonte]
            if len(itens) > 1:
                r["comparar"] = {"tipo": tipo, "itens": itens, "proprio": r["entidade_id"], "pistas": _pistas_dos_cadastros(itens) if tipo == "cliente" else [],
                                 "alertas": _alertas_dos_cadastros(itens) if tipo == "cliente" else [],
                                 "unir": {c["id"]: _link_para_unir(c["id"], itens, voltar) for c in itens if c["ativo"]} if tipo == "cliente" else {}}


_PARTES = (
    (PENDENCIA_DATA, "data", "A data da planilha não pôde ser lida"),
    (PENDENCIA_PREFIXO, "numero", "O número do contrato veio num formato que o sistema não reconheceu"),
    (PENDENCIA_CLIENTE, None, "O cliente do contrato não foi identificado"),
)


def _sem_as_aspas_do_registro(original):
    """O valor que veio da planilha sem as aspas com que ele foi anotado nos detalhes (valor_do_original guarda '31/02/2026'): a tela já põe as
    aspas dela (“31/02/2026”), e as duas juntas saíam “'31/02/2026'”. Só tira aspas de um texto inteiro entre aspas; número e o resto ficam como estão."""
    if len(original) >= 2 and original[0] == original[-1] and original[0] in "'\"":
        try:
            valor = ast.literal_eval(original)
        except Exception:          # noqa: BLE001 — o texto pode vir direto da planilha, e cada texto estranho dá um erro diferente: fica como veio
            return original
        if isinstance(valor, str):
            return valor
    return original


def _partes_da_pendencia_composta(detalhes):
    """As partes do "Contrato migrado com pendência" (separadas por "; "): [{"texto", "acao" ("data", "numero" ou None), "original", "em_branco"}]. O valor que veio da planilha vai em `original`."""
    partes = []
    for parte in [x for x in (detalhes or "").split("; ") if x]:
        for prefixo, acao, texto in _PARTES:
            if parte.startswith(prefixo):
                original = parte[len(prefixo):].lstrip(": ").strip()
                partes.append({"texto": texto, "acao": acao, "original": "" if original == EM_BRANCO else _sem_as_aspas_do_registro(original),
                               "em_branco": original == EM_BRANCO})
                break
        else:
            partes.append({"texto": parte, "acao": None, "original": "", "em_branco": False})
    return partes


def _link_do_equipamento_novo(descricao, item_ids):
    """O endereço do cadastro de equipamento novo com o nome já preenchido (só se o texto tem letras: "," não é um nome) e os itens que, ao salvar, passam a usar o equipamento."""
    nome = descricao if sum(ch.isalpha() for ch in descricao or "") >= 2 else ""
    return "/equipamentos/novo?" + urlencode([("nome", nome), ("ligar", ",".join(str(i) for i in item_ids))])


def _enriquecer(conn, linhas, voltar="/pendencias"):
    """Põe em cada linha o que a tela precisa: o guia do motivo, os outros problemas da mesma ficha, a comparação dos repetidos e as partes da pendência composta."""
    outros, por_ficha = _outros_problemas(conn, linhas)
    _comparacoes(conn, linhas, voltar)
    for r in linhas:
        r["detalhes"], r["links"] = citacoes_para_links(r["detalhes"], r["entidade_tipo"], r["entidade_id"])
        r["guia"] = guia_do_motivo(r["motivo"])
        r["outros"] = outros.get(r["id"], [])
        r["editavel"] = r["contrato_origem"] == "migrado"            # a Fila só corrige contratos da planilha; os do sistema se corrigem pelo próprio fluxo deles
        r["sugestoes"], r["equipamento_novo"] = [], None
        r["partes"] = []
        if r["guia"]["acao"] == "equipamento" and r["entidade_tipo"] == "locacao_item":
            r["equipamento_novo"] = _link_do_equipamento_novo(r["item_descricao"], [r["entidade_id"]])
        if r["guia"]["acao"] == "partes":
            motivos_da_ficha = {m for _i, m in por_ficha.get(r["ficha"], [])}
            r["partes"] = _partes_da_pendencia_composta(r["detalhes"])
            for parte in r["partes"]:
                coberta_por = _PARTE_REPETIDA.get(parte["acao"])
                parte["repetida_em"] = coberta_por if coberta_por in motivos_da_ficha else None


def _descrever_as_resolvidas(linhas):
    """Para a aba Resolvidos: o que a tela precisa de cada linha sem a parte de corrigir (o texto sem as marcas, os links dos outros cadastros e o guia do motivo)."""
    for r in linhas:
        r["detalhes"], r["links"] = citacoes_para_links(r["detalhes"], r["entidade_tipo"], r["entidade_id"])
        r["guia"] = guia_do_motivo(r["motivo"])
        r["outros"], r["comparar"], r["partes"], r["editavel"] = [], None, [], False


def _catalogo(conn):
    """O catálogo de equipamentos para escolher (nome e categoria, como na ficha do contrato). O `rotulo` é o que a pessoa escolhe na lista e o servidor volta a procurar aqui; o `nome` é
    o que se compara com o texto do item para sugerir o equipamento."""
    return [{"id": e["id"], "nome": e["nome"], "rotulo": e["nome"] + (f" [{e['categoria']}]" if e["categoria"] else "")}
            for e in conn.execute("SELECT id, nome, categoria FROM equipamentos ORDER BY nome").fetchall()]


def _equipamento_do_rotulo(conn, texto):
    """O id do equipamento que a pessoa escolheu pelo rótulo da lista (sem diferenciar maiúscula), ou None se não existe ou se é ambíguo."""
    achados = [e["id"] for e in _catalogo(conn) if e["rotulo"].lower() == _texto(texto).strip().lower()]
    return achados[0] if len(achados) == 1 else None


def _sugerir_para_as_linhas(linhas, catalogo):
    """Põe em `sugestoes` de cada linha de item sem equipamento os equipamentos do catálogo que mais se parecem com o texto dela (o mesmo texto só é comparado uma vez)."""
    ja_vistas = {}
    for r in linhas:
        if r["guia"]["acao"] == "equipamento" and r["editavel"] and r["entidade_tipo"] == "locacao_item" and r["item_descricao"]:
            if r["item_descricao"] not in ja_vistas:
                ja_vistas[r["item_descricao"]] = sugerir(r["item_descricao"], catalogo)
            r["sugestoes"] = ja_vistas[r["item_descricao"]]


def _grupos_de_texto(conn):
    """Os itens "não mapeados" de contratos da planilha que têm o MESMO texto, ou textos parecidos (uma letra trocada: "Plataforas metálicas" e "Plateformas metálicas"), em grupos de dois ou
    mais itens, do que mais se repete para o menos: [{"descricao" (o texto mais frequente do grupo), "n", "ids", "variantes" ([(texto, quantos)], só quando há mais de uma grafia)}].
    Textos sem letras (",") ficam de fora: não dizem que equipamento é. Dá para ligar o grupo inteiro a um equipamento de uma vez."""
    por_texto = {}
    for r in conn.execute(
        """SELECT p.id, li.id AS item_id, li.descricao_original AS descricao FROM revisao_pendente p
           JOIN locacao_itens li ON li.id = p.entidade_id JOIN locacoes l ON l.id = li.locacao_id
           WHERE p.resolvido=0 AND p.entidade_tipo='locacao_item' AND p.motivo=? AND li.equipamento_id IS NULL AND l.origem='migrado' ORDER BY p.id""", (MOTIVO_ITEM_NAO_MAPEADO,)).fetchall():
        if sum(ch.isalpha() for ch in r["descricao"] or "") >= 2:
            por_texto.setdefault(r["descricao"], []).append(r["item_id"])
    grupos = []
    for variantes in agrupar_textos(sorted(por_texto, key=lambda t: (-len(por_texto[t]), t))):
        ids = [i for t in variantes for i in por_texto[t]]
        if len(ids) >= 2:
            grupos.append({"descricao": variantes[0], "n": len(ids), "ids": ids, "variantes": [(t, len(por_texto[t])) for t in variantes] if len(variantes) > 1 else []})
    grupos.sort(key=lambda g: (-g["n"], g["descricao"]))
    for g in grupos[:LIMITE_DOS_GRUPOS_DE_TEXTO]:
        g["equipamento_novo"] = _link_do_equipamento_novo(g["descricao"], g["ids"])
    return grupos[:LIMITE_DOS_GRUPOS_DE_TEXTO]


def _progresso_da_fila(conn, abertos, resolvidos):
    """O andamento da Fila para a barra do alto (melhoria 9 da análise de 12/11/2026): {"abertos", "resolvidos", "total", "percentual", "hoje"}, ou None quando a fila nunca teve nada. O percentual
    nunca chega a 100 enquanto sobra item aberto (arredonda para baixo). `hoje` conta o que foi resolvido hoje, por qualquer caminho (a Fila, a ficha do contrato, uma união de cadastros)."""
    total = abertos + resolvidos
    if not total:
        return None
    hoje = conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1 AND resolvido_em IS NOT NULL AND date(resolvido_em) = date('now','localtime')").fetchone()[0]
    return {"abertos": abertos, "resolvidos": resolvidos, "total": total, "percentual": 100 if not abertos else (resolvidos * 100) // total, "hoje": hoje}


def _marcar_os_itens_que_ja_estao_em_grupos(linhas, grupos_de_texto):
    """Marca em `no_grupo` as linhas de item que já aparecem num grupo do quadro "Mesmo texto" (a tela as recolhe, porque o grupo resolve todas de uma vez) e diz quantas são. Retorna o número."""
    ids = {i for g in grupos_de_texto for i in g["ids"]}
    for r in linhas:
        r["no_grupo"] = r["entidade_tipo"] == "locacao_item" and r["entidade_id"] in ids
    return sum(1 for r in linhas if r["no_grupo"])


def _ordem_dos_motivos(grupos_do_guia):
    """Os motivos que ainda têm itens, na ordem em que a tela os mostra (a do guia)."""
    return [m for _c, _n, _f, motivos in grupos_do_guia for m in motivos]


def _proximo_motivo(grupos_do_guia, motivo):
    """O motivo seguinte ao que está aberto na ordem do guia (ou o primeiro, se o aberto já não tem itens ou é o último): para a tela dizer por onde seguir. None se não há outro."""
    motivos = _ordem_dos_motivos(grupos_do_guia)
    nomes = [m["motivo"] for m in motivos]
    if motivo in nomes:
        seguinte = motivos[(nomes.index(motivo) + 1) % len(motivos)]
        return seguinte if seguinte["motivo"] != motivo else None
    return motivos[0] if motivos else None


# ------------------------------------------------------------------------------------------------------------------ a tela
@router.get("")
def listar(request: Request, tipo: str = "", entidade: str = "", motivo: str = "", q: str = "", pagina: int = 1, situacao: str = "", de: str = "", ate: str = "", ordem: str = ""):
    """A Fila de revisão: o que cada motivo quer dizer e o que fazer, os itens na ordem do guia, 40 por página, com a busca, o nome ou o número em cada linha, os outros problemas da mesma
    ficha, os repetidos lado a lado e as correções (data, número, equipamento) feitas na própria linha. `entidade` filtra por cadastro/contrato/item e `motivo` mostra um motivo só, com o
    botão de marcar todos os itens dele de uma vez (MEL-08 da revisão geral de 10/11/2026 e a análise da Fila de 11/11/2026). O `tipo` antigo do endereço ("/pendencias?tipo=cliente")
    ainda vale, mas só quando é um tipo de verdade: `tipo` também é a palavra do aviso do sistema ("success", "danger"), que antes virava um filtro e deixava a fila vazia.
    `de` e `ate` filtram pelo ano do contrato e `ordem` muda a ordem dentro de cada motivo (melhoria 8 da análise de 12/11/2026). `situacao=resolvidos` abre a aba dos itens que já saíram
    da fila, do mais recente para o mais antigo, cada um com o botão de reabrir, e as uniões de cadastros que ainda podem ser desfeitas."""
    from app.main import templates
    motivo, q = _motivo_valido(motivo), _busca_valida(q)
    de, ate = _anos_validos(de, ate)
    ordem = _ordem_valida(ordem)
    tipo = entidade if entidade in ENTIDADE_TIPO_LABELS else (tipo if tipo in ENTIDADE_TIPO_LABELS else "")
    resolvidos = situacao == "resolvidos"
    if resolvidos:
        de = ate = ordem = ""                                   # a aba Resolvidos tem a ordem de quando foi resolvido, e não filtra por ano
    conn = get_connection()
    conn.create_function("sem_acento", 1, sem_acento, deterministic=True)
    onde, params = _filtro(tipo, motivo, q, resolvidos, de, ate)
    rows, total, pagina = _itens_da_pagina(conn, onde, params, pagina, resolvidos, ordem)
    motivos, grupos_de_texto, catalogo, anos, unioes, agrupados_na_pagina = [], [], [], [], [], 0
    if resolvidos:
        _descrever_as_resolvidas(rows)
        unioes = unioes_recentes(conn)
    else:
        _enriquecer(conn, rows, url_da_fila(tipo, motivo, pagina, q, "", de, ate, ordem))
        motivos = _resumo_por_motivo(conn, tipo)
        grupos_de_texto = _grupos_de_texto(conn) if motivo == MOTIVO_ITEM_NAO_MAPEADO and not q else []
        agrupados_na_pagina = _marcar_os_itens_que_ja_estao_em_grupos(rows, grupos_de_texto)
        catalogo = _catalogo(conn) if (any(r["guia"]["acao"] == "equipamento" and r["editavel"] for r in rows) or grupos_de_texto) else []
        _sugerir_para_as_linhas(rows, catalogo)
        for g in grupos_de_texto:
            g["sugestoes"] = sugerir(g["descricao"], catalogo)
        anos = _anos_da_fila(conn, tipo, motivo)
    resumo = conn.execute("SELECT entidade_tipo, COUNT(*) c FROM revisao_pendente WHERE resolvido=0 GROUP BY entidade_tipo").fetchall()
    fichas = conn.execute(f"SELECT COUNT(DISTINCT {_FICHA}) {_DE} WHERE p.resolvido=0").fetchone()[0]
    total_resolvidas = conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1").fetchone()[0]
    progresso = _progresso_da_fila(conn, sum(r["c"] for r in resumo), total_resolvidas)
    conn.close()
    grupos_do_guia = motivos_por_categoria(motivos)
    ctx = base_ctx(request, "pendencias")
    ctx.update({
        "rows": rows, "resumo": resumo, "tipo": tipo, "motivo": motivo, "q": q, "motivos": motivos, "grupos_do_guia": grupos_do_guia, "guia_do_motivo_escolhido": guia_do_motivo(motivo) if motivo and not resolvidos else None,
        "contagem_dos_motivos": {m["motivo"]: m["c"] for m in motivos}, "total": total, "total_geral": sum(r["c"] for r in resumo), "fichas": fichas, "pagina": pagina,
        "total_paginas": max(1, -(-total // PAGE_SIZE)), "page_size": PAGE_SIZE, "catalogo": catalogo, "grupos_de_texto": grupos_de_texto, "resolvidos": resolvidos, "total_resolvidas": total_resolvidas,
        "de": de, "ate": ate, "ordem": ordem, "ordens": list(ORDENS.items()), "anos": anos, "unioes": unioes, "limpar_filtros_url": url_da_fila(tipo, motivo, 1, q),
        "progresso": progresso, "agrupados_na_pagina": agrupados_na_pagina,
        "primeiro_motivo": (_ordem_dos_motivos(grupos_do_guia) or [None])[0], "proximo_motivo": _proximo_motivo(grupos_do_guia, motivo) if motivo else None,
        "recorte": {"descricao": _descricao_dos_anos(de, ate), "total": total} if (de or ate) and total and not resolvidos else None,
        "base_qs": urlencode(([("situacao", "resolvidos")] if resolvidos else []) + ([("entidade", tipo)] if tipo else []) + ([("motivo", motivo)] if motivo else []) + ([("q", q)] if q else [])
                             + ([("de", de)] if de else []) + ([("ate", ate)] if ate else []) + ([("ordem", ordem)] if ordem else [])),
    })
    return templates.TemplateResponse(request, "pendencias.html", ctx)


# ------------------------------------------------------------------------------------------------------------------ resolver sem corrigir
@router.post("/{pid}/resolver")
def resolver(pid: int, entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""), ate: str = Form(""), ordem: str = Form(""),
             request: Request = None):
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    conn = get_connection()
    pendencia = conn.execute("SELECT entidade_tipo, entidade_id FROM revisao_pendente WHERE id=?", (pid,)).fetchone()
    if not pendencia:
        conn.close()
        return redirect_msg(destino, "Item não encontrado: a lista pode estar desatualizada.", "danger")
    marcar_pendencias_resolvidas(conn, "id=?", (pid,), _usuario(request))
    # era a última pendência aberta do contrato ou do cliente? então o selo "revisão" dele sai também
    atualizar_revisao_depois_de_resolver(conn, [pendencia])
    conn.commit()
    conn.close()
    return redirect_msg(destino, "Item marcado como resolvido.")


@router.post("/resolver-lote")
def resolver_lote(ids: list[int] = Form(...), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""), ate: str = Form(""),
                  ordem: str = Form(""), request: Request = None):
    # ação em lote é só um atalho pro clique repetido — cada pendência selecionada já
    # foi revisada individualmente por quem está marcando, não substitui essa revisão
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    ids = list(dict.fromkeys(ids))  # sem repetidos: cada item conta uma vez
    conn = get_connection()
    placeholders = ",".join("?" * len(ids))
    # só conta o que de fato mudou: um item que já estava resolvido, ou que não existe mais (lista desatualizada), não conta
    abertas = conn.execute(
        f"SELECT entidade_tipo, entidade_id FROM revisao_pendente WHERE resolvido=0 AND id IN ({placeholders})", ids).fetchall()
    marcados = marcar_pendencias_resolvidas(conn, f"id IN ({placeholders})", ids, _usuario(request))
    atualizar_revisao_depois_de_resolver(conn, abertas)
    conn.commit()
    conn.close()
    if marcados == 0:
        return redirect_msg(
            destino, "Nenhum item foi marcado: os escolhidos já estavam resolvidos ou não existem mais.", "danger",
        )
    sobraram = len(ids) - marcados
    if sobraram:
        resto = ("1 dos escolhidos já estava resolvido ou não existe mais." if sobraram == 1
                 else f"{sobraram} dos escolhidos já estavam resolvidos ou não existem mais.")
        return redirect_msg(destino, f"{plural(marcados, 'item marcado como resolvido', 'itens marcados como resolvidos')}. {resto}", "warning")
    return redirect_msg(destino, f"{plural(marcados, 'item marcado como resolvido', 'itens marcados como resolvidos')}.")


@router.post("/resolver-motivo")
def resolver_motivo(request: Request, motivo: str = Form(""), quantos: str = Form(""), confirmar: str = Form(""), entidade: str = Form("")):
    """Marca como resolvidos TODOS os itens abertos de um motivo, de uma vez (MEL-08 da revisão geral de 10/11/2026). Não corrige nenhum dado: só tira os itens da fila, então exige a
    confirmação de quem conferiu e o número de itens que a pessoa viu na tela (`quantos`): se a lista mudou desde então, nada é marcado e a tela pede para conferir de novo. Fica na
    Atividade, com o nome de quem marcou, o motivo e quantos eram."""
    motivo = _motivo_valido(motivo)
    voltar = url_da_fila(_texto(entidade), motivo)
    if not motivo:
        return redirect_msg("/pendencias", "Escolha o motivo na lista antes de marcar os itens.", "danger")
    if not _texto(confirmar).strip():
        return redirect_msg(voltar, "Marque a confirmação de que você conferiu os itens antes de resolver todos de uma vez. Nada foi marcado.", "danger")
    conn = get_connection()
    onde, params = "motivo=?", [motivo]            # o mesmo recorte que a tela mostrou: o motivo e, se ela estava filtrada por tipo, só esse tipo
    if _texto(entidade) in ENTIDADE_TIPO_LABELS:
        onde, params = onde + " AND entidade_tipo=?", params + [entidade]
    abertas = conn.execute(f"SELECT entidade_tipo, entidade_id FROM revisao_pendente WHERE resolvido=0 AND {onde}", params).fetchall()
    if not abertas:
        conn.close()
        return redirect_msg("/pendencias", "Nenhum item aberto com este motivo: a lista pode estar desatualizada.", "danger")
    visto = _texto(quantos).strip()
    if not visto.isdigit() or int(visto) != len(abertas):
        conn.close()
        return redirect_msg(
            voltar, f"A lista mudou desde que você abriu a tela (eram {visto or '?'} itens, agora são {len(abertas)}). Confira de novo antes de resolver todos. Nada foi marcado.", "danger")
    marcar_pendencias_resolvidas(conn, onde, params, _usuario(request))
    atualizar_revisao_depois_de_resolver(conn, abertas)
    conn.commit()
    conn.close()
    _atividade(request, "Itens da fila de revisão marcados como resolvidos de uma vez por %s: %s com o motivo “%s”. Nenhum dado foi corrigido; os itens só saíram da fila.",
               plural(len(abertas), "item", "itens"), motivo)
    quantos_marcados = (f"1 item com o motivo “{motivo}” marcado como resolvido." if len(abertas) == 1
                        else f"{len(abertas)} itens com o motivo “{motivo}” marcados como resolvidos.")
    return redirect_msg(url_da_fila(_texto(entidade)), quantos_marcados)


@router.post("/resolver-recorte")
def resolver_recorte(request: Request, de: str = Form(""), ate: str = Form(""), quantos: str = Form(""), confirmar: str = Form(""), entidade: str = Form(""), motivo: str = Form(""),
                     q: str = Form("")):
    """O histórico antigo (melhoria 8 da análise de 12/11/2026): deixa como estão TODOS os itens abertos dos contratos dos anos escolhidos (`de` e `ate`) e do filtro que a tela mostrava (tipo,
    motivo, busca), de uma vez. Não corrige nenhum dado, só tira da fila e escreve "Histórico antigo: deixado como está" em cada item (aparece na aba Resolvidos, e dá para reabrir). Só vale
    com um ano no filtro (nunca a fila inteira), exige a confirmação e o número de itens visto na tela, e fica na Atividade."""
    de, ate = _anos_validos(de, ate)
    motivo, q = _motivo_valido(motivo), _busca_valida(q)
    entidade = _texto(entidade) if _texto(entidade) in ENTIDADE_TIPO_LABELS else ""
    voltar = url_da_fila(entidade, motivo, 1, q, "", de, ate)
    if not (de or ate):
        return redirect_msg(url_da_fila(entidade, motivo, 1, q), "Escolha o ano (ou os anos) dos contratos antes de deixar os itens como estão. Nada foi marcado.", "danger")
    if not _texto(confirmar).strip():
        return redirect_msg(voltar, "Marque a confirmação antes de deixar os itens como estão. Nada foi marcado.", "danger")
    conn = get_connection()
    conn.create_function("sem_acento", 1, sem_acento, deterministic=True)
    onde, params = _filtro(entidade, motivo, q, False, de, ate)
    abertas = conn.execute(f"SELECT p.id, p.entidade_tipo, p.entidade_id {_DE} WHERE {onde}", params).fetchall()
    if not abertas:
        conn.close()
        return redirect_msg(voltar, "Nenhum item aberto com este filtro: a lista pode estar desatualizada.", "danger")
    visto = _texto(quantos).strip()
    if not visto.isdigit() or int(visto) != len(abertas):
        conn.close()
        return redirect_msg(voltar, f"A lista mudou desde que você abriu a tela (eram {visto or '?'} itens, agora são {len(abertas)}). Confira de novo. Nada foi marcado.", "danger")
    ids = [a["id"] for a in abertas]
    marcar_pendencias_resolvidas(conn, f"id IN ({','.join('?' * len(ids))})", ids, _usuario(request), DECISAO_HISTORICO)
    atualizar_revisao_depois_de_resolver(conn, abertas)
    conn.commit()
    conn.close()
    descricao = _descricao_dos_anos(de, ate)
    _atividade(request, "Itens da fila de revisão deixados como estão (histórico antigo) por %s: %s dos %s%s. Nenhum dado foi corrigido; os itens só saíram da fila.",
               plural(len(ids), "item", "itens"), descricao, f", motivo “{motivo}”" if motivo else "")
    return redirect_msg(url_da_fila(entidade, motivo), f"{plural(len(ids), 'item deixado', 'itens deixados')} como {'está' if len(ids) == 1 else 'estão'} ({descricao}). Dá para reabrir na aba Resolvidos.")


# ------------------------------------------------------------------------------------------------------------------ corrigir na própria Fila
def _abertas_da_ficha(conn, locacao_id):
    """Quantos itens abertos da Fila o contrato tem (o dele e os dos itens dele): para dizer, depois de uma correção, quantos saíram."""
    return conn.execute(
        """SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND ((entidade_tipo='locacao' AND entidade_id=?)
               OR (entidade_tipo='locacao_item' AND entidade_id IN (SELECT id FROM locacao_itens WHERE locacao_id=?)))""", (locacao_id, locacao_id)).fetchone()[0]


def _saiu_da_fila(antes, depois):
    saiu = antes - depois
    return f" {plural(saiu, 'item saiu', 'itens saíram')} da fila." if saiu > 0 else ""


@router.post("/{pid}/corrigir")
def corrigir(pid: int, acao: str = Form(""), valor: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""),
             ate: str = Form(""), ordem: str = Form(""), request: Request = None):
    """Corrige o dado que o item da Fila aponta, sem sair da lista: a data do contrato, o número do contrato ou o equipamento de um item. Só vale para contratos da planilha (os do sistema
    se corrigem pelo fluxo deles), confere tudo antes de gravar e usa as mesmas gravações da ficha do contrato, então a Fila se limpa igual nos dois caminhos (o que dependia do dado sai
    junto: "Contrato sem data" e "Ano destoa" com a data, "Contrato sem número" com o número, os dois motivos do item com o equipamento)."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    acao, valor = _texto(acao).strip(), _texto(valor).strip()
    conn = get_connection()

    def recusar(mensagem):
        conn.close()
        return redirect_msg(destino, mensagem, "danger")

    pendencia = conn.execute("SELECT id, entidade_tipo, entidade_id FROM revisao_pendente WHERE id=? AND resolvido=0", (pid,)).fetchone()
    if not pendencia:
        return recusar("Item não encontrado ou já resolvido: a lista pode estar desatualizada.")
    item = None
    if pendencia["entidade_tipo"] == "locacao_item":
        item = conn.execute("SELECT id, locacao_id, descricao_original FROM locacao_itens WHERE id=?", (pendencia["entidade_id"],)).fetchone()
        locacao_id = item["locacao_id"] if item else None
    else:
        locacao_id = pendencia["entidade_id"] if pendencia["entidade_tipo"] == "locacao" else None
    locacao = conn.execute("SELECT id, origem FROM locacoes WHERE id=?", (locacao_id,)).fetchone() if locacao_id else None
    if not locacao or locacao["origem"] != "migrado":
        return recusar("Este item não é de um contrato da planilha antiga: abra a ficha para corrigir.")
    antes = _abertas_da_ficha(conn, locacao["id"])
    if acao in ("data", "numero") and pendencia["entidade_tipo"] != "locacao" or acao == "equipamento" and not item:
        return recusar("Não foi possível entender a correção. Recarregue a página e tente de novo.")       # a data e o número são do contrato; o equipamento é do item
    if acao == "data":
        erro, data_iso = validar_data_do_contrato_antigo(valor)
        if erro:
            return recusar(erro)
        gravar_data_do_contrato_migrado(conn, locacao["id"], data_iso, _usuario(request))
        mensagem = "Data do contrato corrigida."
    elif acao == "numero":
        erro = validar_textos(("O número", valor, LIMITE_CODIGO)) or (None if valor else "Informe o número ou a identificação do contrato.")
        if erro:
            return recusar(erro)
        gravar_numero_do_contrato_migrado(conn, locacao["id"], valor, _usuario(request))
        mensagem = f"Número do contrato corrigido (agora é “{valor}”)."
    elif acao == "equipamento" and item:
        equipamento_id = _equipamento_do_rotulo(conn, valor)
        if equipamento_id is None:
            return recusar("Escolha um equipamento da lista do catálogo (comece a digitar o nome e clique na opção).")
        ligar_itens_ao_equipamento(conn, [(item["id"], equipamento_id)], _usuario(request))
        mensagem = f"Item “{item['descricao_original']}” ligado ao equipamento do catálogo."
    else:
        return recusar("Não foi possível entender a correção. Recarregue a página e tente de novo.")
    mensagem += _saiu_da_fila(antes, _abertas_da_ficha(conn, locacao["id"]))
    conn.commit()
    conn.close()
    return redirect_msg(destino, mensagem)


@router.post("/{pid}/aceitar")
def aceitar(pid: int, equipamento: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""), ate: str = Form(""),
            ordem: str = Form(""), request: Request = None):
    """Aceita a sugestão de equipamento da linha (melhoria 2 da análise de 12/11/2026): é o mesmo que escolher o equipamento na lista e ligar (`corrigir` com a ação "equipamento"), só que
    com o equipamento sugerido já escolhido. A sugestão nunca é ligada sozinha: quem aceita é a pessoa."""
    return corrigir(pid, "equipamento", equipamento, entidade, motivo, pagina, q, de, ate, ordem, request)


@router.post("/ligar-descricao")
def ligar_descricao(request: Request, descricao: str = Form(""), equipamento: str = Form(""), quantos: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""),
                    q: str = Form(""), de: str = Form(""), ate: str = Form(""), ordem: str = Form("")):
    """Liga ao mesmo equipamento TODOS os itens "não mapeados" de contratos da planilha que têm o mesmo texto, ou grafias parecidas (por exemplo, os 17 "Suportes"): uma decisão no lugar
    de 17 (itens de uma planilha costumam repetir poucos textos diferentes). `quantos` é o número de itens que a pessoa viu no quadro: se mudou, nada é ligado. Fica na Atividade com quem fez, o texto,
    o equipamento e quantos."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    descricao = _texto(descricao)
    conn = get_connection()

    def recusar(mensagem):
        conn.close()
        return redirect_msg(destino, mensagem, "danger")

    grupo = next((g for g in _grupos_de_texto(conn) if g["descricao"] == descricao), None)
    if not grupo:
        return recusar("Não há mais itens abertos com esse texto: a lista pode estar desatualizada.")
    equipamento_id = _equipamento_do_rotulo(conn, equipamento)
    if equipamento_id is None:
        return recusar("Escolha um equipamento da lista do catálogo (comece a digitar o nome e clique na opção). Nada foi ligado.")
    visto = _texto(quantos).strip()
    if not visto.isdigit() or int(visto) != grupo["n"]:
        return recusar(f"A lista mudou desde que você abriu a tela (eram {visto or '?'} itens com esse texto, agora são {grupo['n']}). Confira de novo. Nada foi ligado.")
    nome = next(e["rotulo"] for e in _catalogo(conn) if e["id"] == equipamento_id)
    ligar_itens_ao_equipamento(conn, [(item_id, equipamento_id) for item_id in grupo["ids"]], _usuario(request))
    conn.commit()
    conn.close()
    parecidos = " (e grafias parecidas)" if grupo["variantes"] else ""
    _atividade(request, "Itens da fila de revisão ligados de uma vez a um equipamento por %s: %s com o texto “%s”%s agora são “%s”.", plural(grupo["n"], "item", "itens"), descricao, parecidos, nome)
    return redirect_msg(destino, f"{plural(grupo['n'], 'item', 'itens')} com o texto “{descricao}”{parecidos} ligados ao equipamento “{nome}”.")


# ------------------------------------------------------------------------------------------------------------------ itens que não são do catálogo
def _decidir_itens(conn, item_ids, chave, usuario):
    """Registra a decisão `chave` ("acessorio" ou "sem_sentido", ver DECISOES_DO_ITEM) nos itens que a Fila deixa decidir e tira esses itens da fila. O item continua sem equipamento (acessório
    e peça solta não têm controle de estoque); o que foi decidido fica escrito na aba Resolvidos. Retorna os itens decididos [(id, descricao)]."""
    decidiveis = itens_abertos_sem_equipamento(conn, item_ids)
    if decidiveis:
        ids = [i for i, _d in decidiveis]
        marcar_pendencias_resolvidas(conn, f"entidade_tipo='locacao_item' AND entidade_id IN ({','.join('?' * len(ids))})", ids, usuario, DECISOES_DO_ITEM[chave])
        atualizar_revisao_depois_de_resolver(conn, [{"entidade_tipo": "locacao_item", "entidade_id": i} for i in ids])
    return decidiveis


@router.post("/{pid}/decidir")
def decidir(pid: int, decisao: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""), ate: str = Form(""),
            ordem: str = Form(""), request: Request = None):
    """Para um item que não é do catálogo (melhoria 3 da análise de 12/11/2026): "É acessório (sem controle de estoque)" ou "Texto sem sentido". Em vez de só marcar como resolvido, a decisão
    fica escrita no item (aba Resolvidos) e na Atividade. O item continua sem equipamento."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    chave = _texto(decisao).strip()
    if chave not in DECISOES_DO_ITEM:
        return redirect_msg(destino, "Não foi possível entender a decisão. Recarregue a página e tente de novo.", "danger")
    conn = get_connection()
    pendencia = conn.execute("SELECT entidade_tipo, entidade_id FROM revisao_pendente WHERE id=? AND resolvido=0", (pid,)).fetchone()
    feitos = _decidir_itens(conn, [pendencia["entidade_id"]], chave, _usuario(request)) if pendencia and pendencia["entidade_tipo"] == "locacao_item" else []
    conn.commit()
    conn.close()
    if not feitos:
        return redirect_msg(destino, "Este item não pode ser decidido aqui: ele não está mais aberto, ou já tem equipamento, ou não é de um contrato da planilha antiga.", "danger")
    _atividade(request, "Item da fila de revisão decidido por %s: “%s” — %s.", feitos[0][1], DECISOES_DO_ITEM[chave])
    return redirect_msg(destino, f"Item “{feitos[0][1]}” marcado: {DECISOES_DO_ITEM[chave]}.")


@router.post("/decidir-lote")
def decidir_lote(ids: list[int] = Form(...), decisao: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), de: str = Form(""),
                 ate: str = Form(""), ordem: str = Form(""), request: Request = None):
    """A mesma decisão ("É acessório" ou "Texto sem sentido") para os itens marcados na página. Só entram os itens de contrato da planilha, sem equipamento e ainda abertos; o resto é ignorado e
    a mensagem diz quantos ficaram de fora."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    chave = _texto(decisao).strip()
    if chave not in DECISOES_DO_ITEM:
        return redirect_msg(destino, "Não foi possível entender a decisão. Recarregue a página e tente de novo.", "danger")
    conn = get_connection()
    marcados = list(dict.fromkeys(r["entidade_id"] for r in conn.execute(
        f"SELECT entidade_id FROM revisao_pendente WHERE resolvido=0 AND entidade_tipo='locacao_item' AND id IN ({','.join('?' * len(ids))})", ids)))
    feitos = _decidir_itens(conn, marcados, chave, _usuario(request))
    conn.commit()
    conn.close()
    if not feitos:
        return redirect_msg(destino, "Nenhum item foi marcado: só dá para decidir itens de contrato da planilha, sem equipamento e ainda abertos.", "danger")
    _atividade(request, "Itens da fila de revisão decididos por %s: %s — %s.", plural(len(feitos), "item", "itens"), DECISOES_DO_ITEM[chave])
    sobraram = len(ids) - len(feitos)
    return redirect_msg(destino, f"{plural(len(feitos), 'item marcado', 'itens marcados')}: {DECISOES_DO_ITEM[chave]}." + (f" {plural(sobraram, 'escolhido ficou', 'escolhidos ficaram')} de fora (não é item de contrato da planilha sem equipamento, ou já estava resolvido)." if sobraram else ""),
                        "warning" if sobraram else "success")


@router.post("/decidir-descricao")
def decidir_descricao(request: Request, descricao: str = Form(""), decisao: str = Form(""), quantos: str = Form(""), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""),
                      q: str = Form(""), de: str = Form(""), ate: str = Form(""), ordem: str = Form("")):
    """A mesma decisão para TODOS os itens do quadro "Mesmo texto" (o texto e as grafias parecidas): "os 17 Suportes são acessório". `quantos` é o número visto no quadro: se mudou, nada é marcado."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "", de, ate, ordem)
    chave = _texto(decisao).strip()
    if chave not in DECISOES_DO_ITEM:
        return redirect_msg(destino, "Não foi possível entender a decisão. Recarregue a página e tente de novo.", "danger")
    conn = get_connection()
    grupo = next((g for g in _grupos_de_texto(conn) if g["descricao"] == _texto(descricao)), None)
    if not grupo:
        conn.close()
        return redirect_msg(destino, "Não há mais itens abertos com esse texto: a lista pode estar desatualizada.", "danger")
    visto = _texto(quantos).strip()
    if not visto.isdigit() or int(visto) != grupo["n"]:
        conn.close()
        return redirect_msg(destino, f"A lista mudou desde que você abriu a tela (eram {visto or '?'} itens com esse texto, agora são {grupo['n']}). Confira de novo. Nada foi marcado.", "danger")
    feitos = _decidir_itens(conn, grupo["ids"], chave, _usuario(request))
    conn.commit()
    conn.close()
    parecidos = " (e grafias parecidas)" if grupo["variantes"] else ""
    _atividade(request, "Itens da fila de revisão decididos de uma vez por %s: %s com o texto “%s”%s — %s.", plural(len(feitos), "item", "itens"), grupo["descricao"], parecidos, DECISOES_DO_ITEM[chave])
    return redirect_msg(destino, f"{plural(len(feitos), 'item', 'itens')} com o texto “{grupo['descricao']}”{parecidos} marcados: {DECISOES_DO_ITEM[chave]}.")


# ------------------------------------------------------------------------------------------------------------------ desfazer: reabrir o que foi resolvido
def _reabrir(request, ids, entidade, motivo, pagina, q):
    """Reabre os itens `ids` (só os que estão resolvidos), volta para a aba Resolvidos no mesmo ponto e deixa uma linha na Atividade com quem reabriu, quantos e de quais motivos."""
    destino = _voltar_para_a_fila(entidade, motivo, pagina, q, "resolvidos")
    ids = list(dict.fromkeys(ids))
    conn = get_connection()
    marcas = ",".join("?" * len(ids))
    motivos = sorted({r["motivo"] for r in conn.execute(f"SELECT motivo FROM revisao_pendente WHERE resolvido=1 AND id IN ({marcas})", ids).fetchall()})
    reabertos = reabrir_pendencias_resolvidas(conn, ids)
    conn.commit()
    conn.close()
    if reabertos == 0:
        return redirect_msg(destino, "Nenhum item foi reaberto: os escolhidos já estavam abertos ou não existem mais.", "danger")
    _atividade(request, "Itens da fila de revisão reabertos por %s: %s (motivo: %s).", plural(reabertos, "item", "itens"), "; ".join(f"“{m}”" for m in motivos[:3]) + (" e outros" if len(motivos) > 3 else ""))
    return redirect_msg(destino, f"{plural(reabertos, 'item reaberto', 'itens reabertos')}: {'ele voltou' if reabertos == 1 else 'eles voltaram'} para a fila.")


@router.post("/{pid}/reabrir")
def reabrir(pid: int, entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), request: Request = None):
    """Desfaz o "resolvido" de um item: ele volta para a fila e o contrato ou o cliente dele volta a ter o selo de revisão (reabrir_pendencias_resolvidas)."""
    return _reabrir(request, [pid], entidade, motivo, pagina, q)


@router.post("/reabrir-lote")
def reabrir_lote(ids: list[int] = Form(...), entidade: str = Form(""), motivo: str = Form(""), pagina: str = Form(""), q: str = Form(""), request: Request = None):
    """Desfaz o "resolvido" dos itens marcados na aba Resolvidos (os da página aberta)."""
    return _reabrir(request, ids, entidade, motivo, pagina, q)
