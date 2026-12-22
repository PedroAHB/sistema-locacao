"""UI-14 a UI-18 do plano da interface (22/12/2026): as listas (Contratos, Clientes, Contas e caixa, Equipamentos) viram cartões num quadro estreito, sem perder o nome de cada informação nem a ordenação;
os filtros se recolhem no celular; Contas a receber mostra o contrato uma vez só e guarda o formulário atrás de um botão; no relatório que rola de lado a primeira coluna fica parada.

Rodar com:
    python -m unittest tests.test_listas_em_cartoes
"""
import json
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
SEM_NOME = ("cartao-titulo", "cartao-valor", "cartao-linha", "celula-vazia", "actions", "table-empty")      # o nome e o valor se explicam sozinhos, a célula vazia não aparece no cartão


def _dia(n):
    return f"{(date.today() + timedelta(days=n)).isoformat()}T08:00"


class ComDados(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eu = cls("runTest")
        eu.runTest = lambda: None
        cls.equip = eu._equipamento(nome="Betoneira de teste", tipo="unidade")
        cls.cli = eu._cliente("Cliente dos cartões")
        r, cls.loc = eu._gerar(cls.cli, [(cls.equip, 1, "semana")], inicio=_dia(-2), termino=_dia(5))
        assert cls.loc, r.msg
        cls.numero = eu._um("SELECT numero_contrato FROM locacoes WHERE id=?", cls.loc)
        eu._sql("INSERT INTO contas_pagar (descricao, valor, vencimento, status) VALUES ('Conta sem fornecedor', 50, '2026-10-10', 'aberto')")
        eu._sql("INSERT INTO movimentacoes (tipo, valor, data) VALUES ('entrada', 10, '2026-10-10')")
        eu._sql("INSERT INTO equipamentos (nome, tipo_negocio, preco_venda) VALUES ('Broca de teste', 'venda', 12.5)")

    def runTest(self):
        pass

    def _linhas(self, corpo):
        tabelas = re.findall(r'<table class="tabela-cartao cartao-compacto[^"]*">.*?<tbody>(.*?)</tbody>', corpo, re.S)
        return [re.findall(r"<td([^>]*)>(.*?)</td>", tr, re.S) for t in tabelas for tr in re.findall(r"<tr>(.*?)</tr>", t, re.S)]


class TestOsCartoesDasListas(ComDados):
    TELAS = ("/locacoes", "/clientes", "/equipamentos", "/financeiro?tab=receber", "/financeiro?tab=pagar", "/financeiro?tab=movimentacoes")

    def test_no_cartao_toda_informacao_tem_nome_e_ha_um_titulo_so(self):
        """O cabeçalho da tabela some no cartão: sem o `data-rotulo` a pessoa (e o leitor de tela) veria "2" sem saber o que é."""
        for tela in self.TELAS:
            linhas = self._linhas(self._pedido("GET", tela).corpo)
            self.assertTrue(linhas, tela)
            for celulas in linhas:
                with self.subTest(tela=tela, linha=re.sub(r"<[^>]+>|\s+", " ", celulas[0][1])):
                    self.assertEqual(sum("cartao-titulo" in a for a, _ in celulas), 1)
                    soltas = [a or c for a, c in celulas if "data-rotulo=" not in a and not any(x in a for x in SEM_NOME) and "cortesia" not in c.lower()]
                    self.assertEqual(soltas, [])

    def test_a_celula_so_fica_de_fora_do_cartao_quando_nao_tem_nada(self):
        for tela in self.TELAS:
            for celulas in self._linhas(self._pedido("GET", tela).corpo):
                for atributos, conteudo in celulas:
                    if "celula-vazia" in atributos:
                        self.assertIn(re.sub(r"<[^>]+>|\s+", "", conteudo), ("", "—"), tela)

    def test_a_lista_continua_ordenavel_no_cartao(self):
        self.assertRegex(CSS, r'\.cartao-compacto thead:has\(\.th-sort\)\{display:block;')
        self.assertIn(".table-wrap .cartao-compacto thead th:has(.th-sort){display:block;", CSS)
        self.assertGreaterEqual(self._pedido("GET", "/locacoes").corpo.count('class="th-sort"'), 4)

    def test_no_papel_continua_tabela(self):
        antes_do_papel = CSS.split("@media print{")[0]
        self.assertEqual(CSS.count(".cartao-compacto"), antes_do_papel.count(".cartao-compacto"))
        self.assertLess(CSS.index("@media screen{"), CSS.index("@container quadro-de-cartoes"))


class TestMaisFiltros(ComDados):
    def _caixa(self, endereco):
        """(aberta?, o que há dentro da caixa, o formulário sem ela)."""
        form = re.search(r'<form class="filter-bar".*?</form>', self._pedido("GET", endereco).corpo, re.S).group(0)
        caixa = re.search(r'<details class="mais-filtros"( open)?>(.*?)</details>', form, re.S)
        return bool(caixa.group(1)), caixa.group(2), form.replace(caixa.group(0), "")

    def test_sem_filtro_a_caixa_vem_fechada_e_a_busca_fica_fora_dela(self):
        for tela, busca in (("/locacoes", "q"), ("/financeiro?tab=receber", "q_receber"), ("/financeiro?tab=pagar", "q_pagar"), ("/manutencao/os", "q"), ("/config/atividade", "busca"),
                            ("/relatorios/clientes", "busca"), ("/relatorios/locacoes", "cliente")):
            with self.subTest(tela=tela):
                aberta, dentro, fora = self._caixa(tela)
                self.assertFalse(aberta)
                self.assertIn(f'name="{busca}"', fora)
                self.assertIn('type="submit"', fora)
                self.assertNotIn(f'name="{busca}"', dentro)
                self.assertIn("<select", dentro)

    def test_com_um_filtro_ligado_a_caixa_ja_vem_aberta(self):
        for tela in ("/locacoes?obra=Rua", "/locacoes?periodo=mes", "/locacoes?status_operacional=andamento", "/locacoes?status_financeiro=pago", "/locacoes?origem=sistema",
                     "/financeiro?tab=receber&status_receber=pago", "/financeiro?tab=receber&periodo_receber=mes", "/financeiro?tab=pagar&status_pagar=pago", "/manutencao/os?status=todas",
                     "/manutencao/os?prioridade=alta", "/config/atividade?periodo=mes", "/relatorios/clientes?situacao=inativos", "/relatorios/locacoes?pagamento=pago"):
            with self.subTest(tela=tela):
                self.assertTrue(self._caixa(tela)[0])

    def test_so_a_busca_nao_abre_a_caixa(self):
        self.assertFalse(self._caixa("/locacoes?q=abc")[0])
        self.assertFalse(self._caixa("/relatorios/clientes?busca=abc")[0])

    def test_no_computador_os_campos_ficam_na_barra_e_o_botao_da_caixa_some(self):
        regra = CSS.split("@supports selector(::details-content){")[1].split("\n}\n")[0]
        self.assertIn("@media (min-width:701px)", regra)
        self.assertIn(".mais-filtros > summary{display:none;}", regra)


class TestContasAReceber(ComDados):
    def _celula(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber").corpo
        (celula,) = [c for linha in self._linhas(corpo) for a, c in linha if "cartao-linha" in a and f'href="/locacoes/{self.loc}"' in c]
        return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"\{#.*?#\}", "", celula)).split()), celula

    def test_o_contrato_aparece_uma_vez_so_como_plaqueta(self):
        texto, celula = self._celula()
        self.assertEqual(texto, f"Contrato {self.numero} Conta automática")
        self.assertIn(f'<a class="plaqueta" href="/locacoes/{self.loc}">{self.numero}</a>', celula)

    def test_o_que_a_descricao_tem_a_mais_continua_na_tela(self):
        antiga = self._um("SELECT descricao FROM contas_receber WHERE locacao_id=?", self.loc)
        try:
            for descricao, esperado in ((f"Contrato {self.numero} — saldo", f"Contrato {self.numero} — saldo Conta automática"),
                                        ("Frete da obra", f"Frete da obra Contrato {self.numero} Conta automática"), (None, f"Contrato {self.numero} Conta automática")):
                self._sql("UPDATE contas_receber SET descricao=? WHERE locacao_id=?", descricao, self.loc)
                self.assertEqual(self._celula()[0], esperado)
        finally:
            self._sql("UPDATE contas_receber SET descricao=? WHERE locacao_id=?", antiga, self.loc)

    def test_o_formulario_vem_fechado_e_abre_para_o_contrato_escolhido(self):
        self.assertRegex(self._pedido("GET", "/financeiro?tab=receber").corpo, r'<details class="card so-na-tela nova-conta" id="nova-conta-a-receber">')
        self.assertRegex(self._pedido("GET", f"/financeiro?tab=receber&locacao_id={self.loc}").corpo, r'id="nova-conta-a-receber" open>')

    @precisa_de_node
    def test_depois_de_uma_recusa_o_formulario_abre_com_o_que_foi_digitado(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": "999999", "descricao": "Frete extra", "valor": "10", "vencimento": "2026-12-01"})
        corpo = self._pedido("GET", r.local).corpo
        self.assertIn("flash danger", corpo)
        guardado = {"pagina": "/financeiro", "action": "/financeiro/receber/novo", "quando": 4102444800000,
                    "campos": [{"k": "descricao", "i": 0, "v": "Frete extra", "c": None}, {"k": "valor", "i": 0, "v": "10", "c": None}]}
        r = rodar_na_tela(corpo, """
          const caixa = document.getElementById('nova-conta-a-receber');
          return {aberta: caixa.open, descricao: document.getElementById('receber-descricao').value, valor: document.getElementById('receber-valor').value};
        """, url="http://127.0.0.1:8740/financeiro?tab=receber",
                          opcoes={"referrer": "http://127.0.0.1:8740/financeiro?tab=receber", "sessionStorage": {"locacao_ultimo_envio": json.dumps(guardado)}})
        self.assertEqual(r, {"aberta": True, "descricao": "Frete extra", "valor": "10"})


class TestRelatorioComAPrimeiraColunaParada(ComDados):
    def test_a_primeira_coluna_fica_parada_com_fundo_solido(self):
        self.assertIn('<table class="tabela-relatorio">', self._pedido("GET", "/relatorios/clientes").corpo)
        regra = re.search(r"\.tabela-relatorio tr > :first-child:not\(\.table-empty\)\{([^}]*)\}", CSS).group(1)
        self.assertIn("position:sticky; left:0;", regra)
        self.assertIn(", var(--surface);", regra)                         # a cor de baixo é a do cartão, sólida: o texto que passa por trás não aparece

    def test_o_titulo_da_coluna_de_numero_pode_quebrar_em_duas_linhas(self):
        """A regra geral `.table-wrap th.num{white-space:nowrap}` é mais forte que uma classe só: sem o `.table-wrap` na frente, os títulos de Equipamentos ficavam um em cima do outro até 1366 px."""
        self.assertIn(".table-wrap .tabela-cartao thead th, .table-wrap .tabela-relatorio thead th{white-space:normal;", CSS)


if __name__ == "__main__":
    unittest.main()
