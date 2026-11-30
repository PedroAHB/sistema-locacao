"""Testes dos ajustes que saíram do ensaio de ponta a ponta de 08/10/2026 (60 dias simulados numa cópia do banco, conferidos contra uma conta independente).

O motor de cobrança bateu em tudo; o que o ensaio achou foram diferenças entre telas e regras, e o dono escolheu o que corrigir:

- D2 — o cartão e a lista "Contratos pendentes de devolução" do Dashboard também trazem quem devolveu só uma parte e está com o prazo vencido (antes só os que não devolveram nada);
- D5 — "Faturamento por equipamento": na troca por OUTRO equipamento, o custo dos dias da peça que saiu (que a conta soma na primeira cobrança do substituto) vai para uma linha
  própria, e o equipamento que entrou mostra só o valor dele;
- D7 — no Financeiro, a conta paga em parte e já vencida mostra o que foi recebido ("Vencido — recebido R$ x de R$ y"), não só "Vencido".

(D1, D3, D4 e D6 estão em test_relatorios_completos.py e test_ordem_por_valor_e_relatorios_longos.py.) Sobe o sistema inteiro com um banco temporário; nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

PRAZO_VENCIDO, DENTRO_DO_PRAZO = "2026-08-15T08:00", "2099-01-01T08:00"


class TestPendentesDeDevolucaoNoDashboard(BaseComServidor):
    def _contrato(self, termino, devolve=0):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 3, "diaria")], inicio="2026-08-01T08:00", termino=termino)
        self.assertTrue(loc, r.msg)
        if devolve:
            r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-08-02T10:00", [(self._itens(loc)[0], devolve)])
            self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        return loc

    def _lista_do_painel(self):
        corpo = self._pedido("GET", "/").corpo
        secao = corpo.split("<h2>Contratos pendentes de devolução</h2>")[1].split("</table>")[0]
        contagem = int(re.search(r'<div class="v">(\d+)</div><div class="l">contratos pendentes de devolução \(prazo vencido\)</div>', corpo).group(1))
        return secao, [int(i) for i in re.findall(r'href="/locacoes/(\d+)"', secao)], contagem

    def test_lista_e_contagem_incluem_o_parcial_com_prazo_vencido(self):
        pendente = self._contrato(PRAZO_VENCIDO)
        parcial = self._contrato(PRAZO_VENCIDO, devolve=1)
        no_prazo = self._contrato(DENTRO_DO_PRAZO, devolve=1)
        secao, ids, contagem = self._lista_do_painel()
        self.assertIn(pendente, ids)
        self.assertIn(parcial, ids)                                      # devolveu só uma parte e o prazo passou: ainda tem equipamento com o cliente
        self.assertNotIn(no_prazo, ids)                                  # devolução parcial dentro do prazo não é atraso
        self.assertEqual(contagem, len(ids))                             # o número do cartão é o da lista
        self.assertIn("Pendente de devolução", secao)
        self.assertIn("Devolvido parcial", secao)                        # a coluna Situação diz qual é qual

    def test_devolvido_por_inteiro_nao_aparece(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "diaria")], inicio="2026-08-01T08:00", termino=PRAZO_VENCIDO)
        self.assertTrue(loc, r.msg)
        self._relatorio(loc, "devolucao_total", f"R-{self._n()}", "2026-08-03T10:00", [(self._itens(loc)[0], 2)])
        self._contrato(PRAZO_VENCIDO)                                    # garante que a lista existe
        _secao, ids, _contagem = self._lista_do_painel()
        self.assertNotIn(loc, ids)


class TestTrocaPorOutroEquipamentoNoFaturamento(BaseComServidor):
    def _troca_e_devolucao(self, ano):
        """Contrato com 2 unidades de A desde 01/09; em 04/09 uma troca por B (outro equipamento); em 06/09 volta tudo. Cada teste usa um ano só dele (o banco é um só)."""
        cli = self._cliente()
        a = self._equipamento(nome=f"A {self._n()}", diaria=5.0, semana=19.0, quinzena=28.5, mes=60.0)
        b = self._equipamento(nome=f"B {self._n()}", diaria=8.0, semana=30.0, quinzena=45.0, mes=90.0)
        r, loc = self._gerar(cli, [(a, 2, "diaria")], inicio=f"{ano}-09-01T08:00", termino=f"{ano}-09-30T08:00")
        self.assertTrue(loc, r.msg)
        item_a = self._itens(loc)[0]
        r = self._relatorio(loc, "troca_parcial", f"T-{self._n()}", f"{ano}-09-04T10:00", [(item_a, 1, "", b)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        item_b = [i for i in self._itens(loc) if i != item_a][0]
        r = self._relatorio(loc, "devolucao_total", f"D-{self._n()}", f"{ano}-09-06T10:00", [(item_a, 1), (item_b, 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        return a, b

    def test_o_custo_da_peca_que_saiu_tem_linha_propria(self):
        a, b = self._troca_e_devolucao(2023)
        nome_a, nome_b = (self._um("SELECT nome FROM equipamentos WHERE id=?", e) for e in (a, b))
        corpo = self._pedido("GET", "/relatorios/faturamento-equipamentos?inicio=2023-01-01&fim=2023-12-31").corpo
        # A: 1 unidade de 01/09 a 06/09 (5 diárias de R$ 5,00); B: 1 unidade de 04/09 a 06/09 (2 diárias de R$ 8,00)
        self.assertIn("R$ 25,00", corpo.split(nome_a)[1].split("</tr>")[0])
        self.assertIn("R$ 16,00", corpo.split(nome_b)[1].split("</tr>")[0])                 # só o valor dele: sem os dias da peça que saiu
        # a peça de A que saiu na troca: 1 unidade de 01/09 a 04/09, 3 diárias = R$ 15,00, em linha própria
        linha_troca = corpo.split("Dias das peças trocadas por outro equipamento")[1].split("</tr>")[0]
        self.assertIn("R$ 15,00", linha_troca)

    def test_a_soma_das_linhas_continua_igual_ao_faturamento_por_mes(self):
        self._troca_e_devolucao(2024)
        por_equipamento = self._pedido("GET", "/relatorios/faturamento-equipamentos?inicio=2024-01-01&fim=2024-12-31").corpo
        por_mes = self._pedido("GET", "/relatorios/faturamento?inicio=2024-01-01&fim=2024-12-31").corpo
        total_equipamentos = re.search(r"<tfoot>.*?<td[^>]*>(R\$ [\d.,]+)</td>\s*<td[^>]*>100%</td>", por_equipamento, re.S).group(1)
        self.assertIn(total_equipamentos, por_mes)

    def test_o_csv_traz_a_linha_da_troca(self):
        self._troca_e_devolucao(2025)
        csv = self._pedido("GET", "/relatorios/faturamento-equipamentos?formato=csv&inicio=2025-01-01&fim=2025-12-31").corpo
        self.assertIn("Dias das peças trocadas por outro equipamento", csv)


class TestContaVencidaPagaEmParte(BaseComServidor):
    def test_vencido_mostra_o_recebido(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], inicio="2026-08-01T08:00", termino="2026-08-05T08:00")
        self.assertTrue(loc, r.msg)
        r = self._relatorio(loc, "devolucao_total", f"R-{self._n()}", "2026-08-03T10:00", [(self._itens(loc)[0], 1)], valor_pago="4")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        conta = self._sql("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=?", loc)[0]
        self.assertEqual((conta[1], conta[2]), (4.0, "parcial"))
        corpo = self._pedido("GET", "/financeiro").corpo
        self.assertRegex(corpo, r"Vencido — recebido R\$ 4,00 de R\$ [\d.,]+")

    def test_vencido_sem_pagamento_continua_so_vencido(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], inicio="2026-08-01T08:00", termino="2026-08-05T08:00")
        self.assertTrue(loc, r.msg)
        corpo = self._pedido("GET", "/financeiro?tab=receber&q_receber=" + str(self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc))).corpo
        self.assertIn('<span class="pill pill-bad">Vencido</span>', corpo)

    def test_a_conta_a_pagar_vencida_paga_em_parte_mostra_o_pago(self):
        r = self._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": "", "descricao": f"Peça atrasada {self._n()}", "categoria": "Peças", "valor": "100",
                                                            "vencimento": "2026-08-01", "forma_pagamento": ""})
        self.assertIn(r.status, (200, 303), r.msg)
        conta = self._sql("SELECT id FROM contas_pagar WHERE descricao LIKE 'Peça atrasada %' ORDER BY id DESC LIMIT 1")[0][0]
        r = self._pedido("POST", f"/financeiro/pagar/{conta}/pagamento", {"valor": "30", "data": "2026-09-01", "forma_pagamento": ""})
        self.assertIn(r.status, (200, 303), r.msg)
        corpo = self._pedido("GET", "/financeiro?tab=pagar").corpo
        self.assertRegex(corpo, r"Vencido — pago R\$ 30,00 de R\$ 100,00")


if __name__ == "__main__":
    unittest.main()
