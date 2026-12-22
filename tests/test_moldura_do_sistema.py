"""Fase 2 da melhoria da interface (22/12/2026): a moldura do sistema.

UI-05 a busca do menu diz o que aceita, as setas andam pelos achados, Enter abre o destacado e o leitor de tela ouve quantos achou;
UI-06 Minha conta e Sair ficam sempre à vista (só o miolo do menu rola) e, no celular, o menu aberto segura a página de trás;
UI-07 no computador o cabeçalho que tem botões acompanha a rolagem.

O tamanho e o lugar das peças (o navegador de mentira não desenha) foram medidos no Edge; aqui se travam as regras que fazem isso.

Rodar com:
    python -m unittest tests.test_moldura_do_sistema
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8740"
CSS = re.sub(r"/\*.*?\*/", "", (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8"), flags=re.S)
BASE = (RAIZ / "app" / "templates" / "base.html").read_text(encoding="utf-8")
ACHADOS = [{"tipo": "Cliente", "titulo": "Ana Souza", "subtitulo": "(19) 99999-0000", "url": "/clientes/1"}, {"tipo": "Contrato", "titulo": "C-10", "subtitulo": "", "url": "/locacoes/7"},
           {"tipo": "Contrato", "titulo": "C-11", "subtitulo": "", "url": "/locacoes/8"}]


@precisa_de_node
class TestSetasDaBusca(BaseComServidor):
    def _rodar(self, cenario, achados=ACHADOS):
        return rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input'), caixa = document.getElementById('busca-global-resultados'), aviso = document.getElementById('busca-global-aviso');
          const estado = () => ({aberta: campo.getAttribute('aria-expanded'), atual: campo.getAttribute('aria-activedescendant'),
            marcados: Array.from(caixa.querySelectorAll('.sidebar-busca-item')).map(a => a.getAttribute('aria-selected') === 'true')});
          nav.digitar(campo, 'ana'); await nav.avancar(300);
        """ + cenario, url=URL + "/clientes", respostas=[("/busca-global.json", achados)])

    def test_o_campo_diz_o_que_aceita(self):
        self.assertIn('placeholder="Cliente, contrato, telefone"', BASE)

    def test_as_setas_andam_e_dao_a_volta(self):
        r = self._rodar("""
          const passos = [estado()];
          for (const t of ['ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp']) { nav.tecla(campo, t); passos.push(estado()); }
          return {passos, foco: document.activeElement === campo};
        """)
        self.assertEqual([p["atual"] for p in r["passos"]], [None, "busca-global-0", "busca-global-1", "busca-global-2", "busca-global-0", "busca-global-2"])
        self.assertEqual(r["passos"][2]["marcados"], [False, True, False])
        self.assertEqual({p["aberta"] for p in r["passos"]}, {"true"})

    def test_a_seta_para_cima_comeca_pelo_ultimo(self):
        self.assertEqual(self._rodar("nav.tecla(campo, 'ArrowUp'); return estado();")["atual"], "busca-global-2")

    def test_enter_abre_o_destacado(self):
        r = self._rodar("nav.tecla(campo, 'ArrowDown'); nav.tecla(campo, 'ArrowDown'); nav.tecla(campo, 'Enter'); return {navegacoes: nav.navegacoes};")
        self.assertEqual(r["navegacoes"], [URL + "/locacoes/7"])

    def test_o_leitor_de_tela_ouve_quantos_achou(self):
        self.assertEqual(self._rodar("return aviso.textContent;"), "3 resultados. Use as setas para escolher.")
        self.assertEqual(self._rodar("return aviso.textContent;", ACHADOS[:1]), "1 resultado. Use as setas para escolher.")
        self.assertEqual(self._rodar("nav.tecla(campo, 'ArrowDown'); return [aviso.textContent, estado().aberta];", []), ["Nada encontrado.", "false"])

    def test_esc_e_tab_fecham_e_limpam_a_marca(self):
        for tecla, valor in (("Escape", ""), ("Tab", "ana")):
            r = self._rodar(f"nav.tecla(campo, 'ArrowDown'); nav.tecla(campo, '{tecla}'); return {{...estado(), valor: campo.value, aviso: aviso.textContent}};")
            self.assertEqual(r, {"aberta": "false", "atual": None, "marcados": [], "valor": valor, "aviso": ""}, tecla)

    def test_resposta_atrasada_nao_reabre_a_lista(self):
        """A pessoa limpou o campo enquanto o servidor respondia: os achados da busca velha não aparecem."""
        r = self._rodar("""
          nav.tecla(campo, 'Escape'); nav.digitar(campo, 'bia');
          const antes = window.fetch; let soltar; window.fetch = () => new Promise(ok => { soltar = () => ok({ok: true, json: () => Promise.resolve([{tipo: 'Cliente', titulo: 'Bia', url: '/clientes/2'}])}); });
          await nav.avancar(300); campo.value = ''; soltar(); await nav.avancar(10); window.fetch = antes;
          return estado();
        """)
        self.assertEqual(r, {"aberta": "false", "atual": None, "marcados": []})


@precisa_de_node
class TestMenuDoCelularSeguraAPagina(BaseComServidor):
    def test_o_menu_aberto_tira_a_pagina_do_alcance_do_tab(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const botao = document.getElementById('sidebar-toggle'), presos = () => ['#conteudo', '.pular-conteudo'].map(s => !!document.querySelector(s).inert);
          const passos = [presos()];
          nav.clicar(botao); passos.push(presos());
          nav.clicar(botao); passos.push(presos());
          nav.clicar(botao); nav.tecla(document.body, 'Escape'); passos.push(presos());
          return passos;
        """, url=URL + "/clientes")
        self.assertEqual(r, [[False, False], [True, True], [False, False], [False, False]])


class TestRegrasDaMoldura(unittest.TestCase):
    def test_a_busca_e_o_sair_ficam_fora_do_miolo_que_rola(self):
        miolo = BASE.index('<div class="nav-itens">')
        self.assertLess(BASE.index('id="busca-global-input"'), miolo)
        self.assertLess(miolo, BASE.index("Dashboard</a>"))
        fim = BASE.index("</div>\n      {% if usuario_logado %}")
        self.assertLess(BASE.index('id="theme-toggle"'), fim)
        self.assertLess(fim, BASE.index(">Sair</button>"))
        self.assertRegex(CSS, r"\n\.nav-itens\{flex:1; min-height:8rem; overflow-y:auto; overscroll-behavior:contain;")

    def test_no_celular_o_menu_cobre_a_tela_e_a_pagina_fica_parada(self):
        celular = CSS[CSS.index("  .sidebar{position:sticky; top:0; z-index:20;"):]
        celular = celular[:celular.index("\n}")]
        self.assertIn("html:has(.sidebar.open){overflow:hidden;}", celular)
        self.assertIn('.nav-link, .sidebar-busca input[type="search"]{min-height:var(--h-controle);}', celular)
        self.assertIn("height:calc(100dvh - 100% - 1px);", celular)

    def test_o_cabecalho_so_e_fixo_no_computador_e_quando_tem_botao(self):
        inicio = CSS.index("@media screen and (min-width:901px) and (min-height:600px){")
        bloco = CSS[inicio:CSS.index("\n}", inicio)]
        self.assertIn(".page-head:has(> .page-actions){", bloco)
        self.assertIn("position:sticky; top:0;", bloco)
        self.assertIn("html:has(.page-head > .page-actions):not(:has(.page-head :focus, .sidebar :focus)){scroll-padding-top:14rem;}", bloco, "o campo em foco não pode parar atrás do cabeçalho")
        self.assertEqual(len(re.findall(r"\.page-head[^{]*\{[^}]*position:sticky", CSS)), 1)


if __name__ == "__main__":
    unittest.main()
