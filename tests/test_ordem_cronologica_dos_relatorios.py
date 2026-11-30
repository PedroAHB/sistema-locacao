"""Testes: um item não pode sair antes de chegar (ordem cronológica dos relatórios do contrato).

Achado da auditoria de 05/10/2026 (ACH-03): um contrato de 26 plataformas desde 13/06, com 8 delas trocadas por compactador em 07/07 às 17:00,
cobrou R$ 11.040,00 pelo compactador (um mês inteiro) quando a devolução total foi digitada às 11:00 do mesmo dia, antes da troca; digitada às
18:00 a cobrança é R$ 2.048,00. Nos dois casos a resposta era "sucesso", sem aviso. Decisão do usuário: recusar com mensagem, com a regra
completa: em nenhum momento um item pode ficar com saldo negativo pelas datas e horas, para troca, remessa de equipamento novo, remessa em item
existente, e também ao corrigir a data ou excluir um relatório de que outros dependem. A ordem em que os relatórios foram DIGITADOS não importa.

Rodar com:
    python -m unittest tests.test_ordem_cronologica_dos_relatorios
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        # os preços do caso da auditoria: plataformas por peça e por dia; compactador em pacote fechado
        self.plat = self._equipamento(nome=f"Plataformas {self._n()}", tipo="por_peca_dia", diaria=4.0, semana=2.6, quinzena=1.7, mes=1.05)
        self.comp = self._equipamento(nome=f"Compactador {self._n()}", tipo="pacote_periodo", diaria=210.0, semana=640.0, quinzena=900.0, mes=1300.0)

    def _contrato(self, qtd=26, inicio="2026-06-13T08:00", termino="2026-07-13T08:00"):
        self.num = f"O-{self._n()}"
        r, loc = self._gerar(self.cli, [(self.plat, qtd, "diaria")], numero=self.num, inicio=inicio, termino=termino)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc

    def _troca(self, loc, hora, qtd=8, substituto=None, numero=None):
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "troca_parcial", numero or f"{self.num}-T", hora, [(item, qtd, "", substituto or self.comp)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        return r

    def _n_relatorios(self, loc):
        return self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc)

    def _valor_do_novo_item(self, loc):
        item = self._itens(loc)[-1]
        return self._um("SELECT COALESCE(SUM(valor_calculado),0) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item)


class TestItemQueEntraPorTroca(_Base):
    def test_devolucao_total_antes_da_troca_e_recusada(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00")
        a, b = self._itens(loc)[0], self._itens(loc)[1]
        antes = self._n_relatorios(loc)
        r = self._relatorio(loc, "devolucao_total", f"{self.num}-D", "2026-07-07T11:00", [(a, 18), (b, 8)])
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertTrue(r.msg.startswith("Este relatório mexe em "), r.msg)
        self.assertIn("em 07/07/2026 11:00", r.msg)
        self.assertIn("esse item só chega ao cliente em 07/07/2026 17:00 (relatório " + f"{self.num}-T)", r.msg)
        self.assertIn("Corrija a data e a hora", r.msg)
        self.assertEqual(self._n_relatorios(loc), antes)

    def test_a_mesma_devolucao_depois_da_troca_passa_com_a_cobranca_certa(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00")
        a, b = self._itens(loc)[0], self._itens(loc)[1]
        r = self._relatorio(loc, "devolucao_total", f"{self.num}-D", "2026-07-07T18:00", [(a, 18), (b, 8)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._valor_do_novo_item(loc), 1932.0)     # R$ 1.760,00 do dia + R$ 288,00 dos dias das plataformas que saíram na troca

    def test_troca_com_o_mesmo_equipamento_tambem(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00", substituto=self.plat)
        novo = self._itens(loc)[1]
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-07T09:00", [(novo, 2)])
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("só chega ao cliente em 07/07/2026 17:00", r.msg)

    def test_dia_anterior_tambem_e_recusado(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00")
        novo = self._itens(loc)[1]
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-06T17:00", [(novo, 1)])
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("em 06/07/2026 17:00", r.msg)

    def test_assistencia_do_item_antes_dele_chegar_tambem(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00")
        novo = self._itens(loc)[1]
        r = self._relatorio(loc, "assistencia_tecnica", f"{self.num}-A", "2026-07-07T10:00", [(novo, 1)], causa_provavel="x", servico_realizado="y")
        self.assertEqual(r.tipo, "danger", r.msg)

    def test_no_mesmo_minuto_o_que_chega_vem_antes_do_que_sai(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00")
        novo = self._itens(loc)[1]
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-07T17:00", [(novo, 1)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)


class TestRemessa(_Base):
    def _remessa_nova(self, loc, hora, qtd=3, numero=None):
        return self._relatorio(loc, "remessa", numero or f"{self.num}-RM", hora, [], novo_equipamento_id=[self.comp], nova_quantidade=[qtd], novo_periodo=["diaria"],
                               novo_numero_controle=[""], data_hora_prevista_termino="2026-07-30T08:00")

    def test_devolver_equipamento_novo_antes_da_remessa_que_o_trouxe_e_recusado(self):
        loc = self._contrato()
        r = self._remessa_nova(loc, "2026-07-10T15:00")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        novo = self._itens(loc)[-1]
        antes = self._n_relatorios(loc)
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-10T09:00", [(novo, 3)])
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("esse item só chega ao cliente em 10/07/2026 15:00 (relatório " + f"{self.num}-RM)", r.msg)
        self.assertEqual(self._n_relatorios(loc), antes)
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-10T16:00", [(novo, 3)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)

    def test_remessa_em_item_existente_so_vale_depois_da_data_dela(self):
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "remessa", f"{self.num}-RM", "2026-07-05T08:00", [(item, 10, "diaria")], data_hora_prevista_termino="2026-07-20T08:00")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        # 15 de 20 em posse no total, mas em 03/07 só havia as 10 do contrato
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-03T10:00", [(item, 15)])
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("só chega ao cliente em 05/07/2026 08:00", r.msg)
        # as 10 do contrato podem voltar antes da remessa, e as 15 depois dela
        self.assertIn(self._relatorio(loc, "devolucao_parcial", f"{self.num}-D1", "2026-07-03T10:00", [(item, 10)]).tipo, ("success", "warning"))
        self.assertIn(self._relatorio(loc, "devolucao_parcial", f"{self.num}-D2", "2026-07-06T10:00", [(item, 10)]).tipo, ("success", "warning"))

    def test_a_ordem_em_que_foram_digitados_nao_importa(self):
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        # primeiro digita a devolução do dia 10 (de 5 das 10), depois a remessa do dia 5, depois outra devolução do dia 12
        self.assertIn(self._relatorio(loc, "devolucao_parcial", f"{self.num}-D1", "2026-07-10T10:00", [(item, 5)]).tipo, ("success", "warning"))
        self.assertIn(self._relatorio(loc, "remessa", f"{self.num}-RM", "2026-07-05T08:00", [(item, 10, "diaria")], data_hora_prevista_termino="2026-07-20T08:00").tipo, ("success", "warning"))
        self.assertIn(self._relatorio(loc, "devolucao_parcial", f"{self.num}-D2", "2026-07-12T10:00", [(item, 10)]).tipo, ("success", "warning"))
        self.assertEqual(self._n_relatorios(loc), 3)


class TestCorrigirEExcluir(_Base):
    def _rid(self, numero):
        return self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)

    def _devolucao_depois_da_troca(self):
        loc = self._contrato()
        self._troca(loc, "2026-07-07T17:00", numero=f"{self.num}-T")
        novo = self._itens(loc)[1]
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-08T10:00", [(novo, 8)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        return loc, self._itens(loc)[0]

    def test_adiar_a_troca_para_depois_da_devolucao_e_recusado(self):
        loc, original = self._devolucao_depois_da_troca()
        rid = self._rid(f"{self.num}-T")
        r = self._editar_relatorio(loc, rid, "troca_parcial", f"{self.num}-T", "2026-07-09T08:00", [(original, 8, "", self.comp)])
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertTrue(r.msg.startswith(f"O relatório {self.num}-D mexe em "), r.msg)
        self.assertIn("só chega ao cliente em 09/07/2026 08:00", r.msg)
        self.assertEqual(self._um("SELECT data_hora_devolucao FROM relatorios_devolucao WHERE id=?", rid), "2026-07-07 17:00")

    def test_antecipar_a_troca_ou_mante_la_passa(self):
        loc, original = self._devolucao_depois_da_troca()
        rid = self._rid(f"{self.num}-T")
        for hora in ("2026-07-07T17:00", "2026-07-06T08:00"):
            r = self._editar_relatorio(loc, rid, "troca_parcial", f"{self.num}-T", hora, [(original, 8, "", self.comp)])
            self.assertIn(r.tipo, ("success", "warning"), (hora, r.msg))

    def test_corrigir_a_data_da_propria_devolucao_para_antes_da_troca_e_recusado(self):
        loc, _ = self._devolucao_depois_da_troca()
        rid = self._rid(f"{self.num}-D")
        novo = self._itens(loc)[1]
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", f"{self.num}-D", "2026-07-07T09:00", [(novo, 8)])
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertTrue(r.msg.startswith("Este relatório mexe em "), r.msg)

    def test_excluir_a_remessa_de_que_uma_devolucao_depende_e_recusado(self):
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        self._relatorio(loc, "remessa", f"{self.num}-RM", "2026-07-05T08:00", [(item, 10, "diaria")], data_hora_prevista_termino="2026-07-20T08:00")
        self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-08T10:00", [(item, 15)])
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{self._rid(f'{self.num}-RM')}/excluir")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertEqual(self._n_relatorios(loc), 2)

    def test_excluir_a_remessa_que_so_deixa_o_saldo_certo_no_total_mas_errado_no_tempo(self):
        # duas remessas (dia 5 e dia 10) e uma devolução de 15 no dia 7: no total sobra saldo sem a primeira remessa, mas no dia 7 faltariam peças
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        for numero, hora in (("A", "2026-07-05T08:00"), ("B", "2026-07-10T08:00")):
            self.assertIn(self._relatorio(loc, "remessa", f"{self.num}-{numero}", hora, [(item, 10, "diaria")], data_hora_prevista_termino="2026-07-25T08:00").tipo, ("success", "warning"))
        self.assertIn(self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-07T10:00", [(item, 15)]).tipo, ("success", "warning"))
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{self._rid(f'{self.num}-A')}/excluir")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertTrue(r.msg.startswith(f"O relatório {self.num}-D mexe em "), r.msg)
        self.assertIn("só chega ao cliente em 10/07/2026 08:00", r.msg)
        self.assertEqual(self._n_relatorios(loc), 3)

    def test_excluir_um_relatorio_sem_dependentes_continua_funcionando(self):
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-08T10:00", [(item, 3)])
        r = self._pedido("POST", f"/locacoes/{loc}/relatorio/{self._rid(f'{self.num}-D')}/excluir")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._n_relatorios(loc), 0)

    def test_contrato_que_ja_estava_inconsistente_nao_trava_a_correcao_de_outro_relatorio(self):
        loc, original = self._devolucao_depois_da_troca()
        # dado antigo ruim, de antes desta regra: a troca vai parar DEPOIS da devolução
        self._sql("UPDATE relatorios_devolucao SET data_hora_devolucao='2026-07-09 08:00' WHERE numero=?", f"{self.num}-T")
        rid = self._rid(f"{self.num}-D")
        novo = self._itens(loc)[1]
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", f"{self.num}-D", "2026-07-08T10:00", [(novo, 8)], observacoes="só mudei o texto")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT observacoes FROM relatorios_devolucao WHERE id=?", rid), "só mudei o texto")


class TestMensagens(_Base):
    def test_sem_chegada_depois_a_mensagem_fala_do_saldo(self):
        # a devolução deixa o saldo negativo no momento, sem nenhuma chegada depois: quem aponta é o saldo
        loc = self._contrato(qtd=10)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", f"{self.num}-D", "2026-07-03T10:00", [(item, 11)])
        self.assertEqual(r.tipo, "danger")
        self.assertIn("só há 10 com o cliente", r.msg)          # a regra de quantidade vem antes, com a mensagem de sempre


if __name__ == "__main__":
    unittest.main()
