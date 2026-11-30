"""Testes do que foi mudado para o sistema aguentar 5 anos de contratos (teste de volume de 12/10/2026): a conta de centavos mais rápida, o faturamento sem o limite de variáveis
do SQLite e sem refazer a cobrança de cada contrato, a memória por pedido da lista de "Não devolvido" e o PDF de lista longa montado página a página.

Em todos o resultado tem de ser EXATAMENTE o de antes: só o tempo muda.

Rodar com:
    python -m unittest tests.test_desempenho_do_volume
"""
import random
import re
import sqlite3
import sys
import unittest
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import faturamento
from app.database import SCHEMA_PATH, ConexaoDoSistema
from app.dinheiro import centavos, centavos_pelo_decimal
from app.exportacao import Tabela, gerar_pdf
from app.faturamento import faturamento_por_equipamento, faturamento_por_mes
from app.routers import dashboard
from app.utils import (
    calcular_financeiro_locacao, calcular_valores_devolucoes, contas_do_contrato, ids_dos_contratos_nao_devolvidos, movimentacao_que_leva_os_extras,
    valor_exibicao_locacao, valor_realizado_do_contrato, valores_de_exibicao,
)


def _conn(fabrica=sqlite3.Connection):
    conn = sqlite3.connect(":memory:", factory=fabrica)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _resultado(f, valor):
    try:
        return ("ok", f(valor))
    except Exception as erro:       # noqa: BLE001 - interessa só se os dois recusam do mesmo jeito
        return ("erro", type(erro).__name__)


class TestAtalhoDosCentavos(unittest.TestCase):
    def test_da_o_mesmo_numero_que_a_conta_de_decimal(self):
        sorteio = random.Random(20261012)
        valores = [0.0, -0.0, 0.1, 0.2, 0.30000000000000004, 2.675, 1.005, 0.005, -0.005, 0.015, 1e-05, 1.5e-05, 1e16, 1e22, 123456789012345.0, 5e-324, float("inf"), float("nan"),
                   True, False, None, "12,50", " 3.1 ", "abc", "", Decimal("1.005"), Fraction(1, 3), 10, -10, 0, 99.99, 100.0, 0.07, 0.29, 1.15, 8.325, 1234.5, -1234.56, -0.01]
        for _ in range(40000):
            sorte = sorteio.random()
            if sorte < 0.4:
                valores.append(round(sorteio.uniform(-5000, 50000), sorteio.choice([0, 1, 2])))
            elif sorte < 0.7:
                valores.append(round(sorteio.uniform(-100, 100), sorteio.choice([3, 4, 5, 6])))
            elif sorte < 0.85:
                valores.append(sorteio.randint(-10**9, 10**9) / sorteio.choice([1, 10, 100, 1000, 7, 3, 8]))
            elif sorte < 0.95:
                valores.append(sorteio.randint(-10**12, 10**12))
            else:
                valores.append(sorteio.uniform(-1e18, 1e18))
        for valor in valores:
            esperado = _resultado(centavos_pelo_decimal, valor)
            obtido = _resultado(centavos, valor)
            self.assertEqual(obtido, esperado, repr(valor))
            if esperado[0] == "ok":
                self.assertIs(type(obtido[1]), int)

    def test_inteiro_gigante_continua_recusado_como_antes(self):
        for valor in (10**30, -(10**30), 10**27):
            self.assertEqual(_resultado(centavos, valor), _resultado(centavos_pelo_decimal, valor))
            self.assertEqual(_resultado(centavos, valor)[0], "erro")


class BaseDoFaturamento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.eq1 = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Roçadeira', 'Construção', 'locacao')").lastrowid
        self.eq2 = self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES ('Cavaletes', 'Cavaletes', 'locacao')").lastrowid
        self._n = 0

    def contrato(self, frete=0):
        self._n += 1
        return self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista,
                                     valor_total, valor_original, frete)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-08-01', '2026-08-01 08:00', '2026-12-01 10:00', 1000, 1000, ?)""",
            (self.cli, f"C-{self._n}", frete)).lastrowid

    def item(self, loc, equip, qtd=1):
        return self.conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, valor_calculado) VALUES (?, ?, 'item', ?, 0)",
                                 (loc, equip, qtd)).lastrowid

    def relatorio(self, loc, data, movs, tipo="devolucao_parcial"):
        """movs: [(item, quantidade, valor_calculado)]"""
        self._n += 1
        rel = self.conn.execute("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, ?, ?)", (loc, tipo, f"R-{self._n}", data)).lastrowid
        for item, qtd, valor in movs:
            self.conn.execute("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, valor_calculado) VALUES (?, ?, ?, ?)", (rel, item, qtd, valor))
        return rel


class TestFaturamentoSemLimiteDeVariaveis(BaseDoFaturamento):
    """Com 5 anos de contratos, a lista de ids das devoluções passava dos 32.766 valores que o SQLite aceita e o faturamento dava erro 500."""

    def test_com_o_limite_de_variaveis_baixo_o_faturamento_continua_funcionando(self):
        self.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 30)
        with self.assertRaises(sqlite3.OperationalError):               # o limite vale: 31 valores numa consulta já não passam
            self.conn.execute("SELECT 1 WHERE 1 IN (" + ",".join("?" * 31) + ")", list(range(31)))
        for i in range(150):
            loc = self.contrato()
            it = self.item(loc, self.eq1 if i % 2 else self.eq2)
            self.relatorio(loc, f"2026-08-{1 + i % 28:02d} 10:00", [(it, 1, 10.0)], tipo="devolucao_total")
        meses = faturamento_por_mes(self.conn)
        self.assertEqual([(m["devolucoes"], m["contratos"], m["faturado"]) for m in meses], [(150, 150, 1500.0)])
        linhas = faturamento_por_equipamento(self.conn)
        self.assertEqual(sum(l["faturado"] for l in linhas), 1500.0)
        self.assertEqual({l["nome"]: l["contratos"] for l in linhas}, {"Roçadeira": 75, "Cavaletes": 75})

    def test_o_mes_nao_faz_a_conta_dos_extras_que_ele_nao_usa(self):
        loc = self.contrato(frete=50)
        it = self.item(loc, self.eq1)
        self.relatorio(loc, "2026-08-10 10:00", [(it, 1, 150.0)], tipo="devolucao_total")
        with mock.patch.object(faturamento, "_separar_os_extras", side_effect=AssertionError("o mês não precisa separar os extras")):
            self.assertEqual(faturamento_por_mes(self.conn)[0]["faturado"], 150.0)
        with mock.patch.object(faturamento, "_separar_os_extras", wraps=faturamento._separar_os_extras) as separar:
            faturamento_por_equipamento(self.conn)
        self.assertEqual(separar.call_count, 1)


class TestMesmaEscolhaDaConta(BaseDoFaturamento):
    """movimentacao_que_leva_os_extras tem de apontar a MESMA movimentação que calcular_valores_devolucoes aponta em extras_aplicados."""

    def _confere(self, loc):
        chave = movimentacao_que_leva_os_extras(self.conn, loc)
        aplicados = calcular_valores_devolucoes(self.conn, loc)["extras_aplicados"]
        self.assertEqual(set(aplicados), {chave} if chave is not None else set())
        return chave

    def test_primeiro_item_sai_numa_parcial(self):
        loc = self.contrato(frete=40)
        a, b = self.item(loc, self.eq1, 2), self.item(loc, self.eq2, 3)
        r1 = self.relatorio(loc, "2026-08-05 10:00", [(a, 1, 10.0)])
        self.relatorio(loc, "2026-08-10 10:00", [(a, 1, 10.0), (b, 3, 30.0)], tipo="devolucao_total")
        chave = self._confere(loc)
        mov_do_r1 = self.conn.execute("SELECT id FROM relatorio_movimentacoes WHERE relatorio_id = ?", (r1,)).fetchone()[0]
        self.assertEqual(chave, mov_do_r1)

    def test_primeira_parcial_e_so_de_outro_item_os_extras_esperam_o_primeiro(self):
        loc = self.contrato(frete=40)
        a, b = self.item(loc, self.eq1, 2), self.item(loc, self.eq2, 3)
        self.relatorio(loc, "2026-08-05 10:00", [(b, 1, 10.0)])
        r2 = self.relatorio(loc, "2026-08-09 10:00", [(a, 2, 20.0)])
        self.relatorio(loc, "2026-08-12 10:00", [(b, 2, 20.0)], tipo="devolucao_total")
        chave = self._confere(loc)
        self.assertEqual(chave, self.conn.execute("SELECT id FROM relatorio_movimentacoes WHERE relatorio_id = ?", (r2,)).fetchone()[0])

    def test_primeiro_item_sai_por_assistencia_e_o_contrato_fecha_na_total(self):
        loc = self.contrato(frete=40)
        a, b = self.item(loc, self.eq1, 1), self.item(loc, self.eq2, 2)
        self.relatorio(loc, "2026-08-04 10:00", [(a, 1, 0.0)], tipo="assistencia_tecnica")
        fecha = self.relatorio(loc, "2026-08-10 10:00", [(b, 2, 20.0)], tipo="devolucao_total")
        chave = self._confere(loc)
        self.assertEqual(chave, self.conn.execute("SELECT id FROM relatorio_movimentacoes WHERE relatorio_id = ?", (fecha,)).fetchone()[0])

    def test_sem_devolucao_cobrada_nao_ha_movimentacao(self):
        loc = self.contrato(frete=40)
        self.item(loc, self.eq1, 1)
        self.assertIsNone(self._confere(loc))


class TestMemoriaDoPedido(unittest.TestCase):
    def _contar(self, conn):
        consultas = []
        conn.set_trace_callback(lambda sql: consultas.append(sql) if "nao_devolvido" in sql else None)
        return consultas

    def test_a_lista_de_nao_devolvidos_e_pedida_uma_vez_por_pedido(self):
        conn = _conn(ConexaoDoSistema)
        consultas = self._contar(conn)
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [])
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [])
        self.assertEqual(len(consultas), 1)

    def test_depois_de_gravar_no_proprio_pedido_a_conta_e_refeita(self):
        conn = _conn(ConexaoDoSistema)
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('C')").lastrowid
        consultas = self._contar(conn)
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [])
        loc = conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista) "
            "VALUES (?, 'N-1', 'sistema', 'encerrado', 'pendente', '2026-08-01', '2026-08-01 08:00', '2026-08-05 10:00')", (cli,)).lastrowid
        conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'item', 2, 0)", (loc,))
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [loc])          # encerrado à mão com equipamento ainda com o cliente
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [loc])
        self.assertEqual(len(consultas), 2)

    def test_quem_chama_nao_estraga_a_resposta_guardada(self):
        conn = _conn(ConexaoDoSistema)
        cli = conn.execute("INSERT INTO clientes (nome) VALUES ('C')").lastrowid
        loc = conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, data_devolucao_prevista) "
            "VALUES (?, 'N-1', 'sistema', 'encerrado', 'pendente', '2026-08-01', '2026-08-01 08:00', '2026-08-05 10:00')", (cli,)).lastrowid
        conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'item', 1, 0)", (loc,))
        for _ in range(2):                          # a 1ª faz a conta e a 2ª vem da memória: as duas voltam como cópia
            lista = ids_dos_contratos_nao_devolvidos(conn)
            lista.append(999)
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [loc])

    def test_conexao_comum_continua_funcionando_sem_memoria(self):
        conn = _conn()
        self.assertFalse(hasattr(conn, "memoria"))
        self.assertEqual(ids_dos_contratos_nao_devolvidos(conn), [])


class TestPdfEmJanelas(unittest.TestCase):
    """A tabela do PDF é montada página a página (o ReportLab refazia a tabela inteira a cada página). O resultado tem de ter toda linha uma vez, na ordem."""

    def _pdf(self, linhas, rodape=("Total", "", None, 1.0)):
        colunas = [("Cliente", "texto"), ("Número", "texto"), ("Status", "texto"), ("Valor", "moeda")]
        return gerar_pdf(Tabela("Contratos por período", colunas, linhas, "contratos", rodape=rodape), {"nome": "Empresa"}, "admin", datetime(2026, 10, 12, 10, 0), comprimir=False)

    @staticmethod
    def _textos(pdf):
        saida = []
        for m in re.finditer(rb"\(((?:[^()\\]|\\.)*)\) Tj", pdf):
            bruto = re.sub(rb"\\([0-7]{3})", lambda x: bytes([int(x.group(1), 8)]), m.group(1))
            saida.append(re.sub(rb"\\(.)", rb"\1", bruto).decode("cp1252"))
        return saida

    def test_toda_linha_aparece_uma_vez_na_ordem_com_o_titulo_em_cada_pagina(self):
        sorteio = random.Random(5)
        linhas = []
        for i in range(420):
            nome = f"Cliente {i:04d}" + (" com um nome comprido que quebra a linha na celula " * sorteio.choice([0, 0, 0, 1, 4]))
            linhas.append((nome, f"N-{i:04d}", sorteio.choice(["Em andamento", "Encerrado"]), float(i)))
        pdf = self._pdf(linhas)
        textos = self._textos(pdf)
        paginas = len(re.findall(rb"/Type /Page\b", pdf))
        self.assertGreater(paginas, 8)
        numeros = [t for t in textos if re.fullmatch(r"N-\d{4}", t)]
        self.assertEqual(numeros, [f"N-{i:04d}" for i in range(420)])
        self.assertEqual(textos.count("Valor"), paginas)                      # o título da coluna em TODAS as páginas
        self.assertEqual(sum(t == "Total" for t in textos), 1)                # o total uma vez só, no fim
        self.assertEqual(textos.index("Total") > textos.index("N-0419"), True)
        self.assertIn(f"Página {paginas} de {paginas}", textos)

    def test_tamanhos_de_borda_nao_perdem_nem_repetem_linha(self):
        for n in (1, 2, 29, 30, 31, 32, 33, 34, 62, 63, 64, 65):
            pdf = self._pdf([(f"Cliente {i}", f"N-{i:04d}", "Pago", float(i)) for i in range(n)])
            numeros = [t for t in self._textos(pdf) if re.fullmatch(r"N-\d{4}", t)]
            self.assertEqual(numeros, [f"N-{i:04d}" for i in range(n)], n)
            paginas = len(re.findall(rb"/Type /Page\b", pdf))
            self.assertEqual(self._textos(pdf).count("Valor"), paginas, n)

    def test_sem_total(self):
        pdf = self._pdf([(f"Cliente {i}", f"N-{i:04d}", "Pago", float(i)) for i in range(70)], rodape=None)
        textos = self._textos(pdf)
        self.assertNotIn("Total", textos)
        self.assertEqual([t for t in textos if re.fullmatch(r"N-\d{4}", t)], [f"N-{i:04d}" for i in range(70)])


class TestValoresDeExibicaoEmLote(BaseDoFaturamento):
    """valores_de_exibicao (o Dashboard e o relatório Contratos por período) tem de dar, para cada contrato, EXATAMENTE o valor de valor_exibicao_locacao."""

    def _contratos_variados(self):
        ids = []
        # A: encerrado, devolução total calculada (o valor mostrado é o realizado, não o do contrato)
        loc = self.contrato(); it = self.item(loc, self.eq1, 2)
        self.relatorio(loc, "2026-08-10 10:00", [(it, 2, 100.0)], tipo="devolucao_total")
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,)); ids.append(loc)
        # B: encerrado, valor digitado à mão na devolução
        loc = self.contrato(); it = self.item(loc, self.eq1, 1)
        rel = self.relatorio(loc, "2026-08-10 10:00", [(it, 1, 100.0)], tipo="devolucao_total")
        self.conn.execute("UPDATE relatorios_devolucao SET valor_manual=80 WHERE id=?", (rel,))
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,)); ids.append(loc)
        # C: encerrado, com remessa (não cobra na entrega), parcial e total
        loc = self.contrato(); it = self.item(loc, self.eq1, 2)
        self.relatorio(loc, "2026-08-02 10:00", [(it, 1, 55.0)], tipo="remessa")
        self.relatorio(loc, "2026-08-05 10:00", [(it, 1, 30.0)], tipo="devolucao_parcial")
        self.relatorio(loc, "2026-08-10 10:00", [(it, 2, 50.0)], tipo="devolucao_total")
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,)); ids.append(loc)
        # D: aberto, devolução total que cobre tudo (resolvido sem estar encerrado)
        loc = self.contrato(); it = self.item(loc, self.eq2, 3)
        self.relatorio(loc, "2026-08-10 10:00", [(it, 3, 120.0)], tipo="devolucao_total"); ids.append(loc)
        # E: aberto, devolução total mas sobrou peça (uma remessa depois dela): vale o valor do contrato
        loc = self.contrato(); it = self.item(loc, self.eq2, 2)
        self.relatorio(loc, "2026-08-10 10:00", [(it, 2, 70.0)], tipo="devolucao_total")
        self.relatorio(loc, "2026-08-11 10:00", [(it, 1, 0.0)], tipo="remessa"); ids.append(loc)
        # F: aberto, só devolução parcial: vale o valor do contrato
        loc = self.contrato(); it = self.item(loc, self.eq1, 4)
        self.relatorio(loc, "2026-08-10 10:00", [(it, 1, 40.0)], tipo="devolucao_parcial"); ids.append(loc)
        # G: encerrado sem nenhum relatório (marcado à mão): o realizado é zero
        loc = self.contrato(); self.item(loc, self.eq1, 1)
        self.conn.execute("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", (loc,)); ids.append(loc)
        # H: migrado da planilha: vale o valor gravado (ou nenhum)
        loc = self.contrato(origem="migrado"); self.conn.execute("UPDATE locacoes SET valor_total=NULL WHERE id=?", (loc,)); ids.append(loc)
        # I: aberto, sem relatório nenhum
        loc = self.contrato(); self.item(loc, self.eq1, 1); ids.append(loc)
        return ids

    def contrato(self, frete=0, origem="sistema"):
        loc = super().contrato(frete)
        if origem != "sistema":
            self.conn.execute("UPDATE locacoes SET origem=?, numero_contrato=NULL WHERE id=?", (origem, loc))
        return loc

    def test_em_lote_da_o_mesmo_valor_de_cada_contrato(self):
        ids = self._contratos_variados()
        linhas = self.conn.execute("SELECT * FROM locacoes WHERE id IN (%s) ORDER BY id" % ",".join("?" * len(ids)), ids).fetchall()
        esperado = {l["id"]: valor_exibicao_locacao(self.conn, l) for l in linhas}
        with mock.patch.object(contas_do_contrato, "MINIMO_PARA_CALCULAR_EM_LOTE", 1):     # força o caminho em lote com poucos contratos
            with mock.patch.object(contas_do_contrato, "valor_exibicao_locacao", side_effect=AssertionError("o lote não pode cair no contrato a contrato")):
                obtido = valores_de_exibicao(self.conn, linhas)
        self.assertEqual(obtido, esperado)
        # e os casos têm de ser de verdade diferentes entre si (senão o teste não distingue nada)
        self.assertEqual([esperado[i] for i in ids], [100.0, 80.0, 80.0, 120.0, 1000, 1000, 0.0, None, 1000])

    def test_com_poucos_contratos_segue_contrato_a_contrato(self):
        ids = self._contratos_variados()
        linhas = self.conn.execute("SELECT * FROM locacoes WHERE id IN (%s)" % ",".join("?" * len(ids)), ids).fetchall()
        with mock.patch.object(contas_do_contrato, "valor_exibicao_locacao", wraps=valor_exibicao_locacao) as por_contrato:
            valores_de_exibicao(self.conn, linhas)
        self.assertEqual(por_contrato.call_count, len(linhas))

    def test_o_valor_mostrado_nao_depende_do_resumo_financeiro(self):
        """valor_exibicao_locacao usa só o realizado: o mesmo número de calcular_financeiro_locacao()['valor_realizado']."""
        for loc in self._contratos_variados():
            self.assertEqual(valor_realizado_do_contrato(self.conn, loc), calcular_financeiro_locacao(self.conn, loc)["valor_realizado"])

    def test_dashboard_soma_por_cliente_como_antes(self):
        outro = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Outro')").lastrowid
        ids = self._contratos_variados()
        self.conn.execute("UPDATE locacoes SET cliente_id=? WHERE id IN (?, ?)", (outro, ids[0], ids[3]))
        cortesia = self.contrato()
        self.conn.execute("UPDATE locacoes SET status_financeiro='cortesia', valor_total=999 WHERE id=?", (cortesia,))
        antes = {}
        for l in self.conn.execute("SELECT * FROM locacoes WHERE origem='sistema' AND cliente_id IS NOT NULL AND status_financeiro != 'cortesia'").fetchall():
            valor = valor_exibicao_locacao(self.conn, l) or 0
            if valor > 0:
                antes[l["cliente_id"]] = antes.get(l["cliente_id"], 0) + valor
        for minimo in (1, 10**6):       # em lote e contrato a contrato dão a mesma lista
            with mock.patch.object(contas_do_contrato, "MINIMO_PARA_CALCULAR_EM_LOTE", minimo):
                ranking = dashboard._top_faturamento(self.conn)["top_faturamento"]
            self.assertEqual({r["id"]: r["valor"] for r in ranking}, {k: v for k, v in antes.items()})
            self.assertEqual([r["valor"] for r in ranking], sorted((r["valor"] for r in ranking), reverse=True))


if __name__ == "__main__":
    unittest.main()
