"""Unir cadastros de clientes repetidos, a partir da Fila de revisão (melhoria 7 da análise de 12/11/2026).

Três passos: a tela de conferência (o que fica, o que é unido a ele e o que muda), a união (só com a confirmação e só se nada mudou desde a conferência) e o desfazer. As regras e a gravação
moram em app/utils/uniao_de_clientes.py; aqui só ficam as telas, a conferência de que a situação não mudou e as mensagens.
"""
import re
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request, Depends

from app.confirmacao import exigir_confirmacao
from app.database import get_connection
from app.routers.pendencias import _atividade, _texto, _usuario
from app.utils import base_ctx, desfazer_uniao, plural, previa_da_uniao, redirect_msg, unir_clientes

router = APIRouter(prefix="/pendencias")

LIMITE_DE_CADASTROS_UNIDOS = 4        # a mesma conta da tela de comparação da Fila: o que fica e até três unidos a ele


def _voltar_valido(valor):
    """O endereço para onde a pessoa volta depois: só um endereço da própria Fila (começa com /pendencias) ou a ficha de um cliente (/clientes/123), sem quebra de linha; qualquer outra
    coisa vira a Fila."""
    valor = _texto(valor).strip()
    if re.fullmatch(r"/clientes/[0-9]{1,9}", valor):
        return valor
    return valor if valor.startswith("/pendencias") and "\n" not in valor and "\r" not in valor and len(valor) <= 500 else "/pendencias"


def _assinatura(previa):
    """Um texto que resume a situação dos dois cadastros no momento da conferência (o que vai ser movido e quando cada um foi alterado pela última vez): se mudou até o clique em Unir,
    alguém mexeu nos cadastros e a união pede nova conferência."""
    return ":".join(str(x) for x in (previa["removido"]["id"], previa["contratos"], previa["contas"], previa["telefones"], previa["removido"]["atualizado_em"], previa["mantido"]["atualizado_em"]))


@router.get("/unir")
def conferir(request: Request, manter: int = 0, unir: list[int] = Query(default=[]), voltar: str = ""):
    """A tela de conferência: o cadastro que FICA, os cadastros que seriam unidos a ele (cada um com o que é movido e o que muda) e a confirmação. Cadastro que não pode ser unido (documento
    diferente, já unido a outro) aparece com o motivo e sem caixa de marcar."""
    from app.main import templates
    voltar = _voltar_valido(voltar)
    unir = list(dict.fromkeys(i for i in unir if i != manter))[:LIMITE_DE_CADASTROS_UNIDOS - 1]
    if not manter or not unir:
        return redirect_msg(voltar, "Escolha o cadastro que fica e pelo menos um outro cadastro para unir a ele.", "danger")
    conn = get_connection()
    previas = [previa_da_uniao(conn, manter, i) for i in unir]
    conn.close()
    mantido = next((p["mantido"] for p in previas if p.get("mantido")), None)
    if not mantido:
        return redirect_msg(voltar, "O cadastro que fica não existe mais. Volte à Fila e abra de novo.", "danger")
    for p in previas:
        p["assinatura"] = _assinatura(p) if not p["erro"] else ""
    ctx = base_ctx(request, "pendencias")
    ctx.update({"mantido": mantido, "previas": previas, "pode_unir": any(not p["erro"] for p in previas), "voltar": voltar})
    return templates.TemplateResponse(request, "pendencias_unir.html", ctx)


@router.post("/unir")
def unir(request: Request, manter: int = Form(0), unir: list[int] = Form(default=[]), conferido: list[str] = Form(default=[]), confirmar: str = Form(""), voltar: str = Form(""),
         documento_certo: list[str] = Form(default=[])):
    """Une os cadastros `unir` ao cadastro `manter`. Exige a confirmação e que a situação seja a que a pessoa conferiu (a `conferido` de cada cadastro); se algo mudou, ou se uma das uniões
    é recusada, NADA é unido (tudo ou nada). Quando os documentos dos dois cadastros são parecidos e diferentes, `documento_certo` traz a escolha da pessoa ("ID:mantido" ou "ID:removido", uma
    por cadastro unido). Fica na Atividade, com quem uniu, quem entrou em quem e quantos contratos, contas e telefones foram."""
    voltar = _voltar_valido(voltar)
    unir = list(dict.fromkeys(i for i in unir if i != manter))[:LIMITE_DE_CADASTROS_UNIDOS - 1]
    endereco_da_conferencia = "/pendencias/unir?" + urlencode([("manter", manter)] + [("unir", i) for i in unir] + [("voltar", voltar)])
    if not manter or not unir:
        return redirect_msg(voltar, "Escolha o cadastro que fica e pelo menos um outro cadastro para unir a ele. Nada foi unido.", "danger")
    if not _texto(confirmar).strip():
        return redirect_msg(endereco_da_conferencia, "Marque a confirmação de que você conferiu os cadastros antes de unir. Nada foi unido.", "danger")
    conn = get_connection()
    resultados = []
    escolhas = {int(parte[0]): parte[1] for parte in (e.split(":", 1) for e in documento_certo if ":" in e and e.split(":", 1)[0].isdigit())}          # {id do cadastro unido: "mantido" ou "removido"}
    for i in unir:                      # primeiro se confere a situação de TODOS (se uma união mudasse o cadastro que fica antes da conferência do próximo, o próximo seria recusado à toa)
        previa = previa_da_uniao(conn, manter, i)
        if previa["erro"]:
            conn.close()
            return redirect_msg(endereco_da_conferencia, previa["erro"], "danger")
        if _assinatura(previa) not in conferido:
            conn.close()
            return redirect_msg(endereco_da_conferencia, "Os cadastros mudaram desde que você abriu esta tela (alguém os editou ou mexeu nos contratos). Confira de novo. Nada foi unido.", "danger")
    for i in unir:
        resultado, erro = unir_clientes(conn, manter, i, _usuario(request), escolhas.get(i))
        if erro:
            conn.rollback()
            conn.close()
            return redirect_msg(endereco_da_conferencia, erro, "danger")
        resultados.append((i, resultado))
    conn.commit()
    conn.close()
    for i, r in resultados:
        _atividade(request, "Cadastros de clientes unidos por %s: “%s” (#%s) unido a “%s” (#%s): %s, %s a receber, %s.", r["removido"], i, r["mantido"], manter,
                   plural(r["contratos"], "contrato", "contratos"), plural(r["contas"], "conta", "contas"), plural(r["telefones"], "telefone", "telefones"))
    contratos, contas, telefones = (sum(r[k] for _i, r in resultados) for k in ("contratos", "contas", "telefones"))
    nome_que_fica = resultados[0][1]["mantido"]
    quem = f"“{resultados[0][1]['removido']}” (cadastro {resultados[0][0]}) foi unido" if len(resultados) == 1 else f"{len(resultados)} cadastros foram unidos"
    return redirect_msg(voltar, f"{quem} a “{nome_que_fica}” (cadastro {manter}): {plural(contratos, 'contrato passou', 'contratos passaram')} para ele ({plural(contas, 'conta a receber', 'contas a receber')}, "
                                f"{plural(telefones, 'telefone novo', 'telefones novos')}). O cadastro unido ficou inativo. Para desfazer, abra a aba Resolvidos da Fila (ou a ficha do cadastro unido).")


@router.post("/unir/{uniao_id}/desfazer", dependencies=[Depends(exigir_confirmacao)])
def desfazer(uniao_id: int, voltar: str = Form(""), request: Request = None):
    """Desfaz uma união: o que foi movido volta para o cadastro que tinha saído, e ele volta a ficar ativo."""
    voltar = _voltar_valido(voltar)
    conn = get_connection()
    resultado, erro = desfazer_uniao(conn, uniao_id, _usuario(request))
    if erro:
        conn.rollback()
        conn.close()
        return redirect_msg(voltar, erro, "danger")
    conn.commit()
    conn.close()
    restritos = " e ".join(f"“{nome}”" for nome in resultado["com_restricao"])
    restricao = f" Com restrição (não alugar novamente): {restritos}." if restritos else ""
    _atividade(request, "União de cadastros de clientes desfeita por %s: “%s” voltou a ser um cadastro à parte de “%s” (%s, %s e %s voltaram).%s", resultado["removido"], resultado["mantido"],
               plural(resultado["contratos"], "contrato", "contratos"), plural(resultado["contas"], "conta", "contas"), plural(resultado["telefones"], "telefone", "telefones"), restricao)
    return redirect_msg(voltar, f"União desfeita: “{resultado['removido']}” voltou a ser um cadastro à parte ({plural(resultado['contratos'], 'contrato voltou', 'contratos voltaram')} para ele).{restricao}")
