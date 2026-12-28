"""Testes do DEF-09 da análise do frontend de 16/11/2026: como as telas saem no papel (Ctrl+P no navegador).

Medido antes: ao imprimir uma tela saíam o menu (a barra azul do celular, com o logotipo), os botões (11 na ficha do contrato, 108 no Financeiro), o fundo cinza, as sombras dos
cartões, o link "Pular para o conteúdo", a barra de rolagem das tabelas e a tabela cortada na borda do papel; nenhuma regra de impressão existia em nenhum arquivo de CSS.

Decidido com o dono em 17/11/2026: folha A4 em pé (retrato) em tudo, com as tabelas encolhidas para caber; preto sobre branco, com as etiquetas de situação só com borda; no alto
do papel, o nome, o endereço e o telefone da empresa (de Configurações → Dados da empresa, os mesmos dos Documentos), sem logotipo; e SEM botão Imprimir (continua o Ctrl+P).
Não é o contrato para assinar: isso segue sendo um pedido à parte.

As medidas em papel de verdade (PDF gerado pelo navegador) foram feitas à parte; aqui ficam as regras que impedem a volta. Sobe o sistema inteiro num banco temporário
(tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_impressao_no_papel
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")                   # read_text já troca CRLF por LF
BASE_HTML = (RAIZ / "app" / "templates" / "base.html").read_text(encoding="utf-8")


def bloco(css, abertura):
    """O texto de dentro de TODOS os blocos que abrem com `abertura` (ex.: "@media print"), com as chaves em par, um depois do outro."""
    pedacos, inicio = [], css.find(abertura)
    while inicio != -1:
        chave = css.index("{", inicio)
        fundo, i = 1, chave + 1
        while fundo:
            fundo += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        pedacos.append(css[chave + 1:i - 1])
        inicio = css.find(abertura, i)
    assert pedacos, f"não achei {abertura} no CSS"
    return "\n".join(pedacos)


PAPEL = bloco(CSS, "@media print")
FORA_DO_PAPEL = CSS.replace(PAPEL, "")


def regra_que_tem(texto, *seletores):
    """O corpo da primeira regra do `texto` cuja lista de seletores (separados por vírgula) traz TODOS os `seletores` pedidos, exatamente como escritos (ou None). `table` não casa com `.table-wrap`."""
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)                    # o comentário que vem antes de uma regra não é parte do seletor
    for achado in re.finditer(r"([^{}]+)\{([^{}]*)\}", texto):
        lista = [s.strip() for s in achado.group(1).split(",")]
        if all(s in lista for s in seletores):
            return achado.group(2)
    return None


class TestAFolhaDeImpressao(unittest.TestCase):
    def test_a_folha_e_a4_em_pe_com_margem(self):
        self.assertIn("@page{size:A4 portrait; margin:14mm;}", PAPEL)

    def test_o_que_nao_e_conteudo_nao_sai_no_papel(self):
        """Menu, link de pular, faixas de aviso, botões, filtros, abas, menu de exportar e a dica "?" ficam de fora."""
        for seletor in (".sidebar", ".pular-conteudo", "main > .flash", ".faixa-relogio", ".page-actions", ".barra-acoes", ".filter-bar", ".menu-exportar", ".ajuda", ".btn", "button", "summary.btn", ".so-na-tela", "#cabecalho-da-empresa"):          # summary.btn: o "Filtrar por ano" e o "Mais opções" da Fila (uma regra mais específica os mantinha visíveis)
            corpo = regra_que_tem(PAPEL, seletor)
            self.assertIsNotNone(corpo, f"{seletor} não tem regra de impressão")
            self.assertIn("display:none", corpo, seletor)

    def test_os_lancamentos_rapidos_das_telas_de_consulta_levam_a_marca_so_na_tela(self):
        """O Financeiro tem três cartões de lançamento (nova conta a receber, nova conta a pagar, novo lançamento avulso no caixa): impressos eram meia página de campos em branco."""
        modelos = {nome: (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8") for nome in ("financeiro.html", "clientes_detalhe.html", "equipamentos_form.html")}
        self.assertEqual(len(re.findall(r'<(?:div|details) class="card so-na-tela[^"]*"[^>]*>\s*(?:<summary[^>]*>[^<]*</summary>\s*|<div class="titulo-com-ajuda">\s*)?<h2[^>]*>Nov[ao] ', modelos["financeiro.html"])), 3)
        self.assertIn('class="tel-form tel-form-novo so-na-tela"', modelos["clientes_detalhe.html"])
        self.assertIn('<form id="form-nova-unidade" class="painel-form nova-unidade so-na-tela"', modelos["equipamentos_form.html"])

    def test_so_a_aba_ativa_sai_no_papel(self):
        corpo = regra_que_tem(PAPEL, ".tab:not(.active)")
        self.assertIsNotNone(corpo)
        self.assertIn("display:none", corpo)

    def test_o_papel_e_sempre_claro_mesmo_com_o_tema_escuro(self):
        """O tema escuro troca as variáveis em `:root[data-theme="dark"]` (mais forte que `:root`): a folha redefine as duas."""
        corpo = regra_que_tem(PAPEL, ':root[data-theme="dark"]')
        self.assertIsNotNone(corpo, "a folha não força o tema claro quando o escuro está ligado")
        for variavel in ("--bg:#fff", "--surface:#fff", "--text:#000", "--shadow-card:none", "color-scheme:light"):
            self.assertIn(variavel, corpo, variavel)
        self.assertIn(":root,", PAPEL)

    def test_etiquetas_de_situacao_so_com_borda(self):
        corpo = regra_que_tem(PAPEL, ".pill-ok", ".pill-warn", ".pill-bad", ".pill-info", ".pill-muted")
        self.assertIsNotNone(corpo, "as etiquetas de situação não têm regra de impressão")
        self.assertIn("background:none", corpo)
        self.assertIn("color:#000", corpo)
        self.assertIn("border:1px solid", corpo)

    def test_as_tabelas_cabem_na_folha_e_repetem_o_cabecalho(self):
        caixa = regra_que_tem(PAPEL, ".table-wrap")
        self.assertIsNotNone(caixa)
        self.assertIn("overflow:visible", caixa)                    # sem barra de rolagem e sem a coluna cortada na borda do papel
        tabela = regra_que_tem(PAPEL, "table", ".table-wrap table")
        self.assertIsNotNone(tabela, "a regra das tabelas sumiu")
        self.assertIn("min-width:0", tabela)                        # as telas pedem até 960 px de largura mínima: no papel a tabela é da largura da folha
        self.assertIn("width:100%", tabela)
        self.assertIn("table-layout:auto", tabela)
        celula = regra_que_tem(PAPEL, "th", "td", "tbody td", ".table-wrap tbody td")
        self.assertIsNotNone(celula, "o espaçamento das células não vence as regras das telas (`tbody td{padding:12px 16px}`)")
        self.assertIn("padding:var(--sp-1)", celula)
        self.assertIn("overflow-wrap:break-word", celula)           # `anywhere` esmaga as colunas de texto numa letra por linha (visto no PDF da lista de Contratos)
        self.assertNotIn("anywhere", celula)
        self.assertIn("white-space:normal", regra_que_tem(PAPEL, "thead th", ".table-wrap th.num"))      # o cabeçalho das telas é nowrap: sem isto a tabela passa da borda da folha
        self.assertIn("display:table-header-group", regra_que_tem(PAPEL, "thead"))
        self.assertIn("break-inside:avoid", regra_que_tem(PAPEL, "tr"))

    def test_a_coluna_so_de_botoes_some_no_papel(self):
        """`td.actions` com o cabeçalho vazio (`<th></th>`) ou "Ações" (`th.actions`) e o `col.col-acoes` da lista de equipamentos: gastavam uns 50 px de largura da folha para mostrar nada."""
        corpo = regra_que_tem(PAPEL, "td.actions", "th.actions", "thead th:empty", "col.col-acoes")
        self.assertIsNotNone(corpo, "a coluna de botões não tem regra de impressão")
        self.assertIn("display:none", corpo)
        modelo = (RAIZ / "app" / "templates" / "equipamentos_form.html").read_text(encoding="utf-8")
        self.assertIn('<th class="num actions">Ações</th>', modelo)                     # o único cabeçalho de texto "Ações": os outros são <th></th>

    def test_o_total_sai_uma_vez_so_no_fim_da_tabela(self):
        """O <tfoot> se repete em cada folha se ninguém disser o contrário: o total geral parecia a soma daquela folha."""
        self.assertIn("display:table-row-group", regra_que_tem(PAPEL, "tfoot") or "")

    def test_os_graficos_saem_com_as_barras_e_inteiros(self):
        """Barras e fatias são cor de fundo, que o navegador não imprime sozinho: o Dashboard saía só com os números."""
        self.assertIn("print-color-adjust:exact", regra_que_tem(PAPEL, ".trend-chart", ".pizza-wrap", ".barra-custo", ".card-lista") or "")
        self.assertIn(".trend-chart, .pizza-wrap{break-inside:avoid;}", PAPEL)

    def test_a_ficha_da_unidade_e_o_saldo_do_contrato_nao_levam_formulario_nem_coluna_vazia(self):
        unidade, contrato = ((RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8") for nome in ("equipamento_unidade_detalhe.html", "locacoes_detalhe.html"))
        self.assertRegex(unidade, r'<form [^>]*/leitura" class="[^"]*so-na-tela"')
        self.assertRegex(unidade, r'<details class="[^"]*so-na-tela">\s*<summary[^>]*>Corrigir última leitura')
        self.assertIn('<th class="num actions">Manutenção</th>', contrato)               # a coluna só tem o botão "Abrir manutenção"

    def test_cartoes_sem_sombra_e_links_sem_cor(self):
        self.assertIn("box-shadow:none", regra_que_tem(PAPEL, ".card"))
        corpo_link = regra_que_tem(PAPEL, "a")
        self.assertIsNotNone(corpo_link)
        self.assertIn("color:#000", corpo_link)
        self.assertIn("text-decoration:none", corpo_link)

    def test_o_cabecalho_do_papel_so_aparece_no_papel(self):
        self.assertIn("display:none", regra_que_tem(FORA_DO_PAPEL, ".cabecalho-do-papel"))
        self.assertIn("display:block", regra_que_tem(PAPEL, ".cabecalho-do-papel"))


class TestOCampoNaTelaDeToque(unittest.TestCase):
    def test_a_letra_do_campo_tem_16_px(self):
        """Com menos de 16 px o iPhone aproxima a tela sozinho ao tocar no campo. A regra vem DEPOIS da geral, que tem a mesma força e pede 14 px."""
        toque = CSS.index("@media (pointer:coarse){")
        self.assertGreater(toque, CSS.index("input[type=text], input[type=search], input[type=date], input[type=number],"))
        self.assertIn("font-size:var(--fs-md)", regra_que_tem(bloco(CSS, "@media (pointer:coarse)"), "select", "textarea") or "")
        self.assertIn("--fs-md:16px", CSS)


    def test_o_link_sozinho_na_lista_tem_altura_para_o_dedo(self):
        """O número do contrato, o nome do cliente e os títulos que ordenam tinham 17 a 21 px de altura no celular. Só na tela: no papel a linha não cresce."""
        toque = CSS.index("@media screen and (pointer:coarse){")
        self.assertGreater(toque, CSS.index(".plaqueta{display:inline-block;"))                        # a plaqueta zera o espaço de cima e de baixo: a regra do toque vem depois
        self.assertIn("padding-block:var(--sp-2)", regra_que_tem(bloco(CSS, "@media screen and (pointer:coarse)"), "a.plaqueta", ".th-sort") or "")


class TestOCabecalhoDoPapel(BaseComServidor):
    """O nome, o endereço e o telefone da empresa (Configurações → Dados da empresa) saem no alto do papel, em toda tela que estende o base.html."""

    def setUp(self):
        self._sql("DELETE FROM config WHERE chave LIKE 'empresa_%'")

    def _empresa(self, nome="", endereco="", telefone="", cnpj=""):
        for chave, valor in (("empresa_nome", nome), ("empresa_endereco", endereco), ("empresa_telefone", telefone), ("empresa_cnpj", cnpj)):
            self._sql("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", chave, valor)

    def _cabecalho(self, caminho):
        achado = re.search(r'<div class="cabecalho-do-papel"[^>]*>(.*?)</div>', self._pedido("GET", caminho).corpo, re.S)
        return achado.group(0) if achado else None

    def test_sem_dados_da_empresa_nao_ha_cabecalho(self):
        self.assertIsNone(self._cabecalho("/clientes"))

    def test_nome_endereco_e_telefone_saem_no_alto(self):
        self._empresa("Sistema de Locação", "Rua das Flores, 100, Campinas - SP", "(19)91234-5678")
        cabecalho = self._cabecalho("/clientes")
        self.assertIsNotNone(cabecalho)
        self.assertIn("Sistema de Locação", cabecalho)
        self.assertIn("Rua das Flores, 100, Campinas - SP", cabecalho)
        self.assertRegex(cabecalho, r"\(19\) ?91234-5678")                                           # no formato do sistema, como nos Documentos
        self.assertIn('aria-hidden="true"', cabecalho)                                                # é só do papel: o leitor de tela não lê duas vezes

    def test_o_cnpj_sai_quando_esta_preenchido_e_so_ele_em_branco_fica_de_fora(self):
        self._empresa("Empresa Exemplo", cnpj="11.222.333/0001-81")
        self.assertIn("11.222.333/0001-81", self._cabecalho("/clientes"))
        self._empresa("Empresa Exemplo", endereco="Rua A, 1")
        cabecalho = self._cabecalho("/clientes")
        self.assertNotIn("CNPJ", cabecalho)
        self.assertNotIn("(", cabecalho)                                                               # nenhum telefone em branco, nenhum separador sobrando

    def test_o_texto_da_empresa_sai_escapado(self):
        self._empresa("Empresa <b>x</b> & Cia", "Rua <i>y</i>, 1")
        cabecalho = self._cabecalho("/clientes")
        self.assertNotIn("<b>x</b>", cabecalho)
        self.assertNotIn("<i>y</i>", cabecalho)
        self.assertIn("&lt;b&gt;x&lt;/b&gt; &amp; Cia", cabecalho)

    def test_sai_em_toda_tela_que_estende_o_base(self):
        self._empresa("Empresa Exemplo", "Rua A, 1", "(19) 99999-1234")
        for caminho in ("/", "/clientes", "/clientes/novo", "/locacoes", "/financeiro", "/equipamentos", "/pendencias", "/config", "/relatorios"):
            self.assertIn("Empresa Exemplo", self._cabecalho(caminho) or "", caminho)

    def test_a_funcao_esta_registrada_nas_telas_e_o_modelo_se_protege_do_python_antigo(self):
        """O modelo só chama a função se ela existir (`is defined`): com o modelo novo e o Python antigo na memória (a produção lê o modelo do disco), a tela abre sem cabeçalho em vez de quebrar."""
        from app.main import templates
        self.assertIn("dados_da_empresa", templates.env.globals)
        self.assertIn("{% if dados_da_empresa is defined %}", BASE_HTML)


class TestImprimirSoComCtrlP(unittest.TestCase):
    def test_nenhuma_tela_tem_botao_imprimir(self):
        """Decisão do dono (17/11/2026): imprime-se com Ctrl+P, o sistema não ganha botão "Imprimir"."""
        for caminho in sorted((RAIZ / "app" / "templates").glob("*.html")) + sorted((RAIZ / "app" / "static" / "js").glob("*.js")):
            texto = caminho.read_text(encoding="utf-8")
            self.assertNotIn("window.print", texto, caminho.name)
            self.assertIsNone(re.search(r">\s*Imprimir\s*<", texto), caminho.name)

    def test_o_readme_ensina_a_imprimir(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("### 4.14. Imprimir uma tela")[1].split("\n---\n")[0]
        for esperado in ("Ctrl + P", "A4 em pé", "preto no branco", "Dados da\n  empresa", "Horizontal", "contrato para o cliente assinar"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
