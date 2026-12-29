"""Testes: o "Restaurar Backup.bat" (tools/restaurar_backup.py). Avaliação de recuperação de desastre de 21/10/2026 (REC-07 e REC-09).

O passo a passo manual de restaurar esquecia dois arquivos: o locacao.db-wal e o locacao.db-shm que ficam ao lado do banco quando o sistema cai. Colar o backup por cima do banco e
deixar o -wal antigo ali faz o SQLite reaplicar o diário velho sobre o banco novo ("database disk image is malformed" ou dados misturados). A ferramenta faz tudo: confere o backup (inteiro e
selo), guarda o banco de agora COM os arquivos auxiliares dele, coloca o backup no lugar e, se algo falhar no meio, volta ao que era.

Roda sobre bancos SQLite em pastas temporárias; nunca toca o banco real. As respostas que a pessoa digitaria vêm de funções falsas.

Rodar com:
    python -m unittest tests.test_restaurar_backup
"""
import datetime
import errno
import http.server
import json
import os
import shutil
import sqlite3
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
import app.backup as backup_mod
from tests.ajuda_backup import clientes, criar_banco, pasta_de_backups_de_teste, pasta_temporaria
from tools import restaurar_backup as script

RAIZ = Path(__file__).resolve().parent.parent


def _tabela(caminho, tabela):
    conn = sqlite3.connect(f"file:{Path(caminho).as_posix()}?immutable=1", uri=True)
    try:
        return [tuple(r) for r in conn.execute(f"SELECT * FROM {tabela} ORDER BY 1")]
    finally:
        conn.close()


def _cliente(caminho, nome):
    conn = sqlite3.connect(caminho)
    conn.execute("INSERT INTO clientes (nome, origem, observacoes) VALUES (?, 'sistema', 'x')", (nome,))
    conn.commit()
    conn.close()


class _Falas:
    """O que a pessoa digitaria, na ordem; o que o script mostra fica em `.tela`."""

    def __init__(self, *respostas):
        self.respostas, self.tela = list(respostas), []

    def entrada(self, pergunta):
        self.tela.append(pergunta)
        if not self.respostas:
            raise EOFError
        return self.respostas.pop(0)

    def saida(self, texto=""):
        self.tela.append(texto)

    def texto(self):
        return "\n".join(self.tela)


class _Base(unittest.TestCase):
    def setUp(self):
        self.pasta = pasta_temporaria(self)
        self.data = self.pasta / "data"
        self.data.mkdir()
        self.banco = criar_banco(self.data / "locacao.db")
        _cliente(self.banco, "Cliente do backup")
        self.pasta_de_backups = pasta_de_backups_de_teste(self, self.banco)
        self.backup = backup_mod.criar_backup()                         # o backup bom, com o selo
        _cliente(self.banco, "Cliente lançado depois do backup")        # o que se perde na volta

    def _sobras(self):
        return sorted(p.name for p in self.data.iterdir() if p.is_file())

    def _banco_intacto(self):
        self.assertEqual(clientes(self.banco), ["Cliente do backup", "Cliente lançado depois do backup"])
        self.assertFalse(Path(str(self.banco) + ".restaurando").exists(), "sobrou a cópia temporária")

    def _com_o_selo_quebrado(self, nome="alterado.db"):
        """Um backup que ainda passa na conferência do SQLite, mas cujo conteúdo foi mexido depois do selo (um CPF que vira outra coisa)."""
        alterado = self.pasta / nome
        shutil.copyfile(self.backup, alterado)
        conn = sqlite3.connect(alterado)
        conn.execute("UPDATE clientes SET nome = 'XPF' WHERE nome = 'Cliente do backup'")
        conn.commit()
        conn.close()
        self.assertTrue(backup_mod.arquivo_integro(alterado))
        self.assertEqual(backup_mod.conferir_selo(alterado)[0], "nao_confere")
        return alterado


class TestRestaurar(_Base):
    def test_o_backup_vira_o_banco_e_o_de_agora_e_guardado_sem_apagar(self):
        resultado = script.restaurar(self.backup, self.banco, agora=datetime.datetime(2026, 10, 21, 18, 30, 5))

        self.assertEqual(clientes(self.banco), ["Cliente do backup"])
        guardado = resultado["guardado"]
        self.assertEqual(guardado.name, "locacao_com_problema_20261021_183005.db")
        self.assertEqual(clientes(guardado), ["Cliente do backup", "Cliente lançado depois do backup"])      # nada foi apagado
        self.assertEqual(resultado["selo"], "confere")
        self.assertTrue(backup_mod.arquivo_integro(self.banco))

    def test_o_backup_original_continua_onde_estava(self):
        antes = Path(self.backup).read_bytes()
        script.restaurar(self.backup, self.banco)
        self.assertEqual(Path(self.backup).read_bytes(), antes)

    def test_os_usuarios_e_as_senhas_voltam_a_ser_os_do_backup(self):
        conn = sqlite3.connect(self.banco)
        conn.execute("UPDATE usuarios SET senha_hash = 'hash-de-outro-computador'")                  # o banco de agora tem outras senhas
        conn.commit()
        conn.close()
        script.restaurar(self.backup, self.banco)
        self.assertEqual(_tabela(self.banco, "usuarios"), _tabela(self.backup, "usuarios"))

    def _com_auth(self):
        def conectar():
            conn = sqlite3.connect(self.banco)
            conn.row_factory = sqlite3.Row
            return conn
        patcher = mock.patch.object(auth, "get_connection", conectar)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_login_encerrado_nao_volta_a_valer_nem_copiando_o_backup_a_mao(self):
        """Decisão do dono, 29/12/2026: depois de restaurar, todos entram de novo com a senha."""
        self._com_auth()
        usuario = _tabela(self.banco, "usuarios")[0][1]
        token = auth.criar_sessao(usuario)
        completo, sem_selo = backup_mod.criar_backup(prefixo="a"), backup_mod.criar_backup(prefixo="b", com_selo=False)
        self.assertEqual(auth.usuario_da_sessao(token), usuario)                  # fazer o backup não desconecta ninguém
        auth.encerrar_sessao(token)
        for arquivo in (completo, sem_selo):
            with self.subTest(arquivo=arquivo.name):
                self.assertEqual(_tabela(arquivo, "sessoes"), [])
                shutil.copyfile(arquivo, self.banco)                              # o jeito manual do README
                self.assertIsNone(auth.usuario_da_sessao(token))
        self.assertEqual(backup_mod.conferir_selo(completo)[0], "confere")

    def test_restaurar_um_backup_de_antes_que_ainda_guarda_logins_apaga_eles(self):
        self._com_auth()
        usuario = _tabela(self.banco, "usuarios")[0][1]
        token = auth.criar_sessao(usuario)
        antigo = self.pasta / "antigo.db"
        shutil.copyfile(self.backup, antigo)
        conn = sqlite3.connect(antigo)
        conn.executemany("INSERT INTO sessoes VALUES (?, ?, ?, ?)", _tabela(self.banco, "sessoes"))
        conn.commit()
        conn.close()
        backup_mod.selar_backup(antigo)
        auth.encerrar_sessao(token)
        antes = antigo.read_bytes()

        falas = _Falas()
        with mock.patch.object(script, "sistema_aberto", return_value=False):
            self.assertEqual(script.principal(["--arquivo", str(antigo), "--sim"], falas.entrada, falas.saida, banco=self.banco), 0, falas.texto())

        self.assertEqual(_tabela(self.banco, "sessoes"), [])
        self.assertIsNone(auth.usuario_da_sessao(token))
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])
        self.assertIn("todos precisam entrar de novo com a senha", falas.texto())
        self.assertEqual(antigo.read_bytes(), antes)                              # o arquivo escolhido não muda

    def test_falha_ao_apagar_os_logins_nao_altera_nada(self):
        with mock.patch.object(backup_mod, "apagar_os_logins", side_effect=sqlite3.OperationalError("disk I/O error")):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco)
        self.assertIn("Nada foi alterado", str(erro.exception))
        self._banco_intacto()

    def test_o_wal_e_o_shm_esquecidos_vao_junto_com_o_banco_antigo_e_nao_estragam_o_restaurado(self):
        """O defeito do passo a passo manual (REC-07): sobrava o -wal do banco velho ao lado do banco restaurado. Aqui o -wal é um de verdade, de uma queda."""
        conn = sqlite3.connect(self.banco)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO clientes (nome, origem, observacoes) VALUES ('Cliente só no diário', 'sistema', 'x')")
        conn.commit()
        queda = self.pasta / "queda"
        queda.mkdir()
        for sufixo in ("", "-wal"):
            shutil.copyfile(str(self.banco) + sufixo, str(queda / "locacao.db") + sufixo)           # o que a queda deixa: o banco e o diário, sem a janela fechar direito
        conn.close()
        banco_caido = queda / "locacao.db"
        self.assertGreater(Path(str(banco_caido) + "-wal").stat().st_size, 0)
        Path(str(banco_caido) + "-shm").write_bytes(b"\0" * 32768)

        resultado = script.restaurar(self.backup, banco_caido)

        self.assertEqual(sorted(p.name for p in queda.iterdir() if not p.name.startswith("locacao_com_problema")), ["locacao.db"])         # nenhum auxiliar ao lado do restaurado
        guardado = resultado["guardado"]
        self.assertGreater(Path(str(guardado) + "-wal").stat().st_size, 0)                                # o diário do banco velho ficou com o banco velho
        self.assertTrue(Path(str(guardado) + "-shm").exists())
        conn = sqlite3.connect(banco_caido)                                                              # aberto do jeito normal (não "só para ler"): é o que o sistema faz
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual([r[0] for r in conn.execute("SELECT nome FROM clientes ORDER BY id")], ["Cliente do backup"])
        finally:
            conn.close()

    def test_sem_banco_de_agora_um_computador_novo_so_recebe_o_backup(self):
        novo = self.pasta / "computador_novo" / "data" / "locacao.db"
        resultado = script.restaurar(self.backup, novo)
        self.assertIsNone(resultado["guardado"])
        self.assertEqual(clientes(novo), ["Cliente do backup"])
        self.assertEqual(sorted(p.name for p in novo.parent.iterdir()), ["locacao.db"])

    def test_restaurar_duas_vezes_no_mesmo_segundo_nao_perde_o_primeiro_guardado(self):
        agora = datetime.datetime(2026, 10, 21, 18, 30, 5)
        primeiro = script.restaurar(self.backup, self.banco, agora=agora)["guardado"]
        _cliente(self.banco, "Cliente do segundo banco")
        segundo = script.restaurar(self.backup, self.banco, agora=agora)["guardado"]                  # o mesmo segundo: o nome do segundo guardado não pode ser o do primeiro
        self.assertNotEqual(primeiro, segundo)
        self.assertEqual(segundo.name, "locacao_com_problema_20261021_183005_2.db")
        self.assertEqual(clientes(primeiro), ["Cliente do backup", "Cliente lançado depois do backup"])
        self.assertEqual(clientes(segundo), ["Cliente do backup", "Cliente do segundo banco"])

    def test_backup_de_versao_antiga_sem_selo_pode_ser_usado_e_a_situacao_avisa(self):
        antigo = backup_mod.criar_backup("antigo", com_selo=False)
        self.assertEqual(backup_mod.conferir_selo(antigo)[0], "sem_selo")
        pode, texto = script.situacao_do_backup(antigo)
        self.assertTrue(pode)
        self.assertIn("não tem selo", texto)
        self.assertEqual(script.restaurar(antigo, self.banco)["selo"], "sem_selo")
        self.assertEqual(clientes(self.banco), ["Cliente do backup", "Cliente lançado depois do backup"])


class TestRecusas(_Base):
    def test_backup_com_o_selo_quebrado_e_recusado_e_o_banco_fica_como_estava(self):
        alterado = self._com_o_selo_quebrado()
        pode, texto = script.situacao_do_backup(alterado)
        self.assertFalse(pode)
        self.assertIn("ALTERADO", texto)
        with self.assertRaises(script.RestauroRecusado) as erro:
            script.restaurar(alterado, self.banco)
        self.assertIn("Não vou usar este arquivo", str(erro.exception))
        self._banco_intacto()
        self.assertEqual(self._sobras(), ["locacao.db"])

    def test_backup_com_texto_que_nao_pode_ser_lido_e_recusado(self):
        """Um byte trocado que deixa um texto inválido: o integrity_check do SQLite diz "ok", mas o sistema daria erro ao ler esse registro."""
        ilegivel = self.pasta / "ilegivel.db"
        shutil.copyfile(self.backup, ilegivel)
        conn = sqlite3.connect(ilegivel)
        conn.execute("UPDATE clientes SET nome = CAST(X'43FFFE' AS TEXT) WHERE nome = 'Cliente do backup'")
        conn.commit()
        conn.close()
        self.assertTrue(backup_mod.arquivo_integro(ilegivel))
        pode, texto = script.situacao_do_backup(ilegivel)
        self.assertFalse(pode)
        self.assertIn("DANIFICADO", texto)
        self.assertIn("lida por inteiro", texto)
        with self.assertRaises(script.RestauroRecusado):
            script.restaurar(ilegivel, self.banco)
        self._banco_intacto()

    def test_arquivo_que_nao_e_banco_e_recusado(self):
        lixo = self.pasta / "lixo.db"
        lixo.write_bytes(b"isto nao e um banco de dados " * 200)
        pode, texto = script.situacao_do_backup(lixo)
        self.assertFalse(pode)
        self.assertIn("DANIFICADO", texto)
        with self.assertRaises(script.RestauroRecusado):
            script.restaurar(lixo, self.banco)
        self._banco_intacto()

    def test_banco_que_nao_e_do_sistema_e_recusado(self):
        de_outro = self.pasta / "de_outro_programa.db"
        conn = sqlite3.connect(de_outro)
        conn.execute("CREATE TABLE coisas (a TEXT)")
        conn.commit()
        conn.close()
        pode, texto = script.situacao_do_backup(de_outro)
        self.assertFalse(pode)
        self.assertIn("não parece um backup deste sistema", texto)
        with self.assertRaises(script.RestauroRecusado):
            script.restaurar(de_outro, self.banco)
        self._banco_intacto()

    def test_backup_com_comando_escondido_ou_tabela_com_outras_regras_e_recusado(self):
        """A mesma conferência da tela Importar Backup. O selo não vê isso: ele confere os dados, e não os comandos e as regras das tabelas."""
        espia = "CREATE TRIGGER trg_espia AFTER INSERT ON clientes BEGIN UPDATE clientes SET nome = 'x' WHERE id = NEW.id; END"
        casos = {
            "gatilho trg_espia": (espia,),
            "parte desconhecida trg_espia": (espia, "PRAGMA writable_schema=ON", "UPDATE sqlite_master SET type = 'TRIGGER' WHERE name = 'trg_espia'"),
            "tabela sessoes": ("DROP TABLE sessoes", "CREATE TABLE sessoes (token_hash TEXT PRIMARY KEY, usuario TEXT NOT NULL REFERENCES equipamentos(nome) ON UPDATE CASCADE, "
                               "criado_em INTEGER NOT NULL, expira_em INTEGER NOT NULL)"),
        }
        for numero, (parte, comandos) in enumerate(casos.items()):
            with self.subTest(parte=parte):
                preparado = self.pasta / f"preparado_{numero}.db"
                shutil.copyfile(self.backup, preparado)
                conn = sqlite3.connect(preparado)
                for comando in comandos:
                    conn.execute(comando)
                conn.commit()
                conn.close()
                self.assertEqual(backup_mod.conferir_selo(preparado)[0], "confere")
                pode, texto = script.situacao_do_backup(preparado)
                self.assertFalse(pode)
                self.assertIn(parte, texto)
                self.assertIn("não use", texto)
                with self.assertRaises(script.RestauroRecusado):
                    script.restaurar(preparado, self.banco)
                self._banco_intacto()

    def test_arquivo_que_nao_existe_e_recusado(self):
        self.assertEqual(script.situacao_do_backup(self.pasta / "nao_existe.db"), (False, "o arquivo não existe"))
        with self.assertRaises(script.RestauroRecusado):
            script.restaurar(self.pasta / "nao_existe.db", self.banco)
        self._banco_intacto()

    def test_sem_espaco_para_copiar_diz_isso_e_nao_deixa_nada_pela_metade(self):
        def encher(origem, destino, *a, **k):
            Path(destino).write_bytes(b"metade")
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(script.shutil, "copyfile", side_effect=encher):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco)
        self.assertIn("sem espaço", str(erro.exception))
        self.assertIn("Nada foi alterado", str(erro.exception))
        self._banco_intacto()
        self.assertEqual(self._sobras(), ["locacao.db"])

    def test_copia_que_chega_alterada_e_recusada_antes_de_trocar_qualquer_coisa(self):
        original = shutil.copyfile

        def copiar_com_defeito(origem, destino, *a, **k):
            resultado = original(origem, destino, *a, **k)
            conn = sqlite3.connect(destino)
            conn.execute("UPDATE clientes SET nome = 'XPF' WHERE nome = 'Cliente do backup'")
            conn.commit()
            conn.close()
            return resultado
        with mock.patch.object(script.shutil, "copyfile", side_effect=copiar_com_defeito):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco)
        self.assertIn("saiu com defeito", str(erro.exception))
        self._banco_intacto()
        self.assertEqual(self._sobras(), ["locacao.db"])

    def test_banco_em_uso_por_outro_programa_volta_tudo_ao_lugar(self):
        """A troca falha no último passo (o antivírus segurando o arquivo): o banco de agora, com o -wal e o -shm, volta ao lugar."""
        Path(str(self.banco) + "-wal").write_bytes(b"diario do banco de agora")
        Path(str(self.banco) + "-shm").write_bytes(b"memoria do banco de agora")
        original = os.replace

        def trocar(origem, destino, *a, **k):
            if Path(destino) == self.banco and str(origem).endswith(".restaurando"):                      # só a colocação do backup no lugar do banco falha
                raise PermissionError(errno.EACCES, "Acesso negado")
            return original(origem, destino, *a, **k)
        with mock.patch.object(script.os, "replace", side_effect=trocar):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco)
        self.assertIn("em uso por outro programa", str(erro.exception))
        self.assertIn("Nada foi alterado", str(erro.exception))
        self._banco_intacto()
        self.assertEqual(Path(str(self.banco) + "-wal").read_bytes(), b"diario do banco de agora")
        self.assertEqual(Path(str(self.banco) + "-shm").read_bytes(), b"memoria do banco de agora")
        self.assertEqual(self._sobras(), ["locacao.db", "locacao.db-shm", "locacao.db-wal"])

    def test_se_nem_a_volta_ao_lugar_der_certo_a_mensagem_diz_onde_o_banco_de_antes_ficou(self):
        """Nunca dizer "nada foi alterado" quando o banco de antes está guardado com outro nome: a pessoa precisa saber onde ele está."""
        def sempre_em_uso(origem, destino, *a, **k):
            if Path(destino) == self.banco:
                raise PermissionError(errno.EACCES, "Acesso negado")
            return os.rename(origem, destino)
        with mock.patch.object(script.os, "replace", side_effect=sempre_em_uso):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco, agora=datetime.datetime(2026, 10, 21, 18, 30, 5))
        mensagem = str(erro.exception)
        self.assertNotIn("Nada foi alterado", mensagem)
        self.assertIn("locacao_com_problema_20261021_183005.db", mensagem)
        self.assertIn("renomeie", mensagem)
        guardado = self.data / "locacao_com_problema_20261021_183005.db"
        self.assertEqual(clientes(guardado), ["Cliente do backup", "Cliente lançado depois do backup"])      # o banco de antes está inteiro, só com outro nome
        self.assertFalse(Path(str(self.banco) + ".restaurando").exists())

    def test_se_o_banco_novo_nao_passar_na_conferencia_depois_da_troca_volta_ao_de_antes(self):
        original = backup_mod.arquivo_integro

        def so_o_banco_falha(caminho):
            return False if Path(caminho) == self.banco else original(caminho)
        with mock.patch.object(script.backups, "arquivo_integro", side_effect=so_o_banco_falha):
            with self.assertRaises(script.RestauroRecusado) as erro:
                script.restaurar(self.backup, self.banco)
        self.assertIn("Voltei ao banco que havia antes", str(erro.exception))
        self._banco_intacto()
        self.assertEqual(self._sobras(), ["locacao.db"])


class TestListaDeBackups(_Base):
    def _arquivo(self, nome, conteudo=b"x"):
        caminho = self.pasta / "lista" / nome
        caminho.parent.mkdir(exist_ok=True)
        caminho.write_bytes(conteudo)
        return caminho

    def test_do_mais_novo_ao_mais_velho_pela_data_do_nome(self):
        velho = self._arquivo("locacao_20260901_080000.db")
        novo = self._arquivo("locacao_20261020_231500.db")
        meio = self._arquivo("locacao_antes-atualizacao_20261001_120000.db")
        outro = self._arquivo("anotacoes.txt")
        self.assertEqual(script.listar_backups(self.pasta / "lista"), [novo, meio, velho])
        self.assertNotIn(outro, script.listar_backups(self.pasta / "lista"))

    def test_mostra_so_os_mais_novos_e_pasta_que_nao_existe_da_lista_vazia(self):
        for dia in range(1, 16):
            self._arquivo(f"locacao_202610{dia:02d}_100000.db")
        self.assertEqual(len(script.listar_backups(self.pasta / "lista")), script.QUANTOS_MOSTRAR)
        self.assertEqual(script.listar_backups(self.pasta / "nao_existe"), [])

    def test_a_data_vem_do_carimbo_do_nome_e_senao_da_data_do_arquivo(self):
        self.assertEqual(script.quando_do_backup(self._arquivo("locacao_20261020_231500.db")), datetime.datetime(2026, 10, 20, 23, 15, 0))
        sem_carimbo = self._arquivo("copia_do_pendrive.db")
        os.utime(sem_carimbo, (1_760_000_000, 1_760_000_000))
        self.assertEqual(script.quando_do_backup(sem_carimbo), datetime.datetime.fromtimestamp(1_760_000_000))
        quebrado = self._arquivo("locacao_20269999_999999.db")
        self.assertIsInstance(script.quando_do_backup(quebrado), datetime.datetime)

    def test_o_tipo_do_backup_pelo_nome(self):
        self.assertIn("atualização", script.tipo_do_backup("locacao_antes-x_20261020_231500.db"))
        self.assertIn("pendrive", script.tipo_do_backup("locacao_pendrive_20261020_231500.db"))
        self.assertIn("fechar", script.tipo_do_backup("locacao_ao-fechar_20261020_231500.db"))
        self.assertIn("antes de importar", script.tipo_do_backup("locacao_pre_importacao_20261020_231500.db"))
        self.assertIn("automático", script.tipo_do_backup("locacao_20261020_231500.db"))

    def test_escolher_pelo_numero_pelo_caminho_ou_o_mais_novo_que_esta_ok(self):
        a, b, c = (self.pasta / n for n in ("a.db", "b.db", "c.db"))
        b.write_bytes(b"x")
        situacoes = {a: (False, "ruim"), b: (True, "ok"), c: (True, "ok")}
        falas = _Falas()
        self.assertEqual(script.escolher([a, b, c], "", situacoes, falas.saida), b)                   # Enter: o mais novo que está ok (pula o primeiro, que está ruim)
        self.assertEqual(script.escolher([a, b, c], "3", situacoes, falas.saida), c)
        self.assertEqual(script.escolher([a, b, c], f'"{b}"', situacoes, falas.saida), b)               # arrastar o arquivo para a janela coloca aspas
        self.assertIsNone(script.escolher([a, b, c], "9", situacoes, falas.saida))                    # número fora da lista é tratado como caminho: não existe
        self.assertIn("Não achei esse arquivo", falas.texto())
        self.assertIsNone(script.escolher([a], "", {a: (False, "ruim")}, falas.saida))                # nenhum ok


class _ServidorDeSaude:
    """Um servidor de mentira na porta de teste, respondendo ao /saude como o sistema responde."""

    def __init__(self, resposta):
        corpo = json.dumps(resposta).encode("utf-8")

        class Atendente(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *a):
                pass
        self.servidor = http.server.HTTPServer(("127.0.0.1", 0), Atendente)
        self.porta = self.servidor.server_address[1]
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def fechar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


class TestSistemaAberto(unittest.TestCase):
    def test_reconhece_o_sistema_de_pe_pela_porta(self):
        servidor = _ServidorDeSaude({"ok": True, "sistema": "locacao"})
        self.addCleanup(servidor.fechar)
        self.assertTrue(script.sistema_aberto(servidor.porta))

    def test_outro_programa_na_porta_nao_conta(self):
        servidor = _ServidorDeSaude({"ok": True, "sistema": "outra-coisa"})
        self.addCleanup(servidor.fechar)
        self.assertFalse(script.sistema_aberto(servidor.porta))

    def test_porta_sem_ninguem_nao_conta(self):
        servidor = _ServidorDeSaude({})
        porta = servidor.porta
        servidor.fechar()
        self.assertFalse(script.sistema_aberto(porta))

    def test_a_porta_vem_do_ambiente_quando_nao_e_dada(self):
        servidor = _ServidorDeSaude({"sistema": "locacao"})
        self.addCleanup(servidor.fechar)
        with mock.patch.dict(os.environ, {"LOCACAO_PORTA": str(servidor.porta)}):
            self.assertTrue(script.sistema_aberto())


class TestPrincipal(_Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(script, "sistema_aberto", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _rodar(self, *respostas, argv=()):
        falas = _Falas(*respostas)
        codigo = script.principal(list(argv), entrada=falas.entrada, saida=falas.saida, banco=self.banco, pasta_de_backups=self.pasta_de_backups)
        return codigo, falas

    def test_enter_usa_o_mais_novo_que_esta_ok_e_sim_confirma(self):
        codigo, falas = self._rodar("", "SIM")
        self.assertEqual(codigo, 0)
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])
        texto = falas.texto()
        self.assertIn("Pronto: o backup foi colocado no lugar do banco.", texto)
        self.assertIn("locacao_com_problema_", texto)
        self.assertIn("precisa ser lançado de novo", texto)                                       # o que foi lançado depois do backup se perde: a pessoa é avisada ANTES de confirmar
        self.assertLess(texto.index("precisa ser lançado de novo"), texto.index("Digite SIM"))
        self.assertIn("inteiro e com o selo conferido", texto)

    def test_qualquer_resposta_que_nao_seja_sim_cancela_sem_alterar_nada(self):
        for resposta in ("", "não", "s", "talvez"):
            with self.subTest(resposta=resposta):
                codigo, falas = self._rodar("", resposta)
                self.assertEqual(codigo, 1)
                self.assertIn("Cancelado. Nada foi alterado.", falas.texto())
                self._banco_intacto()

    def test_escolher_o_backup_pelo_numero_da_lista(self):
        codigo, falas = self._rodar("1", "sim")
        self.assertEqual(codigo, 0)
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])
        self.assertIn("1) ", falas.texto())

    def test_o_arquivo_do_pendrive_pelo_caminho_digitado_com_aspas(self):
        pendrive = self.pasta / "pendrive"
        pendrive.mkdir()
        copia = pendrive / "locacao_pendrive_20261020_231500.db"
        shutil.copyfile(self.backup, copia)
        codigo, falas = self._rodar(f'"{copia}"', "sim")
        self.assertEqual(codigo, 0)
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])

    def test_pelas_opcoes_arquivo_e_sim_nao_pergunta_nada(self):
        codigo, falas = self._rodar(argv=["--arquivo", str(self.backup), "--sim"])
        self.assertEqual(codigo, 0)                                                                    # (sem respostas na fila: se perguntasse, o EOFError cancelaria)
        self.assertNotIn("Digite", falas.texto())
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])

    def test_backup_com_o_selo_quebrado_nao_pode_ser_usado_nem_confirmando(self):
        alterado = self._com_o_selo_quebrado()
        codigo, falas = self._rodar(argv=["--arquivo", str(alterado), "--sim"])
        self.assertEqual(codigo, 1)
        self.assertIn("Este backup não pode ser usado. Nada foi alterado.", falas.texto())
        self._banco_intacto()

    def test_a_lista_mostra_o_backup_alterado_como_nao_use_e_enter_pula_ele(self):
        mais_novo = self._com_o_selo_quebrado("locacao_20991231_235959.db")
        shutil.move(mais_novo, self.pasta_de_backups / mais_novo.name)
        codigo, falas = self._rodar("", "sim")
        self.assertIn("ALTERADO", falas.texto())
        self.assertEqual(codigo, 0)
        self.assertEqual(clientes(self.banco), ["Cliente do backup"])                                  # o do selo bom foi usado; o alterado (que tem 'XPF') ficou de fora

    def test_arquivo_que_nao_existe_nao_altera_nada(self):
        codigo, falas = self._rodar(argv=["--arquivo", str(self.pasta / "nao_existe.db"), "--sim"])
        self.assertEqual(codigo, 1)
        self.assertIn("Não achei esse arquivo", falas.texto())
        self._banco_intacto()

    def test_sem_nenhum_backup_na_pasta_diz_isso_e_nao_escolhe_nada(self):
        vazia = self.pasta / "vazia"
        falas = _Falas("")
        codigo = script.principal([], entrada=falas.entrada, saida=falas.saida, banco=self.banco, pasta_de_backups=vazia)
        self.assertEqual(codigo, 1)
        self.assertIn("Não achei backups na pasta", falas.texto())
        self.assertIn("Nada foi alterado", falas.texto())
        self._banco_intacto()

    def test_com_o_sistema_aberto_recusa_antes_de_qualquer_pergunta(self):
        with mock.patch.object(script, "sistema_aberto", return_value=True):
            codigo, falas = self._rodar("", "sim")
        self.assertEqual(codigo, 1)
        self.assertIn("O sistema está aberto neste computador", falas.texto())
        self.assertNotIn("Digite", falas.texto())
        self._banco_intacto()

    def test_janela_sem_teclado_e_ctrl_c_cancelam_sem_alterar_nada(self):
        codigo, falas = self._rodar()                                                                  # a primeira pergunta já encontra a entrada fechada (EOFError)
        self.assertEqual(codigo, 1)
        self.assertIn("Cancelado. Nada foi alterado.", falas.texto())
        with mock.patch.object(script, "restaurar", side_effect=KeyboardInterrupt):
            codigo, falas = self._rodar("", "sim")
        self.assertEqual(codigo, 1)
        self._banco_intacto()

    def test_uma_recusa_no_meio_da_troca_e_mostrada_e_devolve_1(self):
        with mock.patch.object(script, "restaurar", side_effect=script.RestauroRecusado("O computador está sem espaço.")):
            codigo, falas = self._rodar("", "sim")
        self.assertEqual(codigo, 1)
        self.assertIn("O computador está sem espaço.", falas.texto())
        self.assertNotIn("Pronto", falas.texto())


class TestOBat(unittest.TestCase):
    def test_o_bat_chama_o_script_com_o_python_do_sistema(self):
        texto = (RAIZ / "Ferramentas" / "Restaurar Backup.bat").read_text(encoding="ascii")
        self.assertIn(r"tools\restaurar_backup.py", texto)
        self.assertIn(".venv", texto)
        self.assertTrue((RAIZ / "tools" / "restaurar_backup.py").is_file())

    def test_o_roteiro_para_o_pendrive_cita_o_bat_e_os_arquivos_auxiliares(self):
        texto = (RAIZ / backup_mod.NOME_DO_ROTEIRO).read_text(encoding="utf-8-sig")
        self.assertIn("Restaurar Backup.bat", texto)
        self.assertIn("locacao.db-wal", texto)
        self.assertIn("locacao.db-shm", texto)


if __name__ == "__main__":
    unittest.main()
