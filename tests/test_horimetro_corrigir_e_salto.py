"""Testes do horímetro: corrigir a ÚLTIMA leitura e pedir confirmação para saltos grandes (passo 3.2 da auditoria).

O problema: o horímetro só aumenta, então uma leitura digitada com dígito a mais (a auditoria gravou 9.999.999 h na unidade
do Gerador) travava a unidade para sempre: nenhuma leitura menor entrava, os planos preventivos ficavam distorcidos e
não havia como editar nem excluir a leitura. Agora:

- "Corrigir última leitura": troca o valor da última leitura (a mais alta, a que vale como horímetro atual), sem mexer
  nas anteriores; não deixa o valor ficar abaixo da leitura anterior; acompanha o horímetro guardado na ordem de serviço
  de onde a leitura veio; o horímetro atual e os planos preventivos passam a valer o novo número; e quem corrigiu, o
  valor antigo e o novo ficam no log de atividade e na própria leitura;
- uma leitura mais de 100 horas acima da última só entra com a marcação "Confirmo esta leitura" (em todas as telas onde
  o horímetro é digitado); a correção também pede a marcação quando o valor novo passa de 100 horas acima da leitura
  anterior. O horímetro continua nunca diminuindo por leitura nova.

Roda sobre bancos SQLite em memória (regras) e sobe o sistema inteiro num banco temporário (telas e rotas) — nunca toca
o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import hashlib
import http.client
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

import app.database as database_mod
from app import manutencao as m
from app.database import SCHEMA_PATH
from app.main import app
from app.routers import relatorios_devolucao

HOJE = "2026-09-20"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def _unidade(conn, patrimonio="P1", horimetro_ativo=1):
    equip = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Gerador', 'locacao')").lastrowid
    return conn.execute(
        "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo) VALUES (?, ?, ?)",
        (equip, patrimonio, horimetro_ativo)).lastrowid


def _leitura(conn, unidade, valor, data="2026-09-01", confirmou=True):
    erro, lid = m.registrar_leitura(conn, unidade, valor, data, "Teste", hoje=HOJE, confirmou=confirmou)
    assert erro is None, erro
    return lid


def _atual(conn, unidade):
    return conn.execute("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", (unidade,)).fetchone()[0]


def _leituras(conn, unidade):
    return [r["leitura"] for r in conn.execute(
        "SELECT leitura FROM horimetro_leituras WHERE unidade_id=? ORDER BY id", (unidade,))]


class TestSaltoGrandePedeConfirmacao(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.un = _unidade(self.conn)
        _leitura(self.conn, self.un, 18.0)

    def _registrar(self, valor, **extra):
        return m.registrar_leitura(self.conn, self.un, valor, "2026-09-10", "admin", hoje=HOJE, **extra)

    def test_o_limite_e_de_100_horas(self):
        self.assertEqual(m.LIMITE_SALTO_HORIMETRO, 100.0)

    def test_salto_de_ate_100_horas_entra_sem_confirmar(self):
        erro, _ = self._registrar(118.0)  # exatamente 100 h acima: ainda vale
        self.assertIsNone(erro)
        self.assertEqual(_atual(self.conn, self.un), 118.0)

    def test_salto_acima_de_100_horas_pede_a_marcacao_e_nao_grava(self):
        erro, lid = self._registrar(118.1)
        self.assertIsNone(lid)
        self.assertIn('marque "Confirmo esta leitura"', erro)
        self.assertIn("100,1 h acima da última (18 h)", erro)
        self.assertEqual(_atual(self.conn, self.un), 18.0)
        self.assertEqual(_leituras(self.conn, self.un), [18.0])

    def test_com_a_confirmacao_o_salto_grande_entra(self):
        erro, _ = self._registrar(500.0, confirmou=True)
        self.assertIsNone(erro)
        self.assertEqual(_atual(self.conn, self.un), 500.0)

    def test_caso_da_auditoria_digitar_9999999_nao_entra_sem_confirmar(self):
        self.assertIsNone(self._registrar(25.5)[0])
        erro, _ = self._registrar(150000)
        self.assertIn("Confirmo esta leitura", erro)
        self.assertEqual(_atual(self.conn, self.un), 25.5)  # o horímetro não ficou travado

    def test_a_primeira_leitura_nao_tem_com_o_que_comparar(self):
        outra = _unidade(self.conn, "P2")
        erro, _ = m.registrar_leitura(self.conn, outra, 5000, "2026-09-10", "admin", hoje=HOJE)
        self.assertIsNone(erro)

    def test_o_horimetro_continua_nunca_diminuindo_por_leitura_nova(self):
        erro, _ = self._registrar(10.0, confirmou=True)  # nem com a confirmação
        self.assertIn("não pode ser menor que a atual", erro)

    def test_a_mesma_leitura_de_novo_nao_e_salto(self):
        self.assertIsNone(self._registrar(18.0)[0])


class TestCorrigirUltimaLeitura(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.un = _unidade(self.conn)

    def _corrigir(self, valor, **extra):
        return m.corrigir_ultima_leitura(self.conn, self.un, valor, "admin", hoje=HOJE, **extra)

    def test_troca_so_a_ultima_e_acerta_o_horimetro_atual(self):
        _leitura(self.conn, self.un, 10.0, "2026-09-01")
        _leitura(self.conn, self.un, 20.0, "2026-09-05")
        _leitura(self.conn, self.un, 30.0, "2026-09-10")
        erro, dados = self._corrigir(35.0)
        self.assertIsNone(erro)
        self.assertEqual(dados, {"antiga": 30.0, "nova": 35.0})
        self.assertEqual(_leituras(self.conn, self.un), [10.0, 20.0, 35.0])  # as anteriores não mudam
        self.assertEqual(_atual(self.conn, self.un), 35.0)

    def test_caso_da_auditoria_a_leitura_errada_sai_e_o_horimetro_volta_a_andar(self):
        _leitura(self.conn, self.un, 18.0)
        _leitura(self.conn, self.un, 25.5)
        _leitura(self.conn, self.un, 150000)  # o erro, gravado com a confirmação
        erro, _ = m.registrar_leitura(self.conn, self.un, 27.0, "2026-09-12", "admin", hoje=HOJE)
        self.assertIn("não pode ser menor", erro)  # antes da correção o horímetro estava travado
        self.assertIsNone(self._corrigir(26.0)[0])
        self.assertEqual(_atual(self.conn, self.un), 26.0)
        self.assertIsNone(m.registrar_leitura(self.conn, self.un, 27.0, "2026-09-12", "admin", hoje=HOJE)[0])
        self.assertEqual(_atual(self.conn, self.un), 27.0)

    def test_nao_deixa_o_valor_novo_ficar_abaixo_da_leitura_anterior(self):
        _leitura(self.conn, self.un, 18.0, "2026-09-01")
        _leitura(self.conn, self.un, 25.0, "2026-09-05")
        erro, _ = self._corrigir(17.9)
        self.assertIn("não pode ser menor que a leitura anterior (18 h, de 01/09/2026)", erro)
        self.assertEqual(_leituras(self.conn, self.un), [18.0, 25.0])
        self.assertEqual(_atual(self.conn, self.un), 25.0)

    def test_valor_igual_ao_que_ja_esta_nao_tem_o_que_corrigir(self):
        _leitura(self.conn, self.un, 18.0)
        erro, _ = self._corrigir(18.0)
        self.assertIn("não há o que corrigir", erro)

    def test_salto_grande_sobre_a_anterior_pede_a_marcacao(self):
        _leitura(self.conn, self.un, 18.0, "2026-09-01")
        _leitura(self.conn, self.un, 20.0, "2026-09-05")
        erro, _ = self._corrigir(2550)
        self.assertIn('marque "Confirmo esta leitura"', erro)
        self.assertEqual(_atual(self.conn, self.un), 20.0)
        self.assertIsNone(self._corrigir(2550, confirmou=True)[0])
        self.assertEqual(_atual(self.conn, self.un), 2550.0)

    def test_salto_de_ate_100_horas_sobre_a_anterior_nao_pede_a_marcacao(self):
        _leitura(self.conn, self.un, 18.0, "2026-09-01")
        _leitura(self.conn, self.un, 20.0, "2026-09-05")
        self.assertIsNone(self._corrigir(118.0)[0])

    def test_se_so_ha_uma_leitura_ela_pode_ser_corrigida_para_qualquer_valor_valido(self):
        _leitura(self.conn, self.un, 150000)
        self.assertIsNone(self._corrigir(25.5)[0])
        self.assertEqual((_atual(self.conn, self.un), _leituras(self.conn, self.un)), (25.5, [25.5]))

    def test_valores_que_nao_sao_numero_ou_sao_negativos_sao_recusados(self):
        _leitura(self.conn, self.un, 18.0)
        for ruim in ("abc", "", None, "nan", "inf", "-inf"):
            self.assertIn("só números", self._corrigir(ruim)[0], ruim)
        self.assertIn("negativo", self._corrigir(-1)[0])
        self.assertEqual(_atual(self.conn, self.un), 18.0)

    def test_unidade_sem_leitura_sem_controle_ou_inexistente(self):
        self.assertIn("ainda não tem leitura", self._corrigir(10)[0])
        sem_controle = _unidade(self.conn, "P9", horimetro_ativo=0)
        self.assertIn("Ative o controle", m.corrigir_ultima_leitura(self.conn, sem_controle, 10, "admin", hoje=HOJE)[0])
        self.assertIn("não encontrada", m.corrigir_ultima_leitura(self.conn, 99999, 10, "admin", hoje=HOJE)[0])

    def test_a_correcao_fica_anotada_na_propria_leitura(self):
        lid = _leitura(self.conn, self.un, 18.0)
        self.conn.execute("UPDATE horimetro_leituras SET observacoes='lida no pátio' WHERE id=?", (lid,))
        self._corrigir(19.5)
        obs = self.conn.execute("SELECT observacoes FROM horimetro_leituras WHERE id=?", (lid,)).fetchone()[0]
        self.assertIn("lida no pátio", obs)
        self.assertIn("Corrigida de 18 h para 19,5 h por admin em 20/09/2026.", obs)

    def test_quem_corrigiu_o_valor_antigo_e_o_novo_vao_para_o_log_de_atividade(self):
        _leitura(self.conn, self.un, 150000)
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._corrigir(25.5)
        linha = registro.output[0]
        self.assertIn("[ATIVIDADE]", linha)
        self.assertIn("unidade P1 (Gerador) corrigido por admin: última leitura de 150.000 h para 25,5 h", linha)

    def test_leitura_recusada_nao_deixa_rastro_no_log(self):
        _leitura(self.conn, self.un, 18.0)
        with self.assertNoLogs("locacao", level="WARNING"):
            self._corrigir(18.0)
            self._corrigir("abc")

    def test_a_ultima_e_a_mais_alta_mesmo_que_tenha_data_mais_antiga(self):
        _leitura(self.conn, self.un, 10.0, "2026-09-10")
        _leitura(self.conn, self.un, 20.0, "2026-09-02")  # lançada depois, com data antiga: é o horímetro atual
        self.assertIsNone(self._corrigir(22.0)[0])
        self.assertEqual(_leituras(self.conn, self.un), [10.0, 22.0])


class TestPlanosPreventivosAcompanhamACorrecao(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.un = _unidade(self.conn)
        self.equip = self.conn.execute("SELECT equipamento_id FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()[0]
        _leitura(self.conn, self.un, 1245.0)
        self.plano = self.conn.execute(
            """INSERT INTO manutencao_planos (equipamento_id, unidade_id, nome, intervalo_horas, base_horimetro, base_data)
               VALUES (?, ?, 'Troca de óleo', 250, 1000, '2026-01-01')""", (self.equip, self.un)).lastrowid

    def _situacao(self):
        plano = self.conn.execute("SELECT * FROM manutencao_planos WHERE id=?", (self.plano,)).fetchone()
        return m.avaliar_plano(self.conn, plano, HOJE)

    def test_o_plano_sai_de_vencido_quando_a_leitura_errada_e_corrigida(self):
        self.assertEqual(self._situacao()["situacao"], "proxima")
        _leitura(self.conn, self.un, 150000)
        self.assertEqual(self._situacao()["situacao"], "vencida")  # o erro distorcia o plano
        self.assertIsNone(m.corrigir_ultima_leitura(self.conn, self.un, 1246.0, "admin", hoje=HOJE)[0])
        av = self._situacao()
        self.assertEqual((av["situacao"], av["principal"]["faltam"]), ("proxima", 4))


class TestLeituraVinculadaAUmaOrdemDeServico(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.un = _unidade(self.conn)
        self.equip = self.conn.execute("SELECT equipamento_id FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()[0]
        _leitura(self.conn, self.un, 100.0, "2026-09-01")

    def _os(self, horimetro_abertura=None, horimetro_conclusao=None):
        erro, os_id = m.criar_os(self.conn, self.equip, "corretiva", unidade_id=self.un, problema="Falha",
                                 data_abertura="2026-09-10", horimetro_abertura=horimetro_abertura, hoje=HOJE,
                                 confirmou_leitura=True)
        self.assertIsNone(erro, erro)
        if horimetro_conclusao is not None:
            self.assertIsNone(m.concluir_os(self.conn, os_id, "Feito", "2026-09-12", horimetro_conclusao=horimetro_conclusao,
                                            hoje=HOJE, confirmou_leitura=True))
        return os_id

    def _os_linha(self, os_id):
        return self.conn.execute("SELECT horimetro_abertura, horimetro_conclusao FROM manutencao_os WHERE id=?", (os_id,)).fetchone()

    def test_leitura_da_conclusao_corrigida_acerta_o_horimetro_guardado_na_os(self):
        os_id = self._os(horimetro_conclusao=9999.0)
        self.assertEqual(self._os_linha(os_id)["horimetro_conclusao"], 9999.0)
        self.assertIsNone(m.corrigir_ultima_leitura(self.conn, self.un, 140.0, "admin", hoje=HOJE, confirmou=True)[0])
        self.assertEqual(self._os_linha(os_id)["horimetro_conclusao"], 140.0)  # é a referência dos planos preventivos

    def test_leitura_da_abertura_corrigida_acerta_o_horimetro_de_abertura_da_os(self):
        os_id = self._os(horimetro_abertura=5000.0)
        self.assertEqual(self._os_linha(os_id)["horimetro_abertura"], 5000.0)
        self.assertIsNone(m.corrigir_ultima_leitura(self.conn, self.un, 150.0, "admin", hoje=HOJE, confirmou=True)[0])
        self.assertEqual(self._os_linha(os_id)["horimetro_abertura"], 150.0)

    def test_so_o_horimetro_que_era_a_leitura_errada_muda_na_os(self):
        os_id = self._os(horimetro_abertura=100.0, horimetro_conclusao=9999.0)
        m.corrigir_ultima_leitura(self.conn, self.un, 140.0, "admin", hoje=HOJE, confirmou=True)
        linha = self._os_linha(os_id)
        self.assertEqual((linha["horimetro_abertura"], linha["horimetro_conclusao"]), (100.0, 140.0))


class TestSaltoNaOSENoRelatorio(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.un = _unidade(self.conn)
        self.equip = self.conn.execute("SELECT equipamento_id FROM equipamento_unidades WHERE id=?", (self.un,)).fetchone()[0]
        _leitura(self.conn, self.un, 100.0)

    def test_abrir_os_com_salto_grande_pede_a_marcacao_e_nao_abre(self):
        erro, os_id = m.criar_os(self.conn, self.equip, "corretiva", unidade_id=self.un, problema="Falha",
                                 data_abertura="2026-09-10", horimetro_abertura=5000, hoje=HOJE)
        self.assertIn("Confirmo esta leitura", erro)
        self.assertIsNone(os_id)
        self.assertEqual(_atual(self.conn, self.un), 100.0)

    def test_abrir_os_com_a_marcacao_entra(self):
        erro, os_id = m.criar_os(self.conn, self.equip, "corretiva", unidade_id=self.un, problema="Falha",
                                 data_abertura="2026-09-10", horimetro_abertura=5000, hoje=HOJE, confirmou_leitura=True)
        self.assertIsNone(erro)
        self.assertEqual(_atual(self.conn, self.un), 5000.0)

    def test_concluir_os_com_salto_grande_pede_a_marcacao(self):
        _, os_id = m.criar_os(self.conn, self.equip, "corretiva", unidade_id=self.un, problema="Falha",
                              data_abertura="2026-09-10", hoje=HOJE)
        erro = m.concluir_os(self.conn, os_id, "Feito", "2026-09-12", horimetro_conclusao=5000, hoje=HOJE)
        self.assertIn("Confirmo esta leitura", erro)
        self.assertIsNone(m.concluir_os(self.conn, os_id, "Feito", "2026-09-12", horimetro_conclusao=5000, hoje=HOJE,
                                        confirmou_leitura=True))

    def test_relatorio_de_devolucao_com_salto_grande_pede_a_marcacao(self):
        loc = self.conn.execute(
            "INSERT INTO locacoes (numero_contrato, origem, status_operacional) VALUES ('C-1', 'sistema', 'aberto')").lastrowid
        item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, numero_controle) "
            "VALUES (?, ?, 'Gerador', 1, 'P1')", (loc, self.equip)).lastrowid
        erro = relatorios_devolucao._atualizar_horimetros_do_relatorio(self.conn, loc, "devolucao_total", [item], ["5000"], "admin")
        self.assertIn("Confirmo esta leitura", erro)
        self.assertEqual(_atual(self.conn, self.un), 100.0)
        self.assertIsNone(relatorios_devolucao._atualizar_horimetros_do_relatorio(
            self.conn, loc, "devolucao_total", [item], ["5000"], "admin", confirmou=True))
        self.assertEqual(_atual(self.conn, self.un), 5000.0)


# ---------------------------------------------------------------- telas e rotas, com o sistema inteiro no ar
class _Resposta:
    def __init__(self, status, local, corpo=""):
        self.status = status
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[0]
        self.tipo = consulta.get("tipo", [""])[-1]  # a volta da OS já leva um "tipo=" próprio: vale o último, o do aviso
        self.corpo = corpo


class TestTelasERotasDoHorimetro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-horimetro"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
                     (hashlib.sha256(cls.token.encode()).hexdigest(), agora, agora + 3600))
        conn.commit()
        conn.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.porta = s.getsockname()[1]
        cls.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cls.porta, log_level="critical"))
        cls.thread = threading.Thread(target=cls.servidor.run, daemon=True)
        cls.thread.start()
        limite = time.time() + 15
        while not cls.servidor.started and time.time() < limite:
            time.sleep(0.05)
        assert cls.servidor.started

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.thread.join(timeout=15)
        database_mod.DB_PATH, database_mod.DATA_DIR = cls._db_antigo, cls._dir_antigo
        cls._tmp.cleanup()

    def setUp(self):
        n = self._um("SELECT COUNT(*) FROM equipamentos") + 1
        self.eid = self._sql("INSERT INTO equipamentos (nome, tipo_negocio) VALUES (?, 'locacao') RETURNING id", f"Gerador {n}")[0][0]
        self.uid = self._sql(
            "INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo, horimetro_atual) VALUES (?, ?, 1, 18.0) RETURNING id",
            self.eid, f"G{n}")[0][0]
        self._sql("INSERT INTO horimetro_leituras (unidade_id, leitura, data_leitura, origem) VALUES (?, 18.0, '2026-09-01', 'manual')", self.uid)

    def _pedido(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            corpo = urlencode(dados or {}, doseq=True) if metodo == "POST" else None
            cab = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cab["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cab)
            r = conn.getresponse()
            texto = r.read().decode("utf-8", errors="replace")
            return _Resposta(r.status, r.getheader("Location") or "", texto)
        finally:
            conn.close()

    def _sql(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            linhas = conn.execute(consulta, args).fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _um(self, consulta, *args):
        return self._sql(consulta, *args)[0][0]

    def _atual(self):
        return self._um("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", self.uid)

    def _nova_leitura(self, valor, **extra):
        dados = {"leitura": valor, "data_leitura": "", "responsavel": "admin", "observacoes": ""}
        dados.update(extra)
        return self._pedido("POST", f"/manutencao/unidades/{self.uid}/leitura", dados)

    # ---- a tela da unidade
    def test_tela_da_unidade_tem_o_botao_de_corrigir_e_a_caixa_de_confirmar(self):
        r = self._pedido("GET", f"/equipamentos/{self.eid}/unidades/{self.uid}")
        self.assertEqual(r.status, 200)
        self.assertIn('id="form-corrigir-leitura"', r.corpo)
        self.assertIn(f'action="/manutencao/unidades/{self.uid}/leitura/corrigir"', r.corpo)
        self.assertEqual(r.corpo.count('name="confirmar_leitura"'), 2)  # nova leitura e corrigir
        self.assertIn('data-limite-salto="100"', r.corpo)
        self.assertIn('data-horimetro-atual="18.0"', r.corpo)
        self.assertIn("/static/js/horimetro.js", r.corpo)

    def test_tela_da_unidade_sem_leitura_nao_mostra_o_botao_de_corrigir(self):
        self._sql("DELETE FROM horimetro_leituras WHERE unidade_id=?", self.uid)
        r = self._pedido("GET", f"/equipamentos/{self.eid}/unidades/{self.uid}")
        self.assertEqual(r.status, 200)
        self.assertNotIn('id="form-corrigir-leitura"', r.corpo)
        self.assertNotIn("<summary", r.corpo.split("Leituras do horímetro", 1)[1].split("Planos de manutenção", 1)[0])

    # ---- nova leitura
    def test_nova_leitura_com_salto_grande_sem_a_marcacao_nao_grava(self):
        r = self._nova_leitura("150000")
        self.assertEqual(r.tipo, "danger")
        self.assertIn('marque "Confirmo esta leitura"', r.msg)
        self.assertEqual(self._atual(), 18.0)

    def test_nova_leitura_com_salto_grande_e_a_marcacao_grava(self):
        r = self._nova_leitura("500", confirmar_leitura="1")
        self.assertEqual((r.tipo, r.msg), ("success", "Leitura do horímetro registrada."))
        self.assertEqual(self._atual(), 500.0)

    def test_nova_leitura_normal_nao_pede_nada(self):
        r = self._nova_leitura("40,5")
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._atual(), 40.5)

    def test_atualizacao_rapida_na_tela_do_equipamento_tambem_pede_a_marcacao(self):
        caminho = f"/equipamentos/{self.eid}/unidades/{self.uid}/horimetro"
        r = self._pedido("POST", caminho, {"horimetro_atual": "5000"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Confirmo esta leitura", r.msg)
        self.assertEqual(self._atual(), 18.0)
        r = self._pedido("POST", caminho, {"horimetro_atual": "5000", "confirmar_leitura": "1"})
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._atual(), 5000.0)

    # ---- corrigir a última
    def test_corrigir_a_ultima_leitura_pela_tela(self):
        self._nova_leitura("150000", confirmar_leitura="1")
        self.assertEqual(self._atual(), 150000.0)
        r = self._pedido("POST", f"/manutencao/unidades/{self.uid}/leitura/corrigir", {"leitura": "25,5"})
        self.assertEqual(r.tipo, "success")
        self.assertIn("Última leitura corrigida: de 150.000 h para 25,5 h", r.msg)
        self.assertEqual(r.caminho, f"/equipamentos/{self.eid}/unidades/{self.uid}")
        self.assertEqual(self._atual(), 25.5)
        self.assertEqual([x[0] for x in self._sql("SELECT leitura FROM horimetro_leituras WHERE unidade_id=? ORDER BY id", self.uid)], [18.0, 25.5])

    def test_corrigir_para_baixo_da_leitura_anterior_e_recusado(self):
        self._nova_leitura("30")
        r = self._pedido("POST", f"/manutencao/unidades/{self.uid}/leitura/corrigir", {"leitura": "10"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("não pode ser menor que a leitura anterior", r.msg)
        self.assertEqual(self._atual(), 30.0)

    def test_corrigir_com_salto_grande_precisa_da_marcacao(self):
        self._nova_leitura("30")
        caminho = f"/manutencao/unidades/{self.uid}/leitura/corrigir"
        self.assertEqual(self._pedido("POST", caminho, {"leitura": "2550"}).tipo, "danger")
        self.assertEqual(self._atual(), 30.0)
        self.assertEqual(self._pedido("POST", caminho, {"leitura": "2550", "confirmar_leitura": "1"}).tipo, "success")
        self.assertEqual(self._atual(), 2550.0)

    def test_corrigir_unidade_que_nao_existe(self):
        r = self._pedido("POST", "/manutencao/unidades/99999999/leitura/corrigir", {"leitura": "10"})
        self.assertEqual((r.tipo, r.caminho), ("danger", "/equipamentos"))
        self.assertIn("Unidade não encontrada", r.msg)

    # ---- ordem de serviço
    def test_abrir_os_com_salto_grande_pede_a_marcacao(self):
        dados = {"equipamento_id": self.eid, "unidade_id": self.uid, "quantidade": "1", "tipo": "corretiva", "prioridade": "media",
                 "problema": "não liga", "responsavel": "admin", "horimetro_abertura": "5000"}
        r = self._pedido("POST", "/manutencao/os/nova", dados)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Confirmo esta leitura", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_os WHERE unidade_id=?", self.uid), 0)
        r = self._pedido("POST", "/manutencao/os/nova", dict(dados, confirmar_leitura="1"))
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._atual(), 5000.0)

    def test_concluir_os_com_salto_grande_pede_a_marcacao(self):
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": self.eid, "unidade_id": self.uid, "quantidade": "1",
                                                          "tipo": "corretiva", "prioridade": "media", "problema": "falha", "responsavel": "admin"})
        os_id = int(r.caminho.rsplit("/", 1)[1])
        dados = {"servico_realizado": "trocou a vela", "data_conclusao": "", "horimetro_conclusao": "5000", "nota": ""}
        r = self._pedido("POST", f"/manutencao/os/{os_id}/concluir", dados)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Confirmo esta leitura", r.msg)
        self.assertEqual(self._um("SELECT status FROM manutencao_os WHERE id=?", os_id), "aberta")
        r = self._pedido("POST", f"/manutencao/os/{os_id}/concluir", dict(dados, confirmar_leitura="1"))
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._um("SELECT status FROM manutencao_os WHERE id=?", os_id), "concluida")

    def test_telas_de_os_e_equipamento_trazem_a_caixa_de_confirmar(self):
        for caminho in ("/manutencao/os/nova", f"/equipamentos/{self.eid}/editar"):
            corpo = self._pedido("GET", caminho).corpo
            self.assertIn('name="confirmar_leitura"', corpo, caminho)
            self.assertIn("data-horimetro-atual", corpo, caminho)


class TestArquivosDaTela(unittest.TestCase):
    RAIZ = Path(__file__).resolve().parent.parent / "app"

    def test_o_script_existe_e_a_base_o_carrega(self):
        js = (self.RAIZ / "static" / "js" / "horimetro.js").read_text(encoding="utf-8")
        for atributo in ("data-horimetro-atual", "data-confirma-leitura", "data-limite-salto"):
            self.assertIn(atributo, js)
        self.assertIn("/static/js/horimetro.js", (self.RAIZ / "templates" / "base.html").read_text(encoding="utf-8"))

    def test_todos_os_formularios_que_digitam_horimetro_tem_a_caixa(self):
        for nome in ("equipamento_unidade_detalhe.html", "equipamentos_form.html", "manutencao_os_form.html",
                     "manutencao_os_detalhe.html", "locacoes_relatorio_novo.html"):
            html = (self.RAIZ / "templates" / nome).read_text(encoding="utf-8")
            self.assertIn('name="confirmar_leitura"', html, nome)
            self.assertIn("data-confirma-leitura", html, nome)
            self.assertIn("data-horimetro-atual", html, nome)


if __name__ == "__main__":
    unittest.main()
