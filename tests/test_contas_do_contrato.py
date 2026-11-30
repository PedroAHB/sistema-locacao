"""Testes de várias contas a receber para um mesmo contrato e de pagamento parcial pelo Financeiro
(app/utils/: lancar_conta_do_contrato, registrar_recebimento_do_contrato, editar_conta_do_contrato,
cancelar_conta_do_contrato, sincronizar_conta_receber_contrato). Roda sobre um banco SQLite em memória criado
a partir de app/schema.sql — nunca toca o banco real.

Regras: um contrato tem uma conta AUTOMÁTICA (o que ainda não foi separado) e, se a pessoa quiser, outras
contas lançadas à mão; a automática é sempre o valor do contrato menos as outras. O cliente pode pagar só uma
parte (em qualquer conta) e o contrato fica Parcial na lista; a situação vem do total pago contra o valor do
contrato, somando os relatórios e o Financeiro.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.utils import (
    acompanhar_vencimento, calcular_financeiro_locacao, cancelar_conta_do_contrato, editar_conta_do_contrato,
    excluir_locacao, lancar_conta_do_contrato, recalcular_valor_total_contrato, registrar_recebimento_do_contrato,
    total_em_aberto, valor_livre_do_contrato, valor_disponivel_para_pagamento, valor_pago_no_contrato,
    sincronizar_conta_receber_contrato,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', 320, 320)""",
            (self.cli,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 320)", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.auto = self._contas()[0]["id"]

    def _contas(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM contas_receber WHERE locacao_id=? AND status <> 'cancelado' ORDER BY automatica DESC, id", (self.loc,)).fetchall()]

    def _todas(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM contas_receber WHERE locacao_id=? ORDER BY id", (self.loc,)).fetchall()]

    def _situacao(self):
        return self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0]

    def _conta(self, cid):
        return dict(self.conn.execute("SELECT * FROM contas_receber WHERE id=?", (cid,)).fetchone())


class TestPagamentoParcialPeloFinanceiro(Base):
    def test_nasce_uma_conta_automatica_com_o_valor_do_contrato(self):
        (conta,) = self._contas()
        self.assertEqual((conta["automatica"], conta["valor"], conta["valor_pago"], conta["status"]), (1, 320.0, 0.0, "aberto"))

    def test_pagar_so_uma_parte_deixa_o_contrato_parcial(self):
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, self.auto, 100.0))
        conta = self._conta(self.auto)
        self.assertEqual((conta["valor_pago"], conta["status"]), (100.0, "parcial"))
        self.assertEqual(self._situacao(), "parcial")  # o que aparece na lista de contratos
        self.assertEqual(calcular_financeiro_locacao(self.conn, self.loc)["valor_pago"], 100.0)
        self.assertEqual(total_em_aberto(self.conn, "receber"), 220.0)

    def test_pagar_o_resto_quita_o_contrato(self):
        registrar_recebimento_do_contrato(self.conn, self.auto, 100.0)
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, self.auto, 220.0))
        self.assertEqual((self._conta(self.auto)["status"], self._situacao()), ("pago", "pago"))
        self.assertEqual(total_em_aberto(self.conn, "receber"), 0.0)

    def test_o_pagamento_entra_no_caixa_uma_vez(self):
        registrar_recebimento_do_contrato(self.conn, self.auto, 100.0)
        entradas = self.conn.execute("SELECT valor, categoria FROM v_fluxo_caixa WHERE tipo='entrada'").fetchall()
        self.assertEqual([(e["valor"], e["categoria"]) for e in entradas], [(100.0, "Locação")])

    def test_nao_aceita_mais_do_que_falta(self):
        registrar_recebimento_do_contrato(self.conn, self.auto, 300.0)
        self.assertIn("passa do que falta receber", registrar_recebimento_do_contrato(self.conn, self.auto, 30.0))
        self.assertEqual(self._conta(self.auto)["valor_pago"], 300.0)

    def test_valor_invalido_conta_paga_ou_cancelada(self):
        self.assertIn("maior que zero", registrar_recebimento_do_contrato(self.conn, self.auto, 0))
        self.assertEqual(registrar_recebimento_do_contrato(self.conn, 9999, 10), "Conta não encontrada. Volte à lista e abra de novo.")
        registrar_recebimento_do_contrato(self.conn, self.auto, 320.0)
        self.assertIn("já está paga", registrar_recebimento_do_contrato(self.conn, self.auto, 1.0))

    def test_o_que_foi_pago_no_relatorio_tambem_conta(self):
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 50)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self._conta(self.auto)["valor_pago"], 50.0)
        registrar_recebimento_do_contrato(self.conn, self.auto, 70.0)
        self.assertEqual((self._conta(self.auto)["valor_pago"], calcular_financeiro_locacao(self.conn, self.loc)["valor_pago"]), (120.0, 120.0))
        # o pagamento do relatório já ocupa parte do que falta: não dá para receber além do saldo
        self.assertIn("passa do que falta", registrar_recebimento_do_contrato(self.conn, self.auto, 201.0))

    def test_contrato_marcado_manualmente_nao_recebe_pagamento(self):
        for manual in ("nao_recebido", "cortesia", "nao_aplicavel"):
            self.conn.execute("UPDATE locacoes SET status_financeiro=? WHERE id=?", (manual, self.loc))
            recalcular_valor_total_contrato(self.conn, self.loc)
            erro = registrar_recebimento_do_contrato(self.conn, self.auto, 10.0)
            self.assertIn("Automático", erro, manual)


class TestValorEmAbertoNaoFicaNegativo(Base):
    """Regressão vista em produção: um contrato pago (integral ou parcialmente) ANTES de qualquer
    relatório de devolução mostrava "em aberto" negativo, porque a conta vinha de
    valor_realizado (0, sem relatório ainda) menos valor_pago. Corrigido para usar o saldo real
    das contas a receber do contrato (saldo_a_receber_do_contrato), que nasce pelo valor do
    contrato, não pelo que os relatórios já calcularam."""

    def test_contrato_novo_sem_pagamento_mostra_o_valor_total_em_aberto(self):
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual((financeiro["valor_realizado"], financeiro["valor_pago"], financeiro["valor_em_aberto"]), (0.0, 0.0, 320.0))

    def test_pago_integralmente_antes_de_qualquer_relatorio_nao_fica_negativo(self):
        # exatamente o caso do bug: cliente paga o contrato todo e só depois lança a devolução
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, self.auto, 320.0))
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual((financeiro["valor_realizado"], financeiro["valor_pago"], financeiro["valor_em_aberto"]), (0.0, 320.0, 0.0))

    def test_pagamento_parcial_antes_do_relatorio_mostra_o_que_falta(self):
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, self.auto, 120.0))
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual((financeiro["valor_pago"], financeiro["valor_em_aberto"]), (120.0, 200.0))

    def test_depois_da_devolucao_o_em_aberto_continua_batendo_com_a_conta(self):
        item_id = self.conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=?", (self.loc,)).fetchone()[0]
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R-1', '2026-09-05 10:00')",
            (self.loc,)).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 320)",
            (rel, item_id))
        recalcular_valor_total_contrato(self.conn, self.loc)
        registrar_recebimento_do_contrato(self.conn, self.auto, 100.0)
        financeiro = calcular_financeiro_locacao(self.conn, self.loc)
        self.assertEqual((financeiro["valor_realizado"], financeiro["valor_em_aberto"]), (320.0, 220.0))


class TestDetalhesDoPagamento(Base):
    """Quem pagou, a forma de pagamento e a data/hora ficam gravados na movimentação — a tela de
    registrar pagamento (Financeiro) passou a pedir isso, além do valor."""

    def _movimentacao(self):
        return dict(self.conn.execute(
            "SELECT * FROM movimentacoes WHERE conta_receber_id=? ORDER BY id DESC LIMIT 1", (self.auto,)
        ).fetchone())

    def test_forma_de_pagamento_quem_pagou_e_data_hora_ficam_na_movimentacao(self):
        erro = registrar_recebimento_do_contrato(
            self.conn, self.auto, 100.0, forma_pagamento="PIX", responsavel="Maria", data_hora="2026-09-20 14:30"
        )
        self.assertIsNone(erro)
        mov = self._movimentacao()
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"], mov["data"]), ("PIX", "Maria", "2026-09-20 14:30"))
        self.assertEqual(self._conta(self.auto)["pagamento"], "2026-09-20")

    def test_sem_informar_nada_fica_em_branco_e_usa_agora(self):
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, self.auto, 100.0))
        mov = self._movimentacao()
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"]), (None, None))
        self.assertTrue(mov["data"])  # preenchido sozinho (datetime('now','localtime'))
        hoje = date.today().isoformat()
        self.assertEqual(mov["data"][:10], hoje)
        self.assertEqual(self._conta(self.auto)["pagamento"], hoje)

    def test_espacos_em_branco_viram_none(self):
        registrar_recebimento_do_contrato(self.conn, self.auto, 50.0, forma_pagamento="  ", responsavel="   ", data_hora="  ")
        mov = self._movimentacao()
        self.assertEqual((mov["forma_pagamento"], mov["responsavel"]), (None, None))


class TestNaoDeixaPagarMaisQueOContrato(Base):
    """Regressão vista em produção: um relatório com 'valor pago' alto e, separadamente, o Financeiro
    recebendo em outra conta do mesmo contrato — cada canal só se protegia contra si mesmo (o valor
    devido deste relatório, ou o saldo local desta conta), e a SOMA dos dois passava do valor do
    contrato, sem nenhum aviso. Usa 'devolucao_parcial' para não disparar contrato_totalmente_devolvido
    (que mudaria valor_exibicao_locacao para o realizado) — o que se testa aqui é a soma dos pagamentos
    contra o valor normal do contrato."""

    def _relatorio_pago(self, valor_pago):
        return self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'devolucao_parcial', ?, '2026-09-05 10:00', ?)",
            (self.loc, f"R-{valor_pago}", valor_pago),
        ).lastrowid

    def test_valor_pago_no_contrato_soma_relatorios_e_financeiro(self):
        self._relatorio_pago(200)
        registrar_recebimento_do_contrato(self.conn, self.auto, 50.0)
        self.assertEqual(valor_pago_no_contrato(self.conn, self.loc), 250.0)

    def test_exclui_um_relatorio_especifico_da_soma(self):
        rel = self._relatorio_pago(200)
        self.assertEqual(valor_pago_no_contrato(self.conn, self.loc), 200.0)
        self.assertEqual(valor_pago_no_contrato(self.conn, self.loc, excluir_relatorio_id=rel), 0.0)

    def test_disponivel_e_o_valor_do_contrato_menos_o_que_ja_foi_pago(self):
        self._relatorio_pago(300)
        self.assertEqual(valor_disponivel_para_pagamento(self.conn, self.loc), 20.0)

    def test_disponivel_nunca_fica_negativo(self):
        self._relatorio_pago(500)
        self.assertEqual(valor_disponivel_para_pagamento(self.conn, self.loc), 0.0)

    def test_financeiro_recusa_pagamento_que_estoura_o_contrato_mesmo_com_saldo_livre_na_conta(self):
        # um relatório já "pagou" 300 dos 320 do contrato; o Financeiro tem uma parcela própria de
        # R$ 100, ainda toda em aberto LOCALMENTE (nada foi recebido nela ainda) — mas o contrato como
        # um todo só tem R$ 20 sobrando
        erro, parcela = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10", None, "PIX")
        self.assertIsNone(erro)
        self._relatorio_pago(300)
        self.assertEqual(self._conta(parcela)["valor"] - self._conta(parcela)["valor_pago"], 100.0)  # saldo local: 100
        erro = registrar_recebimento_do_contrato(self.conn, parcela, 100.0)
        self.assertIn("passa do que falta no contrato inteiro", erro)
        self.assertIn("R$ 20,00", erro)
        # uma parte dentro do que ainda cabe no contrato passa normalmente
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, parcela, 20.0))
        self.assertEqual(self._conta(parcela)["valor_pago"], 20.0)

    def test_conta_automatica_nunca_expoe_valor_pago_maior_que_o_proprio_valor(self):
        # simula um valor pago acima do contrato batendo direto no relatorio (ex.: um caminho que não
        # passe pela validação do router) — mesmo sem nenhuma parcela cadastrada, sincronizar_conta_receber_contrato
        # nunca pode deixar a conta automática com valor_pago > valor: isso é o que causava, na prática,
        # uma conta aparecer "Paga" com R$ 3.590 recebidos de R$ 1.890 cobrados
        self._relatorio_pago(500)  # contrato vale 320
        sincronizar_conta_receber_contrato(self.conn, self.loc)
        conta = self._conta(self.auto)
        self.assertEqual((conta["valor"], conta["valor_pago"], conta["status"]), (320.0, 320.0, "pago"))


class TestVariasContasParaUmContrato(Base):
    def test_lancar_outra_conta_diminui_a_automatica_e_o_total_a_receber_nao_muda(self):
        erro, nova = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10", None, "PIX")
        self.assertIsNone(erro)
        automatica, parcela = self._contas()
        self.assertEqual((automatica["automatica"], automatica["valor"]), (1, 220.0))
        self.assertEqual((parcela["id"], parcela["valor"], parcela["status"], parcela["forma_pagamento"]), (nova, 100.0, "aberto", "PIX"))
        self.assertEqual(parcela["descricao"], "Contrato 90111 — parcela")
        self.assertEqual(automatica["descricao"], "Contrato 90111 — saldo")
        self.assertEqual((parcela["cliente_id"], parcela["locacao_id"]), (self.cli, self.loc))
        self.assertEqual(total_em_aberto(self.conn, "receber"), 320.0)
        self.assertEqual(valor_livre_do_contrato(self.conn, self.loc), 220.0)

    def test_nao_passa_do_que_ainda_nao_tem_conta(self):
        lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        erro, _ = lancar_conta_do_contrato(self.conn, self.loc, 250.0, "2026-10-20")
        self.assertIn("só tem R$ 220,00 ainda sem conta", erro)
        self.assertEqual(len(self._contas()), 2)

    def test_dividir_tudo_em_contas_proprias_some_a_automatica(self):
        lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        erro, _ = lancar_conta_do_contrato(self.conn, self.loc, 220.0, "2026-11-10")
        self.assertIsNone(erro)
        contas = self._contas()
        self.assertEqual([(c["automatica"], c["valor"]) for c in contas], [(0, 100.0), (0, 220.0)])
        self.assertEqual(total_em_aberto(self.conn, "receber"), 320.0)

    def test_cancelar_uma_conta_devolve_o_valor_para_a_automatica(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.assertIsNone(cancelar_conta_do_contrato(self.conn, p1))
        (auto,) = self._contas()
        self.assertEqual((auto["automatica"], auto["valor"], auto["descricao"]), (1, 320.0, "Contrato 90111"))

    def test_cancelar_tudo_recria_a_automatica_com_o_contrato_inteiro(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        _, p2 = lancar_conta_do_contrato(self.conn, self.loc, 220.0, "2026-11-10")
        cancelar_conta_do_contrato(self.conn, p1)
        cancelar_conta_do_contrato(self.conn, p2)
        (auto,) = self._contas()
        self.assertEqual((auto["automatica"], auto["valor"]), (1, 320.0))

    def test_a_automatica_nao_se_cancela_e_conta_paga_tambem_nao(self):
        self.assertIn("gerada automaticamente", cancelar_conta_do_contrato(self.conn, self.auto))
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        registrar_recebimento_do_contrato(self.conn, p1, 40.0)
        self.assertIn("já recebeu pagamento", cancelar_conta_do_contrato(self.conn, p1))

    def test_pagar_uma_parcela_deixa_o_contrato_parcial_e_nao_mexe_na_outra(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, p1, 100.0))
        auto, parcela = self._contas()
        self.assertEqual((parcela["status"], parcela["valor_pago"]), ("pago", 100.0))
        self.assertEqual((auto["status"], auto["valor_pago"], auto["valor"]), ("aberto", 0.0, 220.0))
        self.assertEqual(self._situacao(), "parcial")  # 100 de 320
        registrar_recebimento_do_contrato(self.conn, auto["id"], 220.0)
        self.assertEqual((self._conta(self.auto)["status"], self._situacao()), ("pago", "pago"))

    def test_pagamento_de_relatorio_com_parcelas_fica_na_automatica(self):
        lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 50)",
            (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        auto, parcela = self._contas()
        self.assertEqual((auto["valor_pago"], parcela["valor_pago"], self._situacao()), (50.0, 0.0, "parcial"))

    def test_o_contrato_mudar_de_valor_muda_a_automatica_e_nao_as_outras(self):
        lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.conn.execute("UPDATE locacoes SET valor_original=400 WHERE id=?", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        auto, parcela = self._contas()
        self.assertEqual((auto["valor"], parcela["valor"]), (300.0, 100.0))
        self.assertEqual(total_em_aberto(self.conn, "receber"), 400.0)

    def test_cliente_fixo_e_o_do_contrato_e_so_contrato_do_sistema(self):
        migrada = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_operacional, status_financeiro, data_evento) VALUES (?, 'M-1', 'migrado', 'encerrado', 'pago', '2020-01-01')",
            (self.cli,)).lastrowid
        erro, _ = lancar_conta_do_contrato(self.conn, migrada, 10.0, "2026-10-10")
        self.assertIn("criados no sistema", erro)
        erro, _ = lancar_conta_do_contrato(self.conn, self.loc, 10.0, "")
        self.assertIn("vencimento", erro)
        erro, _ = lancar_conta_do_contrato(self.conn, self.loc, 0, "2026-10-10")
        self.assertIn("maior que zero", erro)

    def test_vencimento_segue_o_termino_so_na_automatica(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-09-10")
        self.conn.execute("UPDATE contas_receber SET vencimento='2026-10-01' WHERE automatica=1")
        acompanhar_vencimento(self.conn, self.loc, "2026-10-01 10:00", "2026-11-01 10:00")
        auto, parcela = self._contas()
        self.assertEqual((auto["vencimento"], parcela["vencimento"]), ("2026-11-01", "2026-09-10"))


class TestEditarContaDoContrato(Base):
    def test_diminuir_a_automatica_divide_o_contrato(self):
        self.assertIsNone(editar_conta_do_contrato(self.conn, self.auto, 100.0, "2026-10-05", None, "dinheiro"))
        original = self._conta(self.auto)
        self.assertEqual((original["automatica"], original["valor"], original["forma_pagamento"]), (0, 100.0, "dinheiro"))
        (nova_auto, propria) = self._contas()
        self.assertEqual((nova_auto["automatica"], nova_auto["valor"], nova_auto["id"] != self.auto), (1, 220.0, True))
        self.assertEqual(propria["id"], self.auto)
        self.assertEqual(total_em_aberto(self.conn, "receber"), 320.0)

    def test_dividir_depois_de_receber_uma_parte_mantem_o_recebido_na_conta_editada(self):
        registrar_recebimento_do_contrato(self.conn, self.auto, 30.0)
        self.assertIsNone(editar_conta_do_contrato(self.conn, self.auto, 100.0, "2026-10-05"))
        propria = self._conta(self.auto)
        self.assertEqual((propria["valor"], propria["valor_pago"], propria["status"]), (100.0, 30.0, "parcial"))
        nova_auto = [c for c in self._contas() if c["automatica"]][0]
        self.assertEqual((nova_auto["valor"], nova_auto["valor_pago"]), (220.0, 0.0))
        self.assertEqual(self._situacao(), "parcial")
        self.assertEqual(calcular_financeiro_locacao(self.conn, self.loc)["valor_pago"], 30.0)

    def test_a_automatica_nao_pode_aumentar_nem_ficar_menor_que_o_pago(self):
        self.assertIn("não pode aumentar", editar_conta_do_contrato(self.conn, self.auto, 400.0, "2026-10-05"))
        registrar_recebimento_do_contrato(self.conn, self.auto, 80.0)
        self.assertIn("menor que o já pago", editar_conta_do_contrato(self.conn, self.auto, 50.0, "2026-10-05"))

    def test_so_vencimento_e_forma_na_automatica_nao_divide(self):
        self.assertIsNone(editar_conta_do_contrato(self.conn, self.auto, 320.0, "2026-12-01", "outra descrição", "boleto"))
        conta = self._conta(self.auto)
        self.assertEqual((conta["automatica"], conta["vencimento"], conta["forma_pagamento"], conta["descricao"]), (1, "2026-12-01", "boleto", "Contrato 90111"))
        self.assertEqual(len(self._contas()), 1)

    def test_parcela_pode_subir_ate_o_que_o_contrato_ainda_nao_tem_em_conta(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.assertIsNone(editar_conta_do_contrato(self.conn, p1, 150.0, "2026-10-12", "Sinal"))
        self.assertEqual((self._conta(p1)["valor"], self._conta(p1)["descricao"]), (150.0, "Sinal"))
        self.assertEqual([c["valor"] for c in self._contas()], [170.0, 150.0])
        self.assertIn("só tem R$ 170,00", editar_conta_do_contrato(self.conn, p1, 400.0, "2026-10-12"))

    def test_parcela_pode_diminuir_e_devolve_para_a_automatica_mas_nao_abaixo_do_recebido(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        registrar_recebimento_do_contrato(self.conn, p1, 40.0)
        self.assertIn("menor que o já pago", editar_conta_do_contrato(self.conn, p1, 30.0, "2026-10-10"))
        self.assertIsNone(editar_conta_do_contrato(self.conn, p1, 60.0, "2026-10-10"))
        self.assertEqual([c["valor"] for c in self._contas()], [260.0, 60.0])

    def test_conta_cancelada_nao_edita(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        cancelar_conta_do_contrato(self.conn, p1)
        self.assertIn("cancelada", editar_conta_do_contrato(self.conn, p1, 90.0, "2026-10-10"))


class TestCortesiaEExclusao(Base):
    def test_cortesia_cancela_as_contas_que_nao_receberam_nada(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        _, p2 = lancar_conta_do_contrato(self.conn, self.loc, 50.0, "2026-10-20")
        registrar_recebimento_do_contrato(self.conn, p2, 20.0)
        self.conn.execute("UPDATE locacoes SET status_financeiro='cortesia' WHERE id=?", (self.loc,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        status = {c["id"]: c["status"] for c in self._todas()}
        self.assertEqual(status[p1], "cancelado")   # sem pagamento: sai
        self.assertNotEqual(status[p2], "cancelado")  # já recebeu: fica
        self.assertEqual(status[self.auto], "cancelado")

    def test_excluir_contrato_cancela_todas_as_contas(self):
        lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.assertIsNone(excluir_locacao(self.conn, self.loc))
        self.assertEqual([c["status"] for c in self.conn.execute("SELECT status FROM contas_receber").fetchall()], ["cancelado", "cancelado"])
        self.assertEqual(total_em_aberto(self.conn, "receber"), 0.0)

    def test_contrato_com_recebimento_pelo_financeiro_nao_pode_ser_excluido(self):
        _, p1 = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        registrar_recebimento_do_contrato(self.conn, p1, 10.0)
        self.assertIn("de pagamento registrado", excluir_locacao(self.conn, self.loc))
        self.assertIsNotNone(self.conn.execute("SELECT id FROM locacoes WHERE id=?", (self.loc,)).fetchone())


class TestMigracaoDaContaAutomatica(unittest.TestCase):
    def test_contas_ja_ligadas_a_contrato_viram_automaticas(self):
        conn = _conn()
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        conn.execute("DROP INDEX IF EXISTS idx_contas_receber_locacao")
        conn.execute("ALTER TABLE contas_receber DROP COLUMN automatica")  # como era antes desta mudança
        loc = conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento) VALUES (?, 'C-1', 'migrado', 'encerrado', 'pago', '2020-01-01')",
            (cli,)).lastrowid
        conn.execute("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, vencimento, status) VALUES (?, ?, 'do contrato', 10, '2026-10-01', 'aberto')", (cli, loc))
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'avulsa', 20, '2026-10-01', 'aberto')", (cli,))
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}):
            ensure_schema_upgrades(conn)
            ensure_schema_upgrades(conn)  # idempotente
        flags = {r["descricao"]: r["automatica"] for r in conn.execute("SELECT descricao, automatica FROM contas_receber").fetchall()}
        self.assertEqual(flags, {"do contrato": 1, "avulsa": 0})


if __name__ == "__main__":
    unittest.main()
