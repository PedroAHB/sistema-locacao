"""Um registro com texto estranho não derruba a Fila de revisão: a lista, a aba Resolvidos e a união de cadastros abrem, e o texto aparece como veio.

O texto pode vir de uma planilha ou de um backup: uma citação com milhares de dígitos ("[cliente:999…]"), que o Python se recusa a transformar em número ou que não cabe no banco, e um
texto entre aspas que não é uma anotação do sistema (um conjunto com uma lista dentro, parênteses demais)."""
import unittest

from app.database import get_connection
from app.routers.pendencias import _partes_da_pendencia_composta, citacoes_para_links
from app.utils import MOTIVO_CONTRATO_COM_PENDENCIA, MOTIVO_DUPLICADO, PENDENCIA_CLIENTE
from tests.ajuda_fila import BaseDaFila

CITACOES = {"grande demais para o banco": "[cliente:" + "9" * 25 + "]", "grande demais para o Python": "[cliente:" + "9" * 5000 + "]"}
ENTRE_ASPAS = {"conjunto com lista": "'a', {[]}, 'b'", "parênteses demais": "'a'" + "(" * 5000 + "'b'", "barra solta": "'\\'", "byte nulo": "'a\0b'"}


class FilaComTextoEstranho(BaseDaFila):
    def _abre(self, endereco, trecho):
        r = self._pedido("GET", endereco)
        self.assertEqual(r.status, 200, endereco)
        self.assertIn(trecho, r.corpo)

    def test_a_fila_e_os_resolvidos_abrem_e_mostram_o_texto(self):
        for nome, citacao in CITACOES.items():
            for motivo in (MOTIVO_DUPLICADO, MOTIVO_CONTRATO_COM_PENDENCIA):
                with self.subTest(nome, motivo=motivo):
                    self._sql("UPDATE revisao_pendente SET resolvido=1")
                    tipo, dono = ("cliente", self._cliente()) if motivo == MOTIVO_DUPLICADO else ("locacao", self._contrato_migrado())
                    pid = self._pendencia(tipo, dono, motivo, f"{PENDENCIA_CLIENTE}: {citacao}")
                    self._abre("/pendencias", citacao[:30])
                    self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pid)
                    self._abre("/pendencias?situacao=resolvidos", citacao[:30])
                    self._sql("DELETE FROM revisao_pendente WHERE id=?", pid)

    def test_o_texto_entre_aspas_que_nao_e_anotacao_do_sistema(self):
        for nome, texto in ENTRE_ASPAS.items():
            with self.subTest(nome):
                self.assertEqual(_partes_da_pendencia_composta(f"{PENDENCIA_CLIENTE}: {texto}")[0]["original"], texto)
                self._sql("UPDATE revisao_pendente SET resolvido=1")
                pid = self._pendencia("locacao", self._contrato_migrado(), MOTIVO_CONTRATO_COM_PENDENCIA, f"{PENDENCIA_CLIENTE}: {texto}")
                self._abre("/pendencias", "O cliente do contrato não foi identificado")
                self._sql("DELETE FROM revisao_pendente WHERE id=?", pid)

    def test_unir_cadastros_com_a_citacao_estranha_num_deles(self):
        from app.utils.uniao_de_clientes import unir_clientes
        for nome, citacao in CITACOES.items():
            with self.subTest(nome):
                fica, sai = self._cliente(), self._cliente()
                pid = self._pendencia("cliente", fica, MOTIVO_DUPLICADO, f"O mesmo nome está em: [cliente:{sai}] e {citacao}")
                conn = get_connection()
                try:
                    resultado, erro = unir_clientes(conn, fica, sai)
                    self.assertIsNone(erro)
                    self.assertTrue(resultado)
                    conn.commit()
                finally:
                    conn.close()
                self.assertFalse(self._aberta(pid), "o outro cadastro saiu: o aviso de repetido se resolve")

    def test_a_citacao_de_sempre_continua_virando_link(self):
        self.assertEqual(citacoes_para_links("[cliente:123]", "cliente", 1), ("cadastro 123", [("ver cadastro 123", "/clientes/123")]))
        self.assertEqual(_partes_da_pendencia_composta(f"{PENDENCIA_CLIENTE}: 'José'")[0]["original"], "José")


if __name__ == "__main__":
    unittest.main()
