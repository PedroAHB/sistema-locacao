"""A versão do sistema (app/versao.py): código curto do commit e data; sem Git, "instalação sem Git"; nunca derruba nada."""
import subprocess
import unittest
from unittest import mock

import app.versao as versao_mod


class VersaoDoSistema(unittest.TestCase):
    def setUp(self):
        versao_mod.versao_do_sistema.cache_clear()
        self.addCleanup(versao_mod.versao_do_sistema.cache_clear)

    def _git(self, saida, codigo=0):
        return mock.patch.object(versao_mod.subprocess, "run", return_value=subprocess.CompletedProcess([], codigo, stdout=saida, stderr=""))

    def test_com_git_mostra_codigo_e_data_em_dia_mes_ano(self):
        with self._git("714ba25|2026-10-05\n"):
            v = versao_mod.versao_do_sistema()
        self.assertEqual(v, {"codigo": "714ba25", "data": "05/10/2026", "texto": "714ba25 de 05/10/2026"})

    def test_sem_git_instalado(self):
        with mock.patch.object(versao_mod.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertEqual(versao_mod.versao_do_sistema()["texto"], "instalação sem Git")

    def test_pasta_que_nao_e_repositorio(self):
        with self._git("", codigo=128):
            self.assertEqual(versao_mod.versao_do_sistema()["texto"], "instalação sem Git")

    def test_demora_do_git_nao_derruba(self):
        with mock.patch.object(versao_mod.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertEqual(versao_mod.versao_do_sistema()["codigo"], "")

    def test_resposta_estranha_nao_derruba(self):
        with self._git("lixo|sem-formato\n"):
            self.assertEqual(versao_mod.versao_do_sistema()["texto"], "instalação sem Git")

    def test_e_calculada_uma_vez_so(self):
        with self._git("abc1234|2026-01-02\n") as run:
            versao_mod.versao_do_sistema()
            versao_mod.versao_do_sistema()
        self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
