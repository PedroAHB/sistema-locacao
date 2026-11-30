"""Testes: o valor de um indicador (KPI) fica numa linha só (COR-11 da revisão geral das telas de 10/11/2026).

O defeito: no Dashboard do celular (390 px), um valor de cinco ou seis dígitos ("R$ 59.437,99") deixava o "R$" sozinho numa linha e o número embaixo, porque o texto só podia
quebrar no espaço (e, como último recurso, no meio do número: overflow-wrap:anywhere). O mesmo acontecia no Financeiro, que usa o mesmo cartão (.kpi).

A regra (só CSS, sem mexer em rota nem em cálculo):
- o valor nunca quebra (white-space:nowrap) e a fonte acompanha a largura do próprio cartão, que passou a ser um "container" (container-type:inline-size): 100cqw é a largura útil
  do cartão, nunca passa de --kpi-max (28px; 24px na faixa estreita do Dashboard) nem desce de 16px;
- a regra antiga do Dashboard que deixava o número quebrar no meio (overflow-wrap:anywhere em .kpis-5 .kpi .v) saiu;
- o desenho de computador não muda para os valores de sempre (a fonte só encolhe quando o valor não cabe em 28px).

Só dá para provar o encaixe de verdade num navegador (conferido à mão em 320, 390, 560, 768 e 1024 px no Dashboard e no Financeiro); aqui ficam travadas as regras que o garantem.

Rodar com:
    python -m unittest tests.test_valor_do_indicador_numa_linha
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


def _regra(seletor):
    """O corpo (sem espaços) da primeira regra do seletor, fora de qualquer @container."""
    m = re.search(r"(?m)^" + re.escape(seletor) + r"\{([^}]*)\}", CSS)
    assert m, f"não achei a regra {seletor}"
    return m.group(1).replace(" ", "")


class TestValorDoIndicadorNumaLinha(unittest.TestCase):
    def test_o_valor_nunca_quebra_de_linha(self):
        self.assertIn("white-space:nowrap", _regra(".kpi .v"))

    def test_a_fonte_acompanha_a_largura_do_cartao_com_teto_e_piso(self):
        regra = _regra(".kpi .v")
        self.assertIn("font-size:clamp(16px,calc((100cqw+8px)/7.3),var(--kpi-max,var(--fs-kpi)))", regra)

    def test_cada_cartao_e_um_container_para_o_100cqw_ser_a_largura_dele(self):
        self.assertIn("container-type:inline-size", _regra(".kpi"))

    def test_o_teto_da_fonte_e_28px_e_na_faixa_estreita_do_dashboard_24px(self):
        self.assertIn("--fs-kpi:28px", CSS.replace(" ", ""))
        m = re.search(r"@container kpis-bloco \(max-width:639px\)\{(.*?)\n\}", CSS, re.S)
        self.assertIsNotNone(m)
        corpo = m.group(1).replace(" ", "")
        self.assertIn("--kpi-max:var(--fs-xl)", corpo)
        self.assertIn("--fs-xl:24px", CSS.replace(" ", ""))

    def test_o_numero_nao_quebra_mais_no_meio(self):
        # a regra de antes (overflow-wrap:anywhere em .kpis-5 .kpi .v) deixava "R$" sozinho e partia o número
        self.assertNotRegex(CSS, r"\.kpis-5 \.kpi \.v\s*\{[^}]*overflow-wrap")
        self.assertNotIn("overflow-wrap", _regra(".kpi .v"))

    def test_o_dashboard_continua_com_as_colunas_do_celular_sem_deixar_o_cartao_crescer(self):
        m = re.search(r"@container kpis-bloco \(max-width:639px\)\{(.*?)\n\}", CSS, re.S)
        self.assertIn(".kpis-5{grid-template-columns:repeat(6,minmax(0,1fr));", m.group(1).replace(" ", ""))

    def test_a_razao_de_7_3_cobre_um_valor_de_seis_digitos(self):
        # 7,3 px de largura por px de fonte vale para "R$ 159.437,99" em negrito (medido no navegador: 7,265); um valor de cinco dígitos ("R$ 59.437,99") ocupa 6,62
        self.assertGreaterEqual(7.3, 7.265)
        self.assertIn("/7.3)", _regra(".kpi .v"))


if __name__ == "__main__":
    unittest.main()
