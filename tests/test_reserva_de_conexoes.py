"""A reserva de conexões de leitura (app/database.py): o pedido que só lê empresta uma conexão já aberta, e nada do que valia para uma conexão nova pode mudar."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import database as db


class TestReservaDeConexoes(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.antes = db.DB_PATH, db.DATA_DIR
        db.DATA_DIR = Path(self.pasta.name)
        db.DB_PATH = db.DATA_DIR / "locacao.db"
        db.esvaziar_reserva()
        conn = db.get_connection()
        conn.execute("CREATE TABLE t (v INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit()
        conn.close()
        self.lista, self.marca = db.iniciar_controle_de_conexoes()

    def tearDown(self):
        db.encerrar_controle_de_conexoes(self.lista, self.marca)
        db.esvaziar_reserva()
        db.DB_PATH, db.DATA_DIR = self.antes
        self.pasta.cleanup()

    def soma(self):
        conn = db.get_connection()
        try:
            return conn.execute("SELECT SUM(v) FROM t").fetchone()[0]
        finally:
            conn.close()

    def test_a_conexao_volta_e_e_reaproveitada(self):
        um = db.get_connection()
        real = um._real
        um.close()
        dois = db.get_connection()
        self.assertIs(dois._real, real)
        self.assertEqual(dois.memoria, {})
        dois.close()

    def test_depois_de_fechada_recusa_qualquer_uso(self):
        conn = db.get_connection()
        conn.close()
        conn.close()                                        # fechar duas vezes não é erro, como na conexão comum
        for usar in (lambda: conn.execute("SELECT 1"), lambda: conn.commit(), lambda: conn.in_transaction, lambda: conn.total_changes):
            with self.assertRaises(sqlite3.ProgrammingError):
                usar()

    def test_duas_ao_mesmo_tempo_sao_conexoes_diferentes(self):
        um, dois = db.get_connection(), db.get_connection()
        self.assertIsNot(um._real, dois._real)
        um.close()
        dois.close()

    def test_ve_o_que_outra_conexao_gravou(self):
        self.assertEqual(self.soma(), 1)
        outra = sqlite3.connect(db.DB_PATH)
        outra.execute("INSERT INTO t VALUES (10)")
        outra.commit()
        outra.close()
        self.assertEqual(self.soma(), 11)

    def test_gravacao_pela_metade_e_desfeita_e_nao_volta_para_a_reserva(self):
        conn = db.get_connection()
        conn.execute("INSERT INTO t VALUES (100)")
        conn.close()
        self.assertEqual(db._reserva, [])
        self.assertEqual(self.soma(), 1)

    def test_a_que_sobrou_aberta_no_erro_e_fechada_de_verdade(self):
        real = db.get_connection()._real
        db.fechar_conexoes(self.lista)
        with self.assertRaises(sqlite3.ProgrammingError):
            real.execute("SELECT 1")
        self.assertEqual(db._reserva, [])

    def test_esvaziar_libera_o_arquivo_inclusive_da_que_estava_emprestada(self):
        emprestada = db.get_connection()
        self.soma()
        db.esvaziar_reserva()
        emprestada.close()
        self.assertEqual(db._reserva, [])
        novo = Path(self.pasta.name) / "novo.db"
        c = sqlite3.connect(novo)
        c.execute("CREATE TABLE t (v INTEGER)")
        c.execute("INSERT INTO t VALUES (7)")
        c.commit()
        c.close()
        os.replace(novo, db.DB_PATH)                        # no Windows falharia com o arquivo aberto
        self.assertEqual(self.soma(), 7)

    def test_o_arquivo_do_banco_fica_completo_logo_depois_da_gravacao(self):
        self.soma()                                         # há uma conexão de leitura parada na reserva: a de gravação não é a última a fechar
        marca = db.marcar_pedido_de_gravacao(True)
        try:
            conn = db.get_connection()
            conn.execute("INSERT INTO t VALUES (5)")
            conn.commit()
            conn.close()
        finally:
            db.desmarcar_pedido_de_gravacao(marca)
        copia = Path(self.pasta.name) / "copia.db"
        copia.write_bytes(Path(db.DB_PATH).read_bytes())    # só o arquivo principal, sem o -wal
        c = sqlite3.connect(copia)
        self.assertEqual(c.execute("SELECT SUM(v) FROM t").fetchone()[0], 6)
        c.close()


if __name__ == "__main__":
    unittest.main()
