from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse

from app.database import get_connection
from app.edicao_simultanea import alterado_por_outra_pessoa, recusa_de_edicao_simultanea, versao_do_registro
from app.utils import anotar_na_atividade, o_que_mudou, base_ctx, redirect_msg, resolver_ordenacao, validar_documento, validar_email, fornecedor_com_mesmo_documento
from app.validacao import LIMITE_ENDERECO, LIMITE_NOME, LIMITE_OBSERVACOES, aviso_de_documento, validar_nome, validar_tamanho, validar_telefone

router = APIRouter(prefix="/fornecedores")


def _validar_cadastro(razao_social, nome_fantasia, endereco, observacoes, categoria=""):
    """Razão social obrigatória (não vale só espaços) e tamanho dos textos livres. Retorna a mensagem de erro, ou None."""
    return (validar_nome(razao_social, "Informe a razão social do fornecedor.", "A razão social")
            or validar_tamanho(nome_fantasia, "O nome fantasia", LIMITE_NOME)
            or validar_tamanho(categoria, "A categoria", LIMITE_NOME)
            or validar_tamanho(endereco, "O endereço", LIMITE_ENDERECO)
            or validar_tamanho(observacoes, "O campo observações", LIMITE_OBSERVACOES))

_CAMPOS_DO_FORNECEDOR = {"razao_social": "razão social", "nome_fantasia": "nome fantasia", "cnpj_cpf": "CPF/CNPJ", "telefone": "telefone", "email": "e-mail", "endereco": "endereço",
                         "categoria": "categoria", "observacoes": "observações"}

COLUNAS_ORDENAVEIS = {
    "razao_social": "razao_social",
    "cnpj": "cnpj_cpf",
    "telefone": "telefone",
    "categoria": "categoria",
}


@router.get("", response_class=HTMLResponse)
def listar(request: Request, q: str = ""):
    from app.main import templates
    conn = get_connection()
    order_by, ordenar, direcao = resolver_ordenacao(request, COLUNAS_ORDENAVEIS, padrao="razao_social", direcao_padrao="asc")
    if q:
        rows = conn.execute(
            f"SELECT * FROM fornecedores WHERE ativo=1 AND (razao_social LIKE ? OR nome_fantasia LIKE ?) ORDER BY {order_by} NULLS LAST",
            (f"%{q}%", f"%{q}%"),
        ).fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM fornecedores WHERE ativo=1 ORDER BY {order_by} NULLS LAST").fetchall()
    conn.close()
    ctx = base_ctx(request, "fornecedores")
    ctx.update({"rows": rows, "q": q, "ordenar": ordenar, "direcao": direcao})
    return templates.TemplateResponse(request, "fornecedores_lista.html", ctx)


@router.get("/novo", response_class=HTMLResponse)
def novo_form(request: Request):
    from app.main import templates
    ctx = base_ctx(request, "fornecedores")
    ctx["fornecedor"] = None
    return templates.TemplateResponse(request, "fornecedores_form.html", ctx)


@router.post("/novo")
def novo_salvar(
    razao_social: str = Form(""), nome_fantasia: str = Form(""), cnpj_cpf: str = Form(""),
    telefone: str = Form(""), email: str = Form(""), endereco: str = Form(""),
    categoria: str = Form(""), observacoes: str = Form(""), request: Request = None,
):
    erro = (_validar_cadastro(razao_social, nome_fantasia, endereco, observacoes, categoria) or validar_documento(cnpj_cpf)
            or validar_telefone(telefone) or validar_email(email))
    if erro:
        return redirect_msg("/fornecedores/novo", erro, "danger")
    conn = get_connection()
    duplicado = fornecedor_com_mesmo_documento(conn, cnpj_cpf)
    novo = conn.execute(
        """INSERT INTO fornecedores (razao_social, nome_fantasia, cnpj_cpf, telefone, email, endereco, categoria, observacoes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (razao_social.strip(), nome_fantasia.strip() or None, cnpj_cpf.strip() or None, telefone.strip() or None,
         email.strip() or None, endereco.strip() or None, categoria.strip() or None, observacoes.strip() or None),
    ).lastrowid
    conn.commit()
    conn.close()
    anotar_na_atividade(request, "Fornecedor cadastrado por %s: %s (id %s).", razao_social.strip(), novo)
    aviso_do_documento = aviso_de_documento(cnpj_cpf)
    if duplicado or aviso_do_documento:
        texto = ("Fornecedor cadastrado." if not duplicado else
                 f'Fornecedor cadastrado. Atenção: já existe um fornecedor ativo com o mesmo CPF/CNPJ — "{duplicado}". '
                 "Confira se não é a mesma empresa.")
        return redirect_msg("/fornecedores", f"{texto} {aviso_do_documento}" if aviso_do_documento else texto, "warning")
    return redirect_msg("/fornecedores", "Fornecedor cadastrado.")


@router.get("/{fid}/editar", response_class=HTMLResponse)
def editar_form(request: Request, fid: int):
    from app.main import templates
    conn = get_connection()
    versao = versao_do_registro(conn, "fornecedores", fid)
    fornecedor = conn.execute("SELECT * FROM fornecedores WHERE id=?", (fid,)).fetchone()
    conn.close()
    if not fornecedor:  # sem isto a tela abria como "Novo fornecedor", e quem salvava criava um cadastro sem querer
        return redirect_msg("/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.", "danger")
    ctx = base_ctx(request, "fornecedores")
    ctx["fornecedor"] = fornecedor
    ctx["versao"] = versao
    return templates.TemplateResponse(request, "fornecedores_form.html", ctx)


@router.post("/{fid}/editar")
def editar_salvar(
    fid: int, razao_social: str = Form(""), nome_fantasia: str = Form(""), cnpj_cpf: str = Form(""),
    telefone: str = Form(""), email: str = Form(""), endereco: str = Form(""),
    categoria: str = Form(""), observacoes: str = Form(""), versao: str = Form(""), request: Request = None,
):
    erro = (_validar_cadastro(razao_social, nome_fantasia, endereco, observacoes, categoria) or validar_documento(cnpj_cpf)
            or validar_telefone(telefone) or validar_email(email))
    if erro:
        return redirect_msg(f"/fornecedores/{fid}/editar", erro, "danger")
    conn = get_connection()
    antes = conn.execute("SELECT * FROM fornecedores WHERE id=?", (fid,)).fetchone()
    if not antes:
        conn.close()
        return redirect_msg("/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.", "danger")
    if alterado_por_outra_pessoa(conn, "fornecedores", fid, versao):
        return recusa_de_edicao_simultanea(conn, f"/fornecedores/{fid}/editar", "Este fornecedor")
    duplicado = fornecedor_com_mesmo_documento(conn, cnpj_cpf, excluir_id=fid)
    conn.execute(
        """UPDATE fornecedores SET razao_social=?, nome_fantasia=?, cnpj_cpf=?, telefone=?, email=?,
                                    endereco=?, categoria=?, observacoes=? WHERE id=?""",
        (razao_social.strip(), nome_fantasia.strip() or None, cnpj_cpf.strip() or None, telefone.strip() or None,
         email.strip() or None, endereco.strip() or None, categoria.strip() or None, observacoes.strip() or None, fid),
    )
    mudou = o_que_mudou(antes, conn.execute("SELECT * FROM fornecedores WHERE id=?", (fid,)).fetchone(), _CAMPOS_DO_FORNECEDOR)
    conn.commit()
    conn.close()
    if mudou:
        anotar_na_atividade(request, "Fornecedor alterado por %s: %s (id %s); mudou: %s.", razao_social.strip(), fid, mudou)
    aviso_do_documento = aviso_de_documento(cnpj_cpf)
    if duplicado or aviso_do_documento:
        texto = ("Fornecedor atualizado." if not duplicado else
                 f'Fornecedor atualizado. Atenção: já existe outro fornecedor ativo com o mesmo CPF/CNPJ — "{duplicado}". '
                 "Confira se não é a mesma empresa.")
        return redirect_msg("/fornecedores", f"{texto} {aviso_do_documento}" if aviso_do_documento else texto, "warning")
    return redirect_msg("/fornecedores", "Fornecedor atualizado.")


@router.post("/{fid}/inativar")
def inativar(fid: int, request: Request = None):
    conn = get_connection()
    fornecedor = conn.execute("SELECT razao_social, ativo FROM fornecedores WHERE id=?", (fid,)).fetchone()
    if not fornecedor:
        conn.close()
        return redirect_msg("/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.", "danger")
    conn.execute("UPDATE fornecedores SET ativo=0 WHERE id=?", (fid,))
    conn.commit()
    conn.close()
    if fornecedor["ativo"]:
        anotar_na_atividade(request, "Fornecedor inativado por %s: %s (id %s).", fornecedor["razao_social"], fid)
    return redirect_msg("/fornecedores", "Fornecedor inativado.")
