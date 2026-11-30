"""Testes: o mesmo envio de formulário chegando duas vezes não grava duas vezes.

Achado da auditoria de 05/10/2026 (ACH-04): enviar o mesmo formulário duas vezes seguidas gravava duas vezes em 18 rotas (pagamento de conta a
receber e a pagar, renovação de contrato, conta nova, lançamento do Caixa, OS, custo, plano, leitura de horímetro, fornecedor, equipamento,
telefone). A trava do navegador desabilitava o botão, mas devolvia o segundo envio (Enter duplo) sem bloquear. Decisão do usuário: trava de
verdade no navegador E código único no servidor, e o segundo envio mostra o MESMO RESULTADO do primeiro.

- cada formulário que grava leva um campo oculto "envio_id" (base.html), novo a cada vez que a página é mostrada;
- o servidor guarda o código na mesma transação da gravação (tabela envios_processados): se a gravação dá certo, um segundo envio com o mesmo
  código não grava de novo e é redirecionado para o mesmo endereço do primeiro (mesma mensagem de sucesso); se a gravação é recusada ou dá erro, o
  código some junto e a pessoa pode tentar de novo;
- sem código (testes, scripts) tudo funciona como antes.

Rodar com:
    python -m unittest tests.test_envio_duplicado
"""
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_js import ler_tela

from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
PAGAMENTO = {"valor": "30", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": "2026-09-20T10:00"}


class TestNoSistema(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.codigo = lambda: "c" + self._n().replace("-", "").ljust(31, "0")[:31]     # 32 letras e números

    def _conta(self, valor=100):
        self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": self.cli, "descricao": f"d {self._n()}", "valor": str(valor), "vencimento": "2026-12-01",
                                                          "forma_pagamento": "", "locacao_id": ""})
        return self._um("SELECT id FROM contas_receber ORDER BY id DESC LIMIT 1")

    def _entradas(self, conta):
        return self._um("SELECT COUNT(*) FROM movimentacoes WHERE conta_receber_id=?", conta)

    # ---- o mesmo código duas vezes
    def test_segundo_envio_com_o_mesmo_codigo_nao_grava_e_mostra_o_resultado_do_primeiro(self):
        conta = self._conta(100)
        codigo = self.codigo()
        primeiro = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        segundo = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        self.assertEqual((primeiro.status, primeiro.tipo), (303, "success"), primeiro.msg)
        self.assertEqual((segundo.status, segundo.tipo), (303, "success"))
        self.assertEqual(segundo.local, primeiro.local)           # mesmo endereço, mesma mensagem
        self.assertEqual(segundo.msg, primeiro.msg)
        self.assertEqual(self._entradas(conta), 1)
        self.assertEqual(self._um("SELECT valor_pago FROM contas_receber WHERE id=?", conta), 30.0)

    def test_o_destino_do_primeiro_fica_guardado_com_o_codigo(self):
        conta = self._conta(100)
        codigo = self.codigo()
        primeiro = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        linha = self._sql("SELECT destino, criado_em FROM envios_processados WHERE token=?", codigo)[0]
        self.assertEqual(linha[0], primeiro.local)
        self.assertAlmostEqual(linha[1], time.time(), delta=30)

    def test_oito_envios_iguais_ao_mesmo_tempo_gravam_um_so_e_todos_veem_o_mesmo_resultado(self):
        conta = self._conta(1000)
        codigo = self.codigo()
        resp = [None] * 8
        largada = threading.Barrier(8)

        def alvo(i):
            largada.wait()
            resp[i] = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        ths = [threading.Thread(target=alvo, args=(i,)) for i in range(8)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        self.assertEqual(self._entradas(conta), 1)
        self.assertEqual({r.status for r in resp}, {303})
        self.assertEqual({r.tipo for r in resp}, {"success"}, [r.msg for r in resp])
        self.assertEqual(len({r.local for r in resp}), 1)

    def test_vale_para_renovar_contrato_e_para_cadastros(self):
        eq = self._equipamento(diaria=5.0)
        r, loc = self._gerar(self.cli, [(eq, 20, "diaria")])
        codigo = self.codigo()
        for _ in range(2):
            self._pedido("POST", f"/locacoes/{loc}/renovar", {"periodo": "semana", "vezes": "1", "envio_id": codigo})
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", loc), 1)
        codigo = self.codigo()
        for _ in range(2):
            self._pedido("POST", "/fornecedores/novo", {"razao_social": "Forn Duplo", "nome_fantasia": "", "cnpj_cpf": "", "telefone": "", "email": "", "endereco": "",
                                                        "categoria": "", "observacoes": "", "envio_id": codigo})
        self.assertEqual(self._um("SELECT COUNT(*) FROM fornecedores WHERE razao_social='Forn Duplo'"), 1)
        codigo = self.codigo()
        for _ in range(2):
            self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "12.5", "data": "2026-09-26", "categoria": "Teste", "descricao": "duplo", "envio_id": codigo})
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE descricao='duplo'"), 1)

    # ---- códigos diferentes, sem código e códigos inválidos
    def test_codigos_diferentes_sao_dois_envios(self):
        conta = self._conta(100)
        for _ in range(2):
            self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": self.codigo()})
        self.assertEqual(self._entradas(conta), 2)

    def test_sem_codigo_tudo_funciona_como_antes(self):
        conta = self._conta(100)
        for _ in range(2):
            self.assertEqual(self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", PAGAMENTO).tipo, "success")
        self.assertEqual(self._entradas(conta), 2)

    def test_codigo_com_formato_invalido_e_ignorado(self):
        conta = self._conta(1000)
        for ruim in ("abc", "x" * 100, "tem espaco no meio do codigo!", "<script>alert(1)</script>", "', 1); DROP TABLE movimentacoes;--", ""):
            for _ in range(2):
                self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": ruim})
        self.assertEqual(self._entradas(conta), 12)
        self.assertEqual(self._um("SELECT COUNT(*) FROM envios_processados WHERE token IN ('abc', '')"), 0)

    # ---- recusa e erro não gastam o código
    def test_envio_recusado_nao_gasta_o_codigo(self):
        conta = self._conta(100)
        codigo = self.codigo()
        recusado = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "valor": "999", "envio_id": codigo})
        self.assertEqual(recusado.tipo, "danger")
        self.assertEqual(self._um("SELECT COUNT(*) FROM envios_processados WHERE token=?", codigo), 0)
        certo = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        self.assertEqual(certo.tipo, "success", certo.msg)
        self.assertEqual(self._entradas(conta), 1)

    def test_envio_que_deu_erro_nao_gasta_o_codigo(self):
        eq = self._equipamento(diaria=5.0)
        r, loc = self._gerar(self.cli, [(eq, 20, "diaria")])
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", loc)
        codigo = self.codigo()
        with mock.patch("app.utils.contas_do_contrato.sincronizar_conta_receber_contrato", side_effect=RuntimeError("falha injetada")):
            erro = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        self.assertEqual(erro.status, 500)
        self.assertEqual(self._entradas(conta), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM envios_processados WHERE token=?", codigo), 0)
        certo = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        self.assertEqual(certo.tipo, "success", certo.msg)
        self.assertEqual(self._entradas(conta), 1)

    # ---- validade e fallback
    def test_codigo_de_mais_de_um_dia_e_apagado_e_pode_ser_usado_de_novo(self):
        conta = self._conta(1000)
        velho = self.codigo()
        self._sql("INSERT INTO envios_processados (token, destino, criado_em) VALUES (?, '/antigo', ?)", velho, int(time.time()) - 2 * 86400)
        self._sql("INSERT INTO envios_processados (token, destino, criado_em) VALUES (?, '/recente', ?)", "r" * 32, int(time.time()) - 3600)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": velho})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._entradas(conta), 1)
        self.assertEqual(self._um("SELECT COUNT(*) FROM envios_processados WHERE destino='/antigo'"), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM envios_processados WHERE destino='/recente'"), 1)

    def test_envio_repetido_espera_o_primeiro_terminar_de_guardar_o_destino(self):
        # o primeiro envio já gravou (o código está guardado) mas ainda não registrou para onde redirecionou: o repetido espera um pouco por ele
        conta = self._conta(1000)
        codigo = self.codigo()
        self._sql("INSERT INTO envios_processados (token, destino, criado_em) VALUES (?, NULL, ?)", codigo, int(time.time()))

        def registrar_depois():
            time.sleep(0.5)
            self._sql("UPDATE envios_processados SET destino=? WHERE token=?", "/financeiro?tab=receber&msg=Pagamento+registrado.&tipo=success", codigo)
        th = threading.Thread(target=registrar_depois)
        th.start()
        inicio = time.time()
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo})
        th.join()
        self.assertEqual((r.status, r.tipo, r.msg), (303, "success", "Pagamento registrado."))
        self.assertLess(time.time() - inicio, 2.5)
        self.assertEqual(self._entradas(conta), 0)

    def test_sem_destino_guardado_volta_para_a_tela_de_origem_com_aviso(self):
        conta = self._conta(1000)
        codigo = self.codigo()
        self._sql("INSERT INTO envios_processados (token, destino, criado_em) VALUES (?, NULL, ?)", codigo, int(time.time()))
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {**PAGAMENTO, "envio_id": codigo},
                         cabecalhos_extras={"Referer": f"http://127.0.0.1:{self.porta}/financeiro/receber/{conta}/pagamento?x=1"})
        self.assertEqual((r.status, r.tipo), (303, "warning"))
        self.assertEqual(r.caminho, f"/financeiro/receber/{conta}/pagamento")
        self.assertEqual(r.msg, "Este envio já foi registrado. Nada foi gravado de novo.")
        self.assertEqual(self._entradas(conta), 0)

    def test_pedidos_de_leitura_e_login_nao_sao_afetados(self):
        self.assertEqual(self._pedido("GET", "/financeiro?tab=receber").status, 200)
        self.assertEqual(self._pedido("GET", "/financeiro?tab=receber&envio_id=" + "a" * 32).status, 200)


class TestTelaDoNavegador(unittest.TestCase):
    """O que a página faz com o código e com o botão (conferido no texto da base.html; o comportamento real foi visto no navegador)."""

    @classmethod
    def setUpClass(cls):
        cls.base = ler_tela("base.html")

    def test_todo_formulario_que_grava_ganha_o_campo_envio_id(self):
        self.assertIn("function marcarEnvios(refazer)", self.base)
        self.assertIn("document.querySelectorAll('form[method=\"post\" i]')", self.base)
        self.assertIn("campo.name = 'envio_id'", self.base)
        self.assertIn("marcarEnvios(false);", self.base)

    def test_formulario_de_arquivo_e_o_login_ficam_de_fora(self):
        self.assertRegex(self.base, r"multipart/form-data.{0,120}/login")

    def test_voltar_pelo_historico_gera_um_codigo_novo(self):
        self.assertRegex(self.base, r"addEventListener\('pageshow', function\(e\)\{ if\(e\.persisted\) marcarEnvios\(true\); \}\)")

    def test_o_segundo_envio_com_o_botao_travado_e_barrado(self):
        self.assertRegex(self.base, r"btn\.disabled\)\{ ev\.preventDefault\(\); return; \}")

    def test_o_codigo_e_gerado_com_aleatoriedade_de_verdade(self):
        self.assertIn("crypto.randomUUID", self.base)
        self.assertIn("crypto.getRandomValues", self.base)

    def test_o_formato_do_codigo_bate_com_o_do_servidor(self):
        # o navegador gera 32 letras/números minúsculos; o servidor aceita de 16 a 64 de [A-Za-z0-9_-]
        from app.main import _CODIGO_DE_ENVIO
        self.assertTrue(_CODIGO_DE_ENVIO.match("0123456789abcdef0123456789abcdef"))
        self.assertTrue(re.match(_CODIGO_DE_ENVIO.pattern, "a" * 16))
        self.assertFalse(_CODIGO_DE_ENVIO.match("a" * 15))
        self.assertFalse(_CODIGO_DE_ENVIO.match("a" * 65))


if __name__ == "__main__":
    unittest.main()
