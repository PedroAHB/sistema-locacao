"""Testes: o CPF/CNPJ digitado à mão no cadastro do cliente é guardado com a pontuação de sempre (como os que vieram da planilha), e as buscas de cliente acham
o documento digitado com ou sem pontos (achado do teste de 07/12/2026: "52998224725" ficava sem pontos e a busca "529.982.247-25" não achava esse cliente).

- formatar_documento: 11 números viram 000.000.000-00, 14 viram 00.000.000/0000-00, o que já tem pontos fica igual, vazio vira None;
- digitos_da_busca: só uma busca de números e sinais, com pelo menos 3 números, procura sem pontos (com letra nunca);
- cadastrar e editar cliente guardam o documento formatado;
- a lista de Clientes, o campo de escolher cliente (/clientes/buscar.json) e o filtro de cliente do relatório Contratos por período acham o documento gravado com
  pontos por uma busca sem pontos, e o gravado sem pontos (cadastro antigo) por uma busca com pontos.

Só os exemplos de documento permitidos pela trava de dados reais dos testes (111.444.777-35, 529.982.247-25 e 11.222.333/0001-81).

Rodar com:
    python -m unittest tests.test_documento_formatado_e_busca_sem_pontos
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.cadastros import digitos_da_busca, formatar_documento
from tests.ajuda_servidor import BaseComServidor


class TestFormatarDocumento(unittest.TestCase):
    def test_cpf_e_cnpj_ganham_a_pontuacao(self):
        self.assertEqual(formatar_documento("52998224725"), "529.982.247-25")
        self.assertEqual(formatar_documento(" 529 982 247 25 "), "529.982.247-25")
        self.assertEqual(formatar_documento("11222333000181"), "11.222.333/0001-81")
        self.assertEqual(formatar_documento("11.222.333/0001-81"), "11.222.333/0001-81")
        self.assertEqual(formatar_documento("111.444.777-35"), "111.444.777-35")

    def test_vazio_e_quantidade_errada(self):
        self.assertIsNone(formatar_documento(""))
        self.assertIsNone(formatar_documento("   "))
        self.assertIsNone(formatar_documento(None))
        self.assertEqual(formatar_documento("123"), "123")                 # validar_documento já recusa antes; aqui só não inventa pontuação

    def test_busca_de_numeros(self):
        self.assertEqual(digitos_da_busca("529.982.247-25"), "%52998224725%")
        self.assertEqual(digitos_da_busca("52998224725"), "%52998224725%")
        self.assertEqual(digitos_da_busca("529"), "%529%")
        self.assertIsNone(digitos_da_busca("52"))                           # menos de 3 números: traria clientes à toa
        self.assertIsNone(digitos_da_busca("Rua 529"))                      # com letra nunca procura sem pontos
        self.assertIsNone(digitos_da_busca(""))


class TestTelas(BaseComServidor):
    def _novo(self, nome, documento):
        r = self._pedido("POST", "/clientes/novo", {"nome": nome, "tipo_pessoa": "PF", "cpf_cnpj": documento, "endereco": "Rua A, 10"})
        self.assertEqual(r.status, 303, r.msg)
        return self._um("SELECT id FROM clientes WHERE nome=?", nome)

    def test_cadastrar_e_editar_guardam_com_pontos(self):
        cid = self._novo("Doc Sem Pontos", "52998224725")
        self.assertEqual(self._um("SELECT cpf_cnpj FROM clientes WHERE id=?", cid), "529.982.247-25")
        html = self._pedido("GET", f"/clientes/{cid}/editar").corpo
        versao = re.search(r'name="versao" value="([^"]*)"', html).group(1)
        r = self._pedido("POST", f"/clientes/{cid}/editar", {"nome": "Doc Sem Pontos", "tipo_pessoa": "PF", "cpf_cnpj": "11144477735", "endereco": "Rua A, 10",
                                                            "versao": versao})
        self.assertEqual(r.status, 303, r.msg)
        self.assertEqual(self._um("SELECT cpf_cnpj FROM clientes WHERE id=?", cid), "111.444.777-35")

    def test_lista_de_clientes_acha_com_e_sem_pontos(self):
        com = self._novo("Busca Com Pontos", "529.982.247-25")
        sem = self._cliente("Busca Gravado Sem Pontos")
        self._sql("UPDATE clientes SET cpf_cnpj='11144477735', tipo_pessoa='PF' WHERE id=?", sem)      # um cadastro antigo, gravado sem pontos
        self.assertIn(f'href="/clientes/{com}"', self._pedido("GET", "/clientes?q=52998224725").corpo)
        self.assertIn(f'href="/clientes/{sem}"', self._pedido("GET", "/clientes?q=" + "111.444.777-35").corpo)
        self.assertIn(f'href="/clientes/{com}"', self._pedido("GET", "/clientes?q=Busca+Com").corpo)       # a busca pelo nome continua igual

    def test_campo_de_escolher_cliente_acha_com_e_sem_pontos(self):
        com = self._novo("Escolher Com Pontos", "529.982.247-25")
        ids = [c["id"] for c in json.loads(self._pedido("GET", "/clientes/buscar.json?q=52998224725").corpo)]
        self.assertIn(com, ids)
        ids = [c["id"] for c in json.loads(self._pedido("GET", "/clientes/buscar.json?q=529.982.247-25").corpo)]
        self.assertIn(com, ids)

    def test_relatorio_de_contratos_filtra_pelo_documento_sem_pontos(self):
        cid = self._novo("Relatorio Com Pontos", "529.982.247-25")
        eq = self._equipamento()
        r, loc = self._gerar(cid, [(eq, 1, "diaria")], numero="REL-DOC-1")
        self.assertEqual(r.status, 303, r.msg)
        html = self._pedido("GET", "/relatorios/locacoes?cliente=52998224725&inicio=2026-01-01&fim=2026-12-31").corpo
        self.assertIn("REL-DOC-1", html)


if __name__ == "__main__":
    unittest.main()
