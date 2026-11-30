"""`rotas_planas` (tools/retrato/ajuda.py, usada pelos testes que percorrem todas as rotas e pelo retrato): lista as rotas do app uma a uma em qualquer versão do FastAPI.

A partir da 0.142, `include_router` não copia as rotas para `app.routes`: guarda um `_IncludedRouter` (roteador original + prefixo da inclusão). Quem lia só `app.routes` passou a enxergar
4 rotas de 118, e o retrato (e os testes que abrem todas as telas) ficaram cegos sem dar erro. Este teste garante que a lista continua completa na versão instalada.

Rodar com:
    python -m unittest tests.test_rotas_planas
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_rotas import rotas_planas


def rota(path, *metodos):
    return SimpleNamespace(path=path, methods=set(metodos), endpoint=lambda: None, name=path)


class TestComEstruturasDeMentira(unittest.TestCase):
    def test_versao_antiga_as_rotas_ja_estao_no_primeiro_nivel(self):
        app = SimpleNamespace(routes=[rota("/a", "GET"), rota("/b/{id}", "POST"), SimpleNamespace(path="/static", routes=[])])
        self.assertEqual([(r.path, sorted(r.methods)) for r in rotas_planas(app)], [("/a", ["GET"]), ("/b/{id}", ["POST"])])

    def test_versao_nova_entra_no_roteador_incluido_e_soma_o_prefixo_da_inclusao(self):
        interno = SimpleNamespace(routes=[rota("/clientes", "GET"), rota("/clientes/{id}", "GET", "HEAD")])
        incluido = SimpleNamespace(original_router=interno, include_context=SimpleNamespace(prefix="/api"))
        sem_prefixo = SimpleNamespace(original_router=SimpleNamespace(routes=[rota("/saude", "GET")]), include_context=SimpleNamespace(prefix=""))
        app = SimpleNamespace(routes=[rota("/docs", "GET"), incluido, sem_prefixo])
        self.assertEqual([r.path for r in rotas_planas(app)], ["/docs", "/api/clientes", "/api/clientes/{id}", "/saude"])

    def test_roteador_dentro_de_roteador_soma_os_dois_prefixos(self):
        fundo = SimpleNamespace(original_router=SimpleNamespace(routes=[rota("/c", "GET")]), include_context=SimpleNamespace(prefix="/y"))
        meio = SimpleNamespace(original_router=SimpleNamespace(routes=[fundo]), include_context=SimpleNamespace(prefix="/x"))
        self.assertEqual([r.path for r in rotas_planas(SimpleNamespace(routes=[meio]))], ["/x/y/c"])


class TestComOSistemaDeVerdade(unittest.TestCase):
    def test_a_lista_do_sistema_esta_completa(self):
        from app.main import app
        rotas = rotas_planas(app)
        caminhos = {(r.path, m) for r in rotas for m in r.methods}
        self.assertGreater(len(rotas), 100, "a lista de rotas veio quase vazia: o FastAPI mudou a forma de guardar as rotas incluídas?")
        for esperado in (("/saude", "GET"), ("/", "GET"), ("/login", "POST"), ("/calculadora/gerar", "POST"), ("/locacoes/{locacao_id}/relatorio/novo", "POST"),
                         ("/financeiro", "GET"), ("/manutencao/os/nova", "GET")):
            self.assertIn(esperado, caminhos)
        self.assertTrue(all(callable(r.endpoint) for r in rotas if r.path != "/openapi.json" and not r.path.startswith("/docs") and r.path != "/redoc"))


if __name__ == "__main__":
    unittest.main()
