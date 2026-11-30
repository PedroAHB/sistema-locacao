"""Testes: toda rota que recebe o número de um registro, chamada com um número que não existe (ou com o de outro contrato), responde com mensagem e nunca com erro.

Achado ACH-10 da auditoria de 05/10/2026: os caminhos de "não encontrado" de dezenas de rotas nunca eram executados pela suíte. Aqui o teste lê as rotas que o
sistema registra e chama CADA UMA (GET e POST) com o número 99999999 no lugar de cada id, e também com o id de um registro de verdade no lugar errado (ex.: o relatório
de um contrato no endereço de outro). O resultado tem de ser um redirecionamento com mensagem em vermelho (303) ou, no máximo, uma tela normal (200): nunca 4xx
nem 5xx, e nada pode ser gravado ou apagado no banco.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_toda_rota_com_id_inexistente
"""
import http.client
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app
from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_rotas import rotas_planas

INEXISTENTE = "99999999"
SEM_TELA_DE_REGISTRO = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/login", "/logout", "/csp-relatorio", "/relatorios/resumo-de-locacao/previa"}      # o "/csp-relatorio" só recebe o aviso do navegador (204), sem formulário; a prévia do Resumo só atende o pedido da tela (fetch) e responde 400 com {"erro": texto} (tests/test_resumo_previa_e_pdf.py)
TABELAS = ("clientes", "cliente_telefones", "locacoes", "locacao_itens", "relatorios_devolucao", "relatorio_movimentacoes", "locacao_renovacoes", "equipamentos",
           "equipamento_unidades", "fornecedores", "contas_receber", "contas_pagar", "movimentacoes", "revisao_pendente", "manutencao_os", "manutencao_custos", "manutencao_planos",
           "horimetro_leituras")


def _rotas_com_id(metodo):
    return sorted({r.path for r in rotas_planas(app) if hasattr(r, "methods") and metodo in r.methods and r.path not in SEM_TELA_DE_REGISTRO and re.search(r"\{\w+\}", r.path)})


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        apontar_backups_para(self, Path(self._pasta.name))
        self.ids = montar_dados(self)

    def _estado(self):
        return {t: self._um(f"SELECT COUNT(*) FROM {t}") for t in TABELAS}

    def _chamar(self, metodo, caminho, corpo=""):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=60)
        try:
            cab = {"Cookie": f"locacao_sessao={self.token}"}
            if metodo == "POST":
                cab["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo if metodo == "POST" else None, headers=cab)
            r = conn.getresponse()
            r.read()
            return r.status, r.getheader("Location") or ""
        finally:
            conn.close()

    def _preencher(self, rota, valor=INEXISTENTE):
        return re.sub(r"\{nome\}", "nao_existe.db", re.sub(r"\{(?!nome)\w+\}", valor, rota))


class TestIdQueNaoExiste(_Base):
    def test_toda_rota_get_com_id_inexistente(self):
        rotas = _rotas_com_id("GET")
        self.assertGreaterEqual(len(rotas), 15)
        for rota in rotas:
            with self.subTest(rota=rota):
                status, local = self._chamar("GET", self._preencher(rota))
                self.assertIn(status, (200, 303), f"{rota} -> {status} {local}")

    def test_toda_rota_post_com_id_inexistente_nao_grava_nem_apaga(self):
        rotas = _rotas_com_id("POST")
        self.assertGreaterEqual(len(rotas), 40)
        antes = self._estado()
        for rota in rotas:
            with self.subTest(rota=rota):
                status, local = self._chamar("POST", self._preencher(rota))
                self.assertEqual(status, 303, f"{rota} -> {status}")
                self.assertNotEqual(local, "", rota)
        self.assertEqual(self._estado(), antes)

    def test_a_maioria_das_recusas_traz_a_mensagem_em_vermelho(self):
        rotas = _rotas_com_id("GET")
        com_mensagem = 0
        for rota in rotas:
            _, local = self._chamar("GET", self._preencher(rota))
            com_mensagem += "tipo=danger" in local
        self.assertGreaterEqual(com_mensagem, len(rotas) - 6)

    def test_ids_de_outros_registros_no_lugar_errado(self):
        i = self.ids
        outro_contrato = self._sql("INSERT INTO locacoes (cliente_id, numero_original, origem, data_evento) VALUES (?, 'OUTRO', 'migrado', '2020-01-01') RETURNING id", i["cli"])[0][0]
        casos = [
            ("GET", f"/locacoes/{outro_contrato}/relatorio/{i['rel']}"),                       # o relatório de um contrato no endereço de outro
            ("GET", f"/locacoes/{outro_contrato}/relatorio/{i['rel']}/editar"),
            ("POST", f"/locacoes/{outro_contrato}/relatorio/{i['rel']}/excluir"),
            ("POST", f"/locacoes/{outro_contrato}/renovacoes/{i['ren']}/desfazer"),
            ("GET", f"/equipamentos/{i['equip_c']}/unidades/{i['unid']}"),                       # a unidade de um equipamento no endereço de outro
            ("POST", f"/equipamentos/{i['equip_c']}/unidades/{i['unid']}/excluir"),
            ("POST", f"/equipamentos/{i['equip_c']}/unidades/{i['unid']}/inativar"),
            ("POST", f"/manutencao/os/{i['os']}/custos/99999999/excluir"),
            ("POST", f"/clientes/{i['cli']}/telefone/99999999/excluir"),
            ("POST", f"/clientes/99999999/telefone/{i['tel']}/excluir"),
        ]
        antes = self._estado()
        for metodo, caminho in casos:
            with self.subTest(caminho=caminho):
                status, local = self._chamar(metodo, caminho)
                self.assertEqual(status, 303, caminho)
        self.assertEqual(self._estado(), antes)


class TestComOsIdsReaisNenhumaRotaDa500(_Base):
    """As mesmas rotas, agora com os ids que existem e o corpo vazio: o que falta no formulário vira a mensagem de campo inválido, nunca erro."""

    def test_toda_rota_post_com_corpo_vazio(self):
        valores = {"cliente_id": self.ids["cli"], "cli": self.ids["cli"], "locacao_id": self.ids["loc"], "relatorio_id": self.ids["rel"], "equip_id": self.ids["equip"],
                   "unidade_id": self.ids["unid"], "fid": self.ids["forn"], "cid": self.ids["cr_avulsa"], "lancamento_id": self.ids["mov"], "os_id": self.ids["os"],
                   "plano_id": self.ids["plano"], "pid": self.ids["pend"], "telefone_id": self.ids["tel"], "renovacao_id": self.ids["ren"], "custo_id": self.ids["custo"]}
        # as ações que apagam de verdade ficam de fora aqui (já têm teste próprio): o objetivo é só o corpo vazio
        apagam = ("excluir", "inativar", "cancelar", "desfazer", "backup", "importar", "exportar", "resolver", "copiar", "status")
        for rota in sorted({r.path for r in rotas_planas(app) if hasattr(r, "methods") and "POST" in r.methods and r.path not in SEM_TELA_DE_REGISTRO}):
            if any(p in rota for p in apagam):
                continue
            caminho = re.sub(r"\{(\w+)\}", lambda m: str(valores.get(m.group(1), 1)), rota)
            with self.subTest(rota=rota):
                status, _ = self._chamar("POST", caminho)
                self.assertEqual(status, 303, f"{rota} -> {status}")


if __name__ == "__main__":
    unittest.main()
