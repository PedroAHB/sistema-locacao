"""Teste de app/routers/equipamentos.py: cadastrar uma nova unidade individual (patrimônio) já
permite ligar o controle de horímetro e informar a leitura inicial na mesma linha — antes disso só
dava para ativar o horímetro editando a unidade depois de já salva, e a leitura inicial exigia uma
segunda ação ("Atualizar horímetro").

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


class _RequestFake:
    class state:
        usuario = "admin"


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(equipamentos, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Gerador Elétrico', 'locacao')"
        ).lastrowid

    def _nova(self, patrimonio="GER-01", horimetro_ativo="", horimetro_inicial=""):
        return equipamentos.unidade_nova(
            _RequestFake(), self.equip, patrimonio=patrimonio, observacoes="",
            horimetro_ativo=horimetro_ativo, horimetro_inicial=horimetro_inicial,
        )

    def _unidade(self, patrimonio="GER-01"):
        return dict(self.conn.execute(
            "SELECT * FROM equipamento_unidades WHERE equipamento_id=? AND patrimonio=?", (self.equip, patrimonio)
        ).fetchone())

    def _leituras(self, unidade_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM horimetro_leituras WHERE unidade_id=?", (unidade_id,)
        ).fetchall()]


class TestCadastrarUnidadeSemHorimetro(Base):
    def test_continua_funcionando_como_antes(self):
        resp = self._nova()
        self.assertIn("Unidade cadastrada", _msg(resp))
        u = self._unidade()
        self.assertEqual((u["horimetro_ativo"], u["horimetro_atual"]), (0, None))


class TestCadastrarUnidadeComHorimetro(Base):
    def test_liga_o_horimetro_e_grava_a_leitura_inicial(self):
        resp = self._nova(horimetro_ativo="1", horimetro_inicial="120.5")
        self.assertIn("Unidade cadastrada", _msg(resp))
        u = self._unidade()
        self.assertEqual(u["horimetro_ativo"], 1)
        self.assertEqual(u["horimetro_atual"], 120.5)
        leituras = self._leituras(u["id"])
        self.assertEqual(len(leituras), 1)
        self.assertEqual((leituras[0]["leitura"], leituras[0]["origem"], leituras[0]["responsavel"]), (120.5, "inicial", "admin"))

    def test_liga_o_horimetro_sem_leitura_inicial_fica_sem_leitura(self):
        # marcar a caixa sem preencher o valor: ativa o controle, mas sem leitura ainda —
        # mesmo estado de quando se ativa pelo "Editar" de uma unidade já existente
        resp = self._nova(horimetro_ativo="1", horimetro_inicial="")
        self.assertIn("Unidade cadastrada", _msg(resp))
        u = self._unidade()
        self.assertEqual((u["horimetro_ativo"], u["horimetro_atual"]), (1, None))
        self.assertEqual(self._leituras(u["id"]), [])

    def test_leitura_inicial_negativa_e_recusada_e_nao_cria_a_unidade_pela_metade(self):
        resp = self._nova(horimetro_ativo="1", horimetro_inicial="-5")
        self.assertIn("não pode ser negativo", _msg(resp))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM equipamento_unidades WHERE equipamento_id=?", (self.equip,)
        ).fetchone())

    def test_marcar_a_caixa_sem_valor_depois_de_digitar_algo_invalido_tambem_e_recusado(self):
        resp = self._nova(horimetro_ativo="1", horimetro_inicial="abc")
        self.assertIn("só números", _msg(resp))


if __name__ == "__main__":
    unittest.main()
