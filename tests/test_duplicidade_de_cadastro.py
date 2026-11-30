"""Testes de app/utils/: cliente_com_mesmo_documento, fornecedor_com_mesmo_documento e
equipamento_com_mesmo_nome — a rotina de detecção de duplicidade que já existia só para a migração
(normalizar_documento/classificar_documentos_duplicados) passa a ser reaproveitada no cadastro do dia
a dia, para AVISAR (nunca bloquear) quando já existe um cadastro parecido.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import cliente_com_mesmo_documento, equipamento_com_mesmo_nome, fornecedor_com_mesmo_documento


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestClienteComMesmoDocumento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.existente = self.conn.execute(
            "INSERT INTO clientes (nome, cpf_cnpj, ativo) VALUES ('Fulano de Tal', '123.456.789-01', 1)"
        ).lastrowid

    def test_mesmo_documento_com_pontuacao_diferente_e_encontrado(self):
        nome = cliente_com_mesmo_documento(self.conn, "12345678901")
        self.assertEqual(nome, "Fulano de Tal")

    def test_documento_diferente_nao_acusa_nada(self):
        self.assertIsNone(cliente_com_mesmo_documento(self.conn, "99999999999"))

    def test_documento_vazio_nao_acusa_nada(self):
        self.assertIsNone(cliente_com_mesmo_documento(self.conn, ""))

    def test_cliente_inativo_nao_conta(self):
        self.conn.execute("UPDATE clientes SET ativo=0 WHERE id=?", (self.existente,))
        self.assertIsNone(cliente_com_mesmo_documento(self.conn, "12345678901"))

    def test_excluir_id_ignora_o_proprio_cadastro_ao_editar(self):
        self.assertIsNone(cliente_com_mesmo_documento(self.conn, "12345678901", excluir_id=self.existente))


class TestFornecedorComMesmoDocumento(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.existente = self.conn.execute(
            "INSERT INTO fornecedores (razao_social, nome_fantasia, cnpj_cpf, ativo) "
            "VALUES ('Oficina Silva LTDA', 'Oficina Silva', '12.345.678/0001-99', 1)"
        ).lastrowid

    def test_mesmo_cnpj_com_pontuacao_diferente_e_encontrado(self):
        nome = fornecedor_com_mesmo_documento(self.conn, "12345678000199")
        self.assertEqual(nome, "Oficina Silva")  # prefere o nome fantasia

    def test_cnpj_diferente_nao_acusa_nada(self):
        self.assertIsNone(fornecedor_com_mesmo_documento(self.conn, "00000000000000"))

    def test_excluir_id_ignora_o_proprio_cadastro_ao_editar(self):
        self.assertIsNone(fornecedor_com_mesmo_documento(self.conn, "12345678000199", excluir_id=self.existente))


class TestEquipamentoComMesmoNome(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.existente = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, ativo) VALUES ('Cavaletes', 'locacao', 1)"
        ).lastrowid

    def test_mesmo_nome_com_espacos_e_maiusculas_diferentes_e_encontrado(self):
        self.assertEqual(equipamento_com_mesmo_nome(self.conn, "  CAVALETES  "), "Cavaletes")

    def test_nome_diferente_nao_acusa_nada(self):
        self.assertIsNone(equipamento_com_mesmo_nome(self.conn, "Roçadeira"))

    def test_equipamento_inativo_nao_conta(self):
        self.conn.execute("UPDATE equipamentos SET ativo=0 WHERE id=?", (self.existente,))
        self.assertIsNone(equipamento_com_mesmo_nome(self.conn, "Cavaletes"))

    def test_excluir_id_ignora_o_proprio_cadastro_ao_editar(self):
        self.assertIsNone(equipamento_com_mesmo_nome(self.conn, "Cavaletes", excluir_id=self.existente))


if __name__ == "__main__":
    unittest.main()
