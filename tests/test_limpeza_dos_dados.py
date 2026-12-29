"""Testes: a limpeza dos dados reais (tools/limpeza) e as duas mudanças do sistema que ela pede (links na Fila de revisão e o "começar limpo" da tela Atividade).

Decisões do dono (07/10/2026), uma por uma:
- contrato vazio (sem cliente, itens, número...) é apagado; qualquer contrato com algo ligado NÃO é;
- CPF/CNPJ válido escrito no texto da planilha preenche quem não tem documento (e o tipo PF/PJ); documento de outro cadastro NÃO é copiado; documento com dígito errado
  só vai para uma lista (CSV), sem mudar;
- telefone: só a escrita (nenhum dígito muda); o que não segue um formato conhecido não é tocado;
- clientes de mesmo nome, contratos repetidos/sem data/sem número/com ano fora da curva, itens de lixo, nomes longos e tipos trocados vão para a Fila de revisão, sem unir nem
  apagar nada; "Contratos pendentes sem situação" e "sem valor" NÃO mudam;
- o registro de atividade começa limpo (marco `atividade_desde`).
Tudo fica em `limpeza_historico` e o lote inteiro se desfaz; simular não muda nada; rodar duas vezes não repete.

Roda em bancos temporários; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_limpeza_dos_dados
"""
import contextlib
import io
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.routers.pendencias import citacoes_para_links  # noqa: E402
from app.utils import ler_atividade_recente  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402
from tools.limpeza import executar as cli  # noqa: E402
from tools.limpeza import limpeza as L  # noqa: E402

CPF_A, CPF_B = "111.444.777-35", "529.982.247-25"      # (os de exemplo que o teste de dados reais aceita)
CNPJ_A = "11.222.333/0001-81"


def _novo_banco(caminho=":memory:"):
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((RAIZ / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def _foto(conn):
    """Todas as linhas de todas as tabelas (menos o histórico da limpeza): serve para provar que algo não mudou nada, ou que desfazer deixou tudo como estava."""
    foto = {}
    for (tabela,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name <> 'limpeza_historico' ORDER BY name").fetchall():
        foto[tabela] = [tuple(r) for r in conn.execute(f"SELECT * FROM {tabela} ORDER BY 1").fetchall()]
    return foto


def _preencher(conn):
    """Um banco pequeno com um caso de cada coisa que a limpeza trata."""
    def cliente(nome, tipo="PF", doc=None, original=None, ativo=1):
        return conn.execute("INSERT INTO clientes (nome, tipo_pessoa, cpf_cnpj, documento_original, ativo, origem) VALUES (?, ?, ?, ?, ?, 'migrado') RETURNING id",
                            (nome, tipo, doc, original, ativo)).fetchone()[0]

    def telefone(cid, texto):
        conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", (cid, texto))

    def contrato(numero, cid, data, situacao="", **extra):
        return conn.execute(
            "INSERT INTO locacoes (cliente_id, numero_original, data_evento, origem, status_financeiro, situacao_original) VALUES (?, ?, ?, 'migrado', 'pendente', ?) RETURNING id",
            (cid, numero, data, situacao)).fetchone()[0]

    def item(loc, texto):
        return conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, ?, 1) RETURNING id", (loc, texto)).fetchone()[0]

    ids = {}
    # nomes repetidos: o primeiro grupo com telefone em comum (escrito de jeitos diferentes), o segundo sem
    ids["maria1"] = cliente("Maria da Silva", doc=CPF_A)
    ids["maria2"] = cliente("MARIA  DA  SILVA")
    ids["joao1"] = cliente("João Souza")
    ids["joao2"] = cliente("Joao D'Souza")                  # nome diferente: não é do grupo
    ids["joao3"] = cliente("JOAO SOUZA")
    ids["inativo"] = cliente("Maria da Silva", ativo=0)       # inativo não conta
    telefone(ids["maria1"], "(19) 99999.1111")
    telefone(ids["maria2"], "(19) 99999-1111 (oi)")
    telefone(ids["joao1"], "(19) 98888.2222")
    telefone(ids["joao3"], "(19) 97777.3333")
    # documentos
    ids["sem_doc"] = cliente("Rafael Lima", "PENDENTE", original=f"CPF {CPF_B} CI SP-1.234.567")
    ids["cnpj_livre"] = cliente("Obras Alfa", "PENDENTE", original=f"CNPJ {CNPJ_A}")
    ids["colide"] = cliente("Rafael de Lima", "PENDENTE", original=f"{CPF_A} (mesmo da Maria)")
    ids["sem_valido"] = cliente("Sem Numero", "PENDENTE", original="CPF 123.456.789-00")
    ids["errado"] = cliente("Digito Errado", doc="111.444.777-36", original=f"CPF 111.444.777-36 ou {CPF_B}")
    ids["errado_sem_sugestao"] = cliente("Outro Errado", doc="123.456.789-00")
    # telefones de várias formas
    ids["fones"] = cliente("Quem Tem Muito Telefone")
    for texto in ("(19) 99700.1122 (Paulo)", "(19) 8888.7777", "99999.1234", "19 99999-0000", "(19)99999.5555", "(19) 99999-9999", "(19) 3221-4455 r. 12",
                  "(TIM)", "(19) 99999.1111 / (19) 98888.2222", "+55 19 99999-0000", ""):
        telefone(ids["fones"], texto)
    # ruído
    ids["longo"] = cliente("Fulano " + "de Tal " * 14)
    ids["pf_empresa"] = cliente("Construtora Beta Ltda", "PF", doc=None)
    ids["pf_mei"] = cliente("Bruno Teste (MEI)", "PF")
    ids["pj_cpf"] = cliente("Pessoa No Lugar Errado", "PJ", doc=CPF_A)
    # contratos
    ids["vazio"] = conn.execute("INSERT INTO locacoes (cliente_id, origem, status_financeiro) VALUES (NULL, 'migrado', 'pendente') RETURNING id").fetchone()[0]
    ids["vazio_com_item"] = conn.execute("INSERT INTO locacoes (cliente_id, origem, status_financeiro) VALUES (NULL, 'migrado', 'pendente') RETURNING id").fetchone()[0]
    item(ids["vazio_com_item"], "Cavalete")
    ids["rep1"] = contrato("Contrato 100", ids["maria1"], "2024-05-01")
    ids["rep2"] = contrato("Contrato 100", ids["maria1"], "2024-05-01")
    item(ids["rep1"], "Roçadeira")
    item(ids["rep2"], "Roçadeira")
    ids["sem_data"] = contrato("Contrato 101", ids["joao1"], None)
    item(ids["sem_data"], "Escora")
    ids["sem_numero"] = contrato(None, ids["joao1"], "2024-06-01")
    item(ids["sem_numero"], "Escora")
    ids["sem_itens"] = contrato("Contrato 102", ids["joao1"], "2024-06-02")
    ids["lixo"] = ids["rep1"]
    ids["item_lixo"] = item(ids["rep1"], ",")
    ids["item_lixo2"] = item(ids["rep1"], "1102)")
    for n in range(201, 211):                                 # uma série de contratos de 2024 com um de 2014 no meio
        ids[f"serie{n}"] = contrato(f"Contrato {n}", ids["maria1"], "2014-03-03" if n == 205 else "2024-03-03")
        item(ids[f"serie{n}"], "Cavalete")
    conn.commit()
    return ids


class _Base(unittest.TestCase):
    def setUp(self):
        self.conn = _novo_banco()
        self.addCleanup(self.conn.close)
        self.ids = _preencher(self.conn)
        L.preparar(self.conn)
        self.pasta = Path(tempfile.mkdtemp(prefix="limpeza_teste_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def _rodar(self, passos=L.PASSOS, lote="L1"):
        return L.executar(self.conn, lote, passos, listas=self.pasta, agora="2026-10-07 18:00:00")

    def _pendencias(self, motivo=None):
        sql = "SELECT * FROM revisao_pendente WHERE resolvido=0" + (" AND motivo=?" if motivo else "")
        return self.conn.execute(sql, (motivo,) if motivo else ()).fetchall()


class TestSimularNaoMudaNada(_Base):
    def test_rollback_deixa_tudo_como_estava(self):
        antes = _foto(self.conn)
        self.conn.execute("BEGIN")
        resumos = self._rodar()
        self.conn.rollback()
        self.assertGreater(sum(r["mudancas"] for r in resumos.values()), 20)
        self.assertEqual(_foto(self.conn), antes)

    def test_rodar_duas_vezes_nao_repete(self):
        self._rodar(lote="L1")
        depois_da_primeira = _foto(self.conn)
        segundo = self._rodar(lote="L2")
        for passo in ("contrato_vazio", "documentos", "telefones", "fila_clientes", "fila_contratos", "fila_ruido"):
            self.assertEqual(segundo[passo]["mudancas"], 0, passo)
        foto = _foto(self.conn)
        foto["config"] = depois_da_primeira["config"]          # (só o marco da atividade anda para a hora nova)
        self.assertEqual(foto, depois_da_primeira)


class TestContratoVazio(_Base):
    def test_so_o_que_nao_tem_nada_ligado_e_apagado(self):
        r = self._rodar(["contrato_vazio"])["contrato_vazio"]
        self.assertEqual((r["mudancas"], r["ids"]), (1, [self.ids["vazio"]]))
        self.assertIsNone(self.conn.execute("SELECT 1 FROM locacoes WHERE id=?", (self.ids["vazio"],)).fetchone())
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM locacoes WHERE id=?", (self.ids["vazio_com_item"],)).fetchone())      # tem item: fica

    def test_contrato_com_pagamento_ou_relatorio_tambem_fica(self):
        self.conn.execute("INSERT INTO contas_receber (locacao_id, descricao, valor, vencimento) VALUES (?, 'x', 10, '2026-10-30')", (self.ids["vazio"],))
        self.assertEqual(self._rodar(["contrato_vazio"])["contrato_vazio"]["mudancas"], 0)


class TestDocumentos(_Base):
    def _doc(self, chave):
        return tuple(self.conn.execute("SELECT cpf_cnpj, tipo_pessoa FROM clientes WHERE id=?", (self.ids[chave],)).fetchone())

    def test_preenche_cpf_e_cnpj_validos_com_o_tipo(self):
        r = self._rodar(["documentos"])["documentos"]
        self.assertEqual(self._doc("sem_doc"), (CPF_B, "PF"))
        self.assertEqual(self._doc("cnpj_livre"), (CNPJ_A, "PJ"))
        self.assertEqual((r["mudancas"], r["cpf"], r["cnpj"]), (2, 1, 1))

    def test_documento_que_ja_e_de_outro_cadastro_nao_e_copiado_e_vira_aviso_na_fila(self):
        resumos = self._rodar(["documentos", "fila_clientes"])
        self.assertEqual(self._doc("colide"), (None, "PENDENTE"))
        self.assertEqual(resumos["documentos"]["colidem_com_outro_cliente"], 1)
        (p,) = self._pendencias(L.MOTIVO_DOCUMENTO_DE_OUTRO)
        self.assertEqual((p["entidade_tipo"], p["entidade_id"]), ("cliente", self.ids["colide"]))
        self.assertIn(f"[cliente:{self.ids['maria1']}]", p["detalhes"])

    def test_texto_sem_numero_valido_nao_preenche(self):
        self._rodar(["documentos"])
        self.assertEqual(self._doc("sem_valido"), (None, "PENDENTE"))

    def test_digito_errado_so_vai_para_a_lista_e_nada_muda(self):
        antes = (self._doc("errado"), self._doc("errado_sem_sugestao"))
        r = self._rodar(["documentos"])["documentos"]
        self.assertEqual((self._doc("errado"), self._doc("errado_sem_sugestao")), antes)
        self.assertEqual((r["digito_errado_listados"], r["digito_errado_com_sugestao"]), (2, 1))
        with (self.pasta / "documentos_com_digito_errado.csv").open(encoding="utf-8-sig") as f:
            linhas = list(__import__("csv").reader(f, delimiter=";"))
        self.assertEqual(len(linhas), 3)
        por_id = {int(l[0]): l for l in linhas[1:]}
        self.assertEqual(por_id[self.ids["errado"]][3:5], ["111.444.777-36", CPF_B])
        self.assertEqual(por_id[self.ids["errado_sem_sugestao"]][4], "")

    def test_a_lista_para_conferir_nao_leva_formula(self):
        arquivo = self.pasta / "lista.csv"
        L._escrever_csv(arquivo, ("id", "nome"), [(7, "=1+1"), (8, "Ana")])
        self.assertEqual(arquivo.read_text(encoding="utf-8-sig").splitlines(), ["id;nome", "7;'=1+1", "8;Ana"])

    def test_cpf_e_cnpj_de_exemplo_validam(self):
        for d in (CPF_A, CPF_B, CNPJ_A):
            self.assertTrue(L.documento_valido(re.sub(r"\D", "", d)), d)
        for d in ("111.444.777-36", "000.000.000-00", "123", ""):
            self.assertFalse(L.documento_valido(re.sub(r"\D", "", d)), d)


class TestTelefones(_Base):
    CASOS = {
        "(19) 99700.1122 (Paulo)": "(19) 99700-1122 (Paulo)", "(19) 8888.7777": "(19) 8888-7777", "99999.1234": "99999-1234", "19 99999-0000": "(19) 99999-0000",
        "(19)99999.5555": "(19) 99999-5555", "(19) 99999.1111": "(19) 99999-1111", "(19)  99999 1111": "(19) 99999-1111", "(TIM) (19) 3221.4455": "(19) 3221-4455 (TIM)",
        "(19) 99999.1111 (Pêco) ": "(19) 99999-1111 (Pêco)",
    }
    INTOCAVEIS = ("(19) 3221-4455 r. 12", "(TIM)", "(19) 99999.1111 / (19) 98888.2222", "+55 19 99999-0000", "", "Recado:", "(19) 999999.1111", "(19) 99999,1111")

    def test_so_a_escrita_muda(self):
        for antes, depois in self.CASOS.items():
            self.assertEqual(L.telefone_padronizado(antes), depois, antes)

    def test_o_que_nao_segue_um_formato_conhecido_nao_e_tocado(self):
        for texto in self.INTOCAVEIS:
            self.assertIsNone(L.telefone_padronizado(texto), texto)

    def test_nenhum_digito_muda_nunca(self):
        for texto in (*self.CASOS, "(19) 99999.1234", "9999.1234 (a)", "(11)98888-7777"):
            novo = L.telefone_padronizado(texto)
            sem_nota = lambda t: re.sub(r"\D", "", re.sub(r"\([^)]*[A-Za-zÀ-ÿ][^)]*\)", " ", t))      # noqa: E731
            self.assertEqual(sem_nota(novo), sem_nota(texto), texto)

    def test_o_passo_muda_o_banco_e_conta(self):
        r = self._rodar(["telefones"])["telefones"]
        textos = {t["telefone"] for t in self.conn.execute("SELECT telefone FROM cliente_telefones WHERE cliente_id=?", (self.ids["fones"],))}
        self.assertIn("(19) 99700-1122 (Paulo)", textos)
        self.assertIn("(19) 3221-4455 r. 12", textos)           # intocado
        self.assertGreater(r["mudancas"], 5)
        self.assertGreaterEqual(r["formato_nao_reconhecido_nao_tocado"], 4)


class TestFilaDeClientes(_Base):
    def test_nomes_iguais_viram_um_item_por_grupo_com_os_outros_cadastros_citados(self):
        r = self._rodar(["fila_clientes"])["fila_clientes"]
        itens = {i["entidade_id"]: i for i in self._pendencias(L.MOTIVO_DUPLICADO)}
        self.assertEqual((r["grupos_de_nome_repetido"], r["desses_com_telefone_em_comum"]), (2, 1))
        self.assertEqual(len(itens), 2)
        grupo_maria = itens[self.ids["maria1"]]
        self.assertIn(f"[cliente:{self.ids['maria2']}]", grupo_maria["detalhes"])
        self.assertIn("telefone em comum", grupo_maria["detalhes"])
        self.assertNotIn(f"[cliente:{self.ids['inativo']}]", grupo_maria["detalhes"])          # o inativo não conta
        grupo_joao = [i for i in itens.values() if i["entidade_id"] != self.ids["maria1"]][0]
        self.assertIn("não têm telefone em comum", grupo_joao["detalhes"])

    def test_nada_e_unido_nem_apagado(self):
        antes = self.conn.execute("SELECT COUNT(*), SUM(ativo) FROM clientes").fetchone()[:]
        self._rodar(["fila_clientes"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*), SUM(ativo) FROM clientes").fetchone()[:], antes)

    def test_o_cadastro_ganha_o_selo_de_revisao(self):
        self._rodar(["fila_clientes"])
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM clientes WHERE id=?", (self.ids["maria1"],)).fetchone()[0], "pendente")


class TestFilaDeContratos(_Base):
    def test_cada_problema_vira_um_item_e_o_contrato_ganha_o_selo(self):
        r = self._rodar(["contrato_vazio", "fila_contratos"])["fila_contratos"]
        self.assertEqual((r["repetidos"], r["sem_data"], r["sem_itens"]), (1, 2, 1))      # sem data: o 101 e o "vazio com item"; sem itens: só o 102 (o vazio já foi apagado)
        (rep,) = self._pendencias(L.MOTIVO_CONTRATO_REPETIDO)
        self.assertEqual(rep["entidade_id"], self.ids["rep1"])
        self.assertIn(f"[contrato:{self.ids['rep2']}]", rep["detalhes"])
        self.assertEqual({i["entidade_id"] for i in self._pendencias(L.MOTIVO_SEM_DATA)}, {self.ids["sem_data"], self.ids["vazio_com_item"]})
        self.assertIn(self.ids["sem_numero"], {i["entidade_id"] for i in self._pendencias(L.MOTIVO_SEM_NUMERO)})
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (self.ids["sem_data"],)).fetchone()[0], "pendente")

    def test_o_que_ja_esta_na_fila_nao_e_repetido(self):
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('locacao', ?, ?, 'antigo')", (self.ids["sem_itens"], L.MOTIVO_SEM_ITENS))
        r = self._rodar(["fila_contratos"])["fila_contratos"]
        self.assertEqual(sum(1 for p in self._pendencias(L.MOTIVO_SEM_ITENS) if p["entidade_id"] == self.ids["sem_itens"]), 1)
        self.assertNotIn(self.ids["sem_itens"], [p["entidade_id"] for p in self._pendencias(L.MOTIVO_SEM_ITENS) if p["detalhes"] != "antigo"])
        self.assertGreaterEqual(r["mudancas"], 3)

    def test_ano_fora_da_curva_e_marcado(self):
        r = self._rodar(["fila_contratos"])["fila_contratos"]
        self.assertEqual(r["ano_destoa"], 1)
        (p,) = self._pendencias(L.MOTIVO_ANO_DESTOA)
        self.assertEqual(p["entidade_id"], self.ids["serie205"])
        self.assertIn("2014", p["detalhes"])
        self.assertIn("2024", p["detalhes"])

    def test_serie_do_contrato_vem_do_texto_da_planilha(self):
        casos = {"Contrato 96002": ("contrato", 96002), "Relatórios 97800/97801": ("relatorio", 97800), "Relatório 45": ("relatorio", 45), "Contrato 457/12": ("contrato", 457),
                 "Contrato 9 123": ("contrato", 9), "96002": None, "": None, "Orçamento 3": None}
        for texto, esperado in casos.items():
            self.assertEqual(L.serie_e_numero({"numero_contrato": None, "numero_original": texto}), esperado, texto)


class TestFilaDoRuido(_Base):
    def test_item_de_lixo_nome_longo_e_tipo_trocado(self):
        r = self._rodar(["fila_ruido"])["fila_ruido"]
        self.assertEqual({i["entidade_id"] for i in self._pendencias(L.MOTIVO_ITEM_INVALIDO)}, {self.ids["item_lixo"], self.ids["item_lixo2"]})
        self.assertEqual({i["entidade_id"] for i in self._pendencias(L.MOTIVO_NOME_LONGO)}, {self.ids["longo"]})
        trocados = {i["entidade_id"] for i in self._pendencias(L.MOTIVO_TIPO_TROCADO)}
        self.assertEqual(trocados, {self.ids["pf_empresa"], self.ids["pj_cpf"]})           # "(MEI)" entre parênteses é só observação: não conta
        self.assertEqual((r["itens_invalidos"], r["nomes_longos"], r["tipo_trocado"]), (2, 1, 2))


class TestAtividade(_Base):
    def test_o_marco_e_gravado_e_desfeito(self):
        self._rodar(["atividade"])
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave='atividade_desde'").fetchone()[0], "2026-10-07 18:00:00")
        L.desfazer(self.conn, "L1")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM config WHERE chave='atividade_desde'").fetchone())

    def test_o_marco_anterior_volta_ao_desfazer(self):
        self.conn.execute("INSERT INTO config (chave, valor) VALUES ('atividade_desde', '2026-01-01 00:00:00')")
        self._rodar(["atividade"])
        L.desfazer(self.conn, "L1")
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave='atividade_desde'").fetchone()[0], "2026-01-01 00:00:00")

    def test_a_tela_so_mostra_o_que_veio_depois_do_marco(self):
        log = self.pasta / "app.log"
        log.write_text("2026-10-05 10:00:00,000 WARNING [ATIVIDADE] Contrato 1 excluído por Teste: x\n"
                       "2026-10-07 17:59:59,000 WARNING [ATIVIDADE] Contrato 2 excluído por Teste: y\n"
                       "2026-10-07 18:00:00,000 WARNING [ATIVIDADE] Contrato 3 excluído por admin: z\n"
                       "2026-10-08 09:00:00,000 WARNING [ATIVIDADE] Contrato 4 excluído por operador: w\n", encoding="utf-8")
        self.assertEqual(len(ler_atividade_recente(log)), 4)
        linhas = ler_atividade_recente(log, desde="2026-10-07 18:00:00")
        self.assertEqual([l["usuario"] for l in linhas], ["operador", "admin"])


class TestDesfazer(_Base):
    def test_desfazer_deixa_tudo_exatamente_como_estava(self):
        antes = _foto(self.conn)
        resumos = self._rodar()
        self.assertNotEqual(_foto(self.conn), antes)
        n = L.desfazer(self.conn, "L1")
        self.assertGreaterEqual(n, 30)
        self.assertEqual(_foto(self.conn), antes)
        self.assertEqual(L.desfazer(self.conn, "L1"), 0)                  # já desfeito
        self.assertGreater(sum(r["mudancas"] for r in resumos.values()), 20)

    def test_desfazer_so_o_lote_pedido(self):
        self._rodar(["telefones"], lote="L1")
        com_telefones = _foto(self.conn)
        self._rodar(["fila_clientes"], lote="L2")
        L.desfazer(self.conn, "L2")
        self.assertEqual(_foto(self.conn), com_telefones)

    def test_o_contrato_apagado_volta_com_o_mesmo_numero_interno(self):
        self._rodar(["contrato_vazio"])
        L.desfazer(self.conn, "L1")
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM locacoes WHERE id=? AND origem='migrado' AND cliente_id IS NULL", (self.ids["vazio"],)).fetchone())


class TestLinhaDeComando(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="limpeza_cli_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)
        conn = _novo_banco(str(self.pasta / "locacao.db"))
        self.ids = _preencher(conn)
        conn.close()
        (self.pasta / "logs").mkdir()
        (self.pasta / "logs" / "app.log").write_text("2026-10-05 10:00:00,000 WARNING [ATIVIDADE] Contrato 1 excluído por Teste: x\n", encoding="utf-8")

    def _executar(self, *args):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = cli.main(["--dados", str(self.pasta), *args])
        return codigo, saida.getvalue()

    def _bytes_do_banco(self):
        conn = sqlite3.connect(self.pasta / "locacao.db")
        try:
            return json.dumps(_foto_simples(conn), default=str)
        finally:
            conn.close()

    def test_por_padrao_so_simula_e_nao_toca_o_banco_nem_cria_backup(self):
        antes = self._bytes_do_banco()
        codigo, texto = self._executar()
        self.assertEqual(codigo, 0)
        self.assertIn("SIMULAÇÃO (nada foi alterado)", texto)
        self.assertEqual(self._bytes_do_banco(), antes)
        self.assertFalse((self.pasta / "backups").exists())
        self.assertTrue((self.pasta / "limpeza_simulada" / "documentos_com_digito_errado.csv").exists())

    def test_aplicar_faz_backup_antes_arquiva_o_log_e_o_lote_se_desfaz(self):
        antes = self._bytes_do_banco()
        codigo, texto = self._executar("--aplicar")
        self.assertEqual(codigo, 0)
        (backup,) = list((self.pasta / "backups").glob("locacao_antes-limpeza-dos-dados_*.db"))
        conn = sqlite3.connect(backup)
        self.assertEqual(json.dumps(_foto_simples(conn), default=str), antes)           # o backup é o banco de antes
        conn.close()
        (arquivado,) = list((self.pasta / "logs" / "arquivo").glob("app_ate_*.log"))
        self.assertIn("Contrato 1 excluído por Teste", arquivado.read_text(encoding="utf-8"))
        self.assertTrue((self.pasta / "limpeza" / "documentos_com_digito_errado.csv").exists())
        depois = self._bytes_do_banco()
        self.assertNotEqual(depois, antes)
        lote = re.search(r"lote (\d{8}_\d{4})", texto).group(1)
        codigo, texto = self._executar("--desfazer", lote)
        self.assertEqual(codigo, 0)
        self.assertIn("voltaram ao que eram", texto)
        conn = sqlite3.connect(self.pasta / "locacao.db")
        self.assertEqual(json.dumps(_foto_simples(conn), default=str), antes)
        conn.close()

    def test_passo_desconhecido_e_recusado(self):
        with self.assertRaises(SystemExit):
            self._executar("--passos", "apagar_tudo")


def _foto_simples(conn):
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()]
            for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name <> 'limpeza_historico' ORDER BY name").fetchall()}


class TestLinksNaFila(unittest.TestCase):
    def test_as_marcas_viram_texto_e_links_sem_repetir_o_proprio_item(self):
        texto, links = citacoes_para_links("O mesmo nome está em: [cliente:10] (2 contratos), [cliente:77] (1 contrato).", "cliente", 10)
        self.assertEqual(texto, "O mesmo nome está em: cadastro 10 (2 contratos), cadastro 77 (1 contrato).")
        self.assertEqual(links, [("ver cadastro 77", "/clientes/77")])

    def test_contrato_citado_leva_para_a_ficha_do_contrato(self):
        texto, links = citacoes_para_links("este e [contrato:5], [contrato:6] e [contrato:5]", "locacao", 4)
        self.assertEqual(links, [("ver contrato 5", "/locacoes/5"), ("ver contrato 6", "/locacoes/6")])
        self.assertNotIn("[", texto)

    def test_texto_sem_marcas_e_vazio_nao_mudam(self):
        self.assertEqual(citacoes_para_links("sem marcas", "cliente", 1), ("sem marcas", []))
        self.assertEqual(citacoes_para_links(None, "cliente", 1), ("", []))


class TestTelasDaLimpeza(BaseComServidor):
    def test_a_fila_mostra_os_links_dos_outros_cadastros_e_esconde_as_marcas(self):
        a, b = self._cliente("Maria da Silva"), self._cliente("Maria da Silva")
        self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('cliente', ?, ?, ?)", a, L.MOTIVO_DUPLICADO,
                  f"O mesmo nome está em 2 cadastros ativos: [cliente:{a}] (1 contrato), [cliente:{b}] (0 contratos).")
        html = self._pedido("GET", "/pendencias").corpo
        self.assertIn(f'href="/clientes/{b}">ver cadastro {b} →</a>', html)
        # o cadastro do próprio item tem o link do nome (na coluna "Quem ou qual") e a linha dele na tabela que compara os dois cadastros; nunca o "ver cadastro" repetido
        self.assertEqual(html.count(f'href="/clientes/{a}"'), 2)
        self.assertNotIn(f"ver cadastro {a} →", html)
        self.assertNotIn("[cliente:", html)
        self.assertIn(L.MOTIVO_DUPLICADO, html)

    def test_a_tela_atividade_diz_desde_quando_mostra(self):
        self.assertNotIn("Mostrando só o que aconteceu desde", self._pedido("GET", "/config/atividade").corpo)
        self._sql("INSERT INTO config (chave, valor) VALUES ('atividade_desde', '2026-10-07 18:00:00')")
        self.addCleanup(self._sql, "DELETE FROM config WHERE chave='atividade_desde'")
        html = self._pedido("GET", "/config/atividade").corpo
        self.assertIn("Mostrando só o que aconteceu desde", html)
        self.assertIn("07/10/2026", html)


if __name__ == "__main__":
    unittest.main()
