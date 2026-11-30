"""Trava dos textos do sistema (revisão de textos de 21/10/2026): uma palavra para cada ideia, números no jeito brasileiro e nada que mande clicar em botão que não existe.

- os formatadores `fmt_inteiro` (2.500), `fmt_decimal` (50,0 e 1.245,5) e `plural` (1 contrato, 3 contratos) fazem o que dizem;
- nenhuma tela escreve "Status" (é "Situação"), "movimentação" (dentro do contrato é "relatório"), "em posse" (é "com o cliente") nem "Calculadora" (a tela se chama Novo contrato / Editar contrato);
- o dinheiro que falta receber é "Pendente" (na Inadimplência, "Saldo pendente"); "em aberto" fica para contrato e OS; a Fila de revisão diz "Contrato migrado", nunca "Locação migrada";
- a trava olha também o que está entre aspas dentro do Jinja e os textos do Python (títulos de coluna das telas e dos arquivos exportados);
- os nomes das situações e dos tipos de relatório só têm a primeira letra maiúscula;
- nenhum "(s)" novo no lugar do plural (os que sobraram são títulos de coluna e opções de lista, escolhidos de propósito);
- o README não ensina o botão "Fechar contrato" (o contrato se encerra sozinho) e as mensagens só citam botões que existem.

Rodar com:
    python -m unittest tests.test_textos_do_sistema
"""
import ast
import re
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.utils import CONTA_STATUS_LABELS, FINANCEIRO_LABELS, STATUS_LABELS, TIPOS_RELATORIO, fmt_decimal, fmt_inteiro, plural  # noqa: E402

TEMPLATES = sorted((RAIZ / "app" / "templates").glob("*.html"))
JS = sorted((RAIZ / "app" / "static" / "js").glob("*.js"))
PYS = sorted((RAIZ / "app").rglob("*.py"))
README = (RAIZ / "README.md").read_text(encoding="utf-8")


def texto_visivel(caminho):
    """O texto de um modelo sem o Jinja ({{ }}, {% %}, {# #}) e sem as tags HTML: o que sobra é o que a pessoa lê (e atributos como title)."""
    t = caminho.read_text(encoding="utf-8")
    t = re.sub(r"\{#.*?#\}|\{\{.*?\}\}|\{%.*?%\}", " ", t, flags=re.S)
    textos = re.findall(r'(?:title|placeholder|aria-label)="([^"]*)"', t)
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", t, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return " ".join([t] + textos)


class TestFormatadores(unittest.TestCase):
    def test_inteiro_com_ponto_de_milhar(self):
        self.assertEqual(fmt_inteiro(2500), "2.500")
        self.assertEqual(fmt_inteiro(12345), "12.345")
        self.assertEqual(fmt_inteiro(1_000_000), "1.000.000")
        self.assertEqual(fmt_inteiro(999), "999")
        self.assertEqual(fmt_inteiro(0), "0")
        self.assertEqual(fmt_inteiro(41.0), "41")
        self.assertEqual(fmt_inteiro(2.6), "3")                                  # arredonda (não corta)
        self.assertEqual(fmt_inteiro(2.4), "2")
        self.assertEqual(fmt_inteiro(None), "—")
        self.assertEqual(fmt_inteiro("abc"), "—")

    def test_decimal_com_virgula(self):
        self.assertEqual(fmt_decimal(50.0), "50,0")
        self.assertEqual(fmt_decimal(1245.5), "1.245,5")
        self.assertEqual(fmt_decimal(0.25, 2), "0,25")
        self.assertEqual(fmt_decimal(None), "—")
        self.assertEqual(fmt_decimal("x"), "—")

    def test_decimal_que_vira_inteiro_quando_e_exato(self):
        self.assertEqual(fmt_decimal(3.0, 1, True), "3")
        self.assertEqual(fmt_decimal(2.5, 1, True), "2,5")
        self.assertEqual(fmt_decimal(1000.0, 1, True), "1.000")

    def test_plural_so_para_exatamente_um(self):
        self.assertEqual(plural(1, "contrato", "contratos"), "1 contrato")
        self.assertEqual(plural(1.0, "contrato", "contratos"), "1 contrato")
        self.assertEqual(plural(0, "contrato", "contratos"), "0 contratos")
        self.assertEqual(plural(2, "contrato", "contratos"), "2 contratos")
        self.assertEqual(plural(2500, "cliente encontrado", "clientes encontrados"), "2.500 clientes encontrados")
        self.assertEqual(plural(1, "ordem de serviço encontrada", "ordens de serviço encontradas"), "1 ordem de serviço encontrada")

    def test_os_filtros_dos_modelos_estao_registrados(self):
        fonte = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
        for nome, funcao in (("milhar", "fmt_inteiro"), ("decimal", "fmt_decimal"), ("plural", "plural")):
            self.assertIn(f'templates.env.filters["{nome}"] = {funcao}', fonte)


class TestPalavrasDasTelas(unittest.TestCase):
    PROIBIDAS = [
        (r"\bStatus\b", 'é "Situação"'),
        (r"[Aa]tualizar status|[Hh]istórico de status|\bstatus (operacional|financeiro|atual)\b", 'é "situação"'),
        (r"movimenta[çc]", 'dentro do contrato é "relatório"'),
        (r"\b[Ee]m posse\b", 'é "com o cliente"'),
        (r"\bCalculadora\b", 'a tela se chama "Novo contrato" / "Editar contrato"'),
        (r"Fechar contrato|Conferir e fechar|Aguardando encerramento", "o contrato se encerra sozinho"),
        (r"Valor de aquisição", 'é "Valor de compra"'),
        (r"Alugar equipamento novo", 'o botão se chama "Adicionar equipamento novo"'),
        (r"Saldo em aberto", 'o dinheiro que falta receber é "Saldo pendente"'),
        (r"Locação migrada", 'é "Contrato migrado"'),
    ]

    def test_nenhuma_tela_usa_as_palavras_antigas(self):
        achados = []
        for caminho in TEMPLATES:
            visivel = texto_visivel(caminho)
            for padrao, motivo in self.PROIBIDAS:
                for m in re.finditer(padrao, visivel):
                    achados.append(f"{caminho.name}: {m.group(0)!r} ({motivo})")
        self.assertEqual(achados, [], "palavras antigas nas telas")

    def test_nenhum_texto_entre_aspas_dentro_do_jinja_usa_as_palavras_antigas(self):
        """`texto_visivel` tira tudo o que está entre {{ }} e {% %}, e foi por esse buraco que o título "Status" das colunas do Financeiro passou (COR-07 da revisão geral de
        10/11/2026): o texto vinha como argumento de `th_sort(request, 'status', 'Status', ...)`. Aqui o que está entre aspas dentro do Jinja também é conferido."""
        # (entre aspas também ficam chaves internas, como a aba 'movimentacoes' do Financeiro: lá só vale a palavra com acento, que é a que aparece escrita para a pessoa)
        padroes = [(r"movimentaç" if padrao == r"movimenta[çc]" else padrao, motivo) for padrao, motivo in self.PROIBIDAS]
        achados = []
        for caminho in TEMPLATES:
            texto = re.sub(r"\{#.*?#\}", " ", caminho.read_text(encoding="utf-8"), flags=re.S)           # comentário não aparece na tela
            for bloco in re.findall(r"\{\{.*?\}\}|\{%.*?%\}", texto, flags=re.S):
                for aspas_simples, aspas_duplas in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", bloco):
                    literal = aspas_simples or aspas_duplas
                    for padrao, motivo in padroes:
                        if re.search(padrao, literal):
                            achados.append(f"{caminho.name}: {literal!r} ({motivo})")
        self.assertEqual(achados, [], "palavras antigas nos textos de dentro do Jinja")

    def test_nenhum_texto_do_python_usa_as_tres_palavras_do_cor07(self):
        """Títulos de coluna, mensagens e textos gravados no banco pelo Python (inclusive a migração da planilha, que o teste de mensagens abaixo pula): "Status" sozinho é
        "Situação", "Saldo em aberto" é "Saldo pendente" e "Locação migrada com pendência" é "Contrato migrado com pendência"."""
        padroes = ((r"^Status$|^Status:", 'é "Situação"'), (r"Saldo em aberto", 'é "Saldo pendente"'), (r"Locação migrada", 'é "Contrato migrado"'))
        achados = []
        for caminho in PYS:
            arvore = ast.parse(caminho.read_text(encoding="utf-8"))
            docstrings = {id(no.body[0].value) for no in ast.walk(arvore) if isinstance(no, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and no.body and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant)}
            for no in ast.walk(arvore):
                if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings:
                    for padrao, motivo in padroes:
                        if re.search(padrao, no.value):
                            if caminho.name == "database.py" and no.value == "Locação migrada com pendência":
                                continue                         # é a troca do texto antigo já gravado no banco (_trocar_o_vocabulario_antigo): precisa citá-lo
                            achados.append(f"{caminho.relative_to(RAIZ).as_posix()}:{no.lineno} {no.value[:40]!r} ({motivo})")
        self.assertEqual(achados, [], "palavras antigas nos textos do Python")

    def test_nenhuma_mensagem_ou_dica_do_python_e_do_javascript_usa_as_palavras_antigas(self):
        padroes = ((r"Status (atualizado|alterado|inválido)|nesse status|do Status", 'é "Situação"'), (r"desta movimentação|nesta movimentação|da movimentação", 'é "relatório"'),
                   (r"em posse do cliente|em posse de um", 'é "com o cliente"'), (r"Alugar equipamento novo", 'o botão se chama "Adicionar equipamento novo"'),
                   (r"\(Calculadora\)", "a tela não tem esse nome"))
        achados = []
        for caminho in PYS:
            if "migration" in caminho.as_posix():
                continue
            arvore = ast.parse(caminho.read_text(encoding="utf-8"))
            docstrings = {id(no.body[0].value) for no in ast.walk(arvore) if isinstance(no, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and no.body and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant)}
            for no in ast.walk(arvore):                                  # só os textos (a conversa dos desenvolvedores nos comentários e docstrings fica de fora)
                if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings:
                    for padrao, motivo in padroes:
                        if re.search(padrao, no.value):
                            achados.append(f"{caminho.relative_to(RAIZ).as_posix()}:{no.lineno} ({motivo})")
        for caminho in JS:
            for n, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
                if linha.lstrip().startswith("//"):
                    continue
                for padrao, motivo in padroes:
                    if re.search(padrao, linha):
                        achados.append(f"{caminho.relative_to(RAIZ).as_posix()}:{n} ({motivo})")
        self.assertEqual(achados, [], "palavras antigas nas mensagens")

    def test_o_dinheiro_que_falta_e_pendente(self):
        self.assertEqual(CONTA_STATUS_LABELS["aberto"], "Pendente")
        self.assertEqual(FINANCEIRO_LABELS["pendente"], "Pendente")
        for caminho in TEMPLATES:
            for trecho in ("a receber em aberto", "a pagar em aberto", "contratos em aberto", "valor_em_aberto|moeda }} em aberto"):
                self.assertNotIn(trecho, caminho.read_text(encoding="utf-8"), f"{caminho.name}: {trecho}")

    def test_o_dinheiro_pendente_nunca_e_em_aberto_nem_nos_scripts_nem_no_python(self):
        """PAD-07 da análise do frontend de 16/11/2026: três textos de dinheiro diziam "em aberto" e a trava acima não os via, porque um estava montado no Python (a etiqueta do relatório sem
        pagamento na ficha do contrato), outro no JavaScript (o quadro azul do Novo relatório) e o terceiro era uma etiqueta solta num modelo (o custo de uma ordem de serviço). "Em aberto"
        fica para contrato e ordem de serviço, em frases ("Ordens de serviço em aberto"), nunca como rótulo sozinho de uma situação de dinheiro nem em texto de script."""
        achados = []
        for caminho in TEMPLATES:                                                   # etiqueta/célula cujo texto inteiro é "Em aberto", escrita ou entre aspas dentro do Jinja
            texto = re.sub(r"\{#.*?#\}", " ", caminho.read_text(encoding="utf-8"), flags=re.S)
            if re.search(r">\s*Em aberto\s*<", texto):
                achados.append(f"{caminho.name}: etiqueta 'Em aberto'")
            for bloco in re.findall(r"\{\{.*?\}\}|\{%.*?%\}", texto, flags=re.S):
                for aspas_simples, aspas_duplas in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", bloco):
                    if (aspas_simples or aspas_duplas).strip().lower() == "em aberto":
                        achados.append(f"{caminho.name}: texto 'em aberto' dentro do Jinja")
        for caminho in PYS:                                                         # rótulo de situação montado no Python (a docstring e o comentário ficam de fora)
            arvore = ast.parse(caminho.read_text(encoding="utf-8"))
            docstrings = {id(no.body[0].value) for no in ast.walk(arvore) if isinstance(no, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and no.body and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant)}
            for no in ast.walk(arvore):
                if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings and no.value.strip().lower() == "em aberto":
                    achados.append(f"{caminho.relative_to(RAIZ).as_posix()}:{no.lineno} rótulo 'Em aberto'")
        for caminho in JS:                                                          # texto de script (o comentário, inteiro ou no fim da linha, fica de fora)
            for n, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
                codigo = re.sub(r"\s//\s.*$", "", linha)
                if not codigo.lstrip().startswith("//") and re.search(r"em aberto", codigo, re.I):
                    achados.append(f"{caminho.relative_to(RAIZ).as_posix()}:{n} 'em aberto' em texto de script")
        self.assertEqual(achados, [], 'o dinheiro que falta é "Pendente" ("em aberto" fica para contrato e ordem de serviço)')

    def test_os_tres_textos_de_dinheiro_que_diziam_em_aberto_agora_dizem_pendente(self):
        locacoes = (RAIZ / "app" / "routers" / "locacoes.py").read_text(encoding="utf-8")
        self.assertIn('status_pagamento = ("Pendente", "pill-bad")', locacoes)
        self.assertNotIn('("Em aberto"', locacoes)
        js = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        self.assertIn("'</strong> pendentes, pelo valor calculado'", js)                  # o mesmo "pendentes" que o quadro já dizia antes de calcular ("…pendentes, no contrato inteiro")
        os_detalhe = (RAIZ / "app" / "templates" / "manutencao_os_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('<span class="pill pill-info">Pendente</span>', os_detalhe)
        self.assertIn("pendentes, no contrato inteiro", (RAIZ / "app" / "templates" / "locacoes_relatorio_novo.html").read_text(encoding="utf-8"))

    def test_o_readme_traz_a_regra_das_palavras_das_telas(self):
        trecho = README.split("**Palavras das telas**")[1].split("\n- **")[0]
        for esperado in ("Pendente", "em aberto", "contrato e", "ordem de serviço", ".js", "tests/test_textos_do_sistema.py"):
            self.assertIn(esperado, trecho)

    def test_em_aberto_continua_para_ordem_de_servico(self):
        """O que é da ordem de servico (e do contrato) segue "em aberto": a lista de ordens, o painel e a mensagem de concluir."""
        lista = (RAIZ / "app" / "templates" / "manutencao_os_lista.html").read_text(encoding="utf-8")
        painel = (RAIZ / "app" / "templates" / "manutencao_painel.html").read_text(encoding="utf-8")
        self.assertIn("Em aberto (todas)", lista)
        self.assertIn("Ordens de serviço em aberto", painel)

    def test_os_nomes_das_situacoes_tem_so_a_primeira_letra_maiuscula(self):
        self.assertEqual(STATUS_LABELS["devolvido_parcial"][0], "Devolvido parcial")
        self.assertEqual(STATUS_LABELS["nao_devolvido"][0], "Não devolvido")
        self.assertEqual(TIPOS_RELATORIO["devolucao_total"], "Devolução total")
        self.assertEqual(TIPOS_RELATORIO["assistencia_tecnica"], "Assistência técnica")
        for rotulo in [v[0] for v in STATUS_LABELS.values()] + list(TIPOS_RELATORIO.values()):
            self.assertFalse(re.search(r"\s[A-ZÀ-Ý]", rotulo), rotulo)

    def test_so_sobraram_os_parenteses_de_plural_de_titulos_e_listas(self):
        permitidos = {"Diária(s)", "Semana(s)", "Quinzena(s)", "Mês(es)", "Equipamento(s)", "Telefone(s)"}
        achados = set()
        for caminho in TEMPLATES + JS:
            for m in re.finditer(r"[A-Za-zÀ-ÿ]+\((?:s|ns|es|ões)\)", caminho.read_text(encoding="utf-8")):
                if m.group(0) not in permitidos:
                    achados.add(f"{caminho.name}: {m.group(0)}")
        for caminho in PYS:
            if "migration" in caminho.as_posix():
                continue
            arvore = ast.parse(caminho.read_text(encoding="utf-8"))
            docstrings = {id(no.body[0].value) for no in ast.walk(arvore) if isinstance(no, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and no.body and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant)}
            for no in ast.walk(arvore):                                  # só dentro dos textos (um `_data(s)` do código não conta)
                if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings:
                    for m in re.finditer(r"[A-Za-zÀ-ÿ]+\((?:s|ns|es|ões)\)", no.value):
                        if m.group(0) not in permitidos:
                            achados.add(f"{caminho.relative_to(RAIZ).as_posix()}:{no.lineno}: {m.group(0)}")
        self.assertEqual(sorted(achados), [], 'use a função `plural` (ou o filtro |plural) no lugar do "(s)"')


class TestFrasesRepetidas(unittest.TestCase):
    def test_nenhuma_frase_aparece_duas_vezes_seguidas(self):
        """Um script de troca de texto rodado duas vezes acrescenta a mesma frase de novo ("Mude os filtros. Mude os filtros."): isto pega."""
        repetida = re.compile(r"([A-ZÀ-Ýa-zà-ÿ“\"+][^.\n<>{}]{20,}?[.”\"])\s*\1")
        achados = []
        for caminho in TEMPLATES + [RAIZ / "README.md"]:
            for m in repetida.finditer(caminho.read_text(encoding="utf-8")):
                achados.append(f"{caminho.name}: {m.group(1)[:70]}")
        self.assertEqual(achados, [])


class TestReadmeEMensagens(unittest.TestCase):
    def test_o_readme_nao_ensina_o_botao_fechar_contrato(self):
        for velho in ("Fechar contrato", "Conferir e fechar", "Aguardando encerramento", "Alugar equipamento novo"):
            self.assertNotIn(velho, README, velho)
        self.assertIn("se encerra sozinho", README)
        self.assertIn("sete situações", README)                       # as cinco de antes mais "Devolvido danificado" e "Não aplicável" (pedidos de 05/11/2026)
        self.assertIn("Devolvido danificado", README)

    def test_o_readme_nao_chama_a_tela_do_contrato_de_calculadora_no_manual_de_uso(self):
        manual = README.split("## 10.")[0]
        self.assertNotIn("Calculadora", manual)

    def test_os_botoes_citados_nas_mensagens_existem_nas_telas(self):
        telas = " ".join(c.read_text(encoding="utf-8") for c in TEMPLATES)
        for botao in ("+ Adicionar equipamento novo", "+ Novo relatório", "Marcar como não devolvido", "+ Novo cliente", "+ Novo contrato", "+ Novo fornecedor", "+ Novo equipamento",
                      "+ Nova ordem de serviço", "Gerar backup agora", "Adicionar telefone", "Nova conta a pagar", "Novo lançamento avulso no caixa"):
            self.assertIn(botao, telas, f"a tela não tem o botão {botao!r}, mas alguma mensagem manda usá-lo")

    def test_as_telas_vazias_principais_dizem_o_que_fazer(self):
        for nome, trecho in (("clientes_lista.html", "Nenhum cliente encontrado. Mude a busca ou cadastre um novo em “+ Novo cliente”."),
                             ("locacoes_lista.html", "Nenhum contrato encontrado. Mude os filtros ou crie um em “+ Novo contrato”."),
                             ("fornecedores_lista.html", "Nenhum fornecedor cadastrado. Use “+ Novo fornecedor” para cadastrar o primeiro."),
                             ("equipamentos_lista.html", "Nenhum equipamento encontrado. Mude a busca ou cadastre um em “+ Novo equipamento”."),
                             ("manutencao_os_lista.html", "Nenhuma ordem de serviço encontrada. Mude os filtros ou abra uma em “+ Nova ordem de serviço”."),
                             ("financeiro.html", "Ela aparece sozinha quando você gerar o primeiro contrato.")):
            self.assertIn(trecho, (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8"), nome)

    def test_a_confirmacao_de_cancelar_nao_usa_so_a_palavra_do_botao_da_caixa(self):
        for nome in ("financeiro.html", "manutencao_os_detalhe.html"):
            fonte = (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8")
            for m in re.finditer(r'data-confirma="(Cancelar[^"]*)"', fonte):
                self.fail(f"{nome}: a pergunta começa com 'Cancelar', a mesma palavra do botão da caixa do navegador: {m.group(1)}")


if __name__ == "__main__":
    unittest.main()
