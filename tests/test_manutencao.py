"""Testes do módulo de Manutenção (app/manutencao/): situação de planos
preventivos por horímetro/tempo/data, bloqueio de locação, horímetro (leituras),
Ordens de Serviço (status, conclusão, custos) e indicadores. Roda sobre um banco
SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import manutencao as m
from app.database import SCHEMA_PATH

HOJE = "2026-09-20"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _equip(conn, nome="Rompedor 10 kg", quantidade_total=None):
    return conn.execute(
        "INSERT INTO equipamentos (nome, tipo_negocio, quantidade_total) VALUES (?, 'locacao', ?)", (nome, quantidade_total)
    ).lastrowid


def _unidade(conn, equip_id, patrimonio="00125", horimetro=None, ativo_horimetro=True):
    uid = conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo) VALUES (?, ?, ?)",
        (equip_id, patrimonio, 1 if ativo_horimetro else 0),
    ).lastrowid
    if horimetro is not None:
        erro, _ = m.registrar_leitura(conn, uid, horimetro, "2026-09-01", "Teste", hoje=HOJE)
        assert erro is None, erro
    return uid


def _plano(conn, equip_id, unidade_id, nome="Troca de óleo", horas=None, meses=None, data_limite=None,
           base_h=None, base_data="2026-01-01"):
    return conn.execute(
        """INSERT INTO manutencao_planos (equipamento_id, unidade_id, nome, intervalo_horas, intervalo_meses,
                                           data_limite, base_horimetro, base_data)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (equip_id, unidade_id, nome, horas, meses, data_limite, base_h, base_data),
    ).lastrowid


def _avaliar(conn, plano_id, hoje=HOJE):
    plano = conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (plano_id,)).fetchone()
    return m.avaliar_plano(conn, plano, hoje)


class TestPlanoPorHorimetro(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq, horimetro=1245)
        self.plano = _plano(self.conn, self.eq, self.un, horas=250, base_h=1000)

    def test_exemplo_do_pedido_faltam_5_horas(self):
        av = _avaliar(self.conn, self.plano)
        self.assertEqual(av["situacao"], "proxima")
        self.assertEqual(av["principal"]["limite"], 1250)
        self.assertEqual(av["principal"]["faltam"], 5)
        self.assertEqual(av["mensagem"], "Faltam 5 horas para a manutenção.")

    def test_em_dia_longe_do_limite(self):
        self.conn.execute("UPDATE equipamento_unidades SET horimetro_atual=1100 WHERE id=?", (self.un,))
        self.assertEqual(_avaliar(self.conn, self.plano)["situacao"], "em_dia")

    def test_vencida_no_limite_e_depois(self):
        self.conn.execute("UPDATE equipamento_unidades SET horimetro_atual=1250 WHERE id=?", (self.un,))
        self.assertEqual(_avaliar(self.conn, self.plano)["situacao"], "vencida")
        self.conn.execute("UPDATE equipamento_unidades SET horimetro_atual=1300 WHERE id=?", (self.un,))
        av = _avaliar(self.conn, self.plano)
        self.assertEqual(av["situacao"], "vencida")
        self.assertEqual(av["mensagem"], "Vencida há 50 horas.")

    def test_horas_desde_a_ultima_manutencao(self):
        self.assertEqual(_avaliar(self.conn, self.plano)["horas_desde_ultima"], 245)

    def test_sem_leitura_de_horimetro_nao_alarma(self):
        un2 = _unidade(self.conn, self.eq, "00126", horimetro=None)
        plano2 = _plano(self.conn, self.eq, un2, horas=250, base_h=0)
        self.assertEqual(_avaliar(self.conn, plano2)["situacao"], "sem_leitura")

    def test_aviso_personalizado(self):
        self.conn.execute("UPDATE manutencao_planos SET aviso_horas=2 WHERE id=?", (self.plano,))
        self.assertEqual(_avaliar(self.conn, self.plano)["situacao"], "em_dia")

    def test_os_concluida_reinicia_a_referencia(self):
        erro, os_id = m.criar_os(self.conn, self.eq, "preventiva", unidade_id=self.un, plano_id=self.plano, hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(_avaliar(self.conn, self.plano)["situacao"], "em_andamento")
        erro = m.concluir_os(self.conn, os_id, "Troca de óleo feita", HOJE, horimetro_conclusao=1260, hoje=HOJE)
        self.assertIsNone(erro)
        av = _avaliar(self.conn, self.plano)
        self.assertEqual(av["situacao"], "em_dia")
        self.assertEqual(av["principal"]["limite"], 1510)
        self.assertEqual(av["principal"]["faltam"], 250)


class TestPlanoPorTempoEData(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq, ativo_horimetro=False)

    def test_por_tempo_proxima_e_vencida(self):
        p = _plano(self.conn, self.eq, self.un, nome="Inspeção geral", meses=6, base_data="2026-03-25")
        av = _avaliar(self.conn, p, "2026-09-10")  # limite 25/09 -> faltam 15 dias
        self.assertEqual(av["situacao"], "proxima")
        self.assertEqual(av["mensagem"], "Faltam 15 dias para a manutenção.")
        self.assertEqual(_avaliar(self.conn, p, "2026-09-26")["situacao"], "vencida")
        self.assertEqual(_avaliar(self.conn, p, "2026-05-01")["situacao"], "em_dia")

    def test_fim_de_mes_nao_quebra(self):
        p = _plano(self.conn, self.eq, self.un, meses=1, base_data="2026-01-31")
        self.assertEqual(_avaliar(self.conn, p, "2026-02-01")["principal"]["limite"], "2026-02-28")

    def test_por_data_fixa_e_atendida_ao_concluir(self):
        p = _plano(self.conn, self.eq, self.un, nome="Revisão anual", data_limite="2026-09-30")
        self.assertEqual(_avaliar(self.conn, p)["situacao"], "proxima")  # faltam 10 dias
        erro, os_id = m.criar_os(self.conn, self.eq, "preventiva", unidade_id=self.un, plano_id=p, hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(_avaliar(self.conn, p)["situacao"], "em_andamento")
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Revisão feita", HOJE, hoje=HOJE))
        self.assertEqual(_avaliar(self.conn, p)["situacao"], "concluida")

    def test_combinacao_vale_o_pior_criterio(self):
        eq2 = _equip(self.conn, "Gerador")
        un2 = _unidade(self.conn, eq2, "G1", horimetro=100)
        p = _plano(self.conn, eq2, un2, horas=500, meses=3, base_h=0, base_data="2026-05-01")  # tempo: venceu em 01/08
        av = _avaliar(self.conn, p)
        self.assertEqual(av["situacao"], "vencida")
        self.assertEqual(av["principal"]["tipo"], "tempo")

    def test_plano_inativo(self):
        p = _plano(self.conn, self.eq, self.un, meses=1, base_data="2020-01-01")
        self.conn.execute("UPDATE manutencao_planos SET ativo=0 WHERE id=?", (p,))
        self.assertEqual(_avaliar(self.conn, p)["situacao"], "inativo")

    def test_atencao_ordena_vencidas_primeiro(self):
        p1 = _plano(self.conn, self.eq, self.un, nome="A", meses=6, base_data="2026-03-25")   # próxima
        p2 = _plano(self.conn, self.eq, self.un, nome="B", meses=1, base_data="2026-01-01")   # vencida
        lista = m.atencao(self.conn, HOJE)
        self.assertEqual([x["id"] for x in lista], [p2, p1])


class TestHorimetro(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq)

    def test_registra_e_sincroniza_leitura_atual(self):
        erro, _ = m.registrar_leitura(self.conn, self.un, 1245, "2026-09-10", "admin", "leitura do dia", hoje=HOJE)
        self.assertIsNone(erro)
        u = self.conn.execute("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()
        self.assertEqual(u["horimetro_atual"], 1245)
        leitura = m.leituras_unidade(self.conn, self.un)[0]
        self.assertEqual((leitura["responsavel"], leitura["data_leitura"]), ("admin", "2026-09-10"))

    def test_so_soma_nunca_volta(self):
        m.registrar_leitura(self.conn, self.un, 100, hoje=HOJE)
        erro, _ = m.registrar_leitura(self.conn, self.un, 99, hoje=HOJE)
        self.assertIn("só aumenta", erro)
        self.assertIsNone(m.registrar_leitura(self.conn, self.un, 100, hoje=HOJE)[0])

    def test_validacoes(self):
        self.assertIn("negativo", m.registrar_leitura(self.conn, self.un, -1, hoje=HOJE)[0])
        self.assertIn("futuro", m.registrar_leitura(self.conn, self.un, 5, "2026-12-01", hoje=HOJE)[0])
        self.assertIn("só números", m.registrar_leitura(self.conn, self.un, "abc", hoje=HOJE)[0])
        semh = _unidade(self.conn, self.eq, "X1", ativo_horimetro=False)
        self.assertIn("Ative o controle", m.registrar_leitura(self.conn, semh, 5, hoje=HOJE)[0])

    def test_horas_desde_ultima_manutencao_da_unidade(self):
        m.registrar_leitura(self.conn, self.un, 1000, "2026-08-01", hoje=HOJE)
        erro, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Não liga", hoje=HOJE)
        self.assertIsNone(erro)
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Trocada a vela", HOJE, horimetro_conclusao=1010, hoje=HOJE))
        m.registrar_leitura(self.conn, self.un, 1045, hoje=HOJE)
        unidade = self.conn.execute("SELECT * FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()
        self.assertEqual(m.resumo_horimetro(self.conn, unidade)["horas_desde_ultima"], 35)


class TestBloqueioDeLocacao(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq, "00125", horimetro=10)
        self.un2 = _unidade(self.conn, self.eq, "00126", horimetro=20)

    def _os(self, **kw):
        erro, os_id = m.criar_os(self.conn, self.eq, kw.pop("tipo", "corretiva"), unidade_id=kw.pop("unidade_id", self.un),
                                 problema=kw.pop("problema", "Quebrou"), hoje=HOJE, **kw)
        self.assertIsNone(erro)
        return os_id

    def test_livre_por_padrao(self):
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))

    def test_corretiva_aberta_bloqueia_so_aquela_unidade(self):
        os_id = self._os()
        msg = m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE)
        self.assertIn('"00125" está em manutenção', msg)
        self.assertIn(f"OS-{os_id:06d}", msg)
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00126")], hoje=HOJE))
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "")], hoje=HOJE))  # ainda há unidade livre

    def test_todas_as_unidades_paradas_bloqueia_o_equipamento(self):
        self._os()
        self._os(unidade_id=self.un2)
        msg = m.validar_disponibilidade(self.conn, [(self.eq, "")], hoje=HOJE)
        self.assertIn("não está disponível para novos contratos", msg)

    def test_ignorar_o_que_ja_estava_no_contrato_editado(self):
        self._os()
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], ignorar_patrimonios={"00125"}, hoje=HOJE))

    def test_preventiva_agendada_no_futuro_nao_bloqueia(self):
        self._os(tipo="preventiva", data_prevista="2026-10-15")
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))
        self.assertEqual(m.resumo_dashboard(self.conn, HOJE)["programadas"], 1)

    def test_preventiva_no_dia_ou_sem_data_bloqueia(self):
        self._os(tipo="preventiva", data_prevista=HOJE)
        self.assertIsNotNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))

    def test_concluir_libera_automaticamente(self):
        os_id = self._os()
        self.assertIsNone(m.mudar_status(self.conn, os_id, "em_manutencao"))
        self.assertIsNotNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Consertado", HOJE, hoje=HOJE))
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))

    def test_cancelar_tambem_libera(self):
        os_id = self._os()
        self.assertIsNone(m.mudar_status(self.conn, os_id, "cancelada"))
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(self.eq, "00125")], hoje=HOJE))

    def test_situacao_aguardando_x_em_manutencao(self):
        os_id = self._os()
        bl = m.bloqueios(self.conn, HOJE)
        self.assertEqual(bl["unidades"][self.un]["situacao"], "aguardando_manutencao")
        m.mudar_status(self.conn, os_id, "aguardando_peca")
        self.assertEqual(m.bloqueios(self.conn, HOJE)["unidades"][self.un]["situacao"], "em_manutencao")


class TestEquipamentoSemUnidades(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_sem_quantidade_total_qualquer_item_parado_bloqueia_tudo(self):
        eq = _equip(self.conn, "Roçadeira")
        erro, _ = m.criar_os(self.conn, eq, "corretiva", problema="Motor queimado", hoje=HOJE)
        self.assertIsNone(erro)
        self.assertIn("está em manutenção", m.validar_disponibilidade(self.conn, [(eq, "")], hoje=HOJE))

    def test_com_quantidade_total_so_bloqueia_quando_acaba_o_estoque(self):
        eq = _equip(self.conn, "Escora", quantidade_total=5)
        m.criar_os(self.conn, eq, "corretiva", quantidade=2, problema="Empenadas", hoje=HOJE)
        self.assertIsNone(m.validar_disponibilidade(self.conn, [(eq, "")], hoje=HOJE))
        self.assertEqual(m.resumo_equipamentos(self.conn, HOJE)[eq]["bloqueadas"], 2)
        m.criar_os(self.conn, eq, "corretiva", quantidade=3, problema="Enferrujadas", hoje=HOJE)
        self.assertIsNotNone(m.validar_disponibilidade(self.conn, [(eq, "")], hoje=HOJE))


class TestOrdemDeServico(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq, horimetro=500)

    def test_numero_e_historico_inicial(self):
        erro, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Vazando óleo",
                                 prioridade="alta", responsavel="operador", usuario="admin", hoje=HOJE)
        self.assertIsNone(erro)
        o = self.conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((o["numero"], o["status"], o["patrimonio"]), (f"OS-{os_id:06d}", "aberta", "00125"))
        self.assertEqual(o["horimetro_abertura"], 500)
        self.assertEqual(m.historico_status_os(self.conn, os_id)[0]["usuario"], "admin")

    def test_equipamento_com_unidades_exige_escolher_a_unidade(self):
        erro, _ = m.criar_os(self.conn, self.eq, "corretiva", problema="Quebrou", hoje=HOJE)
        self.assertIn("escolha qual unidade", erro)

    def test_unidade_de_outro_equipamento_e_rejeitada(self):
        outro = _equip(self.conn, "Gerador")
        erro, _ = m.criar_os(self.conn, outro, "corretiva", unidade_id=self.un, problema="x", hoje=HOJE)
        self.assertIn("não pertence", erro)

    def test_corretiva_exige_descricao_do_problema(self):
        erro, _ = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, hoje=HOJE)
        self.assertIn("Descreva o problema", erro)
        erro, os_id = m.criar_os(self.conn, self.eq, "inspecao", unidade_id=self.un, hoje=HOJE)
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT problema FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], "Inspeção")

    def test_horimetro_do_problema_acima_da_leitura_vira_leitura(self):
        erro, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha",
                                 horimetro_abertura="520,5", hoje=HOJE)
        self.assertIsNone(erro)
        u = self.conn.execute("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()
        self.assertEqual(u["horimetro_atual"], 520.5)
        self.assertEqual(m.leituras_unidade(self.conn, self.un)[0]["origem"], "os")

    def test_fluxo_de_status_e_reabertura(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha", hoje=HOJE)
        for status in ("em_analise", "em_manutencao", "aguardando_peca", "em_manutencao"):
            self.assertIsNone(m.mudar_status(self.conn, os_id, status))
        self.assertIn("já está nessa situação", m.mudar_status(self.conn, os_id, "em_manutencao"))
        self.assertIn("Concluir", m.mudar_status(self.conn, os_id, "concluida"))
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Feito", HOJE, hoje=HOJE))
        self.assertIn("reabra antes", m.mudar_status(self.conn, os_id, "em_analise"))
        self.assertIsNone(m.mudar_status(self.conn, os_id, "aberta"))
        o = self.conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((o["status"], o["data_conclusao"]), ("aberta", None))

    def test_concluir_exige_servico_e_data_valida(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha",
                              data_abertura="2026-09-10", hoje=HOJE)
        self.assertIn("serviço realizado", m.concluir_os(self.conn, os_id, "", HOJE, hoje=HOJE))
        self.assertIn("futuro", m.concluir_os(self.conn, os_id, "Feito", "2026-12-01", hoje=HOJE))
        self.assertIn("antes da abertura", m.concluir_os(self.conn, os_id, "Feito", "2026-09-01", hoje=HOJE))
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Feito", "2026-09-15", hoje=HOJE))
        self.assertIn("em aberto", m.concluir_os(self.conn, os_id, "Feito", HOJE, hoje=HOJE))

    def test_conclusao_com_horimetro_menor_e_recusada_sem_concluir(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha", hoje=HOJE)
        erro = m.concluir_os(self.conn, os_id, "Feito", HOJE, horimetro_conclusao=100, hoje=HOJE)
        self.assertIn("só aumenta", erro)
        self.assertEqual(self.conn.execute("SELECT status FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], "aberta")

    def test_excluir_so_aberta_ou_cancelada(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha", hoje=HOJE)
        m.mudar_status(self.conn, os_id, "em_manutencao")
        self.assertIn("histórico do equipamento", m.excluir_os(self.conn, os_id))
        m.mudar_status(self.conn, os_id, "cancelada")
        self.assertIsNone(m.excluir_os(self.conn, os_id))

    def test_editar_campos(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Falha", hoje=HOJE)
        self.assertIsNone(m.atualizar_os(self.conn, os_id, causa="Desgaste", pecas_utilizadas="Vela", prioridade="urgente"))
        o = self.conn.execute("SELECT * FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((o["causa"], o["pecas_utilizadas"], o["prioridade"]), ("Desgaste", "Vela", "urgente"))
        self.assertIn("Prioridade inválida", m.atualizar_os(self.conn, os_id, prioridade="máxima"))
        self.assertIn("Descreva o problema", m.atualizar_os(self.conn, os_id, problema=""))

    def test_rastreio_contrato_relatorio(self):
        cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente Teste')").lastrowid
        loc = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional) VALUES (?, 'C-1', 'sistema', 'aberto')",
            (cliente,),
        ).lastrowid
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_parcial', 'R-1', '2026-09-19 10:00')",
            (loc,),
        ).lastrowid
        erro, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="Voltou quebrado",
                                 relatorio_id=rel, hoje=HOJE)
        self.assertIsNone(erro)
        o = self.conn.execute("SELECT locacao_id, relatorio_id FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((o["locacao_id"], o["relatorio_id"]), (loc, rel))
        self.assertEqual([x["id"] for x in m.os_do_contexto(self.conn, locacao_id=loc)], [os_id])
        self.assertEqual([x["id"] for x in m.os_do_contexto(self.conn, relatorio_id=rel)], [os_id])


class TestCustosEIndicadores(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn, "Rompedor 10 kg")
        self.un = _unidade(self.conn, self.eq, horimetro=100)
        self.eq2 = _equip(self.conn, "Roçadeira")

    def _concluida(self, eq, un, abertura, conclusao, horimetro=None, tipo="corretiva", custos=()):
        erro, os_id = m.criar_os(self.conn, eq, tipo, unidade_id=un, problema="Falha", data_abertura=abertura, hoje=HOJE)
        self.assertIsNone(erro, erro)
        for cat, valor in custos:
            self.assertIsNone(m.adicionar_custo(self.conn, os_id, cat, valor, "item"))
        # (o teste é dos indicadores: a leitura com salto grande, como 200 h para 450 h, já vem com a confirmação marcada)
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Feito", conclusao, horimetro_conclusao=horimetro, hoje=HOJE,
                                        confirmou_leitura=True))
        return os_id

    def test_custo_total_por_os_e_por_equipamento(self):
        os1 = self._concluida(self.eq, self.un, "2026-08-01", "2026-08-03", custos=[("mao_de_obra", 100), ("pecas", "50,5")])
        self._concluida(self.eq, self.un, "2026-09-01", "2026-09-02", custos=[("servicos_externos", 200)])
        linhas, total = m.custos_da_os(self.conn, os1)
        self.assertEqual((len(linhas), total), (2, 150.5))
        resumo = m.custos_resumo(self.conn, equipamento_id=self.eq)
        self.assertEqual((resumo["total"], resumo["n_os"]), (350.5, 2))
        self.assertEqual(resumo["por_categoria"]["pecas"], 50.5)
        self.assertEqual(m.custos_resumo(self.conn, unidade_id=self.un)["total"], 350.5)

    def test_validacao_de_custo(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="x", hoje=HOJE)
        self.assertIn("Categoria", m.adicionar_custo(self.conn, os_id, "brinde", 10))
        self.assertIn("valor válido", m.adicionar_custo(self.conn, os_id, "pecas", -5))
        self.assertIn("valor válido", m.adicionar_custo(self.conn, os_id, "pecas", "abc"))
        self.assertIsNone(m.adicionar_custo(self.conn, os_id, "pecas", 0))

    def test_remover_custo(self):
        _, os_id = m.criar_os(self.conn, self.eq, "corretiva", unidade_id=self.un, problema="x", hoje=HOJE)
        m.adicionar_custo(self.conn, os_id, "pecas", 10)
        cid = self.conn.execute("SELECT id FROM manutencao_custos").fetchone()[0]
        self.assertIsNone(m.remover_custo(self.conn, os_id, cid))
        self.assertIn("não encontrado", m.remover_custo(self.conn, os_id, cid))

    def test_indicadores(self):
        self._concluida(self.eq, self.un, "2026-06-01", "2026-06-05", horimetro=200, custos=[("pecas", 100)])
        self._concluida(self.eq, self.un, "2026-08-01", "2026-08-03", horimetro=450, tipo="preventiva", custos=[("mao_de_obra", 300)])
        _, os3 = m.criar_os(self.conn, self.eq2, "corretiva", problema="Motor", data_abertura="2026-09-01", hoje=HOJE)
        ind = m.indicadores(self.conn, hoje=HOJE)
        self.assertEqual(ind["n_os"], 3)
        self.assertEqual(ind["tempo_medio_dias"], 3.0)          # (4 + 2) / 2 concluídas
        self.assertEqual(ind["horas_entre_media"], 250.0)       # 450 - 200
        self.assertEqual(ind["custo_total"], 400.0)
        rompedor = ind["por_equipamento"][0]
        self.assertEqual((rompedor["nome"], rompedor["n_os"], rompedor["n_corretivas"], rompedor["custo"]), ("Rompedor 10 kg", 2, 1, 400.0))
        self.assertEqual(ind["por_unidade"][0]["horas_entre"], 250.0)
        self.assertEqual([r["nome"] for r in ind["mais_problemas"]], ["Rompedor 10 kg", "Roçadeira"])       # empatados: pelo nome
        self.assertEqual(ind["maior_custo"][0]["nome"], "Rompedor 10 kg")
        self.assertEqual(len(m.indicadores(self.conn, desde="2026-08-15", hoje=HOJE)["por_equipamento"]), 1)

    def test_historico_cronologico(self):
        self._concluida(self.eq, self.un, "2026-06-01", "2026-06-05")
        self._concluida(self.eq, self.un, "2026-08-01", "2026-08-03")
        m.registrar_leitura(self.conn, self.un, 300, "2026-07-01", "admin", hoje=HOJE)
        eventos = m.historico(self.conn, self.eq)
        self.assertEqual([e["quando"] for e in eventos], sorted([e["quando"] for e in eventos], reverse=True))
        self.assertEqual({e["tipo"] for e in eventos}, {"os", "leitura"})
        self.assertEqual(len(m.historico(self.conn, self.eq2)), 0)


class TestResumoDashboard(unittest.TestCase):
    def test_contagens(self):
        conn = _conn()
        eq = _equip(conn, "Rompedor 10 kg")
        un = _unidade(conn, eq, "1", horimetro=1245)
        un2 = _unidade(conn, eq, "2", horimetro=10)
        un3 = _unidade(conn, eq, "3", horimetro=10)
        _plano(conn, eq, un, horas=250, base_h=1000)                          # próxima
        _plano(conn, eq, un2, nome="Revisão", horas=5, base_h=0)               # vencida
        m.criar_os(conn, eq, "corretiva", unidade_id=un2, problema="a", hoje=HOJE)          # aguardando
        _, os2 = m.criar_os(conn, eq, "corretiva", unidade_id=un3, problema="b", hoje=HOJE)
        m.mudar_status(conn, os2, "em_manutencao")                                          # em manutenção
        m.criar_os(conn, eq, "preventiva", unidade_id=un, problema="c", data_prevista="2026-10-30", hoje=HOJE)
        r = m.resumo_dashboard(conn, HOJE)
        self.assertEqual((r["em_manutencao"], r["aguardando"], r["vencidas"], r["proximas"], r["programadas"], r["os_abertas"]),
                         (1, 1, 1, 1, 1, 3))
        self.assertEqual([p["nome"] for p in r["atencao"]], ["Revisão", "Troca de óleo"])
        self.assertEqual(m.contagem_alertas(conn, HOJE), 2)

    def test_liberados_apos_manutencao(self):
        conn = _conn()
        eq = _equip(conn)
        un = _unidade(conn, eq, "1", horimetro=1)
        _, os_id = m.criar_os(conn, eq, "corretiva", unidade_id=un, problema="a", data_abertura="2026-09-10", hoje=HOJE)
        m.concluir_os(conn, os_id, "ok", "2026-09-12", hoje=HOJE)
        self.assertEqual(m.resumo_dashboard(conn, HOJE)["liberados"], 1)
        self.assertEqual(m.resumo_dashboard(conn, "2026-12-01")["liberados"], 0)


class TestSalvarPlano(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.eq = _equip(self.conn)
        self.un = _unidade(self.conn, self.eq, horimetro=1245)

    def _salvar(self, **kw):
        args = dict(plano_id=None, equipamento_id=self.eq, unidade_id=self.un, nome="Troca de óleo", hoje=HOJE)
        args.update(kw)
        return m.salvar_plano(self.conn, **args)

    def test_por_horas_usa_a_leitura_atual_como_base_quando_em_branco(self):
        erro, pid = self._salvar(intervalo_horas="250")
        self.assertIsNone(erro)
        plano = self.conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (pid,)).fetchone()
        self.assertEqual((plano["base_horimetro"], plano["base_data"]), (1245, HOJE))

    def test_base_informada_e_respeitada(self):
        _, pid = self._salvar(intervalo_horas="250", base_horimetro="1000", base_data="2026-03-01")
        av = _avaliar(self.conn, pid)
        self.assertEqual((av["principal"]["limite"], av["situacao"]), (1250, "proxima"))

    def test_unidade_sem_leitura_comeca_de_zero(self):
        un2 = _unidade(self.conn, self.eq, "X2", horimetro=None)
        _, pid = self._salvar(unidade_id=un2, intervalo_horas="100")
        self.assertEqual(self.conn.execute("SELECT base_horimetro FROM manutencao_planos WHERE id=?", (pid,)).fetchone()[0], 0.0)

    def test_validacoes(self):
        self.assertIn("Dê um nome", self._salvar(nome="  ", intervalo_horas="10")[0])
        self.assertIn("pelo menos um critério", self._salvar()[0])
        self.assertIn("maior que zero", self._salvar(intervalo_horas="0")[0])
        self.assertIn("inválido", self._salvar(intervalo_horas="abc")[0])
        self.assertIn("maior que zero", self._salvar(intervalo_meses="0")[0])
        self.assertIn("inválido", self._salvar(intervalo_meses="seis")[0])
        self.assertIn("Data limite inválida", self._salvar(data_limite="31/12/2026")[0])
        self.assertIn("no futuro", self._salvar(intervalo_meses="6", base_data="2026-12-01")[0])
        self.assertIn("Aviso em dias", self._salvar(intervalo_meses="6", aviso_dias="-2")[0])

    def test_horas_exigem_unidade_com_horimetro(self):
        sem = _unidade(self.conn, self.eq, "X3", ativo_horimetro=False)
        self.assertIn("Ative o controle de horímetro", self._salvar(unidade_id=sem, intervalo_horas="100")[0])
        eq2 = _equip(self.conn, "Sem unidades")
        self.assertIn("precisa de uma unidade", self._salvar(equipamento_id=eq2, unidade_id=None, intervalo_horas="100")[0])
        self.assertIsNone(self._salvar(equipamento_id=eq2, unidade_id=None, intervalo_meses="6")[0])  # por tempo dispensa unidade

    def test_equipamento_com_unidades_exige_escolher_a_unidade(self):
        self.assertIn("escolha a unidade", self._salvar(unidade_id=None, intervalo_meses="6")[0])

    def test_unidade_de_outro_equipamento(self):
        outro = _equip(self.conn, "Gerador")
        self.assertIn("não pertence", self._salvar(equipamento_id=outro, intervalo_meses="6")[0])

    def test_editar_mantem_equipamento_e_unidade(self):
        _, pid = self._salvar(intervalo_horas="250", base_horimetro="1000")
        outro = _equip(self.conn, "Gerador")
        erro, _ = m.salvar_plano(self.conn, pid, outro, None, "Revisão", intervalo_horas="500", intervalo_meses="12",
                                 aviso_horas="20", aviso_dias="15", hoje=HOJE)
        self.assertIsNone(erro)
        p = self.conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (pid,)).fetchone()
        self.assertEqual((p["equipamento_id"], p["unidade_id"], p["nome"], p["intervalo_horas"], p["intervalo_meses"],
                          p["aviso_horas"], p["aviso_dias"], p["base_horimetro"]), (self.eq, self.un, "Revisão", 500, 12, 20, 15, 1000))
        self.assertIn("não encontrado", m.salvar_plano(self.conn, 999, self.eq, self.un, "x", intervalo_meses="1", hoje=HOJE)[0])


class TestCatalogoEPatrimonios(unittest.TestCase):
    def test_patrimonios_bloqueados_e_catalogo(self):
        conn = _conn()
        eq = _equip(conn, "Rompedor", quantidade_total=3)
        un = _unidade(conn, eq, "00125", horimetro=1)
        _unidade(conn, eq, "00126", horimetro=1)
        outro = _equip(conn, "Livre")
        self.assertEqual(m.patrimonios_bloqueados(conn, HOJE), {})
        _, os_id = m.criar_os(conn, eq, "corretiva", unidade_id=un, problema="x", hoje=HOJE)
        self.assertEqual(m.patrimonios_bloqueados(conn, HOJE), {"00125": f"OS-{os_id:06d}"})
        itens = m.anexar_manutencao_ao_catalogo(conn, [{"id": eq}, {"id": outro}], HOJE)
        self.assertEqual((itens[0]["em_manutencao"], itens[0]["bloqueado_manutencao"]), (1, False))
        self.assertEqual((itens[1]["em_manutencao"], itens[1]["bloqueado_manutencao"]), (0, False))


class TestExclusaoDeUnidadeMantemOHistorico(unittest.TestCase):
    def test_os_sobrevive_com_copia_do_patrimonio_e_leituras_e_planos_somem(self):
        conn = _conn()
        eq = _equip(conn)
        un = _unidade(conn, eq, "00125", horimetro=100)
        _plano(conn, eq, un, horas=100, base_h=0)
        _, os_id = m.criar_os(conn, eq, "corretiva", unidade_id=un, problema="x", hoje=HOJE)
        m.concluir_os(conn, os_id, "ok", HOJE, hoje=HOJE)
        conn.execute("DELETE FROM equipamento_unidades WHERE id=?", (un,))
        o = conn.execute("SELECT unidade_id, patrimonio FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((o["unidade_id"], o["patrimonio"]), (None, "00125"))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM horimetro_leituras").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM manutencao_planos").fetchone()[0], 0)
        self.assertEqual(len(m.historico(conn, eq)), 1)


class TestFormatacao(unittest.TestCase):
    def test_fmt_horas(self):
        self.assertEqual(m.fmt_horas(1245), "1.245 h")
        self.assertEqual(m.fmt_horas(1245.5), "1.245,5 h")
        self.assertEqual(m.fmt_horas(None), "—")
        self.assertEqual(m.fmt_horas(0), "0 h")


if __name__ == "__main__":
    unittest.main()
