"""Testes da sanitização de clientes duplicados (mesmo nome cadastrado mais
de uma vez) — regra definida com o usuário em 2026-09-15: CPF diferente é
sempre pessoa diferente (nunca mescla, nem por semelhança de dígitos); CPF
igual (ou só um preenchido) é a mesma pessoa e mescla; CPF de um lado e CNPJ
do outro também é a mesma pessoa, com o CNPJ prevalecendo. Roda automaticamente
depois de uma importação por planilha (app/importacao.py) e pode ser
chamada isoladamente para saneiar um banco já existente.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import classificar_documentos_duplicados, normalizar_documento
from app.migration.sanitizar_clientes import sanitizar_clientes_duplicados


def _nova_conexao():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _add_cliente(conn, nome, cpf_cnpj=None, tipo_pessoa="PENDENTE", **extra):
    campos = {"nome": nome, "nome_original": nome, "cpf_cnpj": cpf_cnpj, "tipo_pessoa": tipo_pessoa}
    campos.update(extra)
    cols = list(campos.keys())
    cur = conn.execute(
        f"INSERT INTO clientes ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        [campos[c] for c in cols],
    )
    return cur.lastrowid


def _add_locacao(conn, cliente_id, data_evento=None, data_hora_inicio=None):
    cur = conn.execute(
        "INSERT INTO locacoes (cliente_id, data_evento, data_hora_inicio, origem) VALUES (?, ?, ?, 'migrado')",
        (cliente_id, data_evento, data_hora_inicio),
    )
    return cur.lastrowid


class TestClassificarDocumentosDuplicados(unittest.TestCase):
    def test_mesmo_cpf(self):
        self.assertEqual(classificar_documentos_duplicados(["123.456.789-01", "123.456.789-01"]), "MESCLAR")

    def test_um_vazio(self):
        self.assertEqual(classificar_documentos_duplicados(["123.456.789-01", None]), "MESCLAR")
        self.assertEqual(classificar_documentos_duplicados(["123.456.789-01", ""]), "MESCLAR")

    def test_ambos_vazios(self):
        self.assertEqual(classificar_documentos_duplicados([None, ""]), "MESCLAR")

    def test_cpfs_diferentes_mesmo_parecidos(self):
        # regra explícita: nunca tentar adivinhar erro de digitação por semelhança
        self.assertEqual(classificar_documentos_duplicados(["123.456.789-01", "123.456.789-02"]), "PESSOAS_DIFERENTES")

    def test_cnpjs_diferentes(self):
        self.assertEqual(
            classificar_documentos_duplicados(["12.345.678/0001-90", "12.345.678/0002-71"]), "PESSOAS_DIFERENTES"
        )

    def test_cpf_e_cnpj_mesma_pessoa(self):
        self.assertEqual(
            classificar_documentos_duplicados(["123.456.789-01", "12.345.678/0001-90"]), "MESCLAR_CNPJ_PREVALECE"
        )

    def test_normalizar_documento(self):
        self.assertEqual(normalizar_documento("123.456.789-01"), "12345678901")
        self.assertIsNone(normalizar_documento(""))
        self.assertIsNone(normalizar_documento(None))


class TestSanitizarClientesDuplicados(unittest.TestCase):
    def setUp(self):
        self.conn = _nova_conexao()

    def tearDown(self):
        self.conn.close()

    def test_mescla_mesmo_cpf_reaponta_locacoes(self):
        a = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        b = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        _add_locacao(self.conn, a, data_evento="2020-01-01")
        _add_locacao(self.conn, b, data_evento="2021-01-01")

        resumo, _ = sanitizar_clientes_duplicados(self.conn)

        self.assertEqual(resumo["grupos_mesclados"], 1)
        self.assertEqual(resumo["clientes_removidos"], 1)
        clientes = self.conn.execute("SELECT id FROM clientes").fetchall()
        self.assertEqual(len(clientes), 1)
        sobrevivente_id = clientes[0]["id"]
        n_locacoes = self.conn.execute(
            "SELECT COUNT(*) c FROM locacoes WHERE cliente_id=?", (sobrevivente_id,)
        ).fetchone()["c"]
        self.assertEqual(n_locacoes, 2)

    def test_cpf_diferente_nao_mescla(self):
        _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="222.222.222-22")

        resumo, _ = sanitizar_clientes_duplicados(self.conn)

        self.assertEqual(resumo["grupos_mesclados"], 0)
        self.assertEqual(resumo["grupos_pessoas_diferentes"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM clientes").fetchone()["c"], 2)

    def test_cpf_parecido_mas_diferente_nao_mescla(self):
        """Regra explícita do usuário: não adivinhar erro de digitação por
        semelhança de dígitos — só documento igual (ou ausente) mescla."""
        _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-12")

        resumo, _ = sanitizar_clientes_duplicados(self.conn)

        self.assertEqual(resumo["grupos_mesclados"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM clientes").fetchone()["c"], 2)

    def test_cpf_vazio_preenchido_a_partir_do_outro(self):
        a = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj=None)
        b = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        _add_locacao(self.conn, a, data_evento="2020-01-01")

        sanitizar_clientes_duplicados(self.conn)

        restante = self.conn.execute("SELECT cpf_cnpj FROM clientes").fetchone()
        self.assertEqual(restante["cpf_cnpj"], "111.111.111-11")

    def test_cnpj_prevalece_sobre_cpf(self):
        a = _add_cliente(self.conn, "Empresa Tal", cpf_cnpj="111.111.111-11", tipo_pessoa="PF")
        b = _add_cliente(self.conn, "Empresa Tal", cpf_cnpj="11.111.111/0001-11", tipo_pessoa="PJ")

        sanitizar_clientes_duplicados(self.conn)

        restantes = self.conn.execute("SELECT id, cpf_cnpj, observacoes FROM clientes").fetchall()
        self.assertEqual(len(restantes), 1)
        self.assertEqual(restantes[0]["id"], b)
        self.assertEqual(restantes[0]["cpf_cnpj"], "11.111.111/0001-11")
        self.assertIn("111.111.111-11", restantes[0]["observacoes"] or "")

    def test_contato_segue_contrato_mais_recente(self):
        antigo = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11", endereco="Endereço antigo")
        recente = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11", endereco="Endereço novo")
        _add_locacao(self.conn, antigo, data_evento="2015-01-01")
        _add_locacao(self.conn, recente, data_evento="2026-06-01")

        sanitizar_clientes_duplicados(self.conn)

        restante = self.conn.execute("SELECT endereco FROM clientes").fetchone()
        self.assertEqual(restante["endereco"], "Endereço novo")

    def test_nao_perde_locacoes_do_cadastro_removido_sem_locacao(self):
        """Um cadastro sem nenhuma locação (nunca alugou) ainda deve poder
        ser mesclado, sem quebrar a comparação de recência."""
        a = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        b = _add_cliente(self.conn, "Fulano de Tal", cpf_cnpj="111.111.111-11")
        _add_locacao(self.conn, b, data_evento="2020-01-01")

        resumo, _ = sanitizar_clientes_duplicados(self.conn)

        self.assertEqual(resumo["grupos_mesclados"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM clientes").fetchone()["c"], 1)


if __name__ == "__main__":
    unittest.main()
