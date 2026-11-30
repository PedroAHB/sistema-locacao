"""Testes: a ASSISTÊNCIA TÉCNICA não tira o equipamento do cliente (COR-02 da revisão geral das telas de 10/11/2026).

O defeito: o relatório de assistência técnica descontava as peças do "com o cliente". Se era a única máquina do contrato, ele se encerrava sozinho como "Devolvido" com valor
realizado R$ 0,00 e a conta a receber zerava: o aluguel deixava de ser cobrado e a máquina nunca mais constava com o cliente.

A regra decidida pelo dono (10/11/2026): o técnico conserta na obra. O relatório só registra o conserto (causa, serviço, peças, resultado); o equipamento continua com o cliente, o
aluguel segue contando e o contrato só fecha com a devolução. Por isso o saldo não muda, o contrato não se encerra, o valor e a conta ficam como estavam, a unidade (patrimônio) segue
com o cliente e a devolução seguinte cobra o equipamento inteiro. Uma assistência continua exigindo que o item já esteja com o cliente (data) e que haja a quantidade (saldo).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_assistencia_tecnica_nao_tira_equipamento
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import calcular_saldo_locacao, calcular_uso_equipamentos, status_efetivo_sql
from tests.ajuda_servidor import BaseComServidor


class TestAssistenciaNaoTiraEquipamento(BaseComServidor):
    def _maquina(self):
        return self._equipamento(tipo="pacote_periodo", diaria=120.0, semana=230.0, quinzena=290.0, mes=370.0)

    def _contrato_de_uma_maquina(self, numero=None):
        cli, eq = self._cliente(), self._maquina()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], numero=numero, inicio="2026-09-01T08:00", termino="2026-09-08T08:00", frete="30")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, eq, self._itens(loc)[0]

    def _assistencia(self, loc, item, qtd=1, data="2026-09-04T10:00", **extra):
        return self._relatorio(loc, "assistencia_tecnica", f"AT-{self._n()}", data, [(item, qtd, "")], causa_provavel="Capacitor queimado", servico_realizado="Troca na obra", **extra)

    def _situacao(self, loc):
        conn = database_mod.get_connection()
        try:
            return conn.execute(f"SELECT ({status_efetivo_sql('l')}) FROM locacoes l WHERE l.id=?", (loc,)).fetchone()[0]
        finally:
            conn.close()

    def _em_posse(self, loc):
        conn = database_mod.get_connection()
        try:
            return calcular_saldo_locacao(conn, loc)[1]
        finally:
            conn.close()

    def _conta(self, loc):
        return self._um("SELECT valor FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)

    # ---------------------------------------------------------------------------------- o contrato
    def test_assistencia_da_unica_maquina_nao_fecha_o_contrato_nem_zera_o_valor(self):
        loc, _eq, item = self._contrato_de_uma_maquina()
        antes = (self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), self._conta(loc))
        self.assertGreater(antes[0], 0)
        r = self._assistencia(loc, item)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual((self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), self._conta(loc)), antes)
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "aberto")
        self.assertEqual(self._em_posse(loc), 1)                       # a máquina continua com o cliente
        self.assertEqual(self._situacao(loc), "pendente")              # prazo vencido e máquina lá: a situação que ela já tinha
        self.assertNotIn("Devolvido", self._pedido("GET", f"/locacoes/{loc}").corpo.split("Saldo de equipamentos")[0].split("<h1")[-1])

    def test_a_maquina_segue_em_uso_no_estoque_e_na_lista_de_equipamentos_em_campo(self):
        loc, eq, item = self._contrato_de_uma_maquina(numero="AT-CAMPO-1")
        self._assistencia(loc, item)
        conn = database_mod.get_connection()
        try:
            self.assertEqual(calcular_uso_equipamentos(conn).get(eq), 1)
        finally:
            conn.close()
        self.assertIn("AT-CAMPO-1", self._pedido("GET", "/relatorios/equipamentos-em-campo?formato=csv").corpo)

    def test_a_devolucao_total_depois_da_assistencia_cobra_a_maquina_inteira_como_sem_assistencia(self):
        loc, eq, item = self._contrato_de_uma_maquina()
        cli = self._um("SELECT cliente_id FROM locacoes WHERE id=?", loc)
        r, gemeo = self._gerar(cli, [(eq, 1, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00", frete="30")
        self.assertEqual(r.tipo, "success", r.msg)
        self._assistencia(loc, item)
        for contrato, itens in ((loc, [item]), (gemeo, self._itens(gemeo))):
            r = self._relatorio(contrato, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(itens[0], 1, "")])
            self.assertEqual(r.tipo, "success", r.msg)
        cobrado = lambda c: self._um("SELECT SUM(m.valor_calculado) FROM relatorio_movimentacoes m JOIN relatorios_devolucao r ON r.id=m.relatorio_id WHERE r.locacao_id=?", c)  # noqa: E731
        self.assertGreater(cobrado(loc), 0)
        self.assertEqual(cobrado(loc), cobrado(gemeo))                  # a assistência não tirou um centavo da cobrança
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_a_devolucao_total_tem_de_levar_tudo_mesmo_depois_da_assistencia(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")])
        item = self._itens(loc)[0]
        self.assertEqual(self._assistencia(loc, item, 4).tipo, "success")
        self.assertEqual(self._em_posse(loc), 10)
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(item, 6, "")])           # 10 - 4 da assistência: ainda sobraria equipamento
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("Ainda sobraria equipamento com o cliente", r.msg)
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-20T10:00", [(item, 10, "")])
        self.assertEqual(r.tipo, "success", r.msg)

    # ---------------------------------------------------------------------------------- o que ainda se exige da assistência
    def test_a_mesma_maquina_pode_ter_varias_assistencias(self):
        loc, _eq, item = self._contrato_de_uma_maquina()
        self.assertEqual(self._assistencia(loc, item, data="2026-09-03T10:00").tipo, "success")
        self.assertEqual(self._assistencia(loc, item, data="2026-09-05T10:00").tipo, "success")
        self.assertEqual(self._em_posse(loc), 1)

    def test_assistencia_de_mais_do_que_esta_com_o_cliente_continua_recusada(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")])
        item = self._itens(loc)[0]
        self.assertEqual(self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-04T10:00", [(item, 8, "")]).tipo, "success")
        r = self._assistencia(loc, item, 3, "2026-09-06T10:00")                  # só restam 2 com o cliente
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("só há 2 com o cliente", r.msg)

    def test_assistencia_antes_do_item_chegar_ao_cliente_continua_recusada(self):
        loc, _eq, item = self._contrato_de_uma_maquina()
        outra = self._maquina()
        dados = self._dados_relatorio("remessa", f"RM-{self._n()}", "2026-09-06T10:00", (), novo_equipamento_id=[outra], nova_quantidade=["1"], novo_periodo=["semana"], novo_numero_controle=[""])
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/relatorio/novo", dados).tipo, "success")
        novo = self._itens(loc)[1]
        r = self._assistencia(loc, novo, data="2026-09-05T10:00")                # a máquina nova só chega no dia 06
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertEqual(self._assistencia(loc, novo, data="2026-09-07T10:00").tipo, "success")

    # ---------------------------------------------------------------------------------- as telas
    def test_a_ficha_nao_tem_a_coluna_em_assistencia_e_o_formulario_explica_o_que_a_assistencia_faz(self):
        loc, _eq, item = self._contrato_de_uma_maquina()
        self._assistencia(loc, item)
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        saldo = ficha.split("Saldo de equipamentos")[1]
        self.assertNotIn("Em assistência", saldo)
        self.assertIn("Com o cliente", saldo)
        formulario = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=assistencia_tecnica").corpo
        self.assertIn('id="ajuda-assistencia"', formulario)
        self.assertIn("A assistência técnica só registra o conserto: o equipamento continua com o cliente, o aluguel segue contando e o contrato só fecha com a devolução.", formulario)


if __name__ == "__main__":
    unittest.main()
