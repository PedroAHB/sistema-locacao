"""Teste do DEF-08 da análise do frontend de 16/11/2026: a rodinha do mouse não muda o valor de um campo de número.

Medido no navegador: com o campo "Valor" de uma conta em foco (R$ 300,00) e o mouse em cima dele, três giros da rodinha deixaram R$ 299,97, sem nenhum aviso. Basta clicar num
campo e rolar a página com o mouse em cima dele. Vale para os 69 campos de número do sistema (31 de dinheiro, mais quantidade de equipamentos, leitura do horímetro, vezes da
renovação e parecidos), incluindo os criados depois pelos scripts. O dono escolheu (17/11/2026) só travar a rodinha, em todos os campos de número: o campo perde o foco no primeiro giro,
o valor fica como está e a página rola normalmente; as setas do teclado continuam mudando o valor.

O trecho do `base.js` que faz isso é lido pelo comentário que o abre e rodado no Node com um "navegador de mentira" (sem Node o teste é pulado); a conferência de verdade, com a
rodinha de um navegador real, foi feita à parte.

Rodar com:
    python -m unittest tests.test_rodinha_nao_muda_o_valor
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RAIZ = Path(__file__).resolve().parent.parent
BASE_JS = (RAIZ / "app" / "static" / "js" / "base.js").read_text(encoding="utf-8")
ABERTURA = "// A rodinha do mouse não muda o valor de um campo de número"

DRIVER = r"""
const fs = require('fs');
const bloco = fs.readFileSync(0, 'utf8');
const registros = [];
const document = { activeElement: null, addEventListener: function(tipo, fn, opcoes){ registros.push({tipo: tipo, fn: fn, opcoes: opcoes}); } };
new Function('document', bloco)(document);
function campo(tipo, tag){ return {tagName: tag || 'INPUT', type: tipo, borrou: false, blur: function(){ this.borrou = true; document.activeElement = null; }}; }
function girar(alvo){ registros.filter(function(r){ return r.tipo === 'wheel'; }).forEach(function(r){ r.fn({target: alvo}); }); }
const res = {};
res.registros = registros.map(function(r){ return {tipo: r.tipo, opcoes: r.opcoes}; });
const a = campo('number'); document.activeElement = a; girar(a); res.focado = a.borrou;
const b = campo('number'); document.activeElement = null; girar(b); res.semFoco = b.borrou;
const c = campo('text'); document.activeElement = c; girar(c); res.texto = c.borrou;
const d = campo('number'), outro = campo('text'); document.activeElement = d; girar(outro); res.outroEmCima = {numero: d.borrou, outro: outro.borrou};
const e = campo(undefined, 'SELECT'); document.activeElement = e; girar(e); res.lista = e.borrou;
const f = campo(undefined, 'TEXTAREA'); document.activeElement = f; girar(f); res.areaDeTexto = f.borrou;
const g = campo('number'); document.activeElement = g; girar(g); girar(g); res.doisGiros = g.borrou;
let erro = null; try { girar(null); girar(undefined); girar({}); } catch (x) { erro = String(x); } res.erro = erro;
console.log(JSON.stringify(res));
"""


def _bloco():
    achado = re.search(re.escape(ABERTURA) + r".*?\n\(function\(\)\{(.*?)\n\}\)\(\);", BASE_JS, re.S)
    return achado.group(1) if achado else None


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript da rodinha")
class TestARodinhaNaoMudaOValor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bloco = _bloco()
        if cls.bloco is None:
            cls.r = None
            return
        r = subprocess.run(["node", "-e", DRIVER], input=cls.bloco, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            raise AssertionError(f"o JavaScript quebrou ao rodar:\n{r.stderr[-1500:]}")
        cls.r = json.loads(r.stdout)

    def setUp(self):
        self.assertIsNotNone(self.r, f"não achei no base.js o trecho que começa com: {ABERTURA}")

    def test_o_campo_de_numero_em_foco_perde_o_foco_no_giro(self):
        self.assertTrue(self.r["focado"])
        self.assertTrue(self.r["doisGiros"])

    def test_so_o_campo_de_numero_em_foco_e_afetado(self):
        self.assertFalse(self.r["semFoco"])                         # o mouse em cima de um campo de número que não está em foco: nada acontece
        self.assertFalse(self.r["texto"])                           # campo de texto não tem rodinha
        self.assertFalse(self.r["lista"])
        self.assertFalse(self.r["areaDeTexto"])
        self.assertEqual(self.r["outroEmCima"], {"numero": False, "outro": False})                  # campo de número em foco, mas o mouse está em outro elemento: o valor não corre risco

    def test_um_alvo_estranho_nao_quebra(self):
        self.assertIsNone(self.r["erro"])

    def test_um_ouvinte_so_no_document_na_fase_de_captura_e_passivo(self):
        """No `document` (vale para os campos criados depois pelos scripts), na captura (antes do navegador somar o passo) e passivo (a rolagem da página não espera o script)."""
        self.assertEqual(self.r["registros"], [{"tipo": "wheel", "opcoes": {"capture": True, "passive": True}}])

    def test_o_script_e_do_base_js_que_toda_tela_com_campo_de_numero_carrega(self):
        sem_base = []
        for modelo in sorted((RAIZ / "app" / "templates").glob("*.html")):
            texto = modelo.read_text(encoding="utf-8")
            if re.search(r'type="number"', texto) and '{% extends "base.html" %}' not in texto and not modelo.name.startswith("_"):
                sem_base.append(modelo.name)
        self.assertEqual(sem_base, [], "tela com campo de número que não estende base.html (não carrega o base.js)")
        self.assertIn('<script src="/static/js/base.js"></script>', (RAIZ / "app" / "templates" / "base.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
