"""Teste do botão "Inativar" dentro da tela de Editar cliente.

- vermelho (btn btn-danger, como os demais botões de exclusão do sistema) e no canto inferior direito da fileira de
  botões do formulário, depois de Salvar e Cancelar;
- o botão fica na fileira, mas envia um formulário próprio (atributo form=) colocado DEPOIS do formulário de edição:
  um formulário não pode ficar dentro de outro, e assim clicar nele não envia os campos do cadastro;
- pede confirmação e avisa que o que foi digitado e não salvo será descartado; cliente já inativo mostra "Reativar";
- só aparece ao editar (não no cadastro de cliente novo);
- a rota que ele chama (POST /clientes/{id}/inativar) é a mesma do botão da ficha do cliente;
- a marca "Cliente com restrição (não alugar novamente)" saiu do formulário (ela também inativava o cliente: eram dois
  controles para a mesma coisa) e salvar o cadastro não mexe mais na restrição nem no "ativo" do cliente.

Roda só sobre o template (importa app.main para ter os mesmos filtros do sistema): sem banco de dados e sem rota.

Rodar com:
    python -m unittest discover -s tests
"""
import inspect
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
CSS_SEM_COMENTARIOS = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)

CLIENTE = {"id": 7, "nome": "ACME", "tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": None, "cidade": None,
           "uf": None, "observacoes": None, "restricao": 0, "ativo": 1}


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


def _render(**ctx):
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    env = templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)
    return env.get_template("clientes_form.html").render(**ctx)


def _botao_inativar(html):
    m = re.search(r'<button[^>]*form="form-inativar-cliente"[^>]*>.*?</button>', html, re.S)
    return m.group(0) if m else None


class TestBotaoInativarNaEdicao(unittest.TestCase):
    def setUp(self):
        self.html = _render(cliente=CLIENTE)

    def test_e_um_botao_vermelho_de_perigo_no_canto_direito(self):
        botao = _botao_inativar(self.html)
        self.assertIsNotNone(botao, "falta o botão Inativar")
        self.assertRegex(botao, r'class="btn btn-danger btn-canto-direito"')
        self.assertIn('type="submit"', botao)
        self.assertEqual(" ".join(re.sub(r"<[^>]+>", " ", botao).split()), "Inativar")

    def test_fica_na_fileira_de_botoes_depois_de_salvar_e_cancelar(self):
        fileira = re.search(r'<div class="page-actions[^"]*"[^>]*>(.*?)</div>', self.html, re.S).group(1)
        self.assertLess(fileira.index("Salvar"), fileira.index("Cancelar"))
        self.assertLess(fileira.index("Cancelar"), fileira.index("Inativar"))
        self.assertIn('form="form-inativar-cliente"', fileira)

    def test_o_formulario_de_inativar_fica_depois_do_de_edicao_e_nao_dentro_dele(self):
        abre = self.html.index('<form class="card"')
        fecha = self.html.index("</form>", abre)
        inativar = self.html.index('<form id="form-inativar-cliente"')
        self.assertGreater(inativar, fecha, "formulário aninhado: o de inativar tem de vir depois do de edição")
        self.assertTrue(abre < self.html.index('form="form-inativar-cliente"') < fecha)  # o botão está na fileira do formulário de edição
        self.assertRegex(self.html, r'<form id="form-inativar-cliente" method="post" action="/clientes/7/inativar"></form>')

    def test_nao_ha_formularios_aninhados(self):
        profundidade = 0
        for m in re.finditer(r"<(/?)form\b", self.html):
            profundidade += -1 if m.group(1) else 1
            self.assertIn(profundidade, (0, 1))

    def test_pede_confirmacao_e_avisa_que_o_nao_salvo_sera_descartado(self):
        botao = _botao_inativar(self.html)
        self.assertIn('data-confirma="Confirma inativar este cliente?', botao)
        self.assertIn("será descartado", botao)

    def test_o_formulario_de_edicao_continua_salvando_normalmente(self):
        self.assertIn('action="/clientes/7/editar"', self.html)
        self.assertRegex(self.html, r'<button class="btn btn-primary" type="submit">Salvar</button>')


class TestClienteInativoEClienteNovo(unittest.TestCase):
    def test_cliente_inativo_mostra_reativar(self):
        html = _render(cliente=dict(CLIENTE, ativo=0))
        botao = _botao_inativar(html)
        self.assertEqual(" ".join(re.sub(r"<[^>]+>", " ", botao).split()), "Reativar")
        self.assertIn("Confirma reativar este cliente?", botao)

    def test_cadastro_de_cliente_novo_nao_tem_o_botao(self):
        html = _render(cliente=None)
        self.assertIsNone(_botao_inativar(html))
        self.assertNotIn("form-inativar-cliente", html)
        self.assertNotIn("Inativar", html)


class TestEstiloERota(unittest.TestCase):
    def test_o_botao_de_perigo_e_o_canto_direito_existem_no_css(self):
        self.assertRegex(CSS_SEM_COMENTARIOS, r"\.btn-danger\{background:var\(--bad-bg\)")
        self.assertRegex(CSS_SEM_COMENTARIOS, r"\.btn-canto-direito\{margin-left:auto;\}")

    def test_a_fileira_de_botoes_e_flex_para_o_margin_left_auto_valer(self):
        self.assertRegex(CSS_SEM_COMENTARIOS, r"\.page-actions\{display:flex;")

    def test_chama_a_mesma_rota_do_botao_da_ficha_do_cliente(self):
        from app.routers import clientes
        rotas = [r for r in clientes.router.routes if r.path == "/clientes/{cliente_id}/inativar"]
        self.assertEqual(len(rotas), 1)
        self.assertEqual(rotas[0].methods, {"POST"})
        ficha = (Path(__file__).resolve().parent.parent / "app" / "templates" / "clientes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('action="/clientes/{{ cliente.id }}/inativar"', ficha)


class TestSoUmControleDeInativarNaEdicao(unittest.TestCase):
    """A marca "Cliente com restrição (não alugar novamente)" saiu do formulário: ela também inativava o cliente e
    deixava a tela com dois controles para a mesma coisa. Fica só o botão vermelho no canto direito."""

    def test_a_marca_de_restricao_saiu_do_formulario(self):
        for cliente in (CLIENTE, dict(CLIENTE, restricao=1, restricao_motivo="não pagou o contrato 123", ativo=0)):
            html = _render(cliente=cliente)
            self.assertNotIn('name="restricao"', html)
            self.assertNotIn("Cliente com restrição", html)
            self.assertNotIn("não alugar novamente", html)
            self.assertNotIn('type="checkbox"', html)

    def test_resta_um_unico_controle_de_inativar(self):
        html = _render(cliente=CLIENTE)
        self.assertEqual(html.count('form="form-inativar-cliente"'), 1)
        self.assertEqual(len(re.findall(r"<button[^>]*btn-danger[^>]*>", html)), 1)

    def test_a_rota_de_salvar_nao_recebe_mais_a_restricao(self):
        from app.routers import clientes
        self.assertNotIn("restricao", inspect.signature(clientes.editar_salvar).parameters)


class TestSalvarOCadastroNaoMexeNaRestricaoNemNoAtivo(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        from app.routers import clientes
        self.clientes = clientes
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _cliente(self, **campos):
        dados = dict(nome="Fulano", ativo=1, restricao=0, restricao_motivo=None)
        dados.update(campos)
        return self.conn.execute(
            "INSERT INTO clientes (nome, ativo, restricao, restricao_motivo) VALUES (:nome, :ativo, :restricao, :restricao_motivo)",
            dados).lastrowid

    def _salvar(self, cid, **extra):
        dados = dict(nome="Fulano de Tal", tipo_pessoa="PENDENTE", cpf_cnpj="", endereco="Rua A", cidade="Campinas", uf="SP",
                     observacoes="", cep="", inscricao_identidade="")
        dados.update(extra)
        return self.clientes.editar_salvar(cid, **dados)

    def _estado(self, cid):
        r = self.conn.execute("SELECT nome, ativo, restricao, restricao_motivo FROM clientes WHERE id=?", (cid,)).fetchone()
        return (r["nome"], r["ativo"], r["restricao"], r["restricao_motivo"])

    def test_cliente_restrito_continua_restrito_e_inativo_depois_de_salvar(self):
        cid = self._cliente(ativo=0, restricao=1, restricao_motivo="Contrato com pagamento não recebido")
        self._salvar(cid)
        self.assertEqual(self._estado(cid), ("Fulano de Tal", 0, 1, "Contrato com pagamento não recebido"))

    def test_cliente_ativo_sem_restricao_continua_assim(self):
        cid = self._cliente()
        self._salvar(cid)
        self.assertEqual(self._estado(cid), ("Fulano de Tal", 1, 0, None))

    def test_cliente_inativado_a_mao_continua_inativo_depois_de_editar(self):
        cid = self._cliente(ativo=0)
        self._salvar(cid, cidade="Outra")
        self.assertEqual(self._estado(cid), ("Fulano de Tal", 0, 0, None))
        self.assertEqual(self.conn.execute("SELECT cidade FROM clientes WHERE id=?", (cid,)).fetchone()["cidade"], "Outra")


class TestBotaoInativarFunciona(unittest.TestCase):
    """O botão vermelho chama POST /clientes/{id}/inativar: inativa, e o mesmo botão (agora "Reativar") reativa."""

    def setUp(self):
        self.conn = _conn()
        from app.routers import clientes
        self.clientes = clientes
        patcher = mock.patch.object(clientes, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cid = self.conn.execute("INSERT INTO clientes (nome, restricao, restricao_motivo) VALUES ('ACME', 0, NULL)").lastrowid

    def _linha(self):
        return self.conn.execute("SELECT ativo, restricao FROM clientes WHERE id=?", (self.cid,)).fetchone()

    def _msg(self, resposta):
        return unquote_plus(parse_qs(urlparse(resposta.headers["location"]).query).get("msg", [""])[0])

    def test_inativa_e_depois_reativa_sem_tocar_na_restricao(self):
        resp = self.clientes.inativar(self.cid)
        self.assertEqual(self._msg(resp), "Cliente inativado.")
        self.assertEqual(urlparse(resp.headers["location"]).path, f"/clientes/{self.cid}")
        self.assertEqual(tuple(self._linha()), (0, 0))

        resp = self.clientes.inativar(self.cid)
        self.assertEqual(self._msg(resp), "Cliente reativado.")
        self.assertEqual(tuple(self._linha()), (1, 0))

    def test_o_botao_sempre_pede_confirmacao_antes_de_enviar(self):
        # data-confirma="...": o base.js pergunta antes de enviar; se a pessoa cancelar, nada é enviado
        for cliente in (CLIENTE, dict(CLIENTE, ativo=0)):
            botao = _botao_inativar(_render(cliente=cliente))
            self.assertRegex(botao, r'data-confirma="Confirma (inativar|reativar) este cliente\?[^"]*"')


if __name__ == "__main__":
    unittest.main()
