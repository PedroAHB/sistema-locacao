"""Testes do que sobrava sem execução na suíte (achado ACH-10 da auditoria de 05/10/2026): o endereço que não existe (a tela inicial), a chave de agrupamento da migração
da planilha e o comando de saneamento de clientes duplicados (`python -m app.migration.sanitizar_clientes`), com e sem --commit.

Roda sobre bancos temporários; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_comandos_e_rotas_soltas
"""
import contextlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.importacao import chave_de_texto
from app.migration import sanitizar_clientes
from tests.ajuda_servidor import BaseComServidor


class TestEnderecoQueNaoExiste(BaseComServidor):
    def test_endereco_inexistente_volta_para_a_tela_inicial_com_aviso(self):
        """Antes era um desvio (307) para "/" sem mensagem; desde o PAD-11 (18/11/2026) é um desvio (303) com o aviso amarelo (tests/test_endereco_que_nao_existe.py tem o resto)."""
        for caminho in ("/nao-existe", "/clientes/abc/def/ghi", "/locacoes/1/nada"):
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.caminho, r.tipo), (303, "/", "warning"))
                self.assertEqual(r.msg, "Essa tela não existe. Você está na tela inicial.")


class TestChaveDeAgrupamento(unittest.TestCase):
    def test_chave_de_texto_da_importacao(self):
        """A importação acha aba, coluna, equipamento e cliente pelo nome sem acento, sem maiúscula, sem o * e com um espaço só entre as palavras."""
        self.assertEqual(chave_de_texto("  Fulano   de   Tal  "), "fulano de tal")
        self.assertEqual(chave_de_texto("Catálogo"), chave_de_texto("catalogo"))
        self.assertEqual(chave_de_texto("Nome *"), "nome")
        self.assertEqual(chave_de_texto(""), "")
        self.assertEqual(chave_de_texto(None), "")
        self.assertEqual(chave_de_texto("José"), chave_de_texto("JOSE"))


class TestComandoDeSaneamento(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        pasta = Path(self._tmp.name)
        self.banco = pasta / "locacao.db"
        for alvo, valor in (("DB_PATH", self.banco), ("DATA_DIR", pasta)):
            p = mock.patch.object(database_mod, alvo, valor)
            p.start()
            self.addCleanup(p.stop)
        conn = sqlite3.connect(self.banco)
        conn.executescript(database_mod.SCHEMA_PATH.read_text(encoding="utf-8"))
        # dois cadastros do mesmo cliente (mesmo nome, mesmo CPF), cada um com um contrato
        for cpf in ("111.444.777-35", "111.444.777-35"):
            cid = conn.execute("INSERT INTO clientes (nome, nome_original, cpf_cnpj, origem) VALUES ('FULANO DE TAL', 'FULANO DE TAL', ?, 'migrado')", (cpf,)).lastrowid
            conn.execute("INSERT INTO locacoes (cliente_id, numero_original, origem, data_evento) VALUES (?, ?, 'migrado', '2020-01-01')", (cid, f"C-{cid}"))
        conn.commit()
        conn.close()

    def _rodar(self, *argumentos):
        saida = io.StringIO()
        with mock.patch.object(sys, "argv", ["sanitizar_clientes", *argumentos]), contextlib.redirect_stdout(saida):
            codigo = sanitizar_clientes.main()
        return codigo, saida.getvalue()

    def _clientes(self):
        conn = sqlite3.connect(self.banco)
        try:
            return conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0]
        finally:
            conn.close()

    def test_sem_commit_so_mostra_o_que_faria(self):
        codigo, texto = self._rodar()
        self.assertEqual(codigo, 0)
        self.assertIn("clientes: 2 -> 1", texto)
        self.assertIn("locacoes: 2 -> 2 (deve ser igual)", texto)
        self.assertIn("STATUS: OK", texto)
        self.assertIn("ROLLBACK (nada foi gravado)", texto)
        self.assertEqual(self._clientes(), (2, 2))

    def test_com_commit_funde_os_cadastros_sem_perder_contrato(self):
        codigo, texto = self._rodar("--commit")
        self.assertEqual(codigo, 0)
        self.assertIn("COMMIT aplicado", texto)
        self.assertEqual(self._clientes(), (1, 2))


if __name__ == "__main__":
    unittest.main()
