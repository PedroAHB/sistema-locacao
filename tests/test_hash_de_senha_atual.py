"""AUD-05 da auditoria de 08/12/2026: senha guardada com PBKDF2 de 600.000 voltas, no formato "pbkdf2_sha256$voltas$sal$hash".
O formato antigo ("sal:hash", 200.000 voltas) continua entrando e é regravado no novo na próxima entrada certa; senha errada não regrava nada.

Rodar com:
    python -m unittest tests.test_hash_de_senha_atual
"""
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
from tests.test_trocar_senha import _Base, SENHA_ADMIN


def _hash_antigo(senha, sal="00112233445566778899aabbccddeeff"):
    return sal + ":" + hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(sal), 200_000).hex()


class TestHashNovo(unittest.TestCase):
    def test_hash_novo_tem_600000_voltas_e_confere(self):
        h = auth.hash_senha("abc")
        self.assertTrue(h.startswith("pbkdf2_sha256$600000$"))
        self.assertTrue(auth._confere_hash("abc", h))
        self.assertFalse(auth._confere_hash("abd", h))
        self.assertFalse(auth.hash_desatualizado(h))

    def test_formato_antigo_ainda_confere_e_e_desatualizado(self):
        h = _hash_antigo("abc")
        self.assertTrue(auth._confere_hash("abc", h))
        self.assertFalse(auth._confere_hash("abd", h))
        self.assertTrue(auth.hash_desatualizado(h))

    def test_numero_de_voltas_absurdo_nunca_confere(self):
        for ruim in ("pbkdf2_sha256$0$aa$bb", "pbkdf2_sha256$999999999999$aa$bb", "pbkdf2_sha256$x$aa$bb", "pbkdf2_sha256$600000$aa"):
            self.assertFalse(auth._confere_hash("abc", ruim), ruim)


class TestRegravaNoLogin(_Base):
    def test_hash_antigo_entra_e_e_regravado(self):
        self._sql("UPDATE usuarios SET senha_hash=? WHERE nome_usuario='admin'", _hash_antigo(SENHA_ADMIN))
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))
        novo = self._hash("admin")
        self.assertTrue(novo.startswith("pbkdf2_sha256$600000$"))
        self.assertEqual(self._entrar("admin", SENHA_ADMIN), (303, "/"))          # e continua entrando com o hash novo

    def test_senha_errada_nao_regrava(self):
        antigo = _hash_antigo(SENHA_ADMIN)
        self._sql("UPDATE usuarios SET senha_hash=? WHERE nome_usuario='admin'", antigo)
        self.assertEqual(self._entrar("admin", "senha-errada-qualquer")[1], "/login?erro=1")
        self.assertEqual(self._hash("admin"), antigo)


if __name__ == "__main__":
    unittest.main()
