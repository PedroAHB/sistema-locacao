"""Testes do equipamento em CORTESIA e do formulário de preços em 4 colunas (pedido do dono em 12/10/2026).

- Os quatro preços de locação em 0 (diária, semana, quinzena e mês) são um equipamento em cortesia: não é cobrado e só entra nos contratos para controlar a quantidade.
  Misturar 0 com preço continua recusado (um período de graça por engano) e em branco não vale: é campo não preenchido.
- A lista de Equipamentos escreve "Cortesia — não cobrado" no lugar dos quatro R$ 0,00; a Calculadora e a Remessa escrevem "(cortesia)" ao lado do nome.
- A explicação da cobrança diz "cortesia (equipamento sem cobrança)" em vez de "sem preço cadastrado".
- Os preços ficam numa linha só, em 4 colunas (2 em tela média, 1 no celular), na tela de equipamento novo e na de edição.

Sobe o sistema inteiro com um banco temporário (e funções soltas, sem banco). Nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import equipamento_em_cortesia, valor_por_dias
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
ZERADOS = {"preco_diaria": 0, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": 0}


class TestFuncoes(unittest.TestCase):
    def test_equipamento_em_cortesia(self):
        self.assertTrue(equipamento_em_cortesia({"tipo_negocio": "locacao", **ZERADOS}))
        self.assertTrue(equipamento_em_cortesia({"tipo_negocio": "locacao", "preco_diaria": 0.0, "preco_semana": 0.0, "preco_quinzena": 0.0, "preco_mes": 0.0}))
        self.assertFalse(equipamento_em_cortesia({"tipo_negocio": "locacao", **ZERADOS, "preco_mes": 10}))            # um preço só: não é cortesia
        self.assertFalse(equipamento_em_cortesia({"tipo_negocio": "locacao", **ZERADOS, "preco_mes": None}))          # sem preço cadastrado não é cortesia
        self.assertFalse(equipamento_em_cortesia({"tipo_negocio": "venda", **ZERADOS}))                             # acessório tem o preço dele
        self.assertFalse(equipamento_em_cortesia({"nome": "linha sem as colunas do catálogo"}))

    def test_a_explicacao_da_cobranca_diz_cortesia(self):
        valor, texto = valor_por_dias({"tipo_precificacao": "pacote_periodo", **ZERADOS}, 3, 5)
        self.assertEqual((valor, texto), (0.0, "cortesia (equipamento sem cobrança)"))
        valor, texto = valor_por_dias({"tipo_precificacao": "pacote_periodo", "preco_diaria": None, "preco_semana": None, "preco_quinzena": None, "preco_mes": None}, 3, 5)
        self.assertEqual((valor, texto), (0.0, "sem preço cadastrado"))                                                 # sem preço de verdade continua avisando
        valor, _ = valor_por_dias({"tipo_precificacao": "pacote_periodo", "preco_diaria": 10, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": 0}, 1, 3)
        self.assertEqual(valor, 30.0)                                                                                # 3 diárias: um período em 0 continua valendo como "não oferecido"


class TestTelas(BaseComServidor):
    def _cortesia(self, nome="Escora de cortesia"):
        r = self._pedido("POST", "/equipamentos/novo", {"nome": f"{nome} {self._n()}", "categoria": "Cavaletes", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo",
                                                          "unidade": "peça", "preco_diaria": "0", "preco_semana": "0", "preco_quinzena": "0", "preco_mes": "0",
                                                          "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""})
        self.assertEqual((r.tipo, r.msg), ("success", "Equipamento cadastrado."))
        return self._sql("SELECT id, nome FROM equipamentos ORDER BY id DESC LIMIT 1")[0]

    # ---------------------------------------------------------------- o formulário
    def test_os_precos_ficam_numa_linha_de_quatro_colunas(self):
        corpo = self._pedido("GET", "/equipamentos/novo").corpo
        bloco = corpo.split('id="bloco-preco-locacao"')[1].split("</form>")[0]
        self.assertIn('class="form-grid cols-4"', bloco)
        for id_ in ("campo-preco-diaria", "campo-preco-semana", "campo-preco-quinzena", "campo-preco-mes"):
            self.assertEqual(bloco.count(f'id="{id_}"'), 1)
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8").replace(" ", "")
        self.assertIn(".form-grid.cols-4{grid-template-columns:repeat(4,1fr);}", css)
        self.assertIn("@media(max-width:700px){.form-grid,.form-grid.cols-3,.form-grid.cols-4{grid-template-columns:1fr;}}", css)             # celular: um embaixo do outro
        self.assertIn("@media(min-width:701px)and(max-width:900px){.form-grid.cols-3,.form-grid.cols-4{grid-template-columns:repeat(2,1fr);}}", css)   # tela média: 2 + 2

    def test_a_tela_de_edicao_tambem_usa_quatro_colunas_e_o_zero_volta_preenchido(self):
        equip = self._cortesia()
        corpo = self._pedido("GET", f"/equipamentos/{equip[0]}/editar").corpo
        bloco = corpo.split('id="bloco-preco-locacao"')[1].split("</form>")[0]
        self.assertIn('class="form-grid cols-4"', bloco)
        for id_ in ("campo-preco-diaria", "campo-preco-semana", "campo-preco-quinzena", "campo-preco-mes"):
            campo = re.search(rf'<input id="{id_}"[^>]*>', bloco).group(0)
            self.assertIn('value="0.0"', campo)                 # o 0 volta no campo: sem isso o "obrigatório" travaria o salvamento da edição
            self.assertRegex(campo, r"\brequired\b")

    def test_mensagem_de_ajuda_explica_o_zero(self):
        corpo = self._pedido("GET", "/equipamentos/novo").corpo
        self.assertIn("coloque 0 nos quatro", corpo)

    # ---------------------------------------------------------------- a lista, a Calculadora e a Remessa
    def test_a_lista_marca_a_cortesia_no_lugar_dos_quatro_zeros(self):
        equip = self._cortesia("Lista de cortesia")
        normal = self._equipamento(nome=f"Lista normal {self._n()}")
        corpo = self._pedido("GET", "/equipamentos").corpo
        linha = corpo.split(equip[1])[1].split("</tr>")[0]
        self.assertIn("Cortesia — não cobrado", linha)
        self.assertIn('colspan="4"', linha)
        self.assertNotIn("R$ 0,00", linha)
        nome_normal = self._um("SELECT nome FROM equipamentos WHERE id=?", normal)
        linha_normal = corpo.split(nome_normal)[1].split("</tr>")[0]
        self.assertNotIn("Cortesia", linha_normal)
        self.assertIn("R$ 5,00", linha_normal)

    def test_o_catalogo_da_calculadora_e_da_remessa_sinaliza_a_cortesia(self):
        equip = self._cortesia("Catalogo de cortesia")
        corpo = self._pedido("GET", "/calculadora").corpo
        achado = re.search(r'\{[^{}]*"id": %d,[^{}]*\}' % equip[0], corpo)
        self.assertIsNotNone(achado, "o equipamento não está no catálogo da Calculadora")
        self.assertIn('"cortesia": true', achado.group(0))
        for arquivo, trecho in (("calculadora.js", '(e.cortesia ? " (cortesia)" : "")'), ("relatorio-novo.js", "(e.cortesia ? ' (cortesia)' : '')")):
            self.assertIn(trecho, (RAIZ / "app" / "static" / "js" / arquivo).read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- um contrato com o equipamento em cortesia
    def test_contrato_com_cortesia_soma_a_quantidade_e_nao_cobra(self):
        cortesia = self._cortesia("Cortesia no contrato")
        pago = self._equipamento(nome=f"Pago no contrato {self._n()}")
        r, loc = self._gerar(self._cliente(), [(cortesia[0], 3, "diaria"), (pago, 1, "diaria")])
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 5.0)        # só o equipamento cobrado: 1 diária de R$ 5,00
        linhas = {self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", i): i for i in self._itens(loc)}
        self.assertEqual(self._um("SELECT valor_calculado FROM locacao_itens WHERE id=?", linhas[cortesia[0]]), 0.0)
        # as 3 peças contam como em uso (o controle de quantidade)
        corpo = self._pedido("GET", "/equipamentos").corpo
        linha = corpo.split(cortesia[1])[1].split("</tr>")[0]
        self.assertRegex(linha, r'<span class="pill pill-info">3</span>')
        # a devolução cobra os dias do equipamento cobrado e R$ 0,00 da cortesia, e o contrato fecha
        r = self._relatorio(loc, "devolucao_total", f"D-{self._n()}", "2026-09-03T10:00", [(linhas[cortesia[0]], 3), (linhas[pago], 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        valores = {eq: self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item) for eq, item in linhas.items()}
        self.assertEqual(valores[cortesia[0]], 0.0)
        self.assertEqual(valores[pago], 10.0)                                                      # 2 diárias de R$ 5,00
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")
        # e a ficha do contrato abre
        self.assertEqual(self._pedido("GET", f"/locacoes/{loc}").status, 200)

    def test_contrato_so_com_cortesia_abre_e_fecha_sem_erro(self):
        cortesia = self._cortesia("So cortesia")
        r, loc = self._gerar(self._cliente(), [(cortesia[0], 2, "diaria")])
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 0.0)
        self.assertEqual(self._pedido("GET", f"/locacoes/{loc}").status, 200)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_total", f"D-{self._n()}", "2026-09-02T10:00", [(item, 2)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item), 0.0)
        for caminho in ("/", "/financeiro", "/relatorios/faturamento-equipamentos", "/relatorios/faturamento", f"/locacoes/{loc}"):
            self.assertEqual(self._pedido("GET", caminho).status, 200, caminho)


if __name__ == "__main__":
    unittest.main()
