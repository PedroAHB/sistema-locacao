"""Testes: os "Dados da empresa" (Configurações) aparecem no topo das telas de relatório (Documentos); os arquivos CSV ficam exatamente como eram.

- as 6 telas em tabela (clientes, contratos por período, equipamentos mais alugados, inadimplência, faturamento por mês e por equipamento) mostram nome, CNPJ, endereço e
  telefone (este com o formato do sistema);
- campo em branco fica de fora; sem nenhum dado salvo, não aparece cabeçalho nenhum;
- o texto digitado é escapado (nunca vira HTML);
- nenhum CSV leva o cabeçalho.

Rodar com:
    python -m unittest tests.test_cabecalho_da_empresa_nos_relatorios
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

TELAS = ("/relatorios/clientes", "/relatorios/locacoes", "/relatorios/equipamentos-mais-alugados", "/relatorios/inadimplencia", "/relatorios/faturamento",
         "/relatorios/faturamento-equipamentos")


class TestCabecalho(BaseComServidor):
    def _empresa(self, **valores):
        base = {"empresa_nome": "Empresa de Teste Ltda", "empresa_cnpj": "11.222.333/0001-81", "empresa_endereco": "Rua A, 10, Campinas - SP", "empresa_telefone": "19912345678"}
        base.update(valores)
        self._sql("DELETE FROM config WHERE chave LIKE 'empresa_%'")
        for chave, valor in base.items():
            if valor is not None:
                self._sql("INSERT INTO config (chave, valor) VALUES (?, ?)", chave, valor)

    def test_as_seis_telas_mostram_o_cabecalho(self):
        self._empresa()
        for caminho in TELAS:
            r = self._pedido("GET", caminho)
            self.assertEqual(r.status, 200, caminho)
            self.assertIn('id="cabecalho-da-empresa"', r.corpo, caminho)
            self.assertIn("<strong>Empresa de Teste Ltda</strong> · CNPJ 11.222.333/0001-81 · Rua A, 10, Campinas - SP · Tel. (19) 91234-5678", r.corpo, caminho)

    def test_campo_em_branco_fica_de_fora(self):
        self._empresa(empresa_cnpj="", empresa_telefone="")
        corpo = self._pedido("GET", "/relatorios/clientes").corpo
        self.assertIn("<strong>Empresa de Teste Ltda</strong> · Rua A, 10, Campinas - SP</div>", corpo)
        self.assertNotIn("CNPJ", corpo.split('id="cabecalho-da-empresa"')[1].split("</div>")[0])
        self.assertNotIn("Tel.", corpo.split('id="cabecalho-da-empresa"')[1].split("</div>")[0])

    def test_sem_dados_salvos_nao_ha_cabecalho(self):
        self._empresa(empresa_nome=None, empresa_cnpj=None, empresa_endereco=None, empresa_telefone=None)
        for caminho in TELAS:
            self.assertNotIn("cabecalho-da-empresa", self._pedido("GET", caminho).corpo, caminho)

    def test_o_texto_digitado_e_escapado(self):
        self._empresa(empresa_nome="<b>Ops</b> & Cia", empresa_endereco="Rua <i>X</i>")
        corpo = self._pedido("GET", "/relatorios/clientes").corpo
        self.assertIn("&lt;b&gt;Ops&lt;/b&gt; &amp; Cia", corpo)
        self.assertNotIn("<b>Ops</b>", corpo)

    def test_telefone_fora_do_padrao_aparece_como_foi_digitado(self):
        self._empresa(empresa_telefone="ramal 22")
        corpo = self._pedido("GET", "/relatorios/clientes").corpo
        self.assertIn("Tel. ramal 22", corpo)

    def test_os_csv_ficam_iguais(self):
        self._empresa()
        for caminho in ("/relatorios/clientes?formato=csv", "/relatorios/locacoes?formato=csv", "/relatorios/inadimplencia?formato=csv"):
            r = self._pedido("GET", caminho)
            self.assertEqual(r.status, 200, caminho)
            self.assertNotIn("Empresa de Teste", r.corpo, caminho)
            self.assertNotIn("11.222.333", r.corpo, caminho)

    def test_a_tela_inicial_de_documentos_nao_muda(self):
        self._empresa()
        self.assertNotIn("cabecalho-da-empresa", self._pedido("GET", "/relatorios").corpo)


if __name__ == "__main__":
    unittest.main()
