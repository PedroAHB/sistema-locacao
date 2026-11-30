"""VEL-01 da análise do frontend de 16/11/2026: o Novo relatório não "pula" ao abrir.

Medido: o Novo relatório (e o Editar) tinha um salto de layout de 0,174 ao abrir (o limite considerado bom é 0,1); nas outras 194 medições o salto foi 0. Causa: o servidor entregava a tela sempre no
estado "devolução" (blocos escondidos, tabela sem as colunas de remessa e de troca) e o script (`relatorio-novo.js`, `atualizarBlocos`) reorganizava tudo depois de a tela aparecer. Como o primeiro
tipo da lista é a Remessa, abrir o Novo relatório sem escolher o tipo já fazia a tabela descer 85 px; a Troca mudava a largura das colunas; a Assistência técnica abria 450 px de blocos embaixo.

Agora o servidor entrega a tela já no estado do tipo escolhido (o do link `?tipo=...`, o do relatório que se corrige, ou a Remessa), com as mesmas regras que o script usa:
- Remessa: o término previsto aparece, o Responsável ocupa a linha toda, a tabela leva `tipo-remessa`, o bloco dos equipamentos novos aparece e a caixa "voltou com defeito" some;
- Troca parcial e total: o bloco do motivo aparece e a tabela leva `tipo-troca` (as colunas do substituto e dos patrimônios);
- Assistência técnica: o bloco do problema e o bloco da assistência aparecem (o rótulo vira "Problema identificado");
- Devolução total e parcial: nada disso aparece.
O script continua rodando ao abrir (o navegador devolve o tipo que estava marcado quando se volta para a tela) e quando o tipo muda: aí ele só repete a regra.

Os testes abrem a tela de verdade em cada tipo (novo e editar), conferem o estado que o servidor entrega contra a regra escrita aqui e contra o que o próprio `atualizarBlocos` faz (rodado no Node com um
"navegador de mentira"; sem Node essa parte é pulada), para as duas regras não se afastarem. A medida em pixels (a posição de cada elemento antes e depois do script, nos 6 tipos e em 4 relatórios
corrigidos) foi feita à parte, no navegador.

Fora do que este teste cobre: a tabela de valor calculado (que o script monta ao abrir, bem abaixo da primeira tela) continua crescendo quando o cálculo chega.

Rodar com:
    python -m unittest tests.test_relatorio_sem_pulo
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
TIPOS = ["remessa", "devolucao_total", "devolucao_parcial", "troca_parcial", "troca_total", "assistencia_tecnica"]

# a regra, escrita à mão: o que cada tipo mostra
SEM_NADA = {"termino": False, "novos": False, "motivo": False, "assistencia": False, "com_defeito": True, "responsavel_largo": False, "tabela": [], "rotulo_motivo": "Motivo da troca"}
ESPERADO = {
    "remessa": {**SEM_NADA, "termino": True, "novos": True, "com_defeito": False, "responsavel_largo": True, "tabela": ["tipo-remessa"]},
    "devolucao_total": dict(SEM_NADA),
    "devolucao_parcial": dict(SEM_NADA),
    "troca_parcial": {**SEM_NADA, "motivo": True, "tabela": ["tipo-troca"]},
    "troca_total": {**SEM_NADA, "motivo": True, "tabela": ["tipo-troca"]},
    "assistencia_tecnica": {**SEM_NADA, "motivo": True, "assistencia": True, "rotulo_motivo": "Problema identificado"},
}


def _visivel(atributos):
    return "display:none" not in re.sub(r"\s+", "", atributos.get("style") or "").lower()


class _Leitor(HTMLParser):
    """Guarda os atributos dos elementos com id e o texto do rótulo do motivo."""

    def __init__(self):
        super().__init__()
        self.por_id = {}
        self._rotulo = None
        self.texto_do_rotulo = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.por_id[a["id"]] = a
            if a["id"] == "label-motivo":
                self._rotulo = tag

    def handle_endtag(self, tag):
        if self._rotulo == tag:
            self._rotulo = None

    def handle_data(self, dados):
        if self._rotulo:
            self.texto_do_rotulo += dados


def estado_do_html(corpo):
    """O estado que o servidor entregou aos blocos que o tipo liga e desliga."""
    leitor = _Leitor()
    leitor.feed(corpo)
    e = leitor.por_id
    classes_da_tabela = (e["tabela-itens"].get("class") or "").split()
    return {"termino": _visivel(e["campo-termino-previsto"]), "novos": _visivel(e["bloco-remessa-novos"]), "motivo": _visivel(e["bloco-motivo"]),
            "assistencia": _visivel(e["bloco-assistencia"]), "com_defeito": _visivel(e["campo-com-defeito"]),
            "responsavel_largo": "span-2" in (e["campo-responsavel"].get("class") or "").split(),
            "tabela": sorted(c for c in classes_da_tabela if c in ("tipo-remessa", "tipo-troca")), "rotulo_motivo": leitor.texto_do_rotulo.strip()}


class TestOServidorEntregaOEstadoDoTipo(BaseComServidor):
    def _montar(self):
        """Um contrato com 2 itens e um relatório de cada tipo que dá para corrigir: {tipo: id do relatório}."""
        guardado = getattr(type(self), "_montado", None)
        if guardado:
            return guardado
        cliente = self._cliente("Cliente do relatório")
        e1, e2, e3 = self._equipamento("Cavalete A"), self._equipamento("Roçadeira B"), self._equipamento("Escora C")
        resposta, loc = self._gerar(cliente, [(e1, 10, "mes"), (e2, 4, "mes"), (e3, 6, "mes")])
        assert loc, resposta.local
        itens = [r[0] for r in self._sql("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)]
        self._relatorio(loc, "devolucao_parcial", "RD-1", "2026-10-05T09:00", [(itens[0], 2)])
        self._relatorio(loc, "troca_parcial", "RT-1", "2026-10-06T09:00", [(itens[1], 1, "", e3)], motivo="Quebrou o eixo")
        self._relatorio(loc, "assistencia_tecnica", "RA-1", "2026-10-07T09:00", [(itens[2], 1)], motivo="Barulho", causa_provavel="Rolamento", servico_realizado="Troca", resultado="ok")
        self._relatorio(loc, "remessa", "RR-1", "2026-10-08T09:00", [(itens[0], 1, "mes")])
        ids = {t: i for i, t in self._sql("SELECT id, tipo FROM relatorios_devolucao WHERE locacao_id=?", loc)}
        assert set(ids) == {"devolucao_parcial", "troca_parcial", "assistencia_tecnica", "remessa"}, ids
        type(self)._montado = {"loc": loc, "relatorios": ids}
        return type(self)._montado

    def _pagina(self, caminho):
        r = self._pedido("GET", caminho)
        self.assertEqual(r.status, 200, caminho)
        return r.corpo

    def test_cada_tipo_do_link_chega_no_estado_certo(self):
        loc = self._montar()["loc"]
        for tipo in TIPOS:
            self.assertEqual(estado_do_html(self._pagina(f"/locacoes/{loc}/relatorio/novo?tipo={tipo}")), ESPERADO[tipo], tipo)

    def test_sem_tipo_no_link_abre_na_remessa_ja_no_estado_da_remessa(self):
        loc = self._montar()["loc"]
        self.assertEqual(estado_do_html(self._pagina(f"/locacoes/{loc}/relatorio/novo")), ESPERADO["remessa"])
        self.assertEqual(estado_do_html(self._pagina(f"/locacoes/{loc}/relatorio/novo?tipo=inexistente")), ESPERADO["remessa"])

    def test_corrigir_um_relatorio_chega_no_estado_do_tipo_dele(self):
        dados = self._montar()
        for tipo, rid in dados["relatorios"].items():
            self.assertEqual(estado_do_html(self._pagina(f"/locacoes/{dados['loc']}/relatorio/{rid}/editar")), ESPERADO[tipo], tipo)

    def test_o_script_continua_rodando_ao_abrir_e_quando_o_tipo_muda(self):
        self.assertIn("selTipo.addEventListener('change', function(){\n  atualizarBlocos();", JS.replace("\r\n", "\n"))
        self.assertRegex(JS, r"\n\}\);\r?\natualizarBlocos\(\);\r?\n")                                           # ao abrir: o navegador pode devolver outro tipo ao voltar para a tela
        self.assertRegex(JS, r"'locacao:restaurado', function\(\)\{\r?\n  atualizarBlocos\(\);")           # e quando o digitado é restaurado depois de um erro

DRIVER = r"""
const fs = require('fs');
const dados = JSON.parse(fs.readFileSync(0, 'utf8'));
function elemento(){ const classes = new Set(); return {style: {display: 'inicial'}, textContent: '', hidden: false, _classes: classes, classList: {toggle: function(c, ligado){ if(ligado) classes.add(c); else classes.delete(c); }}}; }
const nomes = ['selTipo', 'tabelaItens', 'campoTermino', 'campoResponsavel', 'blocoRemessaNovos', 'blocoMotivo', 'campoComDefeito', 'blocoAssistencia', 'labelMotivo', 'hintValorPago'];
const res = {};
dados.tipos.forEach(function(tipo){
  const e = {}; nomes.forEach(function(n){ e[n] = elemento(); }); e.selTipo.value = tipo;
  const ajudas = dados.tipos.map(function(t){ return {dataset: {ajudaTipo: t}, hidden: true}; });
  const documento = {querySelectorAll: function(seletor){ return seletor === '[data-ajuda-tipo]' ? ajudas : []; }};
  const f = new Function(...nomes, 'document', dados.hints + '\n' + dados.funcao + '\nreturn atualizarBlocos;')(...nomes.map(function(n){ return e[n]; }), documento);
  f();
  const visivel = function(el){ return el.style.display !== 'none'; };
  res[tipo] = {termino: visivel(e.campoTermino), novos: visivel(e.blocoRemessaNovos), motivo: visivel(e.blocoMotivo), assistencia: visivel(e.blocoAssistencia), com_defeito: visivel(e.campoComDefeito),
               responsavel_largo: e.campoResponsavel._classes.has('span-2'), tabela: ['tipo-remessa', 'tipo-troca'].filter(function(c){ return e.tabelaItens._classes.has(c); }), rotulo_motivo: e.labelMotivo.textContent,
               ajudas_a_mostra: ajudas.filter(function(a){ return !a.hidden; }).map(function(a){ return a.dataset.ajudaTipo; })};
});
console.log(JSON.stringify(res));
"""


def _funcao_e_dicas():
    funcao = re.search(r"function atualizarBlocos\(\)\{.*?\n\}\r?\n", JS, re.S)
    dicas = re.search(r"const HINTS_VALOR_PAGO = \{.*?\n\};", JS, re.S)
    return (funcao.group(0), dicas.group(0)) if funcao and dicas else (None, None)


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript do relatório")
class TestOScriptEOServidorConcordam(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        funcao, dicas = _funcao_e_dicas()
        assert funcao, "não achei atualizarBlocos no relatorio-novo.js"
        saida = subprocess.run(["node", "-e", DRIVER], input=json.dumps({"funcao": funcao, "hints": dicas, "tipos": TIPOS}), capture_output=True, encoding="utf-8", timeout=60)
        assert saida.returncode == 0, saida.stderr
        cls.js = json.loads(saida.stdout)

    def test_o_script_faz_o_que_a_regra_escrita_aqui_diz(self):
        for tipo in TIPOS:
            visto = {k: v for k, v in self.js[tipo].items() if k != "ajudas_a_mostra"}
            self.assertEqual(visto, ESPERADO[tipo], tipo)

    def test_o_script_mostra_so_a_frase_de_ajuda_do_tipo(self):
        for tipo in TIPOS:
            self.assertEqual(self.js[tipo]["ajudas_a_mostra"], [tipo], tipo)

    def test_servidor_e_script_concordam_nos_seis_tipos(self):
        cliente = self._cliente("Cliente do script")
        resposta, loc = self._gerar(cliente, [(self._equipamento("Cavalete S"), 3, "mes")])
        self.assertTrue(loc, resposta.local)
        for tipo in TIPOS:
            corpo = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo?tipo={tipo}").corpo
            self.assertEqual(estado_do_html(corpo), {k: v for k, v in self.js[tipo].items() if k != "ajudas_a_mostra"}, tipo)


if __name__ == "__main__":
    unittest.main()
