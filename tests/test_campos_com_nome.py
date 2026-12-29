"""ACE-02 da análise do frontend de 16/11/2026: todo campo e todo botão tem nome próprio.

O card apontou sete campos e botões que o leitor de tela não sabia nomear: a lista do equipamento substituto da troca, três campos de patrimônio, o motivo da exceção de restrição, o campo de valor
do pagamento e o lápis de corrigir o número do contrato. Alguns já tinham ganhado nome desde então; medindo de novo no navegador (depois do JavaScript, em 57 telas e nas linhas que o script cria),
sobravam:
- o campo de patrimônio que o `patrimonio.js` refaz (a lista das unidades do equipamento escolhido): o campo novo não levava o `id` que o rótulo liga nem o `aria-label` do original, então o Nº de
  patrimônio da troca, do Novo contrato e da remessa ficava sem nome assim que se escolhia o equipamento. Agora `montarCampoPatrimonio` passa adiante `id`, `aria-label`, `aria-labelledby` e
  `aria-describedby`;
- o motivo da exceção de restrição do Novo contrato (só tinha o texto de exemplo): ganhou `aria-label`;
- o lápis de corrigir o número do contrato (só tinha o texto de passar o mouse): ganhou `aria-label`;
- a caixa escondida que espelha o botão "Controlar horímetro" (o botão é quem aparece e é lido): ficou `aria-hidden`.

A regra, que estes testes travam: o nome vem de um `<label>` (`for`, em volta, ou o rótulo de um `.field` com um campo só, que o `base.js` liga sozinho), de um `aria-label` ou de um
`aria-labelledby`, e um botão pode ter texto. O texto de exemplo (`placeholder`) e o de passar o mouse (`title`) não valem como nome. A conferência está em `tests/ajuda_nomes.py` e roda em cada tela
montada (`test_abertura_de_todas_as_telas`) e em cada arquivo de tela (inclusive os trechos que só aparecem em certos casos, como o aviso de cliente com restrição).

Rodar com:
    python -m unittest tests.test_campos_com_nome
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_nomes import controles_sem_nome
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
PATRIMONIO_JS = (RAIZ / "app" / "static" / "js" / "patrimonio.js").read_text(encoding="utf-8")
README = (RAIZ / "README.md").read_text(encoding="utf-8")
FORA_DA_CONFERENCIA = {"_forma_pagamento.html"}          # o macro da lista de formas de pagamento: o rótulo fica em quem o usa (conferido nas telas montadas)


class TestOAjudante(unittest.TestCase):
    def test_o_que_tem_nome(self):
        certos = ('<label for="a">Nome</label><input id="a">', '<label>Nome <input name="a"></label>', '<input aria-label="Nome">', '<span id="r">Nome</span><input aria-labelledby="r">',
                  '<div class="field"><label>Nome</label><input name="a"></div>', '<button type="submit">Salvar</button>', '<button aria-label="Editar"><svg></svg></button>',
                  '<select id="s"></select><label for="s">Tipo</label>', '<input type="hidden" name="a">', '<input type="submit" value="Ir">', '<input aria-hidden="true" hidden>')
        for html in certos:
            self.assertEqual(controles_sem_nome(html), [], html)

    def test_o_que_nao_tem_nome(self):
        for html in ('<input name="a">', '<input name="a" placeholder="Nome">', '<input name="a" title="Nome">', '<select name="a"></select>', '<textarea name="a"></textarea>',
                     '<button><svg></svg></button>', '<button title="Editar"><svg></svg></button>', '<label for="outro">Nome</label><input id="a">',
                     '<div class="field"><input name="a"></div>', '<label><input name="a"></label>'):
            self.assertEqual(len(controles_sem_nome(html)), 1, html)
        # dois campos num .field: o base.js não liga o rótulo a nenhum dos dois
        self.assertEqual(len(controles_sem_nome('<div class="field"><label>Nome</label><input name="a"><input name="b"></div>')), 2)

    def test_placeholder_e_title_aparecem_no_aviso(self):
        self.assertEqual(controles_sem_nome('<input name="a" placeholder="ex.: 1">')[0][1], 'só placeholder="ex.: 1"')
        self.assertEqual(controles_sem_nome('<button title="Editar">x</button>'), [])                               # (texto dentro do botão basta)
        self.assertIn("title", controles_sem_nome('<button title="Editar"></button>')[0][1])


class TestOsModelos(unittest.TestCase):
    def test_todo_campo_e_botao_dos_modelos_tem_nome(self):
        vistos = 0
        for caminho in MODELOS:
            texto = caminho.read_text(encoding="utf-8")
            vistos += len(re.findall(r"<(?:input|select|textarea|button)\b", texto))
            if caminho.name in FORA_DA_CONFERENCIA:
                continue
            self.assertEqual(controles_sem_nome(texto), [], caminho.name)
        self.assertGreaterEqual(vistos, 500, "campos e botões nos modelos (se baixou muito, o teste deixou de enxergá-los)")

    def test_o_teste_que_abre_todas_as_telas_confere_os_nomes(self):
        abertura = (RAIZ / "tests" / "test_abertura_de_todas_as_telas.py").read_text(encoding="utf-8")
        self.assertIn("sem_nome = controles_sem_nome(corpo)", abertura)
        self.assertIn('self.assertEqual(sem_nome, [], ', abertura)

    def test_o_motivo_da_excecao_de_restricao_tem_nome(self):
        tela = (RAIZ / "app" / "templates" / "_excecao_restricao.html").read_text(encoding="utf-8")
        self.assertRegex(tela, r'<input type="text" name="excecao_motivo" id="excecao-motivo" aria-label="Motivo da exceção"')

    def test_o_lapis_do_numero_do_contrato_tem_nome(self):
        tela = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
        for botao in ("btn-editar-numero", "btn-editar-data"):
            tag = re.search(r'<button\b[^>]*id="' + botao + r'"[^>]*>', tela).group(0)
            self.assertIn("aria-label=", tag, botao)

    def test_o_espelho_escondido_do_horimetro_fica_fora_do_leitor_de_tela(self):
        tela = (RAIZ / "app" / "templates" / "equipamentos_form.html").read_text(encoding="utf-8")
        tag = re.search(r'<input[^>]*id="chk-horimetro-nova"[^>]*>', tela).group(0)
        for esperado in ("hidden", 'aria-hidden="true"', 'tabindex="-1"'):
            self.assertIn(esperado, tag)


DRIVER = r"""
const fs = require('fs');
const dados = JSON.parse(fs.readFileSync(0, 'utf8'));
class Elemento {
  constructor(tag){ this.tag = tag; this.atributos = {}; this.style = {cssText: ''}; this.opcoes = []; this.ouvintes = []; this.name = ''; this.className = ''; this.value = ''; this.required = false; this.placeholder = ''; this.type = ''; }
  setAttribute(n, v){ this.atributos[n] = String(v); }
  getAttribute(n){ return this.atributos[n] === undefined ? null : this.atributos[n]; }
  hasAttribute(n){ return this.atributos[n] !== undefined; }
  add(o){ this.opcoes.push(o); }
  addEventListener(tipo, fn){ this.ouvintes.push(tipo); }
  replaceWith(outro){ this.trocadoPor = outro; }
}
class Option { constructor(texto, valor){ this.text = texto; this.value = valor; this.disabled = false; } }
const document = {createElement: function(tag){ return new Elemento(tag); }};
const montar = new Function('document', 'Option', dados.fonte + '\nreturn montarCampoPatrimonio;')(document, Option);
function original(atributos){ const c = new Elemento('input'); c.name = 'patrimonio_novo'; c.className = 'ln-controle'; Object.keys(atributos).forEach(function(k){ c.setAttribute(k, atributos[k]); }); return c; }
const res = {};
const unidades = [{patrimonio: 'B-1', livre: true, motivo: ''}, {patrimonio: 'B-2', livre: false, motivo: 'com outro cliente'}];
const a = original({id: 'campo-auto-3', 'aria-label': 'Patrimônio que entra (Roçadeira)', 'aria-describedby': 'dica'});
const na = montar(a, unidades, '', null, true);
res.lista = {tag: na.tag, atributos: na.atributos, name: na.name, className: na.className, trocou: a.trocadoPor === na};
const b = original({id: 'campo-auto-4', 'aria-label': 'Patrimônio que entra (Cavalete)'});
const nb = montar(b, [], 'X-9', function(){}, false);
res.texto = {tag: nb.tag, atributos: nb.atributos, placeholder: nb.placeholder, valor: nb.value};
const c = original({});
const nc = montar(c, unidades, 'B-1', null, false);
res.semNada = {atributos: nc.atributos};
const d = original({'aria-labelledby': 'rotulo-1'});
res.labelledby = montar(d, unidades, '', null, false).atributos;
console.log(JSON.stringify(res));
"""


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript do patrimônio")
class TestOCampoDePatrimonioRefeitoMantemONome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fonte = re.search(r"function montarCampoPatrimonio\(.*?\n\}\r?\n?", PATRIMONIO_JS, re.S)
        assert fonte, "não achei montarCampoPatrimonio no patrimonio.js"
        saida = subprocess.run(["node", "-e", DRIVER], input=json.dumps({"fonte": fonte.group(0)}), capture_output=True, encoding="utf-8", timeout=60)
        assert saida.returncode == 0, saida.stderr
        cls.r = json.loads(saida.stdout)

    def test_a_lista_das_unidades_leva_o_id_e_os_nomes_do_campo_que_ela_substitui(self):
        lista = self.r["lista"]
        self.assertEqual(lista["tag"], "select")
        self.assertTrue(lista["trocou"])
        self.assertEqual(lista["atributos"], {"id": "campo-auto-3", "aria-label": "Patrimônio que entra (Roçadeira)", "aria-describedby": "dica"})
        self.assertEqual((lista["name"], lista["className"]), ("patrimonio_novo", "ln-controle"))

    def test_o_campo_de_texto_tambem(self):
        texto = self.r["texto"]
        self.assertEqual((texto["tag"], texto["placeholder"], texto["valor"]), ("input", "opcional", "X-9"))
        self.assertEqual(texto["atributos"], {"id": "campo-auto-4", "aria-label": "Patrimônio que entra (Cavalete)"})

    def test_nao_inventa_nome_nem_id_que_o_original_nao_tinha(self):
        self.assertEqual(self.r["semNada"]["atributos"], {})

    def test_aria_labelledby_tambem_passa(self):
        self.assertEqual(self.r["labelledby"], {"aria-labelledby": "rotulo-1"})


class TestNaTela(BaseComServidor):
    def test_o_lapis_do_contrato_migrado_chega_com_nome(self):
        cliente = self._cliente("Cliente do lápis")
        resposta, loc = self._gerar(cliente, [(self._equipamento("Cavalete do lápis"), 2, "mes")])
        self.assertTrue(loc, resposta.local)
        self._sql("UPDATE locacoes SET origem='migrado' WHERE id=?", loc)
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertRegex(corpo, r'<button type="button" id="btn-editar-numero" class="btn-icon-edit" title="[^"]*" aria-label="Corrigir o número ou a identificação do contrato">')
        self.assertEqual(controles_sem_nome(corpo), [])

    def test_o_novo_equipamento_e_o_editar_chegam_com_o_espelho_escondido(self):
        equip = self._equipamento("Equipamento do horímetro")
        corpo = self._pedido("GET", f"/equipamentos/{equip}/editar").corpo
        self.assertIn('id="chk-horimetro-nova" hidden aria-hidden="true" tabindex="-1"', corpo)
        self.assertEqual(controles_sem_nome(corpo), [])


class TestOGuiaEOReadme(unittest.TestCase):
    def test_o_guia_diz_como_nomear_um_campo(self):
        guia = (RAIZ / "app" / "templates" / "config_pecas.html").read_text(encoding="utf-8")
        for esperado in ("<code>aria-label</code>", "<code>placeholder</code>", "<code>title</code>"):
            self.assertIn(esperado, guia)

    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**Todo campo e botão tem nome**")[1].split("\n- **")[0]
        for esperado in ("aria-label", "placeholder", "title", "tests/test_campos_com_nome.py", "tests/ajuda_nomes.py", "montarCampoPatrimonio"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
