"""Testes do estoque com contrato "Não devolvido" (decisão do dono em 12/10/2026, depois do ensaio de 60 dias).

- A peça de um contrato marcado como Não devolvido (encerrado à mão com equipamento ainda com o cliente) NÃO voltou: continua contando como "em uso" na lista de Equipamentos e na
  Calculadora, no mesmo número do relatório "Equipamentos em campo". Antes, só os contratos abertos contavam e essas peças apareciam como disponíveis.
- A unidade com patrimônio desse contrato continua ocupada (não dá para alugar o mesmo patrimônio a outro cliente), e a unidade entregue como substituta numa troca também.
- Quando a devolução é lançada e nada mais fica com o cliente, o contrato vira Encerrado e as peças voltam a contar como livres.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_estoque_com_contrato_nao_devolvido
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import (
    calcular_uso_equipamentos, ids_dos_contratos_nao_devolvidos, mapa_patrimonios_em_posse, situacao_equipamentos, status_do_contrato, unidades_para_selecao,
    validar_patrimonios,
)

_seq = count(1)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, quantidade_total=None):
    return conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, status, ativo, quantidade_total) VALUES (?, 'locacao', 'disponivel', 1, ?)", (nome, quantidade_total)).lastrowid


def _unidade(conn, equip_id, patrimonio):
    return conn.execute("INSERT INTO equipamento_unidades (equipamento_id, patrimonio, ativo) VALUES (?, ?, 1)", (equip_id, patrimonio)).lastrowid


def _contrato(conn, itens, status="aberto"):
    """itens: [(equipamento_id, quantidade, patrimonio_ou_None)]. Retorna (locacao_id, [item_ids]). Contrato do sistema, sem relatório nenhum."""
    n = next(_seq)
    cliente = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    loc = conn.execute("INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, ?, 'sistema', ?)", (cliente, f"C-{n}", status)).lastrowid
    ids = [conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle) VALUES (?, ?, 'item', ?, ?)",
                        (loc, eq, qtd, patrimonio)).lastrowid for eq, qtd, patrimonio in itens]
    return loc, ids


def _relatorio(conn, loc, item, quantidade, tipo, retirado=None, novo=None):
    rel = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-19 10:00')", (loc, tipo, f"R-{next(_seq)}")).lastrowid
    conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, patrimonio_retirado, patrimonio_novo) VALUES (?, ?, ?, ?, ?)",
                 (rel, item, quantidade, retirado, novo))
    return rel


class TestUsoComContratoNaoDevolvido(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_a_peca_do_contrato_nao_devolvido_continua_em_uso(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        loc, _ = _contrato(self.conn, [(e, 4, None)], status="encerrado")             # encerrado à mão com 4 peças fora
        self.assertEqual(status_do_contrato(self.conn, loc), "nao_devolvido")
        self.assertEqual(calcular_uso_equipamentos(self.conn), {e: 4})
        info = situacao_equipamentos(self.conn)[e]
        self.assertEqual((info["situacao"], info["em_uso"]), ("parcial", 4))

    def test_aberto_e_nao_devolvido_somam(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        _contrato(self.conn, [(e, 3, None)])
        _contrato(self.conn, [(e, 4, None)], status="encerrado")
        self.assertEqual(calcular_uso_equipamentos(self.conn), {e: 7})

    def test_o_tudo_devolvido_nao_conta(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        loc, (item,) = _contrato(self.conn, [(e, 4, None)], status="encerrado")
        _relatorio(self.conn, loc, item, 4, "devolucao_total")
        self.assertEqual(status_do_contrato(self.conn, loc), "encerrado")
        self.assertEqual(calcular_uso_equipamentos(self.conn), {})
        self.assertEqual(ids_dos_contratos_nao_devolvidos(self.conn), [])

    def test_devolver_o_que_faltava_libera_as_pecas(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        loc, (item,) = _contrato(self.conn, [(e, 4, None)], status="encerrado")
        _relatorio(self.conn, loc, item, 3, "devolucao_parcial")
        self.assertEqual(calcular_uso_equipamentos(self.conn), {e: 1})                 # só a peça que ficou fora
        _relatorio(self.conn, loc, item, 1, "devolucao_parcial")
        self.assertEqual(calcular_uso_equipamentos(self.conn), {})

    def test_editar_o_contrato_tira_ele_da_soma(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        loc, _ = _contrato(self.conn, [(e, 4, None)], status="encerrado")
        self.assertEqual(calcular_uso_equipamentos(self.conn, excluir_locacao_id=loc), {})

    def test_contrato_migrado_encerrado_nao_entra(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=10)
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Antigo')").lastrowid
        loc = self.conn.execute("INSERT INTO locacoes (cliente_id, origem, status_operacional, equipamento_nao_devolvido) VALUES (?, 'migrado', 'encerrado', 1)", (cliente,)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'item', 5)", (loc, e))
        self.assertEqual(calcular_uso_equipamentos(self.conn), {})                      # a planilha antiga nunca registrou a volta: não vira estoque fora


class TestUnidadesComContratoNaoDevolvido(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_a_unidade_do_contrato_nao_devolvido_continua_ocupada(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        loc, _ = _contrato(self.conn, [(e, 1, "B-1")], status="encerrado")
        self.assertIn("B-1", mapa_patrimonios_em_posse(self.conn))
        self.assertEqual(mapa_patrimonios_em_posse(self.conn)["B-1"]["locacao_id"], loc)
        unidade = unidades_para_selecao(self.conn)[e][0]
        self.assertFalse(unidade["livre"])
        self.assertIn("com o cliente", unidade["motivo"])
        erro = validar_patrimonios(self.conn, [{"equipamento_id": e, "numero": "B-1", "quantidade": 1}])
        self.assertIsNotNone(erro)
        self.assertIn("já está com o cliente", erro)
        self.assertEqual(situacao_equipamentos(self.conn)[e]["situacao"], "alugado")   # a única unidade está fora

    def test_unidade_devolvida_do_contrato_nao_devolvido_fica_livre(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        loc, (item_a, item_b) = _contrato(self.conn, [(e, 1, "B-1"), (e, 1, "B-2")], status="encerrado")
        _relatorio(self.conn, loc, item_a, 1, "devolucao_parcial")                    # a B-1 voltou; a B-2 não
        mapa = mapa_patrimonios_em_posse(self.conn)
        self.assertNotIn("B-1", mapa)
        self.assertIn("B-2", mapa)

    def test_a_substituta_da_troca_fica_com_o_cliente_enquanto_o_contrato_tem_peca_fora(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        outro = _equip(self.conn, "Cavalete", quantidade_total=20)
        loc, (item_b, item_a) = _contrato(self.conn, [(e, 1, "B-1"), (outro, 2, None)], status="encerrado")
        _relatorio(self.conn, loc, item_b, 1, "troca_parcial", retirado="B-1", novo="B-2")      # a B-1 saiu e a B-2 foi no lugar dela
        self.assertEqual(status_do_contrato(self.conn, loc), "nao_devolvido")             # os 2 cavaletes ficaram fora
        mapa = mapa_patrimonios_em_posse(self.conn)
        self.assertIn("B-2", mapa)
        self.assertNotIn("B-1", mapa)
        # quando os cavaletes voltam, o contrato fecha e a substituta é considerada de volta (a regra de sempre)
        _relatorio(self.conn, loc, item_a, 2, "devolucao_total")
        self.assertEqual(status_do_contrato(self.conn, loc), "encerrado")
        self.assertNotIn("B-2", mapa_patrimonios_em_posse(self.conn))


if __name__ == "__main__":
    unittest.main()
