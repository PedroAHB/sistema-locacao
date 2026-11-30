"""Testes do campo "Apelido ou nome fantasia" no cadastro do cliente (COR-08 da revisão geral das telas de 10/11/2026).

O defeito: quatro telas dizem "Nome, apelido, CPF/CNPJ" na busca e uma planilha importada pode trazer muitos clientes com apelido, mas o formulário do cliente não mostrava nem deixava
corrigir o apelido.

A regra:
- o formulário (cadastro novo e edição) tem o campo "Apelido ou nome fantasia", opcional, com limite de 120 caracteres (o mesmo do nome); a ficha do cliente mostra o valor, com o
  rótulo certo para o tipo (Apelido / Nome fantasia), só quando preenchido;
- as rotas gravam, trocam e limpam o campo; texto grande demais é recusado e nada é salvo;
- um formulário que NÃO manda o campo (uma tela aberta antes desta mudança, um programa de teste) nunca apaga o apelido que já estava gravado: só quem manda o campo, mesmo vazio,
  decide;
- o aviso de "alterado por outra pessoa" passa a contar o apelido;
- a busca da lista de clientes acha o cliente pelo apelido que acabou de ser digitado.

Roda sobre bancos SQLite em memória (rotas chamadas direto), com o sistema inteiro num banco temporário (tests/ajuda_servidor.py) e sobre modelos renderizados — nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_apelido_do_cliente
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.edicao_simultanea import versao_do_registro
from app.routers import clientes
from tests.ajuda_cliente import cpf_de_teste, cpf_gravado
from tests.ajuda_servidor import BaseComServidor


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


class TestRotasGravamOApelido(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _novo(self, **extra):
        dados = dict(nome="Fulano de Tal", tipo_pessoa="PF", cpf_cnpj=cpf_de_teste(), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     telefone="", observacoes="", cep="13010-000", inscricao_identidade="")
        dados.update(extra)
        return clientes.novo_salvar(**dados)

    def _editar(self, cid, **extra):
        dados = dict(nome="Fulano de Tal", tipo_pessoa="PF", cpf_cnpj=cpf_gravado(self.conn, cid), endereco="Rua A, 10", cidade="Campinas", uf="SP",
                     observacoes="", cep="13010-000", inscricao_identidade="")
        dados.update(extra)
        return clientes.editar_salvar(cid, **dados)

    def _valor(self, cid=1):
        return self.conn.execute("SELECT apelido FROM clientes WHERE id=?", (cid,)).fetchone()[0]

    # ------------------------------------------------------------------------------- cadastro novo
    def test_cadastrar_com_apelido_guarda_sem_espacos_nas_pontas(self):
        resp = self._novo(apelido="  Zé da Roçadeira  ")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._valor(), "Zé da Roçadeira")

    def test_cadastrar_sem_apelido_guarda_vazio_de_verdade(self):
        for vazio in ("", "   "):
            self.conn.execute("DELETE FROM clientes")
            self._novo(apelido=vazio)
            self.assertIsNone(self._valor(self.conn.execute("SELECT id FROM clientes").fetchone()[0]))

    def test_cadastrar_sem_mandar_o_campo_tambem_funciona(self):
        self.assertEqual(_tipo(self._novo()), "success")
        self.assertIsNone(self._valor())

    def test_cadastrar_com_apelido_grande_demais_recusa_e_nao_cria_o_cliente(self):
        resp = self._novo(apelido="A" * 121)
        self.assertEqual((_tipo(resp), _destino(resp)), ("danger", "/clientes/novo"))
        self.assertIn("O apelido", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 0)

    def test_o_limite_e_de_120_caracteres(self):
        self.assertEqual(_tipo(self._novo(apelido="A" * 120)), "success")

    def test_cadastrar_com_apelido_nao_mexe_nos_outros_dados(self):
        self._novo(apelido="Zé", telefone="19999990000", inscricao_identidade="ISENTO")
        c = self.conn.execute("SELECT * FROM clientes WHERE id=1").fetchone()
        self.assertEqual((c["nome"], c["nome_original"], c["inscricao_identidade"], c["endereco"], c["cidade"], c["uf"], c["cep"], c["origem"]),
                         ("Fulano de Tal", "Fulano de Tal", "ISENTO", "Rua A, 10", "Campinas", "SP", "13010-000", "sistema"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM cliente_telefones").fetchone()[0], 1)

    # ------------------------------------------------------------------------------- edição
    def test_editar_coloca_troca_e_limpa_o_apelido(self):
        self._novo()
        self._editar(1, apelido="Zé da Roçadeira")
        self.assertEqual(self._valor(), "Zé da Roçadeira")
        self._editar(1, apelido="  Zezinho ")
        self.assertEqual(self._valor(), "Zezinho")
        self._editar(1, apelido="")
        self.assertIsNone(self._valor())

    def test_formulario_que_nao_manda_o_campo_nao_apaga_o_apelido_gravado(self):
        # clientes importados de planilha podem vir com apelido; uma tela de edição aberta antes desta mudança (ou um programa que não conhece o campo) não pode apagá-lo
        self.conn.execute("INSERT INTO clientes (nome, apelido, tipo_pessoa) VALUES ('Maria da Conceição', 'Dona Maria', 'PF')")
        resp = self._editar(1, nome="Maria da Conceição Silva")
        self.assertEqual(_tipo(resp), "success")
        linha = self.conn.execute("SELECT nome, apelido FROM clientes WHERE id=1").fetchone()
        self.assertEqual((linha["nome"], linha["apelido"]), ("Maria da Conceição Silva", "Dona Maria"))

    def test_campo_mandado_vazio_apaga_porque_foi_a_pessoa_que_limpou(self):
        self.conn.execute("INSERT INTO clientes (nome, apelido, tipo_pessoa) VALUES ('Maria', 'Dona Maria', 'PF')")
        self._editar(1, nome="Maria", apelido="")
        self.assertIsNone(self._valor())

    def test_editar_com_apelido_grande_demais_recusa_e_nao_muda_nada(self):
        self._novo(apelido="Zé")
        resp = self._editar(1, apelido="A" * 121, cidade="Outra")
        self.assertEqual((_tipo(resp), _destino(resp)), ("danger", "/clientes/1/editar"))
        self.assertIn("O apelido", _msg(resp))
        linha = self.conn.execute("SELECT apelido, cidade FROM clientes WHERE id=1").fetchone()
        self.assertEqual((linha["apelido"], linha["cidade"]), ("Zé", "Campinas"))

    def test_o_nome_obrigatorio_e_o_documento_invalido_continuam_sendo_recusados(self):
        self.assertIn("Informe o nome", _msg(self._novo(nome="  ", apelido="Zé")))
        self.assertIn("CPF", _msg(self._novo(tipo_pessoa="PF", cpf_cnpj="123", apelido="Zé")))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 0)

    def test_o_apelido_entra_na_versao_do_cadastro_para_o_aviso_de_edicao_simultanea(self):
        self._novo(apelido="Zé")
        antes = versao_do_registro(self.conn, "clientes", 1)
        self.conn.execute("UPDATE clientes SET apelido='Zezinho' WHERE id=1")
        self.assertNotEqual(versao_do_registro(self.conn, "clientes", 1), antes)


def _render(nome, **ctx):
    from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template(nome).render(**ctx)


CLIENTE = {"id": 7, "nome": "Associação Acme", "apelido": "ACME", "tipo_pessoa": "PJ", "cpf_cnpj": "17.234.567/0001-89", "inscricao_identidade": None,
           "endereco": "Rua A, 10", "cidade": "Campinas", "uf": "SP", "cep": "13010-000", "observacoes": None, "restricao": 0,
           "ativo": 1, "origem": "sistema", "status_revisao": "confirmado", "restricao_motivo": None}


def _ficha(**cliente):
    return _render("clientes_detalhe.html", cliente=dict(CLIENTE, **cliente), telefones=[], locacoes_linhas=[], contas=[],
                   pendencias=[], total_aberto=0, total_locacoes=0, pagina=1, total_paginas=1)


class TestFormularioTemOCampo(unittest.TestCase):
    def test_o_campo_existe_no_cadastro_novo_e_na_edicao_e_nao_e_obrigatorio(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertIn('<label for="campo-apelido">Apelido ou nome fantasia</label>', html)
            campo = re.search(r'<input id="campo-apelido"[^>]*>', html).group(0)
            self.assertIn('name="apelido"', campo)
            self.assertIn('type="text"', campo)
            self.assertNotIn("required", campo)

    def test_fica_logo_abaixo_do_nome_e_antes_do_tipo(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertLess(html.index('name="nome"'), html.index('name="apelido"'))
            self.assertLess(html.index('name="apelido"'), html.index('name="tipo_pessoa"'))

    def test_a_edicao_mostra_o_valor_guardado_e_vazio_nao_vira_none(self):
        self.assertRegex(_render("clientes_form.html", cliente=CLIENTE), r'name="apelido"[^>]*value="ACME"')
        for vazio in (None, ""):
            sem = _render("clientes_form.html", cliente=dict(CLIENTE, apelido=vazio))
            self.assertRegex(sem, r'name="apelido"[^>]*value=""')
            self.assertNotIn('value="None"', sem)
        self.assertRegex(_render("clientes_form.html", cliente=None), r'name="apelido"[^>]*value=""')

    def test_texto_com_aspas_e_sinais_de_html_nao_quebra_a_tela(self):
        html = _render("clientes_form.html", cliente=dict(CLIENTE, apelido='"><script>x</script>'))
        self.assertNotIn("<script>x</script>", html)
        self.assertIn("&#34;&gt;&lt;script&gt;x&lt;/script&gt;", html)


class TestApelidoNaMesmaLinhaDoNomeComDica(unittest.TestCase):
    """O nome e o apelido dividem a linha em duas colunas, e a explicação do apelido fica na dica "?" (o componente `ajuda` das outras telas), não mais escrita dentro do campo."""

    def _campos(self, cliente):
        html = _render("clientes_form.html", cliente=cliente)
        return html, [m for m in re.finditer(r'<div class="field([^"]*)">', html)]

    def test_nome_e_apelido_sao_dois_campos_de_uma_coluna_na_mesma_linha(self):
        for cliente in (None, CLIENTE):
            html, campos = self._campos(cliente)
            nome, apelido = campos[0], campos[1]
            self.assertEqual((nome.group(1), apelido.group(1)), ("", ""), "os dois ocupam uma coluna só (sem span-2)")
            self.assertLess(nome.start(), html.index('name="nome"'))
            self.assertLess(html.index('name="nome"'), apelido.start())
            self.assertLess(apelido.start(), html.index('name="apelido"'))
            self.assertLess(html.index('name="apelido"'), html.index('name="tipo_pessoa"'))
            self.assertNotIn("span-2", html[:html.index('name="tipo_pessoa"')])

    def test_a_grade_continua_com_duas_colunas(self):
        html = _render("clientes_form.html", cliente=None)
        self.assertIn('<div class="form-grid">', html)
        self.assertNotIn("cols-", html[html.index('<div class="form-grid">'):html.index('<div class="form-grid">') + 40])

    def test_a_explicacao_virou_dica_com_o_ponto_de_interrogacao(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            self.assertRegex(html, r'<div class="rotulo-com-ajuda">\s*<label for="campo-apelido">Apelido ou nome fantasia</label>\s*<span class="ajuda" tabindex="0" role="img" '
                                   r'aria-label="Ajuda sobre Apelido ou nome fantasia" aria-describedby="ajuda-apelido-do-cliente">')
            dica = re.search(r'<span class="ajuda-texto" role="tooltip" id="ajuda-apelido-do-cliente">(.*?)</span>', html, re.S).group(1)
            self.assertIn("Como o cliente é conhecido", dica)
            self.assertIn("Não é obrigatório", dica)
            for onde in ("busca do menu", "lista de Clientes", "Resumo de Locação"):
                self.assertIn(onde, dica)
            self.assertEqual(html.count('id="ajuda-apelido-do-cliente"'), 1)

    def test_o_texto_nao_fica_mais_escrito_dentro_do_campo(self):
        for cliente in (None, CLIENTE):
            html = _render("clientes_form.html", cliente=cliente)
            campo = re.search(r'<input id="campo-apelido"[^>]*>', html).group(0)
            self.assertNotIn("placeholder", campo)
            self.assertNotIn("a busca também acha por ele", html)

    def test_o_nome_continua_obrigatorio_e_o_apelido_nao(self):
        html = _render("clientes_form.html", cliente=None)
        self.assertRegex(re.search(r'<input id="campo-nome"[^>]*>', html).group(0), r"\brequired\b")
        self.assertNotRegex(re.search(r'<input id="campo-apelido"[^>]*>', html).group(0), r"\brequired\b")
        self.assertIn('<span class="req">obrigatório</span>', html)


class TestFichaDoClienteMostraOApelido(unittest.TestCase):
    def test_o_rotulo_acompanha_o_tipo_do_cliente(self):
        casos = {"PF": "Apelido", "PJ": "Nome fantasia", "PENDENTE": "Apelido ou nome fantasia"}
        for tipo, rotulo in casos.items():
            self.assertIn(f'<div class="desc">{rotulo}: Dona Maria</div>', _ficha(tipo_pessoa=tipo, apelido="Dona Maria"), tipo)

    def test_aparece_no_cabecalho_antes_dos_cartoes(self):
        html = _ficha()
        self.assertLess(html.index("17.234.567/0001-89"), html.index("Nome fantasia: ACME"))
        self.assertLess(html.index("Nome fantasia: ACME"), html.index("<h2>Contato</h2>"))

    def test_sem_apelido_nada_aparece_na_ficha(self):
        for vazio in (None, ""):
            html = _ficha(apelido=vazio)
            self.assertNotIn("Nome fantasia", html)
            self.assertNotIn("Apelido", html)

    def test_texto_com_sinais_de_html_e_escrito_como_texto(self):
        html = _ficha(apelido="<b>x</b>")
        self.assertNotIn("<b>x</b>", html)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)


class TestDeFormularioAoBanco(BaseComServidor):
    """O caminho inteiro, pelo servidor de verdade: abrir a edição de um cliente que veio da planilha, corrigir o apelido, e achar o cliente pela busca com o apelido novo."""

    # (o banco é um só para a classe toda: cada teste usa nome e apelido só dele, senão a busca de um acharia o cliente do outro)
    def _cliente_da_planilha(self, apelido):
        nome = f"Maria {self._n()}"
        return self._sql("INSERT INTO clientes (nome, nome_original, apelido, tipo_pessoa, origem) VALUES (?, ?, ?, 'PF', 'migrado') RETURNING id", nome, nome, apelido)[0][0], nome

    def _dados(self, nome, **extra):
        dados = {"nome": nome, "tipo_pessoa": "PF", "cpf_cnpj": cpf_de_teste(), "endereco": "Rua A, 10", "cidade": "", "uf": "", "observacoes": "", "cep": "", "inscricao_identidade": ""}
        dados.update(extra)
        return dados

    def test_a_edicao_abre_com_o_apelido_que_veio_da_planilha(self):
        cid, _nome = self._cliente_da_planilha("Dona Maria Zeferina")
        pagina = self._pedido("GET", f"/clientes/{cid}/editar").corpo
        self.assertRegex(pagina, r'name="apelido"[^>]*value="Dona Maria Zeferina"')

    def test_corrigir_o_apelido_pelo_formulario_e_achar_pela_busca(self):
        antigo, novo = f"Antigo{self._n()}", f"Novo{self._n()}"
        cid, nome = self._cliente_da_planilha(antigo)
        r = self._pedido("POST", f"/clientes/{cid}/editar", self._dados(nome, apelido=novo))
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT apelido FROM clientes WHERE id=?", cid), novo)
        self.assertIn(nome, self._pedido("GET", f"/clientes?q={novo}").corpo)                      # a busca promete "apelido": agora acha pelo que foi digitado
        self.assertNotIn(nome, self._pedido("GET", f"/clientes?q={antigo}").corpo)                 # e já não acha pelo apelido de antes
        self.assertIn(novo, self._pedido("GET", f"/clientes/{cid}").corpo)

    def test_salvar_sem_o_campo_nao_apaga_o_apelido_pelo_servidor_de_verdade(self):
        cid, nome = self._cliente_da_planilha("Dona Maria")
        r = self._pedido("POST", f"/clientes/{cid}/editar", self._dados(nome, cidade="Campinas"))           # (sem o campo "apelido" no corpo)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._sql("SELECT apelido, cidade FROM clientes WHERE id=?", cid), [("Dona Maria", "Campinas")])

    def test_cadastrar_um_cliente_novo_com_apelido_pelo_formulario(self):
        r = self._pedido("POST", "/clientes/novo", self._dados(f"Cliente {self._n()}", apelido="Seu Antônio"))
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT apelido FROM clientes ORDER BY id DESC LIMIT 1"), "Seu Antônio")

    def test_edicao_simultanea_so_do_apelido_tambem_avisa(self):
        cid, nome = self._cliente_da_planilha("Dona Maria")
        pagina = self._pedido("GET", f"/clientes/{cid}/editar").corpo
        versao = re.search(r'name="versao" value="([^"]+)"', pagina).group(1)
        self._sql("UPDATE clientes SET apelido='Marieta' WHERE id=?", cid)                         # outra pessoa mexeu só no apelido enquanto a tela estava aberta
        r = self._pedido("POST", f"/clientes/{cid}/editar", self._dados(nome, apelido="Outro", versao=versao))
        self.assertIn("alterado por outra pessoa", r.msg)
        self.assertEqual(self._um("SELECT apelido FROM clientes WHERE id=?", cid), "Marieta")


if __name__ == "__main__":
    unittest.main()
