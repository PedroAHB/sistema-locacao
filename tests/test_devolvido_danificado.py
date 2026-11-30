"""Testes: situação "Devolvido danificado" do contrato (pedido do dono de 05/11/2026) e o texto do "Não aplicável".

Regras decididas pelo dono:
- cada relatório (devolução parcial ou total, troca, assistência técnica) ganha a caixa "Algum equipamento voltou com defeito"; a remessa só entrega equipamento e não tem a caixa;
- o contrato só vira "Devolvido danificado" quando TODO o equipamento voltou (a mesma regra do "Devolvido") e algum relatório dele foi marcado; enquanto ainda há peça com o cliente, a situação continua
  a de antes (Pendente de devolução, Devolvido parcial, Não devolvido) e o contrato ganha a etiqueta "com defeito";
- a situação continua calculada em um lugar só (status_efetivo_sql): corrigir o relatório e tirar a marca devolve o contrato a "Devolvido";
- "Não aplicável" (pagamento) já existia: só o texto de ajuda e o rótulo da opção ficaram mais claros.

Rodar com:
    python -m unittest tests.test_devolvido_danificado
"""
import re
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import STATUS_LABELS, status_efetivo_sql
from tests.test_resumo_de_locacao import Servidor, paragrafos

RAIZ = Path(__file__).resolve().parent.parent / "app"
ETIQUETA = '<span class="pill pill-warn">com defeito</span>'


class TestDevolvidoDanificado(Servidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = None

    def _base(self):
        if self.base is None:
            type(self).base = {"cavalete": self._equipamento("Cavalete Tubular"), "compressor": self._equipamento("Compressor de Ar", tipo="pacote_periodo", diaria=120.0, semana=230.0,
                                                                                                                quinzena=290.0, mes=370.0), "n": 0}
        return self.base

    def _contrato(self, quantidade=5, inicio="2026-09-01T08:00", termino="2026-09-08T08:00"):
        """Um contrato novo de um cliente novo (marcar "não devolvido" deixa o cliente inativo): (cliente, contrato, item, número)."""
        base = self._base()
        base["n"] += 1
        numero = f"DD-{base['n']}"
        cli = self._cliente_completo(f"Cliente Danificado {base['n']}")
        r, loc = self._gerar(cli, [(base["cavalete"], quantidade, "semana")], numero=numero, inicio=inicio, termino=termino)
        self.assertIsNotNone(loc, r.msg)
        return cli, loc, self._itens(loc)[0], numero

    def _situacao(self, loc):
        return self._um(f"SELECT ({status_efetivo_sql('l')}) FROM locacoes l WHERE l.id=?", loc)

    def _devolver(self, loc, item, quantidade, numero, tipo="devolucao_parcial", quando="2026-09-05T08:00", **extra):
        numero = f"{numero}-{self._n()}"                                  # o número do relatório é único no sistema inteiro
        r = self._relatorio(loc, tipo, numero, quando, mov=[(item, quantidade, "")], **extra)
        self.assertEqual(r.tipo, "success", r.msg)
        return self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? AND numero=?", loc, numero)

    # ---- o banco
    def test_a_coluna_do_relatorio_nasce_zerada_e_o_relatorio_sem_a_caixa_nao_marca_defeito(self):
        colunas = {c[1]: c for c in self._sql("PRAGMA table_info(relatorios_devolucao)")}
        self.assertIn("com_defeito", colunas)
        self.assertEqual((colunas["com_defeito"][3], colunas["com_defeito"][4]), (1, "0"))         # NOT NULL e padrão 0
        _cli, loc, item, _numero = self._contrato()
        rel = self._devolver(loc, item, 5, "REL-A", tipo="devolucao_total")
        self.assertEqual(self._um("SELECT com_defeito FROM relatorios_devolucao WHERE id=?", rel), 0)

    def test_banco_antigo_ganha_a_coluna_ao_subir(self):
        caminho = Path(database_mod.DATA_DIR) / "banco_antigo.db"
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        conn.execute("ALTER TABLE relatorios_devolucao DROP COLUMN com_defeito")
        conn.commit()
        self.assertNotIn("com_defeito", [c[1] for c in conn.execute("PRAGMA table_info(relatorios_devolucao)")])
        conn.close()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        coluna = next(c for c in conn.execute("PRAGMA table_info(relatorios_devolucao)") if c[1] == "com_defeito")
        conn.close()
        self.assertEqual((coluna[2], coluna[3], coluna[4]), ("INTEGER", 1, "0"))

    # ---- a situação
    def test_a_situacao_nova_tem_rotulo_e_cor(self):
        self.assertEqual(STATUS_LABELS["devolvido_danificado"], ("Devolvido danificado", "pill-warn"))

    def test_tudo_devolvido_sem_defeito_continua_devolvido(self):
        _cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 2, "REL-A")
        self._devolver(loc, item, 3, "REL-B", tipo="devolucao_total", quando="2026-09-08T08:00")
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_tudo_devolvido_com_defeito_vira_devolvido_danificado(self):
        _cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00", com_defeito="1")
        self.assertEqual(self._situacao(loc), "devolvido_danificado")

    def test_defeito_numa_devolucao_parcial_so_vale_quando_o_resto_voltar(self):
        cli, loc, item, numero = self._contrato()
        self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        self.assertEqual(self._situacao(loc), "devolvido_parcial")                      # ainda há peça com o cliente: a situação não muda
        lista = self._pedido("GET", f"/locacoes?q={numero}").corpo
        self.assertIn(ETIQUETA, lista)
        self.assertIn("Devolvido parcial", lista)
        self._devolver(loc, item, 3, "REL-B", tipo="devolucao_total", quando="2026-09-08T08:00")          # a devolução do resto não precisa de marca: a primeira já vale
        self.assertEqual(self._situacao(loc), "devolvido_danificado")

    def test_troca_com_defeito_com_equipamento_ainda_fora_deixa_a_situacao_e_poe_a_etiqueta(self):
        _cli, loc, item, numero = self._contrato()
        r = self._relatorio(loc, "troca_parcial", "REL-T", "2026-09-04T10:00", mov=[(item, 1, "", self._base()["compressor"])], motivo="Motor com defeito", com_defeito="1")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._situacao(loc), "pendente")                                # o prazo passou e ainda há equipamento com o cliente
        self.assertIn(ETIQUETA, self._pedido("GET", f"/locacoes?q={numero}").corpo)

    def test_assistencia_tecnica_marcada_com_defeito_poe_a_etiqueta_e_nao_muda_a_situacao(self):
        _cli, loc, item, numero = self._contrato()
        antes = self._situacao(loc)
        self._devolver(loc, item, 5, "REL-S", tipo="assistencia_tecnica", com_defeito="1", causa_provavel="x", servico_realizado="y")
        self.assertEqual(self._situacao(loc), antes)                                     # o técnico conserta na obra: o equipamento segue com o cliente (decisão do dono, 10/11/2026)
        self.assertIn(ETIQUETA, self._pedido("GET", f"/locacoes?q={numero}").corpo)

    def test_remessa_nao_tem_defeito_nem_com_a_caixa_marcada_a_mao(self):
        _cli, loc, item, _n = self._contrato()
        r = self._relatorio(loc, "remessa", f"REL-R-{loc}", "2026-09-03T09:00", mov=[], novo_equipamento_id=[self._base()["compressor"]], nova_quantidade=["1"], novo_periodo=["semana"],
                            novo_numero_controle=[""], com_defeito="1")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT com_defeito FROM relatorios_devolucao WHERE locacao_id=? AND numero=?", loc, f"REL-R-{loc}"), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=? AND com_defeito=1", loc), 0)

    def test_corrigir_o_relatorio_marca_e_desmarca_e_a_situacao_acompanha(self):
        _cli, loc, item, _n = self._contrato()
        rel = self._devolver(loc, item, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00")
        self.assertEqual(self._situacao(loc), "encerrado")
        numero_rel = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rel)
        corrigir = lambda **extra: self._editar_relatorio(loc, rel, "devolucao_total", numero_rel, "2026-09-08T08:00", mov=[(item, 5, "")], **extra)
        self.assertEqual(corrigir(com_defeito="1").tipo, "success")
        self.assertEqual(self._situacao(loc), "devolvido_danificado")
        self.assertEqual(corrigir().tipo, "success")                                       # sem a caixa: a marca sai
        self.assertEqual(self._situacao(loc), "encerrado")
        self.assertEqual(self._um("SELECT com_defeito FROM relatorios_devolucao WHERE id=?", rel), 0)

    def test_nao_devolvido_continua_nao_devolvido_mesmo_com_relatorio_com_defeito(self):
        _cli, loc, item, numero = self._contrato()
        self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/nao-devolvido", {}).tipo, "success")
        self.assertEqual(self._situacao(loc), "nao_devolvido")
        self.assertIn(ETIQUETA, self._pedido("GET", f"/locacoes?q={numero}").corpo)

    def test_contrato_antigo_da_planilha_nao_muda(self):
        cli = self._cliente_completo("Cliente Antigo do Defeito")
        loc = self._contrato_antigo(cli, "Contrato 8", "2021-05-05")
        self.assertEqual(self._situacao(loc), "encerrado")

    # ---- as telas
    def test_o_formulario_do_relatorio_tem_a_caixa_e_a_remessa_a_esconde(self):
        _cli, loc, item, _n = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        self.assertIn('id="campo-com-defeito"', corpo)
        self.assertIn('name="com_defeito" value="1" id="caixa-com-defeito"', corpo)
        self.assertIn("Algum equipamento voltou com defeito (danificado)", corpo)
        self.assertNotRegex(corpo, r'id="caixa-com-defeito"\s+checked')
        js = (RAIZ / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        self.assertIn("campoComDefeito.style.display = eh_remessa ? 'none' : '';", js)
        rel = self._devolver(loc, item, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00", com_defeito="1")
        self.assertRegex(self._pedido("GET", f"/locacoes/{loc}/relatorio/{rel}/editar").corpo, r'id="caixa-com-defeito"\s+checked')

    def test_a_ficha_do_relatorio_diz_se_voltou_com_defeito(self):
        _cli, loc, item, _n = self._contrato()
        a = self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        b = self._devolver(loc, item, 3, "REL-B", tipo="devolucao_total", quando="2026-09-08T08:00")
        self.assertIn("Sim, com defeito", self._pedido("GET", f"/locacoes/{loc}/relatorio/{a}").corpo)
        sem = self._pedido("GET", f"/locacoes/{loc}/relatorio/{b}").corpo
        self.assertIn("Equipamento voltou com defeito", sem)
        self.assertNotIn("Sim, com defeito", sem)
        self.assertEqual(self._relatorio(loc, "remessa", f"REL-R-{loc}", "2026-09-03T09:00", mov=[], novo_equipamento_id=[self._base()["compressor"]], nova_quantidade=["1"], novo_periodo=["semana"],
                                         novo_numero_controle=[""]).tipo, "success")
        remessa = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? AND numero=?", loc, f"REL-R-{loc}")
        self.assertNotIn("Equipamento voltou com defeito", self._pedido("GET", f"/locacoes/{loc}/relatorio/{remessa}").corpo)

    def test_a_lista_de_contratos_filtra_por_devolvido_danificado_e_devolvido_nao_o_inclui(self):
        _c1, danificado, i1, n1 = self._contrato()
        self._devolver(danificado, i1, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00", com_defeito="1")
        _c2, inteiro, i2, n2 = self._contrato()
        self._devolver(inteiro, i2, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00")
        filtrada = self._pedido("GET", "/locacoes?status_operacional=devolvido_danificado").corpo
        self.assertIn(n1, filtrada)
        self.assertNotIn(n2, filtrada)
        self.assertIn('<option value="devolvido_danificado" selected>Devolvido danificado</option>', filtrada)
        self.assertNotIn(ETIQUETA, filtrada)                       # a situação já diz "danificado": sem etiqueta repetida
        devolvidos = self._pedido("GET", "/locacoes?status_operacional=encerrado").corpo
        self.assertIn(n2, devolvidos)
        self.assertNotIn(n1, devolvidos)
        self.assertRegex(self._pedido("GET", "/locacoes").corpo, r'<option value="devolvido_danificado"\s*>Devolvido danificado</option>')

    def test_a_ficha_do_contrato_mostra_a_situacao_ou_a_etiqueta_e_o_defeito_em_cada_relatorio(self):
        _cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        parcial = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertEqual(parcial.count(ETIQUETA), 3)                               # no alto, na linha da tabela de relatórios e no cartão do relatório
        self.assertRegex(parcial, r'Devolvido parcial</span>\s*<span class="pill pill-warn">com defeito</span>')         # a do alto fica junto da situação
        self._devolver(loc, item, 3, "REL-B", tipo="devolucao_total", quando="2026-09-08T08:00")
        final = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Devolvido danificado", final)
        cabecalho = final.split('<span class="pill pill-warn">Devolvido danificado</span>')[1][:200]
        self.assertNotIn("com defeito", cabecalho)                                  # a situação já diz; a etiqueta do alto sai

    def test_a_ficha_do_cliente_mostra_a_etiqueta_enquanto_ha_peca_fora(self):
        cli, loc, item, _n = self._contrato()
        self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        self.assertIn(ETIQUETA, self._pedido("GET", f"/clientes/{cli}").corpo)
        self._devolver(loc, item, 3, "REL-B", tipo="devolucao_total", quando="2026-09-08T08:00")
        ficha = self._pedido("GET", f"/clientes/{cli}").corpo
        self.assertIn("Devolvido danificado", ficha)
        self.assertNotIn(ETIQUETA, ficha)

    def test_o_dashboard_e_o_relatorio_de_contratos_conhecem_a_situacao_nova(self):
        base = self._base()
        base["n"] += 1
        inicio = datetime.now().replace(day=1, hour=8, minute=0, second=0, microsecond=0)
        cli = self._cliente_completo("Cliente do Mês")
        r, loc = self._gerar(cli, [(base["cavalete"], 3, "semana")], numero=f"DM-{base['n']}", inicio=inicio.strftime("%Y-%m-%dT%H:%M"), termino=(inicio + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"))
        self.assertIsNotNone(loc, r.msg)
        self._devolver(loc, self._itens(loc)[0], 3, "REL-A", tipo="devolucao_total", quando=(inicio + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"), com_defeito="1")
        self.assertEqual(self._situacao(loc), "devolvido_danificado")
        self.assertIn("Devolvido danificado", self._pedido("GET", "/").corpo)
        relatorio = self._pedido("GET", f"/relatorios/locacoes?situacao=devolvido_danificado&inicio={inicio:%Y-%m-%d}&fim={(inicio + timedelta(days=5)):%Y-%m-%d}").corpo
        self.assertIn(f"DM-{base['n']}", relatorio)
        self.assertIn('<option value="devolvido_danificado" selected>Devolvido danificado</option>', relatorio)

    def test_o_resumo_de_locacao_diz_devolvido_danificado(self):
        cli, loc, item, numero = self._contrato()
        self._devolver(loc, item, 5, "REL-A", tipo="devolucao_total", quando="2026-09-08T08:00", com_defeito="1")
        self.assertIn(f"Contrato {numero} — Devolvido danificado", paragrafos(self._documento(cli, contratos=[loc]).bytes))

    def test_o_nao_aplicavel_do_pagamento_ficou_explicado_na_ficha(self):
        _cli, loc, _item, _n = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Não aplicável (dúvida no pagamento ou informação perdida)", corpo)
        self.assertIn('Use "Não aplicável" quando há dúvida sobre o pagamento ou alguma informação do contrato se perdeu.', corpo)
        self.assertIn("devolvido danificado", corpo)                                  # a ajuda da situação explica a situação nova
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": "nao_aplicavel", "status_operacional": ""}).tipo, "success")
        self.assertEqual(self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), "nao_aplicavel")

    def test_o_formulario_do_relatorio_so_escreve_a_coluna_no_registro_do_proprio_relatorio(self):
        """A marca é do relatório: marcar um não mexe nos outros do mesmo contrato."""
        _cli, loc, item, _n = self._contrato()
        a = self._devolver(loc, item, 2, "REL-A", com_defeito="1")
        b = self._devolver(loc, item, 2, "REL-B")
        self.assertEqual((self._um("SELECT com_defeito FROM relatorios_devolucao WHERE id=?", a), self._um("SELECT com_defeito FROM relatorios_devolucao WHERE id=?", b)), (1, 0))
        self.assertTrue(re.search(r'"com_defeito"\)', (RAIZ / "edicao_simultanea.py").read_text(encoding="utf-8")))       # a edição simultânea também enxerga a coluna


if __name__ == "__main__":
    unittest.main()
