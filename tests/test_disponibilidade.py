"""Testes do indicador "equipamentos disponíveis" do Dashboard e da regra de unidade
alugada (app/utils/: contar_equipamentos_disponiveis, patrimonios_em_posse,
status_atual_unidade). Roda sobre um banco SQLite em memória criado a partir de
app/schema.sql — nunca toca o banco real.

Regra: alugar peças NÃO desconta o equipamento; ele só deixa de ser disponível quando
tem unidades com nº de patrimônio cadastradas e todas estão alugadas (ou em manutenção).

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import manutencao as m
from app.database import SCHEMA_PATH
from app.utils import contar_equipamentos_disponiveis, patrimonios_em_posse, status_atual_unidade

HOJE = "2026-09-20"
_seq = count(1)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, status="disponivel", ativo=1, tipo_negocio="locacao"):
    return conn.execute(
        "INSERT INTO equipamentos (nome, tipo_negocio, status, ativo) VALUES (?, ?, ?, ?)",
        (nome, tipo_negocio, status, ativo),
    ).lastrowid


def _unidade(conn, equip_id, patrimonio, ativo=1):
    return conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, ativo) VALUES (?, ?, ?)",
        (equip_id, patrimonio, ativo),
    ).lastrowid


def _contrato(conn, itens, status="aberto"):
    """itens: lista de (equipamento_id, quantidade, patrimonio_ou_None). Retorna (locacao_id, [item_ids])."""
    n = next(_seq)
    cliente = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    loc = conn.execute(
        "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, ?, 'sistema', ?)",
        (cliente, f"C-{n}", status),
    ).lastrowid
    ids = [
        conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle)
               VALUES (?, ?, 'item', ?, ?)""",
            (loc, equip_id, qtd, patrimonio),
        ).lastrowid
        for equip_id, qtd, patrimonio in itens
    ]
    return loc, ids


def _movimentar(conn, locacao_id, item_id, quantidade, tipo="devolucao_parcial"):
    rel = conn.execute(
        "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-19 10:00')",
        (locacao_id, tipo, f"R-{next(_seq)}"),
    ).lastrowid
    conn.execute(
        "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)",
        (rel, item_id, quantidade),
    )


class TestEquipamentosDisponiveis(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_sem_locacao_tudo_disponivel(self):
        _equip(self.conn, "Cavalete")
        _equip(self.conn, "Roçadeira")
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (2, 2))

    def test_alugar_pecas_de_equipamento_sem_patrimonio_nao_desconta(self):
        # o caso reportado: 1 compactador alugado e o painel mostrava 39/40
        compactador = _equip(self.conn, "Compactador de Solo")
        _equip(self.conn, "Roçadeira")
        _contrato(self.conn, [(compactador, 1, None)])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (2, 2))

    def test_muitas_pecas_alugadas_sem_patrimonio_continua_disponivel(self):
        cavalete = _equip(self.conn, "Cavalete")
        _contrato(self.conn, [(cavalete, 500, None)])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))

    def test_unidades_so_descontam_quando_todas_estao_alugadas(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1")
        _unidade(self.conn, roçadeira, "B-2")
        _unidade(self.conn, roçadeira, "B-3")
        # 1 de 3 alugada: ainda disponível
        _contrato(self.conn, [(roçadeira, 1, "B-1")])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))
        # 2 de 3: ainda disponível
        _contrato(self.conn, [(roçadeira, 1, "B-2")])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))
        # 3 de 3: agora sim, desconta
        _contrato(self.conn, [(roçadeira, 1, "B-3")])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))

    def test_devolver_uma_unidade_devolve_o_equipamento_a_contagem(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1")
        _unidade(self.conn, roçadeira, "B-2")
        loc, (item1, item2) = _contrato(self.conn, [(roçadeira, 1, "B-1"), (roçadeira, 1, "B-2")])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))
        # devolução parcial da B-1: o contrato segue aberto (B-2 ainda com o cliente)
        _movimentar(self.conn, loc, item1, 1)
        self.assertEqual(patrimonios_em_posse(self.conn), {"B-2"})
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))

    def test_contrato_encerrado_nao_ocupa_unidade(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1")
        loc, (item,) = _contrato(self.conn, [(roçadeira, 1, "B-1")], status="encerrado")
        _movimentar(self.conn, loc, item, 1, "devolucao_total")        # encerrado de verdade: a devolução foi lançada e nada ficou com o cliente
        self.assertEqual(patrimonios_em_posse(self.conn), set())
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))

    def test_contrato_nao_devolvido_continua_ocupando_a_unidade(self):
        # encerrado à mão com a unidade ainda fora (Não devolvido): ela não voltou, então não está disponível (decisão do dono, 12/10/2026)
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1")
        _contrato(self.conn, [(roçadeira, 1, "B-1")], status="encerrado")
        self.assertEqual(patrimonios_em_posse(self.conn), {"B-1"})
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))

    def test_unidade_inativa_nao_conta_como_unidade(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1")
        _unidade(self.conn, roçadeira, "B-2", ativo=0)  # aposentada: não pode segurar o equipamento
        _contrato(self.conn, [(roçadeira, 1, "B-1")])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))

    def test_equipamento_so_com_unidades_inativas_se_comporta_como_sem_unidades(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, roçadeira, "B-1", ativo=0)
        _contrato(self.conn, [(roçadeira, 1, None)])
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))

    def test_status_manual_e_inativo(self):
        _equip(self.conn, "Disponível")
        _equip(self.conn, "Indisponível", status="indisponivel")
        _equip(self.conn, "Inativo", status="inativo", ativo=0)   # fora do catálogo: nem entra no total
        _equip(self.conn, "Produto de venda", tipo_negocio="venda")  # venda não é frota
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 2))

    def test_status_manual_alugado_ou_manutencao_e_ignorado(self):
        # "alugado" e "em manutenção" deixaram de ser status digitados: são sempre calculados (uso e OS)
        _equip(self.conn, "Legado alugado", status="alugado")
        _equip(self.conn, "Legado manutenção", status="manutencao")
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (2, 2))

    def test_disponivel_nunca_passa_do_total(self):
        _equip(self.conn, "Equipamento desativado", ativo=0)
        _equip(self.conn, "Normal")
        disponiveis, total = contar_equipamentos_disponiveis(self.conn)
        self.assertLessEqual(disponiveis, total)
        self.assertEqual((disponiveis, total), (1, 1))

    def test_unidades_ocupadas_por_aluguel_e_manutencao_desconta(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        u1 = _unidade(self.conn, roçadeira, "B-1")
        _unidade(self.conn, roçadeira, "B-2")
        _contrato(self.conn, [(roçadeira, 1, "B-2")])
        # B-2 alugada, B-1 livre -> disponível
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))
        # B-1 vai para manutenção: nenhuma unidade livre -> desconta
        erro, _ = m.criar_os(self.conn, roçadeira, "corretiva", unidade_id=u1, problema="Motor queimado", hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))

    def test_uma_unidade_em_manutencao_outra_livre_continua_disponivel(self):
        roçadeira = _equip(self.conn, "Roçadeira")
        u1 = _unidade(self.conn, roçadeira, "B-1")
        _unidade(self.conn, roçadeira, "B-2")
        erro, _ = m.criar_os(self.conn, roçadeira, "corretiva", unidade_id=u1, problema="Correia", hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (1, 1))

    def test_manutencao_de_equipamento_sem_unidades_para_o_equipamento_todo(self):
        cavalete = _equip(self.conn, "Cavalete")
        erro, _ = m.criar_os(self.conn, cavalete, "corretiva", problema="Lote com defeito", hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(contar_equipamentos_disponiveis(self.conn), (0, 1))


class TestStatusAtualUnidade(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, self.eq, "B-1")

    def test_unidade_com_cliente(self):
        loc, _ = _contrato(self.conn, [(self.eq, 1, "B-1")])
        atual = status_atual_unidade(self.conn, "B-1")
        self.assertIsNotNone(atual)
        self.assertEqual(atual["locacao_id"], loc)
        self.assertEqual(atual["cliente_nome"].startswith("Cliente"), True)

    def test_unidade_livre(self):
        self.assertIsNone(status_atual_unidade(self.conn, "B-1"))

    def test_unidade_devolvida_com_contrato_ainda_aberto(self):
        loc, (item, _outro) = _contrato(self.conn, [(self.eq, 1, "B-1"), (self.eq, 1, None)])
        self.assertIsNotNone(status_atual_unidade(self.conn, "B-1"))
        _movimentar(self.conn, loc, item, 1)
        self.assertIsNone(status_atual_unidade(self.conn, "B-1"))

    def test_unidade_em_assistencia_tecnica_continua_com_o_cliente(self):
        # decisão do dono (10/11/2026): o técnico conserta na obra, a unidade não sai de lá (só a devolução e a troca a tiram)
        loc, (item,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _movimentar(self.conn, loc, item, 1, tipo="assistencia_tecnica")
        self.assertEqual(status_atual_unidade(self.conn, "B-1")["locacao_id"], loc)

    def test_unidade_alugada_de_novo_apos_devolucao_volta_a_constar(self):
        loc1, (item1,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _movimentar(self.conn, loc1, item1, 1, tipo="devolucao_total")
        self.assertIsNone(status_atual_unidade(self.conn, "B-1"))
        loc2, _ = _contrato(self.conn, [(self.eq, 1, "B-1")])
        self.assertEqual(status_atual_unidade(self.conn, "B-1")["locacao_id"], loc2)


if __name__ == "__main__":
    unittest.main()
