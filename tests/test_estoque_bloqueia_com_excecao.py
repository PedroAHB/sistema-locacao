"""Testes: contrato, remessa e troca acima do estoque livre são bloqueados no servidor, com exceção confirmada (app/utils/: validar_estoque).

Achado ACH-15 da auditoria de 05/10/2026: com 200 cavaletes cadastrados (e 40 já alugados), contratos de 201 e dois de 150 eram aceitos — a Calculadora só
avisava em JavaScript. Decisão do usuário: BLOQUEAR, com exceção confirmada = a caixa "Confirmo que passa do estoque" marcada E um motivo escrito
(pelo menos 5 letras), registrado na Atividade (quem, onde, quanto e por quê). Vale em contrato novo, contrato editado (só o AUMENTO de peças), remessa e
troca (novas ou corrigidas). Livre = quantidade total (a cadastrada, ou o número de unidades ativas) menos o que está com clientes em contratos abertos
e o que está em manutenção. Equipamento sem quantidade total nem unidades não tem o que comparar e segue livre, como sempre.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_estoque_bloqueia_com_excecao
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_js import ler_tela

from app.utils import MOTIVO_MINIMO_EXCECAO
from tests.ajuda_servidor import BaseComServidor

CONFIRMA = {"confirmar_estoque": "1", "motivo_estoque": "cliente retira o resto na semana que vem"}


class _Base(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento(nome=f"Cavalete {self._n()}")
        self._sql("UPDATE equipamentos SET quantidade_total=10 WHERE id=?", self.eq)

    def _contrato(self, qtd, equip=None, numero=None, **extra):
        return self._gerar(self.cli, [(equip or self.eq, qtd, "diaria")], numero=numero or f"E-{self._n()}", **extra)

    def _total(self, equip, n):
        self._sql("UPDATE equipamentos SET quantidade_total=? WHERE id=?", n, equip)

    def recusa(self, r, trecho="Passa do estoque"):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)

    def passa(self, r):
        self.assertEqual((r.status, r.tipo in ("success", "warning")), (303, True), r.msg)


class TestContratoNovo(_Base):
    def test_acima_do_estoque_e_recusado_com_a_conta_na_mensagem(self):
        r, loc = self._contrato(11, numero="EST-1")
        self.recusa(r)
        self.assertIsNone(loc)
        self.assertRegex(r.msg, r'"Cavalete .*": restam 10 livres agora \(0 em uso de 10\) e o pedido leva 11')
        self.assertIn('marque "Confirmo que passa do estoque"', r.msg)
        self.assertEqual((r.caminho, "estoque=1" in r.local), ("/calculadora", True))          # volta com o bloco da exceção ligado

    def test_dentro_do_estoque_passa_no_limite_exato(self):
        r, loc = self._contrato(10)
        self.passa(r)
        self.assertIsNotNone(loc)

    def test_duas_linhas_do_mesmo_equipamento_somam(self):
        r, loc = self._gerar(self.cli, [(self.eq, 6, "diaria"), (self.eq, 6, "semana")], numero="EST-2")
        self.recusa(r)
        self.assertIsNone(loc)

    def test_o_que_ja_esta_com_outros_clientes_desconta(self):
        self.passa(self._contrato(8)[0])
        r, loc = self._contrato(3, numero="EST-3")
        self.recusa(r)
        self.assertRegex(r.msg, r"restam 2 livres agora \(8 em uso de 10\)")
        self.passa(self._contrato(2)[0])

    def test_contrato_devolvido_libera_o_estoque(self):
        r, loc = self._contrato(10)
        item = self._itens(loc)[0]
        self.passa(self._relatorio(loc, "devolucao_total", f"R-{self._n()}", "2026-09-05T10:00", [(item, 10)]))
        self.passa(self._contrato(10)[0])

    def test_equipamento_em_manutencao_desconta(self):
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": self.eq, "tipo": "corretiva", "problema": "quebrou", "quantidade": "4"})
        self.assertEqual(r.tipo, "success", r.msg)
        r, _ = self._contrato(7)
        self.recusa(r)
        self.assertRegex(r.msg, r"restam 6 livres agora \(0 em uso, 4 em manutenção de 10\)")
        self.passa(self._contrato(6)[0])

    def test_sem_quantidade_nem_unidades_nao_ha_limite(self):
        livre = self._equipamento(nome=f"Livre {self._n()}")
        self.passa(self._contrato(5000, equip=livre)[0])

    def test_equipamento_com_unidades_usa_o_numero_de_unidades_ativas(self):
        eq = self._equipamento(nome=f"Com unidades {self._n()}")
        for i in range(2):
            self.assertEqual(self._pedido("POST", f"/equipamentos/{eq}/unidades/novo", {"patrimonio": f"U-{self._n()}", "observacoes": ""}).tipo, "success")
        acima = self._calcular_pedidos({eq: 3})                            # (o contrato de um equipamento com unidades exige escolher a unidade)
        self.assertEqual([(i["nome"], i["total"], i["livre"], i["pedido"]) for i in acima], [(self._um("SELECT nome FROM equipamentos WHERE id=?", eq), 2, 2, 3)])
        self.assertEqual(self._calcular_pedidos({eq: 2}), [])

    def test_equipamento_de_venda_nao_entra_na_regra(self):
        venda = self._sql("INSERT INTO equipamentos (nome, tipo_negocio, quantidade_total) VALUES (?, 'venda', 1) RETURNING id", f"Broca {self._n()}")[0][0]
        itens = self._calcular_pedidos({venda: 5})
        self.assertEqual(itens, [])

    def _calcular_pedidos(self, pedidos):
        import sqlite3
        import app.database as database_mod
        from app.utils import itens_acima_do_estoque
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            return itens_acima_do_estoque(conn, pedidos)
        finally:
            conn.close()

    def test_pedido_zero_ou_negativo_nao_pede_estoque(self):
        self.assertEqual(self._calcular_pedidos({self.eq: 0}), [])
        self.assertEqual(self._calcular_pedidos({}), [])


class TestExcecaoConfirmada(_Base):
    def test_caixa_mais_motivo_deixa_passar_e_registra_na_atividade(self):
        with self.assertLogs("locacao", level="WARNING") as registro:
            r, loc = self._contrato(11, numero="EST-X1", **CONFIRMA)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIsNotNone(loc)
        texto = "\n".join(registro.output)
        self.assertRegex(texto, r"\[ATIVIDADE\] Contrato EST-X1 passou do estoque com exceção confirmada por admin: .*e o pedido leva 11\. Motivo: cliente retira o resto na semana que vem\.")

    def test_caixa_sem_motivo_e_recusada(self):
        r, loc = self._contrato(11, numero="EST-X2", confirmar_estoque="1", motivo_estoque="")
        self.recusa(r, "Escreva o motivo")
        self.assertIsNone(loc)

    def test_motivo_curto_demais_e_recusado(self):
        self.assertEqual(MOTIVO_MINIMO_EXCECAO, 5)
        r, loc = self._contrato(11, numero="EST-X3", confirmar_estoque="1", motivo_estoque="ok")
        self.recusa(r, "pelo menos 5 letras")
        self.assertIsNone(loc)

    def test_motivo_sem_a_caixa_e_recusado(self):
        r, loc = self._contrato(11, numero="EST-X4", motivo_estoque="cliente pediu")
        self.recusa(r, 'marque "Confirmo que passa do estoque"')
        self.assertIsNone(loc)

    def test_a_confirmacao_nao_registra_nada_quando_cabe_no_estoque(self):
        import logging
        with self.assertNoLogs("locacao", level=logging.WARNING):
            r, loc = self._contrato(5, numero="EST-X5", **CONFIRMA)
        self.assertEqual(r.tipo, "success", r.msg)


class TestEditarContrato(_Base):
    def test_aumentar_acima_do_livre_e_recusado_e_reduzir_nunca(self):
        r, loc = self._contrato(5, numero="ED-E1")
        self.passa(self._contrato(4)[0])                                   # sobra 1 de 10
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, self.cli, "ED-E1", [(item, self.eq, 7, "diaria")])      # +2, mas livre só 1
        self.recusa(r)
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE id=?", item), 5)
        self.passa(self._editar_contrato(loc, self.cli, "ED-E1", [(item, self.eq, 6, "diaria")]))   # +1 cabe
        self.passa(self._editar_contrato(loc, self.cli, "ED-E1", [(item, self.eq, 2, "diaria")]))   # reduzir sempre pode

    def test_editar_sem_mudar_a_quantidade_com_o_estoque_estourado_continua_valendo(self):
        r, loc = self._contrato(5, numero="ED-E2", **{})
        self._total(self.eq, 3)                                            # o estoque cadastrado caiu depois do contrato
        item = self._itens(loc)[0]
        self.passa(self._editar_contrato(loc, self.cli, "ED-E2", [(item, self.eq, 5, "diaria")], obra_rua="Rua nova"))

    def test_editar_com_excecao_confirmada_passa_e_registra(self):
        r, loc = self._contrato(10, numero="ED-E3")
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, self.cli, "ED-E3", [(item, self.eq, 12, "diaria")])
        self.recusa(r)
        self.assertIn("estoque=1", r.local)
        with self.assertLogs("locacao", level="WARNING") as registro:
            r = self._editar_contrato(loc, self.cli, "ED-E3", [(item, self.eq, 12, "diaria")], **CONFIRMA)
        self.passa(r)
        self.assertIn("Contrato ED-E3 passou do estoque com exceção confirmada por admin", "\n".join(registro.output))

    def test_linha_nova_de_outro_equipamento_tambem_conta(self):
        outro = self._equipamento(nome=f"Outro {self._n()}")
        self._total(outro, 2)
        r, loc = self._contrato(1, numero="ED-E4")
        item = self._itens(loc)[0]
        r = self._pedido("POST", f"/calculadora/{loc}/editar", {
            "cliente_id": self.cli, "numero_contrato": "ED-E4", "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP",
            "data_hora_inicio": "2026-09-01T08:00", "data_hora_termino_prevista": "2026-10-01T08:00", "desconto": "0", "acrescimo": "0", "frete": "0",
            "equipamento_id": [self.eq, outro], "quantidade": [1, 3], "periodo": ["diaria", "diaria"], "numero_controle": ["", ""], "item_id": [item, ""]})
        self.recusa(r)


class TestRemessa(_Base):
    def _contrato_aberto(self, qtd=5):
        r, loc = self._contrato(qtd)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)[0]

    def _remessa(self, loc, item, qtd, **extra):
        return self._relatorio(loc, "remessa", f"RM-{self._n()}", "2026-09-02T08:00", [(item, qtd, "diaria")], data_hora_prevista_termino="2026-09-12T08:00", **extra)

    def test_remessa_acima_do_livre_e_recusada(self):
        loc, item = self._contrato_aberto(5)                               # livre: 5
        r = self._remessa(loc, item, 6)
        self.recusa(r)
        self.assertIn("estoque=1", r.local)
        self.assertIn("tipo=remessa", r.local)
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc), 0)
        self.passa(self._remessa(loc, item, 5))

    def test_remessa_com_excecao_confirmada_passa_e_registra(self):
        loc, item = self._contrato_aberto(5)
        with self.assertLogs("locacao", level="WARNING") as registro:
            r = self._remessa(loc, item, 6, **CONFIRMA)
        self.passa(r)
        self.assertRegex("\n".join(registro.output), r"\[ATIVIDADE\] Relatório RM-.* do contrato E-.* passou do estoque com exceção confirmada por admin")

    def test_equipamento_novo_na_remessa_tambem_conta(self):
        loc, item = self._contrato_aberto(1)
        novo = self._equipamento(nome=f"Novo {self._n()}")
        self._total(novo, 2)
        extra = {"novo_equipamento_id": [novo], "nova_quantidade": [3], "novo_periodo": ["diaria"], "novo_numero_controle": [""]}
        r = self._relatorio(loc, "remessa", f"RM-{self._n()}", "2026-09-02T08:00", [], data_hora_prevista_termino="2026-09-12T08:00", **extra)
        self.recusa(r)
        extra["nova_quantidade"] = [2]
        self.passa(self._relatorio(loc, "remessa", f"RM-{self._n()}", "2026-09-02T08:00", [], data_hora_prevista_termino="2026-09-12T08:00", **extra))

    def test_devolucao_nunca_pede_estoque(self):
        loc, item = self._contrato_aberto(5)
        self._total(self.eq, 1)
        self.passa(self._relatorio(loc, "devolucao_parcial", f"D-{self._n()}", "2026-09-05T10:00", [(item, 2)]))

    def test_corrigir_a_remessa_para_mais_so_pede_o_aumento(self):
        loc, item = self._contrato_aberto(5)
        self.passa(self._remessa(loc, item, 3))                            # livre agora: 2
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE locacao_id=?", loc)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        dados = dict(data_hora_prevista_termino="2026-09-12T08:00")
        r = self._editar_relatorio(loc, rid, "remessa", numero, "2026-09-02T08:00", [(item, 6, "diaria")], **dados)    # +3 > 2
        self.recusa(r)
        self.assertIn("estoque=1", r.local)
        self.passa(self._editar_relatorio(loc, rid, "remessa", numero, "2026-09-02T08:00", [(item, 5, "diaria")], **dados))   # +2 cabe
        self.passa(self._editar_relatorio(loc, rid, "remessa", numero, "2026-09-02T08:00", [(item, 1, "diaria")], **dados))   # reduzir pode


class TestTroca(_Base):
    def test_troca_por_outro_equipamento_acima_do_livre_e_recusada(self):
        sub = self._equipamento(nome=f"Substituto {self._n()}")
        self._total(sub, 3)
        r, loc = self._contrato(4, numero="TR-1")
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "troca_parcial", "TR-R1", "2026-09-03T09:00", [(item, 4, "", sub)], motivo="quebrou")
        self.recusa(r)
        self.assertIn(f"{3}", r.msg)
        r = self._relatorio(loc, "troca_parcial", "TR-R2", "2026-09-03T09:00", [(item, 3, "", sub)], motivo="quebrou")
        self.passa(r)

    def test_troca_por_outro_equipamento_com_excecao_confirmada(self):
        sub = self._equipamento(nome=f"Substituto {self._n()}")
        self._total(sub, 3)
        r, loc = self._contrato(4, numero="TR-2")
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "troca_parcial", "TR-R3", "2026-09-03T09:00", [(item, 4, "", sub)], motivo="quebrou", **CONFIRMA)
        self.passa(r)

    def test_troca_pelo_mesmo_equipamento_nao_muda_o_total(self):
        r, loc = self._contrato(10, numero="TR-3")                         # o estoque inteiro com o cliente
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "troca_parcial", "TR-R4", "2026-09-03T09:00", [(item, 2, "", self.eq)], motivo="quebrou")
        self.passa(r)


class TestTelas(_Base):
    def test_a_calculadora_traz_o_bloco_escondido_e_ligado_pelo_servidor(self):
        corpo = self._pedido("GET", "/calculadora").corpo
        self.assertIn('id="bloco-excecao-estoque"', corpo)
        self.assertIn('data-servidor="0"', corpo)
        self.assertIn("display:none;", corpo.split('id="bloco-excecao-estoque"')[1][:200])
        ligado = self._pedido("GET", "/calculadora?estoque=1").corpo
        self.assertIn('data-servidor="1"', ligado)
        self.assertNotIn("display:none;", ligado.split('id="bloco-excecao-estoque"')[1][:120])
        self.assertIn('name="confirmar_estoque"', ligado)
        self.assertIn('name="motivo_estoque"', ligado)

    def test_a_tela_do_relatorio_tambem(self):
        r, loc = self._contrato(1)
        corpo = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=remessa&estoque=1").corpo
        self.assertIn('data-servidor="1"', corpo)
        self.assertIn("Confirmo que passa do estoque", corpo)

    def test_o_aviso_da_calculadora_agora_diz_que_passa_do_estoque_e_usa_as_unidades(self):
        corpo = ler_tela("calculadora.html")
        self.assertIn("equip.quantidade_total_efetiva - (equip.em_uso_agora || 0) - parado", corpo)
        self.assertIn("Passa do estoque: restam apenas", corpo)
        self.assertIn("excecaoEstoque(excedeuEstoque);", corpo)


if __name__ == "__main__":
    unittest.main()
