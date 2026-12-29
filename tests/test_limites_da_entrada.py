"""Testes: o que uma pessoa sem senha, na mesma rede, não consegue fazer.

- pedido grande demais é recusado enquanto chega, sem encher a memória nem o disco: limite pequeno sem login, maior só nas telas que recebem arquivo; quem está logado vê o aviso com o limite;
- o bloqueio por senha errada vale para o usuário NAQUELE aparelho (decisão do dono): ninguém deixa outra pessoa de fora errando a senha dela de outro aparelho;
- o aparelho que erra muito, somando vários nomes, também espera; tentativas ao mesmo tempo não passam do limite; a lista de erros não cresce sem fim.

Rodar com:
    python -m unittest tests.test_limites_da_entrada
"""
import http.client
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote_plus, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth  # noqa: E402
from app.seguranca import LIMITE_COMUM_DO_PEDIDO, LIMITE_SEM_LOGIN, limite_do_pedido  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402

SENHA_ADMIN = "senha-so-de-teste-1"
FORMULARIO = "application/x-www-form-urlencoded"


class _Base(BaseComServidor):
    def setUp(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)

    def _login(self, usuario, senha, aparelho="127.0.0.1"):
        """O endereço para onde o login mandou. `aparelho`: de que endereço o pedido sai (127.0.0.2 faz o papel de outro computador)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30, source_address=(aparelho, 0))
        try:
            conn.request("POST", "/login", body=urlencode({"nome_usuario": usuario, "senha": senha}), headers={"Content-Type": FORMULARIO})
            r = conn.getresponse()
            r.read()
            return r.getheader("Location") or ""
        finally:
            conn.close()

    def _cru(self, caminho, cabecalhos, pedacos=(), token=None):
        """Manda um pedido montado à mão e devolve (primeira linha e cabeçalhos da resposta, quantos bytes do corpo foi possível mandar)."""
        linhas = [f"POST {caminho} HTTP/1.1", f"Host: 127.0.0.1:{self.porta}", *cabecalhos]
        if token:
            linhas.append(f"Cookie: {auth.COOKIE_SESSAO}={token}")
        mandados = 0
        with socket.create_connection(("127.0.0.1", self.porta), timeout=20) as s:
            s.sendall(("\r\n".join(linhas) + "\r\n\r\n").encode())
            try:
                for pedaco in pedacos:
                    s.sendall(pedaco)
                    mandados += len(pedaco)
            except OSError:
                pass                    # o servidor fechou a porta no meio: é o que se quer com quem não tem login
            try:
                resposta = s.recv(65536).decode("utf-8", "replace")
            except OSError:
                resposta = ""
        return resposta, mandados


class TestPedidoGrandeDemais(_Base):
    def test_o_login_recusa_pelo_tamanho_anunciado_sem_esperar_o_corpo(self):
        resposta, _ = self._cru("/login", [f"Content-Type: {FORMULARIO}", "Content-Length: 900000000"])
        self.assertTrue(resposta.startswith("HTTP/1.1 413"), resposta[:80])

    def test_o_login_recusa_o_corpo_sem_tamanho_anunciado_enquanto_ele_chega(self):
        pedaco = b"10000\r\n" + b"x" * 65536 + b"\r\n"
        for tipo in (FORMULARIO, "multipart/form-data; boundary=b"):
            resposta, mandados = self._cru("/login", [f"Content-Type: {tipo}", "Transfer-Encoding: chunked"], (pedaco for _ in range(800)))
            self.assertTrue(resposta == "" or resposta.startswith("HTTP/1.1 4"), (tipo, resposta[:80]))
            self.assertLess(mandados, 20_000_000, tipo)          # de 52 MB: o servidor fecha a conexão muito antes

    def test_o_login_de_verdade_continua_passando(self):
        self.assertEqual(self._login("admin", SENHA_ADMIN), "/")

    def test_quem_esta_logado_ve_o_aviso_com_o_limite_e_nada_e_gravado(self):
        antes = self._um("SELECT COUNT(*) FROM clientes")
        corpo = urlencode({"nome": "Cliente grande", "observacoes": "x" * (LIMITE_COMUM_DO_PEDIDO + 10)})
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=60)
        self.addCleanup(conn.close)
        conn.request("POST", "/clientes/novo", body=corpo, headers={"Content-Type": FORMULARIO, "Cookie": f"{auth.COOKIE_SESSAO}={self.token}"})
        r = conn.getresponse()
        self.assertEqual(r.status, 303)
        self.assertIn("passa do limite desta tela (10 MB)", unquote_plus(r.getheader("Location")))
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes"), antes)

    def test_logado_sem_tamanho_anunciado_tambem_para_no_limite(self):
        pedaco = b"100000\r\n" + b"x" * 1_048_576 + b"\r\n"
        resposta, mandados = self._cru("/clientes/novo", [f"Content-Type: {FORMULARIO}", "Transfer-Encoding: chunked"], (pedaco for _ in range(60)), self.token)
        self.assertTrue(resposta == "" or resposta.startswith("HTTP/1.1 4"), resposta[:80])
        self.assertLess(mandados, 40_000_000)

    def test_o_aviso_da_trava_de_conteudo_tem_o_limite_pequeno(self):
        self.assertEqual(limite_do_pedido("/csp-relatorio", True), LIMITE_SEM_LOGIN)
        resposta, _ = self._cru("/csp-relatorio", ["Content-Type: application/csp-report", "Content-Length: 900000000"], [b"x" * 1000], None)
        self.assertIn(resposta[:12], ("HTTP/1.1 303", "HTTP/1.1 413"))

    def test_cada_tela_de_arquivo_aceita_o_maior_arquivo_que_ela_mesma_aceita(self):
        from app.routers.config import LIMITE_IMPORTACAO_BYTES
        self.assertGreater(limite_do_pedido("/config/importar", True), LIMITE_IMPORTACAO_BYTES)
        from app.importacao import LIMITE_DO_ARQUIVO_BYTES
        self.assertGreater(limite_do_pedido("/config/importar-planilha/conferir", True), LIMITE_DO_ARQUIVO_BYTES)
        self.assertEqual(limite_do_pedido("/config/importar", False), LIMITE_SEM_LOGIN)              # sem login não há tela de arquivo
        self.assertEqual(limite_do_pedido("/clientes/novo", True), LIMITE_COMUM_DO_PEDIDO)


class TestBloqueioPorAparelho(_Base):
    def _errar(self, vezes, usuario="admin", aparelho="127.0.0.1"):
        for _ in range(vezes):
            self._login(usuario, "senha-errada", aparelho)

    def test_errar_num_aparelho_nao_bloqueia_a_pessoa_no_outro(self):
        self._errar(auth.LIMITE_TENTATIVAS, aparelho="127.0.0.2")
        self.assertRegex(self._login("admin", SENHA_ADMIN, "127.0.0.2"), r"^/login\?erro=bloqueado&espera=")
        self.assertEqual(self._login("admin", SENHA_ADMIN), "/")

    def test_o_aparelho_que_erra_com_muitos_nomes_tambem_espera(self):
        for n in range(auth.LIMITE_POR_APARELHO):
            auth._registrar_falha(f"inventado{n}", "127.0.0.2")
        with mock.patch.object(auth, "_confere_hash", side_effect=AssertionError("não devia conferir a senha")):
            self.assertRegex(self._login("admin", SENHA_ADMIN, "127.0.0.2"), r"^/login\?erro=bloqueado&espera=(29|30)$")
        self.assertEqual(self._login("admin", SENHA_ADMIN), "/")

    def test_tentativas_ao_mesmo_tempo_nao_passam_do_limite(self):
        conferidas = []

        def demorada(senha, _hash):
            conferidas.append(senha)
            time.sleep(0.05)
            return False
        with mock.patch.object(auth, "_confere_hash", side_effect=demorada):
            fila = [threading.Thread(target=auth.autenticar, args=("admin", f"chute{n}", "10.0.0.9")) for n in range(30)]
            for t in fila:
                t.start()
            for t in fila:
                t.join()
        self.assertEqual(len(conferidas), auth.LIMITE_TENTATIVAS)

    def test_muitas_senhas_de_uma_vez_pedem_para_tentar_de_novo_sem_contar_erro(self):
        with mock.patch.object(auth, "_VAGAS_PARA_CONFERIR", threading.BoundedSemaphore(1)), mock.patch.object(auth, "ESPERA_POR_VAGA", 0.05):
            auth._VAGAS_PARA_CONFERIR.acquire()
            self.assertEqual(self._login("admin", SENHA_ADMIN), "/login?erro=ocupado")
            auth._VAGAS_PARA_CONFERIR.release()
            self.assertEqual(auth._TENTATIVAS_FALHAS, {})
            self.assertEqual(self._login("admin", SENHA_ADMIN), "/")
        r = self._pedido("GET", "/login?erro=ocupado")
        self.assertIn("Muita gente entrando ao mesmo tempo", r.corpo)

    def test_nome_comprido_demais_e_recusado_sem_trabalho_e_sem_ficar_guardado(self):
        with mock.patch.object(auth, "_confere_hash", side_effect=AssertionError("não devia conferir a senha")):
            self.assertEqual(self._login("n" * (auth.MAXIMO_DO_NOME + 1), "x"), "/login?erro=1")
        self.assertEqual(auth._TENTATIVAS_FALHAS, {})

    def test_depois_de_meia_hora_sem_erro_a_conta_recomeca(self):
        for _ in range(auth.LIMITE_TENTATIVAS + 3):
            auth._registrar_falha("admin", "10.0.0.9")
        for estado in auth._TENTATIVAS_FALHAS.values():
            estado["ultima"] -= auth.ESQUECER_DEPOIS + 1
            estado["bloqueado_ate"] = None
        auth._registrar_falha("admin", "10.0.0.9")
        self.assertEqual(auth._TENTATIVAS_FALHAS[("admin", "10.0.0.9")]["falhas"], 1)
        self.assertEqual(auth.segundos_bloqueado("admin", "10.0.0.9"), 0)

    def test_a_lista_de_erros_nao_cresce_sem_fim_e_esquece_os_mais_antigos(self):
        with mock.patch.object(auth, "MAXIMO_DE_REGISTROS", 50):
            for n in range(200):
                auth._registrar_falha(f"nome{n}", f"10.0.{n // 10}.1")
        self.assertLessEqual(len(auth._TENTATIVAS_FALHAS), 50)
        self.assertIn(("nome199", "10.0.19.1"), auth._TENTATIVAS_FALHAS)
        self.assertNotIn(("nome0", "10.0.0.1"), auth._TENTATIVAS_FALHAS)


if __name__ == "__main__":
    unittest.main()
