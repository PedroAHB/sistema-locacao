"""Testes: importar um backup mantém os usuários, as senhas e as sessões de hoje (app/database.py: atualizar_esquema_do_arquivo, ler_acessos_do_banco;
app/routers/config.py: importar_banco).

Achado ACH-21 da auditoria de 05/10/2026: importar um backup de antes da tela de login (usuários vazios) recriava admin e operador com senhas NOVAS,
mostradas uma só vez no console — e a importação trocava a tabela de sessões, desconectando quem estava usando. Decisão do usuário: os usuários e as
senhas de hoje passam para o banco importado.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_importar_backup_mantem_usuarios
"""
import logging
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.database as database_mod
from app.routers import config as config_router
from tests.ajuda_servidor import BaseComServidor

MENSAGEM_DE_SUCESSO = "Backup importado com sucesso!"


class _Base(BaseComServidor):
    def setUp(self):
        for modulo, alvo, valor in (
            (backup_mod, "DB_PATH", database_mod.DB_PATH), (backup_mod, "BACKUP_DIR", Path(database_mod.DATA_DIR) / "backups"),
            (config_router, "DB_PATH", database_mod.DB_PATH), (config_router, "DATA_DIR", database_mod.DATA_DIR),
            (config_router, "BACKUP_DIR", Path(database_mod.DATA_DIR) / "backups"),
        ):
            patcher = mock.patch.object(modulo, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        self._fora = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._fora.cleanup)
        self.fora = Path(self._fora.name)

    def _usuarios(self):
        return [tuple(r) for r in self._sql("SELECT id, nome_usuario, senha_hash, ativo, criado_em FROM usuarios ORDER BY id")]

    def _backup_alterado(self, alterar):
        """Cópia do banco de teste (pela API de backup), alterada por `alterar(conexão)`; devolve os bytes do arquivo."""
        caminho = self.fora / f"backup_{self._n()}.db"
        origem = sqlite3.connect(database_mod.DB_PATH)
        destino = sqlite3.connect(caminho)
        origem.backup(destino)
        origem.close()
        alterar(destino)
        destino.commit()
        destino.close()
        backup_mod.selar_backup(caminho)       # um backup feito por esta versão traz o selo de conferência
        return caminho.read_bytes()

    def _importar(self, conteudo):
        limite = "----fronteira"
        corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="confirmar"\r\n\r\n1\r\n'.encode()
                 + f'--{limite}\r\nContent-Disposition: form-data; name="arquivo"; filename="x.db"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
                 + conteudo + b"\r\n" + f"--{limite}--\r\n".encode())
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=60)
        try:
            conn.request("POST", "/config/importar", body=corpo, headers={
                "Cookie": f"locacao_sessao={self.token}", "Content-Type": f"multipart/form-data; boundary={limite}"})
            r = conn.getresponse()
            r.read()
            from urllib.parse import parse_qs, urlparse
            consulta = parse_qs(urlparse(r.getheader("Location") or "").query)
            return r.status, consulta.get("msg", [""])[-1], consulta.get("tipo", [""])[-1]
        finally:
            conn.close()


class TestImportarMantemUsuarios(_Base):
    def test_backup_de_antes_do_login_nao_recria_usuarios_com_senhas_novas(self):
        antes = self._usuarios()
        self.assertEqual([u[1] for u in antes], ["admin", "operador"])
        conteudo = self._backup_alterado(lambda c: c.execute("DELETE FROM usuarios"))          # backup sem usuários
        # nem chega a gerar senha nova (que apareceria uma só vez no console)
        with mock.patch.object(database_mod, "_senha_inicial", side_effect=AssertionError("não devia gerar senha nova")):
            status, msg, tipo = self._importar(conteudo)
        self.assertEqual((status, tipo), (303, "success"), msg)
        self.assertTrue(msg.startswith(MENSAGEM_DE_SUCESSO), msg)
        self.assertEqual(self._usuarios(), antes)                                              # mesmos usuários, mesmos hashes de senha, mesmas datas

    def test_backup_de_outro_computador_com_outros_usuarios_fica_com_os_de_hoje(self):
        antes = self._usuarios()
        conteudo = self._backup_alterado(lambda c: (c.execute("UPDATE usuarios SET senha_hash='hash-do-outro-computador'"),
                                                    c.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('Outro', 'x')")))
        status, msg, tipo = self._importar(conteudo)
        self.assertEqual(tipo, "success", msg)
        self.assertEqual(self._usuarios(), antes)
        self.assertEqual(self._sql("SELECT COUNT(*) FROM usuarios WHERE nome_usuario='Outro' OR senha_hash='hash-do-outro-computador'")[0][0], 0)

    def test_quem_importa_continua_conectado(self):
        # a sessão do teste está na tabela sessoes de hoje; o backup importado tem outra tabela de sessões (vazia)
        conteudo = self._backup_alterado(lambda c: c.execute("DELETE FROM sessoes"))
        self.assertEqual(self._pedido("GET", "/config").status, 200)
        status, msg, tipo = self._importar(conteudo)
        self.assertEqual(tipo, "success", msg)
        self.assertEqual(self._pedido("GET", "/config").status, 200)                           # a sessão de hoje ainda vale (sem voltar para o login)

    def test_os_dados_do_backup_entram_normalmente(self):
        conteudo = self._backup_alterado(lambda c: c.execute("INSERT INTO clientes (nome, nome_original) VALUES ('Só no backup', 'Só no backup')"))
        self.assertEqual(self._sql("SELECT COUNT(*) FROM clientes WHERE nome='Só no backup'")[0][0], 0)
        status, msg, tipo = self._importar(conteudo)
        self.assertEqual(tipo, "success", msg)
        self.assertEqual(self._sql("SELECT COUNT(*) FROM clientes WHERE nome='Só no backup'")[0][0], 1)

    def test_tabela_de_usuarios_de_um_backup_bem_antigo_ganha_o_formato_de_hoje(self):
        def esquema_antigo(c):
            c.execute("DROP TABLE usuarios")
            c.execute("CREATE TABLE usuarios (id INTEGER PRIMARY KEY, nome_usuario TEXT UNIQUE, senha_hash TEXT)")   # sem ativo e criado_em
            c.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('Antigo', 'h')")
        antes = self._usuarios()
        status, msg, tipo = self._importar(self._backup_alterado(esquema_antigo))
        self.assertEqual(tipo, "success", msg)
        self.assertEqual(self._usuarios(), antes)
        colunas = {r[1] for r in self._sql("PRAGMA table_info(usuarios)")}
        self.assertTrue({"ativo", "criado_em"} <= colunas)

    def test_a_senha_de_hoje_continua_entrando_depois_da_importacao(self):
        from app.auth import autenticar
        antes = {u[1]: u[2] for u in self._usuarios()}
        self._importar(self._backup_alterado(lambda c: c.execute("DELETE FROM usuarios")))
        depois = {u[1]: u[2] for u in self._usuarios()}
        self.assertEqual(depois, antes)
        self.assertTrue(autenticar("admin", "senha-so-de-teste-1"))                            # a senha de hoje continua sendo a que entra


class TestImportarMantemOsMarcosDesteComputador(_Base):
    """Desde quando a Atividade mostra e a data da última cópia para fora são DESTE computador: um arquivo importado não esconde a tela nem cala o aviso."""
    MARCOS = ("atividade_desde", "copia_externa_ultima", "copia_backup_ultima")

    def setUp(self):
        super().setUp()
        self._sql(f"DELETE FROM config WHERE chave IN {self.MARCOS}")
        logging.getLogger("locacao").warning("[ATIVIDADE] Contrato Z-%s excluído por admin: teste da importação.", self._testMethodName)

    def _marcos(self):
        return {r[0]: r[1] for r in self._sql(f"SELECT chave, valor FROM config WHERE chave IN {self.MARCOS}")}

    def _arquivo_com(self, **valores):
        def alterar(c):
            c.execute(f"DELETE FROM config WHERE chave IN {self.MARCOS}")
            c.executemany("INSERT INTO config (chave, valor) VALUES (?, ?)", valores.items())
        return self._backup_alterado(alterar)

    def test_datas_do_arquivo_nao_escondem_a_atividade_nem_calam_o_aviso(self):
        status, msg, _ = self._importar(self._arquivo_com(atividade_desde="9999-12-31 00:00:00", copia_externa_ultima="9999-12-31", copia_backup_ultima="31/12/9999 10:00"))
        self.assertIn(MENSAGEM_DE_SUCESSO, msg)
        self.assertEqual(self._marcos(), {})
        self.assertIn(f"Contrato Z-{self._testMethodName}", self._pedido("GET", "/config/atividade").corpo)
        self.assertTrue(backup_mod.copia_externa_atrasada())

    def test_os_valores_de_hoje_continuam_depois_da_importacao(self):
        hoje = {"atividade_desde": "2026-10-07 18:00:00", "copia_externa_ultima": "2026-12-01", "copia_backup_ultima": "02/12/2026 10:00"}
        arquivo = self._arquivo_com(atividade_desde="2026-01-01 00:00:00", copia_externa_ultima="2020-01-01")
        for chave, valor in hoje.items():
            self._sql("INSERT INTO config (chave, valor) VALUES (?, ?)", chave, valor)
        self.assertIn(MENSAGEM_DE_SUCESSO, self._importar(arquivo)[1])
        self.assertEqual(self._marcos(), hoje)

    def test_importacao_que_falha_nao_cria_linha_falsa_na_atividade(self):
        from app.main import LOG_DIR
        # o nome de uma regra do arquivo aparece no texto do erro; aqui ele traz uma linha pronta, com cara de registro da Atividade
        falsa = "2026-12-01 10:00:00,000 WARNING [ATIVIDADE] Contrato FALSO-1 excluído por admin: x"

        def preparar(c):
            gatilhos = c.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql LIKE '%perda%'").fetchall()
            for nome, _ in gatilhos:
                c.execute(f"DROP TRIGGER {nome}")
            ddl = c.execute("SELECT sql FROM sqlite_master WHERE name='locacoes'").fetchone()[0]
            c.execute("PRAGMA writable_schema=ON")
            preparado = ddl.replace("'nao_aplicavel','pago'", "'perda','nao_aplicavel','pago'").rstrip()[:-1] + f', CONSTRAINT "x\n{falsa}" CHECK (equipamento_nao_devolvido=0))'
            c.execute("UPDATE sqlite_master SET sql=? WHERE name='locacoes'", (preparado,))
            c.execute(f"PRAGMA schema_version={c.execute('PRAGMA schema_version').fetchone()[0] + 1}")
            c.execute("PRAGMA writable_schema=OFF")
            c.execute("INSERT INTO locacoes (cliente_id, origem, status_financeiro, equipamento_nao_devolvido) VALUES ((SELECT MIN(id) FROM clientes), 'migrado', 'perda', 0)")
            for _, sql in gatilhos:
                c.execute(sql)
        self._sql("INSERT INTO clientes (nome) VALUES ('Um cliente')")
        tipo = self._importar(self._backup_alterado(preparar))[2]
        self.assertEqual(tipo, "danger")
        self.assertIn("\n" + falsa, (LOG_DIR / "app.log").read_text(encoding="utf-8"))                 # o erro ficou no registro de erros...
        self.assertNotIn("FALSO-1", self._pedido("GET", "/config/atividade").corpo)                     # ...e não na Atividade

    def test_data_no_futuro_que_ja_esteja_no_banco_e_ignorada(self):
        for valor in ("9999-12-31 00:00:00", "zzz"):
            self._sql("INSERT INTO config (chave, valor) VALUES ('atividade_desde', ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", valor)
            self.assertIn(f"Contrato Z-{self._testMethodName}", self._pedido("GET", "/config/atividade").corpo, valor)
        self._sql("INSERT INTO config (chave, valor) VALUES ('copia_externa_ultima', '9999-12-31')")
        self.assertIsNone(backup_mod.ultima_copia_externa())
        self.assertTrue(backup_mod.copia_externa_atrasada())


class TestAcessosDoBanco(_Base):
    def test_ler_acessos_devolve_usuarios_sessoes_e_o_formato_da_tabela(self):
        acessos = database_mod.ler_acessos_do_banco(database_mod.DB_PATH)
        self.assertEqual([u["nome_usuario"] for u in acessos["usuarios"]], ["admin", "operador"])
        self.assertIn("CREATE TABLE", acessos["usuarios_ddl"])
        self.assertTrue(any(s["usuario"] == "admin" for s in acessos["sessoes"]))

    def test_banco_sem_usuarios_nao_tem_o_que_manter(self):
        vazio = self.fora / "vazio.db"
        conn = sqlite3.connect(vazio)
        conn.executescript(database_mod.SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
        conn.close()
        self.assertIsNone(database_mod.ler_acessos_do_banco(vazio))

    def test_sem_acessos_o_comportamento_antigo_continua(self):
        vazio = self.fora / "vazio2.db"
        conn = sqlite3.connect(vazio)
        conn.executescript(database_mod.SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
        conn.close()
        database_mod.atualizar_esquema_do_arquivo(vazio)                                       # banco sem usuários ganha o inicial (só o admin)
        conn = sqlite3.connect(vazio)
        self.assertEqual([r[0] for r in conn.execute("SELECT nome_usuario FROM usuarios ORDER BY id")], ["admin"])
        conn.close()

    def test_a_tela_de_importar_avisa_que_os_usuarios_de_hoje_continuam(self):
        corpo = self._pedido("GET", "/config").corpo
        self.assertIn("continuam valendo", corpo)


if __name__ == "__main__":
    unittest.main()
