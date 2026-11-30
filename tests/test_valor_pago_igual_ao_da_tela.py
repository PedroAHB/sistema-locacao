"""Testes: o valor pago que a TELA do relatório mostra como "em aberto" é aceito pela conferência (COR-03 da revisão geral das telas de 10/11/2026).

O defeito: na devolução com atraso, o quadro "Valor pago no relatório" mostrava o que falta pagar já com os dias de atraso deste relatório (por exemplo R$ 1.495,00), mas a
conferência ao salvar comparava com o valor do contrato de ANTES do relatório (R$ 1.285,00) e recusava o mesmo valor que a tela pedia ("O valor pago (R$ 1.495,00) passa do que
ainda falta no contrato inteiro (R$ 1.285,00)"). E, num contrato com um relatório anterior ainda sem pagar, pagar o "em aberto" da tela pedia uma confirmação por ser maior que o
valor deste relatório sozinho.

A regra: ao salvar, o contrato vale o que vai valer com este relatório (se ele deixa nada com o cliente, o valor realizado de todos os relatórios, com este), e o que falta pagar é
o mesmo "em aberto" da tela. Nada muda para o que a tela não mostra: pagar acima do "em aberto" continua recusado, e um contrato que segue aberto continua com o valor combinado como teto.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_valor_pago_igual_ao_da_tela
"""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class TestValorPagoIgualAoDaTela(BaseComServidor):
    def _contrato_de_uma_maquina(self, termino="2026-09-08T08:00"):
        cli, eq = self._cliente(), self._equipamento(tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)
        r, loc = self._gerar(cli, [(eq, 1, "semana")], inicio="2026-09-01T08:00", termino=termino, frete="30")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)[0]

    def _previa(self, loc, tipo, data_hora, movimentos, excluir=0):
        """O que a tela mostra ao mexer no formulário: a prévia do relatório (JSON), a mesma que o quadro "Valor pago no relatório" lê."""
        consulta = [("tipo", tipo), ("data_hora", data_hora), ("relatorio_id_excluir", excluir)] + [x for item, qtd in movimentos for x in (("locacao_item_id", item), ("quantidade", qtd), ("periodo", ""))]
        return json.loads(self._pedido("GET", f"/locacoes/{loc}/relatorio/simular?{urlencode(consulta)}").corpo)

    def _contrato_e_conta(self, loc):
        return tuple(self._sql("SELECT valor_total, status_financeiro FROM locacoes WHERE id=?", loc)[0])

    # ---------------------------------------------------------------------------------- o teto do contrato inteiro
    def test_devolucao_atrasada_aceita_o_em_aberto_que_a_tela_mostra(self):
        loc, item = self._contrato_de_uma_maquina()
        contratado = self._contrato_e_conta(loc)[0]
        previa = self._previa(loc, "devolucao_total", "2026-09-20T10:00", [(item, 1)])
        self.assertGreater(previa["em_aberto"], contratado)                      # 12 dias de atraso: a conta passa do combinado (é aí que o defeito aparecia)
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(item, 1, "")], valor_pago=f"{previa['em_aberto']:.2f}")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")                  # o que a tela mostrava como em aberto foi tudo pago

    def test_pagar_um_centavo_acima_do_em_aberto_da_tela_continua_recusado(self):
        loc, item = self._contrato_de_uma_maquina()
        previa = self._previa(loc, "devolucao_total", "2026-09-20T10:00", [(item, 1)])
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(item, 1, "")], valor_pago=f"{previa['em_aberto'] + 0.01:.2f}")
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("passa do que ainda falta no contrato inteiro", r.msg)
        self.assertIn(f"{previa['em_aberto']:.2f}".replace(".", ","), r.msg)      # a frase agora cita o mesmo número da tela

    def test_o_que_a_tela_mostra_em_aberto_descontando_o_que_ja_foi_pago(self):
        loc, item = self._contrato_de_uma_maquina()
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{self._um('SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1', loc)}/pagamento",
                                      {"valor": "100.00", "forma_pagamento": "PIX", "responsavel": "admin", "data_hora": "2026-09-02T10:00", "versao": ""}).tipo, "success")
        previa = self._previa(loc, "devolucao_total", "2026-09-20T10:00", [(item, 1)])
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(item, 1, "")], valor_pago=f"{previa['em_aberto']:.2f}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")

    def test_devolucao_parcial_com_o_contrato_aberto_continua_limitada_ao_valor_combinado(self):
        # o contrato que segue aberto vale o que foi combinado: um pagamento acima disso não existe até ele fechar
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        item = self._itens(loc)[0]
        contratado = self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)
        r = self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-11-01T10:00", [(item, 5, "")], valor_pago=f"{contratado + 50:.2f}")
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("passa do que ainda falta no contrato inteiro", r.msg)

    def test_a_edicao_de_uma_devolucao_total_aceita_o_em_aberto_da_tela(self):
        loc, item = self._contrato_de_uma_maquina()
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-07T10:00", [(item, 1, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rid)
        # corrige a data para bem depois do prazo: o valor sobe e a tela mostra o novo em aberto
        previa = self._previa(loc, "devolucao_total", "2026-09-25T10:00", [(item, 1)], excluir=rid)
        self.assertGreater(previa["em_aberto"], self._contrato_e_conta(loc)[0])
        r = self._editar_relatorio(loc, rid, "devolucao_total", numero, "2026-09-25T10:00", [(item, 1, "")], valor_pago=f"{previa['em_aberto'] + 0.01:.2f}")
        self.assertEqual(r.tipo, "danger", r.msg)                                # o valor antigo do relatório sai da conta: um centavo acima do que a tela mostra segue recusado
        r = self._editar_relatorio(loc, rid, "devolucao_total", numero, "2026-09-25T10:00", [(item, 1, "")], valor_pago=f"{previa['em_aberto']:.2f}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")

    def test_a_edicao_de_um_relatorio_que_ja_tinha_pagamento_conta_esse_pagamento_uma_vez_so(self):
        loc, item = self._contrato_de_uma_maquina()
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-07T10:00", [(item, 1, "")], valor_pago="100.00")
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rid)
        previa = self._previa(loc, "devolucao_total", "2026-09-25T10:00", [(item, 1)], excluir=rid)
        tudo = round(previa["em_aberto"] + 100.0, 2)                              # a tela já desconta os R$ 100,00 deste relatório; o campo "valor pago" é o total pago nele
        r = self._editar_relatorio(loc, rid, "devolucao_total", numero, "2026-09-25T10:00", [(item, 1, "")], valor_pago=f"{tudo:.2f}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")

    # ---------------------------------------------------------------------------------- o teto do relatório sozinho
    def test_pagar_o_em_aberto_da_tela_nao_pede_confirmacao_quando_um_relatorio_anterior_esta_sem_pagar(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        item = self._itens(loc)[0]
        self.assertEqual(self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-03T10:00", [(item, 4, "")]).tipo, "success")        # 1º relatório, sem pagar
        previa = self._previa(loc, "devolucao_total", "2026-09-05T10:00", [(item, 6)])
        sozinho = previa["valor"]
        self.assertGreater(previa["em_aberto"], sozinho)                         # o em aberto traz também o que o 1º relatório deixou
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-05T10:00", [(item, 6, "")], valor_pago=f"{previa['em_aberto']:.2f}")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")

    def test_corrigir_um_relatorio_que_ja_tinha_pagamento_nao_pede_confirmacao_para_pagar_o_que_falta(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        item = self._itens(loc)[0]
        self.assertEqual(self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-03T10:00", [(item, 4, "")]).tipo, "success")         # 1º relatório, sem pagar
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-05T10:00", [(item, 6, "")], valor_pago="10.00")
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE tipo='devolucao_total' AND locacao_id=?", loc)
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rid)
        previa = self._previa(loc, "devolucao_total", "2026-09-05T10:00", [(item, 6)], excluir=rid)
        tudo = round(previa["em_aberto"] + 10.0, 2)                               # o campo "valor pago" é o total pago neste relatório: os R$ 10,00 de antes são parte dele
        self.assertGreater(tudo, previa["valor"])
        r = self._editar_relatorio(loc, rid, "devolucao_total", numero, "2026-09-05T10:00", [(item, 6, "")], valor_pago=f"{tudo:.2f}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._contrato_e_conta(loc)[1], "pago")

    def test_acima_do_em_aberto_da_tela_ainda_pede_confirmacao_ou_recusa(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        item = self._itens(loc)[0]
        previa = self._previa(loc, "devolucao_parcial", "2026-09-03T10:00", [(item, 4)])
        r = self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-03T10:00", [(item, 4, "")], valor_pago=f"{previa['valor'] + 5:.2f}")
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("é maior que o valor devido deste relatório", r.msg)         # a confirmação de sempre, quando não há o que justifique pagar a mais
        r = self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-03T10:00", [(item, 4, "")], valor_pago=f"{previa['valor'] + 5:.2f}", confirmar_valor_pago="1")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)


if __name__ == "__main__":
    unittest.main()
