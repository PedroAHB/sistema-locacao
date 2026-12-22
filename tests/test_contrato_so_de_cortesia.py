"""Testes do contrato de CORTESIA e do que a ficha mostra (decisões do dono em 12/10/2026, depois do ensaio de 60 dias).

- Contrato só de equipamento em cortesia (sem frete, acréscimo nem acessório) fica com valor R$ 0,00 e a conta a receber de R$ 0,00 já NASCE QUITADA: o contrato aparece como
  Pago, e a conta não fica "Em aberto" (nem "Vencida") no Financeiro sem como pagar. Vale também para o contrato marcado como Não devolvido.
- Se o contrato ganha um item cobrado, frete ou acessório, a conta passa a valer e é cobrada normalmente. Contrato de item COBRADO com valor 0 continua pendente.
- Na ficha do contrato, a devolução que vale R$ 0,00 mostra o zero — "R$ 0,00 — cortesia" quando só voltou peça de equipamento em cortesia — no lugar do "—" (que fica para
  remessa, troca e assistência, que não têm valor).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_contrato_so_de_cortesia
"""
import json
import re
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import contrato_so_de_cortesia, item_em_cortesia, sincronizar_conta_receber_contrato
from tests.ajuda_servidor import BaseComServidor

VENCIDO = {"inicio": "2026-01-05T08:00", "termino": "2026-01-20T08:00"}          # prazo bem no passado: sem isso a conta ainda não venceu
FOTO_CORTESIA = json.dumps({"tipo_precificacao": "pacote_periodo", "preco_diaria": 0, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": 0})
FOTO_COBRADA = json.dumps({"tipo_precificacao": "pacote_periodo", "preco_diaria": 5, "preco_semana": 19, "preco_quinzena": 28, "preco_mes": 60})


class TestRegraDaCortesia(unittest.TestCase):
    """As regras soltas, sem servidor: em memória, a partir de app/schema.sql."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            self.conn.executescript(f.read())
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, valor_original, valor_total, data_devolucao_prevista) "
            "VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', 0, 0, '2026-01-20 08:00')", (cliente,)).lastrowid

    def _item(self, foto):
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, precos_json) VALUES (?, 'item', 1, ?)", (self.loc, foto))

    def test_item_em_cortesia(self):
        self.assertTrue(item_em_cortesia(FOTO_CORTESIA))
        self.assertTrue(item_em_cortesia(json.dumps({"preco_diaria": 0.0, "preco_semana": 0.0, "preco_quinzena": 0.0, "preco_mes": 0.0})))
        self.assertFalse(item_em_cortesia(FOTO_COBRADA))
        self.assertFalse(item_em_cortesia(json.dumps({"preco_diaria": 0, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": 10})))     # um preço só: não é cortesia
        self.assertFalse(item_em_cortesia(json.dumps({"preco_diaria": 0, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": None})))   # sem preço cadastrado não é cortesia
        for sem_foto in (None, "", "isto nao e json", "[0, 0, 0, 0]", "null"):
            self.assertFalse(item_em_cortesia(sem_foto), repr(sem_foto))

    def test_so_de_cortesia_exige_todos_os_itens_em_cortesia(self):
        self.assertFalse(contrato_so_de_cortesia(self.conn, self.loc))                  # sem item nenhum
        self._item(FOTO_CORTESIA)
        self.assertTrue(contrato_so_de_cortesia(self.conn, self.loc))
        self._item(FOTO_COBRADA)
        self.assertFalse(contrato_so_de_cortesia(self.conn, self.loc))                  # um item cobrado tira o contrato da cortesia

    def test_item_sem_foto_dos_precos_nao_e_cortesia(self):
        self._item(FOTO_CORTESIA)
        self._item(None)
        self.assertFalse(contrato_so_de_cortesia(self.conn, self.loc))

    def test_frete_acrescimo_e_acessorio_tiram_o_contrato_da_cortesia(self):
        self._item(FOTO_CORTESIA)
        for coluna in ("frete", "acrescimo", "acessorios"):
            self.conn.execute(f"UPDATE locacoes SET {coluna}=10 WHERE id=?", (self.loc,))
            self.assertFalse(contrato_so_de_cortesia(self.conn, self.loc), coluna)
            self.conn.execute(f"UPDATE locacoes SET {coluna}=0 WHERE id=?", (self.loc,))
        self.assertTrue(contrato_so_de_cortesia(self.conn, self.loc))

    def _conta_e_situacao(self):
        sincronizar_conta_receber_contrato(self.conn, self.loc)
        conta = self.conn.execute("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=? AND automatica=1", (self.loc,)).fetchone()
        return self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], tuple(conta)

    def test_conta_de_zero_de_contrato_de_cortesia_nasce_paga(self):
        self._item(FOTO_CORTESIA)
        self.assertEqual(self._conta_e_situacao(), ("pago", (0.0, 0.0, "pago")))

    def test_contrato_com_valor_e_item_de_cortesia_nao_vira_pago_so_por_causa_dela(self):
        # contrato "Não recebido" com valor: a conta continua aberta, mesmo que os itens sejam todos de cortesia (aqui o valor foi mexido à mão)
        self._item(FOTO_CORTESIA)
        self.conn.execute("UPDATE locacoes SET valor_original=100, valor_total=100, status_financeiro='nao_recebido' WHERE id=?", (self.loc,))
        self.assertEqual(self._conta_e_situacao(), ("nao_recebido", (100.0, 0.0, "aberto")))

    def test_item_cobrado_com_valor_zero_continua_pendente(self):
        self._item(FOTO_COBRADA)
        self.assertEqual(self._conta_e_situacao(), ("pendente", (0.0, 0.0, "aberto")))


class TestContaDoContratoDeCortesia(BaseComServidor):
    def _cortesia(self, nome="Cortesia"):
        r = self._pedido("POST", "/equipamentos/novo", {"nome": f"{nome} {self._n()}", "categoria": "Cavaletes", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo",
                                                          "unidade": "peça", "preco_diaria": "0", "preco_semana": "0", "preco_quinzena": "0", "preco_mes": "0",
                                                          "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""})
        self.assertEqual((r.tipo, r.msg), ("success", "Equipamento cadastrado."))
        return self._um("SELECT id FROM equipamentos ORDER BY id DESC LIMIT 1")

    def _contrato_de_cortesia(self, quantidade=2, **extra):
        cliente, eq = self._cliente(), self._cortesia()
        r, loc = self._gerar(cliente, [(eq, quantidade, "diaria")], **extra)
        self.assertTrue(loc, r.msg)
        return loc, cliente, eq

    def _conta(self, loc):
        return self._sql("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)[0]

    def _situacao_do_contrato(self, loc):
        return self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc)

    # ------------------------------------------------------------------------------------------------ a conta de R$ 0,00 já nasce quitada
    def test_contrato_so_de_cortesia_nasce_pago_e_com_a_conta_quitada(self):
        loc, _, _ = self._contrato_de_cortesia()
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 0.0)
        self.assertEqual(self._situacao_do_contrato(loc), "pago")
        self.assertEqual(tuple(self._conta(loc)), (0.0, 0.0, "pago"))

    def test_o_financeiro_nao_mostra_a_conta_de_zero_como_aberta_nem_vencida(self):
        loc, _, _ = self._contrato_de_cortesia(**VENCIDO)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        self.assertEqual(self._conta(loc)[2], "pago")
        corpo = self._pedido("GET", "/financeiro").corpo
        linha = corpo.split(f'<a class="plaqueta" href="/locacoes/{loc}">{numero}</a>')[1].split("</tr>")[0]
        self.assertNotIn("Vencido", linha)
        self.assertNotIn("Pendente", linha)                                   # (a conta de zero não fica pendente; o Financeiro chama a conta aberta de "Pendente")
        self.assertIn("Pago", linha)
        # e a lista de contratos mostra o pagamento como Pago
        lista = self._pedido("GET", f"/locacoes?busca={numero}").corpo
        linha_do_contrato = next(l for l in re.findall(r"<tr[ >].*?</tr>", lista, re.S) if f'/locacoes/{loc}"' in l)
        self.assertIn("Pago", linha_do_contrato)
        self.assertNotIn("Pendente", linha_do_contrato.replace("Pendente de devolução", ""))

    def test_a_devolucao_e_o_fechamento_do_contrato_nao_mudam_isso(self):
        loc, _, _ = self._contrato_de_cortesia()
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", f"D-{self._n()}", "2026-09-02T10:00", [(item, 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual((self._situacao_do_contrato(loc), self._conta(loc)[2]), ("pago", "pago"))
        r = self._relatorio(loc, "devolucao_total", f"D-{self._n()}", "2026-09-03T10:00", [(item, 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")
        self.assertEqual((self._situacao_do_contrato(loc), tuple(self._conta(loc))), ("pago", (0.0, 0.0, "pago")))

    def test_contrato_so_de_cortesia_marcado_como_nao_devolvido_tambem_nao_deixa_conta_aberta(self):
        loc, _, _ = self._contrato_de_cortesia(**VENCIDO)
        r = self._pedido("POST", f"/locacoes/{loc}/nao-devolvido")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._situacao_do_contrato(loc), "nao_recebido")                # o contrato segue "Não recebido"
        self.assertEqual(tuple(self._conta(loc)), (0.0, 0.0, "pago"))                    # mas não há o que receber: a conta de R$ 0,00 não fica aberta

    # ------------------------------------------------------------------------------------------------ o que continua sendo cobrado
    def test_com_frete_o_contrato_de_cortesia_cobra_o_frete(self):
        loc, _, _ = self._contrato_de_cortesia(frete="50")
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 50.0)
        self.assertEqual((self._situacao_do_contrato(loc), tuple(self._conta(loc))), ("pendente", (50.0, 0.0, "aberto")))

    def test_ganhar_um_item_cobrado_faz_a_conta_voltar_a_valer(self):
        loc, cliente, cortesia = self._contrato_de_cortesia()
        self.assertEqual(self._conta(loc)[2], "pago")
        pago = self._equipamento(nome=f"Pago {self._n()}")                              # 1 diária de R$ 5,00
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, cliente, numero, [(self._itens(loc)[0], cortesia, 2, "diaria"), ("", pago, 1, "diaria")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 5.0)
        self.assertEqual((self._situacao_do_contrato(loc), tuple(self._conta(loc))), ("pendente", (5.0, 0.0, "aberto")))

    def test_contrato_de_item_cobrado_com_valor_zero_continua_pendente(self):
        cliente, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cliente, [(eq, 1, "diaria")])
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._situacao_do_contrato(loc), "pendente")                   # a regra do zero é só de cortesia: item cobrado sem valor calculado não vira Pago

    # ------------------------------------------------------------------------------------------------ a ficha do contrato
    def _linha_do_relatorio(self, loc, numero):
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        return corpo.split(f"— {numero}</a>")[1].split("</tr>")[0], corpo

    def test_a_ficha_escreve_r0_cortesia_na_devolucao_so_de_cortesia(self):
        cliente, cortesia, pago = self._cliente(), self._cortesia(), self._equipamento()
        r, loc = self._gerar(cliente, [(cortesia, 3, "diaria"), (pago, 1, "diaria")])
        self.assertTrue(loc, r.msg)
        item_cortesia, item_pago = self._itens(loc)
        r = self._relatorio(loc, "devolucao_parcial", "D-CORT", "2026-09-02T10:00", [(item_cortesia, 3)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        linha, corpo = self._linha_do_relatorio(loc, "D-CORT")
        self.assertIn("R$ 0,00", linha)
        self.assertIn("cortesia", linha)
        self.assertNotIn("—", linha.replace("— cortesia", ""))                           # nenhum traço solto no lugar do valor
        # o Histórico do contrato diz a mesma coisa
        self.assertRegex(corpo, r"Valor: <span class=\"mono\">R\$ 0,00</span>\s*<span class=\"faint\">— cortesia \(equipamento sem cobrança\)</span>")
        # a devolução do equipamento cobrado mostra o valor, sem "cortesia"
        r = self._relatorio(loc, "devolucao_total", "D-PAGO", "2026-09-03T10:00", [(item_pago, 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        linha, _ = self._linha_do_relatorio(loc, "D-PAGO")
        self.assertRegex(linha, r"R\$ \d")
        self.assertNotIn("cortesia", linha)

    def test_devolucao_de_item_cobrado_que_vale_zero_mostra_so_o_zero(self):
        cliente, pago = self._cliente(), self._equipamento()
        r, loc = self._gerar(cliente, [(pago, 1, "diaria")])
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_total", "D-ZERO", "2026-09-02T10:00", [(item, 1)])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self._sql("UPDATE relatorios_devolucao SET valor_manual=0 WHERE locacao_id=? AND numero='D-ZERO'", loc)       # o dono zerou o valor à mão
        linha, _ = self._linha_do_relatorio(loc, "D-ZERO")
        self.assertIn("R$ 0,00", linha)
        self.assertNotIn("cortesia", linha)

    def test_remessa_continua_com_traco_porque_nao_tem_valor(self):
        cliente, pago, outro = self._cliente(), self._equipamento(), self._equipamento()
        r, loc = self._gerar(cliente, [(pago, 1, "diaria")])
        r = self._relatorio(loc, "remessa", "RM-TRACO", "2026-09-02T10:00", [], novo_equipamento_id=[outro], nova_quantidade=[1], novo_periodo=["diaria"], novo_numero_controle=[""])
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        linha, _ = self._linha_do_relatorio(loc, "RM-TRACO")
        self.assertIn("—", linha)
        self.assertNotIn("R$ 0,00", linha)


if __name__ == "__main__":
    unittest.main()
