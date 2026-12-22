"""UI-12 e UI-13 do plano da interface (22/12/2026): a tabela "Contratos pendentes de devolução" do Dashboard é o único lugar dos atrasados e diz tudo que a agenda dizia (a obra, as quantidades e quem
busca). Num quadro estreito ela vira cartões, com o botão "Conferir devolução" à vista (antes ele ficava cortado a 1366 px e atrás de 608 px de rolagem no celular).

Rodar com:
    python -m unittest tests.test_pendentes_em_tabela_e_cartoes
"""
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


def _dia(n):
    return f"{(date.today() + timedelta(days=n)).isoformat()}T08:00"


class TestATabelaDizTudo(BaseComServidor):
    def _linha(self, **extra):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(nome=f"Cavaletes {self._n()}"), 20, "semana")], inicio=_dia(-12), termino=_dia(-3), obra_rua="Rua da Obra Nova, 7", **extra)
        self.assertTrue(loc, r.msg)
        self._corpo = self._pedido("GET", "/").corpo
        tabela = self._corpo.split("<h2>Contratos pendentes de devolução</h2>")[1].split("</table>")[0]
        (linha,) = [l for l in tabela.split("<tr>") if f'href="/locacoes/{loc}"' in l]
        return loc, linha

    def test_a_linha_tem_a_obra_as_quantidades_e_quem_busca(self):
        loc, linha = self._linha(entrega="entrega")
        self.assertIn("Rua da Obra Nova, 7", linha)
        self.assertRegex(linha, r"20 × Cavaletes ")
        self.assertIn("Recolher na obra", linha)
        agenda = self._corpo.split('id="agenda-do-dia"')[1].split("<h2>Contratos pendentes de devolução</h2>")[0]
        self.assertNotIn(f'href="/locacoes/{loc}"', agenda)                       # uma vez só na tela

    def test_quem_devolve_na_loja_nao_mostra_a_obra(self):
        _, linha = self._linha(entrega="retirada")
        self.assertIn("Cliente devolve na loja", linha)
        self.assertNotIn("Rua da Obra Nova, 7", linha)

    def test_sem_a_informacao_nao_ha_etiqueta_vazia(self):
        _, linha = self._linha(entrega="")
        self.assertEqual(len(re.findall(r'class="pill', linha)), 1)               # só a situação do contrato
        self.assertNotIn("não informada", self._corpo)
        self.assertIn("Rua da Obra Nova, 7", linha)

    def test_o_numero_do_ultimo_relatorio_continua_na_linha(self):
        loc, _ = self._linha(entrega="entrega")
        r = self._relatorio(loc, "devolucao_parcial", "R-UI12", _dia(-5), [(self._itens(loc)[0], 5, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn("relatório R-UI12", self._pedido("GET", "/").corpo)


class TestOsCartoes(unittest.TestCase):
    def test_os_cartoes_sao_so_da_tela_e_dependem_da_largura_do_quadro(self):
        """No papel continua tabela; a largura que conta é a do quadro (com o menu aberto, uma janela de 1024 px deixa uns 650 px)."""
        self.assertIn(".table-wrap:has(> .tabela-cartao){container:quadro-de-cartoes / inline-size;}", CSS)
        self.assertNotIn("@container quadro-de-cartoes", CSS.split("@media print{")[1])
        self.assertLess(CSS.index("@media screen{"), CSS.index("@container quadro-de-cartoes (max-width:899px)"))

    def test_o_nome_da_coluna_acompanha_o_valor_e_o_botao_ocupa_a_largura(self):
        self.assertIn(".tabela-cartao td[data-rotulo]::before{content:attr(data-rotulo);", CSS)
        self.assertIn(".tabela-cartao td.actions .btn{width:100%;}", CSS)


if __name__ == "__main__":
    unittest.main()
