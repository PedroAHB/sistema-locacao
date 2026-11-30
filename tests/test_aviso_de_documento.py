"""Testes: CPF/CNPJ com o dígito verificador errado só AVISA (app/validacao.py: aviso_de_documento).

- as contas do dígito verificador (cpf_valido, cnpj_valido) acertam os exemplos conhecidos e recusam sequência repetida;
- cadastrar ou editar cliente e fornecedor com um documento de dígito errado SALVA do mesmo jeito e mostra um aviso amarelo; com o documento certo, ou em branco, o
  aviso não aparece (a mensagem de sempre);
- os dados da empresa (Configurações) seguem a mesma regra para o CNPJ;
- a quantidade errada de números continua sendo RECUSADA (como sempre foi): o aviso é só para o dígito.

Só os exemplos de documento permitidos pela trava de dados reais dos testes (111.444.777-35, 529.982.247-25 e 11.222.333/0001-81) e um dígito trocado deles.

Rodar com:
    python -m unittest tests.test_aviso_de_documento
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import aviso_de_documento, cnpj_valido, cpf_valido
from tests.ajuda_servidor import BaseComServidor

CPF_CERTO = "111.444.777-35"
CPF_OUTRO_CERTO = "529.982.247-25"
CPF_ERRADO = "111.444.777-36"
CNPJ_CERTO = "11.222.333/0001-81"
CNPJ_ERRADO = "11.222.333/0001-82"
AVISO = "parece estar com algum número errado"


class TestContasDoDigito(unittest.TestCase):
    def test_cpf(self):
        self.assertTrue(cpf_valido("11144477735"))
        self.assertTrue(cpf_valido("52998224725"))
        self.assertFalse(cpf_valido("11144477736"))
        self.assertFalse(cpf_valido("11111111111"), "sequência repetida não vale")
        self.assertFalse(cpf_valido("1114447773"), "faltou um número")
        self.assertFalse(cpf_valido("1114447773a"), "só números")

    def test_cnpj(self):
        self.assertTrue(cnpj_valido("11222333000181"))
        self.assertFalse(cnpj_valido("11222333000182"))
        self.assertFalse(cnpj_valido("00000000000000"), "sequência repetida não vale")
        self.assertFalse(cnpj_valido("1122233300018"), "faltou um número")


class TestFraseDeAviso(unittest.TestCase):
    def test_documento_certo_ou_vazio_nao_avisa(self):
        for texto in (CPF_CERTO, "11144477735", CNPJ_CERTO, "", None, "   "):
            self.assertIsNone(aviso_de_documento(texto), texto)

    def test_digito_errado_avisa_dizendo_se_e_cpf_ou_cnpj(self):
        self.assertIn(f'O CPF "{CPF_ERRADO}" {AVISO}', aviso_de_documento(CPF_ERRADO))
        self.assertIn(f'O CNPJ "{CNPJ_ERRADO}" {AVISO}', aviso_de_documento(CNPJ_ERRADO))
        self.assertIn("foi salvo mesmo assim", aviso_de_documento(CPF_ERRADO))

    def test_quantidade_errada_de_numeros_nao_e_assunto_do_aviso(self):
        for texto in ("123", "1114447773", "111444777355", "abcdefghijk"):
            self.assertIsNone(aviso_de_documento(texto), texto)

    def test_texto_enorme_aparece_so_em_resumo_na_frase(self):
        frase = aviso_de_documento(CPF_ERRADO + " " + "x" * 500)
        self.assertIn("…", frase)
        self.assertLess(len(frase), 250)


class TestTelas(BaseComServidor):
    def test_cliente_novo_com_digito_errado_salva_e_avisa(self):
        r = self._pedido("POST", "/clientes/novo", {"nome": "Doc Errado", "tipo_pessoa": "PF", "cpf_cnpj": CPF_ERRADO, "endereco": "Rua A, 10"})
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Cliente cadastrado.", r.msg)
        self.assertIn(AVISO, r.msg)
        self.assertEqual(self._um("SELECT cpf_cnpj FROM clientes WHERE nome='Doc Errado'"), CPF_ERRADO, "o documento foi guardado como digitado")

    def test_cliente_novo_com_documento_certo_nao_avisa_e_sem_documento_e_recusado(self):
        r = self._pedido("POST", "/clientes/novo", {"nome": "Doc Certo", "tipo_pessoa": "PF", "cpf_cnpj": CPF_CERTO, "endereco": "Rua A, 10"})
        self.assertEqual((r.msg, r.tipo), ("Cliente cadastrado.", "success"))
        r = self._pedido("POST", "/clientes/novo", {"nome": "Sem Doc", "tipo_pessoa": "PF", "cpf_cnpj": "", "endereco": "Rua A, 10"})
        self.assertEqual((r.msg, r.tipo), ("Informe o CPF ou o CNPJ do cliente.", "danger"))              # desde 19/11/2026 o CPF/CNPJ é obrigatório no cliente novo (e isso não é aviso de dígito)

    def test_cliente_novo_com_quantidade_errada_continua_recusado(self):
        r = self._pedido("POST", "/clientes/novo", {"nome": "Doc Curto", "tipo_pessoa": "PF", "cpf_cnpj": "123", "endereco": "Rua A, 10"})
        self.assertEqual(r.tipo, "danger")
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes WHERE nome='Doc Curto'"), 0)

    def test_editar_cliente_avisa_a_cada_salvamento_enquanto_o_digito_estiver_errado(self):
        cid = self._cliente("Para Editar")
        dados = {"nome": "Para Editar", "tipo_pessoa": "PF", "cpf_cnpj": CPF_ERRADO}
        r = self._pedido("POST", f"/clientes/{cid}/editar", dados)
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Dados atualizados.", r.msg)
        self.assertIn(AVISO, r.msg)
        r = self._pedido("POST", f"/clientes/{cid}/editar", dict(dados, cpf_cnpj=CPF_OUTRO_CERTO))
        self.assertEqual((r.msg, r.tipo), ("Dados atualizados.", "success"))

    def test_aviso_do_documento_se_soma_ao_aviso_de_cadastro_repetido(self):
        self._pedido("POST", "/clientes/novo", {"nome": "Primeiro Repetido", "tipo_pessoa": "PF", "cpf_cnpj": CPF_ERRADO, "endereco": "Rua A, 10"})
        r = self._pedido("POST", "/clientes/novo", {"nome": "Segundo Repetido", "tipo_pessoa": "PF", "cpf_cnpj": CPF_ERRADO, "endereco": "Rua A, 10"})
        self.assertEqual(r.tipo, "warning")
        self.assertIn("já existe um cadastro ativo com o mesmo CPF/CNPJ", r.msg)
        self.assertIn(AVISO, r.msg)

    def test_fornecedor_novo_e_editado(self):
        r = self._pedido("POST", "/fornecedores/novo", {"razao_social": "Forn Doc Errado", "cnpj_cpf": CNPJ_ERRADO})
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Fornecedor cadastrado.", r.msg)
        self.assertIn(AVISO, r.msg)
        fid = self._um("SELECT id FROM fornecedores WHERE razao_social='Forn Doc Errado'")
        r = self._pedido("POST", f"/fornecedores/{fid}/editar", {"razao_social": "Forn Doc Errado", "cnpj_cpf": CNPJ_CERTO})
        self.assertEqual((r.msg, r.tipo), ("Fornecedor atualizado.", "success"))
        r = self._pedido("POST", f"/fornecedores/{fid}/editar", {"razao_social": "Forn Doc Errado", "cnpj_cpf": CNPJ_ERRADO})
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Fornecedor atualizado.", r.msg)
        self.assertIn(AVISO, r.msg)

    def test_dados_da_empresa(self):
        base = {"empresa_nome": "Empresa Teste", "empresa_endereco": "Rua A", "empresa_telefone": "19999990000"}
        r = self._pedido("POST", "/config/empresa", dict(base, empresa_cnpj=CNPJ_ERRADO))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Dados da empresa atualizados.", r.msg)
        self.assertIn(AVISO, r.msg)
        self.assertEqual(self._um("SELECT valor FROM config WHERE chave='empresa_cnpj'"), CNPJ_ERRADO, "salvou mesmo assim")
        r = self._pedido("POST", "/config/empresa", dict(base, empresa_cnpj=CNPJ_CERTO))
        self.assertEqual((r.msg, r.tipo), ("Dados da empresa atualizados.", "success"))
        r = self._pedido("POST", "/config/empresa", dict(base, empresa_cnpj=""))
        self.assertEqual((r.msg, r.tipo), ("Dados da empresa atualizados.", "success"))


if __name__ == "__main__":
    unittest.main()
