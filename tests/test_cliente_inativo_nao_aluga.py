"""Testes: cliente inativo não recebe contrato novo ("Reative o cliente para alugar").

Antes, "Inativar" só escondia o cliente das listas: a ficha dele continuava com o botão "+ Novo contrato", a Calculadora
abria com ele já escolhido e o servidor aceitava o contrato (reproduzido na auditoria de 30/09/2026). Agora:

- contrato novo para cliente inativo é recusado, com "Reative o cliente para alugar" e volta para a ficha (onde está o
  botão Reativar); isso vem antes da regra de restrição: um cliente restrito e inativo é reativado primeiro e só então
  cai na autorização da exceção;
- a tela da Calculadora aberta com um cliente inativo já escolhido também volta para a ficha;
- editar um contrato só é barrado quando ele passa para OUTRO cliente inativo: o mesmo cliente, mesmo inativo, segue
  editável (os contratos antigos dele não são bloqueados);
- na ficha do cliente inativo, no lugar do botão "+ Novo contrato" aparece "Reative o cliente para alugar".

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import calculadora, clientes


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


class _RequestFake:
    class state:
        usuario = "Teste"


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    return _consulta(resposta).get("tipo", [""])[0]


def _destino(resposta):
    return urlparse(resposta.headers["location"]).path


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        for modulo in (calculadora, clientes):
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ativo = self._cliente("Cliente Ativo")
        self.inativo = self._cliente("Cliente Inativo", ativo=0)
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 100)").lastrowid

    def _cliente(self, nome, ativo=1, restricao=0, motivo=None):
        return self.conn.execute(
            "INSERT INTO clientes (nome, ativo, restricao, restricao_motivo) VALUES (?, ?, ?, ?)",
            (nome, ativo, restricao, motivo)).lastrowid

    def _gerar(self, cliente_id, numero="C-1", **extra):
        dados = dict(
            cliente_id=cliente_id, numero_contrato=numero, obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-29T08:00", data_hora_termino_prevista="2026-10-06T08:00",
            desconto=0, acrescimo=0, frete=0, equipamento_id=[self.equip], quantidade=[1], periodo=["semana"],
            numero_controle=[""], excecao_restricao="", excecao_motivo="", confirmar_desconto="")
        dados.update(extra)
        return calculadora.gerar(_RequestFake(), **dados)

    def _n_contratos(self):
        return self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0]


class TestContratoNovoParaClienteInativo(Base):
    def test_cliente_inativo_nao_recebe_contrato_novo(self):
        resp = self._gerar(self.inativo)
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Reative o cliente para alugar", _msg(resp))
        self.assertIn('"Cliente Inativo" está inativo', _msg(resp))
        self.assertEqual(self._n_contratos(), 0)

    def test_a_recusa_leva_para_a_ficha_onde_esta_o_botao_reativar(self):
        resp = self._gerar(self.inativo)
        self.assertEqual(_destino(resp), f"/clientes/{self.inativo}")

    def test_cliente_ativo_continua_recebendo_contrato(self):
        resp = self._gerar(self.ativo)
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._n_contratos(), 1)

    def test_reativado_o_cliente_o_contrato_sai(self):
        self.assertEqual(_tipo(self._gerar(self.inativo)), "danger")
        resp = clientes.inativar(self.inativo)  # o botão Reativar
        self.assertIn("reativado", resp.headers["location"].lower())
        self.assertEqual(_tipo(self._gerar(self.inativo)), "success")
        self.assertEqual(self._n_contratos(), 1)

    def test_a_recusa_nao_grava_nada_do_contrato(self):
        self._gerar(self.inativo)
        for tabela in ("locacao_itens", "contas_receber"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0], 0, tabela)

    def test_cliente_inativo_e_restrito_pede_para_reativar_antes_da_restricao(self):
        restrito = self._cliente("Restrito", ativo=0, restricao=1, motivo="não recebido")
        resp = self._gerar(restrito)
        self.assertIn("Reative o cliente para alugar", _msg(resp))
        self.assertNotIn("restrição", _msg(resp))
        # reativado, cai na regra da restrição, como sempre foi
        clientes.inativar(restrito)
        resp = self._gerar(restrito)
        self.assertIn("restrição", _msg(resp))
        self.assertEqual(self._n_contratos(), 0)
        # e com a autorização e o motivo, o contrato sai e a exceção fica registrada
        resp = self._gerar(restrito, excecao_restricao="1", excecao_motivo="pagou tudo")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self.conn.execute("SELECT excecao_restricao_por FROM locacoes").fetchone()[0], "Teste")

    def test_cliente_inexistente_continua_com_a_mensagem_de_antes(self):
        resp = self._gerar(99999)
        self.assertIn("Selecione um cliente válido", _msg(resp))


class TestTelaDaCalculadoraComClienteInativo(Base):
    def test_abrir_a_calculadora_com_um_cliente_inativo_volta_para_a_ficha(self):
        resp = calculadora.form(None, cliente_id=self.inativo)
        self.assertEqual(_destino(resp), f"/clientes/{self.inativo}")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Reative o cliente para alugar", _msg(resp))


class TestEditarContratoComClienteInativo(Base):
    def setUp(self):
        super().setUp()
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'ANT-1', 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', 100, 100)""",
            (self.ativo,)).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, valor_unitario, valor_calculado) "
            "VALUES (?, ?, 'Roçadeira', 1, 'diaria', 100, 100)", (self.loc, self.equip)).lastrowid

    def _editar(self, cliente_id):
        return calculadora.editar(
            _RequestFake(), self.loc, cliente_id=cliente_id, numero_contrato="ANT-1", obra_rua="", obra_bairro="",
            obra_cidade="", obra_uf="", data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0, equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"],
            numero_controle=[""], item_id=[str(self.item)])

    def _cliente_do_contrato(self):
        return self.conn.execute("SELECT cliente_id FROM locacoes WHERE id=?", (self.loc,)).fetchone()[0]

    def test_passar_o_contrato_para_um_cliente_inativo_e_recusado(self):
        resp = self._editar(self.inativo)
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Reative o cliente para alugar", _msg(resp))
        self.assertEqual(_destino(resp), "/calculadora")
        self.assertEqual(_consulta(resp)["locacao_id"], [str(self.loc)])  # volta para a edição deste contrato
        self.assertEqual(self._cliente_do_contrato(), self.ativo)

    def test_passar_o_contrato_para_outro_cliente_ativo_continua_funcionando(self):
        outro = self._cliente("Outro Ativo")
        resp = self._editar(outro)
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._cliente_do_contrato(), outro)

    def test_contrato_antigo_do_mesmo_cliente_segue_editavel_mesmo_com_o_cliente_inativo(self):
        self.conn.execute("UPDATE clientes SET ativo=0 WHERE id=?", (self.ativo,))
        resp = self._editar(self.ativo)
        self.assertEqual(_tipo(resp), "success")
        self.assertIn("Contrato atualizado", _msg(resp))
        self.assertEqual(self._cliente_do_contrato(), self.ativo)


def _render(nome, **ctx):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template(nome).render(**ctx)


CLIENTE = {"id": 7, "nome": "ACME", "tipo_pessoa": "PJ", "cpf_cnpj": None, "inscricao_identidade": None, "endereco": None,
           "cidade": None, "uf": None, "cep": None, "observacoes": None, "restricao": 0, "ativo": 1, "origem": "sistema",
           "status_revisao": "confirmado", "restricao_motivo": None}


def _ficha(**cliente):
    return _render("clientes_detalhe.html", cliente=dict(CLIENTE, **cliente), telefones=[], locacoes_linhas=[], contas=[],
                   pendencias=[], total_aberto=0, total_locacoes=0, pagina=1, total_paginas=1)


class TestFichaDoCliente(unittest.TestCase):
    def test_cliente_ativo_tem_o_botao_novo_contrato(self):
        html = _ficha()
        self.assertIn('href="/calculadora?cliente_id=7"', html)
        self.assertIn("+ Novo contrato", html)
        self.assertNotIn("Reative o cliente para alugar", html)

    def test_cliente_inativo_nao_tem_o_botao_e_mostra_como_seguir(self):
        html = _ficha(ativo=0)
        self.assertNotIn("/calculadora?cliente_id=", html)
        self.assertNotIn("+ Novo contrato", html)
        self.assertIn("Reative o cliente para alugar", html)

    def test_cliente_inativo_continua_com_o_botao_reativar_ao_lado(self):
        html = _ficha(ativo=0)
        self.assertRegex(html, r'action="/clientes/7/inativar"[\s\S]*?Reativar')
        self.assertLess(html.index("Reative o cliente para alugar"), html.index('action="/clientes/7/inativar"'))
        self.assertIn('href="/clientes/7/editar"', html)  # Editar segue no lugar

    def test_cliente_restrito_e_ativo_mantem_o_texto_de_exige_autorizacao(self):
        self.assertIn("+ Novo contrato (exige autorização)", _ficha(restricao=1))

    def test_cliente_restrito_e_inativo_mostra_o_caminho_da_reativacao(self):
        html = _ficha(restricao=1, ativo=0)
        self.assertNotIn("+ Novo contrato", html)
        self.assertIn("Reative o cliente para alugar", html)


if __name__ == "__main__":
    unittest.main()
