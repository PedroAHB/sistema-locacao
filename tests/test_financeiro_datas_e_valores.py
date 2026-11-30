"""Testes: datas e valores do Financeiro são validados na gravação, e os relatórios por data não caem com dado ruim.

Reproduzido na auditoria de 30/09/2026: o vencimento "31/12/2026" foi gravado numa conta a pagar e numa a receber (uma
conta assim nunca vence: o sistema compara datas como texto); no caixa foram gravados uma data "lixo" e um valor de
R$ 1 quatrilhão; e uma data ruim no caixa derrubou "Faturamento por mês" (tela e CSV, erro 500). Agora:

- valor maior que zero e até R$ 100 milhões, e data que existe de verdade (ano entre 2000 e 2100), em conta a receber
  nova e editada, conta a pagar nova e editada, pagamento das duas, lançamento do caixa e vencimento do custo da OS
  (app/validacao.py); a rota recusa, avisa em vermelho e não grava nada;
- "Faturamento por mês" e "Inadimplência" ignoram a linha com data inválida e a listam num aviso "lançamento com data
  inválida" em vez de dar erro 500.

Parte roda em bancos SQLite em memória (app/schema.sql) e parte sobe o sistema inteiro (uvicorn, numa porta livre, com
um banco temporário) e chama cada rota de verdade. Nunca toca o banco real.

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
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

import app.database as database_mod
from app import manutencao as m
from app.database import SCHEMA_PATH
from app.faturamento import faturamento_por_mes, rotulo_do_mes
from app.main import app
from app.routers.relatorios import linhas_inadimplencia
from app.validacao import TETO_VALOR, data_do_banco, validar_data, validar_data_hora, validar_valor

DATAS_QUE_NAO_EXISTEM = ["31/12/2026", "2026-02-30", "2026-13-01", "2026-00-10", "lixo", "2026-9-3", "0000-00-00", "20261231"]
DATAS_FORA_DO_ESPERADO = ["1999-12-31", "2101-01-01", "9999-12-31"]


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


# ===================================================================================== as regras, sozinhas
class TestValidarValor(unittest.TestCase):
    def test_valor_bom(self):
        for v in (0.01, 1, 150.5, 99999999.99, TETO_VALOR):
            self.assertIsNone(validar_valor(v), v)

    def test_zero_negativo_e_que_nao_e_numero(self):
        for v in (0, -1, -0.01, 0.004, float("nan"), float("inf"), float("-inf"), None):
            self.assertIn("maior que zero", validar_valor(v) or "", v)

    def test_acima_do_teto(self):
        for v in (TETO_VALOR + 0.01, 1e9, 1e15, 1e30):
            erro = validar_valor(v)
            self.assertIn("passa do limite de R$ 100.000.000,00", erro or "", v)

    def test_o_rotulo_vai_na_mensagem(self):
        self.assertEqual(validar_valor(0, "O valor do pagamento"), "O valor do pagamento precisa ser maior que zero.")


class TestValidarData(unittest.TestCase):
    def test_data_boa(self):
        for texto, esperado in (("2026-12-31", "2026-12-31"), (" 2026-09-30 ", "2026-09-30"), ("2024-02-29", "2024-02-29"),
                                ("2000-01-01", "2000-01-01"), ("2100-12-31", "2100-12-31")):
            self.assertEqual(validar_data(texto), (None, esperado), texto)

    def test_data_que_nao_existe(self):
        for texto in DATAS_QUE_NAO_EXISTEM + ["2025-02-29"]:
            erro, dia = validar_data(texto, "O vencimento")
            self.assertEqual(dia, None, texto)
            self.assertIn("O vencimento não é uma data válida", erro, texto)

    def test_ano_fora_de_2000_a_2100(self):
        for texto in DATAS_FORA_DO_ESPERADO:
            erro, dia = validar_data(texto)
            self.assertIsNone(dia, texto)
            self.assertIn("o ano precisa estar entre 2000 e 2100", erro, texto)

    def test_vazio_pede_a_data(self):
        for texto in ("", "   ", None):
            self.assertEqual(validar_data(texto, "O vencimento"), ("Informe o vencimento.", None))


class TestValidarDataHora(unittest.TestCase):
    def test_vazio_vale_agora(self):
        for texto in ("", "  ", None):
            self.assertEqual(validar_data_hora(texto), (None, None))

    def test_campo_de_data_e_hora(self):
        self.assertEqual(validar_data_hora("2026-09-20T14:30"), (None, "2026-09-20 14:30"))
        self.assertEqual(validar_data_hora("2026-09-20 14:30"), (None, "2026-09-20 14:30"))
        self.assertEqual(validar_data_hora("2026-09-20T14:30:15"), (None, "2026-09-20 14:30"))
        self.assertEqual(validar_data_hora("2026-09-20T00:00"), (None, "2026-09-20 00:00"))

    def test_so_a_data_tambem_vale(self):
        self.assertEqual(validar_data_hora("2026-09-20"), (None, "2026-09-20"))

    def test_data_ou_hora_que_nao_existe(self):
        for texto in ("lixo", "31/12/2026 10:00", "2026-02-30T10:00", "2026-09-20T24:00", "2026-09-20T10:60", "1999-01-01T10:00"):
            erro, valor = validar_data_hora(texto)
            self.assertIsNone(valor, texto)
            self.assertTrue(erro, texto)


class TestDataDoBanco(unittest.TestCase):
    def test_le_data_com_ou_sem_hora(self):
        self.assertEqual(data_do_banco("2026-09-20"), date(2026, 9, 20))
        self.assertEqual(data_do_banco("2026-09-20 14:30"), date(2026, 9, 20))
        self.assertEqual(data_do_banco("2026-09-20T14:30"), date(2026, 9, 20))

    def test_data_ruim_volta_none_em_vez_de_dar_erro(self):
        for texto in (None, "", "lixo", "31/12/2026", "2026-02-30", "2020-99-99", 12345):
            self.assertIsNone(data_do_banco(texto), texto)


# ===================================================================================== o sistema de verdade
class _Resposta:
    def __init__(self, status, local, corpo=b""):
        self.status = status
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[0]
        self.tipo = consulta.get("tipo", [""])[0]
        self.corpo = corpo.decode("utf-8", "replace")


class _BaseComServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-financeiro-datas"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute(
            "INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
            (hashlib.sha256(cls.token.encode()).hexdigest(), agora, agora + 3600),
        )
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
        assert cls.servidor.started, "o servidor de teste não subiu"

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.thread.join(timeout=15)
        database_mod.DB_PATH, database_mod.DATA_DIR = cls._db_antigo, cls._dir_antigo
        cls._tmp.cleanup()

    def _pedido(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            corpo = urlencode(dados or {}, doseq=True) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            return _Resposta(r.status, r.getheader("Location") or "", r.read())
        finally:
            conn.close()

    def _sql(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            cur = conn.execute(consulta, args)
            linhas = cur.fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _um(self, consulta, *args):
        return self._sql(consulta, *args)[0][0]

    def assertRecusou(self, resp, caminho, texto):
        self.assertEqual(resp.status, 303)
        self.assertEqual(resp.caminho, caminho)
        self.assertEqual(resp.tipo, "danger", resp.msg)
        self.assertIn(texto, resp.msg)


class TestContaAReceber(_BaseComServidor):
    def setUp(self):
        n = self._um("SELECT COUNT(*) FROM clientes") + 1
        self.cliente = self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {n}")[0][0]
        self.conta = self._sql(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Conta boa', 100, '2026-10-01', 'aberto') RETURNING id",
            self.cliente)[0][0]
        self.antes = self._um("SELECT COUNT(*) FROM contas_receber")

    def _nova(self, **extra):
        dados = {"cliente_id": self.cliente, "descricao": "Aluguel", "valor": "250.00", "vencimento": "2026-12-31", "forma_pagamento": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/receber/novo", dados)

    def test_conta_nova_com_data_que_nao_existe_e_recusada(self):
        for texto in DATAS_QUE_NAO_EXISTEM:
            with self.subTest(vencimento=texto):
                self.assertRecusou(self._nova(vencimento=texto), "/financeiro", "não é uma data válida")
                self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), self.antes)

    def test_conta_nova_com_ano_fora_do_esperado_e_recusada(self):
        for texto in DATAS_FORA_DO_ESPERADO:
            with self.subTest(vencimento=texto):
                self.assertRecusou(self._nova(vencimento=texto), "/financeiro", "o ano precisa estar entre 2000 e 2100")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), self.antes)

    def test_conta_nova_sem_vencimento_avisa_em_vez_de_dar_erro(self):
        self.assertRecusou(self._nova(vencimento=""), "/financeiro", "Informe o vencimento")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), self.antes)

    def test_conta_nova_com_valor_acima_do_teto_e_recusada(self):
        for valor in ("1000000000000000", "100000000.01", "1e9"):
            with self.subTest(valor=valor):
                self.assertRecusou(self._nova(valor=valor), "/financeiro", "passa do limite de R$ 100.000.000,00")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), self.antes)

    def test_conta_nova_com_valor_que_nao_e_positivo_e_recusada(self):
        for valor in ("0", "-5", "nan", "inf"):
            with self.subTest(valor=valor):
                self.assertRecusou(self._nova(valor=valor), "/financeiro", "maior que zero")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), self.antes)

    def test_conta_de_contrato_tambem_confere_a_data_antes_de_tudo(self):
        resp = self._nova(locacao_id="1", vencimento="31/12/2026")
        self.assertRecusou(resp, "/financeiro", "não é uma data válida")

    def test_conta_nova_valida_grava_normal(self):
        resp = self._nova(valor="100000000")  # exatamente o teto
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        linha = self._sql("SELECT valor, vencimento FROM contas_receber WHERE descricao='Aluguel'")[0]
        self.assertEqual(linha, (100000000.0, "2026-12-31"))

    def test_editar_com_data_ruim_ou_valor_ruim_nao_muda_a_conta(self):
        destino = f"/financeiro/receber/{self.conta}/editar"
        base = {"descricao": "Conta boa", "valor": "100.00", "vencimento": "2026-10-01", "forma_pagamento": ""}
        for campo, ruim, texto in (("vencimento", "31/12/2026", "não é uma data válida"), ("vencimento", "2026-02-30", "não é uma data válida"),
                                   ("vencimento", "", "Informe o vencimento"), ("valor", "1e15", "passa do limite"), ("valor", "0", "maior que zero")):
            with self.subTest(**{campo: ruim}):
                self.assertRecusou(self._pedido("POST", destino, {**base, campo: ruim}), destino, texto)
                self.assertEqual(self._sql("SELECT valor, vencimento FROM contas_receber WHERE id=?", self.conta)[0], (100.0, "2026-10-01"))

    def test_editar_valido_continua_funcionando(self):
        resp = self._pedido("POST", f"/financeiro/receber/{self.conta}/editar",
                            {"descricao": "Conta boa", "valor": "120.50", "vencimento": "2026-11-15", "forma_pagamento": ""})
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._sql("SELECT valor, vencimento FROM contas_receber WHERE id=?", self.conta)[0], (120.5, "2026-11-15"))

    def test_pagamento_com_data_ruim_nao_entra_no_caixa(self):
        destino = f"/financeiro/receber/{self.conta}/pagamento"
        movs = self._um("SELECT COUNT(*) FROM movimentacoes")
        for data_hora in ("lixo", "31/12/2026 10:00", "2026-02-30T10:00", "2026-09-20T25:00", "1999-01-01T10:00"):
            with self.subTest(data_hora=data_hora):
                resp = self._pedido("POST", destino, {"valor": "40", "forma_pagamento": "PIX", "responsavel": "Maria", "data_hora": data_hora})
                self.assertRecusou(resp, destino, "A data do pagamento")
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes"), movs)
        self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_receber WHERE id=?", self.conta)[0], (0.0, "aberto"))

    def test_pagamento_com_valor_acima_do_teto_ou_zero_e_recusado(self):
        destino = f"/financeiro/receber/{self.conta}/pagamento"
        self.assertRecusou(self._pedido("POST", destino, {"valor": "1e15", "data_hora": ""}), destino, "passa do limite")
        self.assertRecusou(self._pedido("POST", destino, {"valor": "0", "data_hora": ""}), destino, "O valor do pagamento precisa ser maior que zero")
        self.assertEqual(self._sql("SELECT valor_pago FROM contas_receber WHERE id=?", self.conta)[0][0], 0.0)

    def test_pagamento_valido_grava_a_data_normalizada(self):
        resp = self._pedido("POST", f"/financeiro/receber/{self.conta}/pagamento",
                            {"valor": "40", "forma_pagamento": "PIX", "responsavel": "Maria", "data_hora": "2026-09-20T14:30"})
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._sql("SELECT data, valor FROM movimentacoes WHERE conta_receber_id=?", self.conta)[0], ("2026-09-20 14:30", 40.0))
        self.assertEqual(self._sql("SELECT pagamento, status FROM contas_receber WHERE id=?", self.conta)[0], ("2026-09-20", "parcial"))

    def test_pagamento_sem_data_usa_agora(self):
        self._pedido("POST", f"/financeiro/receber/{self.conta}/pagamento", {"valor": "10", "data_hora": ""})
        self.assertEqual(self._sql("SELECT data FROM movimentacoes WHERE conta_receber_id=?", self.conta)[0][0][:10], date.today().isoformat())


class TestContaAPagar(_BaseComServidor):
    def setUp(self):
        self.conta = self._sql(
            "INSERT INTO contas_pagar (descricao, valor, vencimento, status) VALUES ('Conta boa', 100, '2026-10-01', 'aberto') RETURNING id")[0][0]
        self.antes = self._um("SELECT COUNT(*) FROM contas_pagar")

    def _nova(self, **extra):
        dados = {"fornecedor_id": "", "descricao": "Cimento", "valor": "250.00", "vencimento": "2026-12-31", "categoria": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/pagar/novo", dados)

    def test_conta_nova_com_data_que_nao_existe_e_recusada(self):
        for texto in DATAS_QUE_NAO_EXISTEM + DATAS_FORA_DO_ESPERADO + [""]:
            with self.subTest(vencimento=texto):
                resp = self._nova(vencimento=texto)
                self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, "/financeiro", "danger"), resp.msg)
                self.assertEqual(self._um("SELECT COUNT(*) FROM contas_pagar"), self.antes)

    def test_conta_nova_com_valor_acima_do_teto_ou_que_nao_e_positivo_e_recusada(self):
        for valor, texto in (("1000000000000000", "passa do limite"), ("0", "maior que zero"), ("-1", "maior que zero"), ("nan", "maior que zero")):
            with self.subTest(valor=valor):
                self.assertRecusou(self._nova(valor=valor), "/financeiro", texto)
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_pagar"), self.antes)

    def test_conta_nova_valida_grava_normal(self):
        resp = self._nova()
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._sql("SELECT valor, vencimento FROM contas_pagar WHERE descricao='Cimento'")[0], (250.0, "2026-12-31"))

    def test_editar_com_data_ruim_ou_valor_ruim_nao_muda_a_conta(self):
        destino = f"/financeiro/pagar/{self.conta}/editar"
        base = {"descricao": "Conta boa", "valor": "100.00", "vencimento": "2026-10-01", "categoria": ""}
        for campo, ruim, texto in (("vencimento", "31/12/2026", "não é uma data válida"), ("vencimento", "", "Informe o vencimento"),
                                   ("valor", "1e15", "passa do limite"), ("valor", "0", "maior que zero")):
            with self.subTest(**{campo: ruim}):
                self.assertRecusou(self._pedido("POST", destino, {**base, campo: ruim}), destino, texto)
                self.assertEqual(self._sql("SELECT valor, vencimento FROM contas_pagar WHERE id=?", self.conta)[0], (100.0, "2026-10-01"))

    def test_pagamento_com_data_ruim_nao_entra_no_caixa(self):
        destino = f"/financeiro/pagar/{self.conta}/pagamento"
        movs = self._um("SELECT COUNT(*) FROM movimentacoes")
        for data_hora in ("lixo", "2026-02-30T10:00", "2026-09-20T10:75"):
            with self.subTest(data_hora=data_hora):
                self.assertRecusou(self._pedido("POST", destino, {"valor": "40", "data_hora": data_hora}), destino, "A data do pagamento")
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes"), movs)
        self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_pagar WHERE id=?", self.conta)[0], (0.0, "aberto"))

    def test_pagamento_valido_grava_a_data_normalizada(self):
        resp = self._pedido("POST", f"/financeiro/pagar/{self.conta}/pagamento", {"valor": "40", "data_hora": "2026-09-20T14:30"})
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._sql("SELECT data, tipo FROM movimentacoes WHERE conta_pagar_id=?", self.conta)[0], ("2026-09-20 14:30", "saida"))


class TestCaixa(_BaseComServidor):
    def setUp(self):
        self.antes = self._um("SELECT COUNT(*) FROM movimentacoes")

    def _lancar(self, **extra):
        dados = {"tipo": "entrada", "valor": "75.00", "data": "2026-09-10", "categoria": "Outros", "descricao": "Venda de sucata"}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/movimentacao/novo", dados)

    def _nada_entrou(self):
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes"), self.antes)

    def test_data_que_nao_existe_e_recusada(self):
        for texto in DATAS_QUE_NAO_EXISTEM + DATAS_FORA_DO_ESPERADO + [""]:
            with self.subTest(data=texto):
                resp = self._lancar(data=texto)
                self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, "/financeiro", "danger"), resp.msg)
                self.assertIn("data do lançamento", resp.msg)
        self._nada_entrou()

    def test_valor_de_um_quatrilhao_e_recusado(self):
        for valor in ("1000000000000000", "100000000.01"):
            with self.subTest(valor=valor):
                self.assertRecusou(self._lancar(valor=valor), "/financeiro", "passa do limite de R$ 100.000.000,00")
        self._nada_entrou()

    def test_valor_que_nao_e_positivo_e_recusado(self):
        for valor in ("0", "-10", "nan", "inf"):
            with self.subTest(valor=valor):
                self.assertRecusou(self._lancar(valor=valor), "/financeiro", "maior que zero")
        self._nada_entrou()

    def test_tipo_que_nao_e_entrada_nem_saida_e_recusado_em_vez_de_dar_erro(self):
        resp = self._lancar(tipo="lixo")
        self.assertRecusou(resp, "/financeiro", "entrada ou uma saída")
        self._nada_entrou()

    def test_lancamento_valido_grava_normal(self):
        for tipo in ("entrada", "saida"):
            resp = self._lancar(tipo=tipo)
            self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes"), self.antes + 2)
        self.assertEqual(self._sql("SELECT data, valor FROM movimentacoes ORDER BY id DESC LIMIT 1")[0], ("2026-09-10", 75.0))


class TestRelatoriosComDadoRuimNoBanco(_BaseComServidor):
    """Dado ruim que já estava gravado (de antes das validações): o relatório ignora a linha e avisa, não dá erro 500."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('entrada', 25.5, '2026-08-20', 'Outros', 'Venda de ferro velho')")
        conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('entrada', 500, 'lixo', 'Outros', 'Venda de sucata')")
        conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('entrada', 70, '2026-02-30', 'Outros', 'Conserto de roçadeira')")
        cliente = conn.execute("INSERT INTO clientes (nome, origem) VALUES ('Cliente Devedor', 'sistema')").lastrowid
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Conta velha', 100, '2026-01-05', 'aberto')", (cliente,))
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Conta com data ruim', 300, '2020-99-99', 'aberto')", (cliente,))
        conn.commit()
        conn.close()

    def test_faturamento_por_mes_abre_ignora_a_linha_e_avisa(self):
        resp = self._pedido("GET", "/relatorios/faturamento")
        self.assertEqual(resp.status, 200)
        self.assertIn("Agosto/2026", resp.corpo)                                   # a linha boa continua na conta
        self.assertIn("2 lançamentos com data inválida", resp.corpo)
        self.assertIn("Venda de sucata", resp.corpo)
        self.assertIn("Conserto de roçadeira", resp.corpo)
        self.assertIn("lixo", resp.corpo)

    def test_faturamento_por_mes_em_csv_tambem_abre(self):
        resp = self._pedido("GET", "/relatorios/faturamento?formato=csv")
        self.assertEqual(resp.status, 200)
        self.assertIn("Agosto/2026", resp.corpo)
        self.assertNotIn("lixo", resp.corpo)

    def test_faturamento_por_equipamento_abre(self):
        self.assertEqual(self._pedido("GET", "/relatorios/faturamento-equipamentos").status, 200)

    def test_inadimplencia_abre_ignora_a_conta_ruim_e_avisa(self):
        resp = self._pedido("GET", "/relatorios/inadimplencia")
        self.assertEqual(resp.status, 200)
        self.assertIn("Conta velha", resp.corpo)
        self.assertIn("1 lançamento com data inválida", resp.corpo)
        self.assertIn("Cliente Devedor", resp.corpo)
        self.assertIn("2020-99-99", resp.corpo)
        self.assertEqual(self._pedido("GET", "/relatorios/inadimplencia?formato=csv").status, 200)

    def test_a_tela_do_financeiro_e_a_do_caixa_abrem(self):
        for aba in ("receber", "pagar", "movimentacoes"):
            self.assertEqual(self._pedido("GET", f"/financeiro?tab={aba}").status, 200, aba)

    def test_sem_dado_ruim_nao_aparece_aviso(self):
        resp = self._pedido("GET", "/relatorios/faturamento?inicio=2026-08-01&fim=2026-08-31")
        self.assertEqual(resp.status, 200)
        self.assertNotIn("data inválida", resp.corpo)


# ===================================================================================== as contas, sem o sistema
class TestFaturamentoPorMesTolerante(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.bet = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira', 'Construção', 'locacao')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-08-01', '2026-08-01 08:00', '2026-12-01 10:00', 1000, 1000)""",
            (cli,)).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, 'Roçadeira', 1, 100)",
            (self.loc, self.bet)).lastrowid

    def _devolucao(self, numero, data, valor):
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, 'devolucao_parcial', ?, ?)",
            (self.loc, numero, data)).lastrowid
        self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, 1, ?)",
                          (rel, self.item, valor))

    def _caixa(self, data, valor, descricao, tipo="entrada"):
        self.conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES (?, ?, ?, 'Outros', ?)", (tipo, valor, data, descricao))

    def test_data_ruim_no_caixa_nao_derruba_e_e_listada(self):
        self._caixa("2026-08-20", 25.5, "Lançamento bom")
        self._caixa("lixo", 500, "Venda de sucata")
        avisos = []
        meses = faturamento_por_mes(self.conn, avisos=avisos)
        self.assertEqual([(x["mes"], x["recebido"]) for x in meses], [("2026-08", 25.5)])   # os R$ 500 não entram
        self.assertEqual(len(avisos), 1)
        self.assertIn("Venda de sucata", avisos[0])
        self.assertIn("R$ 500,00", avisos[0])
        self.assertIn("lixo", avisos[0])

    def test_data_ruim_numa_devolucao_nao_derruba_e_e_listada(self):
        self._devolucao("R-1", "2026-08-10 10:00", 120.0)
        self._devolucao("R-2", "2026-13-40 10:00", 80.0)
        avisos = []
        meses = faturamento_por_mes(self.conn, avisos=avisos)
        self.assertEqual([(x["mes"], x["devolucoes"], x["faturado"]) for x in meses], [("2026-08", 1, 120.0)])
        self.assertEqual(len(avisos), 1)
        self.assertIn("R-2", avisos[0])
        self.assertIn("R$ 80,00", avisos[0])

    def test_saida_com_data_ruim_nao_e_entrada_e_nao_gera_aviso(self):
        self._caixa("lixo", 500, "Despesa estranha", tipo="saida")
        avisos = []
        self.assertEqual(faturamento_por_mes(self.conn, avisos=avisos), [])
        self.assertEqual(avisos, [])

    def test_sem_pedir_os_avisos_tambem_nao_derruba(self):
        self._caixa("lixo", 500, "Venda de sucata")
        self._caixa("2026-02-30", 10, "Outro")
        self.assertEqual(faturamento_por_mes(self.conn), [])

    def test_data_boa_continua_igual_e_sem_aviso(self):
        self._devolucao("R-1", "2026-08-10 10:00", 120.0)
        self._caixa("2026-09-05", 40, "Entrada")
        avisos = []
        meses = {x["mes"]: x for x in faturamento_por_mes(self.conn, avisos=avisos)}
        self.assertEqual((meses["2026-08"]["faturado"], meses["2026-09"]["recebido"]), (120.0, 40.0))
        self.assertEqual(avisos, [])

    def test_rotulo_do_mes_nunca_da_erro(self):
        self.assertEqual(rotulo_do_mes("2026-09"), "Setembro/2026")
        for texto in ("lixo", "2026-13", "", None):
            self.assertIsInstance(rotulo_do_mes(texto), str)


class TestInadimplenciaTolerante(unittest.TestCase):
    def test_conta_com_vencimento_que_nao_existe_fica_de_fora_e_e_listada(self):
        conn = _conn()
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Boa', 100, '2026-08-01', 'aberto')", (cli,))
        conn.execute("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Ruim', 300, '2020-99-99', 'aberto')", (cli,))
        avisos = []
        linhas = linhas_inadimplencia(conn, "2026-09-30", avisos)
        self.assertEqual([(l["descricao"], l["dias_atraso"]) for l in linhas], [("Boa", 60)])
        self.assertEqual(len(avisos), 1)
        self.assertIn("Maria Construções", avisos[0])
        self.assertIn("2020-99-99", avisos[0])
        self.assertIn("R$ 300,00", avisos[0])
        self.assertEqual(len(linhas_inadimplencia(conn, "2026-09-30")), 1)   # sem pedir a lista de avisos também não derruba


class TestVencimentoDoCustoDaOS(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        equip = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Roçadeira', 'locacao')").lastrowid
        self.forn = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Oficina Silva LTDA')").lastrowid
        erro, self.os_id = m.criar_os(self.conn, equip, "corretiva", problema="Motor fraco", hoje="2026-09-20")
        self.assertIsNone(erro)

    def _contas(self):
        return self.conn.execute("SELECT COUNT(*) FROM contas_pagar").fetchone()[0]

    def _custos(self):
        return self.conn.execute("SELECT COUNT(*) FROM manutencao_custos").fetchone()[0]

    def _lancar(self, vencimento, valor=150.0, gerar_conta=True):
        return m.adicionar_custo(self.conn, self.os_id, "pecas", valor, "Correia", gerar_conta=gerar_conta,
                                 fornecedor_id=self.forn, vencimento=vencimento)

    def test_vencimento_que_nao_existe_e_recusado_e_nada_e_gravado(self):
        for texto in DATAS_QUE_NAO_EXISTEM + DATAS_FORA_DO_ESPERADO:
            with self.subTest(vencimento=texto):
                self.assertIn("não é uma data válida" if texto in DATAS_QUE_NAO_EXISTEM else "o ano precisa estar entre 2000 e 2100",
                              self._lancar(texto) or "")
        self.assertEqual((self._contas(), self._custos()), (0, 0))

    def test_sem_vencimento_continua_pedindo(self):
        self.assertEqual(self._lancar(""), "Informe o vencimento da conta a pagar.")
        self.assertEqual(self._lancar(None), "Informe o vencimento da conta a pagar.")
        self.assertEqual((self._contas(), self._custos()), (0, 0))

    def test_vencimento_valido_gera_a_conta(self):
        self.assertIsNone(self._lancar("2026-12-31"))
        self.assertEqual(self.conn.execute("SELECT vencimento, valor FROM contas_pagar").fetchone()[:], ("2026-12-31", 150.0))

    def test_custo_sem_conta_nao_exige_vencimento(self):
        self.assertIsNone(self._lancar("lixo", gerar_conta=False))
        self.assertEqual((self._contas(), self._custos()), (0, 1))

    def test_valor_do_custo_acima_do_teto_e_recusado_mas_zero_continua_valendo(self):
        for gerar in (True, False):
            self.assertIn("passa do limite", self._lancar("2026-12-31", valor=1e15, gerar_conta=gerar) or "")
        self.assertEqual((self._contas(), self._custos()), (0, 0))
        self.assertIsNone(self._lancar("", valor=0, gerar_conta=False))   # custo sem valor (ex.: peça em garantia) continua valendo
        self.assertEqual(self._custos(), 1)


if __name__ == "__main__":
    unittest.main()
