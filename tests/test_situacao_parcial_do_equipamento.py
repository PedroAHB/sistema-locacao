"""Testes: o texto da situação "Parcial" na lista de Equipamentos diz o motivo (COR-09 da revisão geral das telas de 10/11/2026).

O defeito: a Roçadeira Elétrica aparecia como "Parcial (em uso)" com "Em uso agora —", porque a situação "Parcial" também vale para equipamento com peça parada em manutenção
(parte em uso OU parada por manutenção, e ainda sobra): o "(em uso)" era errado quando o motivo era 1 unidade em manutenção.

A regra: "Parcial (em uso)" só quando há peça com cliente e nada em manutenção; "Parcial (1 em manutenção)" quando o motivo é a manutenção; "Parcial (em uso, 1 em manutenção)" quando
são os dois. A parte de manutenção é o atalho para as ordens de serviço abertas do equipamento (antes era uma etiqueta separada ao lado, que agora repetiria a mesma frase). As
outras situações não mudam.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_situacao_parcial_do_equipamento
"""
import re
import sys
import unittest
from urllib.parse import quote_plus
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import EQUIPAMENTO_STATUS_LABELS, rotulo_da_situacao_do_equipamento
from tests.ajuda_servidor import BaseComServidor


class TestRotuloDaSituacao(unittest.TestCase):
    def test_parcial_diz_o_motivo(self):
        self.assertEqual(rotulo_da_situacao_do_equipamento("parcial", 2, 0), "Parcial (em uso)")
        self.assertEqual(rotulo_da_situacao_do_equipamento("parcial", 0, 1), "Parcial (1 em manutenção)")
        self.assertEqual(rotulo_da_situacao_do_equipamento("parcial", 0, 3), "Parcial (3 em manutenção)")
        self.assertEqual(rotulo_da_situacao_do_equipamento("parcial", 2, 1), "Parcial (em uso, 1 em manutenção)")

    def test_parcial_sem_motivo_nenhum_continua_so_parcial(self):
        self.assertEqual(rotulo_da_situacao_do_equipamento("parcial", 0, 0), "Parcial")

    def test_as_outras_situacoes_usam_o_nome_de_sempre_mesmo_com_manutencao_ou_uso(self):
        for situacao in ("disponivel", "alugado", "manutencao", "aguardando_manutencao", "indisponivel", "inativo"):
            self.assertEqual(rotulo_da_situacao_do_equipamento(situacao, 4, 1), EQUIPAMENTO_STATUS_LABELS[situacao], situacao)

    def test_situacao_desconhecida_volta_como_veio(self):
        self.assertEqual(rotulo_da_situacao_do_equipamento("outra", 0, 0), "outra")

    def test_o_nome_base_de_parcial_nao_afirma_mais_que_e_em_uso(self):
        self.assertEqual(EQUIPAMENTO_STATUS_LABELS["parcial"], "Parcial")


class TestListaDeEquipamentos(BaseComServidor):
    def _equipamento_com_unidades(self, quantas=3):
        nome = f"Roçadeira {self._n()}"
        eq = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes, status) "
                       "VALUES (?, 'Teste', 'locacao', 'pacote_periodo', 'peça', 10, 50, 90, 150, 'disponivel') RETURNING id", nome)[0][0]
        unidades = [self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio, ativo) VALUES (?, ?, 1) RETURNING id", eq, f"P-{self._n()}")[0][0] for _ in range(quantas)]
        return eq, nome, unidades

    def _em_manutencao(self, eq, unidade):
        return self._sql("INSERT INTO manutencao_os (numero, equipamento_id, unidade_id, tipo, status, data_abertura) VALUES (?, ?, ?, 'corretiva', 'em_manutencao', '2026-09-01') RETURNING id",
                         f"OS-T-{self._n()}", eq, unidade)[0][0]

    def _celula_da_situacao(self, nome):
        pagina = self._pedido("GET", f"/equipamentos?q={quote_plus(nome)}").corpo
        linha = re.search(r"<tr>(?:(?!</tr>).)*" + re.escape(nome) + r"(?:(?!</tr>).)*</tr>", pagina, re.S).group(0)
        return re.sub(r"\s+", " ", re.sub(r"<(?!/?a\b)[^>]+>", " ", linha.split('class="num mono"')[-1]))

    def test_peca_parada_em_manutencao_diz_em_manutencao_e_nao_em_uso(self):
        eq, nome, unidades = self._equipamento_com_unidades()
        self._em_manutencao(eq, unidades[0])
        celula = self._celula_da_situacao(nome)
        self.assertIn("Parcial (1 em manutenção)", celula)
        self.assertNotIn("em uso)", celula)

    def test_sem_manutencao_e_sem_uso_o_equipamento_e_so_disponivel(self):
        _eq, nome, _unidades = self._equipamento_com_unidades()
        celula = self._celula_da_situacao(nome)
        self.assertIn("Disponível", celula)
        self.assertNotIn("Parcial", celula)

    def test_a_frase_da_manutencao_leva_as_ordens_de_servico_do_equipamento_e_nao_se_repete(self):
        eq, nome, unidades = self._equipamento_com_unidades()
        self._em_manutencao(eq, unidades[0])
        pagina = self._pedido("GET", f"/equipamentos?q={quote_plus(nome)}").corpo
        linha = re.search(r"<tr>(?:(?!</tr>).)*" + re.escape(nome) + r"(?:(?!</tr>).)*</tr>", pagina, re.S).group(0)
        self.assertRegex(linha, rf'<a [^>]*href="/manutencao/os\?status=abertas&equipamento_id={eq}"[^>]*>\s*Parcial \(1 em manutenção\)\s*</a>')
        self.assertEqual(linha.count("em manutenção"), 1)                                         # a mesma frase não aparece duas vezes na linha

    def _alugar_uma_unidade(self, eq, unidade):
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", unidade)
        r, loc = self._gerar(self._cliente(), [(eq, 1, "diaria")], numero_controle=[patrimonio])
        self.assertTrue(loc, r.msg)

    def test_peca_so_em_uso_continua_dizendo_parcial_em_uso(self):
        eq, nome, unidades = self._equipamento_com_unidades()
        self._alugar_uma_unidade(eq, unidades[0])
        celula = self._celula_da_situacao(nome)
        self.assertIn("Parcial (em uso)", celula)
        self.assertNotIn("manutenção", celula)

    def test_em_uso_e_em_manutencao_ao_mesmo_tempo_diz_os_dois_motivos(self):
        eq, nome, unidades = self._equipamento_com_unidades(quantas=4)
        self._alugar_uma_unidade(eq, unidades[0])
        self._em_manutencao(eq, unidades[1])
        celula = self._celula_da_situacao(nome)
        self.assertIn("Parcial (em uso, 1 em manutenção)", celula)

    def test_equipamento_alugado_com_uma_peca_em_manutencao_mantem_a_etiqueta_separada(self):
        # todas as outras unidades com cliente: a situação é "Alugado" e a manutenção continua aparecendo como etiqueta ao lado
        eq, nome, unidades = self._equipamento_com_unidades(quantas=2)
        self._em_manutencao(eq, unidades[1])
        cli = self._cliente()
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", unidades[0])
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], numero_controle=[patrimonio])
        self.assertTrue(loc, r.msg)
        celula = self._celula_da_situacao(nome)
        self.assertIn("Alugado", celula)
        self.assertIn("1 em manutenção", celula)

    def test_o_filtro_da_lista_chama_a_situacao_so_de_parcial(self):
        pagina = self._pedido("GET", "/equipamentos").corpo
        self.assertIn('<option value="parcial" >Parcial</option>', pagina)
        self.assertNotIn("Parcial (em uso)</option>", pagina)


if __name__ == "__main__":
    unittest.main()
