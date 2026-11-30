"""PAD-07 da análise do frontend de 16/11/2026: o dinheiro que falta pagar aparece como "Pendente" nas telas, nunca como "Em aberto".

Os três textos que diziam "em aberto" para dinheiro eram: a etiqueta do relatório sem pagamento na ficha do contrato (montada no Python), o quadro azul do Novo relatório (montado no
JavaScript) e a etiqueta da conta a pagar de um custo da ordem de serviço (num modelo). A trava de textos (tests/test_textos_do_sistema.py) agora lê também os scripts e o Python; aqui
as telas são abertas de verdade (servidor num banco temporário, tests/ajuda_servidor.py) para conferir o que a pessoa lê.

Rodar com:
    python -m unittest tests.test_dinheiro_pendente_na_tela
"""
import re
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_servidor import BaseComServidor


class TestDinheiroPendenteNaTela(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))
        self.ids = montar_dados(self)

    def _os_com_custo(self, vencimento, pagar=False):
        equip = self._equipamento(nome=f"Equip {self._n()}")
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": equip, "tipo": "corretiva", "problema": "quebrou", "quantidade": "1"})
        self.assertEqual(r.tipo, "success", r.msg)
        os_id = int(r.caminho.rsplit("/", 1)[1])
        descricao = f"peça com conta {self._n()}"                                  # única: o teste cria mais de uma OS e paga a conta pela descrição
        r = self._pedido("POST", f"/manutencao/os/{os_id}/custos", {"categoria": "pecas", "valor": "75", "descricao": descricao, "gerar_conta": "1", "fornecedor_id": self.ids["forn"],
                                                                    "vencimento": vencimento.isoformat()})
        self.assertEqual(r.tipo, "success", r.msg)
        if pagar:
            conta = self._um("SELECT id FROM contas_pagar WHERE descricao LIKE ?", f"%{descricao}%")
            self.assertEqual(self._pedido("POST", f"/financeiro/pagar/{conta}/pagamento", {"valor": "75", "forma_pagamento": "PIX", "responsavel": "T", "data_hora": ""}).tipo, "success")
        return os_id

    def _etiquetas_do_custo(self, os_id):
        corpo = self._pedido("GET", f"/manutencao/os/{os_id}").corpo
        return re.findall(r'<span class="pill pill-[a-z]+">(Paga|Cancelada|Vencida|Parcial|Pendente|Em aberto)</span>\s*<span class="faint">', corpo)

    def test_o_custo_com_conta_a_vencer_diz_pendente_como_o_financeiro(self):
        os_id = self._os_com_custo(date.today() + timedelta(days=20))
        self.assertEqual(self._etiquetas_do_custo(os_id), ["Pendente"])
        conta = self._pedido("GET", "/financeiro?tab=pagar").corpo
        self.assertIn("Pendente", conta)                                        # a mesma conta, no Financeiro, também se chama Pendente
        self.assertNotIn("Em aberto</span>", self._pedido("GET", f"/manutencao/os/{os_id}").corpo)

    def test_o_custo_com_conta_vencida_ou_paga_continua_como_antes(self):
        vencida = self._os_com_custo(date.today() - timedelta(days=5))
        self.assertEqual(self._etiquetas_do_custo(vencida), ["Vencida"])
        paga = self._os_com_custo(date.today() + timedelta(days=20), pagar=True)
        self.assertEqual(self._etiquetas_do_custo(paga), ["Paga"])

    def test_a_ficha_do_contrato_nao_diz_em_aberto_para_o_relatorio_sem_pagamento(self):
        corpo = self._pedido("GET", f"/locacoes/{self.ids['loc']}").corpo
        self.assertNotIn("Em aberto</span>", corpo)
        etiquetas = re.findall(r'<span class="faint">Pago: <span class="mono">[^<]*</span></span>\s*<span class="pill pill-(?:ok|warn|muted|bad)">([^<]+)</span>', corpo)
        self.assertTrue(etiquetas, "a ficha do contrato de montar_dados tem relatório com etiqueta de pagamento")
        self.assertTrue(set(etiquetas) <= {"Pago", "Parcial", "Fechado", "Pendente"}, etiquetas)

    def test_o_quadro_azul_do_novo_relatorio_diz_pendentes_antes_e_depois_de_calcular(self):
        pagina = self._pedido("GET", f"/locacoes/{self.ids['loc']}/relatorio/novo").corpo
        quadro = re.search(r'<div class="resumo-pago" id="resumo-pago">(.*?)</div>', pagina, re.S).group(1)
        self.assertIn("pendentes, no contrato inteiro", quadro)
        self.assertNotIn("em aberto", quadro)
        js = self._pedido("GET", "/static/js/relatorio-novo.js").corpo
        self.assertIn("'</strong> pendentes, pelo valor calculado'", js)
        self.assertNotIn("em aberto, pelo valor calculado", js)


if __name__ == "__main__":
    unittest.main()
