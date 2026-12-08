"""Fase 2 da revisão (operação): a rota /saude (abre sem login e não mostra dado nenhum), a versão em Configurações e o registro de acesso
(data/logs/acesso.log: quem, o que, quanto demorou — sem o que foi digitado e sem a busca do endereço)."""
import http.client
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.routers.saude as saude_mod
from app.main import LOG_DIR
from tests.ajuda_dados_completos import apontar_backups_para
from tests.ajuda_servidor import BaseComServidor

ACESSO = LOG_DIR / "acesso.log"


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))

    def _sem_cookie(self, caminho, metodo="GET", corpo=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            cab = {"Content-Type": "application/x-www-form-urlencoded"} if corpo else {}
            conn.request(metodo, caminho, body=corpo, headers=cab)
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _linhas_novas_do_acesso(self, fazer):
        antes = ACESSO.stat().st_size if ACESSO.exists() else 0
        fazer()
        if not ACESSO.exists():
            return []
        with ACESSO.open("rb") as f:
            f.seek(antes)
            return f.read().decode("utf-8", "replace").splitlines()


class Saude(_Base):
    def test_abre_sem_login_e_nao_mostra_dado_nenhum(self):
        status, cab, corpo = self._sem_cookie("/saude")
        self.assertEqual(status, 200)
        d = json.loads(corpo)
        self.assertEqual(sorted(d), ["ok", "sistema", "versao"])
        self.assertTrue(d["ok"])
        self.assertEqual(d["sistema"], "locacao")
        self.assertIn("no-store", cab["cache-control"])

    def test_outras_telas_continuam_pedindo_login(self):
        for caminho in ("/", "/clientes", "/config", "/saude/qualquer-coisa", "/saudex"):
            status, cab, _ = self._sem_cookie(caminho)
            self.assertEqual((status, cab.get("location")), (303, "/login"), caminho)

    def test_com_o_banco_fora_do_ar_responde_503_e_nao_erro_500(self):
        with mock.patch.object(saude_mod, "get_connection", side_effect=sqlite3.OperationalError("unable to open database file")):
            status, _, corpo = self._sem_cookie("/saude")
        self.assertEqual(status, 503)
        self.assertFalse(json.loads(corpo)["ok"])

    def test_a_versao_aparece_em_configuracoes(self):
        r = self._pedido("GET", "/config")
        self.assertEqual(r.status, 200)
        self.assertRegex(r.corpo, r"Versão do sistema: (\w{7,} de \d{2}/\d{2}/\d{4}|instalação sem Git)")


class RegistroDeAcesso(_Base):
    def test_uma_linha_por_pedido_com_quem_e_quanto_demorou_e_sem_a_busca(self):
        linhas = self._linhas_novas_do_acesso(lambda: self._pedido("GET", "/clientes?q=segredo-do-cliente"))
        self.assertEqual(len(linhas), 1, linhas)
        self.assertRegex(linhas[0], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} GET /clientes 200 admin \d+ms 127\.0\.0\.1$")
        self.assertNotIn("segredo", linhas[0])

    def test_pedido_sem_login_tambem_e_registrado_sem_nome(self):
        linhas = self._linhas_novas_do_acesso(lambda: self._sem_cookie("/clientes"))
        self.assertEqual(len(linhas), 1, linhas)
        self.assertRegex(linhas[0], r" GET /clientes 303 - \d+ms ")

    def test_o_que_foi_digitado_num_formulario_nao_vai_para_o_registro(self):
        linhas = self._linhas_novas_do_acesso(lambda: self._pedido("POST", "/clientes/novo", {"nome": "Fulano Muito Secreto", "tipo_pessoa": "PF", "cpf_cnpj": "529.982.247-25"}))
        self.assertTrue(any(" POST /clientes/novo " in l for l in linhas), linhas)
        texto = "\n".join(re.sub(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} ", "", l) for l in linhas)     # sem a hora: os milissegundos podiam ser ",529" por acaso
        self.assertNotIn("Secreto", texto)
        self.assertNotIn("529", texto)

    def test_arquivos_estaticos_e_o_vigia_nao_entram_no_registro(self):
        def fazer():
            self._sem_cookie("/saude")
            self._sem_cookie("/static/css/style.css")
            self._sem_cookie("/favicon.ico")
        self.assertEqual(self._linhas_novas_do_acesso(fazer), [])

    def test_o_registro_de_acesso_fica_fora_do_app_log_da_atividade(self):
        app_log = LOG_DIR / "app.log"
        tamanho = app_log.stat().st_size if app_log.exists() else 0
        self._pedido("GET", "/clientes")
        novo = ""
        if app_log.exists():
            with app_log.open("rb") as f:
                f.seek(tamanho)
                novo = f.read().decode("utf-8", "replace")
        self.assertNotIn("GET /clientes", novo)

    def test_pedido_que_da_erro_inesperado_tambem_e_registrado_como_500(self):
        with mock.patch("app.routers.clientes.get_connection", side_effect=RuntimeError("quebrou")):
            linhas = self._linhas_novas_do_acesso(lambda: self._pedido("GET", "/clientes"))
        self.assertTrue(any(re.search(r" GET /clientes 500 admin ", l) for l in linhas), linhas)


if __name__ == "__main__":
    unittest.main()
