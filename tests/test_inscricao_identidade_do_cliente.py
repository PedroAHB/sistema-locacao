"""Testes do campo "Inscrição estadual / Identidade" no cadastro do cliente.

- campo opcional e de texto livre (cada estado escreve a inscrição de um jeito; o RG pode ter letras, pontos, hífen e o
  órgão emissor); só o tamanho é limitado (40 caracteres), com mensagem simples, e nada é salvo quando passa disso;
- coluna nova `inscricao_identidade` em clientes: no schema.sql (bancos novos) e em ensure_schema_upgrades (bancos que já
  existem, e backups antigos importados), sem mexer nos dados que já estão lá;
- as rotas de cadastro (novo) e de edição gravam e limpam o campo;
- a tela de cadastro/edição tem o campo (no cadastro novo ao lado do Telefone, na edição sozinho na linha); a ficha do
  cliente mostra o valor logo abaixo do CPF/CNPJ, só quando preenchido, com o rótulo certo para o tipo do cliente
  (Identidade / Inscrição estadual).

Roda sobre bancos SQLite em memória ou em pasta temporária criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import SCHEMA_PATH
from app.routers import clientes
from tests.ajuda_cliente import cpf_de_teste, cpf_gravado
from app.utils import LIMITE_INSCRICAO_IDENTIDADE, validar_inscricao_identidade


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


class TestValidarInscricaoIdentidade(unittest.TestCase):
    def test_vazio_e_valido(self):
        for vazio in ("", "   ", None):
            self.assertIsNone(validar_inscricao_identidade(vazio))

    def test_texto_livre_e_aceito_como_foi_digitado(self):
        for digitado in ("123.456.789.012", "SP-12.345.678 SSP/SP", "ISENTO", "isento", "062.307.904/0081", "12345678"):
            self.assertIsNone(validar_inscricao_identidade(digitado), digitado)

    def test_o_limite_e_de_40_caracteres_sem_contar_espacos_das_pontas(self):
        self.assertEqual(LIMITE_INSCRICAO_IDENTIDADE, 40)
        self.assertIsNone(validar_inscricao_identidade("A" * 40))
        self.assertIsNone(validar_inscricao_identidade("  " + "A" * 40 + "  "))
        erro = validar_inscricao_identidade("A" * 41)
        self.assertIsNotNone(erro)
        self.assertIn("41 caracteres", erro)
        self.assertIn("máximo é 40", erro)


class TestColunaNoBanco(unittest.TestCase):
    def test_o_schema_de_um_banco_novo_ja_tem_a_coluna(self):
        colunas = {r["name"] for r in _conn().execute("PRAGMA table_info(clientes)")}
        self.assertIn("inscricao_identidade", colunas)

    def test_um_banco_antigo_ganha_a_coluna_sem_perder_dados(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "antigo.db"
            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO clientes (nome, cidade, cep) VALUES ('Cliente antigo', 'Campinas', '13010-000')")
            conn.execute("ALTER TABLE clientes DROP COLUMN inscricao_identidade")  # como o banco era antes desta mudança
            conn.commit()
            conn.close()
            self.assertNotIn("inscricao_identidade", self._colunas(caminho))

            database_mod.atualizar_esquema_do_arquivo(caminho)
            database_mod.atualizar_esquema_do_arquivo(caminho)  # de novo: idempotente

            self.assertIn("inscricao_identidade", self._colunas(caminho))
            conn = sqlite3.connect(caminho)
            linha = conn.execute("SELECT nome, cidade, cep, inscricao_identidade FROM clientes").fetchall()
            conn.close()
            self.assertEqual(linha, [("Cliente antigo", "Campinas", "13010-000", None)])

    @staticmethod
    def _colunas(caminho):
        conn = sqlite3.connect(caminho)
        try:
            return {r[1] for r in conn.execute("PRAGMA table_info(clientes)")}
        finally:
            conn.close()


class TestRotasGravamOCampo(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _novo(self, **extra):
        dados = dict(nome="Fulano", tipo_pessoa="PF", cpf_cnpj=cpf_de_teste(), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     telefone="", observacoes="", cep="13010-000", inscricao_identidade="")
        dados.update(extra)
        return clientes.novo_salvar(**dados)

    def _editar(self, cid, **extra):
        dados = dict(nome="Fulano", tipo_pessoa="PF", cpf_cnpj=cpf_gravado(self.conn, cid), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     observacoes="", cep="13010-000", inscricao_identidade="")
        dados.update(extra)
        return clientes.editar_salvar(cid, **dados)

    def _valor(self, cid):
        return self.conn.execute("SELECT inscricao_identidade FROM clientes WHERE id=?", (cid,)).fetchone()[0]

    def test_cadastrar_com_o_campo_guarda_o_texto_como_foi_digitado_sem_espacos_nas_pontas(self):
        resp = self._novo(inscricao_identidade="  SP-12.345.678 SSP/SP  ")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._valor(1), "SP-12.345.678 SSP/SP")

    def test_cadastrar_sem_o_campo_guarda_vazio_de_verdade(self):
        for vazio in ("", "   "):
            self.conn.execute("DELETE FROM clientes")
            self._novo(inscricao_identidade=vazio)
            self.assertIsNone(self.conn.execute("SELECT inscricao_identidade FROM clientes").fetchone()[0])

    def test_cadastrar_com_texto_grande_demais_recusa_e_nao_cria_o_cliente(self):
        resp = self._novo(inscricao_identidade="9" * 41)
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(_destino(resp), "/clientes/novo")
        self.assertIn("máximo é 40", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 0)

    def test_cadastrar_com_o_campo_nao_mexe_nos_outros_dados(self):
        self._novo(inscricao_identidade="123.456.789.012", telefone="19999990000")
        c = self.conn.execute("SELECT * FROM clientes WHERE id=1").fetchone()
        self.assertEqual((c["nome"], c["endereco"], c["cidade"], c["uf"], c["cep"], c["origem"]),
                         ("Fulano", "Rua A, 10", "Campinas", "SP", "13010-000", "sistema"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM cliente_telefones").fetchone()[0], 1)

    def test_editar_coloca_troca_e_limpa_o_campo(self):
        self._novo()
        self._editar(1, inscricao_identidade="SP-1.234.567")
        self.assertEqual(self._valor(1), "SP-1.234.567")
        self._editar(1, inscricao_identidade="123.456.789.012")
        self.assertEqual(self._valor(1), "123.456.789.012")
        self._editar(1, inscricao_identidade="")
        self.assertIsNone(self._valor(1))

    def test_editar_com_texto_grande_demais_recusa_e_nao_muda_nada(self):
        self._novo(inscricao_identidade="ISENTO")
        resp = self._editar(1, inscricao_identidade="9" * 41, cidade="Outra")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(_destino(resp), "/clientes/1/editar")
        linha = self.conn.execute("SELECT inscricao_identidade, cidade FROM clientes WHERE id=1").fetchone()
        self.assertEqual((linha[0], linha[1]), ("ISENTO", "Campinas"))

    def test_salvar_a_edicao_sem_mexer_no_campo_mantem_o_que_estava(self):
        self._novo(inscricao_identidade="ISENTO")
        self._editar(1, inscricao_identidade="ISENTO", cidade="Campinas")
        linha = self.conn.execute("SELECT inscricao_identidade, cidade FROM clientes WHERE id=1").fetchone()
        self.assertEqual((linha[0], linha[1]), ("ISENTO", "Campinas"))

    def test_o_documento_e_o_cep_invalidos_continuam_sendo_recusados(self):
        self.assertIn("CPF", _msg(self._novo(tipo_pessoa="PF", cpf_cnpj="123", inscricao_identidade="ISENTO")))
        self.assertIn("CEP", _msg(self._novo(cep="12", inscricao_identidade="ISENTO")))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 0)


def _render(nome, **ctx):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template(nome).render(**ctx)


CLIENTE = {"id": 7, "nome": "ACME", "tipo_pessoa": "PJ", "cpf_cnpj": "17.234.567/0001-89", "inscricao_identidade": "123.456.789.012",
           "endereco": "Rua A, 10", "cidade": "Campinas", "uf": "SP", "cep": "13010-000", "observacoes": None, "restricao": 0,
           "ativo": 1, "origem": "sistema", "status_revisao": "confirmado", "restricao_motivo": None}


def _ficha(**cliente):
    return _render("clientes_detalhe.html", cliente=dict(CLIENTE, **cliente), telefones=[], locacoes_linhas=[], contas=[],
                   pendencias=[], total_aberto=0, total_locacoes=0, pagina=1, total_paginas=1)


class TestFormularioTemOCampo(unittest.TestCase):
    def test_o_campo_existe_no_cadastro_novo_e_na_edicao_e_nao_e_obrigatorio(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertIn('<label for="inscricao_identidade">Inscrição estadual / Identidade</label>', html)
            campo = re.search(r'<input type="text" name="inscricao_identidade"[^>]*>', html).group(0)
            self.assertIn('id="inscricao_identidade"', campo)
            self.assertIn('maxlength="40"', campo)
            self.assertNotIn("required", campo)

    def test_no_cadastro_novo_ele_ocupa_o_espaco_ao_lado_do_telefone(self):
        html = _render("clientes_form.html", cliente=None)
        self.assertLess(html.index('name="telefone"'), html.index('name="inscricao_identidade"'))
        self.assertLess(html.index('name="inscricao_identidade"'), html.index('name="endereco"'))
        self.assertNotIn('aria-hidden="true"></div>', html)  # a célula vazia que havia ao lado do Telefone deixou de existir

    def test_fica_logo_abaixo_do_cpf_cnpj(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertLess(html.index('name="cpf_cnpj"'), html.index('name="inscricao_identidade"'))

    def test_edicao_mostra_o_valor_guardado_e_vazio_nao_vira_none(self):
        self.assertIn('value="123.456.789.012"', _render("clientes_form.html", cliente=CLIENTE))
        sem = _render("clientes_form.html", cliente=dict(CLIENTE, inscricao_identidade=None))
        self.assertRegex(sem, r'name="inscricao_identidade"[^>]*value=""')
        self.assertNotIn('value="None"', sem)

    def test_texto_com_aspas_e_sinais_de_html_nao_quebra_a_tela(self):
        html = _render("clientes_form.html", cliente=dict(CLIENTE, inscricao_identidade='"><script>x</script>'))
        self.assertNotIn("<script>x</script>", html)
        self.assertIn("&#34;&gt;&lt;script&gt;x&lt;/script&gt;", html)


class TestFichaDoClienteMostraOCampo(unittest.TestCase):
    def test_aparece_logo_abaixo_do_cpf_cnpj(self):
        html = _ficha()
        self.assertIn("17.234.567/0001-89", html)
        self.assertIn("123.456.789.012", html)
        self.assertLess(html.index("17.234.567/0001-89"), html.index("123.456.789.012"))
        self.assertLess(html.index("123.456.789.012"), html.index("<h2>Contato</h2>"))  # ainda no cabeçalho, antes dos cartões
        self.assertRegex(html, r'<div class="desc">Inscrição estadual: 123\.456\.789\.012</div>')

    def test_o_rotulo_acompanha_o_tipo_do_cliente(self):
        casos = {"PF": "Identidade", "PJ": "Inscrição estadual", "PENDENTE": "Inscrição estadual / Identidade"}
        for tipo, rotulo in casos.items():
            html = _ficha(tipo_pessoa=tipo, inscricao_identidade="SP-12.345.678")
            self.assertIn(f'<div class="desc">{rotulo}: SP-12.345.678</div>', html, tipo)

    def test_sem_o_campo_preenchido_nada_aparece_na_ficha(self):
        for vazio in (None, ""):
            html = _ficha(inscricao_identidade=vazio)
            self.assertNotIn("Identidade", html)
            self.assertNotIn("Inscrição", html)

    def test_cliente_sem_documento_tambem_mostra_o_campo(self):
        html = _ficha(cpf_cnpj=None, tipo_pessoa="PF", inscricao_identidade="SP-12.345.678")
        self.assertIn("sem documento", html)
        self.assertIn("Identidade: SP-12.345.678", html)

    def test_texto_com_sinais_de_html_e_escrito_como_texto(self):
        html = _ficha(inscricao_identidade="<b>x</b>")
        self.assertNotIn("<b>x</b>", html)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)


if __name__ == "__main__":
    unittest.main()
