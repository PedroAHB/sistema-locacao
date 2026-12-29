"""Teste do PASSO A.4 da auditoria completa: "Exportar Backup" (app/routers/config.py: exportar_banco) cria um
backup NOVO na hora e entrega esse arquivo.

Antes, o botão entregava o último backup que já existia na pasta (o automático, de até algumas horas
antes): quem lançava um contrato, exportava e levava o arquivo a outro computador perdia o que foi
lançado depois daquele backup. Agora o arquivo baixado contém tudo até o clique.

- o arquivo entregue tem o que foi gravado ATÉ o clique (e o backup antigo, não);
- não é o backup que já existia, tem "exportacao" no nome e fica na lista de backups;
- funciona sem nenhum backup anterior e com o banco em modo WAL (escritas ainda só no arquivo -wal);
- o texto do ícone "?" de config.html diz que o arquivo contém tudo até o clique.

Roda sobre um banco SQLite criado numa pasta temporária a partir de app/schema.sql — nunca toca o banco real
(não importa app.main).

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
from app.database import SCHEMA_PATH
from app.routers import config as config_router

TEMPLATE_CONFIG = Path(__file__).resolve().parent.parent / "app" / "templates" / "config.html"


def _nomes_de_clientes(caminho):
    conn = sqlite3.connect(caminho)
    try:
        return sorted(r[0] for r in conn.execute("SELECT nome FROM clientes"))
    finally:
        conn.close()


class TestExportarCriaBackupNovo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.pasta = Path(self._tmp.name)
        self.banco = self.pasta / "locacao.db"
        self.backups = self.pasta / "backups"
        conn = sqlite3.connect(self.banco)
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
        conn.close()
        for alvo, valor in (("DB_PATH", self.banco), ("BACKUP_DIR", self.backups)):
            patcher = mock.patch.object(backup_mod, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _cliente(self, nome):
        conn = sqlite3.connect(self.banco)
        conn.execute("INSERT INTO clientes (nome, nome_original) VALUES (?, ?)", (nome, nome))
        conn.commit()
        conn.close()

    def _exportar(self):
        """(o arquivo como a pessoa o recebe, o backup que ficou na lista)"""
        antes = set(self.backups.glob("*.db"))
        resposta = config_router.exportar_banco()
        baixado = self.pasta / f"baixado_{len(list(self.pasta.glob('baixado_*')))}.db"
        baixado.write_bytes(resposta.body)
        novos = set(self.backups.glob("*.db")) - antes
        na_lista = novos.pop() if novos else max(antes)          # duas exportações no mesmo segundo têm o mesmo nome
        self.assertIn(na_lista.name, resposta.headers["content-disposition"])
        return baixado, na_lista

    def test_o_arquivo_baixado_tem_o_que_foi_gravado_ate_o_clique(self):
        self._cliente("Lançado antes do backup automático")
        antigo = backup_mod.criar_backup()  # o backup automático, feito horas antes
        self._cliente("Lançado depois do backup automático")

        exportado, _ = self._exportar()

        self.assertEqual(
            _nomes_de_clientes(exportado),
            ["Lançado antes do backup automático", "Lançado depois do backup automático"],
        )
        # o backup antigo continua como era: só a exportação enxerga o lançamento novo
        self.assertEqual(_nomes_de_clientes(antigo), ["Lançado antes do backup automático"])

    def test_nao_entrega_o_backup_que_ja_existia(self):
        self._cliente("Cliente")
        antigo = backup_mod.criar_backup()

        _, na_lista = self._exportar()

        self.assertNotEqual(na_lista, antigo)
        self.assertTrue(antigo.exists(), "o backup que já existia não deve ser apagado nem substituído")

    def test_o_nome_diz_que_e_uma_exportacao_e_a_copia_fica_na_lista_de_backups(self):
        self._cliente("Cliente")

        _, na_lista = self._exportar()

        self.assertIn("exportacao", na_lista.name)
        self.assertEqual(_nomes_de_clientes(na_lista), ["Cliente"])

    def test_exporta_mesmo_sem_nenhum_backup_anterior(self):
        self._cliente("Único cliente")
        self.assertFalse(self.backups.exists() and list(self.backups.glob("*.db")))

        exportado, _ = self._exportar()

        self.assertEqual(_nomes_de_clientes(exportado), ["Único cliente"])

    def test_inclui_escritas_que_ainda_estao_so_no_arquivo_wal(self):
        # o sistema roda em modo WAL: o que acabou de ser gravado pode estar só no arquivo -wal, e uma cópia
        # simples do arquivo do banco sairia sem isso. O backup pela API do SQLite (criar_backup) leva tudo.
        aberta = sqlite3.connect(self.banco)
        self.addCleanup(aberta.close)
        aberta.execute("PRAGMA journal_mode=WAL")
        aberta.execute("INSERT INTO clientes (nome, nome_original) VALUES ('Só no WAL', 'Só no WAL')")
        aberta.commit()

        exportado, _ = self._exportar()

        self.assertEqual(_nomes_de_clientes(exportado), ["Só no WAL"])

    def test_cada_exportacao_reflete_o_momento_do_clique(self):
        self._cliente("Primeiro")
        primeiro, _ = self._exportar()
        self._cliente("Segundo")

        segundo, _ = self._exportar()

        self.assertEqual(_nomes_de_clientes(segundo), ["Primeiro", "Segundo"])
        # a exportação anterior continua a foto do momento dela
        self.assertEqual(_nomes_de_clientes(primeiro), ["Primeiro"])


class TestRotaETexto(unittest.TestCase):
    def test_a_rota_post_config_exportar_chama_exportar_banco(self):
        rotas = [r for r in config_router.router.routes if r.path == "/config/exportar"]
        self.assertEqual(len(rotas), 1)
        self.assertEqual(rotas[0].methods, {"POST"})
        self.assertIs(rotas[0].endpoint, config_router.exportar_banco)

    def test_a_exportacao_nao_usa_mais_o_backup_mais_recente_da_lista(self):
        fonte = Path(config_router.__file__).read_text(encoding="utf-8")
        corpo = fonte.split("def exportar_banco", 1)[1].split("@router", 1)[0]
        self.assertIn('criar_backup(prefixo="exportacao")', corpo)
        self.assertNotIn("existentes", corpo)
        self.assertNotIn("glob", corpo)

    def test_o_icone_de_ajuda_diz_que_o_arquivo_contem_tudo_ate_o_clique(self):
        html = TEMPLATE_CONFIG.read_text(encoding="utf-8")
        m = re.search(r'\{% call ajuda\("ajuda-exportar-backup", "Exportar Backup"\) %\}(.*?)\{% endcall %\}', html, re.S)
        self.assertIsNotNone(m, "falta o ícone de ajuda do Exportar Backup")
        texto = " ".join(m.group(1).split())
        self.assertIn("tudo o que foi lançado até o clique", texto)
        self.assertIn("cria uma cópia nova na hora", texto)
        self.assertNotIn("backup mais recente", texto)  # o comportamento antigo


if __name__ == "__main__":
    unittest.main()
