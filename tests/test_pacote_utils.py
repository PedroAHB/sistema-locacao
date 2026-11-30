"""app/utils/ foi dividido em 7 módulos por assunto, com uma fachada que junta tudo (Fase 4): a fachada, as camadas e a lista de arquivos continuam em ordem.
O que cada verificação garante está em tests/ajuda_pacotes.py. Rodar com: python -m unittest tests.test_pacote_utils"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_pacotes import ConferePacoteDividido


class TestPacoteUtils(ConferePacoteDividido, unittest.TestCase):
    PACOTE = "app.utils"
    CAMADAS = ["guia_da_revisao", "semelhanca", "apresentacao", "cadastros", "cobranca", "contratos", "uniao_de_clientes", "estoque", "contas_do_contrato"]

    def test_os_nomes_de_antes_continuam_na_fachada(self):
        """Uma amostra de nomes que as telas, os testes e a manutenção usam: se algum sumir da fachada, `from app.utils import nome` quebra."""
        import app.utils as u
        for nome in ("fmt_moeda", "base_ctx", "redirect_msg", "validar_documento", "calcular_valor_item", "calcular_valores_devolucoes", "_add_meses", "PERIODO_DIAS",
                     "status_do_contrato", "calcular_saldo_locacao", "situacao_equipamentos", "calcular_financeiro_locacao", "sincronizar_conta_receber_contrato",
                     "excluir_locacao", "STATUS_LABELS", "TIPOS_COBRADOS", "_TIPOS_CONSUMO"):
            self.assertTrue(hasattr(u, nome), nome)


if __name__ == "__main__":
    unittest.main()
