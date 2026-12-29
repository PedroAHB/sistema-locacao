"""Testes: o login de verdade — usuário e senha pela tela, cookie da sessão, tentativas erradas, bloqueio e sair (app/auth.py, app/routers/auth.py).

Achado ACH-10 da auditoria de 05/10/2026: a suíte entrava no sistema sempre com um cookie de sessão já pronto, então a conferência da senha (autenticar,
conferir o hash, registrar a falha) e o bloqueio por tentativas nunca eram executados. Aqui o servidor sobe de verdade num banco temporário, com senhas SÓ DE
TESTE (as variáveis de ambiente de BaseComServidor; nada é escrito na tela) e cada passo passa pelo formulário de login.

- senha certa: entra, recebe o cookie da sessão (só para o servidor ler, SameSite, uma semana) e o cookie abre as telas; usuário sem diferenciar maiúscula;
- senha errada, usuário que não existe e campo vazio: voltam para o login com a mensagem, sem cookie, sem sessão;
- 5 erros seguidos bloqueiam o usuário (30 s, depois 2 min, depois 10 min), mesmo com a senha certa; os outros usuários seguem livres; passado o prazo, entra;
- acertar zera as tentativas erradas; usuário desativado não entra; sair apaga a sessão e o cookie.

Rodar com:
    python -m unittest tests.test_login_com_senha_de_teste
"""
import http.client
import sys
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
from tests.ajuda_servidor import BaseComServidor

SENHA_ADMIN = "senha-so-de-teste-1"      # a mesma que BaseComServidor guarda no hash de admin
SENHA_OPERADOR = "senha-so-de-teste-2"
APARELHO = "127.0.0.1"                   # de onde os pedidos do teste saem: o bloqueio é por usuário e aparelho


class _Base(BaseComServidor):
    def setUp(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)
        self._sql("UPDATE usuarios SET ativo=1")

    def _login(self, usuario, senha, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            cab = {"Content-Type": "application/x-www-form-urlencoded"}
            if cookie:
                cab["Cookie"] = f"locacao_sessao={cookie}"
            conn.request("POST", "/login", body=urlencode({"nome_usuario": usuario, "senha": senha}), headers=cab)
            r = conn.getresponse()
            r.read()
            return r.status, r.getheader("Location") or "", r.getheader("Set-Cookie") or ""
        finally:
            conn.close()

    def _get(self, caminho, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", caminho, headers={"Cookie": f"locacao_sessao={token}"} if token else {})
            r = conn.getresponse()
            return r.status, r.getheader("Location") or "", r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _post(self, caminho, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            cab = {"Content-Type": "application/x-www-form-urlencoded"}
            if token:
                cab["Cookie"] = f"locacao_sessao={token}"
            conn.request("POST", caminho, body="", headers=cab)
            r = conn.getresponse()
            r.read()
            return r.status, r.getheader("Location") or "", r.getheader("Set-Cookie") or ""
        finally:
            conn.close()

    @staticmethod
    def _token(set_cookie):
        return set_cookie.split("locacao_sessao=")[1].split(";")[0]


class TestEntrar(_Base):
    def test_senha_certa_entra_e_o_cookie_abre_as_telas(self):
        status, local, cookie = self._login("admin", SENHA_ADMIN)
        self.assertEqual((status, local), (303, "/"))
        token = self._token(cookie)
        self.assertEqual(len(token), 64)
        self.assertEqual(self._get("/clientes", token)[0], 200)
        self.assertEqual(self._get("/clientes")[0:2], (303, "/login"))        # sem o cookie continua barrado

    def test_o_cookie_e_so_para_o_servidor_ler_e_dura_uma_semana(self):
        _, _, cookie = self._login("admin", SENHA_ADMIN)
        minusculo = cookie.lower()
        self.assertIn("httponly", minusculo)
        self.assertIn("samesite=lax", minusculo)
        self.assertIn(f"max-age={auth.DURACAO_SESSAO}", minusculo)

    def test_usuario_sem_diferenciar_maiuscula_e_espacos(self):
        for digitado in ("admin", "ADMIN", "  admin  "):
            with self.subTest(usuario=digitado):
                status, local, cookie = self._login(digitado, SENHA_ADMIN)
                self.assertEqual((status, local), (303, "/"))
                self.assertEqual(self._um("SELECT usuario FROM sessoes WHERE token_hash=?", auth._hash_token(self._token(cookie))), "admin")

    def test_cada_usuario_entra_com_a_sua_senha(self):
        self.assertEqual(self._login("operador", SENHA_OPERADOR)[1], "/")
        self.assertEqual(self._login("operador", SENHA_ADMIN)[1], "/login?erro=1")        # a senha de um não abre a conta do outro

    def test_a_senha_nunca_fica_guardada_em_texto_puro(self):
        for (hash_salvo,) in self._sql("SELECT senha_hash FROM usuarios"):
            self.assertNotIn(SENHA_ADMIN, hash_salvo)
            self.assertNotIn(SENHA_OPERADOR, hash_salvo)
            self.assertRegex(hash_salvo, r"^pbkdf2_sha256\$600000\$[0-9a-f]{32}\$[0-9a-f]{64}$")

    def test_a_sessao_guarda_so_o_hash_do_token(self):
        _, _, cookie = self._login("admin", SENHA_ADMIN)
        token = self._token(cookie)
        self.assertEqual(self._um("SELECT COUNT(*) FROM sessoes WHERE token_hash=?", token), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM sessoes WHERE token_hash=?", auth._hash_token(token)), 1)


class TestErrar(_Base):
    def _erro(self, usuario, senha):
        status, local, cookie = self._login(usuario, senha)
        self.assertEqual((status, local, cookie), (303, "/login?erro=1", ""))

    def test_senha_errada_volta_para_o_login_sem_cookie(self):
        sessoes = self._um("SELECT COUNT(*) FROM sessoes")
        self._erro("admin", "senha-errada")
        self.assertEqual(self._um("SELECT COUNT(*) FROM sessoes"), sessoes)

    def test_usuario_que_nao_existe_tem_a_mesma_resposta(self):
        self._erro("ninguem", SENHA_ADMIN)

    def test_campos_vazios(self):
        self._erro("", SENHA_ADMIN)
        self._erro("admin", "")
        self._erro("   ", "   ")

    def test_a_tela_de_login_mostra_a_mensagem(self):
        corpo = self._get("/login?erro=1")[2]
        self.assertIn("Usuário ou senha incorretos.", corpo)
        self.assertNotIn("Usuário ou senha incorretos.", self._get("/login")[2])

    def test_formulario_sem_os_campos_nao_derruba_o_sistema(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("POST", "/login", body="", headers={"Content-Type": "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, r.getheader("Location")), (303, "/login?erro=1"))      # a tela de login só sabe mostrar "usuário ou senha incorretos"
            self.assertEqual(r.getheader("Set-Cookie"), None)
        finally:
            conn.close()

    def test_o_erro_de_digitacao_nao_diferencia_usuario_de_senha(self):
        self.assertEqual(self._login("admin", "x")[1], self._login("ninguem", "x")[1])


class TestBloqueio(_Base):
    def _errar(self, vezes, usuario="admin"):
        for _ in range(vezes):
            self.assertEqual(self._login(usuario, "senha-errada")[1], "/login?erro=1")

    def test_cinco_erros_bloqueiam_ate_com_a_senha_certa(self):
        self._errar(auth.LIMITE_TENTATIVAS - 1)
        self.assertEqual(auth.segundos_bloqueado("admin", APARELHO), 0)                          # ainda livre na quarta
        self._login("admin", "senha-errada")                                           # a quinta bloqueia
        self.assertGreater(auth.segundos_bloqueado("admin", APARELHO), 0)
        status, local, cookie = self._login("admin", SENHA_ADMIN)
        self.assertEqual((status, cookie), (303, ""))
        self.assertRegex(local, r"^/login\?erro=bloqueado&espera=(29|30)$")

    def test_o_limite_e_de_cinco_erros_seguidos(self):
        self.assertEqual(auth.LIMITE_TENTATIVAS, 5)
        self.assertEqual(auth.INTERVALOS_BLOQUEIO, [30, 120, 600])
        for _ in range(4):
            self._login("admin", "senha-errada")
        self.assertEqual(self._login("admin", SENHA_ADMIN)[1], "/")                    # quatro erros e o acerto: entra (e zera a contagem)
        for _ in range(5):
            self._login("admin", "senha-errada")
        self.assertRegex(self._login("admin", SENHA_ADMIN)[1], r"^/login\?erro=bloqueado")   # o quinto erro bloqueia

    def test_a_tela_diz_quanto_esperar(self):
        self._errar(auth.LIMITE_TENTATIVAS)
        corpo = self._get("/login?erro=bloqueado&espera=30")[2]
        self.assertIn("Muitas tentativas erradas seguidas. Aguarde", corpo)
        self.assertIn("30 segundos", corpo)
        self.assertIn("2 minutos", self._get("/login?erro=bloqueado&espera=120")[2])
        self.assertIn("10 minutos", self._get("/login?erro=bloqueado&espera=600")[2])

    def test_o_bloqueio_vale_so_para_aquele_usuario(self):
        self._errar(auth.LIMITE_TENTATIVAS)
        self.assertEqual(self._login("operador", SENHA_OPERADOR)[1], "/")

    def test_o_bloqueio_nao_diferencia_maiuscula(self):
        self._errar(auth.LIMITE_TENTATIVAS, "ADMIN")
        self.assertGreater(auth.segundos_bloqueado("admin", APARELHO), 0)

    def test_passado_o_prazo_entra_de_novo(self):
        self._errar(auth.LIMITE_TENTATIVAS)
        auth._TENTATIVAS_FALHAS[("admin", APARELHO)]["bloqueado_ate"] = time.time() - 1
        self.assertEqual(self._login("admin", SENHA_ADMIN)[1], "/")
        self.assertEqual(auth.segundos_bloqueado("admin", APARELHO), 0)

    def test_acertar_zera_as_tentativas_erradas(self):
        self._errar(auth.LIMITE_TENTATIVAS - 1)
        self.assertEqual(self._login("admin", SENHA_ADMIN)[1], "/")
        self.assertNotIn(("admin", APARELHO), auth._TENTATIVAS_FALHAS)
        self._errar(auth.LIMITE_TENTATIVAS - 1)                                        # recomeça do zero: quatro erros de novo não bloqueiam
        self.assertEqual(auth.segundos_bloqueado("admin", APARELHO), 0)

    def test_o_bloqueio_cresce_30s_2min_10min_e_para_no_ultimo(self):
        esperado = [30, 120, 600, 600, 600]
        for n, segundos in enumerate(esperado):
            for _ in range(auth.LIMITE_TENTATIVAS if n == 0 else 1):
                auth._registrar_falha("admin", APARELHO)
            self.assertAlmostEqual(auth.segundos_bloqueado("admin", APARELHO), segundos, delta=2, msg=f"bloqueio {n + 1}")
            auth._TENTATIVAS_FALHAS[("admin", APARELHO)]["bloqueado_ate"] = None               # passou o prazo: a próxima falha bloqueia de novo, mais tempo

    def test_enquanto_bloqueado_nem_confere_a_senha(self):
        self._errar(auth.LIMITE_TENTATIVAS)
        from unittest import mock
        with mock.patch.object(auth, "_confere_hash", side_effect=AssertionError("não devia conferir o hash")):
            self.assertIsNone(auth.autenticar("admin", SENHA_ADMIN, APARELHO))

    def test_nome_de_usuario_inexistente_tambem_conta_tentativas(self):
        self._errar(auth.LIMITE_TENTATIVAS, "fantasma")
        self.assertGreater(auth.segundos_bloqueado("fantasma", APARELHO), 0)                     # sem revelar se o nome existe


class TestUsuarioDesativadoESair(_Base):
    def test_usuario_desativado_nao_entra(self):
        self._sql("UPDATE usuarios SET ativo=0 WHERE nome_usuario='admin'")
        self.assertEqual(self._login("admin", SENHA_ADMIN)[1], "/login?erro=1")

    def test_desativar_depois_de_entrar_derruba_a_sessao(self):
        token = self._token(self._login("admin", SENHA_ADMIN)[2])
        self.assertEqual(self._get("/clientes", token)[0], 200)
        self._sql("UPDATE usuarios SET ativo=0 WHERE nome_usuario='admin'")
        self.assertEqual(self._get("/clientes", token)[0:2], (303, "/login"))

    def test_sair_apaga_a_sessao_e_o_cookie(self):
        token = self._token(self._login("admin", SENHA_ADMIN)[2])
        status, local, cookie = self._post("/logout", token)
        self.assertEqual((status, local), (303, "/login"))
        self.assertIn("locacao_sessao=", cookie)
        self.assertRegex(cookie.lower(), r"max-age=0|expires=")
        self.assertEqual(self._um("SELECT COUNT(*) FROM sessoes WHERE token_hash=?", auth._hash_token(token)), 0)
        self.assertEqual(self._get("/clientes", token)[0:2], (303, "/login"))

    def test_sair_so_encerra_aquela_sessao(self):
        a = self._token(self._login("admin", SENHA_ADMIN)[2])
        b = self._token(self._login("operador", SENHA_OPERADOR)[2])
        self._post("/logout", a)
        self.assertEqual(self._get("/clientes", b)[0], 200)

    def test_sair_sem_estar_logado_so_volta_para_o_login(self):
        status, local, _ = self._post("/logout")
        self.assertEqual((status, local), (303, "/login"))


class TestFuncoesDoLogin(unittest.TestCase):
    def test_o_hash_leva_sal_proprio_e_confere(self):
        a, b = auth.hash_senha("abc"), auth.hash_senha("abc")
        self.assertNotEqual(a, b)
        self.assertTrue(auth._confere_hash("abc", a))
        self.assertFalse(auth._confere_hash("abd", a))

    def test_hash_malformado_nunca_confere(self):
        for ruim in ("", "sem-dois-pontos", "zz:zz", "a:b:c", None):
            self.assertFalse(auth._confere_hash("abc", ruim), ruim)

    def test_registrar_falha_conta_ate_o_limite(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)
        for n in range(1, auth.LIMITE_TENTATIVAS):
            auth._registrar_falha("Teste")
            self.assertEqual(auth._TENTATIVAS_FALHAS[("teste", "")]["falhas"], n)
            self.assertEqual(auth.segundos_bloqueado("Teste"), 0)
        auth._registrar_falha("Teste")
        self.assertGreater(auth.segundos_bloqueado("Teste"), 0)

    def test_usuario_em_branco_nunca_autentica(self):
        self.assertIsNone(auth.autenticar("", "x"))
        self.assertIsNone(auth.autenticar(None, "x"))
        self.assertIsNone(auth.autenticar("admin", ""))


if __name__ == "__main__":
    unittest.main()
