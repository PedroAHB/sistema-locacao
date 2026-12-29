"""Um endereço com milhares de espaços, dentro de um backup antigo, não para o sistema: os passos que tiram a cidade e o CEP do fim do endereço (migrações 5 e 6) terminam na hora,
deixam esse endereço como está e continuam arrumando os outros."""
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

import app.database as database_mod
from app.database import LIMITE_PARA_ARRUMAR_O_ENDERECO, SCHEMA_PATH, _cep_no_fim_do_endereco

ESPACOS = " " * 1200          # com a busca antiga, uns 8 segundos por endereço; com 5 mil, dez minutos


class EnderecoCompridoNaoTrava(unittest.TestCase):
    def _arquivo_antigo(self, clientes):
        fd, nome = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(lambda: [Path(nome + fim).unlink(missing_ok=True) for fim in ("", "-wal", "-shm")])
        conn = sqlite3.connect(nome)
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executemany("INSERT INTO clientes (nome, origem, endereco, cidade) VALUES ('Cliente de teste', 'migrado', ?, ?)", clientes)
        conn.execute("PRAGMA user_version = 4")
        conn.commit()
        conn.close()
        return Path(nome)

    def test_o_backup_com_o_endereco_enorme_entra_na_hora_e_os_outros_sao_arrumados(self):
        enormes = [("Rua A, 1 CEP" + ESPACOS + "x", None), ("Rua A, 1" + " " * 60000 + "x", "Cidade de Teste"), ("Rua B, 2, Centro", "Cidade" + ESPACOS + "de Teste")]
        arquivo = self._arquivo_antigo([*enormes, ("Rua C, 3 , Cidade  de teste", "Cidade de Teste"), ("Rua D, 4, CEP: 39.000-123", None)])
        inicio = time.perf_counter()
        database_mod.atualizar_esquema_do_arquivo(arquivo)
        self.assertLess(time.perf_counter() - inicio, 10)
        conn = sqlite3.connect(arquivo)
        self.addCleanup(conn.close)
        linhas = conn.execute("SELECT endereco, cidade, cep FROM clientes ORDER BY id").fetchall()
        self.assertEqual([linha[:2] for linha in linhas[:3]], enormes)
        self.assertEqual(linhas[3:], [("Rua C, 3", "Cidade de Teste", None), ("Rua D, 4", None, "39000-123")])

    def test_a_busca_do_cep_e_rapida_ate_sem_o_limite(self):
        inicio = time.perf_counter()
        self.assertIsNone(_cep_no_fim_do_endereco("Rua A, 1 CEP" + ESPACOS + "x"))
        self.assertLess(time.perf_counter() - inicio, 1)

    def test_um_endereco_no_limite_ainda_e_arrumado(self):
        rua = "R" * (LIMITE_PARA_ARRUMAR_O_ENDERECO - len(", CEP 39000-123"))
        arquivo = self._arquivo_antigo([(rua + ", CEP 39000-123", None), (rua + "R, CEP 39000-123", None)])
        database_mod.atualizar_esquema_do_arquivo(arquivo)
        conn = sqlite3.connect(arquivo)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT endereco, cep FROM clientes ORDER BY id").fetchall(), [(rua, "39000-123"), (rua + "R, CEP 39000-123", None)])


if __name__ == "__main__":
    unittest.main()
