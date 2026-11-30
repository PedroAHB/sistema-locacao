"""Testes: a forma de pagamento só pode ser Boleto, Dinheiro, PIX ou TED (ou ficar em branco).

Antes, o campo era texto livre e o navegador ainda sugeria o que já tinha sido digitado ("Cartão de crédito", "Cartão de
débito", "Transferência"...), então a mesma forma aparecia escrita de vários jeitos. Agora todas as telas que pedem a forma
de pagamento (conta a receber nova, registrar pagamento de conta a receber e a pagar, corrigir conta e corrigir pagamento
no Caixa) oferecem só uma lista com as quatro formas, e as rotas recusam qualquer outra, sem gravar nada.

- app/validacao.py: validar_forma_pagamento (maiúscula ou minúscula valem; vazio vale; "pix" é gravado como "PIX");
- uma forma antiga que já estava gravada (como "Cartão de crédito") continua podendo ficar como está ao corrigir o valor
  ou a data, aparecendo na lista como "forma antiga", mas não pode ser escolhida de novo.

Parte roda sem servidor e parte sobe o sistema inteiro (uvicorn, porta livre, banco temporário). Nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_formas_de_pagamento
"""
import hashlib
import http.client
import os
import re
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
from app.main import app
from app.validacao import FORMAS_DE_PAGAMENTO, validar_forma_pagamento

FORMAS_RECUSADAS = ["Cartão de crédito", "Cartão de débito", "Cartão", "Transferência", "Cheque", "DOC", "PIX e dinheiro",
                    "pixx", "Dinheiro.", "123", "<b>PIX</b>", "boleto bancário"]


# ===================================================================================== a regra, sozinha
class TestValidarFormaDePagamento(unittest.TestCase):
    def test_as_quatro_formas_na_ordem_da_lista(self):
        self.assertEqual(FORMAS_DE_PAGAMENTO, ("Boleto", "Dinheiro", "PIX", "TED"))

    def test_cada_forma_vale(self):
        for forma in FORMAS_DE_PAGAMENTO:
            self.assertEqual(validar_forma_pagamento(forma), (None, forma))

    def test_maiuscula_minuscula_e_espacos_sao_acertados(self):
        for texto, esperado in (("pix", "PIX"), ("Pix", "PIX"), ("ted", "TED"), (" boleto ", "Boleto"), ("DINHEIRO", "Dinheiro"),
                                ("dinHeiro", "Dinheiro")):
            self.assertEqual(validar_forma_pagamento(texto), (None, esperado), texto)

    def test_em_branco_vale_e_vira_none(self):
        for texto in (None, "", "   ", "\t", "\n"):
            self.assertEqual(validar_forma_pagamento(texto), (None, None), repr(texto))

    def test_qualquer_outra_e_recusada_com_a_lista_na_mensagem(self):
        for texto in FORMAS_RECUSADAS:
            erro, forma = validar_forma_pagamento(texto)
            self.assertIsNone(forma, texto)
            self.assertEqual(erro, "Escolha a forma de pagamento entre as da lista: boleto, dinheiro, PIX ou TED.", texto)

    def test_forma_antiga_ja_gravada_pode_ficar_como_esta(self):
        self.assertEqual(validar_forma_pagamento("Cartão de crédito", "Cartão de crédito"), (None, "Cartão de crédito"))
        self.assertEqual(validar_forma_pagamento("  Cartão de crédito ", "Cartão de crédito"), (None, "Cartão de crédito"))

    def test_forma_antiga_nao_abre_a_porta_para_outras(self):
        erro, forma = validar_forma_pagamento("Cartão de débito", "Cartão de crédito")
        self.assertIsNotNone(erro)
        self.assertIsNone(forma)
        # e sem nada gravado antes, a antiga também é recusada
        self.assertIsNotNone(validar_forma_pagamento("Cartão de crédito", None)[0])
        self.assertIsNotNone(validar_forma_pagamento("Cartão de crédito", "")[0])

    def test_com_forma_antiga_gravada_trocar_por_uma_da_lista_vale(self):
        self.assertEqual(validar_forma_pagamento("pix", "Cartão de crédito"), (None, "PIX"))
        self.assertEqual(validar_forma_pagamento("", "Cartão de crédito"), (None, None))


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
        # senhas só de teste durante toda a classe (o servidor também liga o banco ao subir): nada é gerado nem escrito na tela
        cls._senhas = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        cls._senhas.start()
        database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-formas-de-pagamento"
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
        cls._senhas.stop()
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

    def _cliente(self):
        n = self._um("SELECT COUNT(*) FROM clientes") + 1
        return self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {n}")[0][0]

    def _conta_receber(self, forma=None, valor=100):
        return self._sql(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, forma_pagamento, status) "
            "VALUES (?, 'Conta boa', ?, '2026-10-01', ?, 'aberto') RETURNING id", self._cliente(), valor, forma)[0][0]

    def _conta_pagar(self, valor=100):
        fornecedor = self._sql("INSERT INTO fornecedores (razao_social) VALUES (?) RETURNING id", f"Fornecedor {time.time_ns()}")[0][0]
        return self._sql(
            "INSERT INTO contas_pagar (fornecedor_id, descricao, valor, vencimento, status) VALUES (?, 'Conta a pagar', ?, '2026-10-01', 'aberto') RETURNING id",
            fornecedor, valor)[0][0]

    def _pagamento_no_caixa(self, conta, forma):
        return self._sql(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, relacionado_tipo, relacionado_id, conta_receber_id) "
            "SELECT 'entrada', 40, '2026-09-20 14:30', 'Locação', 'Recebimento', ?, 'Maria', 'cliente', cliente_id, id FROM contas_receber WHERE id=? RETURNING id",
            forma, conta)[0][0]

    def assertRecusou(self, resp, caminho):
        self.assertEqual(resp.status, 303)
        self.assertEqual(resp.caminho, caminho)
        self.assertEqual(resp.tipo, "danger", resp.msg)
        self.assertIn("Escolha a forma de pagamento entre as da lista: boleto, dinheiro, PIX ou TED.", resp.msg)

    def assertDeu(self, resp):
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)


def _opcoes(html):
    """As opções do campo forma_pagamento da página: lista de (valor, marcada). None se o campo não for uma lista."""
    achou = re.search(r'<select name="forma_pagamento"[^>]*>(.*?)</select>', html, re.S)
    if not achou:
        return None
    return [(valor, "selected" in resto) for valor, resto in re.findall(r'<option value="([^"]*)"([^>]*)>', achou.group(1))]


class TestContaAReceberNova(_BaseComServidor):
    def _nova(self, **extra):
        dados = {"cliente_id": self._cliente(), "descricao": "Aluguel", "valor": "250.00", "vencimento": "2026-12-31", "forma_pagamento": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/receber/novo", dados)

    def test_cada_forma_da_lista_grava(self):
        for forma in FORMAS_DE_PAGAMENTO:
            with self.subTest(forma=forma):
                self.assertDeu(self._nova(descricao=f"conta {forma}", forma_pagamento=forma))
                self.assertEqual(self._um("SELECT forma_pagamento FROM contas_receber WHERE descricao=?", f"conta {forma}"), forma)

    def test_minuscula_e_gravada_no_padrao_da_lista(self):
        self.assertDeu(self._nova(descricao="conta pix", forma_pagamento="pix"))
        self.assertEqual(self._um("SELECT forma_pagamento FROM contas_receber WHERE descricao='conta pix'"), "PIX")

    def test_sem_forma_grava_em_branco(self):
        for texto in ("", "   "):
            self.assertDeu(self._nova(descricao=f"sem forma {len(texto)}", forma_pagamento=texto))
            self.assertIsNone(self._um("SELECT forma_pagamento FROM contas_receber WHERE descricao=?", f"sem forma {len(texto)}"))

    def test_outras_formas_sao_recusadas_e_nada_e_gravado(self):
        antes = self._um("SELECT COUNT(*) FROM contas_receber")
        for forma in FORMAS_RECUSADAS:
            with self.subTest(forma=forma):
                self.assertRecusou(self._nova(forma_pagamento=forma), "/financeiro")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), antes)

    def test_conta_de_contrato_tambem_recusa_antes_de_tudo(self):
        self.assertRecusou(self._nova(locacao_id="1", forma_pagamento="Cartão de crédito"), "/financeiro")

    def test_a_tela_da_conta_nova_oferece_so_as_quatro(self):
        resp = self._pedido("GET", "/financeiro?tab=receber")
        self.assertEqual(resp.status, 200)
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", False)])
        self.assertNotIn("sugestoes-forma-pagamento", resp.corpo)


class TestPagamentoDeConta(_BaseComServidor):
    def _pagar_receber(self, conta, **extra):
        dados = {"valor": "40", "forma_pagamento": "PIX", "responsavel": "Maria", "data_hora": "2026-09-20T14:30"}
        dados.update(extra)
        return self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", dados)

    def _pagar_pagar(self, conta, **extra):
        dados = {"valor": "40", "forma_pagamento": "PIX", "responsavel": "Maria", "data_hora": "2026-09-20T14:30"}
        dados.update(extra)
        return self._pedido("POST", f"/financeiro/pagar/{conta}/pagamento", dados)

    def test_receber_cada_forma_entra_no_caixa(self):
        for forma in FORMAS_DE_PAGAMENTO:
            with self.subTest(forma=forma):
                conta = self._conta_receber()
                self.assertDeu(self._pagar_receber(conta, forma_pagamento=forma.lower()))
                self.assertEqual(self._um("SELECT forma_pagamento FROM movimentacoes WHERE conta_receber_id=?", conta), forma)

    def test_receber_outra_forma_nao_registra_nada(self):
        for forma in FORMAS_RECUSADAS:
            with self.subTest(forma=forma):
                conta = self._conta_receber()
                self.assertRecusou(self._pagar_receber(conta, forma_pagamento=forma), f"/financeiro/receber/{conta}/pagamento")
                self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE conta_receber_id=?", conta), 0)
                self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_receber WHERE id=?", conta)[0], (0.0, "aberto"))

    def test_receber_sem_forma_continua_valendo(self):
        conta = self._conta_receber()
        self.assertDeu(self._pagar_receber(conta, forma_pagamento=""))
        self.assertIsNone(self._um("SELECT forma_pagamento FROM movimentacoes WHERE conta_receber_id=?", conta))

    def test_pagar_cada_forma_entra_no_caixa(self):
        for forma in FORMAS_DE_PAGAMENTO:
            with self.subTest(forma=forma):
                conta = self._conta_pagar()
                self.assertDeu(self._pagar_pagar(conta, forma_pagamento=forma.upper()))
                self.assertEqual(self._um("SELECT forma_pagamento FROM movimentacoes WHERE conta_pagar_id=?", conta), forma)

    def test_pagar_outra_forma_nao_registra_nada(self):
        for forma in FORMAS_RECUSADAS:
            with self.subTest(forma=forma):
                conta = self._conta_pagar()
                self.assertRecusou(self._pagar_pagar(conta, forma_pagamento=forma), f"/financeiro/pagar/{conta}/pagamento")
                self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE conta_pagar_id=?", conta), 0)
                self.assertEqual(self._sql("SELECT valor_pago, status FROM contas_pagar WHERE id=?", conta)[0], (0.0, "aberto"))

    def test_a_tela_de_pagamento_oferece_so_as_quatro(self):
        for caminho in (f"/financeiro/receber/{self._conta_receber()}/pagamento", f"/financeiro/pagar/{self._conta_pagar()}/pagamento"):
            with self.subTest(caminho=caminho):
                resp = self._pedido("GET", caminho)
                self.assertEqual(resp.status, 200)
                self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", False)])
                for sobra in ("Cartão", "Transferência", "datalist", 'type="text" name="forma_pagamento"'):
                    self.assertNotIn(sobra, resp.corpo)

    def test_a_tela_de_pagamento_marca_a_forma_ja_combinada_na_conta(self):
        conta = self._conta_receber(forma="TED")
        resp = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento")
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", True)])

    def test_a_tela_de_pagamento_nao_oferece_forma_antiga(self):
        conta = self._conta_receber(forma="Cartão de crédito")
        resp = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento")
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", False)])
        self.assertNotIn("Cartão", resp.corpo)


class TestCorrigirConta(_BaseComServidor):
    def _editar(self, conta, **extra):
        dados = {"descricao": "Conta boa", "valor": "100.00", "vencimento": "2026-10-01", "forma_pagamento": ""}
        dados.update(extra)
        return self._pedido("POST", f"/financeiro/receber/{conta}/editar", dados)

    def test_corrigir_para_cada_forma_da_lista(self):
        for forma in FORMAS_DE_PAGAMENTO:
            with self.subTest(forma=forma):
                conta = self._conta_receber()
                self.assertDeu(self._editar(conta, forma_pagamento=forma))
                self.assertEqual(self._um("SELECT forma_pagamento FROM contas_receber WHERE id=?", conta), forma)

    def test_corrigir_com_outra_forma_nao_muda_a_conta(self):
        for forma in FORMAS_RECUSADAS:
            with self.subTest(forma=forma):
                conta = self._conta_receber(forma="Boleto")
                self.assertRecusou(self._editar(conta, valor="150.00", forma_pagamento=forma), f"/financeiro/receber/{conta}/editar")
                self.assertEqual(self._sql("SELECT valor, forma_pagamento FROM contas_receber WHERE id=?", conta)[0], (100.0, "Boleto"))

    def test_forma_antiga_continua_ao_corrigir_o_valor(self):
        conta = self._conta_receber(forma="Cartão de crédito")
        self.assertDeu(self._editar(conta, valor="120.00", forma_pagamento="Cartão de crédito"))
        self.assertEqual(self._sql("SELECT valor, forma_pagamento FROM contas_receber WHERE id=?", conta)[0], (120.0, "Cartão de crédito"))

    def test_forma_antiga_nao_deixa_trocar_por_outra_fora_da_lista(self):
        conta = self._conta_receber(forma="Cartão de crédito")
        self.assertRecusou(self._editar(conta, forma_pagamento="Cartão de débito"), f"/financeiro/receber/{conta}/editar")
        self.assertEqual(self._um("SELECT forma_pagamento FROM contas_receber WHERE id=?", conta), "Cartão de crédito")

    def test_forma_antiga_pode_ser_trocada_por_uma_da_lista_ou_limpa(self):
        conta = self._conta_receber(forma="Cartão de crédito")
        self.assertDeu(self._editar(conta, forma_pagamento="pix"))
        self.assertEqual(self._um("SELECT forma_pagamento FROM contas_receber WHERE id=?", conta), "PIX")
        conta2 = self._conta_receber(forma="Cartão de crédito")
        self.assertDeu(self._editar(conta2, forma_pagamento=""))
        self.assertIsNone(self._um("SELECT forma_pagamento FROM contas_receber WHERE id=?", conta2))

    def test_a_tela_de_corrigir_marca_a_forma_da_conta(self):
        conta = self._conta_receber(forma="PIX")
        resp = self._pedido("GET", f"/financeiro/receber/{conta}/editar")
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", True), ("TED", False)])

    def test_a_tela_de_corrigir_mostra_a_forma_antiga_como_opcao_marcada(self):
        conta = self._conta_receber(forma="Cartão de crédito")
        resp = self._pedido("GET", f"/financeiro/receber/{conta}/editar")
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", False),
                                                ("Cartão de crédito", True)])
        self.assertIn("Cartão de crédito (forma antiga)", resp.corpo)


class TestCorrigirPagamentoNoCaixa(_BaseComServidor):
    def _editar(self, mov, **extra):
        dados = {"valor": "40.00", "data": "2026-09-20T14:30", "forma_pagamento": "PIX", "responsavel": "Maria", "motivo": "corrigindo a forma"}
        dados.update(extra)
        return self._pedido("POST", f"/financeiro/movimentacao/{mov}/editar", dados)

    def _forma(self, mov):
        return self._um("SELECT forma_pagamento FROM movimentacoes WHERE id=?", mov)

    def test_corrigir_para_cada_forma_da_lista(self):
        mov = self._pagamento_no_caixa(self._conta_receber(), "Dinheiro")
        for forma in ("Boleto", "PIX", "TED", "Dinheiro"):
            with self.subTest(forma=forma):
                resp = self._editar(mov, forma_pagamento=forma)
                self.assertIn(resp.tipo, ("success", "warning"), resp.msg)      # warning = "nada foi alterado" (já estava assim)
                self.assertEqual(self._forma(mov), forma)

    def test_corrigir_com_outra_forma_e_recusado(self):
        mov = self._pagamento_no_caixa(self._conta_receber(), "Boleto")
        for forma in FORMAS_RECUSADAS:
            with self.subTest(forma=forma):
                self.assertRecusou(self._editar(mov, valor="55.00", forma_pagamento=forma), f"/financeiro/movimentacao/{mov}/editar")
                self.assertEqual(self._sql("SELECT valor, forma_pagamento FROM movimentacoes WHERE id=?", mov)[0], (40.0, "Boleto"))

    def test_forma_antiga_fica_ao_corrigir_a_data(self):
        mov = self._pagamento_no_caixa(self._conta_receber(), "Cartão de crédito")
        resp = self._editar(mov, data="2026-09-21T10:00", forma_pagamento="Cartão de crédito")
        self.assertDeu(resp)
        self.assertEqual(self._sql("SELECT data, forma_pagamento FROM movimentacoes WHERE id=?", mov)[0], ("2026-09-21 10:00", "Cartão de crédito"))

    def test_forma_antiga_nao_deixa_trocar_por_outra_fora_da_lista(self):
        mov = self._pagamento_no_caixa(self._conta_receber(), "Cartão de crédito")
        self.assertRecusou(self._editar(mov, forma_pagamento="Cartão de débito"), f"/financeiro/movimentacao/{mov}/editar")
        self.assertEqual(self._forma(mov), "Cartão de crédito")

    def test_a_tela_de_corrigir_o_pagamento(self):
        mov = self._pagamento_no_caixa(self._conta_receber(), "TED")
        resp = self._pedido("GET", f"/financeiro/movimentacao/{mov}/editar")
        self.assertEqual(resp.status, 200)
        self.assertEqual(_opcoes(resp.corpo), [("", False), ("Boleto", False), ("Dinheiro", False), ("PIX", False), ("TED", True)])
        antigo = self._pagamento_no_caixa(self._conta_receber(), "Cartão de crédito")
        resp = self._pedido("GET", f"/financeiro/movimentacao/{antigo}/editar")
        self.assertEqual(_opcoes(resp.corpo)[-1], ("Cartão de crédito", True))

    def test_lancamento_avulso_nao_tem_o_campo(self):
        mov = self._sql("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('entrada', 10, '2026-09-20', 'Venda') RETURNING id")[0][0]
        resp = self._pedido("GET", f"/financeiro/movimentacao/{mov}/editar")
        self.assertEqual(resp.status, 200)
        self.assertIsNone(_opcoes(resp.corpo))


if __name__ == "__main__":
    unittest.main()
