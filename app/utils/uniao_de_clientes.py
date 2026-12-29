"""União de cadastros de clientes pela Fila de revisão (melhoria 7 da análise de 12/11/2026).

Antes, quando dois cadastros eram a mesma pessoa, o sistema só dizia "una à mão" (mude os contratos um por um e inative o outro). Aqui a pessoa escolhe o cadastro que FICA e o sistema passa para
ele os contratos, as contas a receber e os telefones do outro, preenche o que faltava, e inativa o que saiu (nunca apaga). Tudo o que mudou fica guardado em `uniao_clientes`, e a união
pode ser desfeita.

Regras (as mesmas da limpeza da migração, app/migration/sanitizar_clientes.py, e a decisão de 15/09/2026 sobre CPF e CNPJ):
- dois documentos diferentes (dois CPFs, ou dois CNPJs) são pessoas diferentes: a união é recusada; CPF de um lado e CNPJ do outro é a mesma pessoa, e o CNPJ passa a ser o documento;
- o cadastro que fica precisa estar ativo; a restrição ("não alugar mais") de quem sai passa para quem fica, nunca se perde;
- o que já estava preenchido em quem fica não é trocado; só os campos em branco são preenchidos com o que o outro tinha;
- telefone que o cadastro que fica já tem não é repetido.
"""
import json
import re
from datetime import date

from app.utils.cadastros import classificar_documentos_duplicados, digitos_verificadores_conferem, linhas_dos_telefones, normalizar_documento, ultimos_digitos_do_telefone
from app.utils.contratos import FINANCEIRO_MOTIVO_RESTRICAO, aplicar_restricao_por_financeiro, atualizar_revisao_depois_de_resolver, marcar_pendencias_resolvidas, reabrir_pendencias_resolvidas
from app.utils.guia_da_revisao import MOTIVO_DOCUMENTO_DE_OUTRO, MOTIVO_DUPLICADO
from app.validacao import LIMITE_OBSERVACOES

PREENCHE_SE_VAZIO = ("apelido", "endereco", "cidade", "uf", "cep", "inscricao_identidade")
ROTULOS_DOS_CAMPOS = {"apelido": "Apelido", "endereco": "Endereço", "cidade": "Cidade", "uf": "UF", "cep": "CEP", "inscricao_identidade": "Inscrição ou identidade", "cpf_cnpj": "CPF/CNPJ",
                      "tipo_pessoa": "Tipo (PF/PJ)", "restricao": "Restrição", "documento_original": "Documento da planilha", "restricao_motivo": "Motivo da restrição"}
LIMITE_DAS_OBSERVACOES_DO_OUTRO = 150        # quanto das observações do cadastro que sai vai para a nota do que fica (o resto continua no cadastro inativo)
LIMITE_DE_DIGITOS_DIFERENTES = 3             # dois documentos do mesmo tamanho que diferem em até 3 dígitos parecem o mesmo documento com erro de digitação: a pessoa escolhe qual está certo
_CITACAO_DE_CLIENTE = re.compile(r"\[cliente:(\d{1,18})\]")          # até 18 dígitos, como na Fila de revisão (app/routers/pendencias.py)


def _cliente(conn, ident):
    return conn.execute("SELECT * FROM clientes WHERE id=?", (ident,)).fetchone()


def documentos_parecidos(a, b):
    """True quando os dois documentos são DIFERENTES mas do mesmo tamanho e com no máximo LIMITE_DE_DIGITOS_DIFERENTES dígitos diferentes (um erro de digitação, um par de dígitos trocado)."""
    da, db = normalizar_documento(a), normalizar_documento(b)
    return bool(da and db and da != db and len(da) == len(db) and sum(x != y for x, y in zip(da, db)) <= LIMITE_DE_DIGITOS_DIFERENTES)


def documentos_permitem_unir(a, b):
    """False quando os dois documentos mostram duas pessoas diferentes (dois CPFs, ou dois CNPJs, que não são parecidos); True nos outros casos, inclusive documentos parecidos (a pessoa escolhe
    qual está certo), CPF e CNPJ juntos, ou documento em branco."""
    return classificar_documentos_duplicados([a, b]) != "PESSOAS_DIFERENTES" or documentos_parecidos(a, b)


def _exige_escolha_de_documento(mantido, removido):
    """True quando os dois cadastros têm documentos parecidos e diferentes: a união só acontece depois de a pessoa dizer qual está certo."""
    return classificar_documentos_duplicados([mantido["cpf_cnpj"], removido["cpf_cnpj"]]) == "PESSOAS_DIFERENTES" and documentos_parecidos(mantido["cpf_cnpj"], removido["cpf_cnpj"])


def _motivo_da_restricao_que_passa(removido):
    return removido["restricao_motivo"] or f"Restrição do cadastro #{removido['id']}, unido a este"


def _plano(mantido, removido, telefones_do_mantido, documento_certo=None):
    """O que a união faz, sem gravar nada: {"campos" (o que muda em quem fica: campo -> valor novo), "notas" (o texto que entra nas observações, da mais completa para a mais curta),
    "documento_antigo", "telefones_novos" (ids)}.
    `telefones_do_mantido` são os dígitos dos telefones de quem fica; `removido["telefones"]` já vem como lista de (id, dígitos). `documento_certo` ("mantido" ou "removido") diz qual dos
    dois documentos parecidos está certo."""
    campos = {c: removido[c] for c in PREENCHE_SE_VAZIO if not (mantido[c] or "").strip() and (removido[c] or "").strip()}
    dm, dr = normalizar_documento(mantido["cpf_cnpj"]), normalizar_documento(removido["cpf_cnpj"])
    documento_antigo = None
    if dr and not dm:
        campos["cpf_cnpj"] = removido["cpf_cnpj"]
        if not mantido["documento_original"] and removido["documento_original"]:
            campos["documento_original"] = removido["documento_original"]
    elif dm and dr and dm != dr:
        if len(dm) == len(dr):                                               # documentos parecidos (erro de digitação): vale o que a pessoa escolheu, e o outro fica anotado
            if documento_certo == "removido":
                campos["cpf_cnpj"], documento_antigo = removido["cpf_cnpj"], mantido["cpf_cnpj"]
            else:
                documento_antigo = removido["cpf_cnpj"]
        elif len(dr) == 14 and len(dm) == 11:                                # CPF e CNPJ da mesma pessoa: o CNPJ passa a ser o documento do cadastro
            campos["cpf_cnpj"], campos["tipo_pessoa"], documento_antigo = removido["cpf_cnpj"], "PJ", mantido["cpf_cnpj"]
        else:
            documento_antigo = removido["cpf_cnpj"]
    if "tipo_pessoa" not in campos and mantido["tipo_pessoa"] == "PENDENTE" and removido["tipo_pessoa"] != "PENDENTE":
        campos["tipo_pessoa"] = removido["tipo_pessoa"]
    if removido["restricao"] and not mantido["restricao"]:                  # a restrição de quem sai nunca se perde
        campos["restricao"] = 1
        campos["restricao_motivo"] = _motivo_da_restricao_que_passa(removido)
    hoje = date.today().strftime("%d/%m/%Y")
    nota = f"[Unido em {hoje}] O cadastro #{removido['id']} “{removido['nome']}” foi unido a este."
    if documento_antigo:
        nota += f" Outro documento: {documento_antigo}."
    observacoes_do_outro = (removido["observacoes"] or "").strip()
    completa = nota + (f" Observações dele: {observacoes_do_outro[:LIMITE_DAS_OBSERVACOES_DO_OUTRO]}{'…' if len(observacoes_do_outro) > LIMITE_DAS_OBSERVACOES_DO_OUTRO else ''}" if observacoes_do_outro else "")
    return {"campos": campos, "notas": list(dict.fromkeys([completa, nota, f"[Unido em {hoje}] Cadastro #{removido['id']}."])), "documento_antigo": documento_antigo,
            "telefones_novos": [i for i, d in removido["telefones"] if not d or d not in telefones_do_mantido]}


def _com_a_nota(atual, notas):
    """As observações `atual` com a nota da união no fim: a primeira das `notas` (da mais completa para a mais curta) que cabe no limite do campo (LIMITE_OBSERVACOES), para o cadastro continuar
    salvando. Se nenhuma cabe, as observações ficam como estão (a nota fica só no histórico da união)."""
    base = (atual + chr(10)) if (atual or "").strip() else ""
    for nota in notas:
        if len(base + nota) <= LIMITE_OBSERVACOES:
            return base + nota
    return atual


def _telefones(conn, cliente_id):
    return [(r["id"], ultimos_digitos_do_telefone(r["telefone"])) for r in linhas_dos_telefones(conn, cliente_id)]


def _recusa(mantido, removido, conn):
    """O motivo de a união não poder acontecer (uma frase), ou None."""
    if mantido is None or removido is None:
        return "Um dos cadastros não existe mais. Volte à Fila e abra de novo."
    if mantido["id"] == removido["id"]:
        return "Escolha dois cadastros diferentes: não dá para unir um cadastro a ele mesmo."
    if not mantido["ativo"]:
        return f"O cadastro que fica (“{mantido['nome']}”) está inativo. Reative-o antes de unir."
    if conn.execute("SELECT 1 FROM uniao_clientes WHERE desfeito_em IS NULL AND removido_id=?", (removido["id"],)).fetchone():
        return f"O cadastro “{removido['nome']}” já foi unido a outro. Desfaça essa união antes, se for o caso."
    if conn.execute("SELECT 1 FROM uniao_clientes WHERE desfeito_em IS NULL AND removido_id=?", (mantido["id"],)).fetchone():
        return f"O cadastro “{mantido['nome']}” já foi unido a outro e não pode ser o que fica."
    if not documentos_permitem_unir(mantido["cpf_cnpj"], removido["cpf_cnpj"]):
        return ("Os dois cadastros têm CPF/CNPJ diferentes (e nada parecidos), então são pessoas diferentes. Se for mesmo a mesma pessoa, corrija o documento errado em Editar cliente e "
                "tente de novo. Nada foi unido.")
    return None


def _escolha_de_documento(mantido, removido):
    """Os dois documentos parecidos para a pessoa escolher qual está certo: {"mantido": {"documento", "confere"}, "removido": {...}, "sugerido"} (`confere` é a pista dos dígitos
    verificadores; `sugerido` é o único que confere, ou None). None quando os documentos não pedem escolha."""
    if not _exige_escolha_de_documento(mantido, removido):
        return None
    lado = {nome: {"documento": c["cpf_cnpj"], "confere": digitos_verificadores_conferem(c["cpf_cnpj"])} for nome, c in (("mantido", mantido), ("removido", removido))}
    conferem = [nome for nome, d in lado.items() if d["confere"]]
    return {**lado, "sugerido": conferem[0] if len(conferem) == 1 else None}


def previa_da_uniao(conn, mantido_id, removido_id):
    """O que acontece se `removido_id` for unido a `mantido_id`, para a tela de confirmação: {"erro", "mantido", "removido", "contratos", "contas", "telefones", "telefones_novos", "campos",
    "documento_antigo", "restricao_passa", "escolha_de_documento"}. Com `erro` preenchido a união não pode ser feita (e o resto vem vazio)."""
    mantido, removido = _cliente(conn, mantido_id), _cliente(conn, removido_id)
    erro = _recusa(mantido, removido, conn)
    if erro:
        return {"erro": erro, "mantido": dict(mantido) if mantido else None, "removido": dict(removido) if removido else None}
    removido_com_telefones = {**dict(removido), "telefones": _telefones(conn, removido["id"])}
    plano = _plano(mantido, removido_com_telefones, {d for _i, d in _telefones(conn, mantido["id"]) if d})
    return {
        "erro": None, "mantido": dict(mantido), "removido": dict(removido), "escolha_de_documento": _escolha_de_documento(mantido, removido),
        "contratos": conn.execute("SELECT COUNT(*) FROM locacoes WHERE cliente_id=?", (removido["id"],)).fetchone()[0],
        "contas": conn.execute("SELECT COUNT(*) FROM contas_receber WHERE cliente_id=?", (removido["id"],)).fetchone()[0],
        "telefones": len(removido_com_telefones["telefones"]), "telefones_novos": len(plano["telefones_novos"]),
        "campos": [(ROTULOS_DOS_CAMPOS[c], v) for c, v in plano["campos"].items() if c in PREENCHE_SE_VAZIO or c == "cpf_cnpj"],
        "documento_antigo": plano["documento_antigo"], "restricao_passa": "restricao" in plano["campos"],
    }


def _atualizar(conn, cliente_id, campos):
    if campos:
        conn.execute(f"UPDATE clientes SET {', '.join(f'{c}=?' for c in campos)}, atualizado_em=datetime('now','localtime') WHERE id=?", [*campos.values(), cliente_id])


def _resolver_as_pendencias_da_uniao(conn, mantido, removido, usuario, decisao):
    """Tira da Fila as pendências que a união resolveu: as do cadastro que saiu e, no que ficou, "repetido" e "documento de outro cadastro" quando nenhum dos cadastros citados está mais ativo.
    Retorna os ids (para a união poder ser desfeita)."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM revisao_pendente WHERE resolvido=0 AND entidade_tipo='cliente' AND entidade_id=?", (removido["id"],))]
    for p in conn.execute("SELECT id, detalhes FROM revisao_pendente WHERE resolvido=0 AND entidade_tipo='cliente' AND entidade_id=? AND motivo IN (?, ?)",
                          (mantido["id"], MOTIVO_DUPLICADO, MOTIVO_DOCUMENTO_DE_OUTRO)).fetchall():
        citados = sorted({int(x) for x in _CITACAO_DE_CLIENTE.findall(p["detalhes"] or "")} - {mantido["id"]})
        if citados and not conn.execute(f"SELECT 1 FROM clientes WHERE ativo=1 AND id IN ({','.join('?' * len(citados))})", citados).fetchone():
            ids.append(p["id"])
    if ids:
        marcar_pendencias_resolvidas(conn, f"id IN ({','.join('?' * len(ids))})", ids, usuario, decisao)
        atualizar_revisao_depois_de_resolver(conn, [{"entidade_tipo": "cliente", "entidade_id": mantido["id"]}, {"entidade_tipo": "cliente", "entidade_id": removido["id"]}])
    return ids


def unir_clientes(conn, mantido_id, removido_id, usuario=None, documento_certo=None):
    """Une `removido_id` a `mantido_id`: os contratos, as contas a receber e os telefones novos passam para quem fica, o que estava em branco nele é preenchido, e o cadastro que saiu fica
    inativo (nunca é apagado). Tudo o que mudou vai para `uniao_clientes`, para poder desfazer. Quando os dois cadastros têm documentos parecidos e diferentes, `documento_certo` ("mantido"
    ou "removido") diz qual está certo: sem isso a união é recusada. Retorna (resultado, None) ou (None, mensagem de recusa). Quem chama grava (commit)."""
    mantido, removido = _cliente(conn, mantido_id), _cliente(conn, removido_id)
    erro = _recusa(mantido, removido, conn)
    if erro:
        return None, erro
    if _exige_escolha_de_documento(mantido, removido) and documento_certo not in ("mantido", "removido"):
        return None, f"Os documentos de “{removido['nome']}” e do cadastro que fica são parecidos, mas diferentes. Escolha qual CPF/CNPJ está certo e tente de novo. Nada foi unido."
    plano = _plano(mantido, {**dict(removido), "telefones": _telefones(conn, removido["id"])}, {d for _i, d in _telefones(conn, mantido["id"]) if d}, documento_certo)
    contratos = [r["id"] for r in conn.execute("SELECT id FROM locacoes WHERE cliente_id=?", (removido["id"],))]
    contas = [r["id"] for r in conn.execute("SELECT id FROM contas_receber WHERE cliente_id=?", (removido["id"],))]
    conn.execute("UPDATE locacoes SET cliente_id=?, atualizado_em=datetime('now','localtime') WHERE cliente_id=?", (mantido["id"], removido["id"]))
    conn.execute("UPDATE contas_receber SET cliente_id=? WHERE cliente_id=?", (mantido["id"], removido["id"]))
    for telefone_id in plano["telefones_novos"]:
        conn.execute("UPDATE cliente_telefones SET cliente_id=? WHERE id=?", (mantido["id"], telefone_id))
    campos_do_mantido = dict(plano["campos"])
    observacoes_depois = _com_a_nota(mantido["observacoes"], plano["notas"])
    if (observacoes_depois or "") != (mantido["observacoes"] or ""):
        campos_do_mantido["observacoes"] = observacoes_depois
    _atualizar(conn, mantido["id"], campos_do_mantido)
    hoje = date.today().strftime("%d/%m/%Y")
    observacoes_do_removido = _com_a_nota(removido["observacoes"], [f"[Unido em {hoje}] Este cadastro foi unido ao #{mantido['id']} “{mantido['nome']}”.", f"[Unido em {hoje}] Unido ao cadastro #{mantido['id']}."])
    conn.execute("UPDATE clientes SET ativo=0, observacoes=?, atualizado_em=datetime('now','localtime') WHERE id=?", (observacoes_do_removido, removido["id"]))
    pendencias = _resolver_as_pendencias_da_uniao(conn, mantido, removido, usuario, f"Unido ao cadastro #{mantido['id']} “{mantido['nome']}”")
    antes = {
        "contratos": contratos, "contas": contas, "telefones": plano["telefones_novos"], "pendencias": pendencias,
        "mantido": {c: [mantido[c], v] for c, v in campos_do_mantido.items()},               # campo -> [valor de antes, valor que a união gravou]
        "removido": {"ativo": removido["ativo"], "observacoes": [removido["observacoes"], observacoes_do_removido], "status_revisao": removido["status_revisao"]},
    }
    uniao_id = conn.execute("INSERT INTO uniao_clientes (mantido_id, removido_id, usuario, antes_json) VALUES (?, ?, ?, ?) RETURNING id",
                            (mantido["id"], removido["id"], usuario, json.dumps(antes, ensure_ascii=False))).fetchone()[0]
    return {"uniao_id": uniao_id, "contratos": len(contratos), "contas": len(contas), "telefones": len(plano["telefones_novos"]), "mantido": mantido["nome"], "removido": removido["nome"]}, None


def _passar_a_restricao_para_outra_uniao(conn, mantido_id, uniao_id, sem_restricao):
    """A união que está sendo desfeita foi a que pôs a restrição em quem ficou. Se outro cadastro restrito continua unido a ele, a restrição fica, com o motivo desse outro, e passa a ser
    a outra união que guarda como era antes (`sem_restricao`: o motivo de antes), para sair quando ela também for desfeita. Retorna o motivo novo, ou None se nada segura a restrição."""
    outra = conn.execute("""SELECT u.id AS uniao_id, u.antes_json, c.id, c.restricao_motivo FROM uniao_clientes u JOIN clientes c ON c.id = u.removido_id
                            WHERE u.desfeito_em IS NULL AND u.mantido_id=? AND u.id<>? AND c.restricao=1 ORDER BY u.id LIMIT 1""", (mantido_id, uniao_id)).fetchone()
    if not outra:
        return None
    motivo, antes = _motivo_da_restricao_que_passa(outra), json.loads(outra["antes_json"])
    antes["mantido"].update({"restricao": [0, 1], "restricao_motivo": [sem_restricao, motivo]})
    conn.execute("UPDATE uniao_clientes SET antes_json=? WHERE id=?", (json.dumps(antes, ensure_ascii=False), outra["uniao_id"]))
    return motivo


def _restringir_quem_tem_nao_recebido(conn, *clientes):
    """Depois de separar os dois cadastros, quem ficou com contrato "não recebido" tem restrição, como teria se nunca tivesse havido união."""
    for cliente_id in clientes:
        for situacao in FINANCEIRO_MOTIVO_RESTRICAO:
            if conn.execute("SELECT 1 FROM locacoes WHERE cliente_id=? AND status_financeiro=?", (cliente_id, situacao)).fetchone():
                aplicar_restricao_por_financeiro(conn, cliente_id, situacao)


def desfazer_uniao(conn, uniao_id, usuario=None):
    """Desfaz uma união: o que ela moveu volta para o cadastro que saiu (só o que ainda está em quem ficou: contrato que já foi passado a outro cliente depois fica onde está), os campos
    que ela preencheu voltam como eram (só os que ninguém mudou desde então), o cadastro que saiu volta a ficar como estava e os itens que ela tirou da Fila voltam a abrir.
    A restrição só sai de quem ficou se nada mais a pede (contrato não recebido, outro cadastro restrito unido); se alguém já a liberou depois da união, nada é restringido de novo.
    Retorna ({"contratos", "contas", "telefones", "mantido", "removido", "com_restricao"}, None) ou (None, mensagem); "com_restricao" são os nomes de quem está com restrição depois de separar."""
    uniao = conn.execute("SELECT * FROM uniao_clientes WHERE id=?", (uniao_id,)).fetchone()
    if not uniao:
        return None, "União não encontrada. Volte à Fila e abra de novo."
    if uniao["desfeito_em"]:
        return None, "Esta união já foi desfeita."
    if conn.execute("SELECT 1 FROM uniao_clientes WHERE desfeito_em IS NULL AND removido_id=?", (uniao["mantido_id"],)).fetchone():
        return None, "O cadastro que ficou foi unido a outro depois. Desfaça essa união primeiro."
    antes = json.loads(uniao["antes_json"])
    mantido_id, removido_id = uniao["mantido_id"], uniao["removido_id"]
    movidos = {}
    for tabela, chave in (("locacoes", "contratos"), ("contas_receber", "contas"), ("cliente_telefones", "telefones")):
        ids = [i for i in antes[chave] if conn.execute(f"SELECT 1 FROM {tabela} WHERE id=? AND cliente_id=?", (i, mantido_id)).fetchone()]
        for i in ids:
            conn.execute(f"UPDATE {tabela} SET cliente_id=? WHERE id=?", (removido_id, i))
        if tabela == "locacoes" and ids:
            conn.execute(f"UPDATE locacoes SET atualizado_em=datetime('now','localtime') WHERE id IN ({','.join('?' * len(ids))})", ids)
        movidos[chave] = len(ids)
    atual = _cliente(conn, mantido_id)
    if atual:
        campos = {c: par[0] for c, par in antes["mantido"].items() if atual[c] == par[1]}
        if "restricao" in campos:
            motivo = _passar_a_restricao_para_outra_uniao(conn, mantido_id, uniao_id, antes["mantido"]["restricao_motivo"][0])
            if motivo:
                campos.update({"restricao": 1, "restricao_motivo": motivo})
        _atualizar(conn, mantido_id, campos)
    removido = _cliente(conn, removido_id)
    if removido:
        volta = {"ativo": antes["removido"]["ativo"], "status_revisao": antes["removido"]["status_revisao"]}
        if removido["observacoes"] == antes["removido"]["observacoes"][1]:
            volta["observacoes"] = antes["removido"]["observacoes"][0]
        _atualizar(conn, removido_id, volta)
    if atual and atual["restricao"]:
        _restringir_quem_tem_nao_recebido(conn, mantido_id, removido_id)
    com_restricao = [c["nome"] for c in (_cliente(conn, mantido_id), _cliente(conn, removido_id)) if c and c["restricao"]]
    reabrir_pendencias_resolvidas(conn, antes["pendencias"])
    conn.execute("UPDATE uniao_clientes SET desfeito_em=datetime('now','localtime'), desfeito_por=? WHERE id=?", (usuario, uniao_id))
    return {**movidos, "mantido": atual["nome"] if atual else "", "removido": removido["nome"] if removido else "", "com_restricao": com_restricao}, None


def unioes_recentes(conn, limite=10):
    """As últimas uniões que ainda valem (não desfeitas), da mais recente: [{"id", "usuario", "feito_em", "mantido_id", "mantido_nome", "removido_id", "removido_nome", "contratos", "telefones"}]."""
    achadas = []
    for u in conn.execute(
        """SELECT u.*, m.nome AS mantido_nome, r.nome AS removido_nome FROM uniao_clientes u LEFT JOIN clientes m ON m.id = u.mantido_id LEFT JOIN clientes r ON r.id = u.removido_id
           WHERE u.desfeito_em IS NULL ORDER BY u.id DESC LIMIT ?""", (limite,)).fetchall():
        antes = json.loads(u["antes_json"])
        achadas.append({"id": u["id"], "usuario": u["usuario"], "feito_em": u["feito_em"], "mantido_id": u["mantido_id"], "mantido_nome": u["mantido_nome"] or "(cadastro apagado)",
                        "removido_id": u["removido_id"], "removido_nome": u["removido_nome"] or "(cadastro apagado)", "contratos": len(antes["contratos"]), "telefones": len(antes["telefones"])})
    return achadas


def uniao_do_cadastro_que_saiu(conn, cliente_id):
    """A união que tirou este cadastro de uso (a mais recente que não foi desfeita), ou None: a ficha dele avisa e oferece desfazer."""
    achada = conn.execute(
        """SELECT u.id, u.feito_em, u.usuario, u.mantido_id, m.nome AS mantido_nome FROM uniao_clientes u LEFT JOIN clientes m ON m.id = u.mantido_id
           WHERE u.desfeito_em IS NULL AND u.removido_id=? ORDER BY u.id DESC LIMIT 1""", (cliente_id,)).fetchone()
    return dict(achada) if achada else None
