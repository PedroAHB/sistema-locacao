"""Testes: pagamento ou devolução enviado de novo com a tela velha, depois de um envio que ficou sem resposta (app/edicao_simultanea.py, Financeiro e ficha do
contrato). Achado DUR-09 do teste de durabilidade de 16/10/2026.

O caso: o computador dorme (ou a rede cai) no meio do envio, o navegador mostra erro, a pessoa abre a tela de novo e manda outra vez. O primeiro envio acabou sendo
gravado; o segundo, com a página nova, tem outro código de envio e pagava de novo (R$ 20,00 em vez de R$ 10,00). Agora cada tela de pagamento leva um código da
situação da conta; se ela mudou desde que a tela foi aberta, o segundo envio é recusado (aviso amarelo, nada gravado). Quem abre a tela DEPOIS do primeiro envio vê o
pagamento na lista e o saldo certo, e paga normalmente o resto. As telas mostram os pagamentos já registrados para conferir antes de lançar de novo.

Rodar com:
    python -m unittest tests.test_pagamento_repetido_apos_resposta_perdida
"""
import re
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.edicao_simultanea as edicao
from app.database import get_connection
from app.utils import lancamentos_do_contrato
from tests import test_pagamento_a_mais_e_devolucao_ao_cliente as base_pagamento
from tests.ajuda_servidor import BaseComServidor

ENVIO = "envio-de-teste-%s-" + "x" * 16


def _versao(corpo):
    achado = re.search(r'name="versao" value="([0-9a-f]*)"', corpo)
    assert achado, "a tela não trouxe o código da situação (campo versao)"
    return achado.group(1)


class _ContaAvulsa(BaseComServidor):
    def setUp(self):
        for tabela in ("movimentacoes", "contas_receber", "contas_pagar", "locacoes"):
            self._sql(f"DELETE FROM {tabela}")
        self.cli = self._cliente()

    def _conta_a_receber(self, valor=300):
        return self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Conta de teste', ?, '2026-10-30', 'aberto') RETURNING id",
                         self.cli, valor)[0][0]

    def _conta_a_pagar(self, valor=300):
        return self._sql("INSERT INTO contas_pagar (descricao, valor, vencimento, status, categoria) VALUES ('Conta de teste', ?, '2026-10-30', 'aberto', 'Despesa') RETURNING id",
                         valor)[0][0]

    def _abrir(self, tipo, conta):
        r = self._pedido("GET", f"/financeiro/{tipo}/{conta}/pagamento")
        self.assertEqual(r.status, 200, r.msg)
        return r

    def _pagar(self, tipo, conta, valor, versao=None, envio=None):
        dados = {"valor": str(valor), "forma_pagamento": "PIX", "responsavel": "Renato", "data_hora": "", "envio_id": ENVIO % (envio or self._n())}
        if versao is not None:
            dados["versao"] = versao
        return self._pedido("POST", f"/financeiro/{tipo}/{conta}/pagamento", dados)

    def _movimentacoes(self, tipo, conta):
        coluna = "conta_receber_id" if tipo == "receber" else "conta_pagar_id"
        return self._um(f"SELECT COUNT(*) FROM movimentacoes WHERE {coluna}=?", conta)


class TestContaAReceber(_ContaAvulsa):
    def test_a_tela_de_pagamento_leva_o_codigo_da_situacao(self):
        conta = self._conta_a_receber()
        self.assertRegex(self._abrir("receber", conta).corpo, r'name="versao" value="[0-9a-f]{16}"')

    def test_tela_velha_depois_de_um_envio_que_ficou_sem_resposta_nao_paga_de_novo(self):
        conta = self._conta_a_receber(300)
        versao_velha = _versao(self._abrir("receber", conta).corpo)            # a tela que a pessoa abriu
        self.assertEqual(self._pagar("receber", conta, 100, versao_velha).tipo, "success")        # o 1º envio: gravado, mas o navegador não recebeu a resposta
        r = self._pagar("receber", conta, 100, versao_velha)                    # a pessoa manda de novo, com outro código de envio
        self.assertEqual((r.status, r.tipo, r.caminho), (303, "warning", f"/financeiro/receber/{conta}/pagamento"))
        self.assertIn("A situação desta conta mudou depois que a tela de pagamento foi aberta", r.msg)
        self.assertIn("Nada foi gravado agora", r.msg)
        self.assertEqual(self._movimentacoes("receber", conta), 1)
        self.assertEqual(self._um("SELECT valor_pago FROM contas_receber WHERE id=?", conta), 100.0)

    def test_quem_abre_a_tela_depois_do_primeiro_envio_ve_o_pagamento_e_paga_o_resto(self):
        conta = self._conta_a_receber(300)
        self._pagar("receber", conta, 100, _versao(self._abrir("receber", conta).corpo))
        tela = self._abrir("receber", conta)
        self.assertIn("Pagamentos já registrados nesta conta", tela.corpo)
        self.assertIn("R$ 100,00", tela.corpo)
        self.assertEqual(self._pagar("receber", conta, 200, _versao(tela.corpo)).tipo, "success")          # a parcela seguinte é um pagamento de verdade
        self.assertEqual(self._movimentacoes("receber", conta), 2)
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), "pago")

    def test_tela_velha_com_a_conta_ja_quitada_diz_que_o_pagamento_anterior_foi_registrado(self):
        conta = self._conta_a_receber(300)
        versao_velha = _versao(self._abrir("receber", conta).corpo)
        self.assertEqual(self._pagar("receber", conta, 300, versao_velha).tipo, "success")
        r = self._pagar("receber", conta, 300, versao_velha)
        self.assertEqual((r.status, r.tipo, r.caminho), (303, "warning", "/financeiro"))
        self.assertIn("Esta conta já foi paga: o pagamento anterior foi registrado", r.msg)
        self.assertEqual(self._movimentacoes("receber", conta), 1)

    def test_o_mesmo_formulario_enviado_duas_vezes_continua_protegido_pelo_codigo_de_envio(self):
        conta = self._conta_a_receber(300)
        versao = _versao(self._abrir("receber", conta).corpo)
        primeiro = self._pagar("receber", conta, 50, versao, envio="igual")
        segundo = self._pagar("receber", conta, 50, versao, envio="igual")
        self.assertEqual(primeiro.tipo, "success", primeiro.msg)
        self.assertEqual(segundo.status, 303)
        self.assertEqual(self._movimentacoes("receber", conta), 1)

    def test_formulario_sem_o_codigo_da_situacao_continua_valendo(self):
        conta = self._conta_a_receber(300)
        self.assertEqual(self._pagar("receber", conta, 100).tipo, "success")
        self.assertEqual(self._pagar("receber", conta, 100).tipo, "success")                  # tela de antes desta função, ou programa de teste
        self.assertEqual(self._movimentacoes("receber", conta), 2)

    def test_a_lista_mostra_forma_e_quem_pagou_e_so_os_pagamentos_desta_conta(self):
        conta, outra = self._conta_a_receber(300), self._conta_a_receber(500)
        self._pagar("receber", conta, 100)
        self._pagar("receber", outra, 77)
        tela = self._abrir("receber", conta).corpo
        self.assertIn("R$ 100,00", tela)
        self.assertNotIn("R$ 77,00", tela)
        self.assertIn("PIX", tela)
        self.assertIn("Renato", tela)
        self.assertIn("confira aqui se ele já aparece antes de lançar de novo", tela)

    def test_conta_sem_pagamento_nao_mostra_a_lista(self):
        self.assertNotIn("Pagamentos já registrados", self._abrir("receber", self._conta_a_receber()).corpo)

    def test_pagamento_de_valor_a_mais_no_envio_recusado_nao_muda_nada(self):
        conta = self._conta_a_receber(300)
        versao_velha = _versao(self._abrir("receber", conta).corpo)
        self._pagar("receber", conta, 100, versao_velha)
        antes = self._sql("SELECT valor_pago, status, pagamento FROM contas_receber WHERE id=?", conta)
        self._pagar("receber", conta, 10, versao_velha)
        self.assertEqual(self._sql("SELECT valor_pago, status, pagamento FROM contas_receber WHERE id=?", conta), antes)


class TestContaAPagar(_ContaAvulsa):
    def test_tela_velha_nao_paga_de_novo(self):
        conta = self._conta_a_pagar(300)
        versao_velha = _versao(self._abrir("pagar", conta).corpo)
        self.assertEqual(self._pagar("pagar", conta, 100, versao_velha).tipo, "success")
        r = self._pagar("pagar", conta, 100, versao_velha)
        self.assertEqual((r.status, r.tipo, r.caminho), (303, "warning", f"/financeiro/pagar/{conta}/pagamento"))
        self.assertIn("A situação desta conta mudou", r.msg)
        self.assertEqual(self._movimentacoes("pagar", conta), 1)

    def test_conta_quitada_com_tela_velha(self):
        conta = self._conta_a_pagar(300)
        versao_velha = _versao(self._abrir("pagar", conta).corpo)
        self._pagar("pagar", conta, 300, versao_velha)
        r = self._pagar("pagar", conta, 300, versao_velha)
        self.assertEqual((r.tipo, r.caminho), ("warning", "/financeiro"))
        self.assertIn("Esta conta já foi paga", r.msg)
        self.assertEqual(self._movimentacoes("pagar", conta), 1)

    def test_tela_nova_mostra_a_lista_e_aceita_o_resto(self):
        conta = self._conta_a_pagar(300)
        self._pagar("pagar", conta, 120, _versao(self._abrir("pagar", conta).corpo))
        tela = self._abrir("pagar", conta)
        self.assertIn("Pagamentos já registrados nesta conta", tela.corpo)
        self.assertIn("R$ 120,00", tela.corpo)
        self.assertEqual(self._pagar("pagar", conta, 180, _versao(tela.corpo)).tipo, "success")

    def test_sem_o_codigo_continua_valendo(self):
        conta = self._conta_a_pagar(300)
        self._pagar("pagar", conta, 100)
        self.assertEqual(self._pagar("pagar", conta, 100).tipo, "success")


class TestVersaoDoPagamento(_ContaAvulsa):
    def _versao(self, tabela, conta):
        conn = get_connection()
        try:
            return edicao.versao_do_pagamento(conn, tabela, conta)
        finally:
            conn.close()

    def test_muda_quando_um_pagamento_entra_e_quando_ele_sai(self):
        conta = self._conta_a_receber(300)
        v0 = self._versao("contas_receber", conta)
        self.assertEqual(v0, self._versao("contas_receber", conta))                        # estável enquanto nada muda
        self._pagar("receber", conta, 100)
        v1 = self._versao("contas_receber", conta)
        self.assertNotEqual(v0, v1)
        self._sql("DELETE FROM movimentacoes WHERE conta_receber_id=?", conta)
        self.assertNotEqual(v1, self._versao("contas_receber", conta))

    def test_conta_que_nao_existe_tem_versao_vazia_e_nunca_barra(self):
        self.assertEqual(self._versao("contas_receber", 99999999), "")
        self.assertEqual(self._versao("contas_pagar", 99999999), "")
        self.assertFalse(edicao.mudou_desde_a_tela("abc", ""))

    def test_sem_o_campo_nunca_barra(self):
        self.assertFalse(edicao.mudou_desde_a_tela("", "abc"))
        self.assertFalse(edicao.mudou_desde_a_tela(None, "abc"))
        self.assertFalse(edicao.mudou_desde_a_tela("  ", "abc"))
        self.assertTrue(edicao.mudou_desde_a_tela("velha", "nova"))
        self.assertFalse(edicao.mudou_desde_a_tela(" nova ", "nova"))


class TestDevolucaoAoCliente(base_pagamento._Base):
    def _ficha(self, loc):
        return self._pedido("GET", f"/locacoes/{loc}").corpo

    def _devolver_com(self, loc, valor, versao, envio=None):
        dados = {"valor": str(valor), "forma_pagamento": "PIX", "responsavel": "Renato", "data_hora": "", "envio_id": ENVIO % (envio or self._n())}
        if versao is not None:
            dados["versao"] = versao
        return self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", dados)

    def test_tela_velha_nao_devolve_de_novo(self):
        loc = self._contrato_pago()                                            # R$ 80,00 pagos a mais
        versao_velha = _versao(self._ficha(loc))
        self.assertEqual(self._devolver_com(loc, 30, versao_velha).tipo, "success")
        r = self._devolver_com(loc, 30, versao_velha)                          # a pessoa manda de novo com a tela de antes
        self.assertEqual((r.status, r.tipo, r.caminho), (303, "warning", f"/locacoes/{loc}"))
        self.assertIn("O pagamento a mais deste contrato mudou depois que a tela foi aberta", r.msg)
        self.assertEqual(len(self._caixa(loc)), 1)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 50.0)

    def test_tela_nova_devolve_o_resto(self):
        loc = self._contrato_pago()
        self._devolver_com(loc, 30, _versao(self._ficha(loc)))
        self.assertEqual(self._devolver_com(loc, 50, _versao(self._ficha(loc))).tipo, "success")
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)

    def test_sem_o_codigo_continua_valendo(self):
        loc = self._contrato_pago()
        self.assertEqual(self._devolver_com(loc, 30, None).tipo, "success")
        self.assertEqual(self._devolver_com(loc, 30, None).tipo, "success")

    def test_a_versao_muda_quando_o_cliente_paga_mais_ou_quando_algo_e_devolvido(self):
        loc = self._contrato_pago()
        antes = _versao(self._ficha(loc))
        self._devolver(loc, 10)
        self.assertNotEqual(antes, _versao(self._ficha(loc)))


class TestTextosDasTelas(base_pagamento._Base):
    def test_o_aviso_de_pago_a_mais_diz_o_pago_liquido_depois_de_uma_devolucao(self):
        loc = self._contrato_pago()                                         # R$ 300,00 pagos, contrato em R$ 220,00
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("O contrato tem R$ 300,00 pagos e passou a valer R$ 220,00", ficha)
        self.assertNotIn("já sem o que foi devolvido", ficha)
        self._devolver(loc, 30)
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("O contrato tem R$ 270,00 pagos (já sem o que foi devolvido ao cliente) e passou a valer R$ 220,00", ficha)
        self.assertNotIn("O cliente já pagou", ficha)

    def test_a_tabela_dos_pagamentos_rola_dentro_do_cartao_no_celular(self):
        conta_loc = self._contrato_pago(devolve_em=None)
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", conta_loc)
        self._sql("UPDATE contas_receber SET status='parcial', valor_pago=100 WHERE id=?", conta)
        tela = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento").corpo
        bloco = tela[tela.index('id="pagamentos-ja-registrados"'):]
        self.assertIn('<div class="table-wrap">', bloco[:bloco.index("<table")][-60:])


class TestListaDeLancamentosDoContrato(base_pagamento._Base):
    def _ficha(self, loc):
        return self._pedido("GET", f"/locacoes/{loc}").corpo

    def test_contrato_sem_pagamento_nao_mostra_a_lista(self):
        loc = self._contrato_pago(pago=0, devolve_em=None)
        self.assertNotIn("lancamentos-do-contrato", self._ficha(loc))

    def test_pagamento_e_devolucao_aparecem_do_mais_recente_para_o_mais_antigo(self):
        loc = self._contrato_pago()
        self._devolver(loc, 40)
        ficha = self._ficha(loc)
        self.assertIn("Pagamentos e devoluções registrados neste contrato (2)", ficha)
        self.assertIn("Recebido — Financeiro", ficha)
        self.assertIn("Devolução ao cliente", ficha)
        self.assertIn("− R$ 40,00", ficha)
        self.assertIn("R$ 300,00", ficha)
        self.assertIn("confira aqui se ele já aparece antes de lançar de novo", ficha)
        conn = get_connection()
        try:
            lista = lancamentos_do_contrato(conn, loc)
        finally:
            conn.close()
        self.assertEqual([(l["tipo"], l["valor"]) for l in lista], [("saida", 40.0), ("entrada", 300.0)])

    def test_o_pagamento_digitado_no_relatorio_tambem_aparece(self):
        numero = f"L-{self._n()}"
        r, loc = self._gerar(self.cli, [(self.eq, 20, "quinzena")], numero=numero)
        item = self._itens(loc)[0]
        self._relatorio(loc, "remessa", f"{numero}-R1", "2026-09-02T08:00", [(item, 5, "diaria")], valor_pago="40", data_hora_prevista_termino="2026-09-12T08:00")
        conn = get_connection()
        try:
            lista = lancamentos_do_contrato(conn, loc)
        finally:
            conn.close()
        self.assertEqual([(l["tipo"], l["valor"], l["origem"].startswith("No relatório")) for l in lista], [("entrada", 40.0, True)])
        self.assertIn("No relatório", self._ficha(loc))

    def test_so_os_quinze_mais_recentes(self):
        loc = self._contrato_pago()
        conn = get_connection()
        try:
            for i in range(20):
                conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, locacao_id) VALUES ('saida', 1, ?, 'Devolução ao cliente', ?)", (f"2026-09-{i + 1:02d}", loc))
            conn.commit()
            self.assertEqual(len(lancamentos_do_contrato(conn, loc)), 15)
            self.assertEqual(len(lancamentos_do_contrato(conn, loc, limite=3)), 3)
        finally:
            conn.close()
        self.assertIn("os 15 mais recentes", self._ficha(loc))


def _ao_mesmo_tempo(teste, quantos, enviar):
    """Dispara `quantos` envios no mesmo instante (todos esperam numa barreira) e devolve as respostas."""
    barreira = threading.Barrier(quantos)
    respostas = []

    def trabalho():
        barreira.wait()
        respostas.append(enviar())
    fios = [threading.Thread(target=trabalho) for _ in range(quantos)]
    for f in fios:
        f.start()
    for f in fios:
        f.join(60)
    teste.assertEqual(len(respostas), quantos)
    return respostas


class TestEnvioSimultaneo(_ContaAvulsa):
    """Duas pessoas (ou duas abas) mandam o MESMO pagamento ao mesmo tempo, cada uma com a tela que abriu antes: só um vale. A conferência do código da situação roda
    dentro da gravação, que o banco faz uma de cada vez."""

    def _ao_mesmo_tempo(self, quantos, enviar):
        return _ao_mesmo_tempo(self, quantos, enviar)

    def test_o_mesmo_pagamento_de_quatro_telas_ao_mesmo_tempo_so_entra_uma_vez(self):
        for _ in range(8):
            conta = self._conta_a_receber(300)
            versao = _versao(self._abrir("receber", conta).corpo)
            respostas = self._ao_mesmo_tempo(4, lambda: self._pagar("receber", conta, 100, versao))
            sucessos = [r for r in respostas if r.tipo == "success"]
            self.assertEqual(len(sucessos), 1, [(r.tipo, r.msg) for r in respostas])
            self.assertTrue(all(r.tipo == "warning" for r in respostas if r not in sucessos), [(r.tipo, r.msg) for r in respostas])
            self.assertEqual(self._movimentacoes("receber", conta), 1)
            self.assertEqual(self._um("SELECT valor_pago FROM contas_receber WHERE id=?", conta), 100.0)

    def test_o_mesmo_pagamento_a_pagar_de_quatro_telas_ao_mesmo_tempo_so_sai_uma_vez(self):
        for _ in range(5):
            conta = self._conta_a_pagar(300)
            versao = _versao(self._abrir("pagar", conta).corpo)
            respostas = self._ao_mesmo_tempo(4, lambda: self._pagar("pagar", conta, 100, versao))
            self.assertEqual(len([r for r in respostas if r.tipo == "success"]), 1, [(r.tipo, r.msg) for r in respostas])
            self.assertEqual(self._movimentacoes("pagar", conta), 1)

    def test_pagamentos_diferentes_com_telas_novas_ao_mesmo_tempo_nao_passam_do_saldo(self):
        """Quatro pessoas abrem a tela na mesma situação e cada uma paga R$ 100,00 de uma conta de R$ 300,00 (cabem três): ninguém passa do saldo."""
        conta = self._conta_a_receber(300)
        versao = _versao(self._abrir("receber", conta).corpo)
        respostas = self._ao_mesmo_tempo(4, lambda: self._pagar("receber", conta, 100, versao))
        self.assertEqual(len([r for r in respostas if r.tipo == "success"]), 1)                    # a tela era a mesma: só o primeiro envio vale
        self.assertLessEqual(self._um("SELECT valor_pago FROM contas_receber WHERE id=?", conta), 300.0)


class TestDevolucaoSimultanea(base_pagamento._Base):
    def test_a_mesma_devolucao_de_quatro_telas_ao_mesmo_tempo_so_sai_uma_vez(self):
        for _ in range(4):
            self.setUp()
            loc = self._contrato_pago()
            versao = _versao(self._pedido("GET", f"/locacoes/{loc}").corpo)
            respostas = _ao_mesmo_tempo(self, 4, lambda: self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", {
                "valor": "30", "forma_pagamento": "PIX", "responsavel": "Renato", "data_hora": "", "versao": versao, "envio_id": ENVIO % self._n()}))
            self.assertEqual(len([r for r in respostas if r.tipo == "success"]), 1, [(r.tipo, r.msg) for r in respostas])
            self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE locacao_id=? AND tipo='saida'", loc), 1)


if __name__ == "__main__":
    unittest.main()
