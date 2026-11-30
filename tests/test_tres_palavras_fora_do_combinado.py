"""Testes: as três palavras fora do combinado (COR-07 da revisão geral das telas de 10/11/2026).

- "Status" no título da coluna das contas do Financeiro (a receber e a pagar) e em Documentos → Contratos por período (tela, CSV, Excel e PDF) é "Situação";
- "Saldo em aberto" na tela da Inadimplência é "Saldo pendente" (o arquivo exportado já dizia assim);
- "Locação migrada com pendência" na Fila de revisão é "Contrato migrado com pendência": a migração da planilha grava o texto novo e os itens que já estavam gravados com o
  texto antigo são trocados ao abrir o sistema (só o motivo, e só uma troca de texto: nada mais da Fila muda).

A trava que impede as palavras de voltar mora em tests/test_textos_do_sistema.py. Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_tres_palavras_fora_do_combinado
"""
import io
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from openpyxl import load_workbook
from tests.ajuda_servidor import BaseComServidor

ANTIGO, NOVO = "Locação migrada com pendência", "Contrato migrado com pendência"


def _titulos(pagina):
    """Os títulos de coluna (<th>) de uma página, sem as tags e sem as setas de ordenar."""
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t)).strip(" ▲▼↑↓") for t in re.findall(r"<th[^>]*>(.*?)</th>", pagina, re.S)]


class TestColunaSituacaoNoFinanceiro(BaseComServidor):
    def test_as_contas_a_receber_dizem_situacao(self):
        cliente = self._cliente()
        self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'x', 10, '2031-01-10', 'aberto')", cliente)
        titulos = _titulos(self._pedido("GET", "/financeiro?tab=receber").corpo)
        self.assertIn("Situação", titulos)
        self.assertNotIn("Status", titulos)

    def test_as_contas_a_pagar_dizem_situacao(self):
        self._sql("INSERT INTO contas_pagar (descricao, valor, vencimento, status) VALUES ('x', 10, '2031-01-10', 'aberto')")
        titulos = _titulos(self._pedido("GET", "/financeiro?tab=pagar").corpo)
        self.assertIn("Situação", titulos)
        self.assertNotIn("Status", titulos)

    def test_ordenar_pela_coluna_continua_funcionando(self):
        # só o rótulo mudou: a chave de ordenação segue sendo "status"
        pagina = self._pedido("GET", "/financeiro?tab=receber&ord_receber=status&dir_receber=desc").corpo
        self.assertIn("ord_receber=status", pagina)


class TestColunaSituacaoEmContratosPorPeriodo(BaseComServidor):
    COLUNAS = ["Data", "Cliente", "Número", "Situação", "Financeiro", "Valor"]

    def _contrato(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "semana")], inicio="2031-03-01T08:00", termino="2031-03-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)

    def test_a_tela(self):
        self._contrato()
        titulos = _titulos(self._pedido("GET", "/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31").corpo)
        self.assertEqual(titulos[:6], self.COLUNAS)

    def test_o_csv(self):
        self._contrato()
        corpo = self._pedido("GET", "/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31&formato=csv").corpo.lstrip("﻿")
        self.assertEqual(corpo.splitlines()[0], ";".join(self.COLUNAS))

    def test_o_excel_e_o_pdf_usam_a_mesma_lista(self):
        self._contrato()
        excel = self._pedido("GET", "/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31&formato=xlsx")
        planilha = load_workbook(io.BytesIO(excel.bytes))["Contratos por período"]
        self.assertEqual([c.value for c in planilha[4]][:6], self.COLUNAS)
        from app.routers import relatorios
        self.assertEqual([nome for nome, _tipo in relatorios._tabela_dos_contratos([], "", "").colunas], self.COLUNAS)       # a tabela que vira Excel e PDF


class TestSaldoPendenteNaInadimplencia(BaseComServidor):
    def test_a_tela_diz_saldo_pendente(self):
        cli = self._cliente()
        self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'x', 10, '2020-01-10', 'aberto')", cli)
        pagina = self._pedido("GET", "/relatorios/inadimplencia").corpo
        titulos = _titulos(pagina)
        self.assertIn("Saldo pendente", titulos)
        self.assertNotIn("Saldo em aberto", pagina)
        self.assertIn('<th class="num">Saldo pendente</th>', pagina)                      # a coluna do valor continua alinhada à direita (a lista de colunas numéricas usa o mesmo nome)

    def test_a_tela_e_o_arquivo_usam_o_mesmo_titulo(self):
        cli = self._cliente()
        self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'x', 10, '2020-01-10', 'aberto')", cli)
        tela = _titulos(self._pedido("GET", "/relatorios/inadimplencia").corpo)
        csv = self._pedido("GET", "/relatorios/inadimplencia?formato=csv").corpo.lstrip("﻿").splitlines()[0].split(";")
        self.assertEqual(tela[:8], csv[:8])


class TestMotivoDaFilaDeRevisao(unittest.TestCase):
    def _banco_com(self, motivos):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        caminho = Path(pasta.name) / "fila.db"
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            for entidade, motivo, resolvido in motivos:
                conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes, resolvido) VALUES (?, 1, ?, 'prefixo do número não reconhecido', ?)",
                             (entidade, motivo, resolvido))
            conn.commit()
            conn.close()
            database_mod.atualizar_esquema_do_arquivo(caminho)          # ao abrir o sistema
        return caminho

    def _lido(self, caminho):
        conn = sqlite3.connect(caminho)
        try:
            return conn.execute("SELECT entidade_tipo, motivo, detalhes, resolvido FROM revisao_pendente ORDER BY id").fetchall()
        finally:
            conn.close()

    def test_o_motivo_antigo_vira_o_novo_ao_abrir_o_sistema_inclusive_nos_resolvidos(self):
        caminho = self._banco_com([("locacao", ANTIGO, 0), ("locacao", ANTIGO, 1)])
        self.assertEqual(self._lido(caminho), [("locacao", NOVO, "prefixo do número não reconhecido", 0), ("locacao", NOVO, "prefixo do número não reconhecido", 1)])

    def test_os_outros_motivos_e_os_detalhes_ficam_como_estavam(self):
        caminho = self._banco_com([("locacao", "Contrato migrado sem nenhum item", 0), ("cliente", "Cliente sem CPF/CNPJ com múltiplas grafias de nome", 0),
                                   ("locacao_item", "Item não mapeado ao catálogo", 0), ("locacao", ANTIGO, 0)])
        self.assertEqual([l[1] for l in self._lido(caminho)], ["Contrato migrado sem nenhum item", "Cliente sem CPF/CNPJ com múltiplas grafias de nome",
                                                              "Item não mapeado ao catálogo", NOVO])
        self.assertEqual({l[2] for l in self._lido(caminho)}, {"prefixo do número não reconhecido"})

    def test_abrir_de_novo_nao_muda_mais_nada(self):
        caminho = self._banco_com([("locacao", ANTIGO, 0)])
        antes = self._lido(caminho)
        database_mod.atualizar_esquema_do_arquivo(caminho)
        self.assertEqual(self._lido(caminho), antes)

    def test_a_importacao_por_planilha_grava_o_texto_novo(self):
        from app.utils.guia_da_revisao import MOTIVO_CONTRATO_COM_PENDENCIA
        fonte = (Path(__file__).resolve().parent.parent / "app" / "importacao.py").read_text(encoding="utf-8")
        self.assertEqual(MOTIVO_CONTRATO_COM_PENDENCIA, NOVO)
        self.assertIn("MOTIVO_CONTRATO_COM_PENDENCIA", fonte)
        self.assertNotIn(ANTIGO, fonte)


if __name__ == "__main__":
    unittest.main()
