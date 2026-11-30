"""Testes: ordenar contratos pelo valor MOSTRADO (ACH-13), relatórios longos paginados (ACH-14) e itens sem equipamento no ranking (ACH-09).

Achados da auditoria de 05/10/2026:
- ACH-13: a lista de contratos mostra o valor realizado dos já devolvidos, mas ordenava pelo locacoes.valor_total: o maior valor mostrado aparecia por
  último. Agora ordena pelo mesmo valor que aparece (sem valor, como nos contratos migrados, sempre no fim, nos dois sentidos).
- ACH-14: "Contratos por período" (milhares de linhas, alguns MB) e "Clientes" carregavam tudo numa página só. Decisão do usuário: 100 linhas por página na tela; o
  CSV continua completo.
- ACH-09: muitos itens migrados estão sem equipamento e sumiam de "Equipamentos mais alugados".
  Decisão do usuário: uma linha por descrição com 10 ocorrências ou mais, marcada "(sem equipamento no catálogo)", e as raras somadas em "Outros sem
  equipamento"; nada é mapeado nem alterado nos dados.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_ordem_por_valor_e_relatorios_longos
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.routers.relatorios import MINIMO_PARA_LINHA_PROPRIA, PAGE_SIZE, SEM_EQUIPAMENTO, itens_mais_alugados
from tests.ajuda_servidor import BaseComServidor


class TestOrdenarPeloValorMostrado(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.t = str(self._n()).replace("-", "")[-8:]            # o banco é um só para a classe inteira: números de contrato únicos por teste
        # por peça e por dia: R$ 5,50 a diária; 1,00 por peça e por dia na quinzena
        self.eq = self._equipamento(diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)

    def n(self, letra):
        return f"OV-{letra}{self.t}"

    def _contrato(self, numero, qtd, periodo="diaria"):
        r, loc = self._gerar(self.cli, [(self.eq, qtd, periodo)], numero=numero)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc

    def _ordem(self, corpo, numeros):
        posicoes = {n: corpo.find(n) for n in numeros}
        self.assertTrue(all(p >= 0 for p in posicoes.values()), posicoes)
        return sorted(numeros, key=lambda n: posicoes[n])

    def _cenario(self):
        self._contrato(self.n("A"), 50)                                              # R$ 275,00 (aberto: vale o assinado)
        c = self._contrato(self.n("C"), 20, "quinzena")                              # R$ 300,00 assinado
        item = self._itens(c)[0]
        r = self._relatorio(c, "devolucao_total", self.n("CR1"), "2026-09-03T10:00", [(item, 20)])   # devolvido em 2 dias: o valor MOSTRADO cai para R$ 220,00
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self._contrato(self.n("B"), 10)                                              # R$ 55,00
        self._sql("INSERT INTO locacoes (numero_original, origem, valor_total) VALUES (?, 'migrado', NULL)", self.n("M"))      # migrado, sem valor

    def test_o_valor_mostrado_do_contrato_devolvido_e_o_realizado(self):
        self._cenario()
        self.assertEqual(self._um("SELECT valor_total FROM locacoes WHERE numero_contrato=?", self.n("C")), 300.0)
        corpo = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc").corpo
        self.assertIn("R$ 220,00", corpo)

    def test_decrescente_segue_o_valor_mostrado_e_deixa_o_sem_valor_por_ultimo(self):
        self._cenario()
        corpo = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc").corpo
        self.assertEqual(self._ordem(corpo, [self.n("A"), self.n("C"), self.n("B"), self.n("M")]), [self.n("A"), self.n("C"), self.n("B"), self.n("M")])      # 250, 200, 50, sem valor
        # (pelo valor guardado seria OV-C, 285, na frente de OV-A)

    def test_crescente_tambem(self):
        self._cenario()
        corpo = self._pedido("GET", "/locacoes?ordenar=valor&direcao=asc").corpo
        self.assertEqual(self._ordem(corpo, [self.n("A"), self.n("C"), self.n("B"), self.n("M")]), [self.n("B"), self.n("C"), self.n("A"), self.n("M")])      # 50, 200, 250, sem valor

    def test_a_ordem_por_valor_vale_entre_paginas(self):
        self._cenario()
        for i in range(PAGE_SIZE_LISTA + 5):
            self._sql("INSERT INTO locacoes (numero_original, origem, valor_total) VALUES (?, 'migrado', NULL)", f"OV-X{self.t}-{i:03d}")
        primeira = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc&pagina=1").corpo
        self.assertEqual(self._ordem(primeira, [self.n("A"), self.n("C"), self.n("B")]), [self.n("A"), self.n("C"), self.n("B")])
        self.assertNotIn(f"OV-X{self.t}", primeira.split(self.n("B"))[0])                      # nenhum sem valor antes dos que têm valor
        segunda = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc&pagina=2")
        self.assertEqual(segunda.status, 200)
        for letra in "ACB":
            self.assertNotIn(self.n(letra), segunda.corpo)                          # os que têm valor ficaram na primeira página

    def test_as_outras_ordenacoes_continuam_como_eram(self):
        self._cenario()
        for ordenar in ("data", "cliente", "contrato", "relatorio"):
            self.assertEqual(self._pedido("GET", f"/locacoes?ordenar={ordenar}&direcao=asc").status, 200, ordenar)

    def test_filtro_e_ordenacao_juntos(self):
        self._cenario()
        corpo = self._pedido("GET", "/locacoes?ordenar=valor&direcao=desc&origem=sistema").corpo
        self.assertNotIn(self.n("M"), corpo)
        self.assertEqual(self._ordem(corpo, [self.n("A"), self.n("C"), self.n("B")]), [self.n("A"), self.n("C"), self.n("B")])


PAGE_SIZE_LISTA = 40


class TestRelatoriosPaginados(BaseComServidor):
    def _clientes(self, n, prefixo):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.executemany("INSERT INTO clientes (nome, nome_original, ativo, origem) VALUES (?, ?, 1, 'sistema')", [(f"{prefixo}{i:04d}", f"{prefixo}{i:04d}") for i in range(n)])
        conn.commit()
        conn.close()

    def _contratos(self, n, prefixo, data="2026-03-15"):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.executemany("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', ?)", [(f"{prefixo}{i:04d}", data) for i in range(n)])
        conn.commit()
        conn.close()

    def test_o_tamanho_da_pagina_e_100(self):
        self.assertEqual(PAGE_SIZE, 100)

    def test_clientes_na_tela_vem_em_paginas_de_100(self):
        self._clientes(250, "RP-C")
        total = self._um("SELECT COUNT(*) FROM clientes WHERE ativo=1")
        primeira = self._pedido("GET", "/relatorios/clientes").corpo
        self.assertEqual(primeira.count("RP-C"), 100)
        self.assertIn(f"{total} registros", primeira)
        self.assertIn(f"página 1 de {-(-total // 100)}", primeira)
        self.assertIn("próxima →", primeira)
        self.assertNotIn("← anterior", primeira)
        ultima = self._pedido("GET", f"/relatorios/clientes?pagina={-(-total // 100)}").corpo
        self.assertIn("← anterior", ultima)
        self.assertNotIn("próxima →", ultima)

    def test_o_csv_de_clientes_sai_completo(self):
        self._clientes(130, "RP-D")
        csv = self._pedido("GET", "/relatorios/clientes?formato=csv").corpo
        self.assertEqual(csv.count("RP-D"), 130)

    def test_pagina_enorme_ou_invalida_abre_a_ultima_ou_a_primeira(self):
        self._clientes(120, "RP-E")
        self.assertEqual(self._pedido("GET", "/relatorios/clientes?pagina=99999999999999999999").status, 200)
        self.assertEqual(self._pedido("GET", "/relatorios/clientes?pagina=0").status, 200)

    def test_contratos_por_periodo_paginados_e_com_o_filtro_nos_links(self):
        self._contratos(230, "RP-L", "2031-03-15")
        corpo = self._pedido("GET", "/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31").corpo
        self.assertEqual(corpo.count("RP-L"), 100)
        self.assertIn("230 registros — página 1 de 3", corpo)
        self.assertIn("?inicio=2031-01-01&amp;fim=2031-12-31&amp;pagina=2" if "&amp;" in corpo else "?inicio=2031-01-01&fim=2031-12-31&pagina=2", corpo)
        terceira = self._pedido("GET", "/relatorios/locacoes?inicio=2031-01-01&fim=2031-12-31&pagina=3").corpo
        self.assertEqual(terceira.count("RP-L"), 30)

    def test_o_csv_de_contratos_sai_completo(self):
        self._contratos(230, "RP-M", "2032-03-15")
        csv = self._pedido("GET", "/relatorios/locacoes?formato=csv&inicio=2032-01-01&fim=2032-12-31").corpo
        self.assertEqual(csv.count("RP-M"), 230)

    def test_relatorio_curto_nao_mostra_paginacao(self):
        self._contratos(3, "RP-N", "2033-03-15")
        corpo = self._pedido("GET", "/relatorios/locacoes?inicio=2033-01-01&fim=2033-12-31").corpo
        self.assertEqual(corpo.count("RP-N"), 3)
        self.assertNotIn("class=\"pagination\"", corpo)
        self.assertIn("3 registros.", corpo)


class TestSemEquipamentoNoRanking(BaseComServidor):
    def _itens_sem_equipamento(self, descricao, n):
        """`n` contratos migrados, cada um com um item de `descricao` e sem equipamento do catálogo (o ranking conta contratos)."""
        for _ in range(n):
            loc = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-01-01') RETURNING id", f"SE-{self._n()}")[0][0]
            self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, ?, 1)", loc, descricao)

    def _ranking(self):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            return itens_mais_alugados(conn)
        finally:
            conn.close()

    def test_o_corte_para_linha_propria_e_10(self):
        self.assertEqual(MINIMO_PARA_LINHA_PROPRIA, 10)

    def test_descricao_frequente_ganha_linha_propria_marcada(self):
        self._itens_sem_equipamento("Talhadeira", 12)
        self._itens_sem_equipamento("TALHADEIRA ", 3)              # mesma descrição (sem diferenciar maiúscula e espaços nas pontas)
        ranking = self._ranking()
        linha = [l for l in ranking if l[0] == "Talhadeira"]
        self.assertEqual(linha, [("Talhadeira", SEM_EQUIPAMENTO, 15)])

    def test_as_raras_somam_em_outros(self):
        self._itens_sem_equipamento("balde-raro-a", 3)
        self._itens_sem_equipamento("balde-raro-b", 2)
        outros = [l for l in self._ranking() if l[0].startswith("Outros sem equipamento")]
        self.assertEqual(len(outros), 1)
        self.assertEqual(outros[0][1], SEM_EQUIPAMENTO)
        self.assertGreaterEqual(outros[0][2], 5)
        self.assertRegex(outros[0][0], r"^Outros sem equipamento \(\d+ descrições\)$")
        self.assertFalse([l for l in self._ranking() if l[0] == "Balde-raro-a"])

    def test_o_total_do_ranking_bate_com_os_contratos_de_cada_equipamento_ou_descricao(self):
        self._itens_sem_equipamento("Ponteira", 11)
        esperado = (self._um("SELECT COUNT(*) FROM (SELECT DISTINCT locacao_id, equipamento_id FROM locacao_itens WHERE equipamento_id IS NOT NULL)")
                    + self._um("SELECT COUNT(*) FROM (SELECT DISTINCT locacao_id, lower(trim(COALESCE(descricao_original, ''))) FROM locacao_itens WHERE equipamento_id IS NULL)"))
        self.assertEqual(sum(l[2] for l in self._ranking()), esperado)

    def test_o_mesmo_equipamento_em_duas_linhas_do_mesmo_contrato_conta_uma_vez(self):
        # uma remessa ou uma troca do mesmo equipamento cria outra linha de item no contrato: o ranking é por número de contratos
        equip = self._equipamento(nome=f"Cavalete {self._n()}")
        loc = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES ('SE-2L', 'migrado', '2020-01-01') RETURNING id")[0][0]
        for _ in range(2):
            self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'cavalete', 1)", loc, equip)
        nome = self._um("SELECT nome FROM equipamentos WHERE id=?", equip)
        self.assertIn((nome, "Teste", 1), self._ranking())
        outro = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES ('SE-2M', 'migrado', '2020-01-02') RETURNING id")[0][0]
        self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'cavalete', 1)", outro, equip)
        self.assertIn((nome, "Teste", 2), self._ranking())

    def test_a_mesma_descricao_duas_vezes_no_mesmo_contrato_conta_uma_vez(self):
        for _ in range(10):
            loc = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-01-01') RETURNING id", f"SE-{self._n()}")[0][0]
            for _ in range(2):
                self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Ponteira dupla', 1)", loc)
        self.assertIn(("Ponteira dupla", SEM_EQUIPAMENTO, 10), self._ranking())

    def test_o_ranking_esta_em_ordem_decrescente(self):
        self._itens_sem_equipamento("Martelo rompedor", 40)
        contagens = [l[2] for l in self._ranking()]
        self.assertEqual(contagens, sorted(contagens, reverse=True))

    def test_equipamento_do_catalogo_continua_na_lista(self):
        equip = self._equipamento(nome=f"Cavalete {self._n()}")
        loc = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES ('SE-CAT', 'migrado', '2020-01-01') RETURNING id")[0][0]
        self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'cavalete', 1)", loc, equip)
        nome = self._um("SELECT nome FROM equipamentos WHERE id=?", equip)
        self.assertIn((nome, "Teste", 1), self._ranking())

    def test_descricao_em_branco(self):
        self._itens_sem_equipamento("", 10)
        self.assertTrue([l for l in self._ranking() if l[0] == "(descrição em branco)"])

    def test_a_tela_e_o_csv_trazem_as_linhas_marcadas(self):
        self._itens_sem_equipamento("Ponteira de teste", 15)
        corpo = self._pedido("GET", "/relatorios/equipamentos-mais-alugados").corpo
        self.assertIn("Ponteira de teste", corpo)
        self.assertIn(SEM_EQUIPAMENTO, corpo)
        self.assertIn("não foram associados a um equipamento do catálogo", corpo)
        csv = self._pedido("GET", "/relatorios/equipamentos-mais-alugados?formato=csv").corpo
        self.assertIn("Ponteira de teste;(sem equipamento no catálogo);15", csv)

    def test_nada_e_alterado_nos_dados(self):
        self._itens_sem_equipamento("Gerador de teste", 12)
        antes = self._um("SELECT COUNT(*) FROM locacao_itens WHERE equipamento_id IS NULL")
        self._pedido("GET", "/relatorios/equipamentos-mais-alugados")
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_itens WHERE equipamento_id IS NULL"), antes)


if __name__ == "__main__":
    unittest.main()
