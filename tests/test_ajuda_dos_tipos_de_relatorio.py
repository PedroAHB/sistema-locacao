"""Testes: cada tipo de relatório diz, na própria tela, o que faz com o equipamento e com a cobrança (MEL-13 da revisão geral das telas de 10/11/2026).

O defeito: o campo "Tipo" do Novo relatório e do Editar relatório mostrava os seis tipos sem nenhuma explicação. Quem lança um relatório não tinha como saber que a remessa não
cobra nada agora, que a troca não cobra por si e que a assistência técnica não tira a máquina do cliente (a dúvida que originou o COR-02).

A regra:
  - embaixo do campo Tipo há uma frase de ajuda que muda sozinha quando se escolhe outro tipo (a do tipo escolhido fica à vista, as outras ficam escondidas);
  - as seis frases moram num lugar só (AJUDA_DOS_TIPOS_RELATORIO, ao lado de TIPOS_RELATORIO): um tipo novo sem frase derruba o teste;
  - ao abrir a tela, o servidor já deixa à vista a frase do tipo certo (o do link ?tipo=..., o do relatório que está sendo corrigido ou o primeiro da lista), sem esperar o JavaScript;
  - a frase de cada tipo diz o que o sistema de fato faz: os testes da segunda parte lançam cada tipo e conferem a promessa (cobra ou não, o contrato fecha ou não, o equipamento
    continua com o cliente ou não). Se a regra mudar um dia, estes testes avisam que a frase também tem de mudar.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_ajuda_dos_tipos_de_relatorio
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.utils import AJUDA_DOS_TIPOS_RELATORIO, TIPOS_RELATORIO, calcular_saldo_locacao
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent


class TestAsFrases(unittest.TestCase):
    def test_cada_tipo_tem_a_sua_frase_e_nenhuma_sobra(self):
        self.assertEqual(list(AJUDA_DOS_TIPOS_RELATORIO), list(TIPOS_RELATORIO))

    def test_as_frases_sao_curtas_e_terminam_em_ponto(self):
        for tipo, frase in AJUDA_DOS_TIPOS_RELATORIO.items():
            self.assertIsInstance(frase, str, tipo)
            self.assertEqual(frase, frase.strip(), tipo)
            self.assertTrue(frase.endswith("."), f"{tipo}: {frase}")
            self.assertGreater(len(frase), 40, tipo)
            self.assertLessEqual(len(frase), 220, f"{tipo}: frase comprida demais para uma linha de ajuda")
            self.assertNotIn("  ", frase, tipo)

    def test_nenhuma_frase_repete_outra(self):
        self.assertEqual(len(set(AJUDA_DOS_TIPOS_RELATORIO.values())), len(AJUDA_DOS_TIPOS_RELATORIO))

    def test_cada_frase_diz_o_que_faz_com_o_equipamento_e_com_a_cobranca(self):
        f = AJUDA_DOS_TIPOS_RELATORIO
        # remessa: equipamento a mais com o cliente, sem cobrar agora
        self.assertIn("Não cobra nada agora", f["remessa"])
        self.assertIn("devolução", f["remessa"])
        # devoluções: cobram agora; a parcial deixa o contrato aberto, a total fecha
        self.assertIn("Cobra", f["devolucao_parcial"])
        self.assertIn("aberto", f["devolucao_parcial"])
        self.assertIn("Cobra", f["devolucao_total"])
        self.assertIn("fecha", f["devolucao_total"])
        # trocas: não cobram na hora, e o dinheiro dos dias de uso entra na devolução
        for tipo in ("troca_parcial", "troca_total"):
            self.assertIn("Não cobra nada agora", f[tipo], tipo)
            self.assertIn("devolução", f[tipo], tipo)
        # assistência: a mesma frase decidida no COR-02
        self.assertEqual(
            f["assistencia_tecnica"],
            "A assistência técnica só registra o conserto: o equipamento continua com o cliente, o aluguel segue contando e o contrato só fecha com a devolução.")

    def test_as_frases_nao_usam_as_palavras_antigas_das_telas(self):
        for tipo, frase in AJUDA_DOS_TIPOS_RELATORIO.items():
            self.assertNotRegex(frase, r"movimenta[çc]|\b[Ee]m posse\b|\bStatus\b", tipo)


class TestATela(BaseComServidor):
    def _contrato(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, eq, self._itens(loc)[0]

    def _spans(self, pagina):
        """{tipo: texto} das frases de ajuda da tela, e a lista dos tipos que estão à vista (sem o atributo hidden)."""
        achados = re.findall(r'<span data-ajuda-tipo="([a-z_]+)"([^>]*)>(.*?)</span>', pagina, re.S)
        return {t: re.sub(r"\s+", " ", texto).strip() for t, _a, texto in achados}, [t for t, atributos, _x in achados if "hidden" not in atributos]

    def test_a_tela_traz_as_seis_frases_e_so_a_do_tipo_escolhido_fica_a_vista(self):
        loc, _eq, _item = self._contrato()
        for tipo in TIPOS_RELATORIO:
            pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo={tipo}").corpo
            frases, a_vista = self._spans(pagina)
            self.assertEqual(frases, AJUDA_DOS_TIPOS_RELATORIO, tipo)
            self.assertEqual(a_vista, [tipo], tipo)

    def test_sem_tipo_no_link_aparece_a_frase_do_primeiro_da_lista_que_e_o_que_o_navegador_escolhe(self):
        loc, _eq, _item = self._contrato()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        self.assertEqual(self._spans(pagina)[1], [next(iter(TIPOS_RELATORIO))])
        self.assertEqual(next(iter(TIPOS_RELATORIO)), "remessa")

    def test_tipo_desconhecido_no_link_cai_no_primeiro_da_lista(self):
        loc, _eq, _item = self._contrato()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=inventado").corpo
        self.assertEqual(self._spans(pagina)[1], ["remessa"])

    def test_a_frase_fica_dentro_do_campo_tipo_e_o_campo_aponta_para_ela(self):
        loc, _eq, _item = self._contrato()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=troca_total").corpo
        campo = re.search(r'<label for="sel-tipo">Tipo</label>(.*?)<label for="campo-numero-relatorio">', pagina, re.S)
        self.assertIsNotNone(campo, "o campo Tipo e o seguinte não foram achados")
        self.assertIn('aria-describedby="ajuda-do-tipo"', campo.group(1))
        self.assertIn('id="ajuda-do-tipo"', campo.group(1))
        self.assertEqual(campo.group(1).count("data-ajuda-tipo="), 6)

    def test_a_frase_da_assistencia_aparece_uma_vez_so_e_continua_com_o_mesmo_id(self):
        """Antes do MEL-13 a mesma frase estava também no bloco da assistência, lá embaixo: agora é uma só, embaixo do campo Tipo."""
        loc, _eq, _item = self._contrato()
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo=assistencia_tecnica").corpo
        self.assertEqual(pagina.count(AJUDA_DOS_TIPOS_RELATORIO["assistencia_tecnica"]), 1)
        self.assertIn('id="ajuda-assistencia"', pagina)

    def test_ao_corrigir_um_relatorio_a_frase_a_vista_e_a_do_tipo_dele(self):
        loc, _eq, item = self._contrato()
        numero = f"DP-{self._n()}"
        r = self._relatorio(loc, "devolucao_parcial", numero, "2026-09-04T10:00", [(item, 1, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero)
        pagina = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rid}/editar").corpo
        frases, a_vista = self._spans(pagina)
        self.assertEqual(a_vista, ["devolucao_parcial"])
        self.assertEqual(frases, AJUDA_DOS_TIPOS_RELATORIO)

    def test_o_javascript_troca_a_frase_pelo_atributo_hidden(self):
        js = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        self.assertIn("data-ajuda-tipo", js)
        self.assertRegex(js, r"\.hidden\s*=\s*\S+\.dataset\.ajudaTipo\s*!==\s*tipo")

    def test_o_javascript_nao_guarda_as_frases_so_o_servidor(self):
        """As seis frases moram num lugar só; o JavaScript apenas mostra uma e esconde as outras."""
        js = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        for frase in AJUDA_DOS_TIPOS_RELATORIO.values():
            self.assertNotIn(frase[:40], js)


class TestAsPromessasDasFrases(BaseComServidor):
    """Lança cada tipo de verdade e confere o que a frase promete."""

    def _contrato(self, quantidade=2):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, quantidade, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, eq, self._itens(loc)[0]

    def _com_o_cliente(self, loc):
        conn = database_mod.get_connection()
        try:
            return calcular_saldo_locacao(conn, loc)[1]
        finally:
            conn.close()

    def _cobrado(self, loc):
        return self._um(
            "SELECT COALESCE(SUM(m.valor_calculado), 0) FROM relatorio_movimentacoes m JOIN relatorios_devolucao r ON r.id = m.relatorio_id WHERE r.locacao_id=?", loc)

    def _situacao(self, loc):
        return self._um("SELECT status_operacional FROM locacoes WHERE id=?", loc)

    def _lancar(self, loc, tipo, mov, data="2026-09-04T10:00"):
        r = self._relatorio(loc, tipo, f"{tipo[:3].upper()}-{self._n()}", data, mov)
        self.assertEqual(r.tipo, "success", r.msg)

    def test_remessa_poe_mais_equipamento_com_o_cliente_e_nao_cobra_nada_agora(self):
        loc, _eq, item = self._contrato(2)
        self._lancar(loc, "remessa", [(item, 1, "semana")])
        self.assertEqual(self._com_o_cliente(loc), 3)
        self.assertEqual(self._cobrado(loc), 0)
        self.assertEqual(self._situacao(loc), "aberto")

    def test_devolucao_parcial_cobra_agora_o_que_voltou_e_o_contrato_segue_aberto(self):
        loc, _eq, item = self._contrato(2)
        self._lancar(loc, "devolucao_parcial", [(item, 1, "")])
        self.assertEqual(self._com_o_cliente(loc), 1)
        self.assertGreater(self._cobrado(loc), 0)
        self.assertEqual(self._situacao(loc), "aberto")

    def test_devolucao_total_cobra_e_fecha_o_contrato(self):
        loc, _eq, item = self._contrato(2)
        self._lancar(loc, "devolucao_total", [(item, 2, "")])
        self.assertEqual(self._com_o_cliente(loc), 0)
        self.assertGreater(self._cobrado(loc), 0)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_troca_parcial_nao_cobra_e_o_equipamento_de_troca_fica_com_o_cliente(self):
        loc, _eq, item = self._contrato(2)
        outro = self._equipamento()
        self._lancar(loc, "troca_parcial", [(item, 1, "", outro)])
        self.assertEqual(self._cobrado(loc), 0)
        self.assertEqual(self._com_o_cliente(loc), 2)                     # uma peça saiu e a substituta entrou no lugar
        self.assertEqual(self._situacao(loc), "aberto")

    def test_troca_total_nao_cobra_e_o_contrato_nao_fecha(self):
        loc, _eq, item = self._contrato(2)
        outro = self._equipamento()
        self._lancar(loc, "troca_total", [(item, 2, "", outro)])
        self.assertEqual(self._cobrado(loc), 0)
        self.assertEqual(self._com_o_cliente(loc), 2)
        self.assertEqual(self._situacao(loc), "aberto")

    def test_as_dias_de_uso_da_peca_trocada_entram_na_conta_da_devolucao(self):
        """Sai uma peça cara (R$ 100,00 a diária) e entra uma barata (R$ 5,00): a devolução, 4 dias depois da troca, tem de cobrar também os 3 dias da peça cara."""
        cli = self._cliente()
        cara = self._equipamento(diaria=100.0, semana=600.0, quinzena=1100.0, mes=2000.0)
        barata = self._equipamento(diaria=5.0, semana=19.0, quinzena=28.5, mes=60.0)
        r, loc = self._gerar(cli, [(cara, 1, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        self._lancar(loc, "troca_total", [(self._itens(loc)[0], 1, "", barata)], data="2026-09-04T10:00")
        self.assertEqual(self._cobrado(loc), 0)                                  # a troca, em si, não cobra nada
        self._lancar(loc, "devolucao_total", [(self._itens(loc)[-1], 1, "")], data="2026-09-08T10:00")
        self.assertGreaterEqual(self._cobrado(loc), 300.0)                       # 3 dias da peça cara que saiu (R$ 300,00) + os 4 dias da barata
        self.assertLess(self._cobrado(loc), 400.0)
        self.assertEqual(self._situacao(loc), "encerrado")

    def test_assistencia_tecnica_nao_cobra_e_nao_tira_o_equipamento_do_cliente(self):
        loc, _eq, item = self._contrato(2)
        self._lancar(loc, "assistencia_tecnica", [(item, 1, "")])
        self.assertEqual(self._com_o_cliente(loc), 2)
        self.assertEqual(self._cobrado(loc), 0)
        self.assertEqual(self._situacao(loc), "aberto")


if __name__ == "__main__":
    unittest.main()
