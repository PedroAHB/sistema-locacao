"""Testes: a tela Importar Backup com o selo de conferência e com as mensagens pela CAUSA (app/routers/config.py). Avaliação de recuperação de desastre de 21/10/2026 (REC-02, REC-08 e REC-09).

- um backup com o selo que não bate (um CPF que virou outra coisa, um texto que deixou de poder ser lido) é recusado, e o banco atual fica como estava;
- um backup de versão antiga, sem selo, entra, com um aviso amarelo dizendo que só a estrutura foi conferida;
- disco cheio ao preparar o arquivo ou ao copiar para a pasta do banco: a frase diz que o computador está sem espaço, não deixa arquivo pela metade e o banco atual fica como estava;
- arquivo do banco em uso por outro programa (antivírus): o sistema tenta de novo por alguns segundos; se der certo na segunda tentativa, importa; se não, a frase diz isso (e não culpa
  "outros computadores", como a frase antiga);
- o detalhe técnico do erro vai para a Atividade, não para a tela;
- a cópia para o pendrive diz que levou também o programa e o roteiro.

Roda sobre bancos SQLite em pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_importar_backup_selo
"""
import errno
import os
import shutil
import sqlite3
import sys
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
from app.routers import config as config_router
from tests import test_importar_backup_seguro as base

_msg, _tipo = base._msg, base._tipo


def _mexer(conteudo, pasta, sql):
    """Roda `sql` num backup (em bytes) e devolve o arquivo mexido, em bytes: o jeito de alterar um backup selado sem refazer o selo."""
    caminho = Path(pasta) / "mexendo.db"
    caminho.write_bytes(conteudo)
    conn = sqlite3.connect(caminho)
    conn.execute(sql)
    conn.commit()
    conn.close()
    novo = caminho.read_bytes()
    caminho.unlink()
    return novo


class _Base(base._Base):
    def _sem_arquivo_novo_esquecido(self):
        self.assertFalse(Path(str(self.banco) + ".novo").exists(), "sobrou o arquivo .novo ao lado do banco")


class TestSeloNaImportacao(_Base):
    def test_backup_com_o_selo_conferido_entra_sem_aviso_amarelo(self):
        resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertEqual(_msg(resposta), base.MENSAGEM_DE_SUCESSO)
        self.assertEqual(_tipo(resposta), "success")
        self.assertEqual(base._clientes(self.banco), ["Cliente do backup"])

    def test_backup_alterado_depois_do_selo_e_recusado_e_o_banco_atual_fica_intacto(self):
        alterado = _mexer(self._backup_com("Cliente do backup"), self.pasta, "UPDATE clientes SET nome = 'XPF' WHERE nome = 'Cliente do backup'")
        resposta = self._importar(alterado)

        self.assertEqual(_tipo(resposta), "danger")
        mensagem = _msg(resposta)
        self.assertIn("foi alterado ou está danificado por dentro", mensagem)
        self.assertIn("selo de conferência", mensagem)
        self.assertIn(config_router.FRASE_NADA_IMPORTADO, mensagem)
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()                       # recusou antes de qualquer troca
        self._sem_temporarios_esquecidos()

    def test_backup_com_texto_que_nao_pode_ser_lido_e_recusado(self):
        """Um byte trocado que deixa o texto inválido: a conferência de integridade do SQLite diz "ok", mas o sistema daria erro ao ler esse registro."""
        ilegivel = _mexer(self._backup_com("Cliente do backup"), self.pasta, "UPDATE clientes SET nome = CAST(X'43FFFE' AS TEXT) WHERE nome = 'Cliente do backup'")
        caminho = self.pasta / "ilegivel.db"
        caminho.write_bytes(ilegivel)
        self.assertTrue(backup_mod.arquivo_integro(caminho))
        self.assertEqual(backup_mod.conferir_selo(caminho)[0], "ilegivel")

        resposta = self._importar(ilegivel)

        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("foi alterado ou está danificado por dentro", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()
        self._sem_temporarios_esquecidos()

    def test_backup_com_dado_binario_no_lugar_de_um_texto_e_recusado_com_ou_sem_selo(self):
        """O sistema só guarda texto e número: importado, um dado binário faria telas inteiras darem erro para todos. Nas cópias do próprio sistema ele não atrapalha: a cópia continua valendo."""
        caminho = self.pasta / "binario.db"
        caminho.write_bytes(_mexer(self._backup_com("Cliente do backup"), self.pasta, "UPDATE clientes SET nome = X'43FFFE' WHERE nome = 'Cliente do backup'"))
        sem_selo = _mexer(caminho.read_bytes(), self.pasta, f"DELETE FROM config WHERE chave = '{backup_mod.CHAVE_DO_SELO}'")
        backup_mod.selar_backup(caminho)
        self.assertEqual(backup_mod.conferir_selo(caminho)[0], "confere")
        for conteudo in (caminho.read_bytes(), sem_selo):
            resposta = self._importar(conteudo)
            self.assertEqual(_tipo(resposta), "danger")
            self.assertIn("foi alterado ou está danificado por dentro", _msg(resposta))
            self._banco_atual_intacto()
            self._sem_temporarios_esquecidos()

    def test_o_motivo_da_recusa_vai_para_a_atividade(self):
        alterado = _mexer(self._backup_com("Cliente do backup"), self.pasta, "UPDATE clientes SET nome = 'XPF' WHERE nome = 'Cliente do backup'")
        with self.assertLogs(config_router.logger, level="WARNING") as registro:
            self._importar(alterado)
        self.assertTrue(any("[ATIVIDADE] Importação de backup recusada" in linha and "nao_confere" in linha for linha in registro.output), registro.output)

    def test_backup_de_versao_antiga_sem_selo_entra_com_aviso_amarelo(self):
        sem_selo = _mexer(self._backup_com("Cliente do backup antigo"), self.pasta, f"DELETE FROM config WHERE chave = '{backup_mod.CHAVE_DO_SELO}'")
        resposta = self._importar(sem_selo)

        self.assertEqual(_tipo(resposta), "warning")
        mensagem = _msg(resposta)
        self.assertIn("Backup importado", mensagem)
        self.assertIn("não tem o selo de conferência", mensagem)
        self.assertIn("Feche o sistema (a janela preta) e abra de novo", mensagem)
        self.assertEqual(base._clientes(self.banco), ["Cliente do backup antigo"])       # entrou mesmo assim: o backup antigo continua valendo

    def test_backup_de_esquema_antigo_e_sem_selo_continua_entrando_e_ganha_o_esquema_novo(self):
        sem_selo = _mexer(self._backup_com("Cliente do backup antigo", base=self.antigo), self.pasta, f"DELETE FROM config WHERE chave = '{backup_mod.CHAVE_DO_SELO}'")
        resposta = self._importar(sem_selo)
        self.assertEqual(_tipo(resposta), "warning")
        self.assertIn("frete", base._colunas(self.banco, "locacoes"))
        self.assertEqual(base._clientes(self.banco), ["Cliente do backup antigo"])

    def test_o_backup_criado_pelo_sistema_tem_o_selo_e_entra(self):
        """Do começo ao fim: o backup que o próprio sistema cria (com o selo) é aceito pela importação."""
        _cliente_novo = "Cliente do banco de origem"
        origem = self.pasta / "origem.db"
        origem.write_bytes(self.modelo)
        base._cliente(origem, _cliente_novo)
        with mock.patch.object(backup_mod, "DB_PATH", origem), mock.patch.object(backup_mod, "BACKUP_DIR", self.pasta / "backups_da_origem"):
            criado = backup_mod.criar_backup("exportacao")
        self.assertEqual(backup_mod.conferir_selo(criado)[0], "confere")
        resposta = self._importar(criado.read_bytes())
        self.assertEqual(_tipo(resposta), "success")
        self.assertEqual(base._clientes(self.banco), [_cliente_novo])


class TestDiscoCheio(_Base):
    def test_sem_espaco_ao_preparar_o_arquivo_diz_isso_e_nao_deixa_nada_pela_metade(self):
        def encher(origem, destino, *a):
            destino.write(origem.read(100))                    # metade escrita, e o disco acabou
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(config_router.shutil, "copyfileobj", encher):
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(_tipo(resposta), "danger")
        mensagem = _msg(resposta)
        self.assertIn("sem espaço", mensagem)
        self.assertIn(config_router.FRASE_NADA_IMPORTADO, mensagem)
        self.assertNotIn("outros computadores", mensagem)
        self._banco_atual_intacto()
        self._sem_backup_de_seguranca()
        self._sem_temporarios_esquecidos()                    # a cópia pela metade da pasta temporária foi apagada

    def test_sem_espaco_ao_copiar_para_a_pasta_do_banco_diz_isso_e_o_banco_atual_fica_intacto(self):
        original = shutil.copyfile

        def encher(origem, destino, *a, **k):
            if str(destino).endswith(".novo"):
                Path(destino).write_bytes(b"metade")
                raise OSError(errno.ENOSPC, "No space left on device")
            return original(origem, destino, *a, **k)
        with mock.patch.object(config_router.shutil, "copyfile", side_effect=encher):
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(_tipo(resposta), "danger")
        self.assertIn("sem espaço", _msg(resposta))
        self._banco_atual_intacto()
        self._sem_arquivo_novo_esquecido()
        self._sem_temporarios_esquecidos()

    def test_o_detalhe_tecnico_vai_para_a_atividade_e_nao_para_a_tela(self):
        def encher(origem, destino, *a, **k):
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(config_router.shutil, "copyfile", side_effect=encher), self.assertLogs(config_router.logger, level="WARNING") as registro:
            resposta = self._importar(self._backup_com("Cliente do backup"))
        self.assertTrue(any("errno=28" in linha for linha in registro.output), registro.output)
        self.assertNotIn("errno", _msg(resposta))


class TestArquivoEmUso(_Base):
    # o relógio falso é só o de app/routers/config.py: trocar o time.sleep do Python inteiro pegava também a rotina que vigia a reserva de conexões (app/database.py), quando ela acordava na hora
    def _trocar_falhando(self, falhas, erro):
        """Faz a troca do arquivo do banco (os.replace para o locacao.db) falhar `falhas` vezes com `erro`, e depois funcionar. Devolve (o falso, a lista de tentativas)."""
        original = os.replace
        tentativas = []

        def trocar(origem, destino, *a, **k):
            if Path(destino) == self.banco:
                tentativas.append(origem)
                if len(tentativas) <= falhas:
                    raise erro
            return original(origem, destino, *a, **k)
        return trocar, tentativas

    def _arquivo_em_uso(self):
        erro = PermissionError(errno.EACCES, "O processo não pode acessar o arquivo porque ele está sendo usado por outro processo")
        erro.winerror = 32
        return erro

    def test_o_antivirus_solta_na_terceira_tentativa_e_a_importacao_termina_bem(self):
        trocar, tentativas = self._trocar_falhando(2, self._arquivo_em_uso())
        with mock.patch.object(config_router.os, "replace", side_effect=trocar), mock.patch.object(config_router, "time") as relogio:
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(len(tentativas), 3)
        self.assertEqual(relogio.sleep.call_count, 2)          # esperou entre as tentativas
        self.assertEqual(_msg(resposta), base.MENSAGEM_DE_SUCESSO)
        self.assertEqual(base._clientes(self.banco), ["Cliente do backup"])
        self._sem_arquivo_novo_esquecido()

    def test_se_o_arquivo_nao_for_solto_diz_que_outro_programa_esta_usando_e_o_banco_fica_intacto(self):
        trocar, tentativas = self._trocar_falhando(99, self._arquivo_em_uso())
        with mock.patch.object(config_router.os, "replace", side_effect=trocar), mock.patch.object(config_router, "time"), \
                self.assertLogs(config_router.logger, level="WARNING") as registro:
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(len(tentativas), 5)                   # desistiu depois de cinco tentativas
        self.assertEqual(_tipo(resposta), "danger")
        mensagem = _msg(resposta)
        self.assertIn("Outro programa está usando o arquivo do banco", mensagem)
        self.assertIn("antivírus", mensagem)
        self.assertIn(config_router.FRASE_NADA_IMPORTADO, mensagem)
        self.assertNotIn("outros computadores", mensagem)       # a frase antiga culpava, sempre, "outros computadores"
        self.assertNotIn("winerror", mensagem)
        self.assertTrue(any("winerror=32" in linha for linha in registro.output), registro.output)       # o detalhe vai para a Atividade
        self._banco_atual_intacto()
        self._sem_arquivo_novo_esquecido()
        self._sem_temporarios_esquecidos()

    def test_um_erro_que_nao_e_de_arquivo_em_uso_nao_perde_tempo_tentando_de_novo(self):
        trocar, tentativas = self._trocar_falhando(99, OSError(errno.EIO, "Erro de entrada/saída"))
        with mock.patch.object(config_router.os, "replace", side_effect=trocar), mock.patch.object(config_router, "time") as relogio:
            resposta = self._importar(self._backup_com("Cliente do backup"))

        self.assertEqual(len(tentativas), 1)
        relogio.sleep.assert_not_called()
        self.assertEqual(_tipo(resposta), "danger")
        mensagem = _msg(resposta)
        self.assertIn("Não foi possível substituir o banco agora", mensagem)
        self.assertIn(config_router.FRASE_NADA_IMPORTADO, mensagem)
        self.assertNotIn("outros computadores", mensagem)
        self._banco_atual_intacto()


class TestCopiaParaOPendrive(_Base):
    def test_a_mensagem_diz_que_levou_tambem_o_programa_e_o_roteiro(self):
        pendrive = self.pasta / "pendrive"
        pendrive.mkdir()
        pedido = SimpleNamespace(state=SimpleNamespace(usuario="Teste"))
        with mock.patch.object(config_router, "DATA_DIR", self.pasta / "dados_do_sistema"), \
                mock.patch.object(config_router, "get_connection", lambda: sqlite3.connect(self.banco)):
            resposta = config_router.copiar_backup_para_pasta(pedido, pasta=str(pendrive))

        mensagem = _msg(resposta)
        self.assertIn("Também foram colocados na pasta", mensagem)
        self.assertIn(backup_mod.NOME_DO_ROTEIRO, mensagem)
        self.assertIn("programa_locacao_", mensagem)
        self.assertTrue((pendrive / backup_mod.NOME_DO_ROTEIRO).is_file())
        zips = list(pendrive.glob("programa_locacao_*.zip"))
        self.assertEqual(len(zips), 1)
        with zipfile.ZipFile(zips[0]) as z:
            self.assertIn("locacao/run.py", z.namelist())
            self.assertIn("locacao/tools/restaurar_backup.py", z.namelist())             # o programa que vai no pendrive já traz a ferramenta de restaurar
        copias = list(pendrive.glob("*.db"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(backup_mod.conferir_selo(copias[0])[0], "confere")                # a cópia no pendrive tem o selo e ele foi conferido lá


if __name__ == "__main__":
    unittest.main()
