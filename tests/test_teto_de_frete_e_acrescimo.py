"""Testes: frete e acréscimo do contrato têm teto de R$ 1.000.000,00.

Achado da auditoria de 05/10/2026 (ACH-08): um acréscimo de 1e15 gerou um contrato de R$ 1.000.000.000.000.025,00 e uma conta a receber do
mesmo tamanho; frete e acréscimo de 20 dígitos também passaram. Preços e valores de relatório já tinham o teto de R$ 100 milhões; estes dois
campos ficaram de fora. Agora a Calculadora (criar e editar contrato) recusa frete ou acréscimo acima de R$ 1 milhão, com a mensagem de
sempre e sem gravar nada; o desconto continua limitado pelo total do contrato.

Rodar com:
    python -m unittest tests.test_teto_de_frete_e_acrescimo
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import validar_valores_do_contrato
from app.validacao import TETO_FRETE_E_ACRESCIMO
from tests.ajuda_servidor import BaseComServidor


class TestRegra(unittest.TestCase):
    def test_o_teto_e_de_um_milhao(self):
        self.assertEqual(TETO_FRETE_E_ACRESCIMO, 1_000_000)

    def test_valores_normais_passam(self):
        for acrescimo, frete in ((0, 0), (0, 40), (25.5, 0), (10, 120.5), (1_000_000, 0), (0, 1_000_000), (1_000_000, 1_000_000)):
            erro, total = validar_valores_do_contrato(100.0, 0, acrescimo, frete)
            self.assertIsNone(erro, (acrescimo, frete))
            self.assertAlmostEqual(total, 100.0 + acrescimo + frete, places=2)

    def test_acima_do_teto_e_recusado_com_o_nome_do_campo(self):
        for valor in (1_000_000.01, 1_000_001, 5_000_000, 1e15, 99999999999999999999.0, 1e30):
            erro, total = validar_valores_do_contrato(100.0, 0, valor, 0)
            self.assertIsNone(total, valor)
            self.assertTrue(erro.startswith("O acréscimo ("), erro)
            self.assertIn("passa do limite de R$ 1.000.000,00", erro)
            self.assertIn("sobrou um zero a mais", erro)
            erro, total = validar_valores_do_contrato(100.0, 0, 0, valor)
            self.assertIsNone(total, valor)
            self.assertTrue(erro.startswith("O frete ("), erro)

    def test_desconto_gigante_e_recusado_sem_erro(self):
        for valor in (1e15, 1e30):
            erro, total = validar_valores_do_contrato(100.0, valor, 0, 0, confirmou_desconto=True)
            self.assertIsNone(total, valor)
            self.assertTrue(erro.startswith("O desconto ("), erro)

    def test_numero_absurdo_aparece_sem_a_fileira_de_digitos(self):
        erro, _ = validar_valores_do_contrato(100.0, 0, 0, 1e30)
        self.assertEqual(erro, "O frete (um número enorme) passa do limite de R$ 1.000.000,00. Confira se não sobrou um zero a mais.")
        erro, _ = validar_valores_do_contrato(100.0, 0, 5_000_000.0, 0)
        self.assertEqual(erro, "O acréscimo (R$ 5.000.000,00) passa do limite de R$ 1.000.000,00. Confira se não sobrou um zero a mais.")

    def test_o_desconto_nao_tem_este_teto(self):
        erro, total = validar_valores_do_contrato(5_000_000.0, 2_000_000.0, 0, 0, confirmou_desconto=True)
        self.assertIsNone(erro)
        self.assertEqual(total, 3_000_000.0)

    def test_negativo_continua_com_a_mensagem_de_negativo(self):
        erro, _ = validar_valores_do_contrato(100.0, 0, -5, 0)
        self.assertEqual(erro, "Desconto, acréscimo e frete não podem ser negativos.")

    def test_nan_e_infinito_continuam_invalidos(self):
        for v in (float("nan"), float("inf")):
            self.assertEqual(validar_valores_do_contrato(100.0, 0, v, 0)[0], "Desconto, acréscimo e frete precisam ser valores válidos.")


class TestNoSistema(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento()

    def test_criar_contrato_com_acrescimo_ou_frete_absurdo_e_recusado(self):
        antes = self._um("SELECT COUNT(*) FROM locacoes")
        contas = self._um("SELECT COUNT(*) FROM contas_receber")
        for campo in ("acrescimo", "frete"):
            for valor in ("1000000.01", "1e15", "99999999999999999999"):
                with self.subTest(campo=campo, valor=valor):
                    r, loc = self._gerar(self.cli, [(self.eq, 10, "diaria")], **{campo: valor})
                    self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
                    self.assertIn("passa do limite de R$ 1.000.000,00", r.msg)
                    self.assertEqual(r.caminho, "/calculadora")
                    self.assertIsNone(loc)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes"), antes)
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), contas)

    def test_exatamente_o_teto_passa(self):
        r, loc = self._gerar(self.cli, [(self.eq, 10, "diaria")], frete="1000000", acrescimo="1000000")
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 2_000_050.0)
        self.assertEqual(self._um("SELECT valor FROM contas_receber WHERE locacao_id=?", loc), 2_000_050.0)

    def test_frete_e_acrescimo_normais_continuam_funcionando(self):
        r, loc = self._gerar(self.cli, [(self.eq, 10, "diaria")], frete="40", acrescimo="12.5")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), 102.5)

    def test_editar_contrato_com_acrescimo_ou_frete_absurdo_e_recusado(self):
        r, loc = self._gerar(self.cli, [(self.eq, 10, "diaria")], numero="EDIT-1")
        item = self._itens(loc)[0]
        for campo in ("acrescimo", "frete"):
            with self.subTest(campo=campo):
                dados = {"cliente_id": self.cli, "numero_contrato": "EDIT-1", "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP",
                         "data_hora_inicio": "2026-09-01T08:00", "data_hora_termino_prevista": "2026-10-01T08:00", "desconto": "0", "acrescimo": "0", "frete": "0",
                         "equipamento_id": [self.eq], "quantidade": [10], "periodo": ["diaria"], "numero_controle": [""], "item_id": [item]}
                dados[campo] = "1e15"
                r = self._pedido("POST", f"/calculadora/{loc}/editar", dados)
                self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
                self.assertIn("passa do limite de R$ 1.000.000,00", r.msg)
                self.assertEqual(self._sql("SELECT valor_total, acrescimo, frete FROM locacoes WHERE id=?", loc)[0], (50.0, 0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
