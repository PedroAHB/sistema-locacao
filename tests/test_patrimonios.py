"""Testes da situação calculada dos equipamentos e da validação dos números de patrimônio
(app/utils/: situacao_equipamentos, mapa_patrimonios_em_posse, unidades_para_selecao,
validar_patrimonios). Roda sobre um banco SQLite em memória criado a partir de app/schema.sql —
nunca toca o banco real.

Regras:
- a situação do equipamento (disponível, parcial, alugado, em manutenção) é sempre calculada do uso
  e das ordens de serviço — só "indisponível" e "inativo" são escolhidos à mão;
- o patrimônio de um contrato é uma unidade cadastrada, livre e do equipamento certo: a mesma unidade
  não fica em dois contratos abertos, e a unidade entregue como substituta numa troca passa a estar
  com o cliente.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import manutencao as m
from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.routers.calculadora import linhas_para_validar_patrimonio
from app.utils import (
    mapa_patrimonios_em_posse, situacao_equipamentos, unidades_para_selecao, validar_patrimonios,
)

HOJE = "2026-09-20"
_seq = count(1)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, status="disponivel", ativo=1, quantidade_total=None):
    return conn.execute(
        "INSERT INTO equipamentos (nome, tipo_negocio, status, ativo, quantidade_total) VALUES (?, 'locacao', ?, ?, ?)",
        (nome, status, ativo, quantidade_total),
    ).lastrowid


def _unidade(conn, equip_id, patrimonio, ativo=1):
    return conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, ativo) VALUES (?, ?, ?)",
        (equip_id, patrimonio, ativo),
    ).lastrowid


def _contrato(conn, itens, status="aberto", cliente=None):
    """itens: lista de (equipamento_id, quantidade, patrimonio_ou_None). Retorna (locacao_id, [item_ids])."""
    n = next(_seq)
    cliente_id = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (cliente or f"Cliente {n}",)).lastrowid
    loc = conn.execute(
        "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, ?, 'sistema', ?)",
        (cliente_id, f"C-{n}", status),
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


def _relatorio(conn, locacao_id, item_id, quantidade, tipo, retirado=None, novo=None):
    rel = conn.execute(
        "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-19 10:00')",
        (locacao_id, tipo, f"R-{next(_seq)}"),
    ).lastrowid
    conn.execute(
        """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, patrimonio_retirado, patrimonio_novo)
           VALUES (?, ?, ?, ?, ?)""",
        (rel, item_id, quantidade, retirado, novo),
    )
    return rel


def _situacao(conn, equip_id):
    return situacao_equipamentos(conn)[equip_id]["situacao"]


class TestSituacaoDoEquipamento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_sem_uso_e_disponivel(self):
        e = _equip(self.conn, "Cavalete")
        self.assertEqual(_situacao(self.conn, e), "disponivel")

    def test_sem_unidades_e_sem_quantidade_total_com_pecas_em_uso_e_parcial(self):
        e = _equip(self.conn, "Cavalete")
        _contrato(self.conn, [(e, 30, None)])
        info = situacao_equipamentos(self.conn)[e]
        self.assertEqual((info["situacao"], info["em_uso"]), ("parcial", 30))

    def test_sem_unidades_com_quantidade_total_tudo_em_uso_e_alugado(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=40)
        _contrato(self.conn, [(e, 25, None)])
        self.assertEqual(_situacao(self.conn, e), "parcial")
        _contrato(self.conn, [(e, 15, None)])
        self.assertEqual(_situacao(self.conn, e), "alugado")

    def test_peca_devolvida_volta_a_ficar_disponivel(self):
        e = _equip(self.conn, "Cavalete")
        loc, (item,) = _contrato(self.conn, [(e, 30, None)])
        _relatorio(self.conn, loc, item, 30, "devolucao_total")
        self.assertEqual(_situacao(self.conn, e), "disponivel")

    def test_com_unidades_uma_alugada_de_duas_e_parcial(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        self.assertEqual(_situacao(self.conn, e), "disponivel")
        _contrato(self.conn, [(e, 1, "B-1")])
        info = situacao_equipamentos(self.conn)[e]
        self.assertEqual((info["situacao"], info["unidades"], info["unidades_alugadas"], info["unidades_livres"]), ("parcial", 2, 1, 1))

    def test_com_unidades_todas_alugadas_e_alugado(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        _contrato(self.conn, [(e, 1, "B-1")])
        _contrato(self.conn, [(e, 1, "B-2")])
        self.assertEqual(_situacao(self.conn, e), "alugado")

    def test_unidade_em_manutencao_e_outra_livre_e_parcial(self):
        e = _equip(self.conn, "Roçadeira")
        u1 = _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        m.criar_os(self.conn, e, "corretiva", unidade_id=u1, problema="Correia", hoje=HOJE)
        self.assertEqual(_situacao(self.conn, e), "parcial")

    def test_unidade_em_manutencao_e_outra_alugada_e_alugado(self):
        e = _equip(self.conn, "Roçadeira")
        u1 = _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        m.criar_os(self.conn, e, "corretiva", unidade_id=u1, problema="Correia", hoje=HOJE)
        _contrato(self.conn, [(e, 1, "B-2")])
        self.assertEqual(_situacao(self.conn, e), "alugado")

    def test_todas_as_unidades_paradas_por_os(self):
        e = _equip(self.conn, "Roçadeira")
        u1 = _unidade(self.conn, e, "B-1")
        u2 = _unidade(self.conn, e, "B-2")
        _, os1 = m.criar_os(self.conn, e, "corretiva", unidade_id=u1, problema="Correia", hoje=HOJE)
        m.criar_os(self.conn, e, "corretiva", unidade_id=u2, problema="Motor", hoje=HOJE)
        # OS recém-aberta: aguardando manutenção; assim que uma entra em manutenção, o equipamento todo também
        self.assertEqual(_situacao(self.conn, e), "aguardando_manutencao")
        m.mudar_status(self.conn, os1, "em_manutencao")
        self.assertEqual(_situacao(self.conn, e), "manutencao")

    def test_os_do_equipamento_todo_sem_unidades(self):
        e = _equip(self.conn, "Cavalete")
        _, os_id = m.criar_os(self.conn, e, "corretiva", problema="Lote com defeito", hoje=HOJE)
        self.assertEqual(_situacao(self.conn, e), "aguardando_manutencao")
        m.mudar_status(self.conn, os_id, "em_manutencao")
        self.assertEqual(_situacao(self.conn, e), "manutencao")

    def test_os_de_parte_das_pecas_e_parcial(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=40)
        m.criar_os(self.conn, e, "corretiva", quantidade=5, problema="Travessas tortas", hoje=HOJE)
        self.assertEqual(_situacao(self.conn, e), "parcial")

    def test_indisponivel_e_inativo_sao_manuais(self):
        a = _equip(self.conn, "Fora de circulação", status="indisponivel")
        b = _equip(self.conn, "Aposentado", status="inativo")
        c = _equip(self.conn, "Desativado", ativo=0)
        self.assertEqual((_situacao(self.conn, a), _situacao(self.conn, b), _situacao(self.conn, c)),
                         ("indisponivel", "inativo", "inativo"))

    def test_status_manual_antigo_alugado_ou_manutencao_e_ignorado(self):
        a = _equip(self.conn, "Legado alugado", status="alugado")
        b = _equip(self.conn, "Legado manutenção", status="manutencao")
        self.assertEqual((_situacao(self.conn, a), _situacao(self.conn, b)), ("disponivel", "disponivel"))

    def test_contrato_encerrado_nao_segura_o_equipamento(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        loc, (item,) = _contrato(self.conn, [(e, 1, "B-1")], status="encerrado")
        _relatorio(self.conn, loc, item, 1, "devolucao_total")         # encerrado de verdade: a devolução foi lançada e nada ficou com o cliente
        self.assertEqual(_situacao(self.conn, e), "disponivel")

    def test_contrato_nao_devolvido_segura_o_equipamento(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _contrato(self.conn, [(e, 1, "B-1")], status="encerrado")      # encerrado à mão com a unidade fora: ela não voltou (decisão do dono, 12/10/2026)
        self.assertEqual(_situacao(self.conn, e), "alugado")


class TestMapaDePatrimonios(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn, "Roçadeira")
        for p in ("B-1", "B-2", "B-3"):
            _unidade(self.conn, self.eq, p)

    def test_unidade_com_cliente_traz_contrato_e_cliente(self):
        loc, _ = _contrato(self.conn, [(self.eq, 1, "B-1")], cliente="Maria Construções")
        posse = mapa_patrimonios_em_posse(self.conn)
        self.assertEqual(set(posse), {"B-1"})
        self.assertEqual((posse["B-1"]["locacao_id"], posse["B-1"]["cliente_nome"]), (loc, "Maria Construções"))

    def test_contrato_encerrado_e_unidade_devolvida_nao_contam(self):
        encerrado, (item_encerrado,) = _contrato(self.conn, [(self.eq, 1, "B-1")], status="encerrado")
        _relatorio(self.conn, encerrado, item_encerrado, 1, "devolucao_total")       # encerrado de verdade: tudo voltou
        loc, (item, _outro) = _contrato(self.conn, [(self.eq, 1, "B-2"), (self.eq, 1, None)])
        _relatorio(self.conn, loc, item, 1, "devolucao_parcial")
        self.assertEqual(mapa_patrimonios_em_posse(self.conn), {})

    def test_substituta_da_troca_fica_com_o_cliente_e_a_retirada_volta(self):
        loc, (item,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-1", novo="B-2")
        self.assertEqual(set(mapa_patrimonios_em_posse(self.conn)), {"B-2"})

    def test_substituta_trocada_de_novo_deixa_de_estar_com_o_cliente(self):
        loc, (item,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-1", novo="B-2")
        _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-2", novo="B-3")
        self.assertEqual(set(mapa_patrimonios_em_posse(self.conn)), {"B-3"})

    def test_substituta_volta_quando_o_contrato_e_encerrado(self):
        loc, (item,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-1", novo="B-2")
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,))
        self.assertEqual(mapa_patrimonios_em_posse(self.conn), {})

    def test_excluir_relatorio_ignora_a_troca_dele(self):
        loc, (item,) = _contrato(self.conn, [(self.eq, 1, "B-1")])
        rel = _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-1", novo="B-2")
        self.assertEqual(set(mapa_patrimonios_em_posse(self.conn, excluir_relatorio_id=rel)), {"B-1"})

    def test_excluir_contrato_ignora_as_unidades_dele(self):
        loc, _ = _contrato(self.conn, [(self.eq, 1, "B-1")])
        _contrato(self.conn, [(self.eq, 1, "B-2")])
        self.assertEqual(set(mapa_patrimonios_em_posse(self.conn, excluir_locacao_id=loc)), {"B-2"})


class TestUnidadesParaSelecao(unittest.TestCase):
    def test_livres_ocupadas_e_em_manutencao(self):
        conn = _conn()
        e = _equip(conn, "Roçadeira")
        _unidade(conn, e, "B-1")
        _unidade(conn, e, "B-2")
        u3 = _unidade(conn, e, "B-3")
        _unidade(conn, e, "B-4", ativo=0)
        _contrato(conn, [(e, 1, "B-2")], cliente="Maria")
        m.criar_os(conn, e, "corretiva", unidade_id=u3, problema="Motor", hoje=HOJE)
        lista = {u["patrimonio"]: u for u in unidades_para_selecao(conn)[e]}
        self.assertEqual(set(lista), {"B-1", "B-2", "B-3"})  # inativa não aparece
        self.assertTrue(lista["B-1"]["livre"])
        self.assertFalse(lista["B-2"]["livre"])
        self.assertIn("Maria", lista["B-2"]["motivo"])
        self.assertFalse(lista["B-3"]["livre"])
        self.assertIn("manutenção", lista["B-3"]["motivo"])

    def test_unidades_do_proprio_contrato_ficam_livres_ao_editar(self):
        conn = _conn()
        e = _equip(conn, "Roçadeira")
        _unidade(conn, e, "B-1")
        loc, _ = _contrato(conn, [(e, 1, "B-1")])
        self.assertFalse(unidades_para_selecao(conn)[e][0]["livre"])
        self.assertTrue(unidades_para_selecao(conn, excluir_locacao_id=loc)[e][0]["livre"])


class TestValidarPatrimonios(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.bet = _equip(self.conn, "Roçadeira")
        self.rom = _equip(self.conn, "Rompedor")
        self.and_ = _equip(self.conn, "Cavalete")  # sem unidades cadastradas
        for p in ("B-1", "B-2"):
            _unidade(self.conn, self.bet, p)
        _unidade(self.conn, self.bet, "B-9", ativo=0)
        _unidade(self.conn, self.rom, "R-1")

    def _validar(self, linhas, **kw):
        return validar_patrimonios(self.conn, [
            {"equipamento_id": e, "numero": n, "quantidade": q, **({"conferir": c} if c is not None else {})}
            for e, n, q, c in linhas
        ], **kw)

    def test_unidade_livre_do_equipamento_certo_passa(self):
        self.assertIsNone(self._validar([(self.bet, "B-1", 1, None)]))

    def test_equipamento_com_unidades_exige_escolher_uma(self):
        self.assertIn("Escolha a unidade", self._validar([(self.bet, "", 1, None)]))

    def test_patrimonio_inexistente_e_recusado(self):
        self.assertIn("não está cadastrado", self._validar([(self.bet, "B-77", 1, None)]))

    def test_patrimonio_de_outro_equipamento_e_recusado(self):
        self.assertIn("pertence a", self._validar([(self.bet, "R-1", 1, None)]))

    def test_unidade_inativa_e_recusada(self):
        self.assertIn("inativa", self._validar([(self.bet, "B-9", 1, None)]))

    def test_uma_unidade_por_linha(self):
        self.assertIn("quantidade 1", self._validar([(self.bet, "B-1", 2, None)]))

    def test_mesma_unidade_duas_vezes_no_mesmo_contrato_e_recusada(self):
        self.assertIn("mais de uma vez", self._validar([(self.bet, "B-1", 1, None), (self.bet, "B-1", 1, None)]))

    def test_unidade_com_outro_cliente_e_recusada(self):
        loc, _ = _contrato(self.conn, [(self.bet, 1, "B-1")], cliente="Maria")
        erro = self._validar([(self.bet, "B-1", 1, None)])
        self.assertIn("já está com o cliente Maria", erro)

    def test_editar_o_proprio_contrato_nao_conta_contra_ele(self):
        loc, _ = _contrato(self.conn, [(self.bet, 1, "B-1")])
        self.assertIsNone(self._validar([(self.bet, "B-1", 1, None)], ignorar_locacao_id=loc))

    def test_unidade_devolvida_pode_ser_alugada_de_novo(self):
        loc, (item,) = _contrato(self.conn, [(self.bet, 1, "B-1")])
        _relatorio(self.conn, loc, item, 1, "devolucao_total")
        self.assertIsNone(self._validar([(self.bet, "B-1", 1, None)]))

    def test_unidade_substituta_de_troca_esta_ocupada(self):
        loc, (item,) = _contrato(self.conn, [(self.bet, 1, "B-1")])
        _relatorio(self.conn, loc, item, 1, "troca_parcial", retirado="B-1", novo="B-2")
        self.assertIn("já está com o cliente", self._validar([(self.bet, "B-2", 1, None)]))
        self.assertIsNone(self._validar([(self.bet, "B-1", 1, None)]))  # a que saiu voltou para a frota

    def test_linha_antiga_que_nao_mudou_nao_e_conferida(self):
        # contrato antigo com texto livre que não existe no cadastro: continua editável
        self.assertIsNone(self._validar([(self.bet, "ANTIGO-9", 1, False), (self.bet, "B-2", 1, None)]))

    def test_linha_antiga_ainda_conta_para_duplicidade(self):
        self.assertIn("mais de uma vez", self._validar([(self.bet, "B-2", 1, False), (self.bet, "B-2", 1, None)]))

    def test_equipamento_sem_unidades_aceita_texto_livre_ou_vazio(self):
        self.assertIsNone(self._validar([(self.and_, "", 30, None)]))
        self.assertIsNone(self._validar([(self.and_, "LOTE-A", 30, None)]))

    def test_equipamento_sem_unidades_nao_aceita_patrimonio_de_outro_equipamento(self):
        self.assertIn("pertence a", self._validar([(self.and_, "B-1", 1, None)]))


class TestLinhasDaEdicaoDoContrato(unittest.TestCase):
    """Quais linhas da edição do contrato são conferidas: só a nova ou a que mudou."""

    def _plano(self, atualizar=(), inserir=(), numeros=None):
        return {"atualizar": list(atualizar), "inserir": list(inserir), "numeros": numeros or {}}

    def _campos(self, equip=1, numero="BT-1", qtd=1):
        return {"equipamento_id": equip, "numero_controle": numero, "quantidade": qtd}

    def test_linha_igual_so_conta_para_duplicidade(self):
        existentes = {10: {"equipamento_id": 1, "numero_controle": "BT-1", "quantidade": 1}}
        linhas = linhas_para_validar_patrimonio(existentes, self._plano(atualizar=[(10, self._campos())]))
        self.assertEqual([l["conferir"] for l in linhas], [False])

    def test_mudou_patrimonio_equipamento_ou_quantidade_e_conferida(self):
        existentes = {10: {"equipamento_id": 1, "numero_controle": "BT-1", "quantidade": 1}}
        for campos in (self._campos(numero="BT-2"), self._campos(equip=2), self._campos(qtd=2)):
            linhas = linhas_para_validar_patrimonio(existentes, self._plano(atualizar=[(10, campos)]))
            self.assertEqual([l["conferir"] for l in linhas], [True])

    def test_linha_nova_e_conferida(self):
        linhas = linhas_para_validar_patrimonio({}, self._plano(inserir=[self._campos(numero="BT-3")]))
        self.assertEqual([(l["numero"], l["conferir"]) for l in linhas], [("BT-3", True)])

    def test_item_com_movimentacao_so_e_conferido_se_o_patrimonio_mudou(self):
        existentes = {10: {"equipamento_id": 1, "numero_controle": "BT-1", "quantidade": 3}}
        igual = linhas_para_validar_patrimonio(existentes, self._plano(numeros={10: "BT-1"}))
        mudou = linhas_para_validar_patrimonio(existentes, self._plano(numeros={10: "BT-2"}))
        self.assertEqual(([l["conferir"] for l in igual], [l["conferir"] for l in mudou]), ([False], [True]))
        self.assertEqual(igual[0]["quantidade"], 1)  # a quantidade do item protegido não entra na regra de uma por linha


class TestMigracaoDoStatusManual(unittest.TestCase):
    def test_alugado_e_manutencao_voltam_para_disponivel(self):
        conn = _conn()
        a = _equip(conn, "Legado alugado", status="alugado")
        b = _equip(conn, "Legado manutenção", status="manutencao")
        c = _equip(conn, "Indisponível de propósito", status="indisponivel")
        d = _equip(conn, "Inativo", status="inativo")
        # a migração também cria os usuários fixos num banco vazio: senhas definidas, para não imprimir nada
        senhas = {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}
        with mock.patch.dict(os.environ, senhas):
            ensure_schema_upgrades(conn)
            ensure_schema_upgrades(conn)  # idempotente
        status = {r["id"]: r["status"] for r in conn.execute("SELECT id, status FROM equipamentos").fetchall()}
        self.assertEqual((status[a], status[b], status[c], status[d]), ("disponivel", "disponivel", "indisponivel", "inativo"))


if __name__ == "__main__":
    unittest.main()
