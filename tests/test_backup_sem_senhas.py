"""Testes: o backup que SAI do computador não leva as senhas (decisão do dono, 29/12/2026).

- baixado (Exportar Backup, Baixar da lista) ou copiado para o pendrive: sem as senhas embaralhadas e sem os logins abertos, nem nas páginas livres do arquivo;
- os dados e o selo de conferência continuam certos, e o backup da pasta do sistema continua completo;
- um backup com defeito não é "consertado" com um selo novo: não é entregue;
- a pasta do programa não serve de destino da cópia;
- Restaurar Backup.bat avisa que é preciso criar senhas novas; Redefinir Senha.bat cria.

Rodar com:
    python -m unittest tests.test_backup_sem_senhas
"""
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth  # noqa: E402
import app.backup as backup_mod  # noqa: E402
from tests.ajuda_backup import clientes, criar_banco, pasta_de_backups_de_teste, pasta_temporaria  # noqa: E402
from tests.test_backup_na_tela import _Base as _BaseDaTela  # noqa: E402
from tools import restaurar_backup  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
MARCA = "ab12cd34" * 8          # o "resultado" do hash de teste: um texto que só pode vir da tabela de senhas
TOKEN = "fe98dc76" * 8


def _valores(caminho, sql):
    conn = sqlite3.connect(f"file:{Path(caminho).as_posix()}?immutable=1", uri=True)
    try:
        return [r[0] for r in conn.execute(sql)]
    finally:
        conn.close()


def _alterar(caminho, sql, *valores):
    conn = sqlite3.connect(caminho)
    conn.execute(sql, valores)
    conn.commit()
    conn.close()


class _Conferencias:
    def _sem_senhas(self, arquivo):
        self.assertEqual(set(_valores(arquivo, "SELECT senha_hash FROM usuarios")), {""})
        self.assertEqual(_valores(arquivo, "SELECT COUNT(*) FROM sessoes"), [0])
        bruto = Path(arquivo).read_bytes()
        self.assertNotIn(MARCA.encode(), bruto, "a senha embaralhada continua nas páginas livres do arquivo")
        self.assertNotIn(TOKEN.encode(), bruto)
        self.assertEqual(backup_mod.conferir_selo(arquivo)[0], "confere")
        self.assertTrue(backup_mod.arquivo_integro(arquivo))

    def _completo(self, arquivo):
        self.assertIn(MARCA.encode(), Path(arquivo).read_bytes())
        self.assertNotIn("", _valores(arquivo, "SELECT senha_hash FROM usuarios"))
        self.assertEqual(backup_mod.conferir_selo(arquivo)[0], "confere")


class TestOQueSaiPelaTela(_Conferencias, _BaseDaTela):
    def setUp(self):
        super().setUp()
        self.saida = pasta_temporaria(self) / "baixado.db"
        antes = self._sql("SELECT senha_hash, id FROM usuarios")
        self._sql("UPDATE usuarios SET senha_hash=?", "pbkdf2_sha256$600000$00$" + MARCA)
        self._sql("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) SELECT ?, nome_usuario, 1, 9999999999 FROM usuarios LIMIT 1", TOKEN)
        self.addCleanup(self._sql, "DELETE FROM sessoes WHERE token_hash=?", TOKEN)
        for senha, i in antes:
            self.addCleanup(self._sql, "UPDATE usuarios SET senha_hash=? WHERE id=?", senha, i)

    def _baixado(self, metodo, caminho):
        r = self._pedido(metodo, caminho)
        self.assertEqual(r.status, 200, r.msg)
        self.saida.write_bytes(r.bytes)
        return r

    def _so_ficou(self, quantos):
        self.assertEqual(len(list(self.backups.glob("*.db"))), quantos)
        self.assertEqual(list(self.backups.glob("*" + backup_mod.SUFIXO_PARCIAL)), [])         # a cópia sem senhas foi apagada

    def test_exportar(self):
        nome = f"Cliente {self._n()}"
        self._cliente(nome)
        r = self._baixado("POST", "/config/exportar")
        self._sem_senhas(self.saida)
        self.assertIn(nome, clientes(self.saida))
        self._so_ficou(1)
        (guardado,) = self.backups.glob("*.db")
        self.assertIn(guardado.name, r.cabecalhos["content-disposition"])
        self._completo(guardado)

    def test_baixar_da_lista(self):
        guardado = backup_mod.criar_backup()
        self._baixado("GET", f"/config/backups/{guardado.name}/baixar")
        self._sem_senhas(self.saida)
        self._completo(guardado)
        self._so_ficou(1)

    def test_baixar_um_backup_antigo_sem_selo_continua_sem_selo(self):
        guardado = backup_mod.criar_backup(com_selo=False)
        self._baixado("GET", f"/config/backups/{guardado.name}/baixar")
        self.assertEqual(backup_mod.conferir_selo(self.saida)[0], "sem_selo")
        self.assertNotIn(MARCA.encode(), self.saida.read_bytes())

    def test_backup_com_defeito_nao_sai_com_selo_novo(self):
        alterado = backup_mod.criar_backup()
        _alterar(alterado, "UPDATE config SET valor='outro' WHERE chave<>?", backup_mod.CHAVE_DO_SELO)
        _alterar(alterado, "INSERT INTO clientes (nome) VALUES ('Entrou depois do selo')")
        estragado = self.backups / "locacao_estragado.db"
        estragado.write_bytes(b"isto nao e um banco" * 100)
        for arquivo in (alterado, estragado):
            r = self._pedido("GET", f"/config/backups/{arquivo.name}/baixar")
            self.assertEqual((r.status, r.tipo), (303, "danger"), arquivo.name)
            self.assertIn("Não foi possível baixar este backup", r.msg)
        self._so_ficou(2)

    def test_copiar_para_o_pendrive(self):
        self.assertIn(self._copiar(self.pendrive).tipo, ("success", "warning"))
        (copiado,) = self.pendrive.glob("*.db")
        self._sem_senhas(copiado)
        (guardado,) = self.backups.glob("*.db")
        self._completo(guardado)
        self._so_ficou(1)

    def test_a_pasta_do_programa_nao_serve_de_destino(self):
        for pasta in (RAIZ, RAIZ / "app" / "static"):
            with mock.patch("app.routers.config.copiar_para_pasta", side_effect=AssertionError("não podia copiar")):
                r = self._copiar(pasta)
            self.assertEqual(r.tipo, "danger", pasta)
            self.assertIn("fora da pasta do sistema", r.msg)


class TestRestaurarPelaCopia(_Conferencias, unittest.TestCase):
    def setUp(self):
        self.pasta = pasta_temporaria(self)
        self.banco = criar_banco(self.pasta / "locacao.db", clientes=3)
        pasta_de_backups_de_teste(self, self.banco)
        self.fora = self.pasta / "pendrive"
        self.fora.mkdir()
        self.nomes = _valores(self.banco, "SELECT nome_usuario FROM usuarios ORDER BY id")
        self.tela = []
        patcher = mock.patch.object(restaurar_backup, "sistema_aberto", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _restaurar(self, arquivo):
        novo = self.pasta / "outro computador" / "locacao.db"
        self.assertEqual(restaurar_backup.principal(["--arquivo", str(arquivo), "--sim"], saida=lambda t="": self.tela.append(t), banco=novo), 0, self.tela)
        return novo

    def test_a_copia_do_pendrive_restaura_os_dados_e_avisa_das_senhas(self):
        novo = self._restaurar(backup_mod.copiar_para_pasta(self.fora))
        self.assertEqual(clientes(novo), clientes(self.banco))
        self.assertEqual(_valores(novo, "SELECT nome_usuario FROM usuarios ORDER BY id"), self.nomes)
        texto = "\n".join(self.tela)
        self.assertIn("NÃO traz as senhas", texto)
        self.assertIn(f"Redefinir Senha.bat (nesta mesma pasta) e crie uma senha nova para: {', '.join(self.nomes)}.", texto)
        self.assertNotIn("Os usuários e as senhas são os do backup.", texto)

        def conectar():
            conn = sqlite3.connect(novo)
            conn.row_factory = sqlite3.Row
            return conn
        with mock.patch.object(auth, "get_connection", conectar):
            for senha in ("", " ", "qualquer-senha-1"):
                self.assertIsNone(auth.autenticar(self.nomes[0], senha), "conta sem senha não pode deixar entrar")
            self.assertEqual(auth.redefinir_senha(self.nomes[0], "senha-nova-de-teste-9"), 0)
            self.assertEqual(auth.autenticar(self.nomes[0], "senha-nova-de-teste-9")[0], self.nomes[0])
        self.assertEqual(backup_mod.contas_sem_senha(novo), self.nomes[1:])

    def test_o_backup_da_pasta_continua_trazendo_as_senhas(self):
        novo = self._restaurar(backup_mod.criar_backup())
        self.assertEqual(_valores(novo, "SELECT senha_hash FROM usuarios"), _valores(self.banco, "SELECT senha_hash FROM usuarios"))
        self.assertIn("Os usuários e as senhas são os do backup.", "\n".join(self.tela))

    def test_o_pendrive_nunca_recebe_o_arquivo_completo(self):
        _alterar(self.banco, "UPDATE usuarios SET senha_hash=?", MARCA)
        vistos = []
        original = shutil.copyfile

        def espiar(origem, destino, *a, **k):
            vistos.append(Path(origem).read_bytes())
            return original(origem, destino, *a, **k)
        with mock.patch.object(backup_mod.shutil, "copyfile", espiar):
            backup_mod.copiar_para_pasta(self.fora)
        self.assertEqual([MARCA.encode() in v for v in vistos], [False])


if __name__ == "__main__":
    unittest.main()
