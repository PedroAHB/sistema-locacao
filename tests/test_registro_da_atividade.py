"""Testes: os registros da Atividade ficam num arquivo só deles (data/logs/atividade.log), que nunca apaga nada (decisão do dono, 29/12/2026).

- pedidos recusados e erros enchem o app.log, que apaga o mais antigo, mas não tiram nada da Atividade;
- o histórico que ainda estava nos app.log antigos passa para o arquivo novo uma vez só, em ordem;
- um endereço com caractere proibido, um aviso malfeito e um filtro enorme não escrevem um texto sem tamanho no registro.

Rodar com:
    python -m unittest tests.test_registro_da_atividade
"""
import http.client
import json
import logging
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main as main_mod  # noqa: E402
from app.auth import COOKIE_SESSAO  # noqa: E402
from app.utils.apresentacao import arquivo_da_atividade, ler_atividade_recente  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402

logger = logging.getLogger("locacao")


class TestNinguemEmpurraOsRegistrosParaFora(BaseComServidor):
    def _cru(self, metodo, caminho, corpo=None, cabecalhos=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos or {})
            r = conn.getresponse()
            r.read()
            return r.status
        finally:
            conn.close()

    def _tamanho(self, nome):
        arquivo = main_mod.LOG_DIR / nome
        return arquivo.stat().st_size if arquivo.exists() else 0

    def test_pedidos_recusados_sem_login_nao_tiram_nada_da_tela(self):
        logger.warning("[ATIVIDADE] Contrato A-77 excluído por admin: teste do registro.")
        antes = self._tamanho("app.log")
        for _ in range(60):
            self.assertEqual(self._cru("POST", "/" + "x" * 50_000, cabecalhos={"Origin": "http://outro.example"}), 403)
        self.assertIn("Contrato A-77 excluído", self._pedido("GET", "/config/atividade").corpo)
        self.assertLess(self._tamanho("app.log") - antes, 60 * 500)            # o endereço comprido é cortado

    def test_cada_registro_vai_para_o_seu_arquivo(self):
        logger.warning("[ATIVIDADE] Contrato A-78 excluído por admin: teste.")
        logger.warning("Erro comum A-79, que cita [ATIVIDADE] no meio")
        app_log, atividade = ((main_mod.LOG_DIR / n).read_text(encoding="utf-8") for n in ("app.log", "atividade.log"))
        self.assertIn("A-78", atividade)
        self.assertNotIn("A-78", app_log)
        self.assertIn("A-79", app_log)
        self.assertNotIn("A-79", atividade)

    def test_o_arquivo_da_atividade_nunca_apaga_o_mais_antigo(self):
        (dela,) = [h for h in logging.getLogger().handlers if str(getattr(h, "baseFilename", "")).endswith("atividade.log")]
        self.assertIs(type(dela), logging.FileHandler)

    def test_endereco_com_caractere_proibido_e_nao_encontrado_e_nao_enche_o_registro(self):
        antes = self._tamanho("app.log")
        for caminho in ("/static/%3C", "/static/a%3Ab%3F", "/static/%00", "/static/con%7C.css"):
            self.assertEqual(self._cru("GET", caminho), 404, caminho)
        self.assertEqual(self._tamanho("app.log"), antes)
        self.assertEqual(self._cru("GET", "/static/css/style.css"), 200)

    def test_aviso_malfeito_da_trava_de_conteudo_nao_vira_erro(self):
        cabecalhos = {"Cookie": f"{COOKIE_SESSAO}={self.token}", "Content-Type": "application/csp-report"}
        with self.assertNoLogs("locacao", level="ERROR"):
            for corpo in (json.dumps({"csp-report": {"blocked-uri": "http://["}}), "[" * 4000 + "]" * 4000):
                self.assertEqual(self._cru("POST", "/csp-relatorio", corpo.encode(), cabecalhos), 204, corpo[:40])

    def test_filtro_enorme_numa_exportacao_entra_cortado(self):
        antes = self._tamanho("atividade.log")
        r = self._pedido("GET", "/relatorios/locacoes?" + urlencode({"formato": "csv", "cliente": "z" * 20_000}))
        self.assertEqual(r.status, 200)
        novo = self._tamanho("atividade.log") - antes
        self.assertGreater(novo, 0)
        self.assertLess(novo, 1_000)


class TestTextoComprido(unittest.TestCase):
    def test_registro_comprido_demais_e_cortado(self):
        registro = logging.LogRecord("locacao", logging.WARNING, __file__, 1, "[ATIVIDADE] Contrato %s", ("x" * 50_000,), None)
        main_mod._AtividadeEmUmaLinha().filter(registro)
        self.assertLess(len(registro.getMessage()), 4_100)
        self.assertTrue(registro.getMessage().endswith("(texto cortado)"))


class TestHistoricoQueJaExistia(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="atividade_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def _linha(self, dia, texto):
        return f"2026-12-{dia:02d} 10:00:00,000 WARNING [ATIVIDADE] {texto} por admin: x"

    def test_passa_uma_vez_so_em_ordem_e_sem_os_erros(self):
        (self.pasta / "app.log.2").write_text(self._linha(1, "um") + "\n2026-12-01 11:00:00,000 ERROR quebrou\nTraceback\n", encoding="utf-8")
        (self.pasta / "app.log.1").write_text(self._linha(2, "dois"), encoding="utf-8")                 # sem a quebra de linha no fim
        (self.pasta / "app.log").write_text(self._linha(3, "três") + "\n", encoding="utf-8")
        antigo = (self.pasta / "app.log").read_bytes()
        destino = arquivo_da_atividade(self.pasta)
        self.assertEqual(destino.name, "atividade.log")
        self.assertEqual([l["mensagem"] for l in ler_atividade_recente(destino)], ["três por admin: x", "dois por admin: x", "um por admin: x"])
        arquivo_da_atividade(self.pasta)
        self.assertEqual(len(ler_atividade_recente(destino)), 3)
        self.assertEqual((self.pasta / "app.log").read_bytes(), antigo)                                  # o arquivo antigo não é tocado
        self.assertEqual(sorted(p.name for p in self.pasta.iterdir()), ["app.log", "app.log.1", "app.log.2", "atividade.log"])

    def test_sistema_novo_sem_historico(self):
        self.assertEqual(ler_atividade_recente(arquivo_da_atividade(self.pasta)), [])


if __name__ == "__main__":
    unittest.main()
