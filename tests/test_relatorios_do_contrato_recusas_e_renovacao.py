"""Testes das recusas dos relatórios do contrato (novo, corrigido e excluído), da renovação e do status do contrato que a suíte nunca executava (achado ACH-10 da
auditoria de 05/10/2026): tipo, número e data inválidos, item que não é do contrato, quantidade acima do que o cliente tem, remessa sem período, equipamento novo inválido,
devolução total que deixa sobra, troca com patrimônio que não existe, saldo que ficaria negativo ao corrigir ou excluir, renovar e desfazer a renovação, e o status do pagamento
de cada relatório.

Cada recusa tem de voltar com mensagem em vermelho e NÃO gravar nada. Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_relatorios_do_contrato_recusas_e_renovacao
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento(nome=f"Cavalete {self._n()}")
        r, self.loc = self._gerar(self.cli, [(self.eq, 5, "diaria")], numero=f"RC-{self._n()}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.item = self._itens(self.loc)[0]

    def _contar(self):
        return self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", self.loc)

    def novo(self, tipo="devolucao_parcial", numero=None, data="2026-09-05T10:00", mov=None, **extra):
        return self._relatorio(self.loc, tipo, numero or f"R-{self._n()}", data, [(self.item, 1)] if mov is None else mov, **extra)

    def recusa(self, r, trecho):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)

    def ok(self, r):
        self.assertIn((r.status, r.tipo), ((303, "success"), (303, "warning")), r.msg)


class TestRelatorioNovoRecusas(_Base):
    def test_o_contrato_precisa_existir_e_ser_do_sistema(self):
        antes = self._contar()
        self.recusa(self._relatorio(99999999, "devolucao_parcial", "X-1", "2026-09-05T10:00", [(self.item, 1)]), "Contrato não encontrado. Volte à lista e abra de novo.")
        migrado = self._sql("INSERT INTO locacoes (numero_original, origem) VALUES ('M-1', 'migrado') RETURNING id")[0][0]
        self.recusa(self._relatorio(migrado, "devolucao_parcial", "X-2", "2026-09-05T10:00", [(self.item, 1)]), "Este contrato veio da planilha antiga e não recebe relatórios, remessas nem pagamentos.")
        self.assertEqual(self._contar(), antes)

    def test_tipo_numero_e_data(self):
        self.recusa(self.novo(tipo="inventado"), "Tipo de relatório inválido.")
        self.recusa(self.novo(numero="   "), "Informe o número do relatório.")
        self.recusa(self.novo(data="   "), "Informe a data e a hora do relatório.")           # (campo totalmente em branco já é barrado como campo inválido)
        self.assertEqual(self._contar(), 0)

    def test_valor_pago_ou_manual_que_nao_e_numero_conta_como_negativo(self):
        self.recusa(self.novo(valor_pago="abc"), "não podem ser negativos")
        self.recusa(self.novo(valor_manual="-5"), "não podem ser negativos")
        self.assertEqual(self._contar(), 0)

    def test_numero_de_relatorio_ja_usado(self):
        self.ok(self.novo(numero="REPETIDO"))
        self.recusa(self.novo(numero="REPETIDO"), "REPETIDO")
        self.assertEqual(self._contar(), 1)

    def test_item_que_nao_e_do_contrato_e_quantidade_acima_do_que_o_cliente_tem(self):
        self.recusa(self.novo(mov=[(99999999, 1)]), "Item inválido.")
        self.recusa(self.novo(mov=[(self.item, 6)]), "só há 5 com o cliente")
        self.assertEqual(self._contar(), 0)

    def test_nenhuma_quantidade_informada(self):
        self.recusa(self.novo(mov=[(self.item, 0)]), "Informe a quantidade de ao menos um equipamento.")

    def test_devolucao_total_que_deixa_sobra(self):
        self.recusa(self.novo(tipo="devolucao_total", mov=[(self.item, 4)]), "use \"Devolução parcial\" em vez de \"Devolução total\"")

    def test_remessa_sem_periodo(self):
        r = self._relatorio(self.loc, "remessa", f"RM-{self._n()}", "2026-09-02T08:00", [(self.item, 2, "")], data_hora_prevista_termino="2026-09-12T08:00")
        self.recusa(r, "selecione o período da remessa")

    def test_remessa_de_equipamento_novo_invalido(self):
        outro = self._equipamento(nome=f"Outro {self._n()}")
        base = dict(data_hora_prevista_termino="2026-09-12T08:00")
        numero = lambda: f"RN-{self._n()}"
        r = self._relatorio(self.loc, "remessa", numero(), "2026-09-02T08:00", [], novo_equipamento_id=[999999], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[""], **base)
        self.recusa(r, "Equipamento novo inválido.")
        r = self._relatorio(self.loc, "remessa", numero(), "2026-09-02T08:00", [], novo_equipamento_id=[self.eq], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[""], **base)
        self.recusa(r, "já faz parte deste contrato")
        r = self._relatorio(self.loc, "remessa", numero(), "2026-09-02T08:00", [], novo_equipamento_id=[outro, outro], nova_quantidade=[1, 1], novo_periodo=["diaria", "diaria"],
                            novo_numero_controle=["", ""], **base)
        self.recusa(r, "foi adicionado mais de uma vez")
        r = self._relatorio(self.loc, "remessa", numero(), "2026-09-02T08:00", [], novo_equipamento_id=[outro], nova_quantidade=[1], novo_periodo=[""], novo_numero_controle=[""], **base)
        self.recusa(r, "selecione o período")
        self.assertEqual(self._contar(), 0)

    def test_equipamento_novo_com_unidade_que_nao_existe_ou_em_manutencao(self):
        equip = self._equipamento(nome=f"Com unidade {self._n()}")
        patrimonio = f"PU-{self._n()}"
        self.assertEqual(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": patrimonio, "observacoes": ""}).tipo, "success")
        base = dict(data_hora_prevista_termino="2026-09-12T08:00")
        r = self._relatorio(self.loc, "remessa", f"RN-{self._n()}", "2026-09-02T08:00", [], novo_equipamento_id=[equip], nova_quantidade=[1], novo_periodo=["diaria"],
                            novo_numero_controle=["NAO-EXISTE"], **base)
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        os_ = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": equip, "tipo": "corretiva", "problema": "parada", "quantidade": "1", "unidade_id": self._um("SELECT id FROM equipamento_unidades WHERE patrimonio=?", patrimonio)})
        self.assertEqual(os_.tipo, "success", os_.msg)
        r = self._relatorio(self.loc, "remessa", f"RN-{self._n()}", "2026-09-02T08:00", [], novo_equipamento_id=[equip], nova_quantidade=[1], novo_periodo=["diaria"],
                            novo_numero_controle=[patrimonio], **base)
        self.recusa(r, "em manutenção")

    def test_troca_com_patrimonio_retirado_que_nao_existe(self):
        equip = self._equipamento(nome=f"Com unidades {self._n()}")
        patrimonios = []
        for _ in range(2):
            patrimonios.append(f"PT-{self._n()}")
            self.assertEqual(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": patrimonios[-1], "observacoes": ""}).tipo, "success")
        r, loc = self._gerar(self.cli, [(equip, 1, "diaria")], numero=f"TT-{self._n()}", numero_controle=[patrimonios[0]])
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        dados = dict(motivo="quebrou", patrimonio_retirado=["NAO-CADASTRADO"], patrimonio_novo=[patrimonios[1]])
        r = self._relatorio(loc, "troca_parcial", f"TR-{self._n()}", "2026-09-03T09:00", [(item, 1, "", equip)], **dados)
        self.recusa(r, "não está cadastrado")

    def test_troca_com_unidade_nova_ja_alugada_por_outro_contrato(self):
        equip = self._equipamento(nome=f"Com unidades {self._n()}")
        patrimonios = []
        for _ in range(2):
            patrimonios.append(f"PV-{self._n()}")
            self.assertEqual(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": patrimonios[-1], "observacoes": ""}).tipo, "success")
        r, loc_a = self._gerar(self.cli, [(equip, 1, "diaria")], numero=f"TA-{self._n()}", numero_controle=[patrimonios[0]])
        r, loc_b = self._gerar(self.cli, [(equip, 1, "diaria")], numero=f"TB-{self._n()}", numero_controle=[patrimonios[1]])
        item = self._itens(loc_a)[0]
        r = self._relatorio(loc_a, "troca_parcial", f"TR-{self._n()}", "2026-09-03T09:00", [(item, 1, "", equip)], motivo="quebrou", patrimonio_retirado=[patrimonios[0]],
                            patrimonio_novo=[patrimonios[1]])
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)               # a unidade nova está com o outro contrato

    def test_a_tela_de_novo_relatorio_de_contrato_inexistente(self):
        self.assertEqual(self._pedido("GET", "/locacoes/99999999/relatorio/novo").tipo, "danger")
        self.assertEqual(self._pedido("GET", "/locacoes/99999999/relatorio/simular?tipo=devolucao_parcial&data_hora=2026-09-06T10:00").status, 200)


class TestRelatorioCorrigidoERemovido(_Base):
    def _editar(self, rid, tipo="devolucao_parcial", numero=None, data="2026-09-05T10:00", mov=None, **extra):
        numero = numero or self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rid)
        return self._editar_relatorio(self.loc, rid, tipo, numero, data, [(self.item, 1)] if mov is None else mov, **extra)

    def setUp(self):
        super().setUp()
        self.ok(self.novo(numero=f"BASE-{self._n()}"))
        self.rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", self.loc)

    def test_recusas_basicas_ao_corrigir(self):
        self.recusa(self._editar(self.rid, tipo="inventado"), "Tipo de relatório inválido.")
        self.recusa(self._editar(self.rid, numero="   "), "Informe o número do relatório.")
        self.recusa(self._editar(self.rid, data="   "), "Informe a data e a hora do relatório.")
        self.recusa(self._editar(self.rid, mov=[(self.item, 0)]), "Informe a quantidade de ao menos um equipamento.")
        self.recusa(self._editar(self.rid, mov=[(99999999, 1)]), "Item inválido.")
        self.recusa(self._editar(self.rid, mov=[(self.item, 6)]), "só há 5 com o cliente (sem este relatório)")

    def test_numero_ja_usado_por_outro_relatorio_do_contrato(self):
        self.ok(self.novo(numero="OUTRO-NUM"))
        self.recusa(self._editar(self.rid, numero="OUTRO-NUM"), "OUTRO-NUM")

    def test_relatorio_que_nao_e_do_contrato(self):
        outro = self._sql("INSERT INTO locacoes (numero_original, origem) VALUES ('M-2', 'migrado') RETURNING id")[0][0]
        r = self._editar_relatorio(outro, self.rid, "devolucao_parcial", "X", "2026-09-05T10:00", [(self.item, 1)])
        self.recusa(r, "Relatório não encontrado. Volte à lista e abra de novo.")
        self.recusa(self._editar_relatorio(self.loc, 99999999, "devolucao_parcial", "X", "2026-09-05T10:00", [(self.item, 1)]), "Relatório não encontrado. Volte à lista e abra de novo.")

    def test_valor_pago_invalido_ao_corrigir(self):
        self.recusa(self._editar(self.rid, valor_pago="abc"), "não podem ser negativos")

    def test_corrigir_a_remessa_que_ja_foi_devolvida_deixaria_o_saldo_negativo(self):
        self.ok(self._relatorio(self.loc, "remessa", "REM-1", "2026-09-02T08:00", [(self.item, 3, "diaria")], data_hora_prevista_termino="2026-09-12T08:00"))
        remessa = self._um("SELECT id FROM relatorios_devolucao WHERE numero='REM-1'")
        self.ok(self._relatorio(self.loc, "devolucao_parcial", "DEV-8", "2026-09-06T10:00", [(self.item, 7)]))
        antes = self._um("SELECT quantidade FROM relatorio_movimentacoes WHERE relatorio_id=?", remessa)
        r = self._editar_relatorio(self.loc, remessa, "remessa", "REM-1", "2026-09-02T08:00", [(self.item, 1, "diaria")], data_hora_prevista_termino="2026-09-12T08:00")
        # quem barra é a conferência cronológica (pelas datas e horas dos relatórios); o conferir de saldo final de cada rota ficou como segunda trava
        # (hoje alcançável só se a cronologia deixar passar algo): por isso a mensagem esperada é a da cronologia
        self.recusa(r, "pelas datas e horas dos relatórios do contrato")
        self.assertEqual(self._um("SELECT quantidade FROM relatorio_movimentacoes WHERE relatorio_id=?", remessa), antes)       # nada foi alterado
        r = self._pedido("POST", f"/locacoes/{self.loc}/relatorio/{remessa}/excluir")
        self.recusa(r, "pelas datas e horas dos relatórios do contrato")
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE id=?", remessa), 1)

    def test_excluir_relatorio_que_nao_existe_ou_de_outro_contrato(self):
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/relatorio/99999999/excluir"), "Relatório não encontrado. Volte à lista e abra de novo.")
        self.recusa(self._pedido("POST", f"/locacoes/99999999/relatorio/{self.rid}/excluir"), "Relatório não encontrado. Volte à lista e abra de novo.")


class TestStatusDoPagamentoDoRelatorio(_Base):
    def _status(self):
        """O rótulo de pagamento de cada relatório no histórico do contrato (em ordem alfabética), ao lado do "Pago: R$ ..." dele."""
        import re
        corpo = self._pedido("GET", f"/locacoes/{self.loc}").corpo
        return sorted(re.findall(r'<span class="faint">Pago: <span class="mono">[^<]*</span></span>\s*<span class="pill pill-(?:ok|warn|muted|bad)">(Pago|Parcial|Fechado|Pendente)</span>', corpo))

    def test_parcial_pago_pendente_e_fechado(self):
        # devolução parcial sem pagar, com o contrato ainda aberto: "Pendente" (era "Em aberto"; PAD-07: dinheiro que falta é "Pendente")
        self.ok(self.novo(numero="ST-1"))
        r1 = self._um("SELECT id FROM relatorios_devolucao WHERE numero='ST-1'")
        self.assertEqual(self._status(), ["Pendente"])
        valor = self._um("SELECT valor_calculado FROM relatorio_movimentacoes WHERE relatorio_id=?", r1)
        self.assertGreater(valor, 0)
        # pagando uma parte: "Parcial"
        self.ok(self._editar_relatorio(self.loc, r1, "devolucao_parcial", "ST-1", "2026-09-05T10:00", [(self.item, 1)], valor_pago=str(round(valor / 2, 2))))
        self.assertEqual(self._status(), ["Parcial"])
        # pagando tudo: "Pago"
        self.ok(self._editar_relatorio(self.loc, r1, "devolucao_parcial", "ST-1", "2026-09-05T10:00", [(self.item, 1)], valor_pago=str(valor)))
        self.assertEqual(self._status(), ["Pago"])
        # devolução do resto, sem pagar, fecha o contrato: "Fechado"
        self.ok(self.novo(tipo="devolucao_total", numero="ST-2", mov=[(self.item, 4)], data="2026-09-06T10:00"))
        self.assertEqual(self._status(), ["Fechado", "Pago"])


class TestRenovacao(_Base):
    def _renovar(self, loc=None, periodo="semana", vezes="1"):
        return self._pedido("POST", f"/locacoes/{loc or self.loc}/renovar", {"periodo": periodo, "vezes": vezes})

    def test_periodo_e_quantidade_invalidos(self):
        self.recusa(self._renovar(periodo="século"), "Escolha o período da renovação.")
        self.recusa(self._renovar(vezes="0"), "Informe de 1 a 60 períodos.")
        self.recusa(self._renovar(vezes="61"), "Informe de 1 a 60 períodos.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", self.loc), 0)

    def test_contrato_que_nao_existe_ou_migrado(self):
        self.recusa(self._renovar(loc=99999999), "Contrato não encontrado. Volte à lista e abra de novo.")
        migrado = self._sql("INSERT INTO locacoes (numero_original, origem) VALUES ('M-3', 'migrado') RETURNING id")[0][0]
        self.recusa(self._renovar(loc=migrado), "Contrato não encontrado. Volte à lista e abra de novo.")

    def test_contrato_encerrado_nao_renova_nem_desfaz(self):
        self.ok(self._renovar())
        ren = self._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=?", self.loc)
        self.ok(self.novo(tipo="devolucao_total", mov=[(self.item, 5)]))
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", self.loc), "encerrado")
        self.recusa(self._renovar(), "já encerrado")
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/renovacoes/{ren}/desfazer"), "já encerrado")

    def test_desfazer_so_a_mais_recente_e_so_com_o_termino_igual(self):
        self.ok(self._renovar())
        primeira = self._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id LIMIT 1", self.loc)
        self.ok(self._renovar(periodo="diaria", vezes="2"))
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/renovacoes/{primeira}/desfazer"), "Só a renovação mais recente pode ser desfeita.")
        ultima = self._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", self.loc)
        self._sql("UPDATE locacoes SET data_devolucao_prevista='2030-01-01 08:00' WHERE id=?", self.loc)       # alguém editou o término depois
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/renovacoes/{ultima}/desfazer"), "O término do contrato foi alterado")
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/renovacoes/99999999/desfazer"), "Só a renovação mais recente pode ser desfeita.")

    def test_contrato_sem_termino_previsto(self):
        self._sql("UPDATE locacoes SET data_devolucao_prevista=NULL, data_hora_inicio=NULL WHERE id=?", self.loc)
        self.recusa(self._renovar(), "não tem término previsto")


class TestStatusEDadosDeContratoMigrado(_Base):
    def test_numero_original_de_contrato_que_nao_existe_ou_do_sistema_ou_em_branco(self):
        self.recusa(self._pedido("POST", "/locacoes/99999999/numero_original", {"numero_original": "X"}), "Contrato não encontrado. Volte à lista e abra de novo.")
        self.recusa(self._pedido("POST", f"/locacoes/{self.loc}/numero_original", {"numero_original": "X"}), "só pode ser editado em contratos migrados")
        migrado = self._sql("INSERT INTO locacoes (numero_original, origem) VALUES ('M-4', 'migrado') RETURNING id")[0][0]
        self.recusa(self._pedido("POST", f"/locacoes/{migrado}/numero_original", {"numero_original": "   "}), "Informe o número ou a identificação do contrato.")

    def test_status_de_contrato_migrado_muda_tambem_a_situacao_do_contrato(self):
        migrado = self._sql("INSERT INTO locacoes (numero_original, origem, status_operacional) VALUES ('M-5', 'migrado', 'encerrado') RETURNING id")[0][0]
        r = self._pedido("POST", f"/locacoes/{migrado}/status", {"status_financeiro": "pago", "status_operacional": "aberto"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._sql("SELECT status_operacional, status_financeiro FROM locacoes WHERE id=?", migrado)[0], ("aberto", "pago"))

    def test_status_de_contrato_que_nao_existe(self):
        self.recusa(self._pedido("POST", "/locacoes/99999999/status", {"status_financeiro": "pago", "status_operacional": "aberto"}), "Contrato não encontrado. Volte à lista e abra de novo.")


if __name__ == "__main__":
    unittest.main()
