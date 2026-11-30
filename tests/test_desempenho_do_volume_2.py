"""Testes da segunda rodada de desempenho (teste de volume de 5 anos, 13/10/2026): o que o dono marcou em "Desempenho que sobrou" e que não muda nada na tela.

- abertura do sistema: o valor de cada contrato só é conferido de novo quando a VERSÃO do sistema muda (com 20 mil contratos a conferência levava 8 s a cada abertura);
- lista de Contratos ordenada por valor: o valor mostrado de todos os candidatos sai de uma vez (valores_de_exibicao), não contrato a contrato;
- Financeiro: só a lista da aba aberta é lida, e o "valor livre" de cada contrato sai da própria consulta (uma consulta por contrato a menos).

Rodar com:
    python -m unittest tests.test_desempenho_do_volume_2
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import CHAVE_CONFERENCIA_DOS_CONTRATOS, SCHEMA_PATH
from app.routers import financeiro, locacoes
from app.utils import valor_livre_do_contrato
from tests.ajuda_servidor import BaseComServidor


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def _contrato(conn, numero, valor=100.0, origem="sistema", status="aberto"):
    return conn.execute(
        """INSERT INTO locacoes (numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
           VALUES (?, ?, ?, 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-09-08 08:00', ?, ?)""",
        (numero, origem, status, valor, valor)).lastrowid


class TestConferenciaDoInicio(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        for i in range(3):
            _contrato(self.conn, f"C-{i}")

    def _abrir(self, versao):
        """O passo do início do sistema, com a versão do código dada; devolve quantos contratos foram conferidos."""
        with mock.patch.object(database_mod, "_codigo_da_versao", return_value=versao), \
                mock.patch("app.utils.recalcular_valor_total_contrato") as conferir:
            database_mod._valores_dos_contratos(self.conn)
        for chamada in conferir.call_args_list:
            self.assertIs(chamada.kwargs.get("registrar_atualizacao"), False)     # a conferência do início não mexe no "atualizado em"
        return conferir.call_count

    def _guardada(self):
        linha = self.conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_CONFERENCIA_DOS_CONTRATOS,)).fetchone()
        return linha[0] if linha else None

    def test_a_primeira_abertura_confere_e_guarda_a_versao(self):
        self.assertEqual(self._abrir("abc1234"), 3)
        self.assertEqual(self._guardada(), "abc1234")

    def test_a_mesma_versao_nao_confere_de_novo(self):
        self._abrir("abc1234")
        self.assertEqual(self._abrir("abc1234"), 0)
        self.assertEqual(self._abrir("abc1234"), 0)

    def test_versao_nova_confere_uma_vez_e_guarda_a_nova(self):
        self._abrir("abc1234")
        self.assertEqual(self._abrir("def5678"), 3)
        self.assertEqual(self._guardada(), "def5678")
        self.assertEqual(self._abrir("def5678"), 0)

    def test_sem_git_confere_sempre_e_nao_guarda_nada(self):
        self.assertEqual(self._abrir(""), 3)
        self.assertEqual(self._abrir(""), 3)
        self.assertIsNone(self._guardada())

    def test_contrato_novo_nao_fica_sem_conferir_na_versao_nova(self):
        self._abrir("abc1234")
        _contrato(self.conn, "C-9")
        self.assertEqual(self._abrir("abc1234"), 0)          # mesma versão: quem criou o contrato já o recalculou na hora (as rotas fazem isso)
        self.assertEqual(self._abrir("outra"), 4)            # versão nova: todos de novo


class TestContratosPorValor(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        conn = sqlite3.connect(database_mod.DB_PATH)
        for i in range(1, 251):
            _contrato(conn, f"V-{i:04d}", valor=float(i))
        conn.commit()
        conn.close()

    def test_ordena_pelo_valor_mostrado_e_nao_calcula_contrato_a_contrato(self):
        chamadas = []
        original = locacoes.valor_exibicao_locacao

        def contar(conn, linha):
            chamadas.append(linha["id"])
            return original(conn, linha)

        with mock.patch.object(locacoes, "valor_exibicao_locacao", side_effect=contar):
            r = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc")
        self.assertEqual(r.status, 200)
        self.assertLess(r.corpo.index("V-0250"), r.corpo.index("V-0249"))
        self.assertLess(r.corpo.index("V-0249"), r.corpo.index("V-0211"))
        self.assertNotIn("V-0001", r.corpo)                        # primeira página só
        self.assertLessEqual(len(chamadas), locacoes.PAGE_SIZE)    # só as linhas da página, não os 250 candidatos

    def test_ordem_crescente(self):
        r = self._pedido("GET", "/locacoes?ordenar=valor&direcao=asc")
        self.assertEqual(r.status, 200)
        self.assertLess(r.corpo.index("V-0001"), r.corpo.index("V-0002"))


class TestFinanceiroSoDaAbertaUsada(BaseComServidor):
    def _sqls(self, caminho):
        vistas = []
        real = financeiro.get_connection

        def com_registro():
            conn = real()
            conn.set_trace_callback(vistas.append)
            return conn

        with mock.patch.object(financeiro, "get_connection", com_registro):
            r = self._pedido("GET", caminho)
        self.assertEqual(r.status, 200)
        return " ".join(" ".join(s.split()) for s in vistas)

    def test_aba_a_receber_so_le_as_contas_a_receber(self):
        sql = self._sqls("/financeiro?tab=receber")
        self.assertRegex(sql, r"FROM contas_receber cr LEFT JOIN clientes c")
        self.assertNotRegex(sql, r"FROM contas_pagar cp")
        self.assertNotRegex(sql, r"SELECT \* FROM v_fluxo_caixa")        # a lista do caixa (com o filtro de período do MEL-07) só se lê na aba Caixa

    def test_aba_a_pagar_so_le_as_contas_a_pagar(self):
        sql = self._sqls("/financeiro?tab=pagar")
        self.assertRegex(sql, r"FROM contas_pagar cp")
        self.assertNotRegex(sql, r"FROM contas_receber cr LEFT JOIN clientes c")
        self.assertNotRegex(sql, r"SELECT \* FROM v_fluxo_caixa")        # a lista do caixa (com o filtro de período do MEL-07) só se lê na aba Caixa

    def test_aba_do_caixa_so_le_o_caixa(self):
        sql = self._sqls("/financeiro?tab=caixa")
        self.assertRegex(sql, r"SELECT \* FROM v_fluxo_caixa WHERE .* ORDER BY .* LIMIT 40")           # a página do caixa, com o período (sem período: "WHERE 1 = 1")
        self.assertNotRegex(sql, r"FROM contas_receber cr LEFT JOIN clientes c")
        self.assertNotRegex(sql, r"FROM contas_pagar cp")


class TestValorLivreSemUmaConsultaPorContrato(unittest.TestCase):
    def test_o_valor_livre_sai_da_propria_consulta_e_bate_com_a_conta_de_antes(self):
        conn = _conn()
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        ids = []
        for i, (valor, pago, status) in enumerate([(100.0, 0.0, "aberto"), (250.0, 100.0, "parcial"), (80.0, 80.0, "pago"), (500.0, 0.0, "cancelado")]):
            loc = _contrato(conn, f"L-{i}", valor=valor)
            conn.execute("UPDATE locacoes SET cliente_id=? WHERE id=?", (cli, loc))
            conn.execute("INSERT INTO contas_receber (cliente_id, locacao_id, automatica, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 1, 'c', ?, ?, '2026-09-08', ?)",
                         (cli, loc, valor, pago, status))
            ids.append(loc)
        with mock.patch.object(financeiro, "valor_livre_do_contrato", side_effect=AssertionError("uma consulta por contrato")):
            livres = {c["id"]: c["livre"] for c in financeiro._contratos_com_valor_livre(conn)}
        # a conta cancelada não entra; a paga não tem valor livre; as outras: o que falta receber na conta automática
        self.assertEqual(livres, {ids[0]: 100.0, ids[1]: 150.0})
        for loc, livre in livres.items():
            self.assertEqual(livre, valor_livre_do_contrato(conn, loc))


if __name__ == "__main__":
    unittest.main()
