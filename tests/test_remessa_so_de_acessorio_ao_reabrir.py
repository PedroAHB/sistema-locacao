"""Testes: reabrir o sistema NÃO mexe nos relatórios feitos no sistema de hoje (COR-01 da revisão geral das telas de 10/11/2026).

O defeito: uma remessa só de acessório (sem nenhum equipamento) grava um relatório sem linhas em relatorio_movimentacoes, de propósito. A rotina de abertura que completava
os relatórios ANTIGOS da planilha (os que nasceram antes de existir essa tabela) tratava esse relatório como se fosse antigo e o completava, na abertura seguinte, com TODOS os
itens do contrato: a quantidade dobrava, um contrato devolvido voltava a ter peça com o cliente e o valor mudava.

A regra de hoje: o preenchimento dos relatórios antigos roda UMA vez por banco (na abertura em que a tabela ainda não existia) e só nas devoluções totais, que é o que a
migração dos relatórios antigos faz com todos eles. Depois disso, relatório sem linhas é um relatório de hoje feito de propósito.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_remessa_so_de_acessorio_ao_reabrir
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import calcular_saldo_locacao, status_efetivo_sql
from tests.ajuda_servidor import BaseComServidor


class TestReabrirNaoMexeNosRelatoriosDeHoje(BaseComServidor):
    def _acessorio(self):
        return self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda, status, ativo) VALUES (?, 'Acessórios', 'venda', 'unidade', 26.0, 'disponivel', 1) "
                         "RETURNING id", f"Broca {self._n()}")[0][0]

    def _remessa_so_de_acessorio(self, loc, acessorio, qtd=1, data="2026-09-05T10:00"):
        dados = self._dados_relatorio("remessa", f"RM-{self._n()}", data, ())
        dados.update({"acessorio_id": [acessorio], "acessorio_qtd": [qtd], "acessorio_linha": [""]})
        return self._pedido("POST", f"/locacoes/{loc}/relatorio/novo", dados)

    def _retrato(self, loc):
        """O que o contrato mostra: peças com o cliente, linhas dos relatórios, quantidades dos itens, situação e valores."""
        conn = database_mod.get_connection()
        try:
            _itens, em_posse = calcular_saldo_locacao(conn, loc)
            situacao = conn.execute(f"SELECT ({status_efetivo_sql('l')}) FROM locacoes l WHERE l.id=?", (loc,)).fetchone()[0]
        finally:
            conn.close()
        return {
            "em_posse": em_posse,
            "situacao": situacao,
            "linhas": [tuple(r) for r in self._sql("SELECT m.relatorio_id, m.locacao_item_id, m.quantidade FROM relatorio_movimentacoes m JOIN relatorios_devolucao r ON r.id=m.relatorio_id "
                                                   "WHERE r.locacao_id=? ORDER BY m.id", loc)],
            "itens": [tuple(r) for r in self._sql("SELECT id, quantidade FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)],
            "valores": tuple(self._sql("SELECT valor_total, valor_original, acessorios, status_operacional FROM locacoes WHERE id=?", loc)[0]),
        }

    def _reabrir(self):
        """O que acontece quando o sistema abre: atualiza o esquema e refaz os preenchimentos de dados antigos."""
        database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)

    def _contrato_de_10_pecas(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 10, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)[0]

    def test_remessa_so_de_acessorio_continua_sem_equipamento_depois_de_reabrir(self):
        loc, _item = self._contrato_de_10_pecas()
        r = self._remessa_so_de_acessorio(loc, self._acessorio(), 3)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        antes = self._retrato(loc)
        self.assertEqual((antes["em_posse"], antes["linhas"]), (10, []))
        self._reabrir()
        self._reabrir()                                                   # reabrir de novo também não muda nada
        self.assertEqual(self._retrato(loc), antes)

    def test_depois_de_devolver_parte_do_equipamento_a_remessa_de_acessorio_nao_devolve_nem_dobra_nada(self):
        loc, item = self._contrato_de_10_pecas()
        r = self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-04T10:00", [(item, 4, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        self._remessa_so_de_acessorio(loc, self._acessorio())
        antes = self._retrato(loc)
        self.assertEqual(antes["em_posse"], 6)
        self._reabrir()
        depois = self._retrato(loc)
        self.assertEqual(depois["em_posse"], 6)
        self.assertEqual(depois, antes)

    def test_contrato_devolvido_continua_devolvido_depois_de_uma_remessa_de_acessorio_e_de_reabrir(self):
        loc, item = self._contrato_de_10_pecas()
        a = self._acessorio()
        self._remessa_so_de_acessorio(loc, a, 2, "2026-09-02T10:00")
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-10T10:00", [(item, 10, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        antes = self._retrato(loc)
        self.assertEqual((antes["em_posse"], antes["situacao"]), (0, "encerrado"))
        self._reabrir()
        self.assertEqual(self._retrato(loc), antes)

    def test_a_remessa_com_equipamento_e_a_tela_do_relatorio_seguem_iguais_depois_de_reabrir(self):
        loc, item = self._contrato_de_10_pecas()
        self._relatorio(loc, "remessa", f"RM-{self._n()}", "2026-09-03T10:00", [(item, 5, "semana")])
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id DESC LIMIT 1", loc)
        antes = self._retrato(loc)
        self._reabrir()
        self.assertEqual(self._retrato(loc), antes)
        self.assertEqual(self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}").status, 200)


class TestPreenchimentoDosRelatoriosAntigos(unittest.TestCase):
    """O preenchimento de que os relatórios ANTIGOS ainda precisam, uma vez só, num banco de antes da tabela relatorio_movimentacoes."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        # senhas só de teste: nada é gerado nem escrito na tela quando o banco temporário ganha os usuários
        self.enterContext(mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}))
        self.caminho = Path(self._tmp.name) / "antigo.db"

    def _banco_de_antes_da_tabela(self):
        """Um banco com um contrato de 2 itens e dois relatórios finalizados SEM linhas (uma devolução total, como a migração dos relatórios antigos os deixa, e uma remessa),
        e sem a tabela relatorio_movimentacoes — como um backup de antes dela existir."""
        database_mod.atualizar_esquema_do_arquivo(self.caminho)
        conn = sqlite3.connect(self.caminho)
        conn.execute("PRAGMA foreign_keys = ON")
        cli = conn.execute("INSERT INTO clientes (nome, origem) VALUES ('Antigo', 'sistema') RETURNING id").fetchone()[0]
        eq = conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, status) VALUES ('Peça', 'T', 'locacao', 'por_peca_dia', 'peça', 'disponivel') RETURNING id").fetchone()[0]
        loc = conn.execute("INSERT INTO locacoes (cliente_id, origem, numero_contrato, status_operacional) VALUES (?, 'sistema', 'ANT-1', 'encerrado') RETURNING id", (cli,)).fetchone()[0]
        itens = [conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'Peça', ?) RETURNING id", (loc, eq, q)).fetchone()[0]
                 for q in (7, 3)]
        total = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, finalizado) VALUES (?, 'devolucao_total', 'ANT-DT', 1) RETURNING id", (loc,)).fetchone()[0]
        remessa = conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, finalizado) VALUES (?, 'remessa', 'ANT-RM', 1) RETURNING id", (loc,)).fetchone()[0]
        conn.execute("DROP TABLE relatorio_movimentacoes")
        conn.commit()
        conn.close()
        return itens, total, remessa

    def _linhas(self, relatorio):
        conn = sqlite3.connect(self.caminho)
        try:
            return conn.execute("SELECT locacao_item_id, quantidade FROM relatorio_movimentacoes WHERE relatorio_id=? ORDER BY locacao_item_id", (relatorio,)).fetchall()
        finally:
            conn.close()

    def _preencher(self):
        """Roda só o preenchimento (a rotina que a abertura do sistema chama), no banco temporário."""
        conn = sqlite3.connect(self.caminho)
        conn.row_factory = sqlite3.Row
        try:
            database_mod._backfill_movimentacoes_legado(conn)
            conn.commit()
        finally:
            conn.close()

    def test_a_devolucao_total_antiga_recebe_todos_os_itens_e_a_remessa_nao(self):
        itens, total, remessa = self._banco_de_antes_da_tabela()
        self._preencher()
        self.assertEqual(self._linhas(total), [(itens[0], 7), (itens[1], 3)])
        self.assertEqual(self._linhas(remessa), [])

    def test_o_preenchimento_roda_uma_vez_so(self):
        itens, total, remessa = self._banco_de_antes_da_tabela()
        self._preencher()
        self.assertEqual(len(self._linhas(total)), 2)
        # com a tabela já existindo, um relatório sem linhas é de hoje: nada o completa, nem uma devolução total
        conn = sqlite3.connect(self.caminho)
        conn.execute("DELETE FROM relatorio_movimentacoes WHERE relatorio_id=?", (total,))
        conn.commit()
        conn.close()
        self._preencher()
        self.assertEqual(self._linhas(total), [])
        self.assertEqual(self._linhas(remessa), [])

    def test_banco_novo_nao_cria_linhas_nenhuma(self):
        database_mod.atualizar_esquema_do_arquivo(self.caminho)
        conn = sqlite3.connect(self.caminho)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM relatorio_movimentacoes").fetchone()[0], 0)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
