"""Testes da exclusão de conta a receber (app/utils/: excluir_conta_a_receber; app/routers/financeiro.py:
rota /financeiro/receber/{id}/excluir; botão "Excluir" em app/templates/financeiro_editar.html).

Regras:
- excluir apaga a conta de vez (cancelar só a deixa na lista como "Cancelado");
- o que a conta já recebeu pelo Financeiro sai do caixa junto — o dinheiro "desaparece" — por isso conta
  com recebimento só é excluída com confirmação explícita, e a tela avisa isso antes;
- a conta AUTOMÁTICA de um contrato não se exclui (acompanha o contrato);
- conta de contrato lançada à mão (parcela): o valor dela volta para a conta automática.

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
from app.routers import financeiro
from app.utils import (
    calcular_financeiro_locacao, excluir_conta_a_receber, lancar_conta_do_contrato,
    recalcular_valor_total_contrato, registrar_recebimento_do_contrato,
)

TEMPLATE = Path(__file__).resolve().parent.parent / "app" / "templates" / "financeiro_editar.html"


class _NoCloseConnection(sqlite3.Connection):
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
    return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])


def _destino(resposta):
    return urlparse(resposta.headers["location"]).path


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(financeiro, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def _conta_avulsa(self, valor=200.0, status="aberto", recebido=0.0):
        conta = self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) "
            "VALUES (?, 'Conta avulsa', ?, ?, '2026-10-01', ?)",
            (self.cli, valor, recebido, status),
        ).lastrowid
        if recebido:
            self.conn.execute(
                "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, conta_receber_id) "
                "VALUES ('entrada', ?, '2026-09-20', 'Locação', 'Conta avulsa', ?)",
                (recebido, conta),
            )
        self.conn.commit()
        return conta

    def _contrato(self, valor=300.0):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', ?, ?)""",
            (self.cli, valor, valor),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, ?)",
            (loc, valor),
        )
        recalcular_valor_total_contrato(self.conn, loc)  # cria a conta automática
        self.conn.commit()
        return loc

    def _existe(self, conta):
        return self.conn.execute("SELECT 1 FROM contas_receber WHERE id=?", (conta,)).fetchone() is not None

    def _entradas_no_caixa(self):
        return self.conn.execute("SELECT COALESCE(SUM(valor), 0) FROM v_fluxo_caixa WHERE tipo='entrada'").fetchone()[0]

    def _automatica(self, loc):
        return self.conn.execute("SELECT * FROM contas_receber WHERE locacao_id=? AND automatica=1", (loc,)).fetchone()


class TestContaAvulsa(Base):
    def test_sem_recebimento_exclui_de_vez(self):
        conta = self._conta_avulsa()
        erro, info = excluir_conta_a_receber(self.conn, conta)
        self.assertIsNone(erro)
        self.assertEqual(info["recebido"], 0)
        self.assertFalse(self._existe(conta))

    def test_conta_inexistente(self):
        erro, _ = excluir_conta_a_receber(self.conn, 999)
        self.assertEqual(erro, "Conta não encontrada. Volte à lista e abra de novo.")

    def test_conta_cancelada_de_contrato_excluido_tambem_pode_ser_excluida(self):
        conta = self._conta_avulsa(valor=0, status="cancelado")
        self.assertIsNone(excluir_conta_a_receber(self.conn, conta)[0])
        self.assertFalse(self._existe(conta))

    def test_com_recebimento_sem_confirmar_e_recusada_e_nada_muda(self):
        conta = self._conta_avulsa(valor=200, status="parcial", recebido=150)
        erro, _ = excluir_conta_a_receber(self.conn, conta)
        self.assertIn("R$ 150,00", erro)
        self.assertIn("caixa", erro)
        self.assertTrue(self._existe(conta))
        self.assertEqual(self._entradas_no_caixa(), 150)

    def test_com_recebimento_confirmado_apaga_a_conta_e_o_dinheiro_sai_do_caixa(self):
        conta = self._conta_avulsa(valor=200, status="parcial", recebido=150)
        erro, info = excluir_conta_a_receber(self.conn, conta, confirmar_com_recebimento=True)
        self.assertIsNone(erro)
        self.assertEqual(info["recebido"], 150)
        self.assertFalse(self._existe(conta))
        self.assertEqual(self._entradas_no_caixa(), 0)  # o dinheiro "desapareceu" do caixa

    def test_so_apaga_o_caixa_da_propria_conta(self):
        conta = self._conta_avulsa(valor=200, status="parcial", recebido=150)
        outra = self._conta_avulsa(valor=90, status="parcial", recebido=90)
        excluir_conta_a_receber(self.conn, conta, confirmar_com_recebimento=True)
        self.assertTrue(self._existe(outra))
        self.assertEqual(self._entradas_no_caixa(), 90)


class TestContaDeContrato(Base):
    def test_conta_automatica_nao_pode_ser_excluida_nem_confirmando(self):
        loc = self._contrato()
        auto = self._automatica(loc)
        erro, _ = excluir_conta_a_receber(self.conn, auto["id"], confirmar_com_recebimento=True)
        self.assertIn("gerada automaticamente", erro)
        self.assertTrue(self._existe(auto["id"]))

    def test_parcela_sem_pagamento_some_e_o_valor_volta_para_a_conta_automatica(self):
        loc = self._contrato(300)
        erro, parcela = lancar_conta_do_contrato(self.conn, loc, 100.0, "2026-10-05")
        self.assertIsNone(erro)
        self.assertEqual(self._automatica(loc)["valor"], 200)
        self.assertIsNone(excluir_conta_a_receber(self.conn, parcela)[0])
        self.assertFalse(self._existe(parcela))
        self.assertEqual(self._automatica(loc)["valor"], 300)

    def test_parcela_com_pagamento_confirmado_tira_o_recebimento_do_caixa_e_do_contrato(self):
        loc = self._contrato(300)
        _, parcela = lancar_conta_do_contrato(self.conn, loc, 100.0, "2026-10-05")
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, parcela, 60.0))
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_pago"], 60)
        erro, _ = excluir_conta_a_receber(self.conn, parcela)
        self.assertIn("R$ 60,00", erro)
        erro, info = excluir_conta_a_receber(self.conn, parcela, confirmar_com_recebimento=True)
        self.assertIsNone(erro)
        self.assertEqual(info["recebido"], 60)
        self.assertEqual(self._entradas_no_caixa(), 0)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_pago"], 0)
        self.assertEqual(self._automatica(loc)["valor"], 300)


class TestRota(Base):
    def _excluir(self, conta, confirmar_exclusao=""):
        return financeiro.receber_excluir(_RequestFake(), conta, confirmar_exclusao=confirmar_exclusao)

    def test_conta_sem_recebimento(self):
        conta = self._conta_avulsa()
        resp = self._excluir(conta, "1")
        self.assertEqual(_msg(resp), "Conta a receber excluída.")
        self.assertEqual(_destino(resp), "/financeiro")
        self.assertFalse(self._existe(conta))

    def test_com_recebimento_sem_a_confirmacao_volta_para_a_edicao_com_o_aviso(self):
        conta = self._conta_avulsa(valor=200, status="parcial", recebido=150)
        resp = self._excluir(conta)
        self.assertEqual(_destino(resp), f"/financeiro/receber/{conta}/editar")
        self.assertIn("apagaria esse dinheiro do caixa", _msg(resp))
        self.assertTrue(self._existe(conta))

    def test_com_recebimento_confirmado_diz_quanto_saiu_do_caixa(self):
        conta = self._conta_avulsa(valor=200, status="parcial", recebido=150)
        resp = self._excluir(conta, "1")
        self.assertIn("R$ 150,00 de recebimento saíram do caixa", _msg(resp))
        self.assertFalse(self._existe(conta))
        self.assertEqual(self._entradas_no_caixa(), 0)

    def test_conta_automatica_volta_para_a_edicao_com_o_motivo(self):
        loc = self._contrato()
        auto = self._automatica(loc)
        resp = self._excluir(auto["id"], "1")
        self.assertEqual(_destino(resp), f"/financeiro/receber/{auto['id']}/editar")
        self.assertIn("gerada automaticamente", _msg(resp))
        self.assertTrue(self._existe(auto["id"]))

    def test_conta_inexistente_volta_para_a_lista(self):
        resp = self._excluir(12345, "1")
        self.assertEqual(_destino(resp), "/financeiro")
        self.assertEqual(_msg(resp), "Conta não encontrada. Volte à lista e abra de novo.")


class TestTelaDeEdicao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = TEMPLATE.read_text(encoding="utf-8")

    def test_botao_excluir_fica_no_fim_do_formulario_e_avisa_que_o_dinheiro_desaparece_do_caixa(self):
        """PAD-05 (17/11/2026): em tela de editar o apagar vai para o fim do formulário, à direita; antes ficava no cabeçalho da página."""
        topo = self.html.split('<div class="card', 1)[0]  # o cabeçalho da página, antes do formulário
        self.assertNotIn("/excluir", topo.split("{# o Excluir fica no fim", 1)[0])
        self.assertIn('action="/financeiro/receber/{{ conta.id }}/excluir"', self.html)
        self.assertIn('<button class="btn btn-danger btn-canto-direito" type="submit" form="form-excluir-conta" data-confirma="{{ aviso }}">Excluir</button>', self.html)
        self.assertIn('"desaparecer" do caixa da empresa', self.html)

    def test_conta_automatica_do_contrato_nao_mostra_o_botao(self):
        self.assertIn("not (conta.locacao_id and conta.automatica)", self.html)

    def test_so_contas_a_receber_ganham_o_botao(self):
        self.assertIn("tipo == 'receber' and not", self.html)


if __name__ == "__main__":
    unittest.main()
