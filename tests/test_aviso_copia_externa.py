"""AUD-15 da auditoria de 08/12/2026: a cada 30 dias sem cópia dos dados para fora do computador, o Dashboard pede uma (pendrive ou Google Drive).

Baixar um backup (Exportar ou o link da lista) e copiar para um pendrive marcam a data; a data antiga da cópia para pendrive, de antes desta regra, também vale.

Rodar com:
    python -m unittest tests.test_aviso_copia_externa
"""
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.backup import CHAVE_COPIA_EXTERNA, DIAS_COPIA_EXTERNA
from tests.ajuda_servidor import BaseComServidor

AVISO = 'id="aviso-copia-externa"'


class TestAvisoDeCopiaExterna(BaseComServidor):
    def setUp(self):
        self._sql("DELETE FROM config WHERE chave IN (?, 'copia_backup_ultima')", CHAVE_COPIA_EXTERNA)

    def _painel(self):
        return self._pedido("GET", "/").corpo

    def _marcar(self, dia):
        self._sql("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", CHAVE_COPIA_EXTERNA, dia.isoformat())

    def test_sem_nenhuma_copia_o_aviso_aparece(self):
        corpo = self._painel()
        self.assertIn(AVISO, corpo)
        self.assertIn("Ainda não foi feita nenhuma cópia", corpo)
        self.assertIn("Google Drive", corpo)

    def test_copia_recente_nao_avisa(self):
        self._marcar(date.today() - timedelta(days=DIAS_COPIA_EXTERNA))
        self.assertNotIn(AVISO, self._painel())

    def test_copia_velha_avisa_com_a_data(self):
        velha = date.today() - timedelta(days=DIAS_COPIA_EXTERNA + 1)
        self._marcar(velha)
        corpo = self._painel()
        self.assertIn(AVISO, corpo)
        self.assertIn(velha.strftime("%d/%m/%Y"), corpo)

    def test_data_antiga_da_copia_para_pendrive_tambem_vale(self):
        self._sql("INSERT INTO config (chave, valor) VALUES ('copia_backup_ultima', ?)", (datetime.now() - timedelta(days=3)).strftime("%d/%m/%Y %H:%M"))
        self.assertNotIn(AVISO, self._painel())

    def test_baixar_uma_copia_marca_a_data_e_tira_o_aviso(self):
        self.assertEqual(self._pedido("POST", "/config/exportar").status, 200)
        self.assertEqual(self._um("SELECT valor FROM config WHERE chave=?", CHAVE_COPIA_EXTERNA), date.today().isoformat())
        self.assertNotIn(AVISO, self._painel())


if __name__ == "__main__":
    unittest.main()
