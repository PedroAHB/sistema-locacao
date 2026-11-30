"""Testes: aviso de que a pasta de dados está dentro de um programa de nuvem (OneDrive, Dropbox...) — app/backup.py e a tela Configurações.
Achado DUR-05 do teste de durabilidade de 16/10/2026: uma cópia do arquivo do banco tirada por um programa de fora, no meio de uma gravação, pode
sair estragada (2 de 183 cópias não abriam).

Rodar com:
    python -m unittest tests.test_pasta_de_dados_sincronizada
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.routers.config as config_router
from tests.ajuda_servidor import BaseComServidor

servico = backup_mod.servico_de_sincronizacao_da_pasta


class TestReconhecerPastaDeNuvem(unittest.TestCase):
    def test_pastas_comuns_de_nuvem(self):
        casos = {
            r"C:\Users\Ana\OneDrive\Locacao\data": "OneDrive",
            r"C:\Users\Ana\OneDrive - Campinas Ltda\Documentos\Locacao\data": "OneDrive",
            r"C:\Users\Ana\Dropbox\Locacao\data": "Dropbox",
            r"C:\Users\Ana\Google Drive\Locacao\data": "Google Drive",
            r"C:\Users\Ana\GoogleDrive\Locacao\data": "Google Drive",
            r"C:\Users\Ana\iCloudDrive\Locacao\data": "iCloud",
            r"C:\Users\Ana\Nextcloud\Locacao\data": "Nextcloud",
            r"C:\Users\Ana\ownCloud\Locacao\data": "ownCloud",
            r"C:\Users\Ana\pCloudDrive\Locacao\data": "pCloud",
            r"C:\Users\Ana\MEGA\Locacao\data": "MEGA",
            r"D:\onedrive\Locacao\data": "OneDrive",                          # maiúsculas e minúsculas não importam
        }
        for caminho, esperado in casos.items():
            self.assertEqual(servico(caminho), esperado, caminho)

    def test_pastas_comuns_nao_sao_confundidas(self):
        for caminho in (r"C:\Users\Maria\Documents\Sistema de Locacao\data", r"C:\Locacao\data", r"D:\Sistemas\Campinas\data",
                        r"C:\Users\Omega\Documents\Locacao\data", r"C:\Users\Maria\Documentos\Megabytes\data"):
            self.assertIsNone(servico(caminho), caminho)

    def test_sem_argumento_olha_a_pasta_de_dados_do_sistema(self):
        with mock.patch.object(backup_mod, "DATA_DIR", Path(r"C:\Users\Ana\Dropbox\Locacao\data")):
            self.assertEqual(servico(), "Dropbox")
        with mock.patch.object(backup_mod, "DATA_DIR", Path(r"C:\Locacao\data")):
            self.assertIsNone(servico())

    def test_o_caminho_de_verdade_do_atalho_tambem_conta(self):
        """Uma pasta que parece comum mas é um atalho (junção) para dentro do OneDrive."""
        real = Path(r"C:\Users\Ana\OneDrive\Locacao\data")
        with mock.patch.object(Path, "resolve", return_value=real):
            self.assertEqual(servico(Path(r"C:\Locacao\data")), "OneDrive")


class TestAvisoNaTelaENoRegistro(BaseComServidor):
    def test_sem_nuvem_a_tela_nao_mostra_o_aviso_amarelo_mas_traz_a_orientacao(self):
        with mock.patch.object(config_router, "servico_de_sincronizacao_da_pasta", return_value=None):
            r = self._pedido("GET", "/config")
        self.assertEqual(r.status, 200)
        self.assertNotIn("A pasta dos dados está dentro da pasta do", r.corpo)
        self.assertIn("Histórico de Arquivos do Windows", r.corpo)
        self.assertIn("Copiar backup para pendrive", r.corpo)

    def test_com_nuvem_a_tela_mostra_o_aviso_amarelo_com_o_nome_do_programa(self):
        with mock.patch.object(config_router, "servico_de_sincronizacao_da_pasta", return_value="OneDrive"):
            r = self._pedido("GET", "/config")
        self.assertEqual(r.status, 200)
        self.assertIn("A pasta dos dados está dentro da pasta do OneDrive", r.corpo)
        self.assertIn("flash warning", r.corpo)
        self.assertIn("C:\\Locacao", r.corpo)                      # diz para onde mover

    def test_a_abertura_registra_na_atividade_quando_a_pasta_esta_na_nuvem(self):
        with mock.patch.object(backup_mod, "servico_de_sincronizacao_da_pasta", return_value="Dropbox"), \
             mock.patch.object(backup_mod, "backup_se_necessario"), \
             mock.patch.object(backup_mod, "separar_backups_incompletos"):
            with self.assertLogs("locacao", level="WARNING") as capturado:
                backup_mod.backup_ao_abrir()
        self.assertTrue(any("[ATIVIDADE]" in linha and "Dropbox" in linha for linha in capturado.output), capturado.output)

    def test_a_abertura_nao_registra_nada_quando_a_pasta_e_comum(self):
        with mock.patch.object(backup_mod, "servico_de_sincronizacao_da_pasta", return_value=None), \
             mock.patch.object(backup_mod, "backup_se_necessario"), \
             mock.patch.object(backup_mod, "separar_backups_incompletos"):
            with self.assertNoLogs("locacao", level="WARNING"):
                self.assertTrue(backup_mod.backup_ao_abrir())

    def test_o_aviso_nao_impede_o_backup_da_abertura(self):
        with mock.patch.object(backup_mod, "servico_de_sincronizacao_da_pasta", return_value="Dropbox"), \
             mock.patch.object(backup_mod, "backup_se_necessario") as fazer, \
             mock.patch.object(backup_mod, "separar_backups_incompletos"):
            self.assertTrue(backup_mod.backup_ao_abrir())
        fazer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
