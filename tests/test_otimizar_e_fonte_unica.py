"""Fase 1 da revisão: (1) PRAGMA optimize ao abrir o sistema e a cada rodada de backup, sem nunca derrubar nada; (2) uma só conta de meses e uma só tabela de
períodos (a cobrança, a manutenção e a ficha do contrato leem da mesma fonte)."""
import logging
import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import app.backup as backup_mod
import app.database as database_mod
import app.manutencao.planos as manutencao_mod      # o módulo da manutenção que faz a conta de meses (planos preventivos por meses)
import app.utils as utils_mod


class OtimizarBanco(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        senhas = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        senhas.start()
        self.addCleanup(senhas.stop)
        self.db = Path(self._tmp.name) / "otimizar.db"
        database_mod.atualizar_esquema_do_arquivo(self.db)
        p = mock.patch.object(database_mod, "DB_PATH", self.db)
        p.start()
        self.addCleanup(p.stop)

    def test_roda_e_o_banco_continua_inteiro(self):
        self.assertTrue(database_mod.otimizar_banco())
        c = sqlite3.connect(self.db)
        try:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            c.close()

    def test_banco_ocupado_so_vai_para_o_log(self):
        with mock.patch.object(database_mod.sqlite3, "connect", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertLogs("locacao", level="WARNING") as log:
                self.assertFalse(database_mod.otimizar_banco())
        self.assertTrue(any("PRAGMA optimize não rodou" in m for m in log.output))

    def test_rodada_de_backup_otimiza_depois_do_backup_que_deu_certo(self):
        with mock.patch.object(backup_mod, "criar_backup"), mock.patch.object(backup_mod, "podar_backups"), mock.patch.object(backup_mod, "otimizar_banco") as otimizar:
            self.assertTrue(backup_mod.rodada_de_backup(esperar=lambda s: None))
        otimizar.assert_called_once_with()

    def test_rodada_de_backup_que_falha_nao_otimiza(self):
        with mock.patch.object(backup_mod, "criar_backup", side_effect=OSError("disco cheio")), mock.patch.object(backup_mod, "otimizar_banco") as otimizar, \
                self.assertLogs("locacao", level=logging.ERROR):
            self.assertFalse(backup_mod.rodada_de_backup(esperar=lambda s: None))
        otimizar.assert_not_called()


class FonteUnica(unittest.TestCase):
    def test_a_manutencao_usa_a_mesma_conta_de_meses_da_cobranca(self):
        self.assertIs(manutencao_mod._add_meses, utils_mod._add_meses)
        self.assertEqual(manutencao_mod._add_meses(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(manutencao_mod._add_meses(date(2024, 1, 31), 1), date(2024, 2, 29))
        self.assertEqual(manutencao_mod._add_meses(date(2026, 11, 15), 3), date(2027, 2, 15))

    def test_as_tabelas_de_periodo_tem_as_mesmas_chaves(self):
        self.assertEqual(set(utils_mod.PERIODO_DIAS), set(utils_mod.PERIODOS))
        self.assertEqual(set(utils_mod._NOME_PERIODO), set(utils_mod.PERIODOS))

    def test_o_preco_por_peca_le_os_dias_da_tabela_unica(self):
        equip = {"tipo_precificacao": "por_peca_dia", "preco_quinzena": 1.0}
        self.assertEqual(utils_mod.calcular_valor_item(equip, 10, "quinzena"), 150.0)
        with mock.patch.dict(utils_mod.PERIODO_DIAS, {"quinzena": 10}):
            self.assertEqual(utils_mod.calcular_valor_item(equip, 10, "quinzena"), 100.0)
        # e as 4 faixas de hoje continuam as de sempre
        for periodo, dias in (("diaria", 1), ("semana", 7), ("quinzena", 15), ("mes", 30)):
            self.assertEqual(utils_mod.PERIODO_DIAS[periodo], dias)

    def test_a_ficha_do_contrato_escreve_os_periodos_no_singular_e_no_plural(self):
        self.assertEqual(utils_mod._NOME_PERIODO, {"diaria": ("diária", "diárias"), "semana": ("semana", "semanas"), "quinzena": ("quinzena", "quinzenas"), "mes": ("mês", "meses")})


if __name__ == "__main__":
    unittest.main()
