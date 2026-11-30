"""Testes de app/routers/calculadora.py: editar() recusa reduzir o total do contrato para um valor
abaixo do que já foi pago (relatórios + Financeiro). Antes desta correção, a edição era aceita sem
nenhuma checagem, e sincronizar_conta_receber_contrato simplesmente marcava a conta como "Pago",
escondendo a sobra sem deixar rastro — o mesmo tipo de inconsistência que o teto de pagamento
(_validar_valor_pago/registrar_recebimento_do_contrato) existe para evitar, só que por um terceiro
caminho ainda não coberto.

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

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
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
            (self.cli,),
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, "
            "valor_unitario, valor_calculado) VALUES (?, ?, 'Roçadeira', 1, 'diaria', 1000, 1000)",
            (self.loc, self.equip),
        ).lastrowid
        recalcular_valor_total_contrato(self.conn, self.loc)

    def _pagar_via_relatorio(self, valor_pago):
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'devolucao_parcial', 'R-1', '2026-09-05 10:00', ?)",
            (self.loc, valor_pago),
        )

    def _valor_original(self):
        return self.conn.execute("SELECT valor_original FROM locacoes WHERE id=?", (self.loc,)).fetchone()["valor_original"]

    def _editar(self, desconto=0, confirmar_desconto=""):
        return calculadora.editar(
            _RequestFake(), self.loc, cliente_id=self.cli, numero_contrato="90111",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=desconto, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"],
            numero_controle=[""], item_id=[str(self.item)], confirmar_desconto=confirmar_desconto,
        )


class TestNaoAceitaValorMenorQueOJaPago(Base):
    def test_reduzir_o_total_abaixo_do_ja_pago_e_recusado(self):
        self._pagar_via_relatorio(800)  # contrato vale 1000
        resp = self._editar(desconto=500, confirmar_desconto="1")  # novo total: 500 (< 800 pagos)
        msg = _msg(resp)
        self.assertIn("já tem", msg)
        self.assertIn("R$ 800,00", msg)
        self.assertEqual(self._valor_original(), 1000.0)  # nada foi gravado

    def test_reduzir_para_um_valor_que_ainda_cobre_o_ja_pago_passa_normalmente(self):
        self._pagar_via_relatorio(800)
        resp = self._editar(desconto=100, confirmar_desconto="1")  # novo total: 900 (>= 800 pagos)
        self.assertIn("Contrato atualizado", _msg(resp))
        self.assertEqual(self._valor_original(), 900.0)

    def test_sem_nenhum_pagamento_qualquer_reducao_passa(self):
        resp = self._editar(desconto=900, confirmar_desconto="1")  # novo total: 100
        self.assertIn("Contrato atualizado", _msg(resp))
        self.assertEqual(self._valor_original(), 100.0)


if __name__ == "__main__":
    unittest.main()
