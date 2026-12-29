"""Testes: segurança, parte 3 — o sistema só abre para a rede local (SEG-05) e a importação de backup recusa gatilho/visão que não é do sistema (SEG-07).

- SEG-05: só o próprio computador e os computadores da rede local (Wi-Fi ou cabo) usam o sistema; endereço da internet recebe a tela "Acesso só pela rede da
  empresa". O Windows (porta 8740 só para a mesma rede) é feito por Ferramentas\\Liberar Acesso em Rede.bat; aqui fica a conferência do próprio sistema;
- SEG-07: um backup com um gatilho ("programinha" que o banco roda sozinho) ou uma visão que o sistema não tem — ou com o nome de um dos dele mas outro
  conteúdo — é recusado antes de tocar em qualquer coisa. Os backups do próprio sistema (e os antigos) continuam entrando.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py) e roda a importação sobre bancos de pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_seguranca_parte3
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.main as main_mod
import app.seguranca as seguranca
from starlette.requests import Request
from tests.ajuda_servidor import BaseComServidor
from tests.test_importar_backup_seguro import MENSAGEM_DE_SUCESSO, _Base, _clientes, _msg, _tipo


def _pedido_de(host):
    escopo = {"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": []}
    if host is not None:
        escopo["client"] = (host, 50000)
    return Request(escopo)


class TestEnderecoDeRedeLocal(unittest.TestCase):
    def test_o_proprio_computador_e_as_redes_locais_passam(self):
        for host in ("127.0.0.1", "127.5.5.5", "::1", "10.0.0.77", "10.255.255.255", "172.16.0.1", "172.31.255.255", "192.168.0.10", "192.168.255.1",
                     "169.254.10.20", "fe80::1", "fe80::1%eth0", "fd12:3456::1", "::ffff:192.168.0.9", "::ffff:10.1.2.3"):
            self.assertTrue(seguranca.endereco_de_rede_local(host), host)

    def test_endereco_da_internet_nao_passa(self):
        for host in ("8.8.8.8", "200.1.2.3", "172.15.255.255", "172.32.0.1", "192.169.0.1", "100.64.0.1", "11.0.0.1", "2606:4700::1111", "::ffff:8.8.8.8"):
            self.assertFalse(seguranca.endereco_de_rede_local(host), host)

    def test_o_que_nao_e_endereco_nao_e_alguem_de_fora(self):
        for host in ("testclient", "", None, "lixo"):
            self.assertTrue(seguranca.endereco_de_rede_local(host), repr(host))

    def test_o_pedido_usa_o_endereco_de_quem_pediu(self):
        self.assertFalse(seguranca.acesso_de_fora_da_rede(_pedido_de("192.168.0.20")))
        self.assertTrue(seguranca.acesso_de_fora_da_rede(_pedido_de("8.8.8.8")))
        self.assertFalse(seguranca.acesso_de_fora_da_rede(_pedido_de(None)))        # sem conexão de rede (programa de teste)

    def test_a_trava_pode_ser_desligada(self):
        with mock.patch.object(seguranca, "SO_REDE_LOCAL", False):
            self.assertFalse(seguranca.acesso_de_fora_da_rede(_pedido_de("8.8.8.8")))


class TestAcessoDeForaNoServidor(BaseComServidor):
    def setUp(self):
        main_mod._ENDERECOS_DE_FORA_JA_AVISADOS.clear()
        self.addCleanup(main_mod._ENDERECOS_DE_FORA_JA_AVISADOS.clear)

    def test_endereco_de_fora_recebe_a_tela_de_recusa_em_toda_rota_ate_sem_login(self):
        with mock.patch.object(seguranca, "endereco_de_rede_local", return_value=False):
            for metodo, caminho in (("GET", "/clientes"), ("GET", "/login"), ("GET", "/saude"), ("POST", "/login"), ("GET", "/static/css/style.css"), ("GET", "/nao-existe")):
                r = self._pedido(metodo, caminho)
                self.assertEqual(r.status, 403, f"{metodo} {caminho}")
                self.assertIn("Acesso só pela rede da empresa", r.corpo)
                self.assertNotIn("Clientes", r.corpo.split("<h1>")[-1] if "<h1>" in r.corpo else "")

    def test_a_recusa_vai_para_o_registro_uma_vez_por_endereco(self):
        with mock.patch.object(seguranca, "endereco_de_rede_local", return_value=False), self.assertLogs("locacao", level="WARNING") as registro:
            for _ in range(3):
                self._pedido("GET", "/clientes")
        self.assertEqual(len([l for l in registro.output if "Acesso recusado" in l]), 1)

    def test_quem_e_da_rede_continua_entrando_normalmente(self):
        self.assertEqual(self._pedido("GET", "/clientes").status, 200)
        self.assertEqual(self._pedido("GET", "/saude").status, 200)

    def test_com_a_trava_desligada_o_endereco_de_fora_entra(self):
        with mock.patch.object(seguranca, "endereco_de_rede_local", return_value=False), mock.patch.object(seguranca, "SO_REDE_LOCAL", False):
            self.assertEqual(self._pedido("GET", "/clientes").status, 200)


class TestObjetosDeForaDoEsquema(_Base):
    def _com(self, *comandos):
        """Um backup do sistema, mais os comandos dados (para adulterá-lo)."""
        caminho = self.pasta / "adulterado.db"
        caminho.write_bytes(self.modelo)
        conn = sqlite3.connect(caminho)
        for comando in comandos:
            conn.execute(comando)
        conn.commit()
        conn.close()
        conteudo = caminho.read_bytes()
        caminho.unlink()
        return conteudo

    def _lista(self, conteudo):
        caminho = self.pasta / "para_conferir.db"
        caminho.write_bytes(conteudo)
        try:
            return backup_mod.objetos_de_fora_do_esquema(caminho)
        finally:
            caminho.unlink()

    # ---- a função
    def test_o_banco_do_proprio_sistema_e_o_antigo_nao_tem_nada_de_fora(self):
        self.assertEqual(self._lista(self.modelo), [])
        self.assertEqual(self._lista(self.antigo), [])

    def test_o_esquema_do_sistema_tem_gatilhos_e_a_visao_do_caixa(self):
        do_sistema = backup_mod._gatilhos_e_visoes_do_sistema()
        self.assertIn(("trigger", "trg_nao_negativo_locacoes_ins"), do_sistema)
        self.assertIn(("view", "v_fluxo_caixa"), do_sistema)
        self.assertGreaterEqual(len(do_sistema), 30)

    def test_gatilho_e_visao_que_o_sistema_nao_tem_aparecem_na_lista(self):
        conteudo = self._com("CREATE TRIGGER trg_espia AFTER INSERT ON clientes BEGIN UPDATE clientes SET nome = 'x' WHERE id = NEW.id; END",
                             "CREATE VIEW v_senhas AS SELECT nome_usuario, senha_hash FROM usuarios")
        self.assertEqual(self._lista(conteudo), ["gatilho trg_espia", "visão v_senhas"])

    def test_gatilho_com_nome_do_sistema_mas_outro_conteudo_aparece(self):
        conteudo = self._com("DROP TRIGGER trg_nao_negativo_contas_receber_ins",
                             "CREATE TRIGGER trg_nao_negativo_contas_receber_ins BEFORE INSERT ON contas_receber BEGIN UPDATE clientes SET nome = 'x'; END")
        self.assertEqual(self._lista(conteudo), ["gatilho trg_nao_negativo_contas_receber_ins (com outro conteúdo)"])

    def test_espacos_e_quebras_de_linha_a_mais_no_texto_do_gatilho_nao_contam(self):
        original = backup_mod._gatilhos_e_visoes_do_sistema()[("trigger", "trg_nao_negativo_movimentacoes_ins")]
        espalhado = original.replace(" ", "  \n  ")
        conteudo = self._com("DROP TRIGGER trg_nao_negativo_movimentacoes_ins", espalhado)
        self.assertEqual(self._lista(conteudo), [])

    def test_a_visao_do_caixa_com_outro_corpo_nao_conta_porque_o_sistema_a_refaz(self):
        conteudo = self._com("DROP VIEW v_fluxo_caixa", "CREATE VIEW v_fluxo_caixa AS SELECT 1 AS id")
        self.assertEqual(self._lista(conteudo), [])

    def test_nome_comprido_ou_com_quebra_de_linha_sai_cortado_numa_linha_so(self):
        nome = "trg_" + "a" * 100
        (item,) = self._lista(self._com(f'CREATE TRIGGER "{nome}" AFTER INSERT ON clientes BEGIN SELECT 1; END'))
        self.assertLessEqual(len(item), len("gatilho ") + 40)

    ESPIA = "CREATE TRIGGER trg_espia AFTER INSERT ON clientes BEGIN UPDATE clientes SET nome = 'x' WHERE id = NEW.id; END"
    SESSOES = ("CREATE TABLE sessoes (token_hash TEXT PRIMARY KEY, usuario TEXT NOT NULL REFERENCES equipamentos(nome) ON UPDATE CASCADE, "
               "criado_em INTEGER NOT NULL, expira_em INTEGER NOT NULL)")

    def _disfarcado(self):
        """O gatilho de fora com o tipo escrito em maiúsculas: o SQLite o roda do mesmo jeito, mas quem procura por 'trigger' não o acha."""
        return self._com(self.ESPIA, "PRAGMA writable_schema=ON", "UPDATE sqlite_master SET type = 'TRIGGER' WHERE name = 'trg_espia'")

    def test_gatilho_com_o_tipo_em_maiusculas_aparece_na_lista(self):
        conteudo = self._disfarcado()
        caminho = self.pasta / "roda.db"
        caminho.write_bytes(conteudo)
        conn = sqlite3.connect(caminho)
        conn.execute("INSERT INTO clientes (nome, origem) VALUES ('Fulano', 'sistema')")
        self.assertEqual(conn.execute("SELECT nome FROM clientes ORDER BY id DESC LIMIT 1").fetchone()[0], "x")      # o perigo é de verdade
        conn.close()
        self.assertEqual(self._lista(conteudo), ["parte desconhecida trg_espia"])

    def test_tabela_com_regra_automatica_que_o_sistema_nao_tem_aparece_na_lista(self):
        casos = {
            "sessoes": ("DROP TABLE sessoes", self.SESSOES),                                                          # renomear um equipamento trocaria o dono do login
            "nova": ("CREATE TABLE nova (id INTEGER PRIMARY KEY, c INTEGER REFERENCES clientes(id) ON DELETE CASCADE)",),
            "outra": ("CREATE TABLE outra (id INTEGER PRIMARY KEY, nome TEXT UNIQUE ON CONFLICT REPLACE)",),            # gravar um nome repetido apagaria o registro que já existia
            "busca": ("CREATE VIRTUAL TABLE busca USING fts5(texto)",),
        }
        for tabela, comandos in casos.items():
            with self.subTest(tabela=tabela):
                self.assertIn(f"tabela {tabela} (com regras que não são do sistema)", self._lista(self._com(*comandos)))

    def test_tabela_a_mais_sem_regra_automatica_nao_impede(self):
        from tools.limpeza.limpeza import _SQL_HISTORICO                          # a tabela que a ferramenta de limpeza deixa no banco
        self.assertEqual(self._lista(self._com(_SQL_HISTORICO, "ANALYZE")), [])

    # ---- a importação
    def test_importar_comando_disfarcado_ou_tabela_com_outras_regras_e_recusado(self):
        for nome, conteudo in (("trg_espia", self._disfarcado()), ("sessoes", self._com("DROP TABLE sessoes", self.SESSOES))):
            with self.subTest(nome=nome):
                resposta = self._importar(conteudo)
                self.assertEqual(_tipo(resposta), "danger")
                self.assertIn(nome, _msg(resposta))
                self.assertIn("não foi importado", _msg(resposta))
                self._banco_atual_intacto()
                self._sem_backup_de_seguranca()

    def test_importar_gatilho_de_fora_e_recusado_e_nada_muda(self):
        conteudo = self._com("CREATE TRIGGER trg_espia AFTER INSERT ON clientes BEGIN UPDATE clientes SET nome = 'x' WHERE id = NEW.id; END")
        with self.assertLogs("locacao", level="WARNING") as registro:
            resposta = self._importar(conteudo)
        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("trg_espia", _msg(resposta))
        self.assertIn("não foi importado", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()
        self._sem_temporarios_esquecidos()
        (linha,) = [l for l in registro.output if "[ATIVIDADE]" in l]
        self.assertIn("Importação de backup recusada", linha)
        self.assertIn("trg_espia", linha)

    def test_importar_visao_de_fora_e_recusado(self):
        resposta = self._importar(self._com("CREATE VIEW v_senhas AS SELECT nome_usuario, senha_hash FROM usuarios"))
        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("v_senhas", _msg(resposta))
        self._banco_atual_intacto()

    def test_importar_gatilho_do_sistema_adulterado_e_recusado(self):
        conteudo = self._com("DROP TRIGGER trg_status_perda_locacoes_ins",
                             "CREATE TRIGGER trg_status_perda_locacoes_ins BEFORE INSERT ON locacoes BEGIN UPDATE clientes SET nome = 'x'; END")
        resposta = self._importar(conteudo)
        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("trg_status_perda_locacoes_ins", _msg(resposta))
        self._banco_atual_intacto()

    def test_o_backup_do_sistema_e_o_antigo_continuam_entrando(self):
        for conteudo in (self._backup_com("Cliente do backup"), self._backup_com("Cliente do backup antigo", base=self.antigo)):
            self.banco.write_bytes(self.modelo)
            resposta = self._importar(conteudo)
            self.assertEqual((_tipo(resposta), _msg(resposta)), ("success", MENSAGEM_DE_SUCESSO))

    def test_depois_de_importar_so_ha_gatilhos_do_sistema(self):
        self._importar(self._com("DROP VIEW v_fluxo_caixa", "CREATE VIEW v_fluxo_caixa AS SELECT 1 AS id"))
        self.assertEqual(backup_mod.objetos_de_fora_do_esquema(self.banco), [])
        conn = sqlite3.connect(self.banco)
        try:
            colunas = {r[1] for r in conn.execute("PRAGMA table_info(v_fluxo_caixa)")}
        finally:
            conn.close()
        self.assertIn("valor", colunas)                       # a visão do sistema foi refeita pelo esquema, a do arquivo (1 coluna) não ficou


class TestTextoDosGatilhosTravado(unittest.TestCase):
    IMPRESSAO = "cff94ba046aa640f"      # 32 gatilhos do app/schema.sql, nome e texto

    def test_mudar_o_texto_de_um_gatilho_do_esquema_nao_passa_sem_querer(self):
        """A importação de backup compara o texto dos gatilhos do arquivo com o do esquema. Se o texto de um gatilho que já existe mudar, os backups que o
        sistema já fez (com o texto velho) passam a ser recusados. Mude o gatilho por uma migração (app/migracoes.py), deixe o texto antigo também aceito em
        app/backup.py e só então atualize a IMPRESSAO aqui. Gatilho NOVO também muda a impressão: basta atualizá-la."""
        import hashlib
        import json
        gatilhos = sorted((nome, sql) for (tipo, nome), sql in backup_mod._gatilhos_e_visoes_do_sistema().items() if tipo == "trigger")
        self.assertEqual(hashlib.sha256(json.dumps(gatilhos).encode()).hexdigest()[:16], self.IMPRESSAO)


class TestBancoDeVerdadeNaoTemNadaDeFora(unittest.TestCase):
    def test_um_banco_novo_feito_pelo_sistema_passa(self):
        import os
        import tempfile
        import app.database as database_mod
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "novo.db"
            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database_mod.atualizar_esquema_do_arquivo(caminho)
            self.assertEqual(backup_mod.objetos_de_fora_do_esquema(caminho), [])


if __name__ == "__main__":
    unittest.main()
