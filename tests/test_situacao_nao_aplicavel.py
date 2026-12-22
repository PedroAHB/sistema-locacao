"""Testes: situação "Não aplicável" do contrato, ajuste MANUAL como o do pagamento (pedido do dono de 05/11/2026).

Regras decididas pelo dono:
- na tela do contrato, em Situação, o "Ajuste manual da situação do contrato" tem Automático (pelos prazos e relatórios) e Não aplicável (informação perdida ou contrato em dúvida); vale para
  contrato do sistema e antigo, e só volta ao normal quando a pessoa escolhe "Automático";
- o contrato "Não aplicável" SAI dos avisos de atraso (Devoluções vencidas, "Hoje e amanhã", pendentes do Dashboard), mas CONTINUA em "Equipamentos em campo" e no estoque: o saldo de equipamento
  vem dos relatórios e não depende da situação;
- a situação continua calculada em um lugar só (status_efetivo_sql); enquanto estiver Não aplicável, o botão "Marcar como não devolvido" não existe.

Rodar com:
    python -m unittest tests.test_situacao_nao_aplicavel
"""
import re
import sqlite3
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.routers.dashboard import _pendencias_do_painel
from app.database import get_connection
from app.relatorios_dados import devolucoes_vencidas, equipamentos_em_campo
from app.utils import STATUS_LABELS, calcular_saldo_locacao, status_efetivo_sql
from app.utils.estoque import calcular_uso_equipamentos
from tests.test_resumo_de_locacao import Servidor, paragrafos

RAIZ = Path(__file__).resolve().parent.parent
ETIQUETA = '<span class="pill pill-warn">com defeito</span>'


class TestSituacaoNaoAplicavel(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = None

    def _base(self):
        if self.base is None:
            type(self).base = {"cavalete": self._equipamento("Cavalete Tubular"), "n": 0}
        return self.base

    def _contrato(self, quantidade=5, inicio="2026-09-01T08:00", termino="2026-09-08T08:00"):
        """Um contrato novo de um cliente novo (marcar "não devolvido" deixa o cliente inativo): (cliente, contrato, item, número). Com o padrão, o prazo já passou e nada voltou: Pendente."""
        base = self._base()
        base["n"] += 1
        numero = f"NA-{base['n']}"
        cli = self._cliente_completo(f"Cliente Nao Aplicavel {base['n']}")
        r, loc = self._gerar(cli, [(base["cavalete"], quantidade, "semana")], numero=numero, inicio=inicio, termino=termino)
        self.assertIsNotNone(loc, r.msg)
        return cli, loc, self._itens(loc)[0], numero

    def _situacao(self, loc):
        return self._um(f"SELECT ({status_efetivo_sql('l')}) FROM locacoes l WHERE l.id=?", loc)

    def _devolver(self, loc, item, quantidade, tipo="devolucao_parcial", quando="2026-09-05T08:00", **extra):
        r = self._relatorio(loc, tipo, f"REL-NA-{self._n()}", quando, mov=[(item, quantidade, "")], **extra)
        self.assertEqual(r.tipo, "success", r.msg)

    def _ajustar(self, loc, situacao_manual=None):
        """Salva a situação da ficha como a tela faz: o pagamento como está e o ajuste manual escolhido (sem ele, o formulário de antes)."""
        dados = {"status_financeiro": self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc)}
        if situacao_manual is not None:
            dados["situacao_manual"] = situacao_manual
        return self._pedido("POST", f"/locacoes/{loc}/status", dados)

    def _manual(self, loc):
        return self._um("SELECT situacao_manual FROM locacoes WHERE id=?", loc)

    # ---- o banco e o rótulo
    def test_a_coluna_do_ajuste_manual_existe_e_nasce_vazia(self):
        colunas = {c[1]: c for c in self._sql("PRAGMA table_info(locacoes)")}
        self.assertIn("situacao_manual", colunas)
        self.assertEqual(colunas["situacao_manual"][3], 0)                          # pode ficar vazia: é o "Automático"
        _cli, loc, _item, _n = self._contrato()
        self.assertIsNone(self._manual(loc))
        self.assertEqual(self._situacao(loc), "pendente")

    def test_banco_antigo_ganha_a_coluna_ao_subir(self):
        caminho = Path(database_mod.DATA_DIR) / "banco_antigo_situacao.db"
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        conn.execute("ALTER TABLE locacoes DROP COLUMN situacao_manual")
        conn.commit()
        self.assertNotIn("situacao_manual", [c[1] for c in conn.execute("PRAGMA table_info(locacoes)")])
        conn.close()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        coluna = next(c for c in conn.execute("PRAGMA table_info(locacoes)") if c[1] == "situacao_manual")
        conn.close()
        self.assertEqual((coluna[2], coluna[3]), ("TEXT", 0))

    def test_a_situacao_nova_tem_rotulo_e_cor(self):
        self.assertEqual(STATUS_LABELS["nao_aplicavel"], ("Não aplicável", "pill-muted"))

    # ---- a situação
    def test_o_ajuste_manual_vale_sobre_qualquer_situacao_e_automatico_devolve_a_de_antes(self):
        agora = datetime.now()
        casos = {}
        _c, casos["pendente"], _i, _n = self._contrato()
        _c, casos["andamento"], _i, _n = self._contrato(inicio=agora.strftime("%Y-%m-%dT08:00"), termino="2030-01-01T08:00")
        _c, casos["devolvido_parcial"], item, _n = self._contrato()
        self._devolver(casos["devolvido_parcial"], item, 2)
        _c, casos["encerrado"], item, _n = self._contrato()
        self._devolver(casos["encerrado"], item, 5, tipo="devolucao_total", quando="2026-09-08T08:00")
        _c, casos["devolvido_danificado"], item, _n = self._contrato()
        self._devolver(casos["devolvido_danificado"], item, 5, tipo="devolucao_total", quando="2026-09-08T08:00", com_defeito="1")
        _c, casos["nao_devolvido"], _i, _n = self._contrato()
        self.assertEqual(self._pedido("POST", f"/locacoes/{casos['nao_devolvido']}/nao-devolvido", {}).tipo, "success")
        for esperada, loc in casos.items():
            with self.subTest(situacao=esperada):
                self.assertEqual(self._situacao(loc), esperada)
                self.assertEqual(self._ajustar(loc, "nao_aplicavel").tipo, "success")
                self.assertEqual(self._situacao(loc), "nao_aplicavel")
                self.assertEqual(self._ajustar(loc, "automatico").tipo, "success")
                self.assertEqual(self._situacao(loc), esperada)
                self.assertIsNone(self._manual(loc))

    def test_contrato_antigo_da_planilha_tambem_aceita_o_ajuste(self):
        cli = self._cliente_completo("Cliente Antigo Nao Aplicavel")
        loc = self._contrato_antigo(cli, "Contrato 9", "2021-05-05")
        self.assertEqual(self._situacao(loc), "encerrado")
        r = self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "pago", "status_operacional": "encerrado", "situacao_manual": "nao_aplicavel"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._situacao(loc), "nao_aplicavel")
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "encerrado")        # o encerramento gravado não muda
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "pago", "status_operacional": "encerrado", "situacao_manual": "automatico"}).tipo, "success")
        self.assertEqual(self._situacao(loc), "encerrado")

    # ---- a rota
    def test_formulario_sem_o_campo_nao_mexe_no_ajuste_e_valor_torto_e_recusado(self):
        _cli, loc, _item, _n = self._contrato()
        self.assertEqual(self._ajustar(loc, "nao_aplicavel").tipo, "success")
        self.assertEqual(self._ajustar(loc).tipo, "success")                           # o formulário de antes não manda o campo: continua como estava
        self.assertEqual(self._manual(loc), "nao_aplicavel")
        recusado = self._ajustar(loc, "qualquer-coisa")
        self.assertEqual(recusado.tipo, "danger")
        self.assertIn("Ajuste da situação do contrato inválido", recusado.msg)
        self.assertEqual(self._manual(loc), "nao_aplicavel")
        self.assertEqual(self._ajustar(loc, "automatico").tipo, "success")             # a tela sempre manda uma das duas opções
        self.assertIsNone(self._manual(loc))

    def test_ajustar_a_situacao_nao_mexe_no_pagamento_nem_no_saldo_de_equipamento(self):
        _cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 2)
        conn = get_connection()
        try:
            antes = (calcular_saldo_locacao(conn, loc)[1], self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc),
                     calcular_uso_equipamentos(conn))
            self.assertEqual(self._ajustar(loc, "nao_aplicavel").tipo, "success")
            depois = (calcular_saldo_locacao(conn, loc)[1], self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc),
                      calcular_uso_equipamentos(conn))
        finally:
            conn.close()
        self.assertEqual(antes, depois)
        self.assertEqual(antes[0], 3)                                                  # as 3 peças que ainda estão com o cliente continuam contando

    # ---- as telas
    def test_a_ficha_do_contrato_tem_o_ajuste_manual_e_mostra_o_que_esta_escolhido(self):
        _cli, loc, _item, _n = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        for trecho in ('id="campo-situacao-manual"', 'name="situacao_manual"', "Ajuste manual da situação do contrato", 'id="ajuda-situacao-manual"',
                       "Automático (pelos prazos e relatórios)", "Não aplicável (informação perdida ou contrato em dúvida)"):
            self.assertIn(trecho, corpo)
        self.assertRegex(corpo, r'<option value="automatico"\s+selected>')
        self.assertNotRegex(corpo, r'<option value="nao_aplicavel"\s+selected>Não aplicável \(informação')
        self._ajustar(loc, "nao_aplicavel")
        marcado = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertRegex(marcado, r'<option value="nao_aplicavel"\s+selected>Não aplicável \(informação')
        self.assertIn('<span class="pill pill-muted">Não aplicável</span>', marcado)

    def test_a_ficha_de_contrato_antigo_tambem_tem_o_ajuste(self):
        cli = self._cliente_completo("Cliente Antigo Ficha")
        loc = self._contrato_antigo(cli, "Contrato 10", "2021-05-05")
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn('name="situacao_manual"', corpo)
        self.assertIn('name="status_operacional"', corpo)                             # o encerramento do contrato antigo continua como era

    def test_a_lista_filtra_por_nao_aplicavel_e_pendente_nao_o_inclui(self):
        _c1, ajustado, _i1, n1 = self._contrato()
        _c2, comum, _i2, n2 = self._contrato()
        self._ajustar(ajustado, "nao_aplicavel")
        filtrada = self._pedido("GET", "/locacoes?status_operacional=nao_aplicavel").corpo
        self.assertIn(n1, filtrada)
        self.assertNotIn(n2, filtrada)
        self.assertIn('<option value="nao_aplicavel" selected>Não aplicável</option>', filtrada)
        self.assertIn('<span class="pill pill-muted">Não aplicável</span>', filtrada)
        pendentes = self._pedido("GET", "/locacoes?status_operacional=pendente").corpo
        self.assertIn(n2, pendentes)
        self.assertNotIn(n1, pendentes)
        self.assertRegex(self._pedido("GET", "/locacoes").corpo, r'<option value="nao_aplicavel"\s*>Não aplicável</option>')

    def test_ficha_do_cliente_dashboard_relatorio_de_contratos_e_resumo_conhecem_a_situacao(self):
        base = self._base()
        base["n"] += 1
        inicio = datetime.now().replace(day=1, hour=8, minute=0, second=0, microsecond=0)
        cli = self._cliente_completo("Cliente do Mes Nao Aplicavel")
        r, loc = self._gerar(cli, [(base["cavalete"], 3, "semana")], numero=f"NM-{base['n']}", inicio=inicio.strftime("%Y-%m-%dT%H:%M"), termino=(inicio + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"))
        self.assertIsNotNone(loc, r.msg)
        self._ajustar(loc, "nao_aplicavel")
        self.assertIn("Não aplicável", self._pedido("GET", f"/clientes/{cli}").corpo)
        self.assertIn("Não aplicável", self._pedido("GET", "/").corpo)
        relatorio = self._pedido("GET", f"/relatorios/locacoes?situacao=nao_aplicavel&inicio={inicio:%Y-%m-%d}&fim={(inicio + timedelta(days=5)):%Y-%m-%d}").corpo
        self.assertIn(f"NM-{base['n']}", relatorio)
        self.assertIn('<option value="nao_aplicavel" selected>Não aplicável</option>', relatorio)
        self.assertIn(f"Contrato NM-{base['n']} — Não aplicável", paragrafos(self._documento(cli, contratos=[loc]).bytes))

    def test_a_etiqueta_com_defeito_continua_ao_lado_do_nao_aplicavel(self):
        _cli, loc, item, numero = self._contrato()
        self._devolver(loc, item, 2, com_defeito="1")
        self._ajustar(loc, "nao_aplicavel")
        self.assertIn(ETIQUETA, self._pedido("GET", f"/locacoes?q={numero}").corpo)         # a situação não diz "danificado": a etiqueta segue valendo

    # ---- os avisos saem, o controle físico fica
    def test_nao_aplicavel_sai_dos_avisos_de_atraso_e_volta_com_o_automatico(self):
        _cli, loc, _item, _n = self._contrato()
        conn = get_connection()
        try:
            def avisos():
                return {"vencidas": any(l["locacao_id"] == loc for l in devolucoes_vencidas(conn)), "painel": any(l["id"] == loc for l in _pendencias_do_painel(conn, date.today())["contratos_pendentes_devolucao"])}
            self.assertEqual(avisos(), {"vencidas": True, "painel": True})
            self._ajustar(loc, "nao_aplicavel")
            self.assertEqual(avisos(), {"vencidas": False, "painel": False})
            self._ajustar(loc, "automatico")
            self.assertEqual(avisos(), {"vencidas": True, "painel": True})
        finally:
            conn.close()

    def test_nao_aplicavel_continua_em_equipamentos_em_campo_e_o_que_voltou_nao_entra(self):
        _cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 2)                                                    # 3 peças ainda com o cliente
        _cli2, devolvido, item2, _n2 = self._contrato()
        self._devolver(devolvido, item2, 5, tipo="devolucao_total", quando="2026-09-08T08:00")
        self._ajustar(loc, "nao_aplicavel")
        self._ajustar(devolvido, "nao_aplicavel")
        conn = get_connection()
        try:
            detalhe, _resumo = equipamentos_em_campo(conn)
        finally:
            conn.close()
        em_campo = [l for l in detalhe if l["locacao_id"] == loc]
        self.assertEqual(sum(l["quantidade"] for l in em_campo), 3)
        self.assertEqual({l["situacao"] for l in em_campo}, {"nao_aplicavel"})
        self.assertEqual([l for l in detalhe if l["locacao_id"] == devolvido], [])      # sem peça com o cliente, não há o que mostrar
        self.assertEqual(self._pedido("GET", "/relatorios/equipamentos-em-campo").status, 200)

    # ---- "Marcar como não devolvido"
    def test_o_botao_de_nao_devolvido_some_enquanto_o_contrato_esta_nao_aplicavel_e_a_rota_recusa(self):
        _cli, loc, _item, _n = self._contrato()
        acao = f'action="/locacoes/{loc}/nao-devolvido"'
        self.assertIn(acao, self._pedido("GET", f"/locacoes/{loc}").corpo)
        self._ajustar(loc, "nao_aplicavel")
        self.assertNotIn(acao, self._pedido("GET", f"/locacoes/{loc}").corpo)
        recusa = self._pedido("POST", f"/locacoes/{loc}/nao-devolvido", {})
        self.assertEqual(recusa.tipo, "danger")
        self.assertIn("situação ajustada como Não aplicável", recusa.msg)
        self.assertEqual(self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc), "aberto")
        self._ajustar(loc, "automatico")
        self.assertIn(acao, self._pedido("GET", f"/locacoes/{loc}").corpo)
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/nao-devolvido", {}).tipo, "success")

    # ---- os textos
    def test_o_readme_e_a_ajuda_explicam_o_ajuste(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn("sete situações", readme)
        self.assertIn("**Não aplicável** (cinza)", readme)
        self.assertIn("continua em **Equipamentos em campo** e no estoque", readme)
        _cli, loc, _item, _n = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn('sai dos avisos de atraso (Devoluções vencidas, Hoje e amanhã e Dashboard)', corpo)
        self.assertIn('continua em "Equipamentos em campo" e no estoque', corpo)


if __name__ == "__main__":
    unittest.main()
