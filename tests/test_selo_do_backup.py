"""Testes: o selo de conferência dos backups, a leitura completa ao criar, a cópia para o pendrive (backup, programa e roteiro) e o backup ao fechar (app/backup.py). Avaliação de recuperação
de desastre de 21/10/2026 (REC-03, REC-04 e REC-06).

Antes, um backup só era conferido pela estrutura (PRAGMA integrity_check). Em 300 bytes trocados ao acaso, o sistema percebia 51%; em 15% o valor mudava sem aviso e em 21% a conferência dizia
"ok" mas o sistema dava erro ao ler o registro (UTF-8 inválido). Agora cada backup lê todas as tabelas inteiras ao ser criado e carrega, dentro dele, um selo (SHA-256 do conteúdo); quem usa o
backup depois confere o selo. O roteiro do dono (REC-04): um backup ao fechar o sistema e de 2 em 2 horas. REC-06: a cópia para o pendrive leva também o programa (ZIP) e o roteiro.

Roda sobre bancos SQLite em pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_selo_do_backup
"""
import random
import sqlite3
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
from tests.ajuda_backup import criar_banco, pasta_de_backups_de_teste, pasta_temporaria

RAIZ = Path(__file__).resolve().parent.parent


def _linhas(caminho):
    """Uma conta INDEPENDENTE do selo: as linhas de todas as tabelas (menos a linha do selo), ou "ilegivel" se algo não se deixa ler."""
    conn = sqlite3.connect(f"file:{Path(caminho).as_posix()}?immutable=1", uri=True)
    try:
        saida = {}
        for (tabela,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            consulta = f"SELECT * FROM [{tabela}]" + (" WHERE chave != 'selo_do_backup'" if tabela == "config" else "")
            saida[tabela] = [tuple(r) for r in conn.execute(consulta).fetchall()]
        return saida
    except sqlite3.Error:
        return "ilegivel"
    finally:
        conn.close()


class _Base(unittest.TestCase):
    def setUp(self):
        self.pasta = pasta_temporaria(self)
        self.banco = criar_banco(self.pasta / "locacao.db", clientes=300)
        self.backups = pasta_de_backups_de_teste(self, self.banco)

    def _backup(self, **kw):
        return backup_mod.criar_backup(**kw)

    def _posicao_viva(self, arquivo, trecho, valor):
        """Onde, no arquivo, está uma ocorrência de `trecho` cujo byte trocado por `valor` MUDA os dados de verdade. (O SQLite deixa restos de células antigas no espaço livre das páginas depois
        de dividi-las: trocar um byte ali não muda nada, e o selo tem razão em continuar confirmando.)"""
        dados = Path(arquivo).read_bytes()
        base = _linhas(arquivo)
        inicio = 0
        while True:
            onde = dados.find(trecho, inicio)
            self.assertGreaterEqual(onde, 0, "não achei uma ocorrência viva do texto")
            if _linhas(self._com_byte_trocado(arquivo, onde, valor, nome="sonda.db")) != base:
                return onde
            inicio = onde + 1

    def _com_byte_trocado(self, origem, onde, valor=None, nome="alterado.db"):
        dados = bytearray(Path(origem).read_bytes())
        dados[onde] = valor if valor is not None else (dados[onde] ^ 0x01)
        alvo = self.pasta / nome
        alvo.write_bytes(bytes(dados))
        return alvo


class TestOSelo(_Base):
    def test_um_backup_novo_traz_o_selo_e_ele_confere(self):
        arquivo = self._backup()
        self.assertEqual(backup_mod.conferir_selo(arquivo), ("confere", ""))
        conn = sqlite3.connect(arquivo)
        selo = conn.execute("SELECT valor FROM config WHERE chave=?", (backup_mod.CHAVE_DO_SELO,)).fetchone()[0]
        conn.close()
        self.assertRegex(selo, r"^sha256:[0-9a-f]{64}:\d+$")

    def test_o_backup_nao_deixa_arquivo_de_diario_e_pode_ser_aberto_so_para_ler(self):
        """O backup sai sem o modo WAL: abri-lo só para ler (pendrive protegido, outro programa) não cria -wal nem -shm ao lado dele."""
        conn = sqlite3.connect(self.banco)
        conn.execute("PRAGMA journal_mode=WAL")                 # o banco de verdade roda em WAL, e a cópia da API de backup herda esse modo
        conn.close()
        arquivo = self._backup()
        self.assertEqual(arquivo.read_bytes()[18:20], b"\x01\x01")
        self.assertEqual(sorted(p.name for p in arquivo.parent.iterdir()), [arquivo.name])
        conn = sqlite3.connect(f"file:{arquivo.as_posix()}?mode=ro", uri=True)
        conn.execute("SELECT COUNT(*) FROM clientes").fetchone()
        conn.close()
        self.assertEqual(sorted(p.name for p in arquivo.parent.iterdir()), [arquivo.name])

    def test_o_selo_nao_conta_a_propria_linha_e_um_selo_velho_no_banco_de_origem_nao_atrapalha(self):
        conn = sqlite3.connect(self.banco)
        conn.execute("INSERT INTO config (chave, valor) VALUES (?, 'sha256:velho:1')", (backup_mod.CHAVE_DO_SELO,))     # o banco restaurado de um backup traz o selo dele
        conn.commit()
        conn.close()
        arquivo = self._backup()
        self.assertEqual(backup_mod.conferir_selo(arquivo)[0], "confere")
        again = self.pasta / "de_novo.db"
        again.write_bytes(arquivo.read_bytes())
        backup_mod.selar_backup(again)                       # selar de novo dá o mesmo resultado: a linha do selo não entra na conta
        conn = sqlite3.connect(arquivo)
        um = conn.execute("SELECT valor FROM config WHERE chave=?", (backup_mod.CHAVE_DO_SELO,)).fetchone()[0]
        conn.close()
        conn = sqlite3.connect(again)
        dois = conn.execute("SELECT valor FROM config WHERE chave=?", (backup_mod.CHAVE_DO_SELO,)).fetchone()[0]
        conn.close()
        self.assertEqual(um, dois)

    def test_um_byte_trocado_dentro_de_um_texto_nao_confere_mesmo_com_a_estrutura_inteira(self):
        """O caso da avaliação: um CPF virou XPF e a conferência de estrutura disse ok."""
        arquivo = self._backup()
        onde = self._posicao_viva(arquivo, b"observacao longa e unica numero 150 ", ord("X"))
        alterado = self._com_byte_trocado(arquivo, onde, ord("X"))
        self.assertTrue(backup_mod.arquivo_integro(alterado))
        self.assertEqual(backup_mod.conferir_selo(alterado)[0], "nao_confere")

    def test_texto_que_deixou_de_ser_legivel_e_ilegivel_e_a_mensagem_nao_repete_o_dado(self):
        arquivo = self._backup()
        onde = self._posicao_viva(arquivo, b"observacao longa e unica numero 150 ", 0xFF)
        alterado = self._com_byte_trocado(arquivo, onde, 0xFF)
        self.assertTrue(backup_mod.arquivo_integro(alterado))
        situacao, detalhe = backup_mod.conferir_selo(alterado)
        self.assertEqual(situacao, "ilegivel")
        self.assertNotIn("observacao", detalhe)                # a mensagem do SQLite traz o texto do dado: não se repassa

    def test_backup_de_versao_antiga_nao_tem_selo(self):
        arquivo = self._backup()
        conn = sqlite3.connect(arquivo)
        conn.execute("DELETE FROM config WHERE chave=?", (backup_mod.CHAVE_DO_SELO,))
        conn.commit()
        conn.close()
        self.assertEqual(backup_mod.conferir_selo(arquivo), ("sem_selo", ""))

    def test_sem_selo_a_pedido(self):
        self.assertEqual(backup_mod.conferir_selo(self._backup(com_selo=False))[0], "sem_selo")

    def test_um_arquivo_que_nao_e_banco_e_ilegivel(self):
        lixo = self.pasta / "lixo.db"
        lixo.write_bytes(b"isto nao e um banco de dados " * 30)
        self.assertEqual(backup_mod.conferir_selo(lixo)[0], "ilegivel")

    def test_o_selo_pega_toda_troca_de_um_byte_que_muda_os_dados_e_nao_da_alarme_falso(self):
        """150 bytes trocados ao acaso, conferidos contra uma conta independente (as linhas de cada tabela): se os dados mudaram (ou não dá para ler), o selo tem de dizer; se não mudaram
        (o byte caiu em espaço livre), o selo tem de continuar confirmando."""
        arquivo = self._backup()
        base = _linhas(arquivo)
        acaso = random.Random(20261021)
        mudou = igual = 0
        for i in range(150):
            onde = acaso.randrange(len(arquivo.read_bytes()))
            alterado = self._com_byte_trocado(arquivo, onde, nome=f"flip_{i}.db")
            dados_mudaram = _linhas(alterado) != base
            if not backup_mod.arquivo_integro(alterado):
                continue                                       # a conferência de estrutura já pega: nem chega ao selo
            situacao = backup_mod.conferir_selo(alterado)[0]
            if dados_mudaram:
                mudou += 1
                self.assertIn(situacao, ("nao_confere", "ilegivel"), f"byte {onde}: os dados mudaram e o selo disse {situacao}")
            else:
                igual += 1
                self.assertEqual(situacao, "confere", f"byte {onde}: nada mudou nos dados e o selo disse {situacao}")
        self.assertGreater(mudou, 5)                           # a amostra tem de ter pego bytes de dados de verdade (senão o teste não prova nada)
        self.assertGreater(igual, 5)


class TestCriarBackupComLeituraCompleta(_Base):
    def test_uma_tabela_que_nao_pode_ser_lida_descarta_o_backup_e_nao_deixa_nada_na_pasta(self):
        with mock.patch.object(backup_mod, "selar_backup", side_effect=sqlite3.OperationalError("Could not decode to UTF-8 column 'nome'")):
            with self.assertRaises(backup_mod.BackupDanificado) as erro:
                self._backup()
        self.assertIn("leitura completa", str(erro.exception))
        self.assertEqual(sorted(p.name for p in self.backups.iterdir()), [])

    def test_o_banco_de_origem_nao_e_tocado_pelo_selo(self):
        antes = self.banco.read_bytes()
        self._backup()
        self.assertEqual(self.banco.read_bytes(), antes)

    def test_o_ultimo_backup_que_abre_pula_o_alterado(self):
        bom = self._backup(prefixo="antigo")
        mais_novo = self._backup(prefixo="novo")
        onde = self._posicao_viva(mais_novo, b"observacao longa e unica numero 7 ", ord("X"))
        mais_novo.write_bytes(self._com_byte_trocado(mais_novo, onde, ord("X")).read_bytes())
        import os
        os.utime(bom, (1_000_000_000, 1_000_000_000))
        os.utime(mais_novo, (2_000_000_000, 2_000_000_000))
        self.assertEqual(backup_mod.ultimo_backup_que_abre(), bom)

    def test_o_backup_que_existia_antes_do_selo_continua_valendo_para_o_ultimo_que_abre(self):
        sem_selo = self._backup(com_selo=False)
        self.assertEqual(backup_mod.ultimo_backup_que_abre(), sem_selo)


class TestCopiaParaOPendrive(_Base):
    def setUp(self):
        super().setUp()
        self.fora = pasta_temporaria(self)

    def test_a_copia_chega_inteira_e_com_o_selo(self):
        copia = backup_mod.copiar_para_pasta(self.fora)
        self.assertEqual(copia.parent, self.fora)
        self.assertEqual(backup_mod.conferir_selo(copia)[0], "confere")
        self.assertEqual(backup_mod.arquivo_integro(copia), True)

    def test_a_copia_que_chega_alterada_e_apagada_e_a_cadeia_avisa(self):
        original = backup_mod.shutil.copyfile
        sonda = self._backup(prefixo="sonda")             # o backup da cópia sai do mesmo banco: tem as páginas nos mesmos lugares
        onde = self._posicao_viva(sonda, b"observacao longa e unica numero 20 ", ord("X"))

        def copiar_com_defeito(origem, destino, *a, **k):
            resultado = original(origem, destino, *a, **k)
            dados = bytearray(Path(destino).read_bytes())
            dados[onde] = ord("X")                         # o pendrive trocou um byte dentro de um texto: tamanho e estrutura continuam certos
            Path(destino).write_bytes(bytes(dados))
            return resultado

        with mock.patch.object(backup_mod.shutil, "copyfile", copiar_com_defeito):
            with self.assertRaises(backup_mod.BackupDanificado) as erro:
                backup_mod.copiar_para_pasta(self.fora)
        self.assertIn("selo", str(erro.exception))
        self.assertEqual(sorted(p.name for p in self.fora.iterdir()), [])

    def test_o_programa_e_o_roteiro_vao_junto_e_o_zip_nao_repete_na_mesma_versao(self):
        copiados = backup_mod.copiar_extras_para_pasta(self.fora)
        zips = sorted(p.name for p in self.fora.glob("programa_locacao_*.zip"))
        self.assertEqual(len(zips), 1)
        self.assertIn(backup_mod.NOME_DO_ROTEIRO, copiados)
        self.assertIn(zips[0], copiados)
        self.assertTrue((self.fora / backup_mod.NOME_DO_ROTEIRO).is_file())
        self.assertEqual(backup_mod.copiar_extras_para_pasta(self.fora), [backup_mod.NOME_DO_ROTEIRO])      # o zip da mesma versão não é refeito; o roteiro é o mais novo, sempre
        self.assertEqual(sorted(p.name for p in self.fora.glob("*.parcial")), [])

    def test_o_zip_tem_o_que_faz_o_sistema_abrir_e_nao_tem_dados_nem_ambiente(self):
        backup_mod.copiar_extras_para_pasta(self.fora)
        with zipfile.ZipFile(next(self.fora.glob("programa_locacao_*.zip"))) as z:
            self.assertIsNone(z.testzip())
            nomes = z.namelist()
        for esperado in ("locacao/run.py", "locacao/README.md", "locacao/requirements-lock.txt", "locacao/COMO RECUPERAR.txt", "locacao/app/main.py",
                         "locacao/Ferramentas/Restaurar Backup.bat", "locacao/Ferramentas/Iniciar Sistema de Locacao.bat", "locacao/tools/restaurar_backup.py"):
            self.assertIn(esperado, nomes)
        for proibido in ("locacao/data/", "locacao/.venv/", "locacao/.git/", "locacao/tests/"):
            self.assertFalse(any(n.startswith(proibido) for n in nomes), proibido)
        self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in nomes))

    def test_o_zip_leva_so_o_programa_mesmo_quando_ha_dados_ambiente_e_git_ao_lado(self):
        base = pasta_temporaria(self) / "sistema"
        for arquivo in ("app/main.py", "app/__pycache__/main.cpython-313.pyc", "Ferramentas/Iniciar.bat", "tools/x.py", "run.py", "README.md", "data/locacao.db", "data/backups/b.db",
                        ".venv/Scripts/python.exe", ".git/config", "tests/test_a.py", "senhas.txt"):
            caminho = base / arquivo
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_bytes(b"x")
        with mock.patch.object(backup_mod, "BASE_DIR", base):
            backup_mod.copiar_extras_para_pasta(self.fora)
        with zipfile.ZipFile(next(self.fora.glob("programa_locacao_*.zip"))) as z:
            self.assertEqual(sorted(z.namelist()), ["locacao/Ferramentas/Iniciar.bat", "locacao/README.md", "locacao/app/main.py", "locacao/run.py", "locacao/tools/x.py"])

    def test_um_zip_que_nao_passa_na_conferencia_nao_vai_para_o_pendrive(self):
        with mock.patch.object(backup_mod.zipfile.ZipFile, "testzip", return_value="app/main.py"):
            copiados = backup_mod.copiar_extras_para_pasta(self.fora)
        self.assertEqual(copiados, [backup_mod.NOME_DO_ROTEIRO])
        self.assertEqual(sorted(p.name for p in self.fora.glob("*.zip*")), [])

    def test_falha_nos_extras_nunca_derruba_a_copia_do_backup(self):
        with mock.patch.object(backup_mod.zipfile, "ZipFile", side_effect=OSError("pendrive protegido")):
            self.assertEqual(backup_mod.copiar_extras_para_pasta(self.fora), [backup_mod.NOME_DO_ROTEIRO])
        self.assertEqual(sorted(p.name for p in self.fora.glob("*.zip*")), [])
        outro = pasta_temporaria(self)
        with mock.patch.object(backup_mod.shutil, "copyfile", side_effect=OSError("sem espaço")):
            copiados = backup_mod.copiar_extras_para_pasta(outro)             # o roteiro não coube, mas o programa vai e nada levanta erro
        self.assertNotIn(backup_mod.NOME_DO_ROTEIRO, copiados)
        self.assertFalse((outro / backup_mod.NOME_DO_ROTEIRO).exists())

    def test_o_roteiro_do_dono_existe_e_diz_o_que_importa(self):
        texto = (RAIZ / backup_mod.NOME_DO_ROTEIRO).read_text(encoding="utf-8-sig")
        for trecho in ("Restaurar Backup.bat", "locacao.db-wal", "locacao.db-shm", "Senha inicial gerada", "SIM", "programa_locacao", "Preparar Ambiente.bat", "Add python.exe to PATH",
                       "CASO 1", "CASO 2"):
            self.assertIn(trecho, texto)
        self.assertEqual((RAIZ / backup_mod.NOME_DO_ROTEIRO).read_bytes().count(b"\n"), (RAIZ / backup_mod.NOME_DO_ROTEIRO).read_bytes().count(b"\r\n"), "o roteiro abre no Bloco de Notas: fim de linha do Windows")


class TestBackupAoFechar(_Base):
    def test_o_intervalo_de_rotina_e_de_2_horas(self):
        self.assertEqual(backup_mod.INTERVALO_PERIODICO_HORAS, 2)

    def test_faz_um_backup_com_o_motivo_no_nome(self):
        self.assertTrue(backup_mod.backup_ao_fechar())
        (arquivo,) = self.backups.glob("*.db")
        self.assertIn("ao-fechar", arquivo.name)
        self.assertEqual(backup_mod.conferir_selo(arquivo)[0], "confere")

    def test_pula_se_acabou_de_ter_um_backup(self):
        self._backup()
        self.assertFalse(backup_mod.backup_ao_fechar())
        self.assertEqual(len(list(self.backups.glob("*.db"))), 1)

    def test_depois_de_alguns_minutos_faz_de_novo(self):
        import os
        antigo = self._backup()
        os.utime(antigo, (antigo.stat().st_mtime - 600, antigo.stat().st_mtime - 600))
        self.assertTrue(backup_mod.backup_ao_fechar())
        self.assertEqual(len(list(self.backups.glob("*.db"))), 2)

    def test_nunca_levanta_erro(self):
        with mock.patch.object(backup_mod, "criar_backup", side_effect=OSError("disco cheio")), self.assertLogs("locacao", level="ERROR") as registro:
            self.assertFalse(backup_mod.backup_ao_fechar())
        self.assertIn("Backup ao fechar o sistema falhou", registro.output[0])
        with mock.patch.object(backup_mod, "DB_PATH", self.pasta / "nao_existe.db"):
            self.assertFalse(backup_mod.backup_ao_fechar())

    def test_banco_muito_grande_faz_o_backup_do_fechamento_sem_o_selo(self):
        """O Windows dá uns 5 segundos ao fechar: acima do limite o backup do fechamento sai sem ler tudo (sem o selo), mas existe: melhor um backup sem selo do que nenhum."""
        with mock.patch.object(backup_mod, "LIMITE_DO_SELO_AO_FECHAR_BYTES", 1):
            self.assertTrue(backup_mod.backup_ao_fechar())
        (arquivo,) = self.backups.glob("*.db")
        self.assertEqual(backup_mod.conferir_selo(arquivo)[0], "sem_selo")


if __name__ == "__main__":
    unittest.main()
