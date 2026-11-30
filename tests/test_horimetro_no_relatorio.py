"""Teste de app/routers/locacoes.py: registrar (ou editar) um relatório de qualquer tipo, exceto
remessa, permite atualizar ali mesmo o horímetro da unidade de um item que tem "Controlar horímetro"
ligado — sem precisar ir em Equipamentos editar a unidade depois. Reaproveita
manut.registrar_leitura (o mesmo mecanismo do cadastro de unidade e do "Atualizar horímetro" na tela
do equipamento), então equipamento_unidades e a Linha do tempo já refletem sozinhos.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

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
from app.routers import relatorios_devolucao
from app.utils import unidades_para_selecao


class _NoCloseConnection(sqlite3.Connection):
    """A rota fecha a conexão ao final (conn.close()); pra conseguir ler o resultado depois no
    teste, o close() dessa conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class _RequestFake:
    class state:
        usuario = "admin"


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(relatorios_devolucao, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Gerador Elétrico', 'locacao', 'por_peca_dia', 10.0)"
        ).lastrowid
        self.unidade = self.conn.execute(
            "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo, horimetro_atual) "
            "VALUES (?, 'GER-01', 1, 100.0)",
            (self.equip,),
        ).lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (numero_contrato, origem, status_operacional, data_evento,
                                     data_hora_inicio, data_devolucao_prevista)
               VALUES ('C-1', 'sistema', 'aberto', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00')"""
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle) "
            "VALUES (?, ?, 'Gerador Elétrico', 1, 'GER-01')",
            (self.loc, self.equip),
        ).lastrowid
        self.conn.commit()  # a rota pode fazer rollback() num caminho de erro — sem commit, isso apagaria a fixture

    def _unidade_atual(self):
        return dict(self.conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (self.unidade,)).fetchone())

    def _leituras(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM horimetro_leituras WHERE unidade_id=? ORDER BY id", (self.unidade,)
        ).fetchall()]

    def _salvar(self, tipo="devolucao_parcial", quantidade=1, horimetro_leitura="", numero_relatorio="R-1"):
        return relatorios_devolucao.relatorio_novo_salvar(
            _RequestFake(), self.loc, tipo=tipo, numero_relatorio=numero_relatorio,
            data_hora="2026-09-10T10:00", responsavel_recebimento="",
            condicao_equipamentos="", observacoes="", motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=[""],
            equipamento_substituto_id=[""], patrimonio_retirado=[""], patrimonio_novo=[""],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[],
            horimetro_leitura=[horimetro_leitura],
        )

    def _editar(self, relatorio_id, tipo="devolucao_parcial", quantidade=1, horimetro_leitura="", numero_relatorio="R-1"):
        return relatorios_devolucao.relatorio_editar_salvar(
            _RequestFake(), self.loc, relatorio_id, tipo=tipo, numero_relatorio=numero_relatorio,
            data_hora="2026-09-10T10:00", responsavel_recebimento="",
            condicao_equipamentos="", observacoes="", motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=[""],
            equipamento_substituto_id=[""], patrimonio_retirado=[""], patrimonio_novo=[""],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[],
            horimetro_leitura=[horimetro_leitura],
        )


class TestAtualizaHorimetroAoRegistrarRelatorio(Base):
    def test_devolucao_parcial_com_leitura_atualiza_a_unidade(self):
        resp = self._salvar(tipo="devolucao_parcial", quantidade=1, horimetro_leitura="150.5")
        self.assertIn("Relatório registrado", _msg(resp))
        unidade = self._unidade_atual()
        self.assertEqual(unidade["horimetro_atual"], 150.5)
        leituras = self._leituras()
        self.assertEqual(len(leituras), 1)
        self.assertEqual((leituras[0]["leitura"], leituras[0]["origem"], leituras[0]["responsavel"]), (150.5, "manual", "admin"))

    def test_sem_leitura_informada_nao_mexe_na_unidade(self):
        resp = self._salvar(tipo="devolucao_parcial", quantidade=1, horimetro_leitura="")
        self.assertIn("Relatório registrado", _msg(resp))
        self.assertEqual(self._unidade_atual()["horimetro_atual"], 100.0)
        self.assertEqual(self._leituras(), [])

    def test_leitura_menor_que_a_atual_e_recusada_sem_gravar_nada_do_relatorio(self):
        resp = self._salvar(tipo="devolucao_parcial", quantidade=1, horimetro_leitura="50")
        self.assertIn("só aumenta", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM relatorios_devolucao").fetchone()[0], 0)
        self.assertEqual(self._unidade_atual()["horimetro_atual"], 100.0)

    def test_remessa_ignora_a_leitura_de_horimetro(self):
        # remessa é o único tipo excluído do pedido — mesmo informando uma leitura pro item com
        # horímetro (aqui com quantidade 0, só para caber na remessa de um segundo item comum,
        # sem unidade — a serializada não pode receber remessa na própria linha), ela não é usada
        equip2 = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 20.0)"
        ).lastrowid
        item2 = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) "
            "VALUES (?, ?, 'Roçadeira', 1)",
            (self.loc, equip2),
        ).lastrowid
        self.conn.commit()
        resp = relatorios_devolucao.relatorio_novo_salvar(
            _RequestFake(), self.loc, tipo="remessa", numero_relatorio="R-1",
            data_hora="2026-09-10T10:00", responsavel_recebimento="",
            condicao_equipamentos="", observacoes="", motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item, item2], quantidade=[0, 2], periodo=["", "diaria"],
            equipamento_substituto_id=["", ""], patrimonio_retirado=["", ""], patrimonio_novo=["", ""],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[],
            horimetro_leitura=["999", ""],
        )
        self.assertIn("Relatório registrado", _msg(resp))
        self.assertEqual(self._unidade_atual()["horimetro_atual"], 100.0)
        self.assertEqual(self._leituras(), [])

    def test_item_sem_horimetro_ativo_ignora_leitura_informada_por_engano(self):
        self.conn.execute("UPDATE equipamento_unidades SET horimetro_ativo=0 WHERE id=?", (self.unidade,))
        self.conn.commit()
        resp = self._salvar(tipo="devolucao_parcial", quantidade=1, horimetro_leitura="200")
        self.assertIn("Relatório registrado", _msg(resp))
        self.assertEqual(self._unidade_atual()["horimetro_atual"], 100.0)  # não mudou: continua desligado


class TestAtualizaHorimetroAoEditarRelatorio(Base):
    def test_editar_relatorio_com_nova_leitura_atualiza_a_unidade(self):
        criado = self._salvar(tipo="devolucao_parcial", quantidade=1, horimetro_leitura="")
        self.assertIn("Relatório registrado", _msg(criado))
        relatorio_id = self.conn.execute("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", (self.loc,)).fetchone()["id"]
        resp = self._editar(relatorio_id, horimetro_leitura="175")
        self.assertIn("Relatório atualizado", _msg(resp))
        self.assertEqual(self._unidade_atual()["horimetro_atual"], 175.0)


class TestUnidadesParaSelecaoExpoeHorimetro(unittest.TestCase):
    def test_unidade_com_horimetro_ativo_traz_o_valor_atual(self):
        conn = _conn()
        equip = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Gerador', 'locacao')").lastrowid
        conn.execute(
            "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo, horimetro_atual) "
            "VALUES (?, 'GER-02', 1, 42.5)",
            (equip,),
        )
        conn.execute(
            "INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'GER-03')", (equip,)
        )
        unidades = {u["patrimonio"]: u for u in unidades_para_selecao(conn)[equip]}
        self.assertEqual((unidades["GER-02"]["horimetro_ativo"], unidades["GER-02"]["horimetro_atual"]), (True, 42.5))
        self.assertEqual((unidades["GER-03"]["horimetro_ativo"], unidades["GER-03"]["horimetro_atual"]), (False, None))


if __name__ == "__main__":
    unittest.main()
