"""Teste: no lançamento de uma conta a receber, cada contrato da lista diz em palavras claras quanto dele ainda não foi lançado em conta.

Rodar com:
    python -m unittest tests.test_conta_a_receber_texto_do_contrato
"""
import sys
import unittest
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor  # noqa: E402


class TestTextoDoContratoNoLancamento(BaseComServidor):
    def test_diz_o_valor_ainda_nao_lancado(self):
        equipamento = self._equipamento()
        resposta, _ = self._gerar(self._cliente(), [(equipamento, 2, "diaria")])
        self.assertEqual(resposta.tipo, "success", resposta.msg)
        corpo = unescape(self._pedido("GET", "/financeiro?tab=receber").corpo)
        self.assertRegex(corpo, r"\(valor ainda não lançado: R\$ [\d.,]+\)</option>")
        self.assertNotIn("(sem conta:", corpo)


if __name__ == "__main__":
    unittest.main()
