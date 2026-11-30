"""Testes da última peça da análise da Fila de revisão de 11/11/2026: poder DESFAZER. Antes, "resolvido" não tinha volta nem rastro (a tabela só guardava 0 ou 1).

Agora `revisao_pendente` guarda quando e por quem cada item foi resolvido (`resolvido_em`, `resolvido_por`), a aba "Resolvidos" lista o que já saiu da fila (do mais recente para o mais antigo) e o
botão "Reabrir" devolve o item à fila, com o selo de revisão do contrato ou do cliente de volta.

O que se trava aqui:
- as duas colunas existem numa instalação nova e são acrescentadas, sem perder nada, num banco antigo (e rodar de novo não faz nada);
- todo "resolvido" do sistema passa por um ponto só (`marcar_pendencias_resolvidas`), então todos guardam a hora; quem fez (o login) vai nos caminhos da própria Fila, e fica vazio quando o item
  sai porque o dado foi corrigido pela ficha;
- `reabrir_pendencias_resolvidas`: só reabre o que está resolvido, limpa hora e nome, e devolve o selo de revisão (cliente, contrato, e o contrato do item);
- a aba: o botão com a contagem, a ordem, quem e quando, o que não tem registro, os filtros (motivo, busca, tipo), as páginas, o vazio e o que NÃO aparece nela (guia, campos de correção);
- as rotas de reabrir (um e vários): mensagem, contexto da tela, Atividade, o que é recusado; e o ciclo inteiro "resolver todos do motivo" -> "reabrir todos".

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_de_revisao_desfazer
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import app.database as database_mod  # noqa: E402
from app.database import SCHEMA_PATH, _colunas_da_fila_de_revisao  # noqa: E402
from app.routers import pendencias  # noqa: E402
from app.utils import marcar_pendencias_resolvidas, reabrir_pendencias_resolvidas  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402
from tools.limpeza import limpeza as L  # noqa: E402

CPF_A = "111.444.777-35"
FORMATO_DA_HORA = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def _banco():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class TestEsquema(unittest.TestCase):
    def test_banco_novo_ja_tem_as_colunas(self):
        colunas = [r["name"] for r in _banco().execute("PRAGMA table_info(revisao_pendente)")]
        self.assertIn("resolvido_em", colunas)
        self.assertIn("resolvido_por", colunas)

    def test_banco_antigo_ganha_as_colunas_sem_perder_nada(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE revisao_pendente (id INTEGER PRIMARY KEY AUTOINCREMENT, entidade_tipo TEXT NOT NULL, entidade_id INTEGER NOT NULL, motivo TEXT NOT NULL, detalhes TEXT,
                        resolvido INTEGER NOT NULL DEFAULT 0, criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')))""")
        conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes, resolvido) VALUES ('cliente', 7, 'Motivo antigo', 'detalhe', 1)")
        _colunas_da_fila_de_revisao(conn)
        linha = conn.execute("SELECT * FROM revisao_pendente").fetchone()
        self.assertEqual((linha["entidade_id"], linha["motivo"], linha["detalhes"], linha["resolvido"]), (7, "Motivo antigo", "detalhe", 1))
        self.assertIsNone(linha["resolvido_em"])
        self.assertIsNone(linha["resolvido_por"])
        _colunas_da_fila_de_revisao(conn)                                        # rodar de novo não faz nada nem dá erro
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM revisao_pendente").fetchone()[0], 1)

    def test_a_abertura_do_sistema_acrescenta_as_colunas_num_banco_antigo(self):
        """A atualização que o sistema roda a cada abertura (ensure_schema_upgrades) traz as colunas para um banco que ainda não as tem, sem perder o que já estava na tabela."""
        conn = _banco()
        conn.execute("DROP TABLE revisao_pendente")
        conn.execute("""CREATE TABLE revisao_pendente (id INTEGER PRIMARY KEY AUTOINCREMENT, entidade_tipo TEXT NOT NULL, entidade_id INTEGER NOT NULL, motivo TEXT NOT NULL, detalhes TEXT,
                        resolvido INTEGER NOT NULL DEFAULT 0, criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')))""")
        conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes, resolvido) VALUES ('locacao', 3, 'Motivo de antes', 'detalhe', 1)")
        self.assertNotIn("resolvido_em", [r["name"] for r in conn.execute("PRAGMA table_info(revisao_pendente)")])
        database_mod.ensure_schema_upgrades(conn, criar_usuarios_iniciais=False)
        colunas = [r["name"] for r in conn.execute("PRAGMA table_info(revisao_pendente)")]
        self.assertIn("resolvido_em", colunas)
        self.assertIn("resolvido_por", colunas)
        linha = conn.execute("SELECT * FROM revisao_pendente").fetchone()
        self.assertEqual((linha["motivo"], linha["resolvido"], linha["resolvido_em"], linha["resolvido_por"]), ("Motivo de antes", 1, None, None))


class TestTodoResolvidoPassaPeloPontoCentral(unittest.TestCase):
    def test_nenhum_codigo_marca_resolvido_por_conta_propria(self):
        """Só `marcar_pendencias_resolvidas` (app/utils/contratos.py) escreve "resolvido=1": quem marca por fora ficaria sem hora e sem nome na aba Resolvidos."""
        achados = []
        for arquivo in sorted((RAIZ / "app").rglob("*.py")):
            texto = arquivo.read_text(encoding="utf-8")
            for m in re.finditer(r"SET\s+resolvido\s*=\s*1", texto):
                achados.append((arquivo.relative_to(RAIZ).as_posix(), texto[:m.start()].count("\n") + 1))
        self.assertEqual([a for a, _ in achados], ["app/utils/contratos.py"], achados)


class TestMarcarEReabrir(unittest.TestCase):
    def setUp(self):
        self.conn = _banco()
        self.cli = self.conn.execute("INSERT INTO clientes (nome, status_revisao) VALUES ('Cliente', 'pendente')").lastrowid
        self.loc = self.conn.execute("INSERT INTO locacoes (cliente_id, origem, status_operacional, status_revisao) VALUES (?, 'migrado', 'encerrado', 'pendente')", (self.cli,)).lastrowid
        self.item = self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Peça', 1)", (self.loc,)).lastrowid

    def _p(self, tipo, ident, motivo="Motivo"):
        return self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, 'x')", (tipo, ident, motivo)).lastrowid

    def _linha(self, pid):
        return self.conn.execute("SELECT * FROM revisao_pendente WHERE id=?", (pid,)).fetchone()

    def test_marcar_guarda_a_hora_e_quem(self):
        p = self._p("cliente", self.cli)
        self.assertEqual(marcar_pendencias_resolvidas(self.conn, "id=?", (p,), "admin"), 1)
        linha = self._linha(p)
        self.assertEqual((linha["resolvido"], linha["resolvido_por"]), (1, "admin"))
        self.assertRegex(linha["resolvido_em"], FORMATO_DA_HORA)

    def test_sem_nome_a_hora_fica_e_o_nome_nao(self):
        p = self._p("cliente", self.cli)
        marcar_pendencias_resolvidas(self.conn, "id=?", (p,))
        linha = self._linha(p)
        self.assertEqual(linha["resolvido"], 1)
        self.assertIsNotNone(linha["resolvido_em"])
        self.assertIsNone(linha["resolvido_por"])

    def test_so_marca_o_que_estava_aberto_e_nao_regrava_a_hora(self):
        p = self._p("cliente", self.cli)
        marcar_pendencias_resolvidas(self.conn, "id=?", (p,), "admin")
        self.conn.execute("UPDATE revisao_pendente SET resolvido_em='2020-01-01 10:00:00' WHERE id=?", (p,))
        self.assertEqual(marcar_pendencias_resolvidas(self.conn, "id=?", (p,), "Outro"), 0)
        linha = self._linha(p)
        self.assertEqual((linha["resolvido_em"], linha["resolvido_por"]), ("2020-01-01 10:00:00", "admin"))

    def test_marca_varios_de_uma_vez_pelo_recorte(self):
        a, b, c = self._p("cliente", self.cli, "Igual"), self._p("cliente", self.cli, "Igual"), self._p("cliente", self.cli, "Outro")
        self.assertEqual(marcar_pendencias_resolvidas(self.conn, "motivo=?", ("Igual",), "admin"), 2)
        self.assertEqual([self._linha(x)["resolvido"] for x in (a, b, c)], [1, 1, 0])

    def test_reabrir_limpa_hora_e_nome_e_devolve_o_selo(self):
        p_cli, p_loc, p_item = self._p("cliente", self.cli), self._p("locacao", self.loc), self._p("locacao_item", self.item)
        marcar_pendencias_resolvidas(self.conn, "1=1", (), "admin")
        self.conn.execute("UPDATE clientes SET status_revisao='confirmado'")
        self.conn.execute("UPDATE locacoes SET status_revisao='confirmado'")
        self.assertEqual(reabrir_pendencias_resolvidas(self.conn, [p_cli, p_loc, p_item]), 3)
        for p in (p_cli, p_loc, p_item):
            linha = self._linha(p)
            self.assertEqual((linha["resolvido"], linha["resolvido_em"], linha["resolvido_por"]), (0, None, None))
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM clientes WHERE id=?", (self.cli,)).fetchone()[0], "pendente")
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], "pendente")

    def test_reabrir_a_pendencia_do_proprio_contrato_devolve_o_selo_dele_e_so_dele(self):
        outro = self.conn.execute("INSERT INTO locacoes (cliente_id, origem, status_operacional, status_revisao) VALUES (?, 'migrado', 'encerrado', 'confirmado')", (self.cli,)).lastrowid
        self.conn.execute("UPDATE locacoes SET status_revisao='confirmado' WHERE id=?", (self.loc,))
        p = self._p("locacao", outro)
        marcar_pendencias_resolvidas(self.conn, "id=?", (p,), "admin")
        self.assertEqual(reabrir_pendencias_resolvidas(self.conn, [p]), 1)
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (outro,)).fetchone()[0], "pendente")
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], "confirmado")       # o outro contrato não foi tocado

    def test_reabrir_o_item_de_contrato_devolve_o_selo_do_contrato_dele(self):
        p_item = self._p("locacao_item", self.item)
        marcar_pendencias_resolvidas(self.conn, "id=?", (p_item,), "admin")
        self.conn.execute("UPDATE locacoes SET status_revisao='confirmado' WHERE id=?", (self.loc,))
        reabrir_pendencias_resolvidas(self.conn, [p_item])
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0], "pendente")
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM clientes WHERE id=?", (self.cli,)).fetchone()[0], "pendente")      # o cliente nem foi tocado

    def test_reabrir_so_mexe_no_que_esta_resolvido(self):
        aberta = self._p("cliente", self.cli)
        self.conn.execute("UPDATE clientes SET status_revisao='confirmado'")
        self.assertEqual(reabrir_pendencias_resolvidas(self.conn, [aberta, 987654, aberta]), 0)
        self.assertEqual(self.conn.execute("SELECT status_revisao FROM clientes WHERE id=?", (self.cli,)).fetchone()[0], "confirmado")     # nada mudou
        self.assertEqual(reabrir_pendencias_resolvidas(self.conn, []), 0)

    def test_ids_repetidos_contam_uma_vez(self):
        p = self._p("cliente", self.cli)
        marcar_pendencias_resolvidas(self.conn, "id=?", (p,))
        self.assertEqual(reabrir_pendencias_resolvidas(self.conn, [p, p, p]), 1)


class _Base(BaseComServidor):
    def _motivo_novo(self, rotulo="Motivo"):
        return f"{rotulo} {self._n()}"

    def _pendencia(self, tipo, entidade_id, motivo, detalhes="x"):
        return self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?) RETURNING id", tipo, entidade_id, motivo, detalhes)[0][0]

    def _de_cliente(self, motivo, nome=None):
        cliente = self._cliente(nome)
        self._sql("UPDATE clientes SET status_revisao='pendente' WHERE id=?", cliente)
        return cliente, self._pendencia("cliente", cliente, motivo)

    def _contrato(self, numero=None, data="2020-05-10", numero_original=None):
        return self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_contrato, numero_original, data_evento, status_revisao) VALUES (?, 'migrado', 'encerrado', ?, ?, ?, 'pendente') RETURNING id",
                         self._cliente(), numero if numero_original is None else None, numero_original, data)[0][0]

    def _linha(self, pid):
        r = self._sql("SELECT resolvido, resolvido_em, resolvido_por FROM revisao_pendente WHERE id=?", pid)[0]
        return {"resolvido": r[0], "em": r[1], "por": r[2]}

    def _selo_cliente(self, cliente):
        return self._um("SELECT status_revisao FROM clientes WHERE id=?", cliente)

    def _selo_contrato(self, contrato):
        return self._um("SELECT status_revisao FROM locacoes WHERE id=?", contrato)

    def _tela(self, consulta=""):
        return self._pedido("GET", "/pendencias" + consulta).corpo

    @staticmethod
    def _ids(corpo):
        return [int(i) for i in re.findall(r'name="ids" value="(\d+)"', corpo)]

    def _com_atividade(self, chamada):
        with self.assertLogs("locacao", level="WARNING") as capturado:
            __import__("logging").getLogger("locacao").warning("(marca de início do teste)")
            chamada()
        return [r.getMessage() for r in capturado.records if r.getMessage().startswith("[ATIVIDADE]")]


class TestQuemEQuandoEmCadaCaminho(_Base):
    def test_resolver_um_item_guarda_a_hora_e_o_login(self):
        _c, p = self._de_cliente(self._motivo_novo())
        self._pedido("POST", f"/pendencias/{p}/resolver")
        linha = self._linha(p)
        self.assertEqual((linha["resolvido"], linha["por"]), (1, "admin"))
        self.assertRegex(linha["em"], FORMATO_DA_HORA)

    def test_resolver_um_grupo_marcado_guarda_a_hora_e_o_login(self):
        ps = [self._de_cliente(self._motivo_novo())[1] for _ in range(2)]
        self._pedido("POST", "/pendencias/resolver-lote", {"ids": ps})
        for p in ps:
            self.assertEqual((self._linha(p)["resolvido"], self._linha(p)["por"]), (1, "admin"))
            self.assertRegex(self._linha(p)["em"], FORMATO_DA_HORA)

    def test_resolver_todos_do_motivo_guarda_a_hora_e_o_login(self):
        motivo = self._motivo_novo()
        ps = [self._de_cliente(motivo)[1] for _ in range(3)]
        self._pedido("POST", "/pendencias/resolver-motivo", {"motivo": motivo, "quantos": "3", "confirmar": "1"})
        self.assertEqual([self._linha(p)["por"] for p in ps], ["admin"] * 3)
        self.assertTrue(all(self._linha(p)["em"] for p in ps))

    def test_corrigir_pela_fila_guarda_quem_corrigiu(self):
        contrato = self._contrato(None, data=None, numero_original="X-1")
        p = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA)
        composta = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "data ilegível/implausível no original: (em branco)")
        self._pedido("POST", f"/pendencias/{p}/corrigir", {"acao": "data", "valor": "2019-07-04"})
        self.assertEqual((self._linha(p)["resolvido"], self._linha(p)["por"]), (1, "admin"))
        self.assertEqual((self._linha(composta)["resolvido"], self._linha(composta)["por"]), (1, "admin"))        # a parte da composta que saiu junto
        self.assertTrue(self._linha(p)["em"])

    def test_corrigir_o_numero_pela_fila_guarda_quem_corrigiu(self):
        contrato = self._contrato(None, data="2018-01-01", numero_original=None)
        p = self._pendencia("locacao", contrato, L.MOTIVO_SEM_NUMERO)
        composta = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "prefixo do número não reconhecido: (em branco)")
        self._pedido("POST", f"/pendencias/{p}/corrigir", {"acao": "numero", "valor": "CT-9"})
        for pid in (p, composta):
            self.assertEqual((self._linha(pid)["resolvido"], self._linha(pid)["por"]), (1, "admin"), pid)
            self.assertRegex(self._linha(pid)["em"], FORMATO_DA_HORA)

    def test_ligar_o_equipamento_pela_fila_guarda_quem_ligou(self):
        equipamento = self._equipamento(nome=f"Algum {self._n()}")
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)
        contrato = self._contrato(f"CT-{self._n()}")
        item = self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Coisa', 1) RETURNING id", contrato)[0][0]
        p1 = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Coisa")
        p2 = self._pendencia("locacao_item", item, L.MOTIVO_ITEM_INVALIDO, "x")
        self._pedido("POST", f"/pendencias/{p1}/corrigir", {"acao": "equipamento", "valor": rotulo})
        self.assertEqual([self._linha(p)["por"] for p in (p1, p2)], ["admin", "admin"])
        self.assertTrue(all(self._linha(p)["em"] for p in (p1, p2)))

    def test_ligar_pelo_mesmo_texto_guarda_quem_ligou(self):
        equipamento = self._equipamento(nome=f"Qualquer {self._n()}")
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE entidade_tipo='locacao_item'")
        ps = []
        for _ in range(2):
            contrato = self._contrato(f"CT-{self._n()}")
            item = self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Suportes', 1) RETURNING id", contrato)[0][0]
            ps.append(self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Suportes"))
        self._pedido("POST", "/pendencias/ligar-descricao", {"descricao": "Suportes", "equipamento": rotulo, "quantos": "2"})
        self.assertEqual([self._linha(p)["por"] for p in ps], ["admin", "admin"])

    def test_corrigir_pela_ficha_guarda_a_hora_mas_nao_o_nome(self):
        contrato = self._contrato(None, data=None, numero_original="X-1")
        p = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA)
        self._pedido("POST", f"/locacoes/{contrato}/data", {"data_evento": "2018-02-03"})
        linha = self._linha(p)
        self.assertEqual(linha["resolvido"], 1)
        self.assertRegex(linha["em"], FORMATO_DA_HORA)
        self.assertIsNone(linha["por"])                                         # o dado foi corrigido pela ficha: a Fila não sabe quem foi

    def test_cadastrar_o_documento_que_faltava_resolve_com_hora(self):
        cliente, p = self._de_cliente(self._motivo_novo("Sem documento"), "Pessoa sem documento")
        dados = {"nome": "Pessoa sem documento", "tipo_pessoa": "PF", "cpf_cnpj": CPF_A, "endereco": "", "cidade": "", "uf": "", "observacoes": "", "cep": "", "inscricao_identidade": ""}
        r = self._pedido("POST", f"/clientes/{cliente}/editar", dados)
        self.assertEqual(r.status, 303)
        self.assertEqual(self._linha(p)["resolvido"], 1)
        self.assertRegex(self._linha(p)["em"], FORMATO_DA_HORA)

    def test_quem_foi_resolvido_antes_de_o_sistema_guardar_fica_sem_hora_e_sem_nome(self):
        _c, p = self._de_cliente(self._motivo_novo())
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", p)
        self.assertEqual(self._linha(p), {"resolvido": 1, "em": None, "por": None})


class TestAbaResolvidos(_Base):
    def _resolvidos(self, n, motivo=None, nome="Cliente"):
        motivo = motivo or self._motivo_novo("Resolvido")
        ps = []
        for i in range(n):
            _c, p = self._de_cliente(motivo, f"{nome} {self._n()}")
            ps.append(p)
        for i, p in enumerate(ps):                                              # horas diferentes, em ordem crescente do número do item
            self._sql("UPDATE revisao_pendente SET resolvido=1, resolvido_em=?, resolvido_por='admin' WHERE id=?", f"2026-11-{10 + i:02d} 09:30:00", p)
        return motivo, ps

    def test_o_botao_conta_os_resolvidos_e_so_aparece_quando_ha(self):
        self._sql("UPDATE revisao_pendente SET resolvido=0 WHERE resolvido=1")
        self.assertNotIn('id="aba-resolvidos-botao"', self._tela())
        self._resolvidos(3)
        corpo = self._tela()
        total = self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1")
        self.assertIn(f'<a class="btn btn-ghost btn-sm" id="aba-resolvidos-botao" href="/pendencias?situacao=resolvidos">Resolvidos ({total})</a>', corpo)

    def test_a_aba_lista_so_os_resolvidos_do_mais_recente_ao_mais_antigo(self):
        motivo, ps = self._resolvidos(4)
        _c, aberta = self._de_cliente(motivo)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo))
        self.assertEqual(self._ids(corpo), list(reversed(ps)))
        self.assertNotIn(aberta, self._ids(corpo))
        self.assertNotIn(ps[0], self._ids(self._tela("?motivo=" + quote(motivo))))            # e a fila aberta não mostra os resolvidos

    def test_cada_linha_diz_quando_e_por_quem(self):
        motivo, ps = self._resolvidos(1)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo))
        self.assertIn("10/11/2026 09:30", corpo)
        self.assertIn("por admin", corpo)
        self.assertIn(f'formaction="/pendencias/{ps[0]}/reabrir"', corpo)

    def test_corrigido_pela_ficha_diz_pela_correcao_do_dado(self):
        _c, p = self._de_cliente(self._motivo_novo())
        self._sql("UPDATE revisao_pendente SET resolvido=1, resolvido_em='2026-11-09 08:00:00' WHERE id=?", p)
        self.assertIn("pela correção do dado", self._tela("?situacao=resolvidos&q=" + quote(self._um("SELECT motivo FROM revisao_pendente WHERE id=?", p))))

    def test_sem_registro_de_quando_diz_isso(self):
        motivo = self._motivo_novo("Antigo")
        _c, p = self._de_cliente(motivo)
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", p)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo))
        self.assertIn("sem registro de quando", corpo)
        self.assertNotIn("None", corpo)

    def test_os_sem_data_vem_depois_dos_com_data(self):
        motivo, ps = self._resolvidos(2)
        _c, sem_data = self._de_cliente(motivo)
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", sem_data)
        self.assertEqual(self._ids(self._tela("?situacao=resolvidos&motivo=" + quote(motivo))), [ps[1], ps[0], sem_data])

    def test_a_aba_nao_mostra_o_guia_nem_os_campos_de_correcao(self):
        motivo, _ = self._resolvidos(2)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo))
        for ausente in ('id="guia-da-fila"', 'id="motivo-escolhido"', 'id="mesmo-texto"', 'id="acoes-da-fila"', 'action="/pendencias/resolver-lote"', 'catalogo-de-equipamentos'):
            self.assertNotIn(ausente, corpo, ausente)
        for presente in ('id="aba-resolvidos"', 'action="/pendencias/reabrir-lote"', 'data-acao="reabrir"', "Itens já resolvidos"):
            self.assertIn(presente, corpo, presente)

    def test_a_busca_da_aba_continua_na_aba(self):
        self._resolvidos(1)
        busca = re.search(r'<form class="filter-bar" id="busca-da-fila".*?</form>', self._tela("?situacao=resolvidos&q=x"), re.S).group(0)
        self.assertIn('<input type="hidden" name="situacao" value="resolvidos">', busca)
        self.assertRegex(busca, r'<a class="btn btn-ghost" href="/pendencias\?situacao=resolvidos">Limpar busca</a>')
        aberta = re.search(r'<form class="filter-bar" id="busca-da-fila".*?</form>', self._tela("?q=x"), re.S).group(0)
        self.assertNotIn('name="situacao"', aberta)
        lote = re.search(r'<form method="post" action="/pendencias/reabrir-lote" id="form-lote">.*?<div class="table-wrap">', self._tela("?situacao=resolvidos&q=x"), re.S).group(0)
        self.assertIn('<input type="hidden" name="q" value="x">', lote)

    def test_o_botao_da_aba_fica_marcado_e_os_outros_nao(self):
        self._resolvidos(1)
        corpo = self._tela("?situacao=resolvidos")
        self.assertRegex(corpo, r'class="btn btn-primary btn-sm" id="aba-resolvidos-botao"')
        self.assertRegex(corpo, r'class="btn btn-ghost btn-sm" href="/pendencias">Todos')

    def test_os_filtros_valem_na_aba(self):
        motivo, ps = self._resolvidos(2, nome="Aparecida")
        outro, ps2 = self._resolvidos(1, nome="Joaquim")
        self.assertEqual(sorted(self._ids(self._tela("?situacao=resolvidos&motivo=" + quote(motivo)))), sorted(ps))
        self.assertEqual(self._ids(self._tela("?situacao=resolvidos&q=joaquim")), ps2)
        self.assertEqual(self._ids(self._tela("?situacao=resolvidos&entidade=locacao&q=joaquim")), [])
        self.assertEqual(self._ids(self._tela("?situacao=resolvidos&entidade=cliente&q=joaquim")), ps2)

    def test_as_paginas_da_aba_guardam_a_aba(self):
        motivo, ps = self._resolvidos(45)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo))
        self.assertEqual(len(self._ids(corpo)), pendencias.PAGE_SIZE)
        self.assertRegex(corpo, r'href="\?situacao=resolvidos&(amp;)?motivo=[^"]*&(amp;)?pagina=2"')
        self.assertEqual(len(self._ids(self._tela("?situacao=resolvidos&pagina=2&motivo=" + quote(motivo)))), 5)

    def test_aba_vazia_diz_que_nao_ha(self):
        self._sql("UPDATE revisao_pendente SET resolvido=0 WHERE resolvido=1")
        corpo = self._tela("?situacao=resolvidos")
        self.assertIn("Nenhum item foi resolvido ainda.", corpo)
        self.assertNotIn("btn-resolver-lote", corpo)
        self.assertIn("Nenhum item resolvido com este filtro.", self._tela("?situacao=resolvidos&q=nada-disso"))

    def test_situacao_desconhecida_abre_a_fila_aberta(self):
        _c, aberta = self._de_cliente(self._motivo_novo())
        for valor in ("abertos", "RESOLVIDOS", "x", ""):
            self.assertIn(aberta, self._ids(self._tela("?situacao=" + valor + "&entidade=cliente")), valor)

    def test_a_aba_funciona_com_o_aviso_do_sistema_no_endereco(self):
        motivo, ps = self._resolvidos(1)
        corpo = self._tela("?situacao=resolvidos&motivo=" + quote(motivo) + "&tipo=success&msg=algo")
        self.assertEqual(self._ids(corpo), ps)


class TestReabrir(_Base):
    def _resolvido(self, motivo=None):
        motivo = motivo or self._motivo_novo()
        cliente, p = self._de_cliente(motivo)
        self._pedido("POST", f"/pendencias/{p}/resolver")
        self.assertEqual(self._selo_cliente(cliente), "confirmado")
        return cliente, p, motivo

    def test_reabrir_um_item_devolve_o_item_e_o_selo(self):
        cliente, p, _m = self._resolvido()
        r = self._pedido("POST", f"/pendencias/{p}/reabrir")
        self.assertEqual((r.status, r.tipo), (303, "success"))
        self.assertEqual(r.msg, "1 item reaberto: ele voltou para a fila.")
        self.assertEqual(self._linha(p), {"resolvido": 0, "em": None, "por": None})
        self.assertEqual(self._selo_cliente(cliente), "pendente")

    def test_reabrir_o_item_de_um_contrato_devolve_o_selo_do_contrato(self):
        contrato = self._contrato("CT-REABRIR")
        item = self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Peça', 1) RETURNING id", contrato)[0][0]
        p = self._pendencia("locacao_item", item, self._motivo_novo())
        self._pedido("POST", f"/pendencias/{p}/resolver")
        self.assertEqual(self._selo_contrato(contrato), "confirmado")
        self._pedido("POST", f"/pendencias/{p}/reabrir")
        self.assertEqual(self._selo_contrato(contrato), "pendente")

    def test_volta_para_a_aba_no_mesmo_ponto(self):
        _c, p, motivo = self._resolvido()
        r = self._pedido("POST", f"/pendencias/{p}/reabrir", {"entidade": "cliente", "motivo": motivo, "pagina": "2", "q": "abc"})
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual(r.caminho, "/pendencias")
        self.assertEqual((consulta["situacao"], consulta["entidade"], consulta["motivo"], consulta["pagina"], consulta["q"]), (["resolvidos"], ["cliente"], [motivo], ["2"], ["abc"]))

    def test_o_aviso_aparece_na_aba_e_nao_vira_filtro(self):
        _c, p, motivo = self._resolvido()
        r = self._pedido("POST", f"/pendencias/{p}/reabrir", {"motivo": motivo})
        tela = self._pedido("GET", r.local).corpo
        self.assertIn("1 item reaberto", tela)
        self.assertIn('id="aba-resolvidos"', tela)                                                   # continua na aba, mesmo com o aviso no endereço
        self.assertEqual(self._ids(tela), [])                                                         # o item saiu dos resolvidos

    def test_reabrir_varios_de_uma_vez(self):
        motivo = self._motivo_novo()
        itens = [self._resolvido(motivo) for _ in range(3)]
        ids = [p for _c, p, _m in itens]
        r = self._pedido("POST", "/pendencias/reabrir-lote", {"ids": ids[:2]})
        self.assertEqual(r.msg, "2 itens reabertos: eles voltaram para a fila.")
        self.assertEqual([self._linha(p)["resolvido"] for p in ids], [0, 0, 1])
        self.assertEqual([self._selo_cliente(c) for c, _p, _m in itens], ["pendente", "pendente", "confirmado"])

    def test_o_que_ja_esta_aberto_ou_nao_existe_e_recusado(self):
        cliente, aberta = self._de_cliente(self._motivo_novo())
        for ids in ([aberta], [987654321], [aberta, 987654321]):
            r = self._pedido("POST", "/pendencias/reabrir-lote", {"ids": ids})
            self.assertEqual(r.tipo, "danger", ids)
            self.assertIn("Nenhum item foi reaberto", r.msg)
        self.assertEqual(self._pedido("POST", f"/pendencias/{aberta}/reabrir").tipo, "danger")
        self.assertEqual(self._selo_cliente(cliente), "pendente")

    def test_o_lote_conta_so_os_que_estavam_resolvidos(self):
        _c, resolvido, _m = self._resolvido()
        _c2, aberta = self._de_cliente(self._motivo_novo())
        r = self._pedido("POST", "/pendencias/reabrir-lote", {"ids": [resolvido, aberta, resolvido, 987654321]})
        self.assertEqual(r.msg, "1 item reaberto: ele voltou para a fila.")

    def test_deixa_uma_linha_na_atividade_com_quem_quantos_e_o_motivo(self):
        motivo = self._motivo_novo("Motivo da atividade")
        ids = [self._resolvido(motivo)[1] for _ in range(2)]
        linhas = self._com_atividade(lambda: self._pedido("POST", "/pendencias/reabrir-lote", {"ids": ids}))
        self.assertEqual(linhas, [f"[ATIVIDADE] Itens da fila de revisão reabertos por admin: 2 itens (motivo: “{motivo}”)."])

    def test_a_atividade_diz_so_tres_motivos_e_depois_e_outros(self):
        ids = [self._resolvido(self._motivo_novo(f"M{i}"))[1] for i in range(4)]
        linhas = self._com_atividade(lambda: self._pedido("POST", "/pendencias/reabrir-lote", {"ids": ids}))
        self.assertEqual(len(linhas), 1)
        self.assertIn(" e outros)", linhas[0])
        self.assertEqual(linhas[0].count("“"), 3)

    def test_o_recusado_nao_deixa_linha_na_atividade(self):
        _c, aberta = self._de_cliente(self._motivo_novo())
        self.assertEqual(self._com_atividade(lambda: self._pedido("POST", f"/pendencias/{aberta}/reabrir")), [])

    def test_a_atividade_acha_quem_reabriu(self):
        from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM
        self.assertEqual(_PADRAO_USUARIO_NA_MENSAGEM.search("Itens da fila de revisão reabertos por admin: 2 itens (motivo: “X”).").group(1), "admin")

    def test_o_ciclo_inteiro_resolver_todos_do_motivo_e_reabrir_todos(self):
        motivo = self._motivo_novo()
        clientes_e_itens = [self._de_cliente(motivo) for _ in range(3)]
        ids = [p for _c, p in clientes_e_itens]
        self.assertEqual(self._pedido("POST", "/pendencias/resolver-motivo", {"motivo": motivo, "quantos": "3", "confirmar": "1"}).tipo, "success")
        self.assertEqual(self._ids(self._tela("?motivo=" + quote(motivo))), [])
        self.assertEqual(sorted(self._ids(self._tela("?situacao=resolvidos&motivo=" + quote(motivo)))), sorted(ids))
        self.assertEqual(self._pedido("POST", "/pendencias/reabrir-lote", {"ids": ids}).tipo, "success")
        self.assertEqual(sorted(self._ids(self._tela("?motivo=" + quote(motivo)))), sorted(ids))
        self.assertEqual([self._selo_cliente(c) for c, _p in clientes_e_itens], ["pendente"] * 3)
        self.assertTrue(all(self._linha(p) == {"resolvido": 0, "em": None, "por": None} for p in ids))
        # e dá para resolver de novo, com a lista certa
        self.assertEqual(self._pedido("POST", "/pendencias/resolver-motivo", {"motivo": motivo, "quantos": "3", "confirmar": "1"}).tipo, "success")


class TestEnderecoDaAba(unittest.TestCase):
    def test_url_da_fila_guarda_a_aba(self):
        self.assertEqual(pendencias.url_da_fila("", "", 1, "", "resolvidos"), "/pendencias?situacao=resolvidos")
        self.assertEqual(pendencias.url_da_fila("cliente", "Motivo", 2, "ab", "resolvidos"), "/pendencias?situacao=resolvidos&entidade=cliente&motivo=Motivo&q=ab&pagina=2")
        self.assertEqual(pendencias.url_da_fila("cliente", "", 1, "", ""), "/pendencias?entidade=cliente")
        self.assertEqual(pendencias.url_da_fila("", "", 1, "", "abertos"), "/pendencias")                 # só "resolvidos" vale

    def test_voltar_para_a_fila_guarda_a_aba(self):
        self.assertEqual(pendencias._voltar_para_a_fila("", "", "", "", "resolvidos"), "/pendencias?situacao=resolvidos")
        self.assertEqual(pendencias._voltar_para_a_fila("", "", "", ""), "/pendencias")


if __name__ == "__main__":
    unittest.main()
