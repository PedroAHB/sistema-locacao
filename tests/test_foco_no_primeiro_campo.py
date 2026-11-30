"""IDE-03 da análise do frontend de 16/11/2026: o cursor já no primeiro campo ao abrir um cadastro novo.

Antes só a tela de entrada e o Resumo de Locação abriam com o cursor no campo; nos cadastros era preciso clicar antes de digitar. O dono escolheu (18/11/2026):
- as telas de **Novo** que são um formulário: Novo cliente, Novo fornecedor, Novo equipamento, Nova ordem de serviço e Novo plano preventivo (as duas últimas começam numa lista de
  equipamentos); ficam de fora as telas de Editar (os dados já vêm preenchidos) e o quadro "Nova conta" do Financeiro (fica no meio da tela e a página pularia);
- **só no computador**: no celular o teclado da tela abriria junto e cobriria mais da metade do formulário. O `base.js` só põe o foco quando o aparelho tem mouse
  (`(pointer: fine) and (hover: hover)`).

Como funciona: o primeiro campo da tela leva `data-foco-inicial` e o `base.js` faz o `focus()` (sem rolar a página). Estes testes conferem a lista de telas, que as telas de Editar
não levam o atributo, que o campo marcado é de fato o primeiro campo da tela e o comportamento do script (rodado no Node com um "navegador de mentira"; sem Node essa parte é pulada;
a conferência de verdade, com um navegador, foi feita à parte).

Rodar com:
    python -m unittest tests.test_foco_no_primeiro_campo
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = RAIZ / "app" / "templates"
BASE_JS = (RAIZ / "app" / "static" / "js" / "base.js").read_text(encoding="utf-8")
ABERTURA = "// Cursor pronto no primeiro campo de um cadastro novo"
AS_CINCO = ["clientes_form.html", "equipamentos_form.html", "fornecedores_form.html", "manutencao_os_form.html", "manutencao_plano_form.html"]
CONTROLE = re.compile(r"<(?:input|select|textarea)\b[^>]*>")
MARCADO = re.compile(r"<(?:input|select|textarea)\b[^>]*\sdata-foco-inicial")                  # o atributo numa tag de campo (o Guia de peças só o cita num texto)


class TestOsModelos(unittest.TestCase):
    def test_so_as_cinco_telas_de_cadastro_levam_o_atributo(self):
        com = sorted(m.name for m in MODELOS.glob("*.html") if MARCADO.search(m.read_text(encoding="utf-8")))
        self.assertEqual(com, AS_CINCO)

    def test_cada_tela_leva_um_so(self):
        for nome in AS_CINCO:
            self.assertEqual(len(MARCADO.findall((MODELOS / nome).read_text(encoding="utf-8"))), 1, nome)

    def test_o_atributo_nao_e_o_autofocus_do_navegador(self):
        for nome in AS_CINCO:
            self.assertNotIn("autofocus", (MODELOS / nome).read_text(encoding="utf-8"), nome)          # autofocus abriria o teclado do celular; o base.js decide

    def test_o_cadastro_que_serve_tambem_para_editar_so_marca_quando_e_novo(self):
        for nome, variavel in (("clientes_form.html", "cliente"), ("fornecedores_form.html", "fornecedor"), ("equipamentos_form.html", "equip")):
            self.assertIn("{% if not " + variavel + " %} data-foco-inicial{% endif %}", (MODELOS / nome).read_text(encoding="utf-8"), nome)

    def test_a_entrada_e_o_resumo_seguem_com_o_foco_que_ja_tinham(self):
        for nome in ("login.html", "resumo_locacao.html"):
            self.assertIn("autofocus", (MODELOS / nome).read_text(encoding="utf-8"), nome)


class TestNaTela(BaseComServidor):
    def _primeiro_controle(self, caminho):
        corpo = self._pedido("GET", caminho).corpo
        self.assertIn('id="conteudo"', corpo, caminho)
        principal = corpo.split('id="conteudo"', 1)[1]
        controles = [c for c in CONTROLE.findall(principal) if 'type="hidden"' not in c]
        self.assertTrue(controles, caminho)
        return corpo, controles[0]

    def test_cada_tela_de_novo_marca_o_primeiro_campo(self):
        for caminho in ("/clientes/novo", "/fornecedores/novo", "/equipamentos/novo", "/manutencao/os/nova", "/manutencao/planos/novo"):
            corpo, primeiro = self._primeiro_controle(caminho)
            self.assertEqual(corpo.count("data-foco-inicial"), 1, caminho)
            self.assertIn("data-foco-inicial", primeiro, f"{caminho}: o campo marcado não é o primeiro da tela ({primeiro[:90]})")

    def test_a_ordem_de_servico_e_o_plano_marcam_a_lista_de_equipamentos(self):
        for caminho in ("/manutencao/os/nova", "/manutencao/planos/novo"):
            _, primeiro = self._primeiro_controle(caminho)
            self.assertTrue(primeiro.startswith("<select"), caminho)
            self.assertIn('id="sel-equip"', primeiro, caminho)

    def test_as_telas_de_editar_nao_marcam_nada(self):
        cliente = self._cliente("Cliente do foco")
        forn = self._sql("INSERT INTO fornecedores (razao_social) VALUES ('Fornecedor do foco') RETURNING id")[0][0]
        equip = self._equipamento("Equipamento do foco")
        plano = self._sql("INSERT INTO manutencao_planos (equipamento_id, nome, intervalo_dias_campo, base_data) VALUES (?, 'Plano do foco', 30, '2026-11-01') RETURNING id", equip)[0][0]
        for caminho in (f"/clientes/{cliente}/editar", f"/fornecedores/{forn}/editar", f"/equipamentos/{equip}/editar", f"/manutencao/planos/{plano}/editar"):
            r = self._pedido("GET", caminho)
            self.assertEqual(r.status, 200, caminho)
            self.assertNotIn("data-foco-inicial", r.corpo, caminho)

    def test_as_outras_telas_nao_marcam_nada(self):
        for caminho in ("/", "/clientes", "/fornecedores", "/equipamentos", "/financeiro", "/financeiro?tab=pagar", "/manutencao", "/config", "/calculadora", "/relatorios"):
            self.assertNotIn("data-foco-inicial", self._pedido("GET", caminho).corpo, caminho)

    def test_o_script_vem_com_a_tela(self):
        self.assertIn('src="/static/js/base.js"', self._pedido("GET", "/clientes/novo").corpo)


DRIVER = r"""
const fs = require('fs');
const bloco = fs.readFileSync(0, 'utf8');
function cenario(o){
  const focos = [], consultas = [];
  const corpo = {};
  const campo = o.semCampo ? null : {disabled: !!o.desligado, hidden: !!o.escondido, focus: function(opcoes){ focos.push(opcoes); document.activeElement = this; }};
  const document = {body: corpo, activeElement: null, querySelector: function(seletor){ consultas.push(seletor); return campo; }};
  if(o.ativo === 'corpo') document.activeElement = corpo;
  if(o.ativo === 'outro') document.activeElement = {tagName: 'INPUT'};
  const window = o.semMatchMedia ? {} : {matchMedia: function(consulta){ consultas.push(consulta); return {matches: !!o.mouse}; }};
  let erro = null;
  try { new Function('document', 'window', bloco)(document, window); } catch (x) { erro = String(x); }
  return {focos: focos, consultas: consultas, erro: erro};
}
const res = {
  comMouse: cenario({mouse: true, ativo: 'corpo'}),
  semFoco: cenario({mouse: true, ativo: 'nenhum'}),
  celular: cenario({mouse: false, ativo: 'corpo'}),
  semMatchMedia: cenario({semMatchMedia: true, ativo: 'corpo'}),
  semCampo: cenario({semCampo: true, mouse: true, ativo: 'corpo'}),
  desligado: cenario({desligado: true, mouse: true, ativo: 'corpo'}),
  escondido: cenario({escondido: true, mouse: true, ativo: 'corpo'}),
  outroComFoco: cenario({mouse: true, ativo: 'outro'}),
};
console.log(JSON.stringify(res));
"""


def _bloco():
    achado = re.search(re.escape(ABERTURA) + r".*?\n\(function\(\)\{(.*?)\n\}\)\(\);", BASE_JS, re.S)
    return achado.group(1) if achado else None


class TestOBlocoNoBaseJs(unittest.TestCase):
    def test_o_bloco_existe_uma_vez(self):
        self.assertEqual(BASE_JS.count(ABERTURA), 1)
        self.assertIsNotNone(_bloco())


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript do foco")
class TestOComportamentoDoScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        saida = subprocess.run(["node", "-e", DRIVER], input=_bloco(), capture_output=True, encoding="utf-8", timeout=60)
        assert saida.returncode == 0, saida.stderr
        cls.r = json.loads(saida.stdout)

    def test_com_mouse_o_primeiro_campo_recebe_o_foco_sem_rolar_a_pagina(self):
        c = self.r["comMouse"]
        self.assertEqual(len(c["focos"]), 1)
        self.assertEqual(c["focos"][0], {"preventScroll": True})
        self.assertIsNone(c["erro"])

    def test_o_script_procura_o_atributo_e_pergunta_por_mouse_e_hover(self):
        consultas = self.r["comMouse"]["consultas"]
        self.assertIn("[data-foco-inicial]", consultas)
        pergunta = [q for q in consultas if "pointer" in q]
        self.assertEqual(len(pergunta), 1)
        self.assertIn("(pointer: fine)", pergunta[0])
        self.assertIn("(hover: hover)", pergunta[0])

    def test_a_pagina_sem_nada_com_foco_tambem_recebe(self):
        self.assertEqual(len(self.r["semFoco"]["focos"]), 1)                              # alguns navegadores deixam activeElement nulo

    def test_no_celular_nao_ha_foco(self):
        self.assertEqual(self.r["celular"]["focos"], [])
        self.assertIsNone(self.r["celular"]["erro"])

    def test_sem_matchmedia_nao_ha_foco_nem_erro(self):
        self.assertEqual(self.r["semMatchMedia"]["focos"], [])
        self.assertIsNone(self.r["semMatchMedia"]["erro"])

    def test_tela_sem_campo_marcado_nao_da_erro(self):
        self.assertEqual(self.r["semCampo"]["focos"], [])
        self.assertIsNone(self.r["semCampo"]["erro"])

    def test_campo_desligado_ou_escondido_nao_recebe_foco(self):
        self.assertEqual(self.r["desligado"]["focos"], [])
        self.assertEqual(self.r["escondido"]["focos"], [])

    def test_quem_ja_esta_com_o_foco_em_outro_campo_nao_perde(self):
        self.assertEqual(self.r["outroComFoco"]["focos"], [])


if __name__ == "__main__":
    unittest.main()
