"""Testes: o "Contrato combinado" das telas Registrar pagamento e Novo/Editar relatório é sempre o valor ASSINADO, e as linhas acima dele somam esse valor. Quando
o equipamento já voltou todo, o valor de verdade é o dos dias de uso (pode ser menor ou maior que o assinado) e vem numa linha à parte, "Cobrado pelos dias de uso".

Antes (achado do teste de 07/12/2026): devolvido antes do prazo, as linhas somavam o assinado (R$ 150,00) e o total, com o nome "Contrato combinado", mostrava
R$ 60,00, sem explicar; e quem ficou MAIS tempo via a diferença com o nome errado de "Remessas e renovações já lançadas".

Rodar com:
    python -m unittest tests.test_combinado_e_cobrado_pelos_dias
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import composicao_valor_contrato, valor_exibicao_locacao
from app.dinheiro import centavos
from tests.ajuda_servidor import BaseComServidor


def _linha(html, rotulo):
    """O valor da linha de tabela cujo rótulo é `rotulo` (th ou td), ou None."""
    achado = re.search(r">\s*" + re.escape(rotulo) + r"\s*</t[hd]>(?:\s*<td[^>]*>[^<]*</td>)*?\s*<td class=\"num mono\"[^>]*>\s*([^<]+?)\s*</td>", html)
    return achado.group(1) if achado else None


class TestCombinadoECobradoPelosDias(BaseComServidor):
    def _contrato(self, periodo, termino, diaria=60.0, semana=150.0):
        cli = self._cliente()
        eq = self._equipamento(tipo="pacote_periodo", diaria=diaria, semana=semana, quinzena=220.0, mes=320.0)
        r, loc = self._gerar(cli, [(eq, 1, periodo)], inicio="2026-09-01T08:00", termino=termino)
        self.assertEqual(r.status, 303, r.msg)
        return loc, self._itens(loc)[0]

    def _conta(self, loc):
        return self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)

    def _composicao(self, loc):
        conn = database_mod.get_connection()
        try:
            locacao = conn.execute("SELECT * FROM locacoes WHERE id=?", (loc,)).fetchone()
            valor = valor_exibicao_locacao(conn, locacao)
            return composicao_valor_contrato(conn, locacao, valor), valor
        finally:
            conn.close()

    def test_devolvido_antes_do_prazo_mostra_o_combinado_e_o_cobrado_pelos_dias(self):
        loc, item = self._contrato("semana", "2026-09-08T08:00")
        r = self._relatorio(loc, "devolucao_total", "DT-1", "2026-09-02T08:00", [(item, 1)])
        self.assertEqual(r.status, 303, r.msg)
        html = self._pedido("GET", f"/financeiro/receber/{self._conta(loc)}/pagamento").corpo
        self.assertEqual(_linha(html, "Contrato combinado"), "R$ 150,00", "o combinado é o assinado, igual à soma das linhas")
        self.assertEqual(_linha(html, "Cobrado pelos dias de uso"), "R$ 60,00", "1 dia de uso = uma diária")
        self.assertIn("o contrato foi assinado por R$ 150,00", html)
        self.assertNotIn("Remessas e renovações já lançadas", html)

    def test_ficou_mais_que_o_combinado_nao_vira_remessa_nem_renovacao(self):
        loc, item = self._contrato("diaria", "2026-09-02T08:00", diaria=60.0, semana=400.0)
        r = self._relatorio(loc, "devolucao_total", "DT-2", "2026-09-03T08:00", [(item, 1)])
        self.assertEqual(r.status, 303, r.msg)
        composicao, realizado = self._composicao(loc)
        self.assertGreater(realizado, 60.0, "ficou 2 dias num contrato de 1 diária")
        html = self._pedido("GET", f"/financeiro/receber/{self._conta(loc)}/pagamento").corpo
        self.assertEqual(_linha(html, "Contrato combinado"), "R$ 60,00")
        self.assertIsNotNone(_linha(html, "Cobrado pelos dias de uso"))
        self.assertNotIn("Remessas e renovações já lançadas", html, "a diferença dos dias a mais não é remessa nem renovação")
        self.assertEqual(composicao["extra"], 0)
        self.assertEqual(centavos(composicao["cobrado_pelos_dias"]), centavos(realizado))

    def test_contrato_ainda_com_o_cliente_nao_tem_a_linha_dos_dias(self):
        loc, _item = self._contrato("semana", "2026-09-08T08:00")
        html = self._pedido("GET", f"/financeiro/receber/{self._conta(loc)}/pagamento").corpo
        self.assertEqual(_linha(html, "Contrato combinado"), "R$ 150,00")
        self.assertNotIn("Cobrado pelos dias de uso", html)
        self.assertNotIn("o contrato foi assinado por", html)
        composicao, _ = self._composicao(loc)
        self.assertIsNone(composicao["cobrado_pelos_dias"])

    def test_as_linhas_somam_o_combinado(self):
        loc, item = self._contrato("semana", "2026-09-08T08:00")
        self._relatorio(loc, "devolucao_total", "DT-3", "2026-09-02T08:00", [(item, 1)])
        composicao, _ = self._composicao(loc)
        soma = sum(centavos(i["valor_calculado"]) for i in composicao["itens"]) + centavos(composicao["extra"]) + centavos(composicao["frete"]) \
            + centavos(composicao["acrescimo"]) - centavos(composicao["desconto"]) + centavos(composicao["acessorios"])
        self.assertEqual(soma, centavos(composicao["assinado"]))

    def test_a_tela_do_relatorio_mostra_as_duas_linhas(self):
        loc, item = self._contrato("semana", "2026-09-08T08:00")
        self._relatorio(loc, "devolucao_total", "DT-4", "2026-09-02T08:00", [(item, 1)])
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        html = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}/editar").corpo
        self.assertEqual(_linha(html, "Contrato combinado"), "R$ 150,00")
        self.assertEqual(_linha(html, "Cobrado pelos dias de uso"), "R$ 60,00")


if __name__ == "__main__":
    unittest.main()
