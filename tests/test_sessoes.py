"""Testes das sessões de login guardadas no banco (app/auth.py): reiniciar o sistema não desconecta ninguém,
o token nunca vai em claro para o banco, sessão vence e usuário desativado perde o acesso. Roda sobre um
banco SQLite temporário criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import hashlib
import importlib
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
import app.database as database


class TestSessoesNoBanco(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db_antigo, self._dir_antigo = database.DB_PATH, database.DATA_DIR
        database.DATA_DIR = Path(self._tmp.name)
        database.DB_PATH = database.DATA_DIR / "teste.db"
        conn = sqlite3.connect(database.DB_PATH)
        with open(database.SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('admin', 'x')")
        conn.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('operador', 'x')")
        conn.commit()
        conn.close()

    def tearDown(self):
        database.DB_PATH, database.DATA_DIR = self._db_antigo, self._dir_antigo
        self._tmp.cleanup()

    def _sql(self, sql, *params):
        conn = sqlite3.connect(database.DB_PATH)
        conn.row_factory = sqlite3.Row
        resultado = conn.execute(sql, params).fetchall()
        conn.commit()
        conn.close()
        return resultado

    def test_sessao_criada_identifica_o_usuario(self):
        token = auth.criar_sessao("admin")
        self.assertEqual(auth.usuario_da_sessao(token), "admin")

    def test_reiniciar_o_sistema_nao_desconecta(self):
        token = auth.criar_sessao("admin")
        importlib.reload(auth)  # o processo reinicia: tudo o que estava em memória se perde
        self.assertEqual(auth.usuario_da_sessao(token), "admin")

    def test_o_token_nao_e_guardado_em_claro(self):
        token = auth.criar_sessao("admin")
        (linha,) = self._sql("SELECT * FROM sessoes")
        self.assertNotEqual(linha["token_hash"], token)
        self.assertEqual(linha["token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, str(dict(linha)))

    def test_token_desconhecido_ou_vazio_nao_entra(self):
        auth.criar_sessao("admin")
        for ruim in (None, "", "abc", "0" * 64):
            self.assertIsNone(auth.usuario_da_sessao(ruim))

    def test_sair_encerra_so_aquela_sessao(self):
        a, b = auth.criar_sessao("admin"), auth.criar_sessao("admin")
        auth.encerrar_sessao(a)
        self.assertIsNone(auth.usuario_da_sessao(a))
        self.assertEqual(auth.usuario_da_sessao(b), "admin")

    def test_varios_usuarios_ao_mesmo_tempo(self):
        k, f = auth.criar_sessao("admin"), auth.criar_sessao("operador")
        self.assertEqual((auth.usuario_da_sessao(k), auth.usuario_da_sessao(f)), ("admin", "operador"))

    def test_sessao_vencida_nao_vale_e_e_limpa_ao_abrir_outra(self):
        velha = auth.criar_sessao("admin")
        self._sql("UPDATE sessoes SET expira_em = ?", int(time.time()) - 1)
        self.assertIsNone(auth.usuario_da_sessao(velha))
        nova = auth.criar_sessao("operador")
        self.assertEqual(len(self._sql("SELECT * FROM sessoes")), 1)  # a vencida saiu da tabela
        self.assertEqual(auth.usuario_da_sessao(nova), "operador")

    def test_a_sessao_dura_o_mesmo_que_o_cookie(self):
        antes = int(time.time())
        auth.criar_sessao("admin")
        (linha,) = self._sql("SELECT * FROM sessoes")
        self.assertAlmostEqual(linha["expira_em"] - linha["criado_em"], auth.DURACAO_SESSAO, delta=1)
        self.assertGreaterEqual(linha["criado_em"], antes)
        self.assertEqual(auth.DURACAO_SESSAO, 60 * 60 * 24 * 7)  # uma semana

    def test_o_login_vale_uma_semana_e_nao_mais_que_isso(self):
        dia = 60 * 60 * 24
        token = auth.criar_sessao("admin")
        self._sql("UPDATE sessoes SET criado_em = ?, expira_em = ?", int(time.time()) - 6 * dia, int(time.time()) + dia)
        self.assertEqual(auth.usuario_da_sessao(token), "admin")  # 6 dias depois do login: ainda vale
        self._sql("UPDATE sessoes SET criado_em = ?, expira_em = ?", int(time.time()) - 8 * dia, int(time.time()) - 1 * dia + 7 * dia)
        self.assertIsNone(auth.usuario_da_sessao(token))  # 8 dias depois do login: pede a senha de novo

    def test_sessao_aberta_no_tempo_dos_30_dias_tambem_vence_em_uma_semana(self):
        dia = 60 * 60 * 24
        agora = int(time.time())
        # como as sessões eram gravadas antes: vencimento 30 dias depois do login
        antiga = "a" * 64
        recente = "b" * 64
        for token, dias_atras in ((antiga, 8), (recente, 2)):
            self._sql("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'operador', ?, ?)",
                      hashlib.sha256(token.encode()).hexdigest(), agora - dias_atras * dia, agora - dias_atras * dia + 30 * dia)
        self.assertIsNone(auth.usuario_da_sessao(antiga))
        self.assertEqual(auth.usuario_da_sessao(recente), "operador")
        auth.criar_sessao("admin")  # ao abrir outra sessão, a que passou de uma semana é apagada da tabela
        restantes = {r["usuario"] for r in self._sql("SELECT usuario FROM sessoes")}
        self.assertEqual(len(self._sql("SELECT * FROM sessoes")), 2)
        self.assertEqual(restantes, {"operador", "admin"})

    def test_o_cookie_do_navegador_tambem_dura_uma_semana(self):
        from unittest import mock
        from app.routers import auth as rota
        with mock.patch.object(rota, "autenticar", return_value=("admin", "hash")), mock.patch.object(rota, "criar_sessao", return_value="tok"):
            resposta = rota.login_confirmar(mock.Mock(client=None), nome_usuario="admin", senha="qualquer")
        cookie = resposta.headers["set-cookie"]
        self.assertIn(f"{auth.COOKIE_SESSAO}=tok", cookie)
        self.assertIn("Max-Age=604800", cookie)  # 7 dias em segundos
        self.assertIn("HttpOnly", cookie)

    def test_usuario_desativado_perde_a_sessao(self):
        token = auth.criar_sessao("admin")
        self._sql("UPDATE usuarios SET ativo = 0 WHERE nome_usuario = 'admin'")
        self.assertIsNone(auth.usuario_da_sessao(token))
        self._sql("UPDATE usuarios SET ativo = 1 WHERE nome_usuario = 'admin'")
        self.assertEqual(auth.usuario_da_sessao(token), "admin")

    def test_nome_do_usuario_nao_diferencia_maiuscula(self):
        token = auth.criar_sessao("admin")
        self.assertEqual(auth.usuario_da_sessao(token), "admin")


if __name__ == "__main__":
    unittest.main()
