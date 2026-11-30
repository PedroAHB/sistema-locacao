"""Testes da correção dos achados DUR-01 a DUR-04 do teste de durabilidade de 16/10/2026 (quedas forçadas, relógio errado).

- DUR-01: "Importar Backup" não copia mais o arquivo novo POR CIMA do banco ao vivo (se o computador caía no meio, o banco ficava ilegível e o sistema
  não abria): o arquivo novo é escrito ao lado do banco, conferido e trocado por nome (troca atômica); o diário (-wal) é levado para o arquivo
  principal antes da troca. Se o banco não abrir mesmo assim, o lançador diz qual backup usar.
- DUR-02: a limpeza de backups antigos não mede a idade pelo relógio de agora (um relógio adiantado em um ano apagava 195 de 200 backups): mede pelo
  backup mais novo do mesmo período, apaga no máximo 25 por vez.
- DUR-03: um backup é escrito num arquivo .parcial e só vira .db depois de conferido; o que uma queda deixou pela metade é separado na abertura e um
  arquivo sem as tabelas do sistema (banco vazio) não vale como backup.
- DUR-04: backup com data do futuro (relógio atrasado) não esconde a falta de um backup de verdade, não trava o backup da abertura e o Dashboard avisa.

Roda em pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_durabilidade_do_backup
"""
import asyncio
import io
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime as datetime_real, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.database as database_mod
import run
from app.routers import config as config_router
from starlette.datastructures import UploadFile
from tests.ajuda_servidor import BaseComServidor

SENHAS_DE_TESTE = {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}
DIA = 86400


def _msg(resposta):
    return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])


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
        cls._pasta_modelo = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        modelo = Path(cls._pasta_modelo.name) / "modelo.db"
        with mock.patch.dict(os.environ, SENHAS_DE_TESTE):
            database_mod.atualizar_esquema_do_arquivo(modelo)
        cls.modelo = modelo.read_bytes()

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
        for modulo, alvo, valor in ((backup_mod, "DB_PATH", self.banco), (backup_mod, "BACKUP_DIR", self.backups), (config_router, "DB_PATH", self.banco)):
            patcher = mock.patch.object(modulo, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, SENHAS_DE_TESTE)
        env.start()
        self.addCleanup(env.stop)

    def _datar(self, arquivo, dias_atras=0.0, horas_atras=0.0):
        quando = time.time() - dias_atras * DIA - horas_atras * 3600
        os.utime(arquivo, (quando, quando))

    def _fazer_backups(self, idades_em_dias, prefixo="x"):
        """Arquivos de backup de mentira (pequenos; a poda só olha nome e data) com as idades dadas, do mais velho ao mais novo."""
        self.backups.mkdir(exist_ok=True)
        feitos = []
        for n, idade in enumerate(idades_em_dias):
            arquivo = self.backups / f"locacao_{prefixo}_{n:04d}.db"
            arquivo.write_bytes(b"x" * 50)
            self._datar(arquivo, dias_atras=idade)
            feitos.append(arquivo)
        return feitos


# ------------------------------------------------------------------------------------------------------------------------------ DUR-01
class TestImportacaoNaoReescreveOBancoAoVivo(_Base):
    def _importar(self, conteudo):
        arquivo = UploadFile(file=io.BytesIO(conteudo), filename="backup.db")
        return asyncio.run(config_router.importar_banco(arquivo=arquivo, confirmar="1"))

    def _backup_com(self, nome_do_cliente):
        caminho = self.pasta / "a_importar.db"
        caminho.write_bytes(self.modelo)
        _cliente(caminho, nome_do_cliente)
        backup_mod.selar_backup(caminho)       # um backup feito por esta versão traz o selo de conferência
        conteudo = caminho.read_bytes()
        caminho.unlink()
        return conteudo

    def test_a_troca_e_feita_com_o_arquivo_novo_inteiro_ao_lado_do_banco(self):
        visto = {}
        original = config_router._trocar_o_arquivo_do_banco

        def espiar(novo, destino):
            novo, destino = Path(novo), Path(destino)
            visto["mesma_pasta"] = novo.parent == destino.parent
            visto["tamanho_do_novo"] = novo.stat().st_size
            visto["clientes_do_banco_ao_vivo_na_hora"] = _clientes(destino)       # até aqui o banco ao vivo é o antigo, inteiro
            return original(novo, destino)

        conteudo = self._backup_com("Cliente do backup")
        with mock.patch.object(config_router, "_trocar_o_arquivo_do_banco", espiar):
            self._importar(conteudo)
        self.assertTrue(visto["mesma_pasta"])
        self.assertGreaterEqual(visto["tamanho_do_novo"], len(conteudo))
        self.assertIn("Cliente do banco atual", visto["clientes_do_banco_ao_vivo_na_hora"])
        self.assertNotIn("Cliente do backup", visto["clientes_do_banco_ao_vivo_na_hora"])
        self.assertIn("Cliente do backup", _clientes(self.banco))
        self.assertFalse((self.pasta / "locacao.db.novo").exists())

    def test_nenhuma_copia_vai_para_dentro_do_arquivo_do_banco(self):
        destinos = []
        original = config_router.shutil.copyfile

        def registrar(origem, destino, *a, **k):
            destinos.append(Path(destino))
            return original(origem, destino, *a, **k)

        with mock.patch.object(config_router.shutil, "copyfile", registrar), mock.patch.object(config_router.shutil, "move", side_effect=AssertionError("move sobre o banco")):
            resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertIn("importado com sucesso", _msg(resposta))
        self.assertNotIn(self.banco, destinos)
        self.assertTrue(destinos)

    def test_falha_na_troca_deixa_o_banco_antigo_e_nenhum_arquivo_novo(self):
        with mock.patch.object(config_router, "_trocar_o_arquivo_do_banco", side_effect=OSError("em uso")):
            resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertIn("Não foi possível substituir o banco agora", _msg(resposta))
        self.assertEqual(_clientes(self.banco), ["Cliente do banco atual"])
        self.assertFalse((self.pasta / "locacao.db.novo").exists())

    def test_sobra_de_importacao_anterior_nao_atrapalha(self):
        (self.pasta / "locacao.db.novo").write_bytes(b"lixo de uma importacao interrompida")
        resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertIn("importado com sucesso", _msg(resposta))
        self.assertFalse((self.pasta / "locacao.db.novo").exists())
        self.assertIn("Cliente do backup", _clientes(self.banco))

    def test_gravacao_que_so_estava_no_diario_nao_se_perde_se_a_troca_falhar(self):
        segura = sqlite3.connect(self.banco)         # outra conexão aberta, com autocheckpoint desligado: a gravação fica só no diário (-wal)
        self.addCleanup(segura.close)
        segura.execute("PRAGMA journal_mode=WAL")
        segura.execute("PRAGMA wal_autocheckpoint=0")
        segura.execute("INSERT INTO clientes (nome, nome_original) VALUES ('So no diario', 'So no diario')")
        segura.commit()
        self.assertGreater(Path(str(self.banco) + "-wal").stat().st_size, 0)
        with mock.patch.object(config_router, "_trocar_o_arquivo_do_banco", side_effect=OSError("em uso")):
            self._importar(self._backup_com("Cliente do backup"))
        outra = sqlite3.connect(self.banco)
        try:
            self.assertIn("So no diario", [r[0] for r in outra.execute("SELECT nome FROM clientes")])
        finally:
            outra.close()

    def test_banco_em_uso_que_nao_esvazia_o_diario_recusa_antes_de_trocar(self):
        with mock.patch.object(config_router, "_levar_o_diario_para_o_banco", return_value=False), \
                mock.patch.object(config_router, "_trocar_o_arquivo_do_banco") as troca:
            resposta = self._importar(self._backup_com("Cliente do backup"))
        troca.assert_not_called()
        self.assertIn("tem alguém gravando", _msg(resposta))
        self.assertEqual(_clientes(self.banco), ["Cliente do banco atual"])

    def test_levar_o_diario_esvazia_o_arquivo_wal(self):
        segura = sqlite3.connect(self.banco)
        self.addCleanup(segura.close)
        segura.execute("PRAGMA journal_mode=WAL")
        segura.execute("PRAGMA wal_autocheckpoint=0")
        segura.execute("INSERT INTO clientes (nome, nome_original) VALUES ('X', 'X')")
        segura.commit()
        self.assertTrue(config_router._levar_o_diario_para_o_banco())
        self.assertEqual(Path(str(self.banco) + "-wal").stat().st_size, 0)


class TestLancadorExplicaBancoDanificado(_Base):
    def test_com_backup_que_abre_diz_qual_usar_e_nao_restaura_sozinho(self):
        backup_mod.criar_backup()
        bom = sorted(self.backups.glob("*.db"))[-1]
        antes = self.banco.read_bytes()
        texto = run.explicar_banco_danificado(sqlite3.DatabaseError("database disk image is malformed"))
        self.assertIn(bom.name, texto)
        self.assertIn("locacao.db-wal", texto)
        self.assertEqual(self.banco.read_bytes(), antes)

    def test_pula_o_backup_que_nao_abre(self):
        bom = backup_mod.criar_backup(prefixo="bom")
        self._datar(bom, horas_atras=5)
        ruim = self.backups / "locacao_ruim.db"
        ruim.write_bytes(b"isto nao e um banco" * 30)
        texto = run.explicar_banco_danificado(sqlite3.DatabaseError("file is not a database"))
        self.assertIn(bom.name, texto)
        self.assertNotIn(ruim.name, texto)

    def test_sem_nenhum_backup_que_abra_manda_avisar_sem_apagar_nada(self):
        texto = run.explicar_banco_danificado(sqlite3.DatabaseError("database disk image is malformed"))
        self.assertIn("nenhum backup", texto)
        self.assertIn("não apague", texto)

    def test_outros_erros_nao_viram_banco_danificado(self):
        self.assertIsNone(run.explicar_banco_danificado(sqlite3.OperationalError("database is locked")))
        self.assertIsNone(run.explicar_banco_danificado(ValueError("outra coisa")))

    def test_acha_o_erro_na_causa_da_excecao(self):
        try:
            try:
                raise sqlite3.DatabaseError("database disk image is malformed")
            except sqlite3.DatabaseError as causa:
                raise RuntimeError("falhou ao carregar") from causa
        except RuntimeError as erro:
            self.assertIsNotNone(run.explicar_banco_danificado(erro))


# ------------------------------------------------------------------------------------------------------------------------------ DUR-03
class TestBackupNaoDeixaArquivoPelaMetade(_Base):
    def test_o_backup_e_escrito_como_parcial_e_so_depois_ganha_o_nome(self):
        visto = {}
        original = backup_mod.os.replace

        def espiar(origem, destino):
            visto["origem"], visto["destino"] = Path(origem), Path(destino)
            visto["db_existia"] = Path(destino).exists()
            visto["lista_antes"] = sorted(p.name for p in self.backups.glob("*.db"))
            return original(origem, destino)

        with mock.patch.object(backup_mod.os, "replace", espiar):
            destino = backup_mod.criar_backup()
        self.assertTrue(visto["origem"].name.endswith(backup_mod.SUFIXO_PARCIAL))
        self.assertEqual(visto["destino"], destino)
        self.assertFalse(visto["db_existia"])
        self.assertEqual(visto["lista_antes"], [])               # enquanto escreve e confere, nenhum .db aparece na lista
        self.assertTrue(destino.exists())
        self.assertEqual(sorted(p.name for p in self.backups.iterdir()), [destino.name])

    def test_queda_antes_da_troca_de_nome_nao_deixa_nenhum_db(self):
        with mock.patch.object(backup_mod.os, "replace", side_effect=RuntimeError("o computador caiu")):
            with self.assertRaises(RuntimeError):
                backup_mod.criar_backup()
        self.assertEqual(list(self.backups.glob("*.db")), [])
        self.assertEqual(len(list(self.backups.glob("*.parcial"))), 1)

    def test_a_abertura_separa_o_parcial_e_o_db_com_diario_sem_apagar(self):
        with mock.patch.object(backup_mod.os, "replace", side_effect=RuntimeError("caiu")):
            with self.assertRaises(RuntimeError):
                backup_mod.criar_backup()
        antigo = self.backups / "locacao_20260101_000000.db"           # backup parcial de versão antiga: nome final e um diário ao lado
        antigo.write_bytes(b"x" * 100)
        Path(str(antigo) + "-journal").write_bytes(b"j" * 20)
        bom = backup_mod.criar_backup(prefixo="bom")
        separados = backup_mod.separar_backups_incompletos()
        self.assertEqual(len(separados), 2)
        self.assertEqual(sorted(p.name for p in self.backups.glob("*.db")), [bom.name])
        guardados = sorted(p.name for p in (self.backups / backup_mod.PASTA_DOS_INCOMPLETOS).iterdir())
        self.assertIn("locacao_20260101_000000.db", guardados)
        self.assertIn("locacao_20260101_000000.db-journal", guardados)
        self.assertEqual(len(guardados), 3)                                # nada foi apagado
        self.assertEqual(backup_mod.separar_backups_incompletos(), [])    # repetir não faz nada

    def test_backup_ao_abrir_faz_a_separacao_antes_de_decidir_se_precisa_de_backup(self):
        ordem = []
        with mock.patch.object(backup_mod, "separar_backups_incompletos", side_effect=lambda: ordem.append("separar") or []), \
                mock.patch.object(backup_mod, "backup_se_necessario", side_effect=lambda *a, **k: ordem.append("backup")):
            self.assertTrue(backup_mod.backup_ao_abrir())
        self.assertEqual(ordem, ["separar", "backup"])

    def test_erro_ao_separar_nao_impede_o_sistema_de_abrir(self):
        with mock.patch.object(backup_mod, "separar_backups_incompletos", side_effect=OSError("em uso")), \
                mock.patch.object(backup_mod, "backup_se_necessario") as criar, self.assertLogs("locacao", level="ERROR"):
            self.assertTrue(backup_mod.backup_ao_abrir())
        criar.assert_called_once()

    def test_a_abertura_remove_a_sobra_de_uma_importacao_interrompida(self):
        sobra = self.pasta / "locacao.db.novo"
        sobra.write_bytes(b"x" * 1000)
        backup_mod.separar_backups_incompletos()
        self.assertFalse(sobra.exists())
        self.assertTrue(self.banco.exists())

    def test_banco_vazio_nao_vale_como_backup(self):
        vazio = self.pasta / "vazio.db"
        sqlite3.connect(vazio).close()
        self.assertTrue(backup_mod.arquivo_integro(vazio))                 # (o integrity_check de um banco vazio diz "ok": por isso a conferência extra)
        self.assertFalse(backup_mod._tem_as_tabelas_do_sistema(vazio))
        self.assertTrue(backup_mod._tem_as_tabelas_do_sistema(self.banco))
        with mock.patch.object(backup_mod, "_tem_as_tabelas_do_sistema", return_value=False):
            with self.assertRaises(backup_mod.BackupDanificado):
                backup_mod.criar_backup()
        self.assertEqual([p.name for p in self.backups.iterdir()], [])

    def test_a_lista_de_backups_nao_mostra_o_parcial(self):
        self.backups.mkdir()
        (self.backups / "locacao_20260101_000000.db.parcial").write_bytes(b"x" * 10)
        self.assertEqual(backup_mod._datas_dos_backups(), [])
        self.assertIsNone(backup_mod.ultimo_backup())


# ------------------------------------------------------------------------------------------------------------------------------ DUR-02
def _relogio_adiantado(dias):
    """Um `datetime` cujo `now()` anda `dias` à frente (ou atrás, se negativo) do relógio de verdade, como se o Windows estivesse errado."""
    class Falso(datetime_real):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(time.time() + dias * DIA, tz)
    return Falso


class TestLimpezaNaoConfiaNoRelogio(_Base):
    def _nomes(self):
        return sorted(p.name for p in self.backups.glob("*.db"))

    def test_relogio_um_ano_adiantado_nao_apaga_o_historico(self):
        idades = [0.1 + 0.13 * n for n in range(200)]                      # 200 backups dos últimos 26 dias (como os reais)
        self._fazer_backups(idades)
        with mock.patch.object(backup_mod, "datetime", _relogio_adiantado(365)):
            backup_mod.podar_backups()
        self.assertEqual(len(self._nomes()), 200)

    def test_relogio_um_dia_adiantado_ou_atrasado_tambem_nao(self):
        for dias in (1, -1, -365):
            with self.subTest(dias=dias):
                for f in self.backups.glob("*") if self.backups.exists() else []:
                    f.unlink()
                self._fazer_backups([0.1 + 0.13 * n for n in range(60)])
                with mock.patch.object(backup_mod, "datetime", _relogio_adiantado(dias)):
                    backup_mod.podar_backups()
                self.assertEqual(len(self._nomes()), 60)

    def test_a_limpeza_normal_continua_apagando_o_que_passou_de_30_dias(self):
        feitos = self._fazer_backups([0.2 * n for n in range(10)] + [31, 35, 40, 50, 60])         # (sem buraco de mais de 30 dias entre um e outro)
        backup_mod.podar_backups()
        restam = {p.name for p in self.backups.glob("*.db")}
        for f in feitos[:10]:
            self.assertIn(f.name, restam)
        for f in feitos[10:]:
            self.assertNotIn(f.name, restam)

    def test_os_5_mais_novos_nunca_saem(self):
        feitos = self._fazer_backups([40, 41, 42, 43, 44])                  # todos velhos, mas são só 5
        backup_mod.podar_backups()
        self.assertEqual(len(self._nomes()), 5)
        self.assertEqual(len(feitos), 5)

    def test_um_pulo_de_relogio_separa_periodos_e_o_periodo_antigo_so_perde_o_que_passa_de_30_dias_dele(self):
        # período novo: 8 backups dos últimos dias (o relógio estava certo); período antigo: backups dentro de 10 dias, com um ano de diferença
        novos = self._fazer_backups([0.1 * n for n in range(8)], prefixo="novo")
        antigos = self._fazer_backups([400 + 1.0 * n for n in range(10)], prefixo="antigo")
        backup_mod.podar_backups()
        restam = {p.name for p in self.backups.glob("*.db")}
        self.assertEqual(restam, {f.name for f in novos + antigos})

    def test_no_periodo_antigo_ainda_se_apaga_o_que_passa_de_30_dias_do_proprio_periodo(self):
        novos = self._fazer_backups([0.1 * n for n in range(8)], prefixo="novo")
        antigos = self._fazer_backups([400, 405, 410, 420, 440, 450], prefixo="antigo")      # o mais novo do período antigo é o de 400 dias atrás
        backup_mod.podar_backups()
        restam = {p.name for p in self.backups.glob("*.db")}
        self.assertTrue({f.name for f in novos} <= restam)
        self.assertEqual({f.name for f in antigos} & restam, {f.name for f in antigos[:4]})   # 400, 405, 410 e 420 (até 30 dias do de 400); 440 e 450 passaram

    def test_apaga_no_maximo_25_por_vez(self):
        self._fazer_backups([0.01 * n for n in range(10)] + [float(d) for d in range(1, 71)])      # 40 com mais de 30 dias, em sequência de 1 dia
        backup_mod.podar_backups()
        self.assertEqual(len(self._nomes()), 80 - backup_mod.MAXIMO_APAGADOS_POR_RODADA)
        backup_mod.podar_backups()
        self.assertEqual(len(self._nomes()), 40)          # na segunda vez sobram só os 15 que faltavam: ficam os de até 30 dias

    def test_o_que_foi_apagado_leva_o_diario_junto_e_o_aviso_so_aparece_quando_e_muito(self):
        feitos = self._fazer_backups([0.1 * n for n in range(8)] + [10, 20, 29, 40, 60])
        Path(str(feitos[-1]) + "-journal").write_bytes(b"j")
        with mock.patch.object(backup_mod, "logger") as log:
            backup_mod.podar_backups()
        self.assertFalse(feitos[-1].exists())
        self.assertFalse(Path(str(feitos[-1]) + "-journal").exists())
        log.warning.assert_not_called()
        self._fazer_backups([0.01 * n for n in range(8)] + [float(d) for d in range(1, 21)] + [31 + n for n in range(12)], prefixo="y")
        with mock.patch.object(backup_mod, "logger") as log:
            backup_mod.podar_backups()
        log.warning.assert_called_once()

    # COR-06 da revisão geral de 10/11/2026: apagar muitos de uma vez é o normal depois de um fim de semana com o computador desligado (a limpeza mede pelo backup mais novo, não
    # pelo relógio); pedir para conferir o relógio nessa hora era alarme falso (5 das 7 linhas da Atividade real). Só há motivo quando um backup tem data do futuro.
    def _linha_da_atividade(self, log):
        (chamada,) = log.warning.call_args_list
        modelo, *valores = chamada[0]
        return modelo % tuple(valores)

    def _limpeza_de(self, quantos, com_backup_do_futuro=False):
        """Uma pasta com 8 backups de hoje e `quantos` com mais de 30 dias (em sequência de um dia); roda a limpeza e devolve a linha escrita na Atividade."""
        self._fazer_backups([0.01 * n for n in range(8)] + [float(d) for d in range(1, 21)] + [31 + n for n in range(quantos)], prefixo="y")
        if com_backup_do_futuro:
            (futuro,) = self._fazer_backups([-2.0], prefixo="futuro")
            self.assertTrue(futuro.exists())
        with mock.patch.object(backup_mod, "logger") as log:
            backup_mod.podar_backups()
        return log

    def test_limpeza_grande_normal_nao_manda_conferir_o_relogio(self):
        log = self._limpeza_de(12)
        linha = self._linha_da_atividade(log)
        self.assertEqual(linha, "[ATIVIDADE] Limpeza dos backups: 12 backups com mais de 30 dias apagados.")
        self.assertNotIn("data e a hora", linha)

    def test_limpeza_grande_com_backup_do_futuro_manda_conferir_o_relogio(self):
        log = self._limpeza_de(12, com_backup_do_futuro=True)
        linha = self._linha_da_atividade(log)
        self.assertIn("apagou 12 backups com mais de 30 dias", linha)
        self.assertIn("1 backup com data do futuro", linha)
        self.assertIn("confira a data e a hora do computador", linha)

    def test_com_varios_backups_do_futuro_a_frase_vai_para_o_plural(self):
        self._fazer_backups([-1.0, -2.0, -3.0], prefixo="futuro")
        log = self._limpeza_de(12)
        self.assertIn("3 backups com data do futuro", self._linha_da_atividade(log))

    def test_a_linha_so_aparece_a_partir_de_10_apagados(self):
        with self.subTest(apagados=9):
            log = self._limpeza_de(9, com_backup_do_futuro=True)
            log.warning.assert_not_called()
        with self.subTest(apagados=10):
            self._fazer_backups([40.0 + n for n in range(10)], prefixo="z")
            with mock.patch.object(backup_mod, "logger") as log:
                backup_mod.podar_backups()
            self.assertIn("10 backups", self._linha_da_atividade(log))

    def test_a_linha_da_atividade_nao_inventa_um_usuario(self):
        # a tela de Atividade tira o nome de quem fez a ação de dentro do texto (" por <nome>"): uma limpeza automática não tem usuário
        from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM
        for com_futuro in (False, True):
            with self.subTest(com_futuro=com_futuro):
                for f in self.backups.glob("*") if self.backups.exists() else []:
                    f.unlink()
                linha = self._linha_da_atividade(self._limpeza_de(12, com_backup_do_futuro=com_futuro))
                self.assertIsNone(_PADRAO_USUARIO_NA_MENSAGEM.search(linha.replace("[ATIVIDADE] ", "")), linha)


# ------------------------------------------------------------------------------------------------------------------------------ DUR-04
class TestRelogioAtrasado(_Base):
    def test_backup_com_data_do_futuro_nao_conta_como_ultimo_backup(self):
        futuro = backup_mod.criar_backup(prefixo="futuro")
        self._datar(futuro, dias_atras=-2)
        self.assertIsNone(backup_mod.ultimo_backup())
        self.assertIsNone(backup_mod.idade_do_ultimo_backup())
        self.assertTrue(backup_mod.backup_atrasado())                       # não há backup de verdade: o aviso vermelho acende
        self.assertEqual(backup_mod.backups_com_data_do_futuro(), 1)

    def test_o_backup_da_abertura_nao_e_travado_por_um_backup_do_futuro(self):
        futuro = backup_mod.criar_backup(prefixo="futuro")
        self._datar(futuro, dias_atras=-30)
        antes = len(list(self.backups.glob("*.db")))
        backup_mod.backup_se_necessario()
        self.assertEqual(len(list(self.backups.glob("*.db"))), antes + 1)

    def test_backup_de_agora_ainda_segura_o_da_abertura(self):
        recente = backup_mod.criar_backup(prefixo="recente")
        self._datar(recente, horas_atras=0.2)
        antes = len(list(self.backups.glob("*.db")))
        backup_mod.backup_se_necessario()
        self.assertEqual(len(list(self.backups.glob("*.db"))), antes)

    def test_com_o_relogio_atrasado_um_dia_o_backup_da_abertura_e_feito(self):
        existente = backup_mod.criar_backup(prefixo="antes")
        self._datar(existente, horas_atras=3)
        antes = len(list(self.backups.glob("*.db")))
        with mock.patch.object(backup_mod, "datetime", _relogio_adiantado(-1)):      # o Windows voltou um dia: o backup de 3 horas atrás passou a ser "de amanhã"
            backup_mod.backup_se_necessario()
        self.assertEqual(len(list(self.backups.glob("*.db"))), antes + 1)

    def test_o_backup_bom_vale_mesmo_com_um_do_futuro_na_pasta(self):
        bom = backup_mod.criar_backup(prefixo="bom")
        self._datar(bom, horas_atras=2)
        futuro = backup_mod.criar_backup(prefixo="futuro")
        self._datar(futuro, dias_atras=-365)
        self.assertFalse(backup_mod.backup_atrasado())
        self.assertLess(backup_mod.idade_do_ultimo_backup(), timedelta(hours=3))
        self.assertEqual(backup_mod.backups_com_data_do_futuro(), 1)

    def test_alguns_minutos_a_frente_ainda_e_agora(self):
        arquivo = backup_mod.criar_backup()
        self._datar(arquivo, horas_atras=-0.05)                             # 3 minutos à frente
        self.assertEqual(backup_mod.backups_com_data_do_futuro(), 0)
        self.assertIsNotNone(backup_mod.ultimo_backup())

    def test_a_situacao_do_dashboard_traz_o_aviso(self):
        from app.routers import dashboard
        futuro = backup_mod.criar_backup(prefixo="futuro")
        self._datar(futuro, dias_atras=-3)
        situacao = dashboard._situacao_do_backup()
        self.assertEqual(situacao["backups_do_futuro"], 1)
        self.assertIsNone(situacao["ultimo_backup"])
        self.assertTrue(situacao["backup_atrasado"])


class TestDashboardMostraOAvisoDoRelogio(BaseComServidor):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._dir.cleanup)
        patcher = mock.patch.object(backup_mod, "BACKUP_DIR", Path(self._dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sem_backup_do_futuro_nao_tem_o_aviso(self):
        r = self._pedido("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertNotIn("com data do futuro", r.corpo)

    def test_com_backup_do_futuro_o_dashboard_avisa_do_relogio(self):
        arquivo = Path(self._dir.name) / "locacao_20990101_000000.db"
        arquivo.write_bytes(b"x" * 10)
        futuro = time.time() + 5 * DIA
        os.utime(arquivo, (futuro, futuro))
        r = self._pedido("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn("1 backup com data do futuro", r.corpo)
        self.assertIn("Confira o relógio do computador", r.corpo)


if __name__ == "__main__":
    unittest.main()
