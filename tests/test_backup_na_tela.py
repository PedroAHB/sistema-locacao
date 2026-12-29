"""Testes: o backup nas telas (Configurações e Dashboard) — falhas com mensagem, aviso de backup velho e cópia manual para pendrive.

Achados ACH-05 e ACH-21 da auditoria de 05/10/2026:
- "Gerar backup agora" e "Exportar Backup" davam erro 500 quando o backup falhava; agora mostram uma mensagem simples e registram na Atividade;
- o Dashboard mostra em vermelho quando o último backup passa de 12 horas (ou quando não há nenhum);
- "Copiar backup para pendrive": pasta digitada, só neste computador (rede recusada), fora da pasta do sistema, com o resultado conferido; a pasta
  e a data da última cópia ficam lembradas e aparecem em Configurações.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_backup_na_tela
"""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.database as database_mod
from app.routers import config as config_router
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self.backups = Path(database_mod.DATA_DIR) / "backups"
        for modulo, alvo, valor in (
            (backup_mod, "DB_PATH", database_mod.DB_PATH), (backup_mod, "BACKUP_DIR", self.backups),
            (config_router, "DB_PATH", database_mod.DB_PATH), (config_router, "DATA_DIR", database_mod.DATA_DIR), (config_router, "BACKUP_DIR", self.backups),
        ):
            patcher = mock.patch.object(modulo, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        for f in list(self.backups.glob("*.db")) if self.backups.exists() else []:
            f.unlink()
        self._pendrive = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pendrive.cleanup)
        self.pendrive = Path(self._pendrive.name)
        self._sql("DELETE FROM config WHERE chave IN ('pasta_copia_backup', 'copia_backup_ultima')")

    def _datar(self, arquivo, horas_atras):
        quando = time.time() - horas_atras * 3600
        os.utime(arquivo, (quando, quando))

    def _copiar(self, pasta):
        return self._pedido("POST", "/config/copiar-para-pasta", {"pasta": str(pasta)})


class TestFalhaDeBackupNaTela(_Base):
    def test_gerar_backup_que_falha_mostra_mensagem_e_nao_da_erro_500(self):
        for erro in (OSError("disco cheio"), sqlite3.OperationalError("database is locked"), backup_mod.BackupDanificado("cópia ruim")):
            with self.subTest(erro=type(erro).__name__):
                with mock.patch.object(config_router, "criar_backup", side_effect=erro), self.assertLogs("locacao", level="ERROR") as registro:
                    r = self._pedido("POST", "/config/backup")
                self.assertEqual((r.status, r.caminho, r.tipo), (303, "/config", "danger"), r.msg)
                self.assertIn("Não foi possível criar o backup agora", r.msg)
                self.assertIn("Nada foi alterado nos seus dados", r.msg)
                self.assertIn("[ATIVIDADE] Backup manual falhou", "\n".join(registro.output))

    def test_exportar_que_falha_volta_para_configuracoes_com_mensagem(self):
        with mock.patch.object(config_router, "criar_backup", side_effect=OSError("disco cheio")), self.assertLogs("locacao", level="ERROR") as registro:
            r = self._pedido("POST", "/config/exportar")
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/config", "danger"), r.msg)
        self.assertIn("disco cheio", r.msg)
        self.assertIn("[ATIVIDADE] Exportação de backup falhou", "\n".join(registro.output))

    def test_gerar_backup_normal_continua_funcionando(self):
        r = self._pedido("POST", "/config/backup")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertTrue(r.msg.startswith("Backup criado: locacao_"))
        self.assertEqual(len(list(self.backups.glob("*.db"))), 1)


class TestAvisoNoDashboard(_Base):
    def _dashboard(self):
        r = self._pedido("GET", "/")
        self.assertEqual(r.status, 200)
        return r.corpo

    def test_sem_nenhum_backup_avisa_em_vermelho(self):
        corpo = self._dashboard()
        self.assertIn('class="backup-atrasado"', corpo)
        self.assertIn("Atenção: nenhum backup gerado ainda", corpo)

    def test_backup_recente_mostra_o_texto_normal_sem_aviso(self):
        arquivo = backup_mod.criar_backup()
        self._datar(arquivo, 2)
        corpo = self._dashboard()
        self.assertNotIn("backup-atrasado", corpo)
        self.assertIn("Último backup:", corpo)

    def test_backup_com_mais_de_12_horas_avisa_com_a_data(self):
        arquivo = backup_mod.criar_backup()
        self._datar(arquivo, 13)
        corpo = self._dashboard()
        self.assertIn('class="backup-atrasado"', corpo)
        self.assertIn("mais de 12 horas", corpo)
        self.assertIn("Atenção: o último backup foi em", corpo)

    def test_o_limite_vale_para_o_backup_mais_recente(self):
        velho = backup_mod.criar_backup(prefixo="a")
        self._datar(velho, 30)
        novo = backup_mod.criar_backup(prefixo="b")
        self._datar(novo, 3)
        self.assertNotIn("backup-atrasado", self._dashboard())


class TestCopiarParaPendrive(_Base):
    def test_copia_o_backup_e_lembra_a_pasta(self):
        with mock.patch.object(config_router, "mesma_unidade_do_sistema", return_value=False):
            r = self._copiar(self.pendrive)
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/config", "success"), r.msg)
        self.assertIn("Backup copiado e conferido em", r.msg)
        arquivos = list(self.pendrive.glob("locacao_pendrive_*.db"))
        self.assertEqual(len(arquivos), 1)
        self.assertTrue(backup_mod.arquivo_integro(arquivos[0]))
        self.assertEqual(self._um("SELECT valor FROM config WHERE chave='pasta_copia_backup'"), str(self.pendrive))
        self.assertRegex(self._um("SELECT valor FROM config WHERE chave='copia_backup_ultima'"), r"^\d\d/\d\d/\d{4} \d\d:\d\d$")

    def test_a_tela_mostra_a_pasta_lembrada_e_a_data_da_ultima_copia(self):
        corpo = self._pedido("GET", "/config").corpo
        self.assertIn("Ainda não foi feita nenhuma cópia para pendrive.", corpo)
        self.assertIn("Copiar backup para pendrive", corpo)
        with mock.patch.object(config_router, "mesma_unidade_do_sistema", return_value=False):
            self._copiar(self.pendrive)
        corpo = self._pedido("GET", "/config").corpo
        self.assertIn(f'value="{self.pendrive}"', corpo)
        self.assertIn("Última cópia: ", corpo)
        self.assertNotIn("Ainda não foi feita", corpo)

    def test_cada_clique_guarda_um_arquivo_novo_sem_apagar_os_outros(self):
        antigo = self.pendrive / "locacao_pendrive_de_ontem.db"
        antigo.write_bytes(b"x")
        with mock.patch.object(config_router, "mesma_unidade_do_sistema", return_value=False):
            self._copiar(self.pendrive)
            time.sleep(1.1)
            self._copiar(self.pendrive)
        self.assertTrue(antigo.exists())
        self.assertEqual(len(list(self.pendrive.glob("locacao_pendrive_2*.db"))), 2)

    def test_pasta_no_mesmo_disco_do_sistema_copia_mas_avisa(self):
        r = self._copiar(self.pendrive)                    # a pasta de teste está no mesmo disco do banco de teste
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("no mesmo disco do sistema", r.msg)
        self.assertEqual(len(list(self.pendrive.glob("locacao_pendrive_*.db"))), 1)

    def test_pasta_vazia_ou_inexistente_e_recusada(self):
        r = self._copiar("")
        self.assertEqual((r.tipo, r.caminho), ("danger", "/config"))
        self.assertIn("Informe a pasta", r.msg)
        r = self._copiar(self.pendrive / "nao_existe")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Não encontrei a pasta", r.msg)
        self.assertIn("pendrive está conectado", r.msg)
        self.assertEqual(self._sql("SELECT valor FROM config WHERE chave='pasta_copia_backup'"), [])

    def test_pasta_de_rede_e_recusada(self):
        """De qualquer jeito que ela seja escrita, e ANTES de olhar se a pasta existe: só olhar já faria este computador se apresentar ao outro."""
        for caminho in ("\\\\servidor\\backups", "//servidor/backups", "/\\servidor\\backups", "\\/servidor/backups", "\\\\?\\UNC\\servidor\\backups", "\\??\\UNC\\servidor\\backups",
                        ' "/\\servidor\\backups"', "Backups", "\\Backups", "E:Backups"):
            with self.subTest(caminho=caminho), mock.patch.object(config_router, "Path", side_effect=AssertionError("não podia tocar na pasta")):
                r = self._copiar(caminho)
                self.assertEqual((r.status, r.tipo), (303, "danger"))
                self.assertIn("pastas de rede não são aceitas", r.msg)

    def test_letra_que_aponta_para_a_rede_e_recusada_e_a_do_pendrive_nao(self):
        with mock.patch.object(backup_mod.ctypes.windll.kernel32, "GetDriveTypeW", return_value=4) as tipo:       # 4 = unidade de rede (DRIVE_REMOTE)
            r = self._copiar(self.pendrive)
            self.assertEqual(r.tipo, "danger")
            self.assertIn("pastas de rede não são aceitas", r.msg)
            tipo.assert_called_once_with(self.pendrive.drive + "\\")
        self.assertEqual(list(self.pendrive.iterdir()), [])
        for tipo_da_unidade in (2, 3):       # pendrive e disco
            with mock.patch.object(backup_mod.ctypes.windll.kernel32, "GetDriveTypeW", return_value=tipo_da_unidade):
                self.assertTrue(backup_mod.pasta_deste_computador("e:/Backups"))
                self.assertTrue(backup_mod.pasta_deste_computador("E:"))

    def test_pasta_dentro_da_pasta_do_sistema_e_recusada(self):
        self.backups.mkdir(parents=True, exist_ok=True)
        for pasta in (self.backups, Path(database_mod.DATA_DIR)):
            with self.subTest(pasta=str(pasta)):
                r = self._copiar(pasta)
                self.assertEqual(r.tipo, "danger")
                self.assertIn("fora da pasta do sistema", r.msg)

    def test_erro_ao_copiar_mostra_mensagem_e_nao_lembra_a_pasta(self):
        with mock.patch.object(config_router, "copiar_para_pasta", side_effect=OSError("sem espaço no dispositivo")), \
                self.assertLogs("locacao", level="ERROR") as registro:
            r = self._copiar(self.pendrive)
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("Não foi possível copiar o backup", r.msg)
        self.assertIn("Nada foi alterado nos seus dados", r.msg)
        self.assertIn("[ATIVIDADE] Cópia do backup para", "\n".join(registro.output))
        self.assertEqual(self._sql("SELECT valor FROM config WHERE chave='pasta_copia_backup'"), [])

    def test_aspas_em_volta_do_caminho_colado_sao_ignoradas(self):
        with mock.patch.object(config_router, "mesma_unidade_do_sistema", return_value=False):
            r = self._copiar(f'"{self.pendrive}"')
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(len(list(self.pendrive.glob("locacao_pendrive_*.db"))), 1)

    def test_a_copia_fica_registrada_na_atividade_com_o_usuario(self):
        with mock.patch.object(config_router, "mesma_unidade_do_sistema", return_value=False), self.assertLogs("locacao", level="WARNING") as registro:
            self._copiar(self.pendrive)
        self.assertRegex("\n".join(registro.output), r"\[ATIVIDADE\] Backup copiado para .* por admin")


if __name__ == "__main__":
    unittest.main()
