"""Testes: a ficha do cliente responde "o que ele tem e quanto deve" sem abrir contrato por contrato (MEL-01 da revisão geral das telas de 10/11/2026).

O defeito: o cliente liga perguntando o que tem e quanto deve. A ficha dava só o total pendente; para saber o equipamento e o prazo era preciso abrir contrato por contrato (8 cliques para um
cliente com 3 contratos abertos).

A regra:
  - quadro "Com o cliente agora" na ficha: uma linha por contrato e equipamento que está com ele (equipamento, quantidade, contrato com link, prazo e, se já passou, os dias de atraso). É a
    MESMA conta do documento "Equipamentos em campo" (relatorios_dados.equipamentos_em_campo), só dos contratos dele; devolução parcial tira o que voltou, devolução total tira o contrato;
  - os contratos antigos da planilha marcados como "equipamento não devolvido" aparecem numa linha à parte (o sistema não tem peça por peça deles), para o quadro nunca dizer "nada" quando a
    planilha diz que ficou equipamento;
  - o histórico de contratos ganha as colunas Valor e Pendente: Valor é o mesmo da lista de Contratos (valores_de_exibicao) e Pendente é o saldo das contas a receber do contrato (o que
    falta receber, descontado o já pago); contrato antigo, que não tem as duas coisas, mostra "—";
  - o total "pendente" do cartão Financeiro continua sendo o de todas as contas do cliente: o que não está em nenhum contrato (conta lançada à parte) aparece numa nota embaixo do histórico,
    para a soma das linhas fechar com o cartão.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_ficha_do_cliente_com_o_cliente_agora
"""
import re
import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app import relatorios_dados
from app.utils import saldo_a_receber_do_contrato, saldos_a_receber_dos_contratos
from tests.ajuda_servidor import BaseComServidor


class TestFichaDoCliente(BaseComServidor):
    ATRASADO = dict(inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
    NO_PRAZO = dict(inicio="2031-01-05T08:00", termino="2031-01-20T08:00")

    def _contrato(self, cliente, itens, **datas):
        """Contrato do sistema do cliente. `itens` = [(equipamento_id, quantidade)]. Devolve (id do contrato, [ids dos itens])."""
        r, loc = self._gerar(cliente, [(eq, q, "semana") for eq, q in itens], **(datas or self.ATRASADO))
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._itens(loc)

    def _ficha(self, cliente, consulta=""):
        return self._pedido("GET", f"/clientes/{cliente}{consulta}").corpo

    def _quadro(self, pagina):
        """O texto do quadro "Com o cliente agora" (do título ao fim do cartão), ou None."""
        achado = re.search(r'<div class="card" id="com-o-cliente-agora">(.*?)\n</div>\n', pagina, re.S)
        return achado.group(1) if achado else None

    def _linhas_do_quadro(self, pagina):
        """[(equipamento, quantidade, número do contrato, prazo, atraso)] — uma por linha da tabela do quadro."""
        quadro = self._quadro(pagina) or ""
        saida = []
        for tr in re.findall(r"<tr>(.*?)</tr>", quadro.split("<tbody>")[-1], re.S):
            celulas = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(celulas) == 4:
                saida.append(tuple(celulas))
        return saida

    def _historico(self, pagina):
        """Cada linha do histórico de contratos: {contrato, situacao, valor, pendente}, lidas pelas colunas do cabeçalho."""
        bloco = pagina.split("Histórico de contratos")[1]
        cabecalho = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<th[^>]*>(.*?)</th>", bloco.split("</thead>")[0], re.S)]
        linhas = []
        for tr in re.findall(r"<tr>(.*?)</tr>", bloco.split("<tbody>")[1].split("</tbody>")[0], re.S):
            celulas = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(celulas) == len(cabecalho):
                linhas.append(dict(zip(cabecalho, celulas)))
        return cabecalho, linhas

    # ---------------------------------------------------------------- o quadro "Com o cliente agora"
    def test_cliente_sem_contrato_diz_que_nao_tem_nada(self):
        cli = self._cliente()
        quadro = self._quadro(self._ficha(cli))
        self.assertIsNotNone(quadro, "o quadro não apareceu")
        self.assertIn("Com o cliente agora", quadro)
        self.assertIn("Nenhum equipamento com este cliente agora.", quadro)
        self.assertNotIn("<table", quadro)

    def test_lista_cada_equipamento_com_a_quantidade_o_contrato_e_o_prazo(self):
        cli, bet, and_ = self._cliente(), self._equipamento("Roçadeira 400L"), self._equipamento("Cavalete fachadeiro")
        loc, _ = self._contrato(cli, [(bet, 2), (and_, 10)], numero="CT-QUADRO-1", **self.NO_PRAZO)
        pagina = self._ficha(cli)
        linhas = self._linhas_do_quadro(pagina)
        self.assertEqual(sorted(linhas), sorted([("Roçadeira 400L", "2", "CT-QUADRO-1", "20/01/2031"), ("Cavalete fachadeiro", "10", "CT-QUADRO-1", "20/01/2031")]))
        self.assertIn(f'<a class="plaqueta" href="/locacoes/{loc}">CT-QUADRO-1</a>', self._quadro(pagina))
        self.assertIn("12 peças em 1 contrato", self._quadro(pagina))

    def test_a_soma_do_cabecalho_conta_pecas_e_contratos_de_todos_os_contratos(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Soma")
        self._contrato(cli, [(bet, 2)], numero="CT-SOMA-1", **self.NO_PRAZO)
        self._contrato(cli, [(bet, 3)], numero="CT-SOMA-2", **self.NO_PRAZO)
        self.assertIn("5 peças em 2 contratos", self._quadro(self._ficha(cli)))

    def test_um_contrato_com_uma_peca_diz_peca_e_contrato_no_singular(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Singular")
        self._contrato(cli, [(bet, 1)], **self.NO_PRAZO)
        self.assertIn("1 peça em 1 contrato", self._quadro(self._ficha(cli)))

    def test_devolucao_parcial_tira_so_o_que_voltou(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Parcial")
        loc, itens = self._contrato(cli, [(bet, 5)], numero="CT-PARCIAL-1", **self.NO_PRAZO)
        r = self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2031-01-10T10:00", [(itens[0], 2, "")])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)                # data à frente: grava e avisa
        self.assertEqual(self._linhas_do_quadro(self._ficha(cli)), [("Roçadeira Parcial", "3", "CT-PARCIAL-1", "20/01/2031")])

    def test_devolucao_total_tira_o_contrato_do_quadro(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Total")
        loc, itens = self._contrato(cli, [(bet, 2)], numero="CT-TOTAL-1", **self.NO_PRAZO)
        self.assertEqual(len(self._linhas_do_quadro(self._ficha(cli))), 1)
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2031-01-10T10:00", [(itens[0], 2, "")])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        pagina = self._ficha(cli)
        self.assertEqual(self._linhas_do_quadro(pagina), [])
        self.assertIn("Nenhum equipamento com este cliente agora.", self._quadro(pagina))

    def test_contrato_fora_do_prazo_mostra_os_dias_de_atraso_e_no_prazo_nao(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Atraso")
        self._contrato(cli, [(bet, 1)], numero="CT-ATRASO-1", **self.ATRASADO)
        esperado = (date.today() - date(2026, 9, 8)).days
        linha = self._linhas_do_quadro(self._ficha(cli))[0]
        self.assertIn(f"08/09/2026 {esperado} dias de atraso", linha[3])
        outro, eq = self._cliente(), self._equipamento("Roçadeira No Prazo")
        self._contrato(outro, [(eq, 1)], **self.NO_PRAZO)
        self.assertNotIn("atraso", self._quadro(self._ficha(outro)))

    def test_um_dia_de_atraso_fica_no_singular(self):
        from datetime import datetime, timedelta
        ontem = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT10:00")
        inicio = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%dT08:00")
        cli, bet = self._cliente(), self._equipamento("Roçadeira Ontem")
        self._contrato(cli, [(bet, 1)], inicio=inicio, termino=ontem)
        self.assertIn("1 dia de atraso", self._quadro(self._ficha(cli)))

    def test_os_mais_atrasados_vem_primeiro(self):
        cli, a, b = self._cliente(), self._equipamento("Equip Folgado"), self._equipamento("Equip Atrasado")
        self._contrato(cli, [(a, 1)], numero="CT-ORDEM-1", **self.NO_PRAZO)
        self._contrato(cli, [(b, 1)], numero="CT-ORDEM-2", **self.ATRASADO)
        self.assertEqual([l[0] for l in self._linhas_do_quadro(self._ficha(cli))], ["Equip Atrasado", "Equip Folgado"])

    def test_so_aparece_o_que_e_do_cliente_da_ficha(self):
        cli, outro, bet = self._cliente(), self._cliente(), self._equipamento("Roçadeira Alheia")
        self._contrato(outro, [(bet, 4)], numero="CT-ALHEIO-1", **self.NO_PRAZO)
        pagina = self._ficha(cli)
        self.assertNotIn("CT-ALHEIO-1", pagina)
        self.assertEqual(self._linhas_do_quadro(pagina), [])

    def test_assistencia_tecnica_nao_tira_a_maquina_do_quadro(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Conserto")
        loc, itens = self._contrato(cli, [(bet, 1)], **self.NO_PRAZO)
        r = self._relatorio(loc, "assistencia_tecnica", f"AT-{self._n()}", "2031-01-08T10:00", [(itens[0], 1, "")], causa_provavel="Capacitor", servico_realizado="Troca na obra")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(len(self._linhas_do_quadro(self._ficha(cli))), 1)

    def test_o_nome_do_equipamento_com_sinais_de_html_nao_vira_pagina(self):
        cli, eq = self._cliente(), self._equipamento('Serra <script>alert(1)</script> & "Cia"')
        self._contrato(cli, [(eq, 1)], **self.NO_PRAZO)
        quadro = self._quadro(self._ficha(cli))
        self.assertNotIn("<script>alert(1)</script>", quadro)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", quadro)

    def test_o_quadro_e_a_mesma_conta_do_documento_equipamentos_em_campo(self):
        cli, bet, and_ = self._cliente(), self._equipamento("Roçadeira Mesma Conta"), self._equipamento("Cavalete Mesma Conta")
        loc, itens = self._contrato(cli, [(bet, 3), (and_, 8)], numero="CT-MESMA-1", **self.ATRASADO)
        self._relatorio(loc, "devolucao_parcial", f"DP-{self._n()}", "2026-09-05T10:00", [(itens[1], 3, "")])
        outro, eq = self._cliente(), self._equipamento("Roçadeira Outro")
        self._contrato(outro, [(eq, 2)], numero="CT-MESMA-2", **self.NO_PRAZO)
        conn = database_mod.get_connection()
        try:
            geral, _ = relatorios_dados.equipamentos_em_campo(conn)
            so_dele, _ = relatorios_dados.equipamentos_em_campo(conn, cliente_id=cli)
        finally:
            conn.close()
        self.assertEqual(so_dele, [d for d in geral if d["cliente_id"] == cli])
        self.assertEqual(sorted((d["equipamento"], d["quantidade"]) for d in so_dele), [("Cavalete Mesma Conta", 5), ("Roçadeira Mesma Conta", 3)])
        self.assertEqual(sorted((l[0], l[1]) for l in self._linhas_do_quadro(self._ficha(cli))), [("Cavalete Mesma Conta", "5"), ("Roçadeira Mesma Conta", "3")])

    # ---------------------------------------------------------------- contrato antigo da planilha marcado como não devolvido
    def _contrato_antigo(self, cliente, numero, itens, nao_devolvido=True):
        loc = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, equipamento_nao_devolvido, numero_contrato) VALUES (?, 'migrado', 'encerrado', ?, ?) RETURNING id",
                        cliente, 1 if nao_devolvido else 0, numero)[0][0]
        for nome, qtd in itens:
            self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, ?, ?)", loc, nome, qtd)
        return loc

    def test_contrato_antigo_nao_devolvido_aparece_numa_linha_a_parte_e_o_quadro_nao_diz_nada(self):
        cli = self._cliente()
        loc = self._contrato_antigo(cli, "ANTIGO-77", [("Cavalete", 6), ("Roçadeira", 1)])
        quadro = self._quadro(self._ficha(cli))
        self.assertNotIn("Nenhum equipamento com este cliente agora.", quadro)
        self.assertIn("Contratos antigos, da planilha, marcados como equipamento não devolvido", quadro)
        self.assertIn(f'<a class="plaqueta" href="/locacoes/{loc}">ANTIGO-77</a>', quadro)
        self.assertIn("6x Cavalete; 1x Roçadeira", quadro)

    def test_contrato_antigo_devolvido_nao_aparece_no_quadro(self):
        cli = self._cliente()
        self._contrato_antigo(cli, "ANTIGO-OK", [("Cavalete", 6)], nao_devolvido=False)
        quadro = self._quadro(self._ficha(cli))
        self.assertNotIn("ANTIGO-OK", quadro)
        self.assertIn("Nenhum equipamento com este cliente agora.", quadro)

    def test_contrato_antigo_de_outro_cliente_nao_aparece(self):
        cli, outro = self._cliente(), self._cliente()
        self._contrato_antigo(outro, "ANTIGO-ALHEIO", [("Cavalete", 6)])
        self.assertNotIn("ANTIGO-ALHEIO", self._ficha(cli))

    def test_antigo_e_do_sistema_aparecem_juntos(self):
        cli, bet = self._cliente(), self._equipamento("Roçadeira Junta")
        self._contrato(cli, [(bet, 2)], numero="CT-JUNTO-1", **self.NO_PRAZO)
        self._contrato_antigo(cli, "ANTIGO-JUNTO", [("Cavalete", 3)])
        quadro = self._quadro(self._ficha(cli))
        self.assertIn("CT-JUNTO-1", quadro)
        self.assertIn("ANTIGO-JUNTO", quadro)

    # ---------------------------------------------------------------- Valor e Pendente no histórico
    def test_o_historico_ganha_as_colunas_valor_e_pendente(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Historico")
        self._contrato(cli, [(eq, 1)], numero="CT-HIST-1", **self.NO_PRAZO)
        cabecalho, _ = self._historico(self._ficha(cli))
        self.assertEqual(cabecalho, ["Data", "Contrato", "Relatório", "Situação", "Valor", "Pendente", "Financeiro", ""])

    def test_valor_e_o_do_contrato_e_pendente_e_o_que_falta_receber(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Valor")
        loc, _ = self._contrato(cli, [(eq, 1)], numero="CT-VALOR-1", **self.NO_PRAZO)
        self._sql("UPDATE contas_receber SET valor=1000, valor_pago=0, status='aberto' WHERE locacao_id=?", loc)
        self._sql("UPDATE locacoes SET valor_total=1000 WHERE id=?", loc)
        _, linhas = self._historico(self._ficha(cli))
        linha = next(l for l in linhas if l["Contrato"] == "CT-VALOR-1")
        self.assertEqual((linha["Valor"], linha["Pendente"]), ("R$ 1.000,00", "R$ 1.000,00"))

    def test_pagamento_parcial_so_deixa_pendente_o_que_falta(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Parcial Pago")
        loc, _ = self._contrato(cli, [(eq, 1)], numero="CT-PAGOPARCIAL-1", **self.NO_PRAZO)
        self._sql("UPDATE contas_receber SET valor=1000, valor_pago=350, status='parcial' WHERE locacao_id=?", loc)
        self._sql("UPDATE locacoes SET valor_total=1000 WHERE id=?", loc)
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "CT-PAGOPARCIAL-1")
        self.assertEqual((linha["Valor"], linha["Pendente"]), ("R$ 1.000,00", "R$ 650,00"))

    def test_conta_paga_deixa_o_pendente_em_traco(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Quitada")
        loc, _ = self._contrato(cli, [(eq, 1)], numero="CT-QUITADO-1", **self.NO_PRAZO)
        self._sql("UPDATE contas_receber SET valor=1000, valor_pago=1000, status='pago' WHERE locacao_id=?", loc)
        self._sql("UPDATE locacoes SET valor_total=1000 WHERE id=?", loc)
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "CT-QUITADO-1")
        self.assertEqual((linha["Valor"], linha["Pendente"]), ("R$ 1.000,00", "—"))

    def test_contas_canceladas_e_pagas_nao_entram_no_pendente_e_as_abertas_se_somam(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Contas")
        loc, _ = self._contrato(cli, [(eq, 1)], numero="CT-CONTAS-1", **self.NO_PRAZO)
        self._sql("UPDATE contas_receber SET valor=600, valor_pago=0, status='aberto' WHERE locacao_id=? AND automatica=1", loc)
        self._sql("UPDATE locacoes SET valor_total=1900 WHERE id=?", loc)
        for valor, pago, status in ((400, 100, "parcial"), (500, 0, "cancelado"), (300, 0, "pago")):
            self._sql("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 'parcela', ?, ?, '2031-02-01', ?)", cli, loc, valor, pago, status)
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "CT-CONTAS-1")
        self.assertEqual(linha["Pendente"], "R$ 900,00")                          # 600 (aberta) + 300 (400 menos os 100 já pagos); a cancelada e a "paga" não entram

    def test_contrato_do_sistema_em_cortesia_mostra_r_zero_e_nao_traco(self):
        cli = self._cliente()
        gratis = self._equipamento("Escora cortesia", diaria=0.0, semana=0.0, quinzena=0.0, mes=0.0)
        self._contrato(cli, [(gratis, 3)], numero="CT-GRATIS-1", **self.NO_PRAZO)
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "CT-GRATIS-1")
        self.assertEqual(linha["Valor"], "R$ 0,00")
        self.assertEqual(linha["Pendente"], "—")

    def test_contrato_antigo_com_conta_em_aberto_mostra_o_pendente_para_a_soma_fechar_com_o_cartao(self):
        cli = self._cliente()
        loc = self._contrato_antigo(cli, "ANTIGO-CONTA", [("Cavalete", 1)], nao_devolvido=False)
        self._sql("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 'saldo do contrato antigo', 80, 0, '2031-02-01', 'aberto')", cli, loc)
        pagina = self._ficha(cli)
        linha = next(l for l in self._historico(pagina)[1] if l["Contrato"] == "ANTIGO-CONTA")
        self.assertEqual(linha["Pendente"], "R$ 80,00")
        self.assertNotIn("contas lançadas à parte", pagina)                       # a conta está numa linha: nada a explicar à parte

    def test_conta_a_parte_paga_ou_cancelada_nao_entra_na_nota(self):
        cli = self._cliente()
        for valor, pago, status in ((90, 0, "pago"), (70, 0, "cancelado")):
            self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, 'avulsa', ?, ?, '2031-02-01', ?)", cli, valor, pago, status)
        self.assertNotIn("contas lançadas à parte", self._ficha(cli))

    def test_contrato_sem_prazo_vai_para_o_fim_do_quadro_com_traco(self):
        cli, a, b = self._cliente(), self._equipamento("Equip Com Prazo"), self._equipamento("Equip Sem Prazo")
        self._contrato(cli, [(a, 1)], numero="CT-COMPRAZO", **self.NO_PRAZO)
        sem, _ = self._contrato(cli, [(b, 1)], numero="CT-SEMPRAZO", **self.ATRASADO)
        self._sql("UPDATE locacoes SET data_devolucao_prevista=NULL WHERE id=?", sem)
        linhas = self._linhas_do_quadro(self._ficha(cli))
        self.assertEqual([l[0] for l in linhas], ["Equip Com Prazo", "Equip Sem Prazo"])
        self.assertEqual(linhas[1][3], "—")

    def test_contrato_antigo_mostra_traco_nas_duas_colunas(self):
        cli = self._cliente()
        self._contrato_antigo(cli, "ANTIGO-TRACO", [("Cavalete", 1)])
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "ANTIGO-TRACO")
        self.assertEqual((linha["Valor"], linha["Pendente"]), ("—", "—"))

    def test_o_valor_do_historico_e_o_da_lista_de_contratos_depois_da_devolucao_total(self):
        """Contrato todo devolvido mostra o valor REALIZADO (a mesma regra da lista de Contratos), não o total assinado."""
        cli, eq = self._cliente(), self._equipamento("Roçadeira Realizado")
        loc, itens = self._contrato(cli, [(eq, 1)], numero="CT-REAL-1", **self.ATRASADO)
        r = self._relatorio(loc, "devolucao_total", f"DT-{self._n()}", "2026-09-03T10:00", [(itens[0], 1, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        linha = next(l for l in self._historico(self._ficha(cli))[1] if l["Contrato"] == "CT-REAL-1")
        lista = re.sub(r"\s+", " ", self._pedido("GET", "/locacoes?q=CT-REAL-1").corpo)
        self.assertTrue(linha["Valor"].startswith("R$ "), linha["Valor"])
        self.assertIn(linha["Valor"], lista)                                        # o mesmo valor que a lista de Contratos mostra para o contrato
        assinado = self._um("SELECT valor_original FROM locacoes WHERE id=?", loc)
        self.assertNotEqual(linha["Valor"], "R$ " + f"{assinado:,.2f}".replace(",", "§").replace(".", ",").replace("§", "."))   # e não o total assinado (7 dias): a devolução veio no 3º dia

    def test_a_soma_das_linhas_mais_a_conta_a_parte_fecha_com_o_cartao_financeiro(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Fecha")
        l1, _ = self._contrato(cli, [(eq, 1)], numero="CT-FECHA-1", **self.NO_PRAZO)
        l2, _ = self._contrato(cli, [(eq, 1)], numero="CT-FECHA-2", **self.NO_PRAZO)
        self._sql("UPDATE contas_receber SET valor=1000, valor_pago=250, status='parcial' WHERE locacao_id=?", l1)
        self._sql("UPDATE contas_receber SET valor=400, valor_pago=0, status='aberto' WHERE locacao_id=?", l2)
        self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'taxa avulsa', 120, '2031-02-01', 'aberto')", cli)
        pagina = self._ficha(cli)
        _, linhas = self._historico(pagina)
        em_contratos = sum(float(l["Pendente"].replace("R$ ", "").replace(".", "").replace(",", ".")) for l in linhas if l["Pendente"] != "—")
        self.assertEqual(em_contratos, 750 + 400)
        self.assertRegex(pagina, r"R\$\s*120,00 pendentes? em contas lançadas à parte, sem contrato")
        cartao = re.search(r'<h2>Financeiro</h2>.*?<div class="v">(.*?)</div>', pagina, re.S).group(1).strip()
        self.assertEqual(cartao, "R$ 1.270,00")                            # 750 + 400 + 120

    def test_sem_conta_a_parte_a_nota_nao_aparece(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Sem Nota")
        self._contrato(cli, [(eq, 1)], **self.NO_PRAZO)
        self.assertNotIn("contas lançadas à parte", self._ficha(cli))

    def test_o_historico_vazio_ocupa_todas_as_colunas(self):
        cli = self._cliente()
        pagina = self._ficha(cli)
        self.assertRegex(pagina, r'<td colspan="8" class="table-empty">Nenhum contrato registrado')

    def test_a_segunda_pagina_do_historico_tambem_tem_valor_e_pendente(self):
        cli, eq = self._cliente(), self._equipamento("Roçadeira Paginas")
        for i in range(41):
            self._contrato_antigo(cli, f"PAG-{i:03d}", [("Cavalete", 1)], nao_devolvido=False)
        cabecalho, linhas = self._historico(self._ficha(cli, "?pagina=2"))
        self.assertIn("Valor", cabecalho)
        self.assertIn("Pendente", cabecalho)
        self.assertEqual(len(linhas), 1)


class TestSaldosEmLote(unittest.TestCase):
    """saldos_a_receber_dos_contratos: a conta de saldo_a_receber_do_contrato para vários contratos numa consulta só (sem banco de servidor: um banco em memória)."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(Path(database_mod.SCHEMA_PATH).read_text(encoding="utf-8"))
        self.cliente = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Fulano')").lastrowid

    def _contrato(self, *contas):
        loc = self.conn.execute("INSERT INTO locacoes (cliente_id, origem) VALUES (?, 'sistema')", (self.cliente,)).lastrowid
        for valor, pago, status in contas:
            self.conn.execute("INSERT INTO contas_receber (cliente_id, locacao_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, 'c', ?, ?, '2031-01-01', ?)",
                              (self.cliente, loc, valor, pago, status))
        return loc

    def test_soma_o_saldo_das_contas_abertas_e_parciais_de_cada_contrato(self):
        a = self._contrato((600, 0, "aberto"), (400, 100, "parcial"))
        b = self._contrato((50, 0, "aberto"))
        c = self._contrato((900, 900, "pago"), (500, 0, "cancelado"))
        d = self._contrato()
        saldos = saldos_a_receber_dos_contratos(self.conn, [a, b, c, d])
        self.assertEqual(saldos, {a: 900.0, b: 50.0})                              # quem não deve nada não aparece (vale 0)

    def test_o_saldo_de_um_contrato_so_e_o_mesmo_da_funcao_de_um_contrato_so(self):
        a = self._contrato((600, 0, "aberto"), (400, 100, "parcial"))
        self.assertEqual(saldo_a_receber_do_contrato(self.conn, a), 900.0)
        self.assertEqual(saldo_a_receber_do_contrato(self.conn, self._contrato()), 0.0)

    def test_pagamento_a_mais_nao_abate_outra_conta(self):
        a = self._contrato((100, 150, "parcial"), (200, 0, "aberto"))
        self.assertEqual(saldos_a_receber_dos_contratos(self.conn, [a]), {a: 200.0})

    def test_mais_de_500_contratos_de_uma_vez_nenhum_fica_de_fora(self):
        ids = [self._contrato((10 + i % 7, 0, "aberto")) for i in range(1100)]
        saldos = saldos_a_receber_dos_contratos(self.conn, ids)
        self.assertEqual(len(saldos), 1100)
        self.assertEqual(saldos[ids[-1]], float(10 + 1099 % 7))

    def test_lista_vazia_e_repetida(self):
        a = self._contrato((10, 0, "aberto"))
        self.assertEqual(saldos_a_receber_dos_contratos(self.conn, []), {})
        self.assertEqual(saldos_a_receber_dos_contratos(self.conn, [a, a, a]), {a: 10.0})


if __name__ == "__main__":
    unittest.main()
