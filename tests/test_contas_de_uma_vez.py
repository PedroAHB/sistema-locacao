"""As contas do histórico inteiro feitas uma vez só (app/database.py: lembrar e ate_alguem_gravar; app/utils: SQL_SALDOS e contratos_em_lote): dão sempre o mesmo que a conta de um contrato por
vez, e o que ficou guardado é refeito assim que alguém grava."""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import database as db
from app.dinheiro import centavos, centavos_sql
from app.utils import contas_do_contrato
from app.utils import MINIMO_PARA_O_LOTE, SQL_SALDOS, calcular_saldo_locacao, contratos_em_lote, status_do_contrato, status_efetivo_sql, valor_exibicao_locacao, valor_realizado_do_contrato, valores_de_exibicao

TIPOS = ("devolucao_parcial", "devolucao_total", "troca_parcial", "remessa", "assistencia_tecnica")


class TestContasDeUmaVez(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.antes = db.DB_PATH, db.DATA_DIR
        db.DATA_DIR = Path(self.pasta.name)
        db.DB_PATH = db.DATA_DIR / "locacao.db"
        db.esvaziar_reserva()
        self.lista, self.marca = db.iniciar_controle_de_conexoes()
        conn = db.get_connection()
        conn.executescript(db.SCHEMA_PATH.read_text(encoding="utf-8"))
        sorte = random.Random(7)
        conn.execute("INSERT INTO equipamentos (nome, preco_diaria, preco_semana, preco_quinzena, preco_mes) VALUES ('Betoneira', 40.1, 150.35, 250, 400)")
        for i in range(MINIMO_PARA_O_LOTE + 100):
            loc = conn.execute(
                """INSERT INTO locacoes (numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original,
                                         equipamento_nao_devolvido) VALUES (?, ?, ?, 'pendente', '2026-01-01', '2026-01-01 08:00', ?, 100, 100, ?)""",
                (f"C-{i}", sorte.choice(["sistema"] * 5 + ["migrado"]), sorte.choice(["aberto", "aberto", "encerrado"]), sorte.choice(["2026-01-08 08:00", "2999-01-08 08:00"]),
                 sorte.choice([0, 1]))).lastrowid
            itens = [conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario) VALUES (?, 1, 'Betoneira', ?, ?, 40.1)",
                                  (loc, sorte.randint(1, 5), sorte.choice(["diaria", "semana", "mes"]))).lastrowid for _ in range(sorte.randint(0, 3))]
            for n in range(sorte.choice([0, 0, 1, 2, 3])):
                rel = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, com_defeito) VALUES (?, ?, ?, ?, ?)",
                                   (loc, sorte.choice(TIPOS), f"R-{i}-{n}", f"2026-01-{n + 3:02d} 09:00", sorte.choice([0, 0, 1]))).lastrowid
                for item in itens:
                    if sorte.random() < 0.7:
                        conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)", (rel, item, sorte.randint(1, 3)))
        conn.commit()
        conn.close()
        self.conn = db.get_connection()

    def tearDown(self):
        self.conn.close()
        db.encerrar_controle_de_conexoes(self.lista, self.marca)
        db.esvaziar_reserva()
        db.DB_PATH, db.DATA_DIR = self.antes
        self.pasta.cleanup()

    def _ids(self):
        return [r["id"] for r in self.conn.execute("SELECT id FROM locacoes ORDER BY id")]

    def test_a_situacao_pelas_somas_prontas_e_a_mesma_de_cada_contrato(self):
        de_uma_vez = {r["id"]: r["situacao"] for r in self.conn.execute(
            f"WITH {SQL_SALDOS} SELECT l.id, ({status_efetivo_sql('l', 's')}) AS situacao FROM locacoes l LEFT JOIN saldos s ON s.locacao_id = l.id")}
        self.assertEqual(de_uma_vez, {i: status_do_contrato(self.conn, i) for i in self._ids()})
        self.assertGreater(len(set(de_uma_vez.values())), 4)               # os dados passam por quase todas as situações

    def test_em_lote_o_saldo_e_o_realizado_sao_os_mesmos(self):
        ids = self._ids()
        contas = lambda: [(calcular_saldo_locacao(self.conn, i), valor_realizado_do_contrato(self.conn, i)) for i in ids]
        um_por_vez = contas()
        with contratos_em_lote(self.conn, len(ids), com_o_contrato=True):
            self.assertEqual(contas(), um_por_vez)
        self.assertNotIn("lote", self.conn.memoria)

    def test_o_valor_mostrado_de_todos_e_o_mesmo_de_cada_contrato(self):
        self.conn.execute("UPDATE relatorio_movimentacoes SET valor_calculado = id * 7.31")
        self.conn.execute("UPDATE relatorios_devolucao SET valor_manual = 12.34 WHERE id % 5 = 0")
        self.conn.commit()
        locacoes = self.conn.execute("SELECT * FROM locacoes").fetchall()
        um_por_vez = {l["id"]: valor_exibicao_locacao(self.conn, l) for l in locacoes}
        for minimo in (contas_do_contrato.MINIMO_PARA_LER_TODOS, 1):           # lendo só os relatórios destes contratos, e lendo os de todos
            with mock.patch.object(contas_do_contrato, "MINIMO_PARA_LER_TODOS", minimo):
                self.assertEqual(valores_de_exibicao(self.conn, locacoes), um_por_vez)

    def test_o_que_ficou_guardado_e_refeito_quando_alguem_grava(self):
        vezes = []

        @db.ate_alguem_gravar
        def total(conn, vezes_mais=1):
            vezes.append(1)
            return conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0] * vezes_mais

        antes = total(self.conn)
        self.assertEqual((total(self.conn), len(vezes)), (antes, 1))
        self.assertEqual((total(self.conn, vezes_mais=2), len(vezes)), (antes * 2, 2))
        outra = db.get_connection()
        outra.execute("INSERT INTO locacoes (numero_contrato, origem, data_evento) VALUES ('NOVO', 'sistema', '2026-01-01')")
        outra.commit()
        outra.close()
        self.assertEqual(total(self.conn), antes + 1)
        self.conn.execute("DELETE FROM locacoes WHERE numero_contrato = 'NOVO'")            # gravação deste mesmo pedido, ainda sem commit
        self.assertEqual(total(self.conn), antes)
        self.conn.rollback()
        self.assertEqual(total(self.conn), antes + 1)

    def test_os_centavos_do_banco_e_do_python_sao_os_mesmos(self):
        valores = [n / 100 for n in range(-2000, 2000)] + [n / 100 for n in range(10 ** 9, 10 ** 9 + 2000)]
        for valor in valores:
            self.assertEqual(self.conn.execute(f"SELECT {centavos_sql('?')}", (valor,)).fetchone()[0], centavos(valor), valor)


if __name__ == "__main__":
    unittest.main()
