"""Testes: pagamento a mais no contrato e devolução do dinheiro ao cliente (app/utils/contas_do_contrato.py, rota /locacoes/{id}/devolucao-ao-cliente,
Caixa e Financeiro). Achado DUR-07 do teste de durabilidade de 16/10/2026.

O caso: o cliente paga o contrato inteiro (R$ 300,00, quinzena), devolve o equipamento depois de 2 dias e o contrato passa a valer R$ 220,00 (o valor
realizado). O Caixa guardava os R$ 300,00, a conta do contrato mostrava R$ 220,00 pagos e os R$ 80,00 a mais não apareciam em lugar nenhum. Decisão do
usuário: MOSTRAR ("Pago a mais: R$ 80,00 — devolver ao cliente") na ficha do contrato e no Financeiro e deixar REGISTRAR a devolução (uma saída no Caixa
ligada ao contrato); o pagamento original não é mexido.

Rodar com:
    python -m unittest tests.test_pagamento_a_mais_e_devolucao_ao_cliente
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
import app.migracoes as migracoes_mod
from app.database import get_connection
from app.utils import (
    calcular_financeiro_locacao, contratos_com_pagamento_a_mais, devolvido_ao_cliente, pago_a_mais_do_contrato, valor_disponivel_para_pagamento,
    valor_pago_no_contrato,
)
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        # cada teste começa sem contratos nem lançamentos: o aviso do Financeiro conta os contratos do banco inteiro
        for tabela in ("movimentacoes", "contas_receber", "locacoes"):
            self._sql(f"DELETE FROM {tabela}")
        self.cli = self._cliente()
        # por peça e por dia: R$ 5,50 a diária; 2,00 / 1,00 / 0,62 por peça e por dia nas faixas maiores (20 peças na quinzena = R$ 300,00)
        self.eq = self._equipamento(diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)

    def _contrato_pago(self, pago=300, devolve_em="2026-09-03T10:00"):
        """Contrato de R$ 300,00, pago em `pago`, devolvido por inteiro em `devolve_em` (2 dias = R$ 220,00). Devolve o id do contrato."""
        numero = f"A-{self._n()}"
        r, loc = self._gerar(self.cli, [(self.eq, 20, "quinzena")], numero=numero)
        self.assertEqual(r.tipo, "success", r.msg)
        self.numero = numero
        if pago:
            conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
            r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": str(pago), "forma_pagamento": "PIX", "responsavel": "Cliente", "data_hora": ""})
            self.assertEqual(r.tipo, "success", r.msg)
        if devolve_em:
            r = self._relatorio(loc, "devolucao_total", f"{numero}-R1", devolve_em, [(self._itens(loc)[0], 20)])
            self.assertIn(r.tipo, ("success", "warning"), r.msg)
        return loc

    def _financeiro(self, loc):
        conn = get_connection()
        try:
            return calcular_financeiro_locacao(conn, loc)
        finally:
            conn.close()

    def _devolver(self, loc, valor, **extra):
        return self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", {"valor": str(valor), "forma_pagamento": "PIX", "responsavel": "operador", "data_hora": "", **extra})

    def _caixa(self, loc):
        return [tuple(r) for r in self._sql("SELECT tipo, valor, categoria, relacionado_tipo FROM movimentacoes WHERE locacao_id=? ORDER BY id", loc)]


class TestOPagamentoAMaisAparece(_Base):
    def test_o_contrato_devolvido_cedo_mostra_quanto_foi_pago_a_mais(self):
        loc = self._contrato_pago()
        f = self._financeiro(loc)
        self.assertEqual((f["valor_realizado"], f["valor_pago"], f["pago_a_mais"], f["devolvido_ao_cliente"]), (220.0, 300.0, 80.0, 0.0))
        conn = get_connection()
        try:
            self.assertEqual(pago_a_mais_do_contrato(conn, loc), 80.0)
        finally:
            conn.close()

    def test_a_ficha_do_contrato_mostra_o_aviso_e_o_formulario(self):
        loc = self._contrato_pago()
        r = self._pedido("GET", f"/locacoes/{loc}")
        self.assertEqual(r.status, 200)
        self.assertIn("Pago a mais: R$ 80,00 — devolver ao cliente.", r.corpo)
        self.assertIn(f'action="/locacoes/{loc}/devolucao-ao-cliente"', r.corpo)
        self.assertIn('value="80.00"', r.corpo)                        # o valor já vem preenchido com tudo o que foi pago a mais
        self.assertEqual(r.corpo.count(">Registrar devolução do dinheiro<"), 2)      # o nome diz que é o dinheiro: "Registrar devolução", no alto da ficha, é a do equipamento

    def test_o_financeiro_avisa_com_o_total_e_a_lista_de_contratos(self):
        loc = self._contrato_pago()
        r = self._pedido("GET", "/financeiro?tab=receber")
        self.assertEqual(r.status, 200)
        self.assertIn("1 contrato com pagamento a mais", r.corpo)
        self.assertIn("R$ 80,00 para devolver ao cliente", r.corpo)
        self.assertIn(f'href="/locacoes/{loc}#pago-a-mais"', r.corpo)
        self.assertIn(self.numero, r.corpo)

    def test_contrato_sem_pagamento_a_mais_nao_mostra_aviso_em_lugar_nenhum(self):
        loc = self._contrato_pago(pago=220)                              # pagou exatamente o que o contrato passou a valer
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)
        self.assertNotIn("Pago a mais", self._pedido("GET", f"/locacoes/{loc}").corpo)
        self.assertNotIn("pagamento a mais", self._pedido("GET", "/financeiro?tab=receber").corpo)

    def test_contrato_em_aberto_nao_tem_pagamento_a_mais(self):
        loc = self._contrato_pago(devolve_em=None)                       # pago 300 de 300 e o equipamento ainda está no cliente
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)

    def test_pagar_menos_que_o_realizado_nao_tem_pagamento_a_mais(self):
        loc = self._contrato_pago(pago=100)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)

    def test_cortesia_nao_tem_o_que_devolver(self):
        loc = self._contrato_pago()
        self._sql("UPDATE locacoes SET status_financeiro='cortesia' WHERE id=?", loc)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)

    def test_contrato_migrado_da_planilha_nunca_tem(self):
        loc = self._sql("INSERT INTO locacoes (cliente_id, origem, valor_total, status_operacional) VALUES (?, 'migrado', 100, 'encerrado') RETURNING id", self.cli)[0][0]
        conn = get_connection()
        try:
            self.assertEqual(pago_a_mais_do_contrato(conn, loc), 0.0)
        finally:
            conn.close()

    def test_o_pago_a_mais_some_sozinho_se_o_valor_do_contrato_voltar_a_subir(self):
        loc = self._contrato_pago()
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        r = self._editar_relatorio(loc, rid, "devolucao_total", f"{self.numero}-R1", "2026-09-16T10:00", [(self._itens(loc)[0], 20)])    # 15 dias: R$ 300,00
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)

    def test_o_pagamento_a_mais_de_contrato_todo_dividido_em_parcelas_tambem_aparece(self):
        """O contrato inteiro foi separado numa conta à parte (a automática deixa de existir): o aviso do Financeiro não pode perdê-lo."""
        numero = f"A-{self._n()}"
        _, loc = self._gerar(self.cli, [(self.eq, 20, "quinzena")], numero=numero)
        self.assertEqual(self._parcela(loc, 300).tipo, "success")
        parcela = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=0", loc)
        self.assertEqual(self._pedido("POST", f"/financeiro/receber/{parcela}/pagamento", {"valor": "300", "data_hora": ""}).tipo, "success")
        self._relatorio(loc, "devolucao_total", f"{numero}-R1", "2026-09-03T10:00", [(self._itens(loc)[0], 20)])
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 80.0)
        conn = get_connection()
        try:
            achados = {a["id"]: a["valor"] for a in contratos_com_pagamento_a_mais(conn)}
        finally:
            conn.close()
        self.assertEqual(achados.get(loc), 80.0)

    def test_a_lista_do_financeiro_bate_com_a_conta_de_cada_contrato(self):
        """A consulta que separa os candidatos e a conta exata de cada contrato dão o mesmo resultado, em contratos de situações variadas."""
        self._contrato_pago()                         # 80 a mais
        self._contrato_pago(pago=220)                 # exato
        self._contrato_pago(pago=100)                 # pagou menos
        self._contrato_pago(pago=0)                   # nada pago
        self._contrato_pago(devolve_em=None)          # em aberto
        com_devolucao = self._contrato_pago()
        self.assertEqual(self._devolver(com_devolucao, 30).tipo, "success")        # 55 a mais ainda
        conn = get_connection()
        try:
            esperado = {}
            for (ident,) in conn.execute("SELECT id FROM locacoes").fetchall():
                valor = pago_a_mais_do_contrato(conn, ident)
                if valor > 0:
                    esperado[ident] = valor
            achados = {a["id"]: a["valor"] for a in contratos_com_pagamento_a_mais(conn)}
        finally:
            conn.close()
        self.assertGreaterEqual(len(esperado), 2)
        self.assertEqual(achados, esperado)
        self.assertEqual(achados[com_devolucao], 50.0)


class TestRegistrarADevolucao(_Base):
    def test_devolver_uma_parte_baixa_o_aviso_e_sai_do_caixa(self):
        loc = self._contrato_pago()
        r = self._devolver(loc, 50)
        self.assertEqual((r.status, r.caminho, r.tipo), (303, f"/locacoes/{loc}", "success"), r.msg)
        self.assertIn("Devolução de R$ 50,00 ao cliente registrada", r.msg)
        self.assertIn("Ainda falta devolver R$ 30,00.", r.msg)
        self.assertEqual(self._caixa(loc), [("saida", 50.0, "Devolução ao cliente", "cliente")])
        f = self._financeiro(loc)
        self.assertEqual((f["pago_a_mais"], f["devolvido_ao_cliente"], f["valor_pago"]), (30.0, 50.0, 250.0))
        ficha = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Pago a mais: R$ 30,00", ficha)
        self.assertIn("Já devolvido ao cliente: R$ 50,00", ficha)

    def test_devolver_tudo_faz_o_aviso_sumir_e_o_caixa_e_o_contrato_voltam_a_bater(self):
        loc = self._contrato_pago()
        r = self._devolver(loc, 80)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn("O contrato não tem mais pagamento a mais.", r.msg)
        f = self._financeiro(loc)
        self.assertEqual((f["pago_a_mais"], f["valor_pago"], f["valor_em_aberto"]), (0.0, 220.0, 0.0))
        self.assertEqual(self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), "pago")
        self.assertEqual(self._sql("SELECT valor, valor_pago, status FROM contas_receber WHERE locacao_id=?", loc)[0][:], (220.0, 220.0, "pago"))
        entradas = self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE tipo='entrada' AND conta_receber_id IN (SELECT id FROM contas_receber WHERE locacao_id=?)", loc)
        saidas = self._um("SELECT COALESCE(SUM(valor),0) FROM movimentacoes WHERE tipo='saida' AND locacao_id=?", loc)
        self.assertEqual(entradas - saidas, 220.0)                       # o dinheiro que o contrato de fato tem = o que ele vale
        self.assertNotIn("Pago a mais", self._pedido("GET", f"/locacoes/{loc}").corpo)
        self.assertNotIn("pagamento a mais", self._pedido("GET", "/financeiro?tab=receber").corpo)

    def test_o_pagamento_original_nao_e_alterado(self):
        loc = self._contrato_pago()
        antes = self._sql("SELECT id, tipo, valor, forma_pagamento, responsavel FROM movimentacoes WHERE conta_receber_id IN (SELECT id FROM contas_receber WHERE locacao_id=?)", loc)
        self._devolver(loc, 80)
        depois = self._sql("SELECT id, tipo, valor, forma_pagamento, responsavel FROM movimentacoes WHERE conta_receber_id IN (SELECT id FROM contas_receber WHERE locacao_id=?)", loc)
        self.assertEqual(antes, depois)
        self.assertEqual(depois[0][2], 300.0)

    def test_guarda_forma_quem_devolveu_data_e_a_descricao_com_o_contrato(self):
        loc = self._contrato_pago()
        self._devolver(loc, 20, data_hora="2026-09-05T14:30", forma_pagamento="dinheiro")
        linha = self._sql("SELECT forma_pagamento, responsavel, data, descricao, relacionado_id FROM movimentacoes WHERE locacao_id=?", loc)[0]
        self.assertEqual(linha[0].lower(), "dinheiro")
        self.assertEqual(linha[1:], ("operador", "2026-09-05 14:30", f"Devolução ao cliente — contrato {self.numero}", self.cli))

    def test_valor_acima_do_pago_a_mais_e_recusado_e_nada_e_gravado(self):
        loc = self._contrato_pago()
        r = self._devolver(loc, 80.01)
        self.assertEqual((r.tipo, r.caminho), ("danger", f"/locacoes/{loc}"))
        self.assertEqual(r.msg, "O valor passa do que foi pago a mais neste contrato (R$ 80,00).")
        self.assertEqual(self._caixa(loc), [])

    def test_nao_devolve_duas_vezes_o_mesmo_dinheiro(self):
        loc = self._contrato_pago()
        self.assertEqual(self._devolver(loc, 80).tipo, "success")
        r = self._devolver(loc, 1)
        self.assertEqual((r.tipo, r.msg), ("danger", "Este contrato não tem pagamento a mais para devolver."))
        self.assertEqual(len(self._caixa(loc)), 1)

    def test_contrato_sem_pagamento_a_mais_recusa(self):
        loc = self._contrato_pago(pago=220)
        r = self._devolver(loc, 10)
        self.assertEqual((r.tipo, r.msg), ("danger", "Este contrato não tem pagamento a mais para devolver."))
        self.assertEqual(self._caixa(loc), [])

    def test_contrato_que_nao_existe(self):
        r = self._devolver(99999999, 10)
        self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, "/locacoes", "danger", "Contrato não encontrado. Volte à lista e abra de novo."))

    def test_campos_invalidos_sao_recusados_sem_gravar(self):
        loc = self._contrato_pago()
        casos = [
            ({"valor": "0"}, "O valor da devolução precisa ser maior que zero."),
            ({"valor": "-5"}, "O valor da devolução precisa ser maior que zero."),
            ({"forma_pagamento": "cheque"}, "Escolha a forma de pagamento entre as da lista"),
            ({"data_hora": "31/02/2026"}, "A data da devolução"),
            ({"responsavel": "x" * 500}, "O nome de quem devolveu"),
        ]
        for extra, trecho in casos:
            dados = {"valor": "10", "forma_pagamento": "PIX", "responsavel": "Renato", "data_hora": ""}
            dados.update(extra)
            r = self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", dados)
            self.assertEqual((r.status, r.tipo), (303, "danger"), (extra, r.msg))
            self.assertIn(trecho, r.msg, extra)
        self.assertEqual(self._caixa(loc), [])

    def test_o_mesmo_envio_repetido_nao_devolve_duas_vezes(self):
        loc = self._contrato_pago()
        dados = {"valor": "30", "forma_pagamento": "PIX", "responsavel": "Renato", "data_hora": "", "envio_id": "devolucao-teste-" + "x" * 20}
        primeiro = self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", dados)
        segundo = self._pedido("POST", f"/locacoes/{loc}/devolucao-ao-cliente", dados)
        self.assertEqual(primeiro.tipo, "success", primeiro.msg)
        self.assertEqual(len(self._caixa(loc)), 1)
        self.assertEqual((segundo.status, segundo.caminho), (303, f"/locacoes/{loc}"))

    def test_depois_de_devolver_tudo_o_contrato_nao_aceita_mais_pagamento(self):
        loc = self._contrato_pago()
        self._devolver(loc, 80)
        conn = get_connection()
        try:
            self.assertEqual(valor_disponivel_para_pagamento(conn, loc), 0.0)
        finally:
            conn.close()
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "10", "data_hora": ""})
        self.assertEqual(r.tipo, "danger", r.msg)

    def test_o_registro_de_atividade_diz_quem_devolveu_quanto_e_de_qual_contrato(self):
        loc = self._contrato_pago()
        with self.assertLogs("locacao", level="WARNING") as capturado:
            self._devolver(loc, 40)
        linha = next(l for l in capturado.output if "[ATIVIDADE]" in l and "Devolução de" in l)
        self.assertIn("R$ 40,00", linha)
        self.assertIn(f"contrato {loc}", linha)
        self.assertIn("R$ 40,00", linha)                                  # o que ainda falta devolver


class TestCaixaDaDevolucao(_Base):
    def _lancamento(self, loc):
        return self._um("SELECT id FROM movimentacoes WHERE locacao_id=?", loc)

    def _editar_lanc(self, lanc, **campos):
        dados = {"tipo": "saida", "valor": "50", "data": "2026-09-05", "categoria": "Devolução ao cliente", "descricao": "ajuste", "forma_pagamento": "", "responsavel": "",
                 "motivo": "conferência do teste", "versao": ""}
        dados.update(campos)
        return self._pedido("POST", f"/financeiro/movimentacao/{lanc}/editar", dados)

    def test_a_devolucao_aparece_no_caixa_como_saida(self):
        loc = self._contrato_pago()
        self._devolver(loc, 80)
        r = self._pedido("GET", "/financeiro?tab=movimentacoes")
        self.assertIn(f"Devolução ao cliente — contrato {self.numero}", r.corpo)

    def test_corrigir_o_valor_da_devolucao_refaz_o_pagamento_a_mais(self):
        loc = self._contrato_pago()
        self._devolver(loc, 50)
        lanc = self._lancamento(loc)
        r = self._editar_lanc(lanc, valor="20")
        self.assertEqual((r.tipo, r.msg), ("success", "Lançamento corrigido."), r.msg)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 60.0)

    def test_nao_deixa_a_devolucao_passar_do_que_o_contrato_tem_a_devolver(self):
        loc = self._contrato_pago()
        self._devolver(loc, 50)
        lanc = self._lancamento(loc)
        r = self._editar_lanc(lanc, valor="80.01")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("pode ir até R$ 80,00", r.msg)
        self.assertEqual(self._um("SELECT valor FROM movimentacoes WHERE id=?", lanc), 50.0)
        self.assertEqual(self._editar_lanc(lanc, valor="80").tipo, "success")             # exatamente o que tem a devolver pode

    def test_a_devolucao_continua_sendo_saida(self):
        loc = self._contrato_pago()
        self._devolver(loc, 50)
        lanc = self._lancamento(loc)
        r = self._editar_lanc(lanc, tipo="entrada")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("continua sendo saída", r.msg)
        self.assertEqual(self._um("SELECT tipo FROM movimentacoes WHERE id=?", lanc), "saida")

    def test_excluir_a_devolucao_faz_o_pagamento_a_mais_voltar_a_aparecer(self):
        loc = self._contrato_pago()
        self._devolver(loc, 80)
        self.assertEqual(self._financeiro(loc)["pago_a_mais"], 0.0)
        r = self._pedido("POST", f"/financeiro/movimentacao/{self._lancamento(loc)}/excluir", {"motivo": "lançada por engano"})
        self.assertEqual(r.tipo, "success", r.msg)
        f = self._financeiro(loc)
        self.assertEqual((f["pago_a_mais"], f["devolvido_ao_cliente"], f["valor_pago"]), (80.0, 0.0, 300.0))
        self.assertIn("Pago a mais: R$ 80,00", self._pedido("GET", f"/locacoes/{loc}").corpo)


class TestExcluirOContratoComDevolucao(_Base):
    def test_excluir_pede_confirmacao_mesmo_quando_tudo_ja_voltou_ao_cliente(self):
        loc = self._contrato_pago(pago=220)
        self._sql("INSERT INTO movimentacoes (tipo, valor, data, categoria, locacao_id) VALUES ('saida', 220, '2026-09-04', 'Devolução ao cliente', ?)", loc)
        conn = get_connection()
        try:
            self.assertEqual(valor_pago_no_contrato(conn, loc), 0.0)
            self.assertEqual(devolvido_ao_cliente(conn, loc), 220.0)
        finally:
            conn.close()
        r = self._pedido("POST", f"/locacoes/{loc}/excluir", {"confirmar_exclusao": ""})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("R$ 220,00 de pagamento registrado (e R$ 220,00 já devolvidos ao cliente", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE id=?", loc), 1)

    def test_excluir_apaga_do_caixa_a_entrada_e_a_devolucao_do_contrato(self):
        loc = self._contrato_pago()
        self._devolver(loc, 80)
        outra = self._sql("INSERT INTO movimentacoes (tipo, valor, data, categoria) VALUES ('saida', 7, '2026-09-04', 'Material') RETURNING id")[0][0]
        r = self._pedido("POST", f"/locacoes/{loc}/excluir", {"confirmar_exclusao": "1"})
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        # o banco zera locacao_id sozinho quando o contrato some: por isso a devolução é procurada pela categoria, não pela ligação
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE categoria='Devolução ao cliente'"), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE id=?", outra), 1)           # o que não é do contrato fica
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE tipo='entrada' AND conta_receber_id IN (SELECT id FROM contas_receber WHERE locacao_id=?)", loc), 0)


class TestMigracaoDez(unittest.TestCase):
    """Banco de antes (sem movimentacoes.locacao_id) ganha a coluna e o índice, sem perder nada, e repetir não estraga."""

    def test_banco_na_versao_9_ganha_a_coluna_e_o_indice_e_os_dados_ficam(self):
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(
                os.environ, {"LOCACAO_SENHA_ADMIN": "s1", "LOCACAO_SENHA_OPERADOR": "s2"}):
            caminho = Path(pasta) / "antigo.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('saida', 12.5, '2026-09-01', 'Material', 'cabo')")
            conn.execute("DROP INDEX idx_movimentacoes_locacao")
            conn.execute("ALTER TABLE movimentacoes DROP COLUMN locacao_id")
            conn.execute("PRAGMA user_version = 9")
            conn.commit()
            colunas = {r[1] for r in conn.execute("PRAGMA table_info(movimentacoes)")}
            conn.close()
            self.assertNotIn("locacao_id", colunas)
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            try:
                colunas = {r[1] for r in conn.execute("PRAGMA table_info(movimentacoes)")}
                indices = {r[1] for r in conn.execute("PRAGMA index_list(movimentacoes)")}
                self.assertIn("locacao_id", colunas)
                self.assertIn("idx_movimentacoes_locacao", indices)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migracoes_mod.versao_atual())
                self.assertEqual(conn.execute("SELECT valor, descricao, locacao_id FROM movimentacoes").fetchall(), [(12.5, "cabo", None)])
                conn.row_factory = sqlite3.Row
                database_mod._ligar_devolucoes_ao_contrato(conn)                              # repetir não faz nada de novo
                database_mod._ligar_devolucoes_ao_contrato(conn)
            finally:
                conn.close()

    def test_banco_antigo_com_contrato_do_sistema_abre_sem_erro(self):
        """O recálculo dos contratos (a cada versão nova do sistema) roda ANTES das migrações numeradas e já consulta a coluna nova: ela tem de existir antes dele.
        Um banco de antes, com um contrato do sistema, não pode impedir o sistema de abrir (visto na base de 20 mil contratos)."""
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(
                os.environ, {"LOCACAO_SENHA_ADMIN": "s1", "LOCACAO_SENHA_OPERADOR": "s2"}):
            caminho = Path(pasta) / "antigo_com_contrato.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO clientes (nome, origem) VALUES ('C', 'sistema')")
            conn.execute("INSERT INTO locacoes (cliente_id, origem, valor_total, valor_original, numero_sistema) VALUES (1, 'sistema', 100, 100, 'X-1')")
            conn.execute("DELETE FROM config WHERE chave=?", (database_mod.CHAVE_CONFERENCIA_DOS_CONTRATOS,))      # a versão nova do sistema reconfere os contratos
            conn.execute("DROP INDEX idx_movimentacoes_locacao")
            conn.execute("ALTER TABLE movimentacoes DROP COLUMN locacao_id")
            conn.execute("PRAGMA user_version = 9")
            conn.commit()
            conn.close()
            database_mod.atualizar_esquema_do_arquivo(caminho)                                                         # não pode dar "no such column"
            conn = sqlite3.connect(caminho)
            try:
                self.assertIn("locacao_id", {r[1] for r in conn.execute("PRAGMA table_info(movimentacoes)")})
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0], 1)
            finally:
                conn.close()

    def test_banco_novo_ja_nasce_com_a_coluna_e_o_indice(self):
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(
                os.environ, {"LOCACAO_SENHA_ADMIN": "s1", "LOCACAO_SENHA_OPERADOR": "s2"}):
            caminho = Path(pasta) / "novo.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            try:
                self.assertIn("locacao_id", {r[1] for r in conn.execute("PRAGMA table_info(movimentacoes)")})
                self.assertIn("idx_movimentacoes_locacao", {r[1] for r in conn.execute("PRAGMA index_list(movimentacoes)")})
            finally:
                conn.close()

    def test_apagar_o_contrato_nao_deixa_devolucao_solta_nem_quebra_a_chave(self):
        """ON DELETE SET NULL: se um contrato sumir por outro caminho, a saída fica com locacao_id vazio em vez de impedir a exclusão."""
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(
                os.environ, {"LOCACAO_SENHA_ADMIN": "s1", "LOCACAO_SENHA_OPERADOR": "s2"}):
            caminho = Path(pasta) / "fk.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("PRAGMA foreign_keys = ON")
            try:
                conn.execute("INSERT INTO clientes (nome, origem) VALUES ('C', 'sistema')")
                conn.execute("INSERT INTO locacoes (cliente_id, origem, valor_total) VALUES (1, 'sistema', 10)")
                conn.execute("INSERT INTO movimentacoes (tipo, valor, data, locacao_id) VALUES ('saida', 1, '2026-09-01', 1)")
                conn.execute("DELETE FROM locacoes WHERE id=1")
                self.assertIsNone(conn.execute("SELECT locacao_id FROM movimentacoes").fetchone()[0])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
