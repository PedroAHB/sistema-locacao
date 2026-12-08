"""Cadastro de cliente com tipo, CPF/CNPJ e endereço obrigatórios (pedido do dono em 19/11/2026).

A regra:
- **cliente NOVO**: o tipo (pessoa física ou jurídica; "não informado" deixa de valer), o CPF/CNPJ e o endereço são obrigatórios, na tela (campo `required` e a palavra "obrigatório" no rótulo) e no
  servidor (que confere de novo: um pedido sem o campo, ou só com espaços, volta com uma frase simples e não grava nada);
- **cliente que já existe**: o que ele JÁ TEM não se apaga (nem o tipo volta para "não informado"), mas o que ele não tinha continua podendo ficar em branco. Na planilha antiga, boa parte dos
  clientes ativos não têm um dos três: exigir tudo na edição travaria até a correção de um apelido ou de uma observação desses cadastros. Quem quiser completar esses cadastros preenche o que falta.
O formato do CPF/CNPJ (11 ou 14 números), o aviso de dígito errado e o aviso de documento repetido seguem como eram.

Rodar com:
    python -m unittest tests.test_cliente_com_dados_obrigatorios
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.cadastros import formatar_documento
from app.validacao import validar_dados_obrigatorios_do_cliente as validar
from tests.ajuda_cliente import cpf_de_teste, dados_do_cliente
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
README = (RAIZ / "README.md").read_text(encoding="utf-8")
COMPLETO = {"tipo_pessoa": "PF", "cpf_cnpj": "529.982.247-25", "endereco": "Rua A, 10"}
ANTIGO_SEM_NADA = {"tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": None}


class TestARegra(unittest.TestCase):
    def test_cliente_novo_precisa_dos_tres(self):
        self.assertIsNone(validar("PF", "529.982.247-25", "Rua A, 10"))
        self.assertIsNone(validar("PJ", "11.222.333/0001-81", "Av. B, 20"))
        self.assertIn("tipo de pessoa", validar("", "529.982.247-25", "Rua A, 10"))
        self.assertIn("tipo de pessoa", validar("PENDENTE", "529.982.247-25", "Rua A, 10"))
        self.assertIn("tipo de pessoa", validar("XX", "529.982.247-25", "Rua A, 10"))
        self.assertEqual(validar("PF", "", "Rua A, 10"), "Informe o CPF ou o CNPJ do cliente.")
        self.assertEqual(validar("PF", "   ", "Rua A, 10"), "Informe o CPF ou o CNPJ do cliente.")
        self.assertEqual(validar("PF", "529.982.247-25", ""), "Informe o endereço do cliente.")
        self.assertEqual(validar("PF", "529.982.247-25", "  \t "), "Informe o endereço do cliente.")

    def test_a_primeira_falta_e_a_que_aparece(self):
        self.assertIn("tipo de pessoa", validar("", "", ""))
        self.assertEqual(validar("PF", "", ""), "Informe o CPF ou o CNPJ do cliente.")

    def test_cliente_que_ja_existe_nao_apaga_o_que_tinha(self):
        self.assertIsNone(validar("PF", "529.982.247-25", "Rua A, 10", COMPLETO))
        self.assertIn("já tem o tipo", validar("PENDENTE", "529.982.247-25", "Rua A, 10", COMPLETO))
        self.assertIn("já tem o tipo", validar("", "529.982.247-25", "Rua A, 10", COMPLETO))
        self.assertIn("já tem CPF/CNPJ", validar("PF", "", "Rua A, 10", COMPLETO))
        self.assertIn("já tem endereço", validar("PF", "529.982.247-25", "   ", COMPLETO))
        self.assertIsNone(validar("PJ", "11.222.333/0001-81", "Rua A, 10", COMPLETO))                   # trocar o tipo, o número e o endereço por outros é permitido

    def test_cliente_antigo_sem_o_dado_continua_editavel(self):
        self.assertIsNone(validar("PENDENTE", "", "", ANTIGO_SEM_NADA))
        self.assertIsNone(validar("PF", "", "", ANTIGO_SEM_NADA))
        self.assertIsNone(validar("PF", "529.982.247-25", "Rua A, 10", ANTIGO_SEM_NADA))              # e pode completar
        parcial = {"tipo_pessoa": "PF", "cpf_cnpj": None, "endereco": "Rua A, 10"}
        self.assertIsNone(validar("PF", "", "Rua A, 10", parcial))
        self.assertIn("já tem endereço", validar("PF", "", "", parcial))                                # mas o que tinha (o endereço) não se apaga


class TestNaTela(BaseComServidor):
    def _cliente_completo(self, nome="Cliente completo"):
        return self._sql("INSERT INTO clientes (nome, origem, tipo_pessoa, cpf_cnpj, endereco) VALUES (?, 'sistema', 'PF', ?, 'Rua A, 10') RETURNING id", nome, cpf_de_teste())[0][0]

    def _cliente_antigo(self, nome="Cliente da planilha"):
        return self._sql("INSERT INTO clientes (nome, origem, tipo_pessoa) VALUES (?, 'migrado', 'PENDENTE') RETURNING id", nome)[0][0]

    def _campo(self, corpo, id_do_campo):
        return re.search(r"<(?:input|select)\b[^>]*\bid=\"" + id_do_campo + r"\"[^>]*>", corpo).group(0)

    def _rotulo(self, corpo, id_do_campo):
        return re.search(r'<label for="' + id_do_campo + r'">(.*?)</label>', corpo, re.S).group(1)

    def _quantos(self, nome):
        return self._um("SELECT COUNT(*) FROM clientes WHERE nome = ?", nome)

    # ---- a tela
    def test_o_formulario_de_cliente_novo_exige_os_tres(self):
        corpo = self._pedido("GET", "/clientes/novo").corpo
        for campo in ("campo-tipo-pessoa", "campo-cpf-cnpj", "campo-endereco"):
            self.assertIn(" required", self._campo(corpo, campo), campo)
            self.assertIn('<span class="req">obrigatório</span>', self._rotulo(corpo, campo), campo)
        select = re.search(r'<select id="campo-tipo-pessoa".*?</select>', corpo, re.S).group(0)
        self.assertIn('<option value="" selected>Escolha…</option>', select)
        self.assertNotIn("PENDENTE", select)                                                              # "não informado" deixa de ser uma escolha

    def test_o_formulario_de_cliente_completo_exige_os_tres_tambem(self):
        corpo = self._pedido("GET", f"/clientes/{self._cliente_completo()}/editar").corpo
        for campo in ("campo-tipo-pessoa", "campo-cpf-cnpj", "campo-endereco"):
            self.assertIn(" required", self._campo(corpo, campo), campo)
        select = re.search(r'<select id="campo-tipo-pessoa".*?</select>', corpo, re.S).group(0)
        self.assertNotIn("PENDENTE", select)
        self.assertNotIn('value=""', select)

    def test_o_formulario_de_cliente_antigo_sem_o_dado_nao_exige(self):
        corpo = self._pedido("GET", f"/clientes/{self._cliente_antigo()}/editar").corpo
        for campo in ("campo-tipo-pessoa", "campo-cpf-cnpj", "campo-endereco"):
            self.assertNotIn(" required", self._campo(corpo, campo), campo)
            self.assertNotIn("obrigatório", self._rotulo(corpo, campo), campo)
        self.assertIn('<option value="PENDENTE" selected>Não informado</option>', corpo)                 # o tipo antigo continua escolhível, só neste cadastro

    def test_o_nome_continua_obrigatorio_e_o_resto_nao_ganhou_marcador(self):
        corpo = self._pedido("GET", "/clientes/novo").corpo
        formulario = corpo.split('<form class="card"', 1)[1].split("</form>", 1)[0]
        self.assertEqual(formulario.count('<span class="req">obrigatório</span>'), 4)                    # nome, tipo, CPF/CNPJ e endereço
        for campo in ("campo-cidade", "campo-uf", "cep", "campo-apelido", "campo-telefone", "inscricao_identidade", "campo-observacoes"):
            self.assertNotIn(" required", re.search(r"<(?:input|select|textarea)\b[^>]*\bid=\"" + campo + r"\"[^>]*>", formulario).group(0), campo)

    # ---- o servidor
    def test_cliente_novo_sem_um_dos_tres_volta_com_a_frase_e_nao_grava(self):
        casos = [({"tipo_pessoa": ""}, "tipo de pessoa"), ({"tipo_pessoa": "PENDENTE"}, "tipo de pessoa"), ({"cpf_cnpj": ""}, "Informe o CPF ou o CNPJ"),
                 ({"cpf_cnpj": "   "}, "Informe o CPF ou o CNPJ"), ({"endereco": ""}, "Informe o endereço"), ({"endereco": "   "}, "Informe o endereço")]
        for mudanca, frase in casos:
            nome = f"Cliente sem dado {self._n()}"
            r = self._pedido("POST", "/clientes/novo", dados_do_cliente(nome, **mudanca))
            self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", "/clientes/novo"), mudanca)
            self.assertIn(frase, r.msg, mudanca)
            self.assertEqual(self._quantos(nome), 0, f"{mudanca}: o cliente foi gravado")

    def test_cliente_novo_sem_o_campo_no_pedido_tambem_e_recusado(self):
        nome = f"Cliente sem campo {self._n()}"
        r = self._pedido("POST", "/clientes/novo", {"nome": nome})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertEqual(self._quantos(nome), 0)

    def test_cliente_novo_completo_e_gravado(self):
        nome = f"Cliente completo {self._n()}"
        dados = dados_do_cliente(nome, telefone="(19) 99999-1234")
        r = self._pedido("POST", "/clientes/novo", dados)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        linha = self._sql("SELECT tipo_pessoa, cpf_cnpj, endereco, origem FROM clientes WHERE nome = ?", nome)[0]
        self.assertEqual(tuple(linha), ("PF", formatar_documento(dados["cpf_cnpj"]), "Rua das Flores, 100", "sistema"))      # guardado com a pontuação (08/12/2026)

    def test_o_formato_do_documento_segue_sendo_conferido(self):
        r = self._pedido("POST", "/clientes/novo", dados_do_cliente(f"Doc curto {self._n()}", cpf_cnpj="123"))
        self.assertEqual((r.tipo, r.caminho), ("danger", "/clientes/novo"))
        self.assertIn("11 números", r.msg)

    def test_editar_nao_deixa_apagar_o_que_o_cliente_ja_tem(self):
        for apagar, frase in (({"tipo_pessoa": "PENDENTE"}, "já tem o tipo"), ({"cpf_cnpj": ""}, "já tem CPF/CNPJ"), ({"endereco": ""}, "já tem endereço")):
            cid = self._cliente_completo(f"Completo {self._n()}")
            dados = {"nome": "Nome novo", "tipo_pessoa": "PF", "cpf_cnpj": self._um("SELECT cpf_cnpj FROM clientes WHERE id=?", cid), "endereco": "Rua A, 10", **apagar}
            r = self._pedido("POST", f"/clientes/{cid}/editar", dados)
            self.assertEqual((r.status, r.tipo, r.caminho), (303, "danger", f"/clientes/{cid}/editar"), apagar)
            self.assertIn(frase, r.msg, apagar)
            self.assertNotEqual(self._um("SELECT nome FROM clientes WHERE id=?", cid), "Nome novo", f"{apagar}: o cadastro foi mexido")

    def test_editar_um_cliente_completo_com_os_tres_funciona(self):
        cid = self._cliente_completo(f"Completo {self._n()}")
        dados = dados_do_cliente("Nome corrigido", tipo_pessoa="PJ", cpf_cnpj="11.222.333/0001-81", endereco="Av. B, 20")
        r = self._pedido("POST", f"/clientes/{cid}/editar", dados)
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(tuple(self._sql("SELECT nome, tipo_pessoa, endereco FROM clientes WHERE id=?", cid)[0]), ("Nome corrigido", "PJ", "Av. B, 20"))

    def test_editar_um_cliente_antigo_sem_os_dados_continua_possivel(self):
        cid = self._cliente_antigo(f"Antigo {self._n()}")
        r = self._pedido("POST", f"/clientes/{cid}/editar", {"nome": "Antigo corrigido", "tipo_pessoa": "PENDENTE", "cpf_cnpj": "", "endereco": "", "observacoes": "só uma observação"})
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(tuple(self._sql("SELECT nome, tipo_pessoa, cpf_cnpj, endereco, observacoes FROM clientes WHERE id=?", cid)[0]), ("Antigo corrigido", "PENDENTE", None, None, "só uma observação"))

    def test_o_cliente_antigo_pode_completar_o_cadastro(self):
        cid = self._cliente_antigo(f"Antigo {self._n()}")
        cpf = cpf_de_teste()
        r = self._pedido("POST", f"/clientes/{cid}/editar", {"nome": "Antigo completo", "tipo_pessoa": "PF", "cpf_cnpj": cpf, "endereco": "Rua C, 30"})
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(tuple(self._sql("SELECT tipo_pessoa, cpf_cnpj, endereco FROM clientes WHERE id=?", cid)[0]), ("PF", formatar_documento(cpf), "Rua C, 30"))
        # agora que tem, não pode voltar a apagar
        r = self._pedido("POST", f"/clientes/{cid}/editar", {"nome": "Antigo completo", "tipo_pessoa": "PF", "cpf_cnpj": "", "endereco": "Rua C, 30"})
        self.assertEqual(r.tipo, "danger")


class TestOReadme(unittest.TestCase):
    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Cliente com tipo, CPF/CNPJ e endereço obrigatórios**")[1].split("\n- **")[0]
        for esperado in ("/clientes/novo", "JÁ TEM", "muitos clientes antigos", "validar_dados_obrigatorios_do_cliente", "tests/test_cliente_com_dados_obrigatorios.py", "tests/ajuda_cliente.py"):
            self.assertIn(esperado, trecho)
        passo = README.split("### 4.2. Cadastrar um cliente novo")[1].split("### 4.3.")[0]
        for esperado in ("**tipo**", "**CPF/CNPJ**", "**endereço**", "Os dados obrigatórios", "já tem"):
            self.assertIn(esperado, passo)


if __name__ == "__main__":
    unittest.main()
