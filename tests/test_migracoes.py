"""Migrações numeradas do banco (Fase 6, app/migracoes.py): o que roda uma vez só, fica registrado no `user_version` do arquivo e é tudo-ou-nada.

- a lista: números seguidos a partir da 5, com título e função; a última é a versão de um banco em dia;
- o executor: roda em ordem só o que falta, grava o número depois de cada uma, não repete, não toca em banco de versão mais nova;
- tudo-ou-nada: se uma migração falha no meio, o que ela já tinha gravado é desfeito, o número não avança e o erro sobe (o sistema não abre com o banco pela metade);
- ao abrir (ou importar um backup): o banco novo, o de antes das migrações numeradas e o de uma versão intermediária terminam na mesma versão e com o mesmo conteúdo, e abrir
  de novo não refaz nada.

Roda sobre bancos SQLite em memória ou em pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_migracoes
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import database as bd
from app import migracoes as mig
from app.migracoes import Migracao, VERSAO_DO_LEGADO, aplicar_migracoes


def _banco():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE anotacoes (id INTEGER PRIMARY KEY, texto TEXT)")
    conn.commit()
    return conn


def _versao(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


class TestALista(unittest.TestCase):
    def test_numeros_seguidos_a_partir_da_5_com_titulo_e_funcao(self):
        lista = mig.migracoes()
        self.assertEqual([m.numero for m in lista], list(range(VERSAO_DO_LEGADO + 1, VERSAO_DO_LEGADO + 1 + len(lista))))
        self.assertEqual(VERSAO_DO_LEGADO, 4)
        for m in lista:
            self.assertGreater(len(m.titulo), 20, m.numero)
            self.assertTrue(callable(m.funcao), m.numero)

    def test_a_versao_atual_e_a_ultima_migracao(self):
        self.assertEqual(mig.versao_atual(), mig.migracoes()[-1].numero)
        self.assertEqual(mig.versao_atual(), 10)

    def test_as_migracoes_ja_publicadas_nao_mudam_de_numero(self):
        """Se alguém reordenar ou renumerar, os bancos que já passaram por elas ficariam errados: estes cinco números e funções são fixos."""
        por_numero = {m.numero: m.funcao for m in mig.migracoes()}
        self.assertIs(por_numero[5], bd._tirar_cidade_repetida_do_endereco)
        self.assertIs(por_numero[6], bd._tirar_cep_de_dentro_do_endereco)
        self.assertIs(por_numero[7], bd._tirar_none_das_pendencias)
        self.assertIs(por_numero[8], bd._mandar_contratos_sem_itens_para_a_fila)
        self.assertIs(por_numero[9], bd._arrumar_dados_dos_acessorios)


class TestOExecutor(unittest.TestCase):
    def _lista(self, feitas):
        def gravar(texto):
            def f(conn):
                conn.execute("INSERT INTO anotacoes (texto) VALUES (?)", (texto,))
                feitas.append(texto)
            return f
        return [Migracao(5, "primeira migração de teste", gravar("a")), Migracao(6, "segunda migração de teste", gravar("b")), Migracao(7, "terceira migração de teste", gravar("c"))]

    def test_roda_em_ordem_e_grava_o_numero(self):
        conn, feitas = _banco(), []
        self.assertEqual(aplicar_migracoes(conn, self._lista(feitas)), [5, 6, 7])
        self.assertEqual(feitas, ["a", "b", "c"])
        self.assertEqual(_versao(conn), 7)
        self.assertEqual([r["texto"] for r in conn.execute("SELECT texto FROM anotacoes ORDER BY id")], ["a", "b", "c"])

    def test_so_roda_o_que_falta_e_nao_repete(self):
        conn, feitas = _banco(), []
        conn.execute("PRAGMA user_version = 5")
        self.assertEqual(aplicar_migracoes(conn, self._lista(feitas)), [6, 7])
        self.assertEqual(feitas, ["b", "c"])
        self.assertEqual(aplicar_migracoes(conn, self._lista(feitas)), [])                  # de novo: nada
        self.assertEqual(feitas, ["b", "c"])

    def test_banco_de_versao_mais_nova_nao_e_tocado(self):
        conn, feitas = _banco(), []
        conn.execute("PRAGMA user_version = 99")
        with self.assertLogs("locacao", "WARNING") as registro:
            self.assertEqual(aplicar_migracoes(conn, self._lista(feitas)), [])
        self.assertEqual((feitas, _versao(conn)), ([], 99))
        self.assertIn("mais nova", registro.output[0])

    def test_falha_no_meio_desfaz_o_que_a_migracao_fez_e_nao_avanca_o_numero(self):
        conn, feitas = _banco(), []

        def quebrada(c):
            c.execute("INSERT INTO anotacoes (texto) VALUES ('metade')")
            raise RuntimeError("deu erro no meio")

        lista = self._lista(feitas)
        lista[1] = Migracao(6, "migração que falha no meio", quebrada)
        with self.assertLogs("locacao", "ERROR") as registro, self.assertRaisesRegex(RuntimeError, "deu erro no meio"):
            aplicar_migracoes(conn, lista)
        self.assertEqual(_versao(conn), 5)                                                   # a 5 ficou feita; a 6 não avançou o número
        self.assertEqual([r["texto"] for r in conn.execute("SELECT texto FROM anotacoes")], ["a"])        # a "metade" da 6 foi desfeita
        self.assertEqual(feitas, ["a"])                                                      # a 7 nem chegou a rodar
        self.assertIn("6", registro.output[0])
        # consertada a migração, a próxima abertura continua de onde parou
        lista[1] = self._lista(feitas)[1]
        self.assertEqual(aplicar_migracoes(conn, lista), [6, 7])
        self.assertEqual(_versao(conn), 7)

    def test_falha_de_banco_dentro_da_migracao_tambem_desfaz(self):
        conn = _banco()

        def quebrada(c):
            c.execute("INSERT INTO anotacoes (texto) VALUES ('x')")
            c.execute("INSERT INTO tabela_que_nao_existe VALUES (1)")

        with self.assertLogs("locacao", "ERROR"), self.assertRaises(sqlite3.OperationalError):
            aplicar_migracoes(conn, [Migracao(5, "migração que erra a tabela", quebrada)])
        self.assertEqual((_versao(conn), conn.execute("SELECT COUNT(*) FROM anotacoes").fetchone()[0]), (0, 0))

    def test_aceita_uma_transacao_ja_aberta_pelo_chamador(self):
        conn, feitas = _banco(), []
        conn.execute("INSERT INTO anotacoes (texto) VALUES ('antes')")                       # abre uma transação (o Python abre uma ao gravar)
        self.assertTrue(conn.in_transaction)
        self.assertEqual(aplicar_migracoes(conn, self._lista(feitas)), [5, 6, 7])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM anotacoes").fetchone()[0], 4)


class TestAoAbrirOBanco(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)

    def _dados(self, caminho):
        conn = sqlite3.connect(caminho)
        try:
            # (a marca da conferência dos contratos não é de migração: guarda a versão do sistema que a fez, e só o início normal a grava)
            linhas = [tuple(conn.execute("SELECT chave, valor FROM config WHERE chave <> ? ORDER BY chave", (bd.CHAVE_CONFERENCIA_DOS_CONTRATOS,)).fetchall())]
            linhas.append(tuple(conn.execute("SELECT id, nome, endereco, cidade, cep FROM clientes ORDER BY id").fetchall()))
            linhas.append(tuple(conn.execute("SELECT entidade_tipo, entidade_id, motivo, detalhes FROM revisao_pendente ORDER BY id").fetchall()))
            return linhas, conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()

    def _banco_antigo(self, nome, versao):
        """Um banco já no esquema de hoje, mas sem as marcas das migrações e com os defeitos que elas consertam (como um backup de antes delas)."""
        caminho = Path(self._tmp.name) / nome
        bd.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        conn.execute("DELETE FROM config WHERE chave LIKE 'migracao_%'")
        conn.execute("INSERT INTO clientes (nome, origem, endereco, cidade) VALUES ('Maria', 'migrado', 'Rua A, 10, Centro, Campinas', 'Campinas')")
        conn.execute("INSERT INTO clientes (nome, origem, endereco) VALUES ('José', 'migrado', 'Rua B, 20, Campinas, SP, CEP: 13.015-000')")
        conn.execute("INSERT INTO locacoes (origem, numero_original, data_evento) VALUES ('migrado', 'Contrato 1', '2020-01-01')")           # contrato migrado sem nenhum item
        conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('cliente', 1, 'x', 'prefixo do número não reconhecido: None')")
        conn.execute(f"PRAGMA user_version = {versao}")
        conn.commit()
        conn.close()
        return caminho

    def test_um_banco_de_antes_das_migracoes_numeradas_vira_o_da_ultima_versao_com_os_mesmos_ajustes_de_sempre(self):
        caminho = self._banco_antigo("antigo.db", VERSAO_DO_LEGADO)
        bd.atualizar_esquema_do_arquivo(caminho)
        (config, clientes, pendencias), versao = self._dados(caminho)
        self.assertEqual(versao, mig.versao_atual())
        self.assertEqual({c for c, _ in config}, {"migracao_cep_fora_do_endereco", "migracao_cidade_fora_do_endereco", "migracao_none_nas_pendencias", "migracao_sem_itens_na_fila"})
        self.assertEqual(clientes[0][2:], ("Rua A, 10, Centro", "Campinas", None))                    # a cidade saiu do fim do endereço
        self.assertEqual((clientes[1][2], clientes[1][4]), ("Rua B, 20, Campinas, SP", "13015-000"))     # o CEP saiu do endereço e foi para o campo
        self.assertIn("prefixo do número não reconhecido: (em branco)", [p[3] for p in pendencias])
        self.assertIn("Contrato migrado sem nenhum item", [p[2] for p in pendencias])

    def test_um_banco_numa_versao_do_meio_so_roda_o_que_falta(self):
        caminho = self._banco_antigo("meio.db", 6)
        feitas = []
        for nome in ("_tirar_cidade_repetida_do_endereco", "_tirar_cep_de_dentro_do_endereco", "_tirar_none_das_pendencias", "_mandar_contratos_sem_itens_para_a_fila"):
            original = getattr(bd, nome)
            self.enterContext(mock.patch.object(bd, nome, side_effect=lambda conn, n=nome, o=original: (feitas.append(n), o(conn))))
        bd.atualizar_esquema_do_arquivo(caminho)
        self.assertEqual(feitas, ["_tirar_none_das_pendencias", "_mandar_contratos_sem_itens_para_a_fila"])         # só a 7 e a 8
        self.assertEqual(self._dados(caminho)[1], mig.versao_atual())

    def test_abrir_de_novo_nao_refaz_nada_e_nao_muda_nada(self):
        caminho = self._banco_antigo("duas.db", VERSAO_DO_LEGADO)
        bd.atualizar_esquema_do_arquivo(caminho)
        depois_da_primeira = self._dados(caminho)
        chamadas = []
        for nome in ("_tirar_cidade_repetida_do_endereco", "_tirar_cep_de_dentro_do_endereco", "_tirar_none_das_pendencias", "_mandar_contratos_sem_itens_para_a_fila"):
            self.enterContext(mock.patch.object(bd, nome, side_effect=lambda conn, n=nome: chamadas.append(n)))
        bd.atualizar_esquema_do_arquivo(caminho)
        self.assertEqual(chamadas, [])                                                       # nenhuma migração rodou de novo
        self.assertEqual(self._dados(caminho), depois_da_primeira)

    def test_um_banco_novo_termina_na_ultima_versao(self):
        caminho = Path(self._tmp.name) / "novo.db"
        bd.atualizar_esquema_do_arquivo(caminho)
        self.assertEqual(self._dados(caminho)[1], mig.versao_atual())

    def test_o_resultado_e_o_mesmo_de_quando_os_ajustes_rodavam_em_toda_abertura(self):
        """Antes, os ajustes eram chamados em toda abertura, na ordem 5, 6, 7, 8, 9 e 10 (os quatro primeiros, cada um com a sua marca na tabela config). Chamá-los assim sobre um banco igual dá o mesmo."""
        a = self._banco_antigo("com_executor.db", VERSAO_DO_LEGADO)
        b = self._banco_antigo("como_antes.db", VERSAO_DO_LEGADO)
        bd.atualizar_esquema_do_arquivo(a)
        conn = sqlite3.connect(b)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA user_version = 10")                                             # o número que o executor já gravaria; os ajustes, chamados na mão como antes
        for passo in (bd._tirar_cidade_repetida_do_endereco, bd._tirar_cep_de_dentro_do_endereco, bd._tirar_none_das_pendencias, bd._mandar_contratos_sem_itens_para_a_fila,
                      bd._arrumar_dados_dos_acessorios, bd._ligar_devolucoes_ao_contrato):
            passo(conn)
        conn.commit()
        conn.close()
        self.assertEqual(self._dados(a), self._dados(b))


class TestMigracao9DosAcessorios(unittest.TestCase):
    """A 9 deixa os acessórios (equipamentos 'venda', de preço único) sem preço de locação, sem tipo de cobrança e sem quantidade total."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.caminho = Path(self._tmp.name) / "acessorios.db"
        bd.atualizar_esquema_do_arquivo(self.caminho)
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, quantidade_total) "
                     "VALUES ('Broca trocada', 'venda', 'pacote_periodo', 0.0, 0.0, 0.0, 0.0, 18.0, 1)")
        conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_venda) VALUES ('Ponteira limpa', 'venda', 25.0)")
        conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria, preco_semana, preco_quinzena, preco_mes, quantidade_total) "
                     "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 130.0, 270.0, 340.0, 430.0, 3)")
        conn.execute("PRAGMA user_version = 8")
        conn.commit()
        conn.close()

    def _equipamento(self, nome):
        conn = sqlite3.connect(self.caminho)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM equipamentos WHERE nome=?", (nome,)).fetchone())
        finally:
            conn.close()

    def test_deixa_os_acessorios_iguais_e_nao_mexe_no_preco_de_venda_nem_nos_de_locacao(self):
        bd.atualizar_esquema_do_arquivo(self.caminho)
        broca = self._equipamento("Broca trocada")
        for coluna in ("tipo_precificacao", "preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "quantidade_total"):
            self.assertIsNone(broca[coluna], coluna)
        self.assertEqual(broca["preco_venda"], 18.0)
        self.assertEqual(self._equipamento("Ponteira limpa")["preco_venda"], 25.0)
        roçadeira = self._equipamento("Roçadeira")
        self.assertEqual((roçadeira["tipo_precificacao"], roçadeira["preco_diaria"], roçadeira["preco_mes"], roçadeira["quantidade_total"]), ("pacote_periodo", 130.0, 430.0, 3))
        conn = sqlite3.connect(self.caminho)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], mig.versao_atual())
        conn.close()

    def test_rodar_de_novo_nao_muda_nada(self):
        bd.atualizar_esquema_do_arquivo(self.caminho)
        antes = [self._equipamento(n) for n in ("Broca trocada", "Ponteira limpa", "Roçadeira")]
        conn = sqlite3.connect(self.caminho)
        conn.row_factory = sqlite3.Row
        bd._arrumar_dados_dos_acessorios(conn)
        conn.commit()
        conn.close()
        self.assertEqual(antes, [self._equipamento(n) for n in ("Broca trocada", "Ponteira limpa", "Roçadeira")])


if __name__ == "__main__":
    unittest.main()
