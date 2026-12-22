"""O "Automático" da Situação do pagamento, na ficha do contrato, é aceito pelo servidor (22/12/2026).

O defeito: a tela oferece "Automático (pelos pagamentos)" e o envia como `automatico`, mas a rota só aceitava os valores gravados no banco e respondia "Situação de pagamento inválida". Num
contrato comum não dava para salvar nem o ajuste da situação do contrato (o formulário manda os dois campos juntos), nem para voltar de Cortesia para o cálculo pelos pagamentos.

Os outros testes mandavam "pendente" no lugar do que a tela manda; estes leem o formulário da própria ficha e o enviam como o navegador faz.

Rodar com:
    python -m unittest tests.test_ajuste_automatico_na_ficha
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class TestAutomaticoNaFicha(BaseComServidor):
    def _contrato(self):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 2, "mes")])
        self.assertTrue(loc, r.msg)
        return loc

    def _como_a_tela(self, loc, **trocas):
        """Envia o formulário da ficha com o que está escolhido nele, menos o que a pessoa trocou."""
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        formulario = re.search(rf'<form method="post" action="/locacoes/{loc}/status".*?</form>', corpo, re.S).group(0)
        dados = {}
        for nome, opcoes in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', formulario, re.S):
            valores = re.findall(r'<option value="([^"]*)"\s*(selected)?', opcoes)
            dados[nome] = next((v for v, marcado in valores if marcado), valores[0][0])
            if nome in trocas:
                self.assertIn(trocas[nome], [v for v, _ in valores], "a pessoa só escolhe o que a tela oferece")
        dados.update(trocas)
        return dados, self._pedido("POST", f"/locacoes/{loc}/status", dados)

    def _gravado(self, loc):
        return tuple(self._sql("SELECT status_financeiro, situacao_manual FROM locacoes WHERE id=?", loc)[0])

    def test_salvar_so_a_situacao_do_contrato_com_o_pagamento_em_automatico(self):
        loc = self._contrato()
        dados, r = self._como_a_tela(loc, situacao_manual="nao_aplicavel")
        self.assertEqual(dados["status_financeiro"], "automatico")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._gravado(loc), ("pendente", "nao_aplicavel"))

    def test_voltar_de_cortesia_para_automatico_recalcula_pelos_pagamentos(self):
        loc = self._contrato()
        self._parcela_paga(loc)
        _, r = self._como_a_tela(loc, status_financeiro="cortesia", confirmar_ajuste="1")
        self.assertEqual((r.tipo, self._gravado(loc)[0]), ("success", "cortesia"), r.msg)
        _, r = self._como_a_tela(loc, status_financeiro="automatico")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._gravado(loc)[0], "parcial")                        # o que já tinha sido pago volta a valer, e não "pendente"

    def _parcela_paga(self, loc):
        r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-02T10:00", [(self._itens(loc)[0], 1, "")], valor_pago="2")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._gravado(loc)[0], "parcial")

    def test_contrato_antigo_nao_tem_automatico_e_continua_recusando(self):
        loc = self._sql("INSERT INTO locacoes (cliente_id, numero_original, data_evento, status_operacional, status_financeiro, origem) VALUES (?, 'Contrato 8', '2021-05-05', 'encerrado', 'pago', 'migrado') RETURNING id",
                        self._cliente())[0][0]
        r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "automatico", "status_operacional": "encerrado"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Situação de pagamento inválida", r.msg)
        self.assertEqual(self._gravado(loc), ("pago", None))
        self.assertEqual(self._como_a_tela(loc, situacao_manual="nao_aplicavel")[1].tipo, "success")

    def test_texto_qualquer_continua_recusado(self):
        loc = self._contrato()
        for torto in ("Automático", "automatica", "xyz"):
            self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": torto}).tipo, "danger", torto)
        self.assertEqual(self._gravado(loc), ("pendente", None))


if __name__ == "__main__":
    unittest.main()
