"""Testes do passo C.1 do teste de volume (30/09/2026): os cartões do topo do Dashboard no celular.

Reproduzido a 390 px: com valores como "R$ 120.766,51", as colunas "1fr" cresciam até o conteúdo (min-content) e passavam da
largura do bloco (o segundo cartão terminava em 427 px numa tela de 390), e o "overflow: hidden" de .kpis cortava as pontas dos
números e dos rótulos. A correção é só de CSS e só vale para o bloco estreito (menos de 640 px de largura):

- as colunas viram minmax(0, 1fr): nunca crescem além da sua parte;
- o valor parte do passo --fs-xl (24px) da escala tipográfica em vez de --fs-kpi (28px) (o teto vira --kpi-max) e, desde o COR-11
  (revisão geral de 10/11/2026), fica numa linha só e encolhe para caber no cartão (regra .kpi .v, ver tests/test_valor_do_indicador_numa_linha.py),
  em vez de quebrar no meio do número (overflow-wrap: anywhere deixava o "R$" sozinho numa linha);
- no celular de verdade (bloco com menos de 520 px) o cartão usa --sp-3 de espaço interno, para sobrar largura ao número;
- o desenho de computador (bloco de 640 px ou mais) não muda: 28px, 16px de espaço, 5 colunas (ou 3 + 2 até 800 px).

O teste confere a estrutura do CSS; a medida em pixels (360, 390, 768, 1440 e 1920 px, tema claro e escuro) foi feita no
navegador. Não mexe em cálculo, rota nem texto.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


def _bloco_container(maximo):
    """Conteúdo da regra @container kpis-bloco (max-width:<maximo>px){ ... }."""
    m = re.search(r"@container kpis-bloco \(max-width:%dpx\)\{(.*?)\n\}" % maximo, CSS, re.S)
    assert m, f"falta o @container kpis-bloco (max-width:{maximo}px)"
    return m.group(1)


def _sem_espacos(texto):
    return re.sub(r"\s+", "", texto)


class TestBlocoEstreito(unittest.TestCase):
    def test_existe_o_nivel_de_639px_para_blocos_estreitos(self):
        bloco = _sem_espacos(_bloco_container(639))
        self.assertIn(".kpis-5{grid-template-columns:repeat(6,minmax(0,1fr));--kpi-max:var(--fs-xl);}", bloco)
        self.assertNotIn("overflow-wrap", bloco)                                  # o número não quebra mais no meio (COR-11)

    def test_o_celular_usa_duas_colunas_que_nao_crescem_alem_da_sua_parte(self):
        bloco = _sem_espacos(_bloco_container(519))
        self.assertIn(".kpis-5{grid-template-columns:repeat(2,minmax(0,1fr));}", bloco)
        self.assertNotIn("repeat(2,1fr)", bloco)
        self.assertIn(".kpis-5>.kpi:last-child{grid-column:1/-1;}", bloco)       # o quinto cartão continua ocupando a linha toda

    def test_o_celular_dá_mais_largura_ao_numero(self):
        self.assertIn(".kpis-5>.kpi{padding:var(--sp-3);}", _sem_espacos(_bloco_container(519)))

    def test_nenhum_cartao_estreito_depende_de_coluna_1fr(self):
        for maximo in (639, 519):
            self.assertNotRegex(_bloco_container(maximo), r"repeat\(\d+,\s*1fr\)")


class TestDesenhoDeComputadorNaoMudou(unittest.TestCase):
    def test_o_valor_do_cartao_continua_em_28px_fora_do_bloco_estreito(self):
        m = re.search(r"\.kpi \.v\{([^}]*)\}", CSS)
        self.assertIsNotNone(m)
        regra = m.group(1).replace(" ", "")
        self.assertIn("var(--kpi-max,var(--fs-kpi))", regra)                      # o teto é 28px (--fs-kpi) quando nada o baixa
        self.assertNotIn("overflow-wrap", regra)

    def test_as_colunas_de_computador_continuam_as_mesmas(self):
        self.assertIn(".kpis-5{grid-template-columns:repeat(5,1fr);}", _sem_espacos(CSS))
        bloco = _sem_espacos(_bloco_container(799))
        self.assertIn(".kpis-5{grid-template-columns:repeat(6,1fr);}", bloco)
        self.assertIn(".kpis-5>.kpi{grid-column:span2;}", bloco)
        self.assertIn(".kpis-5>.kpi:nth-child(n+4){grid-column:span3;}", bloco)

    def test_o_cartao_continua_com_16px_de_espaco_interno_fora_do_celular(self):
        m = re.search(r"\n\.kpi\{([^}]*)\}", CSS)
        self.assertIsNotNone(m)
        self.assertIn("padding:var(--sp-4) var(--sp-4)", m.group(1))

    def test_o_bloco_continua_sendo_um_container_de_largura(self):
        self.assertIn(".kpis-bloco{container:kpis-bloco / inline-size;", CSS)

    def test_a_faixa_continua_cortando_o_que_passa_da_borda_arredondada(self):
        # o overflow:hidden é o que mantém os cantos redondos; a correção é não deixar nada passar da borda, não tirar o corte
        m = re.search(r"\n\.kpis\{([^}]*)\}", CSS)
        self.assertIn("overflow:hidden", m.group(1).replace(" ", ""))


class TestRegrasDaEscala(unittest.TestCase):
    def test_o_tamanho_novo_vem_da_escala_e_nao_de_um_numero_solto(self):
        bloco = _bloco_container(639)
        self.assertIn("--kpi-max:var(--fs-xl)", bloco)
        self.assertIsNone(re.search(r"font-size:\s*\d", bloco))
        self.assertIsNone(re.search(r"--kpi-max:\s*\d", bloco))

    def test_o_espaco_novo_vem_da_regua(self):
        self.assertIsNone(re.search(r"padding:\s*\d", _bloco_container(519)))


if __name__ == "__main__":
    unittest.main()
