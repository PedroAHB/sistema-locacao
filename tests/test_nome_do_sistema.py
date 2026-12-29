"""O sistema só responde quando é chamado pelo endereço da rede, pelo nome do computador ou por "localhost". O nome de um site da internet que aponta para o computador do sistema é
recusado antes do login: senão a página desse site, aberta por alguém da rede, falaria com o sistema como se fosse a própria tela (o Origin dela é igual ao Host)."""
import unittest
from unittest import mock

from starlette.requests import Request

from app import main, seguranca
from tests.ajuda_servidor import BaseComServidor

DA_REDE = ("127.0.0.1:8080", "localhost:8080", "LOCALHOST", "192.168.1.42:8080", "10.0.0.5", "172.16.3.4:80", "169.254.10.1:8080", "[::1]:8080", "[fe80::1]:8080",
           "PC-DA-LOJA:8080", "pc_da_loja", "Balcão:8080", "pc-da-loja.local:8080", "testserver")
DE_FORA = ("site-qualquer.com:8080", "192.168.1.42.site-qualquer.com:8080", "localhost.site-qualquer.com", "pc-da-loja.local.site-qualquer.com", "site-qualquer.com.", "8.8.8.8:8080",
           "[2001:4860:4860::8888]:8080", "[::1", "", "127.0.0.1@site-qualquer.com", "site-qualquer.local.com")


def _pedido(host):
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": [] if host is None else [(b"host", host.encode("latin-1"))]})


class NomeDoSistema(BaseComServidor):
    def test_os_nomes_da_rede_passam_e_os_da_internet_nao(self):
        for host in DA_REDE:
            self.assertFalse(seguranca.chamado_por_nome_de_fora(_pedido(host)), host)
        for host in DE_FORA:
            self.assertTrue(seguranca.chamado_por_nome_de_fora(_pedido(host)), host)
        self.assertFalse(seguranca.chamado_por_nome_de_fora(_pedido(None)), "sem o cabeçalho não é um navegador")

    def test_um_apelido_com_ponto_pode_ser_liberado(self):
        with mock.patch.object(seguranca, "APELIDOS_DO_COMPUTADOR", ("Locacao.MinhaEmpresa.lan",)):
            self.assertFalse(seguranca.chamado_por_nome_de_fora(_pedido("locacao.minhaempresa.lan:8080")))
            self.assertTrue(seguranca.chamado_por_nome_de_fora(_pedido("outro.minhaempresa.lan:8080")))

    def test_com_o_sistema_aberto_para_fora_da_rede_o_endereco_em_numeros_passa(self):
        with mock.patch.object(seguranca, "SO_REDE_LOCAL", False):
            self.assertFalse(seguranca.chamado_por_nome_de_fora(_pedido("8.8.8.8:8080")))
            self.assertTrue(seguranca.chamado_por_nome_de_fora(_pedido("site-qualquer.com")), "o nome continua precisando ser liberado")

    def test_o_site_de_fora_nao_chega_nem_ao_login(self):
        main._ENDERECOS_DE_FORA_JA_AVISADOS.clear()
        fora = {"Host": f"site-qualquer.com:{self.porta}", "Origin": f"http://site-qualquer.com:{self.porta}"}
        with self.assertLogs(main.logger, "WARNING") as avisos:
            for metodo, caminho, dados in (("GET", "/login", None), ("POST", "/login", {"nome_usuario": "x", "senha": "y"}), ("GET", "/clientes", None), ("GET", "/saude", None),
                                           ("POST", "/fornecedores/novo", {"razao_social": "Fornecedor de fora"})):
                with self.subTest(caminho, metodo=metodo):
                    r = self._pedido(metodo, caminho, dados, fora)
                    self.assertEqual(r.status, 403)
                    self.assertIn("Endereço não reconhecido", r.corpo)
        self.assertEqual(sum("site-qualquer.com" in a for a in avisos.output), 1, "um aviso só por nome")
        self.assertEqual(self._um("SELECT COUNT(*) FROM fornecedores WHERE razao_social='Fornecedor de fora'"), 0)

    def test_pelo_nome_do_computador_tudo_funciona(self):
        for nome in ("PC-DA-LOJA", "192.168.1.42", "localhost"):
            with self.subTest(nome):
                eu = {"Host": f"{nome}:{self.porta}", "Origin": f"http://{nome}:{self.porta}"}
                self.assertEqual(self._pedido("GET", "/clientes", None, eu).status, 200)
                self.assertEqual(self._pedido("POST", "/fornecedores/novo", {"razao_social": f"Fornecedor {nome}"}, eu).status, 303)
                self.assertEqual(self._um("SELECT COUNT(*) FROM fornecedores WHERE razao_social=?", f"Fornecedor {nome}"), 1)


if __name__ == "__main__":
    unittest.main()
