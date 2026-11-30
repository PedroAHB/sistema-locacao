"""Testes: limites de tamanho dos textos livres e UF só com as 27 siglas (app/validacao.py: validar_textos, validar_uf).

Achados ACH-17 e ACH-18 da auditoria de 05/10/2026: 129 campos de texto em 38 rotas aceitavam 3.000 caracteres (contas, caixa, OS, relatórios, planos,
unidades, dados da empresa, números de contrato...) e a UF aceitava "ZZZZZZ". Decisões do usuário: os mesmos níveis de hoje — títulos e descrições 120,
endereços e motivos 200, observações e textos longos 500, códigos (contrato, relatório, patrimônio, controle) 40, telefone e CNPJ da empresa 30 — e só as
27 siglas oficiais de estado (minúscula vira maiúscula; em branco continua valendo). Acima do limite a gravação é recusada com a mensagem, nada é cortado.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_limites_de_texto_e_uf
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import UFS, validar_textos, validar_uf
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_cliente import dados_do_cliente


def x(n):
    return "x" * n


class _Base(BaseComServidor):
    def recusa(self, r, limite, rotulo=""):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(f"o máximo é {limite}", r.msg)
        if rotulo:
            self.assertIn(rotulo, r.msg)

    def passa(self, r):
        self.assertEqual((r.status, r.tipo in ("success", "warning")), (303, True), r.msg)


class TestFuncoes(unittest.TestCase):
    def test_validar_textos_devolve_o_primeiro_erro(self):
        self.assertIsNone(validar_textos(("A", "ok", 5), ("B", "", 5), ("C", None, 5)))
        self.assertIn("A descrição está com 6 caracteres; o máximo é 5", validar_textos(("A descrição", "123456", 5), ("B", "1234567", 5)))
        self.assertIn("B está com 7", validar_textos(("A", "123", 5), ("B", "1234567", 5)))

    def test_o_limite_vale_para_o_texto_sem_espacos_nas_pontas(self):
        self.assertIsNone(validar_textos(("A", "  12345  ", 5)))
        self.assertIsNotNone(validar_textos(("A", "123456", 5)))

    def test_uf(self):
        self.assertEqual(len(UFS), 27)
        self.assertEqual(validar_uf("sp"), (None, "SP"))
        self.assertEqual(validar_uf(" sp "), (None, "SP"))
        self.assertEqual(validar_uf(""), (None, ""))
        self.assertEqual(validar_uf(None), (None, ""))
        for ruim in ("ZZ", "ZZZZZZ", "M", "12", "M G", "MGG"):
            erro, uf = validar_uf(ruim)
            self.assertIsNone(uf, ruim)
            self.assertIn("não é uma sigla de estado", erro)
            self.assertIn("por exemplo SP", erro)


class TestFinanceiro(_Base):
    def _receber(self, **extra):
        dados = {"cliente_id": self._cliente(), "descricao": "ok", "valor": "10", "vencimento": "2026-10-30", "forma_pagamento": "", "locacao_id": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/receber/novo", dados)

    def _pagar(self, **extra):
        dados = {"fornecedor_id": "", "descricao": "ok", "valor": "10", "vencimento": "2026-10-30", "categoria": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/pagar/novo", dados)

    def _caixa(self, **extra):
        dados = {"tipo": "entrada", "valor": "10", "data": "2026-09-30", "categoria": "", "descricao": ""}
        dados.update(extra)
        return self._pedido("POST", "/financeiro/movimentacao/novo", dados)

    def test_descricao_da_conta_a_receber(self):
        self.recusa(self._receber(descricao=x(121)), 120, "A descrição")
        self.passa(self._receber(descricao=x(120)))

    def test_descricao_e_categoria_da_conta_a_pagar(self):
        self.recusa(self._pagar(descricao=x(121)), 120, "A descrição")
        self.recusa(self._pagar(categoria=x(121)), 120, "A categoria")
        self.passa(self._pagar(descricao=x(120), categoria=x(120)))

    def test_descricao_e_categoria_do_caixa(self):
        self.recusa(self._caixa(descricao=x(121)), 120, "A descrição")
        self.recusa(self._caixa(categoria=x(121)), 120, "A categoria")
        self.passa(self._caixa(descricao=x(120), categoria=x(120)))

    def test_nada_e_gravado_quando_recusa(self):
        antes = self._um("SELECT COUNT(*) FROM contas_receber")
        self._receber(descricao=x(500))
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber"), antes)

    def test_editar_conta_e_responsavel_do_pagamento(self):
        self._receber(descricao="para editar")
        conta = self._um("SELECT id FROM contas_receber WHERE descricao='para editar'")
        r = self._pedido("POST", f"/financeiro/receber/{conta}/editar", {"descricao": x(121), "valor": "10", "vencimento": "2026-10-30", "forma_pagamento": ""})
        self.recusa(r, 120, "A descrição")
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "1", "forma_pagamento": "PIX", "responsavel": x(121), "data_hora": ""})
        self.recusa(r, 120, "quem pagou")
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "1", "forma_pagamento": "PIX", "responsavel": x(120), "data_hora": ""})
        self.passa(r)

    def test_editar_lancamento_do_caixa(self):
        self._caixa(descricao="para editar o caixa")
        lanc = self._um("SELECT id FROM movimentacoes WHERE descricao='para editar o caixa'")
        r = self._pedido("POST", f"/financeiro/movimentacao/{lanc}/editar", {
            "tipo": "entrada", "valor": "10", "data": "2026-09-30", "categoria": "", "descricao": x(121), "forma_pagamento": "", "responsavel": "", "motivo": "teste de limite"})
        self.recusa(r, 120, "A descrição")


class TestCadastros(_Base):
    def test_dados_da_empresa(self):
        base = {"empresa_nome": "Empresa", "empresa_endereco": "Rua", "empresa_telefone": "19 99999-0000", "empresa_cnpj": "12.345.678/0001-90"}
        for campo, limite in (("empresa_nome", 120), ("empresa_endereco", 200), ("empresa_telefone", 30), ("empresa_cnpj", 30)):
            with self.subTest(campo=campo):
                self.recusa(self._pedido("POST", "/config/empresa", {**base, campo: x(limite + 1)}), limite)
                self.passa(self._pedido("POST", "/config/empresa", {**base, campo: x(limite)}))

    def test_unidade_patrimonio_e_observacoes(self):
        equip = self._equipamento()
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": x(41), "observacoes": ""}), 40, "patrimônio")
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": "P-1", "observacoes": x(501)}), 500, "observações")
        self.passa(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": x(40), "observacoes": x(500)}))
        unidade = self._um("SELECT id FROM equipamento_unidades WHERE equipamento_id=?", equip)
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/{unidade}/editar", {"patrimonio": x(41), "observacoes": ""}), 40)

    def test_categoria_e_unidade_de_medida_do_equipamento(self):
        base = {"nome": f"Equip {self._n()}", "categoria": "Teste", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade",
                "preco_diaria": "1", "preco_semana": "1", "preco_quinzena": "1", "preco_mes": "1", "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}
        self.recusa(self._pedido("POST", "/equipamentos/novo", {**base, "categoria": x(121)}), 120, "A categoria")
        self.recusa(self._pedido("POST", "/equipamentos/novo", {**base, "unidade": x(31)}), 30, "A unidade de medida")
        self.passa(self._pedido("POST", "/equipamentos/novo", {**base, "categoria": x(120), "unidade": x(30)}))

    def test_categoria_do_fornecedor(self):
        base = {"razao_social": f"Forn {self._n()}", "nome_fantasia": "", "cnpj_cpf": "", "telefone": "", "email": "", "endereco": "", "categoria": "", "observacoes": ""}
        self.recusa(self._pedido("POST", "/fornecedores/novo", {**base, "categoria": x(121)}), 120, "A categoria")
        self.passa(self._pedido("POST", "/fornecedores/novo", {**base, "categoria": x(120)}))

    def test_nome_de_quem_atende_o_telefone(self):
        cli = self._cliente()
        r = self._pedido("POST", f"/clientes/{cli}/telefone", {"telefone": "(19) 99999-0000", "pessoa": x(121)})
        self.recusa(r, 120, "O nome de quem atende")
        self.passa(self._pedido("POST", f"/clientes/{cli}/telefone", {"telefone": "(19) 99999-0000", "pessoa": x(120)}))

    def test_numero_original_do_contrato_migrado(self):
        loc = self._sql("INSERT INTO locacoes (numero_original, origem) VALUES ('A-1', 'migrado') RETURNING id")[0][0]
        self.recusa(self._pedido("POST", f"/locacoes/{loc}/numero_original", {"numero_original": x(41)}), 40, "O número")
        self.passa(self._pedido("POST", f"/locacoes/{loc}/numero_original", {"numero_original": x(40)}))


class TestUf(_Base):
    def _cliente_novo(self, uf):
        return self._pedido("POST", "/clientes/novo", dados_do_cliente(f"Cli {self._n()}", cidade="", uf=uf,
                                                       telefone="", observacoes="", cep="", inscricao_identidade=""))

    def test_cliente_com_uf_invalida_e_recusado(self):
        for ruim in ("ZZ", "ZZZZZZ", "12", "M"):
            with self.subTest(uf=ruim):
                r = self._cliente_novo(ruim)
                self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", "/clientes/novo"))
                self.assertIn("não é uma sigla de estado", r.msg)

    def test_cliente_uf_em_minuscula_e_guardada_em_maiuscula(self):
        r = self._cliente_novo("sp")
        self.assertEqual(r.tipo, "success", r.msg)
        cli = int(r.caminho.rsplit("/", 1)[1])
        self.assertEqual(self._um("SELECT uf FROM clientes WHERE id=?", cli), "SP")

    def test_cliente_sem_uf_continua_valendo(self):
        r = self._cliente_novo("")
        self.assertEqual(r.tipo, "success", r.msg)

    def test_editar_cliente_com_uf_invalida(self):
        cli = self._cliente(f"Cli {self._n()}")
        r = self._pedido("POST", f"/clientes/{cli}/editar", {"nome": "Novo nome", "tipo_pessoa": "PF", "cpf_cnpj": "", "endereco": "", "cidade": "", "uf": "ZZZZZZ",
                                                              "observacoes": "", "cep": "", "inscricao_identidade": ""})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("não é uma sigla de estado", r.msg)


class TestCalculadora(_Base):
    def _gerar_com(self, **extra):
        cli, equip = self._cliente(), self._equipamento()
        return self._gerar(cli, [(equip, 1, "diaria")], **extra)

    def test_textos_do_contrato(self):
        for campo, limite in (("numero_contrato", 40), ("obra_rua", 200), ("obra_bairro", 120), ("obra_cidade", 120), ("excecao_motivo", 200)):
            with self.subTest(campo=campo):
                extra = {campo: x(limite + 1)}
                if campo == "numero_contrato":
                    extra = {"numero": x(41)}
                r, loc = self._gerar_com(**extra)
                self.recusa(r, limite)
                self.assertIsNone(loc)

    def test_numero_de_controle_do_item(self):
        cli, equip = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(equip, 1, "diaria")], numero_controle=[x(41)])
        self.recusa(r, 40, "número de controle")
        self.assertIsNone(loc)

    def test_no_limite_passa(self):
        r, loc = self._gerar_com(numero=x(40), obra_rua=x(200), obra_bairro=x(120), obra_cidade=x(120))
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIsNotNone(loc)

    def test_uf_da_obra(self):
        r, loc = self._gerar_com(obra_rua="Rua A", obra_cidade="Campinas", obra_uf="ZZZZZZ")
        self.assertEqual((r.tipo, loc), ("danger", None))
        self.assertIn("A UF da obra", r.msg)
        r, loc = self._gerar_com(obra_rua="Rua A", obra_cidade="Campinas", obra_uf="sp")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertTrue(self._um("SELECT endereco_evento FROM locacoes WHERE id=?", loc).endswith("Campinas/SP"))

    def test_editar_contrato_tambem_confere(self):
        cli, equip = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(equip, 1, "diaria")], numero="ED-1")
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, cli, "ED-1", [(item, equip, 1, "diaria")], obra_rua=x(201))
        self.recusa(r, 200)
        r = self._editar_contrato(loc, cli, "ED-1", [(item, equip, 1, "diaria")], obra_uf="ZZZZZZ")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("A UF da obra", r.msg)


class TestRelatorios(_Base):
    def _contrato(self):
        cli, equip = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(equip, 5, "diaria")])
        return loc, self._itens(loc)[0]

    def test_textos_do_relatorio(self):
        loc, item = self._contrato()
        for campo, limite in (("responsavel_recebimento", 120), ("condicao_equipamentos", 500), ("observacoes", 500), ("motivo", 200)):
            with self.subTest(campo=campo):
                r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", [(item, 1)], **{campo: x(limite + 1)})
                self.recusa(r, limite)
        r = self._relatorio(loc, "devolucao_parcial", x(41), "2026-09-05T10:00", [(item, 1)])
        self.recusa(r, 40, "O número do relatório")
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc), 0)

    def test_codigos_por_item_do_relatorio(self):
        loc, item = self._contrato()
        r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", [(item, 1)], patrimonio_retirado=[x(41)])
        self.recusa(r, 40, "patrimônio retirado")

    def test_no_limite_o_relatorio_passa(self):
        loc, item = self._contrato()
        r = self._relatorio(loc, "devolucao_parcial", x(40), "2026-09-05T10:00", [(item, 1)], observacoes=x(500), motivo=x(200))
        self.passa(r)

    def test_editar_relatorio_tambem_confere(self):
        loc, item = self._contrato()
        self._relatorio(loc, "devolucao_parcial", "R-ED", "2026-09-05T10:00", [(item, 1)])
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero='R-ED'")
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", "R-ED", "2026-09-05T10:00", [(item, 1)], observacoes=x(501))
        self.recusa(r, 500)


if __name__ == "__main__":
    unittest.main()
