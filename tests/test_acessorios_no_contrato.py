"""Testes: ACESSÓRIOS no contrato (ponteiras, talhadeiras, brocas: itens de preço único).

Regras decididas com o dono:
- o acessório entra no contrato pela Calculadora, em "Acessórios", com quantidade × preço (o preço vem do catálogo; o formulário nunca decide o valor);
- é cobrado UMA vez, junto com o frete, o acréscimo e o desconto do contrato (na primeira devolução cobrada), e a peça FICA com o cliente: não é item do contrato
  (locacao_itens), então não entra em remessa, devolução, troca, estoque nem patrimônio;
- o valor entra no total do contrato (valor_original e valor_total) e na conta a receber; editar o contrato mantém o preço combinado de uma linha que já estava lá;
- as telas só mostram acessórios (coluna, linha, tabela) quando o contrato tem; sem acessórios elas ficam como sempre foram.

Parte 1: funções sobre um banco em memória. Parte 2: o fluxo pelas rotas, num servidor com banco temporário (tests/ajuda_servidor.py). Nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_acessorios_no_contrato
"""
import json
import re
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import SCHEMA_PATH
from app.utils import (
    LIMITE_QUANTIDADE_ACESSORIO, acessorios_do_contrato, acessorios_para_a_calculadora, calcular_saldo_locacao, calcular_valores_devolucoes, composicao_valor_contrato,
    gravar_acessorios, ler_acessorios_do_formulario, vinculos_do_equipamento,
)
from tests.ajuda_servidor import BaseComServidor

_seq = count(1)
TOKEN = re.compile(r'name="versao" value="([0-9a-f]{16})"')


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _acessorio(conn, nome, preco, status="disponivel", ativo=1):
    return conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_venda, status, ativo) VALUES (?, 'venda', ?, ?, ?)", (nome, preco, status, ativo)).lastrowid


def _contrato(conn, frete=0.0, desconto=0.0, acrescimo=0.0, acessorios=0.0):
    n = next(_seq)
    cli = conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
    return conn.execute(
        """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista,
                                 valor_total, valor_original, frete, desconto, acrescimo, acessorios)
           VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2099-01-01 10:00', 0, 0, ?, ?, ?, ?)""",
        (cli, f"C{n}", frete, desconto, acrescimo, acessorios)).lastrowid


class TestLerOsAcessoriosDoFormulario(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.addCleanup(self.conn.close)
        self.broca = _acessorio(self.conn, "Broca 19x250", 45.0)
        self.ponteira = _acessorio(self.conn, "Ponteira 10 kg", 25.5)

    def _ler(self, ids, qtds, linhas=None, locacao_id=None):
        return ler_acessorios_do_formulario(self.conn, [str(i) for i in ids], [str(q) for q in qtds], linhas, locacao_id)

    def test_calcula_o_valor_pelo_catalogo(self):
        erro, linhas, total = self._ler([self.broca, self.ponteira], [2, 3])
        self.assertIsNone(erro)
        self.assertEqual([(l["equipamento_id"], l["quantidade"], l["valor_unitario"], l["valor_total"]) for l in linhas],
                         [(self.broca, 2, 45.0, 90.0), (self.ponteira, 3, 25.5, 76.5)])
        self.assertEqual(total, 166.5)
        self.assertEqual(linhas[0]["descricao"], "Broca 19x250")

    def test_linha_em_branco_ou_com_quantidade_zero_e_ignorada(self):
        erro, linhas, total = self._ler([self.broca, "", self.ponteira], [0, 2, 1])
        self.assertIsNone(erro)
        self.assertEqual([l["equipamento_id"] for l in linhas], [self.ponteira])
        self.assertEqual(total, 25.5)
        self.assertEqual(self._ler([], []), (None, [], 0))
        self.assertEqual(ler_acessorios_do_formulario(self.conn, None, None), (None, [], 0))

    def test_o_valor_padrao_do_fastapi_vale_como_nenhuma_linha(self):
        sentinela = object()
        self.assertEqual(ler_acessorios_do_formulario(self.conn, sentinela, sentinela, sentinela), (None, [], 0))

    def test_recusas(self):
        casos = [
            (([99999999], [1]), "não existe mais"),
            (([self.broca], [-1]), "quantidade -1"),
            (([self.broca], [LIMITE_QUANTIDADE_ACESSORIO + 1]), "1 até 100.000"),
            (([self.broca], ["abc"]), "número inteiro"),
            (([self.broca], ["2.5"]), "número inteiro"),
        ]
        for (ids, qtds), trecho in casos:
            erro, linhas, total = self._ler(ids, qtds)
            self.assertIn(trecho, erro or "", (ids, qtds))
            self.assertEqual((linhas, total), ([], 0))

    def test_so_vale_equipamento_de_preco_unico(self):
        locacao = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_diaria) VALUES ('Roçadeira', 'locacao', 100)").lastrowid
        erro, _l, _t = self._ler([locacao], [1])
        self.assertIn("não existe mais", erro)

    def test_sem_preco_nao_entra(self):
        sem_preco = _acessorio(self.conn, "Broca sem preço", 0)
        erro, _l, _t = self._ler([sem_preco], [1])
        self.assertIn("sem preço", erro)
        self.assertIn("Broca sem preço", erro)

    def test_inativo_so_continua_onde_ja_estava(self):
        antigo = _acessorio(self.conn, "Broca antiga", 10.0)
        loc = _contrato(self.conn)
        gravar_acessorios(self.conn, loc, [{"equipamento_id": antigo, "descricao": "Broca antiga", "quantidade": 1, "valor_unitario": 10.0, "valor_total": 10.0}])
        self.conn.execute("UPDATE equipamentos SET status='inativo' WHERE id=?", (antigo,))
        erro, _l, _t = self._ler([antigo], [1])                                         # contrato novo: não entra
        self.assertIn("está inativo", erro)
        erro, linhas, total = self._ler([antigo], [2], linhas=[""], locacao_id=loc)     # o contrato que já o tinha continua editável
        self.assertIsNone(erro)
        self.assertEqual(total, 20.0)

    def test_o_preco_combinado_da_linha_que_ja_estava_e_mantido(self):
        loc = _contrato(self.conn)
        gravar_acessorios(self.conn, loc, [{"equipamento_id": self.broca, "descricao": "Broca 19x250", "quantidade": 1, "valor_unitario": 40.0, "valor_total": 40.0}])
        linha_id = acessorios_do_contrato(self.conn, loc)[0]["id"]
        self.conn.execute("UPDATE equipamentos SET preco_venda=60 WHERE id=?", (self.broca,))
        erro, linhas, total = self._ler([self.broca], [3], linhas=[linha_id], locacao_id=loc)
        self.assertEqual((erro, linhas[0]["valor_unitario"], total), (None, 40.0, 120.0))
        erro, linhas, total = self._ler([self.broca], [3], linhas=[""], locacao_id=loc)           # linha nova do mesmo acessório: preço de hoje
        self.assertEqual((erro, linhas[0]["valor_unitario"], total), (None, 60.0, 180.0))
        erro, linhas, total = self._ler([self.ponteira], [1], linhas=[linha_id], locacao_id=loc)  # trocou o acessório da linha: preço do catálogo
        self.assertEqual((erro, linhas[0]["valor_unitario"]), (None, 25.5))

    def test_o_teto_do_total(self):
        caro = _acessorio(self.conn, "Acessório caríssimo", 99_999_999.0)
        erro, _l, _t = self._ler([caro], [2])
        self.assertIn("somam mais de", erro)

    def test_centavos_sem_erro_de_ponto_flutuante(self):
        barato = _acessorio(self.conn, "Parafuso", 0.1)
        erro, linhas, total = self._ler([barato], [3])
        self.assertEqual((erro, linhas[0]["valor_total"], total), (None, 0.3, 0.3))


class TestGravarEConsultar(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.addCleanup(self.conn.close)
        self.broca = _acessorio(self.conn, "Broca", 45.0)

    def test_gravar_troca_as_linhas_e_guarda_a_soma(self):
        loc = _contrato(self.conn)
        linha = {"equipamento_id": self.broca, "descricao": "Broca", "quantidade": 2, "valor_unitario": 45.0, "valor_total": 90.0}
        gravar_acessorios(self.conn, loc, [linha, dict(linha, quantidade=1, valor_total=45.0)])
        self.assertEqual(self.conn.execute("SELECT acessorios FROM locacoes WHERE id=?", (loc,)).fetchone()[0], 135.0)
        self.assertEqual(len(acessorios_do_contrato(self.conn, loc)), 2)
        gravar_acessorios(self.conn, loc, [])
        self.assertEqual(self.conn.execute("SELECT acessorios FROM locacoes WHERE id=?", (loc,)).fetchone()[0], 0)
        self.assertEqual(acessorios_do_contrato(self.conn, loc), [])

    def test_apagar_o_contrato_leva_os_acessorios(self):
        loc = _contrato(self.conn)
        gravar_acessorios(self.conn, loc, [{"equipamento_id": self.broca, "descricao": "Broca", "quantidade": 1, "valor_unitario": 45.0, "valor_total": 45.0}])
        self.conn.execute("DELETE FROM locacoes WHERE id=?", (loc,))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacao_acessorios").fetchone()[0], 0)

    def test_a_calculadora_oferece_os_ativos_com_preco_e_os_que_o_contrato_ja_tem(self):
        sem_preco = _acessorio(self.conn, "Sem preço", 0)
        inativo = _acessorio(self.conn, "Inativo", 10.0, status="inativo")
        usado_e_inativo = _acessorio(self.conn, "Usado e inativo", 12.0, status="inativo")
        loc = _contrato(self.conn)
        gravar_acessorios(self.conn, loc, [{"equipamento_id": usado_e_inativo, "descricao": "Usado e inativo", "quantidade": 1, "valor_unitario": 12.0, "valor_total": 12.0}])
        novo = [a["nome"] for a in acessorios_para_a_calculadora(self.conn)]
        self.assertEqual(novo, ["Broca"])
        ao_editar = {a["nome"]: a["inativo"] for a in acessorios_para_a_calculadora(self.conn, loc)}
        self.assertEqual(ao_editar, {"Broca": False, "Usado e inativo": True})
        self.assertNotIn("Sem preço", ao_editar)
        self.assertNotIn("Inativo", ao_editar)
        _ = (sem_preco, inativo)

    def test_o_acessorio_usado_conta_como_vinculo_do_equipamento(self):
        loc = _contrato(self.conn)
        gravar_acessorios(self.conn, loc, [{"equipamento_id": self.broca, "descricao": "Broca", "quantidade": 1, "valor_unitario": 45.0, "valor_total": 45.0}])
        self.assertEqual(vinculos_do_equipamento(self.conn, self.broca)["contratos"], 1)
        outro = _acessorio(self.conn, "Outra", 5.0)
        self.assertEqual(vinculos_do_equipamento(self.conn, outro)["contratos"], 0)


class TestCobrancaComAcessorios(unittest.TestCase):
    """Os acessórios entram UMA vez, junto com frete, acréscimo e desconto, na primeira devolução cobrada."""

    def _montar(self, acessorios):
        conn = _conn()
        self.addCleanup(conn.close)
        eq = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes) "
                          "VALUES ('Rompedor', 'locacao', 'pacote_periodo', 115, 400, 600, 780)").lastrowid
        loc = _contrato(conn, frete=40.0, acessorios=acessorios)
        item = conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado) "
                            "VALUES (?, ?, 'item', 1, 'diaria', NULL, 0)", (loc, eq)).lastrowid
        rel = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R1', '2026-09-02 10:00')", (loc,)).lastrowid
        conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 1)", (rel, item))
        return conn, loc

    def test_o_valor_da_devolucao_traz_os_acessorios(self):
        conn, loc = self._montar(acessorios=60.0)
        resultado = calcular_valores_devolucoes(conn, loc)
        (valor,) = resultado["por_movimento"].values()
        self.assertEqual(valor, 115.0 + 40.0 + 60.0)                       # 1 diária + frete + acessórios
        (extras,) = resultado["extras_aplicados"].values()
        self.assertEqual(extras, 100.0)
        (texto,) = resultado["explicacoes"].values()
        self.assertIn("frete/acréscimo/desconto do contrato: R$ 40,00", texto)
        self.assertIn("acessórios do contrato: R$ 60,00", texto)

    def test_sem_acessorios_a_explicacao_e_a_de_sempre(self):
        conn, loc = self._montar(acessorios=0.0)
        (texto,) = calcular_valores_devolucoes(conn, loc)["explicacoes"].values()
        self.assertIn("frete/acréscimo/desconto do contrato: R$ 40,00", texto)
        self.assertNotIn("acessórios", texto)

    def test_so_acessorios_sem_frete(self):
        conn, loc = self._montar(acessorios=60.0)
        conn.execute("UPDATE locacoes SET frete=0 WHERE id=?", (loc,))
        (texto,) = calcular_valores_devolucoes(conn, loc)["explicacoes"].values()
        self.assertNotIn("frete/acréscimo/desconto", texto)
        self.assertIn("acessórios do contrato: R$ 60,00", texto)

    def test_a_composicao_do_valor_do_contrato_soma_os_acessorios_na_primeira_linha(self):
        conn, loc = self._montar(acessorios=60.0)
        conn.execute("UPDATE locacao_itens SET valor_calculado=115 WHERE locacao_id=?", (loc,))
        broca = _acessorio(conn, "Broca", 30.0)
        gravar_acessorios(conn, loc, [{"equipamento_id": broca, "descricao": "Broca", "quantidade": 2, "valor_unitario": 30.0, "valor_total": 60.0}])
        locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()
        comp = composicao_valor_contrato(conn, locacao, 215.0)
        self.assertEqual(comp["acessorios"], 60.0)
        self.assertEqual(comp["itens"][0]["total"], 115.0 + 40.0 + 60.0)
        self.assertEqual([(a["descricao"], a["quantidade"], a["valor_total"]) for a in comp["acessorios_itens"]], [("Broca", 2, 60.0)])

    def test_sem_acessorios_a_composicao_nao_traz_linhas_deles(self):
        conn, loc = self._montar(acessorios=0.0)
        locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()
        comp = composicao_valor_contrato(conn, locacao, 155.0)
        self.assertEqual((comp["acessorios"], comp["acessorios_itens"]), (0, []))

    def test_os_acessorios_nao_sao_itens_do_contrato(self):
        conn, loc = self._montar(acessorios=60.0)
        itens, em_posse = calcular_saldo_locacao(conn, loc)
        self.assertEqual(len(itens), 1)
        self.assertEqual(em_posse, 0)          # (tudo devolvido; o acessório nunca entra no saldo)


class TestFluxoPelasTelas(BaseComServidor):
    def _acessorio(self, nome=None, preco=25.0, status="disponivel", ativo=1):
        return self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status, ativo) VALUES (?, 'Acessórios', 'venda', 'unidade', ?, ?, ?) RETURNING id",
                         nome or f"Acessório {self._n()}", preco, status, ativo)[0][0]

    def _contrato_com_acessorios(self, **extra):
        """Um contrato de 10 peças por semana com 2 × A1 (25,00) e 3 × A2 (12,50). Devolve (contrato, cliente, equipamento, a1, a2)."""
        cli, eq = self._cliente(), self._equipamento()
        a1, a2 = self._acessorio(preco=25.0), self._acessorio(preco=12.5)
        r, loc = self._gerar(cli, [(eq, 10, "semana")], acessorio_id=[a1, a2], acessorio_qtd=[2, 3], **extra)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        return loc, cli, eq, a1, a2

    # ---------------------------------------------------------------------------------- contrato novo
    def test_contrato_novo_grava_os_acessorios_e_soma_ao_total(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios(desconto="10", acrescimo="5", frete="30")
        linhas = [tuple(r) for r in self._sql("SELECT equipamento_id, quantidade, valor_unitario, valor_total FROM locacao_acessorios WHERE locacao_id=? ORDER BY id", loc)]
        self.assertEqual(linhas, [(a1, 2, 25.0, 50.0), (a2, 3, 12.5, 37.5)])
        self.assertEqual(self._um("SELECT acessorios FROM locacoes WHERE id=?", loc), 87.5)
        itens = self._um("SELECT SUM(valor_calculado) FROM locacao_itens WHERE locacao_id=?", loc)
        esperado = round(itens + 87.5 - 10 + 5 + 30, 2)
        self.assertEqual(self._um("SELECT valor_original FROM locacoes WHERE id=?", loc), esperado)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), esperado)
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc), esperado)

    def test_o_preco_vem_do_catalogo_e_nao_do_formulario(self):
        cli, eq, a1 = self._cliente(), self._equipamento(), self._acessorio(preco=25.0)
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], acessorio_id=[a1], acessorio_qtd=[2], acessorio_preco=["0.01"], acessorio_valor=["0.01"], acessorios="0.01")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacao_acessorios WHERE locacao_id=?", loc), 50.0)
        self.assertEqual(self._um("SELECT acessorios FROM locacoes WHERE id=?", loc), 50.0)

    def test_sem_acessorios_o_contrato_e_o_de_sempre(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 3, "diaria")])
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._um("SELECT acessorios FROM locacoes WHERE id=?", loc), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_acessorios WHERE locacao_id=?", loc), 0)
        self.assertEqual(self._um("SELECT valor_original FROM locacoes WHERE id=?", loc), self._um("SELECT SUM(valor_calculado) FROM locacao_itens WHERE locacao_id=?", loc))

    def test_acessorio_recusado_nao_cria_o_contrato(self):
        cli, eq = self._cliente(), self._equipamento()
        sem_preco, inativo = self._acessorio(preco=0), self._acessorio(status="inativo")
        casos = [({"acessorio_id": [99999999], "acessorio_qtd": [1]}, "não existe mais"), ({"acessorio_id": [sem_preco], "acessorio_qtd": [1]}, "sem preço"),
                 ({"acessorio_id": [inativo], "acessorio_qtd": [1]}, "está inativo"), ({"acessorio_id": [inativo], "acessorio_qtd": ["-2"]}, "quantidade -2"),
                 ({"acessorio_id": [inativo], "acessorio_qtd": ["x"]}, "número inteiro")]
        for extra, trecho in casos:
            numero = f"REC-{self._n()}"
            r, loc = self._gerar(cli, [(eq, 1, "diaria")], numero=numero, **extra)
            self.assertEqual(r.tipo, "danger", (extra, r.msg))
            self.assertIn(trecho, r.msg)
            self.assertIsNone(loc, "o contrato não pode ter sido criado")

    def test_desconto_alto_considera_os_acessorios_no_valor_dos_itens(self):
        cli, eq, caro = self._cliente(), self._equipamento(diaria=1.0, semana=1.0, quinzena=1.0, mes=1.0), self._acessorio(preco=1000.0)
        # itens ~ R$ 1,00 e acessório R$ 1.000,00: um desconto de R$ 400 é ~40% do total dos itens — passa de 30% e pede confirmação; de R$ 100 (10%) não
        r, _ = self._gerar(cli, [(eq, 1, "diaria")], acessorio_id=[caro], acessorio_qtd=[1], desconto="400")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Confirme que o desconto está certo", r.msg)
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], acessorio_id=[caro], acessorio_qtd=[1], desconto="100")
        self.assertEqual(r.tipo, "success", r.msg)

    # ---------------------------------------------------------------------------------- editar
    def test_editar_mantem_o_preco_combinado_troca_quantidade_e_acrescenta(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        item = self._itens(loc)[0]
        linhas = [r[0] for r in self._sql("SELECT id FROM locacao_acessorios WHERE locacao_id=? ORDER BY id", loc)]
        self._sql("UPDATE equipamentos SET preco_venda=30 WHERE id=?", a1)           # o catálogo subiu, mas o contrato mantém os 25,00 combinados
        a3 = self._acessorio(preco=8.0)
        valor_antes = self._um("SELECT valor_original FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, cli, numero, [(item, eq, 10, "semana")],
                                  acessorio_id=[a1, a2, a3], acessorio_qtd=[4, 3, 5], acessorio_linha=[linhas[0], linhas[1], ""])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn("O valor do contrato mudou", r.msg)
        resultado = {tuple(r) for r in self._sql("SELECT equipamento_id, quantidade, valor_unitario, valor_total FROM locacao_acessorios WHERE locacao_id=?", loc)}
        self.assertEqual(resultado, {(a1, 4, 25.0, 100.0), (a2, 3, 12.5, 37.5), (a3, 5, 8.0, 40.0)})
        self.assertEqual(self._um("SELECT acessorios FROM locacoes WHERE id=?", loc), 177.5)
        self.assertEqual(self._um("SELECT valor_original FROM locacoes WHERE id=?", loc), round(valor_antes - 87.5 + 177.5, 2))
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc), round(valor_antes - 87.5 + 177.5, 2))

    def test_editar_tirando_todos_os_acessorios(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        itens = self._um("SELECT SUM(valor_calculado) FROM locacao_itens WHERE locacao_id=?", loc)
        r = self._editar_contrato(loc, cli, numero, [(self._itens(loc)[0], eq, 10, "semana")])        # (sem nenhuma linha de acessório)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_acessorios WHERE locacao_id=?", loc), 0)
        self.assertEqual((self._um("SELECT acessorios FROM locacoes WHERE id=?", loc), self._um("SELECT valor_original FROM locacoes WHERE id=?", loc)), (0, itens))

    def test_editar_com_acessorio_recusado_nao_muda_nada(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        antes = [tuple(r) for r in self._sql("SELECT * FROM locacao_acessorios WHERE locacao_id=? ORDER BY id", loc)]
        r = self._editar_contrato(loc, cli, numero, [(self._itens(loc)[0], eq, 10, "semana")], acessorio_id=[a1], acessorio_qtd=["-1"], acessorio_linha=[""])
        self.assertEqual(r.tipo, "danger")
        self.assertEqual(antes, [tuple(r) for r in self._sql("SELECT * FROM locacao_acessorios WHERE locacao_id=? ORDER BY id", loc)])

    def test_a_tela_de_edicao_traz_as_linhas_e_a_versao_muda_quando_os_acessorios_mudam(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        pagina = self._pedido("GET", f"/calculadora?locacao_id={loc}").corpo
        self.assertIn('id="add-acessorio"', pagina)
        existentes = json.loads(re.search(r'"acessoriosExistentes": (\[.*?\]),\s*"valorAtual"', pagina, re.S).group(1))
        self.assertEqual([(a["equipamento_id"], a["quantidade"], a["valor_unitario"]) for a in existentes], [(a1, 2, 25.0), (a2, 3, 12.5)])
        versao = TOKEN.search(pagina).group(1)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        # outra pessoa troca a quantidade de um acessório...
        self._editar_contrato(loc, cli, numero, [(self._itens(loc)[0], eq, 10, "semana")], acessorio_id=[a1], acessorio_qtd=[7], acessorio_linha=[""])
        # ...e quem abriu a tela antes tenta salvar: é barrado
        r = self._editar_contrato(loc, cli, numero, [(self._itens(loc)[0], eq, 10, "semana")], versao=versao)
        self.assertEqual(r.tipo, "warning")
        self.assertIn("alterado por outra pessoa", r.msg)

    # ---------------------------------------------------------------------------------- telas
    def test_ficha_do_contrato_mostra_os_acessorios_e_a_soma(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("<th>Acessório</th>", pagina)
        self.assertIn("ficam com o cliente (não voltam em devolução)", pagina)
        self.assertIn(self._um("SELECT nome FROM equipamentos WHERE id=?", a1), pagina)
        self.assertIn("R$ 87,50", pagina)
        self.assertRegex(pagina, r"<th scope=\"row\" class=\"faint\">Acessórios</th>")

    def test_ficha_de_contrato_sem_acessorios_nao_ganha_nada(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 3, "diaria")], frete="20")
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertNotIn("<th>Acessório</th>", pagina)
        self.assertNotIn("ficam com o cliente", pagina)
        self.assertNotIn(">Acessórios<", pagina)

    def test_relatorio_novo_so_ganha_a_coluna_quando_o_contrato_tem_acessorios(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        com = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total").corpo
        self.assertEqual(com.count('<th class="num">Acessórios (R$)</th>'), 2)             # o cabeçalho nas duas tabelas (contratado e calculado); as células também dizem "Acessórios (R$)", em data-rotulo (DEF-03, 16/11/2026)
        self.assertIn('"temAcessorios": true', com)
        cli2, eq2 = self._cliente(), self._equipamento()
        r, loc2 = self._gerar(cli2, [(eq2, 3, "diaria")])
        sem = self._pedido("GET", f"/locacoes/{loc2}/relatorio/novo?tipo=devolucao_total").corpo
        self.assertNotIn("Acessórios (R$)", sem)
        self.assertIn('"temAcessorios": false', sem)

    def test_financeiro_explica_de_onde_vem_a_conta(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        pagina = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento").corpo
        self.assertIn(f"Acessório: 2 × {self._um('SELECT nome FROM equipamentos WHERE id=?', a1)}", pagina)
        self.assertIn("+ R$ 50,00", pagina)

    def test_calculadora_oferece_a_secao_quando_ha_acessorios(self):
        cli = self._cliente()
        a = self._acessorio(preco=19.9)
        pagina = self._pedido("GET", f"/calculadora?cliente_id={cli}").corpo
        self.assertIn('id="add-acessorio"', pagina)
        self.assertIn('id="acessorio-template"', pagina)
        catalogo = json.loads(re.search(r'"acessorios": (\[.*?\]), "acessoriosExistentes"', pagina, re.S).group(1))
        self.assertIn((a, 19.9), [(x["id"], x["preco"]) for x in catalogo])

    # ---------------------------------------------------------------------------------- cobrança
    def test_a_devolucao_total_cobra_os_acessorios_uma_vez_e_fecha_o_contrato(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios(frete="30")
        outro_cli, outro_eq = self._cliente(), eq
        r, gemeo = self._gerar(outro_cli, [(outro_eq, 10, "semana")], frete="30")           # o mesmo contrato, sem acessórios
        item, item_gemeo = self._itens(loc)[0], self._itens(gemeo)[0]
        r = self._relatorio(loc, "devolucao_total", "RT-A", "2026-09-02T10:00", [(item, 10)])
        self.assertEqual(r.status, 303, r.msg)
        r = self._relatorio(gemeo, "devolucao_total", "RT-B", "2026-09-02T10:00", [(item_gemeo, 10)])
        com = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item)
        sem = self._um("SELECT SUM(valor_calculado) FROM relatorio_movimentacoes WHERE locacao_item_id=?", item_gemeo)
        self.assertEqual(round(com - sem, 2), 87.5)                                        # a diferença é exatamente a soma dos acessórios
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")      # acessório nunca segura o contrato aberto
        conn = database_mod.get_connection()
        try:
            texto = list(calcular_valores_devolucoes(conn, loc)["explicacoes"].values())[0]
        finally:
            conn.close()
        self.assertIn("acessórios do contrato: R$ 87,50", texto)
        self.assertIn("frete/acréscimo/desconto do contrato: R$ 30,00", texto)

    def test_a_simulacao_do_relatorio_traz_a_coluna_dos_acessorios_no_item_que_carrega(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios(frete="30")
        item = self._itens(loc)[0]
        r = self._pedido("GET", f"/locacoes/{loc}/relatorio/simular?tipo=devolucao_total&data_hora=2026-09-02T10:00&locacao_item_id={item}&quantidade=10&periodo=")
        dados = json.loads(r.corpo)
        (linha,) = dados["itens"]
        self.assertEqual((linha["acessorios"], linha["frete"]), (87.5, 30.0))
        self.assertEqual(round(linha["valor"] + linha["frete"] + linha["acessorios"], 2), linha["total"])

    def test_devolucao_parcial_so_leva_os_acessorios_quando_traz_o_primeiro_item(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        item = self._itens(loc)[0]
        self._relatorio(loc, "devolucao_parcial", "RP-1", "2026-09-02T10:00", [(item, 4)])
        conn = database_mod.get_connection()
        try:
            valores = calcular_valores_devolucoes(conn, loc)
            self.assertIn("acessórios do contrato: R$ 87,50", list(valores["explicacoes"].values())[0])
            self._relatorio(loc, "devolucao_total", "RP-2", "2026-09-03T10:00", [(item, 6)])
            valores = calcular_valores_devolucoes(conn, loc)
            textos = list(valores["explicacoes"].values())
            self.assertEqual(sum("acessórios do contrato" in t for t in textos), 1, "os acessórios entram numa única devolução")
        finally:
            conn.close()

    # ---------------------------------------------------------------------------------- excluir
    def test_excluir_o_contrato_apaga_os_acessorios(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        r = self._pedido("POST", f"/locacoes/{loc}/excluir", {})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_acessorios WHERE equipamento_id=?", a1), 0)

    def test_acessorio_usado_num_contrato_nao_pode_ser_excluido(self):
        loc, cli, eq, a1, a2 = self._contrato_com_acessorios()
        r = self._pedido("POST", f"/equipamentos/{a1}/excluir", {"confirmar_exclusao": "1"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("aparece em 1 contrato", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", a1), 1)

    # ---------------------------------------------------------------------------------- catálogo
    def test_o_catalogo_mostra_acessorios_e_o_formulario_oferece_o_tipo(self):
        a = self._acessorio(nome="Ponteira Teste Lista", preco=33.0)
        lista = self._pedido("GET", "/equipamentos").corpo
        self.assertIn("<h2>Acessórios (preço único)</h2>", lista)
        self.assertIn("Ponteira Teste Lista", lista)
        self.assertNotIn("Itens de venda avulsa", lista)
        self.assertIn("locação e acessórios", lista)
        formulario = self._pedido("GET", "/equipamentos/novo").corpo
        self.assertIn('<option value="venda">Acessório (preço único)</option>', formulario)
        self.assertNotIn("Venda avulsa", formulario)
        _ = a

    def test_acessorio_nao_guarda_quantidade_total(self):
        r = self._pedido("POST", "/equipamentos/novo", {"nome": "Broca Sem Estoque", "categoria": "Acessórios", "tipo_negocio": "venda", "tipo_precificacao": "pacote_periodo",
                                                          "unidade": "unidade", "preco_venda": "22", "quantidade_total": "5"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIsNone(self._um("SELECT quantidade_total FROM equipamentos WHERE nome='Broca Sem Estoque'"))


class TestSemAcessoriosNoCatalogo(BaseComServidor):
    def test_a_calculadora_nao_mostra_a_secao(self):
        cli = self._cliente()
        pagina = self._pedido("GET", f"/calculadora?cliente_id={cli}").corpo
        self.assertNotIn('id="add-acessorio"', pagina)
        self.assertNotIn('id="acessorios"', pagina)
        self.assertIn('"acessorios": []', pagina)


if __name__ == "__main__":
    unittest.main()
