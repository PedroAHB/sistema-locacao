"""Consultas repetidas (Fase 5): as 6 consultas longas que estavam escritas iguais em 2 ou mais arquivos passam a existir uma vez só, e uma trava impede que isso volte.

- trava: nenhum texto de consulta (SELECT/INSERT/UPDATE/DELETE) de 70 letras ou mais aparece igual em dois arquivos de app/ (as de uma linha, como "buscar o cliente pelo
  código", não contam: repetir uma linha simples é normal);
- cada função compartilhada faz o que as cópias faziam: contrato com o nome do cliente, devoluções cobradas, lançamento de entrada no Caixa, última OS concluída da unidade,
  custo por categoria e a lista de OS com o custo.

Rodar com:
    python -m unittest tests.test_consultas_unicas
"""
import ast
import re
import sqlite3
import sys
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.manutencao import SQL_OS_COM_CUSTO, custos_por_categoria, ultima_manutencao_concluida
from app.utils import contar_devolucoes_cobradas, lancar_entrada_no_caixa, locacao_com_cliente

RAIZ = Path(__file__).resolve().parent.parent
TAMANHO_MINIMO = 70
EXCECOES = {}       # {texto da consulta: motivo}: vazio de propósito


def consultas_repetidas(raiz):
    """{consulta normalizada: [arquivos]} das consultas longas escritas iguais em 2 ou mais arquivos de app/ (a migração da planilha e o database.py ficam de fora)."""
    achadas = defaultdict(set)
    for p in sorted((raiz / "app").rglob("*.py")):
        if "migration" in p.as_posix() or p.name == "database.py":
            continue
        for no in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(no, ast.Constant) and isinstance(no.value, str) and re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE)\b", no.value, re.I):
                texto = re.sub(r"\s+", " ", no.value.strip())
                if len(texto) >= TAMANHO_MINIMO:
                    achadas[texto].add(p.relative_to(raiz).as_posix())
    return {t: sorted(a) for t, a in achadas.items() if len(a) >= 2}


class TestTrava(unittest.TestCase):
    def test_nenhuma_consulta_longa_se_repete_entre_arquivos(self):
        repetidas = {t: a for t, a in consultas_repetidas(RAIZ).items() if t not in EXCECOES}
        self.assertEqual(repetidas, {}, "consulta longa escrita igual em mais de um arquivo: faça uma função (ou uma constante de SQL) e use nos dois")

    def test_a_trava_enxerga_a_repeticao(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            app = Path(pasta) / "app"
            app.mkdir()
            consulta = "SELECT l.*, c.nome AS cliente_nome FROM locacoes l LEFT JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?"
            (app / "a.py").write_text(f'x = """{consulta}"""\n', encoding="utf-8")
            (app / "b.py").write_text(f'y = "{consulta}"\nz = "SELECT 1 FROM clientes WHERE id=?"\n', encoding="utf-8")
            (app / "c.py").write_text('z = "SELECT 1 FROM clientes WHERE id=?"\n', encoding="utf-8")
            achadas = consultas_repetidas(Path(pasta))
            self.assertEqual(list(achadas.values()), [["app/a.py", "app/b.py"]])             # a de uma linha, repetida, não conta


class _Base(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.addCleanup(self.conn.close)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        self.loc = self.conn.execute("INSERT INTO locacoes (cliente_id, numero_contrato, origem, data_evento) VALUES (?, 'C-1', 'sistema', '2026-09-01')", (self.cli,)).lastrowid


class TestContrato(_Base):
    def test_locacao_com_cliente(self):
        loc = locacao_com_cliente(self.conn, self.loc)
        self.assertEqual((loc["numero_contrato"], loc["cliente_nome"], loc["origem"]), ("C-1", "Maria Construções", "sistema"))
        self.assertIsNone(locacao_com_cliente(self.conn, 99999))

    def test_locacao_sem_cliente_vem_com_nome_vazio(self):
        sem = self.conn.execute("INSERT INTO locacoes (numero_contrato, origem, data_evento) VALUES ('C-2', 'sistema', '2026-09-01')").lastrowid
        self.assertIsNone(locacao_com_cliente(self.conn, sem)["cliente_nome"])

    def test_so_devolucao_parcial_e_total_contam_como_cobradas(self):
        for tipo, numero in (("remessa", "R-1"), ("devolucao_parcial", "R-2"), ("devolucao_total", "R-3"), ("troca_parcial", "R-4"), ("assistencia_tecnica", "R-5")):
            self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-10T10:00')", (self.loc, tipo, numero))
        self.assertEqual(contar_devolucoes_cobradas(self.conn, self.loc), 2)
        self.assertEqual(contar_devolucoes_cobradas(self.conn, 99999), 0)


class TestCaixa(_Base):
    def test_lancar_entrada_no_caixa(self):
        conta = self.conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento) VALUES (?, 'Parcela', 100, '2026-10-01')", (self.cli,)).lastrowid
        lancar_entrada_no_caixa(self.conn, 40.0, "2026-10-02 09:30:00", "Parcela", "pix", "admin", self.cli, conta)
        lancar_entrada_no_caixa(self.conn, 10.0, None, "Sem data", None, None, self.cli, conta)
        a, b = self.conn.execute("SELECT * FROM movimentacoes ORDER BY id").fetchall()
        self.assertEqual((a["tipo"], a["valor"], a["data"], a["categoria"], a["descricao"], a["forma_pagamento"], a["responsavel"]),
                         ("entrada", 40.0, "2026-10-02 09:30:00", "Locação", "Parcela", "pix", "admin"))
        self.assertEqual((a["relacionado_tipo"], a["relacionado_id"], a["conta_receber_id"]), ("cliente", self.cli, conta))
        self.assertRegex(b["data"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")                  # sem data: agora
        self.assertIsNone(b["forma_pagamento"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM movimentacoes WHERE valor=? AND conta_receber_id=?", (40.0, conta)).fetchone()[0], 1)


class TestManutencao(_Base):
    def setUp(self):
        super().setUp()
        self.equip = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao) VALUES ('Roçadeira', 'locacao', 'unitario')").lastrowid
        self.unid = self.conn.execute("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'B-1')", (self.equip,)).lastrowid

    def _os(self, numero, tipo, status, conclusao, abertura="2026-09-01"):
        return self.conn.execute(
            "INSERT INTO manutencao_os (numero, equipamento_id, unidade_id, tipo, status, data_abertura, data_conclusao) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (numero, self.equip, self.unid, tipo, status, abertura, conclusao)).lastrowid

    def test_ultima_manutencao_concluida_e_a_mais_recente_preventiva_ou_corretiva(self):
        self._os("OS-1", "preventiva", "concluida", "2026-08-01")
        segunda = self._os("OS-2", "corretiva", "concluida", "2026-09-05")
        self._os("OS-3", "inspecao", "concluida", "2026-09-20")             # inspeção não conta
        self._os("OS-4", "corretiva", "aberta", None)                       # aberta não conta
        self.assertEqual(ultima_manutencao_concluida(self.conn, self.unid)["id"], segunda)
        self.assertIsNone(ultima_manutencao_concluida(self.conn, 99999))

    def test_custos_por_categoria_traz_todas_as_categorias(self):
        from app.manutencao import CATEGORIAS_CUSTO
        os1 = self._os("OS-1", "corretiva", "concluida", "2026-09-05")
        self.conn.execute("INSERT INTO manutencao_custos (os_id, categoria, descricao, valor) VALUES (?, 'pecas', 'Correia', 30.10)", (os1,))
        self.conn.execute("INSERT INTO manutencao_custos (os_id, categoria, descricao, valor) VALUES (?, 'pecas', 'Rolamento', 20.20)", (os1,))
        self.conn.execute("INSERT INTO manutencao_custos (os_id, categoria, descricao, valor) VALUES (?, 'transporte', 'Frete', 15)", (os1,))
        r = custos_por_categoria(self.conn, "o.status != 'cancelada'", [])
        self.assertEqual(set(r), set(CATEGORIAS_CUSTO))
        self.assertEqual((r["pecas"], r["transporte"], r["mao_de_obra"]), (50.3, 15.0, 0.0))
        self.assertEqual(custos_por_categoria(self.conn, "o.id=?", [99999])["pecas"], 0.0)

    def test_lista_de_os_com_o_custo_total_de_cada_uma(self):
        os1 = self._os("OS-1", "corretiva", "concluida", "2026-09-05")
        os2 = self._os("OS-2", "preventiva", "aberta", None)
        self.conn.execute("INSERT INTO manutencao_custos (os_id, categoria, descricao, valor) VALUES (?, 'pecas', 'Correia', 30)", (os1,))
        self.conn.execute("INSERT INTO manutencao_custos (os_id, categoria, descricao, valor) VALUES (?, 'outros', 'Taxa', 12.5)", (os1,))
        linhas = {r["id"]: r for r in self.conn.execute(f"{SQL_OS_COM_CUSTO} WHERE o.status != 'cancelada' ORDER BY o.id DESC").fetchall()}
        self.assertEqual((linhas[os1]["custo_total"], linhas[os1]["equipamento_nome"]), (42.5, "Roçadeira"))
        self.assertEqual(linhas[os2]["custo_total"], 0)


if __name__ == "__main__":
    unittest.main()
