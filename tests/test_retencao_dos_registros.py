"""Teste: quanto tempo os registros ficam guardados. A Atividade fica para sempre (tests/test_registro_da_atividade.py).

Rodar com:
    python -m unittest tests.test_retencao_dos_registros
"""
import logging
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import app.main as main_mod  # noqa: E402


class TestRetencaoDosRegistros(unittest.TestCase):
    def test_quantos_arquivos_antigos_ficam_e_o_readme_diz_o_mesmo(self):
        leia = (RAIZ / "README.md").read_text(encoding="utf-8")
        for registro, arquivo, mb, minimo in ((logging.getLogger(), "app.log", 2, 20), (main_mod.acesso_log, "acesso.log", 1, 50)):
            (m,) = [h for h in registro.handlers if str(getattr(h, "baseFilename", "")).endswith(arquivo)]
            self.assertEqual(m.maxBytes, mb * 1_000_000, arquivo)
            self.assertGreaterEqual(m.backupCount, minimo, arquivo)
            (linha,) = [l for l in leia.splitlines() if l.startswith(f"| `{arquivo}` |")]
            self.assertIn(f"{mb} MB × {m.backupCount}", linha)


if __name__ == "__main__":
    unittest.main()
