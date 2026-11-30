"""Testes do conserto OTM-01 (avaliação de desempenho de 26/10/2026): o cartão do Dashboard e a agenda partem dos contratos ABERTOS, em vez de calcular a situação de todos os
contratos já encerrados. A 20 mil contratos isso era 250 ms por consulta (35 ms depois) e o Dashboard crescia em linha reta com o histórico.

O que se trava aqui:
- o RESULTADO é exatamente o de antes (a fórmula antiga, sem o filtro, é reescrita no teste e comparada): cartão "pendentes de devolução" e "Retiradas" e "Atrasados" da agenda;
- o TRABALHO das consultas: o SQLite executa bem menos instruções do que na fórmula antiga (medida que não oscila com o computador);

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_dashboard_so_abertos
"""
import re
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.agenda import _atrasados, _retiradas, agenda_do_dia
from app.routers.dashboard import _pendencias_do_painel
from app.utils import status_efetivo_sql
from tests.ajuda_servidor import BaseComServidor

HOJE = date.today()
ST = status_efetivo_sql("l")

def _dia(dias, hora="08:00"):
    return f"{(HOJE + timedelta(days=dias)).isoformat()}T{hora}"


class TestSoOsAbertos(BaseComServidor):
    @classmethod
    def _banco(cls):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    def _cenario(self):
        """Um contrato de cada situação e 40 já devolvidos (o histórico), criados pelas rotas; guardado na classe para os testes não refazerem."""
        classe = type(self)
        if getattr(classe, "_ids", None):
            return classe._ids
        equipamento = self._equipamento(nome=f"Cavaletes {self._n()}")

        def novo(inicio, termino, quantidade=10):
            r, loc = self._gerar(self._cliente(), [(equipamento, quantidade, "semana")], inicio=inicio, termino=termino)
            self.assertIsNotNone(loc, r.msg)
            return loc

        def devolver(loc, tipo, quando, quantidade):
            item = self._itens(loc)[0]
            r = self._relatorio(loc, tipo, f"R-{self._n()}", quando, mov=[(item, quantidade, "semana")])
            self.assertEqual(r.tipo, "success", r.msg)

        ids = {"pendente": novo(_dia(-12), _dia(-3)), "parcial": novo(_dia(-12), _dia(-2)), "andamento": novo(_dia(-2), _dia(10)), "hoje": novo(_dia(-6), _dia(0, "23:59")),
               "devolvido": novo(_dia(-20), _dia(-13)), "nao_devolvido": novo(_dia(-20), _dia(-10)), "parcial_no_prazo": novo(_dia(-5), _dia(15))}
        devolver(ids["parcial"], "devolucao_parcial", _dia(-8, "09:00"), 4)
        devolver(ids["parcial_no_prazo"], "devolucao_parcial", _dia(-3, "09:00"), 3)       # parcial DENTRO do prazo: Devoluções vencidas não a lista, Equipamentos em campo sim
        devolver(ids["devolvido"], "devolucao_total", _dia(-13, "09:00"), 10)
        r = self._pedido("POST", f"/locacoes/{ids['nao_devolvido']}/nao-devolvido")
        self.assertEqual(r.tipo, "success", r.msg)
        for i in range(40):                                        # o histórico: contratos encerrados
            loc = novo(_dia(-70 - i), _dia(-63 - i))
            devolver(loc, "devolucao_total", _dia(-63 - i, "09:00"), 10)
        ids["recente"] = novo(_dia(-1), _dia(20))                   # aberto e criado DEPOIS do "não devolvido": a lista tem de sair na ordem do número, não abertos primeiro
        self._sql("ANALYZE")
        classe._ids = ids
        return ids

    # ------------------------------------------------------------------ o resultado é o de antes
    def test_cenario_tem_as_situacoes_esperadas(self):
        ids = self._cenario()
        conn = self._banco()
        situacao = {nome: conn.execute(f"SELECT ({ST}) FROM locacoes l WHERE l.id=?", (i,)).fetchone()[0] for nome, i in ids.items()}
        conn.close()
        self.assertEqual(situacao, {"pendente": "pendente", "parcial": "devolvido_parcial", "andamento": "andamento", "hoje": "andamento", "devolvido": "encerrado", "nao_devolvido": "nao_devolvido", "parcial_no_prazo": "devolvido_parcial", "recente": "andamento"})

    def test_cartao_pendentes_de_devolucao_igual_a_formula_antiga(self):
        ids = self._cenario()
        conn = self._banco()
        antigo = [r[0] for r in conn.execute(
            f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND ({ST}) IN ('pendente', 'devolvido_parcial') AND l.data_devolucao_prevista < strftime('%Y-%m-%d %H:%M','now','localtime') "
            "ORDER BY l.data_devolucao_prevista")]
        novo = [c["id"] for c in _pendencias_do_painel(conn, HOJE)["contratos_pendentes_devolucao"]]
        conn.close()
        self.assertEqual(novo, antigo)
        self.assertEqual(set(novo), {ids["pendente"], ids["parcial"]})

    def test_agenda_atrasados_e_retiradas_iguais_a_formula_antiga(self):
        ids = self._cenario()
        conn = self._banco()
        hoje, amanha2 = HOJE.isoformat(), (HOJE + timedelta(days=2)).isoformat()
        atrasados_antigo = [r[0] for r in conn.execute(
            f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND ({ST}) IN ('pendente', 'devolvido_parcial') AND l.data_devolucao_prevista < ? ORDER BY l.data_devolucao_prevista, l.id", (hoje,))]
        retiradas_antigo = [r[0] for r in conn.execute(
            f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND l.data_devolucao_prevista >= ? AND l.data_devolucao_prevista < ? AND ({ST}) IN ('andamento', 'pendente', 'devolvido_parcial') "
            "ORDER BY l.data_devolucao_prevista, l.id", (hoje, amanha2))]
        agenda = agenda_do_dia(conn, HOJE)
        conn.close()
        self.assertEqual([c["id"] for c in agenda["atrasados"]], atrasados_antigo)
        self.assertEqual([c["id"] for c in agenda["retiradas"]], retiradas_antigo)
        self.assertEqual(set(atrasados_antigo), {ids["pendente"], ids["parcial"]})
        self.assertEqual(retiradas_antigo, [ids["hoje"]])

    # ------------------------------------------------------------------ o trabalho do SQLite (instruções executadas: não depende do relógio nem da máquina)
    @staticmethod
    def _trabalho(conn, funcao):
        """Quantas "rodadas de 100 instruções" o SQLite executa enquanto `funcao()` roda: uma medida do trabalho que não oscila com o computador."""
        rodadas = [0]

        def contar():
            rodadas[0] += 1
            return 0
        conn.set_progress_handler(contar, 100)
        try:
            funcao()
        finally:
            conn.set_progress_handler(None, 100)
        return rodadas[0]

    def _pelo_menos_o_dobro_mais_rapido(self, conn, nova, antiga, rotulo, limite=0.5):
        """A conta nova faz, no máximo, `limite` do trabalho da antiga (neste banco pequeno; a 20 mil contratos a diferença é de 7 vezes). Sem o filtro por contratos abertos a razão volta a 1."""
        trabalho_novo, trabalho_antigo = self._trabalho(conn, nova), self._trabalho(conn, antiga)
        self.assertLess(trabalho_novo, trabalho_antigo * limite, f"{rotulo}: a consulta nova ({trabalho_novo}) não faz bem menos trabalho que a antiga ({trabalho_antigo}): o filtro por contratos abertos se perdeu?")

    def test_cartao_pendentes_faz_bem_menos_trabalho_que_a_formula_antiga(self):
        self._cenario()
        conn = self._banco()
        antiga = lambda: conn.execute(f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND ({ST}) IN ('pendente', 'devolvido_parcial') "
                                      "AND l.data_devolucao_prevista < strftime('%Y-%m-%d %H:%M','now','localtime')").fetchall()
        self._pelo_menos_o_dobro_mais_rapido(conn, lambda: _pendencias_do_painel(conn, HOJE), antiga, "cartão pendentes de devolução")
        conn.close()

    def test_agenda_faz_bem_menos_trabalho_que_a_formula_antiga(self):
        self._cenario()
        conn = self._banco()
        hoje, depois = HOJE.isoformat(), (HOJE + timedelta(days=2)).isoformat()

        def antiga():
            conn.execute(f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND ({ST}) IN ('pendente', 'devolvido_parcial') AND l.data_devolucao_prevista < ?", (hoje,)).fetchall()
            conn.execute(f"SELECT l.id FROM locacoes l WHERE l.origem='sistema' AND l.data_devolucao_prevista >= ? AND l.data_devolucao_prevista < ? "
                         f"AND ({ST}) IN ('andamento', 'pendente', 'devolvido_parcial')", (hoje, depois)).fetchall()
        self._pelo_menos_o_dobro_mais_rapido(conn, lambda: (_atrasados(conn, HOJE), _retiradas(conn, HOJE, HOJE + timedelta(days=2))), antiga, "atrasados e retiradas da agenda", limite=0.75)       # a agenda ainda monta o resumo dos itens de cada linha devolvida
        conn.close()



if __name__ == "__main__":
    unittest.main()
