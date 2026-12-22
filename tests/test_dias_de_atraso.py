"""Testes: os "dias de atraso" contam por DATA em todas as telas (app/validacao.py: dias_desde). Achado DAT-03 do teste de datas de 19/10/2026.

Antes, o Dashboard contava 24 horas cheias (julianday) e o relatório Devoluções vencidas contava datas: um contrato com o prazo ontem às 20 h, visto hoje às 10 h, aparecia com
"0 dias" no Dashboard e "1" no relatório (e a cobrança, que conta por data, já cobra o dia a mais). Decisão: contar por data em todo lugar, como o Financeiro, a Inadimplência
e a cobrança.

Sobe o sistema inteiro com um banco temporário; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_dias_de_atraso
"""
import re
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import dias_desde
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent


class TestDiasDesde(unittest.TestCase):
    HOJE = date(2026, 10, 20)

    def test_conta_por_data_e_a_hora_do_dia_nao_conta(self):
        for texto, esperado in (("2026-10-20 08:00", 0), ("2026-10-20 23:59", 0), ("2026-10-19 23:59", 1), ("2026-10-19 00:01", 1), ("2026-10-19", 1),
                                ("2026-10-18 23:59", 2), ("2026-09-20 10:00", 30)):
            self.assertEqual(dias_desde(texto, self.HOJE), esperado, texto)

    def test_data_de_hoje_para_a_frente_nunca_e_negativa(self):
        self.assertEqual(dias_desde("2026-10-21 08:00", self.HOJE), 0)
        self.assertEqual(dias_desde("2099-01-01 08:00", self.HOJE), 0)

    def test_data_que_nao_existe_ou_vazia_volta_none_em_vez_de_derrubar_a_tela(self):
        for texto in (None, "", "2026-02-30 10:00", "lixo"):
            self.assertIsNone(dias_desde(texto, self.HOJE), texto)


class TestAsDuasTelasContamIgual(BaseComServidor):
    """O mesmo contrato atrasado tem o mesmo número de dias no Dashboard e em Devoluções vencidas, seja qual for a hora do prazo."""

    def _contrato_com_prazo(self, termino):
        numero = f"AT-{self._n()}"
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 2, "diaria")], numero=numero, inicio=(datetime.now() - timedelta(days=60)).strftime("%Y-%m-%dT08:00"),
                             termino=termino.strftime("%Y-%m-%dT%H:%M"))
        self.assertTrue(loc, r.msg)
        return loc, numero

    def _linha_do_dashboard(self, loc):
        secao = self._pedido("GET", "/").corpo.split("<h2>Contratos pendentes de devolução</h2>")[1].split("</table>")[0]
        (linha,) = [l for l in secao.split("<tr>") if f'href="/locacoes/{loc}"' in l]
        return linha

    def _dias_no_dashboard(self, loc):
        """O número da coluna Atraso do Dashboard ("hoje" no dia do prazo vale 0)."""
        texto = re.search(r'<td class="num mono u-cor-erro"[^>]*>(.*?)</td>', self._linha_do_dashboard(loc), re.S).group(1).strip()
        return 0 if texto == "hoje" else int(re.fullmatch(r"(\d+) dias?", texto).group(1))

    def _pilula_da_conta(self, loc):
        """A situação que o Financeiro mostra para a conta a receber do contrato."""
        corpo = self._pedido("GET", f"/financeiro?tab=receber&locacao_id={loc}").corpo
        return re.search(r'<span class="pill [\w-]+">([^<]+)</span>', corpo.split(f"contrato {self._um('SELECT numero_contrato FROM locacoes WHERE id=?', loc)}")[1]).group(1)

    def _dias_no_relatorio(self, numero):
        csv = self._pedido("GET", "/relatorios/devolucoes-vencidas?formato=csv").corpo.lstrip("﻿").splitlines()
        (linha,) = [l for l in csv[1:] if f";{numero};" in l]
        return int(linha.split(";")[5])                                                         # Cliente;Telefone;WhatsApp;Contrato;Prazo previsto;Dias de atraso;...

    def test_prazo_de_ontem_depois_da_hora_de_agora_e_um_dia_nas_duas_telas(self):
        agora = datetime.now()
        casos = [(1, (agora - timedelta(days=1)).replace(hour=23, minute=59)),                 # ontem 23:59: visto agora tem menos de 24 horas, mas é de ontem: 1 dia
                 (1, (agora - timedelta(days=1)).replace(hour=0, minute=1)),
                 (2, (agora - timedelta(days=2)).replace(hour=23, minute=59)),
                 (3, (agora - timedelta(days=3)).replace(hour=12, minute=0))]
        if agora.strftime("%H:%M") != "00:00":
            casos.append((0, agora.replace(hour=0, minute=0)))                                  # hoje de madrugada: venceu hoje, 0 dia nas duas
        for esperado, prazo in casos:
            with self.subTest(prazo=prazo.strftime("%d/%m %H:%M")):
                loc, numero = self._contrato_com_prazo(prazo)
                self.assertEqual((self._dias_no_dashboard(loc), self._dias_no_relatorio(numero)), (esperado, esperado))

    def test_no_dia_do_prazo_o_dashboard_escreve_hoje_e_depois_conta_os_dias(self):
        agora = datetime.now()
        if agora.strftime("%H:%M") == "00:00":
            self.skipTest("à meia-noite em ponto o prazo de hoje 00:00 ainda não passou")
        hoje, _ = self._contrato_com_prazo(agora.replace(hour=0, minute=0))
        ontem, numero_de_ontem = self._contrato_com_prazo((agora - timedelta(days=1)).replace(hour=23, minute=59))
        linha = self._linha_do_dashboard(hoje)
        self.assertRegex(linha, r'>\s*hoje\s*</td>')
        self.assertNotIn("0 dias", linha)
        self.assertRegex(self._linha_do_dashboard(ontem), r'>\s*1 dia\s*</td>')               # de 1 dia em diante continua o número
        self.assertEqual(self._dias_no_relatorio(numero_de_ontem), 1)

    def test_o_relatorio_continua_com_o_numero_0_no_dia_do_prazo(self):
        agora = datetime.now()
        if agora.strftime("%H:%M") == "00:00":
            self.skipTest("à meia-noite em ponto o prazo de hoje 00:00 ainda não passou")
        _, numero = self._contrato_com_prazo(agora.replace(hour=0, minute=0))
        self.assertEqual(self._dias_no_relatorio(numero), 0)                                    # a coluna é um número (CSV e Excel): "hoje" fica só na tela do Dashboard

    def test_no_dia_do_prazo_o_contrato_ja_e_pendente_mas_a_conta_so_vence_no_dia_seguinte(self):
        """O que o dono confirmou no DAT-05 (20/10/2026): o contrato fica "Pendente de devolução" assim que passa a hora do prazo (dá para ligar para o cliente no mesmo dia), e a conta
        e a cobrança seguem a data: a conta só fica "Vencido" no dia seguinte (devolver ainda no dia do prazo não cobra dia a mais)."""
        agora = datetime.now()
        if agora.strftime("%H:%M") == "00:00":
            self.skipTest("à meia-noite em ponto o prazo de hoje 00:00 ainda não passou")
        hoje, _ = self._contrato_com_prazo(agora.replace(hour=0, minute=0))
        ontem, _ = self._contrato_com_prazo((agora - timedelta(days=1)).replace(hour=23, minute=59))
        for loc in (hoje, ontem):
            self.assertIn("Pendente de devolução", self._linha_do_dashboard(loc))               # nos dois dias o contrato está pendente
            self.assertIn("Pendente de devolução", self._pedido("GET", f"/locacoes/{loc}").corpo)
        self.assertEqual(self._pilula_da_conta(hoje), "Pendente")                              # a conta de hoje ainda não venceu
        self.assertEqual(self._pilula_da_conta(ontem), "Vencido")                               # a de ontem já venceu

    def test_o_dashboard_nao_tem_mais_a_conta_propria_em_horas(self):
        for caminho in sorted((RAIZ / "app").rglob("*.py")):
            self.assertNotIn("julianday", caminho.read_text(encoding="utf-8"), f"{caminho.name}: dias de atraso se contam por data (validacao.dias_desde), não em horas")


if __name__ == "__main__":
    unittest.main()
