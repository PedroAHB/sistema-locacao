"""Testes: data muito à frente de hoje pede confirmação (app/validacao.py: data_alem_do_limite; relatórios em app/routers/relatorios_devolucao.py; início do contrato em
app/routers/calculadora.py; as perguntas da tela em relatorio-novo.js e calculadora.js). Achado DAT-04 do teste de datas de 19/10/2026.

Antes, uma devolução datada daqui a 2 anos (o ano digitado errado) era gravada com só um aviso amarelo depois: cobrava 24 meses (R$ 9.600,00 numa roçadeira de R$ 400,00 por
mês) e encerrava o contrato. Decisão do dono (20/10): relatório (devolução, remessa, troca, assistência) mais de 30 dias à frente de hoje, e início de contrato mais de 1 ano à
frente de hoje, só valem se a pessoa confirmar; até esses limites, nada muda (relatório: aviso amarelo depois de gravar).

Sobe o sistema inteiro com um banco temporário; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_data_a_frente
"""
import re
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import data_alem_do_limite, ultimo_dia_sem_confirmar
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
TIPOS = ("devolucao_parcial", "devolucao_total", "remessa", "troca_parcial", "troca_total", "assistencia_tecnica")


def em(dias, hora="10:00"):
    """Daqui a `dias` dias (negativo = atrás), no formato do campo de data e hora da tela."""
    return f"{(date.today() + timedelta(days=dias)).isoformat()}T{hora}"


class TestARegra(unittest.TestCase):
    HOJE = date(2026, 10, 20)

    def test_o_ultimo_dia_sem_confirmar(self):
        self.assertEqual(ultimo_dia_sem_confirmar(30, self.HOJE), "2026-11-19")
        self.assertEqual(ultimo_dia_sem_confirmar(365, self.HOJE), "2027-10-20")

    def test_conta_por_dia_e_a_hora_nao_conta(self):
        for texto, esperado in (("2026-11-19 23:59", False), ("2026-11-19", False), ("2026-11-20 00:00", True), ("2026-11-20", True), ("2028-10-20 10:00", True),
                                ("2026-10-20 10:00", False), ("2026-10-21 08:00", False), ("2026-01-01 08:00", False), ("2020-01-01", False)):
            self.assertEqual(data_alem_do_limite(texto, 30, self.HOJE), esperado, texto)

    def test_o_limite_de_um_ano(self):
        for texto, esperado in (("2027-10-20 23:59", False), ("2027-10-21 00:00", True), ("2062-09-01 08:00", True), ("2026-09-01 08:00", False)):
            self.assertEqual(data_alem_do_limite(texto, 365, self.HOJE), esperado, texto)

    def test_vazio_e_data_que_nao_existe_nao_pedem_confirmacao(self):
        for texto in (None, "", "   ", "2026-02-30 10:00", "lixo"):
            self.assertFalse(data_alem_do_limite(texto, 30, self.HOJE), texto)


class _BaseRelatorio(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento(diaria=5.0)

    def _contrato(self, qtd=3):
        """Contrato começado há 5 dias, com o término previsto daqui a mais de 1 ano (o término não entra na regra: só o início)."""
        r, loc = self._gerar(self.cli, [(self.eq, qtd, "diaria")], numero=f"DF-{self._n()}", inicio=em(-5, "08:00"), termino=em(400, "08:00"))
        self.assertTrue(loc, r.msg)
        return loc

    def _estado(self, loc):
        return (self._um("SELECT COUNT(*) FROM relatorios_devolucao WHERE locacao_id=?", loc), self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc),
                self._um("SELECT valor_total FROM locacoes WHERE id=?", loc), self._um("SELECT COUNT(*) FROM relatorio_movimentacoes rm JOIN relatorios_devolucao r ON r.id=rm.relatorio_id WHERE r.locacao_id=?", loc))

    def _devolver(self, loc, data_hora, qtd=1, tipo="devolucao_parcial", **extra):
        return self._relatorio(loc, tipo, f"R-{self._n()}", data_hora, [(self._itens(loc)[0], qtd)], **extra)


class TestRelatorioComDataAFrente(_BaseRelatorio):
    def test_o_caso_do_achado_devolucao_daqui_a_dois_anos_nao_grava_nem_cobra_nem_encerra(self):
        loc = self._contrato(qtd=3)
        antes = self._estado(loc)
        r = self._devolver(loc, em(731), qtd=3, tipo="devolucao_total", confirmar_data_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("A devolução", r.msg)
        self.assertIn("mais de 30 dias à frente de hoje", r.msg)
        self.assertIn("confirme na janela", r.msg)
        self.assertEqual(self._estado(loc), antes)                                              # nada gravado, nada cobrado, contrato continua aberto

    def test_com_a_confirmacao_grava_e_o_aviso_amarelo_continua(self):
        loc = self._contrato()
        r = self._devolver(loc, em(731), confirmar_data_distante="1")
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("ainda não chegou", r.msg)
        self.assertEqual(self._estado(loc)[0], 1)

    def test_ate_30_dias_a_frente_nada_muda_e_no_dia_31_pede_confirmacao(self):
        dentro = self._contrato()
        r = self._devolver(dentro, em(30, "23:59"), confirmar_data_distante="")
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)                           # como sempre foi: grava, com o aviso amarelo
        self.assertIn("ainda não chegou", r.msg)
        fora = self._contrato()
        r = self._devolver(fora, em(31, "00:00"), confirmar_data_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("mais de 30 dias", r.msg)

    def test_data_de_hoje_e_do_passado_nunca_pedem_nada(self):
        for dias in (0, -1, -3):
            loc = self._contrato()
            r = self._devolver(loc, em(dias, "09:00") if dias else em(0, "00:00"), confirmar_data_distante="")
            self.assertNotIn("dias à frente", r.msg, dias)
            self.assertEqual(self._estado(loc)[0], 1, dias)

    def test_todos_os_tipos_de_relatorio_pedem_confirmacao(self):
        for tipo in TIPOS:
            with self.subTest(tipo=tipo):
                loc = self._contrato()
                r = self._relatorio(loc, tipo, f"R-{self._n()}", em(400), [], confirmar_data_distante="")
                self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
                self.assertIn("mais de 30 dias à frente de hoje", r.msg)
                r = self._relatorio(loc, tipo, f"R-{self._n()}", em(400), [], confirmar_data_distante="1")
                self.assertNotIn("dias à frente", r.msg)                                         # com a confirmação a data passa (o que falta é outra coisa: sem itens)

    def test_a_mensagem_diz_a_data_e_quem_se_movimenta(self):
        loc = self._contrato()
        data = date.today() + timedelta(days=100)
        r = self._relatorio(loc, "remessa", f"R-{self._n()}", em(100, "14:30"), [], confirmar_data_distante="")
        self.assertIn(f"A remessa ({data.strftime('%d/%m/%Y')} 14:30)", r.msg)

    def test_corrigir_o_relatorio_pede_confirmacao_para_uma_data_nova_mas_nao_para_a_que_ele_ja_tinha(self):
        loc = self._contrato()
        numero = f"R-{self._n()}"
        r = self._relatorio(loc, "devolucao_parcial", numero, em(-1), [(self._itens(loc)[0], 1)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        mov = [(self._itens(loc)[0], 1)]
        # uma data nova muito à frente: pede
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, em(500), mov, confirmar_data_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("mais de 30 dias", r.msg)
        self.assertEqual(self._um("SELECT substr(data_hora_devolucao, 1, 10) FROM relatorios_devolucao WHERE id=?", rid), (date.today() - timedelta(days=1)).isoformat())
        # com a confirmação: grava
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, em(500), mov, confirmar_data_distante="1")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT substr(data_hora_devolucao, 1, 10) FROM relatorios_devolucao WHERE id=?", rid), em(500)[:10])
        # corrigir outra coisa mantendo a mesma data (já confirmada antes): não pede de novo
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, em(500), mov, observacoes="conferido de novo", confirmar_data_distante="")
        self.assertNotIn("dias à frente", r.msg)
        self.assertEqual(self._um("SELECT observacoes FROM relatorios_devolucao WHERE id=?", rid), "conferido de novo")
        # outra data muito à frente: pede de novo
        r = self._editar_relatorio(loc, rid, "devolucao_parcial", numero, em(600), mov, confirmar_data_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)

    def test_as_telas_trazem_o_campo_e_o_dia_limite_do_servidor(self):
        loc = self._contrato()
        numero = f"R-{self._n()}"
        self._relatorio(loc, "devolucao_parcial", numero, em(-1), [(self._itens(loc)[0], 1)])
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        limite = ultimo_dia_sem_confirmar(30)
        nova = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        corrigir = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}/editar").corpo
        for corpo in (nova, corrigir):
            self.assertIn('name="confirmar_data_distante"', corpo)
            self.assertIn(f'"limiteSemConfirmar": "{limite}"', corpo)
            self.assertIn('"diasAFrente": 30', corpo)
        self.assertIn('"dataSalva": ""', nova)
        self.assertRegex(corrigir, r'"dataSalva": "\d{4}-\d{2}-\d{2}T\d{2}:\d{2}"')


class TestInicioDoContratoAFrente(BaseComServidor):
    def setUp(self):
        self.cli = self._cliente()
        self.eq = self._equipamento(diaria=5.0)

    def _novo(self, inicio, **extra):
        """Contrato de 10 horas a partir de `inicio` (o término só precisa vir depois do início)."""
        numero = f"IC-{self._n()}"
        termino = (datetime.strptime(inicio, "%Y-%m-%dT%H:%M") + timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M")
        r, loc = self._gerar(self.cli, [(self.eq, 1, "diaria")], numero=numero, inicio=inicio, termino=termino, **extra)
        return r, loc, numero

    def test_reserva_ate_1_ano_a_frente_nao_pede_nada(self):
        for dias, hora in ((1, "08:00"), (30, "08:00"), (365, "08:00"), (365, "13:00")):
            with self.subTest(dias=dias, hora=hora):
                r, loc, _ = self._novo(em(dias, hora), confirmar_inicio_distante="")
                self.assertTrue(loc, r.msg)

    def test_alem_de_1_ano_sem_confirmacao_nao_cria_o_contrato(self):
        for inicio in (em(366, "00:00"), "2062-09-01T08:00", "2100-12-31T08:00"):
            with self.subTest(inicio=inicio):
                r, loc, numero = self._novo(inicio, confirmar_inicio_distante="")
                self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
                self.assertIn("mais de 1 ano à frente de hoje", r.msg)
                self.assertIn("confirme na janela", r.msg)
                self.assertIsNone(loc)
                self.assertEqual(self._sql("SELECT id FROM locacoes WHERE numero_contrato=?", numero), [])

    def test_com_a_confirmacao_cria(self):
        r, loc, _ = self._novo("2062-09-01T08:00", confirmar_inicio_distante="1")
        self.assertTrue(loc, r.msg)
        self.assertEqual(self._um("SELECT data_hora_inicio FROM locacoes WHERE id=?", loc), "2062-09-01 08:00")

    def test_inicio_no_passado_nunca_pede_nada(self):
        r, loc, _ = self._novo(em(-400, "08:00"), confirmar_inicio_distante="")
        self.assertTrue(loc, r.msg)

    def test_editar_pede_confirmacao_para_um_inicio_novo_muito_a_frente_mas_nao_para_o_que_o_contrato_ja_tinha(self):
        numero = f"IC-{self._n()}"
        r, loc = self._gerar(self.cli, [(self.eq, 1, "diaria")], numero=numero, inicio=em(-2, "08:00"), termino=em(3, "08:00"))
        self.assertTrue(loc, r.msg)
        itens = [(self._itens(loc)[0], self.eq, 1, "diaria")]
        antes = self._um("SELECT data_hora_inicio FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, self.cli, numero, itens, inicio="2062-09-01T08:00", termino="2062-09-05T08:00", confirmar_inicio_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn("mais de 1 ano à frente de hoje", r.msg)
        self.assertEqual(self._um("SELECT data_hora_inicio FROM locacoes WHERE id=?", loc), antes)
        r = self._editar_contrato(loc, self.cli, numero, itens, inicio="2062-09-01T08:00", termino="2062-09-05T08:00", confirmar_inicio_distante="1")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT data_hora_inicio FROM locacoes WHERE id=?", loc), "2062-09-01 08:00")
        # editar outra coisa com o mesmo início (já confirmado antes): não pede de novo
        r = self._editar_contrato(loc, self.cli, numero, itens, inicio="2062-09-01T08:00", termino="2062-09-06T08:00", confirmar_inicio_distante="")
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT data_devolucao_prevista FROM locacoes WHERE id=?", loc), "2062-09-06 08:00")
        # outro início muito à frente: pede de novo
        r = self._editar_contrato(loc, self.cli, numero, itens, inicio="2063-09-01T08:00", termino="2063-09-05T08:00", confirmar_inicio_distante="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)

    def test_as_telas_trazem_o_campo_e_o_dia_limite_do_servidor(self):
        r, loc, _ = self._novo(em(-2, "08:00"))
        limite = ultimo_dia_sem_confirmar(365)
        for caminho in ("/calculadora", f"/calculadora?locacao_id={loc}"):
            corpo = self._pedido("GET", caminho).corpo
            self.assertIn('name="confirmar_inicio_distante"', corpo, caminho)
            self.assertIn(f'"limiteInicio": "{limite}"', corpo, caminho)


class TestAsPerguntasDaTela(unittest.TestCase):
    """A janela de confirmação mora nos arquivos .js; o servidor confere de novo (os testes acima), então aqui só se garante que a pergunta existe e usa o dia do servidor."""

    def test_o_formulario_do_relatorio_pergunta_antes_de_enviar(self):
        js = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        trecho = js[js.index("confirmar-data-distante") - 400:]
        for pedaco in ("formRelatorio.addEventListener('submit'", "DADOS_DA_PAGINA.limiteSemConfirmar", "DADOS_DA_PAGINA.dataSalva", "DADOS_DA_PAGINA.diasAFrente",
                       "perguntar('A data (", "ev.preventDefault()", "confirmacao.value = '1'", "reenviar(formRelatorio, botao)"):
            self.assertIn(pedaco, trecho)
        self.assertNotIn("new Date", trecho.split("formRelatorio.addEventListener('locacao:restaurado'")[0])    # o dia-limite vem do servidor, não do relógio do navegador

    def test_a_calculadora_pergunta_antes_de_enviar(self):
        js = (RAIZ / "app" / "static" / "js" / "calculadora.js").read_text(encoding="utf-8")
        for pedaco in ("DADOS_DA_PAGINA.limiteInicio", 'getElementById("confirmar-inicio-distante")', "inicioDigitado !== INICIO_ATUAL", "está mais de 1 ano à frente de hoje", "ev.preventDefault()",
                       'campo: campoInicioDistante', 'p.campo.value = "1"', "reenviar(form, botao)"):
            self.assertIn(pedaco, js)


if __name__ == "__main__":
    unittest.main()
