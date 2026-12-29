"""O selo de conferência não pode atrapalhar os backups bons: um arquivo sem selo só entra se der para ler inteiro (senão todos os backups seguintes falhariam), uma tabela a mais com
nome estranho não impede o backup, e a cópia que sai sem selo não leva um selo antigo que ficou no banco em uso depois de importar ou restaurar."""
import sqlite3
import unittest
from unittest import mock

import app.backup as backup_mod
from tests import test_importar_backup_seguro as base
from tests.test_importar_backup_selo import _mexer

SEM_SELO = f"DELETE FROM config WHERE chave = '{backup_mod.CHAVE_DO_SELO}'"


class SeloQueFicouNoBanco(base._Base):
    def _sem_selo(self, *comandos):
        conteudo = self._backup_com("Cliente do backup")
        for sql in (SEM_SELO, *comandos):
            conteudo = _mexer(conteudo, self.pasta, sql)
        return conteudo

    def test_arquivo_sem_selo_que_nao_da_para_ler_inteiro_e_recusado(self):
        for comandos in (("UPDATE clientes SET nome = CAST(X'43FFFE' AS TEXT)",),
                         ("CREATE TABLE anotacoes (texto TEXT)", "INSERT INTO anotacoes VALUES (CAST(X'43FFFE' AS TEXT))")):
            with self.subTest(comandos[0]):
                resposta = self._importar(self._sem_selo(*comandos))
                self.assertEqual(base._tipo(resposta), "danger")
                self.assertIn("danificado por dentro", base._msg(resposta))
                self.assertNotIn("selo", base._msg(resposta), "o arquivo nem tem selo")
                self._banco_atual_intacto()
                self._sem_backup_de_seguranca()
                self.assertEqual(backup_mod.conferir_selo(backup_mod.criar_backup())[0], "confere")

    def test_tabela_a_mais_com_nome_estranho_nao_impede_os_backups(self):
        resposta = self._importar(self._sem_selo('CREATE TABLE "lista] antiga" (a TEXT)', 'CREATE TABLE "lista ""nova""" (a TEXT)', "INSERT INTO \"lista] antiga\" VALUES ('x')"))
        self.assertEqual(base._tipo(resposta), "warning")
        self.assertEqual(backup_mod.conferir_selo(backup_mod.criar_backup())[0], "confere")

    def test_a_copia_sem_selo_nao_leva_o_selo_antigo_do_banco_importado(self):
        self.assertEqual(base._tipo(self._importar(self._backup_com("Cliente do backup"))), "success")
        base._cliente(self.banco, "Cliente cadastrado depois")
        with mock.patch.object(backup_mod, "LIMITE_DO_SELO_AO_FECHAR_BYTES", 1):
            self.assertTrue(backup_mod.backup_ao_fechar(minimo_de_minutos=0))
        (copia,) = self.backups.glob("*ao-fechar*.db")
        self.assertEqual(backup_mod.conferir_selo(copia)[0], "sem_selo")
        self.assertEqual(base._clientes(copia), ["Cliente cadastrado depois", "Cliente do backup"])
        self.assertEqual(backup_mod.conferir_selo(backup_mod.criar_backup())[0], "confere", "com selo, ele é refeito")


if __name__ == "__main__":
    unittest.main()
