"""Limite de conexões (app/conexoes.py): um aparelho não ocupa o sistema inteiro, os outros continuam entrando e uma conexão parada não fica presa. O servidor sobe como no run.py,
numa porta livre, com um programa de mentira no lugar do sistema: nada aqui toca o banco. Os endereços 127.0.0.x fazem o papel de aparelhos diferentes."""
import http.client
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run  # noqa: E402
from app import conexoes  # noqa: E402


async def _programa(scope, receive, send):
    """Lê o envio inteiro e devolve o tamanho; em /demorado, só responde depois de um tempo."""
    if scope["type"] != "http":
        return
    tamanho, mais = 0, True
    while mais:
        parte = await receive()
        if parte["type"] == "http.disconnect":
            return
        tamanho, mais = tamanho + len(parte.get("body", b"")), parte.get("more_body", False)
    if scope["path"] == "/demorado":
        import asyncio
        await asyncio.sleep(1.5)
    corpo = str(tamanho).encode()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", str(len(corpo)).encode())]})
    await send({"type": "http.response.body", "body": corpo})


class LimiteDeConexoes(unittest.TestCase):
    def setUp(self):
        self.porta, self.servidores, self.abertas, self.resultado, original = run.porta_qualquer(), [], [], {}, uvicorn.Server
        self.addCleanup(self._parar)
        trocas = [mock.patch.object(conexoes, "CONEXOES_POR_APARELHO", 5), mock.patch.object(conexoes, "CONEXOES_NO_TOTAL", 12), mock.patch.object(conexoes, "SEGUNDOS_SEM_RECEBER_NADA", 0.5),
                  mock.patch.object(run, "HOST", "127.0.0.1"), mock.patch.object(run, "configuracao_de_log_do_uvicorn", lambda: None),
                  mock.patch.dict(uvicorn.run.__globals__, Server=lambda config: self.servidores.append(original(config)) or self.servidores[-1])]
        for t in trocas:
            t.start()
            self.addCleanup(t.stop)
        conexoes._abertas.clear()
        self.linha = threading.Thread(target=run.rodar_servidor, args=(_programa, self.porta, self.resultado), daemon=True)
        self.linha.start()
        self.assertTrue(self._ate(lambda: self._pedir() == 200), self.resultado)
        self.assertTrue(self._ate(lambda: not conexoes._abertas))

    def _parar(self):
        for s in self.abertas:
            s.close()
        for s in self.servidores:
            s.should_exit = True
        self.linha.join(10)

    def _ate(self, condicao, prazo=8):
        fim = time.monotonic() + prazo
        while time.monotonic() < fim:
            if condicao():
                return True
            time.sleep(0.03)
        return False

    def _pedir(self, aparelho="127.0.0.1", caminho="/", corpo=None):
        c = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=5, source_address=(aparelho, 0))
        try:
            c.request("POST" if corpo else "GET", caminho, body=corpo)
            r = c.getresponse()
            r.read()
            return r.status
        except OSError as e:
            return type(e).__name__
        finally:
            c.close()

    def _abrir(self, quantas, aparelho, dados=b""):
        novas = []
        for _ in range(quantas):
            s = socket.create_connection(("127.0.0.1", self.porta), timeout=5, source_address=(aparelho, 0))
            if dados:
                s.sendall(dados)
            novas.append(s)
        self.abertas += novas
        return novas

    def _fechou(self, s):
        s.settimeout(0.01)
        try:
            return s.recv(1) == b""
        except TimeoutError:
            return False
        except OSError:
            return True

    def test_um_aparelho_nao_passa_do_limite_e_os_outros_continuam_entrando(self):
        with mock.patch.object(conexoes, "SEGUNDOS_SEM_RECEBER_NADA", 60), self.assertLogs("uvicorn.error", "WARNING") as avisos:
            socks = self._abrir(20, "127.0.0.2")
            self.assertTrue(self._ate(lambda: sum(map(self._fechou, socks)) == 15))
            self.assertEqual(conexoes._abertas["127.0.0.2"], 5)
            self.assertNotEqual(self._pedir("127.0.0.2"), 200)
            self.assertEqual(self._pedir("127.0.0.3"), 200)
            for s in socks:
                s.close()
            self.assertTrue(self._ate(lambda: self._pedir("127.0.0.2") == 200), "fechou as antigas: volta a entrar")
        self.assertEqual(len(avisos.output), 1, "um aviso só, para não encher o arquivo de registro")

    def test_com_o_total_cheio_o_computador_do_sistema_ainda_entra(self):
        with mock.patch.object(conexoes, "SEGUNDOS_SEM_RECEBER_NADA", 60):
            for final in (2, 3, 4):
                self._abrir(4, f"127.0.0.{final}")
            self.assertTrue(self._ate(lambda: conexoes._abertas.total() == 12))
            self.assertNotEqual(self._pedir("127.0.0.5"), 200)
            self.assertEqual(self._pedir("127.0.0.1"), 200)

    def test_conexao_parada_e_fechada(self):
        for nome, dados in (("nunca pediu nada", b""), ("cabeçalho pela metade", b"GET / HTTP/1.1\r\nHost: x\r\n"), ("envio pela metade", b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\nabc")):
            with self.subTest(nome):
                s = self._abrir(1, "127.0.0.2", dados)[0]
                self.assertTrue(self._ate(lambda: self._fechou(s)))
                self.assertTrue(self._ate(lambda: not conexoes._abertas), "a conta volta a zero")

    def test_o_que_demora_no_sistema_e_o_envio_devagar_terminam(self):
        self.assertEqual(self._pedir(caminho="/demorado"), 200)          # três vezes o prazo, mas quem demora é o sistema
        s = self._abrir(1, "127.0.0.2", b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 8\r\n\r\n")[0]
        for _ in range(8):                          # o envio inteiro passa do prazo, mas nunca fica parado
            time.sleep(0.2)
            s.sendall(b"a")
        s.settimeout(5)
        self.assertTrue(s.recv(200).startswith(b"HTTP/1.1 200"))


if __name__ == "__main__":
    unittest.main()
