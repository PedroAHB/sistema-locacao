"""Testes de "dias em campo" — a base de uso da manutenção para quem não tem horímetro (app/utils/:
permanencias_da_unidade, dias_em_campo; app/manutencao/: critério "campo" de avaliar_plano, salvar_plano,
resumo_uso_em_campo) e das contas a pagar da manutenção nos indicadores. Roda sobre um banco SQLite em memória
criado a partir de app/schema.sql — nunca toca o banco real.

Regras: os dias em campo de uma unidade (patrimônio) saem dos contratos criados no sistema — da data de início do
contrato (ou da remessa) até a data da devolução, troca ou assistência; contados pela DATA. Um plano "a cada X dias
em campo" conta esses dias desde a última manutenção (a data base do plano ou a última OS concluída dele).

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

from app import manutencao as m
from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.utils import dias_em_campo, permanencias_da_unidade


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    """Uma unidade "A-1" (sem horímetro) e uma substituta "B-2", ambas do mesmo equipamento."""

    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.eq = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Roçadeira 400 L', 'locacao')").lastrowid
        self.un = self.conn.execute("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'A-1')", (self.eq,)).lastrowid
        self.un2 = self.conn.execute("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, 'B-2')", (self.eq,)).lastrowid
        self._seq = 0

    def contrato(self, inicio="2026-09-01 08:00", patrimonio="A-1", quantidade=1, origem="sistema", status="aberto", real=None):
        self._seq += 1
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, data_devolucao_real, valor_total, valor_original)
               VALUES (?, ?, ?, ?, 'pendente', '2026-09-01', ?, '2026-12-01 10:00', ?, 100, 100)""",
            (self.cli, f"C-{self._seq}", origem, status, inicio, real)).lastrowid
        item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle, valor_calculado) VALUES (?, ?, 'Roçadeira', ?, ?, 100)",
            (loc, self.eq, quantidade, patrimonio)).lastrowid
        return loc, item

    def relatorio(self, loc, item, tipo, data, quantidade=1, retirado=None, novo=None):
        self._seq += 1
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)",
            (loc, tipo, f"R-{self._seq}", f"{data} 10:00")).lastrowid
        self.conn.execute(
            "INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, patrimonio_retirado, patrimonio_novo) VALUES (?, ?, ?, ?, ?)",
            (rel, item, quantidade, retirado, novo))
        return rel

    def plano(self, dias=30, base="2026-09-01", unidade=None, **outros):
        return self.conn.execute(
            """INSERT INTO manutencao_planos (equipamento_id, unidade_id, nome, intervalo_dias_campo, intervalo_horas, base_data)
               VALUES (?, ?, 'Revisão geral', ?, ?, ?)""",
            (self.eq, unidade or self.un, dias, outros.get("horas"), base)).lastrowid

    def avaliar(self, plano_id, hoje):
        return m.avaliar_plano(self.conn, self.conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (plano_id,)).fetchone(), hoje)


class TestDiasEmCampo(Base):
    def test_ainda_com_o_cliente_conta_ate_hoje(self):
        self.contrato()
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-11"), 10)

    def test_devolvida_conta_so_ate_a_devolucao(self):
        loc, item = self.contrato()
        self.relatorio(loc, item, "devolucao_total", "2026-09-06")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 5)
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-12-31"), 5)  # não cresce depois de devolvida

    def test_contado_pela_data_e_devolvida_no_mesmo_dia_vale_zero(self):
        loc, item = self.contrato(inicio="2026-09-01 08:00")
        self.relatorio(loc, item, "devolucao_total", "2026-09-01")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 0)

    def test_so_conta_depois_da_data_de_referencia(self):
        loc, item = self.contrato()
        self.relatorio(loc, item, "devolucao_total", "2026-09-11")
        self.assertEqual(dias_em_campo(self.conn, "A-1", desde="2026-09-06", hoje="2026-09-20"), 5)
        self.assertEqual(dias_em_campo(self.conn, "A-1", desde="2026-09-15", hoje="2026-09-20"), 0)
        self.assertEqual(dias_em_campo(self.conn, "A-1", desde="2026-08-01", hoje="2026-09-20"), 10)

    def test_contrato_encerrado_sem_devolucao_conta_ate_o_encerramento(self):
        self.contrato(status="encerrado", real="2026-09-08 09:00")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 7)

    def test_unidade_que_nunca_saiu_e_contrato_migrado_valem_zero(self):
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 0)
        self.contrato(origem="migrado", status="encerrado")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 0)

    def test_contrato_com_inicio_no_futuro_ainda_nao_conta(self):
        self.contrato(inicio="2026-10-01 08:00")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 0)

    def test_unidade_levada_numa_remessa_conta_da_data_da_remessa(self):
        loc, item = self.contrato(quantidade=0)  # linha nova criada pela remessa: contratado 0
        self.relatorio(loc, item, "remessa", "2026-09-05")
        self.relatorio(loc, item, "devolucao_parcial", "2026-09-10")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 5)

    def test_assistencia_tecnica_nao_tira_a_unidade_do_cliente(self):
        # o técnico conserta na obra: a unidade segue com o cliente e os dias continuam contando até hoje (decisão do dono, 10/11/2026)
        loc, item = self.contrato()
        self.relatorio(loc, item, "assistencia_tecnica", "2026-09-04")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 19)

    def test_dois_periodos_do_mesmo_patrimonio_somam(self):
        l1, i1 = self.contrato(inicio="2026-09-01 08:00")
        self.relatorio(l1, i1, "devolucao_total", "2026-09-04")
        l2, i2 = self.contrato(inicio="2026-09-10 08:00")
        self.relatorio(l2, i2, "devolucao_total", "2026-09-15")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 3 + 5)
        self.assertEqual(len(permanencias_da_unidade(self.conn, "A-1")), 2)

    def test_periodos_sobrepostos_contam_uma_vez(self):
        self.contrato(inicio="2026-09-01 08:00")  # dado antigo: a mesma unidade em dois contratos abertos
        self.contrato(inicio="2026-09-05 08:00")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-11"), 10)

    def test_troca_a_original_sai_e_a_substituta_entra_na_data_da_troca(self):
        loc, item = self.contrato()
        self.relatorio(loc, item, "troca_parcial", "2026-09-06", retirado="A-1", novo="B-2")
        self.assertEqual(dias_em_campo(self.conn, "A-1", hoje="2026-09-20"), 5)
        self.assertEqual(dias_em_campo(self.conn, "B-2", hoje="2026-09-20"), 14)  # segue com o cliente

    def test_substituta_para_de_contar_quando_e_trocada_de_novo_ou_o_contrato_encerra(self):
        loc, item = self.contrato()
        self.relatorio(loc, item, "troca_parcial", "2026-09-06", retirado="A-1", novo="B-2")
        self.relatorio(loc, item, "troca_parcial", "2026-09-10", retirado="B-2", novo="C-3")
        self.assertEqual(dias_em_campo(self.conn, "B-2", hoje="2026-09-20"), 4)
        loc2, item2 = self.contrato(patrimonio="X-1", status="encerrado", real="2026-09-09 10:00")
        self.relatorio(loc2, item2, "troca_parcial", "2026-09-03", retirado="X-1", novo="Y-2")
        self.assertEqual(dias_em_campo(self.conn, "Y-2", hoje="2026-09-20"), 6)


class TestPlanoPorDiasEmCampo(Base):
    def setUp(self):
        super().setUp()
        self.loc, self.item = self.contrato(inicio="2026-09-01 08:00")
        self.plano_id = self.plano(dias=30)

    def test_em_dia_proxima_e_vencida(self):
        av = self.avaliar(self.plano_id, "2026-09-20")
        self.assertEqual((av["situacao"], av["principal"]["tipo"], av["principal"]["faltam"], av["dias_em_campo"]), ("em_dia", "campo", 11, 19))
        self.assertEqual(av["mensagem"], "Faltam 11 dias em campo para a manutenção.")
        av = self.avaliar(self.plano_id, "2026-09-29")
        self.assertEqual((av["situacao"], av["mensagem"]), ("proxima", "Faltam 2 dias em campo para a manutenção."))
        av = self.avaliar(self.plano_id, "2026-10-05")
        self.assertEqual((av["situacao"], av["mensagem"]), ("vencida", "Vencida há 4 dias em campo."))
        av = self.avaliar(self.plano_id, "2026-10-01")
        self.assertEqual((av["situacao"], av["mensagem"]), ("vencida", "A unidade chegou ao limite de dias em campo."))

    def test_singular(self):
        self.assertEqual(self.avaliar(self.plano_id, "2026-09-30")["mensagem"], "Faltam 1 dia em campo para a manutenção.")

    def test_unidade_no_estoque_nao_gasta_dias(self):
        self.relatorio(self.loc, self.item, "devolucao_total", "2026-09-11")
        self.assertEqual(self.avaliar(self.plano_id, "2027-03-01")["situacao"], "em_dia")
        self.assertEqual(self.avaliar(self.plano_id, "2027-03-01")["dias_em_campo"], 10)

    def test_manutencao_concluida_recomeca_a_contagem(self):
        os_id = self.conn.execute(
            """INSERT INTO manutencao_os (numero, equipamento_id, unidade_id, plano_id, tipo, status, data_abertura, data_conclusao)
               VALUES ('OS-1', ?, ?, ?, 'preventiva', 'concluida', '2026-09-24', '2026-09-25')""",
            (self.eq, self.un, self.plano_id)).lastrowid
        self.assertTrue(os_id)
        av = self.avaliar(self.plano_id, "2026-10-05")
        self.assertEqual((av["situacao"], av["dias_em_campo"]), ("em_dia", 10))  # só conta depois de 25/09

    def test_limite_aparece_na_lista(self):
        av = self.avaliar(self.plano_id, "2026-09-20")
        self.assertEqual(m._limite_texto(av), "30 dias em campo")

    def test_junto_com_horimetro_sem_leitura_ainda_avalia_pelos_dias(self):
        self.conn.execute("UPDATE manutencao_planos SET intervalo_horas=250 WHERE id=?", (self.plano_id,))
        self.conn.execute("UPDATE equipamento_unidades SET horimetro_ativo=1 WHERE id=?", (self.un,))
        av = self.avaliar(self.plano_id, "2026-09-29")
        self.assertEqual((av["situacao"], av["principal"]["tipo"]), ("proxima", "campo"))

    def test_aparece_na_lista_de_atencao_e_no_painel(self):
        atencao = m.atencao(self.conn, "2026-09-29")
        self.assertEqual([(p["nome"], p["limite_texto"]) for p in atencao], [("Revisão geral", "30 dias em campo")])
        self.assertEqual(m.resumo_dashboard(self.conn, "2026-09-29")["proximas"], 1)

    def test_resumo_de_uso_da_unidade(self):
        unidade = self.conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()
        uso = m.resumo_uso_em_campo(self.conn, unidade, "2026-09-20")
        self.assertEqual((uso["total"], uso["desde_ultima"], uso["ultima_manutencao"]), (19, None, None))
        self.conn.execute(
            """INSERT INTO manutencao_os (numero, equipamento_id, unidade_id, tipo, status, data_abertura, data_conclusao)
               VALUES ('OS-9', ?, ?, 'corretiva', 'concluida', '2026-09-09', '2026-09-10')""", (self.eq, self.un))
        uso = m.resumo_uso_em_campo(self.conn, unidade, "2026-09-20")
        self.assertEqual((uso["total"], uso["desde_ultima"], uso["ultima_manutencao"]["numero"]), (19, 10, "OS-9"))


class TestSalvarPlanoPorDiasEmCampo(Base):
    def test_cria_edita_e_mostra(self):
        erro, pid = m.salvar_plano(self.conn, None, self.eq, self.un, "Revisão", intervalo_dias_campo="90", hoje="2026-09-20")
        self.assertIsNone(erro)
        plano = self.conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (pid,)).fetchone()
        self.assertEqual((plano["intervalo_dias_campo"], plano["intervalo_horas"], plano["intervalo_meses"]), (90, None, None))
        erro, _ = m.salvar_plano(self.conn, pid, 0, None, "Revisão", intervalo_dias_campo="60", hoje="2026-09-20")
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT intervalo_dias_campo FROM manutencao_planos WHERE id=?", (pid,)).fetchone()[0], 60)

    def test_pode_combinar_com_meses(self):
        erro, pid = m.salvar_plano(self.conn, None, self.eq, self.un, "Revisão", intervalo_meses="6", intervalo_dias_campo="90", hoje="2026-09-20")
        self.assertIsNone(erro)
        self.assertEqual([c["tipo"] for c in self.avaliar(pid, "2026-09-20")["criterios"]], ["campo", "tempo"])

    def test_recusa_valor_invalido_e_falta_de_unidade(self):
        self.assertIn("inválido", m.salvar_plano(self.conn, None, self.eq, self.un, "R", intervalo_dias_campo="abc", hoje="2026-09-20")[0])
        self.assertIn("maior que zero", m.salvar_plano(self.conn, None, self.eq, self.un, "R", intervalo_dias_campo="0", hoje="2026-09-20")[0])
        self.assertIn("maior que zero", m.salvar_plano(self.conn, None, self.eq, self.un, "R", intervalo_dias_campo="-5", hoje="2026-09-20")[0])
        self.assertIn("inválido", m.salvar_plano(self.conn, None, self.eq, self.un, "R", intervalo_dias_campo="2.5", hoje="2026-09-20")[0])
        # equipamento sem unidades cadastradas: não há patrimônio para acompanhar
        sem_unidades = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Escora', 'locacao')").lastrowid
        self.assertIn("precisa de uma unidade", m.salvar_plano(self.conn, None, sem_unidades, None, "R", intervalo_dias_campo="30", hoje="2026-09-20")[0])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM manutencao_planos").fetchone()[0], 0)

    def test_sem_nenhum_criterio_a_mensagem_cita_os_dias_em_campo(self):
        erro, _ = m.salvar_plano(self.conn, None, self.eq, self.un, "R", hoje="2026-09-20")
        self.assertIn("dias em campo", erro)


class TestContasAPagarDaManutencao(Base):
    def _conta(self, categoria, valor, pago, venc, status):
        forn = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Oficina Tal')").lastrowid
        self.conn.execute(
            "INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, categoria, status) VALUES (?, 'x', ?, ?, ?, ?, ?)",
            (forn, valor, pago, venc, categoria, status))

    def test_soma_o_saldo_em_aberto_e_o_vencido_so_da_categoria_manutencao(self):
        self._conta("Manutenção", 300.0, 0.0, "2026-09-10", "aberto")     # vencida
        self._conta("Manutenção", 200.0, 50.0, "2026-10-10", "parcial")   # saldo 150, no prazo
        self._conta("Manutenção", 80.0, 80.0, "2026-09-01", "pago")       # paga: fora
        self._conta("Aluguel", 999.0, 0.0, "2026-09-01", "aberto")        # outra categoria: fora
        a_pagar = m.indicadores(self.conn, hoje="2026-09-20")["a_pagar"]
        self.assertEqual(a_pagar, {"n": 2, "saldo": 450.0, "vencido": 300.0})

    def test_sem_contas(self):
        self.assertEqual(m.indicadores(self.conn, hoje="2026-09-20")["a_pagar"], {"n": 0, "saldo": 0.0, "vencido": 0.0})


class TestMigracaoDoPlano(unittest.TestCase):
    def test_coluna_nova_entra_num_banco_antigo_e_nada_se_perde(self):
        conn = _conn()
        eq = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Rompedor', 'locacao')").lastrowid
        conn.execute("INSERT INTO manutencao_planos (equipamento_id, nome, intervalo_meses, base_data) VALUES (?, 'Óleo', 6, '2026-01-01')", (eq,))
        for (gatilho,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='manutencao_planos'").fetchall():
            conn.execute(f'DROP TRIGGER "{gatilho}"')          # (um banco antigo de verdade ainda não tinha os gatilhos que olham essa coluna)
        conn.execute("ALTER TABLE manutencao_planos DROP COLUMN intervalo_dias_campo")  # como era antes desta mudança
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}):
            ensure_schema_upgrades(conn)
            ensure_schema_upgrades(conn)  # idempotente
        plano = conn.execute("SELECT * FROM manutencao_planos").fetchone()
        self.assertEqual((plano["nome"], plano["intervalo_meses"], plano["intervalo_dias_campo"]), ("Óleo", 6, None))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE manutencao_planos SET intervalo_dias_campo=0")


if __name__ == "__main__":
    unittest.main()
