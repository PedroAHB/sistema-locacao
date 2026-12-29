"""Editar um contrato depois de uma Troca não pode mexer no equipamento que ENTROU no lugar do outro (auditoria de 28/12/2026): ele aparecia editável, com o botão de
remover, e tirá-lo ou diminuí-lo apagava da cobrança os dias da peça que saiu. A tela e o manual já diziam que item de troca é "Somente leitura".

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class TestEdicaoDepoisDaTroca(BaseComServidor):
    def setUp(self):
        """2 peças do equipamento A trocadas por 2 do B em 11/09; o C continua no contrato."""
        precos = dict(diaria=10.0, semana=60.0, quinzena=100.0, mes=150.0)
        self.a, self.b, self.c = (self._equipamento(**precos) for _ in range(3))
        self.cliente, self.numero = self._cliente(), f"C-{self._n()}"
        _, self.loc = self._gerar(self.cliente, [(self.a, 2, "mes"), (self.c, 1, "mes")], numero=self.numero)
        self.item_a, self.item_c = self._itens(self.loc)
        r = self._relatorio(self.loc, "troca_parcial", f"T-{self._n()}", "2026-09-11T08:00", [(self.item_a, 2, "", self.b)])
        self.assertEqual(r.tipo, "success", r.msg)
        self.item_b = self._itens(self.loc)[-1]

    def _devolver_b(self):
        r = self._relatorio(self.loc, "devolucao_parcial", f"D-{self._n()}", "2026-09-21T08:00", [(self.item_b, 2)])
        self.assertEqual(r.tipo, "success", r.msg)
        return self._um("SELECT valor_calculado FROM relatorio_movimentacoes WHERE locacao_item_id=?", self.item_b)

    def _conferir(self, *linhas):
        antes = self._sql("SELECT * FROM locacao_itens WHERE id=?", self.item_b)
        valor = self._um("SELECT valor_total FROM locacoes WHERE id=?", self.loc)
        r = self._editar_contrato(self.loc, self.cliente, self.numero, [(self.item_c, self.c, 1, "mes"), *linhas])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._sql("SELECT * FROM locacao_itens WHERE id=?", self.item_b), antes)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", self.loc), valor)
        self.assertEqual(self._devolver_b(), 400.0)          # 10 dias das 2 que saíram (200) + 10 dias das 2 que entraram (200)

    def test_remover_a_linha_do_que_entrou_nao_apaga_nada(self):
        self._conferir()

    def test_diminuir_a_quantidade_do_que_entrou_nao_muda_nada(self):
        self._conferir((self.item_b, self.b, 1, "mes"))

    def test_trocar_o_equipamento_da_linha_nao_muda_nada(self):
        self._conferir((self.item_b, self.a, 2, "mes"))

    def test_salvar_sem_mudar_nada_mantem_o_valor_do_contrato(self):
        self._conferir((self.item_b, self.b, 2, "mes"))

    def test_a_tela_mostra_a_linha_so_para_leitura(self):
        pagina = self._pedido("GET", f"/calculadora?locacao_id={self.loc}").corpo
        itens = re.search(r'\{"id": ?%d, ?"locacao_id".*?"contratado"' % self.item_b, pagina)
        self.assertIsNotNone(itens, "o item da troca não está nos dados da página")
        self.assertRegex(itens[0], r'"protegido": ?true')

    def test_o_item_que_nao_e_de_troca_continua_editavel(self):
        r = self._editar_contrato(self.loc, self.cliente, self.numero, [(self.item_c, self.c, 3, "mes")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE id=?", self.item_c), 3)


if __name__ == "__main__":
    unittest.main()
