"""PAD-11 da análise do frontend de 16/11/2026: o endereço de tela que não existe volta para a tela inicial COM um aviso amarelo.

Antes: `/esta-tela-nao-existe` respondia com um desvio (307) para `/`, sem mensagem: quem digitava ou colava um endereço errado não entendia por que caíra na tela inicial. O mesmo desvio
escondia o erro de um arquivo que falta (um script ou uma imagem que sumisse abria o Dashboard no lugar dele) e de um POST que não existe.
Escolha do dono (18/11/2026, entre quatro): tela inicial com aviso AMARELO ("Essa tela não existe. Você está na tela inicial."), e arquivo que falta dá 404 de verdade.
Um cliente ou contrato que não existe é outra coisa: cada rota o recusa com o "não encontrado" dela, e isso não mudou.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_endereco_que_nao_existe
"""
import http.client
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import main as main_mod
from tests.ajuda_servidor import BaseComServidor

MENSAGEM = "Essa tela não existe. Você está na tela inicial."


class TestEnderecoDeTelaQueNaoExiste(BaseComServidor):
    ENDERECOS = ("/nao-existe", "/clientez", "/clientes/abc/def/ghi", "/locacoes/1/nada", "/relatorios/nada?formato=csv", "/manutencao/nada/")

    def test_a_mensagem_e_a_combinada(self):
        self.assertEqual(main_mod.MENSAGEM_DE_TELA_QUE_NAO_EXISTE, MENSAGEM)

    def test_volta_para_a_tela_inicial_com_aviso_amarelo(self):
        for caminho in self.ENDERECOS:
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, "/", "warning", MENSAGEM))

    def test_a_tela_inicial_mostra_o_aviso_amarelo(self):
        r = self._pedido("GET", "/clientez")
        tela = self._pedido("GET", r.local)
        self.assertEqual(tela.status, 200)
        self.assertIn('class="flash warning"', tela.corpo)
        self.assertIn(MENSAGEM, tela.corpo)

    def test_o_aviso_e_assinado_um_aviso_forjado_nao_aparece(self):
        tela = self._pedido("GET", "/?msg=Essa+tela+n%C3%A3o+existe.&tipo=warning")
        self.assertEqual(tela.status, 200)
        self.assertNotIn("Essa tela não existe", tela.corpo)

    def test_arquivo_que_falta_da_404_de_verdade_e_nao_abre_a_tela_inicial(self):
        for caminho in ("/static/css/nao-existe.css", "/static/js/nao-existe.js", "/static/img/nao-existe.png", "/favicon.ico", "/nao-existe.json", "/relatorios/nada.csv"):
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.local), (404, ""))
                self.assertEqual(r.corpo, "Não encontrado.")

    def test_pedido_que_nao_e_de_tela_nao_vira_desvio(self):
        r = self._pedido("POST", "/nao-existe", {})
        self.assertEqual((r.status, r.local), (404, ""))

    def test_sem_login_o_endereco_errado_continua_indo_para_o_login(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/clientez")
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, (r.getheader("Location") or "").split("?")[0]), (303, "/login"))
        finally:
            conn.close()

    def test_o_nao_encontrado_de_cliente_e_de_contrato_nao_mudou(self):
        r = self._pedido("GET", "/clientes/abc")                                    # a rota existe e o número é inválido: o "Registro não encontrado." de sempre, não este aviso
        self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, "/clientes", "danger", "Registro não encontrado."))
        r = self._pedido("GET", "/clientes/99999999")
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/clientes", "danger"))
        self.assertIn("não encontrado", r.msg)
        r = self._pedido("GET", "/locacoes/99999999")
        self.assertEqual((r.status, r.tipo), (303, "danger"))

    def test_as_telas_que_existem_continuam_abrindo(self):
        for caminho in ("/", "/clientes", "/locacoes", "/equipamentos", "/financeiro", "/static/css/style.css", "/saude"):
            with self.subTest(caminho=caminho):
                self.assertEqual(self._pedido("GET", caminho).status, 200)


class TestQuemContaComoPedidoDeTela(unittest.TestCase):
    """A regra, sem subir o sistema: só GET/HEAD, fora de /static e sem extensão no fim do endereço."""

    class _Pedido:
        def __init__(self, metodo, caminho):
            self.method = metodo
            self.url = type("U", (), {"path": caminho})()

    def test_a_regra(self):
        casos = {("GET", "/clientez"): True, ("HEAD", "/clientez"): True, ("GET", "/a/b/c"): True, ("GET", "/x/"): True, ("GET", "/"): True,
                 ("POST", "/clientez"): False, ("PUT", "/x"): False, ("GET", "/static/css/x.css"): False, ("GET", "/static/qualquer"): False, ("GET", "/favicon.ico"): False,
                 ("GET", "/clientes/x.json"): False, ("GET", "/relatorios/y.csv"): False, ("GET", "/arquivo.v2/pagina"): True}
        for (metodo, caminho), esperado in casos.items():
            with self.subTest(metodo=metodo, caminho=caminho):
                self.assertEqual(main_mod._e_pedido_de_tela(self._Pedido(metodo, caminho)), esperado)


if __name__ == "__main__":
    unittest.main()
