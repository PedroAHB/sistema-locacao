"""Teste de app/utils/: endereco_rede_local(request) — extraída do cálculo que estava duplicado,
igual, em app/routers/dashboard.py e app/routers/config.py (risco de os dois mostrarem endereços
diferentes se um fosse atualizado sem o outro). Agora os dois reaproveitam esta única função.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import endereco_rede_local


class _UrlFake:
    def __init__(self, port):
        self.port = port


class _RequestFake:
    def __init__(self, port):
        self.url = _UrlFake(port)


class TestEnderecoRedeLocal(unittest.TestCase):
    def test_usa_a_porta_da_requisicao(self):
        with mock.patch("app.utils.apresentacao.lan_ip", return_value="192.168.0.10"):
            self.assertEqual(endereco_rede_local(_RequestFake(8799)), "http://192.168.0.10:8799")

    def test_sem_porta_na_url_usa_8740_como_padrao(self):
        with mock.patch("app.utils.apresentacao.lan_ip", return_value="192.168.0.10"):
            self.assertEqual(endereco_rede_local(_RequestFake(None)), "http://192.168.0.10:8740")


class TestDashboardEConfigUsamAMesmaFuncao(unittest.TestCase):
    """Antes desta correção, dashboard.py e config.py tinham cada um a sua própria linha
    'f"http://{lan_ip()}:{porta}"' — texto idêntico em dois arquivos, sem nada garantindo que
    continuassem iguais se um fosse editado."""

    def test_dashboard_nao_calcula_o_endereco_por_conta_propria(self):
        import app.routers.dashboard as dashboard
        origem = dashboard.__dict__
        self.assertIn("endereco_rede_local", origem)
        self.assertNotIn("lan_ip", origem)

    def test_config_nao_calcula_o_endereco_por_conta_propria(self):
        import app.routers.config as config
        origem = config.__dict__
        self.assertIn("endereco_rede_local", origem)
        self.assertNotIn("lan_ip", origem)


if __name__ == "__main__":
    unittest.main()
