"""Testes: o pagamento lançado num relatório guarda a forma de pagamento e quem pagou (COR-05 da revisão geral das telas de 10/11/2026).

O defeito: o formulário do relatório só tinha o "Valor pago (R$)". No Financeiro, o mesmo pagamento pede a forma (boleto, dinheiro, PIX ou TED), quem pagou e a data. O que era
pago na devolução ficava sem forma e sem nome: na lista "Pagamentos e devoluções registrados neste contrato" a linha do relatório mostrava "—" nas duas colunas.

A regra: o formulário ganha "Forma de pagamento" e "Quem pagou" (os dois opcionais, como no Financeiro) e, opcionalmente, uma segunda linha — "parte paga de outra forma" (parte
em dinheiro, parte em PIX). O "Valor pago" continua sendo o TOTAL (todas as contas do contrato seguem somando só ele); a parte de outra forma é uma fatia dele e precisa ser menor
que ele. Forma ou nome sem valor pago, parte sem forma e forma sem parte são recusados com uma frase que diz o que fazer; nada é gravado quando recusa.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_forma_e_quem_pagou_no_relatorio
"""
import re
import sqlite3
import sys
import tempfile
import unittest
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.edicao_simultanea import versao_do_registro
from app.utils import lancamentos_do_contrato, valor_pago_no_contrato
from tests.ajuda_servidor import BaseComServidor


class TestFormaEQuemPagouNoRelatorio(BaseComServidor):
    def _contrato(self):
        """Contrato de 10 peças. Devolve (contrato, item)."""
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)[0]

    def _devolver(self, loc, item, quantidade=2, **extra):
        numero = f"DP-{self._n()}"
        r = self._relatorio(loc, "devolucao_parcial", numero, "2026-09-03T10:00", [(item, quantidade, "")], **extra)
        return r, numero

    def _linha(self, numero):
        return self._sql("SELECT valor_pago, forma_pagamento, quem_pagou, parte_outra_forma, outra_forma_pagamento FROM relatorios_devolucao WHERE numero=?", numero)[0]

    def _lancamentos(self, loc):
        conn = database_mod.get_connection()
        try:
            return [(l["origem"], l["valor"], l["forma"], l["quem"]) for l in lancamentos_do_contrato(conn, loc) if l["origem"].startswith("No relatório")]
        finally:
            conn.close()

    def _pago(self, loc):
        conn = database_mod.get_connection()
        try:
            return valor_pago_no_contrato(conn, loc)
        finally:
            conn.close()

    def _n_relatorios(self, loc):
        return self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc)

    # ------------------------------------------------------------------------------- guarda e mostra
    def test_guarda_a_forma_e_quem_pagou_e_a_forma_vem_escrita_do_jeito_da_lista(self):
        loc, item = self._contrato()
        r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="pix", quem_pagou="  Maria da Obra ")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(tuple(self._linha(numero)), (10.0, "PIX", "Maria da Obra", None, None))

    def test_a_lista_de_pagamentos_do_contrato_mostra_a_forma_e_quem_pagou(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", quem_pagou="Maria da Obra")
        self.assertEqual(self._lancamentos(loc), [(f"No relatório {numero}", 10.0, "Dinheiro", "Maria da Obra")])
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        linha = re.search(rf"<tr>(?:(?!</tr>).)*No relatório {numero}(?:(?!</tr>).)*</tr>", pagina, re.S).group(0)
        self.assertIn("Dinheiro", linha)
        self.assertIn("Maria da Obra", linha)

    def test_pagamento_sem_forma_e_sem_nome_continua_valendo_como_antes(self):
        loc, item = self._contrato()
        r, numero = self._devolver(loc, item, valor_pago="10.00")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(tuple(self._linha(numero)), (10.0, None, None, None, None))
        self.assertEqual(self._lancamentos(loc), [(f"No relatório {numero}", 10.0, None, None)])
        self.assertEqual(self._pago(loc), 10.0)

    def test_a_pagina_do_relatorio_mostra_a_forma_e_quem_pagou(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="TED", quem_pagou="Maria da Obra")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        pagina = unescape(self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}").corpo)
        self.assertRegex(pagina, r"Forma de pagamento[\s\S]{0,200}TED")
        self.assertRegex(pagina, r"Quem pagou[\s\S]{0,200}Maria da Obra")

    def test_o_formulario_de_corrigir_vem_preenchido_e_o_de_novo_oferece_as_quatro_formas(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Boleto", quem_pagou="Maria da Obra", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        editar = unescape(self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}/editar").corpo)
        self.assertRegex(editar, r'<option value="Boleto"\s+selected')
        self.assertRegex(editar, r'<option value="PIX"\s+selected')
        self.assertRegex(editar, r'name="quem_pagou"[^>]*value="Maria da Obra"')
        self.assertRegex(editar, r'name="parte_outra_forma"[^>]*value="4\.0*"')
        novo = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        for nome in ("forma_pagamento", "outra_forma_pagamento"):
            seletor = re.search(rf'<select name="{nome}".*?</select>', novo, re.S).group(0)
            self.assertEqual(re.findall(r'<option value="([^"]*)"', seletor), ["", "Boleto", "Dinheiro", "PIX", "TED"])

    # ------------------------------------------------------------------------------- uma parte em outra forma
    def test_parte_paga_de_outra_forma_vira_duas_linhas_e_o_total_nao_muda(self):
        loc, item = self._contrato()
        r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", quem_pagou="Maria da Obra", parte_outra_forma="4.00", outra_forma_pagamento="pix")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(tuple(self._linha(numero)), (10.0, "Dinheiro", "Maria da Obra", 4.0, "PIX"))
        self.assertEqual(sorted(self._lancamentos(loc)), sorted([(f"No relatório {numero}", 6.0, "Dinheiro", "Maria da Obra"), (f"No relatório {numero}", 4.0, "PIX", "Maria da Obra")]))
        self.assertEqual(self._pago(loc), 10.0)                                    # o valor pago continua sendo o total
        self.assertEqual(self._sql("SELECT valor FROM v_fluxo_caixa WHERE tipo='entrada' AND locacao_id=?", loc), [(10.0,)])       # no Caixa continua uma entrada só, com o total

    def test_a_pagina_do_relatorio_diz_quanto_foi_em_cada_forma(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        pagina = unescape(self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}").corpo)
        self.assertIn("R$ 6,00 em Dinheiro e R$ 4,00 em PIX", pagina)

    def test_a_primeira_forma_pode_ficar_em_branco_quando_so_a_outra_e_conhecida(self):
        loc, item = self._contrato()
        r, numero = self._devolver(loc, item, valor_pago="10.00", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(sorted(self._lancamentos(loc), key=lambda l: l[1]), [(f"No relatório {numero}", 4.0, "PIX", None), (f"No relatório {numero}", 6.0, None, None)])

    # ------------------------------------------------------------------------------- recusas (nada é gravado)
    def _recusa(self, mensagem, **campos):
        loc, item = self._contrato()
        r, _numero = self._devolver(loc, item, **campos)
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(mensagem, r.msg)
        self.assertEqual(self._n_relatorios(loc), 0)

    def test_forma_fora_da_lista_e_recusada(self):
        self._recusa("Escolha a forma de pagamento entre as da lista: boleto, dinheiro, PIX ou TED.", valor_pago="10.00", forma_pagamento="Cartão de crédito")

    def test_outra_forma_fora_da_lista_e_recusada(self):
        self._recusa("Escolha a forma de pagamento entre as da lista: boleto, dinheiro, PIX ou TED.", valor_pago="10.00", parte_outra_forma="4.00", outra_forma_pagamento="Cheque")

    def test_forma_sem_valor_pago_e_recusada(self):
        self._recusa("não colocou o valor pago", forma_pagamento="PIX")

    def test_quem_pagou_sem_valor_pago_e_recusado(self):
        self._recusa("não colocou o valor pago", quem_pagou="Maria da Obra")

    def test_parte_sem_valor_pago_e_recusada(self):
        self._recusa("não colocou o valor pago", parte_outra_forma="4.00", outra_forma_pagamento="PIX")

    def test_parte_sem_dizer_a_forma_e_recusada(self):
        self._recusa("não escolheu qual é a forma", valor_pago="10.00", parte_outra_forma="4.00")

    def test_forma_da_parte_sem_dizer_quanto_e_recusada(self):
        self._recusa("não informou quanto foi pago nela", valor_pago="10.00", outra_forma_pagamento="PIX")

    def test_parte_igual_ou_maior_que_o_valor_pago_e_recusada(self):
        self._recusa("precisa ser menor que o valor pago (R$ 10,00)", valor_pago="10.00", parte_outra_forma="10.00", outra_forma_pagamento="PIX")
        self._recusa("precisa ser menor que o valor pago (R$ 10,00)", valor_pago="10.00", parte_outra_forma="12.50", outra_forma_pagamento="PIX")

    def test_parte_negativa_e_recusada(self):
        self._recusa("não pode ser negativa", valor_pago="10.00", parte_outra_forma="-1.00", outra_forma_pagamento="PIX")

    def test_as_duas_formas_iguais_sao_recusadas(self):
        self._recusa("As duas formas de pagamento são a mesma (PIX)", valor_pago="10.00", forma_pagamento="PIX", parte_outra_forma="4.00", outra_forma_pagamento="pix")

    def test_nome_de_quem_pagou_muito_longo_e_recusado(self):
        self._recusa("O nome de quem pagou", valor_pago="10.00", quem_pagou="M" * 121)

    # ------------------------------------------------------------------------------- corrigir um relatório
    def test_corrigir_troca_a_forma_e_tirar_a_parte_limpa_as_duas_colunas(self):
        loc, item = self._contrato()
        r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, "2026-09-03T10:00", [(item, 2, "")], valor_pago="10.00", forma_pagamento="TED", quem_pagou="Joana")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(tuple(self._linha(numero)), (10.0, "TED", "Joana", None, None))
        self.assertEqual(self._lancamentos(loc), [(f"No relatório {numero}", 10.0, "TED", "Joana")])

    def test_corrigir_o_valor_para_menos_que_a_parte_e_recusado_e_nada_muda(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, "2026-09-03T10:00", [(item, 2, "")], valor_pago="3.00", forma_pagamento="Dinheiro", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("precisa ser menor que o valor pago (R$ 3,00)", r.msg)
        self.assertEqual(tuple(self._linha(numero)), (10.0, "Dinheiro", None, 4.0, "PIX"))

    def test_apagar_o_valor_pago_deixando_a_forma_e_recusado_em_vez_de_perder_o_pagamento_em_silencio(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, "2026-09-03T10:00", [(item, 2, "")], valor_pago="", forma_pagamento="PIX")
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("não colocou o valor pago", r.msg)
        self.assertEqual(self._linha(numero)[0], 10.0)

    # ------------------------------------------------------------------------------- edição simultânea
    def test_mudar_so_a_forma_ou_o_nome_muda_a_versao_do_relatorio(self):
        loc, item = self._contrato()
        _r, numero = self._devolver(loc, item, valor_pago="10.00", forma_pagamento="Dinheiro", quem_pagou="Maria", parte_outra_forma="4.00", outra_forma_pagamento="PIX")
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            base = versao_do_registro(conn, "relatorios_devolucao", rid)
            for coluna, novo in (("forma_pagamento", "TED"), ("quem_pagou", "Joana"), ("parte_outra_forma", 5.0), ("outra_forma_pagamento", "Boleto")):
                conn.execute(f"UPDATE relatorios_devolucao SET {coluna}=? WHERE id=?", (novo, rid))
                self.assertNotEqual(versao_do_registro(conn, "relatorios_devolucao", rid), base, coluna)
                conn.rollback()
        finally:
            conn.close()

    # ------------------------------------------------------------------------------- banco antigo
    def test_banco_sem_as_colunas_ganha_as_quatro_ao_abrir(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "antigo.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(Path(database_mod.SCHEMA_PATH).read_text(encoding="utf-8"))
            for coluna in ("forma_pagamento", "quem_pagou", "parte_outra_forma", "outra_forma_pagamento"):
                conn.execute(f"ALTER TABLE relatorios_devolucao DROP COLUMN {coluna}")
            conn.commit()
            conn.close()
            database_mod.atualizar_esquema_do_arquivo(str(caminho))
            conn = sqlite3.connect(caminho)
            try:
                colunas = {r[1] for r in conn.execute("PRAGMA table_info(relatorios_devolucao)")}
            finally:
                conn.close()
        self.assertTrue({"forma_pagamento", "quem_pagou", "parte_outra_forma", "outra_forma_pagamento"} <= colunas)


if __name__ == "__main__":
    unittest.main()
