"""Teste de app/routers/equipamentos.py: "Quantidade total" negativa era barrada só pelo HTML
(min="0" no input) — nada no servidor impedia um POST direto (ou um HTML manipulado) com valor
negativo. Agora novo_salvar e editar_salvar recusam, no mesmo padrão já usado para preços negativos.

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
from app.routers import equipamentos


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


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(equipamentos, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _novo(self, quantidade_total):
        return equipamentos.novo_salvar(
            nome="Cavaletes", categoria="Teste", tipo_negocio="locacao", tipo_precificacao="pacote_periodo",
            unidade="peça", preco_diaria=5.0, preco_semana=19.0, preco_quinzena=28.5, preco_mes=60.0, preco_venda=0,
            quantidade_total=quantidade_total, valor_aquisicao="",
        )

    def _equip_existente(self):
        return self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, quantidade_total, ativo) VALUES ('Roçadeira', 'locacao', 10, 1)"
        ).lastrowid

    def _editar(self, equip_id, quantidade_total):
        return equipamentos.editar_salvar(
            equip_id, nome="Roçadeira", categoria="Teste", status="disponivel", tipo_precificacao="pacote_periodo",
            unidade="peça", preco_diaria=5.0, preco_semana=19.0, preco_quinzena=28.5, preco_mes=60.0, preco_venda="",
            quantidade_total=quantidade_total, valor_aquisicao="", observacoes="",
        )

    def _quantidade_gravada(self, equip_id):
        return self.conn.execute("SELECT quantidade_total FROM equipamentos WHERE id=?", (equip_id,)).fetchone()[0]


class TestCadastroRecusaQuantidadeNegativa(Base):
    def test_quantidade_negativa_e_recusada(self):
        antes = self.conn.execute("SELECT COUNT(*) FROM equipamentos").fetchone()[0]
        resp = self._novo("-5")
        self.assertIn("não pode ser negativa", _msg(resp))
        depois = self.conn.execute("SELECT COUNT(*) FROM equipamentos").fetchone()[0]
        self.assertEqual(depois, antes)  # nada foi gravado

    def test_quantidade_zero_e_aceita(self):
        resp = self._novo("0")
        self.assertIn("Equipamento cadastrado", _msg(resp))

    def test_quantidade_positiva_e_aceita(self):
        resp = self._novo("25")
        self.assertIn("Equipamento cadastrado", _msg(resp))

    def test_quantidade_em_branco_e_aceita(self):
        resp = self._novo("")
        self.assertIn("Equipamento cadastrado", _msg(resp))


class TestEdicaoRecusaQuantidadeNegativa(Base):
    def test_quantidade_negativa_e_recusada_sem_alterar_o_que_ja_estava_salvo(self):
        equip_id = self._equip_existente()
        resp = self._editar(equip_id, "-1")
        self.assertIn("não pode ser negativa", _msg(resp))
        self.assertEqual(self._quantidade_gravada(equip_id), 10)

    def test_quantidade_positiva_e_aceita(self):
        equip_id = self._equip_existente()
        resp = self._editar(equip_id, "30")
        self.assertIn("atualizado", _msg(resp).lower())
        self.assertEqual(self._quantidade_gravada(equip_id), 30)


if __name__ == "__main__":
    unittest.main()
