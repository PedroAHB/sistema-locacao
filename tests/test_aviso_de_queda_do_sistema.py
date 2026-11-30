"""Testes: o Dashboard avisa quando o sistema foi encerrado sem aviso e abriu de novo (app/queda_do_sistema.py, run.py, rota /queda-do-sistema/entendi).
Achado DUR-08 do teste de durabilidade de 16/10/2026: a queda só aparecia no servidor.log, que ninguém abre.

Regras decididas: avisa quando o .bat reabriu o sistema sozinho (--reinicio) porque o anterior sumiu ou parou por erro, ou quando o anterior sumiu sem aviso e este
abriu em até 15 minutos. Não avisa: janela fechada, logoff, desligamento do Windows, Ctrl+C; computador desligado por horas (não há como saber); reinício planejado
(arquivo data/logs/reinicio_planejado, feito por quem atualiza o sistema). O aviso some com "Entendi" ou sozinho depois de 7 dias.

Rodar com:
    python -m unittest tests.test_aviso_de_queda_do_sistema
"""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
import app.queda_do_sistema as queda
import run
from tests.ajuda_servidor import BaseComServidor

AGORA = datetime(2026, 10, 16, 16, 22, 54)


def _batida(**campos):
    return {"pid": 4_000_001, "pid_pai": 1, "inicio": "2026-10-16 12:50:44", "batida": "2026-10-16 16:21:46", "estado": "rodando", **campos}


class TestQuandoAvisa(unittest.TestCase):
    def test_o_bat_reabriu_o_sistema_que_sumiu(self):
        o = queda.avaliar(_batida(), sumiu_sem_aviso=True, reinicio=True, agora=AGORA)
        self.assertEqual(o, {"ultima_resposta": "2026-10-16 16:21:46", "voltou": "2026-10-16 16:22:54", "motivo": "encerrado"})

    def test_o_bat_reabriu_o_sistema_que_parou_por_erro(self):
        o = queda.avaliar(_batida(estado="encerrado: o servidor parou"), sumiu_sem_aviso=False, reinicio=True, agora=AGORA)
        self.assertEqual(o["motivo"], "parou")

    def test_o_bat_reabriu_sem_saber_a_ultima_batida(self):
        o = queda.avaliar(None, sumiu_sem_aviso=False, reinicio=True, agora=AGORA)
        self.assertEqual((o["ultima_resposta"], o["motivo"]), (None, "encerrado"))
        o = queda.avaliar(_batida(batida="lixo"), sumiu_sem_aviso=True, reinicio=True, agora=AGORA)
        self.assertIsNone(o["ultima_resposta"])

    def test_alguem_abriu_de_novo_logo_depois_do_sumico(self):
        o = queda.avaliar(_batida(), sumiu_sem_aviso=True, reinicio=False, agora=AGORA)
        self.assertEqual(o["motivo"], "encerrado")
        limite = datetime(2026, 10, 16, 16, 21, 46) + timedelta(minutes=queda.JANELA_DE_REABERTURA_MINUTOS)
        self.assertIsNotNone(queda.avaliar(_batida(), True, False, limite))

    def test_computador_desligado_por_horas_ou_dias_nao_avisa(self):
        for depois in (timedelta(minutes=queda.JANELA_DE_REABERTURA_MINUTOS, seconds=1), timedelta(hours=10), timedelta(days=3)):
            agora = datetime(2026, 10, 16, 16, 21, 46) + depois
            self.assertIsNone(queda.avaliar(_batida(), True, False, agora), depois)

    def test_encerramento_de_proposito_nao_avisa(self):
        for estado in ("encerrado: a janela foi fechada", "encerrado: a pessoa saiu do Windows (logoff)", "encerrado: o Windows está desligando", "encerrado: Ctrl+C"):
            self.assertIsNone(queda.avaliar(_batida(estado=estado), False, True, AGORA), estado)
            self.assertIsNone(queda.avaliar(_batida(estado=estado), False, False, AGORA), estado)

    def test_abertura_normal_sem_sumico_nao_avisa(self):
        self.assertIsNone(queda.avaliar(_batida(estado="encerrado: Ctrl+C"), False, False, AGORA))
        self.assertIsNone(queda.avaliar(None, False, False, AGORA))

    def test_relogio_voltou_atras_nao_avisa_sem_o_bat(self):
        self.assertIsNone(queda.avaliar(_batida(batida="2026-10-17 10:00:00"), True, False, AGORA))

    def test_reinicio_planejado_nao_avisa(self):
        self.assertIsNone(queda.avaliar(_batida(), True, True, AGORA, planejado=True))


class TestReinicioPlanejado(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        self.pasta = Path(self._pasta.name)
        self.marcador = self.pasta / queda.ARQUIVO_DO_REINICIO_PLANEJADO

    def test_marcador_recente_vale_uma_vez_e_some(self):
        self.marcador.write_text("")
        self.assertTrue(queda.consumir_reinicio_planejado(self.pasta))
        self.assertFalse(self.marcador.exists())
        self.assertFalse(queda.consumir_reinicio_planejado(self.pasta))

    def test_marcador_velho_e_so_uma_sobra(self):
        self.marcador.write_text("")
        antigo = time.time() - (queda.VALIDADE_DO_MARCADOR_MINUTOS * 60 + 60)
        os.utime(self.marcador, (antigo, antigo))
        self.assertFalse(queda.consumir_reinicio_planejado(self.pasta))
        self.assertFalse(self.marcador.exists())

    def test_hora_do_arquivo_um_pouco_a_frente_do_relogio_ainda_vale(self):
        self.marcador.write_text("")
        adiante = time.time() + 5
        os.utime(self.marcador, (adiante, adiante))
        self.assertTrue(queda.consumir_reinicio_planejado(self.pasta))

    def test_marcador_com_data_muito_no_futuro_nao_vale(self):
        self.marcador.write_text("")
        adiante = time.time() + 3600
        os.utime(self.marcador, (adiante, adiante))
        self.assertFalse(queda.consumir_reinicio_planejado(self.pasta))

    def test_sem_marcador(self):
        self.assertFalse(queda.consumir_reinicio_planejado(self.pasta))


class TestGuardarEMostrar(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE config (chave TEXT PRIMARY KEY, valor TEXT)")
        self.addCleanup(self.conn.close)

    def _ocorrencia(self, voltou, motivo="encerrado", antes="2026-10-16 16:21:46"):
        return {"ultima_resposta": antes, "voltou": voltou, "motivo": motivo}

    def test_guarda_e_lista_da_mais_recente_para_a_mais_antiga(self):
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 10:00:00"))
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 15:00:00", "parou"))
        lista = queda.pendentes(self.conn, AGORA)
        self.assertEqual([p["voltou"] for p in lista], ["2026-10-16 15:00:00", "2026-10-16 10:00:00"])
        self.assertIn("parou por um erro", lista[0]["frase"])
        self.assertIn("foi encerrado sem aviso", lista[1]["frase"])

    def test_guarda_so_as_cinco_mais_recentes(self):
        for hora in range(8):
            queda.guardar(self.conn, self._ocorrencia(f"2026-10-16 {hora:02d}:00:00"))
        lista = queda.pendentes(self.conn, AGORA)
        self.assertEqual(len(lista), queda.MAXIMO_GUARDADO)
        self.assertEqual(lista[0]["voltou"], "2026-10-16 07:00:00")
        self.assertEqual(lista[-1]["voltou"], "2026-10-16 03:00:00")

    def test_depois_de_sete_dias_o_aviso_some_sozinho(self):
        queda.guardar(self.conn, self._ocorrencia("2026-10-01 10:00:00"))
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 10:00:00"))
        self.assertEqual([p["voltou"] for p in queda.pendentes(self.conn, AGORA)], ["2026-10-16 10:00:00"])
        self.assertEqual(queda.pendentes(self.conn, AGORA + timedelta(days=queda.VALIDADE_DO_AVISO_DIAS + 1)), [])

    def test_dispensar_apaga_tudo_e_diz_quantas(self):
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 10:00:00"))
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 11:00:00"))
        self.assertEqual(queda.dispensar(self.conn), 2)
        self.assertEqual(queda.pendentes(self.conn, AGORA), [])
        self.assertEqual(queda.dispensar(self.conn), 0)

    def test_valor_estragado_no_banco_nao_derruba_o_painel(self):
        for lixo in ("não é json", "{}", "[1, 2]", '[{"voltou": "ontem"}]', ""):
            database_mod.gravar_config(self.conn, queda.CHAVE, lixo)
            self.assertEqual(queda.pendentes(self.conn, AGORA), [], lixo)
        queda.guardar(self.conn, self._ocorrencia("2026-10-16 10:00:00"))                  # e a próxima queda ainda é guardada
        self.assertEqual(len(queda.pendentes(self.conn, AGORA)), 1)

    def test_a_frase_diz_quando_respondeu_pela_ultima_vez_e_quando_voltou(self):
        frase = queda.descrever(self._ocorrencia("2026-10-16 16:22:54"))
        self.assertEqual(frase, "O sistema foi encerrado sem aviso: a última vez que respondeu foi em 16/10/2026 às 16:21 e ele voltou em 16/10/2026 às 16:22.")
        self.assertEqual(queda.descrever(self._ocorrencia("2026-10-16 16:22:54", antes=None)), "O sistema foi encerrado sem aviso e voltou em 16/10/2026 às 16:22.")


class TestRunPy(unittest.TestCase):
    """O run.py guarda a batida anterior ANTES de regravá-la e entrega à anotação da queda; um erro na anotação nunca impede o sistema de abrir."""

    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        for alvo, valor in (("pasta_dos_logs", Path(self._pasta.name)),):
            p = mock.patch.object(run, alvo, return_value=valor)
            p.start()
            self.addCleanup(p.stop)
        for alvo in ("time.sleep", "webbrowser.open"):
            p = mock.patch(f"run.{alvo}")
            p.start()
            self.addCleanup(p.stop)
        for alvo, valor in (("registrar_fim_do_console", None), ("log_do_servidor", mock.Mock())):      # o registro de verdade guardaria a pasta temporária deste teste para os outros
            p = mock.patch.object(run, alvo, return_value=valor)
            p.start()
            self.addCleanup(p.stop)

    def _principal(self, argv):
        def servidor_que_para(app, porta, resultado):
            resultado["erro"] = "teste"
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), mock.patch.object(run, "rodar_servidor", side_effect=servidor_que_para), \
                mock.patch.object(run, "anotar_queda_para_a_tela") as anotar, contextlib.redirect_stdout(io.StringIO()):
            run.principal(argv)
        return anotar

    def test_o_reinicio_do_bat_entrega_a_batida_anterior_inteira(self):
        (Path(self._pasta.name) / run.ARQUIVO_DA_BATIDA).write_text(json.dumps(_batida()), encoding="utf-8")
        anotar = self._principal(["--reinicio"])
        anotar.assert_called_once()
        _, anterior, sumiu, reinicio = anotar.call_args.args
        self.assertEqual((anterior["batida"], anterior["estado"], sumiu, reinicio), ("2026-10-16 16:21:46", "rodando", True, True))

    def test_abertura_normal_entrega_reinicio_falso(self):
        anotar = self._principal([])
        self.assertFalse(anotar.call_args.args[3])

    def test_erro_ao_anotar_vai_para_o_registro_e_nao_derruba_nada(self):
        log = mock.Mock()
        with mock.patch("app.queda_do_sistema.anotar_ao_abrir", side_effect=RuntimeError("banco travado")):
            run.anotar_queda_para_a_tela(log, _batida(), True, True)
        log.exception.assert_called_once()

    def test_queda_anotada_deixa_uma_linha_no_registro_do_servidor(self):
        log = mock.Mock()
        with mock.patch("app.queda_do_sistema.anotar_ao_abrir", return_value={"voltou": "x"}):
            run.anotar_queda_para_a_tela(log, _batida(), True, True)
        log.warning.assert_called_once()
        self.assertIn("Entendi", log.warning.call_args.args[0])


class TestNoDashboard(BaseComServidor):
    def setUp(self):
        self._sql("DELETE FROM config WHERE chave=?", queda.CHAVE)
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)

    def _anotar(self, **kw):
        agora = datetime.now()
        anterior = _batida(batida=(agora - timedelta(seconds=70)).strftime(queda.FORMATO))
        return queda.anotar_ao_abrir(anterior, kw.get("sumiu", True), kw.get("reinicio", True), Path(self._pasta.name), agora)

    def test_sem_queda_o_painel_nao_mostra_aviso(self):
        r = self._pedido("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertNotIn("queda-do-sistema", r.corpo)
        self.assertNotIn("parar sem aviso", r.corpo)

    def test_o_reinicio_do_bat_apos_um_sumico_aparece_no_painel(self):
        self.assertIsNotNone(self._anotar())
        r = self._pedido("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn("O sistema foi reaberto depois de parar sem aviso.", r.corpo)
        self.assertIn("foi encerrado sem aviso: a última vez que respondeu foi em", r.corpo)
        self.assertIn('action="/queda-do-sistema/entendi"', r.corpo)
        self.assertIn("conferir se o lançamento foi salvo", r.corpo)

    def test_reinicio_planejado_nao_aparece(self):
        (Path(self._pasta.name) / queda.ARQUIVO_DO_REINICIO_PLANEJADO).write_text("")
        self.assertIsNone(self._anotar())
        self.assertNotIn("queda-do-sistema", self._pedido("GET", "/").corpo)
        self.assertFalse((Path(self._pasta.name) / queda.ARQUIVO_DO_REINICIO_PLANEJADO).exists())

    def test_entendi_faz_o_aviso_sumir_e_fica_registrado_na_atividade(self):
        self._anotar()
        self._anotar()
        with self.assertLogs("locacao", level="WARNING") as capturado:
            r = self._pedido("POST", "/queda-do-sistema/entendi")
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/", "success"), r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM config WHERE chave=?", queda.CHAVE), 0)
        self.assertNotIn("queda-do-sistema", self._pedido("GET", "/").corpo)
        linha = next(l for l in capturado.output if "[ATIVIDADE]" in l)
        self.assertIn("marcado como visto", linha)
        self.assertIn("2 ocorrências", linha)

    def test_entendi_sem_aviso_nao_escreve_na_atividade(self):
        with self.assertNoLogs("locacao", level="WARNING"):
            r = self._pedido("POST", "/queda-do-sistema/entendi")
        self.assertEqual((r.status, r.tipo), (303, "success"))

    def test_a_queda_vai_para_a_atividade(self):
        with self.assertLogs("locacao", level="WARNING") as capturado:
            self._anotar()
        linha = next(l for l in capturado.output if "[ATIVIDADE]" in l)
        self.assertIn("O sistema foi encerrado sem aviso", linha)
        self.assertIn("conferir se o lançamento foi salvo", linha)

    def test_dois_avisos_seguidos_aparecem_juntos(self):
        self._anotar()
        self._anotar(sumiu=False)
        self.assertEqual(self._pedido("GET", "/").corpo.count("a última vez que respondeu foi em"), 2)

    def test_o_aviso_de_sete_dias_atras_nao_aparece(self):
        velho = (datetime.now() - timedelta(days=8)).strftime(queda.FORMATO)
        self._sql("INSERT INTO config (chave, valor) VALUES (?, ?)", queda.CHAVE, json.dumps([{"ultima_resposta": velho, "voltou": velho, "motivo": "encerrado"}]))
        self.assertNotIn("queda-do-sistema", self._pedido("GET", "/").corpo)


if __name__ == "__main__":
    unittest.main()
