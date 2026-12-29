"""Uma planilha pesada demais (ou feita de propósito para isso) não para o sistema nem enche a memória: ela é lida num processo separado, com tempo e memória limitados, uma por vez, e
só as conferências mais novas ficam guardadas."""
import io
import re
import threading
import time
import unittest
import zipfile
from unittest import mock

import app.importacao as importacao
from app.importacao import GRANDE_DEMAIS, PlanilhaInvalida, gerar_modelo, ler_planilha
from app.routers import importacao_planilha as telas
from tests.test_importacao_por_planilha import CATALOGO, TestTelasDaImportacao as _Telas, planilha


def _trocar(conteudo, parte, padrao, novo):
    """O .xlsx com `padrao` (a primeira vez) trocado por `novo` dentro de `parte`."""
    entrada, saida = zipfile.ZipFile(io.BytesIO(conteudo)), io.BytesIO()
    assert parte in entrada.namelist(), parte
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as copia:
        for nome in entrada.namelist():
            dados = entrada.read(nome)
            if nome == parte:
                dados, trocas = re.subn(padrao, lambda _achado: novo, dados, count=1)
                assert trocas == 1, parte
            copia.writestr(nome, dados)
    return saida.getvalue()


def _que_prende():
    """10 KB que levam uns 25 segundos para abrir (e horas, com mais alguns KB): um formato de número com 200 mil colchetes abertos."""
    formato = b'<numFmts count="1"><numFmt numFmtId="200" formatCode="' + b"[" * 200_000 + b'"/></numFmts>'
    com_formato = _trocar(gerar_modelo(), "xl/styles.xml", rb"<numFmts[^>]*/>", formato)
    return _trocar(com_formato, "xl/styles.xml", rb"<cellXfs[^>]*>", b'<cellXfs><xf numFmtId="200" fontId="0" fillId="0" borderId="0"/>')


class LeituraComLimites(unittest.TestCase):
    def _recusada(self, conteudo, motivo=GRANDE_DEMAIS):
        with self.assertRaises(PlanilhaInvalida) as erro:
            ler_planilha(conteudo)
        self.assertIn(motivo, str(erro.exception))

    def test_a_que_prende_e_encerrada_no_tempo_limite(self):
        with mock.patch.object(importacao, "LIMITE_DE_SEGUNDOS", 3):
            inicio = time.perf_counter()
            self._recusada(_que_prende())
            self.assertLess(time.perf_counter() - inicio, 10, "o processo da leitura tem de ser encerrado de verdade")
        self.assertEqual(len(ler_planilha(planilha(CATALOGO))["catalogo"]), 3, "a próxima planilha entra normalmente")

    def test_a_que_cresce_demais_ao_abrir_e_recusada(self):
        enorme = _trocar(planilha(CATALOGO), "xl/styles.xml", rb"<cellXfs[^>]*>", b"<cellXfs>" + b"<xf/>" * 300_000)
        self.assertLess(len(enorme), 50_000)
        with mock.patch.object(importacao, "LIMITE_DE_MEMORIA_BYTES", 120 * 1024 ** 2):
            self._recusada(enorme)
            self.assertEqual(len(ler_planilha(planilha(CATALOGO))["catalogo"]), 3)

    def test_texto_maior_do_que_o_excel_aceita_e_recusado(self):
        maior = _trocar(planilha(CATALOGO), "xl/worksheets/sheet1.xml", rb"Gerador 3000 W", b"G" * 32_768)
        self._recusada(maior)
        no_limite = _trocar(planilha(CATALOGO), "xl/worksheets/sheet1.xml", rb"Gerador 3000 W", b"G" * 32_767)
        self.assertEqual(len(ler_planilha(no_limite)["catalogo"]), 3)

    def test_texto_demais_na_planilha_toda_e_recusado(self):
        with mock.patch.object(importacao, "LIMITE_DE_LETRAS", 60), self.assertRaises(PlanilhaInvalida):
            importacao._ler(planilha(CATALOGO))

    def test_uma_planilha_por_vez(self):
        with mock.patch.object(importacao, "_uma_por_vez") as vez:
            vez.acquire.return_value = False
            self._recusada(planilha(CATALOGO), "lendo outra planilha")


class SistemaContinuaRespondendo(_Telas):
    def test_os_outros_continuam_trabalhando_enquanto_a_planilha_e_lida(self):
        respostas = []
        with mock.patch.object(importacao, "LIMITE_DE_SEGUNDOS", 5, create=True):
            envio = threading.Thread(target=lambda: respostas.append(self._enviar(_que_prende())))
            envio.start()
            time.sleep(1.5)
            inicio = time.perf_counter()
            self.assertEqual(self._pedido("GET", "/clientes").status, 200)
            demorou = time.perf_counter() - inicio
            self.assertTrue(envio.is_alive(), "a planilha ainda estava sendo lida")
            envio.join(60)
        self.assertLess(demorou, 1.5)
        self.assertEqual(respostas[0][0], 303)
        self.assertIn("tipo=danger", respostas[0][1])

    def test_so_as_conferencias_mais_novas_ficam_guardadas(self):
        codigos = [self._codigo(self._enviar(planilha(CATALOGO))[2]) for _ in range(telas.GUARDADAS + 2)]
        guardadas = {a.stem for a in self.pasta_das_conferencias.glob("*.xlsx")}
        self.assertEqual(guardadas, set(codigos[2:]))
        r = self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": codigos[0]})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("Envie a planilha de novo", r.msg)
        self.assertEqual(self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": codigos[-1]}).tipo, "success")


# os testes herdados de TestTelasDaImportacao já rodam no arquivo deles
for _nome in [n for n in dir(_Telas) if n.startswith("test_")]:
    setattr(SistemaContinuaRespondendo, _nome, None)
del _Telas


if __name__ == "__main__":
    unittest.main()
