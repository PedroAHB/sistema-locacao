"""Pasta dos testes. Importar `tests` (como em `python -m unittest tests.test_x`) aponta os dados do sistema para uma pasta TEMPORÁRIA, a não ser que
LOCACAO_DADOS já esteja definida: o sistema cria o banco, faz backup e grava o registro assim que é importado, e isso nunca pode acontecer no banco
real da empresa. O jeito mais seguro e completo de rodar tudo é `python tests/rodar_tudo.py` (faz o mesmo antes de qualquer importação)."""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("LOCACAO_DADOS"):
    _pasta = tempfile.mkdtemp(prefix="locacao_testes_")
    os.environ["LOCACAO_DADOS"] = _pasta
    atexit.register(shutil.rmtree, _pasta, ignore_errors=True)
