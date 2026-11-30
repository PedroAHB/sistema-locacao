"""Testes do cliente com restrição (app/utils/: verificar_restricao_do_cliente) e do relatório
"Locações por período" (app/routers/relatorios.py: linhas_locacoes_periodo), que deve seguir as mesmas
regras da lista de Locações. Roda sobre um banco SQLite em memória criado a partir de app/schema.sql —
nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers.relatorios import linhas_locacoes_periodo
from app.utils import verificar_restricao_do_cliente


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestRestricaoDoCliente(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.livre = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente Livre')").lastrowid
        self.restrito = self.conn.execute(
            "INSERT INTO clientes (nome, restricao, restricao_motivo, ativo) VALUES ('Cliente Restrito', 1, 'não pagou o contrato 123', 0)"
        ).lastrowid

    def test_cliente_sem_restricao_passa_direto(self):
        self.assertEqual(verificar_restricao_do_cliente(self.conn, self.livre), (None, None))

    def test_cliente_inexistente_nao_e_barrado_aqui(self):
        # a existência do cliente é conferida antes, pela rota
        self.assertEqual(verificar_restricao_do_cliente(self.conn, 99999), (None, None))

    def test_restrito_sem_autorizacao_e_recusado_citando_o_motivo(self):
        erro, excecao = verificar_restricao_do_cliente(self.conn, self.restrito)
        self.assertIsNone(excecao)
        self.assertIn("Cliente Restrito", erro)
        self.assertIn("não pagou o contrato 123", erro)

    def test_autorizado_mas_sem_motivo_e_recusado(self):
        for motivo in ("", "   ", "ok"):
            erro, excecao = verificar_restricao_do_cliente(self.conn, self.restrito, True, motivo, "admin")
            self.assertIsNotNone(erro, motivo)
            self.assertIsNone(excecao)

    def test_motivo_sem_marcar_a_autorizacao_e_recusado(self):
        erro, excecao = verificar_restricao_do_cliente(self.conn, self.restrito, False, "Cliente pagou à vista adiantado", "admin")
        self.assertIsNotNone(erro)
        self.assertIsNone(excecao)

    def test_excecao_autorizada_fica_registrada(self):
        erro, excecao = verificar_restricao_do_cliente(
            self.conn, self.restrito, True, "  Pagou o débito antigo, liberado pela diretoria ", "admin"
        )
        self.assertIsNone(erro)
        self.assertEqual((excecao["por"], excecao["motivo"]), ("admin", "Pagou o débito antigo, liberado pela diretoria"))
        self.assertRegex(excecao["em"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_usuario_desconhecido_vira_traco(self):
        _, excecao = verificar_restricao_do_cliente(self.conn, self.restrito, True, "Liberado pela diretoria", None)
        self.assertEqual(excecao["por"], "—")

    def test_restricao_aparece_em_qualquer_cliente_com_a_marca(self):
        # a marca "restricao" vale mesmo com o cliente ativo (a busca esconde só quem está inativo)
        self.conn.execute("UPDATE clientes SET ativo=1 WHERE id=?", (self.restrito,))
        erro, _ = verificar_restricao_do_cliente(self.conn, self.restrito)
        self.assertIsNotNone(erro)


class TestRelatorioLocacoesPorPeriodo(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid

    def _sistema(self, numero, status="aberto", valor=100.0, prazo="2099-12-31 10:00", evento="2026-09-10"):
        return self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, numero_sistema, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, 'LOC-000001', 'sistema', ?, 'pendente', ?, ?, ?, ?, ?)""",
            (self.cli, numero, status, evento, evento + " 08:00", prazo, valor, valor),
        ).lastrowid

    def test_numero_do_contrato_do_sistema_aparece(self):
        self._sistema("2026-0458")
        linhas = linhas_locacoes_periodo(self.conn)
        self.assertEqual(linhas[0][2], "2026-0458")  # antes saía "—" (só olhava o número original da planilha)

    def test_numero_original_da_planilha_continua_valendo(self):
        self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_operacional, status_financeiro, data_evento) "
            "VALUES (?, 'M-77', 'migrado', 'encerrado', 'pago', '2020-01-05')", (self.cli,))
        self.assertEqual(linhas_locacoes_periodo(self.conn)[0][2], "M-77")

    def test_status_e_financeiro_por_extenso(self):
        self._sistema("A-1")
        _, _, _, situacao, financeiro, _ = linhas_locacoes_periodo(self.conn)[0]
        self.assertEqual((situacao, financeiro), ("Em andamento", "Pendente"))

    def test_status_segue_a_definicao_unica_do_contrato(self):
        # prazo vencido e equipamento com o cliente: "Pendente de devolução", não "aberto"
        loc = self._sistema("A-2", prazo="2020-01-01 10:00")
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Item', 2)", (loc,))
        self.assertEqual(linhas_locacoes_periodo(self.conn)[0][3], "Pendente de devolução")

    def test_encerrado_mostra_o_valor_realizado_e_nao_o_bruto(self):
        loc = self._sistema("A-3", status="encerrado", valor=100.0)
        item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 100)", (loc,)
        ).lastrowid
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R-1', '2026-09-12 10:00')",
            (loc,)).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, 80)", (rel, item))
        linha = linhas_locacoes_periodo(self.conn)[0]
        self.assertEqual((linha[3], linha[5]), ("Devolvido", 80.0))  # o total assinado era 100, o realizado 80

    def test_locacao_antiga_sem_valor_fica_sem_valor(self):
        self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_operacional, status_financeiro, data_evento) "
            "VALUES (?, 'M-1', 'migrado', 'encerrado', 'nao_aplicavel', '2019-03-02')", (self.cli,))
        self.assertIsNone(linhas_locacoes_periodo(self.conn)[0][5])

    def test_filtro_de_periodo_e_ordem_mais_recente_primeiro(self):
        self._sistema("V-1", evento="2026-08-01")
        self._sistema("V-2", evento="2026-09-01")
        self._sistema("V-3", evento="2026-10-01")
        self.assertEqual([l[2] for l in linhas_locacoes_periodo(self.conn)], ["V-3", "V-2", "V-1"])
        self.assertEqual([l[2] for l in linhas_locacoes_periodo(self.conn, "2026-08-15", "2026-09-30")], ["V-2"])

    def test_data_no_formato_da_tela(self):
        self._sistema("D-1", evento="2026-09-10")
        self.assertEqual(linhas_locacoes_periodo(self.conn)[0][0], "10/09/2026")


if __name__ == "__main__":
    unittest.main()
