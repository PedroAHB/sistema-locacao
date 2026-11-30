"""Testes da paginação das listas longas (decisão do dono em 13/10/2026, depois do teste de volume de 5 anos): 40 linhas por página nas três listas do Financeiro
(a receber, a pagar e o caixa), nas contas vencidas da Inadimplência e no detalhe por contrato dos Equipamentos em campo.

O que não pode mudar com a página: os totais do topo e dos rodapés (são da lista inteira), os filtros e a ordem (valem para a lista inteira, e uma coluna clicada volta
para a primeira página) e os arquivos CSV/Excel/PDF (saem sempre completos). Nenhuma linha pode se repetir nem sumir entre uma página e outra (várias contas com o mesmo
vencimento, o caso difícil), e o caixa deixa de parar nas 200 últimas linhas.

Rodar com:
    python -m unittest tests.test_paginacao_das_listas
"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import financeiro
from tests.ajuda_servidor import BaseComServidor


def _marcas(corpo, prefixo):
    """As marcas (CR-001, CP-001...) que aparecem na tela, na ordem, sem repetir."""
    vistas = []
    for m in re.findall(prefixo + r"-\d{3}", corpo):
        if m not in vistas:
            vistas.append(m)
    return vistas


class TestFinanceiroEmPaginas(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import sqlite3
        import app.database as database_mod
        conn = sqlite3.connect(database_mod.DB_PATH)
        cliente = conn.execute("INSERT INTO clientes (nome, origem) VALUES ('Cliente da lista', 'sistema')").lastrowid
        fornecedor = conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Fornecedor da lista')").lastrowid
        for i in range(1, 96):                      # 95 contas com o MESMO vencimento: a ordem só se mantém entre páginas com um desempate
            conn.execute("INSERT INTO contas_receber (cliente_id, automatica, descricao, valor, valor_pago, vencimento, status) VALUES (?, 0, ?, 10, 0, '2030-12-01', 'aberto')",
                         (cliente, f"CR-{i:03d}"))
            conn.execute("INSERT INTO contas_pagar (fornecedor_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 20, 0, '2030-12-01', 'aberto')",
                         (fornecedor, f"CP-{i:03d}"))
        for i in range(1, 251):                     # 250 lançamentos: o caixa mostrava só as 200 últimas
            conn.execute("INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('entrada', 1, '2026-09-01', 'Teste', ?)", (f"MV-{i:03d}",))
        conn.commit()
        conn.close()

    def _paginas(self, caminho, prefixo, quantas):
        return [_marcas(self._pedido("GET", f"{caminho}&pagina={n}").corpo, prefixo) for n in range(1, quantas + 1)]

    # ---- a receber
    def test_a_receber_tem_40_por_pagina_e_nenhuma_linha_repete_ou_some(self):
        paginas = self._paginas("/financeiro?tab=receber", "CR", 3)
        self.assertEqual([len(p) for p in paginas], [40, 40, 15])
        tudo = [m for p in paginas for m in p]
        self.assertEqual(len(tudo), len(set(tudo)))                       # nada repetido entre as páginas
        self.assertEqual(sorted(tudo), [f"CR-{i:03d}" for i in range(1, 96)])
        self.assertEqual(paginas[0][0], "CR-001")                          # empate no vencimento: a ordem de lançamento, sempre a mesma

    def test_a_receber_pagina_que_nao_existe_abre_a_primeira_ou_a_ultima(self):
        ultima = _marcas(self._pedido("GET", "/financeiro?tab=receber&pagina=99").corpo, "CR")
        self.assertEqual(len(ultima), 15)
        primeira = _marcas(self._pedido("GET", "/financeiro?tab=receber&pagina=0").corpo, "CR")
        self.assertEqual(len(primeira), 40)
        self.assertEqual(primeira[0], "CR-001")

    def test_os_totais_do_topo_sao_os_da_lista_inteira_em_qualquer_pagina(self):
        for n in (1, 3):
            corpo = self._pedido("GET", f"/financeiro?tab=receber&pagina={n}").corpo
            self.assertIn("R$ 950,00", corpo)                              # 95 contas de R$ 10,00 a receber, não só as 40 ou 15 da página
            self.assertIn("R$ 1.900,00", corpo)                            # 95 contas de R$ 20,00 a pagar

    def test_os_links_de_pagina_levam_a_aba_e_o_filtro_e_a_ordem(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber&q_receber=CR-&ord_receber=valor&direcao_ord_receber=desc").corpo
        self.assertIn("página 1 de 3", corpo)
        proxima = re.search(r'<a href="\?([^"]*)">próxima →</a>', corpo)
        self.assertIsNotNone(proxima)
        link = proxima.group(1).replace("&amp;", "&")
        for trecho in ("tab=receber", "q_receber=CR-", "ord_receber=valor", "direcao_ord_receber=desc", "pagina=2"):
            self.assertIn(trecho, link)
        self.assertNotIn("anterior", corpo)                                # na primeira página não há "anterior"

    def test_clicar_numa_coluna_volta_para_a_primeira_pagina(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber&pagina=2").corpo
        ordenar = re.search(r'<a href="\?([^"]*)" class="th-sort">Valor', corpo)
        self.assertIsNotNone(ordenar)
        self.assertNotIn("pagina=", ordenar.group(1))

    def test_filtro_que_traz_poucas_linhas_nao_mostra_paginacao(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber&q_receber=CR-00").corpo        # CR-001 a CR-009
        self.assertEqual(len(_marcas(corpo, "CR")), 9)
        self.assertNotIn("próxima", corpo)
        self.assertNotIn("página 1 de", corpo)

    def test_a_pagina_sai_do_banco_e_nao_de_um_corte_na_lista_inteira(self):
        vistas = []
        real = financeiro.get_connection

        def com_registro():
            conn = real()
            conn.set_trace_callback(vistas.append)
            return conn

        with mock.patch.object(financeiro, "get_connection", com_registro):
            r = self._pedido("GET", "/financeiro?tab=receber&pagina=3")
        self.assertEqual(r.status, 200)
        sql = " ".join(" ".join(s.split()) for s in vistas)
        self.assertIn("LIMIT 40 OFFSET 80", sql)

    # ---- a pagar
    def test_a_pagar_tem_40_por_pagina_e_nenhuma_linha_repete_ou_some(self):
        paginas = self._paginas("/financeiro?tab=pagar", "CP", 3)
        self.assertEqual([len(p) for p in paginas], [40, 40, 15])
        tudo = [m for p in paginas for m in p]
        self.assertEqual(sorted(tudo), [f"CP-{i:03d}" for i in range(1, 96)])
        self.assertEqual(len(tudo), len(set(tudo)))

    # ---- caixa
    def test_o_caixa_mostra_todas_as_linhas_em_paginas_e_nao_so_as_200_ultimas(self):
        paginas = self._paginas("/financeiro?tab=movimentacoes", "MV", 7)
        self.assertEqual([len(p) for p in paginas], [40, 40, 40, 40, 40, 40, 10])
        tudo = [m for p in paginas for m in p]
        self.assertEqual(len(tudo), len(set(tudo)))
        self.assertEqual(sorted(tudo), [f"MV-{i:03d}" for i in range(1, 251)])
        self.assertIn("R$ 250,00", self._pedido("GET", "/financeiro?tab=movimentacoes&pagina=7").corpo)    # total de entradas: tudo, não só a página


class TestRelatoriosEmPaginas(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import sqlite3
        import app.database as database_mod
        conn = sqlite3.connect(database_mod.DB_PATH)
        clientes = [conn.execute("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema')", (f"Devedor {k}",)).lastrowid for k in range(5)]
        for i in range(1, 96):                      # 95 contas vencidas, de 5 clientes, cada uma com R$ 10,00 de saldo
            conn.execute("INSERT INTO contas_receber (cliente_id, automatica, descricao, valor, valor_pago, vencimento, status) VALUES (?, 0, ?, 10, 0, '2020-01-15', 'aberto')",
                         (clientes[i % 5], f"CRI-{i:03d}"))
        conn.commit()
        conn.close()

    # ---- inadimplência
    def test_inadimplencia_mostra_40_contas_por_pagina_com_o_total_da_lista_inteira(self):
        paginas = []
        for n in (1, 2, 3):
            corpo = self._pedido("GET", f"/relatorios/inadimplencia?pagina={n}").corpo
            paginas.append(_marcas(corpo, "CRI"))
            self.assertIn("95 contas", corpo)                           # o rodapé conta e soma todas as contas, em qualquer página
            self.assertIn("R$ 950,00", corpo)
            self.assertIn(f"página {n} de 3", corpo)
        self.assertEqual([len(p) for p in paginas], [40, 40, 15])
        tudo = [m for p in paginas for m in p]
        self.assertEqual(len(tudo), len(set(tudo)))
        self.assertEqual(sorted(tudo), [f"CRI-{i:03d}" for i in range(1, 96)])

    def test_inadimplencia_o_arquivo_traz_todas_as_contas(self):
        r = self._pedido("GET", "/relatorios/inadimplencia?formato=csv&pagina=2")
        self.assertEqual(r.status, 200)
        self.assertEqual(len(_marcas(r.corpo, "CRI")), 95)

    def test_inadimplencia_pagina_fora_do_que_existe_nao_da_erro(self):
        for pagina in ("0", "-3", "999"):
            r = self._pedido("GET", f"/relatorios/inadimplencia?pagina={pagina}")
            self.assertEqual(r.status, 200)
            self.assertTrue(0 < len(_marcas(r.corpo, "CRI")) <= 40)

    # ---- equipamentos em campo
    def _com_detalhe(self, quantos):
        detalhe = [{"cliente_id": 1, "cliente": f"Cliente {i:03d}", "locacao_id": i, "contrato": f"EC-{i:03d}", "situacao": "andamento", "equipamento_id": 1,
                    "equipamento": "Roçadeira", "quantidade": 2, "saida": "2026-09-01", "prazo": "2026-10-01", "dias_em_campo": 30} for i in range(1, quantos + 1)]
        resumo = [{"equipamento_id": 1, "equipamento": "Roçadeira", "pecas": 2 * quantos, "contratos": quantos}]
        return (mock.patch("app.relatorios_dados.equipamentos_em_campo", return_value=(detalhe, resumo)),
                mock.patch("app.relatorios_dados.contratos_antigos_nao_devolvidos", return_value=[]))

    def test_equipamentos_em_campo_divide_o_detalhe_em_paginas_de_40(self):
        a, b = self._com_detalhe(95)
        with a, b:
            paginas = []
            for n in (1, 2, 3):
                corpo = self._pedido("GET", f"/relatorios/equipamentos-em-campo?pagina={n}").corpo
                paginas.append(_marcas(corpo, "EC"))
                self.assertIn(f"página {n} de 3", corpo)
                self.assertIn("Total (todas as páginas)", corpo)
                self.assertIn(">190<", corpo)                              # as 190 peças, não as da página
        self.assertEqual([len(p) for p in paginas], [40, 40, 15])
        tudo = [m for p in paginas for m in p]
        self.assertEqual(sorted(tudo), [f"EC-{i:03d}" for i in range(1, 96)])

    def test_equipamentos_em_campo_o_arquivo_traz_todos_os_contratos(self):
        a, b = self._com_detalhe(95)
        with a, b:
            r = self._pedido("GET", "/relatorios/equipamentos-em-campo?formato=csv")
        self.assertEqual(len(_marcas(r.corpo, "EC")), 95)

    def test_equipamentos_em_campo_lista_curta_continua_inteira_e_sem_paginacao(self):
        a, b = self._com_detalhe(12)
        with a, b:
            corpo = self._pedido("GET", "/relatorios/equipamentos-em-campo").corpo
        self.assertEqual(len(_marcas(corpo, "EC")), 12)
        self.assertNotIn("próxima", corpo)
        self.assertNotIn("todas as páginas", corpo)


if __name__ == "__main__":
    unittest.main()
