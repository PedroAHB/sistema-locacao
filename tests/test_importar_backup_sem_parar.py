"""Importar um backup sem parar os outros e sem perder nada (app/routers/config.py: importar_banco; app/database.py: gravacoes_paradas e leituras_paradas):

- enquanto o arquivo é conferido, as telas dos outros continuam abrindo;
- só entra uma importação por vez;
- da cópia de segurança até a troca nada é gravado: quem tenta salvar espera e, se a espera passar do limite ou os dados forem trocados, recebe o aviso de que nada foi gravado;
- uma senha trocada durante a importação continua valendo;
- dois backups feitos no mesmo segundo não ficam um por cima do outro;
- o tamanho do arquivo é conferido antes de ele ser lido.
"""
import io
import sqlite3
import sys
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import UploadFile

import app.backup as backup_mod
import app.database as database_mod
from app.routers import config as config_router
from tests import test_importar_backup_mantem_usuarios as pelo_servidor
from tests import test_importar_backup_seguro as base

EMPRESA = {"empresa_nome": "Nome salvo no meio", "empresa_endereco": "", "empresa_telefone": "", "empresa_cnpj": ""}


class TestOsOutrosContinuam(pelo_servidor._Base):
    def _parada_em(self, nome, antes_de_seguir):
        """Importa um backup com a etapa `nome` parada no meio, chama `antes_de_seguir()` nesse instante e devolve (o que ela devolveu, a resposta da importação)."""
        chegou, pode_seguir = threading.Event(), threading.Event()
        original = getattr(config_router, nome)

        def parar(*args, **kwargs):
            chegou.set()
            pode_seguir.wait(20)
            return original(*args, **kwargs)

        conteudo, resposta = self._backup_alterado(lambda c: None), []
        with mock.patch.object(config_router, nome, parar):
            importacao = threading.Thread(target=lambda: resposta.append(self._importar(conteudo)))
            importacao.start()
            try:
                self.assertTrue(chegou.wait(20), "a importação não chegou nesta etapa")
                solta = threading.Timer(6, pode_seguir.set)          # se os outros estiverem parados, o teste falha em vez de travar
                solta.start()
                visto = antes_de_seguir()
                solta.cancel()
            finally:
                pode_seguir.set()
                importacao.join(30)
        return visto, resposta[0]

    def _nomes_da_empresa(self):
        return [linha[0] for linha in self._sql("SELECT valor FROM config WHERE chave='empresa_nome'")]

    def _abrir_telas(self):
        inicio = time.monotonic()
        situacoes = [self._pedido("GET", tela).status for tela in ("/saude", "/clientes", "/")]
        return situacoes, time.monotonic() - inicio

    def test_as_telas_abrem_enquanto_o_arquivo_e_conferido(self):
        (situacoes, demorou), (_status, msg, tipo) = self._parada_em("_arquivo_integro", self._abrir_telas)
        self.assertEqual(situacoes, [200, 200, 200])
        self.assertLess(demorou, 5)
        self.assertEqual(tipo, "success", msg)

    def test_as_telas_abrem_tambem_enquanto_as_gravacoes_esperam(self):
        (situacoes, demorou), (_status, msg, tipo) = self._parada_em("criar_backup", self._abrir_telas)
        self.assertEqual(situacoes, [200, 200, 200])
        self.assertLess(demorou, 5)
        self.assertEqual(tipo, "success", msg)

    def test_a_segunda_importacao_ao_mesmo_tempo_recebe_um_aviso(self):
        outro = self._backup_alterado(lambda c: c.execute("INSERT INTO clientes (nome, nome_original) VALUES ('Da segunda', 'Da segunda')"))
        (_s, msg_2, tipo_2), (_status, msg, tipo) = self._parada_em("_arquivo_integro", lambda: self._importar(outro))
        self.assertEqual(tipo_2, "danger")
        self.assertIn("Outra importação de backup está em andamento", msg_2)
        self.assertEqual(tipo, "success", msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes WHERE nome='Da segunda'"), 0)

    def test_quem_salva_durante_a_troca_e_avisado_e_nada_se_perde_calado(self):
        with mock.patch.object(database_mod, "ESPERA_DA_IMPORTACAO_SEGUNDOS", 0.3, create=True):
            r, (_status, msg, tipo) = self._parada_em("criar_backup", lambda: self._pedido("POST", "/config/empresa", EMPRESA))
        self.assertEqual(r.tipo, "danger", r.msg)
        self.assertIn("Um backup está sendo importado", r.msg)
        self.assertIn("Nada foi gravado", r.msg)
        self.assertEqual(tipo, "success", msg)
        self.assertNotIn(EMPRESA["empresa_nome"], self._nomes_da_empresa())
        self.assertEqual(self._pedido("POST", "/config/empresa", EMPRESA).tipo, "success")          # terminada a importação, salvar volta ao normal

    def test_o_login_durante_a_troca_nao_entra_pela_metade_e_depois_entra(self):
        """O login grava por uma conexão comum: sem a parada, a pessoa entraria e o login dela sumiria com o banco antigo."""
        senha = {"nome_usuario": "admin", "senha": "senha-so-de-teste-1"}
        r, (_status, msg, tipo) = self._parada_em("criar_backup", lambda: self._pedido("POST", "/login", senha, {"Cookie": ""}))
        self.assertEqual(tipo, "success", msg)
        self.assertNotIn("set-cookie", r.cabecalhos)
        self.assertIn("Um backup está sendo importado", r.msg)
        self.assertIn("set-cookie", self._pedido("POST", "/login", senha, {"Cookie": ""}).cabecalhos)

    def test_quem_esperou_a_troca_nao_grava_nos_dados_novos(self):
        respostas = []

        def salvar_em_paralelo():
            quem_salva = threading.Thread(target=lambda: respostas.append(self._pedido("POST", "/config/empresa", {**EMPRESA, "empresa_nome": "Dos dados velhos"})))
            quem_salva.start()
            time.sleep(0.5)
            return quem_salva

        quem_salva, (_status, msg, tipo) = self._parada_em("criar_backup", salvar_em_paralelo)
        quem_salva.join(20)
        self.assertEqual(tipo, "success", msg)
        self.assertIn("Um backup está sendo importado", respostas[0].msg)
        self.assertNotIn("Dos dados velhos", self._nomes_da_empresa())


class TestSenhaTrocadaNoMeio(base._Base):
    def _trocar_a_senha(self, valor):
        conn = sqlite3.connect(self.banco)
        conn.execute("UPDATE usuarios SET senha_hash=?", (valor,))
        conn.execute("DELETE FROM sessoes")
        conn.commit()
        conn.close()

    def _senhas(self):
        conn = sqlite3.connect(self.banco)
        try:
            return {linha[0] for linha in conn.execute("SELECT senha_hash FROM usuarios")}
        finally:
            conn.close()

    def _com_a_troca_depois_de(self, nome):
        original = getattr(config_router, nome)

        def e_troca(*args, **kwargs):
            feito = original(*args, **kwargs)
            self._trocar_a_senha("senha-nova")
            return feito
        with mock.patch.object(config_router, nome, e_troca):
            return self._importar(self._backup_com("Cliente do backup"))

    def test_a_senha_trocada_enquanto_o_arquivo_era_preparado_continua_valendo(self):
        resposta = self._com_a_troca_depois_de("atualizar_esquema_do_arquivo")
        self.assertEqual(base._tipo(resposta), "success")
        self.assertEqual(base._clientes(self.banco), ["Cliente do backup"])
        self.assertEqual(self._senhas(), {"senha-nova"})

    def test_a_senha_trocada_por_outro_programa_na_ultima_hora_cancela_a_troca(self):
        """O Redefinir Senha.bat é outro programa: não vê que as gravações estão paradas."""
        resposta = self._com_a_troca_depois_de("criar_backup")
        self.assertEqual(base._tipo(resposta), "danger")
        self.assertIn(config_router.FRASE_NADA_IMPORTADO, base._msg(resposta))
        self.assertEqual(base._clientes(self.banco), ["Cliente do banco atual"])
        self.assertEqual(self._senhas(), {"senha-nova"})
        self.assertFalse(Path(str(self.banco) + ".novo").exists())


class TestNadaPorCima(base._Base):
    def test_duas_importacoes_no_mesmo_segundo_guardam_as_duas_copias(self):
        with mock.patch.object(backup_mod, "datetime", mock.Mock(wraps=datetime, now=lambda: datetime(2026, 12, 29, 10, 0, 0))):
            for nome in ("Primeira importação", "Segunda importação"):
                self.assertEqual(base._tipo(self._importar(self._backup_com(nome))), "success")
        copias = list(self.backups.glob("*pre_importacao*.db"))
        self.assertEqual(sorted(base._clientes(c)[0] for c in copias), ["Cliente do banco atual", "Primeira importação"])
        self.assertTrue(all(c.stem.endswith("20261229_100000") for c in copias), copias)          # a data continua no fim do nome: é por ela que o Restaurar Backup.bat diz quando foi
        self.assertEqual([p.name for p in self.backups.iterdir() if p.suffix != ".db"], [])

    def test_o_tamanho_e_conferido_antes_de_ler_o_arquivo(self):
        class Contado(io.BytesIO):
            lidos = 0

            def read(self, *args):
                pedaco = super().read(*args)
                Contado.lidos += len(pedaco)
                return pedaco
        with mock.patch.object(config_router, "LIMITE_IMPORTACAO_BYTES", 1000):
            resposta = config_router.importar_banco(arquivo=UploadFile(file=Contado(b"SQLite format 3\x00" + b"x" * 50000), filename="b.db"), confirmar="1")
        self.assertIn("Arquivo grande demais", base._msg(resposta))
        self.assertEqual(Contado.lidos, 0)


class TestGravacoesParadas(base._Base):
    def setUp(self):
        super().setUp()
        troca = mock.patch.multiple(database_mod, DB_PATH=self.banco, DATA_DIR=self.pasta, ESPERA_DA_IMPORTACAO_SEGUNDOS=0.1)
        troca.start()
        self.addCleanup(troca.stop)

    def _gravando(self):
        marca = database_mod.marcar_pedido_de_gravacao(True)
        try:
            return database_mod.get_connection()
        finally:
            database_mod.desmarcar_pedido_de_gravacao(marca)

    def test_quem_ja_estava_gravando_termina(self):
        conn = self._gravando()
        conn.execute("UPDATE clientes SET nome='Terminou'")
        with database_mod.gravacoes_paradas():
            conn.commit()
            conn.close()
        self.assertEqual(base._clientes(self.banco), ["Terminou"])

    def test_quem_chega_depois_nao_grava_nem_por_conexao_comum(self):
        with database_mod.gravacoes_paradas():
            with self.assertRaisesRegex(sqlite3.OperationalError, "importacao"):
                self._gravando()
            conn = database_mod.get_connection()                     # o login e o "sair" gravam sem ser um "pedido que grava"
            conn.execute("UPDATE clientes SET nome='Não pode'")
            with self.assertRaisesRegex(sqlite3.OperationalError, "importacao"):
                conn.commit()
            self.assertFalse(conn.in_transaction)
            conn.close()
        self.assertEqual(base._clientes(self.banco), ["Cliente do banco atual"])
        conn = self._gravando()                                      # e depois tudo volta
        conn.execute("UPDATE clientes SET nome='Agora sim'")
        conn.commit()
        conn.close()
        self.assertEqual(base._clientes(self.banco), ["Agora sim"])

    def test_um_erro_no_meio_libera_as_gravacoes(self):
        with self.assertRaises(ValueError):
            with database_mod.gravacoes_paradas(), database_mod.leituras_paradas():
                raise ValueError
        self._gravando().close()


if __name__ == "__main__":
    unittest.main()
