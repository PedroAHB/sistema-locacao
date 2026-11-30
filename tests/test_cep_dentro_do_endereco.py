"""Testes da passagem do CEP, que a migração da planilha deixou escrito no fim do endereço, para o campo CEP.

"Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP, CEP: 13.015-000" vira endereço "Sítio Boa Esperança, s/n, Zona Rural,
Campinas, SP" e CEP "13015-000". Uma limpeza única, na abertura do sistema (a chave fica na tabela config):

- reconhece o CEP escrito de vários jeitos depois do rótulo "CEP" ("CEP: 13.020-000", "SP CEP: 30123-456",
  "CEP: 10.234.567", "CEP: 29.111.-222"...) e também o solto no fim, no formato de CEP, depois de uma vírgula;
- só mexe quando o número tem 8 dígitos: um CPF digitado no lugar do CEP, um CEP com 7 dígitos, um CEP no meio do texto
  (seguido de outras informações) e um endereço que ficaria vazio não são tocados;
- nunca sobrescreve um CEP já preenchido, não mexe em cliente cadastrado no sistema e roda uma vez só.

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
from app.database import (
    CHAVE_CEP_FORA_DO_ENDERECO, CHAVE_CIDADE_FORA_DO_ENDERECO, SCHEMA_PATH, _cep_no_fim_do_endereco,
    _tirar_cep_de_dentro_do_endereco, _tirar_cidade_repetida_do_endereco,
)


class TestReconheceOCepNoFimDoEndereco(unittest.TestCase):
    def test_os_jeitos_de_escrever_que_existem_nos_dados_reais(self):
        casos = {
            "Rua A, 10, Campinas, SP, CEP: 13.015-000": ("Rua A, 10, Campinas, SP", "13015-000"),
            "Rua A, 10, Centro, SP CEP: 13.030-000": ("Rua A, 10, Centro, SP", "13030-000"),   # sem vírgula antes do rótulo
            "Rua B, Ribeirão Preto, SP, CEP: 30123-456": ("Rua B, Ribeirão Preto, SP", "30123-456"),  # sem pontos
            "Rua C, Ribeirão Preto, SP, CEP: 10.234.567": ("Rua C, Ribeirão Preto, SP", "10234-567"),  # só pontos
            "Rua D, Serra, ES, CEP: 29.111.-222": ("Rua D, Serra, ES", "29111-222"),           # erro de digitação
            "Rua E, Ribeirão Preto, São Paulo, CEP: 331.234-56": ("Rua E, Ribeirão Preto, São Paulo", "33123-456"),  # agrupado errado
            "Rua F, Datas, SP, cep: 13020000": ("Rua F, Datas, SP", "13020-000"),               # minúsculas, só números
            "Rua G, Datas, SP, CEP:13.025-000": ("Rua G, Datas, SP", "13025-000"),             # sem espaço depois do rótulo
            "Rua H, Sorocaba, SP, 18.040-471": ("Rua H, Sorocaba, SP", "18040-471"),  # sem rótulo, com pontos
            "Rua I, Datas, SP, 13025-000": ("Rua I, Datas, SP", "13025-000"),                   # sem rótulo, sem pontos
            "Rua J, 10, Centro, SP, CEP: 13.020-000  ": ("Rua J, 10, Centro, SP", "13020-000"),  # espaços no fim
        }
        for original, esperado in casos.items():
            self.assertEqual(_cep_no_fim_do_endereco(original), esperado, original)

    def test_o_cep_sai_sempre_no_formato_padrao(self):
        for original in ("Rua X, CEP: 13.015-000", "Rua X, CEP: 13015000", "Rua X, CEP: 13 015 000", "Rua X, CEP: 13015-000"):
            self.assertEqual(_cep_no_fim_do_endereco(original)[1], "13015-000", original)

    def test_o_que_nao_deve_ser_tocado(self):
        intocados = [
            "Rua A, Limeira, SP, CEP: 529.982.247-25",       # um CPF digitado no lugar do CEP (11 dígitos)
            "Rua B, Bragança, SP, CEP 1290-000",             # CEP com 7 dígitos
            "Rua C, Cambuí, SP, CEP: 13.024-000 (End. p/ correspondência: Rua D, 5)",  # CEP no meio, seguido de texto
            "Rua E, 12345678",                               # número solto sem cara de CEP
            "Rua F, Lote 13025000",                          # número grudado numa palavra
            "CEP: 13.010-000",                               # ficaria sem endereço
            "Rua G, Campinas",                             # nada a fazer
        ]
        for original in intocados:
            self.assertIsNone(_cep_no_fim_do_endereco(original), original)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class TestLimpezaNoBanco(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def _cliente(self, endereco, cidade="Campinas", cep=None, origem="migrado"):
        return self.conn.execute(
            "INSERT INTO clientes (nome, endereco, cidade, cep, origem) VALUES ('Cliente', ?, ?, ?, ?)",
            (endereco, cidade, cep, origem)).lastrowid

    def _estado(self, cid):
        r = self.conn.execute("SELECT endereco, cep, cidade FROM clientes WHERE id=?", (cid,)).fetchone()
        return (r["endereco"], r["cep"], r["cidade"])

    def test_passa_o_cep_para_o_campo_e_tira_do_endereco(self):
        cid = self._cliente("Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP, CEP: 13.015-000")
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP", "13015-000", "Campinas"))

    def test_endereco_sem_cep_nao_muda(self):
        cid = self._cliente("Rua das Acácias, 45, Jardim Primavera")
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Rua das Acácias, 45, Jardim Primavera", None, "Campinas"))

    def test_casos_fora_da_regra_ficam_exatamente_como_estavam(self):
        textos = ["Rua A, Limeira, SP, CEP: 529.982.247-25", "Rua B, SP, CEP 1290-000", "Rua C, SP, CEP: 13.024-000 (Correspondência: R. D)"]
        ids = [self._cliente(t) for t in textos]
        _tirar_cep_de_dentro_do_endereco(self.conn)
        for cid, texto in zip(ids, textos):
            self.assertEqual(self._estado(cid), (texto, None, "Campinas"))

    def test_nao_sobrescreve_um_cep_ja_preenchido(self):
        cid = self._cliente("Rua A, SP, CEP: 13.015-000", cep="13010-000")
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Rua A, SP, CEP: 13.015-000", "13010-000", "Campinas"))

    def test_cliente_cadastrado_no_sistema_nao_e_mexido(self):
        cid = self._cliente("Rua A, SP, CEP: 13.015-000", origem="sistema")
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Rua A, SP, CEP: 13.015-000", None, "Campinas"))

    def test_roda_uma_vez_so(self):
        cid = self._cliente("Rua A, SP, CEP: 13.015-000")
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self.conn.execute("SELECT valor FROM config WHERE chave=?", (CHAVE_CEP_FORA_DO_ENDERECO,)).fetchone()[0], "1")
        # a pessoa volta a escrever o CEP no endereço (e apaga o campo): a limpeza não passa de novo
        self.conn.execute("UPDATE clientes SET endereco='Rua A, SP, CEP: 13.015-000', cep=NULL WHERE id=?", (cid,))
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Rua A, SP, CEP: 13.015-000", None, "Campinas"))

    def test_banco_sem_as_tabelas_nao_quebra(self):
        vazio = sqlite3.connect(":memory:")
        vazio.row_factory = sqlite3.Row
        _tirar_cep_de_dentro_do_endereco(vazio)

    def test_junto_com_a_limpeza_da_cidade_o_endereco_fica_so_com_o_que_e_endereco(self):
        # a limpeza da cidade não toca em "..., Campinas, SP, CEP: ..." (a cidade não está no fim); depois do CEP sair, a
        # ficha do cliente esconde a cidade repetida (ver test_cidade_repetida_no_endereco)
        cid = self._cliente("Rua A, 10, Campinas, SP, CEP: 13.010-000", cidade="Campinas")
        _tirar_cidade_repetida_do_endereco(self.conn)
        _tirar_cep_de_dentro_do_endereco(self.conn)
        self.assertEqual(self._estado(cid), ("Rua A, 10, Campinas, SP", "13010-000", "Campinas"))
        self.assertTrue(self.conn.execute("SELECT 1 FROM config WHERE chave=?", (CHAVE_CIDADE_FORA_DO_ENDERECO,)).fetchone())


class TestAcontecePelaAberturaDoSistema(unittest.TestCase):
    def test_um_banco_antigo_e_limpo_ao_ser_preparado(self):
        senhas = {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch.dict(os.environ, senhas):
            caminho = Path(pasta) / "antigo.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO clientes (nome, endereco, cidade, origem) VALUES ('Fulano', 'Rua A, Campinas, SP, CEP: 13.015-000', 'Campinas', 'migrado')")
            conn.execute("DELETE FROM config WHERE chave=?", (CHAVE_CEP_FORA_DO_ENDERECO,))  # como um backup de antes da correção
            conn.execute("PRAGMA user_version = 4")        # ...que também tinha a versão de antes das migrações numeradas (a 6 é a que passa o CEP para o campo próprio)
            conn.commit()
            conn.close()

            database_mod.atualizar_esquema_do_arquivo(caminho)

            conn = sqlite3.connect(caminho)
            linha = conn.execute("SELECT endereco, cep FROM clientes").fetchall()
            conn.close()
            self.assertEqual(linha, [("Rua A, Campinas, SP", "13015-000")])


def _ficha(**cliente):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    dados = {"id": 7, "nome": "Fulano", "tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": None, "cidade": None, "uf": None,
             "cep": None, "observacoes": None, "restricao": 0, "ativo": 1, "origem": "migrado", "status_revisao": "confirmado",
             "restricao_motivo": None}
    dados.update(cliente)
    return env.get_template("clientes_detalhe.html").render(
        cliente=dados, telefones=[], locacoes_linhas=[], contas=[], pendencias=[], total_aberto=0, total_locacoes=0,
        pagina=1, total_paginas=1)


class TestFichaMostraOCepDepoisDaLimpeza(unittest.TestCase):
    def test_o_cep_aparece_no_campo_e_nao_mais_dentro_do_endereco(self):
        html = _ficha(endereco="Sítio Boa Esperança, s/n, Zona Rural, Campinas, SP", cidade="Campinas", cep="13015-000")
        self.assertEqual(len(re.findall("CEP", html)), 1)
        self.assertRegex(html, r'<div class="faint">CEP 13015-000</div>')
        self.assertEqual(len(re.findall("Campinas", html)), 1)


if __name__ == "__main__":
    unittest.main()
