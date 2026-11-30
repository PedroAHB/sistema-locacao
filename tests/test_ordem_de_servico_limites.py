"""Testes do passo B.5 do teste de volume (30/09/2026): ordem de serviço com limites.

Reproduzido com POST /manutencao/os/nova: quantidade 99999 num equipamento sem "quantidade total" (OS aberta com 99.999 peças
paradas: bloqueia o equipamento inteiro para contratos e o Dashboard mostrava "Aguardando manutenção" 100.026); abertura em 2030 e
previsão em 2020 (antes da abertura) aceitas; fornecedor "abc", horímetro -5 e horímetro num equipamento sem horímetro abriam a OS
com "Ordem de serviço aberta." e ignoravam o campo em silêncio. Regras decididas pelo dono do sistema:

- equipamento SEM quantidade total cadastrada: mais de 50 peças PEDEM CONFIRMAÇÃO ("Confirmo a quantidade"); só grava se confirmada;
- data de abertura no futuro é ACEITA, com aviso;
- data prevista ANTES da abertura é RECUSADA (previsão no futuro continua valendo: é a manutenção agendada), na abertura e na edição;
- campos inválidos deixam de ser ignorados em silêncio e são RECUSADOS com mensagem: fornecedor que não é número, horímetro negativo e
  horímetro digitado para um equipamento ou unidade sem controle de horímetro.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_js import ler_tela

from app import manutencao as m
from app.database import SCHEMA_PATH
from app.routers import manutencao as rota

HOJE = "2026-09-20"
RAIZ = Path(__file__).resolve().parent.parent


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.sem_total = self._equip("Cavalete sem total", quantidade_total=None)
        self.com_total = self._equip("Cavalete com total", quantidade_total=200)

    def _equip(self, nome, quantidade_total=None):
        return self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, quantidade_total) VALUES (?, 'locacao', ?)", (nome, quantidade_total)).lastrowid

    def _unidade(self, equip, patrimonio, horimetro_ativo, horimetro=None):
        uid = self.conn.execute("INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo) VALUES (?, ?, ?)",
                                (equip, patrimonio, 1 if horimetro_ativo else 0)).lastrowid
        if horimetro is not None:
            erro, _ = m.registrar_leitura(self.conn, uid, horimetro, "2026-09-01", "Teste", hoje=HOJE)
            assert erro is None, erro
        return uid

    def _criar(self, equip=None, **extra):
        dados = dict(tipo="corretiva", problema="não liga", data_abertura=HOJE, hoje=HOJE)
        dados.update(extra)
        return m.criar_os(self.conn, equip or self.sem_total, **dados)

    def _n_os(self):
        return self.conn.execute("SELECT COUNT(*) FROM manutencao_os").fetchone()[0]


class TestQuantidadeSemTotal(Base):
    def test_ate_50_pecas_abre_sem_perguntar(self):
        erro, os_id = self._criar(quantidade="50")
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT quantidade FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], 50)

    def test_acima_de_50_pede_confirmacao_e_nao_grava(self):
        erro, os_id = self._criar(quantidade="51")
        self.assertIsNone(os_id)
        self.assertIn("51 peças é muito para um equipamento sem quantidade total cadastrada", erro)
        self.assertIn("acima de 50 o sistema pede confirmação", erro)
        self.assertIn('marque "Confirmo a quantidade" e abra a OS de novo', erro)
        self.assertIn("Cadastrar a quantidade total do equipamento evita este aviso", erro)
        self.assertEqual(self._n_os(), 0)

    def test_o_numero_absurdo_do_teste_de_volume(self):
        erro, os_id = self._criar(quantidade="99999")
        self.assertIsNone(os_id)
        self.assertTrue(erro.startswith("99.999 peças é muito"))
        self.assertEqual(self._n_os(), 0)

    def test_confirmada_a_os_abre(self):
        erro, os_id = self._criar(quantidade="99999", confirmou_quantidade=True)
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT quantidade FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], 99999)

    def test_com_quantidade_total_cadastrada_nada_muda(self):
        for quantidade in ("51", "150", "200"):
            erro, os_id = self._criar(equip=self.com_total, quantidade=quantidade)
            self.assertIsNone(erro, quantidade)

    def test_quantidade_total_zero_conta_como_sem_total(self):
        zerado = self._equip("Cavalete zerado", quantidade_total=0)
        erro, os_id = self._criar(equip=zerado, quantidade="51")
        self.assertIn("é muito para um equipamento sem quantidade total", erro)

    def test_equipamento_com_unidades_nao_usa_a_quantidade(self):
        eq = self._equip("Gerador", quantidade_total=None)
        uid = self._unidade(eq, "G-1", horimetro_ativo=False)
        erro, os_id = self._criar(equip=eq, unidade_id=uid, quantidade="99999")
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT quantidade FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], 1)

    def test_as_recusas_de_antes_continuam(self):
        self.assertEqual(self._criar(quantidade="abc")[0], "Quantidade inválida. Digite um número inteiro, por exemplo 2.")
        self.assertEqual(self._criar(quantidade="2.5")[0], "Quantidade inválida. Digite um número inteiro, por exemplo 2.")
        self.assertEqual(self._criar(quantidade="0")[0], "A quantidade em manutenção deve ser de pelo menos 1.")


class TestDatas(Base):
    def test_previsao_antes_da_abertura_e_recusada(self):
        erro, os_id = self._criar(data_abertura="2026-09-20", data_prevista="2020-01-01")
        self.assertIsNone(os_id)
        self.assertEqual(erro, "A data prevista (01/01/2020) não pode ser antes da abertura (20/09/2026). Confira as duas datas.")
        self.assertEqual(self._n_os(), 0)

    def test_previsao_no_mesmo_dia_ou_depois_vale_e_agendada_no_futuro_tambem(self):
        for prevista in ("2026-09-20", "2026-09-21", "2030-01-01"):
            erro, os_id = self._criar(data_abertura="2026-09-20", data_prevista=prevista)
            self.assertIsNone(erro, prevista)

    def test_sem_previsao_continua_valendo(self):
        self.assertIsNone(self._criar(data_prevista="")[0])
        self.assertIsNone(self._criar(data_prevista=None)[0])

    def test_as_recusas_de_data_de_antes_continuam(self):
        self.assertEqual(self._criar(data_prevista="2026-02-30")[0], "Data prevista inválida. Escolha o dia no calendário.")
        self.assertEqual(self._criar(data_abertura="2026-02-30")[0], "Data de abertura inválida. Escolha o dia no calendário.")

    def test_editar_a_previsao_para_antes_da_abertura_e_recusado(self):
        _, os_id = self._criar(data_abertura="2026-09-20", data_prevista="2026-09-25")
        erro = m.atualizar_os(self.conn, os_id, data_prevista="2026-09-10")
        self.assertEqual(erro, "A data prevista (10/09/2026) não pode ser antes da abertura (20/09/2026). Confira as duas datas.")
        self.assertEqual(self.conn.execute("SELECT data_prevista FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], "2026-09-25")

    def test_editar_a_previsao_para_uma_data_boa_ou_limpar_funciona(self):
        _, os_id = self._criar(data_abertura="2026-09-20", data_prevista="2026-09-25")
        self.assertIsNone(m.atualizar_os(self.conn, os_id, data_prevista="2026-10-02"))
        self.assertEqual(self.conn.execute("SELECT data_prevista FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], "2026-10-02")
        self.assertIsNone(m.atualizar_os(self.conn, os_id, data_prevista=""))
        self.assertIsNone(self.conn.execute("SELECT data_prevista FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0])


class TestHorimetro(Base):
    def test_horimetro_num_equipamento_sem_unidade_e_recusado(self):
        erro, os_id = self._criar(horimetro_abertura="50")
        self.assertIsNone(os_id)
        self.assertIn("não controla horímetro: deixe o campo do horímetro em branco", erro)
        self.assertEqual(self._n_os(), 0)

    def test_horimetro_negativo_ou_positivo_numa_unidade_sem_controle_e_recusado(self):
        eq = self._equip("Gerador sem horímetro")
        uid = self._unidade(eq, "G-1", horimetro_ativo=False)
        for valor in ("-5", "50", "0"):
            erro, os_id = self._criar(equip=eq, unidade_id=uid, horimetro_abertura=valor)
            self.assertIn("não controla horímetro", erro, valor)
        self.assertEqual(self._n_os(), 0)

    def test_horimetro_em_branco_continua_valendo_em_qualquer_equipamento(self):
        eq = self._equip("Gerador sem horímetro")
        uid = self._unidade(eq, "G-1", horimetro_ativo=False)
        for extra in ({}, {"horimetro_abertura": ""}, {"horimetro_abertura": "   "}, {"horimetro_abertura": None}):
            self.assertIsNone(self._criar(**extra)[0], extra)
            self.assertIsNone(self._criar(equip=eq, unidade_id=uid, **extra)[0], extra)

    def test_unidade_com_controle_negativo_texto_e_valor_bom(self):
        eq = self._equip("Gerador")
        uid = self._unidade(eq, "G-2", horimetro_ativo=True, horimetro=100)
        self.assertEqual(self._criar(equip=eq, unidade_id=uid, horimetro_abertura="-5")[0], "O horímetro não pode ser negativo.")
        self.assertEqual(self._criar(equip=eq, unidade_id=uid, horimetro_abertura="abc")[0], "Horímetro inválido. Digite só números, por exemplo 1250.")
        self.assertEqual(self._criar(equip=eq, unidade_id=uid, horimetro_abertura="inf")[0], "Horímetro inválido. Digite só números, por exemplo 1250.")
        erro, os_id = self._criar(equip=eq, unidade_id=uid, horimetro_abertura="110,5")
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT horimetro_abertura FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], 110.5)

    def test_unidade_com_controle_e_campo_em_branco_usa_a_leitura_atual(self):
        eq = self._equip("Gerador")
        uid = self._unidade(eq, "G-3", horimetro_ativo=True, horimetro=240)
        erro, os_id = self._criar(equip=eq, unidade_id=uid, horimetro_abertura="")
        self.assertIsNone(erro)
        self.assertEqual(self.conn.execute("SELECT horimetro_abertura FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], 240)


class _RequestFake:
    class state:
        usuario = "admin"


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    # o endereço de volta já leva "tipo=corretiva" (o tipo da OS) e a mensagem acrescenta "tipo=danger": vale o último, como na tela
    return _consulta(resposta).get("tipo", [""])[-1]


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


class TestRota(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        patcher = mock.patch.object(rota, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.equip = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Cavalete', 'locacao')").lastrowid
        self.forn = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Oficina Campinas')").lastrowid
        self.conn.commit()      # (a rota desfaz o que ficou sem commit quando dá erro)

    def _abrir(self, **extra):
        dados = dict(equipamento_id=self.equip, unidade_id="", quantidade="1", tipo="corretiva", plano_id="", prioridade="media",
                     problema="não liga", causa="", responsavel="", fornecedor_id="", data_abertura="2026-09-20", data_prevista="",
                     horimetro_abertura="", locacao_id="", relatorio_id="", observacoes="", origem_os="", confirmar_leitura="",
                     confirmar_quantidade="")
        dados.update(extra)
        return rota.os_nova_salvar(_RequestFake(), **dados)

    def _n_os(self):
        return self.conn.execute("SELECT COUNT(*) FROM manutencao_os").fetchone()[0]

    def test_o_caminho_normal_continua_igual(self):
        resp = self._abrir(fornecedor_id=str(self.forn))
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Ordem de serviço aberta."))
        self.assertEqual(self.conn.execute("SELECT fornecedor_id FROM manutencao_os").fetchone()[0], self.forn)

    def test_campo_com_texto_no_lugar_de_numero_e_recusado_em_vez_de_ignorado(self):
        for campo, mensagem in (("fornecedor_id", "Fornecedor inválido."), ("unidade_id", "Unidade inválida. Escolha uma das opções da lista."), ("plano_id", "Plano inválido. Escolha uma das opções da lista."),
                                ("locacao_id", "Contrato inválido. Escolha uma das opções da lista."), ("relatorio_id", "Relatório inválido. Escolha uma das opções da lista."),
                                ("origem_os", "Ordem de serviço de origem inválida. Escolha uma das opções da lista.")):
            resp = self._abrir(**{campo: "abc"})
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", mensagem), campo)
        self.assertEqual(self._n_os(), 0)

    def test_fornecedor_que_nao_existe_continua_com_a_mensagem_de_antes(self):
        resp = self._abrir(fornecedor_id="9999")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Fornecedor não encontrado. Volte à lista e abra de novo."))
        self.assertEqual(self._n_os(), 0)

    def test_abertura_no_futuro_e_aceita_com_aviso(self):
        resp = self._abrir(data_abertura="2099-01-01")
        self.assertEqual(_tipo(resp), "warning")
        self.assertEqual(_msg(resp), "Ordem de serviço aberta. A data de abertura ainda não chegou; confira se está certa.")
        self.assertEqual(self.conn.execute("SELECT data_abertura FROM manutencao_os").fetchone()[0], "2099-01-01")

    def test_abertura_de_hoje_ou_passada_nao_avisa(self):
        for dia in ("2026-09-20", "2020-01-01", ""):
            resp = self._abrir(data_abertura=dia)
            self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Ordem de serviço aberta."), dia)

    def test_previsao_antes_da_abertura_pela_rota(self):
        resp = self._abrir(data_abertura="2026-09-20", data_prevista="2020-01-01")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("A data prevista (01/01/2020) não pode ser antes da abertura (20/09/2026)", _msg(resp))
        self.assertEqual(self._n_os(), 0)

    def test_quantidade_acima_de_50_pede_confirmacao_pela_rota(self):
        resp = self._abrir(quantidade="99999")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("99.999 peças é muito para um equipamento sem quantidade total", _msg(resp))
        self.assertEqual(self._n_os(), 0)
        resp = self._abrir(quantidade="99999", confirmar_quantidade="1")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Ordem de serviço aberta."))
        self.assertEqual(self.conn.execute("SELECT quantidade FROM manutencao_os").fetchone()[0], 99999)

    def test_horimetro_num_equipamento_sem_controle_pela_rota(self):
        resp = self._abrir(horimetro_abertura="50")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("não controla horímetro", _msg(resp))
        self.assertEqual(self._n_os(), 0)


class TestTela(unittest.TestCase):
    """A tela mostra a caixa "Confirmo a quantidade" só quando precisa (equipamento sem quantidade total e mais de 50 peças) e
    esvazia o horímetro escondido, que ainda seria enviado."""

    def setUp(self):
        self.html = ler_tela("manutencao_os_form.html")

    def test_a_caixa_de_confirmacao_existe_e_comeca_escondida(self):
        self.assertIn('name="confirmar_quantidade"', self.html)
        self.assertIn('id="confirma-quantidade" style="display:none;"', self.html)
        self.assertIn("manut.LIMITE_QUANTIDADE_SEM_TOTAL", self.html)

    def test_a_tela_sabe_quais_equipamentos_nao_tem_quantidade_total(self):
        self.assertIn("sem_total_json", self.html)
        self.assertIn("atualizarConfirmacaoQuantidade", self.html)
        self.assertIn("locacao:restaurado", self.html)

    def test_horimetro_escondido_e_esvaziado(self):
        self.assertIn("inpHor.value = ''", self.html)


if __name__ == "__main__":
    unittest.main()
