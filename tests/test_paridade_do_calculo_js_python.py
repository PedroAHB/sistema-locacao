"""O valor de um item (preço x quantidade x período) é calculado em 2 lugares: em Python (app/utils/cobranca.py: calcular_valor_item) e em JavaScript (app/static/js/calculo.js:
`calcularValor`), que a Calculadora e o novo relatório usam para mostrar o valor na tela antes de gravar. Nada garantia que continuassem iguais: se alguém mudasse uma só, a tela
mostraria um valor e o servidor gravaria outro (Fase 5). Na Fase 6 as duas cópias que existiam em JavaScript viraram uma só.

- a conta em JavaScript existe UMA vez só (nenhuma tela nem outro arquivo escreve a fórmula de novo);
- com o Node (se estiver instalado; senão o teste é pulado e avisa), a função em JavaScript e a de Python dão o MESMO valor, centavo por centavo, em milhares de
  combinações sorteadas (preços de até 2 casas, como o sistema grava) e nos casos de canto (sem preço, quantidade 1, tipo de preço sem período).

Rodar com:
    python -m unittest tests.test_paridade_do_calculo_js_python
"""
import json
import random
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import PERIODOS, calcular_valor_item

RAIZ = Path(__file__).resolve().parent.parent
CALCULO_JS = RAIZ / "app" / "static" / "js" / "calculo.js"
NODE = shutil.which("node")
FORMULA = "Math.round(preco * qtd"          # o começo da conta (a de "por peça por dia" e a de "pacote"): só pode existir em calculo.js


def funcao_js(texto, nome):
    """O código de `function nome(...){...}` (contando as chaves), ou None se não existe."""
    inicio = re.search(r"function\s+" + re.escape(nome) + r"\s*\(", texto)
    if not inicio:
        return None
    abre = texto.index("{", inicio.end())
    nivel = 0
    for i in range(abre, len(texto)):
        if texto[i] == "{":
            nivel += 1
        elif texto[i] == "}":
            nivel -= 1
            if nivel == 0:
                return texto[inicio.start():i + 1]
    return None


class TestAContaEmJavaScriptExisteUmaVezSo(unittest.TestCase):
    def test_a_funcao_esta_em_calculo_js(self):
        self.assertIsNotNone(funcao_js(CALCULO_JS.read_text(encoding="utf-8"), "calcularValor"), "não achei calcularValor em app/static/js/calculo.js")

    def test_nenhuma_tela_nem_outro_arquivo_escreve_a_formula_de_novo(self):
        donos = []
        for pasta, padrao in ((RAIZ / "app" / "templates", "*.html"), (RAIZ / "app" / "static" / "js", "*.js")):
            for arquivo in sorted(pasta.glob(padrao)):
                if arquivo != CALCULO_JS and FORMULA in arquivo.read_text(encoding="utf-8"):
                    donos.append(arquivo.name)
        self.assertEqual(donos, [], "a conta do valor de um item só pode estar em calculo.js: use calcularValor em vez de escrevê-la de novo")

    def test_a_calculadora_e_o_novo_relatorio_carregam_o_calculo_js(self):
        for nome in ("calculadora.html", "locacoes_relatorio_novo.html"):
            self.assertIn('<script src="/static/js/calculo.js"></script>', (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8"), nome)

    def test_o_extrator_acha_a_funcao_pelas_chaves(self):
        texto = "x; function soma(a, b){ if(a){ return {a:1}; } return a + b; }\nfunction outra(){ return 2; }"
        self.assertEqual(funcao_js(texto, "soma"), "function soma(a, b){ if(a){ return {a:1}; } return a + b; }")
        self.assertIsNone(funcao_js(texto, "nao_existe"))


@unittest.skipUnless(NODE, "o Node não está instalado neste computador: a paridade com o Python só pode ser conferida onde ele existe")
class TestParidadeComOPython(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fonte = funcao_js(CALCULO_JS.read_text(encoding="utf-8"), "calcularValor")
        cls.casos = cls._sortear()
        cls.js = cls._rodar_no_node()

    @staticmethod
    def _sortear():
        sorteio = random.Random(20261006)

        def preco():
            return None if sorteio.random() < 0.1 else round(sorteio.uniform(0.01, 9999.99), 2)

        casos = []
        for _ in range(4000):
            equip = {"tipo_precificacao": sorteio.choice(["por_peca_dia", "pacote_periodo", "pacote_periodo"]),
                     "preco_diaria": preco(), "preco_semana": preco(), "preco_quinzena": preco(), "preco_mes": preco()}
            casos.append({"equip": equip, "qtd": sorteio.randint(1, 500), "periodo": sorteio.choice(PERIODOS)})
        # casos de canto: valores "quebrados" que costumam dar diferença de 1 centavo e preços de 1 centavo
        for p in (0.01, 0.05, 0.1, 0.15, 1.005, 1.15, 2.675, 19.99, 28.5, 33.33, 0.285, 99999.99):
            for qtd in (1, 3, 7, 30, 365):
                for tipo in ("por_peca_dia", "pacote_periodo"):
                    casos.append({"equip": {"tipo_precificacao": tipo, "preco_diaria": round(p, 2), "preco_semana": round(p, 2), "preco_quinzena": round(p, 2), "preco_mes": round(p, 2)},
                                  "qtd": qtd, "periodo": "quinzena"})
        return casos

    @classmethod
    def _rodar_no_node(cls):
        roteiro = ("const fs = require('fs');\n" + cls.fonte + "\n"
                   "const casos = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
                   "process.stdout.write(JSON.stringify(casos.map(c => calcularValor(c.equip, c.qtd, c.periodo))));\n")
        r = subprocess.run([NODE, "-e", roteiro], input=json.dumps(cls.casos), capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode != 0:
            raise AssertionError(f"o Node falhou: {r.stderr[:500]}")
        return json.loads(r.stdout)

    def test_o_javascript_e_o_python_dao_o_mesmo_valor_em_todos_os_casos(self):
        diferentes = []
        for caso, valor_js in zip(self.casos, self.js):
            esperado = calcular_valor_item(caso["equip"], caso["qtd"], caso["periodo"])
            if round(valor_js * 100) != round(esperado * 100):
                diferentes.append((caso, valor_js, esperado))
        self.assertEqual(diferentes[:3], [], f"{len(diferentes)} de {len(self.casos)} casos com valor diferente (mostrando 3)")

    def test_o_sorteio_cobre_os_dois_tipos_de_preco_e_os_quatro_periodos(self):
        self.assertGreaterEqual(len(self.casos), 4000)
        self.assertEqual({c["periodo"] for c in self.casos}, set(PERIODOS))
        self.assertEqual({c["equip"]["tipo_precificacao"] for c in self.casos}, {"por_peca_dia", "pacote_periodo"})
        self.assertTrue(any(c["equip"]["preco_" + c["periodo"]] is None for c in self.casos))      # inclui "sem preço nesse período"

    def test_sem_equipamento_o_javascript_devolve_zero(self):
        roteiro = self.fonte + "\nprocess.stdout.write(JSON.stringify([calcularValor(null, 3, 'diaria'), calcularValor(undefined, 3, 'mes')]));"
        r = subprocess.run([NODE, "-e", roteiro], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(json.loads(r.stdout), [0, 0])


if __name__ == "__main__":
    unittest.main()
