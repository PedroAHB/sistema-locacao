"""Testes do status financeiro do contrato (app/utils/: sincronizar_conta_receber_contrato).

Regra: Pago, Parcial e Pendente saem SEMPRE dos pagamentos registrados nos relatórios do contrato;
só Cortesia, Não aplicável e Não recebido são ajuste manual. Assim a lista, o card do contrato e a
conta a receber espelhada nunca discordam. Roda sobre um banco SQLite em memória criado a partir de
app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import recalcular_valor_total_contrato

_seq = count(1)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestStatusFinanceiroCalculado(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-09-20 10:00', 1000, 1000)""",
            (cli,)).lastrowid
        item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Item', 1, 1000)", (self.loc,)
        ).lastrowid
        self.item = item

    def _pagar(self, valor):
        rel = self.conn.execute(
            "INSERT INTO relatorios_devolucao (locacao_id, tipo, numero, data_hora_devolucao, valor_pago) VALUES (?, 'remessa', ?, '2026-09-02 10:00', ?)",
            (self.loc, f"R{next(_seq)}", valor)).lastrowid
        return rel

    def _sincronizar(self):
        recalcular_valor_total_contrato(self.conn, self.loc)
        contrato = self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0]
        conta = self.conn.execute("SELECT status, valor_pago FROM contas_receber WHERE locacao_id=?", (self.loc,)).fetchone()
        return contrato, conta["status"], conta["valor_pago"]

    def test_sem_pagamento_e_pendente(self):
        self.assertEqual(self._sincronizar(), ("pendente", "aberto", 0))

    def test_pagamento_parcial(self):
        self._pagar(400.0)
        self.assertEqual(self._sincronizar(), ("parcial", "parcial", 400.0))

    def test_pagamento_total_e_pago(self):
        self._pagar(1000.0)
        self.assertEqual(self._sincronizar(), ("pago", "pago", 1000.0))

    def test_varios_pagamentos_somam(self):
        self._pagar(600.0)
        self._pagar(400.0)
        self.assertEqual(self._sincronizar(), ("pago", "pago", 1000.0))

    def test_pagamento_a_mais_tambem_e_pago(self):
        self._pagar(1200.0)
        self.assertEqual(self._sincronizar()[0:2], ("pago", "pago"))

    def test_marcar_pago_a_mao_nao_vale_sem_pagamento_nos_relatorios(self):
        # o problema original: "Pago" digitado fechava a conta com R$ 0,00 nos relatórios
        self.conn.execute("UPDATE locacoes SET status_financeiro='pago' WHERE id=?", (self.loc,))
        self.assertEqual(self._sincronizar(), ("pendente", "aberto", 0))

    def test_pago_manual_com_pagamento_parcial_vira_parcial(self):
        self.conn.execute("UPDATE locacoes SET status_financeiro='pago' WHERE id=?", (self.loc,))
        self._pagar(250.0)
        self.assertEqual(self._sincronizar(), ("parcial", "parcial", 250.0))

    def test_status_acompanha_o_valor_do_contrato(self):
        # pagou tudo, depois o contrato ganhou uma renovação: volta a ser parcial sozinho
        self._pagar(1000.0)
        self.assertEqual(self._sincronizar()[0], "pago")
        self.conn.execute(
            "INSERT INTO locacao_renovacoes (locacao_id, periodo, vezes, data_anterior, data_nova, valor) VALUES (?, 'mes', 1, '2026-09-20 10:00', '2026-10-20 10:00', 500)",
            (self.loc,))
        self.assertEqual(self._sincronizar(), ("parcial", "parcial", 1000.0))

    def test_cortesia_e_ajuste_manual_e_cancela_a_conta(self):
        self.conn.execute("UPDATE locacoes SET status_financeiro='cortesia' WHERE id=?", (self.loc,))
        self._pagar(300.0)
        self.assertEqual(self._sincronizar(), ("cortesia", "cancelado", 0))

    def test_nao_aplicavel_e_ajuste_manual_e_cancela_a_conta(self):
        self.conn.execute("UPDATE locacoes SET status_financeiro='nao_aplicavel' WHERE id=?", (self.loc,))
        self.assertEqual(self._sincronizar(), ("nao_aplicavel", "cancelado", 0))

    def test_nao_recebido_e_ajuste_manual_e_mantem_a_conta_aberta(self):
        self.conn.execute("UPDATE locacoes SET status_financeiro='nao_recebido' WHERE id=?", (self.loc,))
        self.assertEqual(self._sincronizar(), ("nao_recebido", "aberto", 0))

    def test_voltar_ao_automatico_recalcula(self):
        self.conn.execute("UPDATE locacoes SET status_financeiro='cortesia' WHERE id=?", (self.loc,))
        self._pagar(1000.0)
        self._sincronizar()
        self.conn.execute("UPDATE locacoes SET status_financeiro='pendente' WHERE id=?", (self.loc,))  # "automático"
        self.assertEqual(self._sincronizar(), ("pago", "pago", 1000.0))

    def test_contrato_de_valor_zero_sem_pagamento_nao_vira_pago(self):
        self.conn.execute("UPDATE locacoes SET valor_original=0, valor_total=0 WHERE id=?", (self.loc,))
        self.conn.execute("UPDATE locacao_itens SET valor_calculado=0 WHERE id=?", (self.item,))
        self.assertEqual(self._sincronizar()[0:2], ("pendente", "aberto"))

    def test_locacao_migrada_nao_e_recalculada(self):
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Outro')").lastrowid
        mig = self.conn.execute(
            "INSERT INTO locacoes (cliente_id, origem, status_operacional, status_financeiro, data_evento) VALUES (?, 'migrado', 'encerrado', 'pago', '2024-01-01')",
            (cli,)).lastrowid
        recalcular_valor_total_contrato(self.conn, mig)
        self.assertEqual(self.conn.execute("SELECT status_financeiro FROM locacoes WHERE id=?", (mig,)).fetchone()[0], "pago")


if __name__ == "__main__":
    unittest.main()
