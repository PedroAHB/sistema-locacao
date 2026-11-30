"""Testes: índices e gatilhos do banco (ACH-16) e contratos migrados sem itens na Fila de revisão (ACH-23).

Achados da auditoria de 05/10/2026:
- ACH-16: 12 tabelas guardavam valores e quantidades sem trava de "maior ou igual a zero" (só o código impedia negativos), 9 chaves estrangeiras não tinham
  índice e o esquema do banco em uso aceitava o que o novo recusa ("perda", "vencido", período inválido). Decisão do usuário: índices + GATILHOS, sem reconstruir
  tabelas: o banco recusa valor ou quantidade negativa e os status/períodos que o esquema novo não aceita, só para o que entra ou muda DEPOIS (linhas antigas
  ficam como estão); banco novo e banco em uso ficam iguais; user_version vira 4 (depois, as migrações numeradas de app/migracoes.py o levam à última versão).
- ACH-23: os contratos migrados que têm cliente, número e data mas nenhum item ganham uma pendência "Contrato migrado sem nenhum item" na Fila (uma vez só,
  sem apagar nem mudar valor); o contrato totalmente vazio, que já está na Fila, não muda. Na migração da planilha, contrato sem material também vai para a Fila.

Roda sobre bancos SQLite em memória ou em pastas temporárias; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_banco_indices_gatilhos_e_fila
"""
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import openpyxl

import app.database as database_mod
from app.database import SCHEMA_PATH, _mandar_contratos_sem_itens_para_a_fila, CHAVE_SEM_ITENS_NA_FILA, MOTIVO_SEM_ITENS
from app import migracoes as migracoes_mod
from app.importacao import importar, ler_planilha

SCHEMA = SCHEMA_PATH.read_text(encoding="utf-8")
MARCA_DA_FASE_4 = "-- Travas do banco e índices (Fase 4 da auditoria"

NAO_NEGATIVOS = {
    "contas_receber": ["valor", "valor_pago"], "contas_pagar": ["valor", "valor_pago"], "movimentacoes": ["valor"],
    "equipamento_preco_historico": ["preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda"],
    "equipamentos": ["preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda", "valor_aquisicao", "quantidade_total"],
    "locacao_itens": ["quantidade", "valor_unitario", "valor_calculado"], "locacao_renovacoes": ["valor"],
    "locacoes": ["valor_total", "valor_original", "desconto", "acrescimo", "frete"],
    "relatorio_movimentacoes": ["quantidade_substituta", "valor_calculado"], "relatorios_devolucao": ["valor_pago", "valor_manual"],
    "manutencao_os": ["quantidade", "horimetro_abertura", "horimetro_conclusao"],
    "manutencao_planos": ["intervalo_horas", "intervalo_meses", "intervalo_dias_campo", "aviso_horas", "aviso_dias", "base_horimetro"],
}
INDICES = ["idx_preco_historico_equipamento", "idx_locacao_itens_troca_item_original", "idx_locacao_itens_troca_relatorio", "idx_movimentacoes_conta_pagar",
           "idx_movimentacoes_conta_receber", "idx_relatorio_mov_substituto", "idx_horimetro_leituras_os", "idx_manutencao_os_fornecedor", "idx_manutencao_os_relatorio"]


def banco_novo():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA foreign_keys = OFF")          # (cada teste monta só a linha da tabela que está testando)
    return conn


# colunas de texto com lista de valores permitidos (CHECK) que a linha mínima precisa acertar
VALORES_VALIDOS = {"movimentacoes": {"tipo": "entrada"}, "manutencao_os": {"tipo": "corretiva"}, "locacao_renovacoes": {"periodo": "diaria"}}


def _linha_minima(conn, tabela, **valores):
    """INSERT com o mínimo que a tabela exige (colunas NOT NULL sem valor padrão recebem um valor qualquer), mais `valores`. Sem checar chave estrangeira."""
    dados = {}
    for col in conn.execute(f'PRAGMA table_info("{tabela}")').fetchall():
        if col["notnull"] and col["dflt_value"] is None and not col["pk"]:
            dados[col["name"]] = "x" if "TEXT" in (col["type"] or "").upper() else 1
    dados.update(VALORES_VALIDOS.get(tabela, {}))
    dados.update(valores)
    return conn.execute(f'INSERT INTO "{tabela}" ({", ".join(dados)}) VALUES ({", ".join("?" * len(dados))})', list(dados.values())).lastrowid


class TestIndices(unittest.TestCase):
    def test_as_nove_chaves_ganharam_indice(self):
        conn = banco_novo()
        existentes = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        for nome in INDICES:
            self.assertIn(nome, existentes)

    def test_cada_indice_fica_na_coluna_certa(self):
        conn = banco_novo()
        esperado = {"idx_movimentacoes_conta_receber": ("movimentacoes", "conta_receber_id"), "idx_locacao_itens_troca_relatorio": ("locacao_itens", "troca_relatorio_id"),
                    "idx_manutencao_os_relatorio": ("manutencao_os", "relatorio_id")}
        for nome, (tabela, coluna) in esperado.items():
            self.assertEqual(conn.execute("SELECT tbl_name FROM sqlite_master WHERE name=?", (nome,)).fetchone()[0], tabela)
            self.assertEqual([r["name"] for r in conn.execute(f'PRAGMA index_info("{nome}")')], [coluna])

    def test_o_esquema_pode_rodar_de_novo_sem_erro(self):
        conn = banco_novo()
        n = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        conn.executescript(SCHEMA)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], n)


class TestGatilhosDeValorNegativo(unittest.TestCase):
    def test_todo_valor_negativo_e_recusado_na_gravacao_e_na_correcao(self):
        for tabela, colunas in NAO_NEGATIVOS.items():
            for coluna in colunas:
                with self.subTest(tabela=tabela, coluna=coluna):
                    conn = banco_novo()
                    with self.assertRaises(sqlite3.IntegrityError) as ctx:
                        _linha_minima(conn, tabela, **{coluna: -1})
                    self.assertIn("negativ", str(ctx.exception))
                    rowid = _linha_minima(conn, tabela, **{coluna: 1})                       # uma linha boa...
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(f'UPDATE "{tabela}" SET "{coluna}"=-5 WHERE rowid=?', (rowid,))      # ...não pode ser corrigida para negativo
                    conn.execute(f'UPDATE "{tabela}" SET "{coluna}"=2 WHERE rowid=?', (rowid,))           # corrigir para um valor bom vale

    def test_valor_em_branco_e_zero_continuam_valendo(self):
        conn = banco_novo()
        _linha_minima(conn, "equipamentos", preco_diaria=0, preco_venda=None, quantidade_total=None, valor_aquisicao=None)
        _linha_minima(conn, "locacoes", valor_total=None, desconto=0, frete=0)

    def test_valor_positivo_com_centavos_passa(self):
        conn = banco_novo()
        _linha_minima(conn, "contas_receber", valor=1234.56, valor_pago=0.01)

    def test_atualizar_outra_coluna_de_uma_linha_com_valor_estranho_antigo_nao_e_barrado(self):
        # o gatilho de correção só olha as colunas de valor: mexer em outra coluna nunca é barrado
        conn = banco_novo()
        rowid = _linha_minima(conn, "contas_receber", valor=10, valor_pago=0)
        conn.execute("UPDATE contas_receber SET descricao='mexi' WHERE id=?", (rowid,))

    def test_um_gatilho_para_cada_tabela_na_gravacao_e_na_correcao(self):
        conn = banco_novo()
        nomes = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        for tabela in NAO_NEGATIVOS:
            self.assertIn(f"trg_nao_negativo_{tabela}_ins", nomes)
            self.assertIn(f"trg_nao_negativo_{tabela}_upd", nomes)


class TestGatilhosDeStatusEPeriodo(unittest.TestCase):
    """O banco em uso aceitava "perda", "vencido" e qualquer período: aqui as tabelas são as do banco ANTIGO (sem esses CHECK) e só os gatilhos novos barram."""

    @staticmethod
    def _gatilhos(padrao):
        return [s for s in re.findall(r"CREATE TRIGGER IF NOT EXISTS (trg_\w+) .*?END;", SCHEMA, flags=re.S) if re.match(padrao, s)]

    @staticmethod
    def _texto_dos_gatilhos(prefixo):
        return [m.group(0) for m in re.finditer(r"CREATE TRIGGER IF NOT EXISTS " + prefixo + r"\w+ .*?END;", SCHEMA, flags=re.S)]

    def _banco_antigo(self, ddl, prefixo):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(ddl)
        return conn, self._texto_dos_gatilhos(prefixo)

    def test_perda_no_contrato(self):
        conn, gatilhos = self._banco_antigo("CREATE TABLE locacoes (id INTEGER PRIMARY KEY, status_financeiro TEXT, valor_total REAL)", "trg_status_perda_locacoes_")
        self.assertEqual(len(gatilhos), 2)
        conn.execute("INSERT INTO locacoes (status_financeiro) VALUES ('perda')")                 # uma linha ANTIGA com "perda"
        for g in gatilhos:
            conn.execute(g)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO locacoes (status_financeiro) VALUES ('perda')")             # nova com "perda": recusada
        conn.execute("INSERT INTO locacoes (status_financeiro) VALUES ('pago')")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE locacoes SET status_financeiro='perda' WHERE id=2")             # virar "perda": recusado
        conn.execute("UPDATE locacoes SET valor_total=10 WHERE id=1")                             # mexer em outra coluna da linha antiga: livre
        conn.execute("UPDATE locacoes SET status_financeiro='perda' WHERE id=1")                  # a linha que já era "perda" continua podendo ser regravada igual
        conn.execute("UPDATE locacoes SET status_financeiro='pago' WHERE id=1")                   # e sair de "perda" também

    def test_vencido_nas_contas(self):
        for tabela in ("contas_receber", "contas_pagar"):
            with self.subTest(tabela=tabela):
                conn, gatilhos = self._banco_antigo(f"CREATE TABLE {tabela} (id INTEGER PRIMARY KEY, status TEXT, valor REAL)", f"trg_status_vencido_{tabela}_")
                self.assertEqual(len(gatilhos), 2)
                conn.execute(f"INSERT INTO {tabela} (status) VALUES ('vencido')")
                for g in gatilhos:
                    conn.execute(g)
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(f"INSERT INTO {tabela} (status) VALUES ('vencido')")
                conn.execute(f"INSERT INTO {tabela} (status) VALUES ('aberto')")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(f"UPDATE {tabela} SET status='vencido' WHERE id=2")
                conn.execute(f"UPDATE {tabela} SET status='parcial' WHERE id=2")
                conn.execute(f"UPDATE {tabela} SET status='vencido' WHERE id=1")                  # a antiga continua regravável igual

    def test_periodo_invalido_no_movimento_do_relatorio(self):
        conn, gatilhos = self._banco_antigo("CREATE TABLE relatorio_movimentacoes (id INTEGER PRIMARY KEY, periodo TEXT, quantidade INTEGER)", "trg_periodo_relatorio_mov_")
        self.assertEqual(len(gatilhos), 2)
        conn.execute("INSERT INTO relatorio_movimentacoes (periodo) VALUES ('abc')")                # antiga, com período ruim
        for g in gatilhos:
            conn.execute(g)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO relatorio_movimentacoes (periodo) VALUES ('abc')")
        for bom in ("diaria", "semana", "quinzena", "mes", None):
            conn.execute("INSERT INTO relatorio_movimentacoes (periodo) VALUES (?)", (bom,))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE relatorio_movimentacoes SET periodo='xyz' WHERE id=2")
        conn.execute("UPDATE relatorio_movimentacoes SET quantidade=3 WHERE id=1")                  # mexer em outra coluna: livre
        conn.execute("UPDATE relatorio_movimentacoes SET periodo='abc' WHERE id=1")                 # a antiga, regravada igual


class TestBancoAntigoGanhaTudoAoAbrir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _banco_de_antes(self):
        caminho = Path(self._tmp.name) / "antes.db"
        conn = sqlite3.connect(caminho)
        conn.executescript(SCHEMA.split(MARCA_DA_FASE_4)[0].rsplit("\n-- ====", 1)[0])           # o esquema como era antes desta fase
        conn.execute("INSERT INTO equipamentos (nome, tipo_negocio, preco_diaria) VALUES ('Cavalete', 'locacao', 5)")
        conn.commit()
        conn.close()
        return caminho

    def test_o_banco_de_antes_nao_tem_nada_disso(self):
        conn = sqlite3.connect(self._banco_de_antes())
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_%'").fetchone()[0], 0)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)

    def test_abrir_aplica_indices_gatilhos_e_a_ultima_versao_sem_perder_dados(self):
        caminho = self._banco_de_antes()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        nomes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        self.assertTrue(set(INDICES) <= nomes)
        self.assertIn("trg_nao_negativo_equipamentos_ins", nomes)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migracoes_mod.versao_atual())        # 4 = o que o esquema (schema.sql) já dava; as migrações numeradas levam daí à última
        self.assertEqual(conn.execute("SELECT nome, preco_diaria FROM equipamentos").fetchall(), [("Cavalete", 5.0)])

    def test_abrir_duas_vezes_e_igual_a_abrir_uma(self):
        caminho = self._banco_de_antes()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        antes = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        conn.close()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], antes)

    def test_depois_de_aberto_o_banco_recusa_negativo(self):
        caminho = self._banco_de_antes()
        database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE equipamentos SET preco_diaria=-1")


def _banco_para_a_fila(pasta):
    caminho = Path(pasta) / "fila.db"
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


class TestContratosSemItensNaFila(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.conn = _banco_para_a_fila(self._tmp.name)
        self.addCleanup(self.conn.close)

    def _contrato(self, origem="migrado", status="confirmado", itens=0, pendencia=False, numero=None):
        loc = self.conn.execute(
            "INSERT INTO locacoes (numero_original, origem, status_revisao, atualizado_em) VALUES (?, ?, ?, '2020-01-01 00:00:00')",
            (numero or "C-1", origem, status)).lastrowid
        for _ in range(itens):
            self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'item', 1)", (loc,))
        if pendencia:
            self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('locacao', ?, 'Locação migrada com pendência', 'x')", (loc,))
        return loc

    def _abertas(self, loc):
        return [tuple(r) for r in self.conn.execute(
            "SELECT motivo, detalhes FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=? AND resolvido=0", (loc,)).fetchall()]

    def _status(self, loc):
        return self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (loc,)).fetchone()[0]

    def test_contrato_migrado_sem_itens_ganha_pendencia_e_selo(self):
        loc = self._contrato()
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(self._abertas(loc), [(MOTIVO_SEM_ITENS, "A planilha não trazia nenhum item (material) neste contrato.")])
        self.assertEqual(self._status(loc), "pendente")

    def test_nao_mexe_na_data_de_atualizacao(self):
        loc = self._contrato()
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(self.conn.execute("SELECT atualizado_em FROM locacoes WHERE id=?", (loc,)).fetchone()[0], "2020-01-01 00:00:00")

    def test_contrato_com_itens_nao_muda(self):
        loc = self._contrato(itens=2)
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual((self._abertas(loc), self._status(loc)), ([], "confirmado"))

    def test_o_que_ja_esta_na_fila_nao_ganha_outra_pendencia(self):
        loc = self._contrato(status="pendente", pendencia=True)            # como um contrato totalmente vazio
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(len(self._abertas(loc)), 1)
        self.assertEqual(self._abertas(loc)[0][0], "Locação migrada com pendência")

    def test_contrato_do_sistema_sem_itens_nao_entra(self):
        loc = self._contrato(origem="sistema")
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(self._abertas(loc), [])

    def test_so_roda_uma_vez_e_o_que_foi_resolvido_nao_volta(self):
        loc = self._contrato()
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.conn.execute("UPDATE revisao_pendente SET resolvido=1 WHERE entidade_id=?", (loc,))
        self.conn.execute("UPDATE locacoes SET status_revisao='confirmado' WHERE id=?", (loc,))
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(self._abertas(loc), [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_id=?", (loc,)).fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_SEM_ITENS_NA_FILA,)).fetchone()[0], "1")

    def test_um_contrato_sem_itens_que_aparecer_depois_do_conserto_nao_e_tocado(self):
        _mandar_contratos_sem_itens_para_a_fila(self.conn)                  # a chave já foi gravada
        loc = self._contrato(numero="C-9")
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(self._abertas(loc), [])

    def test_varios_contratos(self):
        sem_itens = [self._contrato(numero=f"C-{i}") for i in range(13)]
        com_itens = self._contrato(itens=1, numero="C-ok")
        vazio = self._contrato(status="pendente", pendencia=True, numero="C-vazio")
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.assertEqual(sum(len(self._abertas(l)) for l in sem_itens), 13)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0").fetchone()[0], 13 + 1)
        self.assertEqual((self._abertas(com_itens), len(self._abertas(vazio))), ([], 1))

    def test_ao_abrir_o_sistema(self):
        caminho = Path(self._tmp.name) / "abrir.db"
        conn = sqlite3.connect(caminho)
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO locacoes (numero_original, origem) VALUES ('C-abrir', 'migrado')")
        conn.commit()
        conn.close()
        with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
            database_mod.atualizar_esquema_do_arquivo(caminho)
        conn = sqlite3.connect(caminho)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE motivo=?", (MOTIVO_SEM_ITENS,)).fetchone()[0], 1)

    def test_resolver_na_fila_tira_o_selo(self):
        # a regra da Fase 2 vale também para estas pendências
        from app.utils import atualizar_revisao_depois_de_resolver
        loc = self._contrato()
        _mandar_contratos_sem_itens_para_a_fila(self.conn)
        self.conn.execute("UPDATE revisao_pendente SET resolvido=1 WHERE entidade_id=?", (loc,))
        atualizar_revisao_depois_de_resolver(self.conn, [{"entidade_tipo": "locacao", "entidade_id": loc}])
        self.assertEqual(self._status(loc), "confirmado")


class TestMigracaoDaPlanilha(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        pasta = Path(self._tmp.name)
        self.banco = pasta / "locacao.db"
        for alvo, valor in (("DB_PATH", self.banco), ("DATA_DIR", pasta)):
            patcher = mock.patch.object(database_mod, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        patcher.start()
        self.addCleanup(patcher.stop)
        wb = openpyxl.Workbook()
        catalogo = wb.active
        catalogo.title = "Catálogo"
        catalogo.append(["Nome", "Categoria", "Diária", "Semana", "Quinzena", "Mês"])
        catalogo.append(["Cavaletes", "Estruturas", 5, 2, 1, 0.5])
        catalogo.append(["Roçadeira", "Jardinagem", 130, 270, 340, 430])
        clientes = wb.create_sheet("Clientes")
        clientes.append(["Nome", "CPF/CNPJ", "Endereço", "Telefone"])
        clientes.append(["FULANO DE TAL", "111.444.777-35", "Rua A, 10", "(11) 99999-1234"])
        clientes.append(["BELTRANO SILVA", "529.982.247-25", "Rua B, 20", "(11) 3241-0000"])
        locacoes = wb.create_sheet("Locações")
        locacoes.append(["Contrato", "Cliente", "Data", "Equipamento", "Quantidade", "Situação"])
        locacoes.append(["Contrato 100", "111.444.777-35", datetime(2020, 5, 10), "Cavaletes", 10, "Pago"])
        locacoes.append(["Contrato 100", "111.444.777-35", datetime(2020, 5, 10), "Roçadeira", 1, "Pago"])
        locacoes.append(["Contrato 101", "BELTRANO SILVA", datetime(2021, 6, 11), None, None, "Pago"])
        self.planilha = pasta / "planilha.xlsx"
        wb.save(self.planilha)

    def _importar(self):
        database_mod.init_db()
        conn = database_mod.get_connection()
        try:
            importar(ler_planilha(self.planilha.read_bytes()), conn)
            conn.commit()
        finally:
            conn.close()

    def test_contrato_sem_material_vai_para_a_fila_e_o_com_material_nao(self):
        self._importar()
        conn = sqlite3.connect(self.banco)
        conn.row_factory = sqlite3.Row
        sem = conn.execute("SELECT id, status_revisao FROM locacoes WHERE numero_original='Contrato 101'").fetchone()
        com = conn.execute("SELECT id, status_revisao FROM locacoes WHERE numero_original='Contrato 100'").fetchone()
        self.assertEqual(sem["status_revisao"], "pendente")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_tipo='locacao' AND entidade_id=? AND motivo=?", (sem["id"], MOTIVO_SEM_ITENS)).fetchone()[0], 1)
        self.assertEqual(com["status_revisao"], "confirmado")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_id=? AND entidade_tipo='locacao'", (com["id"],)).fetchone()[0], 0)

    def test_a_importacao_nao_duplica_a_pendencia_com_a_correcao_de_abertura(self):
        self._importar()
        conn = sqlite3.connect(self.banco)
        n = conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE motivo=?", (MOTIVO_SEM_ITENS,)).fetchone()[0]
        conn.close()
        database_mod.init_db()                                              # abrir o sistema depois: a chave de "já fiz" ainda não existe, mas o contrato já está na Fila
        conn = sqlite3.connect(self.banco)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE motivo=?", (MOTIVO_SEM_ITENS,)).fetchone()[0], n)


if __name__ == "__main__":
    unittest.main()
