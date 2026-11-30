"""Testes do corredor da suíte (tests/rodar_tudo.py) e do isolamento dos dados de teste (LOCACAO_DADOS).

- o relatório mostra quantos testes rodaram e a cobertura; `--minimo` acima do que se tem sai com erro; `--sem-cobertura` não mede; filtro sem arquivo avisa;
- rodar a suíte NUNCA toca o banco real: a pasta dos dados vira uma pasta temporária (o sistema cria o banco e faz backup ao ser importado);
- importar o pacote `tests` aponta LOCACAO_DADOS para uma pasta temporária; a variável vale para a pasta dos dados do sistema.

Roda o corredor de verdade, num subprocesso, só sobre um arquivo de teste pequeno.

Rodar com:
    python -m unittest tests.test_rodar_tudo_e_isolamento
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CORREDOR = RAIZ / "tests" / "rodar_tudo.py"
BANCO_REAL = RAIZ / "data" / "locacao.db"


def _rodar(*argumentos, ambiente=None):
    env = {k: v for k, v in os.environ.items() if k != "LOCACAO_DADOS"}
    env.update(ambiente or {})
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(CORREDOR), *argumentos], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=RAIZ, env=env, timeout=300)


class TestCorredor(unittest.TestCase):
    def test_relatorio_com_testes_e_cobertura(self):
        r = _rodar("comandos_e_rotas_soltas")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"TESTES: 4 rodados em \d+ s \(1 arquivos\) — 0 falha\(s\), 0 erro\(s\), 0 ignorado\(s\)")
        self.assertRegex(r.stdout, r"COBERTURA: \d+ de \d+ linhas de código de app/ executadas pelos testes = \d+\.\d%")
        self.assertIn("Rotas (telas e ações) que nenhum teste executa:", r.stdout)

    def test_minimo_acima_do_que_se_tem_sai_com_erro(self):
        r = _rodar("comandos_e_rotas_soltas", "--minimo", "99.9")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Cobertura abaixo do mínimo pedido (99.9%).", r.stdout)

    def test_minimo_baixo_passa(self):
        self.assertEqual(_rodar("comandos_e_rotas_soltas", "--minimo", "1").returncode, 0)

    def test_sem_cobertura_nao_mede(self):
        r = _rodar("comandos_e_rotas_soltas", "--sem-cobertura")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("TESTES: 4 rodados", r.stdout)
        self.assertNotIn("COBERTURA:", r.stdout)

    def test_detalhe_e_faltam_listam_o_que_nenhum_teste_executa(self):
        r = _rodar("comandos_e_rotas_soltas", "--detalhe", "--faltam", "backup.py")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Arquivos com mais linhas sem teste:", r.stdout)
        self.assertIn("Funções que nenhum teste executa:", r.stdout)
        self.assertIn("--- app/backup.py:", r.stdout)

    def test_filtro_sem_arquivo_avisa_e_sai_com_erro(self):
        r = _rodar("nenhum-arquivo-assim")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Nenhum arquivo de teste encontrado", r.stdout)

    def test_teste_que_falha_aparece_no_relatorio_e_sai_com_erro(self):
        pasta = RAIZ / "tests"
        arquivo = pasta / "test_zz_falha_de_proposito.py"
        arquivo.write_text("import unittest\nclass T(unittest.TestCase):\n    def test_falha(self):\n        self.assertEqual(1, 2)\n", encoding="utf-8")
        try:
            r = _rodar("zz_falha_de_proposito", "--sem-cobertura")
        finally:
            arquivo.unlink()
        self.assertEqual(r.returncode, 1)
        self.assertIn("1 falha(s)", r.stdout)
        self.assertIn("AssertionError: 1 != 2", r.stdout)


class TestIsolamentoDosDados(unittest.TestCase):
    def test_rodar_a_suite_nao_toca_o_banco_real(self):
        antes = (BANCO_REAL.stat().st_mtime_ns, BANCO_REAL.stat().st_size) if BANCO_REAL.exists() else None
        pasta_antes = sorted(p.name for p in (RAIZ / "data").glob("*")) if (RAIZ / "data").exists() else None
        self.assertEqual(_rodar("comandos_e_rotas_soltas", "--sem-cobertura").returncode, 0)
        depois = (BANCO_REAL.stat().st_mtime_ns, BANCO_REAL.stat().st_size) if BANCO_REAL.exists() else None
        self.assertEqual(depois, antes)
        self.assertEqual(sorted(p.name for p in (RAIZ / "data").glob("*")) if (RAIZ / "data").exists() else None, pasta_antes)

    def test_a_variavel_define_a_pasta_dos_dados_do_sistema(self):
        codigo = ("import app.database as d, sys; print(d.DATA_DIR); print(d.DB_PATH)")
        r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, cwd=RAIZ, env={**os.environ, "LOCACAO_DADOS": str(RAIZ / "tests")}, timeout=60)
        linhas = r.stdout.splitlines()                                                  # (o caminho pode ter espaço, como "Sistema de Locacao")
        self.assertEqual(Path(linhas[0]), RAIZ / "tests")
        self.assertEqual(Path(linhas[1]), RAIZ / "tests" / "locacao.db")

    def test_sem_a_variavel_a_pasta_continua_sendo_data(self):
        env = {k: v for k, v in os.environ.items() if k != "LOCACAO_DADOS"}
        r = subprocess.run([sys.executable, "-c", "import app.database as d; print(d.DATA_DIR)"], capture_output=True, text=True, cwd=RAIZ, env=env, timeout=60)
        self.assertEqual(Path(r.stdout.strip()), RAIZ / "data")

    def test_importar_o_pacote_de_testes_aponta_os_dados_para_uma_pasta_temporaria(self):
        env = {k: v for k, v in os.environ.items() if k != "LOCACAO_DADOS"}
        codigo = "import tests, os, tempfile; d = os.environ['LOCACAO_DADOS']; print(d); print(os.path.isdir(d))"
        r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, cwd=RAIZ, env=env, timeout=60)
        pasta, existe = r.stdout.split("\n")[:2]
        self.assertTrue(Path(pasta).name.startswith("locacao_testes_"), r.stdout + r.stderr)
        self.assertEqual(existe, "True")
        self.assertFalse(Path(pasta).exists())                                         # e some sozinha quando o processo termina

    def test_a_variavel_ja_definida_nao_e_trocada(self):
        env = {**os.environ, "LOCACAO_DADOS": str(RAIZ / "tests")}
        r = subprocess.run([sys.executable, "-c", "import tests, os; print(os.environ['LOCACAO_DADOS'])"], capture_output=True, text=True, cwd=RAIZ, env=env, timeout=60)
        self.assertEqual(Path(r.stdout.strip()), RAIZ / "tests")


if __name__ == "__main__":
    unittest.main()
