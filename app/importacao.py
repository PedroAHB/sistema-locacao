"""Importação de dados de uma planilha Excel: catálogo de equipamentos, clientes e locações antigas.

Serve para quem começa a usar o sistema e já tem os dados numa planilha. O caminho é sempre o mesmo, pela tela Configurações → Importar planilha:
1. baixar a planilha modelo (`gerar_modelo`): uma aba de instruções e três abas para preencher (Catálogo, Clientes, Locações), cada uma com a primeira linha de títulos;
2. enviar a planilha preenchida: o sistema CONFERE tudo sem gravar nada (`conferir`) e mostra o que vai entrar, o que já existia e cada problema com a aba e a linha;
3. confirmar: um backup é feito e só então a importação grava (`importar`), numa transação só (ou entra tudo, ou nada).

Regras (as mesmas que valem para quem digita nas telas):
- nada é descartado em silêncio: linha que não pode entrar (sem nome, sem número de contrato, preço inválido) aparece como problema GRAVE e fica de fora;
  o que pode entrar com ressalva (equipamento que não está no catálogo, cliente não encontrado, data ilegível) entra e vai para a Fila de revisão;
- o que já existe não é duplicado: equipamento com o mesmo nome, cliente com o mesmo CPF/CNPJ (ou, quando a linha não traz documento, com o mesmo nome) e contrato com o
  mesmo número já importado ficam como estão;
- as locações entram como HISTÓRICO (contratos encerrados, sem valores), como os de qualquer planilha antiga: a cobrança, o estoque e as contas do sistema valem para os
  contratos feitos no sistema a partir de agora;
- textos respeitam os mesmos limites das telas (README 9.1).
"""
import ctypes
import io
import os
import pickle
import re
import struct
import subprocess
import sys
import threading
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from app.database import BASE_DIR
from app.utils.cadastros import (
    categoria_na_grafia_cadastrada, formatar_cep, normalizar_documento, salvar_telefone, validar_cep, validar_documento,
)
from app.utils.contratos import PENDENCIA_CLIENTE, detalhe_da_pendencia_da_locacao, validar_data_do_contrato_antigo
from app.utils.guia_da_revisao import MOTIVO_CONTRATO_COM_PENDENCIA, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_SEM_ITENS
from app.validacao import (
    LIMITE_CODIGO, LIMITE_CONTATO, LIMITE_ENDERECO, LIMITE_NOME, LIMITE_OBSERVACOES, LIMITE_TELEFONE, TETO_VALOR, validar_tamanho, validar_telefone, validar_uf,
)

LIMITE_DE_LINHAS = 100_000              # por aba: uma planilha maior que isso quase sempre tem linhas vazias formatadas até o fim
LIMITE_DO_ARQUIVO_BYTES = 20 * 1024 * 1024
LIMITE_DE_LETRAS_POR_CELULA = 32_767     # o limite do próprio Excel
LIMITE_DE_LETRAS = 200_000_000           # na planilha toda (100 mil linhas cheias nas três abas dão uns 90 milhões)
LIMITE_DE_SEGUNDOS = 180                 # para ler a planilha: a maior que cabe nos limites acima leva uns 30 segundos
LIMITE_DE_MEMORIA_BYTES = 1024 ** 3

# cada aba: (chave interna, título da coluna na planilha, obrigatório, explicação que vai na aba de instruções)
COLUNAS = {
    "catalogo": [
        ("nome", "Nome", True, "Nome do equipamento, como vai aparecer nos contratos. Ex.: Gerador 3000 W"),
        ("categoria", "Categoria", True, "Grupo do equipamento. Ex.: Energia, Ferramentas, Cavaletes"),
        ("tipo", "Tipo", False, "Locação ou Venda (em branco: Locação)"),
        ("cobranca", "Cobrança", False, "Por período (preço fechado por dia, semana, quinzena ou mês) ou Por peça e dia (em branco: Por período)"),
        ("unidade", "Unidade", False, "Como se conta: unidade, peça, metro... (em branco: unidade)"),
        ("diaria", "Diária", False, "Preço da diária (obrigatório na locação; 0 nos quatro preços = cortesia)"),
        ("semana", "Semana", False, "Preço da semana (obrigatório na locação)"),
        ("quinzena", "Quinzena", False, "Preço da quinzena (obrigatório na locação)"),
        ("mes", "Mês", False, "Preço do mês (obrigatório na locação)"),
        ("preco_venda", "Preço de venda", False, "Obrigatório quando o Tipo é Venda"),
        ("quantidade_total", "Quantidade total", False, "Quantas peças a empresa tem (liga o controle de estoque)"),
        ("valor_aquisicao", "Valor de compra", False, "Quanto custou cada peça (opcional)"),
        ("observacoes", "Observações", False, "Texto livre"),
    ],
    "clientes": [
        ("nome", "Nome", True, "Nome ou razão social"),
        ("tipo", "Tipo", False, "PF (pessoa física) ou PJ (pessoa jurídica); em branco, o sistema deduz pelo número de dígitos do documento"),
        ("documento", "CPF/CNPJ", False, "Com ou sem pontuação"),
        ("apelido", "Apelido", False, "Apelido ou nome fantasia"),
        ("telefone", "Telefone", False, "Com DDD. Uma anotação entre parênteses é aceita: (11) 99999-0000 (esposa)"),
        ("telefone2", "Telefone 2", False, "Outro telefone, se houver"),
        ("endereco", "Endereço", False, "Rua, número, bairro"),
        ("cidade", "Cidade", False, ""),
        ("uf", "UF", False, "Sigla do estado: SP, MG, RJ..."),
        ("cep", "CEP", False, "8 números, com ou sem hífen"),
        ("inscricao", "Inscrição/Identidade", False, "Inscrição estadual (empresa) ou RG (pessoa física)"),
        ("observacoes", "Observações", False, "Texto livre"),
        ("restricao", "Restrição", False, "Sim para cliente que não deve mais alugar (em branco: Não)"),
        ("restricao_motivo", "Motivo da restrição", False, "Por que não alugar mais"),
    ],
    "locacoes": [
        ("contrato", "Contrato", True, "Número do contrato. Um contrato com vários equipamentos ocupa várias linhas com o MESMO número"),
        ("cliente", "Cliente", True, "CPF/CNPJ do cliente ou o nome exatamente como na aba Clientes"),
        ("data", "Data", True, "Data do contrato (dd/mm/aaaa)"),
        ("equipamento", "Equipamento", True, "Nome do equipamento como na aba Catálogo"),
        ("quantidade", "Quantidade", False, "Em branco: 1"),
        ("situacao", "Situação", False, "Pago, Pendente, Parcial, Não recebido, Cortesia, Não devolvido ou Não se aplica (em branco: Pendente)"),
        ("endereco_obra", "Endereço da obra", False, "Onde o equipamento foi usado"),
        ("observacoes", "Observações", False, "Texto livre"),
    ],
}
NOMES_DAS_ABAS = {"catalogo": "Catálogo", "clientes": "Clientes", "locacoes": "Locações"}
SITUACOES = {"pago": ("pago", False), "pendente": ("pendente", False), "": ("pendente", False), "parcial": ("parcial", False),
             "nao recebido": ("nao_recebido", False), "cortesia": ("cortesia", False), "nao devolvido": ("nao_recebido", True),
             "nao se aplica": ("nao_aplicavel", False)}


def chave_de_texto(texto):
    """Texto sem acento, em minúsculas e com um espaço só entre as palavras: "Catálogo " = "catalogo"."""
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii")
    return " ".join(texto.casefold().replace("*", " ").split())


def _texto(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return " ".join(str(valor).split())


@dataclass
class Problema:
    aba: str
    linha: int
    texto: str
    grave: bool             # True: a linha (ou o contrato) fica de fora; False: entra e, quando cabe, vai para a Fila de revisão


@dataclass
class Resultado:
    contagens: dict = field(default_factory=dict)
    problemas: list = field(default_factory=list)
    equipamentos: list = field(default_factory=list)        # os que vão ser criados
    clientes: list = field(default_factory=list)
    contratos: list = field(default_factory=list)

    @property
    def graves(self):
        return [p for p in self.problemas if p.grave]

    @property
    def avisos(self):
        return [p for p in self.problemas if not p.grave]

    def problema(self, aba, linha, texto, grave):
        self.problemas.append(Problema(NOMES_DAS_ABAS[aba], linha, texto, grave))


class PlanilhaInvalida(Exception):
    """O arquivo não é uma planilha que o sistema consegue ler (não é .xlsx, está danificado, não tem nenhuma das abas)."""


# ------------------------------------------------------------------------------------------------------------ a planilha modelo
def gerar_modelo():
    """A planilha modelo em bytes (.xlsx): a aba "Leia-me" com as instruções e as três abas para preencher, com os títulos na primeira linha."""
    wb = openpyxl.Workbook()
    leia = wb.active
    leia.title = "Leia-me"
    titulo = Font(bold=True, size=14)
    negrito = Font(bold=True)
    leia["A1"] = "Planilha para importar dados no Sistema de Locação"
    leia["A1"].font = titulo
    linhas = [
        "Preencha as abas Catálogo, Clientes e Locações (uma, duas ou as três). Não mude os títulos da primeira linha de cada aba.",
        "Depois, em Configurações → Importar planilha, envie o arquivo: o sistema confere tudo, mostra o que vai entrar e só grava depois que você confirmar.",
        "Colunas marcadas com * são obrigatórias. Linha sem o obrigatório fica de fora e aparece na conferência com a aba e o número da linha.",
        "O que já existe não é duplicado: equipamento com o mesmo nome, cliente com o mesmo CPF/CNPJ (ou, sem documento, com o mesmo nome) e contrato com o mesmo número já importado.",
        "As locações entram como histórico (contratos encerrados, sem valores). Equipamento ou cliente que não for encontrado vai para a Fila de revisão.",
    ]
    for i, texto in enumerate(linhas, start=3):
        leia.cell(row=i, column=1, value=texto)
    linha = 3 + len(linhas) + 1
    for aba, colunas in COLUNAS.items():
        leia.cell(row=linha, column=1, value=f"Aba {NOMES_DAS_ABAS[aba]}").font = Font(bold=True, size=12)
        linha += 1
        for _, nome, obrigatorio, explicacao in colunas:
            leia.cell(row=linha, column=1, value=nome + (" *" if obrigatorio else "")).font = negrito
            leia.cell(row=linha, column=2, value=explicacao)
            linha += 1
        linha += 1
    leia.column_dimensions["A"].width = 26
    leia.column_dimensions["B"].width = 120
    cabecalho = PatternFill("solid", fgColor="DCE3F2")
    for aba, colunas in COLUNAS.items():
        ws = wb.create_sheet(NOMES_DAS_ABAS[aba])
        for c, (_, nome, obrigatorio, _) in enumerate(colunas, start=1):
            celula = ws.cell(row=1, column=c, value=nome + (" *" if obrigatorio else ""))
            celula.font = negrito
            celula.fill = cabecalho
            celula.alignment = Alignment(vertical="center")
            ws.column_dimensions[celula.column_letter].width = max(14, len(nome) + 6)
        ws.freeze_panes = "A2"
        listas = {"tipo": '"Locação,Venda"', "cobranca": '"Por período,Por peça e dia"'} if aba == "catalogo" else \
                 {"tipo": '"PF,PJ"', "restricao": '"Sim,Não"'} if aba == "clientes" else \
                 {"situacao": '"Pago,Pendente,Parcial,Não recebido,Cortesia,Não devolvido,Não se aplica"'}
        for c, (chave, _, _, _) in enumerate(colunas, start=1):
            if chave in listas:
                dv = DataValidation(type="list", formula1=listas[chave], allow_blank=True, showErrorMessage=False)
                ws.add_data_validation(dv)
                letra = ws.cell(row=1, column=c).column_letter
                dv.add(f"{letra}2:{letra}5000")
    saida = io.BytesIO()
    wb.save(saida)
    return _sempre_igual(saida.getvalue())


_DATA_FIXA = "2026-01-01T00:00:00Z"


def _sempre_igual(conteudo):
    """O mesmo .xlsx com a data de cada parte e a data de criação/alteração fixas: a planilha modelo sai idêntica a cada download (o openpyxl grava a hora do
    momento dentro do arquivo), o que deixa o retrato do comportamento (tools/retrato) comparar as telas sem diferença falsa."""
    entrada, saida = zipfile.ZipFile(io.BytesIO(conteudo)), io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
        for parte in entrada.infolist():
            dados = entrada.read(parte.filename)
            if parte.filename == "docProps/core.xml":
                dados = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)", rb"\g<1>" + _DATA_FIXA.encode() + rb"\g<2>", dados)
            novo.writestr(zipfile.ZipInfo(parte.filename, date_time=(2026, 1, 1, 0, 0, 0)), dados, compress_type=zipfile.ZIP_DEFLATED)
    return saida.getvalue()


# ------------------------------------------------------------------------------------------------------------ ler
GRANDE_DEMAIS = ("A planilha é grande ou complicada demais para o sistema ler. Confira se não há milhares de linhas vazias formatadas no fim das abas, "
                 "ou divida os dados em planilhas menores, e envie de novo.")
_uma_por_vez = threading.Lock()


def ler_planilha(conteudo):
    """O que _ler devolve, lido num processo separado, com tempo e memória limitados, uma planilha por vez: o .xlsx é um arquivo de fora, e um de poucos KB feito de propósito prende a
    leitura por horas ou ocupa gigabytes. Num processo separado, o resto do sistema continua respondendo e a leitura pode ser encerrada. Levanta PlanilhaInvalida."""
    if not conteudo or not conteudo.startswith(b"PK"):
        raise PlanilhaInvalida("O arquivo não é uma planilha do Excel (.xlsx). Salve a planilha como \"Pasta de Trabalho do Excel (.xlsx)\" e envie de novo.")
    if len(conteudo) > LIMITE_DO_ARQUIVO_BYTES:
        raise PlanilhaInvalida("O arquivo passa de 20 MB. Confira se não há milhares de linhas vazias formatadas no fim das abas.")
    if not _uma_por_vez.acquire(timeout=10):
        raise PlanilhaInvalida("O sistema está lendo outra planilha agora. Espere ela terminar e envie de novo.")
    try:
        r = subprocess.run([sys.executable, "-m", "app.importacao", str(LIMITE_DE_SEGUNDOS), str(LIMITE_DE_MEMORIA_BYTES)], input=conteudo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           cwd=BASE_DIR, timeout=LIMITE_DE_SEGUNDOS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise PlanilhaInvalida(GRANDE_DEMAIS) from None
    finally:
        _uma_por_vez.release()
    if r.returncode != 0:
        raise PlanilhaInvalida(GRANDE_DEMAIS)
    abas, erro = pickle.loads(r.stdout)
    if erro:
        raise PlanilhaInvalida(erro)
    return abas


def _limitar_este_processo(segundos, memoria):
    """O Windows encerra este processo se ele passar de `segundos` de processador, e nega memória além de `memoria` bytes (vale mesmo que o sistema, que também conta o tempo, seja fechado)."""
    if os.name != "nt":
        return
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = ctypes.c_void_p
    grupo = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: 0x2 = JOB_OBJECT_LIMIT_PROCESS_TIME (em décimos de microssegundo), 0x100 = JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limites = struct.pack("@qqLPPLPLL6Q4P", segundos * 10_000_000, 0, 0x2 | 0x100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, memoria, 0, 0, 0)
    if not (k.SetInformationJobObject(grupo, 9, limites, len(limites)) and k.AssignProcessToJobObject(grupo, ctypes.c_void_p(k.GetCurrentProcess()))):
        raise ctypes.WinError(ctypes.get_last_error())


def _ler(conteudo):
    """{aba: [(número da linha, {chave: valor})]} das abas Catálogo, Clientes e Locações de `conteudo` (bytes de um .xlsx). As colunas são achadas pelo título (sem
    acento, sem diferença de maiúscula, com ou sem o *), em qualquer ordem; linha toda em branco é pulada. Levanta PlanilhaInvalida."""
    wb = openpyxl.load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True, keep_links=False)
    abas_do_arquivo = {chave_de_texto(nome): wb[nome] for nome in wb.sheetnames}
    saida, letras = {}, 0
    try:
        for aba, colunas in COLUNAS.items():
            ws = abas_do_arquivo.get(chave_de_texto(NOMES_DAS_ABAS[aba]))
            if ws is None:
                continue
            linhas = ws.iter_rows(values_only=True)
            titulos = next(linhas, None) or ()
            por_titulo = {chave_de_texto(t): i for i, t in enumerate(titulos) if _texto(t)}
            posicoes = {chave: por_titulo.get(chave_de_texto(nome)) for chave, nome, _, _ in colunas}
            registros = []
            for numero, valores in enumerate(linhas, start=2):
                if numero - 1 > LIMITE_DE_LINHAS:
                    raise PlanilhaInvalida(f"A aba {NOMES_DAS_ABAS[aba]} passa de {LIMITE_DE_LINHAS:,} linhas.".replace(",", "."))
                registro = {chave: (valores[i] if i is not None and i < len(valores) else None) for chave, i in posicoes.items()}
                if any(_texto(v) for v in registro.values()):
                    tamanhos = [len(v) for v in registro.values() if isinstance(v, str)]
                    letras += sum(tamanhos)
                    if letras > LIMITE_DE_LETRAS or max(tamanhos, default=0) > LIMITE_DE_LETRAS_POR_CELULA:
                        raise PlanilhaInvalida(GRANDE_DEMAIS)
                    registros.append((numero, registro))
            saida[aba] = registros
    finally:
        wb.close()
    if not saida:
        raise PlanilhaInvalida("A planilha não tem nenhuma das abas Catálogo, Clientes ou Locações. Use a planilha modelo, sem mudar o nome das abas.")
    return saida


# ------------------------------------------------------------------------------------------------------------ conferir
def _numero(valor, rotulo, inteiro=False):
    """(número ou None, mensagem de erro ou None). Aceita 1.234,56 e 1234.56; vazio = None."""
    if valor is None or _texto(valor) == "":
        return None, None
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        n = float(valor)
    else:
        texto = _texto(valor).replace("R$", "").replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        try:
            n = float(texto)
        except ValueError:
            return None, f"{rotulo} \"{_texto(valor)[:20]}\" não é um número"
    if n != n or n < 0 or n > TETO_VALOR:
        return None, f"{rotulo} \"{_texto(valor)[:20]}\" está fora do permitido (de 0 a {TETO_VALOR:,.0f})".replace(",", ".")
    if inteiro:
        if not float(n).is_integer():
            return None, f"{rotulo} \"{_texto(valor)[:20]}\" tem de ser um número inteiro"
        return int(n), None
    return round(n, 2), None


def _data(valor):
    """(AAAA-MM-DD ou None, o texto original). Aceita célula de data do Excel, dd/mm/aaaa, dd-mm-aaaa e aaaa-mm-dd."""
    if isinstance(valor, datetime):
        return valor.date().isoformat(), _texto(valor)
    if isinstance(valor, date):
        return valor.isoformat(), _texto(valor)
    texto = _texto(valor)
    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto, formato).date().isoformat(), texto
        except ValueError:
            continue
    return None, texto


def _documento_formatado(digitos):
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    if len(digitos) == 14:
        return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    return None


def _com(erro, consequencia):
    """A mensagem de erro (de um validador, que já termina em ponto, ou do próprio importador) seguida do que aconteceu com a linha."""
    erro = erro.rstrip()
    return f"{erro}{'' if erro.endswith(('.', '!', '?')) else '.'} {consequencia}"


def _sim(valor):
    return chave_de_texto(_texto(valor)) in ("sim", "s", "x", "1", "true", "verdadeiro")


def _conferir_catalogo(conn, linhas, r, catalogo):
    vistos = {}
    for numero, reg in linhas:
        nome, categoria = _texto(reg["nome"]), _texto(reg["categoria"])
        if not nome:
            r.problema("catalogo", numero, "Sem o nome do equipamento: a linha fica de fora.", True)
            continue
        erro = validar_tamanho(nome, "O nome", LIMITE_NOME) or validar_tamanho(categoria, "A categoria", LIMITE_NOME) \
            or validar_tamanho(_texto(reg["unidade"]), "A unidade", LIMITE_CONTATO) or validar_tamanho(_texto(reg["observacoes"]), "As observações", LIMITE_OBSERVACOES)
        if not categoria:
            erro = erro or f"\"{nome}\" está sem a categoria"
        chave = chave_de_texto(nome)
        if chave in vistos:
            r.problema("catalogo", numero, f"\"{nome}\" já apareceu na linha {vistos[chave]}: esta linha fica de fora.", True)
            continue
        vistos[chave] = numero
        if chave in catalogo:
            r.contagens["equipamentos_existentes"] += 1
            continue
        tipo = chave_de_texto(_texto(reg["tipo"])) or "locacao"
        tipo_negocio = {"locacao": "locacao", "venda": "venda"}.get(tipo)
        if tipo_negocio is None:
            erro = erro or f"Tipo \"{_texto(reg['tipo'])}\" não é Locação nem Venda"
        cobranca = chave_de_texto(_texto(reg["cobranca"])) or "por periodo"
        tipo_precificacao = {"por periodo": "pacote_periodo", "por peca e dia": "por_peca_dia"}.get(cobranca)
        if tipo_precificacao is None and tipo_negocio == "locacao":
            erro = erro or f"Cobrança \"{_texto(reg['cobranca'])}\" não é Por período nem Por peça e dia"
        precos = {}
        for campo, rotulo in (("diaria", "A diária"), ("semana", "A semana"), ("quinzena", "A quinzena"), ("mes", "O mês"), ("preco_venda", "O preço de venda"),
                              ("valor_aquisicao", "O valor de compra")):
            precos[campo], e = _numero(reg[campo], rotulo)
            erro = erro or e
        quantidade, e = _numero(reg["quantidade_total"], "A quantidade total", inteiro=True)
        erro = erro or e
        if tipo_negocio == "locacao" and not erro and any(precos[p] is None for p in ("diaria", "semana", "quinzena", "mes")):
            erro = f"\"{nome}\" é de locação e precisa dos quatro preços (diária, semana, quinzena e mês; 0 nos quatro = cortesia)"
        if tipo_negocio == "venda" and not erro and precos["preco_venda"] is None:
            erro = f"\"{nome}\" é de venda e precisa do preço de venda"
        if erro:
            r.problema("catalogo", numero, _com(erro, "A linha fica de fora."), True)
            continue
        catalogo[chave] = None                      # (o id sai na gravação)
        r.equipamentos.append({"linha": numero, "nome": nome, "categoria": categoria, "tipo_negocio": tipo_negocio,
                               "tipo_precificacao": tipo_precificacao if tipo_negocio == "locacao" else None, "unidade": _texto(reg["unidade"]) or "unidade",
                               "quantidade_total": quantidade, "observacoes": _texto(reg["observacoes"]) or None, **precos})
        r.contagens["equipamentos_novos"] += 1


def _conferir_clientes(conn, linhas, r, por_documento, por_nome):
    for numero, reg in linhas:
        nome = _texto(reg["nome"])
        if not nome:
            r.problema("clientes", numero, "Sem o nome do cliente: a linha fica de fora.", True)
            continue
        textos = (("O nome", nome, LIMITE_NOME), ("O apelido", _texto(reg["apelido"]), LIMITE_NOME), ("O endereço", _texto(reg["endereco"]), LIMITE_ENDERECO),
                  ("A cidade", _texto(reg["cidade"]), LIMITE_ENDERECO), ("As observações", _texto(reg["observacoes"]), LIMITE_OBSERVACOES),
                  ("O motivo da restrição", _texto(reg["restricao_motivo"]), LIMITE_ENDERECO), ("A inscrição", _texto(reg["inscricao"]), LIMITE_CODIGO),
                  ("O telefone", _texto(reg["telefone"]), LIMITE_TELEFONE), ("O telefone 2", _texto(reg["telefone2"]), LIMITE_TELEFONE))
        erro = next((e for e in (validar_tamanho(t, rot, lim) for rot, t, lim in textos) if e), None)
        if erro:
            r.problema("clientes", numero, _com(erro, "A linha fica de fora."), True)
            continue
        bruto = _texto(reg["documento"])
        digitos = normalizar_documento(bruto) or ""
        avisos = []                 # só aparecem se o cliente for mesmo entrar (o que já está cadastrado fica como está, sem aviso)
        tipo = {"pf": "PF", "pessoa fisica": "PF", "f": "PF", "pj": "PJ", "pessoa juridica": "PJ", "j": "PJ"}.get(chave_de_texto(_texto(reg["tipo"])))
        if _texto(reg["tipo"]) and tipo is None:
            avisos.append(f"Tipo \"{_texto(reg['tipo'])}\" não é PF nem PJ: o cliente entra sem tipo.")
        if tipo is None:
            tipo = {11: "PF", 14: "PJ"}.get(len(digitos), "PENDENTE")
        documento = None
        if bruto:
            erro_doc = validar_documento(bruto, tipo)
            if erro_doc or len(digitos) not in (11, 14):
                avisos.append(_com(erro_doc or "CPF/CNPJ com quantidade errada de números", "O cliente entra sem documento (o texto fica guardado como estava na planilha)."))
            else:
                documento = _documento_formatado(digitos)
        if (documento and digitos in por_documento) or (not documento and chave_de_texto(nome) in por_nome):
            r.contagens["clientes_existentes"] += 1         # o mesmo CPF/CNPJ; ou, sem documento, o mesmo nome (importar a mesma planilha de novo não duplica ninguém)
            continue
        erro_uf, uf = validar_uf(_texto(reg["uf"]))
        if erro_uf:
            avisos.append(f"{erro_uf} O cliente entra sem UF.")
            uf = ""
        cep = _texto(reg["cep"])
        if cep and validar_cep(cep):
            avisos.append(f"{validar_cep(cep)} O cliente entra sem CEP.")
            cep = ""
        telefones = [t for t in (_texto(reg["telefone"]), _texto(reg["telefone2"])) if t]
        avisos += [f"{validar_telefone(t)} O telefone entra como está escrito." for t in telefones if validar_telefone(t)]
        for aviso in avisos:
            r.problema("clientes", numero, aviso, False)
        cliente = {"linha": numero, "nome": nome, "tipo_pessoa": tipo, "cpf_cnpj": documento, "documento_original": bruto or None,
                   "apelido": _texto(reg["apelido"]) or None, "endereco": _texto(reg["endereco"]) or None, "cidade": _texto(reg["cidade"]) or None, "uf": uf or None,
                   "cep": formatar_cep(cep) if cep else None, "inscricao": _texto(reg["inscricao"]) or None, "observacoes": _texto(reg["observacoes"]) or None,
                   "restricao": 1 if _sim(reg["restricao"]) else 0, "restricao_motivo": _texto(reg["restricao_motivo"]) or None, "telefones": telefones}
        r.clientes.append(cliente)
        r.contagens["clientes_novos"] += 1
        if documento:
            por_documento[digitos] = cliente
        por_nome.setdefault(chave_de_texto(nome), cliente)


def _conferir_locacoes(conn, linhas, r, catalogo, por_documento, por_nome):
    ja_importados = {row[0] for row in conn.execute("SELECT numero_original FROM locacoes WHERE origem='migrado' AND numero_original IS NOT NULL")}
    contratos = {}
    for numero, reg in linhas:
        contrato = _texto(reg["contrato"])
        if not contrato:
            r.problema("locacoes", numero, "Sem o número do contrato: a linha fica de fora.", True)
            continue
        erro = validar_tamanho(contrato, "O número do contrato", LIMITE_CODIGO) or validar_tamanho(_texto(reg["equipamento"]), "O equipamento", LIMITE_NOME) \
            or validar_tamanho(_texto(reg["endereco_obra"]), "O endereço da obra", LIMITE_ENDERECO) or validar_tamanho(_texto(reg["observacoes"]), "As observações", LIMITE_OBSERVACOES)
        if erro:
            r.problema("locacoes", numero, _com(erro, "A linha fica de fora."), True)
            continue
        if contrato in ja_importados:            # fica como está, sem aviso: o resumo da conferência conta quantos já tinham sido importados
            if contrato not in contratos:
                r.contagens["contratos_existentes"] += 1
                contratos[contrato] = None
            continue
        atual = contratos.get(contrato)
        if contrato in contratos and atual is None:
            continue
        if atual is None:
            texto_cliente = _texto(reg["cliente"])
            digitos = normalizar_documento(texto_cliente) or ""
            cliente = por_documento.get(digitos) if len(digitos) in (11, 14) else None
            cliente = cliente or por_nome.get(chave_de_texto(texto_cliente))
            data_iso, data_original = _data(reg["data"])
            erro_data = None
            if data_iso:
                erro_data, data_iso = validar_data_do_contrato_antigo(data_iso)
            situacao = chave_de_texto(_texto(reg["situacao"]))
            if situacao not in SITUACOES:
                r.problema("locacoes", numero, f"Situação \"{_texto(reg['situacao'])}\" desconhecida: o contrato entra como Pendente.", False)
                situacao = ""
            status_financeiro, nao_devolvido = SITUACOES[situacao]
            atual = contratos[contrato] = {"linha": numero, "numero": contrato, "cliente": cliente, "texto_cliente": texto_cliente, "data": data_iso,
                                           "data_original": data_original if not data_iso else None, "status_financeiro": status_financeiro, "nao_devolvido": nao_devolvido,
                                           "situacao_original": _texto(reg["situacao"]) or None, "endereco": _texto(reg["endereco_obra"]) or None,
                                           "observacoes": _texto(reg["observacoes"]) or None, "itens": []}
            if cliente is None:
                r.problema("locacoes", numero, f"Cliente \"{texto_cliente}\" não encontrado: o contrato {contrato} entra sem cliente e vai para a Fila de revisão.", False)
            if not data_iso:
                motivo = erro_data or (f"Data \"{data_original}\" ilegível" if data_original else "Sem a data")
                r.problema("locacoes", numero, _com(motivo, f"O contrato {contrato} entra sem data e vai para a Fila de revisão."), False)
        equipamento = _texto(reg["equipamento"])
        if not equipamento:
            continue
        quantidade, erro_qtd = _numero(reg["quantidade"], "A quantidade", inteiro=True)
        if erro_qtd or quantidade == 0:
            r.problema("locacoes", numero, f"{erro_qtd or 'Quantidade 0'}: o item entra com quantidade 1.", False)
            quantidade = None
        conhecido = chave_de_texto(equipamento) in catalogo
        if not conhecido:
            r.problema("locacoes", numero, f"\"{equipamento}\" não está no catálogo: o item entra sem equipamento e vai para a Fila de revisão.", False)
            r.contagens["itens_sem_equipamento"] += 1
        atual["itens"].append({"descricao": equipamento, "chave": chave_de_texto(equipamento), "quantidade": quantidade or 1})
        r.contagens["itens"] += 1
    for contrato in contratos.values():
        if contrato is not None:
            r.contratos.append(contrato)
            r.contagens["contratos_novos"] += 1
            if not contrato["itens"]:
                r.problema("locacoes", contrato["linha"], f"O contrato {contrato['numero']} não tem nenhum equipamento: entra assim e vai para a Fila de revisão.", False)


def conferir(planilha, conn):
    """O que a importação de `planilha` (saída de ler_planilha) faria neste banco, SEM gravar nada: Resultado com as contagens, os problemas e os registros prontos."""
    r = Resultado(contagens=dict.fromkeys(("equipamentos_novos", "equipamentos_existentes", "clientes_novos", "clientes_existentes", "contratos_novos",
                                           "contratos_existentes", "itens", "itens_sem_equipamento"), 0))
    catalogo = {chave_de_texto(row[0]): row[1] for row in conn.execute("SELECT nome, id FROM equipamentos")}
    por_documento, por_nome = {}, {}
    for row in conn.execute("SELECT id, nome, cpf_cnpj FROM clientes ORDER BY id"):
        digitos = normalizar_documento(row[2]) or ""
        if len(digitos) in (11, 14):
            por_documento.setdefault(digitos, {"id": row[0]})
        por_nome.setdefault(chave_de_texto(row[1]), {"id": row[0]})
    _conferir_catalogo(conn, planilha.get("catalogo", []), r, catalogo)
    _conferir_clientes(conn, planilha.get("clientes", []), r, por_documento, por_nome)
    _conferir_locacoes(conn, planilha.get("locacoes", []), r, catalogo, por_documento, por_nome)
    return r


# ------------------------------------------------------------------------------------------------------------ gravar
def _pendencia(conn, tipo, entidade_id, motivo, detalhes):
    conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?)", (tipo, entidade_id, motivo, detalhes))


def importar(planilha, conn):
    """Grava o que conferir(planilha) aprovou, dentro da transação de `conn` (quem chama dá o commit ou o rollback). Devolve o Resultado, com a contagem
    `pendencias` (quantos itens foram para a Fila de revisão)."""
    r = conferir(planilha, conn)
    ids_do_catalogo = {chave_de_texto(row[0]): row[1] for row in conn.execute("SELECT nome, id FROM equipamentos")}
    for e in r.equipamentos:
        categoria = categoria_na_grafia_cadastrada(conn, e["categoria"])
        cur = conn.execute(
            """INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda,
                                         quantidade_total, valor_aquisicao, observacoes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (e["nome"], categoria, e["tipo_negocio"], e["tipo_precificacao"], e["unidade"], e["diaria"], e["semana"], e["quinzena"], e["mes"], e["preco_venda"],
             e["quantidade_total"], e["valor_aquisicao"], e["observacoes"]))
        ids_do_catalogo[chave_de_texto(e["nome"])] = cur.lastrowid
    for c in r.clientes:
        cur = conn.execute(
            """INSERT INTO clientes (tipo_pessoa, nome, nome_original, apelido, cpf_cnpj, documento_original, endereco, cidade, uf, cep, inscricao_identidade,
                                     observacoes, restricao, restricao_motivo, status_revisao, origem)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmado', 'migrado')""",
            (c["tipo_pessoa"], c["nome"], c["nome"], c["apelido"], c["cpf_cnpj"], c["documento_original"], c["endereco"], c["cidade"], c["uf"], c["cep"],
             c["inscricao"], c["observacoes"], c["restricao"], c["restricao_motivo"]))
        c["id"] = cur.lastrowid
        for telefone in c["telefones"]:
            salvar_telefone(conn, c["id"], telefone)
    pendencias = 0
    for k in r.contratos:
        cliente_id = (k["cliente"] or {}).get("id")
        pendente = cliente_id is None or not k["data"]
        cur = conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_original, tipo_documento, data_evento, status_operacional, status_financeiro, equipamento_nao_devolvido,
                                     situacao_original, endereco_evento, observacoes, origem, status_revisao)
               VALUES (?, ?, 'contrato', ?, 'encerrado', ?, ?, ?, ?, ?, 'migrado', ?)""",
            (cliente_id, k["numero"], k["data"], k["status_financeiro"], 1 if k["nao_devolvido"] else 0, k["situacao_original"], k["endereco"], k["observacoes"],
             "pendente" if (pendente or not k["itens"]) else "confirmado"))
        locacao_id = cur.lastrowid
        if pendente:
            detalhe = detalhe_da_pendencia_da_locacao(not k["data"], k["data_original"], cliente_id, "contrato", k["numero"])
            if cliente_id is None and k["texto_cliente"]:       # a Fila mostra o que veio na planilha ("estava assim: ..."), como faz com a data
                detalhe = detalhe.replace(PENDENCIA_CLIENTE, f"{PENDENCIA_CLIENTE}: {k['texto_cliente'].replace(';', ',')}", 1)
            _pendencia(conn, "locacao", locacao_id, MOTIVO_CONTRATO_COM_PENDENCIA, detalhe)
            pendencias += 1
        if not k["itens"]:
            _pendencia(conn, "locacao", locacao_id, MOTIVO_SEM_ITENS, "A planilha não trazia nenhum equipamento neste contrato.")
            pendencias += 1
        for item in k["itens"]:
            equipamento_id = ids_do_catalogo.get(item["chave"])
            cur = conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, ?, ?)",
                               (locacao_id, equipamento_id, item["descricao"], item["quantidade"]))
            if equipamento_id is None:
                _pendencia(conn, "locacao_item", cur.lastrowid, MOTIVO_ITEM_NAO_MAPEADO, item["descricao"])
                pendencias += 1
    r.contagens["pendencias"] = pendencias
    return r


if __name__ == "__main__":            # o processo separado que ler_planilha abre: recebe o arquivo pela entrada e devolve (abas, erro) pela saída
    _limitar_este_processo(int(sys.argv[1]), int(sys.argv[2]))
    _resposta = None, None
    try:
        _resposta = _ler(sys.stdin.buffer.read()), None
    except PlanilhaInvalida as _erro:
        _resposta = None, str(_erro)
    except MemoryError:
        _resposta = None, GRANDE_DEMAIS
    except Exception as _erro:            # zip quebrado, arquivo de outro programa renomeado para .xlsx...
        _resposta = None, f"Não consegui ler a planilha ({type(_erro).__name__}). Abra o arquivo no Excel, salve de novo como .xlsx e envie."
    pickle.dump(_resposta, sys.stdout.buffer)
