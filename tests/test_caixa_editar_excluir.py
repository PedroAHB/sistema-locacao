"""Testes: editar e excluir lançamentos do Caixa (app/caixa.py; rotas /financeiro/movimentacao/{id}/editar e /excluir; aba
Caixa e app/templates/financeiro_movimentacao_editar.html).

Regras decididas pelo dono do sistema:
- lançamento AVULSO (lançado à mão no Caixa): tudo pode ser corrigido (tipo, valor, data, categoria, descrição), com aviso de
  confirmação, e pode ser excluído de vez;
- PAGAMENTO DE CONTA (o lançamento criado ao pagar uma conta a receber ou a pagar): valor, data e hora, forma de pagamento
  e quem pagou; o tipo segue a conta. Como o lançamento É o pagamento, mudar ou excluir recalcula a conta (quanto já foi pago,
  data do pagamento, situação) e, se for de um contrato, o pagamento e a situação do contrato;
- o "valor pago" digitado no relatório de um contrato aparece no Caixa, mas se corrige no relatório: a linha tem o botão
  "Abrir relatório", não Editar;
- todo Editar e todo Excluir exige um MOTIVO; o log [ATIVIDADE] guarda quem, o que mudou e o motivo;
- valor e data seguem as regras do passo 2.2 (teto de R$ 100 milhões, data que existe);
- sem limite de tempo: um lançamento antigo também pode ser corrigido.

Parte roda em bancos SQLite em memória (app/schema.sql) e parte sobe o sistema inteiro (uvicorn, numa porta livre, com um
banco temporário). Nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import hashlib
import http.client
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

import app.database as database_mod
from app.caixa import buscar_lancamento, editar_lancamento, excluir_lancamento
from app.database import SCHEMA_PATH
from app.main import app
from app.routers import financeiro
from app.utils import calcular_financeiro_locacao, recalcular_valor_total_contrato, registrar_recebimento_do_contrato
from app.validacao import LIMITE_MOTIVO, validar_motivo
from tests.ajuda_confirmacao import com_confirmacao

MOTIVO = "valor digitado errado"


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _RequestFake:
    class state:
        usuario = "admin"


def _msg(resposta):
    return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])


def _tipo(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query).get("tipo", [""])[0]


def _destino(resposta):
    return urlparse(resposta.headers["location"]).path


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        self.forn = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Ferragens Campinas')").lastrowid

    # ------------------------------------------------------------------ dados
    def _avulso(self, tipo="entrada", valor=75.0, data="2026-09-10", categoria="Outros", descricao="Venda de sucata"):
        lanc = self.conn.execute(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES (?, ?, ?, ?, ?)",
            (tipo, valor, data, categoria, descricao)).lastrowid
        self.conn.commit()      # (as rotas desfazem o que ficou sem commit quando dão erro)
        return lanc

    def _conta_receber(self, valor=200.0, pagamentos=()):
        """Conta a receber avulsa com os pagamentos (valor, data) já lançados, como o registro de pagamento faz."""
        conta = self.conn.execute(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, vencimento, status) VALUES (?, 'Aluguel', ?, '2026-10-01', 'aberto')",
            (self.cli, valor)).lastrowid
        ids = []
        for v, d in pagamentos:
            ids.append(self.conn.execute(
                """INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, relacionado_tipo,
                                               relacionado_id, conta_receber_id)
                   VALUES ('entrada', ?, ?, 'Locação', 'Aluguel', 'PIX', 'Maria', 'cliente', ?, ?)""", (v, d, self.cli, conta)).lastrowid)
        pago = sum(v for v, _ in pagamentos)
        self.conn.execute(
            "UPDATE contas_receber SET valor_pago=?, status=?, pagamento=? WHERE id=?",
            (pago, "pago" if pago >= valor else ("parcial" if pago else "aberto"), max((d[:10] for _, d in pagamentos), default=None), conta))
        self.conn.commit()
        return conta, ids

    def _conta_pagar(self, valor=300.0, pagamentos=()):
        conta = self.conn.execute(
            "INSERT INTO contas_pagar (fornecedor_id, descricao, valor, vencimento, status) VALUES (?, 'Cimento', ?, '2026-10-01', 'aberto')",
            (self.forn, valor)).lastrowid
        ids = []
        for v, d in pagamentos:
            ids.append(self.conn.execute(
                """INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, relacionado_tipo, relacionado_id, conta_pagar_id)
                   VALUES ('saida', ?, ?, 'Despesa', 'Cimento', 'fornecedor', ?, ?)""", (v, d, self.forn, conta)).lastrowid)
        pago = sum(v for v, _ in pagamentos)
        self.conn.execute(
            "UPDATE contas_pagar SET valor_pago=?, status=?, pagamento=? WHERE id=?",
            (pago, "pago" if pago >= valor else ("parcial" if pago else "aberto"), max((d[:10] for _, d in pagamentos), default=None), conta))
        self.conn.commit()
        return conta, ids

    def _contrato(self, valor=300.0):
        loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', ?, ?)""",
            (self.cli, valor, valor)).lastrowid
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, ?)", (loc, valor))
        recalcular_valor_total_contrato(self.conn, loc)      # cria a conta automática
        self.conn.commit()
        return loc

    def _conta_do_contrato(self, loc):
        return self.conn.execute("SELECT * FROM contas_receber WHERE locacao_id=? AND automatica=1", (loc,)).fetchone()

    def _pagar_contrato(self, loc, valor, data):
        conta = self._conta_do_contrato(loc)
        self.assertIsNone(registrar_recebimento_do_contrato(self.conn, conta["id"], valor, "PIX", "Maria", data))
        self.conn.commit()
        return self.conn.execute("SELECT MAX(id) FROM movimentacoes WHERE conta_receber_id=?", (conta["id"],)).fetchone()[0]

    def _linha(self, tabela, id_):
        return dict(self.conn.execute(f"SELECT * FROM {tabela} WHERE id=?", (id_,)).fetchone())

    def _editar(self, lanc, **campos):
        dados = {"tipo": "entrada", "valor": 75.0, "data": "2026-09-10", "categoria": "Outros", "descricao": "Venda de sucata",
                 "forma_pagamento": "", "responsavel": "", "motivo": MOTIVO}
        dados.update(campos)
        return editar_lancamento(self.conn, lanc, dados["tipo"], dados["valor"], dados["data"], dados["categoria"], dados["descricao"],
                                 dados["forma_pagamento"], dados["responsavel"], dados["motivo"])


class TestMotivo(unittest.TestCase):
    def test_motivo_obrigatorio_em_uma_linha_e_ate_200_letras(self):
        self.assertEqual(validar_motivo("  valor   digitado\n errado "), (None, "valor digitado errado"))
        for vazio in ("", "   ", "\n\t", None):
            erro, texto = validar_motivo(vazio)
            self.assertIn("motivo", erro)
            self.assertIsNone(texto)
        self.assertEqual(validar_motivo("x" * LIMITE_MOTIVO)[0], None)
        erro, _ = validar_motivo("x" * (LIMITE_MOTIVO + 1))
        self.assertIn("o máximo é 200", erro)


class TestLancamentoAvulso(Base):
    def test_corrige_tudo(self):
        lanc = self._avulso()
        erro, info = self._editar(lanc, tipo="saida", valor=80.5, data="2026-09-12", categoria="Despesa", descricao="Sucata comprada")
        self.assertIsNone(erro)
        self.assertEqual({c for c, _, _ in info["mudancas"]}, {"tipo", "valor", "data", "categoria", "descricao"})
        linha = self._linha("movimentacoes", lanc)
        self.assertEqual((linha["tipo"], linha["valor"], linha["data"], linha["categoria"], linha["descricao"]),
                         ("saida", 80.5, "2026-09-12", "Despesa", "Sucata comprada"))

    def test_o_caixa_acompanha_a_correcao(self):
        lanc = self._avulso(tipo="entrada", valor=75.0)
        antes = self.conn.execute("SELECT COALESCE(SUM(valor),0) FROM v_fluxo_caixa WHERE tipo='entrada'").fetchone()[0]
        self._editar(lanc, valor=100.0)
        depois = self.conn.execute("SELECT COALESCE(SUM(valor),0) FROM v_fluxo_caixa WHERE tipo='entrada'").fetchone()[0]
        self.assertEqual((antes, depois), (75.0, 100.0))

    def test_so_um_campo(self):
        lanc = self._avulso()
        erro, info = self._editar(lanc, categoria="Material")
        self.assertIsNone(erro)
        self.assertEqual(info["mudancas"], [("categoria", "Outros", "Material")])
        self.assertEqual(self._linha("movimentacoes", lanc)["valor"], 75.0)

    def test_sem_nenhuma_mudanca_nao_grava(self):
        lanc = self._avulso()
        erro, info = self._editar(lanc)
        self.assertIsNone(erro)
        self.assertEqual(info["mudancas"], [])

    def test_categoria_e_descricao_em_branco_viram_vazio(self):
        lanc = self._avulso()
        self._editar(lanc, categoria="  ", descricao="")
        linha = self._linha("movimentacoes", lanc)
        self.assertEqual((linha["categoria"], linha["descricao"]), (None, None))

    def test_lancamento_antigo_tambem_pode_ser_corrigido(self):
        lanc = self._avulso(data="2019-03-05")
        erro, _ = self._editar(lanc, valor=10.0, data="2019-03-05")
        self.assertIsNone(erro)
        self.assertEqual(self._linha("movimentacoes", lanc)["valor"], 10.0)

    def test_recusa_sem_motivo_ou_com_motivo_grande_demais(self):
        lanc = self._avulso()
        for motivo in ("", "   "):
            erro, _ = self._editar(lanc, valor=99.0, motivo=motivo)
            self.assertIn("motivo", erro)
        erro, _ = self._editar(lanc, valor=99.0, motivo="x" * 201)
        self.assertIn("o máximo é 200", erro)
        self.assertEqual(self._linha("movimentacoes", lanc)["valor"], 75.0)

    def test_valor_e_data_seguem_as_regras_do_passo_2_2(self):
        lanc = self._avulso()
        casos = [({"valor": 0}, "maior que zero"), ({"valor": -5}, "maior que zero"), ({"valor": float("nan")}, "maior que zero"),
                 ({"valor": 1e15}, "passa do limite de R$ 100.000.000,00"), ({"data": "31/12/2026"}, "não é uma data válida"),
                 ({"data": "2026-02-30"}, "não é uma data válida"), ({"data": ""}, "Informe a data"), ({"data": "1999-12-31"}, "o ano precisa estar entre 2000 e 2100"),
                 ({"tipo": "lixo"}, "entrada ou uma saída")]
        for campos, texto in casos:
            with self.subTest(campos=campos):
                erro, info = self._editar(lanc, **campos)
                self.assertIn(texto, erro)
                self.assertIsNone(info)
        linha = self._linha("movimentacoes", lanc)
        self.assertEqual((linha["valor"], linha["data"], linha["tipo"]), (75.0, "2026-09-10", "entrada"))

    def test_lancamento_que_nao_existe(self):
        self.assertEqual(self._editar(99999)[0], "Lançamento não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(excluir_lancamento(self.conn, 99999, MOTIVO)[0], "Lançamento não encontrado. Volte à lista e abra de novo.")

    def test_excluir_apaga_de_vez(self):
        lanc = self._avulso()
        erro, info = excluir_lancamento(self.conn, lanc, MOTIVO)
        self.assertIsNone(erro)
        self.assertEqual((info["vinculo"], info["lancamento"]["valor"], info["motivo"]), ("avulso", 75.0, MOTIVO))
        self.assertIsNone(buscar_lancamento(self.conn, lanc))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM v_fluxo_caixa").fetchone()[0], 0)

    def test_excluir_exige_motivo(self):
        lanc = self._avulso()
        erro, _ = excluir_lancamento(self.conn, lanc, "  ")
        self.assertIn("motivo", erro)
        self.assertIsNotNone(buscar_lancamento(self.conn, lanc))


class TestPagamentoDeContaAReceber(Base):
    def _duas_parcelas(self):
        conta, (p1, p2) = self._conta_receber(200.0, [(100.0, "2026-09-20 10:00"), (100.0, "2026-09-25 15:30")])
        return conta, p1, p2

    def test_o_tipo_nao_muda_so_valor_data_forma_e_quem_pagou(self):
        conta, p1, p2 = self._duas_parcelas()
        erro, info = self._editar(p2, tipo="saida", valor=60.0, data="2026-09-26T09:15", forma_pagamento="Dinheiro", responsavel="João",
                                  categoria="Outra", descricao="Outra")
        self.assertIsNone(erro)
        linha = self._linha("movimentacoes", p2)
        self.assertEqual((linha["tipo"], linha["valor"], linha["data"], linha["forma_pagamento"], linha["responsavel"]),
                         ("entrada", 60.0, "2026-09-26 09:15", "Dinheiro", "João"))
        self.assertEqual((linha["categoria"], linha["descricao"]), ("Locação", "Aluguel"))     # texto da conta: não muda
        self.assertEqual({c for c, _, _ in info["mudancas"]}, {"valor", "data", "forma_pagamento", "responsavel"})

    def test_baixar_o_valor_recalcula_a_conta(self):
        conta, p1, p2 = self._duas_parcelas()                      # 200 de 200: paga
        self._editar(p2, valor=60.0, data="2026-09-25T15:30", forma_pagamento="PIX", responsavel="Maria")
        c = self._linha("contas_receber", conta)
        self.assertEqual((c["valor_pago"], c["status"], c["pagamento"]), (160.0, "parcial", "2026-09-25"))

    def test_a_data_do_pagamento_da_conta_acompanha_o_ultimo_pagamento(self):
        conta, p1, p2 = self._duas_parcelas()
        self._editar(p1, valor=100.0, data="2026-10-05T08:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertEqual(self._linha("contas_receber", conta)["pagamento"], "2026-10-05")

    def test_mudar_so_a_forma_nao_mexe_na_conta(self):
        conta, p1, p2 = self._duas_parcelas()
        erro, info = self._editar(p1, valor=100.0, data="2026-09-20T10:00", forma_pagamento="TED", responsavel="Maria")
        self.assertIsNone(erro)
        self.assertEqual([c for c, _, _ in info["mudancas"]], ["forma_pagamento"])
        c = self._linha("contas_receber", conta)
        self.assertEqual((c["valor_pago"], c["status"]), (200.0, "pago"))

    def test_os_segundos_de_um_pagamento_sem_data_nao_contam_como_mudanca(self):
        conta, (p,) = self._conta_receber(200.0, [(50.0, "2026-09-20 10:00:37")])
        erro, info = self._editar(p, valor=50.0, data="2026-09-20T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIsNone(erro)
        self.assertEqual(info["mudancas"], [])

    def test_valor_que_passa_do_que_a_conta_comporta_e_recusado(self):
        conta, p1, p2 = self._duas_parcelas()
        erro, _ = self._editar(p2, valor=150.0, data="2026-09-25T15:30", forma_pagamento="PIX", responsavel="Maria")
        self.assertIn("passa do que a conta comporta", erro)
        self.assertIn("R$ 100,00", erro)                # até onde pode ir
        self.assertEqual(self._linha("movimentacoes", p2)["valor"], 100.0)
        self.assertEqual(self._linha("contas_receber", conta)["valor_pago"], 200.0)

    def test_data_e_hora_do_pagamento_seguem_as_regras(self):
        conta, p1, p2 = self._duas_parcelas()
        for data, texto in (("lixo", "não é uma data válida"), ("2026-02-30T10:00", "não é uma data válida"), ("2026-09-20T25:00", "hora que não existe"),
                            ("", "Informe a data e a hora")):
            with self.subTest(data=data):
                erro, _ = self._editar(p1, valor=100.0, data=data, forma_pagamento="PIX", responsavel="Maria")
                self.assertIn(texto, erro)

    def test_excluir_desfaz_o_pagamento_e_a_conta_volta_a_ficar_parcial_e_depois_aberta(self):
        conta, p1, p2 = self._duas_parcelas()
        erro, info = excluir_lancamento(self.conn, p2, MOTIVO)
        self.assertIsNone(erro)
        self.assertEqual(info["vinculo"], "conta_receber")
        c = self._linha("contas_receber", conta)
        self.assertEqual((c["valor_pago"], c["status"], c["pagamento"]), (100.0, "parcial", "2026-09-20"))
        excluir_lancamento(self.conn, p1, MOTIVO)
        c = self._linha("contas_receber", conta)
        self.assertEqual((c["valor_pago"], c["status"], c["pagamento"]), (0.0, "aberto", None))

    def test_conta_cancelada_continua_cancelada(self):
        conta, (p,) = self._conta_receber(200.0, [(50.0, "2026-09-20 10:00")])
        self.conn.execute("UPDATE contas_receber SET status='cancelado' WHERE id=?", (conta,))
        excluir_lancamento(self.conn, p, MOTIVO)
        self.assertEqual(self._linha("contas_receber", conta)["status"], "cancelado")


class TestPagamentoDeContaAPagar(Base):
    def test_corrigir_e_excluir_recalculam_a_conta_a_pagar(self):
        conta, (p1, p2) = self._conta_pagar(300.0, [(100.0, "2026-09-20 10:00"), (200.0, "2026-09-25 10:00")])
        self.assertEqual(self._linha("contas_pagar", conta)["status"], "pago")
        erro, _ = self._editar(p2, tipo="entrada", valor=120.0, data="2026-09-25T10:00", forma_pagamento="Boleto", responsavel="Renato")
        self.assertIsNone(erro)
        self.assertEqual(self._linha("movimentacoes", p2)["tipo"], "saida")          # segue a conta
        c = self._linha("contas_pagar", conta)
        self.assertEqual((c["valor_pago"], c["status"]), (220.0, "parcial"))
        excluir_lancamento(self.conn, p1, MOTIVO)
        c = self._linha("contas_pagar", conta)
        self.assertEqual((c["valor_pago"], c["status"], c["pagamento"]), (120.0, "parcial", "2026-09-25"))

    def test_valor_que_passa_do_que_a_conta_vale_e_recusado(self):
        conta, (p1, p2) = self._conta_pagar(300.0, [(100.0, "2026-09-20 10:00"), (100.0, "2026-09-25 10:00")])
        erro, _ = self._editar(p2, valor=250.0, data="2026-09-25T10:00", forma_pagamento="", responsavel="")
        self.assertIn("passa do que a conta comporta", erro)
        self.assertEqual(self._linha("movimentacoes", p2)["valor"], 100.0)


class TestPagamentoDeContaDeContrato(Base):
    def test_corrigir_e_excluir_recalculam_a_conta_e_o_contrato(self):
        loc = self._contrato(300.0)
        p1 = self._pagar_contrato(loc, 100.0, "2026-09-10 10:00")
        p2 = self._pagar_contrato(loc, 200.0, "2026-09-15 10:00")
        self.assertEqual(self._linha("locacoes", loc)["status_financeiro"], "pago")

        erro, _ = self._editar(p2, valor=120.0, data="2026-09-15T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIsNone(erro)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_pago"], 220.0)
        self.assertEqual(self._linha("locacoes", loc)["status_financeiro"], "parcial")
        conta = self._conta_do_contrato(loc)
        self.assertEqual((conta["valor_pago"], conta["status"]), (220.0, "parcial"))

        erro, _ = excluir_lancamento(self.conn, p1, MOTIVO)
        self.assertIsNone(erro)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_pago"], 120.0)
        self.assertEqual(calcular_financeiro_locacao(self.conn, loc)["valor_em_aberto"], 180.0)
        excluir_lancamento(self.conn, p2, MOTIVO)
        self.assertEqual(self._linha("locacoes", loc)["status_financeiro"], "pendente")
        conta = self._conta_do_contrato(loc)
        self.assertEqual((conta["valor_pago"], conta["status"], conta["pagamento"]), (0.0, "aberto", None))

    def test_valor_que_passa_do_que_o_contrato_comporta_e_recusado(self):
        loc = self._contrato(300.0)
        self._pagar_contrato(loc, 100.0, "2026-09-10 10:00")
        p2 = self._pagar_contrato(loc, 100.0, "2026-09-15 10:00")
        erro, _ = self._editar(p2, valor=250.0, data="2026-09-15T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIn("passa do que o contrato comporta", erro)
        self.assertIn("R$ 200,00", erro)
        self.assertEqual(self._linha("movimentacoes", p2)["valor"], 100.0)

    def test_pagamento_em_relatorio_do_contrato_conta_na_hora_de_conferir(self):
        loc = self._contrato(300.0)
        p = self._pagar_contrato(loc, 100.0, "2026-09-10 10:00")
        self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'devolucao_parcial', 'R-1', '2026-09-12 10:00', 150)", (loc,))
        erro, _ = self._editar(p, valor=200.0, data="2026-09-10T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIn("passa do que o contrato comporta", erro)        # 150 do relatório + 200 = 350 > 300
        self.assertIsNone(self._editar(p, valor=150.0, data="2026-09-10T10:00", forma_pagamento="PIX", responsavel="Maria")[0])

    def test_contrato_com_ajuste_manual_nao_aceita_mudar_o_valor_mas_aceita_mudar_a_forma(self):
        loc = self._contrato(300.0)
        p = self._pagar_contrato(loc, 100.0, "2026-09-10 10:00")
        self.conn.execute("UPDATE locacoes SET status_financeiro='nao_recebido' WHERE id=?", (loc,))
        erro, _ = self._editar(p, valor=90.0, data="2026-09-10T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIn("Automático", erro)
        self.assertIsNone(self._editar(p, valor=100.0, data="2026-09-10T10:00", forma_pagamento="Dinheiro", responsavel="Maria")[0])


# ===================================================================================== as rotas (com o log)
class TestRotasELog(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(financeiro, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _salvar(self, lanc, **extra):
        dados = {"tipo": "entrada", "valor": 75.0, "data": "2026-09-10", "categoria": "Outros", "descricao": "Venda de sucata",
                 "forma_pagamento": "", "responsavel": "", "motivo": MOTIVO}
        dados.update(extra)
        return financeiro.movimentacao_editar_salvar(_RequestFake(), lanc, **dados)

    def test_corrigir_registra_quem_o_que_mudou_e_o_motivo(self):
        lanc = self._avulso()
        with self.assertLogs("locacao", level="WARNING") as log:
            resp = self._salvar(lanc, valor=80.0, data="2026-09-11", motivo="digitei o valor errado")
        self.assertEqual((_destino(resp), _tipo(resp)), ("/financeiro", "success"))
        self.assertEqual(_msg(resp), "Lançamento corrigido.")
        (linha,) = [l for l in log.output if "[ATIVIDADE]" in l]
        for trecho in (f"Lançamento {lanc} do caixa", "corrigido por admin", "valor R$ 75,00 → R$ 80,00", "data 10/09/2026 → 11/09/2026",
                       "Motivo: digitei o valor errado"):
            self.assertIn(trecho, linha)
        self.assertEqual(self._linha("movimentacoes", lanc)["valor"], 80.0)

    def test_corrigir_pagamento_de_conta_avisa_que_a_conta_foi_recalculada(self):
        conta, (p,) = self._conta_receber(200.0, [(100.0, "2026-09-20 10:00")])
        with self.assertLogs("locacao", level="WARNING") as log:
            resp = self._salvar(p, valor=80.0, data="2026-09-20T10:00", forma_pagamento="PIX", responsavel="Maria")
        self.assertIn("A conta foi recalculada", _msg(resp))
        self.assertIn(f"pagamento da conta a receber {conta}", [l for l in log.output if "[ATIVIDADE]" in l][0])
        self.assertEqual(self._linha("contas_receber", conta)["valor_pago"], 80.0)

    def test_sem_mudanca_avisa_e_nao_registra(self):
        lanc = self._avulso()
        with self.assertNoLogs("locacao", level="WARNING"):
            resp = self._salvar(lanc)
        self.assertEqual((_destino(resp), _tipo(resp), _msg(resp)), ("/financeiro", "warning", "Nada foi alterado neste lançamento."))

    def test_erro_volta_para_a_tela_de_editar_sem_gravar_nem_registrar(self):
        lanc = self._avulso()
        with self.assertNoLogs("locacao", level="WARNING"):
            resp = self._salvar(lanc, valor=99.0, motivo="")
        self.assertEqual((_destino(resp), _tipo(resp)), (f"/financeiro/movimentacao/{lanc}/editar", "danger"))
        self.assertIn("motivo", _msg(resp))
        self.assertEqual(self._linha("movimentacoes", lanc)["valor"], 75.0)

    def test_lancamento_que_nao_existe_volta_para_o_caixa(self):
        resp = self._salvar(99999)
        self.assertEqual((_destino(resp), _tipo(resp), _msg(resp)), ("/financeiro", "danger", "Lançamento não encontrado. Volte à lista e abra de novo."))
        resp = financeiro.movimentacao_excluir(_RequestFake(), 99999, motivo=MOTIVO)
        self.assertEqual((_destino(resp), _msg(resp)), ("/financeiro", "Lançamento não encontrado. Volte à lista e abra de novo."))

    def test_excluir_registra_quem_o_que_e_o_motivo(self):
        lanc = self._avulso()
        with self.assertLogs("locacao", level="WARNING") as log:
            resp = financeiro.movimentacao_excluir(_RequestFake(), lanc, motivo="lançado em duplicidade")
        self.assertEqual((_destino(resp), _tipo(resp), _msg(resp)), ("/financeiro", "success", "Lançamento excluído do caixa."))
        (linha,) = [l for l in log.output if "[ATIVIDADE]" in l]
        for trecho in (f"Lançamento {lanc} do caixa", "entrada de R$ 75,00 de 10/09/2026 (Venda de sucata)", "excluído por admin", "Motivo: lançado em duplicidade"):
            self.assertIn(trecho, linha)
        self.assertIsNone(buscar_lancamento(self.conn, lanc))

    def test_excluir_pagamento_de_conta_avisa_que_o_pagamento_foi_desfeito(self):
        conta, (p,) = self._conta_pagar(300.0, [(300.0, "2026-09-20 10:00")])
        resp = financeiro.movimentacao_excluir(_RequestFake(), p, motivo=MOTIVO)
        self.assertIn("pagamento da conta foi desfeito", _msg(resp))
        self.assertEqual(self._linha("contas_pagar", conta)["status"], "aberto")

    def test_excluir_sem_motivo_volta_para_a_tela_e_nao_apaga(self):
        lanc = self._avulso()
        with self.assertNoLogs("locacao", level="WARNING"):
            resp = financeiro.movimentacao_excluir(_RequestFake(), lanc, motivo="")
        self.assertEqual((_destino(resp), _tipo(resp)), (f"/financeiro/movimentacao/{lanc}/editar", "danger"))
        self.assertIsNotNone(buscar_lancamento(self.conn, lanc))


# ===================================================================================== o sistema de verdade
class _Resposta:
    def __init__(self, status, local, corpo=b""):
        self.status = status
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[0]
        self.tipo = consulta.get("tipo", [""])[0]
        self.corpo = corpo.decode("utf-8", "replace")


class TestNoSistema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-caixa"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
                     (hashlib.sha256(cls.token.encode()).hexdigest(), agora, agora + 3600))
        conn.commit()
        conn.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.porta = s.getsockname()[1]
        cls.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cls.porta, log_level="critical"))
        cls.thread = threading.Thread(target=cls.servidor.run, daemon=True)
        cls.thread.start()
        limite = time.time() + 15
        while not cls.servidor.started and time.time() < limite:
            time.sleep(0.05)
        assert cls.servidor.started, "o servidor de teste não subiu"

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.thread.join(timeout=15)
        database_mod.DB_PATH, database_mod.DATA_DIR = cls._db_antigo, cls._dir_antigo
        cls._tmp.cleanup()

    def setUp(self):
        n = self._um("SELECT COUNT(*) FROM movimentacoes") + 1
        self.avulso = self._sql(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('entrada', 75, '2026-09-10', 'Outros', ?) RETURNING id",
            f"Venda de sucata {n}")[0][0]
        cli = self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {n}")[0][0]
        self.conta = self._sql(
            "INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status, pagamento) "
            "VALUES (?, ?, 200, 100, '2026-10-01', 'parcial', '2026-09-20') RETURNING id", cli, f"Aluguel {n}")[0][0]
        self.pagamento = self._sql(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao, forma_pagamento, responsavel, conta_receber_id) "
            "VALUES ('entrada', 100, '2026-09-20 10:00', 'Locação', ?, 'PIX', 'Maria', ?) RETURNING id", f"Aluguel {n}", self.conta)[0][0]
        loc = self._sql(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio,
                                     data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', 0, 0) RETURNING id""",
            cli, f"CX{n}")[0][0]
        self.locacao = loc
        self.relatorio = self._sql(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) "
            "VALUES (?, 'devolucao_parcial', ?, '2026-09-12 10:00', 50) RETURNING id", loc, f"RX{n}")[0][0]

    def _pedido(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            corpo = urlencode(com_confirmacao(caminho, dados) or {}) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            return _Resposta(r.status, r.getheader("Location") or "", r.read())
        finally:
            conn.close()

    def _sql(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            linhas = conn.execute(consulta, args).fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _um(self, consulta, *args):
        return self._sql(consulta, *args)[0][0]

    def test_o_caixa_mostra_o_botao_certo_em_cada_tipo_de_linha(self):
        pagina = self._pedido("GET", "/financeiro?tab=movimentacoes")
        self.assertEqual(pagina.status, 200)
        self.assertIn(f'href="/financeiro/movimentacao/{self.avulso}/editar"', pagina.corpo)
        self.assertIn(f'href="/financeiro/movimentacao/{self.pagamento}/editar"', pagina.corpo)
        self.assertIn(f'href="/locacoes/{self.locacao}/relatorio/{self.relatorio}"', pagina.corpo)
        self.assertIn("Abrir relatório", pagina.corpo)
        self.assertIn("pagamento de conta", pagina.corpo)
        self.assertNotIn(f"/financeiro/movimentacao/-{self.relatorio}/editar", pagina.corpo)   # o do relatório não tem Editar

    def test_tela_de_editar_um_lancamento_avulso(self):
        pagina = self._pedido("GET", f"/financeiro/movimentacao/{self.avulso}/editar")
        self.assertEqual(pagina.status, 200)
        for trecho in ('name="tipo"', 'name="valor"', 'type="date"', 'name="categoria"', 'name="descricao"', 'name="motivo"',
                       "Salvar correção", "Excluir lançamento", 'formaction="/financeiro/movimentacao/', "data-confirma="):
            self.assertIn(trecho, pagina.corpo)
        self.assertIn("Salvar esta correção?", pagina.corpo)                                 # aviso de confirmação
        self.assertIn("permanentemente", pagina.corpo)

    def test_tela_de_editar_um_pagamento_de_conta_explica_a_conta_e_nao_tem_tipo(self):
        pagina = self._pedido("GET", f"/financeiro/movimentacao/{self.pagamento}/editar")
        self.assertEqual(pagina.status, 200)
        self.assertIn("pagamento de uma conta a receber", pagina.corpo)
        self.assertIn("datetime-local", pagina.corpo)
        self.assertIn('value="2026-09-20T10:00"', pagina.corpo)
        for trecho in ('name="forma_pagamento"', 'name="responsavel"', 'name="motivo"'):
            self.assertIn(trecho, pagina.corpo)
        for ausente in ('name="tipo"', 'name="categoria"', 'name="descricao"'):
            self.assertNotIn(ausente, pagina.corpo)
        self.assertIn("DESFEITO", pagina.corpo)
        self.assertIn("se o valor mudar, a conta é recalculada. A correção", pagina.corpo)
        self._sql("UPDATE contas_receber SET locacao_id=? WHERE id=?", self.locacao, self.conta)
        self.assertIn("se o valor mudar, a conta e o contrato são recalculados. A correção", self._pedido("GET", f"/financeiro/movimentacao/{self.pagamento}/editar").corpo)

    def test_o_pagamento_do_relatorio_leva_ao_relatorio(self):
        resp = self._pedido("GET", f"/financeiro/movimentacao/-{self.relatorio}/editar")
        self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, f"/locacoes/{self.locacao}/relatorio/{self.relatorio}", "warning"))
        self.assertIn("corrija o valor pago aqui, no relatório", resp.msg)
        resp = self._pedido("GET", "/financeiro/movimentacao/-99999999/editar")
        self.assertEqual((resp.caminho, resp.tipo), ("/financeiro", "danger"))

    def test_lancamento_inexistente(self):
        resp = self._pedido("GET", "/financeiro/movimentacao/99999999/editar")
        self.assertEqual((resp.status, resp.caminho, resp.tipo, resp.msg), (303, "/financeiro", "danger", "Lançamento não encontrado. Volte à lista e abra de novo."))
        resp = self._pedido("POST", "/financeiro/movimentacao/99999999/excluir", {"motivo": MOTIVO})
        self.assertEqual((resp.caminho, resp.msg), ("/financeiro", "Lançamento não encontrado. Volte à lista e abra de novo."))

    def test_corrigir_pelo_sistema_grava_e_exige_motivo(self):
        dados = {"tipo": "saida", "valor": "80.00", "data": "2026-09-11", "categoria": "Despesa", "descricao": "Comprada", "motivo": ""}
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.avulso}/editar", dados)
        self.assertEqual((resp.caminho, resp.tipo), (f"/financeiro/movimentacao/{self.avulso}/editar", "danger"))
        self.assertIn("motivo", resp.msg)
        self.assertEqual(self._um("SELECT valor FROM movimentacoes WHERE id=?", self.avulso), 75.0)
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.avulso}/editar", {**dados, "motivo": "lançado como entrada sem querer"})
        self.assertEqual((resp.caminho, resp.tipo), ("/financeiro", "success"))
        self.assertEqual(self._sql("SELECT tipo, valor, data, categoria FROM movimentacoes WHERE id=?", self.avulso)[0],
                         ("saida", 80.0, "2026-09-11", "Despesa"))

    def test_corrigir_um_pagamento_pelo_sistema_recalcula_a_conta(self):
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.pagamento}/editar",
                            {"valor": "200.00", "data": "2026-09-22T16:45", "forma_pagamento": "Dinheiro", "responsavel": "João", "motivo": "o cliente pagou tudo"})
        self.assertEqual((resp.caminho, resp.tipo), ("/financeiro", "success"), resp.msg)
        self.assertEqual(self._sql("SELECT valor_pago, status, pagamento FROM contas_receber WHERE id=?", self.conta)[0], (200.0, "pago", "2026-09-22"))
        self.assertEqual(self._sql("SELECT valor, data, forma_pagamento, responsavel FROM movimentacoes WHERE id=?", self.pagamento)[0],
                         (200.0, "2026-09-22 16:45", "Dinheiro", "João"))

    def test_valor_ruim_nao_grava(self):
        for valor, texto in (("1000000000000000", "passa do limite"), ("0", "maior que zero"), ("300", "passa do que a conta comporta")):
            with self.subTest(valor=valor):
                alvo = self.pagamento if texto == "passa do que a conta comporta" else self.avulso
                dados = {"valor": valor, "data": "2026-09-22T16:45" if alvo == self.pagamento else "2026-09-10", "motivo": MOTIVO}
                resp = self._pedido("POST", f"/financeiro/movimentacao/{alvo}/editar", dados)
                self.assertEqual(resp.tipo, "danger")
                self.assertIn(texto, resp.msg)
        self.assertEqual(self._um("SELECT valor FROM movimentacoes WHERE id=?", self.avulso), 75.0)
        self.assertEqual(self._um("SELECT valor FROM movimentacoes WHERE id=?", self.pagamento), 100.0)

    def test_excluir_pelo_sistema(self):
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.avulso}/excluir", {"motivo": ""})
        self.assertEqual((resp.caminho, resp.tipo), (f"/financeiro/movimentacao/{self.avulso}/editar", "danger"))
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE id=?", self.avulso), 1)
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.avulso}/excluir", {"motivo": "lançado em duplicidade"})
        self.assertEqual((resp.caminho, resp.tipo, resp.msg), ("/financeiro", "success", "Lançamento excluído do caixa."))
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE id=?", self.avulso), 0)

    def test_excluir_um_pagamento_pelo_sistema_desfaz_o_pagamento_da_conta(self):
        resp = self._pedido("POST", f"/financeiro/movimentacao/{self.pagamento}/excluir", {"motivo": "pagamento registrado na conta errada"})
        self.assertEqual((resp.caminho, resp.tipo), ("/financeiro", "success"))
        self.assertIn("pagamento da conta foi desfeito", resp.msg)
        self.assertEqual(self._sql("SELECT valor_pago, status, pagamento FROM contas_receber WHERE id=?", self.conta)[0], (0.0, "aberto", None))

    def test_lancamento_antigo_tambem_se_corrige(self):
        antigo = self._sql(
            "INSERT INTO movimentacoes (tipo, valor, data, categoria, descricao) VALUES ('saida', 10, '2019-03-05', 'Despesa', 'Muito antigo') RETURNING id")[0][0]
        resp = self._pedido("POST", f"/financeiro/movimentacao/{antigo}/editar",
                            {"tipo": "saida", "valor": "12.00", "data": "2019-03-05", "categoria": "Despesa", "descricao": "Muito antigo", "motivo": MOTIVO})
        self.assertEqual(resp.tipo, "success")
        self.assertEqual(self._um("SELECT valor FROM movimentacoes WHERE id=?", antigo), 12.0)


if __name__ == "__main__":
    unittest.main()
