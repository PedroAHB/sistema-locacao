"""Teste do PASSO A.6 da auditoria completa: importação de backup segura (app/routers/config.py: importar_banco;
app/database.py: atualizar_esquema_do_arquivo).

Antes, a importação só conferia "é SQLite e tem as tabelas esperadas". Agora, ANTES de substituir o banco:
- o arquivo passa por PRAGMA integrity_check e é recusado, com mensagem simples, se estiver danificado;
- o arquivo é levado ao esquema desta versão do sistema (um backup ANTIGO ganha as colunas e tabelas novas
  na hora, sem depender de reiniciar);
- o backup de segurança "pre_importacao" do banco atual é guardado.
Se qualquer uma dessas etapas falhar, o banco atual continua exatamente como estava e nada é trocado.

Roda sobre bancos SQLite criados em pastas temporárias — nunca toca o banco real (não importa app.main).
As senhas iniciais dos usuários dos bancos de teste vêm de variáveis de ambiente de teste (nada aparece no terminal).

Rodar com:
    python -m unittest discover -s tests
"""
import asyncio
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
from app.backup import selar_backup
import app.database as database_mod
from app.routers import config as config_router
from starlette.datastructures import UploadFile

MENSAGEM_DE_SUCESSO = (
    "Backup importado com sucesso! Feche o sistema (a janela preta) e abra de novo agora, "
    "para garantir que os dados novos sejam carregados corretamente."
)
SENHAS_DE_TESTE = {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}


def _msg(resposta):
    return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])


def _tipo(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query).get("tipo", [""])[0]


def _colunas(caminho, tabela):
    conn = sqlite3.connect(caminho)
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({tabela})")}
    finally:
        conn.close()


def _tabelas(caminho):
    conn = sqlite3.connect(caminho)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def _clientes(caminho):
    conn = sqlite3.connect(caminho)
    try:
        return sorted(r[0] for r in conn.execute("SELECT nome FROM clientes"))
    finally:
        conn.close()


def _cliente(caminho, nome):
    conn = sqlite3.connect(caminho)
    conn.execute("INSERT INTO clientes (nome, nome_original) VALUES (?, ?)", (nome, nome))
    conn.commit()
    conn.close()


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # um banco completo (esquema atual, com os usuários) feito uma vez só e copiado em cada teste
        cls._pasta_modelo = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        modelo = Path(cls._pasta_modelo.name) / "modelo.db"
        with mock.patch.dict(os.environ, SENHAS_DE_TESTE):
            database_mod.atualizar_esquema_do_arquivo(modelo)
        cls.modelo = modelo.read_bytes()

        # o mesmo banco "como era antes": sem colunas e tabelas que foram acrescentadas depois
        antigo = Path(cls._pasta_modelo.name) / "antigo.db"
        antigo.write_bytes(cls.modelo)
        conn = sqlite3.connect(antigo)
        for (gatilho,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('locacoes', 'equipamentos')").fetchall():
            conn.execute(f'DROP TRIGGER "{gatilho}"')          # (um banco antigo de verdade ainda não tinha os gatilhos que olham essas colunas)
        conn.execute("ALTER TABLE locacoes DROP COLUMN frete")
        conn.execute("ALTER TABLE equipamentos DROP COLUMN valor_aquisicao")
        conn.execute("DROP TABLE IF EXISTS sessoes")
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
        conn.close()
        cls.antigo = antigo.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._pasta_modelo.cleanup()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.pasta = Path(self._tmp.name)
        self.banco = self.pasta / "locacao.db"
        self.backups = self.pasta / "backups"
        self.banco.write_bytes(self.modelo)
        _cliente(self.banco, "Cliente do banco atual")
        for modulo, alvo, valor in (
            (backup_mod, "DB_PATH", self.banco), (backup_mod, "BACKUP_DIR", self.backups),
            (config_router, "DB_PATH", self.banco),
        ):
            patcher = mock.patch.object(modulo, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, SENHAS_DE_TESTE)
        env.start()
        self.addCleanup(env.stop)
        self._temporarios_antes = set(Path(tempfile.gettempdir()).glob("locacao_importacao_*"))

    def _arquivo_com(self, conteudo, nome="backup.db"):
        return UploadFile(file=io.BytesIO(conteudo), filename=nome)

    def _importar(self, conteudo, confirmar="1"):
        return asyncio.run(config_router.importar_banco(arquivo=self._arquivo_com(conteudo), confirmar=confirmar))

    def _backup_com(self, nome_do_cliente, base=None):
        caminho = self.pasta / "arquivo_a_importar.db"
        caminho.write_bytes(base if base is not None else self.modelo)
        _cliente(caminho, nome_do_cliente)
        selar_backup(caminho)                  # um backup feito por esta versão traz o selo de conferência (um sem selo é testado em tests/test_selo_do_backup.py)
        conteudo = caminho.read_bytes()
        caminho.unlink()
        return conteudo

    def _corrompido(self):
        """Um backup cujas tabelas abrem normalmente, mas com uma página de índice destruída."""
        caminho = self.pasta / "corrompido.db"
        caminho.write_bytes(self.modelo)
        conn = sqlite3.connect(caminho)
        conn.execute("CREATE TABLE lixo (a TEXT)")
        conn.execute("CREATE INDEX idx_lixo ON lixo(a)")
        conn.executemany("INSERT INTO lixo VALUES (?)", [(f"linha {i}",) for i in range(500)])
        conn.commit()
        raiz = conn.execute("SELECT rootpage FROM sqlite_master WHERE name='idx_lixo'").fetchone()[0]
        tamanho = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.close()
        dados = bytearray(caminho.read_bytes())
        dados[(raiz - 1) * tamanho:raiz * tamanho] = b"\xff" * tamanho
        caminho.write_bytes(bytes(dados))
        conteudo = caminho.read_bytes()
        caminho.unlink()
        return conteudo

    def _banco_atual_intacto(self):
        self.assertEqual(_clientes(self.banco), ["Cliente do banco atual"])

    def _sem_backup_de_seguranca(self):
        self.assertFalse(self.backups.exists() and list(self.backups.glob("*pre_importacao*")))

    def _sem_temporarios_esquecidos(self):
        depois = set(Path(tempfile.gettempdir()).glob("locacao_importacao_*"))
        self.assertEqual(depois - self._temporarios_antes, set(), "sobrou arquivo temporário da importação")


class TestImportacaoValida(_Base):
    def test_importa_e_a_mensagem_continua_pedindo_para_reabrir(self):
        resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertEqual(_msg(resposta), MENSAGEM_DE_SUCESSO)
        self.assertNotEqual(_tipo(resposta), "danger")
        self.assertEqual(_clientes(self.banco), ["Cliente do backup"])
        self._sem_temporarios_esquecidos()

    def test_guarda_o_backup_de_seguranca_do_banco_atual(self):
        self._importar(self._backup_com("Cliente do backup"))
        seguranca = list(self.backups.glob("*pre_importacao*"))
        self.assertEqual(len(seguranca), 1)
        self.assertEqual(_clientes(seguranca[0]), ["Cliente do banco atual"])

    def test_o_banco_importado_passa_na_verificacao_de_integridade(self):
        self._importar(self._backup_com("Cliente do backup"))
        conn = sqlite3.connect(self.banco)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()

    def test_sem_a_confirmacao_nao_importa(self):
        resposta = self._importar(self._backup_com("Cliente do backup"), confirmar="")
        self.assertEqual(_msg(resposta), "Marque a confirmação para importar um backup.")
        self._banco_atual_intacto()


class TestBackupAntigoNaoPrecisaDeReinicio(_Base):
    def test_o_arquivo_de_teste_e_mesmo_antigo(self):
        caminho = self.pasta / "antigo.db"
        caminho.write_bytes(self.antigo)
        self.assertNotIn("frete", _colunas(caminho, "locacoes"))
        self.assertNotIn("valor_aquisicao", _colunas(caminho, "equipamentos"))
        self.assertNotIn("sessoes", _tabelas(caminho))

    def test_depois_de_importar_o_banco_ja_tem_o_esquema_novo(self):
        resposta = self._importar(self._backup_com("Cliente do backup antigo", base=self.antigo))

        self.assertEqual(_msg(resposta), MENSAGEM_DE_SUCESSO)
        # sem reiniciar nada: as colunas e tabelas que o backup antigo não tinha já estão no banco em uso
        self.assertIn("frete", _colunas(self.banco, "locacoes"))
        self.assertIn("valor_aquisicao", _colunas(self.banco, "equipamentos"))
        self.assertIn("sessoes", _tabelas(self.banco))
        # e os dados do backup continuam lá
        self.assertEqual(_clientes(self.banco), ["Cliente do backup antigo"])

    def test_o_esquema_do_banco_importado_e_igual_ao_de_um_banco_novo(self):
        self._importar(self._backup_com("Cliente do backup antigo", base=self.antigo))
        caminho_modelo = self.pasta / "modelo.db"
        caminho_modelo.write_bytes(self.modelo)
        for tabela in sorted(_tabelas(caminho_modelo)):
            self.assertEqual(_colunas(self.banco, tabela), _colunas(caminho_modelo, tabela), tabela)
        self.assertEqual(_tabelas(self.banco), _tabelas(caminho_modelo))


class TestArquivoDanificadoERecusado(_Base):
    def test_o_arquivo_de_teste_abre_mas_falha_na_verificacao(self):
        caminho = self.pasta / "corrompido.db"
        caminho.write_bytes(self._corrompido())
        self.assertIn("clientes", _tabelas(caminho))  # a lista de tabelas abre normalmente...
        self.assertFalse(config_router._arquivo_integro(caminho))  # ...mas o arquivo está danificado

    def test_recusa_com_mensagem_simples_e_o_banco_atual_fica_intacto(self):
        resposta = self._importar(self._corrompido())

        self.assertEqual(_tipo(resposta), "danger")
        mensagem = _msg(resposta)
        self.assertIn("danificado", mensagem)
        self.assertIn("não foi importado", mensagem)
        self.assertIn("continuam como estavam", mensagem)
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()  # recusou antes de qualquer troca
        self._sem_temporarios_esquecidos()

    def test_arquivo_integro_aceita_um_banco_bom(self):
        caminho = self.pasta / "bom.db"
        caminho.write_bytes(self.modelo)
        self.assertTrue(config_router._arquivo_integro(caminho))

    def test_arquivo_que_nao_abre_conta_como_danificado(self):
        caminho = self.pasta / "nao_e_banco.db"
        caminho.write_bytes(b"isto nao e um banco de dados " * 100)
        self.assertFalse(config_router._arquivo_integro(caminho))


class TestValidacoesQueJaExistiam(_Base):
    def test_arquivo_que_nao_e_sqlite(self):
        resposta = self._importar(b"nao sou um banco " * 20)
        self.assertEqual(_msg(resposta), "O arquivo escolhido não é um backup deste sistema. Escolha um arquivo .db feito pelo próprio sistema.")
        self._banco_atual_intacto()

    def test_banco_de_outro_sistema(self):
        caminho = self.pasta / "outro.db"
        conn = sqlite3.connect(caminho)
        conn.execute("CREATE TABLE coisas (a TEXT)")
        conn.executemany("INSERT INTO coisas VALUES (?)", [("x" * 100,)] * 20)
        conn.commit()
        conn.close()
        resposta = self._importar(caminho.read_bytes())
        self.assertIn("não parece ser um banco de dados do Sistema de Locação", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()


class TestFalhaAntesDaTrocaNaoTocaNoBancoAtual(_Base):
    def test_falha_ao_atualizar_o_esquema(self):
        with mock.patch.object(config_router, "atualizar_esquema_do_arquivo", side_effect=sqlite3.OperationalError("falhou")),                 self.assertLogs("locacao", level="ERROR") as registro:
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertIn("não foi possível atualizar o esquema", registro.output[0])  # a causa vai para o log, não para a tela

        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("Nada foi importado", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()
        self._sem_temporarios_esquecidos()

    def test_falha_ao_guardar_a_copia_de_seguranca(self):
        with mock.patch.object(config_router, "criar_backup", side_effect=OSError("disco cheio")),                 self.assertLogs("locacao", level="ERROR") as registro:
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertIn("cópia de segurança", registro.output[0])

        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("cópia de segurança", _msg(resposta))
        self.assertIn("Nada foi importado", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_temporarios_esquecidos()

    def test_falha_na_troca_do_arquivo(self):
        with mock.patch.object(config_router, "_trocar_o_arquivo_do_banco", side_effect=OSError("em uso")):
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("Não foi possível substituir o banco agora", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_temporarios_esquecidos()

    def test_a_ordem_e_integridade_depois_esquema_depois_copia_de_seguranca_depois_troca(self):
        ordem = []
        original_integro = config_router._arquivo_integro
        original_esquema = config_router.atualizar_esquema_do_arquivo
        original_backup = config_router.criar_backup
        original_troca = config_router._trocar_o_arquivo_do_banco

        def registrar(nome, funcao):
            def _f(*a, **k):
                ordem.append(nome)
                return funcao(*a, **k)
            return _f

        with mock.patch.object(config_router, "_arquivo_integro", registrar("integridade", original_integro)), \
                mock.patch.object(config_router, "atualizar_esquema_do_arquivo", registrar("esquema", original_esquema)), \
                mock.patch.object(config_router, "criar_backup", registrar("copia_de_seguranca", original_backup)), \
                mock.patch.object(config_router, "_trocar_o_arquivo_do_banco", registrar("troca", original_troca)):
            self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(ordem, ["integridade", "esquema", "copia_de_seguranca", "troca"])


class TestAtualizarEsquemaDoArquivo(_Base):
    def test_e_idempotente_e_nao_mexe_nos_dados(self):
        caminho = self.pasta / "antigo.db"
        caminho.write_bytes(self.antigo)
        _cliente(caminho, "Cliente que já existia")

        database_mod.atualizar_esquema_do_arquivo(caminho)
        primeira = (sorted(_tabelas(caminho)), sorted(_colunas(caminho, "locacoes")))
        database_mod.atualizar_esquema_do_arquivo(caminho)  # de novo: nada muda
        segunda = (sorted(_tabelas(caminho)), sorted(_colunas(caminho, "locacoes")))

        self.assertEqual(primeira, segunda)
        self.assertIn("frete", _colunas(caminho, "locacoes"))
        self.assertEqual(_clientes(caminho), ["Cliente que já existia"])

    def test_nao_toca_no_banco_em_uso(self):
        caminho = self.pasta / "antigo.db"
        caminho.write_bytes(self.antigo)
        antes = self.banco.read_bytes()

        database_mod.atualizar_esquema_do_arquivo(caminho)

        self.assertEqual(self.banco.read_bytes(), antes)

    def test_init_db_continua_aplicando_o_mesmo_esquema(self):
        # init_db (a abertura do sistema) e a atualização do arquivo importado usam a mesma rotina
        pasta_db = self.pasta / "dados_init"
        pasta_db.mkdir()
        with mock.patch.object(database_mod, "DATA_DIR", pasta_db), \
                mock.patch.object(database_mod, "DB_PATH", pasta_db / "locacao.db"):
            database_mod.init_db()
        comparacao = self.pasta / "modelo.db"
        comparacao.write_bytes(self.modelo)
        self.assertEqual(_tabelas(pasta_db / "locacao.db"), _tabelas(comparacao))


if __name__ == "__main__":
    unittest.main()
