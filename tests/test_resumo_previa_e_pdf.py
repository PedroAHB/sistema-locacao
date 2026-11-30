"""Testes: Resumo de Locação, parte 2 — a busca de cliente com sugestões, a busca dentro do cliente, a prévia do documento, o PDF e a auditoria de lógica.

- app/documento_saidas.py: a prévia em HTML (texto escapado, sem script, só cor hexadecimal, estrutura da tabela) e o PDF (sinais trocados, várias páginas, célula gigante, documento vazio);
- a tela: as sugestões de cliente (campos, acento, inativo, limite), o texto da busca de cada contrato (número, datas, endereço, CEP, valor, relatórios), os botões, os scripts e o estilo;
- as rotas novas: /previa (HTML, sem registro, erros em 400), /documento/pdf (nome, tipo, registro na Atividade, biblioteca ausente) e o login de todas elas;
- a auditoria: quantidade da tela de escolha com remessas, item sem nome, "em atraso" numa regra só, aviso do atraso que venceu hoje, valor "se voltar hoje" menor que o combinado, período de um dia;
- uma conferência cruzada com contratos aleatórios (semente fixa): o documento diz o mesmo que a ficha, a prévia diz o mesmo que o Word.

Rodar com:
    python -m unittest tests.test_resumo_previa_e_pdf
"""
import html
import json
import random
import re
import shutil
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import resumo_locacao
from app.database import get_connection
from app.documento_saidas import _texto_do_pdf
from app.documento_word import Celula, Documento, T
from app.exportacao import BibliotecaAusente
from app.utils import calcular_financeiro_locacao, calcular_saldo_locacao, fmt_moeda, plural, valor_exibicao_locacao
from tests.test_resumo_de_locacao import Servidor, numero_de, paragrafos, texto_do_docx

RAIZ = Path(__file__).resolve().parent.parent / "app"
BASE = "/relatorios/resumo-de-locacao"


def texto_do_html(fragmento):
    """O texto que a pessoa lê na prévia: as quebras viram quebra de linha, as marcas somem, as entidades voltam a ser letra e os espaços se juntam."""
    texto = re.sub(r"</?span[^>]*>", "", re.sub(r"<br\s*/?>", "\n", fragmento))           # pedaços de uma mesma frase não ganham espaço entre eles
    texto = html.unescape(re.sub(r"<[^>]+>", " ", texto))
    return re.sub(r"\s+", " ", texto).strip()


def numero(texto):
    """O valor de um texto "R$ 1.234,50" (ou None quando o texto não é um valor: "na devolução", "cortesia", "—")."""
    return numero_de(texto) if texto and "R$" in texto and re.search(r"\d", texto) else None


def junto(texto):
    return re.sub(r"\s+", " ", texto).strip()


def do_momento(paragrafo):
    """A hora da posição e a referência do documento (cliente + minuto): cada pedido tem a sua, então não entram na comparação entre dois pedidos."""
    return bool(re.fullmatch(r"\d{2}/\d{2}/\d{4} às \d{2}:\d{2}|RL-\d+-\d{12}|Posição em|Referência", junto(paragrafo))) or junto(paragrafo).startswith("Emitido em")


def documento_de_teste():
    d = Documento("Teste", "Ana", "Empresa & Cia", "Resumo — Cliente <X>", "Emitido por Ana", agora=datetime(2026, 11, 5, 10, 0))
    d.titulo("Resumo de Locação", 0)
    d.paragrafo([T("ATRASO: ", negrito=True, cor="9C0006"), T("11 dias")], depois=60)
    d.titulo("Contrato 0425", 2)
    d.tabela([("Equipamento", 30, "left"), ("Qtd.", 10, "right"), ("Valor", 20, "right")],
             [["Cavalete <b>", "12", "R$ 216,00"], [Celula("Desconto − R$ 30,00 → ok", ocupa=2, fundo="E9EEF5"), "R$ 1,00"]], total=["Total", "", "R$ 217,00"])
    d.paragrafo("Linha 1\nLinha 2")
    return d


class TestSaidasDoDocumento(unittest.TestCase):
    def test_a_previa_escapa_todo_texto_digitado(self):
        saida = documento_de_teste().para_html()
        self.assertNotIn("<b>", saida)
        self.assertIn("Cavalete &lt;b&gt;", saida)
        self.assertIn("Empresa &amp; Cia", saida)
        self.assertIn("Cliente &lt;X&gt;", saida)

    def test_a_previa_nao_leva_script_nem_bloco_de_estilo(self):
        d = documento_de_teste()
        d.paragrafo("<script>alert(1)</script><style>x{}</style>")
        saida = d.para_html()
        self.assertNotIn("<script", saida)
        self.assertNotIn("<style", saida)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", saida)

    def test_a_previa_so_aceita_cor_hexadecimal(self):
        d = Documento("t")
        d.paragrafo([T("x", cor="red;background:url(a)"), T("y", cor="9C0006")])
        d.tabela([("a", 1)], [[Celula("z", fundo='fff" onclick="x')]])
        saida = d.para_html()
        self.assertNotIn("url(a)", saida)
        self.assertNotIn("onclick", saida)
        self.assertIn("color:#9C0006", saida)

    def test_a_previa_tem_a_estrutura_do_documento(self):
        saida = documento_de_teste().para_html()
        for trecho in ('<h1 class="df-titulo df-t0">Resumo de Locação</h1>', '<h3 class="df-titulo df-t2">Contrato 0425</h3>', 'colspan="2"', "<thead>", '<tr class="df-total">',
                       'style="background:#E9EEF5"', "Linha 1<br>Linha 2", 'class="df-folha"', "<span>Prévia</span>", "Emitido por Ana"):
            self.assertIn(trecho, saida)
        larguras = [float(x) for x in re.findall(r"width:([\d.]+)%", saida)]
        self.assertAlmostEqual(sum(larguras), 100, delta=0.05)

    def test_tabela_sem_cabecalho_e_sem_bordas_na_previa_e_no_pdf(self):
        d = Documento("t")
        d.tabela([("", 1), ("", 3)], [["Cliente", "Fulano"]], com_cabecalho=False, bordas=False)
        saida = d.para_html()
        self.assertNotIn("<thead>", saida)
        self.assertNotIn("df-bordas", saida)
        self.assertTrue(d.para_pdf().startswith(b"%PDF-"))

    def test_caractere_de_controle_some_na_previa_e_no_pdf(self):
        d = Documento("t")
        d.paragrafo("a\x00b\x07c")
        self.assertIn("<p class=\"df-p\">abc</p>", d.para_html())
        self.assertIn(b"abc", d.para_pdf(comprimir=False))

    def test_o_pdf_e_um_pdf_com_o_texto_e_a_numeracao_de_paginas(self):
        pdf = documento_de_teste().para_pdf(comprimir=False)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"%%EOF", pdf[-20:])
        for trecho in (b"Cavalete", b"Contrato 0425", b"Resumo de Loca", b"gina 1 de 1", b"Emitido por Ana"):
            self.assertIn(trecho, pdf)

    def test_o_pdf_troca_o_sinal_de_menos_e_a_seta_e_o_que_nao_existe_vira_interrogacao(self):
        self.assertEqual(_texto_do_pdf("− R$ 30 → ok"), "- R$ 30 -> ok")
        self.assertEqual(_texto_do_pdf("a×b — c… “d”"), "a×b — c… “d”")
        self.assertEqual(_texto_do_pdf("ação 😀"), "ação ?")
        self.assertEqual(_texto_do_pdf("a\x00b"), "ab")
        pdf = documento_de_teste().para_pdf(comprimir=False)
        self.assertIn(b"Desconto - R$ 30,00", pdf)               # (o PDF quebra o texto em pedaços nos hifens: a seta vem em dois)
        self.assertIn(b"> ok", pdf)
        self.assertNotIn("−".encode("utf-8"), pdf)

    def test_documento_grande_tem_varias_paginas_e_cada_uma_diz_de_quantas(self):
        d = Documento("t", rodape_esquerda="rodape")
        d.tabela([("Linha", 1), ("Valor", 1, "right")], [[f"Linha {n}", f"R$ {n},00"] for n in range(150)], total=["Total", "R$ 1,00"])
        pdf = d.para_pdf(comprimir=False)
        paginas = int(re.search(rb"/Count (\d+)", pdf).group(1))
        self.assertGreaterEqual(paginas, 3)
        self.assertIn(f"gina 1 de {paginas}".encode(), pdf)
        self.assertIn(f"gina {paginas} de {paginas}".encode(), pdf)

    def test_celula_gigante_nao_derruba_o_pdf(self):
        d = Documento("t")
        d.tabela([("Itens", 1)], [["linha\n" * 400], ["fim"]])
        self.assertTrue(d.para_pdf().startswith(b"%PDF-"))

    def test_documento_vazio_gera_pdf_e_previa(self):
        d = Documento("vazio")
        self.assertTrue(d.para_pdf().startswith(b"%PDF-"))
        self.assertIn('class="df-folha"', d.para_html())

    def test_a_previa_e_o_pdf_leem_os_mesmos_elementos_do_word(self):
        d = documento_de_teste()
        self.assertEqual([i[0] for i in d.itens], ["titulo", "paragrafo", "titulo", "tabela", "paragrafo"])
        self.assertIn("Cavalete", texto_do_html(d.para_html()))


class TestBuscaPreviaEPdf(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _dados(self):
        if self.ids:
            return self.ids
        cavalete = self._equipamento("Cavalete Tubular")
        cliente = self._cliente_completo("Construtora Busca & Filhos", cpf="11.222.333/0001-81")
        r, c1 = self._gerar(cliente, [(cavalete, 20, "quinzena")], numero="B-1001", inicio="2026-09-01T08:00", termino="2026-09-16T08:00", frete="60", obra_rua="Rua das Palmeiras, 250",
                            obra_bairro="Centro", obra_cidade="Campinas")
        self.assertIsNotNone(c1, r.msg)
        i_cavalete = self._itens(c1)[0]
        for resposta in (self._relatorio(c1, "devolucao_parcial", "REL-B1-A", "2026-09-10T08:00", mov=[(i_cavalete, 8, "")], valor_pago="50"),
                         self._relatorio(c1, "devolucao_total", "REL-B1-B", "2026-09-16T08:00", mov=[(i_cavalete, 12, "")])):
            self.assertEqual(resposta.tipo, "success", resposta.msg)
        r, c2 = self._gerar(cliente, [(cavalete, 5, "mes")], numero="B-1002", inicio="2026-10-01T08:00", termino="2026-10-31T08:00")
        self.assertIsNotNone(c2, r.msg)
        antigo = self._contrato_antigo(cliente, "Contrato 90866", "2019-03-07", itens=(("Cavaletes", 2, cavalete),))
        self._sql("UPDATE locacoes SET endereco_evento=? WHERE id=?", "Rua Laranjeiras, 222, Centro, São José dos Campos, SP, CEP: 13.020-000", antigo)
        solto = self._contrato_antigo(cliente, "Relatórios 91389/91521", "2022-05-18", tipo="relatorio", itens=(("Cavaletes", 1, None),))
        outro = self._cliente_completo("José da Conceição Silva")
        r, c3 = self._gerar(outro, [(cavalete, 1, "diaria")], numero="B-2001", inicio="2026-10-05T08:00", termino="2026-10-06T08:00")
        self.assertIsNotNone(c3, r.msg)
        inativo = self._cliente_completo("Construtora Inativa Ltda", ativo=0)
        rel_a, rel_b = [x[0] for x in self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id", c1)]
        self.ids.update({"cliente": cliente, "c1": c1, "c2": c2, "antigo": antigo, "solto": solto, "outro": outro, "c3": c3, "inativo": inativo, "rel_a": rel_a, "rel_b": rel_b})
        return self.ids

    def _sugestoes(self, busca):
        r = self._pedido("GET", f"{BASE}/clientes.json?busca={busca}")
        self.assertEqual(r.status, 200)
        self.assertTrue(r.cabecalhos["content-type"].startswith("application/json"))
        return json.loads(r.corpo)

    def _previa_em_html(self, ids, **escolha):
        dados = {"cliente": ids["cliente"], "contrato": [ids["c1"]], "relatorio": [ids["rel_a"], ids["rel_b"]], **escolha}
        return self._pedido("POST", f"{BASE}/previa", dados)

    def _linha_do_contrato(self, corpo, loc):
        return re.search(r'<tr class="rl-contrato" data-busca="([^"]*)" data-grupo="%d">' % loc, corpo)

    # ---- as sugestões de cliente
    def test_as_sugestoes_trazem_os_campos_e_quantos_contratos_o_cliente_tem(self):
        ids = self._dados()
        dados = self._sugestoes("busca")
        achado = next(c for c in dados["clientes"] if c["id"] == ids["cliente"])
        self.assertEqual(set(achado), {"id", "nome", "apelido", "cpf_cnpj", "cidade", "ativo", "contratos"})
        self.assertEqual((achado["nome"], achado["cpf_cnpj"], achado["ativo"], achado["contratos"]), ("Construtora Busca & Filhos", "11.222.333/0001-81", 1, 4))
        self.assertGreaterEqual(dados["achados"], 1)

    def test_as_sugestoes_ignoram_acento_e_maiuscula_e_mostram_o_inativo(self):
        ids = self._dados()
        self.assertIn(ids["outro"], [c["id"] for c in self._sugestoes("JOSE%20da%20conceicao")["clientes"]])
        inativo = next(c for c in self._sugestoes("construtora%20INATIVA")["clientes"] if c["id"] == ids["inativo"])
        self.assertEqual(inativo["ativo"], 0)
        self.assertIn(ids["cliente"], [c["id"] for c in self._sugestoes("11.222.333")["clientes"]])
        self.assertIn(ids["cliente"], [c["id"] for c in self._sugestoes("11222333000181")["clientes"]])

    def test_sem_texto_as_sugestoes_voltam_vazias(self):
        self._dados()
        for busca in ("", "%20%20%20"):
            self.assertEqual(self._sugestoes(busca), {"clientes": [], "achados": 0})

    def test_as_sugestoes_limitam_a_lista_e_dizem_quantos_combinaram(self):
        for n in range(resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA + 5):
            self._cliente_completo(f"Muitissimos Clientes Iguais {n}")
        dados = self._sugestoes("muitissimos")
        self.assertEqual(len(dados["clientes"]), resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA)
        self.assertEqual(dados["achados"], resumo_locacao.LIMITE_DE_CLIENTES_NA_BUSCA + 5)

    def test_a_tela_inicial_liga_as_sugestoes(self):
        corpo = self._pedido("GET", BASE).corpo
        for trecho in ('role="combobox"', 'role="listbox"', f'data-sugestoes="{BASE}/clientes.json"', 'aria-autocomplete="list"', " autofocus", "/static/js/resumo-busca-cliente.js"):
            self.assertIn(trecho, corpo)
        self.assertNotIn("/static/js/resumo-locacao.js", corpo)
        self.assertIn('type="submit">Buscar cliente</button>', corpo)                       # sem script, o botão continua valendo

    # ---- a busca dentro do cliente
    def test_cada_contrato_leva_o_texto_que_a_busca_procura(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"{BASE}?cliente={ids['cliente']}").corpo
        valor = self._conta(ids["c1"])[0]
        c1 = html.unescape(self._linha_do_contrato(corpo, ids["c1"]).group(1))
        for trecho in ("b-1001", "01/09/2026", "2026-09-01", "prazo 16/09/2026", "devolvido", "rua das palmeiras", "cavalete tubular", f"{valor:.2f}", f"{valor:.2f}".replace(".", ","),
                       "rel-b1-a", "devolucao parcial", "rel-b1-b", "devolucao total", "10/09/2026"):
            self.assertIn(trecho, c1)
        antigo = html.unescape(self._linha_do_contrato(corpo, ids["antigo"]).group(1))
        for trecho in ("contrato 90866", "07/03/2019", "2019-03-07", "laranjeiras", "13.020-000", "13020000", "antigo", "sem valor", "cavalete tubular"):
            self.assertIn(trecho, antigo)
        solto = re.search(r'<tr data-busca="([^"]*)">\s*<td class="rl-marca"><input type="checkbox" name="antigo" value="%d"' % ids["solto"], corpo)
        self.assertIsNotNone(solto)
        for trecho in ("91389/91521", "18/05/2022", "2022-05-18", "antigo"):
            self.assertIn(trecho, html.unescape(solto.group(1)))

    def test_o_texto_da_busca_nao_tem_acento_nem_maiuscula(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"{BASE}?cliente={ids['cliente']}").corpo
        busca = html.unescape(self._linha_do_contrato(corpo, ids["antigo"]).group(1))
        self.assertEqual(busca, busca.lower())
        self.assertNotIn("ã", busca)
        self.assertNotIn("ç", busca)

    def test_os_relatorios_ficam_no_grupo_do_contrato_na_busca(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"{BASE}?cliente={ids['cliente']}").corpo
        self.assertEqual(len(re.findall(r'<tr class="rl-relatorio" data-grupo="%d">' % ids["c1"], corpo)), 2)
        self.assertEqual(len(re.findall(r'<tr class="rl-relatorio" data-grupo="%d">' % ids["c2"], corpo)), 0)

    def test_a_tela_do_cliente_tem_a_busca_a_previa_e_os_botoes(self):
        ids = self._dados()
        corpo = self._pedido("GET", f"{BASE}?cliente={ids['cliente']}").corpo
        for trecho in ('id="campo-filtro"', 'id="filtro-contagem"', 'id="filtro-vazio"', f'data-previa="{BASE}/previa"', 'data-resumo-acao="atualizar"', 'data-resumo-acao="fechar"',
                       'id="previa-corpo"', 'id="previa-aviso"', 'id="previa-erro"'):
            self.assertIn(trecho, corpo)
        self.assertEqual(corpo.count('data-resumo-acao="previa"'), 2)                      # no alto e no fim
        self.assertRegex(corpo, r'<section class="rl-previa" id="resumo-previa"[^>]*hidden')
        self.assertLess(corpo.index('id="campo-filtro"'), corpo.index(f'<form method="post" action="{BASE}/documento"'))         # fora do formulário: o Enter na busca não envia nada

    def test_o_script_de_marcar_todos_so_mexe_nas_caixas_da_escolha(self):
        """Erro achado na auditoria: "Marcar todos" e "Limpar" mexiam em TODAS as caixas do formulário, inclusive em "Documento para o cliente"."""
        js = (RAIZ / "static" / "js" / "resumo-locacao.js").read_text(encoding="utf-8")
        self.assertNotIn("""caixas('input[type="checkbox"]')""", js)
        self.assertIn("var CAIXAS = 'input[data-contrato], input[data-do-contrato], input[data-antigo]'", js)
        self.assertIn("caixas(CAIXAS).forEach", js)

    @unittest.skipUnless(shutil.which("node"), "sem o Node neste computador")
    def test_os_scripts_da_tela_tem_sintaxe_valida(self):
        for nome in ("resumo-locacao.js", "resumo-busca-cliente.js"):
            r = subprocess.run(["node", "--check", str(RAIZ / "static" / "js" / nome)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_todas_as_classes_dos_scripts_e_da_previa_tem_estilo(self):
        """As classes rl- (a tela) têm estilo no style.css; as df- (a folha da prévia, que imita o papel) no documento-folha.css, que só a tela do Resumo carrega."""
        css = (RAIZ / "static" / "css" / "style.css").read_text(encoding="utf-8")
        folha = (RAIZ / "static" / "css" / "documento-folha.css").read_text(encoding="utf-8")
        usadas = set()
        for nome in ("resumo-locacao.js", "resumo-busca-cliente.js"):
            usadas |= set(re.findall(r"\brl-[a-z-]+", (RAIZ / "static" / "js" / nome).read_text(encoding="utf-8")))
        usadas |= set(re.findall(r"\bdf-[a-z0-9]+", (RAIZ / "documento_saidas.py").read_text(encoding="utf-8")))
        usadas |= {c for valor in re.findall(r'class="([^"{]*)"', (RAIZ / "templates" / "resumo_locacao.html").read_text(encoding="utf-8")) for c in valor.split() if c.startswith(("rl-", "df-"))}
        self.assertGreaterEqual(len(usadas), 30)
        for classe in sorted(usadas):
            self.assertIn("." + classe, folha if classe.startswith("df-") else css, f"a classe {classe} não tem estilo")
        self.assertNotIn(".df-", css, "o estilo da folha mora no documento-folha.css, fora da régua visual do style.css")

    def test_so_a_tela_do_resumo_carrega_o_estilo_da_folha(self):
        ids = self._dados()
        for endereco in (BASE, f"{BASE}?cliente={ids['cliente']}"):
            self.assertIn('<link rel="stylesheet" href="/static/css/documento-folha.css">', self._pedido("GET", endereco).corpo, endereco)
        self.assertNotIn("documento-folha.css", self._pedido("GET", "/relatorios").corpo)
        self.assertEqual(self._pedido("GET", "/static/css/documento-folha.css").status, 200)

    def test_a_previa_entra_na_tela_sem_innerhtml(self):
        js = (RAIZ / "static" / "js" / "resumo-locacao.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertIn("new DOMParser().parseFromString(r.texto, 'text/html')", js)

    # ---- a prévia
    def test_a_previa_devolve_a_folha_do_documento_da_escolha_sem_baixar_nada(self):
        ids = self._dados()
        r = self._previa_em_html(ids)
        self.assertEqual(r.status, 200)
        self.assertTrue(r.cabecalhos["content-type"].startswith("text/html"))
        self.assertEqual(r.cabecalhos["cache-control"], "no-store")
        self.assertNotIn("content-disposition", r.cabecalhos)
        for trecho in ('class="df-folha"', "Contrato B-1001", "REL-B1-A", "REL-B1-B", "<span>Prévia</span>", "Soma de 1 contrato"):
            self.assertIn(trecho, r.corpo)
        self.assertNotIn("B-1002", r.corpo)
        self.assertNotIn("Ciência do cliente", r.corpo)

    def test_a_previa_diz_o_mesmo_que_o_documento_do_word(self):
        ids = self._dados()
        escolha = {"contrato": [ids["c1"], ids["c2"], ids["antigo"]], "relatorio": [ids["rel_a"], ids["rel_b"]], "antigo": [ids["solto"]], "para_o_cliente": "1"}
        previa = texto_do_html(self._previa_em_html(ids, **escolha).corpo)
        ps = [junto(p) for p in paragrafos(self._documento(ids["cliente"], contratos=escolha["contrato"], relatorios=escolha["relatorio"], antigos=escolha["antigo"], para_o_cliente="1").bytes) if junto(p)]
        faltando = [p for p in ps if p not in previa and not do_momento(p)]
        self.assertEqual(faltando, [])

    def test_a_previa_respeita_a_caixa_documento_para_o_cliente(self):
        ids = self._dados()
        self.assertIn("Ciência do cliente", self._previa_em_html(ids, para_o_cliente="1").corpo)
        self.assertNotIn("Ciência do cliente", self._previa_em_html(ids).corpo)

    def test_a_previa_nao_fica_registrada_na_atividade(self):
        ids = self._dados()
        with self.assertNoLogs("locacao", level="WARNING"):
            self.assertEqual(self._previa_em_html(ids).status, 200)

    def test_a_previa_com_escolha_que_nao_serve_volta_400_com_a_mensagem(self):
        ids = self._dados()
        casos = [({"cliente": ids["cliente"]}, "Marque pelo menos um contrato ou um relatório antigo para o resumo."),
                 ({"cliente": 999999, "contrato": [ids["c1"]]}, "Cliente não encontrado. Escolha o cliente de novo."),
                 ({"cliente": ids["cliente"], "contrato": [ids["c3"]]}, "Nenhum dos itens marcados é deste cliente. Escolha de novo."),
                 ({"contrato": [ids["c1"]]}, "Cliente não encontrado. Escolha o cliente de novo.")]
        for dados, mensagem in casos:
            r = self._pedido("POST", f"{BASE}/previa", dados)
            self.assertEqual(r.status, 400, dados)
            self.assertEqual(json.loads(r.corpo), {"erro": mensagem})

    def test_texto_digitado_sai_escapado_na_previa(self):
        perigoso = self._cliente_completo("Cliente <script>alert(1)</script> & Cia")
        antigo = self._contrato_antigo(perigoso, "Contrato <b>9</b>", "2020-01-10")
        r = self._pedido("POST", f"{BASE}/previa", {"cliente": perigoso, "contrato": [antigo]})
        self.assertEqual(r.status, 200)
        self.assertNotIn("<script>alert", r.corpo)
        self.assertNotIn("<b>9</b>", r.corpo)
        self.assertIn("Cliente &lt;script&gt;alert(1)&lt;/script&gt; &amp; Cia", r.corpo)

    # ---- o PDF
    def test_o_pdf_baixa_com_o_nome_e_o_tipo_certos(self):
        ids = self._dados()
        r = self._pedido("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"], "contrato": [ids["c1"]], "relatorio": [ids["rel_a"]]})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.cabecalhos["content-type"].startswith("application/pdf"))
        self.assertEqual(r.cabecalhos["content-disposition"], f'attachment; filename="resumo_de_locacao_construtora_busca_filhos_{date.today().isoformat()}.pdf"')
        self.assertTrue(r.bytes.startswith(b"%PDF-"))

    def test_o_pdf_fica_registrado_na_atividade_com_o_arquivo_em_pdf(self):
        ids = self._dados()
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._pedido("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"], "contrato": [ids["c1"], ids["c2"]]})
        linha = next(m for m in registro.output if "Resumo de Locação gerado" in m)
        self.assertIn("gerado por admin: cliente", linha)
        self.assertIn("2 contratos e 0 relatórios", linha)
        self.assertRegex(linha, r"arquivo resumo_de_locacao_construtora_busca_filhos_\d{4}-\d{2}-\d{2}\.pdf\.$")

    def test_o_pdf_tem_o_mesmo_conteudo_do_documento(self):
        ids = self._dados()
        conn = get_connection()
        try:
            resumo = resumo_locacao.montar_resumo(conn, ids["cliente"], [ids["c1"], ids["c2"]], [ids["rel_a"], ids["rel_b"]], [], datetime(2026, 11, 5, 14, 30))
        finally:
            conn.close()
        doc = resumo_locacao.construir_documento(resumo, None, "admin", datetime(2026, 11, 5, 14, 30))
        pdf = doc.para_pdf(comprimir=False)
        for trecho in ("B-1001", "B-1002", "REL-B1-A", "Soma de 2 contratos", fmt_moeda(self._conta(ids["c1"])[0]), fmt_moeda(self._conta(ids["c2"])[0])):
            self.assertIn(trecho.encode("cp1252"), pdf, trecho)
        self.assertEqual(doc.para_bytes()[:2], b"PK")                       # o mesmo objeto também sai em Word

    def test_o_pdf_sem_nada_marcado_volta_para_a_tela_com_aviso(self):
        ids = self._dados()
        r = self._pedido("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"]})
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Marque pelo menos um contrato", r.msg)
        self.assertIn(f"cliente={ids['cliente']}", r.local)

    def test_o_pdf_ignora_o_contrato_de_outro_cliente(self):
        ids = self._dados()
        r = self._pedido("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"], "contrato": [ids["c3"]]})
        self.assertEqual(r.status, 303)
        self.assertIn("Nenhum dos itens marcados é deste cliente", r.msg)

    def test_sem_a_biblioteca_do_pdf_o_aviso_e_claro_e_o_word_continua(self):
        ids = self._dados()
        with mock.patch("app.documento_saidas._reportlab", side_effect=BibliotecaAusente("ReportLab (PDF)")), self.assertLogs("locacao", level="ERROR"):
            r = self._pedido("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"], "contrato": [ids["c1"]]})
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("falta uma peça do programa (ReportLab (PDF))", r.msg)
        self.assertEqual(self._documento(ids["cliente"], contratos=[ids["c1"]]).status, 200)

    # ---- o login
    def test_as_rotas_novas_pedem_login(self):
        ids = self._dados()
        sem_sessao = {"Cookie": ""}
        for metodo, caminho, dados in (("GET", f"{BASE}/clientes.json?busca=construtora", None), ("POST", f"{BASE}/previa", {"cliente": ids["cliente"], "contrato": [ids["c1"]]}),
                                       ("POST", f"{BASE}/documento/pdf", {"cliente": ids["cliente"], "contrato": [ids["c1"]]})):
            r = self._pedido(metodo, caminho, dados, cabecalhos_extras=sem_sessao)
            self.assertNotEqual(r.status, 200, caminho)
            self.assertNotIn("Construtora Busca", r.corpo)
            self.assertNotIn("df-folha", r.corpo)
            self.assertFalse(r.bytes.startswith(b"%PDF"))


class TestAuditoriaDeLogica(Servidor):
    """Os erros que a conferência em massa achou no Resumo de Locação (contratos aleatórios contra a ficha) e a correção de cada um."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ids = {}

    def _previa_da_devolucao(self, loc, itens):
        """A prévia do relatório de devolução total de hoje para os itens que ainda estão fora: [(item, quantidade)] (JSON: valor e em_aberto)."""
        consulta = "&".join(f"locacao_item_id={i}&quantidade={q}&periodo=" for i, q in itens)
        return json.loads(self._pedido("GET", f"/locacoes/{loc}/relatorio/simular?tipo=devolucao_total&data_hora={datetime.now().strftime('%Y-%m-%dT%H:%M')}&{consulta}").corpo)

    def _linha(self, corpo, loc):
        return re.search(r'<tr class="rl-contrato"[^>]*>(?:(?!</tr>).)*?id="contrato-%d".*?</tr>' % loc, corpo, re.S).group(0)

    def _itens_da_tela(self, cliente, loc):
        corpo = self._pedido("GET", f"{BASE}?cliente={cliente}").corpo
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", self._linha(corpo, loc)))

    # ---- a quantidade da tela de escolha é a da ficha
    def test_a_tela_de_escolha_mostra_a_quantidade_da_ficha_com_as_remessas(self):
        cavalete, compressor = self._equipamento("Cavalete Tubular"), self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        cli = self._cliente_completo("Cliente das Remessas")
        r, loc = self._gerar(cli, [(cavalete, 5, "semana")], numero="Q-1", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertIsNotNone(loc, r.msg)
        item = self._itens(loc)[0]
        self.assertEqual(self._relatorio(loc, "remessa", "REL-Q1-A", "2026-09-03T09:00", mov=[(item, 3, "semana")]).tipo, "success")          # mais 3 peças de um item que já está no contrato
        self.assertEqual(self._relatorio(loc, "remessa", "REL-Q1-B", "2026-09-04T09:00", mov=[], novo_equipamento_id=[compressor], nova_quantidade=["2"], novo_periodo=["semana"],
                                         novo_numero_controle=[""]).tipo, "success")
        conn = get_connection()
        try:
            saldo = {s["nome"]: s["contratado"] for s in calcular_saldo_locacao(conn, loc)[0]}
        finally:
            conn.close()
        self.assertEqual(saldo, {"Cavalete Tubular": 8, "Compressor de Ar": 2})
        texto = self._itens_da_tela(cli, loc)
        self.assertIn("8 × Cavalete Tubular", texto)
        self.assertIn("2 × Compressor de Ar", texto)
        self.assertNotIn("0 ×", texto)

    def test_item_sem_nome_aparece_como_item_sem_nome_na_tela_e_no_documento(self):
        cli = self._cliente_completo("Cliente de Item Sem Nome")
        loc = self._contrato_antigo(cli, "Contrato 5", "2021-01-01", itens=(("", 4, None),))
        self.assertIn("4 × Item sem nome", self._itens_da_tela(cli, loc))
        ps = paragrafos(self._documento(cli, contratos=[loc]).bytes)
        self.assertTrue(any("4 × Item sem nome" in p for p in ps), ps)
        self.assertFalse(any(re.search(r"(^|\s)4 × ?$", p) for p in ps))

    # ---- "em atraso" é uma regra só
    def test_em_atraso_exige_prazo_vencido_e_equipamento_fora(self):
        agora = datetime(2026, 11, 5, 14, 30)
        passado, futuro = "2026-11-01 08:00", "2026-11-10 08:00"
        for situacao in ("pendente", "nao_devolvido", "devolvido_parcial"):
            self.assertTrue(resumo_locacao._em_atraso({"situacao_chave": situacao, "previsto": passado}, agora), situacao)
            self.assertFalse(resumo_locacao._em_atraso({"situacao_chave": situacao, "previsto": futuro}, agora), situacao)
            self.assertFalse(resumo_locacao._em_atraso({"situacao_chave": situacao, "previsto": ""}, agora), situacao)
            self.assertFalse(resumo_locacao._em_atraso({"situacao_chave": situacao, "previsto": None}, agora), situacao)
        for situacao in ("encerrado", "andamento", None):
            self.assertFalse(resumo_locacao._em_atraso({"situacao_chave": situacao, "previsto": passado}, agora), situacao)
        self.assertTrue(resumo_locacao._em_atraso({"situacao_chave": "pendente", "previsto": "2026-11-05 14:29"}, agora))
        self.assertFalse(resumo_locacao._em_atraso({"situacao_chave": "pendente", "previsto": "2026-11-05 14:30"}, agora))          # no minuto exato ainda não venceu

    def test_atraso_que_venceu_hoje_tem_o_aviso_e_o_quadro_concorda(self):
        agora = datetime.now()
        if agora.hour == 0 and agora.minute == 0:
            self.skipTest("no primeiro minuto do dia o prazo de meia-noite ainda não venceu")
        cavalete = self._equipamento("Cavalete Tubular")
        cli = self._cliente_completo("Cliente do Atraso de Hoje")
        r, loc = self._gerar(cli, [(cavalete, 3, "diaria")], numero="H-1", inicio=(agora - timedelta(days=1)).strftime("%Y-%m-%dT08:00"), termino=agora.strftime("%Y-%m-%dT00:00"))
        self.assertIsNotNone(loc, r.msg)
        ps = paragrafos(self._documento(cli, contratos=[loc]).bytes)
        self.assertIn(f"DEVOLUÇÃO EM ATRASO: o prazo venceu hoje ({agora:%d/%m/%Y} 00:00)", ps)
        self.assertIn("Devolução em atraso\n1 contrato", ps)
        self.assertEqual(sum(1 for p in ps if p.startswith("DEVOLUÇÃO EM ATRASO")), 1)

    def test_contrato_no_prazo_nao_tem_atraso_e_o_sistema_nao_deixa_marcar_nao_devolvido_antes_do_prazo(self):
        cavalete = self._equipamento("Cavalete Tubular")
        cli = self._cliente_completo("Cliente No Prazo")
        r, loc = self._gerar(cli, [(cavalete, 3, "semana")], numero="N-1", inicio=(datetime.now() - timedelta(days=2)).strftime("%Y-%m-%dT08:00"), termino="2030-01-01T08:00")
        self.assertIsNotNone(loc, r.msg)
        recusa = self._pedido("POST", f"/locacoes/{loc}/nao-devolvido", {})
        self.assertEqual(recusa.tipo, "danger")
        self.assertIn("O prazo do contrato ainda não venceu", recusa.msg)             # por isso um "Não devolvido" de prazo por vir não existe na prática; a conta do Resumo se protege mesmo assim
        ps = paragrafos(self._documento(cli, contratos=[loc]).bytes)
        self.assertIn("Devolução em atraso\nNenhuma", ps)
        self.assertFalse(any(p.startswith("DEVOLUÇÃO EM ATRASO") for p in ps))

    def test_o_quadro_conta_tantos_atrasos_quantos_avisos_os_contratos_trazem(self):
        agora = datetime.now()
        if agora.hour == 0 and agora.minute == 0:
            self.skipTest("no primeiro minuto do dia o prazo de meia-noite ainda não venceu")
        cavalete = self._equipamento("Cavalete Tubular")
        cli = self._cliente_completo("Cliente dos Quatro Contratos")
        _r, velho = self._gerar(cli, [(cavalete, 2, "semana")], numero="G-1", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        _r, hoje = self._gerar(cli, [(cavalete, 2, "diaria")], numero="G-2", inicio=(agora - timedelta(days=1)).strftime("%Y-%m-%dT08:00"), termino=agora.strftime("%Y-%m-%dT00:00"))
        _r, no_prazo = self._gerar(cli, [(cavalete, 2, "semana")], numero="G-3", inicio=agora.strftime("%Y-%m-%dT08:00"), termino="2030-01-01T08:00")
        _r, devolvido = self._gerar(cli, [(cavalete, 2, "semana")], numero="G-4", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(self._relatorio(devolvido, "devolucao_total", "REL-G4", "2026-09-08T08:00", mov=[(self._itens(devolvido)[0], 2, "")]).tipo, "success")
        ps = paragrafos(self._documento(cli, contratos=[velho, hoje, no_prazo, devolvido]).bytes)
        self.assertIn("Devolução em atraso\n2 contratos", ps)
        self.assertEqual(sum(1 for p in ps if p.startswith("DEVOLUÇÃO EM ATRASO")), 2)

    # ---- o valor "se voltar hoje" abaixo do combinado
    def test_a_diferenca_do_atraso_diz_a_mais_a_menos_ou_nada(self):
        diferenca = resumo_locacao._diferenca_do_atraso
        self.assertEqual(diferenca(79.2), " (R$ 79,20 a mais que o combinado, pelos dias de atraso)")
        self.assertEqual(diferenca(-257.67), " (R$ 257,67 a menos que o combinado)")
        self.assertEqual(diferenca(0), "")

    def test_a_assistencia_tecnica_nao_tira_o_equipamento_da_conta_de_hoje(self):
        comp = self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        bet = self._equipamento("Roçadeira Elétrica", tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)
        cli = self._cliente_completo("Cliente da Assistencia")
        r, loc = self._gerar(cli, [(comp, 1, "semana"), (bet, 1, "mes")], numero="E-1", inicio="2026-10-03T08:00", termino="2026-10-20T08:00")
        self.assertIsNotNone(loc, r.msg)
        i_comp, i_bet = self._itens(loc)
        self.assertEqual(self._relatorio(loc, "assistencia_tecnica", "REL-E1", "2026-10-07T10:00", mov=[(i_comp, 1, "")], causa_provavel="x", servico_realizado="y").tipo, "success")
        # o técnico conserta na obra: os dois equipamentos seguem com o cliente e os dois entram na conta de "se voltar hoje" (decisão do dono, 10/11/2026)
        previa = self._previa_da_devolucao(loc, [(i_comp, 1), (i_bet, 1)])
        valor, _pago, _pendente = self._conta(loc)
        a_mais = round(previa["valor"] - valor, 2)
        self.assertGreater(a_mais, 0)                                          # contrato vencido há semanas: os dias de atraso pesam mais que o combinado
        ps = paragrafos(self._documento(cli, contratos=[loc], relatorios=[x[0] for x in self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)]).bytes)
        texto = "\n".join(ps)
        self.assertIn(f"Se o equipamento voltar hoje: valor {fmt_moeda(previa['valor'])}; pendente {fmt_moeda(previa['em_aberto'])} ({fmt_moeda(a_mais)} a mais que o combinado, pelos dias de atraso)", texto)
        self.assertNotIn("assistência técnica não entra", texto)

    def test_valor_de_hoje_menor_por_devolucao_antecipada_diz_a_menos_sem_falar_de_assistencia(self):
        comp = self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        cli = self._cliente_completo("Cliente da Devolucao Antecipada")
        # As datas são relativas a hoje: "se voltar hoje" conta os dias de atraso, que crescem a cada dia. Com datas fixas (1 a 7/10/2026) o valor de hoje passou do combinado (781,67 contra 730,00
        # em 17/11/2026) e este teste, que é sobre devolução ANTECIPADA, passou a falhar só porque o calendário andou. Com 30 dias de distância a conta é a mesma de quando o teste foi escrito.
        inicio = datetime.now() - timedelta(days=30)
        prazo = inicio + timedelta(days=6)
        r, loc = self._gerar(cli, [(comp, 2, "mes")], numero="F-1", inicio=inicio.strftime("%Y-%m-%dT08:00"), termino=prazo.strftime("%Y-%m-%dT08:00"), frete="30")
        self.assertIsNotNone(loc, r.msg)
        item = self._itens(loc)[0]
        self.assertEqual(self._relatorio(loc, "devolucao_parcial", "REL-F1", prazo.strftime("%Y-%m-%dT09:00"), mov=[(item, 1, "")]).tipo, "success")
        previa = self._previa_da_devolucao(loc, [(item, 1)])
        realizado = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE relatorio_id IN (SELECT id FROM relatorios_devolucao WHERE locacao_id=?)", loc)
        valor = self._conta(loc)[0]
        hoje = round(realizado + previa["valor"], 2)
        self.assertLess(hoje, valor)
        rel = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        texto = texto_do_docx(self._documento(cli, contratos=[loc], relatorios=[rel]).bytes)
        self.assertIn(f"Se o equipamento voltar hoje: valor {fmt_moeda(hoje)}; pendente {fmt_moeda(previa['em_aberto'])} ({fmt_moeda(round(valor - hoje, 2))} a menos que o combinado)", texto)
        self.assertNotIn("assistência técnica não entra", texto)

    # ---- o período de um dia só
    def test_periodo_de_um_dia_so_mostra_a_data_uma_vez(self):
        self.assertEqual(resumo_locacao._intervalo("2020-01-10", "2020-01-10"), "10/01/2020")
        self.assertEqual(resumo_locacao._intervalo("2026-09-01 08:00", "2026-09-01 18:00"), "01/09/2026")
        self.assertEqual(resumo_locacao._intervalo("2026-09-01", "2026-09-16"), "01/09/2026 a 16/09/2026")
        cli = self._cliente_completo("Cliente de Um Dia Só")
        loc = self._contrato_antigo(cli, "Contrato 1", "2020-01-10")
        ps = paragrafos(self._documento(cli, contratos=[loc]).bytes)
        self.assertIn("Período\n10/01/2020", ps)
        self.assertNotIn("Período\n10/01/2020 a 10/01/2020", ps)

    # ---- entradas tortas
    def test_entradas_tortas_nunca_dao_erro_de_servidor(self):
        cavalete = self._equipamento("Cavalete Tubular")
        cli = self._cliente_completo("Cliente das Entradas Tortas")
        r, loc = self._gerar(cli, [(cavalete, 3, "semana")], numero="T-1", inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        solto = self._contrato_antigo(cli, "Relatórios 1/2", "2020-02-10", tipo="relatorio")
        tela = ["?cliente=abc", "?cliente=99999999999999999999999999", "?cliente=-5", "?cliente=0", "?busca=" + "a" * 6000, "?busca=%25", "?busca=_", "?busca=%27%22%3Cscript%3E",
                f"?cliente={cli}&inicio=2030-01-01&fim=2020-01-01", f"?cliente={cli}&inicio=2026-02-30&fim=2026-13-01", f"?cliente={cli}&inicio=abc&fim=%00", f"?cliente={cli}&busca=x"]
        for consulta in tela:
            self.assertIn(self._pedido("GET", BASE + consulta).status, (200, 303), consulta)
        for consulta in ("?busca=%25", "?busca=_", "?busca=" + "a" * 6000, "?busca=%00", "?busca=%27%22"):
            self.assertEqual(self._pedido("GET", f"{BASE}/clientes.json{consulta}").status, 200, consulta)
        casos = [{"cliente": "99999999999999999999999999", "contrato": [loc]}, {"cliente": "abc", "contrato": [loc]}, {"contrato": [loc]}, {"cliente": cli, "contrato": ["99999999999999999999999999", loc]},
                 {"cliente": cli, "contrato": ["abc", "", " ", "-1", "1.5", loc]}, {"cliente": cli, "contrato": [solto]}, {"cliente": cli, "antigo": [loc]},
                 {"cliente": cli, "contrato": [loc], "inicio": "lixo", "fim": "2026-99-99"}, {"cliente": cli, "relatorio": [1, 2, 3]}]
        for rota in ("documento", "documento/pdf", "previa"):
            for dados in casos:
                self.assertIn(self._pedido("POST", f"{BASE}/{rota}", dados).status, (200, 303, 400), (rota, dados))

    def test_nome_de_cliente_so_com_simbolos_vira_cliente_no_nome_do_arquivo(self):
        for nome, esperado in (("???", "cliente"), ("🙂🙂", "cliente"), ("João/Maria\\Silva", "joao_maria_silva"), ("..", "cliente")):
            cli = self._cliente_completo(nome)
            loc = self._contrato_antigo(cli, "Contrato 1", "2020-01-10")
            for rota, extensao in (("documento", "docx"), ("documento/pdf", "pdf")):
                r = self._pedido("POST", f"{BASE}/{rota}", {"cliente": cli, "contrato": [loc]})
                self.assertEqual(r.cabecalhos["content-disposition"], f'attachment; filename="resumo_de_locacao_{esperado}_{date.today().isoformat()}.{extensao}"', nome)


class TestConferenciaCruzada(Servidor):
    """Contratos aleatórios (semente fixa) com desconto, acréscimo, frete, acessório, remessa, troca, assistência, devolução, valor à mão, renovação e "não devolvido": cada documento diz o mesmo
    que a ficha do contrato, a soma de vários contratos é a soma das fichas e a prévia diz o mesmo que o Word. É a versão curta da conferência em massa que achou os erros da auditoria."""

    def test_contratos_aleatorios_batem_com_a_ficha(self):
        rnd = random.Random(11)
        peca = self._equipamento("Cavalete Tubular", tipo="por_peca_dia", diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)
        pacote1 = self._equipamento("Roçadeira Elétrica", tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)
        pacote2 = self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        gratis = self._equipamento("Barra Diagonal", tipo="pacote_periodo", diaria=0.0, semana=0.0, quinzena=0.0, mes=0.0)
        broca = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status) VALUES ('Broca', 'Acessórios', 'venda', 'peça', 20.0, 'disponivel') RETURNING id")[0][0]
        todos = [peca, pacote1, pacote2, gratis]
        criados, problemas = 0, []
        for grupo in range(5):
            cli, locs = self._cliente_completo(f"Cliente Cruzado {grupo}"), []
            for n in range(3):
                itens = [(e, rnd.randint(1, 12), rnd.choice(["diaria", "semana", "quinzena", "mes"])) for e in rnd.sample(todos, rnd.randint(1, 3))]
                inicio = datetime(2026, 9, 1, 8, 0) + timedelta(days=rnd.randint(0, 35))
                termino = inicio + timedelta(days=rnd.randint(2, 30))
                extra = {"desconto": str(rnd.choice([0, 10, 25.5])), "acrescimo": str(rnd.choice([0, 15])), "frete": str(rnd.choice([0, 30, 45.5]))}
                if rnd.random() < 0.4:
                    extra.update({"acessorio_id": [broca], "acessorio_qtd": [rnd.randint(1, 4)]})
                _r, loc = self._gerar(cli, itens, numero=f"X{grupo}-{n}", inicio=inicio.strftime("%Y-%m-%dT%H:%M"), termino=termino.strftime("%Y-%m-%dT%H:%M"), **extra)
                if loc is None:
                    continue
                criados += 1
                locs.append(loc)
                self._operar(rnd, loc, inicio, todos, broca)
            if locs and rnd.random() < 0.5:
                self._pedido("POST", f"/locacoes/{rnd.choice(locs)}/nao-devolvido", {})
            if locs:
                problemas += self._conferir(cli, locs)
        self.assertGreaterEqual(criados, 10)
        self.assertEqual(problemas, [])

    def _operar(self, rnd, loc, inicio, todos, broca):
        agora_op, conn = inicio, get_connection()
        try:
            for passo in range(rnd.randint(0, 4)):
                agora_op += timedelta(days=rnd.randint(0, 6), hours=rnd.randint(1, 8))
                if agora_op > datetime(2026, 11, 1, 18, 0):
                    break
                com_cliente = [s for s in calcular_saldo_locacao(conn, loc)[0] if s["em_posse"] > 0]
                quando, op = agora_op.strftime("%Y-%m-%dT%H:%M"), rnd.choice(["remessa", "remessa_acessorio", "parcial", "parcial", "troca", "assistencia", "renovar", "total"])
                manual = {"valor_manual": str(rnd.choice([55, 120.5]))} if rnd.random() < 0.15 else {}
                pago = {"valor_pago": "10"} if rnd.random() < 0.2 else {}
                numero = f"R{loc}-{passo}"
                if op == "remessa":
                    self._relatorio(loc, "remessa", numero, quando, mov=[], novo_equipamento_id=[rnd.choice(todos)], nova_quantidade=[str(rnd.randint(1, 4))], novo_periodo=[rnd.choice(["semana", "mes"])],
                                    novo_numero_controle=[""])
                elif op == "remessa_acessorio":
                    self._relatorio(loc, "remessa", numero, quando, mov=[], acessorio_id=[broca], acessorio_qtd=[rnd.randint(1, 3)])
                elif op == "renovar":
                    self._pedido("POST", f"/locacoes/{loc}/renovar", {"periodo": rnd.choice(["semana", "mes"]), "vezes": 1})
                elif com_cliente and op in ("parcial", "troca", "assistencia"):
                    s = rnd.choice(com_cliente)
                    q = rnd.randint(1, s["em_posse"])
                    if op == "parcial":
                        self._relatorio(loc, "devolucao_parcial", numero, quando, mov=[(s["item_id"], q, "")], **manual, **pago)
                    elif op == "troca":
                        self._relatorio(loc, "troca_parcial", numero, quando, mov=[(s["item_id"], q, "", rnd.choice([e for e in todos if e != s["equipamento_id"]]))], motivo="defeito")
                    else:
                        self._relatorio(loc, "assistencia_tecnica", numero, quando, mov=[(s["item_id"], q, "")], causa_provavel="x", servico_realizado="y")
                elif com_cliente and op == "total":
                    self._relatorio(loc, "devolucao_total", numero, quando, mov=[(s["item_id"], s["em_posse"], "") for s in com_cliente], **manual, **pago)
        finally:
            conn.close()

    def _conferir(self, cli, locs):
        """Tudo o que o documento (e a prévia) de `locs` diz contra o que o sistema calcula: devolve a lista de diferenças (vazia quando bate)."""
        problemas = []
        conn = get_connection()
        try:
            linhas = {l["id"]: l for l in resumo_locacao._linhas_do_cliente(conn, cli)}
            fichas = {}
            for loc in locs:
                fin = calcular_financeiro_locacao(conn, loc)
                fichas[loc] = {"valor": valor_exibicao_locacao(conn, linhas[loc]), "pago": fin["valor_pago"], "pendente": fin["valor_em_aberto"], "realizado": fin["valor_realizado"],
                               "saldo": [s["contratado"] for s in calcular_saldo_locacao(conn, loc)[0]], "situacao": linhas[loc]["situacao_efetiva"], "total": linhas[loc]["valor_total"]}
            todos_rel = [r[0] for loc in locs for r in conn.execute("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", (loc,)).fetchall()]
        finally:
            conn.close()
        # cada contrato sozinho
        for loc in locs:
            f = fichas[loc]
            rels = [x[0] for x in self._sql("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)]
            resposta = self._documento(cli, contratos=[loc], relatorios=rels)
            if resposta.status != 200:
                problemas.append((loc, "documento não saiu", resposta.status))
                continue
            ps = paragrafos(resposta.bytes)
            i = next((n for n, p in enumerate(ps) if p == "Valor do contrato" and ps[n + 1:n + 3] == ["Pago", "Pendente"]), None)
            if i is None:
                problemas.append((loc, "sem o quadro de valores"))
                continue
            for rotulo, doc_, certo in zip(("valor", "pago", "pendente"), (numero_de(x) for x in ps[i + 3:i + 6]), (f["valor"], f["pago"], f["pendente"])):
                if abs(doc_ - certo) > 0.005:
                    problemas.append((loc, f"{rotulo} do documento difere da ficha", doc_, certo))
            if "Itens do contrato" in ps:
                j = ps.index("Itens do contrato")
                k = ps.index("Valor combinado", j)
                pares = [(ps[x], ps[x + 1]) for x in range(j, k + 2, 2)]
                soma, combinado = round(sum(numero_de(v) for _t, v in pares[:-1]), 2), numero_de(pares[-1][1])
                if abs(soma - combinado) > 0.005 or abs(combinado - f["total"]) > 0.005:
                    problemas.append((loc, "a conta do contrato não fecha", soma, combinado, f["total"]))
            if f["situacao"] != "nao_devolvido" and "Relatórios deste contrato" in ps:
                cab = ps.index("Pago", ps.index("Relatórios deste contrato") + 1)
                soma_rel, n = 0.0, cab + 1
                while n + 5 < len(ps) and ps[n] != "":
                    soma_rel += numero(ps[n + 4].split("\n")[0]) or 0
                    n += 6
                if abs(soma_rel - f["realizado"]) > 0.005:
                    problemas.append((loc, "a soma dos relatórios difere do valor realizado", soma_rel, f["realizado"]))
            tela = self._pedido("GET", f"{BASE}?cliente={cli}").corpo
            linha = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.search(r'<tr class="rl-contrato"[^>]*>(?:(?!</tr>).)*?id="contrato-%d".*?</tr>' % loc, tela, re.S).group(0)))
            if fmt_moeda(f["valor"]) not in linha or re.search(r"(^|[ ,])0 ×", linha):
                problemas.append((loc, "a tela de escolha difere da ficha", linha[-160:]))
        # os contratos juntos
        resposta = self._documento(cli, contratos=locs, relatorios=todos_rel)
        ps = paragrafos(resposta.bytes)
        quadro = {p.split("\n")[0]: p.split("\n")[1] for p in ps if "\n" in p and p.split("\n")[0] in ("Contratos", "Devolução em atraso", "Valor dos contratos", "Pago", "Pendente")}
        for rotulo, chave in (("Valor dos contratos", "valor"), ("Pago", "pago"), ("Pendente", "pendente")):
            certo = round(sum(fichas[loc][chave] for loc in locs), 2)
            if abs(numero_de(quadro[rotulo]) - certo) > 0.011:
                problemas.append((locs, f"o quadro difere da soma das fichas: {rotulo}", quadro[rotulo], certo))
        esperado = plural(len(locs), "contrato", "contratos") + (f" e {plural(len(todos_rel), 'relatório', 'relatórios')}" if todos_rel else "")
        if quadro["Contratos"] != esperado:
            problemas.append((locs, "contagem do quadro", quadro["Contratos"], esperado))
        avisos = sum(1 for p in ps if p.startswith("DEVOLUÇÃO EM ATRASO"))
        atrasos = 0 if quadro["Devolução em atraso"] == "Nenhuma" else int(quadro["Devolução em atraso"].split()[0])
        if avisos != atrasos:
            problemas.append((locs, "o quadro conta mais ou menos atrasos que os avisos", atrasos, avisos))
        soma = next(n for n, p in enumerate(ps) if p.startswith("Soma de "))
        for doc_, chave in zip((numero_de(x) for x in ps[soma + 1:soma + 4]), ("valor", "pago", "pendente")):
            if abs(doc_ - sum(fichas[loc][chave] for loc in locs)) > 0.011:
                problemas.append((locs, f"a soma final difere das fichas: {chave}", doc_))
        # a prévia diz o mesmo que o Word
        previa = texto_do_html(self._pedido("POST", f"{BASE}/previa", {"cliente": cli, "contrato": locs, "relatorio": todos_rel}).corpo)
        faltando = [junto(p) for p in ps if junto(p) and junto(p) not in previa and not do_momento(p)]
        if faltando:
            problemas.append((locs, "a prévia não diz o que o Word diz", faltando[:3]))
        return problemas


if __name__ == "__main__":
    unittest.main()
