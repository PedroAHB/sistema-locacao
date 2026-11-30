"""Testes de ponta a ponta (nível de rota) de que cadastrar/editar um cliente, fornecedor ou
equipamento com um documento/nome já existente AVISA (tipo="warning") sem bloquear o cadastro —
o registro é salvo normalmente, só a mensagem muda.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import clientes, equipamentos, fornecedores


class _NoCloseConnection(sqlite3.Connection):
    """As rotas fecham a conexão ao final (conn.close()); pra conseguir ler o resultado depois no
    teste, o close() dessa conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _tipo(resposta):
    local = resposta.headers["location"]
    return parse_qs(urlparse(local).query).get("tipo", [""])[0]


class TestAvisoDeDuplicidadeClientes(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn.execute("INSERT INTO clientes (nome, cpf_cnpj, ativo) VALUES ('Fulano de Tal', '123.456.789-01', 1)")

    def test_cadastrar_com_cpf_repetido_avisa_mas_salva(self):
        antes = self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0]
        resp = clientes.novo_salvar(
            nome="Fulano Segundo", tipo_pessoa="PF", cpf_cnpj="12345678901",
            endereco="Rua A, 10", cidade="", uf="", telefone="", observacoes="", cep="", inscricao_identidade="",
        )
        self.assertEqual(_tipo(resp), "warning")
        self.assertIn("Fulano+de+Tal", resp.headers["location"].replace("%20", "+"))
        depois = self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0]
        self.assertEqual(depois, antes + 1)  # salvou mesmo assim

    def test_cadastrar_sem_repetir_documento_nao_avisa(self):
        resp = clientes.novo_salvar(
            nome="Ciclano", tipo_pessoa="PF", cpf_cnpj="52998224725",
            endereco="Rua A, 10", cidade="", uf="", telefone="", observacoes="", cep="", inscricao_identidade="",
        )
        self.assertEqual(_tipo(resp), "success")


class TestAvisoDeDuplicidadeFornecedores(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(fornecedores, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn.execute(
            "INSERT INTO fornecedores (razao_social, cnpj_cpf, ativo) VALUES ('Oficina Silva LTDA', '12.345.678/0001-99', 1)"
        )

    def test_cadastrar_com_cnpj_repetido_avisa_mas_salva(self):
        antes = self.conn.execute("SELECT COUNT(*) FROM fornecedores").fetchone()[0]
        resp = fornecedores.novo_salvar(
            razao_social="Oficina Silva Filial", nome_fantasia="", cnpj_cpf="12345678000199",
            telefone="", email="", endereco="", categoria="", observacoes="",
        )
        self.assertEqual(_tipo(resp), "warning")
        depois = self.conn.execute("SELECT COUNT(*) FROM fornecedores").fetchone()[0]
        self.assertEqual(depois, antes + 1)


class TestAvisoDeDuplicidadeEquipamentos(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(equipamentos, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, ativo) VALUES ('Cavaletes', 'locacao', 1)")

    def test_cadastrar_com_nome_repetido_avisa_mas_salva(self):
        antes = self.conn.execute("SELECT COUNT(*) FROM equipamentos").fetchone()[0]
        resp = equipamentos.novo_salvar(
            nome="Cavaletes", categoria="Teste", tipo_negocio="locacao", tipo_precificacao="pacote_periodo",
            unidade="peça", preco_diaria=5.0, preco_semana=19.0, preco_quinzena=28.5, preco_mes=60.0, preco_venda=0,
            quantidade_total="", valor_aquisicao="",
        )
        self.assertEqual(_tipo(resp), "warning")
        depois = self.conn.execute("SELECT COUNT(*) FROM equipamentos").fetchone()[0]
        self.assertEqual(depois, antes + 1)


if __name__ == "__main__":
    unittest.main()
