"""Teste do PASSO A.5 da auditoria funcional: tela de atividade do sistema, lendo as linhas do log
já marcadas com o prefixo "[ATIVIDADE]" (ver o passo anterior) — app/utils/apresentacao.py:ler_atividade_recente
e a rota GET /config/atividade (app/routers/config.py), com o link ficando dentro de Configurações
(decisão do usuário: nada de item próprio no menu "Sistema", para não confundir o dia a dia).

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
import app.main as main_mod
from app.utils import apresentacao as apresentacao_mod
from app.routers import config as config_router
from app.utils import ler_atividade_recente

TEMPLATE_CONFIG = Path(__file__).resolve().parent.parent / "app" / "templates" / "config.html"
TEMPLATE_BASE = Path(__file__).resolve().parent.parent / "app" / "templates" / "base.html"

LINHAS_LOG = (
    "2026-09-28 09:17:20,472 WARNING [ATIVIDADE] Contrato 2 marcado como não devolvido por Teste: 2 equipamentos com o cliente.\n"
    "2026-09-28 09:17:20,514 WARNING [ATIVIDADE] Conta a receber 1 excluída por Teste: R$ 150,00 de recebimento apagado do caixa (confirmado explicitamente).\n"
    "2026-09-28 09:17:20,525 WARNING [ATIVIDADE] Contrato 1 excluído por operador com R$ 150,00 de pagamento já registrado (confirmado explicitamente).\n"
    "2026-09-28 09:17:22,751 WARNING Valor pago acima do devido deste relatório, confirmado por Teste no relatório R-1: pago=R$200.00 devido=R$100.00\n"
    "Traceback (most recent call last):\n"
    "  File \"app/main.py\", linha 44, em erro_interno\n"
)


class TestLerAtividadeRecente(unittest.TestCase):
    def _arquivo(self, conteudo):
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".log", delete=False, encoding="utf-8")
        tmp.write(conteudo)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return Path(tmp.name)

    def test_arquivo_inexistente_devolve_lista_vazia(self):
        self.assertEqual(ler_atividade_recente(Path(tempfile.gettempdir()) / "nao-existe-de-verdade.log"), [])

    def test_so_pega_linhas_com_o_prefixo_atividade(self):
        linhas = ler_atividade_recente(self._arquivo(LINHAS_LOG))
        # 3 linhas [ATIVIDADE]; a de "valor pago acima do devido" e o traceback ficam de fora
        self.assertEqual(len(linhas), 3)

    def test_mais_recente_primeiro(self):
        linhas = ler_atividade_recente(self._arquivo(LINHAS_LOG))
        self.assertEqual([l["usuario"] for l in linhas], ["operador", "Teste", "Teste"])

    def test_extrai_data_hora_e_usuario(self):
        linhas = ler_atividade_recente(self._arquivo(LINHAS_LOG))
        primeira = linhas[0]
        self.assertEqual(primeira["data_hora"], "2026-09-28 09:17:20")
        self.assertEqual(primeira["usuario"], "operador")
        self.assertEqual(primeira["mensagem"], "Contrato 1 excluído por operador com R$ 150,00 de pagamento já registrado (confirmado explicitamente).")

    def test_mensagem_fora_do_padrao_por_usuario_nao_quebra(self):
        linhas = ler_atividade_recente(self._arquivo("2026-09-28 09:00:00,000 WARNING [ATIVIDADE] Algo aconteceu sem usuário identificável.\n"))
        self.assertEqual(len(linhas), 1)
        self.assertIsNone(linhas[0]["usuario"])
        self.assertEqual(linhas[0]["mensagem"], "Algo aconteceu sem usuário identificável.")

    def test_respeita_o_limite(self):
        conteudo = "".join(
            f"2026-09-28 09:00:{i:02d},000 WARNING [ATIVIDADE] Ação número {i} por Teste: feito.\n" for i in range(10)
        )
        linhas = ler_atividade_recente(self._arquivo(conteudo), limite=3)
        self.assertEqual(len(linhas), 3)
        self.assertEqual(linhas[0]["mensagem"], "Ação número 9 por Teste: feito.")  # a mais recente


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class _RequestFake:
    query_params = {}

    class state:
        usuario = "Teste"


class TestRotaDeAtividade(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher_conn1 = mock.patch.object(config_router, "get_connection", lambda: self.conn)
        patcher_conn1.start()
        self.addCleanup(patcher_conn1.stop)
        patcher_conn2 = mock.patch.object(apresentacao_mod, "get_connection", lambda: self.conn)
        patcher_conn2.start()
        self.addCleanup(patcher_conn2.stop)

        self.capturado = {}

        def _fake_template_response(request, nome, ctx):
            self.capturado["nome"] = nome
            self.capturado.update(ctx)
            return "resposta-fake"

        patcher_tpl = mock.patch.object(main_mod.templates, "TemplateResponse", _fake_template_response)
        patcher_tpl.start()
        self.addCleanup(patcher_tpl.stop)

        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".log", delete=False, encoding="utf-8")
        tmp.write(LINHAS_LOG)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        patcher_log = mock.patch.object(config_router, "LOG_PATH", Path(tmp.name))
        patcher_log.start()
        self.addCleanup(patcher_log.stop)

    def test_rota_usa_o_template_de_atividade_e_passa_as_linhas(self):
        config_router.atividade(_RequestFake())
        self.assertEqual(self.capturado["nome"], "config_atividade.html")
        self.assertEqual(len(self.capturado["linhas"]), 3)
        self.assertEqual(self.capturado["linhas"][0]["usuario"], "operador")


class TestEstruturaDoLinkEmConfiguracoes(unittest.TestCase):
    """O acesso é um link dentro de Configurações, não um item novo no menu lateral — decisão do
    usuário para não confundir quem usa o sistema no dia a dia."""

    def test_config_html_tem_o_link_para_a_tela_de_atividade(self):
        html = TEMPLATE_CONFIG.read_text(encoding="utf-8")
        self.assertIn('href="/config/atividade"', html)

    def test_menu_lateral_nao_ganhou_item_novo(self):
        html = TEMPLATE_BASE.read_text(encoding="utf-8")
        self.assertNotIn("/config/atividade", html)


if __name__ == "__main__":
    unittest.main()
