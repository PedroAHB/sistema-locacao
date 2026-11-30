"""Testes das partes que as rotas de salvar e de corrigir relatório (app/routers/relatorios_devolucao.py) têm em comum depois que as duas foram divididas (Fase 6):

- o objeto `_Formulario` tem de acompanhar, campo a campo, o que as duas rotas recebem do formulário (campo novo numa rota e esquecido no objeto = o dado nunca chega às conferências);
- a recusa de uma correção que deixaria o saldo de um item negativo (a rede de segurança que desfaz o que foi gravado).

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_relatorios_formulario_em_comum
"""
import dataclasses
import inspect
import sqlite3
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import relatorios_devolucao as rel


def _campos_da_rota(rota):
    """Os campos que a rota recebe do formulário (tudo menos a requisição e os números da URL)."""
    return {nome for nome in inspect.signature(rota).parameters if nome not in ("request", "locacao_id", "relatorio_id")}


class TestFormularioAcompanhaAsRotas(unittest.TestCase):
    def test_o_formulario_tem_os_mesmos_campos_da_rota_de_salvar_novo(self):
        self.assertEqual({f.name for f in dataclasses.fields(rel._Formulario)}, _campos_da_rota(rel.relatorio_novo_salvar))

    def test_o_formulario_tem_os_mesmos_campos_da_rota_de_corrigir(self):
        # (o "versao" é do aviso de edição simultânea: não é um campo do relatório, não entra no _Formulario)
        self.assertEqual({f.name for f in dataclasses.fields(rel._Formulario)}, _campos_da_rota(rel.relatorio_editar_salvar) - {"versao"})


class TestSaldoNegativoNaCorrecao(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
        self.addCleanup(self.conn.close)
        self.conn.execute("INSERT INTO clientes (nome) VALUES ('A')")
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 100)").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio)
               VALUES (1, 'C1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00')""").lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado) "
            "VALUES (?, ?, 'Roçadeira', 1, 'diaria', 100, 100)", (self.loc, self.equip)).lastrowid
        self.conn.commit()

    def _devolver(self, quantidade):
        rid = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, numero, tipo, data_hora_devolucao, finalizado) "
            "VALUES (?, 'R-1', 'devolucao_parcial', '2026-09-10 10:00', 1)", (self.loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, ?)", (rid, self.item, quantidade))

    def test_saldo_em_ordem_deixa_seguir(self):
        self._devolver(1)
        self.assertIsNone(rel._recusa_se_o_saldo_ficou_negativo(self.conn, "/volta", self.loc))

    def test_saldo_negativo_recusa_com_a_mensagem_e_desfaz_o_que_foi_gravado(self):
        self.conn.execute("INSERT INTO clientes (nome) VALUES ('gravado na mesma transação')")
        self._devolver(2)                                                       # devolve 2 de um contrato que só tem 1
        resposta = rel._recusa_se_o_saldo_ficou_negativo(self.conn, "/volta", self.loc)
        self.assertIsNotNone(resposta)
        local = resposta.headers["location"]
        self.assertTrue(local.startswith("/volta?"), local)
        mensagem = unquote_plus(parse_qs(urlparse(local).query)["msg"][0])
        self.assertIn('o saldo de "Roçadeira" negativo', mensagem)
        self.assertIn("Ajuste ou exclua esses relatórios primeiro", mensagem)
        # nada do que estava pendente na transação ficou: nem o cliente, nem a devolução
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes WHERE nome LIKE 'gravado%'").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM relatorios_devolucao").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
