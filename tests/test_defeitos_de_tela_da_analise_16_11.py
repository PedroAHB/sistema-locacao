"""Testes dos defeitos de tela DEF-02 a DEF-07 da análise do frontend de 16/11/2026 (o DEF-01, a agenda do Dashboard, está em tests/test_agenda_do_dia.py).

Cada defeito foi medido no navegador antes de ser consertado (os números estão em cada classe); aqui ficam as regras que impedem a volta:
- DEF-02: no celular a barra azul do topo crescia de 76 para 220 px nas telas curtas (a casca da página não dizia como dividir a sobra de altura);
- DEF-03: no celular as tabelas "Valor contratado" e "Valor calculado" do relatório ficavam com 276 px e 7 colunas ilegíveis; agora cada equipamento vira um bloco;
- DEF-04: a Fila de revisão rolava de lado a 320 e a 360 px (uma grade exigia colunas de 340 px);
- DEF-05: o valor do indicador cortava a partir de R$ 1 milhão (a conta da letra supunha 13 caracteres);
- DEF-06: uma palavra muito longa no nome do cliente estourava a ficha (1.616 px de largura em todas as telas);
- DEF-07: a tabela de unidades do equipamento tinha 1.214 px dentro de um cartão menor e os botões ficavam atrás da rolagem.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real. As medidas em pixels foram feitas à parte, no navegador, com um banco de ensaio.

Rodar com:
    python -m unittest tests.test_defeitos_de_tela_da_analise_16_11
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")                   # read_text já troca CRLF por LF
JS_DO_RELATORIO = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")


def bloco(css, abertura):
    """O texto de dentro de TODOS os blocos que abrem com `abertura` (ex.: "@media (max-width:900px)"; o CSS tem vários blocos iguais), com as chaves em par, um depois do outro."""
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


class TestDef02BarraDoTopoNoCelular(unittest.TestCase):
    """Medido a 390 x 844 em Fornecedores (poucos itens): a barra azul do topo tinha 220 px; em Clientes, que é longa, 76. A casca (`.shell`) tem altura mínima de uma tela e, sem dizer
    como dividir a sobra, repartia o espaço igualmente entre a barra e o conteúdo."""

    def test_a_barra_fica_com_a_altura_do_conteudo_e_a_sobra_vai_para_o_conteudo(self):
        celular = bloco(CSS, "@media (max-width:900px)")
        self.assertIn(".shell{grid-template-columns:1fr; grid-template-rows:auto 1fr;}", celular)


class TestDef04NenhumaGradeExigeColunaMaiorQueATela(unittest.TestCase):
    """Medido: a Fila de revisão ficava com 381 px de largura (rolava de lado) em celular de 320 e de 360 px: o quadro "Por onde começar" pedia colunas de 340 px."""

    def test_toda_grade_com_coluna_minima_grande_usa_min_com_100_por_cento(self):
        sem_protecao = []
        for achado in re.finditer(r"minmax\(\s*(min\(100%,\s*)?(\d+)px", CSS):
            if int(achado.group(2)) >= 300 and not achado.group(1):
                sem_protecao.append(CSS[max(0, achado.start() - 60): achado.end() + 20].replace("\n", " "))
        self.assertEqual(sem_protecao, [], "uma grade pede coluna de 300 px ou mais sem `min(100%, ...)`: numa tela de 320 px a página rola de lado")

    def test_a_grade_do_guia_da_fila_usa_min_com_100_por_cento(self):
        self.assertRegex(CSS, r"\.fila-grupos\{display:grid; grid-template-columns:repeat\(auto-fit, minmax\(min\(100%, 340px\), 1fr\)\)")


class TestDef06NomeLongoNaoEstouraAFicha(BaseComServidor):
    """Medido: com um nome de 120 letras sem espaço a ficha do cliente ficava com 1.616 a 1.880 px de largura em todas as larguras (o título não quebrava)."""

    def test_o_titulo_da_pagina_quebra_palavra_muito_longa(self):
        self.assertRegex(CSS, r"\.page-head h1\{[^}]*overflow-wrap:anywhere;")

    def test_o_nome_longo_fica_no_titulo_que_a_regra_alcanca(self):
        """A regra é `.page-head h1`: o nome tem de continuar sendo o `<h1>` do cabeçalho da ficha. (A classe `.cabecalho-texto` não serve aqui: ela alinha os botões no topo e mudaria o desenho.)"""
        cliente = self._cliente("M" + "x" * 119)
        corpo = self._pedido("GET", f"/clientes/{cliente}").corpo
        self.assertRegex(corpo, r'<div class="page-head">\s*<div>\s*<h1>M' + "x" * 119 + r"</h1>")


class TestDef05IndicadorComValorGrande(BaseComServidor):
    """Medido: "R$ 1.277.690,67" (15 caracteres) precisa de 184 a 229 px e a caixa do indicador tem 156 a 207 px (janelas de 1280 a 1536): o fim do número sumia. A conta da letra
    supunha 13 caracteres ("R$ 159.437,99"). Agora o modelo marca o valor comprido (`v-longo` de 14 a 16 caracteres, `v-muito-longo` de 17 em diante) e a letra encolhe mais."""

    def _kpis(self, caminho):
        corpo = self._pedido("GET", caminho).corpo
        return re.findall(r'<div class="v([^"]*)">([^<]*)</div>', corpo)

    def test_o_css_tem_as_duas_faixas_com_letra_cada_vez_menor(self):
        comum = re.search(r"\.kpi \.v\{[^}]*calc\(\(100cqw \+ 8px\) / ([\d.]+)\)", CSS)
        longo = re.search(r"\.kpi \.v\.v-longo\{font-size:clamp\(12px, calc\(\(100cqw \+ 8px\) / ([\d.]+)\), var\(--kpi-max, var\(--fs-kpi\)\)\);\}", CSS)
        muito = re.search(r"\.kpi \.v\.v-muito-longo\{font-size:clamp\(12px, calc\(\(100cqw \+ 8px\) / ([\d.]+)\), var\(--kpi-max, var\(--fs-kpi\)\)\);\}", CSS)
        self.assertTrue(comum and longo and muito, "faltam as regras do valor comprido")
        self.assertLess(float(comum.group(1)), float(longo.group(1)))
        self.assertLess(float(longo.group(1)), float(muito.group(1)))

    def test_a_classe_acompanha_o_tamanho_do_texto_no_financeiro_e_no_dashboard(self):
        self._sql("DELETE FROM contas_receber")
        cli = self._cliente()
        for valor, esperado in (("1250000.00", " v-longo"), ("123456789.01", " v-muito-longo"), ("159437.99", "")):
            self._sql("DELETE FROM contas_receber")
            # direto no banco: o formulário recusa um valor de 9 dígitos, mas o total de muitos contratos e contas pode chegar lá
            self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'grande', ?, '2030-01-01', 'aberto')", cli, float(valor))
            achados = [(classe, texto) for classe, texto in self._kpis("/financeiro") if texto.startswith("R$")]
            self.assertTrue(achados, "o Financeiro não mostra nenhum indicador em reais")
            for classe, texto in achados:
                esperado_do_texto = " v-muito-longo" if len(texto) >= 17 else (" v-longo" if len(texto) >= 14 else "")
                self.assertEqual(classe, esperado_do_texto, f"{texto!r} ({len(texto)} caracteres)")
            self.assertIn(esperado, [c for c, _t in achados], valor)

    def test_o_dashboard_e_a_ficha_do_cliente_usam_a_mesma_regra(self):
        for caminho in ("/", f"/clientes/{self._cliente()}"):
            for classe, texto in self._kpis(caminho):
                if texto.startswith("R$"):
                    esperado = " v-muito-longo" if len(texto) >= 17 else (" v-longo" if len(texto) >= 14 else "")
                    self.assertEqual(classe, esperado, f"{caminho}: {texto!r}")

    def test_nenhum_modelo_escreve_a_div_do_valor_em_reais_sem_a_regra(self):
        """O valor em reais de um indicador passa pelo macro `valor_do_indicador`; escrever `<div class="v">{{ x|moeda }}</div>` direto esqueceria a faixa do valor comprido."""
        sem_regra = []
        for modelo in sorted((RAIZ / "app" / "templates").glob("*.html")):
            linhas = modelo.read_text(encoding="utf-8").splitlines()
            for n, linha in enumerate(linhas, 1):
                contexto = "\n".join(linhas[max(0, n - 3): n])             # a linha e as duas de cima: o `<div class="kpi">` pode estar na linha anterior
                if re.search(r'<div class="v">\{\{[^}]*\|moeda\s*\}\}</div>', linha) and re.search(r'class="kpi[ "]', contexto):          # `.manut-kpi` e `.calc-total` são outras peças
                    sem_regra.append(f"{modelo.name}:{n}")
        self.assertEqual(sem_regra, [])

    def test_os_modelos_dos_indicadores_importam_o_macro(self):
        for nome in ("dashboard", "financeiro", "clientes_detalhe", "equipamentos_form", "locacoes_detalhe"):
            modelo = (RAIZ / "app" / "templates" / f"{nome}.html").read_text(encoding="utf-8")
            self.assertIn('{% from "_indicador.html" import valor_do_indicador %}', modelo, nome)
            self.assertIn("valor_do_indicador(", modelo.split('import valor_do_indicador %}', 1)[1], nome)


class TestDef07UnidadesDoEquipamento(BaseComServidor):
    """Medido: a tabela de unidades tinha 1.214 px (a 1440 o cartão tem 1.105): os botões Editar, Inativar e Excluir ficavam atrás da rolagem. As ações eram uma grade fixa de 392 px
    e a linha de "adicionar unidade" espalhava os campos pelas colunas. Agora as ações quebram em linhas e a unidade nova tem um formulário embaixo da tabela."""

    def setUp(self):
        self.equip = self._equipamento()
        r = self._pedido("POST", f"/equipamentos/{self.equip}/unidades/novo", {"patrimonio": f"P-{self._n()}", "observacoes": "", "horimetro_ativo": "1", "horimetro_inicial": "10"})
        self.assertEqual(r.status, 303, r.local)
        self.corpo = self._pedido("GET", f"/equipamentos/{self.equip}/editar").corpo

    def test_as_acoes_da_unidade_quebram_em_linhas(self):
        regra = re.search(r"\.acoes-unidade\{([^}]*)\}", CSS).group(1)
        self.assertIn("display:flex", regra)
        self.assertIn("flex-wrap:wrap", regra)
        self.assertNotIn("grid-template-columns:136px", CSS)

    def test_a_unidade_nova_tem_um_formulario_embaixo_da_tabela(self):
        self.assertNotIn("linha-nova-unidade", self.corpo)
        formulario = re.search(r'<form id="form-nova-unidade"[^>]*>(.*?)</form>', self.corpo, re.S)
        self.assertIsNotNone(formulario, "o formulário da unidade nova sumiu")
        for campo in ('name="patrimonio"', 'name="observacoes"', 'name="horimetro_inicial"', 'id="chk-horimetro-nova"', 'id="btn-horimetro-nova"', "+ Adicionar unidade"):
            self.assertIn(campo, formulario.group(1), campo)

    def test_o_formulario_novo_vem_depois_da_tabela(self):
        self.assertLess(self.corpo.index("</table>"), self.corpo.index('id="form-nova-unidade"'))

    def test_os_campos_da_unidade_nova_tem_rotulo_visivel(self):
        formulario = re.search(r'<form id="form-nova-unidade"[^>]*>(.*?)</form>', self.corpo, re.S).group(1)
        self.assertRegex(formulario, r'<label for="campo-patrimonio-novo">Nº de patrimônio')
        self.assertRegex(formulario, r'<label for="campo-observacoes-novo">Observações')

    def test_o_botao_de_adicionar_continua_gravando_a_unidade(self):
        r = self._pedido("POST", f"/equipamentos/{self.equip}/unidades/novo", {"patrimonio": f"Q-{self._n()}", "observacoes": "nova", "horimetro_ativo": "", "horimetro_inicial": ""})
        self.assertEqual(r.status, 303)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE equipamento_id=?", self.equip), 2)


class TestDef03TabelasDeValorDoRelatorio(BaseComServidor):
    """Medido a 390 px: "Valor contratado" e "Valor calculado" ficavam presas em 276 px com 7 colunas (a menor com 39 px; "Equipamento" quebrava em "Equi / pam / ento"). No celular cada
    equipamento vira um bloco: o nome em cima e, embaixo, cada valor com o seu rótulo (os valores em branco, "—", somem)."""

    ROTULOS = ["Valor", "Período", "Desconto (R$)", "Acréscimo (R$)", "Frete (R$)", "Total"]

    def setUp(self):
        cli = self._cliente()
        eq, eq2 = self._equipamento(nome=f"Cavalete {self._n()}"), self._equipamento(nome=f"Roçadeira {self._n()}")
        # dois equipamentos: desconto, acréscimo e frete só aparecem na primeira linha, e a segunda fica com "—" nas três (é o que o teste da célula em branco precisa ver)
        r, self.loc = self._gerar(cli, [(eq, 3, "diaria"), (eq2, 2, "semana")], numero=f"T-{self._n()}", frete="20", desconto="1")
        self.assertIsNotNone(self.loc, r.msg)
        corpo = self._pedido("GET", f"/locacoes/{self.loc}/relatorio/novo").corpo
        self.tabela = re.search(r'<table class="tabela-igual-espacada">(.*?)</table>', corpo, re.S).group(1)

    def _linhas(self):
        return [re.findall(r"<td([^>]*)>(.*?)</td>", l, re.S) for l in re.findall(r"<tr[^>]*>(.*?)</tr>", re.search(r"<tbody>(.*?)</tbody>", self.tabela, re.S).group(1), re.S)]

    def test_cada_celula_de_valor_traz_o_rotulo_da_sua_coluna(self):
        for linha in self._linhas():
            self.assertEqual([re.search(r'data-rotulo="([^"]*)"', atributos).group(1) for atributos, _t in linha[1:]], self.ROTULOS)

    def test_a_celula_em_branco_e_marcada_para_sumir_no_celular(self):
        for linha in self._linhas():
            for atributos, texto in linha[1:]:
                self.assertEqual("celula-vazia" in atributos, texto.strip() == "—", (atributos, texto))

    def test_o_css_do_celular_empilha_cada_linha_em_um_bloco(self):
        celular = bloco(CSS, "@media (max-width:700px)")
        for trecho in (".tabela-igual-espacada thead{display:none;}", ".tabela-igual-espacada td::before{content:attr(data-rotulo);", ".tabela-igual-espacada td.celula-vazia{display:none;}",
                       ".tabela-igual-espacada tr[hidden]{display:none;}"):          # sem esta, o `display:block` da linha vence o atributo hidden e "Preencha a quantidade..." aparece junto com o cálculo
            self.assertIn(trecho, celular)
        self.assertRegex(celular, r"\.tabela-igual-espacada, \.tabela-igual-espacada tbody, \.tabela-igual-espacada tr\{display:block; width:100%;")

    def test_a_linha_montada_pelo_script_leva_os_mesmos_rotulos(self):
        """A tabela "Valor calculado" é montada pelo `relatorio-novo.js`: as células dela precisam dos mesmos rótulos e da marca de "em branco"."""
        for rotulo in ("Valor", "Período", "Total"):
            self.assertIn(f'data-rotulo="{rotulo}"', JS_DO_RELATORIO)
        for rotulo in ("Desconto (R$)", "Acréscimo (R$)", "Frete (R$)", "Acessórios (R$)"):
            self.assertIn(f"'{rotulo}'", JS_DO_RELATORIO)                      # passados à `celulaExtra`
        self.assertIn("(v ? '' : ' celula-vazia')", JS_DO_RELATORIO)                                         # a célula extra em branco some
        self.assertIn("""(NOMES_PERIODO_TABELA[it.periodo] ? '' : ' class="celula-vazia"')""", JS_DO_RELATORIO)      # e o período em branco também


if __name__ == "__main__":
    unittest.main()
