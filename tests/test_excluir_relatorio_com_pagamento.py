"""Testes: excluir um relatório que tem pagamento pede confirmação e fica na Atividade (COR-04 da revisão geral das telas de 10/11/2026).

O defeito: a tela de um relatório com R$ 842,20 recebidos dizia só "Excluir o relatório R027-2? Essa ação não pode ser desfeita." Ao confirmar, o recebimento saía do caixa e do
contrato (R$ 1.424,00 → R$ 581,80) sem aviso e sem deixar rastro na Atividade. Excluir um contrato ou uma conta a receber com dinheiro já pede confirmação e fica registrado.

A regra: o relatório com pagamento registrado (o "valor pago" dele) só é excluído com a confirmação explícita; a pergunta da tela diz o valor e que ele sai do Caixa; a exclusão
fica na Atividade com o nome de quem a fez e o valor; o relatório sem pagamento segue sendo excluído como sempre, sem linha na Atividade. O que entrou pelo Financeiro não é do
relatório e não é tocado.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_excluir_relatorio_com_pagamento
"""
import re
import sys
import unittest
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import valor_pago_no_contrato
from tests.ajuda_servidor import BaseComServidor


class TestExcluirRelatorioComPagamento(BaseComServidor):
    def _contrato_com_devolucoes(self):
        """Contrato de 10 peças com uma devolução parcial paga (R$ 40,00) e uma sem pagamento. Devolve (contrato, relatório pago, relatório sem pagamento)."""
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        pago, sem_pagar = f"DP-{self._n()}", f"DP-{self._n()}"
        self.assertIn(self._relatorio(loc, "devolucao_parcial", pago, "2026-09-03T10:00", [(item, 2, "")], valor_pago="10.00").tipo, ("success", "warning"))
        self.assertIn(self._relatorio(loc, "devolucao_parcial", sem_pagar, "2026-09-04T10:00", [(item, 2, "")]).tipo, ("success", "warning"))
        achar = lambda numero: self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)  # noqa: E731
        return loc, achar(pago), achar(sem_pagar)

    def _pago_no_contrato(self, loc):
        conn = database_mod.get_connection()
        try:
            return valor_pago_no_contrato(conn, loc)
        finally:
            conn.close()

    def _existe(self, relatorio):
        return self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE id=?", relatorio) == 1

    def _atividade(self, capturado):
        return [l for l in capturado.output if "[ATIVIDADE]" in l]

    # ---------------------------------------------------------------------------------- sem a confirmação
    def test_relatorio_com_pagamento_nao_e_excluido_sem_a_confirmacao(self):
        loc, pago, _sem = self._contrato_com_devolucoes()
        antes = self._pago_no_contrato(loc)
        self.assertGreater(antes, 0)
        with self.assertNoLogs("locacao", level="WARNING"):
            r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{pago}/excluir", {})
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("R$ 10,00 de pagamento registrado", r.msg)
        self.assertIn("apagaria esse recebimento do caixa", r.msg)
        self.assertTrue(self._existe(pago))
        self.assertEqual(self._pago_no_contrato(loc), antes)                    # nada saiu do caixa

    # ---------------------------------------------------------------------------------- com a confirmação
    def test_com_a_confirmacao_exclui_diz_quanto_saiu_do_caixa_e_registra_na_atividade(self):
        loc, pago, _sem = self._contrato_com_devolucoes()
        antes = self._pago_no_contrato(loc)
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", pago)
        with self.assertLogs("locacao", level="WARNING") as capturado:
            r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{pago}/excluir", {"confirmar_exclusao": "1"})
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertIn("Relatório excluído. R$ 10,00 de recebimento saíram do caixa.", r.msg)
        self.assertFalse(self._existe(pago))
        self.assertEqual(self._pago_no_contrato(loc), round(antes - 10.0, 2))
        (linha,) = self._atividade(capturado)
        self.assertIn(f"Relatório {numero} do contrato", linha)
        self.assertIn("excluído por admin com R$ 10,00 de pagamento já registrado (confirmado explicitamente)", linha)

    def test_o_que_entrou_pelo_financeiro_nao_e_do_relatorio_e_nao_e_tocado(self):
        loc, pago, _sem = self._contrato_com_devolucoes()
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "30.00", "forma_pagamento": "PIX", "responsavel": "admin", "data_hora": "2026-09-05T10:00", "versao": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        self._pedido("POST", f"/locacoes/{loc}/relatorio/{pago}/excluir", {"confirmar_exclusao": "1"})
        self.assertEqual(self._pago_no_contrato(loc), 30.0)                     # só os R$ 10,00 do relatório saíram
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE conta_receber_id=? AND tipo='entrada'", conta), 1)

    # ---------------------------------------------------------------------------------- sem pagamento, como sempre
    def test_relatorio_sem_pagamento_e_excluido_sem_pergunta_extra_e_com_linha_na_atividade(self):
        loc, _pago, sem = self._contrato_com_devolucoes()
        with self.assertLogs("locacao", level="WARNING") as capturado:
            r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{sem}/excluir", {})
        (linha,) = self._atividade(capturado)
        self.assertRegex(linha, r"excluído por admin: .*, sem pagamento registrado\.$")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(r.msg, "Relatório excluído.")
        self.assertFalse(self._existe(sem))

    # ---------------------------------------------------------------------------------- a tela
    def test_a_pergunta_da_tela_diz_o_valor_e_que_ele_sai_do_caixa_e_manda_a_confirmacao(self):
        loc, pago, sem = self._contrato_com_devolucoes()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/{pago}").corpo
        pergunta = unescape(re.search(r'<form[^>]*/excluir"[^>]*data-confirma="([^"]*)"', pagina).group(1))
        self.assertEqual(pergunta, "Este relatório tem R$ 10,00 de pagamento registrado. Excluir apaga o relatório E esse recebimento do Caixa — essa ação não pode ser desfeita. Excluir mesmo assim?")
        self.assertIn('name="confirmar_exclusao" value="1"', pagina)
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", sem)
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/{sem}").corpo
        pergunta = unescape(re.search(r'<form[^>]*/excluir"[^>]*data-confirma="([^"]*)"', pagina).group(1))
        self.assertEqual(pergunta, f"Excluir o relatório {numero}? Essa ação não pode ser desfeita.")        # sem dinheiro, a pergunta de sempre


if __name__ == "__main__":
    unittest.main()
