"""Testes do passo B.4 do teste de volume (30/09/2026): mensagem em português no lugar de resposta crua ou de erro.

Reproduzido por pedido direto (o navegador impede quase tudo isso no uso normal): nome vazio em Clientes e Equipamentos respondia
HTTP 422 com JSON em inglês (o campo era obrigatório do FastAPI); tipo de pessoa "XX" dava erro 500; quantidade total "abc" ou
"2.5" e valor de aquisição "mil" davam erro 500 (int() e float() sem tratar); um preço em texto dava o 422 cru; e um tipo de
precificação inválido ("xx") era gravado no equipamento. Agora todos viram uma mensagem simples, sem gravar nada:

- nome com valor padrão vazio nas rotas de cadastro e edição (cliente, equipamento, fornecedor): quem cuida de "nome em branco"
  é a regra do passo B.3, com a mensagem em português;
- tipo de pessoa e tipo de precificação conferidos contra a lista;
- quantidade total só inteira (e até 1.000.000, para não estourar o banco), valor de aquisição e preços como número com vírgula
  ou ponto; campo em branco continua sendo "não informado".

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import inspect
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import clientes, equipamentos, fornecedores
from tests.ajuda_cliente import cpf_de_teste, cpf_gravado
from app.validacao import (
    LIMITE_QUANTIDADE_TOTAL, ler_decimal, ler_inteiro, validar_tipo_pessoa, validar_tipo_precificacao,
)


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    return _consulta(resposta).get("tipo", [""])[0]


class TestLeituraDeNumeros(unittest.TestCase):
    def test_inteiro_aceita_o_que_e_inteiro(self):
        self.assertEqual(ler_inteiro("10", "A quantidade total"), (None, 10))
        self.assertEqual(ler_inteiro(" 7 ", "x"), (None, 7))
        self.assertEqual(ler_inteiro("+3", "x"), (None, 3))
        self.assertEqual(ler_inteiro("-2", "x"), (None, -2))                  # o negativo é recusado pela regra de quem chama
        self.assertEqual(ler_inteiro(5, "x"), (None, 5))
        for vazio in ("", "   ", None):
            self.assertEqual(ler_inteiro(vazio, "x"), (None, None))

    def test_inteiro_recusa_texto_decimal_e_notacao_cientifica(self):
        for ruim in ("abc", "2.5", "2,5", "1e3", "10 unidades", "--1", "1_000"):
            erro, valor = ler_inteiro(ruim, "A quantidade total")
            self.assertEqual(erro, "A quantidade total precisa ser um número inteiro, por exemplo 10.", ruim)
            self.assertIsNone(valor)

    def test_inteiro_com_limite(self):
        self.assertEqual(ler_inteiro("1000000", "x", maximo=LIMITE_QUANTIDADE_TOTAL), (None, 1_000_000))
        erro, _ = ler_inteiro("1000001", "A quantidade total", maximo=LIMITE_QUANTIDADE_TOTAL)
        self.assertEqual(erro, "A quantidade total passa do limite de 1.000.000. Confira se não sobrou algum zero.")
        erro, _ = ler_inteiro("99999999999999999999", "A quantidade total", maximo=LIMITE_QUANTIDADE_TOTAL)
        self.assertIn("passa do limite", erro)

    def test_decimal_aceita_virgula_ponto_e_numero_pronto(self):
        self.assertEqual(ler_decimal("60", "x"), (None, 60.0))
        self.assertEqual(ler_decimal("60,50", "x"), (None, 60.5))
        self.assertEqual(ler_decimal("60.5", "x"), (None, 60.5))
        self.assertEqual(ler_decimal(60, "x"), (None, 60.0))
        self.assertEqual(ler_decimal(0.5, "x"), (None, 0.5))
        for vazio in ("", "  ", None):
            self.assertEqual(ler_decimal(vazio, "x"), (None, None))

    def test_decimal_recusa_texto(self):
        for ruim in ("mil", "abc", "1.500,50", "R$ 10", "10 reais"):
            erro, valor = ler_decimal(ruim, "O valor de compra")
            self.assertEqual(erro, "O valor de compra precisa ser um número, por exemplo 60,50.", ruim)
            self.assertIsNone(valor)

    def test_nan_e_inf_passam_para_a_regra_de_valores_invalidos(self):
        self.assertEqual(ler_decimal("inf", "x")[0], None)
        self.assertEqual(ler_decimal("nan", "x")[0], None)

    def test_tipos_da_lista(self):
        for ok in ("PF", "PJ", "PENDENTE"):
            self.assertIsNone(validar_tipo_pessoa(ok))
        for ruim in ("XX", "", "pf", None):
            self.assertEqual(validar_tipo_pessoa(ruim), "Escolha o tipo de pessoa: pessoa física, pessoa jurídica ou não informado.")
        for ok in ("pacote_periodo", "por_peca_dia"):
            self.assertIsNone(validar_tipo_precificacao(ok))
        for ruim in ("xx", "", None, "PACOTE_PERIODO"):
            self.assertEqual(validar_tipo_precificacao(ruim),
                             "Escolha como o equipamento é cobrado: pacote fechado por período ou taxa por peça e por dia.")


class TestNomeNaoEObrigatorioParaOFastAPI(unittest.TestCase):
    """Com Form(...) o FastAPI responde 422 (JSON em inglês) antes de a rota rodar. Com valor padrão vazio, a rota roda e
    a regra de nome em branco (passo B.3) responde com a mensagem em português."""

    def test_o_nome_tem_valor_padrao_vazio_em_todas_as_rotas_de_cadastro(self):
        for funcao, campo in ((clientes.novo_salvar, "nome"), (clientes.editar_salvar, "nome"),
                              (equipamentos.novo_salvar, "nome"), (equipamentos.editar_salvar, "nome"),
                              (fornecedores.novo_salvar, "razao_social"), (fornecedores.editar_salvar, "razao_social")):
            padrao = inspect.signature(funcao).parameters[campo].default
            self.assertEqual(padrao.default, "", f"{funcao.__module__}.{funcao.__name__}({campo})")

    def test_os_campos_numericos_de_equipamento_chegam_como_texto(self):
        # um float no Form dá o 422 cru quando o valor não é número
        for funcao in (equipamentos.novo_salvar, equipamentos.editar_salvar):
            params = inspect.signature(funcao).parameters
            for campo in ("preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda", "quantidade_total", "valor_aquisicao"):
                self.assertIs(params[campo].annotation, str, f"{funcao.__name__}({campo})")


class _BaseRotas(unittest.TestCase):
    modulos = ()

    def setUp(self):
        self.conn = _conn()
        for modulo in self.modulos:
            patcher = mock.patch.object(modulo, "get_connection", lambda: self.conn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _n(self, tabela):
        return self.conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]


class TestClientes(_BaseRotas):
    modulos = (clientes,)

    def _novo(self, **extra):
        dados = dict(nome="Maria Construções", tipo_pessoa="PF", cpf_cnpj=cpf_de_teste(), endereco="Rua A, 10", cidade="", uf="", telefone="", observacoes="",
                     cep="", inscricao_identidade="")
        dados.update(extra)
        return clientes.novo_salvar(**dados)

    def _editar(self, cliente_id, **extra):
        dados = dict(nome="Maria Construções", tipo_pessoa="PF", cpf_cnpj=cpf_gravado(self.conn, cliente_id), endereco="Rua A, 10", cidade="", uf="", observacoes="",
                     cep="", inscricao_identidade="")
        dados.update(extra)
        return clientes.editar_salvar(cliente_id, **dados)

    def test_nome_ausente_vira_a_mensagem_e_nao_o_422(self):
        resp = self._novo(nome="")          # o que o FastAPI passa quando o campo não vem: o padrão vazio
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do cliente."))
        self.assertEqual(self._n("clientes"), 0)

    def test_tipo_de_pessoa_invalido_e_recusado_sem_gravar(self):
        for ruim in ("XX", "", "pf"):
            resp = self._novo(tipo_pessoa=ruim)
            self.assertEqual((_tipo(resp), _msg(resp)),
                             ("danger", "Escolha o tipo de pessoa: pessoa física ou pessoa jurídica."), ruim)           # (cliente novo: desde 19/11/2026 "não informado" não vale)
        self.assertEqual(self._n("clientes"), 0)

    def test_tipo_de_pessoa_invalido_na_edicao(self):
        self.conn.execute("INSERT INTO clientes (nome, origem, tipo_pessoa) VALUES ('Antigo da planilha', 'migrado', 'PENDENTE')")         # (o cliente novo já não pode ser "não informado")
        self.conn.commit()
        cliente = self.conn.execute("SELECT id FROM clientes").fetchone()[0]
        resp = self._editar(cliente, tipo_pessoa="XX")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(self.conn.execute("SELECT tipo_pessoa FROM clientes WHERE id=?", (cliente,)).fetchone()[0], "PENDENTE")
        resp = self._editar(cliente, tipo_pessoa="PJ")
        self.assertEqual(_tipo(resp), "success")

    def test_os_dois_tipos_validos_cadastram_e_nao_informado_nao_vale_no_cliente_novo(self):
        for i, (tipo, documento) in enumerate((("PF", cpf_de_teste()), ("PJ", "11.222.333/0001-81"))):
            self.assertEqual(_tipo(self._novo(nome=f"Cliente {i}", tipo_pessoa=tipo, cpf_cnpj=documento)), "success", tipo)
        self.assertEqual(_tipo(self._novo(nome="Cliente 9", tipo_pessoa="PENDENTE")), "danger")
        self.assertEqual(self._n("clientes"), 2)


class TestEquipamentos(_BaseRotas):
    modulos = (equipamentos,)

    def _novo(self, **extra):
        dados = dict(nome=f"Roçadeira {self._n('equipamentos')}", categoria="Teste", tipo_negocio="locacao", tipo_precificacao="pacote_periodo",
                     unidade="unidade", preco_diaria="60", preco_semana="250", preco_quinzena="400", preco_mes="700", preco_venda="0",
                     quantidade_total="", valor_aquisicao="")
        dados.update(extra)
        return equipamentos.novo_salvar(**dados)

    def _criar(self, **extra):
        resp = self._novo(**extra)
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.conn.commit()
        return self.conn.execute("SELECT id FROM equipamentos ORDER BY id DESC LIMIT 1").fetchone()[0]

    def _editar(self, equip_id, **extra):
        dados = dict(nome="Roçadeira 0", categoria="Teste", status="disponivel", tipo_precificacao="pacote_periodo", unidade="unidade",
                     preco_diaria="60", preco_semana="250", preco_quinzena="400", preco_mes="700", preco_venda="", quantidade_total="",
                     valor_aquisicao="", observacoes="")
        dados.update(extra)
        return equipamentos.editar_salvar(equip_id, **dados)

    # ------------------------------------------------------------------ cadastro novo
    def test_nome_ausente_vira_a_mensagem(self):
        resp = self._novo(nome="")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do equipamento."))
        self.assertEqual(self._n("equipamentos"), 0)

    def test_quantidade_total_em_texto_ou_decimal_e_recusada(self):
        for ruim in ("abc", "2.5", "2,5", "1e3"):
            resp = self._novo(quantidade_total=ruim)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "A quantidade total precisa ser um número inteiro, por exemplo 10."), ruim)
        resp = self._novo(quantidade_total="99999999999999999999")
        self.assertIn("A quantidade total passa do limite de 1.000.000", _msg(resp))
        self.assertEqual(self._n("equipamentos"), 0)

    def test_quantidade_total_boa_e_em_branco(self):
        self.assertEqual(_tipo(self._novo(quantidade_total="12")), "success")
        self.assertEqual(_tipo(self._novo(quantidade_total="")), "success")
        quantidades = [r[0] for r in self.conn.execute("SELECT quantidade_total FROM equipamentos ORDER BY id").fetchall()]
        self.assertEqual(quantidades, [12, None])

    def test_quantidade_negativa_continua_com_a_mensagem_de_antes(self):
        self.assertEqual(_msg(self._novo(quantidade_total="-1")), "A quantidade total não pode ser negativa.")

    def test_valor_de_aquisicao_em_texto_e_recusado(self):
        for ruim in ("mil", "R$ 10", "1.500,50"):
            resp = self._novo(valor_aquisicao=ruim)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "O valor de compra precisa ser um número, por exemplo 60,50."), ruim)
        self.assertEqual(self._n("equipamentos"), 0)

    def test_valor_de_aquisicao_com_virgula_e_aceito(self):
        self._criar(valor_aquisicao="1500,50")
        self.assertEqual(self.conn.execute("SELECT valor_aquisicao FROM equipamentos").fetchone()[0], 1500.5)

    def test_preco_em_texto_e_recusado_com_o_nome_do_campo(self):
        for campo, rotulo in (("preco_diaria", "O preço da diária"), ("preco_semana", "O preço da semana"),
                              ("preco_quinzena", "O preço da quinzena"), ("preco_mes", "O preço do mês"), ("preco_venda", "O preço de venda")):
            resp = self._novo(**{campo: "abc"})
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", f"{rotulo} precisa ser um número, por exemplo 60,50."), campo)
        self.assertEqual(self._n("equipamentos"), 0)

    def test_preco_com_virgula_e_numero_pronto_e_em_branco_e_recusado(self):
        self._criar(preco_diaria="60,75", preco_semana="250,5", preco_quinzena=400, preco_mes=700.5)
        linha = self.conn.execute("SELECT preco_diaria, preco_semana, preco_quinzena, preco_mes FROM equipamentos").fetchone()
        self.assertEqual(tuple(linha), (60.75, 250.5, 400.0, 700.5))
        resp = self._novo(preco_semana="")                                         # os quatro preços são obrigatórios: em branco é recusado, com o nome do que falta
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("Falta: semana.", _msg(resp))

    def test_nan_e_inf_continuam_com_a_mensagem_de_valores_invalidos(self):
        for texto in ("nan", "inf"):
            self.assertEqual(_msg(self._novo(preco_diaria=texto)), "Digite os preços só com números, por exemplo 250,00.", texto)

    def test_tipo_de_precificacao_invalido_nao_e_gravado(self):
        for ruim in ("xx", "", "PACOTE_PERIODO"):
            resp = self._novo(tipo_precificacao=ruim)
            self.assertEqual((_tipo(resp), _msg(resp)),
                             ("danger", "Escolha como o equipamento é cobrado: pacote fechado por período ou taxa por peça e por dia."), ruim)
        self.assertEqual(self._n("equipamentos"), 0)

    def test_os_dois_tipos_de_precificacao_validos_continuam(self):
        for tipo in ("pacote_periodo", "por_peca_dia"):
            taxas = dict(preco_diaria="5", preco_semana="3", preco_quinzena="2", preco_mes="1") if tipo == "por_peca_dia" else {}
            self.assertEqual(_tipo(self._novo(tipo_precificacao=tipo, **taxas)), "success", tipo)

    # ------------------------------------------------------------------ editar
    def test_editar_com_numeros_ruins_nao_muda_o_equipamento(self):
        equip = self._criar(valor_aquisicao="1000")
        for campo, valor in (("quantidade_total", "abc"), ("quantidade_total", "2.5"), ("valor_aquisicao", "mil"), ("preco_diaria", "abc"),
                             ("preco_venda", "abc"), ("tipo_precificacao", "xx")):
            resp = self._editar(equip, **{campo: valor})
            self.assertEqual(_tipo(resp), "danger", (campo, valor))
        linha = self.conn.execute("SELECT preco_diaria, quantidade_total, valor_aquisicao, tipo_precificacao FROM equipamentos WHERE id=?", (equip,)).fetchone()
        self.assertEqual(tuple(linha), (60.0, None, 1000.0, "pacote_periodo"))

    def test_editar_com_valores_bons_continua_funcionando(self):
        equip = self._criar()
        resp = self._editar(equip, preco_diaria="65,5", preco_semana="40", preco_quinzena="30", preco_mes="20", quantidade_total="8", valor_aquisicao="2000",
                            preco_venda="", tipo_precificacao="por_peca_dia")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Equipamento atualizado."))
        linha = self.conn.execute("SELECT preco_diaria, quantidade_total, valor_aquisicao, tipo_precificacao FROM equipamentos WHERE id=?", (equip,)).fetchone()
        self.assertEqual(tuple(linha), (65.5, 8, 2000.0, "por_peca_dia"))

    def test_editar_item_de_venda_sem_preco_de_locacao(self):
        equip = self._criar(tipo_negocio="venda", preco_venda="50")
        resp = self._editar(equip, preco_diaria="", preco_semana="", preco_quinzena="", preco_mes="", preco_venda="55,90")
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.assertEqual(self.conn.execute("SELECT preco_venda FROM equipamentos WHERE id=?", (equip,)).fetchone()[0], 55.9)


class TestFornecedores(_BaseRotas):
    modulos = (fornecedores,)

    def test_razao_social_ausente_vira_a_mensagem(self):
        resp = fornecedores.novo_salvar(razao_social="", nome_fantasia="", cnpj_cpf="", telefone="", email="", endereco="", categoria="",
                                        observacoes="")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe a razão social do fornecedor."))
        self.assertEqual(self._n("fornecedores"), 0)


if __name__ == "__main__":
    unittest.main()
