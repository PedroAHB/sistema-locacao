"""Testes da correção, na tela do contrato, de contratos ANTIGOS (migrados da planilha): a data e o equipamento de cada
item podem ser corrigidos para resolver os erros de importação que a fila de revisão aponta.

- data: lápis ao lado da data abre o campo; POST /locacoes/{id}/data grava data_evento (tem de ser uma data que existe, não
  futura, de 1990 em diante) e tira da fila de revisão o problema "data ilegível/implausível" (se o contrato tem outro problema
  na mesma pendência, como "cliente não identificado", ele continua na fila só com o que falta);
- equipamento: cada item ganha uma lista com o catálogo; POST /locacoes/{id}/equipamentos mapeia ou corrige o equipamento de
  cada item, confere tudo antes de gravar qualquer coisa e tira da fila o "Item não mapeado ao catálogo";
- sem nenhuma pendência aberta, o contrato deixa de aparecer como "revisão pendente";
- só vale para contratos migrados: os do sistema têm o próprio fluxo de edição e não mudam.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import locacoes
from app.utils import (
    PENDENCIA_DATA, atualizar_revisao_da_locacao, resolver_pendencia_da_locacao, validar_data_do_contrato_antigo,
)


class _NoCloseConnection(sqlite3.Connection):
    """As rotas fecham a conexão ao final; o close() desta conexão de teste não fecha de fato a conexão em memória."""

    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def _msg(resposta):
    return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])


def _tipo(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query).get("tipo", [""])[0]


def _destino(resposta):
    return urlparse(resposta.headers["location"]).path


HOJE = date(2026, 9, 29)


class TestValidarDataDoContratoAntigo(unittest.TestCase):
    def test_data_boa(self):
        self.assertEqual(validar_data_do_contrato_antigo("2015-05-21", HOJE), (None, "2015-05-21"))
        self.assertEqual(validar_data_do_contrato_antigo(" 2026-09-29 ", HOJE), (None, "2026-09-29"))  # hoje vale
        self.assertEqual(validar_data_do_contrato_antigo("2015-4-2", HOJE), (None, "2015-04-02"))  # sai sempre com zeros

    def test_vazia(self):
        for vazio in ("", "  ", None):
            erro, data = validar_data_do_contrato_antigo(vazio, HOJE)
            self.assertEqual(erro, "Informe a data do contrato.")
            self.assertIsNone(data)

    def test_data_que_nao_existe(self):
        for ruim in ("2015-02-30", "2015-13-01", "21/05/2015", "abc", "15/03/20190"):
            erro, data = validar_data_do_contrato_antigo(ruim, HOJE)
            self.assertIn("não existe", erro, ruim)
            self.assertIsNone(data)

    def test_data_futura(self):
        erro, _ = validar_data_do_contrato_antigo("2026-09-30", HOJE)
        self.assertIn("depois de hoje", erro)

    def test_data_antiga_demais(self):
        erro, _ = validar_data_do_contrato_antigo("1989-12-31", HOJE)
        self.assertIn("antes de 1990", erro)
        self.assertEqual(validar_data_do_contrato_antigo("1990-01-01", HOJE), (None, "1990-01-01"))


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(locacoes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cavaletes = self.conn.execute("INSERT INTO equipamentos (nome) VALUES ('Cavaletes')").lastrowid
        self.plataforma = self.conn.execute("INSERT INTO equipamentos (nome) VALUES ('Plataforma Cavalete')").lastrowid

    def _locacao(self, origem="migrado", data="2024-07-18", revisao="pendente"):
        return self.conn.execute(
            """INSERT INTO locacoes (numero_original, origem, status_operacional, status_financeiro, data_evento, status_revisao)
               VALUES ('96001', ?, 'encerrado', 'pago', ?, ?)""", (origem, data, revisao)).lastrowid

    def _item(self, loc, descricao="Cavaletes", equipamento=None):
        return self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, ?, 1)",
            (loc, equipamento, descricao)).lastrowid

    def _pendencia(self, tipo, entidade_id, detalhes, motivo="Locação migrada com pendência"):
        return self.conn.execute(
            "INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?)",
            (tipo, entidade_id, motivo, detalhes)).lastrowid

    def _pend(self, pid):
        r = self.conn.execute("SELECT resolvido, detalhes FROM revisao_pendente WHERE id=?", (pid,)).fetchone()
        return (r["resolvido"], r["detalhes"])

    def _data(self, loc):
        return self.conn.execute("SELECT data_evento FROM locacoes WHERE id=?", (loc,)).fetchone()[0]

    def _revisao(self, loc):
        return self.conn.execute("SELECT status_revisao FROM locacoes WHERE id=?", (loc,)).fetchone()[0]

    def _equip(self, item):
        return self.conn.execute("SELECT equipamento_id FROM locacao_itens WHERE id=?", (item,)).fetchone()[0]


class TestFilaDeRevisaoAcompanhaACorrecao(Base):
    def test_o_unico_problema_resolvido_fecha_a_pendencia(self):
        loc = self._locacao()
        p = self._pendencia("locacao", loc, "data ilegível/implausível no original: '??/07/2011'")
        resolver_pendencia_da_locacao(self.conn, loc, PENDENCIA_DATA)
        self.assertEqual(self._pend(p)[0], 1)

    def test_quando_sobra_outro_problema_a_pendencia_continua_so_com_ele(self):
        loc = self._locacao()
        p = self._pendencia("locacao", loc, "data ilegível/implausível no original: None; cliente não identificado")
        resolver_pendencia_da_locacao(self.conn, loc, PENDENCIA_DATA)
        self.assertEqual(self._pend(p), (0, "cliente não identificado"))

    def test_problema_de_outro_tipo_e_de_outro_contrato_nao_e_tocado(self):
        loc, outro = self._locacao(), self._locacao()
        p1 = self._pendencia("locacao", loc, "prefixo do número não reconhecido: None")
        p2 = self._pendencia("locacao", outro, "data ilegível/implausível no original: None")
        resolver_pendencia_da_locacao(self.conn, loc, PENDENCIA_DATA)
        self.assertEqual(self._pend(p1), (0, "prefixo do número não reconhecido: None"))
        self.assertEqual(self._pend(p2)[0], 0)

    def test_sem_pendencia_aberta_o_contrato_deixa_de_ser_revisao_pendente(self):
        loc = self._locacao()
        self._pendencia("locacao", loc, "x")
        self.conn.execute("UPDATE revisao_pendente SET resolvido=1")
        atualizar_revisao_da_locacao(self.conn, loc)
        self.assertEqual(self._revisao(loc), "confirmado")

    def test_com_pendencia_do_contrato_ou_de_um_item_continua_pendente(self):
        loc = self._locacao()
        item = self._item(loc)
        self._pendencia("locacao_item", item, "Caçamba", motivo="Item não mapeado ao catálogo")
        atualizar_revisao_da_locacao(self.conn, loc)
        self.assertEqual(self._revisao(loc), "pendente")


class TestCorrigirADataDoContratoMigrado(Base):
    def test_grava_a_data_e_tira_o_problema_da_fila(self):
        loc = self._locacao(data=None)
        p = self._pendencia("locacao", loc, "data ilegível/implausível no original: '15/03/20190'")
        resp = locacoes.atualizar_data(loc, data_evento="2013-01-11")
        self.assertEqual((_tipo(resp), _msg(resp), _destino(resp)), ("success", "Data atualizada.", f"/locacoes/{loc}"))
        self.assertEqual(self._data(loc), "2013-01-11")
        self.assertEqual(self._pend(p)[0], 1)
        self.assertEqual(self._revisao(loc), "confirmado")

    def test_com_outro_problema_o_contrato_continua_na_fila(self):
        loc = self._locacao(data=None)
        p = self._pendencia("locacao", loc, "data ilegível/implausível no original: None; cliente não identificado")
        locacoes.atualizar_data(loc, data_evento="2013-01-11")
        self.assertEqual(self._pend(p), (0, "cliente não identificado"))
        self.assertEqual(self._revisao(loc), "pendente")

    def test_data_invalida_recusa_e_nao_muda_nada(self):
        loc = self._locacao(data="2024-07-18")
        p = self._pendencia("locacao", loc, "data ilegível/implausível no original: 'x'")
        for ruim in ("", "2015-02-30", "2999-01-01", "1980-05-05", "abc"):
            resp = locacoes.atualizar_data(loc, data_evento=ruim)
            self.assertEqual(_tipo(resp), "danger", ruim)
            self.assertEqual(_destino(resp), f"/locacoes/{loc}")
        self.assertEqual(self._data(loc), "2024-07-18")
        self.assertEqual(self._pend(p)[0], 0)

    def test_contrato_do_sistema_nao_e_alterado_por_aqui(self):
        loc = self._locacao(origem="sistema", data="2026-09-01")
        resp = locacoes.atualizar_data(loc, data_evento="2013-01-11")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("contratos migrados", _msg(resp))
        self.assertEqual(self._data(loc), "2026-09-01")

    def test_contrato_inexistente(self):
        resp = locacoes.atualizar_data(9999, data_evento="2013-01-11")
        self.assertEqual((_tipo(resp), _destino(resp), _msg(resp)), ("danger", "/locacoes", "Contrato não encontrado. Volte à lista e abra de novo."))


class TestMapearOEquipamentoDosItensMigrados(Base):
    def setUp(self):
        super().setUp()
        self.loc = self._locacao()
        self.item_sem = self._item(self.loc, "Plataforas metálicas", equipamento=None)
        self.item_com = self._item(self.loc, "Cavaletes", equipamento=self.cavaletes)
        self.p_item = self._pendencia("locacao_item", self.item_sem, "Plataforas metálicas", motivo="Item não mapeado ao catálogo")

    def _salvar(self, *pares):
        return locacoes.atualizar_equipamentos_dos_itens(
            self.loc, item_id=[p[0] for p in pares], equipamento_id=[str(p[1]) for p in pares])

    def test_mapeia_o_item_e_ele_sai_da_fila(self):
        resp = self._salvar((self.item_sem, self.plataforma), (self.item_com, self.cavaletes))
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Equipamento atualizado."))
        self.assertEqual(self._equip(self.item_sem), self.plataforma)
        self.assertEqual(self._equip(self.item_com), self.cavaletes)  # o que não mudou fica
        self.assertEqual(self._pend(self.p_item)[0], 1)
        self.assertEqual(self._revisao(self.loc), "confirmado")

    def test_corrige_um_item_que_ja_estava_mapeado_errado(self):
        resp = self._salvar((self.item_sem, ""), (self.item_com, self.plataforma))
        self.assertEqual(_msg(resp), "Equipamento atualizado.")
        self.assertEqual(self._equip(self.item_com), self.plataforma)
        self.assertEqual(self._pend(self.p_item)[0], 0)  # o item sem equipamento continua na fila

    def test_varios_itens_de_uma_vez(self):
        resp = self._salvar((self.item_sem, self.plataforma), (self.item_com, self.plataforma))
        self.assertEqual(_msg(resp), "Equipamentos atualizados (2 itens).")

    def test_sem_mudanca_nao_grava_nada(self):
        resp = self._salvar((self.item_sem, ""), (self.item_com, self.cavaletes))
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Nenhum equipamento foi alterado."))
        self.assertIsNone(self._equip(self.item_sem))
        self.assertEqual(self._pend(self.p_item)[0], 0)

    def test_desmapear_um_item_nao_reabre_nem_apaga_a_pendencia(self):
        self.conn.execute("UPDATE revisao_pendente SET resolvido=1")
        self._salvar((self.item_sem, ""), (self.item_com, ""))
        self.assertIsNone(self._equip(self.item_com))
        self.assertEqual(self._pend(self.p_item)[0], 1)

    def test_equipamento_que_nao_existe_recusa_tudo(self):
        resp = self._salvar((self.item_sem, self.plataforma), (self.item_com, 99999))
        self.assertEqual(_tipo(resp), "danger")
        self.assertIsNone(self._equip(self.item_sem))  # nem o primeiro foi gravado
        self.assertEqual(self._equip(self.item_com), self.cavaletes)

    def test_item_de_outro_contrato_recusa_tudo(self):
        outro_contrato = self._locacao()
        item_de_fora = self._item(outro_contrato, "Escoras")
        resp = self._salvar((self.item_sem, self.plataforma), (item_de_fora, self.cavaletes))
        self.assertEqual(_tipo(resp), "danger")
        self.assertIsNone(self._equip(self.item_sem))
        self.assertIsNone(self._equip(item_de_fora))

    def test_listas_de_tamanhos_diferentes_recusam(self):
        resp = locacoes.atualizar_equipamentos_dos_itens(self.loc, item_id=[self.item_sem, self.item_com], equipamento_id=[str(self.cavaletes)])
        self.assertEqual(_tipo(resp), "danger")

    def test_contrato_do_sistema_nao_e_alterado_por_aqui(self):
        sistema = self._locacao(origem="sistema")
        item = self._item(sistema, "Cavaletes", equipamento=self.cavaletes)
        resp = locacoes.atualizar_equipamentos_dos_itens(sistema, item_id=[item], equipamento_id=[str(self.plataforma)])
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(self._equip(item), self.cavaletes)

    def test_contrato_inexistente(self):
        resp = locacoes.atualizar_equipamentos_dos_itens(9999, item_id=[], equipamento_id=[])
        self.assertEqual((_tipo(resp), _destino(resp)), ("danger", "/locacoes"))


class _Zeros:
    """Os totais financeiros de um contrato do sistema, todos zerados (só a tela do contrato migrado importa aqui)."""

    def __getattr__(self, nome):
        return 0


def _tela(origem="migrado", itens=None, **locacao):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    dados = {"id": 12, "numero_original": "96001", "numero_contrato": None, "numero_sistema": None, "origem": origem,
             "data_evento": "2024-07-18", "cliente_id": None, "cliente_nome": None, "status_revisao": "pendente",
             "status_operacional": "encerrado", "status_financeiro": "pago", "valor_total": 0, "excecao_restricao_em": None}
    dados.update(locacao)
    itens = itens if itens is not None else [
        {"id": 1, "descricao_original": "Cavaletes", "equipamento_id": 5, "equipamento_nome": "Cavaletes", "numero_controle": None,
         "quantidade_contratada": 1, "valor_total_item": 0, "valor_calculado": 0},
        {"id": 2, "descricao_original": "Plataforas metálicas", "equipamento_id": None, "equipamento_nome": None, "numero_controle": None,
         "quantidade_contratada": 1, "valor_total_item": 0, "valor_calculado": 0},
    ]
    return env.get_template("locacoes_detalhe.html").render(
        locacao=dados, itens=itens, pendencias=[], historico=[], renovacoes=[], saldo_itens=[], saldo_total_em_posse=0,
        financeiro=(_Zeros() if origem == "sistema" else None), contas_contrato=[], os_contrato=[], status_label=("Devolvido", "pill-ok"), status_efetivo="encerrado",
        valor_exibicao=0, pode_marcar_nao_devolvido=False, remessa_cobrada={}, periodo_nomes={}, previa_renovacao_json="{}",
        equipamentos_catalogo=[{"id": 5, "nome": "Cavaletes"}, {"id": 6, "nome": "Plataforma Cavalete"}], hoje_iso="2026-09-29")


class TestTelaDoContratoMigrado(unittest.TestCase):
    def test_a_data_tem_o_lapis_e_o_campo_de_data(self):
        html = _tela()
        self.assertIn('id="btn-editar-data"', html)
        self.assertRegex(html, r'<form method="post" action="/locacoes/12/data" id="form-data-evento"')
        self.assertRegex(html, r'<input type="date" name="data_evento" id="input-data-evento" required min="1990-01-01" max="2026-09-29" value="2024-07-18"')
        self.assertIn('id="btn-cancelar-data"', html)

    def test_data_ilegivel_abre_o_campo_vazio(self):
        html = _tela(data_evento=None)
        self.assertRegex(html, r'id="input-data-evento"[^>]*value=""')
        self.assertNotIn('value="None"', html)

    def test_cada_item_ganha_a_lista_do_catalogo_dentro_de_um_formulario(self):
        html = _tela()
        self.assertEqual(html.count('<form method="post" action="/locacoes/12/equipamentos">'), 1)
        self.assertEqual(len(re.findall(r'<select name="equipamento_id"', html)), 2)
        self.assertEqual(re.findall(r'<input type="hidden" name="item_id" value="(\d+)">', html), ["1", "2"])
        self.assertIn("Salvar equipamentos", html)
        # o item já mapeado mostra o equipamento escolhido; o outro fica em "não mapeado" e com o aviso
        self.assertRegex(html, r'<option value="5" selected>Cavaletes</option>')
        self.assertEqual(html.count('<span class="pill pill-warn">não mapeado</span>'), 1)
        self.assertEqual(html.count("— não mapeado —"), 2)

    def test_o_formulario_dos_itens_envolve_a_tabela_e_o_botao_e_nao_ha_formulario_dentro_de_formulario(self):
        html = _tela()
        profundidade = 0
        for m in re.finditer(r"<(/?)form\b", html):
            profundidade += -1 if m.group(1) else 1
            self.assertIn(profundidade, (0, 1))
        abre = html.index('action="/locacoes/12/equipamentos"')
        self.assertTrue(abre < html.index('name="item_id"') < html.index("Salvar equipamentos") < html.index("</form>", abre))

    def test_a_lista_de_equipamento_usa_classe_e_nao_max_width_inline(self):
        html = _tela()
        self.assertEqual(html.count('class="select-equipamento"'), 2)
        self.assertNotIn("max-width", html.split('<select name="equipamento_id"')[1].split("</select>")[0])
        css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".select-equipamento{max-width:260px;}", css)

    def test_contrato_sem_itens_nao_mostra_formulario_de_equipamentos(self):
        html = _tela(itens=[])
        self.assertNotIn("/locacoes/12/equipamentos", html)
        self.assertIn("Nenhum item neste contrato", html)

    def test_contrato_do_sistema_continua_sem_edicao_de_data_nem_de_equipamento(self):
        html = _tela(origem="sistema")
        self.assertNotIn("btn-editar-data", html)
        self.assertNotIn("form-data-evento", html)
        self.assertNotIn('name="equipamento_id"', html)
        self.assertNotIn("/equipamentos\"", html.replace('href="/equipamentos"', ""))
        self.assertIn("Plataforas metálicas", html)
        self.assertEqual(html.count('<span class="pill pill-warn">não mapeado</span>'), 1)


if __name__ == "__main__":
    unittest.main()
