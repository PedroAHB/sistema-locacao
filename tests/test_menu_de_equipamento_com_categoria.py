"""Testes do menu de equipamento dos contratos (pedido do dono em 12/10/2026): o nome do equipamento seguido da categoria entre colchetes, "Roçadeira [Construção]",
no lugar de "Roçadeira — Construção" (o travessão se misturava com o nome, e várias categorias repetem o nome do equipamento: "Cavaletes — Cavaletes").

Vale nos menus que escolhem um equipamento dentro de um contrato: a Calculadora (contrato novo e edição), a Remessa e a troca (equipamento novo e substituto) e o
mapeamento dos itens de um contrato antigo da planilha. A "(cortesia)" e o "(em manutenção — indisponível)" continuam depois da categoria.

Os menus da Calculadora e da Remessa são montados pelo JavaScript (calculadora.js e relatorio-novo.js): o teste confere o texto montado lá; os outros saem do servidor.
Sobe o sistema inteiro com um banco temporário. Nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_js import js
from tests.ajuda_servidor import BaseComServidor


class TestMenusMontadosPeloJavaScript(unittest.TestCase):
    def test_calculadora_escreve_nome_e_categoria_entre_colchetes(self):
        fonte = js("calculadora.js")
        self.assertIn('e.nome + (e.categoria ? " [" + e.categoria + "]" : "") + (e.cortesia ? " (cortesia)" : "")', fonte)
        self.assertNotIn('" — " + e.categoria', fonte)

    def test_remessa_escreve_nome_e_categoria_entre_colchetes(self):
        fonte = js("relatorio-novo.js")
        self.assertIn("e.nome + (e.categoria ? ' [' + e.categoria + ']' : '') + (e.cortesia ? ' (cortesia)' : '')", fonte)
        self.assertNotIn("' — ' + e.categoria", fonte)


class TestMenusDoServidor(BaseComServidor):
    def _opcoes(self, corpo, nome_do_campo):
        """Os textos das opções do primeiro <select name="..."> que aparece na tela."""
        select = re.search(rf'<select[^>]*name="{nome_do_campo}"[^>]*>(.*?)</select>', corpo, re.S)
        self.assertIsNotNone(select, f"não achei o menu {nome_do_campo}")
        return {int(valor): " ".join(texto.split()) for valor, texto in re.findall(r'<option value="(\d+)"[^>]*>(.*?)</option>', select.group(1), re.S)}

    def test_o_substituto_da_troca_mostra_a_categoria_entre_colchetes(self):
        cliente, atual = self._cliente(), self._equipamento(nome=f"Atual {self._n()}")
        substituto = self._equipamento(nome=f"Roçadeira {self._n()}")           # a categoria do ajudante é "Teste"
        r, loc = self._gerar(cliente, [(atual, 1, "diaria")])
        self.assertTrue(loc, r.msg)
        opcoes = self._opcoes(self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=troca_parcial").corpo, "equipamento_substituto_id")
        nome = self._um("SELECT nome FROM equipamentos WHERE id=?", substituto)
        self.assertEqual(opcoes[substituto], f"{nome} [Teste]")
        self.assertNotIn("—", opcoes[substituto])

    def test_equipamento_sem_categoria_aparece_so_com_o_nome(self):
        cliente, atual = self._cliente(), self._equipamento(nome=f"Atual {self._n()}")
        sem = self._equipamento(nome=f"Sem categoria {self._n()}")
        self._sql("UPDATE equipamentos SET categoria=NULL WHERE id=?", sem)
        r, loc = self._gerar(cliente, [(atual, 1, "diaria")])
        opcoes = self._opcoes(self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=troca_parcial").corpo, "equipamento_substituto_id")
        self.assertEqual(opcoes[sem], self._um("SELECT nome FROM equipamentos WHERE id=?", sem))

    def test_o_mapeamento_de_item_de_contrato_antigo_mostra_a_categoria(self):
        equip = self._equipamento(nome=f"Mapeado {self._n()}")
        loc = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-01-01') RETURNING id", f"MAP-{self._n()}")[0][0]
        self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'roçadeira velha', 1)", loc)
        opcoes = self._opcoes(self._pedido("GET", f"/locacoes/{loc}").corpo, "equipamento_id")
        self.assertEqual(opcoes[equip], f"{self._um('SELECT nome FROM equipamentos WHERE id=?', equip)} [Teste]")


if __name__ == "__main__":
    unittest.main()
