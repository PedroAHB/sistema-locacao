"""Testes de app/routers/clientes.py: editar_salvar fecha sozinha a pendência de migração "Cliente
sem CPF/CNPJ com múltiplas grafias de nome" quando o CPF/CNPJ que faltava é cadastrado — mesmo padrão
já usado em app/routers/equipamentos.py (editar_salvar fecha a pendência de equipamento ao mudar o
preço de venda). Antes desta correção, só clientes tinham esse tipo de pendência preso para sempre
até alguém lembrar de ir na Fila de revisão e marcar como resolvida à mão.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import clientes


class _NoCloseConnection(sqlite3.Connection):
    """A rota fecha a conexão ao final (conn.close()); pra conseguir ler o resultado depois no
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


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cli = self.conn.execute(
            "INSERT INTO clientes (nome, cpf_cnpj) VALUES ('Fulano de Tal', NULL)"
        ).lastrowid
        self.pendencia = self.conn.execute(
            """INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes)
               VALUES ('cliente', ?, 'Cliente sem CPF/CNPJ com múltiplas grafias de nome', 'x')""",
            (self.cli,),
        ).lastrowid

    def _resolvido(self):
        return self.conn.execute(
            "SELECT resolvido FROM revisao_pendente WHERE id=?", (self.pendencia,)
        ).fetchone()["resolvido"]

    def _editar(self, cpf_cnpj):
        return clientes.editar_salvar(
            self.cli, nome="Fulano de Tal", tipo_pessoa="PF", cpf_cnpj=cpf_cnpj,
            endereco="", cidade="", uf="", observacoes="", cep="", inscricao_identidade="",
        )


class TestPendenciaDeClienteFechaSozinha(Base):
    def test_cadastrar_o_cpf_que_faltava_fecha_a_pendencia(self):
        self.assertEqual(self._resolvido(), 0)
        self._editar("12345678901")
        self.assertEqual(self._resolvido(), 1)

    def test_editar_sem_preencher_o_cpf_nao_fecha_a_pendencia(self):
        self._editar("")  # só corrige o nome, por exemplo — CPF continua em branco
        self.assertEqual(self._resolvido(), 0)

    def test_cliente_que_ja_tinha_cpf_nao_mexe_em_pendencia_de_outro_cliente(self):
        outro = self.conn.execute("INSERT INTO clientes (nome, cpf_cnpj) VALUES ('Beltrano', '99999999999')").lastrowid
        clientes.editar_salvar(
            outro, nome="Beltrano da Silva", tipo_pessoa="PF", cpf_cnpj="99999999999",
            endereco="", cidade="", uf="", observacoes="", cep="", inscricao_identidade="",
        )
        self.assertEqual(self._resolvido(), 0)  # a pendência do OUTRO cliente continua aberta


if __name__ == "__main__":
    unittest.main()
