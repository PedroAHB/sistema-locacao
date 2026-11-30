"""Testes de app/routers/calculadora.py: editar() atualiza o cliente em TODAS as contas a receber do
contrato ao trocar o cliente, não só na automática. Antes desta correção, uma parcela lançada à mão
(automatica=0) continuava presa ao cliente antigo — sumindo do saldo dele e aparecendo com o nome
errado no relatório de Inadimplência, mesmo o contrato já apontando para o cliente novo.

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
from app.routers import calculadora
from app.utils import recalcular_valor_total_contrato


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
        patcher = mock.patch.object(calculadora, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cli_a = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente A')").lastrowid
        self.cli_b = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente B')").lastrowid
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 1000)"
        ).lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total,
                                     valor_original, desconto)
               VALUES (?, '90111', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00',
                       '2026-10-01 10:00', 1000, 1000, 0)""",
            (self.cli_a,),
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, "
            "valor_unitario, valor_calculado) VALUES (?, ?, 'Roçadeira', 1, 'diaria', 1000, 1000)",
            (self.loc, self.equip),
        ).lastrowid
        recalcular_valor_total_contrato(self.conn, self.loc)
        # parcela lançada à mão para este contrato (automatica=0) — o caso que ficava esquecido
        self.parcela = self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, vencimento, status) "
            "VALUES (?, ?, 0, 'Parcela', 200, '2026-10-15', 'aberto')",
            (self.cli_a, self.loc),
        ).lastrowid

    def _contas(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM contas_receber WHERE locacao_id=? ORDER BY automatica DESC, id", (self.loc,))]

    def _editar(self, cliente_id):
        return calculadora.editar(
            _RequestFake(), self.loc, cliente_id=cliente_id, numero_contrato="90111",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"],
            numero_controle=[""], item_id=[str(self.item)],
        )


class TestTrocarClienteAtualizaTodasAsContas(Base):
    def test_trocar_cliente_atualiza_a_parcela_manual_tambem(self):
        resp = self._editar(self.cli_b)
        self.assertIn("Contrato atualizado", _msg(resp))
        contas = self._contas()
        self.assertTrue(all(c["cliente_id"] == self.cli_b for c in contas), contas)

    def test_trocar_cliente_atualiza_a_conta_automatica(self):
        resp = self._editar(self.cli_b)
        self.assertIn("Contrato atualizado", _msg(resp))
        automatica = next(c for c in self._contas() if c["automatica"])
        self.assertEqual(automatica["cliente_id"], self.cli_b)

    def test_conta_cancelada_nao_e_reativada_nem_tocada(self):
        self.conn.execute("UPDATE contas_receber SET status='cancelado' WHERE id=?", (self.parcela,))
        self._editar(self.cli_b)
        cancelada = self.conn.execute("SELECT cliente_id, status FROM contas_receber WHERE id=?", (self.parcela,)).fetchone()
        self.assertEqual((cancelada["cliente_id"], cancelada["status"]), (self.cli_a, "cancelado"))

    def test_manter_o_mesmo_cliente_nao_mexe_em_nada(self):
        resp = self._editar(self.cli_a)
        self.assertIn("Contrato atualizado", _msg(resp))
        contas = self._contas()
        self.assertTrue(all(c["cliente_id"] == self.cli_a for c in contas), contas)


if __name__ == "__main__":
    unittest.main()
