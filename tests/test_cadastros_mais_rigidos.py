"""Testes do passo B.3 do teste de volume (30/09/2026): cadastros mais rígidos.

Reproduzido no teste de volume: cliente, equipamento e fornecedor cadastrados com o nome só em espaços (aparecem em branco nas
listas e nas buscas; o "required" do navegador aceita espaços), CPF/CNPJ "abcdefghijk" gravado como está, telefone "123", 120
letras e vários números colados aceitos, e nome, endereço, cidade e observações com 600 letras. Regras decididas pelo dono do
sistema:

- nome em branco recusado nos três cadastros, na criação e na edição;
- CPF/CNPJ preenchido sem nenhum número recusado (em branco continua permitido);
- telefone: conta só os números e recusa o que tem menos de 8 ou mais de 13; as letras de anotação junto do número, como
  "(19) 99999.1122 (Paulo)" (715 dos telefones reais), continuam permitidas;
- limites: nome 120, endereço e cidade 200, observações 500 caracteres (o maior que existe hoje é 104, 152 e 302); acima
  disso a gravação é RECUSADA com a mensagem, nada é cortado em silêncio;
- o que já está gravado não muda e não trava: salvar um cliente que tem um telefone antigo fora do padrão continua
  funcionando, porque o telefone não é mexido.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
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
from app.utils import validar_documento
from app.validacao import LIMITE_ENDERECO, LIMITE_NOME, LIMITE_OBSERVACOES, validar_nome, validar_tamanho, validar_telefone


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


class TestValidacoes(unittest.TestCase):
    def test_nome_em_branco_ou_so_espacos(self):
        for vazio in ("", "   ", "\n\t ", None):
            self.assertEqual(validar_nome(vazio, "Informe o nome do cliente."), "Informe o nome do cliente.")
        self.assertIsNone(validar_nome("  Maria  ", "Informe o nome do cliente."))

    def test_nome_ate_120_caracteres(self):
        self.assertIsNone(validar_nome("a" * LIMITE_NOME, "x"))
        erro = validar_nome("a" * (LIMITE_NOME + 1), "x", "O nome")
        self.assertEqual(erro, "O nome está com 121 caracteres; o máximo é 120. Escreva de forma mais curta.")

    def test_o_espaco_nas_pontas_nao_conta_no_tamanho(self):
        self.assertIsNone(validar_tamanho("  " + "a" * LIMITE_ENDERECO + "  ", "O endereço", LIMITE_ENDERECO))
        self.assertIsNotNone(validar_tamanho("a" * (LIMITE_ENDERECO + 1), "O endereço", LIMITE_ENDERECO))

    def test_telefone_aceita_o_que_ja_existe_no_sistema(self):
        for ok in ("(19) 99999.1122 (Paulo)", "(19) 8888.6601 (oi)", "19 99999-0000", "3221-4455", "(19) 3221-4455 r. 12",
                   "+55 19 99999-0000", "99999-0000", "(19) 9999.1253 (vivo)"):
            self.assertIsNone(validar_telefone(ok), ok)

    def test_telefone_fora_de_8_a_13_numeros_e_recusado(self):
        self.assertIsNone(validar_telefone("1234567" + "8"))                 # 8
        self.assertIsNone(validar_telefone("1" * 13))                         # 13
        self.assertIn("tem só 7 números", validar_telefone("1234567"))
        self.assertIn("tem só 3 números", validar_telefone("123"))
        self.assertIn("tem só 1 número;", validar_telefone("(Ana) 9"))
        self.assertIn("tem 14 números; o máximo é 13", validar_telefone("1" * 14))

    def test_telefone_sem_numero_e_recusado(self):
        for ruim in ("abc", "ab" * 60, "Alexandre:", "(Joana Lima)"):
            self.assertIn("não tem nenhum número", validar_telefone(ruim), ruim)

    def test_varios_numeros_colados_sao_recusados_e_a_mensagem_manda_separar(self):
        erro = validar_telefone("(19) 99999-0000(19) 99999-0000(19) 99999-0000(19) 99999-0000")
        self.assertIn("o máximo é 13", erro)
        self.assertIn("cadastre cada um separado", erro)

    def test_a_mensagem_nao_repete_o_texto_gigante(self):
        erro = validar_telefone("ab" * 300)
        self.assertLess(len(erro), 200)
        self.assertIn("…", erro)

    def test_telefone_vazio_nao_e_assunto_daqui(self):
        self.assertIsNone(validar_telefone(""))
        self.assertIsNone(validar_telefone("   "))

    def test_documento_sem_numero_e_recusado_e_vazio_continua_permitido(self):
        self.assertIn("não tem nenhum número", validar_documento("abcdefghijk", "PF"))
        self.assertIn("não tem nenhum número", validar_documento("abcdefghijk"))
        self.assertIn("não tem nenhum número", validar_documento("---", "PENDENTE"))
        for vazio in ("", "   ", None):
            self.assertIsNone(validar_documento(vazio, "PF"))

    def test_as_regras_antigas_do_documento_continuam(self):
        self.assertIsNone(validar_documento("111.444.777-35", "PF"))
        self.assertIn("deveria ter 11 números", validar_documento("123", "PF"))
        self.assertIn("deveria ter 14 números", validar_documento("123", "PJ"))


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

    def _criar(self, **extra):
        resp = self._novo(**extra)
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.conn.commit()
        return self.conn.execute("SELECT id FROM clientes ORDER BY id DESC LIMIT 1").fetchone()[0]

    def _editar(self, cliente_id, **extra):
        dados = dict(nome="Maria Construções", tipo_pessoa="PF", cpf_cnpj=cpf_gravado(self.conn, cliente_id), endereco="Rua A, 10", cidade="", uf="", observacoes="",
                     cep="", inscricao_identidade="")
        dados.update(extra)
        return clientes.editar_salvar(cliente_id, **dados)

    # ------------------------------------------------------------------ nome
    def test_nome_so_com_espacos_e_recusado_sem_gravar(self):
        for nome in ("", "   ", "\t \n"):
            resp = self._novo(nome=nome)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do cliente."))
        self.assertEqual(self._n("clientes"), 0)

    def test_nome_acima_de_120_e_recusado(self):
        resp = self._novo(nome="a" * 121)
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "O nome está com 121 caracteres; o máximo é 120. Escreva de forma mais curta."))
        self.assertEqual(self._n("clientes"), 0)

    def test_editar_com_nome_em_branco_e_recusado_e_o_cliente_nao_muda(self):
        cliente = self._criar()
        resp = self._editar(cliente, nome="   ")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do cliente."))
        self.assertEqual(self.conn.execute("SELECT nome FROM clientes WHERE id=?", (cliente,)).fetchone()[0], "Maria Construções")

    # ------------------------------------------------------------------ tamanhos
    def test_cada_texto_tem_o_seu_limite_e_o_limite_exato_passa(self):
        for campo, limite, rotulo in (("endereco", LIMITE_ENDERECO, "O endereço"), ("cidade", LIMITE_ENDERECO, "A cidade"),
                                      ("observacoes", LIMITE_OBSERVACOES, "O campo observações")):
            resp = self._novo(**{campo: "x" * (limite + 1)})
            self.assertEqual((_tipo(resp), _msg(resp)),
                             ("danger", f"{rotulo} está com {limite + 1} caracteres; o máximo é {limite}. Escreva de forma mais curta."), campo)
            self.assertEqual(_tipo(self._novo(**{campo: "x" * limite})), "success", campo)
        self.assertEqual(self._n("clientes"), 3)        # só os três que ficaram no limite exato

    def test_nada_e_cortado_em_silencio(self):
        self._novo(observacoes="y" * 501)
        self.assertEqual(self._n("clientes"), 0)
        cliente = self._criar(observacoes="y" * 500)
        self.assertEqual(len(self.conn.execute("SELECT observacoes FROM clientes WHERE id=?", (cliente,)).fetchone()[0]), 500)

    def test_editar_com_texto_grande_demais_e_recusado(self):
        cliente = self._criar(endereco="Rua A, 10")
        resp = self._editar(cliente, endereco="x" * 201)
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(self.conn.execute("SELECT endereco FROM clientes WHERE id=?", (cliente,)).fetchone()[0], "Rua A, 10")

    def test_o_maior_texto_que_existe_hoje_continua_salvando(self):
        cliente = self._criar(nome="n" * 104, endereco="e" * 152, observacoes="o" * 302)
        resp = self._editar(cliente, nome="n" * 104, endereco="e" * 152, observacoes="o" * 302)
        self.assertEqual(_tipo(resp), "success", _msg(resp))

    # ------------------------------------------------------------------ documento
    def test_cpf_so_com_letras_e_recusado(self):
        resp = self._novo(cpf_cnpj="abcdefghijk")
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn('O CPF/CNPJ "abcdefghijk" não tem nenhum número', _msg(resp))
        self.assertEqual(self._n("clientes"), 0)
        cliente = self._criar()
        resp = self._editar(cliente, cpf_cnpj="abcdefghijk")
        self.assertEqual(_tipo(resp), "danger")

    def test_documento_em_branco_e_recusado_no_cliente_novo_mas_nao_na_edicao_de_quem_nao_tinha(self):
        """Desde 19/11/2026 o cliente novo precisa de CPF/CNPJ (tests/test_cliente_com_dados_obrigatorios.py); o da planilha antiga, que nunca teve, continua editável em branco."""
        self.assertEqual(_tipo(self._novo(cpf_cnpj="")), "danger")
        self.assertEqual(self._n("clientes"), 0)
        self.conn.execute("INSERT INTO clientes (nome, origem, tipo_pessoa) VALUES ('Antigo sem documento', 'migrado', 'PENDENTE')")
        self.conn.commit()
        antigo = self.conn.execute("SELECT id FROM clientes ORDER BY id DESC LIMIT 1").fetchone()[0]
        self.assertEqual(_tipo(self._editar(antigo, tipo_pessoa="PENDENTE", cpf_cnpj="", endereco="")), "success")

    # ------------------------------------------------------------------ telefone
    def test_cliente_novo_com_telefone_ruim_e_recusado_sem_gravar_nada(self):
        for ruim in ("123", "ab" * 60, "(19) 99999-0000(19) 99999-0000(19) 99999-0000"):
            resp = self._novo(telefone=ruim)
            self.assertEqual(_tipo(resp), "danger", ruim)
        self.assertEqual((self._n("clientes"), self._n("cliente_telefones")), (0, 0))

    def test_cliente_novo_com_telefone_anotado_e_aceito(self):
        cliente = self._criar(telefone="(19) 99999.1122 (Paulo)")
        telefone = self.conn.execute("SELECT telefone FROM cliente_telefones WHERE cliente_id=?", (cliente,)).fetchone()[0]
        self.assertIn("99999-1122", telefone)
        self.assertIn("Paulo", telefone)

    def test_adicionar_telefone_na_ficha(self):
        cliente = self._criar()
        for ruim in ("123", "abababab", "1" * 14):
            resp = clientes.add_telefone(cliente, telefone=ruim, pessoa="")
            self.assertEqual(_tipo(resp), "danger", ruim)
        self.assertEqual(self._n("cliente_telefones"), 0)
        resp = clientes.add_telefone(cliente, telefone="(19) 99999-0000", pessoa="Maria")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Telefone adicionado."))
        self.assertEqual(self._n("cliente_telefones"), 1)

    def test_editar_telefone_da_ficha(self):
        cliente = self._criar(telefone="(19) 99999-0000")
        tel = self.conn.execute("SELECT id FROM cliente_telefones").fetchone()[0]
        antes = self.conn.execute("SELECT telefone FROM cliente_telefones WHERE id=?", (tel,)).fetchone()[0]
        resp = clientes.editar_telefone(cliente, tel, telefone="123", pessoa="")
        self.assertEqual(_tipo(resp), "danger")
        self.assertEqual(self.conn.execute("SELECT telefone FROM cliente_telefones WHERE id=?", (tel,)).fetchone()[0], antes)
        resp = clientes.editar_telefone(cliente, tel, telefone="(19) 98888-1111", pessoa="Filha")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Telefone atualizado."))

    def test_telefone_antigo_fora_do_padrao_nao_trava_salvar_o_cliente(self):
        cliente = self._criar()
        self.conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, 'Alexandre:')", (cliente,))
        self.conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19)')", (cliente,))
        self.conn.commit()
        resp = self._editar(cliente, observacoes="atualizado")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Dados atualizados."))
        self.assertEqual(self._n("cliente_telefones"), 2)       # continuam como estão


class TestEquipamentos(_BaseRotas):
    modulos = (equipamentos,)

    def _novo(self, **extra):
        dados = dict(nome="Roçadeira", categoria="Teste", tipo_negocio="locacao", tipo_precificacao="pacote_periodo", unidade="unidade",
                     preco_diaria=60, preco_semana=250, preco_quinzena=400, preco_mes=700, preco_venda=0, quantidade_total="",
                     valor_aquisicao="")
        dados.update(extra)
        return equipamentos.novo_salvar(**dados)

    def _editar(self, equip_id, **extra):
        dados = dict(nome="Roçadeira", categoria="Teste", status="disponivel", tipo_precificacao="pacote_periodo", unidade="unidade",
                     preco_diaria=60, preco_semana=250, preco_quinzena=400, preco_mes=700, preco_venda="", quantidade_total="",
                     valor_aquisicao="", observacoes="")
        dados.update(extra)
        return equipamentos.editar_salvar(equip_id, **dados)

    def test_nome_so_com_espacos_e_recusado(self):
        for nome in ("", "    "):
            resp = self._novo(nome=nome)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do equipamento."))
        self.assertEqual(self._n("equipamentos"), 0)

    def test_nome_acima_de_120_e_recusado_e_120_passa(self):
        self.assertEqual(_tipo(self._novo(nome="a" * 121)), "danger")
        self.assertEqual(self._n("equipamentos"), 0)
        self.assertEqual(_tipo(self._novo(nome="a" * 120)), "success")

    def test_editar_nome_em_branco_ou_observacoes_grandes_demais(self):
        self.assertEqual(_tipo(self._novo()), "success")
        self.conn.commit()
        equip = self.conn.execute("SELECT id FROM equipamentos").fetchone()[0]
        resp = self._editar(equip, nome="   ")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe o nome do equipamento."))
        resp = self._editar(equip, observacoes="o" * 501)
        self.assertEqual((_tipo(resp), _msg(resp)),
                         ("danger", "O campo observações está com 501 caracteres; o máximo é 500. Escreva de forma mais curta."))
        self.assertEqual(self.conn.execute("SELECT nome FROM equipamentos WHERE id=?", (equip,)).fetchone()[0], "Roçadeira")
        self.assertEqual(_tipo(self._editar(equip, observacoes="o" * 500)), "success")


class TestFornecedores(_BaseRotas):
    modulos = (fornecedores,)

    def _novo(self, **extra):
        dados = dict(razao_social="Ferragens Campinas", nome_fantasia="", cnpj_cpf="", telefone="", email="", endereco="",
                     categoria="", observacoes="")
        dados.update(extra)
        return fornecedores.novo_salvar(**dados)

    def _editar(self, fid, **extra):
        dados = dict(razao_social="Ferragens Campinas", nome_fantasia="", cnpj_cpf="", telefone="", email="", endereco="",
                     categoria="", observacoes="")
        dados.update(extra)
        return fornecedores.editar_salvar(fid, **dados)

    def test_razao_social_so_com_espacos_e_recusada(self):
        for vazio in ("", "   "):
            resp = self._novo(razao_social=vazio)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", "Informe a razão social do fornecedor."))
        self.assertEqual(self._n("fornecedores"), 0)

    def test_tamanhos(self):
        for campo, limite, rotulo in (("razao_social", LIMITE_NOME, "A razão social"), ("nome_fantasia", LIMITE_NOME, "O nome fantasia"),
                                      ("endereco", LIMITE_ENDERECO, "O endereço"), ("observacoes", LIMITE_OBSERVACOES, "O campo observações")):
            resp = self._novo(**{campo: "x" * (limite + 1)})
            self.assertEqual((_tipo(resp), _msg(resp)),
                             ("danger", f"{rotulo} está com {limite + 1} caracteres; o máximo é {limite}. Escreva de forma mais curta."), campo)
            self.assertEqual(_tipo(self._novo(**{campo: "x" * limite})), "success", campo)

    def test_documento_sem_numero_e_telefone_ruim(self):
        resp = self._novo(cnpj_cpf="abcdefghijk")
        self.assertIn("não tem nenhum número", _msg(resp))
        resp = self._novo(telefone="123")
        self.assertIn("tem só 3 números", _msg(resp))
        resp = self._novo(telefone="(19) 3221-4455")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self._n("fornecedores"), 1)

    def test_editar(self):
        self.assertEqual(_tipo(self._novo()), "success")
        self.conn.commit()
        fid = self.conn.execute("SELECT id FROM fornecedores").fetchone()[0]
        self.assertEqual(_msg(self._editar(fid, razao_social="  ")), "Informe a razão social do fornecedor.")
        self.assertEqual(_tipo(self._editar(fid, telefone="123")), "danger")
        self.assertEqual(self.conn.execute("SELECT razao_social FROM fornecedores WHERE id=?", (fid,)).fetchone()[0], "Ferragens Campinas")
        self.assertEqual(_tipo(self._editar(fid, telefone="(19) 99999-0000", observacoes="entrega às terças")), "success")


if __name__ == "__main__":
    unittest.main()
