"""Limpeza dos dados reais (bloco 4 da segurança e dados, decidido com o dono em 07/10/2026).

O que faz (cada passo é independente, conta o que mudou e anota tudo em `limpeza_historico`, de onde dá para DESFAZER o lote inteiro):

  contrato_vazio   apaga o contrato migrado SEM cliente, SEM itens, SEM número e SEM nada ligado a ele;
  documentos       preenche o CPF/CNPJ (e o tipo PF/PJ) de quem não tem documento, quando o texto original da planilha traz um número VÁLIDO que
                   nenhum outro cliente usa; e escreve a lista dos documentos com dígito verificador errado (CSV), sem alterar nenhum;
  telefones        só a ESCRITA: (19) 99700.1122 (Paulo) vira (19) 99700-1122 (Paulo). Os dígitos e a anotação ficam; o que não segue um formato
                   conhecido (ramal, dois números juntos, só texto) NÃO é tocado;
  fila_clientes    põe na Fila de revisão os clientes de mesmo nome (possível duplicado) e os que têm, na planilha, o documento de outro cliente;
  fila_contratos   põe na Fila os contratos migrados repetidos, sem data, sem número, sem itens e com ano que destoa dos vizinhos;
  fila_ruido       põe na Fila os itens com descrição inválida, os nomes de cliente com mais de 80 letras e os tipos PF/PJ que parecem trocados;
  atividade        o registro de atividade (Configurações → Atividade) começa limpo daqui para a frente (o arquivo de log continua inteiro e uma
                   cópia vai para data/logs/arquivo).

Nada é UNIDO, nenhum documento com dígito errado é mudado, nenhum valor em reais é criado. Roda sobre uma conexão sqlite3; quem chama decide
`commit` (aplicar) ou `rollback` (simular).
"""
import csv
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from app.utils import celula_de_csv
from app.validacao import cnpj_valido, cpf_valido, separar_anotacoes      # as mesmas contas (dígito verificador, anotação do telefone) que o sistema usa nos cadastros

PASSOS = ("contrato_vazio", "documentos", "telefones", "fila_clientes", "fila_contratos", "fila_ruido", "atividade")

MOTIVO_DUPLICADO = "Possível cliente duplicado"
MOTIVO_DOCUMENTO_DE_OUTRO = "Documento da planilha já é de outro cadastro"
MOTIVO_CONTRATO_REPETIDO = "Possível contrato repetido"
MOTIVO_SEM_DATA = "Contrato sem data"
MOTIVO_SEM_NUMERO = "Contrato sem número"
MOTIVO_SEM_ITENS = "Contrato migrado sem nenhum item"           # o mesmo texto de app/database.py: a Fila não repete o que já está nela
MOTIVO_ANO_DESTOA = "Ano do contrato destoa dos vizinhos"
MOTIVO_ITEM_INVALIDO = "Item de contrato com descrição inválida"
MOTIVO_NOME_LONGO = "Nome de cliente muito longo"
MOTIVO_TIPO_TROCADO = "Tipo do cliente (PF/PJ) parece trocado"

LIMITE_NOME_LONGO = 80
VIZINHOS_DO_ANO = 3                 # quantos contratos de número vizinho, de cada lado, formam a "vizinhança" de um contrato
DIFERENCA_DE_ANOS = 3               # a partir de quantos anos de diferença para os vizinhos o ano "destoa"

_SQL_HISTORICO = """
CREATE TABLE IF NOT EXISTS limpeza_historico (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lote TEXT NOT NULL,
    passo TEXT NOT NULL,
    tabela TEXT NOT NULL,
    registro_id TEXT NOT NULL,
    acao TEXT NOT NULL CHECK (acao IN ('alterou', 'criou', 'apagou')),
    antes TEXT,
    depois TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    desfeito_em TEXT
)"""
_TABELAS_PERMITIDAS = {"clientes", "locacoes", "locacao_itens", "cliente_telefones", "revisao_pendente", "config"}


def preparar(conn):
    conn.execute(_SQL_HISTORICO)


# ------------------------------------------------------------------------------------------------------ texto, documento, telefone
def sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn")


def chave_do_nome(nome):
    """O nome sem acento, em maiúsculas e só com letras e números: "José  D'Ávila" e "JOSE DAVILA" são o mesmo nome."""
    return re.sub(r"[^A-Z0-9]+", " ", sem_acento(nome).upper()).strip()


def documento_valido(digitos):
    return cpf_valido(digitos) or cnpj_valido(digitos)


def formatar_documento(d):
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


_RE_SEQUENCIA_NUMERICA = re.compile(r"\d[\d.\-/ ]{8,20}\d")


def documentos_validos_no_texto(texto):
    """Os CPF/CNPJ de dígito correto escritos no texto livre (só dígitos, na ordem em que aparecem, sem repetir)."""
    texto = texto or ""
    candidatos = [re.sub(r"\D", "", m) for m in _RE_SEQUENCIA_NUMERICA.findall(texto)] + [re.sub(r"\D", "", texto)]
    return list(dict.fromkeys(d for d in candidatos if documento_valido(d)))


_RE_NUMERO_COM_DDD_ENTRE_PARENTESES = re.compile(r"^\((\d{2})\)\s*(\d{4,5})[.\-\s]?(\d{4})$")
_RE_NUMERO_COM_DDD_SOLTO = re.compile(r"^(\d{2})\s+(\d{4,5})[.\-\s]?(\d{4})$")
_RE_NUMERO_SEM_DDD = re.compile(r"^(\d{4,5})[.\-\s]?(\d{4})$")


def telefone_padronizado(texto):
    """A escrita padrão de um telefone ("(19) 99700-1122 (Paulo)"), ou None quando o texto não segue um formato conhecido (então não se mexe nele).
    Só troca a pontuação: nunca acrescenta, tira nem troca dígito (nem o 9 do celular antigo), e a anotação entre parênteses vai para o fim, como estava."""
    bruto = (texto or "").strip()
    sem_anotacoes, anotacoes = separar_anotacoes(bruto)
    anotacoes = [a.strip() for a in anotacoes if a.strip()]
    numero = re.sub(r"\s+", " ", sem_anotacoes).strip()
    for padrao in (_RE_NUMERO_COM_DDD_ENTRE_PARENTESES, _RE_NUMERO_COM_DDD_SOLTO, _RE_NUMERO_SEM_DDD):
        achou = padrao.match(numero)
        if achou:
            grupos = achou.groups()
            ddd = f"({grupos[0]}) " if len(grupos) == 3 else ""
            parte_a, parte_b = grupos[-2], grupos[-1]
            return f"{ddd}{parte_a}-{parte_b}" + "".join(f" ({a})" for a in anotacoes)
    return None


def digitos_do_telefone(texto):
    """Os últimos 8 dígitos do número (sem DDD, sem o 9 a mais, sem anotação): serve para reconhecer o mesmo telefone escrito de jeitos diferentes."""
    numero = re.sub(r"\D", "", separar_anotacoes(texto or "")[0])
    return numero[-8:] if len(numero) >= 8 else None


# ------------------------------------------------------------------------------------------------------ o histórico (para desfazer)
def _agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _registrar(conn, lote, passo, tabela, registro_id, acao, antes=None, depois=None):
    conn.execute(
        "INSERT INTO limpeza_historico (lote, passo, tabela, registro_id, acao, antes, depois) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (lote, passo, tabela, str(registro_id), acao, None if antes is None else json.dumps(antes, ensure_ascii=False),
         None if depois is None else json.dumps(depois, ensure_ascii=False)))


def _alterar(conn, lote, passo, tabela, ident, **novos):
    assert tabela in _TABELAS_PERMITIDAS
    colunas = list(novos)
    atual = conn.execute(f"SELECT {', '.join(colunas)} FROM {tabela} WHERE id=?", (ident,)).fetchone()
    antes = {c: atual[c] for c in colunas}
    if antes == novos:
        return False
    conn.execute(f"UPDATE {tabela} SET {', '.join(c + '=?' for c in colunas)} WHERE id=?", (*novos.values(), ident))
    _registrar(conn, lote, passo, tabela, ident, "alterou", antes, novos)
    return True


def _criar_pendencia(conn, lote, passo, tipo, ident, motivo, detalhes):
    """Um item na Fila de revisão (e o selo "revisão" do cadastro ou do contrato). Não repete: se já há um item aberto igual, não faz nada."""
    if conn.execute("SELECT 1 FROM revisao_pendente WHERE entidade_tipo=? AND entidade_id=? AND motivo=? AND resolvido=0", (tipo, ident, motivo)).fetchone():
        return False
    pid = conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?) RETURNING id",
                       (tipo, ident, motivo, detalhes)).fetchone()[0]
    _registrar(conn, lote, passo, "revisao_pendente", pid, "criou", None, {"entidade_tipo": tipo, "entidade_id": ident, "motivo": motivo})
    tabela = {"cliente": "clientes", "locacao": "locacoes"}.get(tipo)
    if tabela:
        _alterar(conn, lote, passo, tabela, ident, status_revisao="pendente")
    return True


def _apagar(conn, lote, passo, tabela, ident):
    assert tabela in _TABELAS_PERMITIDAS
    antes = dict(conn.execute(f"SELECT * FROM {tabela} WHERE id=?", (ident,)).fetchone())
    conn.execute(f"DELETE FROM {tabela} WHERE id=?", (ident,))
    _registrar(conn, lote, passo, tabela, ident, "apagou", antes)


def desfazer(conn, lote):
    """Desfaz o lote inteiro, do último registro para o primeiro. Devolve quantos registros voltaram ao que eram."""
    n = 0
    for h in conn.execute("SELECT * FROM limpeza_historico WHERE lote=? AND desfeito_em IS NULL ORDER BY id DESC", (lote,)).fetchall():
        antes = json.loads(h["antes"]) if h["antes"] else None
        tabela, ident = h["tabela"], h["registro_id"]
        assert tabela in _TABELAS_PERMITIDAS
        chave = "chave" if tabela == "config" else "id"
        if h["acao"] == "criou":
            conn.execute(f"DELETE FROM {tabela} WHERE {chave}=?", (ident if tabela == "config" else int(ident),))
        elif h["acao"] == "apagou":
            colunas = list(antes)
            conn.execute(f"INSERT INTO {tabela} ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})", list(antes.values()))
        else:
            colunas = list(antes)
            conn.execute(f"UPDATE {tabela} SET {', '.join(c + '=?' for c in colunas)} WHERE {chave}=?", (*antes.values(), ident if tabela == "config" else int(ident)))
        conn.execute("UPDATE limpeza_historico SET desfeito_em=? WHERE id=?", (_agora(), h["id"]))
        n += 1
    return n


# ------------------------------------------------------------------------------------------------------ os passos
def passo_contrato_vazio(conn, lote, **_):
    vazios = conn.execute(
        """SELECT id FROM locacoes l
           WHERE origem='migrado' AND cliente_id IS NULL AND numero_original IS NULL AND numero_contrato IS NULL AND numero_sistema IS NULL
             AND data_evento IS NULL AND valor_total IS NULL AND COALESCE(TRIM(situacao_original), '') = ''
             AND NOT EXISTS (SELECT 1 FROM locacao_itens WHERE locacao_id=l.id)
             AND NOT EXISTS (SELECT 1 FROM relatorios_devolucao WHERE locacao_id=l.id)
             AND NOT EXISTS (SELECT 1 FROM contas_receber WHERE locacao_id=l.id)
             AND NOT EXISTS (SELECT 1 FROM locacao_renovacoes WHERE locacao_id=l.id)
             AND NOT EXISTS (SELECT 1 FROM manutencao_os WHERE locacao_id=l.id)""").fetchall()
    for v in vazios:
        for p in conn.execute("SELECT id FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=?", (v["id"],)).fetchall():
            _apagar(conn, lote, "contrato_vazio", "revisao_pendente", p["id"])
        _apagar(conn, lote, "contrato_vazio", "locacoes", v["id"])
    return {"mudancas": len(vazios), "ids": [v["id"] for v in vazios]}


def passo_documentos(conn, lote, listas=None, **_):
    clientes = conn.execute("SELECT id, nome, tipo_pessoa, cpf_cnpj, documento_original FROM clientes ORDER BY id").fetchall()
    em_uso = {}
    for c in clientes:
        if c["cpf_cnpj"]:
            em_uso.setdefault(re.sub(r"\D", "", c["cpf_cnpj"]), c["id"])
    preenchidos, colidem, tipo_incompativel = [], [], []
    for c in clientes:
        if c["cpf_cnpj"]:
            continue
        achados = documentos_validos_no_texto(c["documento_original"])
        if not achados:
            continue
        d = achados[0]
        tipo = "PF" if len(d) == 11 else "PJ"
        if d in em_uso:
            colidem.append((c["id"], d, em_uso[d]))
        elif c["tipo_pessoa"] not in ("PENDENTE", tipo):
            tipo_incompativel.append(c["id"])
        else:
            _alterar(conn, lote, "documentos", "clientes", c["id"], cpf_cnpj=formatar_documento(d), tipo_pessoa=tipo, atualizado_em=_agora())
            em_uso[d] = c["id"]
            preenchidos.append((c["id"], d))
    errados = []
    for c in clientes:
        if c["cpf_cnpj"] and not documento_valido(re.sub(r"\D", "", c["cpf_cnpj"])):
            sugestao = next((formatar_documento(d) for d in documentos_validos_no_texto(c["documento_original"])), "")
            errados.append((c["id"], c["nome"], c["tipo_pessoa"], c["cpf_cnpj"], sugestao, (c["documento_original"] or "")[:200]))
    if listas is not None:
        _escrever_csv(Path(listas) / "documentos_com_digito_errado.csv", ("id do cliente", "nome", "tipo", "documento", "outro número válido no texto da planilha", "texto da planilha"), errados)
    return {"mudancas": len(preenchidos), "cpf": sum(1 for _i, d in preenchidos if len(d) == 11), "cnpj": sum(1 for _i, d in preenchidos if len(d) == 14),
            "colidem_com_outro_cliente": len(colidem), "tipo_incompativel": len(tipo_incompativel), "digito_errado_listados": len(errados),
            "digito_errado_com_sugestao": sum(1 for e in errados if e[4]), "_colidem": colidem}


def passo_telefones(conn, lote, **_):
    mudou, no_padrao, nao_reconhecido, vazios = 0, 0, 0, 0
    for t in conn.execute("SELECT id, telefone FROM cliente_telefones ORDER BY id").fetchall():
        if not (t["telefone"] or "").strip():
            vazios += 1
            continue
        novo = telefone_padronizado(t["telefone"])
        if novo is None:
            nao_reconhecido += 1
        elif novo == t["telefone"]:
            no_padrao += 1
        else:
            _alterar(conn, lote, "telefones", "cliente_telefones", t["id"], telefone=novo)
            mudou += 1
    return {"mudancas": mudou, "ja_no_padrao": no_padrao, "formato_nao_reconhecido_nao_tocado": nao_reconhecido, "em_branco": vazios}


def _contratos_por_cliente(conn):
    return dict(conn.execute("SELECT cliente_id, COUNT(*) FROM locacoes WHERE cliente_id IS NOT NULL GROUP BY 1").fetchall())


def _telefones_por_cliente(conn):
    por_cliente = defaultdict(set)
    for t in conn.execute("SELECT cliente_id, telefone FROM cliente_telefones").fetchall():
        d = digitos_do_telefone(t["telefone"])
        if d:
            por_cliente[t["cliente_id"]].add(d)
    return por_cliente


def _texto_de_contratos(n):
    return f"{n} contrato" + ("" if n == 1 else "s")


def passo_fila_clientes(conn, lote, colidem=(), **_):
    contratos, telefones = _contratos_por_cliente(conn), _telefones_por_cliente(conn)
    grupos = defaultdict(list)
    for c in conn.execute("SELECT id, nome FROM clientes WHERE ativo=1 ORDER BY id").fetchall():
        chave = chave_do_nome(c["nome"])
        if chave:
            grupos[chave].append(c["id"])
    criados_grupos, com_telefone = 0, 0
    for ids in (g for g in grupos.values() if len(g) > 1):
        ids = sorted(ids, key=lambda i: (-contratos.get(i, 0), i))
        comum = any(telefones[a] & telefones[b] for k, a in enumerate(ids) for b in ids[k + 1:])
        com_telefone += comum
        lista = ", ".join(f"[cliente:{i}] ({_texto_de_contratos(contratos.get(i, 0))})" for i in ids)
        detalhes = (f"O mesmo nome está em {len(ids)} cadastros ativos: {lista}. "
                    + ("Eles têm telefone em comum: provavelmente é a mesma pessoa." if comum else "Eles não têm telefone em comum: pode ser outra pessoa com o mesmo nome.")
                    + " Nada foi unido: confira e, se for a mesma, una à mão (mude os contratos de cadastro e inative o que sobrar).")
        criados_grupos += _criar_pendencia(conn, lote, "fila_clientes", "cliente", ids[0], MOTIVO_DUPLICADO, detalhes)
    criados_doc = 0
    for cliente_id, digitos, dono in colidem:
        detalhes = (f"O texto original da planilha traz o documento {formatar_documento(digitos)}, que já é do cadastro [cliente:{dono}]. "
                    "Os dois cadastros podem ser a mesma pessoa. O documento NÃO foi preenchido neste.")
        criados_doc += _criar_pendencia(conn, lote, "fila_clientes", "cliente", cliente_id, MOTIVO_DOCUMENTO_DE_OUTRO, detalhes)
    return {"mudancas": criados_grupos + criados_doc, "grupos_de_nome_repetido": criados_grupos, "desses_com_telefone_em_comum": com_telefone,
            "documento_de_outro_cadastro": criados_doc}


def _numero_do_contrato(l):
    return (l["numero_contrato"] or l["numero_original"] or "").strip() or None


def serie_e_numero(l):
    """("contrato" ou "relatorio", número) de um contrato migrado, lidos do texto da planilha ("Contrato 96002", "Relatórios 97800/97801", "Contrato 457/12"), ou None.
    Contratos e relatórios têm numerações próprias: a vizinhança de um contrato é só a da sua série."""
    texto = sem_acento(_numero_do_contrato(l) or "").lower()
    achou = re.match(r"^(contrato|relatorio)s?\D*?(\d{1,6})(?!\d)", texto)
    return (achou.group(1), int(achou.group(2))) if achou else None


def contratos_com_ano_que_destoa(contratos):
    """[(contrato, ano, ano dos vizinhos)]: contratos cujo ano está a DIFERENCA_DE_ANOS ou mais de TODOS os VIZINHOS_DO_ANO contratos de número vizinho de cada lado (na ordem do número,
    dentro da mesma série), enquanto esses vizinhos são todos de anos parecidos entre si (no máximo 1 ano de diferença). É o "ponto fora da curva": quase sempre uma data
    digitada errada na planilha (um contrato de 2014 no meio de contratos de 2024)."""
    por_serie = defaultdict(list)
    for l in contratos:
        chave = serie_e_numero(l)
        if chave and l["data_evento"] and re.match(r"\d{4}-", l["data_evento"]):
            por_serie[chave[0]].append((chave[1], l["id"], l, int(l["data_evento"][:4])))
    achados = []
    for numerados in por_serie.values():
        numerados.sort(key=lambda x: (x[0], x[1]))
        k = VIZINHOS_DO_ANO
        for i in range(k, len(numerados) - k):
            ano = numerados[i][3]
            vizinhos = [x[3] for x in numerados[i - k:i]] + [x[3] for x in numerados[i + 1:i + 1 + k]]
            if all(abs(ano - v) >= DIFERENCA_DE_ANOS for v in vizinhos) and max(vizinhos) - min(vizinhos) <= 1:
                achados.append((numerados[i][2], ano, int(median(vizinhos))))
    return sorted(achados, key=lambda x: x[0]["id"])


def passo_fila_contratos(conn, lote, **_):
    contratos = conn.execute("SELECT * FROM locacoes WHERE origem='migrado' ORDER BY id").fetchall()
    feitos = defaultdict(int)
    por_chave = defaultdict(list)
    for l in contratos:
        n = _numero_do_contrato(l)
        if n and l["cliente_id"] and l["data_evento"]:
            por_chave[(n, l["cliente_id"], l["data_evento"])].append(l["id"])
    for (numero, _cliente, data), ids in sorted(por_chave.items(), key=lambda kv: kv[1][0]):
        if len(ids) > 1:
            outros = ", ".join(f"[contrato:{i}]" for i in ids[1:])
            feitos["repetidos"] += _criar_pendencia(
                conn, lote, "fila_contratos", "locacao", ids[0], MOTIVO_CONTRATO_REPETIDO,
                f"O contrato {numero} está lançado mais de uma vez para o mesmo cliente e a mesma data ({data[8:10]}/{data[5:7]}/{data[:4]}): este e {outros}. "
                "Confira se é o mesmo contrato repetido na planilha. Nada foi unido nem apagado.")
    for l in contratos:
        if not l["data_evento"]:
            feitos["sem_data"] += _criar_pendencia(conn, lote, "fila_contratos", "locacao", l["id"], MOTIVO_SEM_DATA, "A planilha não trazia a data deste contrato (ou estava ilegível).")
        if not _numero_do_contrato(l):
            feitos["sem_numero"] += _criar_pendencia(conn, lote, "fila_contratos", "locacao", l["id"], MOTIVO_SEM_NUMERO, "A planilha não trazia o número deste contrato.")
        if not conn.execute("SELECT 1 FROM locacao_itens WHERE locacao_id=?", (l["id"],)).fetchone():
            feitos["sem_itens"] += _criar_pendencia(conn, lote, "fila_contratos", "locacao", l["id"], MOTIVO_SEM_ITENS, "A planilha não trazia nenhum item (material) neste contrato.")
    for l, ano, mediana in contratos_com_ano_que_destoa(contratos):
        feitos["ano_destoa"] += _criar_pendencia(
            conn, lote, "fila_contratos", "locacao", l["id"], MOTIVO_ANO_DESTOA,
            f"O contrato {_numero_do_contrato(l)} está com data de {ano}, mas os contratos de número vizinho são de {mediana}. Pode ser data digitada errada na planilha.")
    return {"mudancas": sum(feitos.values()), **{k: feitos[k] for k in ("repetidos", "sem_data", "sem_numero", "sem_itens", "ano_destoa")}}


_MARCAS_DE_EMPRESA = re.compile(
    r"\b(LTDA|LTD|EIRELI|EPP|S\.?A\.?|CIA|COMERCIO|INDUSTRIA|CONSTRUTORA|CONSTRUCOES|ENGENHARIA|EMPREENDIMENTOS?|INCORPORADORA|TRANSPORTADORA|MINERADORA|"
    r"DISTRIBUIDORA|IMOBILIARIA|MADEIREIRA|SERRALHERIA|MARMORARIA|AGROPECUARIA|COOPERATIVA|SUPERMERCADOS?|AUTO\s*PECAS)\b")


def parece_empresa_pelo_nome(nome):
    """O NOME (sem o que está entre parênteses, que costuma ser só uma observação, como "(MEI)" ou "(Construtora X)") tem cara de empresa."""
    sem_parenteses = re.sub(r"\([^)]*\)", " ", nome or "")
    return bool(_MARCAS_DE_EMPRESA.search(sem_acento(sem_parenteses).upper()))


def passo_fila_ruido(conn, lote, **_):
    feitos = defaultdict(int)
    for i in conn.execute("SELECT id, locacao_id, descricao_original FROM locacao_itens ORDER BY id").fetchall():
        texto = (i["descricao_original"] or "").strip()
        if len(texto) <= 2 or re.fullmatch(r"[\s\d,.;:)(\-]*", texto):
            feitos["itens_invalidos"] += _criar_pendencia(
                conn, lote, "fila_ruido", "locacao_item", i["id"], MOTIVO_ITEM_INVALIDO,
                f"A descrição do item é só “{texto}”. Confira no papel qual era o material e corrija na ficha do contrato.")
    for c in conn.execute("SELECT id, nome, tipo_pessoa, cpf_cnpj FROM clientes WHERE ativo=1 ORDER BY id").fetchall():
        nome = c["nome"] or ""
        if len(nome) > LIMITE_NOME_LONGO:
            feitos["nomes_longos"] += _criar_pendencia(
                conn, lote, "fila_ruido", "cliente", c["id"], MOTIVO_NOME_LONGO,
                f"O nome tem {len(nome)} letras (o normal é bem menos). Pode ser mais de uma pessoa ou um texto da planilha no lugar do nome.")
        digitos = re.sub(r"\D", "", c["cpf_cnpj"] or "")
        motivo = None
        if c["tipo_pessoa"] == "PJ" and len(digitos) == 11:
            motivo = "está como pessoa jurídica (PJ), mas o documento é um CPF."
        elif c["tipo_pessoa"] == "PF" and (len(digitos) == 14 or parece_empresa_pelo_nome(nome)):
            motivo = "está como pessoa física (PF), mas " + ("o documento é um CNPJ." if len(digitos) == 14 else "o nome parece de empresa.")
        if motivo:
            feitos["tipo_trocado"] += _criar_pendencia(conn, lote, "fila_ruido", "cliente", c["id"], MOTIVO_TIPO_TROCADO, f"O cadastro {motivo} Confira e corrija o tipo, se for o caso.")
    return {"mudancas": sum(feitos.values()), **{k: feitos[k] for k in ("itens_invalidos", "nomes_longos", "tipo_trocado")}}


def passo_atividade(conn, lote, agora=None, **_):
    """O registro de atividade passa a mostrar só o que acontecer a partir de agora (chave `atividade_desde` em config). O arquivo de log não é tocado aqui."""
    agora = agora or _agora()
    atual = conn.execute("SELECT valor FROM config WHERE chave='atividade_desde'").fetchone()
    if atual:
        conn.execute("UPDATE config SET valor=? WHERE chave='atividade_desde'", (agora,))
        _registrar(conn, lote, "atividade", "config", "atividade_desde", "alterou", {"valor": atual["valor"]}, {"valor": agora})
    else:
        conn.execute("INSERT INTO config (chave, valor) VALUES ('atividade_desde', ?)", (agora,))
        _registrar(conn, lote, "atividade", "config", "atividade_desde", "criou", None, {"valor": agora})
    return {"mudancas": 1, "atividade_desde": agora}


def _escrever_csv(caminho, cabecalho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8-sig", newline="") as f:
        escritor = csv.writer(f, delimiter=";")
        escritor.writerow(cabecalho)
        escritor.writerows([celula_de_csv(c) for c in linha] for linha in linhas)


def executar(conn, lote, passos=PASSOS, listas=None, agora=None):
    """Roda os passos pedidos, na ordem certa (os documentos recuperados alimentam a Fila de clientes). Devolve {passo: resumo}. Não faz commit."""
    preparar(conn)
    resumos, colidem = {}, ()
    if "contrato_vazio" in passos:
        resumos["contrato_vazio"] = passo_contrato_vazio(conn, lote)
    if "documentos" in passos:
        resumos["documentos"] = passo_documentos(conn, lote, listas=listas)
        colidem = resumos["documentos"].pop("_colidem")
    if "telefones" in passos:
        resumos["telefones"] = passo_telefones(conn, lote)
    if "fila_clientes" in passos:
        resumos["fila_clientes"] = passo_fila_clientes(conn, lote, colidem=colidem)
    if "fila_contratos" in passos:
        resumos["fila_contratos"] = passo_fila_contratos(conn, lote)
    if "fila_ruido" in passos:
        resumos["fila_ruido"] = passo_fila_ruido(conn, lote)
    if "atividade" in passos:
        resumos["atividade"] = passo_atividade(conn, lote, agora=agora)
    return resumos
