"""Testes das ações que a suíte nunca executava (achado ACH-10 da auditoria de 05/10/2026): inativar e excluir unidade, cancelar conta a pagar e a receber,
excluir custo e OS, inativar e excluir plano de manutenção, editar conta (com e sem contrato), e os filtros do Financeiro.

Cada ação é chamada de verdade (servidor num banco temporário, tests/ajuda_servidor.py) com o caso que dá certo e com os que devem ser recusados — nunca
"sucesso" no que não foi feito, nunca erro 500 — conferindo também o que ficou (ou não) no banco.

Rodar com:
    python -m unittest tests.test_acoes_que_nenhum_teste_executava
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))
        self.ids = montar_dados(self)

    def _unidade_nova(self, equip=None, horimetro=False):
        equip = equip or self._equipamento(nome=f"Equip {self._n()}")
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": f"U-{self._n()}", "observacoes": "", "horimetro_ativo": "1" if horimetro else "",
                                                                          "horimetro_inicial": "50" if horimetro else ""})
        self.assertEqual(r.tipo, "success", r.msg)
        return equip, self._um("SELECT id FROM equipamento_unidades WHERE equipamento_id=? ORDER BY id DESC LIMIT 1", equip)

    def ok(self, r, trecho=""):
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertIn(trecho, r.msg)

    def recusa(self, r, trecho):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)


class TestUnidades(_Base):
    def test_inativar_e_reativar(self):
        equip, un = self._unidade_nova()
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/inativar")
        self.ok(r, "Unidade inativada.")
        self.assertEqual(self._um("SELECT ativo FROM equipamento_unidades WHERE id=?", un), 0)
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/inativar")
        self.ok(r, "Unidade reativada.")
        self.assertEqual(self._um("SELECT ativo FROM equipamento_unidades WHERE id=?", un), 1)

    def test_inativar_unidade_de_outro_equipamento_ou_que_nao_existe(self):
        equip, un = self._unidade_nova()
        outro = self._equipamento()
        self.recusa(self._pedido("POST", f"/equipamentos/{outro}/unidades/{un}/inativar"), "Unidade não encontrada. Volte à lista e abra de novo.")
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/99999999/inativar"), "Unidade não encontrada. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT ativo FROM equipamento_unidades WHERE id=?", un), 1)

    def test_excluir_unidade_livre_apaga_a_unidade_e_leva_junto_leituras_e_planos(self):
        equip, un = self._unidade_nova(horimetro=True)
        self.assertEqual(self._pedido("POST", f"/manutencao/unidades/{un}/leitura", {"leitura": "60", "data_leitura": "", "responsavel": "", "observacoes": "", "confirmar_leitura": ""}).tipo, "success")
        r = self._pedido("POST", "/manutencao/planos/novo", {"equipamento_id": equip, "unidade_id": un, "nome": "Plano da unidade", "intervalo_horas": "100", "intervalo_meses": "",
                                                              "data_limite": "", "base_horimetro": "", "base_data": "", "aviso_horas": "", "aviso_dias": "", "observacoes": "",
                                                              "intervalo_dias_campo": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", un)
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/excluir")
        self.ok(r, f'Unidade "{patrimonio}" excluída.')
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE id=?", un), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id=?", un), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_planos WHERE unidade_id=?", un), 0)

    def test_unidade_com_os_em_aberto_nao_e_excluida(self):
        i = self.ids
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", i["unid"])
        r = self._pedido("POST", f"/equipamentos/{i['equip']}/unidades/{i['unid']}/excluir")
        self.recusa(r, f'A unidade "{patrimonio}" tem a ordem de serviço')
        self.assertIn("em aberto", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE id=?", i["unid"]), 1)

    def test_unidade_em_posse_de_um_cliente_nao_e_excluida(self):
        equip, un = self._unidade_nova()
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", un)
        r, loc = self._gerar(self.ids["cli"], [(equip, 1, "diaria")], numero=f"POS-{self._n()}", numero_controle=[patrimonio])
        self.assertEqual(r.tipo, "success", r.msg)
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/excluir")
        self.recusa(r, "está com um cliente")
        self.assertIn("registre a devolução antes de excluir", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE id=?", un), 1)
        # depois da devolução total, a unidade volta a poder sair
        item = self._itens(loc)[0]
        self.assertIn(self._relatorio(loc, "devolucao_total", f"DV-{self._n()}", "2026-09-05T10:00", [(item, 1)]).tipo, ("success", "warning"))
        self.ok(self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/excluir"), "excluída")

    def test_excluir_unidade_que_nao_existe(self):
        equip, un = self._unidade_nova()
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/99999999/excluir"), "Unidade não encontrada. Volte à lista e abra de novo.")
        self.recusa(self._pedido("POST", f"/equipamentos/{self._equipamento()}/unidades/{un}/excluir"), "Unidade não encontrada. Volte à lista e abra de novo.")


class TestContasAPagarEAReceber(_Base):
    def _pagar_conta(self, **extra):
        dados = {"fornecedor_id": "", "descricao": f"conta {self._n()}", "valor": "100", "vencimento": "2026-10-30", "categoria": ""}
        dados.update(extra)
        self.assertEqual(self._pedido("POST", "/financeiro/pagar/novo", dados).tipo, "success")
        return self._um("SELECT id FROM contas_pagar WHERE descricao=?", dados["descricao"])

    def _receber_conta(self, valor="100"):
        dados = {"cliente_id": self.ids["cli"], "descricao": f"avulsa {self._n()}", "valor": valor, "vencimento": "2026-10-30", "forma_pagamento": "", "locacao_id": ""}
        self.assertEqual(self._pedido("POST", "/financeiro/receber/novo", dados).tipo, "success")
        return self._um("SELECT id FROM contas_receber WHERE descricao=?", dados["descricao"])

    def test_cancelar_conta_a_pagar_sem_pagamento(self):
        cp = self._pagar_conta()
        self.ok(self._pedido("POST", f"/financeiro/pagar/{cp}/cancelar"), "Conta cancelada.")
        self.assertEqual(self._um("SELECT status FROM contas_pagar WHERE id=?", cp), "cancelado")

    def test_conta_a_pagar_com_pagamento_nao_cancela(self):
        cp = self._pagar_conta()
        self.assertEqual(self._pedido("POST", f"/financeiro/pagar/{cp}/pagamento", {"valor": "10", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""}).tipo, "success")
        self.recusa(self._pedido("POST", f"/financeiro/pagar/{cp}/cancelar"), "já recebeu pagamento")
        self.assertEqual(self._um("SELECT status FROM contas_pagar WHERE id=?", cp), "parcial")

    def test_cancelar_conta_a_pagar_que_nao_existe(self):
        self.recusa(self._pedido("POST", "/financeiro/pagar/99999999/cancelar"), "Conta não encontrada. Volte à lista e abra de novo.")

    def test_cancelar_conta_a_receber_avulsa_e_a_com_pagamento(self):
        livre, paga = self._receber_conta(), self._receber_conta()
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{paga}/pagamento", {"valor": "10", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""}).tipo, "success")
        self.ok(self._pedido("POST", f"/financeiro/receber/{livre}/cancelar"), "Conta cancelada.")
        self.recusa(self._pedido("POST", f"/financeiro/receber/{paga}/cancelar"), "já recebeu pagamento")
        self.recusa(self._pedido("POST", "/financeiro/receber/99999999/cancelar"), "Conta não encontrada. Volte à lista e abra de novo.")

    def test_cancelar_parcela_de_contrato_devolve_o_valor_a_conta_automatica(self):
        loc = self.ids["loc"]
        valor_antes = self._um("SELECT valor FROM contas_receber WHERE id=?", self.ids["cr"])
        self.assertEqual(self._parcela(loc, 20).tipo, "success")
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=0 ORDER BY id DESC LIMIT 1", loc)
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE id=?", self.ids["cr"]), valor_antes - 20)
        self.ok(self._pedido("POST", f"/financeiro/receber/{parcela}/cancelar"), "O valor voltou para a conta automática")
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE id=?", self.ids["cr"]), valor_antes)

    def test_a_conta_automatica_do_contrato_nao_se_cancela(self):
        r = self._pedido("POST", f"/financeiro/receber/{self.ids['cr']}/cancelar")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertNotEqual(self._um("SELECT status FROM contas_receber WHERE id=?", self.ids["cr"]), "cancelado")

    def test_editar_conta_avulsa_acompanha_o_status(self):
        conta = self._receber_conta("100")
        base = {"descricao": "editada", "vencimento": "2026-11-15", "forma_pagamento": "PIX"}
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "60", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""}).tipo, "success")
        self.recusa(self._pedido("POST", f"/financeiro/receber/{conta}/editar", {**base, "valor": "50"}), "não pode ser menor que o já pago")
        self.ok(self._pedido("POST", f"/financeiro/receber/{conta}/editar", {**base, "valor": "60"}), "Conta atualizada.")
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), "pago")           # o valor passou a ser só o que já foi pago
        self.ok(self._pedido("POST", f"/financeiro/receber/{conta}/editar", {**base, "valor": "200"}), "Conta atualizada.")
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), "parcial")

    def test_conta_cancelada_continua_cancelada_depois_de_editada(self):
        conta = self._receber_conta()
        self._pedido("POST", f"/financeiro/receber/{conta}/cancelar")
        self.ok(self._pedido("POST", f"/financeiro/receber/{conta}/editar", {"descricao": "x", "valor": "80", "vencimento": "2026-11-15", "forma_pagamento": ""}), "Conta atualizada.")
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), "cancelado")
        cp = self._pagar_conta()
        self._pedido("POST", f"/financeiro/pagar/{cp}/cancelar")
        self.ok(self._pedido("POST", f"/financeiro/pagar/{cp}/editar", {"descricao": "x", "valor": "80", "vencimento": "2026-11-15", "categoria": ""}), "Conta atualizada.")
        self.assertEqual(self._um("SELECT status FROM contas_pagar WHERE id=?", cp), "cancelado")

    def test_editar_conta_a_pagar_acompanha_o_status_e_recusa_valor_menor_que_o_pago(self):
        cp = self._pagar_conta(valor="100")
        self._pedido("POST", f"/financeiro/pagar/{cp}/pagamento", {"valor": "40", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""})
        base = {"descricao": "ed", "vencimento": "2026-11-15", "categoria": "Peças"}
        self.recusa(self._pedido("POST", f"/financeiro/pagar/{cp}/editar", {**base, "valor": "30"}), "não pode ser menor que o já pago")
        self.ok(self._pedido("POST", f"/financeiro/pagar/{cp}/editar", {**base, "valor": "40"}), "Conta atualizada.")
        self.assertEqual(self._um("SELECT status FROM contas_pagar WHERE id=?", cp), "pago")
        self.recusa(self._pedido("POST", "/financeiro/pagar/99999999/editar", {**base, "valor": "40"}), "Conta não encontrada. Volte à lista e abra de novo.")

    def test_dividir_a_conta_automatica_do_contrato_ao_editar(self):
        loc, cr = self.ids["loc"], self.ids["cr"]
        valor = self._um("SELECT valor FROM contas_receber WHERE id=?", cr)
        r = self._pedido("POST", f"/financeiro/receber/{cr}/editar", {"descricao": "primeira parte", "valor": str(valor / 2), "vencimento": "2026-11-15", "forma_pagamento": ""})
        self.ok(r, "Conta dividida")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber WHERE locacao_id=? AND status<>'cancelado'", loc), 2)
        r = self._pedido("POST", f"/financeiro/receber/{cr}/editar", {"descricao": "x", "valor": str(valor * 10), "vencimento": "2026-11-15", "forma_pagamento": ""})
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)                    # acima do que o contrato tem para dividir

    def test_editar_conta_a_receber_que_nao_existe(self):
        self.recusa(self._pedido("POST", "/financeiro/receber/99999999/editar", {"descricao": "x", "valor": "10", "vencimento": "2026-11-15", "forma_pagamento": ""}), "Conta não encontrada. Volte à lista e abra de novo.")

    def test_telas_de_pagamento_e_edicao_de_conta_inexistente_ou_paga(self):
        for caminho in ("/financeiro/receber/99999999/pagamento", "/financeiro/receber/99999999/editar", "/financeiro/pagar/99999999/pagamento", "/financeiro/pagar/99999999/editar"):
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.tipo), (303, "danger"), caminho)
        conta = self._receber_conta("10")
        self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "10", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""})
        r = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento")
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("já está paga ou cancelada", r.msg)

    def test_filtros_do_financeiro_pelas_duas_abas(self):
        cp = self._pagar_conta(descricao="peça-especial-xyz", categoria="Oficina-xyz")
        corpo = self._pedido("GET", "/financeiro?tab=pagar&q_pagar=especial-xyz").corpo
        self.assertIn("peça-especial-xyz", corpo)
        self.assertNotIn("peça-especial-xyz", self._pedido("GET", "/financeiro?tab=pagar&q_pagar=nao-existe-abc").corpo)
        self.assertIn("peça-especial-xyz", self._pedido("GET", "/financeiro?tab=pagar&q_pagar=Oficina-xyz").corpo)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=pagar&status_pagar=vencido").status, 200)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=pagar&status_pagar=aberto&periodo_pagar=mes").status, 200)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=pagar&periodo_inicio_pagar=2026-01-01&periodo_fim_pagar=2026-12-31").status, 200)
        conta = self._receber_conta()
        descricao = self._um("SELECT descricao FROM contas_receber WHERE id=?", conta)
        self.assertIn(descricao, self._pedido("GET", "/financeiro?tab=receber&q_receber=" + descricao.replace(" ", "+")).corpo)
        self.assertNotIn(descricao, self._pedido("GET", "/financeiro?tab=receber&q_receber=nada-assim").corpo)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=receber&status_receber=vencido").status, 200)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=receber&periodo_inicio_receber=2026-01-01&periodo_fim_receber=2026-12-31").status, 200)
        self.assertTrue(cp)


class TestManutencao(_Base):
    def _os(self, equip=None, **extra):
        equip = equip or self._equipamento(nome=f"Equip {self._n()}")
        dados = {"equipamento_id": equip, "tipo": "corretiva", "problema": "quebrou", "quantidade": "1"}
        dados.update(extra)
        r = self._pedido("POST", "/manutencao/os/nova", dados)
        self.assertEqual(r.tipo, "success", r.msg)
        return int(r.caminho.rsplit("/", 1)[1])

    def test_excluir_custo_da_os(self):
        i = self.ids
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_custos WHERE id=?", i["custo"]), 1)
        self.ok(self._pedido("POST", f"/manutencao/os/{i['os']}/custos/{i['custo']}/excluir"), "Custo excluído.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_custos WHERE id=?", i["custo"]), 0)
        self.recusa(self._pedido("POST", f"/manutencao/os/{i['os']}/custos/{i['custo']}/excluir"), "Custo não encontrado. Volte à lista e abra de novo.")

    def test_custo_com_conta_ja_paga_nao_pode_ser_removido(self):
        os_id = self._os()
        forn = self.ids["forn"]
        r = self._pedido("POST", f"/manutencao/os/{os_id}/custos", {"categoria": "pecas", "valor": "75", "descricao": "peça com conta", "gerar_conta": "1", "fornecedor_id": forn, "vencimento": "2026-10-30"})
        self.assertEqual(r.tipo, "success", r.msg)
        custo = self._um("SELECT id FROM manutencao_custos WHERE os_id=?", os_id)
        conta = self._um("SELECT id FROM contas_pagar WHERE descricao LIKE '%peça com conta%'")
        self.assertEqual(self._pedido("POST", f"/financeiro/pagar/{conta}/pagamento", {"valor": "75", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""}).tipo, "success")
        self.recusa(self._pedido("POST", f"/manutencao/os/{os_id}/custos/{custo}/excluir"), "já tem pagamento registrado")
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_custos WHERE id=?", custo), 1)
        self.recusa(self._pedido("POST", f"/manutencao/os/{os_id}/excluir"), "já tem pagamento registrado")

    def test_excluir_os_aberta_leva_o_custo_e_a_conta_junto(self):
        os_id = self._os()
        self._pedido("POST", f"/manutencao/os/{os_id}/custos", {"categoria": "pecas", "valor": "30", "descricao": "peça sem pagar", "gerar_conta": "1", "fornecedor_id": self.ids["forn"], "vencimento": "2026-10-30"})
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_pagar WHERE descricao LIKE '%peça sem pagar%'"), 1)
        self.ok(self._pedido("POST", f"/manutencao/os/{os_id}/excluir"), "Ordem de serviço excluída.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_os WHERE id=?", os_id), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_custos WHERE os_id=?", os_id), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_pagar WHERE descricao LIKE '%peça sem pagar%'"), 0)

    def test_so_exclui_os_aberta_ou_cancelada(self):
        os_id = self._os()
        self.assertEqual(self._pedido("POST", f"/manutencao/os/{os_id}/status", {"novo_status": "em_manutencao", "nota": ""}).tipo, "success")
        self.recusa(self._pedido("POST", f"/manutencao/os/{os_id}/excluir"), "Só dá para excluir uma OS aberta")
        self.assertEqual(self._pedido("POST", f"/manutencao/os/{os_id}/status", {"novo_status": "cancelada", "nota": "", "confirmado": "1"}).tipo, "success")
        self.ok(self._pedido("POST", f"/manutencao/os/{os_id}/excluir"), "Ordem de serviço excluída.")
        self.recusa(self._pedido("POST", "/manutencao/os/99999999/excluir"), "Ordem de serviço não encontrada. Volte à lista e abra de novo.")

    def test_inativar_e_reativar_plano(self):
        plano = self.ids["plano"]
        self.ok(self._pedido("POST", f"/manutencao/planos/{plano}/inativar"), "Plano inativado")
        self.assertEqual(self._um("SELECT ativo FROM manutencao_planos WHERE id=?", plano), 0)
        self.assertEqual(self._pedido("GET", "/manutencao/planos").status, 200)
        self.ok(self._pedido("POST", f"/manutencao/planos/{plano}/inativar"), "Plano reativado.")
        self.assertEqual(self._um("SELECT ativo FROM manutencao_planos WHERE id=?", plano), 1)
        self.recusa(self._pedido("POST", "/manutencao/planos/99999999/inativar"), "Plano não encontrado. Volte à lista e abra de novo.")

    def test_excluir_plano(self):
        plano = self.ids["plano"]
        self.ok(self._pedido("POST", f"/manutencao/planos/{plano}/excluir"), "Plano excluído.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_planos WHERE id=?", plano), 0)
        self.recusa(self._pedido("POST", f"/manutencao/planos/{plano}/excluir"), "Plano não encontrado. Volte à lista e abra de novo.")

    def test_telas_de_os_e_plano_que_nao_existem(self):
        for caminho in ("/manutencao/os/99999999", "/manutencao/planos/99999999/editar"):
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.tipo), (303, "danger"), caminho)


if __name__ == "__main__":
    unittest.main()
