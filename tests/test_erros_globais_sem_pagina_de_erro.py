"""Testes: entradas ruins viram mensagem, nunca página de erro (app/main.py: tratadores de erro; app/utils/: pagina_valida).

Achados da auditoria de 05/10/2026 — ACH-19 (466 recusas em JSON cru, 422, em 53 rotas), ACH-11 (um número de 20 dígitos derrubava 52 pedidos
com erro 500) e ACH-20 (pedidos simultâneos com o mesmo número davam 500). Decisões do usuário:

- campo vazio ou inválido fora do navegador: UMA frase simples, voltando para a tela de onde veio (Referer do mesmo servidor, nunca de outro
  site) ou, sem Referer, para a lista da área; as respostas .json continuam em JSON;
- número gigante num endereço: "Registro não encontrado." na lista da área; num formulário: mensagem e nada gravado; página enorme abre a última;
- conflito do banco (número repetido que escapou da conferência): mensagem em vez de página de erro.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_erros_globais_sem_pagina_de_erro
"""
import asyncio
import sqlite3
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main as main_mod
from app.utils import pagina_valida
from starlette.requests import Request
from tests.ajuda_servidor import BaseComServidor

FRASE = "Algum campo ficou em branco ou com valor inválido. Confira o formulário e tente de novo."
GIGANTE = "99999999999999999999"


class TestCampoInvalido(BaseComServidor):
    def _referer(self, caminho):
        return {"Referer": f"http://127.0.0.1:{self.porta}{caminho}"}

    def test_campo_obrigatorio_ausente_volta_para_a_tela_de_origem_com_a_frase(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {"descricao": "x"}, self._referer("/financeiro?tab=receber"))
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/financeiro", "danger"))
        self.assertEqual(r.msg, FRASE + " Nada foi gravado.")
        self.assertIn("tab=receber", r.local)                                  # a consulta da tela de origem é mantida

    def test_numero_que_nao_e_numero_tambem_(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {"descricao": "x", "valor": "abc"}, self._referer("/financeiro"))
        self.assertEqual((r.status, r.tipo, r.msg), (303, "danger", FRASE + " Nada foi gravado."))

    def test_sem_referer_volta_para_a_lista_da_area(self):
        r = self._pedido("POST", "/financeiro/pagar/novo", {"descricao": "x"})
        self.assertEqual((r.status, r.caminho), (303, "/financeiro"))
        r = self._pedido("POST", "/manutencao/os/nova", {})
        self.assertEqual((r.status, r.caminho), (303, "/manutencao"))

    def test_mensagem_antiga_da_tela_de_origem_nao_vai_junto(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {}, self._referer("/financeiro?tab=receber&msg=velha&tipo=success"))
        self.assertEqual(r.msg, FRASE + " Nada foi gravado.")
        self.assertNotIn("velha", r.local)

    def test_referer_de_outro_site_e_ignorado(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {}, {"Referer": "http://outro-site.example/financeiro/x"})
        self.assertEqual((r.status, r.caminho), (303, "/financeiro"))
        self.assertNotIn("outro-site", r.local)

    def test_referer_com_barra_dupla_nao_vira_endereco_de_fora(self):
        r = self._pedido("POST", "/financeiro/receber/novo", {}, self._referer("//evil.example/x"))
        self.assertTrue(r.local.startswith("/evil.example/x?"), r.local)       # nunca "//evil.example" (que o navegador leria como outro site)

    def test_endereco_com_valor_ruim_abre_a_mesma_tela_sem_a_consulta(self):
        r = self._pedido("GET", "/clientes?pagina=abc")
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/clientes", "danger"))
        self.assertEqual(r.msg, FRASE)                                         # num GET não diz "nada foi gravado"
        self.assertNotIn("pagina", r.local)

    def test_endereco_com_valor_ruim_nao_usa_o_referer(self):
        # quem chegou de outra tela por um link com ?pagina=abc cai na MESMA tela do endereço, não na tela de onde clicou
        r = self._pedido("GET", "/clientes?pagina=abc", cabecalhos_extras=self._referer("/financeiro"))
        self.assertEqual((r.status, r.caminho), (303, "/clientes"))

    def test_id_que_nao_e_numero_no_endereco(self):
        r = self._pedido("GET", "/clientes/abc")
        self.assertEqual((r.status, r.tipo), (303, "danger"))

    def test_resposta_json_continua_em_json(self):
        escopo = {"type": "http", "method": "GET", "path": "/algo.json", "headers": [], "query_string": b""}
        resposta = asyncio.run(main_mod.campo_invalido(Request(escopo), main_mod.RequestValidationError([])))
        self.assertEqual(resposta.status_code, 422)
        self.assertIn(b"detail", resposta.body)

    def test_pedido_normal_nao_e_afetado(self):
        r = self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "10", "data": "2026-09-30"})
        self.assertEqual((r.status, r.tipo), (303, "success"))


class TestNumeroGigante(BaseComServidor):
    def test_endereco_com_id_de_20_digitos_abre_a_lista_com_nao_encontrado(self):
        for caminho, lista in (("/clientes/" + GIGANTE, "/clientes"), ("/locacoes/" + GIGANTE, "/locacoes"),
                               ("/equipamentos/" + GIGANTE + "/editar", "/equipamentos"), ("/financeiro/receber/" + GIGANTE + "/pagamento", "/financeiro"),
                               ("/manutencao/os/" + GIGANTE, "/manutencao"), ("/fornecedores/" + GIGANTE + "/editar", "/fornecedores")):
            with self.subTest(caminho=caminho):
                r = self._pedido("GET", caminho)
                self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, lista, "danger", "Registro não encontrado."))

    def test_pagina_de_20_digitos_abre_sem_erro(self):
        for caminho in ("/clientes?pagina=" + GIGANTE, "/locacoes?pagina=" + GIGANTE, "/manutencao/os?pagina=" + GIGANTE):
            with self.subTest(caminho=caminho):
                self.assertEqual(self._pedido("GET", caminho).status, 200)

    def test_formulario_com_numero_gigante_volta_com_mensagem_e_nao_grava(self):
        r = self._pedido("POST", "/calculadora/gerar", {
            "cliente_id": GIGANTE, "numero_contrato": "G-1", "data_hora_inicio": "2026-09-01T08:00", "data_hora_termino_prevista": "2026-10-01T08:00",
            "equipamento_id": ["1"], "quantidade": ["1"], "periodo": ["diaria"]})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("Um dos números informados é grande demais", r.msg)
        self.assertIn("Nada foi gravado", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE numero_contrato='G-1'"), 0)

    def test_o_banco_nao_fica_travado_depois_do_erro(self):
        self._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": GIGANTE, "descricao": "x", "valor": "10", "vencimento": "2026-10-10"})
        r = self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "10", "data": "2026-09-30", "descricao": "depois"})
        self.assertEqual((r.status, r.tipo), (303, "success"))


class TestPaginaValida(unittest.TestCase):
    def test_dentro_do_que_existe(self):
        self.assertEqual(pagina_valida(1, 100, 40), 1)
        self.assertEqual(pagina_valida(3, 100, 40), 3)

    def test_acima_da_ultima_vira_a_ultima(self):
        self.assertEqual(pagina_valida(4, 100, 40), 3)
        self.assertEqual(pagina_valida(10 ** 30, 100, 40), 3)

    def test_zero_e_negativo_viram_a_primeira(self):
        self.assertEqual(pagina_valida(0, 100, 40), 1)
        self.assertEqual(pagina_valida(-5, 100, 40), 1)

    def test_lista_vazia_tem_uma_pagina(self):
        self.assertEqual(pagina_valida(7, 0, 40), 1)

    def test_limite_exato(self):
        self.assertEqual(pagina_valida(3, 120, 40), 3)
        self.assertEqual(pagina_valida(4, 120, 40), 3)
        self.assertEqual(pagina_valida(4, 121, 40), 4)


class TestConflitoDoBanco(BaseComServidor):
    def test_conflito_do_banco_vira_mensagem_e_nada_fica_gravado(self):
        from app.routers import financeiro as financeiro_router

        def conflito(conn, *args, **kwargs):
            conn.execute("INSERT INTO movimentacoes (tipo, valor, data, descricao) VALUES ('entrada', 1, '2026-09-30', 'meio')")
            raise sqlite3.IntegrityError("UNIQUE constraint failed: teste")

        with mock.patch.object(financeiro_router, "lancar_conta_do_contrato", conflito), self.assertLogs("locacao", level="WARNING") as registro:
            r = self._pedido("POST", "/financeiro/receber/novo", {"descricao": "x", "valor": "10", "vencimento": "2026-10-10", "locacao_id": "1"})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("Não foi possível gravar: já existe um registro com esses dados", r.msg)
        self.assertIn("Nada foi gravado", r.msg)
        self.assertIn("Conflito do banco", "\n".join(registro.output))
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE descricao='meio'"), 0)      # a gravação pela metade foi desfeita
        r = self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "10", "data": "2026-09-30", "descricao": "depois"})
        self.assertEqual(r.tipo, "success")                                                              # e o banco não ficou travado


class TestPedidosSimultaneos(BaseComServidor):
    """O que a Fase 1 (uma gravação por vez) já resolvia: com o mesmo número em pedidos no mesmo instante, um grava e os outros recebem a mensagem
    de número já usado — nunca a página de erro."""

    def _simultaneos(self, n, fazer):
        barreira = threading.Barrier(n)
        respostas = []

        def trabalho():
            barreira.wait()
            respostas.append(fazer())

        fios = [threading.Thread(target=trabalho) for _ in range(n)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        return respostas

    def test_mesmo_patrimonio_ao_mesmo_tempo(self):
        equip = self._equipamento()
        respostas = self._simultaneos(5, lambda: self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": "SIM-1", "observacoes": ""}))
        self.assertEqual(sorted(r.status for r in respostas), [303] * 5)
        self.assertEqual(sum(1 for r in respostas if r.tipo == "success"), 1)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE patrimonio='SIM-1'"), 1)
        self.assertTrue(all("Já existe" in r.msg for r in respostas if r.tipo == "danger"))

    def test_mesmo_numero_de_contrato_ao_mesmo_tempo(self):
        cli, equip = self._cliente(), self._equipamento()
        respostas = self._simultaneos(5, lambda: self._gerar(cli, [(equip, 1, "diaria")], numero="SIM-C1")[0])
        self.assertEqual(sorted(r.status for r in respostas), [303] * 5)
        self.assertEqual(sum(1 for r in respostas if r.tipo == "success"), 1)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE numero_contrato='SIM-C1'"), 1)


if __name__ == "__main__":
    unittest.main()
