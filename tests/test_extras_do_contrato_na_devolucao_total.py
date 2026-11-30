"""Teste de app/utils/: calcular_valores_devolucoes soma frete, acréscimo e desconto do contrato
na Devolução total — pedido do usuário: nenhuma cobrança por item incluía esses valores, então o
"valor realizado" de um contrato totalmente devolvido sempre ficava faltando o frete (ou sobrando o
desconto), mesmo quando a devolução aconteceu exatamente no prazo. Os extras entram inteiros, uma
única vez, atrelados ao 1º item do contrato (como a tela do contrato os mostra): saem junto com a primeira
devolução cobrada que traz esse item - Total ou Parcial, mesmo sobrando outro equipamento com o cliente.
Devolver só um item de trás não os leva. Se o 1º item sair por troca/assistência, saem no relatório que
fecha o contrato.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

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

from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.utils import calcular_valores_devolucoes

_seq = count(1)
ROMPEDOR = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 115.0, "preco_semana": 400.0,
            "preco_quinzena": 600.0, "preco_mes": 780.0}


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome, precos):
    return conn.execute(
        """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana,
                                     preco_quinzena, preco_mes)
           VALUES (?, 'locacao', ?, ?, ?, ?, ?)""",
        (nome, precos["tipo_precificacao"], precos["preco_diaria"], precos["preco_semana"],
         precos["preco_quinzena"], precos["preco_mes"]),
    ).lastrowid


def _contrato(conn, inicio="2026-09-01 08:00", frete=0.0, desconto=0.0, acrescimo=0.0):
    n = next(_seq)
    cli = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    return conn.execute(
        """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                 data_evento, data_hora_inicio, data_devolucao_prevista, valor_total,
                                 valor_original, frete, desconto, acrescimo)
           VALUES (?, ?, 'sistema', 'aberto', 'pendente', ?, ?, '2099-01-01 10:00', 0, 0, ?, ?, ?)""",
        (cli, f"C{n}", inicio[:10], inicio, frete, desconto, acrescimo),
    ).lastrowid


def _item(conn, loc, equip_id, qtd, periodo="diaria"):
    # valor_unitario fica NULL de propósito: um valor_unitario preenchido, combinado com "periodo",
    # sobrescreve a faixa correspondente do catálogo (ver _precos_gravados) — 0 ali zeraria a faixa
    # "diaria" e quebraria a escolha de menor valor entre faixas que valor_por_dias faz
    return conn.execute(
        """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo,
                                       valor_unitario, valor_calculado)
           VALUES (?, ?, 'item', ?, ?, NULL, 0)""",
        (loc, equip_id, qtd, periodo),
    ).lastrowid


def _relatorio(conn, loc, tipo, data_hora, movs):
    """movs: lista de (item_id, quantidade)."""
    rel = conn.execute(
        "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
        (loc, tipo, f"R{next(_seq)}", data_hora),
    ).lastrowid
    for item_id, qtd in movs:
        conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)",
            (rel, item_id, qtd),
        )
    return rel


class TestExtrasNaDevolucaoTotal(unittest.TestCase):
    def test_frete_entra_na_devolucao_total(self):
        conn = _conn()
        eq = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        loc = _contrato(conn, frete=40.0)
        item = _item(conn, loc, eq, 1)
        rel = _relatorio(conn, loc, "devolucao_total", "2026-09-02 10:00", [(item, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        (valor,) = [v for k, v in resultado["por_movimento"].items()]
        self.assertEqual(valor, 115.0 + 40.0)  # 1 diária (115) + frete (40) = 155
        self.assertIn("frete", list(resultado["explicacoes"].values())[0])

    def test_periodo_aplicado_e_a_faixa_que_venceu_nao_a_contratada(self):
        # item contratado por semana, mas devolvido em 1 dia: a cobrança (e o "período aplicado"
        # mostrado na tela) é pela diária, mais barata — ver valor_por_dias
        conn = _conn()
        eq = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        loc = _contrato(conn)
        item = _item(conn, loc, eq, 1, periodo="semana")
        _relatorio(conn, loc, "devolucao_total", "2026-09-02 10:00", [(item, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        self.assertEqual(list(resultado["periodos_aplicados"].values()), ["diaria"])

    def test_desconto_e_subtraido_e_acrescimo_somado(self):
        conn = _conn()
        eq = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        loc = _contrato(conn, frete=0.0, desconto=50.0, acrescimo=20.0)
        item = _item(conn, loc, eq, 1)
        _relatorio(conn, loc, "devolucao_total", "2026-09-02 10:00", [(item, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        (valor,) = [v for v in resultado["por_movimento"].values()]
        self.assertEqual(valor, 115.0 - 50.0 + 20.0)

    def test_devolucao_parcial_so_de_um_item_de_tras_nao_inclui_os_extras(self):
        conn = _conn()
        eq1 = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        eq2 = _equip(conn, "Martelo Rompedor 15 kg", {**ROMPEDOR, "preco_diaria": 185.0})
        loc = _contrato(conn, frete=40.0)
        _item(conn, loc, eq1, 1)
        item2 = _item(conn, loc, eq2, 1)
        _relatorio(conn, loc, "devolucao_parcial", "2026-09-02 10:00", [(item2, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        (valor,) = [v for v in resultado["por_movimento"].values()]
        self.assertEqual(valor, 185.0)  # sem o frete: ele está atrelado ao 1º item, que ainda não voltou
        self.assertEqual(resultado["extras_aplicados"], {})

    def test_sem_frete_desconto_ou_acrescimo_nao_muda_nada(self):
        conn = _conn()
        eq = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        loc = _contrato(conn)  # tudo em 0 — comportamento de antes desta correção
        item = _item(conn, loc, eq, 1)
        _relatorio(conn, loc, "devolucao_total", "2026-09-02 10:00", [(item, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        (valor,) = [v for v in resultado["por_movimento"].values()]
        self.assertEqual(valor, 115.0)

    def test_frete_entra_uma_unica_vez_mesmo_com_dois_itens_no_mesmo_relatorio(self):
        conn = _conn()
        eq1 = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        eq2 = _equip(conn, "Martelo Rompedor 15 kg", {**ROMPEDOR, "preco_diaria": 185.0})
        loc = _contrato(conn, frete=40.0)
        item1 = _item(conn, loc, eq1, 1)
        item2 = _item(conn, loc, eq2, 1)
        _relatorio(conn, loc, "devolucao_total", "2026-09-02 10:00", [(item1, 1), (item2, 1)])
        resultado = calcular_valores_devolucoes(conn, loc)
        total = sum(resultado["por_movimento"].values())
        self.assertEqual(total, 115.0 + 185.0 + 40.0)  # frete só uma vez, não 40 em cada item

    def test_extra_simulado_ainda_nao_gravado_tambem_recebe_os_extras(self):
        # a mesma simulação usada pela tela antes de salvar (POST .../relatorio/simular e a validação
        # de valor_pago) precisa mostrar o valor já com os extras, não só depois de salvar
        conn = _conn()
        eq = _equip(conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        loc = _contrato(conn, frete=40.0)
        item = _item(conn, loc, eq, 1)
        resultado = calcular_valores_devolucoes(
            conn, loc, extra={"tipo": "devolucao_total", "data_hora": "2026-09-02 10:00",
                               "movimentos": [{"item_id": item, "quantidade": 1, "periodo": None}]},
        )
        (valor,) = [v for v in resultado["por_movimento"].values()]
        self.assertEqual(valor, 115.0 + 40.0)


class TestExtrasAtreladosAoPrimeiroItem(unittest.TestCase):
    """Frete, acréscimo e desconto ficam atrelados ao 1º item do contrato: saem junto com a primeira devolução
    cobrada que o traz - Total ou Parcial, mesmo sobrando outro equipamento -, uma única vez."""

    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn, "Martelo Rompedor 10 kg", ROMPEDOR)
        self.eq2 = _equip(self.conn, "Martelo Rompedor 15 kg", {**ROMPEDOR, "preco_diaria": 185.0})
        self.loc = _contrato(self.conn, frete=40.0, desconto=10.0)  # extras = +30

    def _valores(self):
        return calcular_valores_devolucoes(self.conn, self.loc)["por_movimento"]

    def test_parcial_que_devolve_tudo_leva_os_extras(self):
        item = _item(self.conn, self.loc, self.eq, 1)
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item, 1)])
        (valor,) = self._valores().values()
        self.assertEqual(valor, 115.0 + 40.0 - 10.0)

    def test_parcial_do_primeiro_item_leva_os_extras_mesmo_sobrando_outro(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item1, 1)])
        (valor,) = self._valores().values()
        self.assertEqual(valor, 115.0 + 30.0)

    def test_o_segundo_relatorio_nao_repete_os_extras(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item1, 1)])
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-03 10:00", [(item2, 1)])
        primeiro, segundo = self._valores().values()
        self.assertEqual((primeiro, segundo), (115.0 + 30.0, 185.0 * 2))  # a 2ª: 2 diárias, sem extras
        self.assertEqual(primeiro + segundo, 115.0 + 185.0 * 2 + 30.0)     # os extras uma única vez no contrato

    def test_devolver_primeiro_o_item_de_tras_deixa_os_extras_para_o_primeiro_item(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item2, 1)])
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-03 10:00", [(item1, 1)])
        de_tras, primeiro = self._valores().values()
        self.assertEqual(de_tras, 185.0)                 # sem extras
        self.assertEqual(primeiro, 115.0 * 2 + 30.0)     # os extras saem com o 1º item

    def test_no_mesmo_relatorio_os_extras_ficam_na_linha_do_primeiro_item(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        # o item de trás vem primeiro na lista de movimentações do relatório
        _relatorio(self.conn, self.loc, "devolucao_total", "2026-09-02 10:00", [(item2, 1), (item1, 1)])
        resultado = calcular_valores_devolucoes(self.conn, self.loc)
        valores = dict(resultado["por_movimento"])
        chave_extras = list(resultado["extras_aplicados"])[0]
        self.assertEqual(valores[chave_extras], 115.0 + 30.0)   # a linha do 1º item (R$ 115), não a do de trás
        self.assertEqual(sum(valores.values()), 115.0 + 185.0 + 30.0)

    def test_troca_do_primeiro_item_deixa_os_extras_no_relatorio_que_fecha_o_contrato(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        _relatorio(self.conn, self.loc, "troca_total", "2026-09-02 10:00", [(item1, 1)])       # o 1º item sai por troca
        _relatorio(self.conn, self.loc, "devolucao_total", "2026-09-03 10:00", [(item2, 1)])   # e a Total fecha o contrato
        valores = [v for v in self._valores().values() if v is not None]
        self.assertEqual(valores, [185.0 * 2 + 30.0])

    def test_troca_total_que_zera_depois_de_uma_parcial_de_tras_deixa_os_extras_na_ultima_devolucao_cobrada(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item2, 1)])
        _relatorio(self.conn, self.loc, "troca_total", "2026-09-03 10:00", [(item1, 1)])  # não cobra, mas tira o resto
        valores = [v for v in self._valores().values() if v is not None]
        self.assertEqual(valores, [185.0 + 30.0])

    def test_troca_sozinha_nao_gera_cobranca_nem_extras(self):
        item = _item(self.conn, self.loc, self.eq, 1)
        _relatorio(self.conn, self.loc, "troca_total", "2026-09-03 10:00", [(item, 1)])
        self.assertEqual(self._valores(), {})

    def test_devolucao_total_depois_de_remessa_nao_repete_os_extras(self):
        item = _item(self.conn, self.loc, self.eq, 1)
        _relatorio(self.conn, self.loc, "devolucao_total", "2026-09-02 10:00", [(item, 1)])
        _relatorio(self.conn, self.loc, "remessa", "2026-09-03 10:00", [(item, 1)])
        _relatorio(self.conn, self.loc, "devolucao_total", "2026-09-04 10:00", [(item, 1)])
        cobrados = [v for v in self._valores().values() if v is not None]
        self.assertEqual(len(cobrados), 2)
        self.assertEqual(cobrados[0] - cobrados[1], 30.0)  # só a primeira levou os extras; a outra é só o equipamento

    def test_parcial_simulada_do_primeiro_item_mostra_os_extras(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        resultado = calcular_valores_devolucoes(
            self.conn, self.loc, extra={"tipo": "devolucao_parcial", "data_hora": "2026-09-02 10:00",
                                         "movimentos": [{"item_id": item1, "quantidade": 1, "periodo": None}]},
        )
        (valor,) = resultado["por_movimento"].values()
        self.assertEqual(valor, 115.0 + 30.0)
        self.assertEqual(list(resultado["extras_aplicados"].values()), [30.0])

    def test_parcial_simulada_so_do_item_de_tras_nao_mostra_extras(self):
        item1, item2 = _item(self.conn, self.loc, self.eq, 1), _item(self.conn, self.loc, self.eq2, 1)
        resultado = calcular_valores_devolucoes(
            self.conn, self.loc, extra={"tipo": "devolucao_parcial", "data_hora": "2026-09-02 10:00",
                                         "movimentos": [{"item_id": item2, "quantidade": 1, "periodo": None}]},
        )
        (valor,) = resultado["por_movimento"].values()
        self.assertEqual(valor, 185.0)
        self.assertEqual(resultado["extras_aplicados"], {})

    def test_devolucoes_ja_gravadas_sao_recalculadas_na_atualizacao(self):
        # uma Parcial do 1º item gravada pela regra antiga (sem os extras)
        item = _item(self.conn, self.loc, self.eq, 1)
        rel = _relatorio(self.conn, self.loc, "devolucao_parcial", "2026-09-02 10:00", [(item, 1)])
        self.conn.execute("UPDATE relatorio_movimentacoes SET valor_calculado=115.0 WHERE relatorio_id=?", (rel,))
        self.conn.commit()
        senhas = {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}
        with mock.patch.dict(os.environ, senhas):
            ensure_schema_upgrades(self.conn)
        (valor,) = [r[0] for r in self.conn.execute("SELECT valor_calculado FROM relatorio_movimentacoes WHERE relatorio_id=?", (rel,))]
        self.assertEqual(valor, 115.0 + 30.0)


if __name__ == "__main__":
    unittest.main()
