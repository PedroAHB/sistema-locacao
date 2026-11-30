"""Testes do passo B.1 do teste de volume (30/09/2026): datas de contrato e de relatório conferidas no servidor.

Antes, o contrato gerado ou editado com início em 30/02 era gravado (a ficha abria, mas a devolução dava "Algo deu errado");
um relatório com 30/02 dava erro 500; e um relatório com data de 2020 num contrato de 2026 era aceito (cobrava 1 dia e a
data ficava antes do início na linha do tempo). O campo de data do navegador impede digitar 30/02, mas uma data colada ou um
pedido de outro lugar passava. Agora (reaproveitando app/validacao.py, do Financeiro):

- a Calculadora (gerar e editar) e o relatório (novo e editar) recusam dia que não existe, ano fora de 2000 a 2100 e hora que
  não existe, com mensagem simples e sem gravar;
- o relatório não pode ser anterior ao início do contrato ("A devolução não pode ser antes do início do contrato, que foi em
  DD/MM/AAAA HH:MM"; o substantivo muda com o tipo: remessa, troca, assistência técnica);
- na edição do contrato, o novo início não pode ficar depois de um relatório já lançado;
- relatório com data no FUTURO é aceito, com aviso (decisão do dono do sistema), até 30 dias à frente de hoje; mais longe que isso só com a confirmação da pessoa (DAT-04 do teste de
  datas de 19/10/2026: tests/test_data_a_frente.py);
- a prévia do valor do relatório (GET /relatorio/simular) não dá erro com data que não existe.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import json
import sqlite3
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import calculadora, relatorios_devolucao
from app.validacao import data_ainda_nao_chegou, data_anterior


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


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    return _consulta(resposta).get("tipo", [""])[0]


INICIO = "2026-09-20T08:00"
TERMINO = "2026-10-20T08:00"


class TestComparacoesDeData(unittest.TestCase):
    def test_data_anterior_com_hora(self):
        self.assertTrue(data_anterior("2026-09-20 07:59", "2026-09-20 08:00"))
        self.assertFalse(data_anterior("2026-09-20 08:00", "2026-09-20 08:00"))
        self.assertFalse(data_anterior("2026-09-20 08:01", "2026-09-20 08:00"))

    def test_quando_uma_so_tem_o_dia_compara_o_dia(self):
        self.assertFalse(data_anterior("2026-09-20", "2026-09-20 08:00"))       # mesmo dia não é "antes"
        self.assertFalse(data_anterior("2026-09-20 07:00", "2026-09-20"))
        self.assertTrue(data_anterior("2026-09-19", "2026-09-20 08:00"))

    def test_vazio_nao_e_anterior(self):
        for a, b in (("", "2026-09-20"), ("2026-09-20", None), (None, None)):
            self.assertFalse(data_anterior(a, b))

    def test_data_ainda_nao_chegou(self):
        agora = datetime(2026, 9, 30, 12, 0)
        self.assertTrue(data_ainda_nao_chegou("2026-09-30 12:01", agora))
        self.assertFalse(data_ainda_nao_chegou("2026-09-30 12:00", agora))
        self.assertTrue(data_ainda_nao_chegou("2026-10-01", agora))
        self.assertFalse(data_ainda_nao_chegou("2026-09-30", agora))             # só o dia: hoje não é futuro
        self.assertFalse(data_ainda_nao_chegou("", agora))


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        for modulo in (calculadora, relatorios_devolucao):
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 60, 250)").lastrowid

    # ------------------------------------------------------------------ contrato
    def _gerar(self, numero="C-1", **extra):
        dados = dict(
            cliente_id=self.cli, numero_contrato=numero, obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio=INICIO, data_hora_termino_prevista=TERMINO,
            desconto=0, acrescimo=0, frete=0, equipamento_id=[self.equip], quantidade=[4], periodo=["semana"],
            numero_controle=[""], excecao_restricao="", excecao_motivo="", confirmar_desconto="", confirmar_inicio_distante="")
        dados.update(extra)
        return calculadora.gerar(_RequestFake(), **dados)

    def _contrato_pronto(self):
        resp = self._gerar()
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.loc = self.conn.execute("SELECT id FROM locacoes WHERE numero_contrato='C-1'").fetchone()[0]
        self.item = self.conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=?", (self.loc,)).fetchone()[0]
        self.conn.commit()      # (as rotas desfazem o que ficou sem commit quando dão erro)

    def _editar_contrato(self, **extra):
        dados = dict(
            cliente_id=self.cli, numero_contrato="C-1", obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio=INICIO, data_hora_termino_prevista=TERMINO, desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[4], periodo=["semana"], numero_controle=[""], item_id=[str(self.item)],
            excecao_restricao="", excecao_motivo="", confirmar_desconto="", confirmar_inicio_distante="")
        dados.update(extra)
        return calculadora.editar(_RequestFake(), self.loc, **dados)

    def _contrato(self):
        return dict(self.conn.execute("SELECT * FROM locacoes WHERE id=?", (self.loc,)).fetchone())

    # ------------------------------------------------------------------ relatório
    def _form(self, tipo, numero, quantidade, data_hora, **extra):
        dados = dict(
            tipo=tipo, numero_relatorio=numero, data_hora=data_hora, responsavel_recebimento="",
            condicao_equipamentos="", observacoes="", motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=["semana" if tipo == "remessa" else ""],
            equipamento_substituto_id=[""], patrimonio_retirado=[""], patrimonio_novo=[""],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[], horimetro_leitura=[""], confirmar_data_distante="",
        )
        dados.update(extra)
        return dados

    def _novo(self, tipo, numero, quantidade, data_hora, **extra):
        return relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form(tipo, numero, quantidade, data_hora, **extra))

    def _editar_relatorio(self, rel, tipo, numero, quantidade, data_hora, **extra):
        return relatorios_devolucao.relatorio_editar_salvar(_RequestFake(), self.loc, rel, **self._form(tipo, numero, quantidade, data_hora, **extra))

    def _n_relatorios(self):
        return self.conn.execute("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", (self.loc,)).fetchone()[0]

    def _relatorio(self, numero):
        return dict(self.conn.execute("SELECT * FROM relatorios_devolucao WHERE numero=?", (numero,)).fetchone())


class TestContratoNovo(Base):
    def test_o_caminho_feliz_continua_igual(self):
        resp = self._gerar()
        self.assertEqual((_tipo(resp), self.conn.execute("SELECT data_hora_inicio, data_devolucao_prevista FROM locacoes").fetchone()[:]),
                         ("success", ("2026-09-20 08:00", "2026-10-20 08:00")))

    def test_dia_que_nao_existe_no_inicio_e_recusado(self):
        resp = self._gerar(data_hora_inicio="2026-02-30T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("O início do contrato não é uma data válida", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0], 0)

    def test_dia_que_nao_existe_no_termino_e_recusado(self):
        resp = self._gerar(data_hora_termino_prevista="2026-11-31T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("O término previsto não é uma data válida", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0], 0)

    def test_ano_fora_do_intervalo_e_hora_que_nao_existe(self):
        resp = self._gerar(data_hora_inicio="1999-09-20T08:00")
        self.assertIn("o ano precisa estar entre 2000 e 2100", _msg(resp))
        resp = self._gerar(data_hora_termino_prevista="2101-01-01T08:00")
        self.assertIn("o ano precisa estar entre 2000 e 2100", _msg(resp))
        resp = self._gerar(data_hora_inicio="2026-09-20T25:00")
        self.assertIn("hora que não existe", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0], 0)

    def test_data_vazia_continua_com_a_mensagem_de_sempre(self):
        resp = self._gerar(data_hora_inicio="")
        self.assertEqual(_msg(resp), "Informe a data/hora de início e o término previsto do contrato.")

    def test_a_recusa_nao_grava_itens_nem_contas(self):
        self._gerar(data_hora_inicio="2026-02-30T10:00")
        for tabela in ("locacao_itens", "contas_receber"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0], 0, tabela)


class TestEditarContrato(Base):
    def setUp(self):
        super().setUp()
        self._contrato_pronto()

    def test_editar_sem_mexer_nas_datas_continua_funcionando(self):
        resp = self._editar_contrato()
        self.assertEqual(_tipo(resp), "success", _msg(resp))

    def test_dia_que_nao_existe_e_recusado_e_o_contrato_nao_muda(self):
        antes = self._contrato()
        resp = self._editar_contrato(data_hora_inicio="2026-02-30T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("O início do contrato não é uma data válida", _msg(resp))
        self.assertEqual(self._contrato()["data_hora_inicio"], antes["data_hora_inicio"])
        resp = self._editar_contrato(data_hora_termino_prevista="2026-04-31T10:00")
        self.assertIn("O término previsto não é uma data válida", _msg(resp))
        self.assertEqual(self._contrato()["data_devolucao_prevista"], antes["data_devolucao_prevista"])

    def test_o_inicio_nao_pode_passar_de_um_relatorio_ja_lancado(self):
        self.assertEqual(_tipo(self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T10:00")), "success")
        resp = self._editar_contrato(data_hora_inicio="2026-09-26T08:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn('O início do contrato (26/09/2026 08:00) não pode ficar depois do relatório "R-1" (25/09/2026 10:00)', _msg(resp))
        self.assertIn("Corrija a data desse relatório primeiro", _msg(resp))
        self.assertEqual(self._contrato()["data_hora_inicio"], "2026-09-20 08:00")

    def test_antecipar_o_inicio_ou_deixar_antes_do_relatorio_e_permitido(self):
        self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T10:00")
        resp = self._editar_contrato(data_hora_inicio="2026-09-24T08:00")
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.assertEqual(self._contrato()["data_hora_inicio"], "2026-09-24 08:00")
        resp = self._editar_contrato(data_hora_inicio="2026-09-25T09:00")           # antes da hora do relatório
        self.assertEqual(_tipo(resp), "success", _msg(resp))

    def test_contrato_sem_relatorio_pode_mudar_o_inicio_livremente(self):
        resp = self._editar_contrato(data_hora_inicio="2026-10-01T08:00")
        self.assertEqual(_tipo(resp), "success", _msg(resp))


class TestRelatorioNovo(Base):
    def setUp(self):
        super().setUp()
        self._contrato_pronto()

    def test_o_caminho_feliz_continua_igual(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T10:00")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório registrado."))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2026-09-25 10:00")

    def test_dia_que_nao_existe_e_recusado_sem_gravar(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, "2026-02-30T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("A data do relatório não é uma data válida", _msg(resp))
        self.assertEqual(self._n_relatorios(), 0)

    def test_hora_que_nao_existe_e_ano_errado(self):
        self.assertIn("hora que não existe", _msg(self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T24:30")))
        self.assertIn("o ano precisa estar entre 2000 e 2100", _msg(self._novo("devolucao_parcial", "R-1", 1, "3026-09-25T10:00")))
        self.assertEqual(self._n_relatorios(), 0)

    def test_antes_do_inicio_do_contrato_e_recusado(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, "2020-01-01T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(_msg(resp), "A devolução não pode ser antes do início do contrato, que foi em 20/09/2026 08:00. Confira a data e a hora.")
        self.assertEqual(self._n_relatorios(), 0)

    def test_o_substantivo_muda_com_o_tipo(self):
        for tipo, texto in (("remessa", "A remessa"), ("troca_parcial", "A troca"), ("assistencia_tecnica", "A assistência técnica"),
                            ("devolucao_total", "A devolução")):
            resp = self._novo(tipo, "R-X", 1, "2026-09-19T10:00")
            self.assertTrue(_msg(resp).startswith(f"{texto} não pode ser antes do início do contrato"), (tipo, _msg(resp)))

    def test_na_hora_exata_do_inicio_pode(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, INICIO)
        self.assertEqual(_tipo(resp), "success", _msg(resp))

    def test_data_no_futuro_ate_30_dias_e_aceita_com_aviso(self):
        depois = (date.today() + timedelta(days=10)).isoformat()
        resp = self._novo("devolucao_parcial", "R-1", 1, f"{depois}T10:00")
        self.assertEqual(_tipo(resp), "warning")
        self.assertEqual(_msg(resp), "Relatório registrado. A data do relatório ainda não chegou; confira se está certa.")
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], f"{depois} 10:00")
        self.assertEqual(self._n_relatorios(), 1)

    def test_data_muito_a_frente_so_com_a_confirmacao_e_depois_com_o_mesmo_aviso(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, "2099-01-01T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("mais de 30 dias à frente de hoje", _msg(resp))
        self.assertEqual(self._n_relatorios(), 0)
        resp = self._novo("devolucao_parcial", "R-1", 1, "2099-01-01T10:00", confirmar_data_distante="1")
        self.assertEqual(_tipo(resp), "warning")
        self.assertEqual(_msg(resp), "Relatório registrado. A data do relatório ainda não chegou; confira se está certa.")
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2099-01-01 10:00")
        self.assertEqual(self._n_relatorios(), 1)

    def test_data_de_hoje_ou_passada_nao_avisa(self):
        resp = self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T10:00")
        self.assertEqual(_tipo(resp), "success")

    def test_termino_previsto_da_remessa_tambem_e_conferido(self):
        resp = self._novo("remessa", "R-R", 1, "2026-09-25T10:00", data_hora_prevista_termino="2026-02-30T10:00",
                          novo_equipamento_id=[], nova_quantidade=[])
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("O término previsto não é uma data válida", _msg(resp))
        self.assertEqual(self._n_relatorios(), 0)


class TestRelatorioEditar(Base):
    def setUp(self):
        super().setUp()
        self._contrato_pronto()
        self.assertEqual(_tipo(self._novo("devolucao_parcial", "R-1", 1, "2026-09-25T10:00")), "success")
        self.rel = self._relatorio("R-1")["id"]

    def test_dia_que_nao_existe_e_recusado_e_o_relatorio_nao_muda(self):
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, "2026-02-30T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("não é uma data válida", _msg(resp))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2026-09-25 10:00")

    def test_antes_do_inicio_e_recusado(self):
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, "2020-01-01T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("A devolução não pode ser antes do início do contrato, que foi em 20/09/2026 08:00", _msg(resp))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2026-09-25 10:00")

    def test_corrigir_para_uma_data_valida_funciona(self):
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, "2026-09-27T09:30")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Relatório atualizado."))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2026-09-27 09:30")

    def test_data_no_futuro_ate_30_dias_na_edicao_tambem_so_avisa(self):
        depois = (date.today() + timedelta(days=10)).isoformat()
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, f"{depois}T10:00")
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Relatório atualizado.", _msg(resp))
        self.assertIn("A data do relatório ainda não chegou; confira se está certa.", _msg(resp))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], f"{depois} 10:00")

    def test_data_muito_a_frente_na_edicao_so_com_a_confirmacao(self):
        antes = self._relatorio("R-1")["data_hora_devolucao"]
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, "2099-01-01T10:00")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("mais de 30 dias à frente de hoje", _msg(resp))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], antes)
        resp = self._editar_relatorio(self.rel, "devolucao_parcial", "R-1", 1, "2099-01-01T10:00", confirmar_data_distante="1")
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Relatório atualizado.", _msg(resp))
        self.assertIn("A data do relatório ainda não chegou; confira se está certa.", _msg(resp))
        self.assertEqual(self._relatorio("R-1")["data_hora_devolucao"], "2099-01-01 10:00")


class TestPreviaDoValor(Base):
    def setUp(self):
        super().setUp()
        self._contrato_pronto()

    def _simular(self, data_hora):
        resp = relatorios_devolucao.relatorio_simular(self.loc, tipo="devolucao_parcial", data_hora=data_hora, relatorio_id_excluir=0,
                                          locacao_item_id=[self.item], quantidade=[1], periodo=[""])
        return json.loads(resp.body)

    def test_data_que_nao_existe_nao_da_erro_e_nao_mostra_valor(self):
        self.assertEqual(self._simular("2026-02-30T10:00"), {"valor": None, "itens": []})

    def test_data_valida_continua_calculando(self):
        resposta = self._simular("2026-09-25T10:00")
        self.assertIsNotNone(resposta["valor"])


if __name__ == "__main__":
    unittest.main()
