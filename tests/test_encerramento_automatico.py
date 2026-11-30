"""Testes do encerramento automático do contrato (app/utils/: sincronizar_encerramento, marcar_nao_devolvido;
app/routers/locacoes.py: rota /nao-devolvido). Roda sobre um banco SQLite em memória criado a partir de
app/schema.sql — nunca toca o banco real.

Regras:
- não existe mais o botão "Fechar contrato" nem o status "Aguardando encerramento": o contrato se encerra
  SOZINHO assim que todo o equipamento sai do cliente (devolvido ou trocado; a assistência técnica não tira nada) e há ao menos
  um relatório — e reabre sozinho se voltar a haver equipamento com o cliente;
- só reabre o que o sistema mesmo encerrou; um contrato marcado como "não devolvido" fica encerrado;
- a única decisão manual que sobrou é "Marcar como não devolvido": só com o prazo vencido e equipamento ainda
  com o cliente, e aplica Não devolvido, Não recebido e a restrição do cliente;
- o financeiro (conta a receber, pagamento) segue funcionando como antes.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.routers import dashboard, locacoes
from app.utils import (
    STATUS_LABELS, marcar_nao_devolvido, recalcular_valor_total_contrato, registrar_recebimento_do_contrato,
    saldo_a_receber_do_contrato, sincronizar_encerramento, status_do_contrato,
)

RAIZ = Path(__file__).resolve().parent.parent


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    """Contrato de R$ 320 com 2 peças, término previsto no futuro; `devolver(qtd)` lança um relatório."""

    PREVISTA = "2099-01-01 10:00"

    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self._novo_contrato(self.PREVISTA)
        self.conn.commit()

    def _novo_contrato(self, prevista, origem="sistema"):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, ?, 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', ?, 320, 320)""",
            (self.cli, f"C-{prevista[:4]}-{origem}", origem, prevista),
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 2, 320)", (loc,)
        ).lastrowid
        recalcular_valor_total_contrato(self.conn, loc)
        return loc

    def relatorio(self, qtd, tipo="devolucao_total", quando="2026-09-10 10:00", item=None, loc=None):
        loc = loc or self.loc
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
            (loc, tipo, f"R-{tipo}-{quando}-{qtd}", quando)).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, ?, ?)",
            (rel, item or self.item, qtd, 160.0 * qtd if tipo.startswith("devolucao") else None))
        recalcular_valor_total_contrato(self.conn, loc)  # o que as rotas de relatório fazem ao salvar
        self.conn.commit()
        return rel

    def locacao(self, loc=None):
        return dict(self.conn.execute("SELECT * FROM locacoes WHERE id=?", (loc or self.loc,)).fetchone())

    def cliente(self):
        return dict(self.conn.execute("SELECT * FROM clientes WHERE id=?", (self.cli,)).fetchone())

    def situacao(self):
        return status_do_contrato(self.conn, self.loc)


class TestEncerraSozinho(Base):
    def test_devolucao_total_encerra_o_contrato(self):
        self.relatorio(2)
        loc = self.locacao()
        self.assertEqual((loc["status_operacional"], loc["encerramento_automatico"]), ("encerrado", 1))
        self.assertEqual(loc["data_devolucao_real"], "2026-09-10 10:00")  # a data do último relatório
        self.assertEqual(self.situacao(), "encerrado")

    def test_devolucoes_parciais_so_encerram_na_que_zera_o_saldo(self):
        self.relatorio(1, "devolucao_parcial", "2026-09-05 10:00")
        self.assertEqual(self.locacao()["status_operacional"], "aberto")
        self.assertEqual(self.situacao(), "devolvido_parcial")
        self.relatorio(1, "devolucao_parcial", "2026-09-08 15:30")
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")
        self.assertEqual(self.locacao()["data_devolucao_real"], "2026-09-08 15:30")

    def test_troca_total_que_tira_tudo_tambem_encerra(self):
        self.relatorio(2, "troca_total", "2026-09-05 10:00")
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")

    def test_assistencia_tecnica_nao_encerra_nem_com_a_quantidade_toda(self):
        # o técnico conserta na obra: o equipamento continua com o cliente e o contrato só fecha com a devolução (decisão do dono, 10/11/2026)
        self.relatorio(2, "assistencia_tecnica", "2026-09-06 10:00")
        self.assertEqual((self.locacao()["status_operacional"], self.locacao()["encerramento_automatico"]), ("aberto", 0))
        self.relatorio(2, "devolucao_total", "2026-09-08 10:00")
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")

    def test_sem_relatorio_nao_encerra(self):
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self.locacao()["status_operacional"], "aberto")
        self.assertEqual(self.situacao(), "andamento")

    def test_com_equipamento_ainda_com_o_cliente_continua_aberto(self):
        self.relatorio(1, "devolucao_parcial")
        self.assertEqual((self.locacao()["status_operacional"], self.locacao()["encerramento_automatico"]), ("aberto", 0))

    def test_o_prazo_vencer_nunca_encerra(self):
        vencido = self._novo_contrato("2000-01-01 10:00")
        self.assertEqual(self.locacao(vencido)["status_operacional"], "aberto")
        self.assertEqual(status_do_contrato(self.conn, vencido), "pendente")

    def test_contrato_migrado_nao_e_mexido(self):
        migrado = self._novo_contrato("2098-01-01 10:00", origem="migrado")
        self.relatorio(2, loc=migrado, item=self.item)
        sincronizar_encerramento(self.conn, migrado)
        self.assertEqual(self.locacao(migrado)["status_operacional"], "aberto")

    def test_chamar_de_novo_nao_muda_nada(self):
        self.relatorio(2)
        antes = self.locacao()
        sincronizar_encerramento(self.conn, self.loc)
        sincronizar_encerramento(self.conn, self.loc)
        self.assertEqual(self.locacao(), antes)

    def test_a_data_de_devolucao_acompanha_o_ultimo_relatorio_se_ele_for_editado(self):
        rel = self.relatorio(2)
        self.conn.execute("UPDATE relatorios_devolucao SET data_hora_devolucao='2026-09-12 09:00' WHERE id=?", (rel,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self.locacao()["data_devolucao_real"], "2026-09-12 09:00")


class TestReabreSozinho(Base):
    def setUp(self):
        super().setUp()
        self.rel = self.relatorio(2)  # encerra
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")

    def _reaberto(self):
        loc = self.locacao()
        return (loc["status_operacional"], loc["encerramento_automatico"], loc["data_devolucao_real"])

    def test_uma_nova_remessa_reabre(self):
        self.relatorio(1, "remessa", "2026-09-15 10:00")
        self.assertEqual(self._reaberto(), ("aberto", 0, None))
        self.assertEqual(self.situacao(), "devolvido_parcial")

    def test_excluir_o_relatorio_de_devolucao_reabre(self):
        self.conn.execute("DELETE FROM relatorios_devolucao WHERE id=?", (self.rel,))  # cascade nas movimentações
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self._reaberto(), ("aberto", 0, None))
        self.assertEqual(self.situacao(), "andamento")

    def test_corrigir_o_relatorio_para_uma_quantidade_menor_reabre(self):
        self.conn.execute("UPDATE relatorio_movimentacoes SET quantidade=1 WHERE relatorio_id=?", (self.rel,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self._reaberto()[0], "aberto")

    def test_aumentar_a_quantidade_do_contrato_reabre(self):
        self.conn.execute("UPDATE locacao_itens SET quantidade=3 WHERE id=?", (self.item,))
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.assertEqual(self._reaberto()[0], "aberto")

    def test_devolvendo_de_novo_fecha_de_novo(self):
        self.relatorio(1, "remessa", "2026-09-15 10:00")
        self.assertEqual(self.locacao()["status_operacional"], "aberto")
        self.relatorio(1, "devolucao_total", "2026-09-20 10:00")
        self.assertEqual(self._reaberto(), ("encerrado", 1, "2026-09-20 10:00"))


class TestNaoReabreOQueNaoFoiEncerradoPeloSistema(Base):
    def test_contrato_encerrado_antes_da_regra_continua_encerrado(self):
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado', encerramento_automatico=0 WHERE id=?", (self.loc,))
        sincronizar_encerramento(self.conn, self.loc)  # há equipamento com o cliente, mas ele não foi fechado pelo sistema
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")
        self.assertEqual(self.situacao(), "nao_devolvido")


class TestFinanceiroContinuaFuncionando(Base):
    def test_a_conta_a_receber_segue_o_valor_realizado_e_o_pagamento_funciona(self):
        self.relatorio(2)
        self.assertEqual(self.locacao()["status_financeiro"], "pendente")  # encerrar sozinho não mexe no financeiro
        self.assertEqual(saldo_a_receber_do_contrato(self.conn, self.loc), 320.0)
        conta = self.conn.execute("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", (self.loc,)).fetchone()["id"]
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, conta, 120.0))
        self.assertEqual((self.locacao()["status_financeiro"], saldo_a_receber_do_contrato(self.conn, self.loc)), ("parcial", 200.0))
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, conta, 200.0))
        self.assertEqual((self.locacao()["status_financeiro"], saldo_a_receber_do_contrato(self.conn, self.loc)), ("pago", 0.0))
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")  # pagar não reabre nem fecha nada

    def test_devolucao_antecipada_fecha_pelo_valor_realmente_cobrado(self):
        self.relatorio(1, "devolucao_parcial", "2026-09-02 10:00")
        self.relatorio(1, "devolucao_parcial", "2026-09-03 10:00")
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")
        self.assertEqual(saldo_a_receber_do_contrato(self.conn, self.loc), 320.0)  # 2 × R$ 160 realizados


class TestMarcarNaoDevolvido(Base):
    def setUp(self):
        super().setUp()
        self.vencido = self._novo_contrato("2000-01-01 10:00")
        self.conn.commit()

    def test_prazo_vencido_com_equipamento_marca_e_restringe_o_cliente(self):
        erro, info = marcar_nao_devolvido(self.conn, self.vencido)
        self.assertIsNone(erro)
        self.assertEqual(info["em_posse"], 2)
        loc = self.locacao(self.vencido)
        self.assertEqual((loc["status_operacional"], loc["status_financeiro"], loc["encerramento_automatico"]), ("encerrado", "nao_recebido", 0))
        self.assertEqual(status_do_contrato(self.conn, self.vencido), "nao_devolvido")
        self.assertEqual((self.cliente()["restricao"], self.cliente()["ativo"]), (1, 0))

    def test_prazo_ainda_nao_venceu_e_recusado(self):
        erro, info = marcar_nao_devolvido(self.conn, self.loc)
        self.assertIn("ainda não venceu", erro)
        self.assertIsNone(info)
        self.assertEqual((self.locacao()["status_operacional"], self.cliente()["restricao"]), ("aberto", 0))

    def test_se_tudo_ja_voltou_o_contrato_ja_esta_encerrado_e_nao_ha_o_que_marcar(self):
        self.relatorio(2, loc=self.vencido)  # devolveu tudo: o sistema já o encerrou sozinho
        erro, _ = marcar_nao_devolvido(self.conn, self.vencido)
        self.assertEqual(erro, "Este contrato já está encerrado.")

    def test_contrato_aberto_sem_nenhum_equipamento_com_o_cliente_e_recusado(self):
        self.conn.execute("UPDATE locacao_itens SET quantidade=0 WHERE locacao_id=?", (self.vencido,))
        erro, _ = marcar_nao_devolvido(self.conn, self.vencido)
        self.assertIn("Todo o equipamento já voltou", erro)

    def test_contrato_ja_encerrado_inexistente_ou_migrado(self):
        self.assertIsNone(marcar_nao_devolvido(self.conn, self.vencido)[0])
        self.assertEqual(marcar_nao_devolvido(self.conn, self.vencido)[0], "Este contrato já está encerrado.")
        self.assertEqual(marcar_nao_devolvido(self.conn, 9999)[0], "Contrato não encontrado. Volte à lista e abra de novo.")
        migrado = self._novo_contrato("2001-01-01 10:00", origem="migrado")
        self.assertEqual(marcar_nao_devolvido(self.conn, migrado)[0], "Contrato não encontrado. Volte à lista e abra de novo.")

    def test_depois_de_marcado_um_relatorio_novo_nao_reabre(self):
        marcar_nao_devolvido(self.conn, self.vencido)
        self.relatorio(1, "devolucao_parcial", "2026-09-20 10:00", loc=self.vencido)
        self.assertEqual(self.locacao(self.vencido)["status_operacional"], "encerrado")
        self.assertEqual(status_do_contrato(self.conn, self.vencido), "nao_devolvido")

    def test_se_o_cliente_devolver_tudo_depois_o_contrato_passa_a_devolvido(self):
        marcar_nao_devolvido(self.conn, self.vencido)
        self.relatorio(2, "devolucao_total", "2026-09-20 10:00", loc=self.vencido)
        self.assertEqual(status_do_contrato(self.conn, self.vencido), "encerrado")


class TestRota(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(locacoes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.vencido = self._novo_contrato("2000-01-01 10:00")
        self.conn.commit()

    class _Request:
        class state:
            usuario = "Teste"

    def _msg(self, resposta):
        return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])

    def test_marca_e_avisa_do_pagamento_e_da_restricao(self):
        resp = locacoes.marcar_contrato_nao_devolvido(self._Request(), self.vencido)
        self.assertIn("Não recebido", self._msg(resp))
        self.assertIn("restrição", self._msg(resp))
        self.assertEqual(self.locacao(self.vencido)["status_operacional"], "encerrado")

    def test_recusa_volta_para_o_contrato_com_o_motivo(self):
        resp = locacoes.marcar_contrato_nao_devolvido(self._Request(), self.loc)  # prazo no futuro
        self.assertEqual(urlparse(resp.headers["location"]).path, f"/locacoes/{self.loc}")
        self.assertIn("ainda não venceu", self._msg(resp))
        self.assertEqual(self.locacao()["status_operacional"], "aberto")

    def test_as_rotas_de_fechar_e_encerrar_deixaram_de_existir(self):
        caminhos = {r.path for r in locacoes.router.routes}
        self.assertNotIn("/locacoes/{locacao_id}/fechar", caminhos)
        self.assertNotIn("/locacoes/{locacao_id}/encerrar", caminhos)
        self.assertIn("/locacoes/{locacao_id}/nao-devolvido", caminhos)


class TestSemBotaoNemStatusDeEncerramento(unittest.TestCase):
    def test_o_status_aguardando_encerramento_deixou_de_existir(self):
        self.assertNotIn("aguardando_encerramento", STATUS_LABELS)
        self.assertNotIn("aguardando_encerramento", dashboard.CORES_STATUS)
        self.assertNotIn("aguardando_encerramento", dashboard.ORDEM_STATUS)

    def test_telas_sem_referencia_ao_fechamento_manual(self):
        for nome in ("locacoes_detalhe.html", "dashboard.html", "locacoes_lista.html"):
            html = (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8")
            for proibido in ("Fechar contrato", "/fechar", "Aguardando encerramento", "aguardando_encerramento"):
                self.assertFalse(proibido in html, f"{nome} ainda menciona {proibido!r}")
        self.assertFalse((RAIZ / "app" / "templates" / "locacoes_fechar.html").exists())

    def test_tela_do_contrato_so_oferece_marcar_como_nao_devolvido(self):
        html = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn("pode_marcar_nao_devolvido", html)
        self.assertIn('action="/locacoes/{{ locacao.id }}/nao-devolvido"', html)
        self.assertIn("Marcar como não devolvido", html)


class TestContratosJaExistentesNaInicializacao(Base):
    def test_contrato_com_tudo_devolvido_que_ficou_aberto_e_encerrado_ao_iniciar(self):
        # como estava no banco antes desta regra: relatório de devolução total e o contrato ainda "aberto"
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R-ANTIGO', '2026-09-11 09:00')",
            (self.loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 2, 320)", (rel, self.item))
        self.conn.commit()
        self.assertEqual(self.locacao()["status_operacional"], "aberto")
        ensure_schema_upgrades(self.conn)
        self.assertEqual(self.locacao()["status_operacional"], "encerrado")
        self.assertEqual(self.locacao()["data_devolucao_real"], "2026-09-11 09:00")


if __name__ == "__main__":
    unittest.main()
