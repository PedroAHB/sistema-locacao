"""Testes: registro que não existe mais responde "não encontrado", nunca "sucesso".

Antes, editar, inativar, excluir telefone, editar unidade ou marcar item da Fila de revisão com um registro que já não
existe (outro computador o apagou, backup importado, endereço errado) respondia "Dados atualizados", "Cliente
reativado", "Telefone removido" e parecidos sem ter feito nada; e as telas Editar de cliente, equipamento e fornecedor
abriam como "Novo ...", e quem salvava criava um cadastro sem querer. Agora o sistema confere antes de gravar, avisa em
vermelho e volta para a lista. O "marcar em lote" da Fila de revisão passa a contar o que de fato mudou.

Sobe o sistema inteiro (uvicorn, numa porta livre, com um banco temporário) e chama cada rota de verdade; também
confere que, com o registro existindo, tudo continua como antes. Nunca toca o banco real.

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
from app.main import app
from tests.ajuda_confirmacao import com_confirmacao

INEXISTENTE = 99999999


class _Resposta:
    def __init__(self, status, local):
        self.status = status
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[0]
        self.tipo = consulta.get("tipo", [""])[0]


class _BaseComServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-registro-inexistente"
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
            corpo = urlencode(com_confirmacao(caminho, dados) or {}, doseq=True) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            r.read()
            return _Resposta(r.status, r.getheader("Location") or "")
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

    def assertNaoEncontrado(self, resp, caminho, texto):
        self.assertEqual(resp.status, 303)
        self.assertEqual(resp.caminho, caminho)
        self.assertEqual(resp.tipo, "danger", resp.msg)
        self.assertIn(texto, resp.msg)


DADOS_CLIENTE = {"nome": "Nome Novo", "tipo_pessoa": "PF", "cpf_cnpj": "", "endereco": "", "cidade": "", "uf": "", "cep": "",
                 "inscricao_identidade": "", "observacoes": ""}


class TestClienteInexistente(_BaseComServidor):
    def setUp(self):
        n = self._um("SELECT COUNT(*) FROM clientes") + 1
        self.cid = self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {n}")[0][0]
        self.tid = self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 99999-0000') RETURNING id", self.cid)[0][0]
        self.antes = self._um("SELECT COUNT(*) FROM clientes")

    def _nada_foi_criado(self):
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes"), self.antes)

    # ---- id que não existe
    def test_tela_editar_de_cliente_inexistente_nao_abre_como_novo(self):
        resp = self._pedido("GET", f"/clientes/{INEXISTENTE}/editar")
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")

    def test_salvar_edicao_de_cliente_inexistente(self):
        resp = self._pedido("POST", f"/clientes/{INEXISTENTE}/editar", DADOS_CLIENTE)
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")
        self._nada_foi_criado()

    def test_inativar_cliente_inexistente(self):
        resp = self._pedido("POST", f"/clientes/{INEXISTENTE}/inativar")
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")
        self._nada_foi_criado()

    def test_adicionar_telefone_a_cliente_inexistente(self):
        resp = self._pedido("POST", f"/clientes/{INEXISTENTE}/telefone", {"telefone": "(19) 98888-7777", "pessoa": ""})
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE cliente_id=?", INEXISTENTE), 0)

    def test_editar_telefone_de_cliente_inexistente(self):
        resp = self._pedido("POST", f"/clientes/{INEXISTENTE}/telefone/{self.tid}/editar", {"telefone": "(19) 97777-6666", "pessoa": ""})
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT telefone FROM cliente_telefones WHERE id=?", self.tid), "(19) 99999-0000")

    def test_editar_telefone_que_ja_foi_apagado(self):
        resp = self._pedido("POST", f"/clientes/{self.cid}/telefone/{INEXISTENTE}/editar", {"telefone": "(19) 97777-6666", "pessoa": ""})
        self.assertNaoEncontrado(resp, f"/clientes/{self.cid}", "Telefone não encontrado. Volte à lista e abra de novo.")

    def test_excluir_telefone_que_ja_foi_apagado(self):
        resp = self._pedido("POST", f"/clientes/{self.cid}/telefone/{INEXISTENTE}/excluir")
        self.assertNaoEncontrado(resp, f"/clientes/{self.cid}", "Telefone não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", self.tid), 1)  # o outro telefone ficou

    def test_excluir_telefone_de_cliente_inexistente(self):
        resp = self._pedido("POST", f"/clientes/{INEXISTENTE}/telefone/{self.tid}/excluir")
        self.assertNaoEncontrado(resp, "/clientes", "Cliente não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", self.tid), 1)

    def test_telefone_de_outro_cliente_nao_e_enxergado_como_deste(self):
        outro = self._sql("INSERT INTO clientes (nome, origem) VALUES ('Outro', 'sistema') RETURNING id")[0][0]
        resp = self._pedido("POST", f"/clientes/{outro}/telefone/{self.tid}/excluir")
        self.assertNaoEncontrado(resp, f"/clientes/{outro}", "Telefone não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", self.tid), 1)

    # ---- com o registro existindo, tudo como antes
    def test_cliente_existente_tela_editar_abre(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        conn.request("GET", f"/clientes/{self.cid}/editar", headers={"Cookie": f"locacao_sessao={self.token}"})
        r = conn.getresponse()
        corpo = r.read().decode("utf-8")
        conn.close()
        self.assertEqual(r.status, 200)
        self.assertIn("Editar cliente", corpo)
        self.assertNotIn("Novo cliente", corpo)

    def test_cliente_existente_salva_edicao(self):
        resp = self._pedido("POST", f"/clientes/{self.cid}/editar", DADOS_CLIENTE)
        self.assertEqual((resp.status, resp.caminho, resp.msg), (303, f"/clientes/{self.cid}", "Dados atualizados."))
        self.assertEqual(self._um("SELECT nome FROM clientes WHERE id=?", self.cid), "Nome Novo")

    def test_cliente_existente_inativa_e_reativa(self):
        r1 = self._pedido("POST", f"/clientes/{self.cid}/inativar")
        self.assertEqual((r1.msg, self._um("SELECT ativo FROM clientes WHERE id=?", self.cid)), ("Cliente inativado.", 0))
        r2 = self._pedido("POST", f"/clientes/{self.cid}/inativar")
        self.assertEqual((r2.msg, self._um("SELECT ativo FROM clientes WHERE id=?", self.cid)), ("Cliente reativado.", 1))

    def test_telefones_existentes_adicionam_editam_e_removem(self):
        r = self._pedido("POST", f"/clientes/{self.cid}/telefone", {"telefone": "(19) 98888-7777", "pessoa": ""})
        self.assertEqual((r.tipo, r.msg), ("success", "Telefone adicionado."))
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE cliente_id=?", self.cid), 2)
        r = self._pedido("POST", f"/clientes/{self.cid}/telefone/{self.tid}/editar", {"telefone": "(19) 97777-6666", "pessoa": ""})
        self.assertEqual((r.tipo, r.msg), ("success", "Telefone atualizado."))
        self.assertIn("97777", self._um("SELECT telefone FROM cliente_telefones WHERE id=?", self.tid))
        r = self._pedido("POST", f"/clientes/{self.cid}/telefone/{self.tid}/excluir")
        self.assertEqual((r.tipo, r.msg), ("success", "Telefone excluído."))
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", self.tid), 0)


DADOS_FORNECEDOR = {"razao_social": "Razão Nova", "nome_fantasia": "", "cnpj_cpf": "", "telefone": "", "email": "", "endereco": "",
                    "categoria": "", "observacoes": ""}


class TestFornecedorInexistente(_BaseComServidor):
    def setUp(self):
        self.fid = self._sql("INSERT INTO fornecedores (razao_social) VALUES ('Forn Teste') RETURNING id")[0][0]
        self.antes = self._um("SELECT COUNT(*) FROM fornecedores")
        self.ativos_antes = self._um("SELECT COUNT(*) FROM fornecedores WHERE ativo=1")

    def test_tela_editar_de_fornecedor_inexistente_nao_abre_como_novo(self):
        resp = self._pedido("GET", f"/fornecedores/{INEXISTENTE}/editar")
        self.assertNaoEncontrado(resp, "/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.")

    def test_salvar_edicao_de_fornecedor_inexistente(self):
        resp = self._pedido("POST", f"/fornecedores/{INEXISTENTE}/editar", DADOS_FORNECEDOR)
        self.assertNaoEncontrado(resp, "/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM fornecedores"), self.antes)

    def test_remover_fornecedor_inexistente(self):
        resp = self._pedido("POST", f"/fornecedores/{INEXISTENTE}/inativar")
        self.assertNaoEncontrado(resp, "/fornecedores", "Fornecedor não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(self._um("SELECT COUNT(*) FROM fornecedores WHERE ativo=1"), self.ativos_antes)  # ninguém foi removido

    def test_fornecedor_existente_abre_salva_e_remove(self):
        resp = self._pedido("POST", f"/fornecedores/{self.fid}/editar", DADOS_FORNECEDOR)
        self.assertEqual((resp.tipo, resp.msg), ("success", "Fornecedor atualizado."))
        self.assertEqual(self._um("SELECT razao_social FROM fornecedores WHERE id=?", self.fid), "Razão Nova")
        resp = self._pedido("POST", f"/fornecedores/{self.fid}/inativar")
        self.assertEqual((resp.tipo, resp.msg), ("success", "Fornecedor inativado."))
        self.assertEqual(self._um("SELECT ativo FROM fornecedores WHERE id=?", self.fid), 0)

    def test_fornecedor_existente_tela_editar_abre(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        conn.request("GET", f"/fornecedores/{self.fid}/editar", headers={"Cookie": f"locacao_sessao={self.token}"})
        r = conn.getresponse()
        corpo = r.read().decode("utf-8")
        conn.close()
        self.assertEqual(r.status, 200)
        self.assertNotIn("Novo fornecedor", corpo)


class TestEquipamentoEUnidadeInexistentes(_BaseComServidor):
    def setUp(self):
        n = self._um("SELECT COUNT(*) FROM equipamentos") + 1
        self.eid = self._sql("INSERT INTO equipamentos (nome, tipo_negocio) VALUES (?, 'locacao') RETURNING id", f"Equip {n}")[0][0]
        self.uid = self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?) RETURNING id", self.eid, f"U{n}")[0][0]
        self.antes = self._um("SELECT COUNT(*) FROM equipamentos")

    def test_tela_editar_de_equipamento_inexistente_nao_abre_como_novo(self):
        resp = self._pedido("GET", f"/equipamentos/{INEXISTENTE}/editar")
        self.assertNaoEncontrado(resp, "/equipamentos", "Equipamento não encontrado. Volte à lista e abra de novo.")

    def test_editar_unidade_que_nao_existe(self):
        resp = self._pedido("POST", f"/equipamentos/{self.eid}/unidades/{INEXISTENTE}/editar",
                            {"patrimonio": "X1", "observacoes": "", "horimetro_ativo": ""})
        self.assertNaoEncontrado(resp, f"/equipamentos/{self.eid}/editar", "Unidade não encontrada. Volte à lista e abra de novo.")

    def test_editar_unidade_de_equipamento_inexistente(self):
        resp = self._pedido("POST", f"/equipamentos/{INEXISTENTE}/unidades/{self.uid}/editar",
                            {"patrimonio": "X1", "observacoes": "", "horimetro_ativo": ""})
        self.assertNaoEncontrado(resp, f"/equipamentos/{INEXISTENTE}/editar", "Unidade não encontrada. Volte à lista e abra de novo.")
        self.assertNotEqual(self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", self.uid), "X1")

    def test_unidade_inexistente_nao_e_confundida_com_numero_repetido(self):
        # mesmo com o número de outra unidade, o aviso certo é o de "não encontrada"
        numero = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", self.uid)
        resp = self._pedido("POST", f"/equipamentos/{self.eid}/unidades/{INEXISTENTE}/editar",
                            {"patrimonio": numero, "observacoes": "", "horimetro_ativo": ""})
        self.assertIn("Unidade não encontrada. Volte à lista e abra de novo.", resp.msg)

    def test_equipamento_e_unidade_existentes_continuam_normais(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        conn.request("GET", f"/equipamentos/{self.eid}/editar", headers={"Cookie": f"locacao_sessao={self.token}"})
        r = conn.getresponse()
        corpo = r.read().decode("utf-8")
        conn.close()
        self.assertEqual(r.status, 200)
        self.assertNotIn("Novo equipamento", corpo)
        resp = self._pedido("POST", f"/equipamentos/{self.eid}/unidades/{self.uid}/editar",
                            {"patrimonio": "NOVO-1", "observacoes": "obs", "horimetro_ativo": ""})
        self.assertEqual((resp.tipo, resp.msg), ("success", "Unidade atualizada."))
        self.assertEqual(self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", self.uid), "NOVO-1")
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos"), self.antes)


class TestFilaDeRevisaoInexistente(_BaseComServidor):
    def setUp(self):
        self._sql("DELETE FROM revisao_pendente")
        self.ids = [self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo) VALUES ('cliente', ?, 'teste') RETURNING id", i)[0][0]
                    for i in (1, 2, 3)]

    def _resolvido(self, pid):
        return self._um("SELECT resolvido FROM revisao_pendente WHERE id=?", pid)

    def test_marcar_item_que_nao_existe(self):
        resp = self._pedido("POST", f"/pendencias/{INEXISTENTE}/resolver")
        self.assertNaoEncontrado(resp, "/pendencias", "Item não encontrado")
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1"), 0)

    def test_marcar_item_existente(self):
        resp = self._pedido("POST", f"/pendencias/{self.ids[0]}/resolver")
        self.assertEqual((resp.tipo, resp.msg), ("success", "Item marcado como resolvido."))
        self.assertEqual(self._resolvido(self.ids[0]), 1)
        self.assertEqual(self._resolvido(self.ids[1]), 0)

    def test_lote_todos_existentes_conta_todos(self):
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": self.ids[:2]})
        self.assertEqual((resp.tipo, resp.msg), ("success", "2 itens marcados como resolvidos."))
        self.assertEqual([self._resolvido(i) for i in self.ids], [1, 1, 0])

    def test_lote_com_um_inexistente_conta_so_o_que_mudou_e_avisa(self):
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": [self.ids[0], INEXISTENTE]})
        self.assertEqual(resp.tipo, "warning")
        self.assertIn("1 item marcado como resolvido.", resp.msg)
        self.assertIn("1 dos escolhidos já estava resolvido ou não existe mais", resp.msg)
        self.assertEqual(self._resolvido(self.ids[0]), 1)

    def test_lote_so_com_inexistentes_nao_diz_sucesso(self):
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": [INEXISTENTE, INEXISTENTE - 1]})
        self.assertNaoEncontrado(resp, "/pendencias", "Nenhum item foi marcado")
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1"), 0)

    def test_lote_com_item_que_ja_estava_resolvido_nao_conta(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", self.ids[0])
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": [self.ids[0], self.ids[1]]})
        self.assertEqual(resp.tipo, "warning")
        self.assertIn("1 item marcado como resolvido.", resp.msg)
        self.assertIn("1 dos escolhidos já estava resolvido", resp.msg)

    def test_lote_com_varios_que_nao_contam_usa_o_plural(self):
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": [self.ids[0], INEXISTENTE, INEXISTENTE - 1]})
        self.assertIn("2 dos escolhidos já estavam resolvidos ou não existem mais", resp.msg)

    def test_lote_com_id_repetido_conta_uma_vez(self):
        resp = self._pedido("POST", "/pendencias/resolver-lote", {"ids": [self.ids[0], self.ids[0]]})
        self.assertEqual((resp.tipo, resp.msg), ("success", "1 item marcado como resolvido."))


if __name__ == "__main__":
    unittest.main()
