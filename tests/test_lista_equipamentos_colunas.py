"""Testes da lista de Equipamentos (app/utils/: situacao_equipamentos e calcular_uso_equipamentos;
app/templates/equipamentos_lista.html): colunas Diária, Semana, Quinzena, Mês, Quantidade total,
Em uso agora e Status.

- "Quantidade total" é a quantidade que a empresa tem: a 'quantidade_total' do cadastro ou, sem ela, o
  nº de unidades ativas cadastradas; sem nenhuma das duas, fica só um traço (None);
- "Em uso agora" soma tudo que está com clientes em contratos abertos — também os equipamentos que não
  são lançados por unidade (ex.: cavaletes, contados em peças).

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Também cobre a coluna "Total" por linha da tabela "Valor contratado" do relatório
(app/utils/: composicao_valor_contrato).

Rodar com:
    python -m unittest discover -s tests
"""
import json
import re
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import calcular_uso_equipamentos, composicao_valor_contrato, equip_json_com_uso, situacao_equipamentos

_seq = count(1)
TEMPLATE = Path(__file__).resolve().parent.parent / "app" / "templates" / "equipamentos_lista.html"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, quantidade_total=None):
    return conn.execute(
        "INSERT INTO equipamentos (nome, tipo_negocio, quantidade_total) VALUES (?, 'locacao', ?)",
        (nome, quantidade_total),
    ).lastrowid


def _unidade(conn, equip_id, patrimonio, ativo=1):
    conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, ativo) VALUES (?, ?, ?)",
        (equip_id, patrimonio, ativo),
    )


def _contrato(conn, equip_id, quantidade):
    n = next(_seq)
    cliente_id = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    loc = conn.execute(
        "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, ?, 'sistema', 'aberto')",
        (cliente_id, f"C-{n}"),
    ).lastrowid
    conn.execute(
        "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'item', ?)",
        (loc, equip_id, quantidade),
    )


class TestQuantidadeTotal(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _total(self, equip_id):
        return situacao_equipamentos(self.conn)[equip_id]["total"]

    def test_usa_a_quantidade_total_do_cadastro(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=120)
        self.assertEqual(self._total(e), 120)

    def test_sem_quantidade_total_usa_o_numero_de_unidades_ativas(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        _unidade(self.conn, e, "B-3", ativo=0)  # unidade inativa não conta
        self.assertEqual(self._total(e), 2)

    def test_quantidade_total_do_cadastro_vale_mais_que_as_unidades(self):
        e = _equip(self.conn, "Roçadeira", quantidade_total=5)
        _unidade(self.conn, e, "B-1")
        self.assertEqual(self._total(e), 5)

    def test_sem_quantidade_e_sem_unidades_fica_indefinido(self):
        e = _equip(self.conn, "Escora")
        self.assertIsNone(self._total(e))

    def test_quantidade_total_zero_conta_como_nao_especificada(self):
        e = _equip(self.conn, "Escora", quantidade_total=0)
        self.assertIsNone(self._total(e))


class TestQuantidadeTotalEfetivaNoJsonDaCalculadora(unittest.TestCase):
    """equip_json_com_uso alimenta o aviso de excesso da Calculadora/Remessa — precisa do mesmo teto
    ("quantidade_total_efetiva") que situacao_equipamentos já usa na coluna "Quantidade total"."""

    def setUp(self):
        self.conn = _conn()

    def _efetiva(self, equip_id):
        equipamentos = self.conn.execute("SELECT * FROM equipamentos WHERE id=?", (equip_id,)).fetchall()
        itens = json.loads(equip_json_com_uso(self.conn, equipamentos))
        return itens[0]["quantidade_total_efetiva"]

    def test_usa_a_quantidade_total_do_cadastro(self):
        e = _equip(self.conn, "Cavalete", quantidade_total=120)
        self.assertEqual(self._efetiva(e), 120)

    def test_sem_quantidade_total_usa_o_numero_de_unidades_ativas(self):
        e = _equip(self.conn, "Roçadeira")
        _unidade(self.conn, e, "B-1")
        _unidade(self.conn, e, "B-2")
        _unidade(self.conn, e, "B-3", ativo=0)  # unidade inativa não conta
        self.assertEqual(self._efetiva(e), 2)

    def test_quantidade_total_do_cadastro_vale_mais_que_as_unidades(self):
        e = _equip(self.conn, "Roçadeira", quantidade_total=5)
        _unidade(self.conn, e, "B-1")
        self.assertEqual(self._efetiva(e), 5)

    def test_sem_quantidade_e_sem_unidades_fica_indefinido(self):
        e = _equip(self.conn, "Escora")
        self.assertIsNone(self._efetiva(e))

    def test_quantidade_total_zero_conta_como_nao_especificada(self):
        e = _equip(self.conn, "Escora", quantidade_total=0)
        self.assertIsNone(self._efetiva(e))


class TestEmUsoAgora(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_soma_as_pecas_de_equipamento_sem_unidades_em_todos_os_contratos_abertos(self):
        cavalete = _equip(self.conn, "Cavalete")
        _contrato(self.conn, cavalete, 30)
        _contrato(self.conn, cavalete, 12)
        self.assertEqual(calcular_uso_equipamentos(self.conn)[cavalete], 42)
        self.assertEqual(situacao_equipamentos(self.conn)[cavalete]["em_uso"], 42)

    def test_sem_nada_alugado_nao_aparece_no_uso(self):
        cavalete = _equip(self.conn, "Cavalete")
        self.assertNotIn(cavalete, calcular_uso_equipamentos(self.conn))
        self.assertEqual(situacao_equipamentos(self.conn)[cavalete]["em_uso"], 0)


class TestTotalPorLinhaDoContrato(unittest.TestCase):
    """composicao_valor_contrato: coluna "Total" da tabela "Valor contratado" do relatório. Desconto,
    acréscimo e frete são do contrato inteiro — entram (e somam) só na 1ª linha; item sem valor
    gravado conta como zero em vez de derrubar a tela."""

    def setUp(self):
        self.conn = _conn()
        self.equip = _equip(self.conn, "Roçadeira")
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, valor_original, frete, acrescimo, desconto) "
            "VALUES (?, 'C-1', 'sistema', 'aberto', 230, 20, 10, 5)",
            (cliente,),
        ).lastrowid

    def _item(self, valor):
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_calculado) "
            "VALUES (?, ?, 'Roçadeira', 1, 'diaria', ?)",
            (self.loc, self.equip, valor),
        )

    def _composicao(self):
        locacao = self.conn.execute("SELECT * FROM locacoes WHERE id=?", (self.loc,)).fetchone()
        return composicao_valor_contrato(self.conn, locacao, 230)

    def test_primeira_linha_leva_frete_acrescimo_e_desconto_as_demais_so_o_proprio_valor(self):
        self._item(105.0)
        self._item(100.0)
        totais = [it["total"] for it in self._composicao()["itens"]]
        self.assertEqual(totais, [130.0, 100.0])  # 105 + 20 + 10 - 5, e 100

    def test_a_soma_dos_totais_fecha_com_o_contrato(self):
        self._item(105.0)
        self._item(100.0)
        self.assertEqual(sum(it["total"] for it in self._composicao()["itens"]), 230.0)  # 105 + 100 + 20 + 10 - 5

    def test_item_sem_valor_gravado_conta_como_zero(self):
        self._item(None)
        comp = self._composicao()
        self.assertEqual(comp["itens"][0]["total"], 25.0)  # só o frete + acréscimo - desconto
        self.assertIsNone(comp["itens"][0]["valor_calculado"])

    def test_mantem_nome_e_periodo_do_item(self):
        self._item(105.0)
        it = self._composicao()["itens"][0]
        self.assertEqual((it["nome"], it["periodo"]), ("Roçadeira", "diaria"))


class TestColunasDoTemplate(unittest.TestCase):
    def test_ordem_das_colunas_da_tabela_de_locacao(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        cabecalho = re.search(r"<thead><tr><th>Nome</th>(.*?)</tr></thead>", html, re.S).group(1)
        titulos = re.findall(r"<th[^>]*>([^<]*)</th>", cabecalho)
        self.assertEqual(
            titulos,
            ["Diária", "Semana", "Quinzena", "Mês", "Quantidade total", "Em uso agora", "Situação", ""],
        )

    def test_status_nao_repete_o_texto_de_unidades_alugadas(self):
        # "N de M unidade(s) alugada(s)" repetia o que já mostram "Em uso agora" e "Quantidade total"
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertNotIn("unidade(s) alugada(s)", html)
        self.assertNotIn("unidades_alugadas", html)

    def test_colgroup_tem_uma_largura_por_coluna(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        colgroup = re.search(r"<colgroup>(.*?)</colgroup>", html, re.S).group(1)
        self.assertEqual(len(re.findall(r"<col\b", colgroup)), 9)


if __name__ == "__main__":
    unittest.main()
