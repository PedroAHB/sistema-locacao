"""Testes: tetos para valores absurdos de manutenção, datas de 2000 a 2100, quantidade de OS e status de contrato inválidos recusados com mensagem.

Achado ACH-18 da auditoria de 05/10/2026: horímetro de 1e15 h (cadastro de unidade, atualização, leitura, correção, conclusão de OS) e intervalos de
plano de 1e15 h passavam; ano 2200 passava em OS e na data limite do plano; a quantidade de OS inválida ("abc", -1, 1e15) virava 1 e respondia
"Ordem de serviço aberta"; o status de contrato "abc" respondia "Situação atualizada" sem mudar nada. Decisão do usuário (tetos APERTADOS): horímetro até
200.000 h; planos até 20.000 h, 60 meses e 1.825 dias (os avisos seguem os mesmos tetos); datas entre 2000 e 2100.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_tetos_e_valores_de_manutencao
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.manutencao import data_valida
from app.validacao import LIMITE_HORIMETRO, validar_horimetro
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def _unidade(self, horimetro=True, inicial=""):
        """Equipamento novo com uma unidade (controle de horímetro ligado, por padrão). Devolve (equipamento, unidade)."""
        equip = self._equipamento()
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {
            "patrimonio": f"P-{self._n()}", "observacoes": "", "horimetro_ativo": "1" if horimetro else "", "horimetro_inicial": inicial})
        assert r.tipo == "success", r.msg
        return equip, self._um("SELECT id FROM equipamento_unidades WHERE equipamento_id=?", equip)

    def _leitura(self, unidade, valor, **extra):
        dados = {"leitura": valor, "data_leitura": "", "responsavel": "", "observacoes": "", "confirmar_leitura": "1"}
        dados.update(extra)
        return self._pedido("POST", f"/manutencao/unidades/{unidade}/leitura", dados)

    def recusa(self, r, trecho):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)


class TestHorimetro(_Base):
    def test_limite_e_200_mil_horas(self):
        self.assertEqual(LIMITE_HORIMETRO, 200_000)

    def test_funcao_validar_horimetro(self):
        self.assertIsNone(validar_horimetro(None))
        self.assertIsNone(validar_horimetro(200_000))
        self.assertEqual(validar_horimetro(200_000.1), "A leitura do horímetro (200.000,1 h) passa do limite de 200.000 h. Confira se não sobrou algum zero.")
        self.assertIn("passa do limite", validar_horimetro(float("inf")))

    def test_leitura_acima_do_teto_e_recusada_e_nada_grava(self):
        _, un = self._unidade()
        self.recusa(self._leitura(un, "200001"), "passa do limite de 200.000 h")
        self.recusa(self._leitura(un, "1e15"), "passa do limite")
        self.assertEqual(self._um("SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id=?", un), 0)

    def test_leitura_no_teto_passa(self):
        _, un = self._unidade()
        r = self._leitura(un, "200000")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", un), 200000.0)

    def test_atualizacao_rapida_pela_ficha_do_equipamento(self):
        equip, un = self._unidade()
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/{un}/horimetro", {"horimetro_atual": "1e15", "confirmar_leitura": "1"})
        self.recusa(r, "passa do limite")

    def test_horimetro_inicial_no_cadastro_da_unidade(self):
        equip = self._equipamento()
        r = self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": f"P-{self._n()}", "observacoes": "", "horimetro_ativo": "1", "horimetro_inicial": "1e15"})
        self.recusa(r, "passa do limite")
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE equipamento_id=?", equip), 0)      # a unidade nem ficou criada

    def test_correcao_da_ultima_leitura(self):
        _, un = self._unidade()
        self._leitura(un, "100")
        r = self._pedido("POST", f"/manutencao/unidades/{un}/leitura/corrigir", {"leitura": "200001", "confirmar_leitura": "1"})
        self.recusa(r, "passa do limite")
        self.assertEqual(self._um("SELECT horimetro_atual FROM equipamento_unidades WHERE id=?", un), 100.0)

    def test_leitura_ao_concluir_a_os(self):
        equip, un = self._unidade()
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": equip, "unidade_id": un, "tipo": "corretiva", "problema": "teste", "quantidade": "1"})
        self.assertEqual(r.tipo, "success", r.msg)
        os_id = int(r.caminho.rsplit("/", 1)[1])
        r = self._pedido("POST", f"/manutencao/os/{os_id}/concluir", {"servico_realizado": "feito", "data_conclusao": "", "horimetro_conclusao": "1e15", "nota": "", "confirmar_leitura": "1"})
        self.recusa(r, "passa do limite")


class TestPlanos(_Base):
    def _plano(self, unidade_de, **extra):
        equip, un = unidade_de
        dados = {"equipamento_id": equip, "unidade_id": un, "nome": "Troca de óleo", "intervalo_horas": "", "intervalo_meses": "", "data_limite": "",
                 "base_horimetro": "", "base_data": "", "aviso_horas": "", "aviso_dias": "", "observacoes": "", "intervalo_dias_campo": ""}
        dados.update(extra)
        return self._pedido("POST", "/manutencao/planos/novo", dados)

    def test_intervalo_em_horas(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_horas="20001"), "O intervalo em horas passa do limite de 20.000 h")
        self.assertEqual(self._plano(u, intervalo_horas="20000").tipo, "success")

    def test_intervalo_em_meses(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_meses="61"), "O intervalo em meses passa do limite de 60 meses")
        self.assertEqual(self._plano(u, intervalo_meses="60").tipo, "success")

    def test_intervalo_em_dias_em_campo(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_dias_campo="1826"), "dias em campo passa do limite de 1.825 dias")
        self.assertEqual(self._plano(u, intervalo_dias_campo="1825").tipo, "success")

    def test_avisos(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_meses="6", aviso_dias="1826"), "O aviso em dias passa do limite de 1.825 dias")
        self.recusa(self._plano(u, intervalo_horas="100", aviso_horas="20001"), "O aviso em horas passa do limite de 20.000 h")
        self.assertEqual(self._plano(u, intervalo_meses="6", aviso_dias="1825").tipo, "success")

    def test_horimetro_da_ultima_manutencao(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_horas="100", base_horimetro="200001"), "O horímetro da última manutenção (200.001,0 h) passa do limite de 200.000 h")

    def test_data_limite_em_2200_e_recusada(self):
        u = self._unidade(horimetro=False)
        self.recusa(self._plano(u, data_limite="2200-01-01"), "Data limite inválida")
        self.assertEqual(self._plano(u, data_limite="2100-12-31").tipo, "success")

    def test_nome_e_observacoes_do_plano(self):
        u = self._unidade()
        self.recusa(self._plano(u, intervalo_meses="6", nome="x" * 121), "o máximo é 120")
        self.recusa(self._plano(u, intervalo_meses="6", observacoes="x" * 501), "o máximo é 500")

    def test_editar_plano_tambem_tem_teto(self):
        u = self._unidade()
        self._plano(u, intervalo_meses="6", nome="Para editar")
        pid = self._um("SELECT id FROM manutencao_planos WHERE nome='Para editar'")
        r = self._pedido("POST", f"/manutencao/planos/{pid}/editar", {"nome": "Para editar", "intervalo_horas": "", "intervalo_meses": "9999", "data_limite": "", "base_horimetro": "",
                                                                      "base_data": "", "aviso_horas": "", "aviso_dias": "", "observacoes": "", "intervalo_dias_campo": ""})
        self.recusa(r, "passa do limite de 60 meses")


class TestDatasEOrdemDeServico(_Base):
    def _os(self, equip, **extra):
        dados = {"equipamento_id": equip, "tipo": "corretiva", "problema": "quebrou", "quantidade": "1", "data_abertura": ""}
        dados.update(extra)
        return self._pedido("POST", "/manutencao/os/nova", dados)

    def test_data_valida_so_de_2000_a_2100(self):
        for ok in ("2000-01-01", "2026-10-05", "2100-12-31"):
            self.assertTrue(data_valida(ok), ok)
        for ruim in ("1999-12-31", "2101-01-01", "2200-01-01", "2026-02-30", "abc", "", None):
            self.assertFalse(data_valida(ruim), ruim)

    def test_os_com_data_de_abertura_em_2200(self):
        equip = self._equipamento()
        self.recusa(self._os(equip, data_abertura="2200-01-01"), "Data de abertura inválida")
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_os WHERE equipamento_id=?", equip), 0)

    def test_os_com_data_prevista_em_2200(self):
        equip = self._equipamento()
        self.recusa(self._os(equip, data_abertura="2026-10-01", data_prevista="2200-01-01"), "Data prevista inválida")

    def test_quantidade_invalida_numa_os_de_equipamento(self):
        equip = self._equipamento()
        for ruim in ("abc", "-1", "0", "1e15", "2.5"):
            with self.subTest(quantidade=ruim):
                r = self._os(equip, quantidade=ruim)
                self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.recusa(self._os(equip, quantidade="1000001"), "passa do limite de 1.000.000")
        self.assertEqual(self._os(equip, quantidade="3").tipo, "success")

    def test_quantidade_invalida_numa_os_de_unidade_nao_vira_1_em_silencio(self):
        equip, un = self._unidade()
        for ruim in ("abc", "-1", "1e15"):
            with self.subTest(quantidade=ruim):
                r = self._os(equip, unidade_id=un, quantidade=ruim)
                self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_os WHERE equipamento_id=?", equip), 0)
        self.assertEqual(self._os(equip, unidade_id=un, quantidade="1").tipo, "success")
        self.assertEqual(self._os(equip, unidade_id=un, quantidade="").tipo, "success")     # o campo em branco continua valendo como 1

    def test_textos_da_os(self):
        equip = self._equipamento()
        self.recusa(self._os(equip, problema="x" * 501), "o máximo é 500")
        self.recusa(self._os(equip, causa="x" * 501), "o máximo é 500")
        self.recusa(self._os(equip, responsavel="x" * 121), "o máximo é 120")
        self.assertEqual(self._os(equip, problema="x" * 500, causa="x" * 500, responsavel="x" * 120).tipo, "success")

    def test_editar_concluir_status_e_custo_da_os(self):
        equip = self._equipamento()
        r = self._os(equip)
        os_id = int(r.caminho.rsplit("/", 1)[1])
        r = self._pedido("POST", f"/manutencao/os/{os_id}/editar", {"prioridade": "alta", "problema": "x" * 501, "causa": "", "servico_realizado": "", "pecas_utilizadas": "",
                                                                   "responsavel": "", "fornecedor_id": "", "data_prevista": "", "observacoes": ""})
        self.recusa(r, "o máximo é 500")
        r = self._pedido("POST", f"/manutencao/os/{os_id}/custos", {"categoria": "pecas", "valor": "10", "descricao": "x" * 121, "gerar_conta": "", "fornecedor_id": "", "vencimento": ""})
        self.recusa(r, "o máximo é 120")
        r = self._pedido("POST", f"/manutencao/os/{os_id}/status", {"novo_status": "em_analise", "nota": "x" * 501})
        self.recusa(r, "o máximo é 500")
        r = self._pedido("POST", f"/manutencao/os/{os_id}/concluir", {"servico_realizado": "x" * 501, "data_conclusao": "", "horimetro_conclusao": "", "nota": "", "confirmar_leitura": ""})
        self.recusa(r, "o máximo é 500")


class TestStatusDoContrato(_Base):
    def _contrato(self, **extra):
        cli, equip = self._cliente(), self._equipamento()
        return self._gerar(cli, [(equip, 1, "diaria")], **extra)[1]

    def test_status_de_pagamento_que_nao_existe_e_recusado(self):
        loc = self._contrato()
        for ruim in ("abc", "perda", "PAGO"):
            with self.subTest(status=ruim):
                r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": ruim, "status_operacional": "aberto"})
                self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", f"/locacoes/{loc}"))
                self.assertIn("Situação de pagamento inválida", r.msg)

    def test_status_operacional_que_nao_existe_e_recusado(self):
        loc = self._contrato()
        r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "cortesia", "status_operacional": "zzz"})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("Situação do contrato inválida", r.msg)
        self.assertEqual(self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), "pendente")           # nada mudou

    def test_as_opcoes_da_lista_continuam_valendo(self):
        loc = self._contrato()
        for bom in ("cortesia", "nao_aplicavel", "nao_recebido", "pendente"):
            with self.subTest(status=bom):
                r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": bom, "status_operacional": "aberto"})
                self.assertIn(r.tipo, ("success", "warning"), r.msg)                       # (warning: o cliente ficou com restrição de "não recebido")
                self.assertTrue(r.msg.startswith("Situação atualizada."), r.msg)


if __name__ == "__main__":
    unittest.main()
