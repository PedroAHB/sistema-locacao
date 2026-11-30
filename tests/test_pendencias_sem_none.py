"""Testes do passo D.1 do teste de volume (30/09/2026): a Fila de revisão sem a palavra "None".

A migração da planilha montava o detalhe da pendência com {valor!r}, e um valor vazio virava a palavra técnica None: 10 das 114
linhas de revisao_pendente (todas ainda abertas) terminavam em ": None" ("prefixo do número não reconhecido: None", "data
ilegível/implausível no original: None") e apareciam assim na tela inicial e em Pendências. Agora:

- o texto é montado por detalhe_da_pendencia_da_locacao (app/utils/), que escreve "(em branco)" no lugar de um valor vazio e
  continua escrevendo entre aspas o que tem texto;
- uma correção única (chave "migracao_none_nas_pendencias" na tabela config, mesmo padrão das outras correções de dados antigos)
  troca ": None" por ": (em branco)" nos textos já gravados, só nos detalhes e só quando o None termina a palavra;
- resolver_pendencia_da_locacao continua reconhecendo cada parte pelo começo, então resolver a data ou o prefixo funciona como antes.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import CHAVE_NONE_NAS_PENDENCIAS, SCHEMA_PATH, _tirar_none_das_pendencias
from app.utils import (
    EM_BRANCO, PENDENCIA_DATA, PENDENCIA_PREFIXO, detalhe_da_pendencia_da_locacao, resolver_pendencia_da_locacao, valor_do_original,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class TestTextoDaMigracao(unittest.TestCase):
    def test_valor_vazio_vira_em_branco_e_texto_continua_entre_aspas(self):
        self.assertEqual(valor_do_original(None), "(em branco)")
        self.assertEqual(valor_do_original(""), "(em branco)")
        self.assertEqual(valor_do_original("   "), "(em branco)")
        self.assertEqual(valor_do_original("XYZ-12"), "'XYZ-12'")
        self.assertEqual(valor_do_original(2026), "2026")
        self.assertEqual(EM_BRANCO, "(em branco)")

    def test_prefixo_nao_reconhecido_sem_numero(self):
        texto = detalhe_da_pendencia_da_locacao(False, "2026-01-10", 7, "pendente", None)
        self.assertEqual(texto, "prefixo do número não reconhecido: (em branco)")

    def test_data_ilegivel_sem_valor(self):
        texto = detalhe_da_pendencia_da_locacao(True, None, 7, "contrato", "C-100")
        self.assertEqual(texto, "data ilegível/implausível no original: (em branco)")

    def test_os_tres_problemas_juntos_como_na_linha_114_do_banco_real(self):
        texto = detalhe_da_pendencia_da_locacao(True, None, None, "pendente", None)
        self.assertEqual(texto, "data ilegível/implausível no original: (em branco); cliente não identificado; "
                                "prefixo do número não reconhecido: (em branco)")

    def test_com_valor_a_aspa_de_sempre_fica(self):
        texto = detalhe_da_pendencia_da_locacao(True, "31/02/2026", None, "pendente", "ABC 55")
        self.assertEqual(texto, "data ilegível/implausível no original: '31/02/2026'; cliente não identificado; "
                                "prefixo do número não reconhecido: 'ABC 55'")

    def test_nunca_sai_a_palavra_none(self):
        for data_p, data, cli, tipo, contrato in ((True, None, None, "pendente", None), (False, None, 1, "pendente", None),
                                                   (True, None, 1, "contrato", None), (True, "", None, "pendente", "")):
            self.assertNotIn("None", detalhe_da_pendencia_da_locacao(data_p, data, cli, tipo, contrato))

    def test_sem_nenhum_problema_o_texto_e_vazio(self):
        self.assertEqual(detalhe_da_pendencia_da_locacao(False, "2026-01-10", 1, "contrato", "C-1"), "")

    def test_os_textos_continuam_comecando_pelas_constantes_que_a_tela_reconhece(self):
        self.assertTrue(detalhe_da_pendencia_da_locacao(True, None, 1, "contrato", "C").startswith(PENDENCIA_DATA))
        self.assertTrue(detalhe_da_pendencia_da_locacao(False, "x", 1, "pendente", None).startswith(PENDENCIA_PREFIXO))


class TestCorrecaoUnica(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _pendencia(self, detalhes, resolvido=0, entidade="locacao", entidade_id=1):
        return self.conn.execute(
            "INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes, resolvido) VALUES (?, ?, 'Locação migrada com pendência', ?, ?)",
            (entidade, entidade_id, detalhes, resolvido)).lastrowid

    def _detalhes(self, id_):
        return self.conn.execute("SELECT detalhes FROM revisao_pendente WHERE id=?", (id_,)).fetchone()[0]

    def test_troca_os_textos_que_existem_no_banco_real(self):
        a = self._pendencia("prefixo do número não reconhecido: None")
        b = self._pendencia("data ilegível/implausível no original: None")
        c = self._pendencia("data ilegível/implausível no original: None; cliente não identificado; prefixo do número não reconhecido: None")
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self._detalhes(a), "prefixo do número não reconhecido: (em branco)")
        self.assertEqual(self._detalhes(b), "data ilegível/implausível no original: (em branco)")
        self.assertEqual(self._detalhes(c), "data ilegível/implausível no original: (em branco); cliente não identificado; "
                                            "prefixo do número não reconhecido: (em branco)")

    def test_troca_so_o_none_que_termina_a_palavra_mesmo_com_outro_texto_parecido_na_mesma_linha(self):
        a = self._pendencia("prefixo do número não reconhecido: None; nota: Nonexistente")
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self._detalhes(a), "prefixo do número não reconhecido: (em branco); nota: Nonexistente")

    def test_nao_mexe_em_mais_nada(self):
        antes = {
            "texto com valor": self._pendencia("prefixo do número não reconhecido: 'ABC 55'"),
            "cliente": self._pendencia('"João da Silva" (3x); "J. Silva" (1x)', entidade="cliente"),
            "palavra que so comeca com None": self._pendencia("contrato: Nonexistente no cadastro"),
            "None no meio de palavra": self._pendencia("contrato ANone-1 e Nonexistente"),
            "sem nada": self._pendencia(""),
        }
        textos = {k: self._detalhes(v) for k, v in antes.items()}
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual({k: self._detalhes(v) for k, v in antes.items()}, textos)

    def test_so_mexe_na_coluna_detalhes_e_no_texto(self):
        a = self._pendencia("prefixo do número não reconhecido: None", resolvido=0, entidade_id=42)
        antes = dict(self.conn.execute("SELECT * FROM revisao_pendente WHERE id=?", (a,)).fetchone())
        _tirar_none_das_pendencias(self.conn)
        depois = dict(self.conn.execute("SELECT * FROM revisao_pendente WHERE id=?", (a,)).fetchone())
        diferentes = {k for k in antes if antes[k] != depois[k]}
        self.assertEqual(diferentes, {"detalhes"})

    def test_a_pendencia_ja_resolvida_tambem_ganha_o_texto_certo_sem_mudar_a_situacao(self):
        a = self._pendencia("prefixo do número não reconhecido: None", resolvido=1)
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self._detalhes(a), "prefixo do número não reconhecido: (em branco)")
        self.assertEqual(self.conn.execute("SELECT resolvido FROM revisao_pendente WHERE id=?", (a,)).fetchone()[0], 1)

    def test_roda_uma_unica_vez(self):
        a = self._pendencia("prefixo do número não reconhecido: None")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_NONE_NAS_PENDENCIAS,)).fetchone())
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_NONE_NAS_PENDENCIAS,)).fetchone()[0], "1")
        # um None que aparecesse depois da correção (por exemplo, uma pendência nova) não é mexido: a chave já diz "já fiz"
        b = self._pendencia("prefixo do número não reconhecido: None")
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self._detalhes(a), "prefixo do número não reconhecido: (em branco)")
        self.assertEqual(self._detalhes(b), "prefixo do número não reconhecido: None")

    def test_banco_sem_nenhuma_pendencia_so_marca_a_chave(self):
        _tirar_none_das_pendencias(self.conn)
        _tirar_none_das_pendencias(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM config WHERE chave=?", (CHAVE_NONE_NAS_PENDENCIAS,)).fetchone()[0], 1)

    def test_banco_antigo_sem_a_tabela_de_pendencias_nao_da_erro(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE config (chave TEXT PRIMARY KEY, valor TEXT)")
        _tirar_none_das_pendencias(conn)          # sem revisao_pendente: não faz nada
        self.assertIsNone(conn.execute("SELECT 1 FROM config").fetchone())


class TestResolverContinuaFuncionando(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.loc = self.conn.execute("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES ('X-1', 'migrado', '2026-01-01')").lastrowid

    def _pendencia(self, detalhes):
        return self.conn.execute(
            "INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('locacao', ?, 'Locação migrada com pendência', ?)",
            (self.loc, detalhes)).lastrowid

    def test_resolver_a_data_tira_so_a_parte_da_data(self):
        p = self._pendencia(detalhe_da_pendencia_da_locacao(True, None, None, "pendente", None))
        resolver_pendencia_da_locacao(self.conn, self.loc, PENDENCIA_DATA)
        linha = self.conn.execute("SELECT detalhes, resolvido FROM revisao_pendente WHERE id=?", (p,)).fetchone()
        self.assertEqual(linha["detalhes"], "cliente não identificado; prefixo do número não reconhecido: (em branco)")
        self.assertEqual(linha["resolvido"], 0)

    def test_resolver_a_unica_parte_fecha_a_pendencia(self):
        p = self._pendencia(detalhe_da_pendencia_da_locacao(True, None, 1, "contrato", "C-1"))
        resolver_pendencia_da_locacao(self.conn, self.loc, PENDENCIA_DATA)
        self.assertEqual(self.conn.execute("SELECT resolvido FROM revisao_pendente WHERE id=?", (p,)).fetchone()[0], 1)

    def test_texto_ja_corrigido_pela_migracao_antiga_tambem_e_reconhecido(self):
        p = self._pendencia("data ilegível/implausível no original: (em branco); cliente não identificado")
        resolver_pendencia_da_locacao(self.conn, self.loc, PENDENCIA_DATA)
        self.assertEqual(self.conn.execute("SELECT detalhes FROM revisao_pendente WHERE id=?", (p,)).fetchone()[0], "cliente não identificado")


class TestLigacoes(unittest.TestCase):
    def test_a_importacao_usa_o_texto_novo_e_nao_monta_o_detalhe_com_repr(self):
        fonte = (Path(__file__).resolve().parent.parent / "app" / "importacao.py").read_text(encoding="utf-8")
        self.assertIn("detalhe_da_pendencia_da_locacao(", fonte)
        self.assertNotIn("!r}", fonte)

    def test_abrir_o_sistema_sobre_um_banco_antigo_aplica_a_correcao(self):
        import os
        import tempfile
        from unittest import mock

        import app.database as database_mod
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "antigo.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))      # um banco de antes da correção: sem a chave
            conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES "
                         "('locacao', 1, 'Locação migrada com pendência', 'prefixo do número não reconhecido: None')")
            conn.commit()
            conn.close()
            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            try:
                self.assertEqual(conn.execute("SELECT detalhes FROM revisao_pendente").fetchone()[0], "prefixo do número não reconhecido: (em branco)")
                self.assertEqual(conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_NONE_NAS_PENDENCIAS,)).fetchone()[0], "1")
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
