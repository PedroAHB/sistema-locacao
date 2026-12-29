"""Testes: toda exclusão deixa uma linha na Atividade, com quem fez e o que saiu junto (pedido do dono, 29/12/2026).

Antes ficavam sem registro: conta a receber sem recebimento, contrato sem pagamento (ou com o pagamento todo devolvido ao cliente), relatório sem pagamento, renovação desfeita,
ordem de serviço e custo dela, plano de manutenção, unidade de equipamento e telefone de cliente. Uma exclusão recusada não escreve nada.

Rodar com:
    python -m unittest tests.test_exclusoes_na_atividade
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM  # noqa: E402
from tests.ajuda_dados_completos import apontar_backups_para, montar_dados  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402


class TestExclusoesNaAtividade(BaseComServidor):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        apontar_backups_para(self, Path(pasta.name))

    def _excluir(self, caminho, **dados):
        """Exclui pela tela e devolve o texto da única linha da Atividade, conferindo que ela diz quem fez."""
        with self.assertLogs("locacao", level="WARNING") as registro:
            r = self._pedido("POST", caminho, dados)
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        (linha,) = [m.getMessage() for m in registro.records if m.getMessage().startswith("[ATIVIDADE] ")]
        self.assertEqual(_PADRAO_USUARIO_NA_MENSAGEM.search(linha).group(1), "admin", linha)
        return linha.removeprefix("[ATIVIDADE] ")

    def test_cada_exclusao_diz_quem_fez_e_o_que_saiu(self):
        ids = montar_dados(self)
        cliente = self._um("SELECT nome FROM clientes WHERE id=?", ids["cli"])
        equip = self._um("SELECT nome FROM equipamentos WHERE id=?", ids["equip"])
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", ids["unid"])
        contrato = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", ids["loc"])
        relatorio = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", ids["rel"])
        os_numero = self._um("SELECT numero FROM manutencao_os WHERE id=?", ids["os"])
        renovacao = self._sql("SELECT data_anterior, data_nova FROM locacao_renovacoes WHERE id=?", ids["ren"])[0]

        self.assertEqual(self._excluir(f"/clientes/{ids['cli']}/telefone/{ids['tel']}/excluir"),
                         f"Telefone excluído por admin: final 1234, do cliente {cliente} (id {ids['cli']}).")
        self.assertEqual(self._excluir(f"/financeiro/receber/{ids['cr_avulsa']}/excluir"),
                         f"Conta a receber {ids['cr_avulsa']} excluída por admin: era de R$ 50,00, do cliente {cliente} (avulsa).")

        linha = self._excluir(f"/locacoes/{ids['loc']}/renovacoes/{ids['ren']}/desfazer")
        self.assertTrue(linha.startswith(f"Renovação do contrato {ids['loc']} desfeita por admin: número {contrato}, cobrança de R$ "), linha)
        dia = "/".join(reversed(renovacao[1][:10].split("-")))
        self.assertIn(f"o término voltou de {dia}", linha)

        self.assertEqual(self._excluir(f"/locacoes/{ids['loc']}/relatorio/{ids['rel']}/excluir"),
                         f"Relatório {relatorio} do contrato {contrato} excluído por admin: Devolução parcial de 05/09/2026 10:00, sem pagamento registrado.")

        linha = self._excluir(f"/locacoes/{ids['loc']}/excluir")
        self.assertTrue(linha.startswith(f"Contrato {ids['loc']} excluído por admin: número {contrato}, cliente {cliente}, valor de R$ "), linha)
        self.assertTrue(linha.endswith("10 equipamentos ainda com o cliente."), linha)

        self.assertEqual(self._excluir(f"/manutencao/planos/{ids['plano']}/excluir"), f"Plano de manutenção excluído por admin: Troca de óleo ({equip}, unidade {patrimonio}).")
        self.assertEqual(self._excluir(f"/manutencao/os/{ids['os']}/custos/{ids['custo']}/excluir"), f"Custo de R$ 20,00 da ordem de serviço {os_numero} excluído por admin: vela.")
        r = self._pedido("POST", f"/manutencao/os/{ids['os']}/custos",
                         {"categoria": "pecas", "valor": "80", "descricao": "pistão", "gerar_conta": "1", "fornecedor_id": ids["forn"], "vencimento": "2026-12-30"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._excluir(f"/manutencao/os/{ids['os']}/excluir"),
                         f"Ordem de serviço {os_numero} excluída por admin: {equip}, junto com 1 custo (R$ 80,00) e 1 conta a pagar (R$ 80,00).")
        self.assertEqual(self._excluir(f"/equipamentos/{ids['equip']}/unidades/{ids['unid']}/excluir"),
                         f"Unidade excluída por admin: patrimônio {patrimonio} do equipamento {equip}, junto com 1 leitura de horímetro e 0 planos de manutenção.")

    def test_conta_cancelada_tambem_fica_registrada(self):
        ids = montar_dados(self)
        cliente = self._um("SELECT nome FROM clientes WHERE id=?", ids["cli"])
        fornecedor = self._um("SELECT f.razao_social FROM contas_pagar cp JOIN fornecedores f ON f.id=cp.fornecedor_id WHERE cp.id=?", ids["cp"])
        self.assertEqual(self._parcela(ids["loc"], 5).tipo, "success")
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND descricao='parcela'", ids["loc"])
        self.assertEqual(self._excluir(f"/financeiro/receber/{parcela}/cancelar"), f"Conta a receber {parcela} cancelada por admin: era de R$ 5,00, de {cliente} (parcela).")
        self.assertEqual(self._excluir(f"/financeiro/receber/{ids['cr_avulsa']}/cancelar"),
                         f"Conta a receber {ids['cr_avulsa']} cancelada por admin: era de R$ 50,00, de {cliente} (avulsa).")
        self.assertEqual(self._excluir(f"/financeiro/pagar/{ids['cp']}/cancelar"), f"Conta a pagar {ids['cp']} cancelada por admin: era de R$ 70,00, de {fornecedor} (peça).")

    def test_custo_com_conta_a_pagar_diz_que_a_conta_saiu(self):
        ids = montar_dados(self)
        self._pedido("POST", f"/manutencao/os/{ids['os']}/custos",
                     {"categoria": "pecas", "valor": "80", "descricao": "pistão", "gerar_conta": "1", "fornecedor_id": ids["forn"], "vencimento": "2026-12-30"})
        custo = self._um("SELECT id FROM manutencao_custos WHERE os_id=? AND conta_pagar_id IS NOT NULL", ids["os"])
        self.assertTrue(self._excluir(f"/manutencao/os/{ids['os']}/custos/{custo}/excluir").endswith("excluído por admin: pistão, junto com 1 conta a pagar (R$ 80,00)."))

    def test_contrato_com_o_pagamento_todo_devolvido_ao_cliente_tambem_fica_registrado(self):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 2, "diaria")])
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        self._relatorio(loc, "devolucao_total", f"D-{self._n()}", "2026-09-05T10:00", [(item, 2)], valor_pago="30", confirmar_valor_pago="1")
        self._sql("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, locacao_id) VALUES ('saida', 30, '2026-09-06', 'Locação', 'devolvido', ?)", loc)
        linha = self._excluir(f"/locacoes/{loc}/excluir", confirmar_exclusao="1")
        self.assertIn("excluído por admin com R$ 30,00 de pagamento já registrado e R$ 30,00 devolvidos ao cliente (confirmado explicitamente): número ", linha)
        self.assertNotIn("ainda com o cliente", linha)

    def test_exclusao_recusada_nao_escreve_nada(self):
        ids = montar_dados(self)
        self._relatorio(ids["loc"], "devolucao_parcial", f"P-{self._n()}", "2026-09-06T10:00", [(ids["item"], 1)], valor_pago="1", confirmar_valor_pago="1")
        with self.assertNoLogs("locacao", level="WARNING"):
            for caminho in (f"/equipamentos/{ids['equip']}/unidades/{ids['unid']}/excluir", f"/locacoes/{ids['loc']}/excluir", f"/financeiro/receber/{ids['cr']}/excluir",
                            "/financeiro/receber/999999/cancelar", "/financeiro/pagar/999999/cancelar",
                            "/manutencao/os/999999/excluir", f"/manutencao/os/{ids['os']}/custos/999999/excluir", "/manutencao/planos/999999/excluir",
                            f"/locacoes/{ids['loc']}/renovacoes/999999/desfazer", f"/clientes/{ids['cli']}/telefone/999999/excluir"):
                self.assertEqual(self._pedido("POST", caminho, {}).tipo, "danger", caminho)


if __name__ == "__main__":
    unittest.main()
