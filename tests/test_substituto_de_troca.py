"""Testes de app/routers/locacoes.py: uma Troca cria um item de contrato de verdade para o equipamento
que entra no lugar (_montar_movimentos/_criar_substitutos_de_troca) — sem isso, o substituto (sobretudo
um equipamento por quantidade, sem unidade cadastrada) não existia em canto nenhum do saldo do contrato
nem da disponibilidade do catálogo, e podia ser alugado de novo enquanto já estava com o cliente.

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
from app.routers.relatorios_devolucao import _criar_substitutos_de_troca, _montar_movimentos
from app.utils import calcular_saldo_locacao, calcular_uso_equipamentos


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq_cavalete = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Cavaletes', 'locacao', 'por_peca_dia', 5.0)"
        ).lastrowid
        self.eq_escora = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Escoras Metálicas', 'locacao', 'por_peca_dia', 5.5)"
        ).lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento,
                                     data_hora_inicio, data_devolucao_prevista)
               VALUES ('C-1', 'sistema', 'aberto', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00')"""
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) "
            "VALUES (?, ?, 'Cavaletes', 10)",
            (self.loc, self.eq_cavalete),
        ).lastrowid

    def _trocar(self, substituto_id, patrimonio_novo=""):
        return _montar_movimentos(
            self.conn, self.loc, None, "troca_parcial", "2026-09-10 10:00", "defeito",
            [self.item], [3], [""],
            [str(substituto_id) if substituto_id else ""], [""], [patrimonio_novo],
        )


class TestMontarMovimentosCriaSubstituto(Base):
    def test_troca_com_substituto_diferente_prepara_um_novo_item_de_contrato(self):
        erro, movimentos, valor_total, novos = self._trocar(self.eq_escora)
        self.assertIsNone(erro)
        self.assertEqual(len(novos), 1)
        self.assertEqual(novos[0]["equipamento_id"], self.eq_escora)
        self.assertEqual(novos[0]["descricao_original"], "Escoras Metálicas")
        self.assertEqual(novos[0]["quantidade"], 3)
        self.assertIsNotNone(novos[0]["precos_json"])
        # nada é gravado ainda — só depois de toda validação (ver _criar_substitutos_de_troca)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacao_itens").fetchone()[0], 1)

    def test_troca_sem_substituto_explicito_usa_o_mesmo_equipamento_do_item_original(self):
        erro, movimentos, valor_total, novos = self._trocar(None)
        self.assertIsNone(erro)
        self.assertEqual(novos[0]["equipamento_id"], self.eq_cavalete)

    def test_movimento_da_troca_continua_igual_a_antes(self):
        # a correção não deve mudar o que já era gravado no movimento em si
        erro, movimentos, valor_total, novos = self._trocar(self.eq_escora)
        self.assertEqual(movimentos[0]["item_id"], self.item)
        self.assertEqual(movimentos[0]["equipamento_substituto_id"], self.eq_escora)
        self.assertEqual(movimentos[0]["quantidade_substituta"], 3)
        self.assertEqual(valor_total, 0)  # troca não cobra automaticamente


class TestCriarSubstitutosDeTroca(Base):
    def test_substituto_criado_conta_no_saldo_do_proprio_contrato(self):
        _, _, _, novos = self._trocar(self.eq_escora)
        _criar_substitutos_de_troca(self.conn, self.loc, novos)
        itens, _ = calcular_saldo_locacao(self.conn, self.loc)
        escora = next(i for i in itens if i["equipamento_id"] == self.eq_escora)
        self.assertEqual((escora["contratado"], escora["devolvido"], escora["em_posse"]), (3, 0, 3))

    def test_substituto_criado_conta_na_disponibilidade_do_catalogo(self):
        # antes desta correção, calcular_uso_equipamentos nunca via esse equipamento em uso
        _, _, _, novos = self._trocar(self.eq_escora)
        self.assertEqual(calcular_uso_equipamentos(self.conn).get(self.eq_escora), None)  # antes de criar
        _criar_substitutos_de_troca(self.conn, self.loc, novos)
        self.assertEqual(calcular_uso_equipamentos(self.conn).get(self.eq_escora), 3)  # depois de criar

    def test_o_total_em_posse_do_contrato_nao_muda_so_de_item(self):
        # simula a troca completa (o item original perde 3 por "trocado" + o substituto ganha 3 de
        # contratado): o total em posse do contrato continua 10 — só passou a ser contado em duas
        # linhas em vez de uma, refletindo os dois equipamentos físicos que estão de fato com o cliente
        _, _, _, novos = self._trocar(self.eq_escora)
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) "
            "VALUES (?, 'troca_parcial', 'R-1', '2026-09-10 10:00')",
            (self.loc,),
        ).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, "
            "equipamento_substituto_id, quantidade_substituta) VALUES (?, ?, 3, ?, 3)",
            (rel, self.item, self.eq_escora),
        )
        _criar_substitutos_de_troca(self.conn, self.loc, novos)
        itens, total_em_posse = calcular_saldo_locacao(self.conn, self.loc)
        cavalete = next(i for i in itens if i["item_id"] == self.item)
        escora = next(i for i in itens if i["equipamento_id"] == self.eq_escora)
        self.assertEqual((cavalete["trocado"], cavalete["em_posse"]), (3, 7))
        self.assertEqual((escora["contratado"], escora["em_posse"]), (3, 3))
        self.assertEqual(total_em_posse, 10)


class TestTrocaTotalExigeSaldoZerado(Base):
    """"Total" é por item trocado (item tem 10 em posse) — ao contrário de "Devolução total", que é do
    contrato inteiro."""

    def _trocar_total(self, quantidade):
        return _montar_movimentos(
            self.conn, self.loc, None, "troca_total", "2026-09-10 10:00", "defeito",
            [self.item], [quantidade], [""], [str(self.eq_escora)], [""], [""],
        )

    def test_trocar_menos_do_que_esta_em_posse_e_recusado(self):
        erro, movimentos, valor_total, novos = self._trocar_total(3)  # item tem 10 em posse
        self.assertIsNotNone(erro)
        self.assertIn("ainda sobraria", erro)
        self.assertIn("Troca parcial", erro)

    def test_trocar_exatamente_o_que_esta_em_posse_e_aceito(self):
        erro, movimentos, valor_total, novos = self._trocar_total(10)
        self.assertIsNone(erro)
        self.assertEqual(len(novos), 1)

    def test_troca_parcial_nao_tem_essa_exigencia(self):
        erro, movimentos, valor_total, novos = _montar_movimentos(
            self.conn, self.loc, None, "troca_parcial", "2026-09-10 10:00", "defeito",
            [self.item], [3], [""], [str(self.eq_escora)], [""], [""],
        )
        self.assertIsNone(erro)


if __name__ == "__main__":
    unittest.main()
