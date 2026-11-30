"""Testes: a rotina de backup não morre, conferem-se os backups e a segunda cópia para pendrive (app/backup.py).

Achados da auditoria de 05/10/2026 (ACH-05 e ACH-21). A rotina de 4 em 4 horas só tratava OSError: com um erro do SQLite
("database is locked") o laço terminava sem avisar e o sistema ficava sem backup até ser reiniciado. Decisões do usuário:

- uma falha é registrada na Atividade e o backup é tentado de novo em 15 minutos, até 3 vezes; depois a rotina volta ao ritmo de 4 horas;
- o backup da abertura do sistema nunca impede o sistema de abrir;
- cada backup criado é conferido (integrity_check) e uma cópia danificada é apagada, nunca fica na lista;
- o Dashboard avisa em vermelho quando o último backup passa de 12 horas (ou não existe nenhum);
- segunda cópia só manual: um backup novo é copiado para a pasta do pendrive e conferido lá.

Roda sobre um banco SQLite criado em pasta temporária (nunca toca o banco real; não importa app.main).

Rodar com:
    python -m unittest tests.test_backup_que_nao_morre
"""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
from app.database import SCHEMA_PATH


class _Parar(Exception):
    """Interrompe o laço da rotina periódica nos testes."""


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.pasta = Path(self._tmp.name)
        self.banco = self.pasta / "locacao.db"
        self.backups = self.pasta / "backups"
        conn = sqlite3.connect(self.banco)
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO clientes (nome, nome_original) VALUES ('Cliente de teste', 'Cliente de teste')")
        conn.commit()
        conn.close()
        for alvo, valor in (("DB_PATH", self.banco), ("BACKUP_DIR", self.backups)):
            patcher = mock.patch.object(backup_mod, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _arquivos(self):
        return sorted(self.backups.glob("*.db")) if self.backups.exists() else []

    def _datar(self, arquivo, horas_atras):
        quando = time.time() - horas_atras * 3600
        os.utime(arquivo, (quando, quando))


class TestRodadaDeBackup(_Base):
    def test_sucesso_de_primeira_nao_espera_nada(self):
        esperas = []
        with mock.patch.object(backup_mod, "criar_backup") as criar, mock.patch.object(backup_mod, "podar_backups") as podar:
            self.assertTrue(backup_mod.rodada_de_backup(esperar=esperas.append))
        criar.assert_called_once()
        podar.assert_called_once()
        self.assertEqual(esperas, [])

    def test_erro_do_sqlite_nao_mata_a_rotina_e_tenta_de_novo_ate_3_vezes(self):
        esperas = []
        with mock.patch.object(backup_mod, "criar_backup", side_effect=sqlite3.OperationalError("database is locked")) as criar, \
                self.assertLogs("locacao", level="ERROR") as registro:
            resultado = backup_mod.rodada_de_backup(esperar=esperas.append)
        self.assertFalse(resultado)
        self.assertEqual(criar.call_count, 4)                      # a tentativa normal + 3 novas
        self.assertEqual(esperas, [900, 900, 900])                 # 15 minutos entre elas
        textos = "\n".join(registro.output)
        self.assertEqual(textos.count("[ATIVIDADE] Backup automático falhou"), 4)
        self.assertIn("database is locked", textos)
        self.assertIn("Nova tentativa em 15 minutos", textos)
        self.assertIn("Sem mais tentativas agora", textos)

    def test_qualquer_erro_conta_nao_so_OSError_e_sqlite(self):
        with mock.patch.object(backup_mod, "criar_backup", side_effect=RuntimeError("algo inesperado")) as criar, \
                self.assertLogs("locacao", level="ERROR"):
            self.assertFalse(backup_mod.rodada_de_backup(esperar=lambda s: None))
        self.assertEqual(criar.call_count, 4)

    def test_falha_passageira_se_resolve_na_nova_tentativa(self):
        esperas = []
        with mock.patch.object(backup_mod, "criar_backup", side_effect=[OSError("disco cheio"), sqlite3.OperationalError("database is locked"), Path("ok.db")]) as criar, \
                mock.patch.object(backup_mod, "podar_backups") as podar, self.assertLogs("locacao", level="ERROR"):
            self.assertTrue(backup_mod.rodada_de_backup(esperar=esperas.append))
        self.assertEqual(criar.call_count, 3)
        self.assertEqual(esperas, [900, 900])
        podar.assert_called_once()

    def test_falha_ao_podar_nao_repete_o_backup_que_ja_deu_certo(self):
        with mock.patch.object(backup_mod, "criar_backup") as criar, mock.patch.object(backup_mod, "podar_backups", side_effect=OSError("em uso")), \
                self.assertLogs("locacao", level="ERROR") as registro:
            self.assertTrue(backup_mod.rodada_de_backup(esperar=lambda s: self.fail("não devia esperar")))
        criar.assert_called_once()
        self.assertIn("limpeza dos backups antigos falhou", "\n".join(registro.output))

    def test_o_laco_continua_depois_de_uma_falha_e_volta_ao_ritmo_de_4_horas(self):
        esperas = []

        def dormir(segundos):
            esperas.append(segundos)
            if len(esperas) >= 7:
                raise _Parar()

        capturado = {}

        class FioFalso:
            def __init__(self, target, daemon):
                capturado["laco"] = target

            def start(self):
                pass

        with mock.patch.object(backup_mod.threading, "Thread", FioFalso):
            backup_mod.iniciar_backup_periodico()
        with mock.patch.object(backup_mod.time, "sleep", dormir), \
                mock.patch.object(backup_mod, "criar_backup", side_effect=sqlite3.OperationalError("database is locked")), \
                self.assertLogs("locacao", level="ERROR"):
            with self.assertRaises(_Parar):
                capturado["laco"]()
        # espera de 4 h, falha, 3 esperas de 15 min, desiste desta rodada e volta a esperar 4 h (a rotina NÃO morreu)
        quatro_horas = backup_mod.INTERVALO_PERIODICO_HORAS * 3600
        self.assertEqual(esperas[:5], [quatro_horas, 900, 900, 900, quatro_horas])


class TestBackupDaAbertura(_Base):
    def test_falha_na_abertura_e_registrada_e_nao_derruba_o_sistema(self):
        with mock.patch.object(backup_mod, "backup_se_necessario", side_effect=sqlite3.OperationalError("database is locked")), \
                self.assertLogs("locacao", level="ERROR") as registro:
            self.assertFalse(backup_mod.backup_ao_abrir())
        self.assertIn("[ATIVIDADE] Backup da abertura do sistema falhou", "\n".join(registro.output))

    def test_sem_falha_devolve_true_e_cria_o_backup(self):
        self.assertTrue(backup_mod.backup_ao_abrir())
        self.assertEqual(len(self._arquivos()), 1)

    def test_o_main_usa_a_versao_protegida(self):
        corpo = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("backup_ao_abrir()", corpo)
        self.assertNotIn("\nbackup_se_necessario()", corpo)


class TestConferenciaDoBackup(_Base):
    def test_backup_criado_passa_na_conferencia(self):
        destino = backup_mod.criar_backup()
        self.assertTrue(destino.exists())
        self.assertTrue(backup_mod.arquivo_integro(destino))
        conn = sqlite3.connect(destino)
        self.assertEqual(conn.execute("SELECT nome FROM clientes").fetchone()[0], "Cliente de teste")
        conn.close()

    def test_copia_danificada_e_apagada_e_levanta_erro(self):
        with mock.patch.object(backup_mod, "arquivo_integro", return_value=False):
            with self.assertRaises(backup_mod.BackupDanificado) as ctx:
                backup_mod.criar_backup()
        self.assertIn("descartado", str(ctx.exception))
        self.assertEqual(self._arquivos(), [])                    # nada de backup ruim na lista

    def test_o_erro_de_copia_danificada_entra_nos_except_do_sqlite_que_ja_existem(self):
        self.assertTrue(issubclass(backup_mod.BackupDanificado, sqlite3.Error))

    def test_a_rodada_trata_copia_danificada_como_falha_e_tenta_de_novo(self):
        esperas = []
        with mock.patch.object(backup_mod, "arquivo_integro", return_value=False), self.assertLogs("locacao", level="ERROR") as registro:
            self.assertFalse(backup_mod.rodada_de_backup(esperar=esperas.append))
        self.assertEqual(self._arquivos(), [])
        self.assertEqual(esperas, [900, 900, 900])
        self.assertIn("BackupDanificado", "\n".join(registro.output))

    def test_arquivo_integro_diz_nao_para_um_arquivo_que_nao_e_banco(self):
        lixo = self.pasta / "lixo.db"
        lixo.write_bytes(b"isto nao e um banco de dados " * 20)
        self.assertFalse(backup_mod.arquivo_integro(lixo))

    def test_backup_que_falha_no_meio_nao_deixa_arquivo_pela_metade(self):
        real = sqlite3.connect

        class Origem:
            def __init__(self, conexao):
                self.conexao = conexao

            def backup(self, destino):                             # já escreveu alguma coisa no arquivo de destino quando o erro acontece
                destino.execute("CREATE TABLE pedaco (x)")
                destino.commit()
                raise sqlite3.OperationalError("disk I/O error")

            def close(self):
                self.conexao.close()

        chamadas = []

        def conectar(caminho, *args, **kwargs):
            chamadas.append(str(caminho))
            conexao = real(caminho, *args, **kwargs)
            return Origem(conexao) if Path(caminho) == self.banco else conexao

        falso = mock.Mock(wraps=sqlite3)
        falso.connect = conectar
        with mock.patch.object(backup_mod, "sqlite3", falso):
            with self.assertRaises(sqlite3.OperationalError):
                backup_mod.criar_backup()
        self.assertEqual(self._arquivos(), [])

    def test_banco_que_nao_abre_nao_deixa_arquivo_na_pasta_de_backups(self):
        with mock.patch.object(backup_mod, "DB_PATH", self.pasta / "nao_existe" / "x.db"):
            with self.assertRaises(sqlite3.Error):
                backup_mod.criar_backup()
        self.assertEqual(self._arquivos(), [])


class TestAvisoDeBackupVelho(_Base):
    def test_sem_nenhum_backup_esta_atrasado(self):
        self.assertIsNone(backup_mod.idade_do_ultimo_backup())
        self.assertTrue(backup_mod.backup_atrasado())

    def test_backup_recente_nao_avisa(self):
        arquivo = backup_mod.criar_backup()
        self._datar(arquivo, 1)
        self.assertFalse(backup_mod.backup_atrasado())

    def test_o_limite_e_de_12_horas(self):
        self.assertEqual(backup_mod.AVISAR_BACKUP_VELHO_HORAS, 12)
        arquivo = backup_mod.criar_backup()
        self._datar(arquivo, 11.5)
        self.assertFalse(backup_mod.backup_atrasado())
        self._datar(arquivo, 12.5)
        self.assertTrue(backup_mod.backup_atrasado())

    def test_vale_o_backup_mais_recente_e_nao_o_primeiro_da_pasta(self):
        velho = backup_mod.criar_backup(prefixo="a")
        self._datar(velho, 40)
        novo = backup_mod.criar_backup(prefixo="b")
        self._datar(novo, 2)
        self.assertFalse(backup_mod.backup_atrasado())
        self.assertLess(backup_mod.idade_do_ultimo_backup(), timedelta(hours=3))


class TestCopiarParaPasta(_Base):
    def setUp(self):
        super().setUp()
        self.pendrive = self.pasta / "pendrive"
        self.pendrive.mkdir()

    def test_copia_um_backup_novo_e_confere(self):
        copiado = backup_mod.copiar_para_pasta(self.pendrive)
        self.assertEqual(copiado.parent, self.pendrive)
        self.assertIn("_pendrive_", copiado.name)
        self.assertTrue(backup_mod.arquivo_integro(copiado))
        conn = sqlite3.connect(copiado)
        self.assertEqual(conn.execute("SELECT nome FROM clientes").fetchone()[0], "Cliente de teste")
        conn.close()
        self.assertEqual(len(self._arquivos()), 1)                # o backup novo também fica na lista do sistema

    def test_erro_ao_copiar_nao_deixa_arquivo_pela_metade_no_pendrive(self):
        def copia_pela_metade(origem, destino):
            Path(destino).write_bytes(b"pedaco")
            raise OSError("sem espaço no dispositivo")

        with mock.patch.object(backup_mod.shutil, "copyfile", copia_pela_metade):
            with self.assertRaises(OSError):
                backup_mod.copiar_para_pasta(self.pendrive)
        self.assertEqual(list(self.pendrive.iterdir()), [])

    def test_copia_que_nao_passa_na_conferencia_e_apagada_do_pendrive(self):
        with mock.patch.object(backup_mod, "arquivo_integro", side_effect=[True, False]):    # o backup novo está bom; a cópia no pendrive não
            with self.assertRaises(backup_mod.BackupDanificado):
                backup_mod.copiar_para_pasta(self.pendrive)
        self.assertEqual(list(self.pendrive.iterdir()), [])

    def test_copia_de_tamanho_diferente_e_recusada_mesmo_sendo_um_banco_valido(self):
        def copia_de_outro_banco(origem, destino):                # um banco SQLite íntegro, mas não é o backup (tamanho diferente)
            conn = sqlite3.connect(destino)
            conn.execute("CREATE TABLE t (x)")
            conn.commit()
            conn.close()

        with mock.patch.object(backup_mod.shutil, "copyfile", copia_de_outro_banco):
            with self.assertRaises(backup_mod.BackupDanificado):
                backup_mod.copiar_para_pasta(self.pendrive)
        self.assertEqual(list(self.pendrive.iterdir()), [])

    def test_copia_truncada_e_recusada(self):
        def copia_menor(origem, destino):
            Path(destino).write_bytes(Path(origem).read_bytes()[:100])

        with mock.patch.object(backup_mod.shutil, "copyfile", copia_menor):
            with self.assertRaises(backup_mod.BackupDanificado):
                backup_mod.copiar_para_pasta(self.pendrive)
        self.assertEqual(list(self.pendrive.iterdir()), [])

    def test_nunca_apaga_o_que_ja_estava_no_pendrive(self):
        antigo = self.pendrive / "locacao_pendrive_antigo.db"
        antigo.write_bytes(b"x")
        backup_mod.copiar_para_pasta(self.pendrive)
        self.assertTrue(antigo.exists())

    def test_mesma_unidade_do_sistema(self):
        self.assertTrue(backup_mod.mesma_unidade_do_sistema(self.pendrive))     # a pasta de teste está no mesmo disco do banco de teste
        with mock.patch.object(backup_mod.os.path, "splitdrive", side_effect=lambda p: ("E:", p) if "pendrive" in str(p) else ("C:", p)):
            self.assertFalse(backup_mod.mesma_unidade_do_sistema(self.pendrive))


if __name__ == "__main__":
    unittest.main()
