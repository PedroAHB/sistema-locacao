"""Testes: linha de item com dado ruim recusa o contrato (ACH-22) e conta nova só com cliente/fornecedor que existe (ACH-12).

Achados da auditoria de 05/10/2026:
- ACH-22: na Calculadora, período "abc" criava o contrato com o item a R$ 0,00 e respondia "sucesso"; quantidade negativa sumia em silêncio. Decisão do
  usuário: uma linha com equipamento e quantidade negativa ou período inválido RECUSA o contrato todo, dizendo qual é; linhas em branco (equipamento que
  não existe, quantidade zero) continuam ignoradas.
- ACH-12: conta a pagar com fornecedor "abc", "0", "1,5" ou que não existe, e conta a receber com cliente 0, davam erro 500. Decisão do usuário: só conferir
  que o cadastro existe (um cliente ou fornecedor inativo continua podendo ter conta lançada); sem fornecedor continua valendo.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_itens_e_contas_com_dado_invalido
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

GIGANTE = "99999999999999999999"


class TestItemComDadoRuim(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.a = self._equipamento(nome=f"Cavalete {self._n()}")
        self.b = self._equipamento(nome=f"Roçadeira {self._n()}")

    def _gerar_itens(self, itens, numero=None):
        numero = numero or f"I-{self._n()}"
        r, loc = self._gerar(self.cli, itens, numero=numero)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE numero_contrato=?", numero), 0 if loc is None else 1)
        return r, loc

    def test_periodo_invalido_recusa_o_contrato_e_nomeia_o_item(self):
        r, loc = self._gerar_itens([(self.a, 3, "abc")])
        self.assertEqual((r.status, r.tipo, r.caminho, loc), (303, "danger", "/calculadora", None))
        self.assertIn('O item "Cavalete', r.msg)
        self.assertIn("período inválido", r.msg)

    def test_uma_linha_ruim_entre_duas_boas_recusa_tudo(self):
        r, loc = self._gerar_itens([(self.a, 3, "diaria"), (self.b, 2, "abc")])
        self.assertEqual((r.tipo, loc), ("danger", None))
        self.assertIn('O item "Roçadeira', r.msg)

    def test_quantidade_negativa_recusa_o_contrato(self):
        r, loc = self._gerar_itens([(self.a, -1, "diaria"), (self.b, 1, "diaria")])
        self.assertEqual((r.tipo, loc), ("danger", None))
        self.assertIn('O item "Cavalete', r.msg)
        self.assertIn("quantidade -1", r.msg)
        self.assertIn("número inteiro de 1 em diante", r.msg)

    def test_quantidade_zero_e_linha_em_branco_e_ignorada(self):
        r, loc = self._gerar_itens([(self.a, 0, "diaria"), (self.b, 2, "diaria")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(len(self._itens(loc)), 1)

    def test_equipamento_que_nao_existe_e_linha_em_branco(self):
        r, loc = self._gerar_itens([(999999, 5, "abc"), (self.b, 2, "diaria")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(len(self._itens(loc)), 1)

    def test_so_linhas_em_branco_diz_para_adicionar_um_item(self):
        r, loc = self._gerar_itens([(self.a, 0, "diaria")])
        self.assertEqual((r.tipo, r.msg, loc), ("danger", "Adicione ao menos um item válido.", None))

    def test_todos_os_periodos_da_lista_continuam_valendo(self):
        for periodo in ("diaria", "semana", "quinzena", "mes"):
            with self.subTest(periodo=periodo):
                r, loc = self._gerar_itens([(self.a, 1, periodo)])
                self.assertEqual(r.tipo, "success", r.msg)

    def test_editar_contrato_com_quantidade_negativa_ou_periodo_ruim(self):
        r, loc = self._gerar(self.cli, [(self.a, 2, "diaria")], numero="ED-I1")
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, self.cli, "ED-I1", [(item, self.a, -3, "diaria")])
        self.assertEqual(r.tipo, "danger")
        self.assertIn('O item "Cavalete', r.msg)
        self.assertIn("quantidade -3", r.msg)
        r = self._editar_contrato(loc, self.cli, "ED-I1", [(item, self.a, 2, "abc")])
        self.assertEqual((r.tipo, r.msg), ("danger", "Período inválido em um dos itens."))
        self.assertEqual(len(self._itens(loc)), 1)                              # nada mudou
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE id=?", item), 2)

    def test_editar_contrato_continua_funcionando_com_dados_bons(self):
        r, loc = self._gerar(self.cli, [(self.a, 2, "diaria")], numero="ED-I2")
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, self.cli, "ED-I2", [(item, self.a, 5, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE id=?", item), 5)


class TestContaComCadastroQueNaoExiste(BaseComServidor):
    def _pagar(self, fornecedor_id):
        return self._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": fornecedor_id, "descricao": "peça", "valor": "10", "vencimento": "2026-10-30", "categoria": ""})

    def _receber(self, cliente_id):
        return self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": cliente_id, "descricao": "avulsa", "valor": "10", "vencimento": "2026-10-30",
                                                                 "forma_pagamento": "", "locacao_id": ""})

    def _fornecedor(self, ativo=1):
        return self._sql("INSERT INTO fornecedores (razao_social, ativo) VALUES (?, ?) RETURNING id", f"Forn {self._n()}", ativo)[0][0]

    def test_fornecedor_que_nao_existe_ou_nao_e_numero_e_recusado(self):
        antes = self._um("SELECT COUNT(*) FROM contas_pagar")
        for ruim in ("abc", "0", "-1", "1,5", "1e15", "999999", GIGANTE, "NaN", " 7 7 "):
            with self.subTest(fornecedor=ruim):
                r = self._pagar(ruim)
                self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", "/financeiro"), r.msg)
                self.assertTrue("Fornecedor não encontrado" in r.msg or "precisa ser um número inteiro" in r.msg, r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_pagar"), antes)

    def test_fornecedor_que_existe_continua_passando(self):
        r = self._pagar(str(self._fornecedor()))
        self.assertEqual((r.tipo, r.msg), ("success", "Conta a pagar lançada."))

    def test_fornecedor_inativo_tambem_passa(self):
        forn = self._fornecedor(ativo=0)
        r = self._pagar(str(forn))
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT fornecedor_id FROM contas_pagar ORDER BY id DESC LIMIT 1"), forn)

    def test_sem_fornecedor_continua_valendo(self):
        r = self._pagar("")
        self.assertEqual(r.tipo, "success", r.msg)

    def test_cliente_que_nao_existe_e_recusado(self):
        antes = self._um("SELECT COUNT(*) FROM contas_receber")
        for ruim in ("0", "-1", "999999", GIGANTE):
            with self.subTest(cliente=ruim):
                r = self._receber(ruim)
                if ruim == "-1":                       # (não é só dígitos: cai na mensagem de "escolha o cliente")
                    self.assertEqual((r.tipo, r.msg), ("danger", "Escolha o cliente da conta a receber."))
                else:
                    self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", "/financeiro"), r.msg)
                    self.assertIn("Cliente não encontrado", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), antes)

    def test_cliente_que_existe_e_cliente_inativo_passam(self):
        cli = self._cliente()
        self.assertEqual(self._receber(str(cli)).tipo, "success")
        self._sql("UPDATE clientes SET ativo=0 WHERE id=?", cli)
        r = self._receber(str(cli))
        self.assertEqual((r.tipo, r.msg), ("success", "Conta a receber lançada."))

    def test_o_banco_continua_livre_depois_das_recusas(self):
        self._pagar("abc")
        self._receber("0")
        r = self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "10", "data": "2026-09-30"})
        self.assertEqual(r.tipo, "success")


if __name__ == "__main__":
    unittest.main()
