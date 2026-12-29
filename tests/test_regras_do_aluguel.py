"""As regras do aluguel valem em todos os caminhos que põem equipamento nas mãos do cliente, não só no contrato novo (auditoria de 28/12/2026):

- cliente com restrição ("não alugar novamente"): levar MAIS equipamento (remessa ou edição do contrato) pede a mesma autorização com motivo; o cadastro restrito é avisado no
  CPF/CNPJ repetido mesmo inativo; e o contrato não recebido que passa para outro cliente leva a restrição junto;
- equipamento parado por manutenção ou unidade que está com outro cliente: a edição do contrato e a remessa de um item que já existe recusam, como o contrato novo;
- apagar ou diminuir uma devolução (ou troca) põe a peça de volta com o cliente: confere antes se ela já não foi para outro, o estoque e a manutenção.

Rodar com:
    python -m unittest tests.test_regras_do_aluguel
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

AUTORIZA = {"excecao_restricao": "1", "excecao_motivo": "pagou a dívida antiga hoje"}
CONFIRMA = {"confirmar_estoque": "1", "motivo_estoque": "devolução lançada no contrato errado"}
AGORA = "2026-09-11T08:00"


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento()

    def recusa(self, r, trecho):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)

    def passa(self, r):
        self.assertEqual((r.status, r.tipo in ("success", "warning")), (303, True), r.msg)
        return r

    def _contrato(self, qtd=1, eq=None, cliente=None, unidade=""):
        numero = f"C-{self._n()}"
        r, loc = self._gerar(cliente or self.cli, [(eq or self.eq, qtd, "diaria")], numero=numero, numero_controle=[unidade])
        self.passa(r)
        return loc, numero, self._itens(loc)[0]

    def _unidade(self, eq=None):
        patrimonio = f"U-{self._n()}"
        self.passa(self._pedido("POST", f"/equipamentos/{eq or self.eq}/unidades/novo", {"patrimonio": patrimonio, "observacoes": ""}))
        return patrimonio

    def _parar(self, eq=None, unidade=None):
        dados = {"equipamento_id": eq or self.eq, "tipo": "corretiva", "problema": "quebrou", "quantidade": "1"}
        if unidade:
            dados["unidade_id"] = self._um("SELECT id FROM equipamento_unidades WHERE patrimonio=?", unidade)
        self.passa(self._pedido("POST", "/manutencao/os/nova", dados))

    def _lancar(self, loc, tipo, mov, **extra):
        numero = f"R-{self._n()}"
        r = self._relatorio(loc, tipo, numero, AGORA, mov, **extra)
        achado = self._sql("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        return r, (achado[0][0] if achado else None), numero

    def _devolver(self, loc, item, qtd=1):
        r, rid, numero = self._lancar(loc, "devolucao_parcial", [(item, qtd)])
        self.passa(r)
        return rid, numero

    def _excluir(self, loc, rid, **extra):
        return self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/excluir", {"confirmar_exclusao": "1", **extra})

    def _existe(self, rid):
        return bool(self._sql("SELECT 1 FROM relatorios_devolucao WHERE id=?", rid))


class TestClienteRestrito(_Base):
    def setUp(self):
        super().setUp()
        self.loc, self.numero, self.item = self._contrato(2)
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='não pagou', ativo=0 WHERE id=?", self.cli)

    def _excecao(self):
        return self._sql("SELECT excecao_restricao_por, excecao_restricao_motivo FROM locacoes WHERE id=?", self.loc)[0]

    def _editar(self, qtd, **extra):
        return self._editar_contrato(self.loc, self.cli, self.numero, [(self.item, self.eq, qtd, "diaria")], **extra)

    def test_a_remessa_pede_autorizacao_e_guarda_quem_autorizou(self):
        mov = [(self.item, 1, "diaria")]
        r, rid, _ = self._lancar(self.loc, "remessa", mov)
        self.recusa(r, "não alugar novamente")
        self.assertIsNone(rid)
        with self.assertLogs("locacao", level="WARNING") as registro:
            self.passa(self._lancar(self.loc, "remessa", mov, **AUTORIZA)[0])
        self.assertEqual(self._excecao(), ("admin", AUTORIZA["excecao_motivo"]))
        self.assertIn("Exceção de restrição autorizada por admin", "\n".join(registro.output))

    def test_equipamento_novo_na_remessa_tambem_pede(self):
        novo = {"novo_equipamento_id": [self._equipamento()], "nova_quantidade": [1], "novo_periodo": ["diaria"], "novo_numero_controle": [""]}
        self.recusa(self._lancar(self.loc, "remessa", [], **novo)[0], "não alugar novamente")
        self.passa(self._lancar(self.loc, "remessa", [], **novo, **AUTORIZA)[0])

    def test_corrigir_a_remessa_so_pede_quando_aumenta(self):
        _, rid, numero = self._lancar(self.loc, "remessa", [(self.item, 2, "diaria")], **AUTORIZA)
        editar = lambda q, **extra: self._editar_relatorio(self.loc, rid, "remessa", numero, AGORA, [(self.item, q, "diaria")], **extra)
        self.passa(editar(2))
        self.passa(editar(1))
        self.recusa(editar(2), "não alugar novamente")
        self.passa(editar(2, **AUTORIZA))

    def test_a_segunda_autorizacao_nao_apaga_a_primeira(self):
        for motivo in ("primeiro motivo", "segundo motivo"):
            self.passa(self._lancar(self.loc, "remessa", [(self.item, 1, "diaria")], excecao_restricao="1", excecao_motivo=motivo)[0])
        self.assertRegex(self._excecao()[1], r"^primeiro motivo.*admin: segundo motivo$")

    def test_devolucao_nao_pede(self):
        self._devolver(self.loc, self.item)

    def test_aumentar_o_contrato_pede_e_o_resto_nao(self):
        self.passa(self._editar(2))
        self.recusa(self._editar(3), "não alugar novamente")
        self.passa(self._editar(3, **AUTORIZA))
        self.assertEqual(self._excecao(), ("admin", AUTORIZA["excecao_motivo"]))
        self.passa(self._editar(1))

    def test_as_telas_mostram_a_autorizacao_so_para_quem_tem_restricao(self):
        livre = self._contrato(cliente=self._cliente())[0]
        for tela in ("/calculadora?locacao_id={}", "/locacoes/{}/relatorio/novo?tipo=remessa"):
            self.assertIn('name="excecao_restricao"', self._pedido("GET", tela.format(self.loc)).corpo, tela)
            self.assertNotIn('name="excecao_restricao"', self._pedido("GET", tela.format(livre)).corpo, tela)

    def test_o_contrato_nao_recebido_leva_a_restricao_para_o_cliente_novo(self):
        novo = self._cliente()
        self._sql("UPDATE locacoes SET status_financeiro='nao_recebido' WHERE id=?", self.loc)
        r = self.passa(self._editar_contrato(self.loc, novo, self.numero, [(self.item, self.eq, 2, "diaria")]))
        self.assertEqual(self._sql("SELECT restricao, ativo FROM clientes WHERE id=?", novo), [(1, 0)])
        self.assertIn("ficou com restrição", r.msg)

    def test_o_contrato_em_dia_nao_restringe_o_cliente_novo(self):
        novo = self._cliente()
        self.passa(self._editar_contrato(self.loc, novo, self.numero, [(self.item, self.eq, 2, "diaria")]))
        self.assertEqual(self._sql("SELECT restricao, ativo FROM clientes WHERE id=?", novo), [(0, 1)])


class TestDocumentoDeClienteRestrito(_Base):
    def _consulta(self, documento):
        return json.loads(self._pedido("GET", f"/clientes/documento-repetido.json?cpf_cnpj={documento}").corpo)

    def test_o_restrito_inativo_e_avisado_e_o_inativo_comum_continua_sem_aviso(self):
        self._sql("UPDATE clientes SET cpf_cnpj='529.982.247-25', ativo=0 WHERE id=?", self.cli)
        self.assertEqual(self._consulta("52998224725"), {"repetido": False})
        self._sql("UPDATE clientes SET restricao=1 WHERE id=?", self.cli)
        achado = self._consulta("52998224725")
        self.assertEqual((achado["repetido"], achado["id"], achado["restrito"]), (True, self.cli, True))
        r = self._pedido("POST", "/clientes/novo", {"tipo_pessoa": "PF", "nome": "Outro nome", "cpf_cnpj": "529.982.247-25", "endereco": "Rua A, 1"})
        self.assertEqual(r.tipo, "warning", r.msg)
        self.assertIn("com restrição (não alugar novamente) com o mesmo CPF/CNPJ", r.msg)

    def test_o_cadastro_que_saiu_numa_uniao_nao_conta(self):
        self._sql("UPDATE clientes SET cpf_cnpj='111.444.777-35', ativo=0, restricao=1 WHERE id=?", self.cli)
        self._sql("INSERT INTO uniao_clientes (mantido_id, removido_id, usuario, antes_json) VALUES (?, ?, 'admin', '{}')", self._cliente(), self.cli)
        self.assertEqual(self._consulta("11144477735"), {"repetido": False})


class TestManutencaoEUnidade(_Base):
    def test_aumentar_no_contrato_o_equipamento_parado_e_recusado(self):
        loc, numero, item = self._contrato(1)
        self._parar()
        editar = lambda q: self._editar_contrato(loc, self.cli, numero, [(item, self.eq, q, "diaria")])
        self.passa(editar(1))                                    # o que já era do contrato continua editável
        self.recusa(editar(2), "está em manutenção")

    def test_remessa_do_item_que_ja_existe_com_o_equipamento_parado_e_recusada(self):
        loc, _, item = self._contrato(1)
        _, rid, numero = self._lancar(loc, "remessa", [(item, 1, "diaria")])
        self._parar()
        self.recusa(self._lancar(loc, "remessa", [(item, 1, "diaria")])[0], "está em manutenção")
        editar = lambda q: self._editar_relatorio(loc, rid, "remessa", numero, AGORA, [(item, q, "diaria")])
        self.passa(editar(1))                                    # corrigir a remessa sem aumentar não é barrado
        self.recusa(editar(2), "está em manutenção")

    def test_trocar_o_numero_do_item_com_relatorio_por_unidade_parada_e_recusado(self):
        u1, u2, u3 = (self._unidade() for _ in range(3))
        loc, numero, item = self._contrato(unidade=u1)
        self._lancar(loc, "assistencia_tecnica", [(item, 1)])     # com movimentação, só o número de controle pode mudar
        self._parar(unidade=u2)
        editar = lambda u: self._editar_contrato(loc, self.cli, numero, [(item, self.eq, 1, "diaria")], numero_controle=[u])
        self.recusa(editar(u2), "está em manutenção")
        self.passa(editar(u3))
        self._devolver(loc, item)
        self.passa(editar(u2))                                   # já devolvido: é só a correção do registro

    def test_remessa_na_linha_antiga_de_unidade_que_esta_com_outro_cliente_e_recusada(self):
        base = self._equipamento()
        u1, _u2 = self._unidade(), self._unidade()
        loc, _, _ = self._contrato(eq=base)
        _, rid, _ = self._lancar(loc, "remessa", [], novo_equipamento_id=[self.eq], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[u1])
        linha = self._itens(loc)[-1]
        self.passa(self._excluir(loc, rid))                      # a linha fica no contrato com zero, e a unidade fica livre
        outro, _, item_do_outro = self._contrato(cliente=self._cliente(), unidade=u1)
        self.recusa(self._lancar(loc, "remessa", [(linha, 1, "diaria")])[0], f'A unidade "{u1}" já está com o cliente')
        self._devolver(outro, item_do_outro)
        self.passa(self._lancar(loc, "remessa", [(linha, 1, "diaria")])[0])


class TestDesfazerADevolucao(_Base):
    def test_unidade_que_ja_foi_para_outro_cliente_nao_volta_nem_com_confirmacao(self):
        u = self._unidade()
        loc, _, item = self._contrato(unidade=u)
        rid, numero = self._devolver(loc, item)
        self._contrato(cliente=self._cliente(), unidade=u)
        for extra in ({}, CONFIRMA):
            self.recusa(self._excluir(loc, rid, **extra), f'A unidade "{u}" já está com o cliente')
        self.assertTrue(self._existe(rid))
        self.recusa(self._editar_relatorio(loc, rid, "assistencia_tecnica", numero, AGORA, [(item, 1)]), f'A unidade "{u}" já está com o cliente')

    def test_unidade_que_voltou_ao_mesmo_contrato_em_outra_linha_nao_fica_em_dobro(self):
        u = self._unidade()
        loc, _, item = self._contrato(unidade=u)
        rid, _ = self._devolver(loc, item)
        self.passa(self._lancar(loc, "remessa", [], novo_equipamento_id=[self.eq], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[u])[0])
        self.recusa(self._excluir(loc, rid), "outra linha deste contrato")

    def test_pecas_que_ja_sairam_pedem_a_mesma_confirmacao_do_estoque(self):
        self._sql("UPDATE equipamentos SET quantidade_total=5 WHERE id=?", self.eq)
        loc, _, item = self._contrato(5)
        rid, numero = self._devolver(loc, item, 3)
        self._contrato(2, cliente=self._cliente())
        editar = lambda q, **extra: self._editar_relatorio(loc, rid, "devolucao_parcial", numero, AGORA, [(item, q)], **extra)
        self.passa(editar(2))                                    # 1 peça livre: cabe
        self.recusa(editar(1), "Passa do estoque")
        r = self._excluir(loc, rid)
        self.recusa(r, "Passa do estoque")
        self.assertIn("estoque=1", r.local)
        self.assertIn('name="motivo_estoque"', self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}?estoque=1").corpo)
        with self.assertLogs("locacao", level="WARNING") as registro:
            self.passa(self._excluir(loc, rid, **CONFIRMA))
        self.assertFalse(self._existe(rid))
        self.assertRegex("\n".join(registro.output), r"\[ATIVIDADE\] Exclusão do relatório .* passou do estoque com exceção confirmada por admin")

    def test_equipamento_parado_pede_confirmacao_e_com_ela_a_correcao_passa(self):
        u = self._unidade()
        loc, _, item = self._contrato(unidade=u)
        rid, _ = self._devolver(loc, item)
        self._parar(unidade=u)
        self.recusa(self._excluir(loc, rid), "está em manutenção")
        self.recusa(self._excluir(loc, rid, confirmar_estoque="1", motivo_estoque="ok"), "está em manutenção")
        self.passa(self._excluir(loc, rid, **CONFIRMA))

    def test_excluir_a_troca_confere_o_equipamento_que_tinha_saido(self):
        self._sql("UPDATE equipamentos SET quantidade_total=1 WHERE id=?", self.eq)
        loc, _, item = self._contrato(1)
        r, rid, _ = self._lancar(loc, "troca_total", [(item, 1, "", self._equipamento())])
        self.passa(r)
        _, _, _ = self._contrato(1, cliente=self._cliente())
        self.recusa(self._excluir(loc, rid), "Passa do estoque")

    def test_troca_pelo_mesmo_equipamento_e_devolucao_livre_continuam_sem_pergunta(self):
        self._sql("UPDATE equipamentos SET quantidade_total=1 WHERE id=?", self.eq)
        loc, _, item = self._contrato(1)
        r, rid, _ = self._lancar(loc, "troca_total", [(item, 1)])
        self.passa(r)
        self.passa(self._excluir(loc, rid))
        rid, _ = self._devolver(loc, item)
        self.passa(self._excluir(loc, rid))


if __name__ == "__main__":
    unittest.main()
