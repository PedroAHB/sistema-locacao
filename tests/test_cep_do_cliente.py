"""Testes do CEP no cadastro do cliente.

- campo opcional, guardado sempre como 00000-000 ("13010000", "13.010-000" e "13010-000" viram "13010-000");
  quantidade errada de números é recusada, com mensagem simples, e nada é salvo;
- coluna nova `cep` em clientes: no schema.sql (bancos novos) e em ensure_schema_upgrades (bancos que já existem, e
  backups antigos importados), sem mexer nos dados que já estão lá;
- as rotas de cadastro (novo) e de edição gravam e limpam o CEP;
- a tela de cadastro/edição tem o campo CEP ao lado do Endereço (mesma linha); a ficha do cliente mostra o CEP junto do
  endereço.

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

from tests.ajuda_js import com_o_javascript

import app.database as database_mod
from app.database import SCHEMA_PATH
from app.routers import clientes
from tests.ajuda_cliente import cpf_de_teste, cpf_gravado
from app.utils import formatar_cep, validar_cep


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


class TestValidarEFormatarCep(unittest.TestCase):
    def test_varios_jeitos_de_digitar_viram_o_mesmo_formato(self):
        for digitado in ("13010000", "13010-000", "13.010-000", " 13010-000 ", "13 010 000"):
            self.assertIsNone(validar_cep(digitado), digitado)
            self.assertEqual(formatar_cep(digitado), "13010-000", digitado)

    def test_vazio_e_valido_e_nao_guarda_nada(self):
        for vazio in ("", "   ", None):
            self.assertIsNone(validar_cep(vazio))
            self.assertIsNone(formatar_cep(vazio))

    def test_quantidade_errada_de_numeros_e_recusada_com_mensagem_simples(self):
        casos = {"1301": 4, "130100000": 9, "13010-00": 7, "abc": 0}
        for digitado, n in casos.items():
            erro = validar_cep(digitado)
            self.assertIsNotNone(erro, digitado)
            self.assertIn("deveria ter 8 números", erro)
            self.assertIn(f"tem {n}", erro)
            self.assertIn("13010-000", erro)  # o exemplo de como digitar
            self.assertIsNone(formatar_cep(digitado))


class TestColunaCepNoBanco(unittest.TestCase):
    def test_o_schema_de_um_banco_novo_ja_tem_a_coluna(self):
        colunas = {r["name"] for r in _conn().execute("PRAGMA table_info(clientes)")}
        self.assertIn("cep", colunas)

    def test_um_banco_antigo_ganha_a_coluna_sem_perder_dados(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "antigo.db"
            with mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}):
                database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO clientes (nome, cidade) VALUES ('Cliente antigo', 'Campinas')")
            conn.execute("ALTER TABLE clientes DROP COLUMN cep")  # como o banco era antes desta mudança
            conn.commit()
            conn.close()
            self.assertNotIn("cep", self._colunas(caminho))

            database_mod.atualizar_esquema_do_arquivo(caminho)
            database_mod.atualizar_esquema_do_arquivo(caminho)  # de novo: idempotente

            self.assertIn("cep", self._colunas(caminho))
            conn = sqlite3.connect(caminho)
            linha = conn.execute("SELECT nome, cidade, cep FROM clientes").fetchall()
            conn.close()
            self.assertEqual(linha, [("Cliente antigo", "Campinas", None)])

    @staticmethod
    def _colunas(caminho):
        conn = sqlite3.connect(caminho)
        try:
            return {r[1] for r in conn.execute("PRAGMA table_info(clientes)")}
        finally:
            conn.close()


class TestRotasGravamOCep(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _novo(self, **extra):
        dados = dict(nome="Fulano", tipo_pessoa="PF", cpf_cnpj=cpf_de_teste(), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     telefone="", observacoes="", cep="", inscricao_identidade="")
        dados.update(extra)
        return clientes.novo_salvar(**dados)

    def _editar(self, cid, **extra):
        dados = dict(nome="Fulano", tipo_pessoa="PF", cpf_cnpj=cpf_gravado(self.conn, cid), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     observacoes="", cep="", inscricao_identidade="")
        dados.update(extra)
        return clientes.editar_salvar(cid, **dados)

    def _cep(self, cid):
        return self.conn.execute("SELECT cep FROM clientes WHERE id=?", (cid,)).fetchone()["cep"]

    def test_cadastrar_com_cep_guarda_no_formato_padrao(self):
        resp = self._novo(cep="13010000")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._cep(1), "13010-000")

    def test_cadastrar_sem_cep_guarda_vazio(self):
        self._novo(cep="")
        self.assertIsNone(self._cep(1))

    def test_cadastrar_com_cep_incompleto_recusa_e_nao_cria_o_cliente(self):
        resp = self._novo(cep="1301")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(_destino(resp), "/clientes/novo")
        self.assertIn("deveria ter 8 números", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 0)

    def test_editar_coloca_troca_e_limpa_o_cep(self):
        self._novo()
        self._editar(1, cep="13.010-000")
        self.assertEqual(self._cep(1), "13010-000")
        self._editar(1, cep="13200-111")
        self.assertEqual(self._cep(1), "13200-111")
        self._editar(1, cep="")
        self.assertIsNone(self._cep(1))

    def test_editar_com_cep_invalido_recusa_e_nao_muda_nada(self):
        self._novo(cep="13010-000")
        resp = self._editar(1, cep="123", cidade="Outra")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(_destino(resp), "/clientes/1/editar")
        linha = self.conn.execute("SELECT cep, cidade FROM clientes WHERE id=1").fetchone()
        self.assertEqual((linha["cep"], linha["cidade"]), ("13010-000", "Campinas"))

    def test_o_documento_invalido_continua_sendo_recusado_primeiro(self):
        resp = self._novo(tipo_pessoa="PF", cpf_cnpj="123", cep="13010-000")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("CPF", _msg(resp))


def _render(nome, **ctx):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template(nome).render(**ctx)


CLIENTE = {"id": 7, "nome": "ACME", "tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": "Rua A, 10", "cidade": "Campinas",
           "uf": "SP", "cep": "13010-000", "observacoes": None, "restricao": 0, "ativo": 1, "origem": "sistema",
           "status_revisao": "confirmado", "restricao_motivo": None}


def _ficha(**cliente):
    return _render("clientes_detalhe.html", cliente=dict(CLIENTE, **cliente), telefones=[], locacoes_linhas=[], contas=[],
                   pendencias=[], total_aberto=0, total_locacoes=0, pagina=1, total_paginas=1)


class TestFormularioTemOCepAoLadoDoEndereco(unittest.TestCase):
    def test_campo_cep_existe_no_cadastro_novo_e_na_edicao(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertRegex(html, r'<input type="text" name="cep" id="cep"[^>]*inputmode="numeric"[^>]*maxlength="9"[^>]*placeholder="00000-000"')
            self.assertIn('<label for="cep">CEP</label>', html)

    def test_endereco_e_cep_dividem_a_mesma_linha_da_grade(self):
        html = _render("clientes_form.html", cliente=None)
        m = re.search(r'<div class="field">\s*<label for="campo-endereco">Endereço(?: <span class="req">obrigatório</span>)?</label>.*?</div>\s*<div class="field">\s*<label for="cep">CEP</label>', html, re.S)
        self.assertIsNotNone(m, "o Endereço (meia largura) tem de vir seguido do CEP, sem span-2")
        self.assertNotRegex(html, r'<div class="field span-2">\s*<label for="campo-endereco">Endereço(?: <span class="req">obrigatório</span>)?</label>')

    def test_no_cadastro_novo_o_telefone_nao_desloca_o_par_endereco_cep(self):
        # o Telefone só existe no cadastro novo: ele e a Inscrição estadual / Identidade fecham a linha, e o Endereço
        # (com o CEP ao lado) começa na linha de baixo
        html = _render("clientes_form.html", cliente=None)
        self.assertRegex(html, r'name="telefone"[^>]*>\s*</div>\s*<div class="field">\s*<label for="inscricao_identidade">[^<]*</label>\s*<input[^>]*>\s*</div>\s*<div class="field">\s*<label for="campo-endereco">Endereço(?: <span class="req">obrigatório</span>)?</label>')
        self.assertNotIn('aria-hidden="true"></div>', html)  # no cadastro novo não sobra célula vazia

    def test_na_edicao_uma_celula_vazia_depois_da_inscricao_mantem_o_par_endereco_cep(self):
        html = _render("clientes_form.html", cliente=CLIENTE)
        self.assertRegex(html, r'<label for="inscricao_identidade">[^<]*</label>\s*<input[^>]*>\s*</div>\s*(?:\{#.*?#\}\s*)?<div class="field" aria-hidden="true"></div>\s*<div class="field">\s*<label for="campo-endereco">Endereço(?: <span class="req">obrigatório</span>)?</label>')

    def test_edicao_mostra_o_cep_guardado_e_vazio_nao_vira_none(self):
        self.assertIn('name="cep" id="cep"', _render("clientes_form.html", cliente=CLIENTE))
        self.assertIn('value="13010-000"', _render("clientes_form.html", cliente=CLIENTE))
        sem_cep = _render("clientes_form.html", cliente=dict(CLIENTE, cep=None))
        self.assertRegex(sem_cep, r'name="cep"[^>]*value=""')
        self.assertNotIn('value="None"', sem_cep)

    def test_o_campo_tem_a_mascara_que_poe_o_hifen_sozinho(self):
        html = com_o_javascript(_render("clientes_form.html", cliente=None))
        self.assertIn("document.getElementById('cep')", html)
        self.assertIn(r"replace(/\D/g, '').slice(0, 8)", html)


class TestFichaDoClienteMostraOCep(unittest.TestCase):
    def test_cep_aparece_junto_do_endereco_e_da_cidade(self):
        html = _ficha()
        self.assertIn("Rua A, 10", html)
        self.assertRegex(html, r"Campinas\s+SP · CEP 13010-000")

    def test_sem_cidade_e_uf_o_cep_aparece_sozinho(self):
        html = _ficha(cidade=None, uf=None)
        self.assertRegex(html, r'<div class="faint">CEP 13010-000</div>')
        self.assertNotIn("·", re.search(r'<div class="faint">CEP[^<]*</div>', html).group(0))

    def test_cliente_so_com_cep_mostra_o_bloco_de_endereco(self):
        html = _ficha(endereco=None, cidade=None, uf=None)
        self.assertIn("CEP 13010-000", html)

    def test_sem_cep_nada_muda_na_ficha(self):
        html = _ficha(cep=None)
        self.assertNotIn("CEP", html)
        self.assertIn("Rua A, 10", html)
        self.assertRegex(html, r"Campinas\s+SP")

    def test_cliente_sem_endereco_e_sem_cep_nao_mostra_o_bloco(self):
        html = _ficha(endereco=None, cidade=None, uf=None, cep=None)
        self.assertNotIn("CEP", html)
        self.assertNotIn('<hr class="sep">', html)


if __name__ == "__main__":
    unittest.main()
