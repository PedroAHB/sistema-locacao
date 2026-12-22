"""Testes: conta a receber que chega a R$ 0,00 (COR-10 da revisão geral das telas de 10/11/2026).

O defeito: o filtro "Vencido" do Financeiro mostrava 51 contas e o Dashboard e a Inadimplência 49 (o card do Dashboard "a receber vencido" leva para esse filtro). As 2 a mais eram
contas de R$ 0,00 ainda "em aberto" e, por isso, "Vencidas" — sem como pagar (o pagamento só aceita de R$ 0,01 até o que falta).

A regra:
- a conta automática de um contrato cujo valor a cobrar chegou a zero porque a pessoa decidiu assim passa a "Pago", como a do contrato de cortesia: desconto de 100% (que o
  sistema só deixa passar com confirmação) e devolução cobrada R$ 0,00 à mão (valor manual 0) num contrato que tinha valor. O contrato acompanha (Pago);
- o contrato de item COBRADO sem nenhum valor calculado (o item não tem preço para o período) NÃO muda: continua pendente de propósito, para alguém notar (decisão de 12/10/2026,
  tests/test_contrato_so_de_cortesia.py);
- em nenhum caso uma conta sem nada a receber aparece como "Vencida": o filtro e a etiqueta do Financeiro só contam conta com saldo, a mesma regra do Dashboard e da Inadimplência.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_conta_que_chega_a_zero
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

VENCIDO = {"inicio": "2026-01-05T08:00", "termino": "2026-01-20T08:00"}          # prazo bem no passado: a conta já venceu


class TestContaQueChegaAZero(BaseComServidor):
    def _conta(self, loc):
        return tuple(self._sql("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)[0])

    def _financeiro_do_contrato(self, loc):
        return self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc)

    def _linhas_vencidas(self, cliente):
        """Quantas linhas o filtro "Vencido" do Financeiro mostra para o cliente (uma por conta: cada linha tem o seu link "Editar")."""
        nome = self._um("SELECT nome FROM clientes WHERE id=?", cliente)
        corpo = self._pedido("GET", f"/financeiro?tab=receber&status_receber=vencido&q_receber={nome.replace(' ', '+')}").corpo
        return len(re.findall(r'href="/financeiro/receber/\d+/editar"', corpo))

    # ------------------------------------------------------------------------------- desconto de 100%
    def _contrato_com_desconto_total(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "diaria")], desconto="10", confirmar_desconto="1", inicio=VENCIDO["inicio"], termino="2026-01-06T08:00")
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 0.0)             # a premissa: o desconto levou o contrato a R$ 0,00 (os itens são cobrados)
        return loc, cli

    def test_desconto_de_100_por_cento_deixa_a_conta_e_o_contrato_pagos(self):
        loc, _cli = self._contrato_com_desconto_total()
        self.assertEqual(self._conta(loc), (0.0, 0.0, "pago"))
        self.assertEqual(self._financeiro_do_contrato(loc), "pago")

    def test_a_conta_do_desconto_total_nao_aparece_como_vencida_no_financeiro(self):
        loc, cli = self._contrato_com_desconto_total()
        self.assertEqual(self._linhas_vencidas(cli), 0)

    # ------------------------------------------------------------------------------- devolução cobrada R$ 0,00 à mão
    def _contrato_devolvido_com_valor_manual_zero(self, **extra):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "diaria")], inicio=VENCIDO["inicio"], termino="2026-01-09T08:00")
        self.assertTrue(loc, r.msg)
        item = self._itens(loc)[0]
        numero = f"Z-{self._n()}"
        r = self._relatorio(loc, "devolucao_total", numero, "2026-01-07T08:00", [(item, 2, "")], valor_manual="0", **extra)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")
        self.assertGreater(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 0)            # a premissa: o contrato foi assinado com valor; é a devolução que ficou em R$ 0,00
        return loc, cli, item, numero

    def test_devolucao_cobrada_zero_a_mao_deixa_a_conta_e_o_contrato_pagos(self):
        loc, cli, _item, _numero = self._contrato_devolvido_com_valor_manual_zero()
        self.assertEqual(self._conta(loc), (0.0, 0.0, "pago"))
        self.assertEqual(self._financeiro_do_contrato(loc), "pago")
        self.assertEqual(self._linhas_vencidas(cli), 0)

    def test_corrigir_o_valor_manual_faz_a_conta_voltar_a_valer(self):
        loc, _cli, item, numero = self._contrato_devolvido_com_valor_manual_zero()
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        r = self._editar_relatorio(loc, rid, "devolucao_total", numero, "2026-01-07T08:00", [(item, 2, "")], valor_manual="")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        valor, pago, status = self._conta(loc)
        self.assertGreater(valor, 0)
        self.assertEqual((pago, status), (0.0, "aberto"))
        self.assertEqual(self._financeiro_do_contrato(loc), "pendente")

    # ------------------------------------------------------------------------------- o que NÃO muda
    def _contrato_de_item_cobrado_sem_preco_no_periodo(self):
        cli = self._cliente()
        so_o_mes = self._equipamento(nome=f"SoMes {self._n()}", diaria=0.0, semana=0.0, quinzena=0.0, mes=60.0)
        r, loc = self._gerar(cli, [(so_o_mes, 1, "diaria")], **VENCIDO)
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 0.0)
        return loc, cli

    def test_item_cobrado_sem_preco_no_periodo_continua_pendente_de_proposito(self):
        loc, _cli = self._contrato_de_item_cobrado_sem_preco_no_periodo()
        self.assertEqual(self._conta(loc), (0.0, 0.0, "aberto"))
        self.assertEqual(self._financeiro_do_contrato(loc), "pendente")

    def test_mesmo_pendente_a_conta_sem_valor_nao_e_contada_como_vencida(self):
        loc, cli = self._contrato_de_item_cobrado_sem_preco_no_periodo()
        self.assertEqual(self._linhas_vencidas(cli), 0)                                                     # nem o filtro lista a conta
        corpo = self._pedido("GET", f"/financeiro?tab=receber&q_receber={self._um('SELECT nome FROM clientes WHERE id=?', cli).replace(' ', '+')}").corpo
        linha = re.search(r"<tr>(?:(?!</tr>).)*Contrato <a [^>]*>[^<]*</a>(?:(?!</tr>).)*</tr>", corpo, re.S).group(0)
        self.assertNotIn("Vencido", linha)
        self.assertIn("Pendente", linha)                                                                    # segue visível como pendente: é o aviso de que falta o preço

    # ------------------------------------------------------------------------------- o filtro, a etiqueta e o Dashboard dizem o mesmo
    def test_o_filtro_vencido_e_o_dashboard_contam_as_mesmas_contas(self):
        cli, eq = self._cliente(), self._equipamento()
        r, com_saldo = self._gerar(cli, [(eq, 2, "diaria")], **VENCIDO)
        self.assertTrue(com_saldo, r.msg)
        semi, _ = self._contrato_de_item_cobrado_sem_preco_no_periodo()                                       # outro cliente: só para ter um zero em aberto no banco
        self.assertEqual(self._conta(semi)[2], "aberto")
        no_banco = self._um("SELECT COUNT(*) FROM contas_receber WHERE status IN ('aberto','parcial') AND vencimento < date('now','localtime') AND valor - valor_pago > 0.004")
        pagina = self._pedido("GET", "/financeiro?tab=receber&status_receber=vencido").corpo
        self.assertGreaterEqual(no_banco, 1)
        self.assertEqual(len(re.findall(r'href="/financeiro/receber/\d+/editar"', pagina)), no_banco)       # uma linha por conta vencida COM saldo (o zero em aberto não entra)
        self.assertEqual(len(re.findall(r'class="pill pill-bad[^"]*">Vencido', pagina)), no_banco)
        cartao = self._pedido("GET", "/").corpo
        self.assertRegex(cartao, rf"{no_banco} contas? em atraso")

    def test_conta_parcial_com_saldo_continua_vencida_e_mostra_quanto_foi_recebido(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "diaria")], **VENCIDO)
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "5.00", "forma_pagamento": "PIX", "responsavel": "admin", "data_hora": "2026-01-10T10:00", "versao": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        nome = self._um("SELECT nome FROM clientes WHERE id=?", cli).replace(" ", "+")
        corpo = self._pedido("GET", f"/financeiro?tab=receber&status_receber=vencido&q_receber={nome}").corpo
        self.assertRegex(corpo, r"Vencido — recebido R\$ 5,00 de R\$ \d")

    def test_conta_a_pagar_sem_saldo_tambem_nao_e_vencida(self):
        # (inconsistência de propósito: uma conta a pagar já paga por inteiro mas ainda marcada "parcial" não pode aparecer como atrasada)
        nome = f"Fornecedor {self._n()}"
        fornecedor = self._sql("INSERT INTO fornecedores (razao_social) VALUES (?) RETURNING id", nome)[0][0]
        self._sql("INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, 'x', 10, 10, '2026-01-10', 'parcial')", fornecedor)
        corpo = self._pedido("GET", f"/financeiro?tab=pagar&status_pagar=vencido&q_pagar={nome.replace(' ', '+')}").corpo
        self.assertNotIn('class="pill pill-bad">Vencido', corpo)                                       # (o texto "Vencido" também está na lista de opções do filtro)
        self.assertIn("Nenhuma conta a pagar", corpo)
        sem_filtro = self._pedido("GET", f"/financeiro?tab=pagar&q_pagar={nome.replace(' ', '+')}").corpo                  # e na lista inteira a etiqueta também não diz "Vencido"
        self.assertIn(nome, sem_filtro)
        self.assertNotIn('class="pill pill-bad">Vencido', sem_filtro)


if __name__ == "__main__":
    unittest.main()
