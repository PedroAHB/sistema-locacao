"""Testes: o CPF/CNPJ repetido é avisado ANTES de salvar o cliente (MEL-10 da revisão geral das telas de 10/11/2026).

O defeito: o cadastro era gravado e só depois vinha a faixa "Cliente cadastrado. Atenção: já existe um cadastro ativo com o mesmo CPF/CNPJ". O duplicado já tinha sido feito.

A regra:
  - o servidor responde, em /clientes/documento-repetido.json, se já existe OUTRO cliente ATIVO com aquele CPF/CNPJ (só os dígitos contam: com ou sem pontos é o mesmo documento),
    e diz quem é (nome e número do cadastro) para a tela poder mostrar o link;
  - na tela Novo cliente e na Editar cliente, o campo CPF/CNPJ consulta isso quando é digitado, mostra um aviso amarelo com o link do cadastro que já existe e, ao salvar, pergunta
    "Cadastrar mesmo assim?" (na edição, só quando o documento foi mudado: um cliente antigo com documento repetido não pergunta a cada correção de outro campo);
  - salvar continua possível (homônimos legítimos existem) e o aviso de depois de salvar continua como rede de proteção (para quem não usa o JavaScript);
  - cliente inativo, o próprio cadastro (na edição) e documento em branco ou curto demais não contam como repetido.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_documento_repetido_antes_de_salvar
"""
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import app.database as database_mod
from app.utils import cadastro_com_mesmo_documento, cliente_com_mesmo_documento
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "app" / "static" / "js" / "clientes-form.js").read_text(encoding="utf-8")


class TestAFuncao(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(Path(database_mod.SCHEMA_PATH).read_text(encoding="utf-8"))
        self.existente = self.conn.execute("INSERT INTO clientes (nome, cpf_cnpj, ativo) VALUES ('Fulano de Tal', '123.456.789-01', 1)").lastrowid

    def test_devolve_o_numero_e_o_nome_de_quem_ja_tem_o_documento(self):
        self.assertEqual(cadastro_com_mesmo_documento(self.conn, "12345678901"), {"id": self.existente, "nome": "Fulano de Tal"})

    def test_a_funcao_antiga_continua_devolvendo_so_o_nome(self):
        self.assertEqual(cliente_com_mesmo_documento(self.conn, "123.456.789-01"), "Fulano de Tal")

    def test_inativo_proprio_cadastro_e_documento_vazio_nao_contam(self):
        self.assertIsNone(cadastro_com_mesmo_documento(self.conn, "12345678901", excluir_id=self.existente))
        self.assertIsNone(cadastro_com_mesmo_documento(self.conn, ""))
        self.assertIsNone(cadastro_com_mesmo_documento(self.conn, None))
        self.conn.execute("UPDATE clientes SET ativo=0 WHERE id=?", (self.existente,))
        self.assertIsNone(cadastro_com_mesmo_documento(self.conn, "12345678901"))


class TestAConsulta(BaseComServidor):
    def _cliente_com_documento(self, documento, ativo=1, nome=None):
        nome = nome or f"Dono do documento {self._n()}"
        cid = self._sql("INSERT INTO clientes (nome, cpf_cnpj, ativo, origem) VALUES (?, ?, ?, 'sistema') RETURNING id", nome, documento, ativo)[0][0]
        return cid, nome

    def _consulta(self, documento, excluir=""):
        caminho = "/clientes/documento-repetido.json?cpf_cnpj=" + documento.replace(" ", "%20") + (f"&excluir={excluir}" if excluir != "" else "")
        r = self._pedido("GET", caminho)
        self.assertEqual(r.status, 200, caminho)
        return json.loads(r.corpo)

    def test_documento_de_outro_cliente_ativo_e_apontado_com_nome_e_numero(self):
        cid, nome = self._cliente_com_documento("529.982.247-25")
        achado = self._consulta("52998224725")                                     # sem pontos é o mesmo documento
        self.assertEqual(achado, {"repetido": True, "id": cid, "nome": nome})
        self.assertEqual(self._consulta("529.982.247-25")["id"], cid)

    def test_documento_que_ninguem_tem_nao_acusa_nada(self):
        self.assertEqual(self._consulta("11144477735"), {"repetido": False})

    def test_documento_em_branco_ou_so_letras_nao_acusa_nada(self):
        self.assertEqual(self._consulta(""), {"repetido": False})
        self.assertEqual(self._consulta("abc"), {"repetido": False})

    def test_cliente_inativo_nao_conta(self):
        self._cliente_com_documento("390.533.447-00", ativo=0)
        self.assertEqual(self._consulta("39053344700"), {"repetido": False})

    def test_na_edicao_o_proprio_cadastro_nao_conta_mas_outro_com_o_mesmo_documento_sim(self):
        cid, _nome = self._cliente_com_documento("168.995.350-00")
        self.assertEqual(self._consulta("16899535000", excluir=cid), {"repetido": False})
        outro, nome_outro = self._cliente_com_documento("168.995.350-00")
        achado = self._consulta("16899535000", excluir=cid)
        self.assertEqual(achado, {"repetido": True, "id": outro, "nome": nome_outro})

    def test_excluir_que_nao_e_numero_e_ignorado_sem_erro(self):
        cid, nome = self._cliente_com_documento("935.411.347-81")
        self.assertEqual(self._consulta("93541134781", excluir="x")["nome"], nome)

    def test_excluir_enorme_ou_com_digito_estranho_nao_derruba_a_consulta(self):
        cid, nome = self._cliente_com_documento("259.370.610-80")
        for lixo in ("99999999999999999999999", "%C2%B2", "-1", "1.5", "%20"):
            r = self._pedido("GET", f"/clientes/documento-repetido.json?cpf_cnpj=25937061080&excluir={lixo}")
            self.assertEqual(r.status, 200, lixo)
            self.assertEqual(json.loads(r.corpo)["nome"], nome, lixo)

    def test_o_aviso_escondido_de_verdade_o_hidden_vence_o_flex_do_flash(self):
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".flash[hidden]{display:none;}", css)
        self.assertIn(".field>.flash{margin-bottom:0;}", css)

    def test_nome_com_sinais_de_html_volta_como_dado_nunca_como_pagina(self):
        _cid, _ = self._cliente_com_documento("862.883.667-87", nome='Fulano <script>alert(1)</script> & "Cia"')
        r = self._pedido("GET", "/clientes/documento-repetido.json?cpf_cnpj=86288366787")
        self.assertIn("application/json", r.cabecalhos.get("content-type", ""))
        self.assertEqual(json.loads(r.corpo)["nome"], 'Fulano <script>alert(1)</script> & "Cia"')

    def test_a_rota_nova_nao_atrapalha_a_ficha_do_cliente(self):
        cid, nome = self._cliente_com_documento("713.425.710-71")
        self.assertIn(nome, self._pedido("GET", f"/clientes/{cid}").corpo)

    def test_sem_entrar_no_sistema_a_consulta_nao_responde(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/clientes/documento-repetido.json?cpf_cnpj=52998224725")
            r = conn.getresponse()
            self.assertIn(r.status, (302, 303, 401, 403))
            self.assertNotIn(b'"repetido"', r.read())
        finally:
            conn.close()

    def test_salvar_com_documento_repetido_continua_possivel_e_avisa_depois(self):
        """A rede de proteção do servidor não mudou: grava (homônimo legítimo existe) e põe o aviso na tela de depois."""
        _cid, nome = self._cliente_com_documento("453.178.287-90")
        r = self._pedido("POST", "/clientes/novo", {"nome": f"Outro {self._n()}", "tipo_pessoa": "PF", "cpf_cnpj": "453.178.287-90", "endereco": "Rua A, 10", "telefone": "", "apelido": ""})
        self.assertEqual(r.tipo, "warning", r.msg)
        self.assertIn("já existe um cadastro ativo com o mesmo CPF/CNPJ", r.msg)
        self.assertIn(nome, r.msg)


class TestATela(BaseComServidor):
    def test_o_novo_cliente_tem_o_lugar_do_aviso_embaixo_do_campo_e_carrega_o_javascript(self):
        pagina = self._pedido("GET", "/clientes/novo").corpo
        campo = re.search(r'<input id="campo-cpf-cnpj"[^>]*>', pagina)
        self.assertIsNotNone(campo, "o campo CPF/CNPJ não foi achado")
        self.assertIn('aria-describedby="aviso-documento-repetido"', campo.group(0))
        self.assertRegex(pagina, r'<div class="flash warning" id="aviso-documento-repetido"[^>]*\bhidden\b')
        self.assertIn('role="status"', re.search(r'<div class="flash warning" id="aviso-documento-repetido"[^>]*>', pagina).group(0))
        self.assertIn('/static/js/clientes-form.js', pagina)
        self.assertNotIn("data-excluir-id", pagina)                                # cadastro novo: ninguém para ignorar

    def test_o_editar_cliente_diz_qual_e_o_proprio_cadastro_para_a_consulta_ignorar(self):
        cid = self._cliente()
        pagina = self._pedido("GET", f"/clientes/{cid}/editar").corpo
        self.assertIn(f'data-excluir-id="{cid}"', pagina)
        self.assertIn('id="aviso-documento-repetido"', pagina)

    def test_o_aviso_comeca_escondido_e_nao_aparece_sozinho_numa_pagina_de_cliente_antigo(self):
        cid = self._cliente()
        self._sql("UPDATE clientes SET cpf_cnpj='529.982.247-25' WHERE id=?", cid)
        self._sql("INSERT INTO clientes (nome, cpf_cnpj, origem) VALUES ('Repetido antigo', '529.982.247-25', 'sistema')")
        pagina = self._pedido("GET", f"/clientes/{cid}/editar").corpo
        self.assertRegex(pagina, r'id="aviso-documento-repetido"[^>]*\bhidden\b')

    def test_o_javascript_consulta_a_rota_e_pergunta_antes_de_enviar(self):
        self.assertIn("/clientes/documento-repetido.json?cpf_cnpj=", JS)
        self.assertIn("Já existe um cliente ativo com este CPF/CNPJ", JS)
        self.assertIn("perguntar(", JS)
        self.assertIn("excluirId", JS)                                             # data-excluir-id

    def test_o_javascript_so_pergunta_na_edicao_quando_o_documento_mudou(self):
        self.assertIn("defaultValue", JS)

    def test_o_javascript_monta_o_aviso_sem_innerhtml(self):
        """O nome do cliente vem do banco e pode ter sinais de HTML: entra como texto e o link é montado pela página."""
        self.assertNotIn("innerHTML", JS)
        self.assertIn("textContent", JS)
        self.assertIn("createElement('a')", JS)

    def test_o_link_do_aviso_leva_ao_cadastro_que_ja_existe(self):
        self.assertIn("'/clientes/' + ", JS)


DRIVER = r"""
const fs = require('fs'), vm = require('vm');
const fonte = fs.readFileSync(process.argv[1], 'utf8');
const esperar = ms => new Promise(r => setTimeout(r, ms));
const resposta = obj => Promise.resolve({ok: true, json: () => Promise.resolve(obj)});
const repetido = (id, nome) => resposta({repetido: true, id: id, nome: nome});

function elemento(tag){
  return {tag: tag, children: [], style: {}, _txt: '', hidden: false, listeners: {}, usouInnerHTML: false, dataset: {},
    addEventListener(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
    appendChild(c){ this.children.push(c); return c; },
    set textContent(v){ this._txt = String(v); this.children = []; },
    get textContent(){ return this._txt + this.children.map(c => c.textContent).join(''); },
    set innerHTML(v){ this.usouInnerHTML = true; }, get innerHTML(){ return ''; }};
}
function achar(el, tag){
  if(el.tag === tag) return el;
  for(const c of el.children){ const x = achar(c, tag); if(x) return x; }
  return null;
}
function usouInnerHTML(el){ return el.usouInnerHTML || el.children.some(usouInnerHTML); }
function disparar(el, tipo, extra){
  const ev = Object.assign({defaultPrevented: false, preventDefault(){ this.defaultPrevented = true; }}, extra);
  (el.listeners[tipo] || []).forEach(f => f(ev));
  return ev;
}
function montar(o){
  const campo = elemento('input'); campo.value = o.valor || ''; campo.defaultValue = campo.value;
  if(o.excluirId) campo.dataset.excluirId = String(o.excluirId);
  const aviso = elemento('div'); aviso.hidden = true;
  const form = elemento('form'); campo.form = form; form.enviado = 0;
  form.requestSubmit = function(){ const ev = disparar(form, 'submit', {}); if(!ev.defaultPrevented) form.enviado++; };
  const m = {campo, aviso, form, chamadas: [], confirmas: []};
  const fetchFalso = function(url){ m.chamadas.push(url); return o.fetch(url, m.chamadas.length); };
  const ctx = {
    document: {getElementById: id => ({'campo-cpf-cnpj': campo, 'aviso-documento-repetido': aviso})[id] || null,
               createElement: elemento, createTextNode: t => ({textContent: t, children: []})},
    window: {fetch: fetchFalso}, fetch: fetchFalso,
    perguntar: function(msg){ m.confirmas.push(msg); return Promise.resolve(o.confirmar !== false); },
    setTimeout: setTimeout, clearTimeout: clearTimeout, Promise: Promise, encodeURIComponent: encodeURIComponent, console: console};
  vm.runInNewContext(fonte, ctx);
  return m;
}
async function digitar(m, valor){ m.campo.value = valor; disparar(m.campo, 'change', {}); await esperar(60); }
function foto(m){ const a = achar(m.aviso, 'a'); return {oculto: m.aviso.hidden, texto: m.aviso.textContent, href: a ? a.href : null, alvo: a ? a.target : null, innerHTML: usouInnerHTML(m.aviso)}; }

(async () => {
  const res = {};
  // A: cadastro novo, documento de outro cliente; só consulta depois de a pessoa parar de digitar
  let m = montar({fetch: () => repetido(12, 'Maria <b>x</b> & Cia')});
  m.campo.value = '529.982.247-25'; disparar(m.campo, 'input', {});
  res.A_logo = {chamadas: m.chamadas.length, oculto: m.aviso.hidden};
  await esperar(700);
  res.A_depois = Object.assign({chamadas: m.chamadas.slice()}, foto(m));
  // B: a pessoa responde "não" à pergunta ao salvar
  m = montar({fetch: () => repetido(12, 'Maria'), confirmar: false});
  await digitar(m, '529.982.247-25');
  let ev = disparar(m.form, 'submit', {submitter: {}});
  await esperar(20);
  res.B = {impedido: ev.defaultPrevented, perguntas: m.confirmas.slice(), avisoVisivel: !m.aviso.hidden};
  // C: a pessoa responde "sim": o envio segue
  m = montar({fetch: () => repetido(12, 'Maria'), confirmar: true});
  await digitar(m, '529.982.247-25');
  ev = disparar(m.form, 'submit', {submitter: {}});
  await esperar(20);
  res.C = {segurou: ev.defaultPrevented, enviado: m.form.enviado, perguntas: m.confirmas.length};
  // D: edição de cadastro antigo com documento repetido, documento não mexido: não consulta nem pergunta
  m = montar({valor: '390.533.447-00', excluirId: 7, fetch: () => repetido(4, 'Outro'), confirmar: false});
  ev = disparar(m.form, 'submit', {submitter: {}});
  res.D = {impedido: ev.defaultPrevented, perguntas: m.confirmas.length, chamadas: m.chamadas.length, avisoOculto: m.aviso.hidden};
  // E: edição, documento trocado pelo de outro cliente: a consulta leva o número do próprio cadastro e a pergunta diz "Salvar"
  m = montar({valor: '390.533.447-00', excluirId: 7, fetch: () => repetido(2, 'Jorge'), confirmar: false});
  await digitar(m, '111.444.777-35');
  ev = disparar(m.form, 'submit', {submitter: {}});
  await esperar(20);
  res.E = {url: m.chamadas[0], impedido: ev.defaultPrevented, pergunta: m.confirmas[0], href: foto(m).href};
  // E2: a edição volta ao documento que o cadastro já tinha: o aviso some
  await digitar(m, '390.533.447-00');
  res.E2 = {oculto: m.aviso.hidden};
  // F: digitou e clicou direto em Salvar (a resposta ainda não chegou), pessoa diz "sim" -> segura, pergunta, envia
  m = montar({fetch: () => repetido(12, 'Maria'), confirmar: true});
  m.campo.value = '529.982.247-25'; disparar(m.campo, 'input', {});
  ev = disparar(m.form, 'submit', {submitter: {}});
  res.F_logo = {impedido: ev.defaultPrevented, enviado: m.form.enviado};
  await esperar(150);
  res.F_depois = {enviado: m.form.enviado, perguntas: m.confirmas.length};
  // F2: o mesmo, mas diz "não": não envia e o aviso fica à vista
  m = montar({fetch: () => repetido(12, 'Maria'), confirmar: false});
  m.campo.value = '529.982.247-25'; disparar(m.campo, 'input', {});
  disparar(m.form, 'submit', {submitter: {}});
  await esperar(150);
  res.F2 = {enviado: m.form.enviado, perguntas: m.confirmas.length, avisoVisivel: !m.aviso.hidden};
  // G: documento que ninguém tem: sem aviso, sem pergunta, o envio segue direto
  m = montar({fetch: () => resposta({repetido: false}), confirmar: false});
  await digitar(m, '111.444.777-35');
  ev = disparar(m.form, 'submit', {submitter: {}});
  res.G = {oculto: m.aviso.hidden, impedido: ev.defaultPrevented, perguntas: m.confirmas.length};
  // H: a consulta falhou (rede, servidor): nada de aviso e o envio NÃO fica preso
  m = montar({fetch: () => Promise.reject(new Error('sem rede')), confirmar: false});
  m.campo.value = '529.982.247-25'; disparar(m.campo, 'input', {});
  ev = disparar(m.form, 'submit', {submitter: {}});
  await esperar(150);
  res.H = {impedidoNoInicio: ev.defaultPrevented, enviado: m.form.enviado, perguntas: m.confirmas.length, oculto: m.aviso.hidden};
  // I: campo em branco ou só letras: nem consulta
  m = montar({fetch: () => repetido(1, 'x')});
  await digitar(m, ''); await digitar(m, 'abc');
  res.I = {chamadas: m.chamadas.length, oculto: m.aviso.hidden};
  // J: a resposta de um documento antigo chega depois de a pessoa digitar outro: não aparece
  const respostas = [];
  m = montar({fetch: (url, n) => n === 1 ? new Promise(r => respostas.push(r)) : repetido(2, 'Segundo')});
  m.campo.value = '111.444.777-35'; disparar(m.campo, 'change', {});
  await esperar(30);
  await digitar(m, '529.982.247-25');
  respostas[0]({ok: true, json: () => Promise.resolve({repetido: true, id: 1, nome: 'Primeiro'})});
  await esperar(60);
  res.J = {texto: m.aviso.textContent, oculto: m.aviso.hidden};
  // K: cada tecla refaz a espera: três teclas seguidas viram uma consulta só
  m = montar({fetch: () => repetido(3, 'Terceiro')});
  for(const v of ['5', '52', '529']){ m.campo.value = v; disparar(m.campo, 'input', {}); await esperar(100); }
  await esperar(700);
  res.K = {chamadas: m.chamadas.length};
  console.log(JSON.stringify(res));
})();
"""


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript do aviso")
class TestOJavaScriptDoAviso(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-e", DRIVER, str(RAIZ / "app" / "static" / "js" / "clientes-form.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            raise AssertionError(f"o JavaScript quebrou ao rodar:\n{r.stderr[-1500:]}")
        cls.r = json.loads(r.stdout)

    def test_so_consulta_depois_que_a_pessoa_para_de_digitar_e_mostra_quem_ja_tem_o_documento(self):
        r = self.r
        self.assertEqual(r["A_logo"], {"chamadas": 0, "oculto": True})
        self.assertEqual(len(r["A_depois"]["chamadas"]), 1)
        self.assertIn("/clientes/documento-repetido.json?cpf_cnpj=529.982.247-25", r["A_depois"]["chamadas"][0])
        self.assertNotIn("excluir", r["A_depois"]["chamadas"][0])                     # cadastro novo: ninguém a ignorar
        self.assertFalse(r["A_depois"]["oculto"])
        self.assertIn("Maria <b>x</b> & Cia", r["A_depois"]["texto"])                 # o nome entra como texto, com os sinais como vieram
        self.assertFalse(r["A_depois"]["innerHTML"])
        self.assertEqual(r["A_depois"]["href"], "/clientes/12")
        self.assertEqual(r["A_depois"]["alvo"], "_blank")                              # outra aba: o que foi digitado não se perde

    def test_ao_salvar_um_documento_repetido_pergunta_e_o_nao_segura_o_envio(self):
        self.assertTrue(self.r["B"]["impedido"])
        self.assertEqual(self.r["B"]["perguntas"], ["Já existe um cliente ativo com este CPF/CNPJ: Maria.\n\nCadastrar mesmo assim?"])
        self.assertTrue(self.r["B"]["avisoVisivel"])

    def test_o_sim_deixa_o_envio_seguir(self):
        self.assertEqual(self.r["C"], {"segurou": True, "enviado": 1, "perguntas": 1})                # segura o envio, pergunta uma vez só e envia uma vez só

    def test_na_edicao_sem_mexer_no_documento_nao_consulta_nem_pergunta(self):
        self.assertEqual(self.r["D"], {"impedido": False, "perguntas": 0, "chamadas": 0, "avisoOculto": True})

    def test_na_edicao_com_o_documento_trocado_a_consulta_leva_o_proprio_numero_e_a_pergunta_diz_salvar(self):
        self.assertIn("&excluir=7", self.r["E"]["url"])
        self.assertTrue(self.r["E"]["impedido"])
        self.assertTrue(self.r["E"]["pergunta"].endswith("Salvar mesmo assim?"))
        self.assertEqual(self.r["E"]["href"], "/clientes/2")
        self.assertTrue(self.r["E2"]["oculto"])                                       # voltou ao documento de antes: o aviso some

    def test_clicar_em_salvar_antes_da_resposta_segura_pergunta_e_envia_so_com_o_sim(self):
        self.assertEqual(self.r["F_logo"], {"impedido": True, "enviado": 0})
        self.assertEqual(self.r["F_depois"], {"enviado": 1, "perguntas": 1})
        self.assertEqual(self.r["F2"], {"enviado": 0, "perguntas": 1, "avisoVisivel": True})

    def test_documento_que_ninguem_tem_segue_direto(self):
        self.assertEqual(self.r["G"], {"oculto": True, "impedido": False, "perguntas": 0})

    def test_se_a_consulta_falha_nao_prende_o_envio(self):
        self.assertEqual(self.r["H"], {"impedidoNoInicio": True, "enviado": 1, "perguntas": 0, "oculto": True})

    def test_campo_em_branco_ou_so_letras_nem_consulta(self):
        self.assertEqual(self.r["I"], {"chamadas": 0, "oculto": True})

    def test_resposta_velha_nao_aparece_depois_de_a_pessoa_digitar_outro_documento(self):
        self.assertIn("Segundo", self.r["J"]["texto"])
        self.assertNotIn("Primeiro", self.r["J"]["texto"])

    def test_varias_teclas_seguidas_viram_uma_consulta_so(self):
        self.assertEqual(self.r["K"]["chamadas"], 1)


if __name__ == "__main__":
    unittest.main()
