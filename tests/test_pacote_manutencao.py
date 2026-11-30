"""app/manutencao/ foi dividido em 6 módulos por assunto, com uma fachada que junta tudo (Fase 4): a fachada, as camadas e a lista de arquivos continuam em ordem.
O que cada verificação garante está em tests/ajuda_pacotes.py. Rodar com: python -m unittest tests.test_pacote_manutencao"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_pacotes import ConferePacoteDividido


class TestPacoteManutencao(ConferePacoteDividido, unittest.TestCase):
    PACOTE = "app.manutencao"
    CAMADAS = ["base", "disponibilidade", "horimetro", "planos", "ordens", "painel"]

    def test_o_que_as_paginas_pegam_de_manut_continua_la(self):
        """As páginas usam `manut.NOME` (templates.env.globals["manut"]): se um nome sumir da fachada, a página quebra só na hora de abrir."""
        import app.manutencao as manut
        for nome in ("LIMITE_SALTO_HORIMETRO", "LIMITE_QUANTIDADE_SEM_TOTAL", "TIPOS_OS", "STATUS_OS", "STATUS_FLUXO", "PRIORIDADES", "CATEGORIAS_CUSTO",
                     "SITUACAO_PLANO_LABELS", "SITUACAO_FROTA_LABELS", "PILL_STATUS_OS", "PILL_SITUACAO_PLANO", "PILL_PRIORIDADE", "fmt_horas", "contagem_alertas"):
            self.assertTrue(hasattr(manut, nome), nome)

    def test_a_conta_de_meses_e_a_da_cobranca(self):
        import app.manutencao.planos as planos
        import app.utils.cobranca as cobranca
        self.assertIs(planos._add_meses, cobranca._add_meses)


if __name__ == "__main__":
    unittest.main()
