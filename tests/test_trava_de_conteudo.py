"""Testes: a trava de conteúdo do navegador (CSP) — app/seguranca.py (a política e o modo) e app/routers/csp.py (onde chegam os avisos).

A política diz ao navegador: só executar JavaScript que vem do próprio sistema, só carregar imagem, fonte e dado do próprio sistema, só mandar formulário para o
próprio sistema. Para isso valer, as telas não podem ter script, estilo de bloco, atributo de evento nem endereço `javascript:` dentro delas (as travas aqui conferem
isso), e o JavaScript não pode montar código de texto (`eval`). O estilo escrito dentro de um elemento (`style="..."`) continua aceito, de propósito.

O modo (MODO_DA_CSP) começa em "observar": o navegador não bloqueia nada, só avisa o que bloquearia, e o aviso vira uma linha [CSP] no registro. Trocar para
"bloquear" é uma palavra em app/seguranca.py.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_trava_de_conteudo
"""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.seguranca as seguranca
from app.routers import csp as csp_router
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
TELAS = RAIZ / "app" / "templates"
JS = RAIZ / "app" / "static" / "js"
CSS = RAIZ / "app" / "static" / "css"


def _diretivas():
    return {d.split(" ", 1)[0]: (d.split(" ", 1)[1] if " " in d else "") for d in seguranca.POLITICA_DE_CONTEUDO.split("; ")}


class TestPoliticaDeConteudo(unittest.TestCase):
    def test_programa_so_do_proprio_sistema(self):
        d = _diretivas()
        self.assertEqual(d["script-src"], "'self'")
        self.assertEqual(d["default-src"], "'self'")
        self.assertEqual(d["object-src"], "'none'")
        self.assertEqual(d["base-uri"], "'self'")
        self.assertEqual(d["form-action"], "'self'")

    def test_nada_de_unsafe_inline_ou_eval_nos_programas_nem_site_de_fora(self):
        d = _diretivas()
        for diretiva in ("default-src", "script-src", "style-src", "connect-src", "font-src"):
            self.assertNotIn("unsafe", d[diretiva], diretiva)
            self.assertNotRegex(d[diretiva], r"https?:|\*", diretiva)
        self.assertEqual(d["style-src-attr"], "'unsafe-inline'")      # só o estilo escrito dentro de um elemento
        self.assertEqual(d["img-src"], "'self' data:")                 # o data: é dos ícones dentro do style.css

    def test_os_avisos_vao_para_o_proprio_sistema(self):
        self.assertEqual(_diretivas()["report-uri"], "/csp-relatorio")

    def test_o_modo_e_um_dos_tres(self):
        self.assertIn(seguranca.MODO_DA_CSP, {"observar", "bloquear", "desligada"})


class TestCabecalhosPorModo(unittest.TestCase):
    def _em(self, modo):
        with mock.patch.object(seguranca, "MODO_DA_CSP", modo):
            return seguranca.cabecalhos_da_resposta()

    def test_observar_so_avisa_e_nao_bloqueia(self):
        c = self._em("observar")
        self.assertEqual(c["Content-Security-Policy"], "frame-ancestors 'none'")
        self.assertEqual(c["Content-Security-Policy-Report-Only"], seguranca.POLITICA_DE_CONTEUDO)
        self.assertNotIn("frame-ancestors", c["Content-Security-Policy-Report-Only"])      # nos avisos esta diretiva não vale

    def test_bloquear_poe_a_politica_inteira_no_cabecalho_que_bloqueia(self):
        c = self._em("bloquear")
        self.assertEqual(c["Content-Security-Policy"], "frame-ancestors 'none'; " + seguranca.POLITICA_DE_CONTEUDO)
        self.assertNotIn("Content-Security-Policy-Report-Only", c)

    def test_desligada_deixa_so_a_moldura(self):
        c = self._em("desligada")
        self.assertEqual(c["Content-Security-Policy"], "frame-ancestors 'none'")
        self.assertNotIn("Content-Security-Policy-Report-Only", c)

    def test_os_cabecalhos_fixos_saem_em_todos_os_modos(self):
        for modo in ("observar", "bloquear", "desligada"):
            c = self._em(modo)
            for nome, valor in seguranca.CABECALHOS_FIXOS.items():
                self.assertEqual(c[nome], valor, f"{modo}: {nome}")
            self.assertEqual(c["X-Frame-Options"], "DENY")


class TestTelasCompativeisComATrava(unittest.TestCase):
    def test_nenhuma_tela_tem_bloco_de_estilo(self):
        """Um <style> dentro da tela seria bloqueado: o CSS de uma tela fica em app/static/css/ (style.css, login.css, erro.css)."""
        com_bloco = [t.name for t in TELAS.glob("*.html") if re.search(r"<style\b", t.read_text(encoding="utf-8"))]
        self.assertEqual(com_bloco, [])

    def test_nenhuma_tela_tem_script_atributo_de_evento_ou_endereco_javascript(self):
        problemas = []
        for tela in TELAS.glob("*.html"):
            texto = tela.read_text(encoding="utf-8")
            for tag in re.findall(r"<script\b[^>]*>", texto):
                if "src=" not in tag and 'type="application/json"' not in tag:
                    problemas.append(f"{tela.name}: script dentro da tela")
            if re.search(r"\son[a-z]+\s*=\s*[\"']", texto):
                problemas.append(f"{tela.name}: atributo de evento (onclick...)")
            if re.search(r"(?:href|src|action|formaction)\s*=\s*[\"']\s*javascript:", texto, re.I):
                problemas.append(f"{tela.name}: endereço javascript:")
        self.assertEqual(problemas, [])

    def test_o_javascript_nao_monta_codigo_de_texto(self):
        problemas = []
        for js in JS.glob("*.js"):
            texto = js.read_text(encoding="utf-8")
            for padrao, rotulo in ((r"\beval\s*\(", "eval"), (r"\bnew\s+Function\b", "new Function"), (r"\bdocument\.write\s*\(", "document.write"),
                                   (r"set(?:Timeout|Interval)\s*\(\s*[\"'`]", "setTimeout/setInterval com texto")):
                if re.search(padrao, texto):
                    problemas.append(f"{js.name}: {rotulo}")
        self.assertEqual(problemas, [])

    def test_nenhum_endereco_de_outro_site_nas_telas_nos_scripts_e_no_css(self):
        """Tudo o que a tela carrega vem do próprio sistema (a política não abre exceção para site nenhum). O endereço do desenho de ícones (w3.org/2000/svg) não é um pedido."""
        achados = []
        for pasta, padrao in ((TELAS, "*.html"), (JS, "*.js"), (CSS, "*.css")):
            for arquivo in pasta.glob(padrao):
                for numero, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), 1):
                    if re.search(r"https?://", linha.replace("http://www.w3.org/2000/svg", "")) and not re.match(r"\s*(//|\*|/\*)", linha):
                        achados.append(f"{arquivo.name}:{numero}")
        self.assertEqual(achados, [])

    def test_os_estilos_tirados_das_telas_foram_para_arquivos_ligados_a_elas(self):
        self.assertIn('href="/static/css/login.css"', (TELAS / "login.html").read_text(encoding="utf-8"))
        self.assertIn('href="/static/css/erro.css"', (TELAS / "erro.html").read_text(encoding="utf-8"))
        self.assertIn(".login-card", (CSS / "login.css").read_text(encoding="utf-8"))
        self.assertIn(".erro-card", (CSS / "erro.css").read_text(encoding="utf-8"))
        self.assertIn("#tabela-itens.tipo-remessa .col-remessa", (CSS / "style.css").read_text(encoding="utf-8"))


class TestAvisosDaTravaNoServidor(BaseComServidor):
    RELATORIO = {"csp-report": {"document-uri": "http://127.0.0.1:8740/clientes/7?q=Maria+Silva&msg=Oi&sig=abc", "effective-directive": "script-src-elem", "blocked-uri": "inline",
                                "source-file": "http://127.0.0.1:8740/static/js/x.js?v=3", "line-number": 12}}

    def setUp(self):
        csp_router._ja_avisados.clear()
        csp_router._instantes.clear()
        self.addCleanup(csp_router._ja_avisados.clear)
        self.addCleanup(csp_router._instantes.clear)

    def _enviar(self, relatorio, cookie=True, corpo=None):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            cabecalhos = {"Content-Type": "application/csp-report", "Origin": f"http://127.0.0.1:{self.porta}"}
            if cookie:
                cabecalhos["Cookie"] = f"locacao_sessao={self.token}"
            conn.request("POST", "/csp-relatorio", body=corpo if corpo is not None else json.dumps(relatorio).encode("utf-8"), headers=cabecalhos)
            r = conn.getresponse()
            r.read()
            return r.status, r.getheader("Location")
        finally:
            conn.close()

    def test_o_aviso_vira_uma_linha_csp_sem_a_consulta_do_endereco(self):
        with self.assertLogs("locacao", level="WARNING") as registro:
            self.assertEqual(self._enviar(self.RELATORIO)[0], 204)
        (linha,) = [l for l in registro.output if "[CSP]" in l]
        self.assertIn("script-src-elem", linha)
        self.assertIn("http://127.0.0.1:8740/clientes/7", linha)
        self.assertIn("linha 12", linha)
        for segredo in ("Maria", "Silva", "msg=", "sig=", "v=3"):
            self.assertNotIn(segredo, linha)

    def test_o_mesmo_defeito_so_aparece_uma_vez(self):
        with self.assertLogs("locacao", level="WARNING") as registro:
            for _ in range(5):
                self._enviar(self.RELATORIO)
            outro = json.loads(json.dumps(self.RELATORIO))
            outro["csp-report"]["blocked-uri"] = "eval"
            self._enviar(outro)
        self.assertEqual(len([l for l in registro.output if "[CSP]" in l]), 2)

    def test_lixo_nao_da_erro_nem_entra_no_registro(self):
        with self.assertNoLogs("locacao", level="WARNING"):
            for corpo in (b"", b"isto nao e json", b"[1, 2]", b'{"csp-report": "texto"}', b'{"csp-report": null}', b"\xff\xfe\x00"):
                self.assertEqual(self._enviar(None, corpo=corpo)[0], 204, corpo)

    def test_texto_com_quebra_de_linha_nao_forja_outra_linha_do_registro(self):
        relatorio = {"csp-report": {"document-uri": "http://x/\n2026-01-01 00:00:00,000 INFO [ATIVIDADE] Fraude por admin: apagou tudo", "effective-directive": "img-src\r\n", "blocked-uri": "a\nb"}}
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._enviar(relatorio)
        (linha,) = [l for l in registro.output if "[CSP]" in l]
        self.assertNotIn("\n", linha)
        self.assertNotIn("\r", linha)

    def test_corpo_mandado_como_formulario_nao_da_erro(self):
        """A conferência dos campos de texto lê todo formulário enviado; um "aviso" nesse formato já foi lido por ela e é só ignorado (nunca erro 500)."""
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("POST", "/csp-relatorio", body="a=1", headers={"Cookie": f"locacao_sessao={self.token}", "Content-Type": "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 204)
        finally:
            conn.close()

    def test_so_quem_esta_logado_manda(self):
        with self.assertNoLogs("locacao", level="WARNING"):
            self.assertEqual(self._enviar(self.RELATORIO, cookie=False), (303, "/login"))

    def test_campos_compridos_sao_cortados_no_registro(self):
        relatorio = {"csp-report": {"document-uri": "http://127.0.0.1/" + "a" * 2000, "effective-directive": "x" * 2000, "blocked-uri": "y" * 2000, "source-file": "z" * 2000}}
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._enviar(relatorio)
        (linha,) = [l for l in registro.output if "[CSP]" in l]
        self.assertLess(len(linha), 700)

    def test_aviso_maior_que_o_limite_e_ignorado(self):
        relatorio = {"csp-report": {"document-uri": "http://127.0.0.1/" + "a" * 20_000, "effective-directive": "script-src-elem", "blocked-uri": "inline"}}
        with self.assertNoLogs("locacao", level="WARNING"):
            self.assertEqual(self._enviar(relatorio)[0], 204)

    def test_a_pagina_sai_com_a_politica_em_modo_de_aviso_ou_de_bloqueio(self):
        r = self._pedido("GET", "/clientes")
        if seguranca.MODO_DA_CSP == "observar":
            self.assertEqual(r.cabecalhos["content-security-policy-report-only"], seguranca.POLITICA_DE_CONTEUDO)
        elif seguranca.MODO_DA_CSP == "bloquear":
            self.assertIn(seguranca.POLITICA_DE_CONTEUDO, r.cabecalhos["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", r.cabecalhos["content-security-policy"])


class TestLimiteDeAvisos(unittest.TestCase):
    def setUp(self):
        csp_router._instantes.clear()
        self.addCleanup(csp_router._instantes.clear)

    def test_passou_do_limite_no_minuto_e_ignorado_e_depois_volta(self):
        for i in range(csp_router.AVISOS_POR_MINUTO):
            self.assertTrue(csp_router._cabe_mais_um_aviso(1000.0 + i * 0.1))
        self.assertFalse(csp_router._cabe_mais_um_aviso(1010.0))
        self.assertTrue(csp_router._cabe_mais_um_aviso(1000.0 + 61))

    def test_o_endereco_perde_a_consulta_e_o_pedaco_depois_do_jogo_da_velha(self):
        self.assertEqual(csp_router._sem_consulta("http://127.0.0.1:8740/clientes?q=Maria#topo"), "http://127.0.0.1:8740/clientes")
        self.assertEqual(csp_router._sem_consulta("inline"), "inline")
        self.assertEqual(csp_router._sem_consulta(None), "")
        self.assertEqual(csp_router._sem_consulta(""), "")


if __name__ == "__main__":
    unittest.main()
