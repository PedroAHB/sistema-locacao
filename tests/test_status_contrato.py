"""Testes da situação do contrato (app/utils/: status_efetivo_sql, status_do_contrato, sql_em_posse).

Há UMA definição da situação, em SQL, usada por todas as telas (lista de Locações, Dashboard, ficha do
cliente e tela do contrato). Estes testes cobrem os casos que antes divergiam entre lista e tela, e
conferem que o "em posse" em SQL é o mesmo de calcular_saldo_locacao. Roda sobre um banco SQLite em
memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import calcular_saldo_locacao, sql_em_posse, status_do_contrato, status_efetivo_sql

FUTURO, PASSADO = "2099-01-01 10:00", "2000-01-01 10:00"
_seq = count(1)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _contrato(conn, prevista=FUTURO, status="aberto", origem="sistema", qtd=10, nao_devolvido=0):
    n = next(_seq)
    loc = conn.execute(
        """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento, data_hora_inicio,
                                 data_devolucao_prevista, equipamento_nao_devolvido)
           VALUES (?, ?, ?, '2026-09-01', '2026-09-01 08:00', ?, ?)""",
        (f"C-{n}", origem, status, prevista, nao_devolvido),
    ).lastrowid
    item = conn.execute(
        "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Cavaletes', ?)", (loc, qtd)
    ).lastrowid
    return loc, item


def _relatorio(conn, loc, tipo, item, qtd):
    rel = conn.execute(
        "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-05 10:00')",
        (loc, tipo, f"R{next(_seq)}"),
    ).lastrowid
    conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)", (rel, item, qtd))


class TestSituacaoDoContrato(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _situacao(self, loc):
        return status_do_contrato(self.conn, loc)

    def test_dentro_do_prazo_e_em_andamento(self):
        loc, _ = _contrato(self.conn)
        self.assertEqual(self._situacao(loc), "andamento")

    def test_prazo_vencido_com_equipamento_e_pendente_e_nao_encerra_sozinho(self):
        loc, _ = _contrato(self.conn, prevista=PASSADO)
        self.assertEqual(self._situacao(loc), "pendente")

    def test_devolucao_parcial_vale_mesmo_no_prazo(self):
        loc, item = _contrato(self.conn)
        _relatorio(self.conn, loc, "devolucao_parcial", item, 4)
        self.assertEqual(self._situacao(loc), "devolvido_parcial")

    def test_devolucao_parcial_com_prazo_vencido_continua_devolvido_parcial(self):
        loc, item = _contrato(self.conn, prevista=PASSADO)
        _relatorio(self.conn, loc, "devolucao_parcial", item, 4)
        self.assertEqual(self._situacao(loc), "devolvido_parcial")

    def test_duas_devolucoes_parciais_que_somam_tudo_deixam_o_contrato_devolvido(self):
        # antes: a lista dizia "Devolvido parcial" e a tela "Em andamento"; depois, "Aguardando encerramento"
        loc, item = _contrato(self.conn)
        _relatorio(self.conn, loc, "devolucao_parcial", item, 4)
        _relatorio(self.conn, loc, "devolucao_parcial", item, 6)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_devolucao_total_com_prazo_vencido_nao_e_mais_pendente(self):
        loc, item = _contrato(self.conn, prevista=PASSADO)
        _relatorio(self.conn, loc, "devolucao_total", item, 10)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_troca_total_que_tira_tudo_tambem_deixa_o_contrato_devolvido(self):
        loc, item = _contrato(self.conn)
        _relatorio(self.conn, loc, "troca_total", item, 10)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_assistencia_de_parte_do_equipamento_nao_muda_a_situacao(self):
        loc, item = _contrato(self.conn)
        _relatorio(self.conn, loc, "assistencia_tecnica", item, 3)
        self.assertEqual(self._situacao(loc), "andamento")

    def test_remessa_depois_de_devolver_tudo_volta_a_ter_equipamento_em_campo(self):
        loc, item = _contrato(self.conn)
        _relatorio(self.conn, loc, "devolucao_total", item, 10)
        self.assertEqual(self._situacao(loc), "encerrado")
        _relatorio(self.conn, loc, "remessa", item, 2)
        self.assertEqual(self._situacao(loc), "devolvido_parcial")

    def test_encerrado_com_equipamento_com_o_cliente_e_nao_devolvido(self):
        # antes: a lista e o Dashboard diziam "Devolvido"
        loc, _ = _contrato(self.conn, status="encerrado")
        self.assertEqual(self._situacao(loc), "nao_devolvido")

    def test_encerrado_sem_nada_com_o_cliente_e_devolvido(self):
        loc, item = _contrato(self.conn, status="encerrado")
        _relatorio(self.conn, loc, "devolucao_total", item, 10)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_migrada_encerrada(self):
        loc, _ = _contrato(self.conn, status="encerrado", origem="migrado", prevista=None)
        self.assertEqual(self._situacao(loc), "encerrado")
        loc, _ = _contrato(self.conn, status="encerrado", origem="migrado", prevista=None, nao_devolvido=1)
        self.assertEqual(self._situacao(loc), "nao_devolvido")

    def test_migrada_aberta(self):
        loc, _ = _contrato(self.conn, status="aberto", origem="migrado", prevista=None)
        self.assertEqual(self._situacao(loc), "andamento")
        loc, _ = _contrato(self.conn, status="aberto", origem="migrado", prevista=PASSADO)
        self.assertEqual(self._situacao(loc), "pendente")

    def test_sistema_encerrado_sem_saldo_ignora_o_campo_dos_migrados(self):
        loc, item = _contrato(self.conn, status="encerrado", nao_devolvido=1)
        _relatorio(self.conn, loc, "devolucao_total", item, 10)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_contrato_inexistente(self):
        self.assertIsNone(self._situacao(999999))


class TestUmaSoDefinicao(unittest.TestCase):
    """A lista (consulta em lote), o Dashboard e a tela do contrato usam a mesma expressão."""

    def test_lista_e_tela_do_contrato_sempre_concordam(self):
        conn = _conn()
        contratos = []
        for prevista in (FUTURO, PASSADO):
            for status in ("aberto", "encerrado"):
                loc, item = _contrato(conn, prevista=prevista, status=status)
                contratos.append(loc)
                loc, item = _contrato(conn, prevista=prevista, status=status)
                _relatorio(conn, loc, "devolucao_parcial", item, 4)
                contratos.append(loc)
                loc, item = _contrato(conn, prevista=prevista, status=status)
                _relatorio(conn, loc, "devolucao_total", item, 10)
                contratos.append(loc)
        na_lista = {r["id"]: r["s"] for r in conn.execute(f"SELECT l.id, ({status_efetivo_sql('l')}) AS s FROM locacoes l")}
        self.assertEqual(len(na_lista), len(contratos))
        for loc in contratos:
            self.assertEqual(status_do_contrato(conn, loc), na_lista[loc])

    def test_dashboard_pendentes_usa_a_mesma_definicao_oficial(self):
        # app/routers/dashboard.py filtra "Contratos pendentes de devolução" com
        # WHERE (status_efetivo_sql) = 'pendente' — antes, uma consulta própria (só prazo vencido +
        # saldo em posse) incluía também contratos já "Devolvido parcial", que a regra oficial classifica
        # com prioridade sobre "pendente". Confere aqui, na mesma expressão usada pela rota, que esse
        # contrato não aparece mais como pendente.
        conn = _conn()
        pendente, _ = _contrato(conn, prevista=PASSADO)
        devolvido_parcial, item = _contrato(conn, prevista=PASSADO)
        _relatorio(conn, devolvido_parcial, "devolucao_parcial", item, 4)
        ids_pendentes = {
            r["id"] for r in conn.execute(f"SELECT l.id FROM locacoes l WHERE ({status_efetivo_sql('l')}) = 'pendente'")
        }
        self.assertIn(pendente, ids_pendentes)
        self.assertNotIn(devolvido_parcial, ids_pendentes)

    def test_em_posse_em_sql_e_o_mesmo_de_calcular_saldo_locacao(self):
        conn = _conn()
        casos = []
        loc, item = _contrato(conn, qtd=10)
        casos.append(loc)
        loc, item = _contrato(conn, qtd=10)
        _relatorio(conn, loc, "devolucao_parcial", item, 4)
        casos.append(loc)
        loc, item = _contrato(conn, qtd=10)
        _relatorio(conn, loc, "remessa", item, 5)
        _relatorio(conn, loc, "devolucao_parcial", item, 7)
        _relatorio(conn, loc, "troca_parcial", item, 2)
        _relatorio(conn, loc, "assistencia_tecnica", item, 1)
        casos.append(loc)
        loc, item = _contrato(conn, qtd=3)
        _relatorio(conn, loc, "devolucao_total", item, 3)
        casos.append(loc)
        for loc in casos:
            em_sql = conn.execute(f"SELECT {sql_em_posse('l')} AS n FROM locacoes l WHERE l.id=?", (loc,)).fetchone()["n"]
            self.assertEqual(em_sql, calcular_saldo_locacao(conn, loc)[1], f"contrato {loc}")


if __name__ == "__main__":
    unittest.main()
