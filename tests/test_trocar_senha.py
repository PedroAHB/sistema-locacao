"""Testes: "Minha conta → trocar minha senha" (app/routers/conta.py, app/auth.py: trocar_senha e problema_na_senha_nova).

O servidor sobe de verdade num banco temporário, com senhas SÓ DE TESTE e inventadas aqui (nenhuma senha real é digitada ou lida). Cada passo passa pelo formulário:

- a tela abre para quem está logado, tem os três campos e um link no menu; sem login volta para o login e nada muda;
- trocar: a senha nova passa a valer no login e a antiga deixa de valer; só o hash fica guardado;
- as OUTRAS sessões da conta são encerradas e quem trocou continua dentro, com uma sessão nova; sessões de outra conta não são tocadas;
- o que já estava em andamento com a senha ou a sessão antiga (um login, outra troca, um envio que ainda não terminou de chegar) não vale depois da troca;
- senha atual errada: recusa, não muda nada e conta para o mesmo bloqueio do login (5 erros = bloqueio);
- regras da senha nova (tamanho, espaço nas pontas, caracteres de controle, igual à atual ou ao usuário, fácil demais, confirmação diferente): recusa com a mensagem certa;
- nenhuma senha vai para o endereço, para o log de atividade nem para o registro de acesso.

Rodar com:
    python -m unittest tests.test_trocar_senha
"""
import http.client
import socket
import sys
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
from app.utils import url_com_aviso
from tests.ajuda_servidor import BaseComServidor

SENHA_ADMIN = "senha-so-de-teste-1"           # a mesma que BaseComServidor guarda no hash de admin
SENHA_OPERADOR = "senha-so-de-teste-2"
NOVA = "outra-senha-inventada-9"


class _Base(BaseComServidor):
    def setUp(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)
        self._sql("UPDATE usuarios SET senha_hash=?, ativo=1 WHERE nome_usuario='admin'", auth.hash_senha(SENHA_ADMIN))
        self._sql("UPDATE usuarios SET senha_hash=?, ativo=1 WHERE nome_usuario='operador'", auth.hash_senha(SENHA_OPERADOR))
        self._sql("DELETE FROM sessoes WHERE token_hash<>?", auth._hash_token(self.token))       # só fica a sessão de teste de admin
        agora = int(time.time())
        self._sql("INSERT OR REPLACE INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)", auth._hash_token(self.token), agora, agora + 3600)

    def _hash(self, usuario="admin"):
        return self._um("SELECT senha_hash FROM usuarios WHERE nome_usuario=?", usuario)

    def _trocar(self, atual, nova, confirmar=None, token=None):
        dados = {"senha_atual": atual, "nova_senha": nova, "confirmar_senha": nova if confirmar is None else confirmar}
        r = self._pedido("POST", "/conta/senha", dados, {"Cookie": f"{auth.COOKIE_SESSAO}={token}"} if token else None)
        novo = r.cabecalhos.get("set-cookie", "")
        if not token and novo.startswith(f"{auth.COOKIE_SESSAO}="):
            self.token = novo.split(";")[0].split("=", 1)[1]                   # como o navegador, que passa a usar o cookie novo
        return r

    def _entrar(self, usuario, senha):
        """(status, Location) do login de verdade."""
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("POST", "/login", body=urlencode({"nome_usuario": usuario, "senha": senha}), headers={"Content-Type": "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            r.read()
            return r.status, r.getheader("Location") or ""
        finally:
            conn.close()

    def _token_de(self, usuario):
        """Abre uma sessão a mais para `usuario` (como se ele estivesse logado em outro computador)."""
        return auth.criar_sessao(usuario)

    def _tem_sessao(self, token):
        return self._um("SELECT COUNT(*) FROM sessoes WHERE token_hash=?", auth._hash_token(token)) == 1


class TestTela(_Base):
    def test_a_tela_abre_com_os_tres_campos(self):
        r = self._pedido("GET", "/conta")
        self.assertEqual(r.status, 200)
        self.assertIn("Minha conta", r.corpo)
        self.assertIn("admin", r.corpo)
        for campo in ('name="senha_atual"', 'name="nova_senha"', 'name="confirmar_senha"'):
            self.assertIn(campo, r.corpo)
        self.assertIn('autocomplete="current-password"', r.corpo)
        self.assertEqual(r.corpo.count('autocomplete="new-password"'), 2)
        self.assertIn("Redefinir Senha.bat", r.corpo)                       # o caminho de quem esqueceu a senha de agora

    def test_o_menu_de_todas_as_telas_leva_para_a_conta(self):
        self.assertIn('<a class="nav-link sidebar-user-conta ', self._pedido("GET", "/clientes").corpo)
        self.assertIn('href="/conta">Minha conta</a>', self._pedido("GET", "/clientes").corpo)
        self.assertIn("nav-link sidebar-user-conta active", self._pedido("GET", "/conta").corpo)            # na própria tela, o item aparece como o atual
        self.assertNotIn("sidebar-user-conta active", self._pedido("GET", "/clientes").corpo)
        css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.sidebar-user-conta\{[^}]*border-left:none")                              # alinhado com o Sair, sem a borda de 3px dos outros itens

    def test_a_tela_mostra_a_mensagem_da_troca(self):
        self.assertIn("A senha atual está incorreta.", self._pedido("GET", url_com_aviso("/conta", "A senha atual está incorreta.", "danger")).corpo)

    def test_sem_login_vai_para_o_login_e_nada_muda(self):
        antes = self._hash()
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/conta")
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, r.getheader("Location")), (303, "/login"))
            conn.request("POST", "/conta/senha", body=urlencode({"senha_atual": SENHA_ADMIN, "nova_senha": NOVA, "confirmar_senha": NOVA}),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, r.getheader("Location")), (303, "/login"))
        finally:
            conn.close()
        self.assertEqual(self._hash(), antes)
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))


class TestTrocar(_Base):
    def test_a_senha_nova_passa_a_valer_e_a_antiga_deixa_de_valer(self):
        r = self._trocar(SENHA_ADMIN, NOVA)
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/conta", "success"))
        self.assertIn("Senha trocada.", r.msg)
        self.assertEqual(self._entrar("admin", NOVA), (303, "/"))
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/login?erro=1"))

    def test_so_o_hash_fica_guardado(self):
        self._trocar(SENHA_ADMIN, NOVA)
        self.assertNotIn(NOVA, self._hash())
        self.assertRegex(self._hash(), r"^pbkdf2_sha256\$600000\$[0-9a-f]{32}\$[0-9a-f]{64}$")

    def test_a_outra_conta_nao_e_tocada(self):
        antes = self._hash("operador")
        self._trocar(SENHA_ADMIN, NOVA)
        self.assertEqual(self._hash("operador"), antes)
        self.assertEqual(self._entrar("operador", SENHA_OPERADOR), (303, "/"))

    def test_senha_com_espaco_acento_e_emoji_funciona(self):
        atual = SENHA_ADMIN
        for nova in ("Mão de obra 2026 ✓", "açúcar-e-café-9"):                  # uma troca depois da outra: cada uma confere a que a anterior deixou
            with self.subTest(nova=nova):
                r = self._trocar(atual, nova)
                self.assertEqual(r.tipo, "success", r.msg)
                self.assertEqual(self._entrar("admin", nova), (303, "/"))
                atual = nova

    def test_encerra_as_outras_sessoes_da_conta_e_mantem_a_de_quem_trocou(self):
        outras = [self._token_de("admin"), self._token_de("admin")]            # a conta aberta em outros dois lugares (inclusive com a grafia do login em minúsculas)
        do_outro, antiga = self._token_de("operador"), self.token
        r = self._trocar(SENHA_ADMIN, NOVA)
        self.assertIn("(2)", r.msg)
        self.assertFalse(any(self._tem_sessao(t) for t in outras))
        self.assertNotEqual(self.token, antiga)
        self.assertFalse(self._tem_sessao(antiga))                             # uma cópia da sessão de antes da troca também deixa de valer
        self.assertTrue(self._tem_sessao(self.token))                          # quem trocou continua entrado, com a sessão nova
        for trecho in ("HttpOnly", "Max-Age=1296000", "SameSite=lax"):
            self.assertIn(trecho, r.cabecalhos["set-cookie"])
        self.assertEqual(self._pedido("GET", "/clientes").status, 200)
        self.assertTrue(self._tem_sessao(do_outro))                            # a sessão de OUTRA conta não é tocada

    def test_sem_outros_acessos_a_mensagem_e_so_a_da_troca(self):
        r = self._trocar(SENHA_ADMIN, NOVA)
        self.assertNotIn("encerrados", r.msg)
        self.assertEqual(r.tipo, "success")

    def test_trocar_a_senha_pela_sessao_de_outro_so_troca_a_dele(self):
        token_f = self._token_de("operador")
        r = self._trocar(SENHA_OPERADOR, NOVA, token=token_f)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._entrar("operador", NOVA), (303, "/"))
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))       # admin segue com a dela


class TestAoMesmoTempo(_Base):
    """O que já estava em andamento com a senha ou a sessão antiga quando a senha mudou."""
    DO_DONO = "senha-do-dono-inventada-7"

    def _redefinir_durante(self, funcao):
        """Logo depois da primeira vez que `funcao` (de app/auth.py) termina a conta demorada, a senha é redefinida, como pelo Redefinir Senha.bat."""
        original, feito = getattr(auth, funcao), []

        def no_meio(*args):
            resultado = original(*args)
            if not feito:
                feito.append(1)
                auth.redefinir_senha("admin", self.DO_DONO)
            return resultado
        return mock.patch.object(auth, funcao, no_meio)

    def test_login_em_andamento_com_a_senha_antiga_nao_entra(self):
        with self._redefinir_durante("_confere_hash"):
            self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/login?erro=1"))
        self.assertEqual(self._um("SELECT COUNT(*) FROM sessoes WHERE usuario='admin'"), 0)
        self.assertEqual(self._entrar("admin", self.DO_DONO), (303, "/"))

    def test_troca_em_andamento_nao_desfaz_uma_troca_mais_nova(self):
        with self._redefinir_durante("hash_senha"):
            r = self._trocar(SENHA_ADMIN, NOVA)
        self.assertEqual((r.caminho, r.tipo), ("/conta", "danger"))
        self.assertIn("Nada foi alterado", r.msg)
        self.assertNotIn("set-cookie", r.cabecalhos)
        self.assertEqual(self._entrar("admin", NOVA), (303, "/login?erro=1"))
        self.assertEqual(self._entrar("admin", self.DO_DONO), (303, "/"))

    def _enviar_em_duas_partes(self, tipo, corpo, no_meio):
        """Manda o cabeçalho e quase todo o corpo, roda `no_meio` e só então manda a última letra."""
        with socket.create_connection(("127.0.0.1", self.porta), timeout=20) as s:
            s.sendall((f"POST /fornecedores/novo HTTP/1.1\r\nHost: 127.0.0.1:{self.porta}\r\nCookie: {auth.COOKIE_SESSAO}={self.token}\r\n"
                       f"Content-Type: {tipo}\r\nContent-Length: {len(corpo)}\r\nConnection: close\r\n\r\n").encode() + corpo[:-1])
            time.sleep(0.4)                                                    # o servidor já conferiu a sessão e espera o resto
            no_meio()
            s.sendall(corpo[-1:])
            resposta = b""
            while parte := s.recv(65536):
                resposta += parte
        return resposta.decode("utf-8", "replace").split("\r\n\r\n")[0]

    def test_envio_que_termina_de_chegar_depois_da_troca_nao_grava(self):
        nome = f"Fornecedor {self._n()}"
        partes = f'--x\r\nContent-Disposition: form-data; name="razao_social"\r\n\r\n{nome}\r\n--x--\r\n'.encode()
        quantos = "SELECT COUNT(*) FROM fornecedores WHERE razao_social=?"
        for tipo, corpo in (("application/x-www-form-urlencoded", urlencode({"razao_social": nome}).encode()), ("multipart/form-data; boundary=x", partes)):
            with self.subTest(tipo=tipo):
                self.setUp()
                cabecalho = self._enviar_em_duas_partes(tipo, corpo, lambda: auth.redefinir_senha("admin", self.DO_DONO))
                self.assertIn(" 303 ", cabecalho.splitlines()[0])
                self.assertIn("location: /login", cabecalho.lower())
                self.assertEqual(self._um(quantos, nome), 0)
        self.setUp()
        self._enviar_em_duas_partes("application/x-www-form-urlencoded", urlencode({"razao_social": nome}).encode(), lambda: None)
        self.assertEqual(self._um(quantos, nome), 1)                           # sem a troca no meio, o mesmo envio grava


class TestRecusas(_Base):
    def _recusada(self, r, trecho):
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/conta", "danger"), r.msg)
        self.assertIn(trecho, r.msg)

    def test_senha_atual_errada(self):
        antes = self._hash()
        outra = self._token_de("admin")
        self._recusada(self._trocar("senha-errada-inventada", NOVA), "A senha atual está incorreta.")
        self.assertEqual(self._hash(), antes)
        self.assertTrue(self._tem_sessao(outra))                               # nada foi encerrado
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))

    def test_errar_a_atual_cinco_vezes_bloqueia_a_conta_inclusive_o_login(self):
        for _ in range(auth.LIMITE_TENTATIVAS):
            self._recusada(self._trocar("senha-errada-inventada", NOVA), "incorreta")
        antes = self._hash()
        self._recusada(self._trocar(SENHA_ADMIN, NOVA), "Muitas tentativas erradas seguidas. Aguarde")      # nem com a atual certa
        self.assertEqual(self._hash(), antes)
        self.assertRegex(self._entrar("admin", SENHA_ADMIN)[1], r"^/login\?erro=bloqueado")                  # o contador é o mesmo do login
        auth._TENTATIVAS_FALHAS[("admin", "127.0.0.1")]["bloqueado_ate"] = time.time() - 1
        self.assertEqual(self._trocar(SENHA_ADMIN, NOVA).tipo, "success")

    def test_acertar_a_atual_zera_a_contagem(self):
        for _ in range(auth.LIMITE_TENTATIVAS - 1):
            self._trocar("senha-errada-inventada", NOVA)
        self.assertEqual(self._trocar(SENHA_ADMIN, NOVA).tipo, "success")
        self.assertNotIn(("admin", "127.0.0.1"), auth._TENTATIVAS_FALHAS)

    def test_as_regras_da_senha_nova(self):
        casos = [
            (NOVA, "outra-senha-diferente-9", "A nova senha e a confirmação são diferentes."),
            ("curta1", None, "pelo menos 8 caracteres"),
            ("x" * 129, None, "no máximo 128 caracteres"),
            (" espaco-no-comeco-9", None, "começar nem terminar com espaço"),
            ("espaco-no-fim-9 ", None, "começar nem terminar com espaço"),
            ("tem\x01controle-9", None, "caracteres de controle"),
            ("tem\tuma-tab-9", None, "caracteres de controle"),
            ("12345678", None, "fácil demais"),
            ("SENHA123", None, "fácil demais"),
            ("Locacao123", None, "fácil demais"),
            ("aaaaaaaaaa", None, "fácil demais"),
            (SENHA_ADMIN, None, "diferente da atual"),
        ]
        antes = self._hash()
        for nova, confirmar, trecho in casos:
            with self.subTest(nova=nova[:20]):
                self._recusada(self._trocar(SENHA_ADMIN, nova, confirmar), trecho)
        self.assertEqual(self._hash(), antes)
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))       # nenhuma recusa dessas conta como senha errada: o login segue livre

    def test_senha_igual_ao_nome_de_usuario(self):
        token_f = self._token_de("operador")
        self._recusada(self._trocar(SENHA_OPERADOR, "operador", token=token_f), "igual ao nome de usuário")
        self._recusada(self._trocar(SENHA_OPERADOR, "OPERADOR", token=token_f), "igual ao nome de usuário")

    def test_campos_vazios_ou_formulario_sem_campos_nao_derrubam_o_sistema(self):
        self._recusada(self._trocar("", ""), "Preencha")
        self._recusada(self._trocar(SENHA_ADMIN, NOVA, ""), "Preencha")
        self._recusada(self._pedido("POST", "/conta/senha", {}), "Preencha")
        self.assertEqual(self._pedido("GET", "/conta").status, 200)

    def test_usuario_desativado_perde_o_acesso_antes_de_trocar(self):
        self._sql("UPDATE usuarios SET ativo=0 WHERE nome_usuario='admin'")
        r = self._trocar(SENHA_ADMIN, NOVA)
        self.assertEqual((r.status, r.local), (303, "/login"))                 # a sessão de uma conta desativada já não vale


class TestNadaVazaDaSenha(_Base):
    def test_a_senha_nao_vai_para_o_endereco_nem_para_o_log_nem_para_o_acesso(self):
        with self.assertLogs("locacao", "WARNING") as atividade, self.assertLogs("locacao.acesso", "INFO") as acesso:
            recusada = self._trocar("senha-errada-inventada", NOVA)
            feita = self._trocar(SENHA_ADMIN, NOVA)
            time.sleep(0.4)                                                    # o registro de acesso é escrito logo depois da resposta
        texto = "\n".join(atividade.output + acesso.output) + recusada.local + feita.local
        for segredo in (SENHA_ADMIN, NOVA, "senha-errada-inventada"):
            self.assertNotIn(segredo, texto)
        self.assertTrue(any("[ATIVIDADE] Troca de senha recusada (a senha atual estava errada) por admin" in l for l in atividade.output))
        self.assertTrue(any("[ATIVIDADE] Senha trocada por admin:" in l for l in atividade.output))
        self.assertTrue(any("POST /conta/senha 303 admin" in l for l in acesso.output))      # o acesso guarda só método, caminho e resultado


class TestRegrasDaSenha(unittest.TestCase):
    def test_o_que_serve(self):
        for senha in ("outra-senha-inventada-9", "Mão de obra 2026 ✓", "a" * 7 + "b", "ab" * 64, "tem espaço no meio 1"):
            with self.subTest(senha=senha[:12]):
                self.assertIsNone(auth.problema_na_senha_nova(senha, "admin"))

    def test_o_que_nao_serve(self):
        self.assertIn("Digite a nova senha", auth.problema_na_senha_nova(""))
        self.assertIn("pelo menos 8", auth.problema_na_senha_nova("1234567"))
        self.assertIn("no máximo 128", auth.problema_na_senha_nova("x" * 129))
        self.assertIn("não consegue guardar", auth.problema_na_senha_nova("tudo-certo-1\ud800"))            # caractere solto que nem se grava em UTF-8
        self.assertIn("nome de usuário", auth.problema_na_senha_nova("operador", " operador "))
        self.assertIn("fácil demais", auth.problema_na_senha_nova("Qwertyui"))

    def test_os_limites_sao_os_anunciados(self):
        self.assertEqual((auth.MINIMO_SENHA, auth.MAXIMO_SENHA), (8, 128))

    def test_texto_de_espera(self):
        self.assertEqual(auth.texto_de_espera(30), "30 segundos")
        self.assertEqual(auth.texto_de_espera(59), "59 segundos")
        self.assertEqual(auth.texto_de_espera(60), "1 minuto")
        self.assertEqual(auth.texto_de_espera(121), "3 minutos")


if __name__ == "__main__":
    unittest.main()
