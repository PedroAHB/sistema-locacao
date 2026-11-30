"""Testes da ligação Manutenção -> Financeiro (app/manutencao/: criar_os/atualizar_os com fornecedor,
adicionar_custo com conta a pagar, remover_custo, excluir_os). Roda sobre um banco SQLite em memória
criado a partir de app/schema.sql — nunca toca o banco real.

Regras: a oficina é um fornecedor do cadastro; um custo de peça ou serviço externo pode gerar uma conta
a pagar (fornecedor, valor, vencimento), e o pagamento passa a viver nessa conta. Custo cuja conta já
recebeu pagamento não pode ser removido.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import manutencao as m
from app.database import SCHEMA_PATH, ensure_schema_upgrades
from app.utils import total_em_aberto

HOJE = "2026-09-20"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.equip = self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Roçadeira', 'locacao')").lastrowid
        self.forn = self.conn.execute("INSERT INTO fornecedores (razao_social, nome_fantasia) VALUES ('Oficina Silva LTDA', 'Oficina Silva')").lastrowid
        self.outro = self.conn.execute("INSERT INTO fornecedores (razao_social) VALUES ('Auto Peças Norte')").lastrowid

    def _os(self, **kw):
        erro, os_id = m.criar_os(self.conn, self.equip, "corretiva", problema="Motor fraco", hoje=HOJE, **kw)
        self.assertIsNone(erro)
        return os_id

    def _contas(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM contas_pagar ORDER BY id").fetchall()]


class TestFornecedorDaOS(Base):
    def test_os_criada_com_fornecedor_do_cadastro(self):
        os_id = self._os(fornecedor_id=self.forn, oficina="texto solto")
        os_row = self.conn.execute("SELECT fornecedor_id, oficina FROM manutencao_os WHERE id=?", (os_id,)).fetchone()
        self.assertEqual((os_row["fornecedor_id"], os_row["oficina"]), (self.forn, None))  # o vínculo substitui o texto

    def test_fornecedor_inexistente_e_recusado(self):
        erro, os_id = m.criar_os(self.conn, self.equip, "corretiva", problema="x", hoje=HOJE, fornecedor_id=9999)
        self.assertEqual((erro, os_id), ("Fornecedor não encontrado. Volte à lista e abra de novo.", None))

    def test_os_sem_fornecedor_continua_valida(self):
        os_id = self._os()
        self.assertIsNone(self.conn.execute("SELECT fornecedor_id FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0])

    def test_editar_troca_e_limpa_o_fornecedor(self):
        os_id = self._os()
        self.assertIsNone(m.atualizar_os(self.conn, os_id, fornecedor_id=str(self.forn)))
        self.assertEqual(self.conn.execute("SELECT fornecedor_id FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], self.forn)
        self.assertIsNone(m.atualizar_os(self.conn, os_id, fornecedor_id=""))
        self.assertIsNone(self.conn.execute("SELECT fornecedor_id FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0])

    def test_editar_com_fornecedor_invalido(self):
        os_id = self._os()
        self.assertEqual(m.atualizar_os(self.conn, os_id, fornecedor_id="9999"), "Fornecedor não encontrado. Volte à lista e abra de novo.")
        self.assertEqual(m.atualizar_os(self.conn, os_id, fornecedor_id="abc"), "Fornecedor inválido. Escolha um da lista.")

    def test_escolher_fornecedor_apaga_o_texto_antigo_da_oficina(self):
        os_id = self._os(oficina="Oficina do Zé")
        m.atualizar_os(self.conn, os_id, fornecedor_id=str(self.forn))
        self.assertIsNone(self.conn.execute("SELECT oficina FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0])

    def test_salvar_a_os_sem_mexer_no_fornecedor_nao_apaga_o_texto_antigo(self):
        os_id = self._os(oficina="Oficina do Zé")
        m.atualizar_os(self.conn, os_id, problema="Motor fraco e barulho")
        self.assertEqual(self.conn.execute("SELECT oficina FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0], "Oficina do Zé")

    def test_historico_traz_o_nome_do_fornecedor(self):
        self._os(fornecedor_id=self.forn)
        os_ev = [e for e in m.historico(self.conn, self.equip) if e["tipo"] == "os"][0]["os"]
        self.assertEqual(os_ev["fornecedor_nome"], "Oficina Silva")


class TestCustoGeraContaAPagar(Base):
    def test_custo_simples_nao_gera_conta(self):
        os_id = self._os(fornecedor_id=self.forn)
        self.assertIsNone(m.adicionar_custo(self.conn, os_id, "mao_de_obra", "150,50", "2 horas de mecânico"))
        self.assertEqual(self._contas(), [])
        self.assertIsNone(self.conn.execute("SELECT conta_pagar_id FROM manutencao_custos").fetchone()[0])

    def test_peca_gera_conta_com_o_fornecedor_da_os(self):
        os_id = self._os(fornecedor_id=self.forn)
        erro = m.adicionar_custo(self.conn, os_id, "pecas", "230", "Kit de vedação", gerar_conta=True, vencimento="2026-10-05")
        self.assertIsNone(erro)
        (conta,) = self._contas()
        numero = self.conn.execute("SELECT numero FROM manutencao_os WHERE id=?", (os_id,)).fetchone()[0]
        self.assertEqual((conta["fornecedor_id"], conta["valor"], conta["vencimento"], conta["status"], conta["categoria"]),
                         (self.forn, 230.0, "2026-10-05", "aberto", "Manutenção"))
        self.assertEqual(conta["descricao"], f"{numero} — Peças: Kit de vedação")
        custo = self.conn.execute("SELECT * FROM manutencao_custos").fetchone()
        self.assertEqual((custo["conta_pagar_id"], custo["valor"]), (conta["id"], 230.0))

    def test_fornecedor_da_conta_pode_ser_outro(self):
        os_id = self._os(fornecedor_id=self.forn)
        m.adicionar_custo(self.conn, os_id, "pecas", "80", None, gerar_conta=True, fornecedor_id=self.outro, vencimento="2026-10-01")
        self.assertEqual(self._contas()[0]["fornecedor_id"], self.outro)

    def test_sem_fornecedor_nao_gera_nada(self):
        os_id = self._os()
        erro = m.adicionar_custo(self.conn, os_id, "servicos_externos", "300", None, gerar_conta=True, vencimento="2026-10-01")
        self.assertIn("fornecedor", erro)
        self.assertEqual((self._contas(), self.conn.execute("SELECT COUNT(*) FROM manutencao_custos").fetchone()[0]), ([], 0))

    def test_vencimento_obrigatorio_e_valido(self):
        os_id = self._os(fornecedor_id=self.forn)
        for venc in ("", None, "31/12/2026", "2026-02-30"):
            erro = m.adicionar_custo(self.conn, os_id, "pecas", "10", None, gerar_conta=True, vencimento=venc)
            self.assertIsNotNone(erro, venc)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM manutencao_custos").fetchone()[0], 0)

    def test_conta_a_pagar_exige_valor_maior_que_zero(self):
        os_id = self._os(fornecedor_id=self.forn)
        erro = m.adicionar_custo(self.conn, os_id, "pecas", "0", None, gerar_conta=True, vencimento="2026-10-01")
        self.assertIn("maior que zero", erro)

    def test_fornecedor_inexistente_na_conta(self):
        os_id = self._os(fornecedor_id=self.forn)
        erro = m.adicionar_custo(self.conn, os_id, "pecas", "10", None, gerar_conta=True, fornecedor_id=9999, vencimento="2026-10-01")
        self.assertEqual(erro, "Fornecedor não encontrado. Volte à lista e abra de novo.")

    def test_a_conta_entra_no_total_a_pagar_do_financeiro(self):
        os_id = self._os(fornecedor_id=self.forn)
        m.adicionar_custo(self.conn, os_id, "pecas", "230", None, gerar_conta=True, vencimento="2026-10-05")
        m.adicionar_custo(self.conn, os_id, "servicos_externos", "70", None, gerar_conta=True, vencimento="2026-10-06")
        self.assertEqual(total_em_aberto(self.conn, "pagar"), 300.0)

    def test_custos_da_os_traz_a_situacao_da_conta(self):
        os_id = self._os(fornecedor_id=self.forn)
        m.adicionar_custo(self.conn, os_id, "pecas", "230", None, gerar_conta=True, vencimento="2026-10-05")
        m.adicionar_custo(self.conn, os_id, "outros", "20")
        linhas, total = m.custos_da_os(self.conn, os_id)
        self.assertEqual(total, 250.0)
        self.assertEqual((linhas[0]["conta_status"], linhas[0]["conta_fornecedor"], linhas[0]["conta_vencimento"]),
                         ("aberto", "Oficina Silva", "2026-10-05"))
        self.assertIsNone(linhas[1]["conta_status"])
        self.conn.execute("UPDATE contas_pagar SET status='pago', valor_pago=230")
        self.assertEqual(m.custos_da_os(self.conn, os_id)[0][0]["conta_status"], "pago")


class TestRemoverCustoEExcluirOS(Base):
    def _custo_com_conta(self, forn=None):
        os_id = self._os(fornecedor_id=forn or self.forn)
        m.adicionar_custo(self.conn, os_id, "pecas", "230", None, gerar_conta=True, vencimento="2026-10-05")
        custo_id = self.conn.execute("SELECT id FROM manutencao_custos").fetchone()[0]
        return os_id, custo_id

    def test_remover_custo_sem_pagamento_apaga_a_conta_junto(self):
        os_id, custo_id = self._custo_com_conta()
        self.assertIsNone(m.remover_custo(self.conn, os_id, custo_id))
        self.assertEqual((self._contas(), self.conn.execute("SELECT COUNT(*) FROM manutencao_custos").fetchone()[0]), ([], 0))

    def test_remover_custo_de_conta_ja_paga_e_recusado_e_nada_muda(self):
        os_id, custo_id = self._custo_com_conta()
        self.conn.execute("UPDATE contas_pagar SET valor_pago=100, status='parcial'")
        erro = m.remover_custo(self.conn, os_id, custo_id)
        self.assertIn("já tem pagamento", erro)
        self.assertEqual((len(self._contas()), self.conn.execute("SELECT COUNT(*) FROM manutencao_custos").fetchone()[0]), (1, 1))

    def test_remover_custo_sem_conta_continua_funcionando(self):
        os_id = self._os()
        m.adicionar_custo(self.conn, os_id, "outros", "20")
        custo_id = self.conn.execute("SELECT id FROM manutencao_custos").fetchone()[0]
        self.assertIsNone(m.remover_custo(self.conn, os_id, custo_id))
        self.assertEqual(m.remover_custo(self.conn, os_id, custo_id), "Custo não encontrado. Volte à lista e abra de novo.")

    def test_excluir_os_apaga_as_contas_que_nunca_foram_pagas(self):
        os_id, _ = self._custo_com_conta()
        self.assertIsNone(m.excluir_os(self.conn, os_id))
        self.assertEqual((self._contas(), self.conn.execute("SELECT COUNT(*) FROM manutencao_os").fetchone()[0]), ([], 0))

    def test_excluir_os_com_conta_paga_e_recusado(self):
        os_id, _ = self._custo_com_conta()
        self.conn.execute("UPDATE contas_pagar SET valor_pago=230, status='pago'")
        self.assertIn("já tem pagamento", m.excluir_os(self.conn, os_id))
        self.assertEqual((len(self._contas()), self.conn.execute("SELECT COUNT(*) FROM manutencao_os").fetchone()[0]), (1, 1))

    def test_excluir_os_com_varias_contas_nao_apaga_nada_se_uma_estiver_paga(self):
        os_id = self._os(fornecedor_id=self.forn)
        m.adicionar_custo(self.conn, os_id, "pecas", "100", None, gerar_conta=True, vencimento="2026-10-05")
        m.adicionar_custo(self.conn, os_id, "pecas", "50", None, gerar_conta=True, vencimento="2026-10-06")
        self.conn.execute("UPDATE contas_pagar SET valor_pago=50, status='pago' WHERE valor=50")
        self.assertIsNotNone(m.excluir_os(self.conn, os_id))
        self.assertEqual(len(self._contas()), 2)


class TestMigracaoDaOficina(unittest.TestCase):
    def test_oficina_digitada_ganha_o_vinculo_quando_bate_com_um_fornecedor(self):
        conn = _conn()
        equip = conn.execute("INSERT INTO equipamentos (nome, tipo_negocio) VALUES ('Roçadeira', 'locacao')").lastrowid
        forn = conn.execute("INSERT INTO fornecedores (razao_social, nome_fantasia) VALUES ('Oficina Silva LTDA', 'Oficina Silva')").lastrowid
        for oficina in ("  oficina silva ", "OFICINA SILVA LTDA", "Oficina do Zé", None):
            conn.execute(
                "INSERT INTO manutencao_os (equipamento_id, tipo, status, problema, oficina, data_abertura) "
                "VALUES (?, 'corretiva', 'aberta', 'x', ?, '2026-09-01')", (equip, oficina))
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "teste-k", "LOCACAO_SENHA_OPERADOR": "teste-f"}):
            ensure_schema_upgrades(conn)
            ensure_schema_upgrades(conn)  # idempotente
        vinculos = [r[0] for r in conn.execute("SELECT fornecedor_id FROM manutencao_os ORDER BY id").fetchall()]
        self.assertEqual(vinculos, [forn, forn, None, None])


if __name__ == "__main__":
    unittest.main()
