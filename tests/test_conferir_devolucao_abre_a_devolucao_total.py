"""Testes: "Conferir devolução" do Dashboard abre direto o Novo relatório já em Devolução total (MEL-03 da revisão geral das telas de 10/11/2026).

O defeito: o botão abria a ficha do contrato, e dali o "+ Novo relatório" sempre começa em "Remessa". Quem esquecia de trocar o tipo lançava uma remessa (mais equipamento para o
cliente) no lugar da devolução.

A regra: o botão leva a /locacoes/{id}/relatorio/novo?tipo=devolucao_total. O formulário abre com "Devolução total" escolhida e com a quantidade de cada item já preenchida com o que
ainda está com o cliente (o mesmo preenchimento de quando a pessoa troca o tipo para Devolução total); a pessoa só confere, ajusta se voltou menos, e salva. Vale para os dois tipos de
contrato da lista (Pendente de devolução e Devolvido parcial).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_conferir_devolucao_abre_a_devolucao_total
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

VENCIDO = {"inicio": "2026-01-05T08:00", "termino": "2026-01-20T08:00"}          # prazo bem no passado: o contrato entra na lista de pendentes de devolução


class TestConferirDevolucao(BaseComServidor):
    def _contrato_vencido(self, quantidade=3):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, quantidade, "semana")], **VENCIDO)
        self.assertTrue(loc, r.msg)
        return loc

    def _links_conferir_devolucao(self):
        pagina = self._pedido("GET", "/").corpo
        return re.findall(r'<a [^>]*href="([^"]+)"[^>]*>Conferir devolução</a>', pagina)

    def test_o_botao_leva_ao_novo_relatorio_ja_em_devolucao_total(self):
        loc = self._contrato_vencido()
        self.assertIn(f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total", self._links_conferir_devolucao())

    def test_o_botao_nao_leva_mais_so_para_a_ficha_do_contrato(self):
        loc = self._contrato_vencido()
        self.assertNotIn(f"/locacoes/{loc}", self._links_conferir_devolucao())

    def test_a_ficha_do_contrato_continua_a_um_clique_pelo_numero_do_contrato(self):
        loc = self._contrato_vencido()
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        pagina = self._pedido("GET", "/").corpo
        self.assertRegex(pagina, rf'<td><a class="plaqueta" href="/locacoes/{loc}">{re.escape(numero)}</a></td>')      # a plaqueta do visual de 14/12/2026

    def test_o_formulario_abre_com_devolucao_total_escolhida_e_a_quantidade_preenchida(self):
        loc = self._contrato_vencido(quantidade=3)
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total").corpo
        self.assertRegex(pagina, r'<option value="devolucao_total"\s+selected>')
        self.assertNotRegex(pagina, r'<option value="remessa"\s+selected>')
        self.assertIn('"autoPreencherDevolucaoTotal": true', pagina)                     # o JS preenche com o que ainda está com o cliente
        self.assertRegex(pagina, r'data-em-posse="3"')                                   # (o 3 que está com o cliente)

    def test_contrato_com_devolucao_parcial_tambem_vem_com_o_que_sobrou(self):
        loc = self._contrato_vencido(quantidade=5)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", f"P-{self._n()}", "2026-01-10T10:00", [(item, 2, "")])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertIn(f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total", self._links_conferir_devolucao())
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total").corpo
        self.assertRegex(pagina, r'data-em-posse="3"')                                   # 5 contratados − 2 devolvidos

    def test_contrato_no_prazo_nao_tem_o_botao(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], inicio="2031-01-05T08:00", termino="2031-01-20T08:00")
        self.assertTrue(loc, r.msg)
        self.assertNotIn(f"/locacoes/{loc}/relatorio/novo?tipo=devolucao_total", self._links_conferir_devolucao())

    def test_o_novo_relatorio_comum_continua_abrindo_em_branco(self):
        # o botão "+ Novo relatório" da ficha não muda: o tipo é escolha da pessoa
        loc = self._contrato_vencido()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        self.assertNotRegex(pagina, r'<option value="devolucao_total"\s+selected>')
        self.assertIn('"autoPreencherDevolucaoTotal": false', pagina)


if __name__ == "__main__":
    unittest.main()
