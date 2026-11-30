"""Testes: a renovação cobra só o que a DEVOLUÇÃO cobraria a mais até o novo término (app/utils/cobranca.py: valor_da_renovacao, previa_das_renovacoes; rota
/locacoes/{id}/renovar; prévia em app/static/js/contrato-renovacao.js). Achado DAT-02 do teste de datas de 19/10/2026.

Antes, a renovação por semana, quinzena ou diária cobrava a faixa cheia do período (semana R$ 270,00), mas ao devolver o sistema cobra pelo uso real, pela opção de menor valor:
numa roçadeira de mês R$ 430,00, 1 mês + 7 dias custam R$ 530,33 (7 dias a R$ 430 ÷ 30). O contrato mostrava R$ 700,00 e a devolução cobrava R$ 530,33: R$ 169,67 de diferença (e,
se o cliente já tinha pago, "pago a mais" a devolver). Regra: a renovação cobra o que a devolução cobraria a mais; devolver no novo término cobra exatamente
o contratado.

Rodar com:
    python -m unittest tests.test_renovacao_cobra_o_uso_real
"""
import json
import random
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.cobranca import _add_meses
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        # pacote por período: diária R$ 130, semana 270, quinzena 340, mês 430 (a Roçadeira do catálogo); e por peça e por dia (cavaletes)
        self.bet = self._equipamento(tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)
        self.and_ = self._equipamento(tipo="por_peca_dia", diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)

    def _contrato(self, equip, qtd, periodo, inicio, termino):
        r, loc = self._gerar(self.cli, [(equip, qtd, periodo)], numero=f"RC-{self._n()}", inicio=inicio, termino=termino)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc

    def _renovar(self, loc, periodo, vezes=1):
        r = self._pedido("POST", f"/locacoes/{loc}/renovar", {"periodo": periodo, "vezes": str(vezes)})
        self.assertEqual(r.tipo, "success", r.msg)
        return r

    def _valor_total(self, loc):
        return self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)

    def _ultima_renovacao(self, loc):
        return self._um("SELECT valor FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", loc)

    def _devolver_no_termino(self, loc, qtd):
        termino = self._um("SELECT data_devolucao_prevista FROM locacoes WHERE id=?", loc)
        r = self._relatorio(loc, "devolucao_total", f"RC-DEV-{self._n()}", termino.replace(" ", "T"), [(self._itens(loc)[0], qtd)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        return self._um("SELECT COALESCE(SUM(rm.valor_calculado),0) FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id=rm.relatorio_id WHERE r.locacao_id=?", loc)


class TestOCasoDoAchado(_Base):
    """Roçadeira: contrato de 1 mês de 28/09/2028 a 28/10/2028 (R$ 430,00)."""

    def _contrato_de_um_mes(self):
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        self.assertEqual(self._valor_total(loc), 430.0)
        return loc

    def test_renovar_uma_semana_cobra_sete_dias_a_preco_do_mes_e_nao_a_semana_cheia(self):
        loc = self._contrato_de_um_mes()
        r = self._renovar(loc, "semana")
        self.assertEqual(self._ultima_renovacao(loc), 100.33)                                    # antes: 270,00
        self.assertEqual(self._valor_total(loc), 530.33)                                        # antes: 700,00
        self.assertIn("Cobrança lançada: R$ 100,33 (o que a devolução cobraria a mais até o novo término)", r.msg)
        self.assertEqual(self._devolver_no_termino(loc, 1), 530.33)                             # a devolução em 04/11 cobra exatamente o contratado

    def test_quinzena_e_diaria(self):
        for periodo, cobra, total in (("quinzena", 215.0, 645.0), ("diaria", 14.33, 444.33), ("mes", 430.0, 860.0)):
            loc = self._contrato_de_um_mes()
            self._renovar(loc, periodo)
            self.assertEqual((self._ultima_renovacao(loc), self._valor_total(loc)), (cobra, total), periodo)
            self.assertEqual(self._devolver_no_termino(loc, 1), total, periodo)

    def test_devolver_antes_do_novo_termino_cobra_o_uso_real_e_o_contrato_ajusta(self):
        loc = self._contrato_de_um_mes()
        self._renovar(loc, "semana")
        r = self._relatorio(loc, "devolucao_total", f"RC-DEV-{self._n()}", "2028-10-30T09:00", [(self._itens(loc)[0], 1)])           # 2 dias depois do término original
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        realizado = self._um("SELECT COALESCE(SUM(rm.valor_calculado),0) FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id=rm.relatorio_id WHERE r.locacao_id=?", loc)
        self.assertEqual(realizado, 458.67)                                                                                           # 1 mês + 2 dias a R$ 14,33

    def test_renovar_dentro_da_faixa_que_ja_foi_cobrada_nao_cobra_mais_e_diz_isso(self):
        """Contrato de 20 dias que já paga o mês (R$ 430,00): renovar 1 diária continua dentro do mês: nenhuma cobrança a mais."""
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-18T09:00")
        r = self._renovar(loc, "diaria")
        self.assertEqual(self._ultima_renovacao(loc), 0.0)
        self.assertEqual(self._valor_total(loc), 430.0)
        self.assertIn("Nenhuma cobrança a mais: até o novo término a devolução cobra o mesmo valor", r.msg)

    def test_renovacoes_seguidas_somam_o_que_a_devolucao_cobraria_no_ultimo_termino(self):
        loc = self._contrato_de_um_mes()
        self._renovar(loc, "semana")                                                            # 04/11
        self._renovar(loc, "quinzena")                                                          # 19/11
        self._renovar(loc, "diaria")                                                            # 20/11
        total = self._valor_total(loc)
        self.assertEqual(self._devolver_no_termino(loc, 1), total)                              # 28/09 a 20/11: 1 mês + 23 dias a R$ 14,33 = R$ 759,67
        self.assertEqual(total, 759.67)

    def test_o_pagamento_pago_na_renovacao_nao_vira_pago_a_mais(self):
        """O motivo do achado: pagando o contrato renovado inteiro e devolvendo no novo término, não sobra nada a devolver ao cliente."""
        loc = self._contrato_de_um_mes()
        self._renovar(loc, "semana")
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "530.33", "forma_pagamento": "PIX", "responsavel": "Cliente", "data_hora": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        self._devolver_no_termino(loc, 1)
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertNotIn("Pago a mais", ficha)


class TestDevolverNoNovoTerminoCobraOContratado(_Base):
    """O invariante: com o contrato original que já vale o que a devolução cobraria no término (mês de 1 mês, semana de 7 dias...), qualquer renovação deixa o contratado igual ao
    cobrado ao devolver no novo término. Pacote e por peça, todos os períodos, 1 a 3 vezes, de dois em dois passos, em inícios nas bordas do calendário."""

    PERIODOS = {"diaria": 1, "semana": 7, "quinzena": 15}

    def _termino_original(self, inicio, periodo):
        return _add_meses(inicio, 1) if periodo == "mes" else inicio + timedelta(days=self.PERIODOS[periodo])

    def test_renovar_e_devolver_no_novo_termino_cobra_exatamente_o_contratado(self):
        rng = random.Random(20261019)
        inicios = [date(2028, 1, 31), date(2028, 2, 29), date(2027, 12, 31), date(2026, 7, 31), date(2028, 8, 30), date(2029, 1, 28), date(2026, 10, 15), date(2028, 3, 1), date(2028, 11, 30)]
        feitos = 0
        for _ in range(60):
            equip, qtd = rng.choice(((self.bet, 1), (self.bet, 3), (self.and_, 10), (self.and_, 25)))
            contrato = rng.choice(("diaria", "semana", "quinzena", "mes"))
            inicio = rng.choice(inicios) + timedelta(days=rng.choice((0, 0, 1, 7)))
            termino = self._termino_original(inicio, contrato)
            loc = self._contrato(equip, qtd, contrato, f"{inicio.isoformat()}T08:00", f"{termino.isoformat()}T09:00")
            passos = [(rng.choice(("diaria", "semana", "quinzena", "mes")), rng.choice((1, 1, 2, 3))) for _ in range(rng.choice((1, 2)))]
            for periodo, vezes in passos:
                self._renovar(loc, periodo, vezes)
            contratado = self._valor_total(loc)
            cobrado = self._devolver_no_termino(loc, qtd)
            self.assertAlmostEqual(cobrado, contratado, places=2, msg=(equip, qtd, contrato, inicio, passos))
            feitos += 1
        self.assertEqual(feitos, 60)


class TestPreviaDaTela(_Base):
    """A prévia da tela do contrato pede ao servidor o novo término e a cobrança de cada escolha (GET /locacoes/{id}/renovar/previa): a mesma conta da rota de renovar."""

    def _previa(self, loc, periodo, vezes=1):
        r = self._pedido("GET", f"/locacoes/{loc}/renovar/previa?periodo={periodo}&vezes={vezes}")
        self.assertEqual(r.status, 200, r.corpo)
        return json.loads(r.corpo)

    def test_a_previa_diz_o_novo_termino_e_a_cobranca_de_cada_periodo(self):
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        self.assertEqual([self._previa(loc, p)["valor"] for p in ("diaria", "semana", "quinzena", "mes")], [14.33, 100.33, 215.0, 430.0])
        self.assertEqual(self._previa(loc, "semana")["termino"], "2028-11-04 09:00")
        self.assertEqual(self._previa(loc, "mes")["termino"], "2028-11-28 09:00")

    def test_o_que_a_previa_mostra_e_o_que_a_rota_cobra(self):
        for periodo, vezes in (("semana", 1), ("quinzena", 2), ("diaria", 9), ("mes", 3), ("semana", 5)):
            loc = self._contrato(self.and_, 12, "quinzena", "2028-01-31T08:00", "2028-02-15T09:00")
            prometido = self._previa(loc, periodo, vezes)
            self._renovar(loc, periodo, vezes)
            self.assertEqual((self._um("SELECT data_devolucao_prevista FROM locacoes WHERE id=?", loc), self._ultima_renovacao(loc)), (prometido["termino"], prometido["valor"]), (periodo, vezes))

    def test_depois_de_renovar_a_previa_parte_do_novo_termino(self):
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        self._renovar(loc, "semana")
        previa = self._previa(loc, "diaria")
        self.assertEqual(previa["termino"], "2028-11-05 09:00")
        self.assertEqual(previa["valor"], 14.34)                                                # 1 mês + 8 dias = R$ 544,67 menos 1 mês + 7 dias = R$ 530,33: a soma das renovações fecha com o cobrado

    def _sem_previa(self, caminho):
        """O que a renovação recusaria: status 200 (como a prévia de relatorio/simular), sem término nem valor e com o motivo."""
        r = self._pedido("GET", caminho)
        self.assertEqual(r.status, 200, caminho)
        resposta = json.loads(r.corpo)
        self.assertEqual((resposta["termino"], resposta["valor"]), (None, None), caminho)
        self.assertTrue(resposta["erro"], caminho)
        return resposta["erro"]

    def test_recusa_o_que_a_renovacao_recusaria(self):
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        for consulta in ("periodo=seculo&vezes=1", "periodo=semana&vezes=0", "periodo=semana&vezes=61", "vezes=1"):
            self.assertIn("1 a 60", self._sem_previa(f"/locacoes/{loc}/renovar/previa?{consulta}"))
        self.assertIn("não encontrado", self._sem_previa("/locacoes/99999999/renovar/previa?periodo=semana&vezes=1"))
        migrado = self._sql("INSERT INTO locacoes (cliente_id, origem, valor_total, status_operacional) VALUES (?, 'migrado', 100, 'aberto') RETURNING id", self.cli)[0][0]
        self.assertIn("não encontrado", self._sem_previa(f"/locacoes/{migrado}/renovar/previa?periodo=semana&vezes=1"))
        self._devolver_no_termino(loc, 1)
        self.assertIn("não pode ser renovado", self._sem_previa(f"/locacoes/{loc}/renovar/previa?periodo=semana&vezes=1"))

    def test_a_ficha_nao_calcula_a_cobranca_de_nenhuma_renovacao(self):
        """A ficha só leva o endereço da prévia: a conta é feita a cada escolha, não 240 vezes a cada vez que a página abre (com 15 itens isso custava meio segundo)."""
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn(f'"previa": "/locacoes/{loc}/renovar/previa"', ficha)
        self.assertNotIn('"valores"', ficha)

    def test_contrato_encerrado_nao_tem_o_formulario_de_renovar(self):
        loc = self._contrato(self.bet, 1, "mes", "2028-09-28T08:00", "2028-10-28T09:00")
        self._devolver_no_termino(loc, 1)
        self.assertNotIn('id="form-renovar"', self._pedido("GET", f"/locacoes/{loc}").corpo)

    def test_a_ficha_com_muitos_itens_abre_rapido(self):
        import time
        itens = [(self.bet if i % 2 else self.and_, 3 + i, "quinzena") for i in range(15)]
        r, loc = self._gerar(self.cli, itens, numero=f"RC-{self._n()}", inicio="2028-09-28T08:00", termino="2028-10-28T09:00")
        self.assertEqual(r.tipo, "success", r.msg)
        self._pedido("GET", f"/locacoes/{loc}")
        t = time.perf_counter()
        self.assertEqual(self._pedido("GET", f"/locacoes/{loc}").status, 200)
        self.assertLess(time.perf_counter() - t, 0.35)                                          # medido: cerca de 10 ms; a tabela de 240 valores levava 470 ms

    def test_a_previa_com_muitos_itens_responde_rapido(self):
        import time
        itens = [(self.bet if i % 2 else self.and_, 3 + i, "quinzena") for i in range(15)]
        r, loc = self._gerar(self.cli, itens, numero=f"RC-{self._n()}", inicio="2028-09-28T08:00", termino="2028-10-28T09:00")
        self.assertEqual(r.tipo, "success", r.msg)
        t = time.perf_counter()
        self._previa(loc, "quinzena", 60)
        self.assertLess(time.perf_counter() - t, 0.5)


class TestAPreviaPedeAoServidor(unittest.TestCase):
    JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "contrato-renovacao.js"

    def test_a_tela_pergunta_ao_servidor_e_nao_tem_a_conta_do_novo_termino(self):
        texto = self.JS.read_text(encoding="utf-8")
        self.assertIn("fetch(DADOS.previa", texto)
        self.assertNotIn("novoTermino", texto)                                                  # a conta do termino mora só no servidor
        self.assertNotIn("DIAS[", texto)
        self.assertIn("(o que a devolução cobraria a mais)", texto)
        self.assertIn("resposta.erro", texto)                                                   # sem prévia (o servidor recusou): a tela mostra o motivo
        self.assertIn("nenhuma a mais (a devolução cobra o mesmo valor até o novo término)", texto)

    def test_resposta_de_um_pedido_antigo_nao_sobrescreve_a_do_mais_novo_e_a_falha_nao_trava_a_tela(self):
        texto = self.JS.read_text(encoding="utf-8")
        self.assertIn("function(resposta){ if(numero === numeroDoPedido) mostrar(resposta); }", texto)           # só o pedido mais novo escreve na tela
        self.assertIn("function(){ if(numero === numeroDoPedido) previa.textContent = 'Não foi possível calcular agora", texto)
        self.assertIn("Não foi possível calcular agora", texto)
        self.assertIn("setTimeout(atualizar, 150)", texto)


if __name__ == "__main__":
    unittest.main()
