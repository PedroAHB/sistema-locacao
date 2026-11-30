"""Testes do MEL-11 (revisão geral das telas de 10/11/2026): quem entra no sistema depois de a sessão vencer volta para a tela que estava abrindo, e não para o Dashboard.

No achado, a sessão vencida mandava para a entrada e, depois do login, para a tela inicial. Agora o endereço do login leva a tela que a pessoa queria (`/login?volta=...`) e o login
manda para ela. Como o endereço de volta vem de fora (da barra de endereço, de um formulário), ele é conferido nos dois pontos e NUNCA pode apontar para outro site.

O que se trava aqui:
- `destino_depois_do_login` só aceita endereço deste sistema, com uma barra só, e uma tela de trabalho (nunca o login, a saída, /static, endereços .json, "//site", "http://", barra
  invertida, quebra de linha, espaço, texto grande demais);
- `endereco_do_login`: quem ABRE uma tela (navegador) leva a volta, sem as mensagens antigas e com a consulta; quem manda um formulário leva a tela do Referer (só deste servidor); consulta
  em segundo plano, tela inicial, formulário sem Referer ou com Referer de outro site vão para o "/login" puro (como antes);
- a tela de login guarda a volta num campo escondido (e avisa a pessoa) só quando ela é segura; o login manda para ela; senha errada e bloqueio não perdem a volta; uma volta insegura
  vira a tela inicial; sem volta nada muda;
- o caminho inteiro, como no navegador: abrir a tela sem sessão, entrar pelo formulário que veio, cair na tela pedida.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_voltar_para_a_tela_depois_de_entrar
"""
import http.client
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.requests import Request

from app import auth
from app.seguranca import LIMITE_DO_ENDERECO_DE_VOLTA, destino_depois_do_login, endereco_do_login
from tests.ajuda_servidor import BaseComServidor

SENHA_ADMIN = "senha-so-de-teste-1"
NAVEGACAO = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html,application/xhtml+xml"}
SEM_COOKIE = {"Cookie": ""}


def _pedido(metodo="GET", caminho="/clientes", consulta="", cabecalhos=None):
    """Um pedido do Starlette montado à mão, para conferir endereco_do_login sem subir o sistema."""
    cab = {"host": "10.0.0.5:8740", **{k.lower(): v for k, v in (cabecalhos or {}).items()}}
    return Request({"type": "http", "method": metodo, "path": caminho, "raw_path": caminho.encode(), "query_string": consulta.encode(), "headers": [(k.encode(), v.encode()) for k, v in cab.items()]})


def _volta_de(local):
    """O que vai em ?volta= de um endereço de login, já decodificado (None se o endereço não leva volta)."""
    consulta = parse_qs(urlsplit(local).query)
    return consulta["volta"][0] if "volta" in consulta else None


class TestDestinoDepoisDoLogin(unittest.TestCase):
    def test_aceita_telas_deste_sistema(self):
        for endereco in ("/clientes", "/clientes?q=a%20b&pagina=2", "/locacoes/12", "/locacoes/12/relatorio/novo?tipo=devolucao_total", "/financeiro?tab=receber&status_receber=vencido",
                         "/relatorios/devolucoes-vencidas?formato=csv", "/config/atividade", "/a-b_c.d~e", "/x?a=1&b=2;c=3"):
            self.assertEqual(destino_depois_do_login(endereco), endereco, endereco)

    def test_recusa_endereco_de_outro_site(self):
        for endereco in ("//evil.com", "//evil.com/clientes", "http://evil.com", "https://evil.com/clientes", "HTTP://evil.com", "javascript:alert(1)", "data:text/html,x", "evil.com", "ftp://x/y",
                         "/\\evil.com", "\\\\evil.com", "/\\/evil.com", "///evil.com"):
            self.assertEqual(destino_depois_do_login(endereco), "", endereco)

    def test_recusa_o_que_nao_e_tela_de_trabalho(self):
        for endereco in ("/", "/login", "/login?erro=1", "/login/qualquer", "/logout", "/static/css/style.css", "/relogio.json", "/clientes/documento-repetido.json?documento=1"):
            self.assertEqual(destino_depois_do_login(endereco), "", endereco)

    def test_recusa_caractere_que_nao_e_de_endereco(self):
        for endereco in ("/a\r\nSet-Cookie: x=1", "/a\nb", "/a b", "/a\tb", "/a\x00b", "/clientes?q=<script>", "/a\"b", "/a'b\"", "/a#b", "/João", "/a|b", "/a{b}", "/a`b", "/a^b", "/a‮b"):
            self.assertEqual(destino_depois_do_login(endereco), "", repr(endereco))

    def test_recusa_vazio_e_o_que_nao_e_texto(self):
        for valor in ("", None, 5, b"/clientes", ["/clientes"], {"a": 1}, object()):
            self.assertEqual(destino_depois_do_login(valor), "", repr(valor))

    def test_o_limite_de_tamanho(self):
        no_limite = "/" + "a" * (LIMITE_DO_ENDERECO_DE_VOLTA - 1)
        self.assertEqual(destino_depois_do_login(no_limite), no_limite)
        self.assertEqual(destino_depois_do_login(no_limite + "a"), "")


class TestEnderecoDoLogin(unittest.TestCase):
    def test_quem_abre_uma_tela_leva_a_volta(self):
        r = _pedido("GET", "/locacoes/12", "aba=pagamentos", NAVEGACAO)
        self.assertEqual(_volta_de(endereco_do_login(r)), "/locacoes/12?aba=pagamentos")
        self.assertTrue(endereco_do_login(r).startswith("/login?volta="))

    def test_a_volta_vai_escrita_de_novo_e_passa_na_conferencia(self):
        r = _pedido("GET", "/clientes", "q=Jo%C3%A3o+da+Silva&pagina=2&filtro=", NAVEGACAO)
        volta = _volta_de(endereco_do_login(r))
        self.assertEqual(volta, "/clientes?q=Jo%C3%A3o+da+Silva&pagina=2&filtro=")
        self.assertEqual(destino_depois_do_login(volta), volta)

    def test_as_mensagens_antigas_nao_voltam(self):
        r = _pedido("GET", "/clientes", "msg=Cliente+salvo&tipo=success&sig=abc&q=ana", NAVEGACAO)
        self.assertEqual(_volta_de(endereco_do_login(r)), "/clientes?q=ana")
        r = _pedido("GET", "/clientes", "msg=Salvo&tipo=success&sig=abc", NAVEGACAO)
        self.assertEqual(_volta_de(endereco_do_login(r)), "/clientes")

    def test_consulta_em_segundo_plano_nao_leva_volta(self):
        for cabecalhos in ({}, {"Accept": "*/*"}, {"Sec-Fetch-Mode": "cors", "Accept": "*/*"}, {"Sec-Fetch-Mode": "no-cors"}, {"Sec-Fetch-Mode": "same-origin"},
                           {"Accept": "application/json"}, {"Sec-Fetch-Mode": "cors", "Accept": "text/html"}):
            self.assertEqual(endereco_do_login(_pedido("GET", "/financeiro", "tab=receber", cabecalhos)), "/login", cabecalhos)

    def test_sem_o_aviso_do_navegador_vale_o_accept_de_pagina(self):
        self.assertEqual(_volta_de(endereco_do_login(_pedido("GET", "/clientes", "", {"Accept": "text/html,application/xhtml+xml"}))), "/clientes")
        self.assertIsNone(_volta_de(endereco_do_login(_pedido("GET", "/clientes", "", {"Accept": "application/json"}))))

    def test_tela_inicial_e_telas_que_nao_voltam_ficam_sem_volta(self):
        for caminho in ("/", "/logout", "/relogio.json", "/login/x"):
            self.assertEqual(endereco_do_login(_pedido("GET", caminho, "", NAVEGACAO)), "/login", caminho)

    def test_endereco_de_outro_site_no_caminho_nao_vira_volta(self):
        for caminho in ("//evil.com", "//evil.com/clientes", "/\\evil.com", "/a b"):
            volta = _volta_de(endereco_do_login(_pedido("GET", caminho, "", NAVEGACAO)))
            self.assertEqual(destino_depois_do_login(volta or ""), volta or "", caminho)       # o que sair daqui é sempre um endereço seguro (ou nada)
            self.assertFalse((volta or "").startswith("//"), caminho)

    def test_formulario_volta_para_a_tela_do_referer_do_mesmo_servidor(self):
        r = _pedido("POST", "/locacoes/12/excluir", "", {"Referer": "http://10.0.0.5:8740/locacoes/12?aba=x&msg=Antigo&tipo=success&sig=1", "Origin": "http://10.0.0.5:8740"})
        self.assertEqual(_volta_de(endereco_do_login(r)), "/locacoes/12?aba=x")

    def test_formulario_sem_referer_ou_com_referer_de_outro_site_fica_sem_volta(self):
        self.assertEqual(endereco_do_login(_pedido("POST", "/locacoes/12/excluir", "", {})), "/login")
        self.assertEqual(endereco_do_login(_pedido("POST", "/locacoes/12/excluir", "", {"Referer": "http://evil.example/locacoes/12"})), "/login")
        self.assertEqual(endereco_do_login(_pedido("POST", "/locacoes/12/excluir", "", {"Referer": "/locacoes/12"})), "/login")         # sem endereço do servidor, não dá para saber que é o mesmo
        self.assertEqual(endereco_do_login(_pedido("POST", "/x", "", {"Referer": "http://10.0.0.5:8740/"})), "/login")                   # o Referer é a tela inicial
        self.assertEqual(endereco_do_login(_pedido("POST", "/x", "", {"Referer": "http://10.0.0.5:8740/login?erro=1"})), "/login")       # o Referer é o próprio login

    def test_o_referer_do_mesmo_servidor_com_endereco_torto_nao_vira_volta(self):
        for referer in ("http://10.0.0.5:8740//evil.com/x", "http://10.0.0.5:8740/\\evil.com"):
            volta = _volta_de(endereco_do_login(_pedido("POST", "/x", "", {"Referer": referer})))
            self.assertEqual(destino_depois_do_login(volta or ""), volta or "", referer)

    def test_outros_metodos_seguem_a_regra_do_formulario(self):
        for metodo in ("PUT", "DELETE", "PATCH"):
            self.assertEqual(_volta_de(endereco_do_login(_pedido(metodo, "/x", "", {"Referer": "http://10.0.0.5:8740/clientes"}))), "/clientes", metodo)
        self.assertEqual(endereco_do_login(_pedido("HEAD", "/clientes", "", NAVEGACAO)), "/login")


class _Base(BaseComServidor):
    def setUp(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)
        self._sql("UPDATE usuarios SET ativo=1")

    def _http(self, metodo, caminho, dados=None, cabecalhos=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            cab = dict(cabecalhos or {})
            corpo = None
            if dados is not None:
                corpo = urlencode(dados)
                cab["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cab)
            r = conn.getresponse()
            return r.status, r.getheader("Location") or "", r.read().decode("utf-8", "replace"), r.getheader("Set-Cookie") or ""
        finally:
            conn.close()

    def _entrar(self, volta=None, senha=SENHA_ADMIN, usuario="admin"):
        dados = {"nome_usuario": usuario, "senha": senha}
        if volta is not None:
            dados["volta"] = volta
        return self._http("POST", "/login", dados, SEM_COOKIE)


class TestSemSessaoNoSistema(_Base):
    def test_abrir_uma_tela_sem_sessao_leva_ao_login_com_a_volta(self):
        status, local, _, _ = self._http("GET", "/clientes?q=ana&pagina=2", cabecalhos={**NAVEGACAO, **SEM_COOKIE})
        self.assertEqual(status, 303)
        self.assertEqual(local, "/login?volta=%2Fclientes%3Fq%3Dana%26pagina%3D2")

    def test_sessao_vencida_e_o_mesmo_que_sem_sessao(self):
        status, local, _, _ = self._http("GET", "/financeiro?tab=receber", cabecalhos={**NAVEGACAO, "Cookie": "locacao_sessao=token-que-nao-existe-mais"})
        self.assertEqual((status, _volta_de(local)), (303, "/financeiro?tab=receber"))

    def test_consulta_em_segundo_plano_continua_indo_para_o_login_puro(self):
        for cabecalhos in ({}, {"Accept": "*/*", "Sec-Fetch-Mode": "cors"}, {"Accept": "application/json"}):
            self.assertEqual(self._http("GET", "/clientes", cabecalhos={**cabecalhos, **SEM_COOKIE})[:2], (303, "/login"), cabecalhos)
        self.assertEqual(self._http("GET", "/relogio.json", cabecalhos={**NAVEGACAO, **SEM_COOKIE})[:2], (303, "/login"))

    def test_a_tela_inicial_vai_para_o_login_puro(self):
        self.assertEqual(self._http("GET", "/", cabecalhos={**NAVEGACAO, **SEM_COOKIE})[:2], (303, "/login"))

    def test_formulario_sem_sessao_volta_para_a_tela_do_referer(self):
        status, local, _, _ = self._http("POST", "/clientes/1/excluir", {}, {"Referer": f"http://127.0.0.1:{self.porta}/clientes/1?msg=Antigo", "Origin": f"http://127.0.0.1:{self.porta}", **SEM_COOKIE})
        self.assertEqual((status, _volta_de(local)), (303, "/clientes/1"))
        status, local, _, _ = self._http("POST", "/clientes/1/excluir", {}, SEM_COOKIE)
        self.assertEqual((status, local), (303, "/login"))

    def test_o_login_e_o_saude_continuam_abrindo_sem_sessao(self):
        self.assertEqual(self._http("GET", "/login", cabecalhos={**NAVEGACAO, **SEM_COOKIE})[0], 200)
        self.assertEqual(self._http("GET", "/saude", cabecalhos={**NAVEGACAO, **SEM_COOKIE})[0], 200)


class TestTelaDeLoginEEntrada(_Base):
    def test_a_tela_de_login_guarda_a_volta_e_avisa(self):
        corpo = self._http("GET", "/login?volta=%2Fclientes%3Fq%3Dana", cabecalhos=SEM_COOKIE)[2]
        self.assertIn('<input type="hidden" name="volta" value="/clientes?q=ana">', corpo)
        self.assertIn('id="aviso-volta"', corpo)
        self.assertIn("Depois de entrar, você volta para a tela que estava abrindo.", corpo)

    def test_a_tela_de_login_nao_guarda_volta_insegura(self):
        for volta in ("//evil.com", "http://evil.com", "/login", "/logout", "javascript:alert(1)", "/a\r\nb", "", "/\\evil.com"):
            corpo = self._http("GET", f"/login?volta={quote(volta, safe='')}", cabecalhos=SEM_COOKIE)[2]
            self.assertNotIn('name="volta"', corpo, volta)
            self.assertNotIn("aviso-volta", corpo, volta)

    def test_a_volta_com_aspas_nao_escapa_do_campo(self):
        corpo = self._http("GET", "/login?volta=%2Fa%22%3E%3Cscript%3Ex", cabecalhos=SEM_COOKIE)[2]
        self.assertNotIn("<script>x", corpo)
        self.assertNotIn('name="volta"', corpo)           # nem passa na conferência (aspas, < e > não são de endereço)

    def test_sem_volta_a_tela_de_login_e_a_de_sempre(self):
        corpo = self._http("GET", "/login", cabecalhos=SEM_COOKIE)[2]
        self.assertNotIn('name="volta"', corpo)
        self.assertNotIn("aviso-volta", corpo)
        self.assertIn("Entre com seu usuário e senha", corpo)

    def test_entrar_leva_para_a_tela_pedida(self):
        status, local, _, cookie = self._entrar("/clientes?q=ana&pagina=2")
        self.assertEqual((status, local), (303, "/clientes?q=ana&pagina=2"))
        self.assertIn("locacao_sessao=", cookie)

    def test_entrar_sem_volta_leva_a_tela_inicial(self):
        self.assertEqual(self._entrar()[:2], (303, "/"))
        self.assertEqual(self._entrar("")[:2], (303, "/"))

    def test_entrar_com_volta_insegura_leva_a_tela_inicial(self):
        for volta in ("//evil.com", "//evil.com/clientes", "http://evil.com", "https://evil.com/x", "javascript:alert(1)", "/\\evil.com", "/login", "/logout", "evil.com", "/a b", "/static/x"):
            status, local, _, cookie = self._entrar(volta)
            self.assertEqual((status, local), (303, "/"), volta)
            self.assertIn("locacao_sessao=", cookie)                                    # entrou, só não vai para a tela pedida

    def test_quebra_de_linha_codificada_no_endereco_continua_codificada(self):
        """"%0d%0a" escrito como texto é só um endereço estranho (404 na certa); o que nunca pode sair é a quebra de linha de verdade no cabeçalho Location."""
        status, local, _, _ = self._entrar("/a%0d%0aSet-Cookie:x")
        self.assertEqual(status, 303)
        self.assertNotIn("\r", local)
        self.assertNotIn("\n", local)
        status, local, _, cookie = self._entrar("/a\r\nSet-Cookie: x=1")           # a quebra de linha de verdade já é barrada em qualquer campo de uma linha só: o formulário inteiro é recusado
        self.assertEqual((status, local, cookie), (303, "/login?erro=1", ""))

    def test_senha_errada_nao_perde_a_volta(self):
        status, local, _, cookie = self._entrar("/clientes?q=ana", senha="senha-errada")
        self.assertEqual((status, cookie), (303, ""))
        self.assertEqual(local, "/login?erro=1&volta=%2Fclientes%3Fq%3Dana")
        self.assertEqual(_volta_de(local), "/clientes?q=ana")

    def test_senha_errada_com_volta_insegura_nao_leva_a_volta(self):
        self.assertEqual(self._entrar("//evil.com", senha="senha-errada")[1], "/login?erro=1")

    def test_senha_errada_sem_volta_continua_igual(self):
        self.assertEqual(self._entrar(senha="senha-errada")[1], "/login?erro=1")

    def test_bloqueio_nao_perde_a_volta(self):
        for _ in range(5):
            self._entrar(senha="senha-errada")
        local = self._entrar("/financeiro?tab=receber")[1]
        self.assertRegex(local, r"^/login\?erro=bloqueado&espera=\d+&volta=%2Ffinanceiro%3Ftab%3Dreceber$")
        self.assertEqual(_volta_de(local), "/financeiro?tab=receber")

    def test_a_volta_que_chegou_pelo_login_errado_ainda_leva_a_tela_certa(self):
        _, local, _, _ = self._entrar("/clientes?q=ana", senha="senha-errada")
        corpo = self._http("GET", local, cabecalhos=SEM_COOKIE)[2]
        self.assertIn("Usuário ou senha incorretos.", corpo)
        self.assertIn('<input type="hidden" name="volta" value="/clientes?q=ana">', corpo)
        self.assertEqual(self._entrar(unquote(re.search(r'name="volta" value="([^"]*)"', corpo).group(1)))[1], "/clientes?q=ana")


class TestOCaminhoInteiro(_Base):
    def test_sessao_vencida_login_e_a_tela_pedida(self):
        """Como no navegador: abre uma tela sem sessão, cai no login, entra pelo formulário que veio e abre a tela que queria."""
        status, local, _, _ = self._http("GET", "/clientes?q=ana", cabecalhos={**NAVEGACAO, "Cookie": "locacao_sessao=sessao-vencida"})
        self.assertEqual(status, 303)
        _, _, pagina, _ = self._http("GET", local, cabecalhos=SEM_COOKIE)                              # a tela de login que o navegador abre
        volta = re.search(r'name="volta" value="([^"]*)"', pagina).group(1).replace("&amp;", "&")
        status, destino, _, cookie = self._entrar(volta)
        self.assertEqual((status, destino), (303, "/clientes?q=ana"))
        token = re.search(r"locacao_sessao=([^;]+)", cookie).group(1)
        status, _, corpo, _ = self._http("GET", destino, cabecalhos={"Cookie": f"locacao_sessao={token}"})
        self.assertEqual(status, 200)
        self.assertIn("Clientes", corpo)

    def test_a_tela_pedida_com_numero_de_registro(self):
        loc = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional) VALUES (?, 'sistema', 'aberto') RETURNING id", self._cliente())[0][0]
        _, local, _, _ = self._http("GET", f"/locacoes/{loc}", cabecalhos={**NAVEGACAO, **SEM_COOKIE})
        self.assertEqual(_volta_de(local), f"/locacoes/{loc}")
        destino = self._entrar(_volta_de(local))[1]
        self.assertEqual(destino, f"/locacoes/{loc}")


if __name__ == "__main__":
    unittest.main()
