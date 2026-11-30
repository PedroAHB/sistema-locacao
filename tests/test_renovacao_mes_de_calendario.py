"""Testes: renovar "1 mês" é um mês de CALENDÁRIO (app/utils/cobranca.py: novo_termino_da_renovacao, dia_de_ancora_da_renovacao; rota /locacoes/{id}/renovar; prévia em
app/static/js/contrato-renovacao.js). Achado DAT-01 do teste de datas de 19/10/2026.

Antes, a renovação de mês somava 30 dias fixos enquanto a cobrança na devolução conta mês de calendário: de 31/12/2028 a 02/03/2029 (31/01 + 30 dias) o cliente que devolvia no
término dado pelo próprio sistema pagava R$ 826,67 por um contrato de R$ 800,00. Decisões do dono (19/10): o mês da renovação é de calendário (15/02 -> 15/03; 31/01 -> 28/02,
o último dia do mês curto); e o dia VOLTA ao do término original quando o mês tem esse dia (31/01 -> 28/02 -> 31/03), para o dia não escorregar. Diária, semana e quinzena seguem
somando 1, 7 e 15 dias.

Rodar com:
    python -m unittest tests.test_renovacao_mes_de_calendario
"""
import json
import json
import random
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import dia_de_ancora_da_renovacao, novo_termino_da_renovacao
from tests.ajuda_servidor import BaseComServidor

class TestNovoTermino(unittest.TestCase):
    def test_mes_de_calendario_e_nao_trinta_dias(self):
        casos = [
            ("2026-02-15 09:00", "2026-03-15 09:00"), ("2026-01-15 09:00", "2026-02-15 09:00"), ("2026-07-31 09:00", "2026-08-31 09:00"), ("2026-12-15 09:00", "2027-01-15 09:00"),
            ("2026-01-31 09:00", "2026-02-28 09:00"), ("2028-01-31 09:00", "2028-02-29 09:00"), ("2026-03-31 09:00", "2026-04-30 09:00"), ("2026-01-30 09:00", "2026-02-28 09:00"),
            ("2026-12-31 09:00", "2027-01-31 09:00"), ("2028-02-29 09:00", "2028-03-29 09:00"),
        ]
        for termino, esperado in casos:
            self.assertEqual(novo_termino_da_renovacao(termino, "mes", 1), esperado, termino)

    def test_o_caso_do_achado_nao_passa_mais_por_dois_de_marco(self):
        self.assertEqual(novo_termino_da_renovacao("2029-01-31 09:00", "mes", 1), "2029-02-28 09:00")          # antes: 02/03/2029 (31/01 + 30 dias)
        self.assertEqual(novo_termino_da_renovacao("2027-02-28 09:00", "mes", 1), "2027-03-28 09:00")          # antes: 30/03/2027

    def test_varios_meses_de_uma_vez(self):
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 09:00", "mes", 3), "2026-04-30 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 09:00", "mes", 12), "2027-01-31 09:00")
        self.assertEqual(novo_termino_da_renovacao("2028-02-29 09:00", "mes", 12), "2029-02-28 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-10-15 09:00", "mes", 60), "2031-10-15 09:00")

    def test_a_ancora_traz_o_dia_de_volta_quando_o_mes_tem_o_dia(self):
        self.assertEqual(novo_termino_da_renovacao("2026-02-28 09:00", "mes", 1, 31), "2026-03-31 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-03-31 09:00", "mes", 1, 31), "2026-04-30 09:00")        # abril só tem 30
        self.assertEqual(novo_termino_da_renovacao("2026-04-30 09:00", "mes", 1, 31), "2026-05-31 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-01-30 09:00", "mes", 1, 30), "2026-02-28 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-02-28 09:00", "mes", 1, 30), "2026-03-30 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-02-28 09:00", "mes", 1, None), "2026-03-28 09:00")      # sem âncora: o dia do próprio término

    def test_a_hora_do_termino_fica(self):
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 17:45", "mes", 1), "2026-02-28 17:45")
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 00:00", "semana", 1), "2026-02-07 00:00")

    def test_diaria_semana_e_quinzena_somam_dias_como_sempre(self):
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 09:00", "diaria", 1), "2026-02-01 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-12-30 09:00", "diaria", 3), "2027-01-02 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-02-25 09:00", "semana", 1), "2026-03-04 09:00")
        self.assertEqual(novo_termino_da_renovacao("2028-02-25 09:00", "semana", 1), "2028-03-03 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-01-20 09:00", "quinzena", 2), "2026-02-19 09:00")
        self.assertEqual(novo_termino_da_renovacao("2026-01-31 09:00", "semana", 1, 31), "2026-02-07 09:00")       # a âncora só vale para o mês

    def test_com_o_inicio_alinhado_devolver_no_novo_termino_cobra_exatamente_os_meses(self):
        """Contrato de 1 mês a partir do dia S (dia de 1 a 28) e renovação de 1 mês: de S ao novo término são exatamente 2 meses de calendário, em qualquer mês do ano."""
        from app.utils.cobranca import _add_meses, _meses_e_sobra
        rng = random.Random(7)
        for _ in range(600):
            inicio = date(rng.randrange(2026, 2030), rng.randrange(1, 13), rng.randrange(1, 29))
            termino = _add_meses(inicio, 1)
            novo = novo_termino_da_renovacao(f"{termino.isoformat()} 09:00", "mes", 1)[:10]
            self.assertEqual(_meses_e_sobra(inicio.isoformat() + " 08:00", novo + " 09:00"), (2, 0), (inicio, termino, novo))

    def test_o_dia_ancorado_no_termino_com_inicio_no_dia_31_cobra_dois_meses_exatos(self):
        """O caso do achado: início 31/12/2028, término 31/01/2029, renovou 1 mês: novo término 28/02/2029 = exatamente 2 meses de calendário desde 31/12/2028."""
        from app.utils.cobranca import _meses_e_sobra
        novo = novo_termino_da_renovacao("2029-01-31 09:00", "mes", 1)[:10]
        self.assertEqual(novo, "2029-02-28")
        self.assertEqual(_meses_e_sobra("2028-12-31 08:00", "2029-02-28 09:00"), (2, 0))


class TestAncora(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE locacao_renovacoes (id INTEGER PRIMARY KEY AUTOINCREMENT, locacao_id INTEGER, periodo TEXT, data_anterior TEXT, data_nova TEXT)")
        self.addCleanup(self.conn.close)

    def _renovou(self, periodo, antes, depois, loc=1):
        self.conn.execute("INSERT INTO locacao_renovacoes (locacao_id, periodo, data_anterior, data_nova) VALUES (?, ?, ?, ?)", (loc, periodo, antes, depois))

    def test_sem_renovacao_nao_ha_ancora(self):
        self.assertIsNone(dia_de_ancora_da_renovacao(self.conn, 1, "2026-01-31 09:00"))

    def test_uma_renovacao_de_mes_ancora_no_dia_do_termino_original(self):
        self._renovou("mes", "2026-01-31 09:00", "2026-02-28 09:00")
        self.assertEqual(dia_de_ancora_da_renovacao(self.conn, 1, "2026-02-28 09:00"), 31)

    def test_renovacoes_de_mes_seguidas_ancoram_no_primeiro_termino(self):
        self._renovou("mes", "2026-01-31 09:00", "2026-02-28 09:00")
        self._renovou("mes", "2026-02-28 09:00", "2026-03-31 09:00")
        self._renovou("mes", "2026-03-31 09:00", "2026-04-30 09:00")
        self.assertEqual(dia_de_ancora_da_renovacao(self.conn, 1, "2026-04-30 09:00"), 31)

    def test_renovacao_de_outro_periodo_no_meio_quebra_a_ancora(self):
        self._renovou("mes", "2026-01-31 09:00", "2026-02-28 09:00")
        self._renovou("semana", "2026-02-28 09:00", "2026-03-07 09:00")
        self.assertIsNone(dia_de_ancora_da_renovacao(self.conn, 1, "2026-03-07 09:00"))                  # nada de mês encadeado até o término de agora
        self._renovou("mes", "2026-03-07 09:00", "2026-04-07 09:00")
        self.assertEqual(dia_de_ancora_da_renovacao(self.conn, 1, "2026-04-07 09:00"), 7)               # a âncora passa a ser o dia 7

    def test_termino_mudado_a_mao_depois_da_renovacao_quebra_a_ancora(self):
        self._renovou("mes", "2026-01-31 09:00", "2026-02-28 09:00")
        self.assertIsNone(dia_de_ancora_da_renovacao(self.conn, 1, "2026-03-05 09:00"))                  # o término já não é o que a renovação deixou

    def test_renovacao_de_outro_contrato_nao_conta(self):
        self._renovou("mes", "2026-01-31 09:00", "2026-02-28 09:00", loc=2)
        self.assertIsNone(dia_de_ancora_da_renovacao(self.conn, 1, "2026-02-28 09:00"))

    def test_renovacao_sem_data_anterior_para_a_cadeia(self):
        self._renovou("mes", None, "2026-02-28 09:00")
        self.assertIsNone(dia_de_ancora_da_renovacao(self.conn, 1, "2026-02-28 09:00"))


class TestRotaDeRenovar(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        # pacote por período: diária R$ 130, semana 270, quinzena 340, mês 430 (a Roçadeira do catálogo)
        self.eq = self._equipamento(tipo="pacote_periodo", diaria=130.0, semana=270.0, quinzena=340.0, mes=430.0)

    def _contrato(self, inicio, termino):
        r, loc = self._gerar(self.cli, [(self.eq, 1, "mes")], numero=f"RM-{self._n()}", inicio=inicio, termino=termino)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc

    def _renovar(self, loc, periodo="mes", vezes=1):
        r = self._pedido("POST", f"/locacoes/{loc}/renovar", {"periodo": periodo, "vezes": str(vezes)})
        self.assertEqual(r.tipo, "success", r.msg)
        return r

    def _termino(self, loc):
        return self._um("SELECT data_devolucao_prevista FROM locacoes WHERE id=?", loc)

    def _vencimento(self, loc):
        return self._um("SELECT vencimento FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)

    def test_renovar_um_mes_de_31_de_janeiro_vai_para_o_fim_de_fevereiro_e_depois_volta_ao_31(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        self._renovar(loc)
        self.assertEqual((self._termino(loc), self._vencimento(loc)), ("2027-02-28 09:00", "2027-02-28"))
        self._renovar(loc)
        self.assertEqual((self._termino(loc), self._vencimento(loc)), ("2027-03-31 09:00", "2027-03-31"))          # o dia voltou a 31
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-04-30 09:00")
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-05-31 09:00")

    def test_o_caso_do_achado_devolver_no_novo_termino_cobra_exatamente_o_contratado(self):
        loc = self._contrato("2028-12-31T08:00", "2029-01-31T09:00")
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2029-02-28 09:00")                                                  # antes: 02/03/2029
        contratado = self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)
        self.assertEqual(contratado, 860.0)                                                                       # 2 meses de R$ 400,00
        r = self._relatorio(loc, "devolucao_total", f"RM-DEV-{self._n()}", "2029-02-28T09:00", [(self._itens(loc)[0], 1)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        realizado = self._um("SELECT COALESCE(SUM(rm.valor_calculado),0) FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id=rm.relatorio_id WHERE r.locacao_id=?", loc)
        self.assertEqual(realizado, 860.0)                                                                        # antes: R$ 826,67

    def test_varios_meses_de_uma_vez(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        self._renovar(loc, "mes", 3)
        self.assertEqual(self._termino(loc), "2027-04-30 09:00")
        self.assertEqual(self._um("SELECT valor FROM locacao_renovacoes WHERE locacao_id=?", loc), 1290.0)       # a cobrança continua: 3 x R$ 400,00

    def test_desfazer_volta_ao_termino_de_antes_e_a_proxima_renovacao_repete_o_resultado(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        self._renovar(loc)
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-03-31 09:00")
        ren = self._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", loc)
        r = self._pedido("POST", f"/locacoes/{loc}/renovacoes/{ren}/desfazer", {})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual((self._termino(loc), self._vencimento(loc)), ("2027-02-28 09:00", "2027-02-28"))
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-03-31 09:00")

    def test_renovacao_de_semana_no_meio_quebra_a_ancora(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        self._renovar(loc)                                                                                         # 28/02
        self._renovar(loc, "semana")                                                                               # 07/03
        self.assertEqual(self._termino(loc), "2027-03-07 09:00")
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-04-07 09:00")

    def test_termino_editado_a_mao_depois_da_renovacao_segue_o_dia_do_novo_termino(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        self._renovar(loc)                                                                                         # 28/02
        self._sql("UPDATE locacoes SET data_devolucao_prevista='2027-03-15 09:00' WHERE id=?", loc)
        self._renovar(loc)
        self.assertEqual(self._termino(loc), "2027-04-15 09:00")

    def test_diaria_semana_e_quinzena_continuam_iguais(self):
        for periodo, dias in (("diaria", 1), ("semana", 7), ("quinzena", 15)):
            loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
            self._renovar(loc, periodo, 2)
            self.assertEqual(self._termino(loc), (date(2027, 1, 31) + timedelta(days=dias * 2)).isoformat() + " 09:00", periodo)

    def test_a_previa_do_servidor_diz_o_mesmo_termino_que_a_renovacao_grava(self):
        """A prévia da tela (GET .../renovar/previa) é a mesma conta da rota de renovar, inclusive a volta ao dia original: nada é gravado por ela."""
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        for periodo, vezes in (("mes", 1), ("mes", 1), ("mes", 3), ("semana", 2), ("mes", 1), ("quinzena", 1), ("diaria", 5)):
            r = self._pedido("GET", f"/locacoes/{loc}/renovar/previa?periodo={periodo}&vezes={vezes}")
            self.assertEqual(r.status, 200, r.corpo)
            previa = json.loads(r.corpo)
            antes = self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", loc)
            self._renovar(loc, periodo, vezes)
            self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_renovacoes WHERE locacao_id=?", loc), antes + 1)
            self.assertEqual((previa["termino"], previa["valor"]), (self._termino(loc), self._ultima_valor(loc)), (periodo, vezes))

    def _ultima_valor(self, loc):
        return self._um("SELECT valor FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", loc)

    def test_a_previa_nao_grava_nada(self):
        loc = self._contrato("2026-12-31T08:00", "2027-01-31T09:00")
        antes = (self._termino(loc), self._um("SELECT COUNT(*) FROM locacao_renovacoes"), self._valor_total(loc))
        for _ in range(3):
            self._pedido("GET", f"/locacoes/{loc}/renovar/previa?periodo=mes&vezes=2")
        self.assertEqual((self._termino(loc), self._um("SELECT COUNT(*) FROM locacao_renovacoes"), self._valor_total(loc)), antes)

    def _valor_total(self, loc):
        return self._um("SELECT valor_total FROM locacoes WHERE id=?", loc)


if __name__ == "__main__":
    unittest.main()
