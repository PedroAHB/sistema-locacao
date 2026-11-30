"""Teste de app/routers/calculadora.py: o campo "Endereço da obra / local" do formulário de
contrato passa a ser preenchido em 4 subcampos (rua/número, bairro, cidade, UF) em vez de um único
texto livre. Por trás, continua sendo salvo como um único texto em locacoes.endereco_evento — sem
mudar o banco — para não quebrar a busca "Obra/local" nem o restante do sistema que já lê esse
campo. _montar_endereco_obra faz a junção ao salvar; _dividir_endereco_obra faz o inverso ao reabrir
o formulário de edição, inclusive para endereços antigos em texto livre (que caem inteiros no
campo "rua").

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
import app.main as main_mod
from app.utils import apresentacao as apresentacao_mod
from app.routers import calculadora


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class _RequestFake:
    query_params = {}

    class state:
        usuario = "Teste"


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class TestMontarEDividirEnderecoObra(unittest.TestCase):
    def test_monta_com_os_4_campos_preenchidos(self):
        texto = calculadora._montar_endereco_obra("Rua dos Ipês, 75", "Centro", "Campinas", "SP")
        self.assertEqual(texto, "Rua dos Ipês, 75, Centro — Campinas/SP")

    def test_monta_omitindo_partes_vazias(self):
        self.assertEqual(calculadora._montar_endereco_obra("Rua X", "", "", ""), "Rua X")
        self.assertEqual(calculadora._montar_endereco_obra("", "", "Campinas", "SP"), "Campinas/SP")
        self.assertEqual(calculadora._montar_endereco_obra("", "Centro", "", ""), "Centro")

    def test_monta_com_tudo_vazio_retorna_none(self):
        self.assertIsNone(calculadora._montar_endereco_obra("", "  ", "", ""))

    def test_divide_um_endereco_montado_pelo_proprio_formulario(self):
        self.assertEqual(
            calculadora._dividir_endereco_obra("Rua dos Ipês, 75, Centro — Campinas/SP"),
            {"rua": "Rua dos Ipês, 75", "bairro": "Centro", "cidade": "Campinas", "uf": "SP"},
        )

    def test_divide_texto_livre_antigo_cai_inteiro_na_rua(self):
        self.assertEqual(
            calculadora._dividir_endereco_obra("Obra do Centro Comercial, perto do posto"),
            {"rua": "Obra do Centro Comercial, perto do posto", "bairro": "", "cidade": "", "uf": ""},
        )

    def test_divide_vazio_ou_none(self):
        vazio = {"rua": "", "bairro": "", "cidade": "", "uf": ""}
        self.assertEqual(calculadora._dividir_endereco_obra(None), vazio)
        self.assertEqual(calculadora._dividir_endereco_obra(""), vazio)

    def test_ida_e_volta_preserva_os_4_campos(self):
        texto = calculadora._montar_endereco_obra("Av. Central, 10", "Jardim Primavera", "Campinas", "sp")
        self.assertEqual(
            calculadora._dividir_endereco_obra(texto),
            {"rua": "Av. Central, 10", "bairro": "Jardim Primavera", "cidade": "Campinas", "uf": "sp"},
        )


class TestGerarContratoComEnderecoEmSubcampos(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(calculadora, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 1000)"
        ).lastrowid

    def _gerar(self, **campos):
        base = dict(
            cliente_id=self.cli, numero_contrato="54200",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"], numero_controle=[""],
        )
        base.update(campos)
        return calculadora.gerar(_RequestFake(), **base)

    def _endereco_gravado(self, numero_contrato="54200"):
        row = self.conn.execute(
            "SELECT endereco_evento FROM locacoes WHERE numero_contrato=?", (numero_contrato,)
        ).fetchone()
        return row["endereco_evento"]

    def test_gerar_com_endereco_completo(self):
        self._gerar(obra_rua="Rua dos Ipês, 75", obra_bairro="Centro", obra_cidade="Campinas", obra_uf="SP")
        self.assertEqual(self._endereco_gravado(), "Rua dos Ipês, 75, Centro — Campinas/SP")

    def test_gerar_sem_nenhum_subcampo_nao_quebra_e_grava_null(self):
        # os 4 subcampos vazios: endereco_evento vira None — antes desta correção, chamar
        # .strip() nesse None quebrava a rota com AttributeError
        self._gerar()
        self.assertIsNone(self._endereco_gravado())


class TestEditarContratoComEnderecoEmSubcampos(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(calculadora, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher2 = mock.patch.object(apresentacao_mod, "get_connection", lambda: self.conn)
        patcher2.start()
        self.addCleanup(patcher2.stop)

        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 1000)"
        ).lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                     data_evento, data_hora_inicio, data_devolucao_prevista, valor_total,
                                     valor_original, desconto, endereco_evento)
               VALUES (?, '54201', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00',
                       '2026-10-01 10:00', 1000, 1000, 0, 'Rua Antiga, 1, Centro — Campinas/SP')""",
            (self.cli,),
        ).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, "
            "valor_unitario, valor_calculado) VALUES (?, ?, 'Roçadeira', 1, 'diaria', 1000, 1000)",
            (self.loc, self.equip),
        ).lastrowid

    def _editar(self, **campos):
        base = dict(
            cliente_id=self.cli, numero_contrato="54201",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"],
            numero_controle=[""], item_id=[str(self.item)],
        )
        base.update(campos)
        return calculadora.editar(_RequestFake(), self.loc, **base)

    def _endereco_gravado(self):
        return self.conn.execute(
            "SELECT endereco_evento FROM locacoes WHERE id=?", (self.loc,)
        ).fetchone()["endereco_evento"]

    def test_editar_atualiza_o_endereco_a_partir_dos_4_subcampos(self):
        resp = self._editar(obra_rua="Av. Nova, 200", obra_bairro="Jardim Primavera", obra_cidade="Campinas", obra_uf="SP")
        self.assertIn("Contrato atualizado", _msg(resp))
        self.assertEqual(self._endereco_gravado(), "Av. Nova, 200, Jardim Primavera — Campinas/SP")

    def test_editar_limpando_todos_os_subcampos_grava_null_sem_quebrar(self):
        # antes desta correção: endereco_evento.strip() com endereco_evento=None
        # (todos os subcampos vazios) derrubava a rota com AttributeError
        resp = self._editar()
        self.assertIn("Contrato atualizado", _msg(resp))
        self.assertIsNone(self._endereco_gravado())

    def test_form_get_reabre_o_endereco_existente_dividido_nos_4_subcampos(self):
        capturado = {}

        def _fake_template_response(request, nome, ctx):
            capturado.update(ctx)
            return "resposta-fake"

        patcher = mock.patch.object(main_mod.templates, "TemplateResponse", _fake_template_response)
        patcher.start()
        self.addCleanup(patcher.stop)

        calculadora.form(_RequestFake(), locacao_id=self.loc)
        self.assertEqual(
            capturado["obra"],
            {"rua": "Rua Antiga, 1", "bairro": "Centro", "cidade": "Campinas", "uf": "SP"},
        )


if __name__ == "__main__":
    unittest.main()
