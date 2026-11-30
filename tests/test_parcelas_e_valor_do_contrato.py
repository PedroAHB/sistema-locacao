"""Testes: as parcelas lançadas à mão não podem passar do valor do contrato.

Achado da auditoria de 05/10/2026 (ACH-06): um contrato de R$ 100,00 com uma parcela de R$ 60,00, editado para R$ 25,00, dava "sucesso", a
conta automática de R$ 40,00 sumia e a parcela de R$ 60,00 ficava: a receber R$ 60,00 num contrato de R$ 25,00. Decisão do usuário:

- editar o contrato e desfazer uma renovação são RECUSADOS (com a explicação e sem gravar) quando o valor novo ficaria abaixo das parcelas;
- relatório criado, corrigido ou excluído que baixa o valor do contrato (uma devolução antecipada, por exemplo) só AVISA, porque o fato já
  aconteceu; parcela cancelada não conta; contrato em Cortesia ou Não aplicável não tem o que cobrar.

Rodar com:
    python -m unittest tests.test_parcelas_e_valor_do_contrato
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        # por peça e por dia: R$ 5,00 a diária; 2,00 / 1,00 / 0,62 por peça e por dia nas faixas maiores
        self.eq = self._equipamento(diaria=5.0, semana=2.0, quinzena=1.00, mes=0.62)

    def _contrato(self, qtd=20, periodo="diaria", **extra):
        numero = f"P-{self._n()}"
        r, loc = self._gerar(self.cli, [(self.eq, qtd, periodo)], numero=numero, **extra)
        self.assertEqual(r.tipo, "success", r.msg)
        self.numero = numero
        return loc

    def _editar_qtd(self, loc, qtd, periodo="diaria"):
        return self._editar_contrato(loc, self.cli, self.numero, [(self._itens(loc)[0], self.eq, qtd, periodo)])

    def _estado(self, loc):
        contas = [tuple(r) for r in self._sql("SELECT valor, status, automatica FROM contas_receber WHERE locacao_id=? ORDER BY id", loc)]
        return self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), contas


class TestEditarContrato(_Base):
    def test_reduzir_abaixo_da_parcela_e_recusado_e_nada_muda(self):
        loc = self._contrato(20)                      # R$ 100,00
        self.assertEqual(self._parcela(loc, 60).tipo, "success")
        antes = self._estado(loc)
        self.assertEqual(antes, (100.0, [(40.0, "aberto", 1), (60.0, "aberto", 0)]))
        r = self._editar_qtd(loc, 5)                  # R$ 25,00
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertEqual(r.caminho, "/calculadora")
        self.assertIn("R$ 60,00 lançados em contas à parte (parcelas)", r.msg)
        self.assertIn("o novo valor (R$ 25,00) ficaria abaixo disso", r.msg)
        self.assertIn("Ajuste ou cancele as parcelas no Financeiro", r.msg)
        self.assertEqual(self._estado(loc), antes)
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE locacao_id=?", loc), 20)

    def test_valor_igual_a_parcela_passa(self):
        loc = self._contrato(20)
        self._parcela(loc, 60)
        r = self._editar_qtd(loc, 12)                 # R$ 60,00: igual à parcela
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 60.0)

    def test_aumentar_ou_reduzir_sem_passar_das_parcelas_passa(self):
        loc = self._contrato(20)
        self._parcela(loc, 30)
        for qtd, esperado in ((30, 150.0), (10, 50.0), (6, 30.0)):
            r = self._editar_qtd(loc, qtd)
            self.assertEqual(r.tipo, "success", (qtd, r.msg))
            self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), esperado)

    def test_sem_parcelas_reduzir_continua_livre(self):
        loc = self._contrato(20)
        self.assertEqual(self._editar_qtd(loc, 2).tipo, "success")
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 10.0)

    def test_parcela_cancelada_nao_conta(self):
        loc = self._contrato(20)
        self._parcela(loc, 60)
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=0", loc)
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{parcela}/cancelar").tipo, "success")
        self.assertEqual(self._editar_qtd(loc, 5).tipo, "success")
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 25.0)

    def test_parcela_com_pagamento_conta_pelo_valor_dela(self):
        loc = self._contrato(20)
        self._parcela(loc, 60)
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=0", loc)
        self._pedido("POST", f"/financeiro/receber/{parcela}/pagamento", {"valor": "10", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"})
        r = self._editar_qtd(loc, 5)
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("R$ 60,00", r.msg)

    def test_contrato_em_cortesia_nao_tem_parcelas_a_proteger(self):
        loc = self._contrato(20)
        self._parcela(loc, 60)
        r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "cortesia", "status_operacional": "aberto", "confirmar_ajuste": "1"})
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._editar_qtd(loc, 5).tipo, "success")

    def test_cortesia_com_parcela_ja_paga_em_parte_tambem_nao_barra(self):
        # a parcela com pagamento não é cancelada sozinha ao virar Cortesia: continua somando, mas não há o que cobrar do contrato
        loc = self._contrato(20)
        self._parcela(loc, 60)
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=0", loc)
        self._pedido("POST", f"/financeiro/receber/{parcela}/pagamento", {"valor": "10", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"})
        self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "cortesia", "status_operacional": "aberto", "confirmar_ajuste": "1"})
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", parcela), "parcial")
        self.assertEqual(self._editar_qtd(loc, 5).tipo, "success")

    def test_conta_principal_ja_recebeu_mais_do_que_sobraria_para_ela_e_recusado(self):
        # contrato R$ 100,00: a conta principal recebeu R$ 60,00 e depois entrou uma parcela de R$ 40,00 (principal = R$ 60,00).
        # Reduzir o contrato para R$ 70,00 deixaria R$ 30,00 para a principal, que já recebeu R$ 60,00 (o total pago, R$ 60,00, cabe nos R$ 70,00)
        loc = self._contrato(20)
        principal = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        self._pedido("POST", f"/financeiro/receber/{principal}/pagamento", {"valor": "60", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"})
        self.assertEqual(self._parcela(loc, 40).tipo, "success")
        antes = self._estado(loc)
        r = self._editar_qtd(loc, 14)                 # R$ 70,00
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("A conta principal do contrato já recebeu R$ 60,00", r.msg)
        self.assertIn("(R$ 40,00) o novo valor (R$ 70,00) deixaria só R$ 30,00 para ela", r.msg)
        self.assertEqual(self._estado(loc), antes)
        # R$ 90,00 também não serve (90 - 40 = 50 < 60); o menor valor possível é o de hoje, R$ 100,00 = 60 já recebidos + 40 da parcela
        self.assertEqual(self._editar_qtd(loc, 18).tipo, "danger")
        self.assertEqual(self._editar_qtd(loc, 20).tipo, "success")
        self.assertEqual(self._editar_qtd(loc, 25).tipo, "success")          # aumentar sempre pode

    def test_o_valor_pago_lancado_no_relatorio_tambem_conta_como_recebido_da_conta_principal(self):
        # R$ 50,00 pagos no relatório de uma remessa e uma parcela de R$ 40,00 num contrato de R$ 100,00 (a principal fica com R$ 60,00). Um contrato de
        # R$ 70,00 deixaria R$ 30,00 para a principal, que já recebeu R$ 50,00 pelo relatório. (A recusa é conferida direto na função: editar a
        # quantidade com uma remessa em andamento não muda o valor do contrato do jeito simples de um contrato sem relatórios.)
        import sqlite3
        import app.database as database
        from app.utils import recusa_parcelas_acima_do_contrato
        loc = self._contrato(20)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "remessa", f"{self.numero}-R1", "2026-09-01T18:00", [(item, 5, "diaria")], valor_pago="50", data_hora_prevista_termino="2026-09-12T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._parcela(loc, 40).tipo, "success")
        conn = sqlite3.connect(database.DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes m JOIN contas_receber c ON c.id=m.conta_receber_id WHERE c.locacao_id=?", loc), 0)   # o dinheiro está só no relatório
            erro = recusa_parcelas_acima_do_contrato(conn, loc, 70.0, "editar")
            self.assertIn("A conta principal do contrato já recebeu R$ 50,00", erro or "")
            self.assertIn("(R$ 40,00) o novo valor (R$ 70,00) deixaria só R$ 30,00 para ela", erro)
            self.assertIsNone(recusa_parcelas_acima_do_contrato(conn, loc, 90.0, "editar"))              # sobram R$ 50,00: cabe
        finally:
            conn.close()

    def test_sem_parcelas_a_regra_da_conta_principal_nao_entra(self):
        loc = self._contrato(20)
        principal = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        self._pedido("POST", f"/financeiro/receber/{principal}/pagamento", {"valor": "60", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"})
        self.assertEqual(self._editar_qtd(loc, 14).tipo, "success")           # R$ 70,00: ainda cobre os R$ 60,00 recebidos
        self.assertEqual(self._editar_qtd(loc, 10).tipo, "danger")            # R$ 50,00: abaixo do já pago (regra que já existia)

    def test_a_edicao_sem_mudar_o_valor_continua_valendo_mesmo_com_parcelas_acima(self):
        # estado já inconsistente (parcelas acima do valor): editar só o endereço não é barrado por isso se o valor não cair
        loc = self._contrato(20)
        self._parcela(loc, 100)
        self.assertEqual(self._editar_qtd(loc, 20).tipo, "success")


class TestDesfazerRenovacao(_Base):
    def _renovar(self, loc):
        r = self._pedido("POST", f"/locacoes/{loc}/renovar", {"periodo": "semana", "vezes": "1"})
        self.assertEqual(r.tipo, "success", r.msg)
        return self._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", loc)

    def test_desfazer_que_deixaria_o_contrato_abaixo_das_parcelas_e_recusado(self):
        loc = self._contrato(20)                       # R$ 100,00
        ren = self._renovar(loc)
        total = self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)
        self.assertGreater(total, 100.0)
        self._parcela(loc, 100 + (total - 100) / 2)    # parcela maior que o contrato original, cabe no renovado
        antes = self._estado(loc)
        r = self._pedido("POST", f"/locacoes/{loc}/renovacoes/{ren}/desfazer")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("Desfazer esta renovação deixaria o contrato em R$ 100,00", r.msg)
        self.assertIn("lançados em contas à parte (parcelas)", r.msg)
        self.assertEqual(self._estado(loc), antes)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", loc), 1)

    def test_desfazer_que_cabe_nas_parcelas_passa(self):
        loc = self._contrato(20)
        ren = self._renovar(loc)
        self._parcela(loc, 80)
        r = self._pedido("POST", f"/locacoes/{loc}/renovacoes/{ren}/desfazer")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 100.0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", loc), 0)

    def test_desfazer_sem_parcelas_passa(self):
        loc = self._contrato(20)
        ren = self._renovar(loc)
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/renovacoes/{ren}/desfazer").tipo, "success")


class TestAvisosNosRelatorios(_Base):
    def _contrato_quinzena(self):
        loc = self._contrato(20, "quinzena")           # R$ 300,00
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 300.0)
        return loc

    def test_devolucao_antecipada_abaixo_das_parcelas_avisa_mas_registra(self):
        loc = self._contrato_quinzena()
        self._parcela(loc, 250)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_total", f"{self.numero}-R1", "2026-09-03T10:00", [(item, 20)])   # 2 dias: R$ 200,00
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertTrue(r.msg.startswith("Relatório registrado."), r.msg)
        self.assertIn("Atenção: as contas lançadas à parte (parcelas) somam R$ 250,00, mais que o valor do contrato (R$ 200,00)", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc), 1)

    def test_sem_parcelas_acima_nao_avisa(self):
        loc = self._contrato_quinzena()
        self._parcela(loc, 150)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_total", f"{self.numero}-R1", "2026-09-03T10:00", [(item, 20)])
        self.assertEqual((r.tipo, r.msg), ("success", "Relatório registrado."))

    def test_corrigir_o_relatorio_para_um_valor_menor_avisa(self):
        loc = self._contrato_quinzena()
        self._parcela(loc, 150)
        item = self._itens(loc)[0]
        self._relatorio(loc, "devolucao_total", f"{self.numero}-R1", "2026-09-03T10:00", [(item, 20)])      # R$ 200,00: cabe
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        r = self._editar_relatorio(loc, rid, "devolucao_total", f"{self.numero}-R1", "2026-09-01T18:00", [(item, 20)])   # 1 dia: R$ 100,00
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("Relatório atualizado.", r.msg)
        self.assertIn("somam R$ 150,00, mais que o valor do contrato (R$ 100,00)", r.msg)

    def test_excluir_o_relatorio_que_sustentava_o_valor_avisa(self):
        # remessa de mais 10 peças: a cobrança dela entra no valor do contrato quando é devolvida; excluir essa devolução tira o valor
        loc = self._contrato(10)                        # R$ 50,00
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "remessa", f"{self.numero}-R1", "2026-09-02T08:00", [(item, 10, "diaria")], data_hora_prevista_termino="2026-09-12T08:00")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        r = self._relatorio(loc, "devolucao_total", f"{self.numero}-R2", "2026-09-04T08:00", [(item, 20)])   # 10 originais + 10 da remessa
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        total = self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)
        self.assertGreater(total, 50.0)
        self._parcela(loc, 50 + (total - 50) / 2)       # cabe enquanto a remessa está cobrada
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", f"{self.numero}-R2")
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/excluir")
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("Relatório excluído.", r.msg)
        self.assertIn("Atenção: as contas lançadas à parte (parcelas) somam", r.msg)


if __name__ == "__main__":
    unittest.main()
