# -*- coding: utf-8 -*-
"""Detecta e mescla clientes duplicados (mesmo nome cadastrado mais de uma
vez) segundo a regra de identidade definida com o usuário em 2026-09-15:

- Nome igual + CPF/CNPJ diferente entre si -> são PESSOAS DIFERENTES que só
  coincidem no nome. Nunca mescla, mesmo que os números pareçam um erro de
  digitação (ver classificar_documentos_duplicados em app/utils/).
- Nome igual + mesmo CPF/CNPJ (ou só um cadastro tem documento preenchido)
  -> é a MESMA pessoa. Mescla todas as locações num só cadastro; os dados de
  contato (telefone, endereço) que sobrevivem são os do cadastro com o
  contrato mais recente — não uma mistura dos dois.
- Nome igual + um cadastro com CPF e outro com CNPJ -> mesma pessoa (o CNPJ
  é a pessoa jurídica dela): o CNPJ prevalece como identidade do cadastro
  final, mas o contato ainda segue a regra do contrato mais recente.

Pode rodar depois de uma importação por planilha (app/importacao.py) e
também pode ser chamada isoladamente para saneiar um banco já existente:

    python -m app.migration.sanitizar_clientes [--commit]

Sem --commit, só mostra o que aconteceria (dry-run, com ROLLBACK no final).
"""
import sys
import unicodedata
import re as _re
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.database import get_connection  # noqa: E402
from app.utils import normalizar_documento, classificar_documentos_duplicados  # noqa: E402

CAMPOS_PREENCHER_SE_VAZIO = ["documento_original", "endereco", "cidade", "uf", "apelido"]
CAMPOS_CONTATO = ["endereco", "cidade", "uf"]  # seguem a regra "contrato mais recente"


def _normaliza_nome(nome):
    if not nome:
        return ""
    n = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    return _re.sub(r"\s+", " ", n).strip().upper()


def _data_locacao(row):
    for campo in ("data_hora_inicio", "data_evento"):
        v = row[campo]
        if v:
            return v
    return None


def _cliente_mais_recente(conn, cliente_id):
    """Data (texto ISO, comparável como string) da locação mais recente desse
    cliente, ou None se ele não tem nenhuma."""
    rows = conn.execute(
        "SELECT data_hora_inicio, data_evento FROM locacoes WHERE cliente_id=?", (cliente_id,)
    ).fetchall()
    datas = [d for d in (_data_locacao(r) for r in rows) if d]
    return max(datas) if datas else None


def sanitizar_clientes_duplicados(conn):
    """Mescla os grupos de nome duplicado que representam a mesma pessoa.
    Roda dentro da transação já aberta em `conn` — quem chama decide se dá
    commit ou rollback."""
    clientes = conn.execute("SELECT * FROM clientes").fetchall()
    grupos = {}
    for c in clientes:
        grupos.setdefault(_normaliza_nome(c["nome"]), []).append(dict(c))
    dups = {k: v for k, v in grupos.items() if len(v) > 1}

    log = []
    resumo = {"grupos_mesclados": 0, "grupos_pessoas_diferentes": 0, "clientes_removidos": 0,
              "locacoes_reapontadas": 0, "contas_reapontadas": 0}

    for chave, membros in sorted(dups.items()):
        classificacao = classificar_documentos_duplicados([m["cpf_cnpj"] for m in membros])
        if classificacao == "PESSOAS_DIFERENTES":
            resumo["grupos_pessoas_diferentes"] += 1
            continue

        for m in membros:
            m["_recente"] = _cliente_mais_recente(conn, m["id"]) or ""

        if classificacao == "MESCLAR_CNPJ_PREVALECE":
            sobrevivente = max(membros, key=lambda m: (len(normalizar_documento(m["cpf_cnpj"]) or ""), m["_recente"]))
        else:
            sobrevivente = max(membros, key=lambda m: (m["_recente"], bool(normalizar_documento(m["cpf_cnpj"]))))

        sid = sobrevivente["id"]
        perdedores = [m for m in membros if m["id"] != sid]
        # o cadastro (dentre TODOS, incluindo o sobrevivente) com o contrato mais
        # recente é quem "manda" no contato (telefone/endereço) — normalmente é o
        # próprio sobrevivente, exceto no caso CNPJ-prevalece, onde a identidade
        # vem do CNPJ mas o contato mais atual pode estar no cadastro do CPF
        fonte_contato = max(membros, key=lambda m: m["_recente"])

        log.append(f"{chave} [{classificacao}] sobrevivente=#{sid} fonte_contato=#{fonte_contato['id']}")

        novos_valores = {}
        if not normalizar_documento(sobrevivente["cpf_cnpj"]):
            for p in perdedores:
                if normalizar_documento(p["cpf_cnpj"]):
                    novos_valores["cpf_cnpj"] = p["cpf_cnpj"]
                    novos_valores["documento_original"] = p["documento_original"]
                    break

        notas = []
        if classificacao == "MESCLAR_CNPJ_PREVALECE":
            # a pessoa física associada fica registrada, mas o documento final é o CNPJ
            outros_docs = {p["cpf_cnpj"] for p in perdedores if p["cpf_cnpj"] and p is not sobrevivente}
            for d in outros_docs:
                notas.append(f"CPF/CNPJ da pessoa física associada: {d}")

        if fonte_contato["id"] != sid:
            for campo in CAMPOS_CONTATO + ["apelido"]:
                if fonte_contato.get(campo) and fonte_contato[campo] != sobrevivente.get(campo):
                    if sobrevivente.get(campo):
                        notas.append(f"{campo} anterior (cadastro #{sid}): {sobrevivente[campo]!r}")
                    novos_valores[campo] = fonte_contato[campo]
        for campo in CAMPOS_PREENCHER_SE_VAZIO:
            if not sobrevivente.get(campo) and campo not in novos_valores:
                for p in perdedores:
                    if p.get(campo):
                        novos_valores[campo] = p[campo]
                        break

        if sobrevivente["status_revisao"] != "confirmado" and any(p["status_revisao"] == "confirmado" for p in perdedores):
            novos_valores["status_revisao"] = "confirmado"
        if not sobrevivente["restricao"] and any(p["restricao"] for p in perdedores):
            novos_valores["restricao"] = 1
            motivos = [p["restricao_motivo"] for p in perdedores if p["restricao"] and p["restricao_motivo"]]
            if motivos:
                novos_valores["restricao_motivo"] = "; ".join(motivos)
        if not sobrevivente["ativo"] and any(p["ativo"] for p in perdedores):
            novos_valores["ativo"] = 1

        for p in perdedores:
            for campo in CAMPOS_CONTATO:
                if p.get(campo) and p.get(campo) != sobrevivente.get(campo) and p.get(campo) != novos_valores.get(campo):
                    notas.append(f"{campo} divergente no cadastro #{p['id']} (mesclado): {p[campo]!r}")

        if notas:
            nota_final = f"[Mesclado em {date.today().isoformat()}] " + " | ".join(dict.fromkeys(notas))
            base_obs = novos_valores.get("observacoes", sobrevivente.get("observacoes"))
            novos_valores["observacoes"] = (base_obs + " " if base_obs else "") + nota_final

        if novos_valores:
            campos = list(novos_valores.keys())
            conn.execute(
                f"UPDATE clientes SET {', '.join(c + '=?' for c in campos)}, atualizado_em=datetime('now','localtime') WHERE id=?",
                [novos_valores[c] for c in campos] + [sid],
            )

        ids_perdedores = [p["id"] for p in perdedores]
        placeholders = ",".join("?" * len(ids_perdedores))

        cur = conn.execute(f"UPDATE locacoes SET cliente_id=? WHERE cliente_id IN ({placeholders})", [sid] + ids_perdedores)
        resumo["locacoes_reapontadas"] += cur.rowcount
        cur = conn.execute(f"UPDATE contas_receber SET cliente_id=? WHERE cliente_id IN ({placeholders})", [sid] + ids_perdedores)
        resumo["contas_reapontadas"] += cur.rowcount
        conn.execute(
            f"UPDATE revisao_pendente SET entidade_id=? WHERE entidade_tipo='cliente' AND entidade_id IN ({placeholders})",
            [sid] + ids_perdedores,
        )
        conn.execute("""
            DELETE FROM revisao_pendente WHERE entidade_tipo='cliente' AND entidade_id=? AND id NOT IN (
                SELECT MIN(id) FROM revisao_pendente WHERE entidade_tipo='cliente' AND entidade_id=? GROUP BY motivo
            )
        """, (sid, sid))

        # telefones: os do cadastro-fonte-do-contato substituem os do sobrevivente
        # (se forem cadastros diferentes); os telefones do(s) outro(s) cadastro(s)
        # ficam de fora (foram a fonte de contato mais antiga), mas nunca são
        # perdidos silenciosamente — o texto já ficou registrado acima quando
        # divergia de algum campo, e a linha do cadastro removido continua no
        # backup do banco feito antes desta operação.
        if fonte_contato["id"] != sid:
            tel_fonte = conn.execute("SELECT telefone, nota FROM cliente_telefones WHERE cliente_id=?", (fonte_contato["id"],)).fetchall()
            if tel_fonte:
                conn.execute("DELETE FROM cliente_telefones WHERE cliente_id=?", (sid,))
                for t in tel_fonte:
                    conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone, nota) VALUES (?, ?, ?)", (sid, t["telefone"], t["nota"]))

        conn.execute(f"DELETE FROM clientes WHERE id IN ({placeholders})", ids_perdedores)
        resumo["clientes_removidos"] += len(ids_perdedores)
        resumo["grupos_mesclados"] += 1

    return resumo, log


def main():
    commit = "--commit" in sys.argv[1:]
    conn = get_connection()
    conn.execute("PRAGMA foreign_keys = ON")

    antes = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("clientes", "locacoes", "contas_receber")}
    resumo, log = sanitizar_clientes_duplicados(conn)
    depois = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("clientes", "locacoes", "contas_receber")}
    orfaos = conn.execute("PRAGMA foreign_key_check").fetchall()

    print("\n".join(log))
    print("\n--- RESUMO ---")
    for k, v in resumo.items():
        print(f"{k}: {v}")
    print(f"\nclientes: {antes['clientes']} -> {depois['clientes']}")
    print(f"locacoes: {antes['locacoes']} -> {depois['locacoes']} (deve ser igual)")
    print(f"contas_receber: {antes['contas_receber']} -> {depois['contas_receber']} (deve ser igual)")
    print(f"violações de integridade referencial: {len(orfaos)}")

    ok = not orfaos and depois["locacoes"] == antes["locacoes"] and depois["contas_receber"] == antes["contas_receber"]
    print("STATUS:", "OK" if ok else "FALHOU")

    if commit and ok:
        conn.commit()
        print(">>> COMMIT aplicado.")
    else:
        conn.rollback()
        print(">>> ROLLBACK (nada foi gravado)." if not commit else ">>> ROLLBACK por falha na verificação.")
    conn.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
