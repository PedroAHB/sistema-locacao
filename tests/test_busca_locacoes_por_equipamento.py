"""Teste de app/routers/locacoes.py: a busca da lista de Contratos ("Buscar") passa a achar também
pela descrição original do item (locacao_itens.descricao_original) — o texto realmente digitado no
contrato, não o nome do equipamento do catálogo — então "rompedor" acha o contrato mesmo quando o
item nunca foi mapeado a um equipamento (contrato migrado, ou descrição livre).

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
import app.main as main_mod
from app.utils import apresentacao as apresentacao_mod
from app.routers import locacoes


class _NoCloseConnection(sqlite3.Connection):
    """base_ctx e listar() fecham a conexão ao final; pra reaproveitar a mesma conexão em memória
    entre as chamadas do teste, o close() dela não fecha de fato."""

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
    query_params = {}

    class state:
        usuario = "Teste"


class TestBuscaPorEquipamento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher1 = mock.patch.object(locacoes, "get_connection", lambda: self.conn)
        patcher1.start()
        self.addCleanup(patcher1.stop)
        patcher2 = mock.patch.object(apresentacao_mod, "get_connection", lambda: self.conn)
        patcher2.start()
        self.addCleanup(patcher2.stop)

        self.capturado = {}

        def _fake_template_response(request, nome, ctx):
            self.capturado.update(ctx)
            return "resposta-fake"

        patcher3 = mock.patch.object(main_mod.templates, "TemplateResponse", _fake_template_response)
        patcher3.start()
        self.addCleanup(patcher3.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente Teste')").lastrowid

    def _contrato(self, numero, descricao_item, mapeado=True):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00')""",
            (self.cli, numero),
        ).lastrowid
        equip_id = None
        if mapeado:
            equip_id = self.conn.execute(
                "INSERT INTO equipamentos (nome, tipo_negocio) VALUES (?, 'locacao')", (descricao_item,)
            ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, ?, 1)",
            (loc, equip_id, descricao_item),
        )
        return loc

    def _numeros_encontrados(self, q):
        locacoes.listar(_RequestFake(), q=q)
        return {r["row"]["numero_contrato"] for r in self.capturado["linhas"]}

    def test_acha_pelo_nome_do_equipamento_mapeado_ao_catalogo(self):
        self._contrato("C-1", "Martelo Rompedor 10 kg", mapeado=True)
        self._contrato("C-2", "Roçadeira", mapeado=True)
        self.assertEqual(self._numeros_encontrados("rompedor"), {"C-1"})

    def test_acha_mesmo_sem_estar_mapeado_ao_catalogo(self):
        # o pedido do usuário: "qualquer item da Descrição original, independente de estar no catálogo"
        self._contrato("C-3", "Rompedor emprestado da vizinha", mapeado=False)
        self.assertEqual(self._numeros_encontrados("rompedor"), {"C-3"})

    def test_busca_e_case_insensitive_e_parcial(self):
        self._contrato("C-4", "Cavaletes tubulares", mapeado=True)
        self.assertEqual(self._numeros_encontrados("CAVALETE"), {"C-4"})

    def test_nao_confunde_com_contrato_sem_esse_equipamento(self):
        self._contrato("C-5", "Roçadeira", mapeado=True)
        self.assertEqual(self._numeros_encontrados("rompedor"), set())

    def test_continua_achando_pelo_nome_do_cliente_e_numero_do_contrato(self):
        self._contrato("C-6", "Roçadeira", mapeado=True)
        self.assertEqual(self._numeros_encontrados("Cliente Teste"), {"C-6"})
        self.assertEqual(self._numeros_encontrados("C-6"), {"C-6"})


if __name__ == "__main__":
    unittest.main()
