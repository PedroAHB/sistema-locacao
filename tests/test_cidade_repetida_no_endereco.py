"""Testes da correção "a cidade aparecia duas vezes" no cadastro dos clientes vindos da planilha.

A migração da planilha guardou o endereço completo ("Rua das Acácias, 45, Jardim Primavera, Campinas") e ainda preencheu
o campo Cidade ("Campinas") a partir dele, então a ficha do cliente mostrava a cidade duas vezes (e a edição também,
uma no Endereço e outra na Cidade).

- uma limpeza única, na abertura do sistema, tira do fim do endereço dos clientes migrados a cidade que já está no campo
  Cidade (nada se perde); só mexe quando o endereço TERMINA com "<separador> cidade" e sobra texto; roda uma vez só
  (a chave fica na tabela config) e não mexe em cliente cadastrado no sistema;
- a ficha do cliente não repete a cidade que já aparece escrita no endereço (os casos de "..., Campinas, SP, CEP: ..."
  que a limpeza deixa como estão).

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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.database import CHAVE_CIDADE_FORA_DO_ENDERECO, SCHEMA_PATH, _tirar_cidade_repetida_do_endereco


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class TestLimpezaDaCidadeRepetida(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _cliente(self, endereco, cidade, origem="migrado"):
        return self.conn.execute(
            "INSERT INTO clientes (nome, endereco, cidade, origem) VALUES ('Cliente', ?, ?, ?)", (endereco, cidade, origem)
        ).lastrowid

    def _endereco(self, cid):
        return self.conn.execute("SELECT endereco FROM clientes WHERE id=?", (cid,)).fetchone()["endereco"]

    def _cidade(self, cid):
        return self.conn.execute("SELECT cidade FROM clientes WHERE id=?", (cid,)).fetchone()["cidade"]

    def test_tira_a_cidade_do_fim_do_endereco_e_a_cidade_continua_no_campo_dela(self):
        cid = self._cliente("Rua das Acácias, 45, Jardim Primavera, Campinas", "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua das Acácias, 45, Jardim Primavera")
        self.assertEqual(self._cidade(cid), "Campinas")

    def test_ignora_maiusculas_espacos_extras_e_pega_cidade_com_varias_palavras(self):
        cid = self._cliente("Rua A, 10, SÃO  JOSÉ DOS CAMPOS  ", "São José dos Campos")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua A, 10")

    def test_outros_separadores(self):
        casos = {"Rua A, 10 - Campinas": "Rua A, 10", "Rua B; Campinas": "Rua B", "Rua C / Campinas": "Rua C",
                 "Rua D, 5 – Campinas": "Rua D, 5"}
        ids = {end: self._cliente(end, "Campinas") for end in casos}
        _tirar_cidade_repetida_do_endereco(self.conn)
        for original, esperado in casos.items():
            self.assertEqual(self._endereco(ids[original]), esperado, original)

    def test_cidade_no_meio_do_texto_fica_como_esta(self):
        end = "Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP, CEP: 13.015-000"
        cid = self._cliente(end, "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), end)

    def test_endereco_que_e_so_a_cidade_fica(self):
        cid = self._cliente("Campinas", "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Campinas")

    def test_cidade_escrita_sem_separador_fica(self):
        end = "Fazenda Boa Vista, s/n, Zona Rural Campinas"
        cid = self._cliente(end, "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), end)

    def test_nome_de_bairro_parecido_com_a_cidade_fica(self):
        end = "Rua A, 10, Bairro Nova Campinas"
        cid = self._cliente(end, "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), end)

    def test_nao_deixa_o_endereco_curto_demais(self):
        cid = self._cliente("R, Campinas", "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "R, Campinas")

    def test_sem_cidade_ou_sem_endereco_nao_mexe(self):
        a = self._cliente("Rua A, Campinas", None)
        b = self._cliente(None, "Campinas")
        c = self._cliente("Rua C, Campinas", "   ")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual((self._endereco(a), self._endereco(b), self._endereco(c)), ("Rua A, Campinas", None, "Rua C, Campinas"))

    def test_cliente_cadastrado_no_sistema_nao_e_mexido(self):
        cid = self._cliente("Rua A, 10, Campinas", "Campinas", origem="sistema")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua A, 10, Campinas")

    def test_roda_uma_vez_so_e_nao_refaz_o_que_a_pessoa_digitar_depois(self):
        cid = self._cliente("Rua A, 10, Campinas", "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua A, 10")
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,)).fetchone()[0], "1")
        # a pessoa volta a escrever a cidade no endereço: a limpeza não passa de novo
        self.conn.execute("UPDATE clientes SET endereco='Rua A, 10, Campinas' WHERE id=?", (cid,))
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua A, 10, Campinas")

    def test_endereco_ja_limpo_nao_muda_nem_sem_a_chave(self):
        cid = self._cliente("Rua das Acácias, 45, Jardim Primavera", "Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.conn.execute("DELETE FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,))
        _tirar_cidade_repetida_do_endereco(self.conn)
        self.assertEqual(self._endereco(cid), "Rua das Acácias, 45, Jardim Primavera")

    def test_banco_sem_as_tabelas_nao_quebra(self):
        vazio = sqlite3.connect(":memory:")
        vazio.row_factory = sqlite3.Row
        _tirar_cidade_repetida_do_endereco(vazio)  # não levanta erro


class TestAcontecePelaAberturaDoSistema(unittest.TestCase):
    def test_um_banco_antigo_e_limpo_ao_ser_preparado(self):
        senhas = {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(os.environ, senhas):
            caminho = Path(pasta) / "antigo.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO clientes (nome, endereco, cidade, origem) VALUES ('Joaquim', 'Rua das Acácias, 45, Jardim Primavera, Campinas', 'Campinas', 'migrado')")
            conn.execute("DELETE FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,))  # como um backup de antes da correção
            conn.execute("PRAGMA user_version = 4")        # ...que também tinha a versão de antes das migrações numeradas (a 5 é a que tira a cidade do endereço)
            conn.commit()
            conn.close()

            database_mod.atualizar_esquema_do_arquivo(caminho)

            conn = sqlite3.connect(caminho)
            linha = conn.execute("SELECT endereco, cidade FROM clientes").fetchall()
            chave = conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,)).fetchone()
            conn.close()
            self.assertEqual(linha, [("Rua das Acácias, 45, Jardim Primavera", "Campinas")])
            self.assertEqual(chave, ("1",))


def _ficha(**cliente):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    dados = {"id": 7, "nome": "Joaquim da Cruz Teixeira", "tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": None,
             "cidade": None, "uf": None, "cep": None, "observacoes": None, "restricao": 0, "ativo": 1, "origem": "migrado",
             "status_revisao": "confirmado", "restricao_motivo": None}
    dados.update(cliente)
    return env.get_template("clientes_detalhe.html").render(
        cliente=dados, telefones=[], locacoes_linhas=[], contas=[], pendencias=[], total_aberto=0, total_locacoes=0,
        pagina=1, total_paginas=1)


def _conta(html, palavra):
    return len(re.findall(re.escape(palavra), html, re.IGNORECASE))


class TestFichaNaoRepeteACidade(unittest.TestCase):
    def test_cidade_ja_escrita_no_meio_do_endereco_nao_e_repetida(self):
        html = _ficha(endereco="Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP, CEP: 13.015-000", cidade="Campinas")
        self.assertEqual(_conta(html, "Campinas"), 1)

    def test_a_comparacao_ignora_maiusculas(self):
        html = _ficha(endereco="Rua A, 10, LOCACAO", cidade="Campinas")
        self.assertEqual(_conta(html, "locacao"), 1)

    def test_endereco_sem_a_cidade_mostra_a_cidade_embaixo(self):
        html = _ficha(endereco="Rua das Acácias, 45, Jardim Primavera", cidade="Campinas")
        self.assertIn("Rua das Acácias, 45, Jardim Primavera", html)
        self.assertRegex(html, r'<div class="faint">Campinas</div>')

    def test_com_uf_e_cep_a_cidade_repetida_some_mas_o_resto_fica(self):
        html = _ficha(endereco="Rua A, 10, Campinas", cidade="Campinas", uf="SP", cep="13015-000")
        self.assertEqual(_conta(html, "Campinas"), 1)
        self.assertRegex(html, r'<div class="faint">SP · CEP 13015-000</div>')

    def test_sem_cidade_nao_aparece_linha_de_cidade(self):
        html = _ficha(endereco="Rua A, 10", cidade=None)
        self.assertIn("Rua A, 10", html)
        self.assertNotIn('<div class="faint">', html)

    def test_sem_endereco_a_cidade_nao_e_escondida(self):
        html = _ficha(endereco=None, cidade="Campinas", cep="13010-000")
        self.assertRegex(html, r'<div class="faint">Campinas · CEP 13010-000</div>')


if __name__ == "__main__":
    unittest.main()
