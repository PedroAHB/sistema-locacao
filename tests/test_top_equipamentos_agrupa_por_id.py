"""Teste da mesma query usada em app/routers/dashboard.py ("Equipamentos mais alugados") e em
app/routers/relatorios.py (relatório de mesmo nome): as duas agrupam por e.id — antes desta correção,
o Dashboard agrupava por e.nome, e dois equipamentos com o mesmo nome (cadastro duplicado, possível
desde que não há checagem de nome repetido) apareciam somados numa linha só no Dashboard, mas em duas
linhas separadas no relatório: o mesmo dado, contado de dois jeitos diferentes em duas telas.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


# a mesma consulta gravada em app/routers/dashboard.py (top_equip) e app/routers/relatorios.py
# (equipamentos_mais_alugados) desde a correção — as duas agrupam por e.id
_QUERY_TOP_EQUIP = """SELECT e.nome, COUNT(DISTINCT li.locacao_id) c FROM locacao_itens li
                      JOIN equipamentos e ON e.id = li.equipamento_id
                      GROUP BY e.id ORDER BY c DESC"""


class TestTopEquipamentosAgrupaPorId(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento, data_hora_inicio)
               VALUES ('C-1', 'sistema', 'aberto', '2026-09-01', '2026-09-01 08:00')"""
        ).lastrowid

    def _equip(self, nome):
        return self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES (?, 'locacao')", (nome,)).lastrowid

    def _item(self, equip_id, loc=None):
        """Um item do equipamento num contrato novo (o ranking conta contratos); `loc` põe o item num contrato que já existe."""
        if loc is None:
            loc = self.conn.execute(
                """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento, data_hora_inicio)
                   VALUES ('C-' || (SELECT COUNT(*) + 2 FROM locacoes), 'sistema', 'aberto', '2026-09-01', '2026-09-01 08:00')"""
            ).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'x', 1)",
            (loc, equip_id),
        )

    def test_dois_equipamentos_com_o_mesmo_nome_ficam_em_linhas_separadas(self):
        # cadastro duplicado (mesmo nome, dois ids) — permitido hoje, sem checagem de nome repetido
        eq1 = self._equip("Cavaletes")
        eq2 = self._equip("Cavaletes")
        self._item(eq1)
        self._item(eq1)
        self._item(eq2)
        linhas = self.conn.execute(_QUERY_TOP_EQUIP).fetchall()
        self.assertEqual(len(linhas), 2)  # não vira 1 linha só com c=3
        contagens = sorted(r["c"] for r in linhas)
        self.assertEqual(contagens, [1, 2])

    def test_equipamentos_com_nomes_diferentes_continuam_normais(self):
        eq1 = self._equip("Cavaletes")
        eq2 = self._equip("Roçadeira")
        self._item(eq1)
        self._item(eq2)
        self._item(eq2)
        linhas = {r["nome"]: r["c"] for r in self.conn.execute(_QUERY_TOP_EQUIP).fetchall()}
        self.assertEqual(linhas, {"Cavaletes": 1, "Roçadeira": 2})

    def test_o_mesmo_equipamento_em_duas_linhas_do_mesmo_contrato_conta_uma_vez(self):
        # uma remessa ou uma troca do mesmo equipamento cria outra linha de item: o ranking é por número de contratos
        eq = self._equip("Cavaletes")
        self._item(eq, self.loc)
        self._item(eq, self.loc)
        self._item(eq)
        linhas = {r["nome"]: r["c"] for r in self.conn.execute(_QUERY_TOP_EQUIP).fetchall()}
        self.assertEqual(linhas, {"Cavaletes": 2})

    def test_dashboard_py_realmente_agrupa_por_id(self):
        # trava simples contra alguém voltar a agrupar por nome sem querer em dashboard.py: a query
        # ali é um SQL solto dentro de uma rota grande demais pra chamar direto neste teste
        codigo = (Path(__file__).resolve().parent.parent / "app" / "routers" / "dashboard.py").read_text(encoding="utf-8")
        trecho = codigo[codigo.index("top_equip = conn.execute"):][:300]
        self.assertIn("GROUP BY e.id", trecho)
        self.assertNotIn("GROUP BY e.nome", trecho)
        self.assertIn("COUNT(DISTINCT li.locacao_id)", trecho)          # contratos, não linhas de item


if __name__ == "__main__":
    unittest.main()
