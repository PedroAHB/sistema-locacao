"""Testes de app/routers/locacoes.py: a rota /excluir só apaga um contrato com pagamento registrado
quando o formulário confirma explicitamente (confirmar_exclusao) — pedido do usuário do sistema:
pessoas mais velhas às vezes lançam um contrato por engano e precisam de um jeito de desfazê-lo por
completo, mesmo já tendo pagamento, desde que avisadas de que isso apaga o recebimento do Caixa junto.

PASSO A.7 da auditoria completa: o dinheiro que entrou no Caixa por este contrato sai junto quando o contrato é
excluído com a confirmação — tanto o "valor pago" dos relatórios (que sai com eles, em cascata) quanto o que
entrou pelo Financeiro nas contas a receber dele (as entradas de movimentacoes ligadas a elas, que antes ficavam
no Caixa mesmo com o contrato e a conta já apagados/cancelados). A mensagem final diz quanto saiu do Caixa.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import locacoes
from app.utils import (
    excluir_locacao, lancar_conta_do_contrato, recalcular_valor_total_contrato, registrar_recebimento_do_contrato,
)


class _NoCloseConnection(sqlite3.Connection):
    """A rota fecha a conexão ao final (conn.close()); pra conseguir ler o resultado depois no
    teste, o close() dessa conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class _RequestFake:
    class state:
        usuario = "Teste"


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(locacoes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00',
                       '2026-10-01 10:00', 300, 300)""",
            (self.cli,),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 300)",
            (self.loc,),
        )
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'remessa', 'R-1', '2026-09-02 10:00', 150)",
            (self.loc,),
        )
        recalcular_valor_total_contrato(self.conn, self.loc)
        # a rota chama conn.rollback() no caminho de erro (excluir recusado) — sem commit aqui, isso
        # desfaria também a criação do próprio contrato de teste, que está na mesma transação
        self.conn.commit()

    def _existe(self):
        return self.conn.execute("SELECT 1 FROM locacoes WHERE id=?", (self.loc,)).fetchone() is not None

    def _excluir(self, confirmar_exclusao=""):
        return locacoes.excluir(_RequestFake(), self.loc, confirmar_exclusao=confirmar_exclusao)


class TestExcluirComPagamentoExigeConfirmacao(Base):
    def test_sem_confirmar_e_recusado_e_o_contrato_continua(self):
        resp = self._excluir()
        self.assertIn("R$ 150,00 de pagamento registrado", _msg(resp))
        self.assertTrue(self._existe())

    def test_confirmando_e_aceito_e_o_contrato_some(self):
        resp = self._excluir(confirmar_exclusao="1")
        self.assertIn("Contrato excluído", _msg(resp))
        self.assertFalse(self._existe())


class BaseCaixa(Base):
    """A base acima, com helpers para conferir o Caixa (v_fluxo_caixa) e pagar pelo Financeiro."""

    def _entradas_no_caixa(self):
        return self.conn.execute("SELECT COALESCE(SUM(valor), 0) FROM v_fluxo_caixa WHERE tipo='entrada'").fetchone()[0]

    def _conta_automatica(self, loc=None):
        return self.conn.execute(
            "SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", (loc or self.loc,)).fetchone()[0]

    def _pagar(self, conta_id, valor):
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, conta_id, valor, "pix", "admin"))

    def _movimentacoes(self):
        return self.conn.execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0]

    def _outro_contrato(self, numero="90112", valor=200):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00',
                       '2026-10-01 10:00', ?, ?)""",
            (self.cli, numero, valor, valor),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, ?)",
            (loc, valor),
        )
        recalcular_valor_total_contrato(self.conn, loc)
        self.conn.commit()
        return loc


class TestDinheiroSaiDoCaixaJunto(BaseCaixa):
    def test_pagamento_pelo_financeiro_e_pelo_relatorio_saem_do_caixa(self):
        self._pagar(self._conta_automatica(), 100.0)
        self.conn.commit()
        self.assertEqual(self._entradas_no_caixa(), 250.0)  # R$ 150 do relatório + R$ 100 do Financeiro

        resp = self._excluir(confirmar_exclusao="1")

        self.assertFalse(self._existe())
        self.assertEqual(self._entradas_no_caixa(), 0.0)
        self.assertEqual(self._movimentacoes(), 0)
        self.assertEqual(_msg(resp), "Contrato excluído. R$ 250,00 de recebimento saíram do caixa.")

    def test_a_conta_do_contrato_fica_cancelada_e_zerada(self):
        conta = self._conta_automatica()
        self._pagar(conta, 100.0)
        self.conn.commit()

        self._excluir(confirmar_exclusao="1")

        c = self.conn.execute("SELECT status, valor_pago, locacao_id FROM contas_receber WHERE id=?", (conta,)).fetchone()
        self.assertEqual((c["status"], c["valor_pago"], c["locacao_id"]), ("cancelado", 0, None))

    def test_contrato_com_mais_de_uma_conta_a_receber(self):
        erro, parcela = lancar_conta_do_contrato(self.conn, self.loc, 100.0, "2026-10-10")
        self.assertIsNone(erro)
        self._pagar(parcela, 30.0)
        self._pagar(self._conta_automatica(), 20.0)
        self.conn.commit()
        self.assertEqual(self._entradas_no_caixa(), 200.0)  # 150 do relatório + 30 + 20 pelo Financeiro
        self.assertEqual(self._movimentacoes(), 2)

        resp = self._excluir(confirmar_exclusao="1")

        self.assertEqual(self._entradas_no_caixa(), 0.0)
        self.assertEqual(self._movimentacoes(), 0)
        self.assertIn("R$ 200,00 de recebimento saíram do caixa", _msg(resp))
        for c in self.conn.execute("SELECT status, valor_pago FROM contas_receber").fetchall():
            self.assertEqual((c["status"], c["valor_pago"]), ("cancelado", 0))

    def test_o_que_sai_do_caixa_e_o_que_a_mensagem_diz(self):
        self._pagar(self._conta_automatica(), 70.0)
        self.conn.commit()
        antes = self._entradas_no_caixa()

        resp = self._excluir(confirmar_exclusao="1")

        saiu = antes - self._entradas_no_caixa()
        self.assertEqual(saiu, 220.0)
        self.assertIn("R$ 220,00 de recebimento saíram do caixa", _msg(resp))

    def test_direto_pela_funcao_o_retorno_continua_none_e_o_caixa_esvazia(self):
        self._pagar(self._conta_automatica(), 100.0)
        self.assertIsNone(excluir_locacao(self.conn, self.loc, confirmar_com_pagamento=True))
        self.assertEqual(self._entradas_no_caixa(), 0.0)


class TestSoOCaixaDoProprioContrato(BaseCaixa):
    def test_caixa_de_outro_contrato_de_conta_avulsa_e_de_lancamento_manual_ficam(self):
        self._pagar(self._conta_automatica(), 100.0)
        outro = self._outro_contrato()
        self._pagar(self._conta_automatica(outro), 40.0)
        avulsa = self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) "
            "VALUES (?, 'Locação avulsa', 80, '2026-10-01', 'aberto')", (self.cli,)).lastrowid
        self.conn.execute(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, conta_receber_id) VALUES ('entrada', 25, '2026-09-10', 'Locação', ?)",
            (avulsa,))
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 15, '2026-09-11', 'Outros')")
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('saida', 10, '2026-09-12', 'Despesa')")
        self.conn.commit()
        self.assertEqual(self._entradas_no_caixa(), 150 + 100 + 40 + 25 + 15)

        self._excluir(confirmar_exclusao="1")

        # saiu só o que era deste contrato: os R$ 150 do relatório e os R$ 100 do Financeiro
        self.assertEqual(self._entradas_no_caixa(), 40 + 25 + 15)
        restantes = {(m["tipo"], m["valor"]) for m in self.conn.execute("SELECT tipo, valor FROM movimentacoes").fetchall()}
        self.assertEqual(restantes, {("entrada", 40.0), ("entrada", 25.0), ("entrada", 15.0), ("saida", 10.0)})
        conta_outro = self.conn.execute(
            "SELECT status, valor_pago FROM contas_receber WHERE locacao_id=?", (outro,)).fetchone()
        self.assertEqual(conta_outro["valor_pago"], 40.0)
        self.assertNotEqual(conta_outro["status"], "cancelado")

    def test_saidas_ligadas_a_conta_nao_sao_apagadas(self):
        conta = self._conta_automatica()
        self.conn.execute(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, conta_receber_id) VALUES ('saida', 12, '2026-09-12', 'Estorno', ?)",
            (conta,))
        self.conn.commit()

        self._excluir(confirmar_exclusao="1")

        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM movimentacoes WHERE tipo='saida'").fetchone()[0], 1)


class TestSemConfirmacaoOuSemPagamentoNadaMuda(BaseCaixa):
    def test_sem_confirmar_o_caixa_e_o_contrato_ficam_como_estavam(self):
        self._pagar(self._conta_automatica(), 100.0)
        self.conn.commit()

        resp = self._excluir()

        self.assertIn("R$ 250,00 de pagamento registrado", _msg(resp))
        self.assertTrue(self._existe())
        self.assertEqual(self._entradas_no_caixa(), 250.0)
        self.assertEqual(self._movimentacoes(), 1)

    def test_contrato_sem_pagamento_mantem_a_mensagem_simples_e_nao_mexe_no_caixa(self):
        self.conn.execute("UPDATE relatorios_devolucao SET valor_pago=0")
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 15, '2026-09-11', 'Outros')")
        self.conn.commit()

        resp = self._excluir(confirmar_exclusao="1")

        self.assertFalse(self._existe())
        self.assertEqual(_msg(resp), "Contrato excluído.")
        self.assertEqual(self._entradas_no_caixa(), 15.0)


if __name__ == "__main__":
    unittest.main()
