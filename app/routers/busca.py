import re

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.database import get_connection
from app.utils import SEM_NUMERO, TIPOS_RELATORIO, numero_do_contrato_sql

router = APIRouter()

# Uma busca que só tem números e sinais de telefone ou documento (dígitos, espaço, parênteses, ponto, traço, barra, +) e pelo menos 3 dígitos procura também no telefone e no
# CPF/CNPJ SEM a pontuação (MEL-02 da revisão geral de 10/11/2026). Com qualquer letra ("R008-2", "BET-01") nunca procura aí: traria clientes à toa.
SO_NUMEROS_E_SINAIS = re.compile(r"[\d\s().\-/+]+")
MINIMO_DE_DIGITOS = 3


def _sem_pontuacao(coluna):
    """A coluna como SQL, sem os sinais de documento e de telefone (. - / ( ) espaço +): 11.222.333/0001-81 vira 11222333000181 e (19) 99628-1234 vira 19996281234."""
    for sinal in (".", "-", "/", "(", ")", " ", "+"):
        coluna = f"REPLACE({coluna}, '{sinal}', '')"
    return coluna


def _clientes(conn, q, like):
    """Clientes ativos pelo nome, apelido e CPF/CNPJ; se a busca é só de números e sinais (telefone ou documento), também pelo telefone e pelo CPF/CNPJ sem pontos."""
    digitos = re.sub(r"\D", "", q)
    por_numero = bool(SO_NUMEROS_E_SINAIS.fullmatch(q)) and len(digitos) >= MINIMO_DE_DIGITOS
    telefone_digitos = _sem_pontuacao("t.telefone")
    sql_clientes = ("SELECT c.id, c.nome, c.apelido, c.cpf_cnpj, NULL AS telefone_achado FROM clientes c "
                    "WHERE c.ativo=1 AND (c.nome LIKE ? OR c.apelido LIKE ? OR c.cpf_cnpj LIKE ?) ORDER BY c.nome LIMIT 5")
    parametros = (like, like, like)
    if por_numero:
        achado = f"%{digitos}%"
        sql_clientes = (
            f"SELECT c.id, c.nome, c.apelido, c.cpf_cnpj, "
            f"(SELECT t.telefone FROM cliente_telefones t WHERE t.cliente_id = c.id AND {telefone_digitos} LIKE ? ORDER BY t.id LIMIT 1) AS telefone_achado "
            f"FROM clientes c WHERE c.ativo=1 AND (c.nome LIKE ? OR c.apelido LIKE ? OR c.cpf_cnpj LIKE ? OR {_sem_pontuacao('c.cpf_cnpj')} LIKE ? "
            f"OR EXISTS (SELECT 1 FROM cliente_telefones t WHERE t.cliente_id = c.id AND {telefone_digitos} LIKE ?)) ORDER BY c.nome LIMIT 5")
        parametros = (achado, like, like, like, achado, achado)
    resultados = []
    for r in conn.execute(sql_clientes, parametros).fetchall():
        subtitulo = r["cpf_cnpj"] or r["apelido"] or ""
        if r["telefone_achado"]:                  # achou pelo telefone: mostra qual, para a pessoa ver que é o cliente certo
            subtitulo = f"{subtitulo} · tel. {r['telefone_achado']}" if subtitulo else f"tel. {r['telefone_achado']}"
        resultados.append({
            "tipo": "Cliente",
            "titulo": r["nome"],
            "subtitulo": subtitulo,
            "url": f"/clientes/{r['id']}",
        })
    return resultados


def _contratos(conn, like):
    return [{
        "tipo": "Contrato",
        "titulo": r["numero"],
        "subtitulo": r["cliente_nome"] or "",
        "url": f"/locacoes/{r['id']}",
    } for r in conn.execute(
        f"""SELECT l.id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS numero,
                  c.nome AS cliente_nome
           FROM locacoes l LEFT JOIN clientes c ON c.id = l.cliente_id
           WHERE l.numero_contrato LIKE ? OR l.numero_original LIKE ? OR l.numero_sistema LIKE ?
              OR c.nome LIKE ?
           ORDER BY l.id DESC LIMIT 5""",
        (like, like, like, like),
    ).fetchall()]


def _relatorios(conn, like):
    """Relatórios do contrato pelo número do relatório (os mais novos primeiro); leva à ficha do relatório e diz o tipo, o contrato e o cliente."""
    return [{
        "tipo": "Relatório",
        "titulo": r["numero"],
        "subtitulo": " · ".join(p for p in (TIPOS_RELATORIO.get(r["tipo"], r["tipo"]), f"contrato {r['contrato']}", r["cliente_nome"]) if p),
        "url": f"/locacoes/{r['locacao_id']}/relatorio/{r['id']}",
    } for r in conn.execute(
        f"""SELECT r.id, r.numero, r.tipo, r.locacao_id, {numero_do_contrato_sql("l", SEM_NUMERO)} AS contrato, c.nome AS cliente_nome
           FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id LEFT JOIN clientes c ON c.id = l.cliente_id
           WHERE r.numero LIKE ? ORDER BY r.id DESC LIMIT 5""",
        (like,),
    ).fetchall()]


def _equipamentos(conn, like):
    return [{
        "tipo": "Equipamento",
        "titulo": r["nome"],
        "subtitulo": r["categoria"] or "",
        "url": f"/equipamentos/{r['id']}/editar",
    } for r in conn.execute(
        "SELECT id, nome, categoria FROM equipamentos WHERE nome LIKE ? OR categoria LIKE ? ORDER BY nome LIMIT 5",
        (like, like),
    ).fetchall()]


def _maquinas(conn, like):
    """As unidades (máquinas) pelo número de patrimônio; leva à ficha da unidade."""
    return [{
        "tipo": "Máquina",
        "titulo": f"{r['patrimonio']} — {r['equipamento_nome']}",
        "subtitulo": "ficha da máquina" + ("" if r["ativo"] else " (inativa)"),
        "url": f"/equipamentos/{r['equipamento_id']}/unidades/{r['id']}",
    } for r in conn.execute(
        """SELECT u.id, u.equipamento_id, u.patrimonio, u.ativo, e.nome AS equipamento_nome
           FROM equipamento_unidades u JOIN equipamentos e ON e.id = u.equipamento_id
           WHERE u.patrimonio LIKE ? ORDER BY u.patrimonio LIMIT 5""",
        (like,),
    ).fetchall()]


def _ordens_de_servico(conn, like):
    return [{
        "tipo": "Manutenção",
        "titulo": f"{r['numero']} — {r['equipamento_nome']}",
        "subtitulo": (f"patrimônio {r['patrimonio']} · " if r["patrimonio"] else "") + (r["problema"] or ""),
        "url": f"/manutencao/os/{r['id']}",
    } for r in conn.execute(
        """SELECT o.id, o.numero, o.problema, o.patrimonio, e.nome AS equipamento_nome
           FROM manutencao_os o JOIN equipamentos e ON e.id = o.equipamento_id
           WHERE o.numero LIKE ? OR o.problema LIKE ? OR o.patrimonio LIKE ? OR e.nome LIKE ?
           ORDER BY o.id DESC LIMIT 5""",
        (like, like, like, like),
    ).fetchall()]


def _fornecedores(conn, like):
    return [{
        "tipo": "Fornecedor",
        "titulo": r["nome_fantasia"] or r["razao_social"],
        "subtitulo": r["cnpj_cpf"] or "",
        "url": f"/fornecedores/{r['id']}/editar",
    } for r in conn.execute(
        "SELECT id, razao_social, nome_fantasia, cnpj_cpf FROM fornecedores "
        "WHERE razao_social LIKE ? OR nome_fantasia LIKE ? OR cnpj_cpf LIKE ? ORDER BY razao_social LIMIT 5",
        (like, like, like),
    ).fetchall()]


def _planos(conn, like):
    return [{
        "tipo": "Plano de manutenção",
        "titulo": r["nome"],
        "subtitulo": r["equipamento_nome"] or "",
        "url": f"/manutencao/planos/{r['id']}/editar",
    } for r in conn.execute(
        """SELECT p.id, p.nome, e.nome AS equipamento_nome
           FROM manutencao_planos p JOIN equipamentos e ON e.id = p.equipamento_id
           WHERE p.nome LIKE ? OR e.nome LIKE ? ORDER BY p.nome LIMIT 5""",
        (like, like),
    ).fetchall()]


@router.get("/busca-global.json")
def busca_global(q: str = ""):
    """Busca única no topo da barra lateral — procura ao mesmo tempo em clientes,
    locações (contratos), relatórios, equipamentos, máquinas (patrimônio), ordens de
    manutenção, fornecedores e planos de manutenção preventiva, pra achar algo sem
    precisar saber antes em qual módulo está. Cliente também por telefone e por
    CPF/CNPJ sem pontos (só quando a busca tem só números e sinais, com 3 dígitos ou mais).
    Poucos resultados por tipo (5 cada) e sem paginação: é um atalho de navegação, não um
    relatório. A ordem dos tipos é a da lista (Enter abre o primeiro resultado)."""
    q = q.strip()
    if len(q) < 2:
        return JSONResponse([])
    conn = get_connection()
    try:
        like = f"%{q}%"
        resultados = (_clientes(conn, q, like) + _contratos(conn, like) + _relatorios(conn, like) + _equipamentos(conn, like) + _maquinas(conn, like)
                      + _ordens_de_servico(conn, like) + _fornecedores(conn, like) + _planos(conn, like))
    finally:
        conn.close()
    return JSONResponse(resultados)
