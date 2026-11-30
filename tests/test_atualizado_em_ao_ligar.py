"""Testes do passo D.2 do teste de volume (30/09/2026): ligar o sistema não regrava "atualizado em" dos contratos.

ensure_schema_upgrades (app/database.py) recalcula o valor de cada contrato criado no sistema a cada início, e
recalcular_valor_total_contrato (app/utils/) gravava `atualizado_em` mesmo quando nada tinha mudado. Foi a única diferença
entre a cópia de teste e o banco real durante o teste de volume, e fazia o campo deixar de dizer quando o contrato foi realmente
mexido pela última vez. Agora a função tem o parâmetro `registrar_atualizacao` (padrão True):

- com False (só o recálculo do início do sistema usa), o UPDATE grava só valor_total;
- os caminhos normais (relatório criado, editado ou excluído, contrato editado, status do pagamento) continuam gravando
  atualizado_em como sempre;
- o encerramento automático e a conta a receber do contrato continuam sendo conferidos no início, como antes.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.routers import locacoes, relatorios_devolucao
from app.utils import recalcular_valor_total_contrato

ANTIGO = "2020-01-01 08:00:00"
RAIZ = Path(__file__).resolve().parent.parent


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


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 60)").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original, atualizado_em)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-20', '2026-09-20 08:00', '2026-10-20 08:00', 0, 400, ?)""",
            (cli, ANTIGO)).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo) VALUES (?, ?, 'item', 4, 'diaria')",
            (self.loc, equip)).lastrowid
        self.conn.commit()

    def _contrato(self):
        return dict(self.conn.execute("SELECT * FROM locacoes WHERE id=?", (self.loc,)).fetchone())

    def _plantar_data_antiga(self):
        self.conn.execute("UPDATE locacoes SET atualizado_em=? WHERE id=?", (ANTIGO, self.loc))
        self.conn.commit()


class TestFuncao(Base):
    def test_com_false_grava_o_valor_e_deixa_a_data_quieta(self):
        recalcular_valor_total_contrato(self.conn, self.loc, registrar_atualizacao=False)
        contrato = self._contrato()
        self.assertEqual(contrato["valor_total"], 400.0)               # o valor foi conferido e corrigido (estava 0)
        self.assertEqual(contrato["atualizado_em"], ANTIGO)             # a data não foi tocada

    def test_o_padrao_continua_registrando_a_atualizacao(self):
        recalcular_valor_total_contrato(self.conn, self.loc)
        contrato = self._contrato()
        self.assertEqual(contrato["valor_total"], 400.0)
        self.assertNotEqual(contrato["atualizado_em"], ANTIGO)

    def test_com_true_explicito_tambem_registra(self):
        recalcular_valor_total_contrato(self.conn, self.loc, registrar_atualizacao=True)
        self.assertNotEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_a_conta_a_receber_do_contrato_e_conferida_nos_dois_casos(self):
        recalcular_valor_total_contrato(self.conn, self.loc, registrar_atualizacao=False)
        conta = self.conn.execute("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", (self.loc,)).fetchone()
        self.assertEqual(conta["valor"], 400.0)
        self.assertEqual(self._contrato()["atualizado_em"], ANTIGO)


class TestLigarOSistema(Base):
    def setUp(self):
        super().setUp()
        # ensure_schema_upgrades também cria os usuários do sistema; com as senhas de teste definidas não gera (nem mostra) senha nenhuma
        patcher = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ligar_o_sistema_nao_muda_atualizado_em(self):
        ensure_schema_upgrades(self.conn)
        self.assertEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_ligar_de_novo_continua_igual(self):
        for _ in range(3):
            ensure_schema_upgrades(self.conn)
        self.assertEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_o_valor_do_contrato_continua_sendo_conferido_ao_ligar(self):
        ensure_schema_upgrades(self.conn)
        self.assertEqual(self._contrato()["valor_total"], 400.0)

    def test_a_conta_a_receber_continua_sendo_conferida_ao_ligar(self):
        ensure_schema_upgrades(self.conn)
        conta = self.conn.execute("SELECT valor, status FROM contas_receber WHERE locacao_id=? AND automatica=1", (self.loc,)).fetchone()
        self.assertEqual((conta["valor"], conta["status"]), (400.0, "aberto"))

    def test_o_encerramento_automatico_continua_valendo_ao_ligar(self):
        # contrato com tudo devolvido mas ainda "aberto" (por exemplo, de antes da regra): ao ligar, encerra sozinho
        rel = self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_total', 'R-1', '2026-09-25 10:00')",
                                (self.loc,)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade) VALUES (?, ?, 4)", (rel, self.item))
        self.conn.commit()
        ensure_schema_upgrades(self.conn)
        self.assertEqual(self._contrato()["status_operacional"], "encerrado")

    def test_contrato_migrado_nao_e_tocado_ao_ligar(self):
        migrado = self.conn.execute(
            "INSERT INTO locacoes (numero_original, origem, data_evento, valor_total, atualizado_em) VALUES ('M-1', 'migrado', '2020-01-01', 123, ?)", (ANTIGO,)).lastrowid
        self.conn.commit()
        ensure_schema_upgrades(self.conn)
        linha = self.conn.execute("SELECT valor_total, atualizado_em FROM locacoes WHERE id=?", (migrado,)).fetchone()
        self.assertEqual((linha["valor_total"], linha["atualizado_em"]), (123.0, ANTIGO))


class TestCaminhosNormaisContinuamRegistrando(Base):
    def setUp(self):
        super().setUp()
        for modulo in (locacoes, relatorios_devolucao):
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _form(self, tipo, numero, quantidade, data_hora="2026-09-25T10:00", observacoes=""):
        return dict(
            tipo=tipo, numero_relatorio=numero, data_hora=data_hora, responsavel_recebimento="", condicao_equipamentos="",
            observacoes=observacoes, motivo="", valor_pago="", valor_manual="", data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=[""], equipamento_substituto_id=[""], patrimonio_retirado=[""],
            patrimonio_novo=[""], novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[], horimetro_leitura=[""])

    def test_relatorio_novo_registra(self):
        self._plantar_data_antiga()
        relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form("devolucao_parcial", "R-1", 1))
        self.assertNotEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_relatorio_editado_registra(self):
        relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form("devolucao_parcial", "R-1", 1))
        rel = self.conn.execute("SELECT id FROM relatorios_devolucao WHERE numero='R-1'").fetchone()[0]
        self._plantar_data_antiga()
        relatorios_devolucao.relatorio_editar_salvar(_RequestFake(), self.loc, rel, **self._form("devolucao_parcial", "R-1", 2, observacoes="conferido"))
        self.assertNotEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_relatorio_excluido_registra(self):
        relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form("devolucao_parcial", "R-1", 1))
        rel = self.conn.execute("SELECT id FROM relatorios_devolucao WHERE numero='R-1'").fetchone()[0]
        self._plantar_data_antiga()
        relatorios_devolucao.relatorio_excluir(self.loc, rel)
        self.assertNotEqual(self._contrato()["atualizado_em"], ANTIGO)

    def test_status_do_pagamento_registra(self):
        self._plantar_data_antiga()
        locacoes.atualizar_status(self.loc, status_financeiro="cortesia", status_operacional=None, confirmar_ajuste="1")
        self.assertNotEqual(self._contrato()["atualizado_em"], ANTIGO)


class TestSoOInicioDoSistemaPassaFalse(unittest.TestCase):
    def test_um_unico_lugar_passa_registrar_atualizacao_false_e_e_o_laco_do_inicio(self):
        achados = []
        for arquivo in (RAIZ / "app").rglob("*.py"):
            for n, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), 1):
                if "registrar_atualizacao=False" in linha:
                    achados.append((arquivo.relative_to(RAIZ).as_posix(), n))
        self.assertEqual([a for a, _ in achados], ["app/database.py"], achados)

    def test_o_laco_do_inicio_e_um_passo_de_ensure_schema_upgrades(self):
        """O laço mora no passo _valores_dos_contratos (a função grande foi dividida em passos) e ensure_schema_upgrades chama esse passo."""
        fonte = (RAIZ / "app" / "database.py").read_text(encoding="utf-8")

        def corpo(nome):
            inicio = fonte.index(f"def {nome}(")
            return fonte[inicio:fonte.index("\ndef ", inicio + 10)]

        self.assertIn("registrar_atualizacao=False", corpo("_valores_dos_contratos"))
        self.assertIn("_valores_dos_contratos(conn)", corpo("ensure_schema_upgrades"))


if __name__ == "__main__":
    unittest.main()
