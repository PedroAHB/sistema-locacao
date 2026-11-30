"""Testes da Fase A do teste de volume (30/09/2026): editar ou excluir relatório sem desencontrar contrato, equipamento e conta.

A.1 — Depois de lançada a Devolução total, editar uma devolução parcial (de 2 para 1 unidade) ou excluir uma parcial ou uma
assistência técnica deixava o contrato aberto com equipamento com o cliente, mas a conta a receber passava a ser o valor
"realizado" da Devolução total (R$ 127,11 de um contrato de R$ 23.640,25 num caso do teste). Regra decidida pelo dono do
sistema: a Devolução total que deixou de cobrir tudo vira Devolução parcial, com aviso na tela; o contrato continua aberto e
vale o valor inteiro até devolver o que sobrou. Além disso, contrato_totalmente_devolvido só vale com saldo em posse zero.

A.2 — Excluir o relatório de uma Troca deixava o equipamento que entrou no lugar no contrato ("em posse", em dobro). Agora ele
sai junto; se já tem movimentação em outro relatório (por exemplo uma devolução), a exclusão é recusada com explicação, e nada
é apagado em silêncio. Mudar o tipo de uma Troca para outro tipo segue a mesma regra.

A.3 — Voltar o pagamento de "Não recebido" para Automático não tira a restrição que essa marcação criou (decisão do dono do
sistema: manter), mas a tela avisa que o cliente continua restrito.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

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

from app.database import SCHEMA_PATH
from app.routers import locacoes, relatorios_devolucao
from app.routers.relatorios_devolucao import _criar_substitutos_de_troca
from app.utils import (
    calcular_saldo_locacao, contrato_totalmente_devolvido, rebaixar_total_sem_cobertura, recalcular_valor_total_contrato,
    snapshot_precos, valor_exibicao_locacao,
)

ROÇADEIRA = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 60.0, "preco_semana": 250.0, "preco_quinzena": 400.0, "preco_mes": 700.0}
DIESEL = {"tipo_precificacao": "pacote_periodo", "preco_diaria": 120.0, "preco_semana": 470.0, "preco_quinzena": 660.0, "preco_mes": 1300.0}
INICIO = "2026-09-20 08:00"


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _RequestFake:
    class state:
        usuario = "admin"


def _params(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return unquote_plus(_params(resposta).get("msg", [""])[0])


def _tipo(resposta):
    return _params(resposta).get("tipo", [""])[0]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        for modulo in (locacoes, relatorios_devolucao):
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        self.bet = self._equip("Roçadeira", ROÇADEIRA)
        self.diesel = self._equip("Roçadeira Diesel", DIESEL)
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-20', ?, '2099-01-01 10:00', 400, 400)""",
            (self.cli, INICIO)).lastrowid
        self.item = self._item(self.bet, 4)
        recalcular_valor_total_contrato(self.conn, self.loc)
        self.conn.commit()      # (as rotas desfazem o que ficou sem commit quando dão erro)

    # ------------------------------------------------------------------ dados
    def _equip(self, nome, precos):
        return self.conn.execute(
            """INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes)
               VALUES (?, 'locacao', ?, ?, ?, ?, ?)""",
            (nome, precos["tipo_precificacao"], precos["preco_diaria"], precos["preco_semana"], precos["preco_quinzena"], precos["preco_mes"]),
        ).lastrowid

    def _item(self, equip_id, qtd, precos=ROÇADEIRA):
        return self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario,
                                           valor_calculado, precos_json)
               VALUES (?, ?, 'item', ?, 'diaria', NULL, 0, ?)""",
            (self.loc, equip_id, qtd, snapshot_precos(precos))).lastrowid

    def _form(self, tipo, numero, itens, data_hora="2026-09-22T10:00", observacoes="", extra=None):
        """itens: lista de (item_id, quantidade) ou (item_id, quantidade, equipamento_substituto_id)."""
        dados = dict(
            tipo=tipo, numero_relatorio=numero, data_hora=data_hora, responsavel_recebimento="",
            condicao_equipamentos="", observacoes=observacoes, motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[i[0] for i in itens], quantidade=[i[1] for i in itens], periodo=["" for _ in itens],
            equipamento_substituto_id=[str(i[2]) if len(i) > 2 else "" for i in itens],
            patrimonio_retirado=["" for _ in itens], patrimonio_novo=["" for _ in itens],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[],
            horimetro_leitura=["" for _ in itens],
        )
        dados.update(extra or {})
        return dados

    def _novo(self, tipo, numero, itens, **kw):
        resp = relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form(tipo, numero, itens, **kw))
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        return self.conn.execute("SELECT id FROM relatorios_devolucao WHERE numero=?", (numero,)).fetchone()[0]

    def _editar(self, rel, tipo, numero, itens, **kw):
        return relatorios_devolucao.relatorio_editar_salvar(_RequestFake(), self.loc, rel, **self._form(tipo, numero, itens, **kw))

    def _excluir(self, rel):
        return relatorios_devolucao.relatorio_excluir(self.loc, rel)

    # ------------------------------------------------------------------ leituras
    def _tipo_do_relatorio(self, rel):
        return self.conn.execute("SELECT tipo FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone()[0]

    def _contrato(self):
        return dict(self.conn.execute("SELECT * FROM locacoes WHERE id=?", (self.loc,)).fetchone())

    def _conta(self):
        return dict(self.conn.execute("SELECT * FROM contas_receber WHERE locacao_id=? AND automatica=1", (self.loc,)).fetchone())

    def _em_posse(self):
        itens, _ = calcular_saldo_locacao(self.conn, self.loc)
        return {i["item_id"]: i["em_posse"] for i in itens}

    def _itens(self):
        return [r["id"] for r in self.conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id", (self.loc,)).fetchall()]


# ===================================================================================== A.1
class TestDevolucaoTotalSemCobertura(Base):
    def _parcial_2_e_total_2(self):
        parcial = self._novo("devolucao_parcial", "R-P", [(self.item, 2)], data_hora="2026-09-22T10:00")
        total = self._novo("devolucao_total", "R-T", [(self.item, 2)], data_hora="2026-09-25T10:00")
        return parcial, total

    def test_ponto_de_partida_a_total_fecha_o_contrato_pelo_valor_realizado(self):
        _, total = self._parcial_2_e_total_2()
        self.assertEqual(self._contrato()["status_operacional"], "encerrado")
        self.assertEqual(self._tipo_do_relatorio(total), "devolucao_total")
        self.assertNotEqual(self._conta()["valor"], 400.0)       # o realizado: devolveu antes do prazo

    def test_editar_a_parcial_para_menos_transforma_a_total_em_parcial_e_avisa(self):
        parcial, total = self._parcial_2_e_total_2()
        resp = self._editar(parcial, "devolucao_parcial", "R-P", [(self.item, 1)], data_hora="2026-09-22T10:00")
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Relatório atualizado.", _msg(resp))
        self.assertIn("A devolução total R-T virou devolução parcial porque ainda ficou 1 unidade com o cliente", _msg(resp))
        self.assertEqual(self._tipo_do_relatorio(total), "devolucao_parcial")
        self.assertEqual(self._tipo_do_relatorio(parcial), "devolucao_parcial")
        self.assertEqual(self._em_posse(), {self.item: 1})

    def test_o_contrato_reabre_e_a_conta_volta_ao_valor_do_contrato(self):
        parcial, _ = self._parcial_2_e_total_2()
        self._editar(parcial, "devolucao_parcial", "R-P", [(self.item, 1)], data_hora="2026-09-22T10:00")
        contrato = self._contrato()
        self.assertEqual(contrato["status_operacional"], "aberto")
        self.assertEqual(contrato["valor_total"], 400.0)
        self.assertEqual(self._conta()["valor"], 400.0)
        self.assertEqual(valor_exibicao_locacao(self.conn, contrato), 400.0)

    def test_excluir_a_parcial_tambem_transforma_a_total_em_parcial(self):
        parcial, total = self._parcial_2_e_total_2()
        resp = self._excluir(parcial)
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Relatório excluído.", _msg(resp))
        self.assertIn("virou devolução parcial porque ainda ficaram 2 unidades com o cliente", _msg(resp))
        self.assertEqual(self._tipo_do_relatorio(total), "devolucao_parcial")
        self.assertEqual(self._conta()["valor"], 400.0)
        self.assertEqual(self._contrato()["status_operacional"], "aberto")

    def test_a_assistencia_tecnica_nao_tira_equipamento_do_cliente_e_excluir_nao_muda_nada(self):
        # decisão do dono (10/11/2026): o técnico conserta na obra; a Devolução total seguinte leva tudo e excluir a assistência não converte nem reabre nada
        antes = self._em_posse()
        assistencia = self._novo("assistencia_tecnica", "R-A", [(self.item, 2)], data_hora="2026-09-21T10:00")
        self.assertEqual(self._em_posse(), antes)
        total = self._novo("devolucao_total", "R-T", [(self.item, 4)], data_hora="2026-09-25T10:00")
        resp = self._excluir(assistencia)
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório excluído."))
        self.assertEqual(self._tipo_do_relatorio(total), "devolucao_total")
        self.assertEqual(self._contrato()["status_operacional"], "encerrado")

    def test_edicao_que_nao_muda_o_saldo_continua_livre_e_sem_aviso(self):
        parcial, total = self._parcial_2_e_total_2()
        resp = self._editar(parcial, "devolucao_parcial", "R-P", [(self.item, 2)], data_hora="2026-09-22T10:00", observacoes="conferido")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório atualizado."))
        self.assertEqual(self._tipo_do_relatorio(total), "devolucao_total")
        self.assertEqual(self._contrato()["status_operacional"], "encerrado")

    def test_excluir_a_propria_total_nao_converte_nada(self):
        parcial, total = self._parcial_2_e_total_2()
        resp = self._excluir(total)
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório excluído."))
        self.assertEqual(self._tipo_do_relatorio(parcial), "devolucao_parcial")
        self.assertEqual(self._em_posse(), {self.item: 2})

    def test_sem_nenhuma_total_a_funcao_nao_faz_nada(self):
        self._novo("devolucao_parcial", "R-P", [(self.item, 1)])
        self.assertIsNone(rebaixar_total_sem_cobertura(self.conn, self.loc))

    def test_contrato_totalmente_devolvido_exige_saldo_zero(self):
        _, total = self._parcial_2_e_total_2()
        self.assertTrue(contrato_totalmente_devolvido(self.conn, self.loc, "aberto"))
        # uma remessa depois da total: sobra equipamento com o cliente, o contrato deixou de estar resolvido
        remessa = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'remessa', 'R-R', '2026-09-26 10:00')",
            (self.loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 1)", (remessa, self.item))
        self.assertFalse(contrato_totalmente_devolvido(self.conn, self.loc, "aberto"))
        self.assertTrue(contrato_totalmente_devolvido(self.conn, self.loc, "encerrado"))      # encerrado (inclui "não devolvido") continua valendo


# ===================================================================================== A.2
class TestExcluirTroca(Base):
    def _troca(self, equip_substituto, tipo="troca_parcial", qtd=2, numero="R-X", data="2026-09-24 10:00"):
        """Troca de `qtd` Roçadeiras por `qtd` equipamentos substitutos (como a rota faz: relatório + movimentação + item novo)."""
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
            (self.loc, tipo, numero, data)).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, equipamento_substituto_id, quantidade_substituta) VALUES (?, ?, ?, ?, ?)",
            (rel, self.item, qtd, equip_substituto, qtd))
        precos = DIESEL if equip_substituto == self.diesel else ROÇADEIRA
        _criar_substitutos_de_troca(self.conn, self.loc, [{
            "equipamento_id": equip_substituto, "descricao_original": "substituto", "quantidade": qtd, "numero_controle": None,
            "precos_json": snapshot_precos(precos), "item_original_id": self.item}], relatorio_id=rel)
        self.conn.commit()
        itens = self._itens()
        return rel, itens[-1]

    def test_excluir_a_troca_leva_junto_o_equipamento_que_entrou(self):
        rel, substituto = self._troca(self.diesel)
        self.assertEqual(self._em_posse(), {self.item: 2, substituto: 2})
        resp = self._excluir(rel)
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório excluído."))
        self.assertEqual(self._itens(), [self.item])
        self.assertEqual(self._em_posse(), {self.item: 4})       # o item que saiu volta ao saldo, sem peça em dobro
        self.assertIsNone(self.conn.execute("SELECT id FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone())

    def test_troca_total_pelo_mesmo_equipamento_tambem(self):
        rel, substituto = self._troca(self.bet, tipo="troca_total", qtd=4)
        self.assertEqual(self._em_posse(), {self.item: 4 - 4, substituto: 4})
        self._excluir(rel)
        self.assertEqual(self._itens(), [self.item])
        self.assertEqual(self._em_posse(), {self.item: 4})

    def test_recusa_se_o_substituto_ja_foi_devolvido_em_outro_relatorio(self):
        rel, substituto = self._troca(self.diesel)
        devolucao = self._novo("devolucao_parcial", "R-D", [(substituto, 1)], data_hora="2026-09-26T10:00")
        resp = self._excluir(rel)
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Não é possível excluir esta troca", _msg(resp))
        self.assertIn("Roçadeira Diesel", _msg(resp))
        self.assertIn("Exclua ou ajuste esses relatórios primeiro", _msg(resp))
        # nada foi apagado em silêncio: a troca, o substituto e a devolução dele continuam
        self.assertIsNotNone(self.conn.execute("SELECT id FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone())
        self.assertEqual(self._itens(), [self.item, substituto])
        self.assertIsNotNone(self.conn.execute("SELECT id FROM relatorios_devolucao WHERE id=?", (devolucao,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM relatorio_movimentacoes WHERE locacao_item_id=?", (substituto,)).fetchone()[0], 1)

    def test_depois_de_excluir_a_devolucao_do_substituto_a_troca_pode_ser_excluida(self):
        rel, substituto = self._troca(self.diesel)
        devolucao = self._novo("devolucao_parcial", "R-D", [(substituto, 1)], data_hora="2026-09-26T10:00")
        self.assertEqual(_tipo(self._excluir(rel)), "danger")
        self.assertEqual(_tipo(self._excluir(devolucao)), "success")
        self.assertEqual(_tipo(self._excluir(rel)), "success")
        self.assertEqual(self._itens(), [self.item])

    def test_a_troca_de_outro_relatorio_nao_leva_o_substituto_errado(self):
        rel1, subst1 = self._troca(self.diesel, qtd=1, numero="R-X1", data="2026-09-23 10:00")
        rel2, subst2 = self._troca(self.diesel, qtd=1, numero="R-X2", data="2026-09-24 10:00")
        self._excluir(rel1)
        self.assertEqual(self._itens(), [self.item, subst2])
        self.assertEqual(self._em_posse(), {self.item: 3, subst2: 1})

    def test_mudar_o_tipo_da_troca_desfaz_o_substituto(self):
        rel, substituto = self._troca(self.diesel)
        resp = self._editar(rel, "devolucao_parcial", "R-X", [(self.item, 2)], data_hora="2026-09-24T10:00")
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.assertEqual(self._itens(), [self.item])
        self.assertEqual(self._em_posse(), {self.item: 2})

    def test_mudar_o_tipo_da_troca_recusa_se_o_substituto_ja_foi_usado(self):
        rel, substituto = self._troca(self.diesel)
        self._novo("devolucao_parcial", "R-D", [(substituto, 1)], data_hora="2026-09-26T10:00")
        resp = self._editar(rel, "devolucao_parcial", "R-X", [(self.item, 2)], data_hora="2026-09-24T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Não é possível mudar o tipo desta troca", _msg(resp))
        self.assertEqual(self._tipo_do_relatorio(rel), "troca_parcial")
        self.assertEqual(self._itens(), [self.item, substituto])

    def test_editar_a_troca_sem_mudar_o_tipo_nao_mexe_no_substituto(self):
        rel, substituto = self._troca(self.diesel)
        resp = self._editar(rel, "troca_parcial", "R-X", [(self.item, 2, self.diesel)], data_hora="2026-09-24T10:00", observacoes="peça com defeito")
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.assertEqual(self._itens(), [self.item, substituto])

    def test_excluir_outro_tipo_de_relatorio_continua_igual(self):
        parcial = self._novo("devolucao_parcial", "R-P", [(self.item, 1)])
        resp = self._excluir(parcial)
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório excluído."))
        self.assertEqual(self._itens(), [self.item])


# ===================================================================================== A.3
class TestVoltarDeNaoRecebido(Base):
    def _status(self, status_financeiro):
        return locacoes.atualizar_status(self.loc, status_financeiro=status_financeiro, status_operacional=None, confirmar_ajuste="")

    def _cliente(self):
        return dict(self.conn.execute("SELECT * FROM clientes WHERE id=?", (self.cli,)).fetchone())

    def test_nao_recebido_restringe_e_voltar_mantem_a_restricao_e_avisa(self):
        self.assertEqual(_msg(self._status("nao_recebido")), "Situação atualizada.")
        cliente = self._cliente()
        self.assertEqual((cliente["restricao"], cliente["ativo"], cliente["restricao_motivo"]), (1, 0, "Contrato com pagamento não recebido"))
        resp = self._status("pendente")
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Situação atualizada.", _msg(resp))
        self.assertIn('O cliente "Maria Construções" continua com restrição ("Contrato com pagamento não recebido") e inativo.', _msg(resp))
        self.assertIn("Para liberar, abra a ficha dele em Clientes.", _msg(resp))
        cliente = self._cliente()
        self.assertEqual((cliente["restricao"], cliente["ativo"]), (1, 0))       # decisão: nada é liberado sozinho

    def test_sem_aviso_quando_o_status_nao_vinha_de_nao_recebido(self):
        resp = self._status("cortesia")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Situação atualizada."))
        resp = self._status("pendente")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Situação atualizada."))

    def test_sem_aviso_quando_o_cliente_ja_foi_liberado(self):
        self._status("nao_recebido")
        self.conn.execute("UPDATE clientes SET restricao=0, restricao_motivo=NULL, ativo=1 WHERE id=?", (self.cli,))
        self.conn.commit()
        resp = self._status("pendente")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Situação atualizada."))

    def test_sem_aviso_quando_a_restricao_tem_outro_motivo(self):
        self._status("nao_recebido")
        self.conn.execute("UPDATE clientes SET restricao_motivo='Cheque devolvido' WHERE id=?", (self.cli,))
        self.conn.commit()
        resp = self._status("pendente")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Situação atualizada."))

    def test_continuar_em_nao_recebido_nao_avisa(self):
        self._status("nao_recebido")
        resp = self._status("nao_recebido")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Situação atualizada."))


if __name__ == "__main__":
    unittest.main()
