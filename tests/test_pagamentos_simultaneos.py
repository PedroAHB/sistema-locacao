"""Testes: dois pedidos que gravam ao mesmo tempo não passam pelo mesmo saldo.

Achado da auditoria de 05/10/2026 (ACH-01): numa conta de R$ 100,00, 8 pagamentos de R$ 100,00 disparados juntos deixaram de R$ 200,00 a
R$ 700,00 no Caixa (em 10 de 12 rodadas), porque cada pedido lia o saldo antes de o outro gravar. Agora todo pedido que grava (POST) abre a
transação de escrita (BEGIN IMMEDIATE) antes de conferir qualquer coisa: o segundo espera o primeiro terminar e então vê o saldo atualizado.
Como efeito, "número já em uso" (relatório, patrimônio) também passa a valer quando dois pedidos chegam juntos, em vez de dar erro 500.

Rodar com:
    python -m unittest tests.test_pagamentos_simultaneos
"""
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database
from tests.ajuda_servidor import BaseComServidor

PAGAMENTO = {"valor": "100", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"}


class TestConexaoDoPedido(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.antigo = (database.DB_PATH, database.DATA_DIR)
        database.DATA_DIR, database.DB_PATH = Path(self.tmp.name), Path(self.tmp.name) / "t.db"
        c = sqlite3.connect(database.DB_PATH)
        c.execute("CREATE TABLE t (a)")
        c.commit()
        c.close()

    def tearDown(self):
        database.DB_PATH, database.DATA_DIR = self.antigo
        self.tmp.cleanup()

    def test_fora_de_um_pedido_que_grava_a_conexao_nao_abre_transacao(self):
        conn = database.get_connection()
        try:
            self.assertFalse(conn.in_transaction)
        finally:
            conn.close()

    def test_pedido_que_grava_comeca_a_transacao_de_escrita_e_barra_o_outro_escritor(self):
        marca = database.marcar_pedido_de_gravacao(True)
        try:
            conn = database.get_connection()
            self.assertTrue(conn.in_transaction)
            outro = sqlite3.connect(database.DB_PATH, timeout=0.2)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    outro.execute("BEGIN IMMEDIATE")
            finally:
                outro.close()
            # quem só lê não espera
            leitor = sqlite3.connect(database.DB_PATH, timeout=0.2)
            try:
                self.assertEqual(leitor.execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)
            finally:
                leitor.close()
            conn.close()          # sem commit: a transação some e o outro escritor entra
            outro = sqlite3.connect(database.DB_PATH, timeout=0.2)
            try:
                outro.execute("BEGIN IMMEDIATE")
                outro.rollback()
            finally:
                outro.close()
        finally:
            database.desmarcar_pedido_de_gravacao(marca)

    def test_leitura_somente_abre_so_para_ler_mesmo_num_pedido_que_grava(self):
        marca = database.marcar_pedido_de_gravacao(True)
        try:
            with database.leitura_somente():
                conn = database.get_connection()
                self.assertFalse(conn.in_transaction)
                conn.close()
            # saindo do bloco, o pedido volta a ser de gravação
            conn = database.get_connection()
            self.assertTrue(conn.in_transaction)
            conn.close()
        finally:
            database.desmarcar_pedido_de_gravacao(marca)

    def test_desmarcar_volta_ao_modo_de_leitura(self):
        marca = database.marcar_pedido_de_gravacao(True)
        database.desmarcar_pedido_de_gravacao(marca)
        conn = database.get_connection()
        try:
            self.assertFalse(conn.in_transaction)
        finally:
            conn.close()


class TestMenuNaoEntraNaFila(unittest.TestCase):
    """O menu (base_ctx) só lê: num pedido que grava, enquanto a rota segura a escrita, ele não pode esperar por ela."""

    def test_base_ctx_nao_espera_a_transacao_de_escrita_da_rota(self):
        import os
        from types import SimpleNamespace
        from unittest import mock
        from app.utils import base_ctx
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        antigo = (database.DB_PATH, database.DATA_DIR)
        try:
            database.DATA_DIR, database.DB_PATH = Path(tmp.name), Path(tmp.name) / "menu.db"
            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database.atualizar_esquema_do_arquivo(database.DB_PATH)
            marca = database.marcar_pedido_de_gravacao(True)
            try:
                rota = database.get_connection()           # a rota já segura a escrita
                self.assertTrue(rota.in_transaction)
                original = sqlite3.connect
                with mock.patch.object(sqlite3, "connect", lambda *a, **k: original(*a, **{**k, "timeout": 0.3})):
                    ctx = base_ctx(SimpleNamespace(query_params={}, state=SimpleNamespace()), "dashboard")
                self.assertEqual(ctx["pendentes_count"], 0)
                rota.close()
            finally:
                database.desmarcar_pedido_de_gravacao(marca)
        finally:
            database.DB_PATH, database.DATA_DIR = antigo
            tmp.cleanup()

    def test_os_metodos_que_gravam(self):
        from app.main import METODOS_QUE_GRAVAM
        self.assertEqual(set(METODOS_QUE_GRAVAM), {"POST", "PUT", "PATCH", "DELETE"})
        self.assertNotIn("GET", METODOS_QUE_GRAVAM)


class TestNoSistema(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()

    def _disparar(self, n, fazer):
        """Roda `fazer(i)` em n threads ao mesmo tempo e devolve as respostas."""
        respostas = [None] * n
        largada = threading.Barrier(n)

        def alvo(i):
            largada.wait()
            respostas[i] = fazer(i)
        ths = [threading.Thread(target=alvo, args=(i,)) for i in range(n)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        return respostas

    def _conta_a_receber(self, valor=100):
        self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": self.cli, "descricao": f"corrida {self._n()}", "valor": str(valor), "vencimento": "2026-12-01",
                                                          "forma_pagamento": "", "locacao_id": ""})
        return self._um("SELECT id FROM contas_receber ORDER BY id DESC LIMIT 1")

    def test_oito_pagamentos_juntos_numa_conta_de_cem_entra_um_so(self):
        for _ in range(5):
            conta = self._conta_a_receber(100)
            resp = self._disparar(8, lambda i: self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", PAGAMENTO))
            self.assertEqual([r.status for r in resp], [303] * 8, [r.corpo[:80] for r in resp if r.status != 303])
            self.assertEqual(sum(1 for r in resp if r.tipo == "success"), 1, [r.msg for r in resp])
            self.assertEqual(self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE conta_receber_id=?", conta), 100.0)
            self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_receber WHERE id=?", conta)[0], (100.0, "pago"))
            for r in resp:
                if r.tipo != "success":      # quem chegou depois vê a conta já paga (ou o valor passando do saldo): recusa com mensagem
                    self.assertEqual(r.tipo, "danger")
                    self.assertTrue("já está paga" in r.msg or "ultrapassar" in r.msg, r.msg)

    def test_pagamentos_simultaneos_de_conta_a_pagar(self):
        forn = self._sql("INSERT INTO fornecedores (razao_social) VALUES (?) RETURNING id", f"F {self._n()}")[0][0]
        self._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": forn, "descricao": "corrida", "valor": "100", "vencimento": "2026-12-01", "categoria": "T"})
        conta = self._um("SELECT id FROM contas_pagar ORDER BY id DESC LIMIT 1")
        resp = self._disparar(8, lambda i: self._pedido("POST", f"/financeiro/pagar/{conta}/pagamento", PAGAMENTO))
        self.assertEqual(sum(1 for r in resp if r.tipo == "success"), 1)
        self.assertEqual(self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE conta_pagar_id=?", conta), 100.0)

    def test_pagamentos_simultaneos_na_conta_de_um_contrato(self):
        eq = self._equipamento(diaria=5.0)
        r, loc = self._gerar(self.cli, [(eq, 20, "diaria")])
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", loc)       # R$ 100,00
        resp = self._disparar(6, lambda i: self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", PAGAMENTO))
        self.assertEqual(sum(1 for r in resp if r.tipo == "success"), 1)
        self.assertEqual(self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE conta_receber_id=?", conta), 100.0)
        self.assertEqual(self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), "pago")

    def test_pagamentos_parciais_somam_ate_o_saldo_e_nunca_passam(self):
        conta = self._conta_a_receber(100)
        parcial = dict(PAGAMENTO, valor="30")
        resp = self._disparar(8, lambda i: self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", parcial))
        aceitos = sum(1 for r in resp if r.tipo == "success")
        self.assertEqual(aceitos, 3)                    # 3 x 30 = 90; o quarto (120) passaria de 100
        self.assertEqual(self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE conta_receber_id=?", conta), 90.0)

    def test_pagamentos_em_contas_diferentes_ao_mesmo_tempo_entram_todos(self):
        contas = [self._conta_a_receber(100) for _ in range(6)]
        resp = self._disparar(6, lambda i: self._pedido("POST", f"/financeiro/receber/{contas[i]}/pagamento", PAGAMENTO))
        self.assertEqual([r.tipo for r in resp], ["success"] * 6, [r.corpo[:100] for r in resp])
        for c in contas:
            self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_receber WHERE id=?", c)[0], (100.0, "pago"))

    def test_recusa_nao_deixa_o_banco_travado(self):
        conta = self._conta_a_receber(100)
        recusa = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", dict(PAGAMENTO, valor="999"))
        self.assertEqual(recusa.tipo, "danger")
        # o pedido seguinte grava na hora (se a transação da recusa tivesse ficado aberta, esperaria 5 s e daria "locked")
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", PAGAMENTO).tipo, "success")

    def test_relatorios_simultaneos_com_o_mesmo_numero_so_um_entra_e_ninguem_leva_erro_500(self):
        eq = self._equipamento(diaria=5.0)
        r, loc = self._gerar(self.cli, [(eq, 20, "diaria")])
        item = self._itens(loc)[0]
        resp = self._disparar(6, lambda i: self._relatorio(loc, "devolucao_parcial", "MESMO-NUMERO", "2026-09-10T10:00", [(item, 2)]))
        self.assertEqual([r.status for r in resp], [303] * 6, [r.corpo[:80] for r in resp if r.status != 303])
        self.assertEqual(sum(1 for r in resp if r.tipo in ("success", "warning")), 1)
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE numero='MESMO-NUMERO'"), 1)
        self.assertTrue(all("já está em uso" in r.msg for r in resp if r.tipo == "danger"), [r.msg for r in resp])

    def test_unidades_simultaneas_com_o_mesmo_patrimonio_nao_dao_erro_500(self):
        eq = self._equipamento(tipo="pacote_periodo", diaria=100.0)
        resp = self._disparar(6, lambda i: self._pedido("POST", f"/equipamentos/{eq}/unidades/novo", {"patrimonio": "PAT-CORRIDA", "observacoes": "", "horimetro_ativo": "", "horimetro_inicial": ""}))
        self.assertEqual([r.status for r in resp], [303] * 6, [r.corpo[:80] for r in resp if r.status != 303])
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE patrimonio='PAT-CORRIDA'"), 1)

    def test_leituras_nao_esperam_a_fila_de_gravacao(self):
        # uma tela de leitura abre normalmente enquanto vários pedidos gravam
        conta = self._conta_a_receber(100)
        resp = self._disparar(6, lambda i: self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", dict(PAGAMENTO, valor="10")) if i % 2 == 0
                              else self._pedido("GET", "/financeiro?tab=receber"))
        self.assertTrue(all(r.status in (200, 303) for r in resp), [r.status for r in resp])


if __name__ == "__main__":
    unittest.main()
