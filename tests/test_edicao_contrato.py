"""Testes da edição de contrato na Calculadora (app/routers/calculadora.py: planejar_edicao_itens).

Regras: o preço combinado no contrato é mantido nos itens que não mudaram de equipamento nem de
período; itens com movimentação em relatório (ex.: o equipamento trazido por remessa) ficam só para
leitura e nunca impedem a edição do resto do contrato. Roda sem banco — a função só decide o que
fazer, quem grava é a rota.

Rodar com:
    python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers.calculadora import planejar_edicao_itens

ROÇADEIRA = {"id": 1, "nome": "Roçadeira", "tipo_precificacao": "pacote_periodo",
             "preco_diaria": 300.0, "preco_semana": 500.0, "preco_quinzena": 700.0, "preco_mes": 900.0}
CAVALETE = {"id": 2, "nome": "Cavaletes", "tipo_precificacao": "por_peca_dia",
           "preco_diaria": 6.0, "preco_semana": 2.5, "preco_quinzena": 1.5, "preco_mes": 1.0}
EQUIPAMENTOS = {1: ROÇADEIRA, 2: CAVALETE}


def _item(item_id, equip, qtd, periodo, valor_unitario, valor_calculado=None, numero=None):
    return {"id": item_id, "equipamento_id": equip["id"], "descricao_original": equip["nome"], "quantidade": qtd,
            "periodo": periodo, "valor_unitario": valor_unitario, "valor_calculado": valor_calculado,
            "numero_controle": numero}


def _linha(item_id, equip, qtd, periodo, numero=None):
    return {"item_id": item_id, "equipamento_id": equip["id"], "quantidade": qtd, "periodo": periodo, "numero": numero}


class TestPrecoCombinado(unittest.TestCase):
    def setUp(self):
        # contrato assinado quando a roçadeira custava R$ 220/diária e o cavalete R$ 0,95/dia na quinzena;
        # o catálogo de hoje é ROÇADEIRA (R$ 300) e CAVALETE (R$ 1,50)
        self.existentes = {
            10: _item(10, ROÇADEIRA, 1, "diaria", 220.0, 220.0),
            11: _item(11, CAVALETE, 40, "quinzena", 0.95, 570.0),
        }

    def _plano(self, linhas, protegidos=()):
        erro, plano = planejar_edicao_itens(self.existentes, set(protegidos), EQUIPAMENTOS, linhas)
        self.assertIsNone(erro)
        return plano

    def test_item_que_nao_mudou_mantem_o_preco_combinado(self):
        plano = self._plano([_linha(10, ROÇADEIRA, 1, "diaria"), _linha(11, CAVALETE, 40, "quinzena")])
        campos = dict(plano["atualizar"])
        self.assertEqual(campos[10]["valor_calculado"], 220.0)   # catálogo hoje seria 300
        self.assertEqual(campos[10]["valor_unitario"], 220.0)
        self.assertTrue(campos[10]["preco_mantido"])
        self.assertEqual(campos[11]["valor_calculado"], 570.0)
        self.assertEqual(plano["subtotal"], 790.0)
        self.assertEqual((plano["inserir"], plano["remover"]), ([], []))

    def test_mudar_so_a_quantidade_mantem_o_preco_unitario(self):
        plano = self._plano([_linha(10, ROÇADEIRA, 1, "diaria"), _linha(11, CAVALETE, 50, "quinzena")])
        campos = dict(plano["atualizar"])
        self.assertEqual(campos[11]["valor_unitario"], 0.95)
        self.assertEqual(campos[11]["valor_calculado"], 712.5)   # 50 x 0,95 x 15 dias (e não 1,50 do catálogo)

    def test_mudar_o_periodo_usa_o_catalogo_de_hoje(self):
        plano = self._plano([_linha(10, ROÇADEIRA, 1, "semana"), _linha(11, CAVALETE, 40, "quinzena")])
        campos = dict(plano["atualizar"])
        self.assertEqual(campos[10]["valor_calculado"], 500.0)
        self.assertEqual(campos[10]["valor_unitario"], 500.0)
        self.assertFalse(campos[10]["preco_mantido"])

    def test_mudar_o_equipamento_usa_o_catalogo_e_o_novo_nome(self):
        plano = self._plano([_linha(10, CAVALETE, 10, "semana"), _linha(11, CAVALETE, 40, "quinzena")])
        campos = dict(plano["atualizar"])
        self.assertEqual(campos[10]["equipamento_id"], 2)
        self.assertEqual(campos[10]["descricao_original"], "Cavaletes")
        self.assertEqual(campos[10]["valor_calculado"], 175.0)   # 10 x 2,50 x 7

    def test_linha_nova_usa_o_catalogo_e_vira_insercao(self):
        plano = self._plano([_linha(10, ROÇADEIRA, 1, "diaria"), _linha(11, CAVALETE, 40, "quinzena"),
                             _linha(None, ROÇADEIRA, 2, "diaria", numero="B-9")])
        self.assertEqual(len(plano["inserir"]), 1)
        self.assertEqual(plano["inserir"][0]["valor_calculado"], 600.0)
        self.assertEqual(plano["inserir"][0]["numero_controle"], "B-9")
        self.assertEqual(plano["subtotal"], 220.0 + 570.0 + 600.0)

    def test_linha_removida_sai_do_contrato(self):
        plano = self._plano([_linha(11, CAVALETE, 40, "quinzena")])
        self.assertEqual(plano["remover"], [10])
        self.assertEqual(plano["subtotal"], 570.0)

    def test_quantidade_zero_equivale_a_remover(self):
        plano = self._plano([_linha(10, ROÇADEIRA, 0, "diaria"), _linha(11, CAVALETE, 40, "quinzena")])
        self.assertEqual(plano["remover"], [10])

    def test_item_antigo_sem_preco_gravado_usa_o_catalogo(self):
        self.existentes[10]["valor_unitario"] = None
        plano = self._plano([_linha(10, ROÇADEIRA, 1, "diaria"), _linha(11, CAVALETE, 40, "quinzena")])
        self.assertEqual(dict(plano["atualizar"])[10]["valor_calculado"], 300.0)

    def test_linha_repetida_do_mesmo_item_conta_uma_vez(self):
        plano = self._plano([_linha(11, CAVALETE, 40, "quinzena"), _linha(11, CAVALETE, 40, "quinzena")])
        self.assertEqual(len(plano["atualizar"]), 1)

    def test_item_de_outro_contrato_e_recusado(self):
        erro, plano = planejar_edicao_itens(self.existentes, set(), EQUIPAMENTOS, [_linha(999, ROÇADEIRA, 1, "diaria")])
        self.assertIn("não pertence a este contrato", erro)
        self.assertIsNone(plano)

    def test_periodo_invalido_e_recusado(self):
        erro, _ = planejar_edicao_itens(self.existentes, set(), EQUIPAMENTOS, [_linha(10, ROÇADEIRA, 1, "ano")])
        self.assertIn("Período inválido", erro)

    def test_sem_nenhum_item_e_recusado(self):
        erro, _ = planejar_edicao_itens(self.existentes, set(), EQUIPAMENTOS, [])
        self.assertEqual(erro, "Adicione ao menos um item válido.")


class TestItemProtegido(unittest.TestCase):
    """Contrato com 40 cavaletes originais + 1 roçadeira trazida por remessa (linha com quantidade 0)."""

    def setUp(self):
        self.existentes = {
            20: _item(20, CAVALETE, 40, "quinzena", 0.95, 570.0),
            21: _item(21, ROÇADEIRA, 0, "diaria", 120.0, 0.0),
        }
        self.protegidos = {20, 21}

    def test_editar_dados_do_contrato_com_a_remessa_nao_trava(self):
        # exatamente o que a tela envia: as duas linhas, a da remessa com quantidade 0
        erro, plano = planejar_edicao_itens(
            self.existentes, self.protegidos, EQUIPAMENTOS,
            [_linha(20, CAVALETE, 40, "quinzena"), _linha(21, ROÇADEIRA, 0, "diaria")])
        self.assertIsNone(erro)
        self.assertEqual(plano["remover"], [])
        self.assertEqual(plano["atualizar"] + plano["inserir"], [])
        self.assertEqual(plano["subtotal"], 570.0)

    def test_protegido_nao_muda_nem_se_a_tela_mandar_outra_coisa(self):
        erro, plano = planejar_edicao_itens(
            self.existentes, self.protegidos, EQUIPAMENTOS,
            [_linha(20, CAVALETE, 99, "mes", numero="A-1"), _linha(21, CAVALETE, 5, "semana")])
        self.assertIsNone(erro)
        self.assertEqual(plano["atualizar"], [])          # quantidade/período/equipamento ignorados
        self.assertEqual(plano["numeros"], {20: "A-1", 21: None})   # só o número de controle passa
        self.assertEqual(plano["subtotal"], 570.0)

    def test_protegido_nunca_e_removido_mesmo_se_a_tela_nao_enviar(self):
        erro, plano = planejar_edicao_itens(self.existentes, self.protegidos, EQUIPAMENTOS, [])
        self.assertIsNone(erro)
        self.assertEqual(plano["remover"], [])
        self.assertEqual(plano["subtotal"], 570.0)

    def test_protegido_convive_com_itens_novos_e_removidos(self):
        existentes = dict(self.existentes)
        existentes[22] = _item(22, ROÇADEIRA, 1, "diaria", 220.0, 220.0)
        erro, plano = planejar_edicao_itens(
            existentes, self.protegidos, EQUIPAMENTOS,
            [_linha(20, CAVALETE, 40, "quinzena"), _linha(21, ROÇADEIRA, 0, "diaria"), _linha(None, CAVALETE, 5, "diaria")])
        self.assertIsNone(erro)
        self.assertEqual(plano["remover"], [22])          # o item comum que sumiu da tela sai
        self.assertEqual(len(plano["inserir"]), 1)
        self.assertEqual(plano["subtotal"], 570.0 + 5 * 6.0 * 1)

    def test_item_sem_equipamento_no_catalogo_tambem_e_preservado(self):
        # equipamento apagado do catálogo: a linha não pode "cair" em outro equipamento
        existentes = {30: {"id": 30, "equipamento_id": None, "descricao_original": "Item antigo", "quantidade": 2,
                           "periodo": "diaria", "valor_unitario": 50.0, "valor_calculado": 100.0, "numero_controle": None}}
        erro, plano = planejar_edicao_itens(existentes, {30}, EQUIPAMENTOS,
                                            [{"item_id": 30, "equipamento_id": 1, "quantidade": 9, "periodo": "mes", "numero": None}])
        self.assertIsNone(erro)
        self.assertEqual((plano["atualizar"], plano["remover"], plano["subtotal"]), ([], [], 100.0))


if __name__ == "__main__":
    unittest.main()
