"""Testes: o número de patrimônio de uma unidade não muda enquanto ela está com um cliente.

O contrato guarda o número do patrimônio como texto. Renomear uma unidade que está no cliente (P1 para P9) desligava a
unidade do contrato: ela aparecia livre e foi alugada de novo, ficando em dois contratos ao mesmo tempo (auditoria de
30/09/2026). Agora a troca do número é recusada enquanto a unidade está com um cliente e liberada depois da
devolução (a regra escolhida: só enquanto estiver com um cliente; o histórico de contratos já encerrados não bloqueia).

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import equipamentos
from app.utils import validar_patrimonios

_seq = count(1)


class _NoCloseConnection(sqlite3.Connection):
    """As rotas fecham a conexão ao final; o close() desta conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def _msg(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0]


def _tipo(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query).get("tipo", [""])[0]


class TestPatrimonioNaoRenomeiaComACliente(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(equipamentos, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Gerador', 'locacao')").lastrowid
        self.unidade = self._unidade("P1")

    def _unidade(self, patrimonio):
        return self.conn.execute(
            "INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?)", (self.equip, patrimonio)).lastrowid

    def _contrato(self, patrimonio, status="aberto"):
        n = next(_seq)
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
        loc = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, ?, 'sistema', ?)",
            (cliente, f"AUD-{n}", status)).lastrowid
        item = self.conn.execute(
            """INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle)
               VALUES (?, ?, 'Gerador', 1, ?)""", (loc, self.equip, patrimonio)).lastrowid
        return loc, item

    def _relatorio(self, loc, item, tipo, retirado=None, novo=None):
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, '2026-09-29 10:00')",
            (loc, tipo, f"R-{next(_seq)}")).lastrowid
        self.conn.execute(
            """INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, patrimonio_retirado, patrimonio_novo)
               VALUES (?, ?, 1, ?, ?)""", (rel, item, retirado, novo))

    def _editar(self, unidade_id, patrimonio, observacoes="", horimetro_ativo=""):
        return equipamentos.unidade_editar(self.equip, unidade_id, patrimonio=patrimonio, observacoes=observacoes,
                                           horimetro_ativo=horimetro_ativo)

    def _patrimonio(self, unidade_id):
        return self.conn.execute("SELECT patrimonio FROM equipamento_unidades WHERE id=?", (unidade_id,)).fetchone()[0]

    # ---- o que continua funcionando
    def test_unidade_sem_nenhum_contrato_pode_mudar_de_numero(self):
        resp = self._editar(self.unidade, "P9")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._patrimonio(self.unidade), "P9")

    def test_unidade_devolvida_em_contrato_encerrado_pode_mudar_de_numero(self):
        loc, item = self._contrato("P1", status="encerrado")
        self._relatorio(loc, item, "devolucao_total")
        resp = self._editar(self.unidade, "P9")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._patrimonio(self.unidade), "P9")

    def test_contrato_aberto_onde_a_unidade_ja_foi_devolvida_nao_bloqueia(self):
        # o contrato segue aberto por causa de outro item, mas esta unidade já voltou
        loc, item = self._contrato("P1")
        self._relatorio(loc, item, "devolucao_parcial")
        resp = self._editar(self.unidade, "P9")
        self.assertEqual(_tipo(resp), "success")

    def test_depois_da_devolucao_o_numero_pode_mudar(self):
        loc, item = self._contrato("P1")
        self.assertEqual(_tipo(self._editar(self.unidade, "P9")), "danger")
        self._relatorio(loc, item, "devolucao_total")
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,))
        self.assertEqual(_tipo(self._editar(self.unidade, "P9")), "success")
        self.assertEqual(self._patrimonio(self.unidade), "P9")

    def test_mexer_so_nas_observacoes_com_a_unidade_no_cliente_continua_permitido(self):
        self._contrato("P1")
        resp = self._editar(self.unidade, "P1", observacoes="pintada de amarelo", horimetro_ativo="1")
        self.assertEqual(_tipo(resp), "success")
        linha = self.conn.execute("SELECT patrimonio, observacoes, horimetro_ativo FROM equipamento_unidades WHERE id=?", (self.unidade,)).fetchone()
        self.assertEqual((linha[0], linha[1], linha[2]), ("P1", "pintada de amarelo", 1))

    def test_o_numero_digitado_com_espacos_iguais_ao_atual_nao_conta_como_troca(self):
        self._contrato("P1")
        self.assertEqual(_tipo(self._editar(self.unidade, "  P1  ")), "success")

    # ---- o que passa a ser recusado
    def test_unidade_com_cliente_nao_muda_de_numero(self):
        loc, _ = self._contrato("P1")
        numero = self.conn.execute("SELECT numero_contrato FROM locacoes WHERE id=?", (loc,)).fetchone()[0]
        resp = self._editar(self.unidade, "P9")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn('A unidade "P1" está com um cliente', _msg(resp))
        self.assertIn(f"contrato {numero}", _msg(resp))
        self.assertIn("registre a devolução antes de mudar o número", _msg(resp))
        self.assertIn("inative-a e cadastre outra", _msg(resp))
        self.assertEqual(self._patrimonio(self.unidade), "P1")

    def test_recusar_nao_mexe_nas_observacoes_nem_no_horimetro(self):
        self._contrato("P1")
        self._editar(self.unidade, "P9", observacoes="nova observação", horimetro_ativo="1")
        linha = self.conn.execute("SELECT patrimonio, observacoes, horimetro_ativo FROM equipamento_unidades WHERE id=?", (self.unidade,)).fetchone()
        self.assertEqual((linha[0], linha[1], linha[2]), ("P1", None, 0))

    def test_unidade_entregue_como_substituta_de_uma_troca_tambem_esta_com_o_cliente(self):
        p2 = self._unidade("P2")
        loc, item = self._contrato("P1")
        self._relatorio(loc, item, "troca_parcial", retirado="P1", novo="P2")
        self.assertEqual(_tipo(self._editar(p2, "P22")), "danger")  # a que entrou no lugar está com o cliente
        self.assertEqual(self._patrimonio(p2), "P2")
        self.assertEqual(_tipo(self._editar(self.unidade, "P11")), "success")  # a que saiu já voltou
        self.assertEqual(self._patrimonio(self.unidade), "P11")

    def test_a_recusa_vale_para_contrato_migrado_da_planilha_tambem(self):
        n = next(_seq)
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES (?)", (f"Cliente {n}",)).lastrowid
        loc = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_operacional) VALUES (?, ?, 'migrado', 'aberto')",
            (cliente, f"PLAN-{n}")).lastrowid
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle) VALUES (?, ?, 'Gerador', 1, 'P1')",
            (loc, self.equip))
        resp = self._editar(self.unidade, "P9")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn(f"contrato PLAN-{n}", _msg(resp))  # sem número de contrato do sistema, cita o número da planilha
        self.assertEqual(self._patrimonio(self.unidade), "P1")

    # ---- o caso reproduzido na auditoria
    def test_caso_da_auditoria_a_mesma_unidade_nao_vai_para_dois_contratos(self):
        self._contrato("P1")  # AUD-003: a unidade P1 no cliente
        self.assertEqual(_tipo(self._editar(self.unidade, "P9")), "danger")  # antes: "Unidade atualizada."
        # e, como o número não mudou, alugar a mesma unidade de novo continua sendo recusado
        erro = validar_patrimonios(self.conn, [{"equipamento_id": self.equip, "numero": "P1", "quantidade": 1}])
        self.assertIsNotNone(erro)
        self.assertIn("já está com o cliente", erro)

    # ---- o que já existia segue igual
    def test_numero_repetido_continua_sendo_recusado(self):
        self._unidade("P2")
        resp = self._editar(self.unidade, "P2")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn('Já existe uma unidade cadastrada com o patrimônio "P2"', _msg(resp))

    def test_numero_vazio_continua_sendo_recusado(self):
        self.assertEqual(_tipo(self._editar(self.unidade, "   ")), "danger")
        self.assertEqual(self._patrimonio(self.unidade), "P1")

    def test_unidade_de_outro_equipamento_nao_e_lida_como_a_atual(self):
        outro = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Roçadeira', 'locacao')").lastrowid
        self._contrato("P1")
        # o id da unidade não pertence ao equipamento informado: nada é lido nem gravado, e nada quebra
        equipamentos.unidade_editar(outro, self.unidade, patrimonio="P9", observacoes="", horimetro_ativo="")
        self.assertEqual(self._patrimonio(self.unidade), "P1")  # o UPDATE já filtrava pelo equipamento


if __name__ == "__main__":
    unittest.main()
