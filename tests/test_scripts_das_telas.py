"""COD-04 da análise do frontend de 16/11/2026: o que os scripts das telas FAZEM depois de a tela abrir.

12 dos 27 scripts não tinham teste nenhum; os 198 endereços abriam sem erro no console, mas ninguém conferia o clique. Aqui o teste pega o HTML de verdade de cada tela (montado pelo servidor, com
os dados), roda nele os .js que ela carrega, no "navegador de mentira" (tests/ajuda_navegador.js, sem Node o teste é pulado) e conduz uma pessoa de mentira: clica, digita, escolhe, aperta
Esc. Os 15 comportamentos da análise:

 1. adicionar e tirar item no Novo contrato          6. confirmação antes de excluir                11. aviso de documento repetido
 2. trocar o tipo no Novo relatório                  7. menu do celular                             12. rodinha no campo de dinheiro
 3. prévia da cobrança (simulação do relatório)      8. dica "?"                                    13. atalhos da Fila
 4. busca de cliente no Financeiro                   9. menu de exportar                            14. lugar depois da ação (Fila)
 5. lista de unidades na ordem de serviço           10. troca de tema                               15. busca do menu

Não é um navegador de verdade: não desenha nada e não valida tudo o que o navegador valida; serve para ver que o script liga o que deve ligar e que uma mudança nele não quebra o comportamento
sem ninguém ver. A conferência com o navegador de verdade continua sendo feita à parte. Os testes que já rodavam um trecho do script no Node (documento repetido, rodinha, lógica da Fila) ficam
como estão; aqui entra a parte que liga o script à tela.

Rodar com:
    python -m unittest tests.test_scripts_das_telas
"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_fila import BaseDaFila
from tests.ajuda_navegador import pagina_minima, precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8740"
AGORA = int(datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)          # o relógio de mentira do navegador começa aqui (20/11/2026, meio-dia)


@precisa_de_node
class TestMenuDoCelular(BaseComServidor):
    """7. O botão do menu abre e fecha a barra lateral (tela pequena); Esc fecha e devolve o foco ao botão."""

    def test_o_botao_abre_e_fecha_o_menu(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const botao = document.getElementById('sidebar-toggle'), menu = document.getElementById('sidebar');
          const inicio = {aberto: menu.classList.contains('open'), expandido: botao.getAttribute('aria-expanded')};
          nav.clicar(botao);
          const depoisDe1 = {aberto: menu.classList.contains('open'), expandido: botao.getAttribute('aria-expanded')};
          nav.clicar(botao);
          const depoisDe2 = {aberto: menu.classList.contains('open'), expandido: botao.getAttribute('aria-expanded')};
          return {inicio, depoisDe1, depoisDe2};
        """, url=URL + "/clientes")
        self.assertEqual(r["inicio"], {"aberto": False, "expandido": "false"})
        self.assertEqual(r["depoisDe1"], {"aberto": True, "expandido": "true"})
        self.assertEqual(r["depoisDe2"], {"aberto": False, "expandido": "false"})

    def test_esc_fecha_o_menu_e_o_foco_volta_ao_botao(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const botao = document.getElementById('sidebar-toggle'), menu = document.getElementById('sidebar');
          nav.clicar(botao);
          const busca = document.getElementById('busca-global-input');
          busca.focus();
          nav.tecla(document.body, 'Escape');
          return {aberto: menu.classList.contains('open'), expandido: botao.getAttribute('aria-expanded'), foco: document.activeElement === botao};
        """, url=URL + "/clientes")
        self.assertEqual(r, {"aberto": False, "expandido": "false", "foco": True})

    def test_esc_com_o_menu_fechado_nao_mexe_no_foco(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.querySelector('main input[type="search"], main input[type="text"]');
          campo.focus();
          nav.tecla(campo, 'Escape');
          return {foco: document.activeElement === campo};
        """, url=URL + "/clientes")
        self.assertTrue(r["foco"])


@precisa_de_node
class TestTrocaDeTema(BaseComServidor):
    """10. O botão alterna claro e escuro e lembra a escolha; o tema salvo vale já na abertura (tema.js, no <head>)."""

    def test_o_botao_alterna_e_guarda_a_escolha(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const botao = document.getElementById('theme-toggle'), raiz = document.documentElement;
          const inicio = raiz.getAttribute('data-theme');
          nav.clicar(botao);
          const escuro = {tema: raiz.getAttribute('data-theme'), guardado: window.localStorage.getItem('tema_locacao')};
          nav.clicar(botao);
          const claro = {tema: raiz.getAttribute('data-theme'), guardado: window.localStorage.getItem('tema_locacao')};
          return {inicio, escuro, claro};
        """, url=URL + "/clientes")
        self.assertIsNone(r["inicio"])
        self.assertEqual(r["escuro"], {"tema": "dark", "guardado": "dark"})
        self.assertEqual(r["claro"], {"tema": None, "guardado": "light"})

    def test_o_tema_escuro_guardado_vale_na_abertura(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, "return {tema: document.documentElement.getAttribute('data-theme')};", url=URL + "/clientes",
                          opcoes={"localStorage": {"tema_locacao": "dark"}})
        self.assertEqual(r["tema"], "dark")

    def test_o_tema_claro_guardado_nao_liga_o_escuro(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, "return {tema: document.documentElement.getAttribute('data-theme')};", url=URL + "/clientes",
                          opcoes={"localStorage": {"tema_locacao": "light"}})
        self.assertIsNone(r["tema"])

    def test_sem_armazenamento_a_troca_nao_quebra(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          Object.defineProperty(window, 'localStorage', {get(){ throw new Error('bloqueado'); }});
          nav.clicar(document.getElementById('theme-toggle'));
          return {tema: document.documentElement.getAttribute('data-theme')};
        """, url=URL + "/clientes")
        self.assertEqual(r["tema"], "dark")


@precisa_de_node
class TestBuscaDoMenu(BaseComServidor):
    """15. A busca global no alto do menu: espera a pessoa parar de digitar, mostra os achados como links, Enter abre o primeiro, Esc limpa."""

    ACHADOS = [{"tipo": "Cliente", "titulo": "Ana Souza", "subtitulo": "(19) 99999-0000", "url": "/clientes/1"}, {"tipo": "Contrato", "titulo": "C-10", "subtitulo": "", "url": "/locacoes/7"}]

    def _tela(self, achados=None, **extra):
        return dict(url=URL + "/clientes", respostas=[("/busca-global.json", self.ACHADOS if achados is None else achados)], **extra)

    def test_menos_de_2_letras_nao_busca(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input');
          nav.digitar(campo, 'a'); await nav.avancar(1000);
          return {pedidos: nav.pedidos.filter(p => p.url.startsWith('/busca-global.json')).length, aberta: document.getElementById('busca-global-resultados').style.display};
        """, **self._tela())
        self.assertEqual(r["pedidos"], 0)
        self.assertNotEqual(r["aberta"], "block")

    def test_espera_a_pessoa_parar_de_digitar_e_faz_um_pedido_so(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input');
          nav.digitar(campo, 'an'); await nav.avancar(100);
          nav.digitar(campo, 'ana'); await nav.avancar(100);
          const daBusca = () => nav.pedidos.map(p => p.url).filter(u => u.startsWith('/busca-global.json'));
          const antes = daBusca().length;
          await nav.avancar(300);
          return {antes, pedidos: daBusca()};
        """, **self._tela())
        self.assertEqual(r["antes"], 0)
        self.assertEqual(r["pedidos"], ["/busca-global.json?q=ana"])

    def test_mostra_os_achados_como_links_com_tipo_titulo_e_subtitulo(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          nav.digitar(document.getElementById('busca-global-input'), 'ana'); await nav.avancar(300);
          const caixa = document.getElementById('busca-global-resultados');
          return {aberta: caixa.style.display, itens: Array.from(caixa.querySelectorAll('.sidebar-busca-item')).map(a => ({href: a.getAttribute('href'), tipo: a.querySelector('.sidebar-busca-tipo').textContent,
                  titulo: a.querySelector('.sidebar-busca-titulo').textContent, sub: (a.querySelector('.sidebar-busca-sub') || {}).textContent || null}))};
        """, **self._tela())
        self.assertEqual(r["aberta"], "block")
        self.assertEqual(r["itens"], [{"href": "/clientes/1", "tipo": "Cliente", "titulo": "Ana Souza", "sub": "(19) 99999-0000"}, {"href": "/locacoes/7", "tipo": "Contrato", "titulo": "C-10", "sub": None}])

    def test_sem_achado_diz_nada_encontrado(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          nav.digitar(document.getElementById('busca-global-input'), 'zzz'); await nav.avancar(300);
          const caixa = document.getElementById('busca-global-resultados');
          return {texto: caixa.textContent, aberta: caixa.style.display, itens: caixa.querySelectorAll('.sidebar-busca-item').length};
        """, **self._tela(achados=[]))
        self.assertEqual((r["texto"], r["aberta"], r["itens"]), ("Nada encontrado.", "block", 0))

    def test_o_texto_achado_entra_como_texto_nunca_como_codigo(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          nav.digitar(document.getElementById('busca-global-input'), 'ana'); await nav.avancar(300);
          const caixa = document.getElementById('busca-global-resultados');
          return {imagens: caixa.querySelectorAll('img').length, titulo: caixa.querySelector('.sidebar-busca-titulo').textContent};
        """, **self._tela(achados=[{"tipo": "Cliente", "titulo": "<img src=x onerror=alert(1)>", "subtitulo": "", "url": "/clientes/1"}]))
        self.assertEqual(r["imagens"], 0)
        self.assertEqual(r["titulo"], "<img src=x onerror=alert(1)>")

    def test_enter_abre_o_primeiro_achado(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input');
          nav.digitar(campo, 'ana'); await nav.avancar(300);
          const livre = nav.tecla(campo, 'Enter');
          return {livre, navegacoes: nav.navegacoes};
        """, **self._tela())
        self.assertFalse(r["livre"])
        self.assertEqual(r["navegacoes"], [URL + "/clientes/1"])

    def test_esc_limpa_fecha_e_tira_o_foco(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input'), caixa = document.getElementById('busca-global-resultados');
          nav.digitar(campo, 'ana'); await nav.avancar(300);
          nav.tecla(campo, 'Escape');
          return {valor: campo.value, aberta: caixa.style.display, vazia: caixa.childNodes.length === 0, foco: document.activeElement === campo};
        """, **self._tela())
        self.assertEqual((r["valor"], r["aberta"], r["vazia"], r["foco"]), ("", "none", True, False))

    def test_clicar_fora_fecha_e_clicar_dentro_nao(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          const campo = document.getElementById('busca-global-input'), caixa = document.getElementById('busca-global-resultados');
          nav.digitar(campo, 'ana'); await nav.avancar(300);
          nav.clicar(campo);
          const noCampo = caixa.style.display;
          nav.clicar(document.querySelector('main') || document.body);
          return {noCampo, fora: caixa.style.display};
        """, **self._tela())
        self.assertEqual((r["noCampo"], r["fora"]), ("block", "none"))


@precisa_de_node
class TestDicaDoPontoDeInterrogacao(BaseComServidor):
    """8. A dica do "?" abre embaixo do ícone; se passasse da borda da tela é empurrada para dentro; Esc fecha sem tirar o mouse do lugar."""

    def _pagina(self):
        return self._pedido("GET", "/clientes/novo").corpo

    def test_a_dica_que_passaria_da_borda_direita_e_empurrada_para_dentro(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda'), dica = ajuda.querySelector('.ajuda-texto');
          dica.__ret = {left: 1100, right: 1460, width: 360};
          nav.passarMouse(ajuda.querySelector('.ajuda-icone') || ajuda);
          return {left: dica.style.left, display: dica.style.display};
        """, url=URL + "/clientes/novo", opcoes={"viewport": {"largura": 1280, "altura": 800}})
        self.assertEqual(r["left"], "-188px")                    # 1280 - 8 (folga) - 1460
        self.assertNotEqual(r["display"], "block", "a medida é feita escondida, sem piscar na tela")

    def test_a_dica_que_passaria_da_borda_esquerda_tambem(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda'), dica = ajuda.querySelector('.ajuda-texto');
          dica.__ret = {left: -50, right: 310, width: 360};
          nav.passarMouse(ajuda);
          return {left: dica.style.left};
        """, url=URL + "/clientes/novo")
        self.assertEqual(r["left"], "58px")                      # 8 - (-50)

    def test_a_dica_que_cabe_fica_onde_esta(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda'), dica = ajuda.querySelector('.ajuda-texto');
          dica.__ret = {left: 300, right: 660, width: 360};
          dica.style.left = '99px';
          nav.passarMouse(ajuda);
          return {left: dica.style.left};
        """, url=URL + "/clientes/novo")
        self.assertEqual(r["left"], "", "volta ao lugar de origem antes de medir e não precisa de empurrão")

    def test_o_foco_pelo_teclado_tambem_encaixa(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda'), dica = ajuda.querySelector('.ajuda-texto');
          dica.__ret = {left: 1100, right: 1460, width: 360};
          ajuda.setAttribute('tabindex', '0');
          ajuda.focus();
          return {left: dica.style.left};
        """, url=URL + "/clientes/novo")
        self.assertEqual(r["left"], "-188px")

    def test_esc_fecha_a_dica_e_ela_volta_quando_o_mouse_sai_e_entra(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda');
          nav.passarMouse(ajuda);
          nav.tecla(document.body, 'Escape');
          const fechada = ajuda.classList.contains('ajuda-fechada');
          nav.tirarMouse();
          const depoisDeSair = ajuda.classList.contains('ajuda-fechada');
          return {fechada, depoisDeSair};
        """, url=URL + "/clientes/novo")
        self.assertTrue(r["fechada"])
        self.assertFalse(r["depoisDeSair"])

    def test_esc_sem_dica_aberta_nao_fecha_nada(self):
        r = rodar_na_tela(self._pagina(), """
          nav.tecla(document.body, 'Escape');
          return {fechadas: document.querySelectorAll('.ajuda-fechada').length};
        """, url=URL + "/clientes/novo")
        self.assertEqual(r["fechadas"], 0)

    def test_sair_do_foco_reabre_a_dica_fechada(self):
        r = rodar_na_tela(self._pagina(), """
          const ajuda = document.querySelector('.ajuda');
          ajuda.setAttribute('tabindex', '0');
          ajuda.focus();
          nav.tecla(ajuda, 'Escape');
          const fechada = ajuda.classList.contains('ajuda-fechada');
          ajuda.blur();
          return {fechada, depois: ajuda.classList.contains('ajuda-fechada')};
        """, url=URL + "/clientes/novo")
        self.assertEqual((r["fechada"], r["depois"]), (True, False))


@precisa_de_node
class TestMenuDeExportar(BaseComServidor):
    """9. O menu "Exportar" dos Documentos (CSV, Excel, PDF): fecha ao clicar fora, com Esc (o foco volta ao botão) e depois de escolher um formato."""

    def _pagina(self):
        corpo = self._pedido("GET", "/relatorios/locacoes").corpo
        self.assertIn('id="exportar-relatorio"', corpo)
        return corpo

    def test_o_botao_abre_e_o_clique_fora_fecha(self):
        r = rodar_na_tela(self._pagina(), """
          const menu = document.getElementById('exportar-relatorio'), botao = menu.querySelector('summary');
          const inicio = menu.open;
          nav.clicar(botao);
          const aberto = menu.open;
          nav.clicar(document.querySelector('h1') || document.body);
          return {inicio, aberto, depoisDeClicarFora: menu.open};
        """, url=URL + "/relatorios/locacoes")
        self.assertEqual((r["inicio"], r["aberto"], r["depoisDeClicarFora"]), (False, True, False))

    def test_clicar_dentro_do_menu_nao_fecha(self):
        r = rodar_na_tela(self._pagina(), """
          const menu = document.getElementById('exportar-relatorio');
          nav.clicar(menu.querySelector('summary'));
          nav.clicar(menu.querySelector('summary'));
          menu.open = true;
          nav.clicar(menu);
          return {aberto: menu.open};
        """, url=URL + "/relatorios/locacoes")
        self.assertTrue(r["aberto"])

    def test_esc_fecha_e_o_foco_volta_ao_botao(self):
        r = rodar_na_tela(self._pagina(), """
          const menu = document.getElementById('exportar-relatorio'), botao = menu.querySelector('summary');
          menu.open = true;
          nav.tecla(document.body, 'Escape');
          return {aberto: menu.open, foco: document.activeElement === botao};
        """, url=URL + "/relatorios/locacoes")
        self.assertEqual((r["aberto"], r["foco"]), (False, True))

    def test_escolher_um_formato_fecha_o_menu_e_a_tela_continua(self):
        r = rodar_na_tela(self._pagina(), """
          const menu = document.getElementById('exportar-relatorio');
          menu.open = true;
          const link = menu.querySelector('a');
          const antes = menu.open;
          nav.clicar(link);
          const logoDepois = menu.open;
          await nav.avancar(0);
          return {antes, logoDepois, depois: menu.open, formatos: Array.from(menu.querySelectorAll('a')).map(a => a.textContent.trim())};
        """, url=URL + "/relatorios/locacoes")
        self.assertEqual((r["antes"], r["depois"]), (True, False))
        self.assertGreaterEqual(len(r["formatos"]), 3)

    def test_esc_com_o_menu_fechado_nao_leva_o_foco_ao_botao(self):
        r = rodar_na_tela(self._pagina(), """
          const menu = document.getElementById('exportar-relatorio');
          nav.tecla(document.body, 'Escape');
          return {foco: document.activeElement === menu.querySelector('summary')};
        """, url=URL + "/relatorios/locacoes")
        self.assertFalse(r["foco"])


@precisa_de_node
class TestRodinhaNoCampoDeDinheiro(BaseComServidor):
    """12. A rodinha do mouse não muda o valor de um campo de número (o teste do trecho do script está em test_rodinha_nao_muda_o_valor; aqui ele roda ligado a uma tela de verdade)."""

    def test_num_campo_de_valor_o_campo_perde_o_foco_e_o_valor_fica(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber").corpo
        r = rodar_na_tela(corpo, """
          const campo = document.getElementById('receber-valor');
          campo.value = '300.00'; campo.focus();
          campo.dispatchEvent(new window.Event('wheel', {bubbles: true, cancelable: true}));
          return {valor: campo.value, tipo: campo.type, foco: document.activeElement === campo};
        """, url=URL + "/financeiro?tab=receber")
        self.assertEqual((r["valor"], r["tipo"], r["foco"]), ("300.00", "number", False))

    def test_num_campo_de_texto_a_rodinha_nao_tira_o_foco(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber").corpo
        r = rodar_na_tela(corpo, """
          const campo = document.getElementById('receber-cliente-busca');
          campo.focus();
          campo.dispatchEvent(new window.Event('wheel', {bubbles: true}));
          return {foco: document.activeElement === campo};
        """, url=URL + "/financeiro?tab=receber")
        self.assertTrue(r["foco"])


@precisa_de_node
class TestConfirmacaoAntesDeExcluir(BaseComServidor):
    """6. `data-confirma`: pergunta antes de enviar; "Cancelar" não envia; com OK o formulário leva `confirmado=1` (o servidor exige: COD-05) e o botão trava em "Salvando..."."""

    def _ficha_com_telefone(self):
        cliente = self._cliente("Cliente da pergunta")
        tel = self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 98888-7777') RETURNING id", cliente)[0][0]
        return cliente, tel, self._pedido("GET", f"/clientes/{cliente}").corpo

    def test_cancelar_a_pergunta_nao_envia_nada_e_o_botao_continua_livre(self):
        cliente, tel, corpo = self._ficha_com_telefone()
        r = rodar_na_tela(corpo, """
          const form = document.querySelector('form[action$="/excluir"]'), botao = form.querySelector('button');
          nav.clicar(botao); await nav.aguardar();
          return {envios: nav.envios.length, perguntas: nav.confirmacoes, desabilitado: botao.disabled, texto: botao.textContent.trim(), campo: form.querySelector('input[name="confirmado"]') !== null};
        """, url=URL + f"/clientes/{cliente}", confirmar=False)
        self.assertEqual(r["envios"], 0)
        self.assertEqual(r["perguntas"], ["Excluir este telefone?"])
        self.assertFalse(r["desabilitado"])
        self.assertFalse(r["campo"], "sem o OK o campo de confirmação não entra")

    def test_o_ok_envia_com_confirmado_1_e_trava_o_botao(self):
        cliente, tel, corpo = self._ficha_com_telefone()
        r = rodar_na_tela(corpo, """
          const form = document.querySelector('form[action$="/excluir"]'), botao = form.querySelector('button');
          nav.clicar(botao); await nav.aguardar();
          const e = nav.envios[0];
          return {n: nav.envios.length, acao: e.acao, metodo: e.metodo, campos: e.campos, desabilitado: botao.disabled, texto: botao.textContent.trim()};
        """, url=URL + f"/clientes/{cliente}", confirmar=True)
        self.assertEqual((r["n"], r["acao"], r["metodo"]), (1, f"/clientes/{cliente}/telefone/{tel}/excluir", "post"))
        self.assertEqual(r["campos"]["confirmado"], "1")
        self.assertIn("envio_id", r["campos"])
        self.assertEqual((r["desabilitado"], r["texto"]), (True, "Salvando..."))

    def test_a_pergunta_no_botao_com_formaction_tambem_vale_e_o_campo_nao_se_duplica(self):
        html = pagina_minima('<form method="post" action="/x/1/editar"><input name="motivo" value="m">'
                             '<button type="submit" data-confirma="Salvar a correção?">Salvar</button>'
                             '<button type="submit" formaction="/x/1/excluir" data-confirma="Excluir o lançamento?">Excluir</button></form>')
        r = rodar_na_tela(html, """
          const [salvar, excluir] = Array.from(document.querySelectorAll('button'));
          nav.clicar(excluir); await nav.aguardar();
          const e = nav.envios[0];
          return {perguntas: nav.confirmacoes, acao: e.acao, confirmados: e.todos.confirmado};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(r["perguntas"], ["Excluir o lançamento?"])
        self.assertEqual((r["acao"], r["confirmados"]), ("/x/1/excluir", ["1"]))

    def test_o_botao_que_envia_o_formulario_de_baixo_pelo_atributo_form_tambem(self):
        html = pagina_minima('<button type="submit" form="excluir" data-confirma="Excluir o equipamento?">Excluir</button>'
                             '<form id="excluir" method="post" action="/equipamentos/3/excluir"><input type="hidden" name="confirmar_exclusao" value="1"></form>')
        r = rodar_na_tela(html, """
          nav.clicar(document.querySelector('button')); await nav.aguardar();
          return {perguntas: nav.confirmacoes, envios: nav.envios.map(e => ({acao: e.acao, campos: e.campos}))};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(r["perguntas"], ["Excluir o equipamento?"])
        self.assertEqual(r["envios"][0]["acao"], "/equipamentos/3/excluir")
        self.assertEqual((r["envios"][0]["campos"]["confirmado"], r["envios"][0]["campos"]["confirmar_exclusao"]), ("1", "1"))

    def test_o_formulario_sem_pergunta_envia_sem_o_campo(self):
        html = pagina_minima('<form method="post" action="/x/1/editar"><input name="a" value="1"><button type="submit">Salvar</button></form>')
        r = rodar_na_tela(html, """
          nav.clicar(document.querySelector('button'));
          return {perguntas: nav.confirmacoes, campos: nav.envios[0].campos};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(r["perguntas"], [])
        self.assertNotIn("confirmado", r["campos"])

    def test_o_modelo_de_pergunta_troca_o_campo_pelo_que_esta_escrito(self):
        html = pagina_minima('<form method="post" action="/x/1/corrigir" data-confirma-modelo="Trocar a leitura para {leitura} h?"><input name="leitura" value="1250,5"><button type="submit">Corrigir</button></form>')
        r = rodar_na_tela(html, """
          nav.clicar(document.querySelector('button')); await nav.aguardar();
          return {perguntas: nav.confirmacoes, enviou: nav.envios.length};
        """, scripts=["base.js"], scripts_da_tela=False, confirmar=True)
        self.assertEqual(r["perguntas"], ["Trocar a leitura para 1250,5 h?"])
        self.assertEqual(r["enviou"], 1)

    def test_o_segundo_clique_com_o_botao_travado_nao_envia_de_novo(self):
        cliente, tel, corpo = self._ficha_com_telefone()
        r = rodar_na_tela(corpo, """
          const form = document.querySelector('form[action$="/excluir"]'), botao = form.querySelector('button');
          nav.clicar(botao); await nav.aguardar();
          nav.enviar(form); await nav.aguardar();
          return {envios: nav.envios.length};
        """, url=URL + f"/clientes/{cliente}", confirmar=True)
        self.assertEqual(r["envios"], 1)


@precisa_de_node
class TestBotaoTrabalhando(unittest.TestCase):
    """UI-01 (22/12/2026): ao gravar o botão guarda a largura e mostra o giro; na busca (GET) mostra o giro sem travar nem mudar o texto; ao voltar pelo histórico, ou depois de 8 s, volta ao normal."""

    HTML = pagina_minima('<form id="grava" method="post" action="/x"><input name="a" value="1"><button type="submit">Salvar</button></form>'
                         '<form id="busca" method="get" action="/lista"><input name="q" value="ana"><select name="situacao" data-envia-ao-mudar><option value="">Todas</option><option value="1">Uma</option></select>'
                         '<button type="submit">Buscar</button></form>')
    FOTO = """
          const original = window.getComputedStyle;
          window.getComputedStyle = (el) => Object.assign(original(el), {width: '76.4px', height: '44px'});
          const [salvar, buscar] = Array.from(document.querySelectorAll('button'));
          const foto = (b) => ({ocupado: b.getAttribute('aria-busy'), travado: b.disabled, texto: b.textContent, largura: b.style.minWidth === b.style.maxWidth ? b.style.minWidth || '' : 'diferente', altura: b.style.height || ''});
    """

    def _rodar(self, cenario):
        return rodar_na_tela(self.HTML, self.FOTO + cenario, scripts=["base.js"], scripts_da_tela=False)

    def test_ao_gravar_o_botao_guarda_o_tamanho_e_volta_ao_normal(self):
        r = self._rodar("""
          nav.clicar(salvar);
          const gravando = foto(salvar);
          window.dispatchEvent(Object.assign(new window.Event('pageshow'), {persisted: true}));
          const voltou = foto(salvar);
          nav.clicar(salvar); await nav.avancar(8000);
          return {gravando, voltou, depoisDe8s: foto(salvar), envios: nav.envios.length};
        """)
        livre = {"ocupado": None, "travado": False, "texto": "Salvar", "largura": "", "altura": ""}
        self.assertEqual(r["gravando"], {"ocupado": "true", "travado": True, "texto": "Salvando...", "largura": "76.4px", "altura": "44px"})
        self.assertEqual((r["voltou"], r["depoisDe8s"], r["envios"]), (livre, livre, 2))

    def test_a_busca_mostra_o_giro_e_continua_valendo(self):
        r = self._rodar("""
          nav.clicar(buscar);
          const buscando = foto(buscar);
          nav.clicar(buscar);
          const envios = nav.envios.length;
          window.dispatchEvent(Object.assign(new window.Event('pageshow'), {persisted: true}));
          const voltou = foto(buscar).ocupado;
          nav.mudar(document.querySelector('select'), '1');
          const aoMudarOFiltro = foto(buscar).ocupado;
          await nav.avancar(8000);
          return {buscando, envios, voltou, aoMudarOFiltro, depoisDe8s: foto(buscar).ocupado};
        """)
        self.assertEqual(r["buscando"], {"ocupado": "true", "travado": False, "texto": "Buscar", "largura": "", "altura": ""})
        self.assertEqual((r["envios"], r["voltou"], r["aoMudarOFiltro"], r["depoisDe8s"]), (2, None, "true", None))


@precisa_de_node
class TestBuscaDeClienteNoFinanceiro(BaseComServidor):
    """4. O formulário "Nova conta a receber": a busca de cliente espera a pessoa parar de digitar, mostra as sugestões, e só deixa lançar com um cliente escolhido da lista."""

    CLIENTES = [{"id": 41, "nome": "Maria Souza", "cpf_cnpj": "111.444.777-35"}, {"id": 42, "nome": "Mariano Lima", "cpf_cnpj": ""}]

    def _tela(self, **extra):
        return dict(url=URL + "/financeiro?tab=receber", respostas=[("/clientes/buscar.json", self.CLIENTES)], **extra)

    def _pagina(self):
        corpo = self._pedido("GET", "/financeiro?tab=receber").corpo
        self.assertIn('id="form-receber-novo"', corpo)
        return corpo

    def test_uma_letra_so_nao_busca_e_duas_buscam_depois_de_uma_pausa(self):
        r = rodar_na_tela(self._pagina(), """
          const busca = document.getElementById('receber-cliente-busca');
          const daBusca = () => nav.pedidos.map(p => p.url).filter(u => u.startsWith('/clientes/buscar.json'));
          nav.digitar(busca, 'm'); await nav.avancar(1000);
          const comUma = daBusca().length;
          nav.digitar(busca, 'ma'); await nav.avancar(100);
          const antesDaPausa = daBusca().length;
          await nav.avancar(300);
          return {comUma, antesDaPausa, pedidos: daBusca()};
        """, **self._tela())
        self.assertEqual((r["comUma"], r["antesDaPausa"]), (0, 0))
        self.assertEqual(r["pedidos"], ["/clientes/buscar.json?q=ma"])

    def test_as_sugestoes_mostram_nome_e_documento_como_texto(self):
        r = rodar_na_tela(self._pagina(), """
          nav.digitar(document.getElementById('receber-cliente-busca'), 'ma'); await nav.avancar(300);
          const caixa = document.getElementById('receber-cliente-resultados');
          return {itens: Array.from(caixa.querySelectorAll('#receber-cliente-resultados > div > div')).map(d => d.textContent)};
        """, **self._tela())
        self.assertEqual(r["itens"], ["Maria Souza — 111.444.777-35", "Mariano Lima"])

    def test_escolher_a_sugestao_preenche_o_cliente_fecha_a_lista_e_libera_o_envio(self):
        r = rodar_na_tela(self._pagina(), """
          const busca = document.getElementById('receber-cliente-busca'), id = document.getElementById('receber-cliente-id'), caixa = document.getElementById('receber-cliente-resultados');
          nav.digitar(busca, 'ma');
          const semEscolher = {customizado: busca.validity.customError, mensagem: busca.validationMessage};
          await nav.avancar(300);
          nav.clicar(caixa.querySelectorAll('#receber-cliente-resultados > div > div')[1]);
          return {semEscolher, busca: busca.value, id: id.value, listaVazia: caixa.childNodes.length === 0, customizado: busca.validity.customError};
        """, **self._tela())
        self.assertEqual(r["semEscolher"], {"customizado": True, "mensagem": "Digite o nome e escolha o cliente na lista."})
        self.assertEqual((r["busca"], r["id"], r["listaVazia"], r["customizado"]), ("Mariano Lima", "42", True, False))

    def test_digitar_de_novo_depois_de_escolher_apaga_o_cliente_escolhido(self):
        r = rodar_na_tela(self._pagina(), """
          const busca = document.getElementById('receber-cliente-busca'), id = document.getElementById('receber-cliente-id');
          nav.digitar(busca, 'ma'); await nav.avancar(300);
          nav.clicar(document.getElementById('receber-cliente-resultados').querySelector('#receber-cliente-resultados > div > div'));
          const escolhido = id.value;
          nav.digitar(busca, 'mar');
          return {escolhido, id: id.value, customizado: busca.validity.customError};
        """, **self._tela())
        self.assertEqual((r["escolhido"], r["id"], r["customizado"]), ("41", "", True))

    def test_sem_cliente_escolhido_o_envio_nao_sai(self):
        r = rodar_na_tela(self._pagina(), """
          const form = document.getElementById('form-receber-novo');
          document.getElementById('receber-cliente-busca').value = 'qualquer';
          document.getElementById('receber-valor').value = '10';
          nav.clicar(form.querySelector('button[type="submit"]'));
          return {envios: nav.envios.length};
        """, **self._tela())
        self.assertEqual(r["envios"], 0)

    def test_com_o_cliente_escolhido_o_envio_leva_o_cliente(self):
        r = rodar_na_tela(self._pagina(), """
          const form = document.getElementById('form-receber-novo');
          nav.digitar(document.getElementById('receber-cliente-busca'), 'ma'); await nav.avancar(300);
          nav.clicar(document.getElementById('receber-cliente-resultados').querySelector('#receber-cliente-resultados > div > div'));
          document.getElementById('receber-valor').value = '10';
          for (const campo of form.elements) { if (campo.required && campo.type !== 'hidden' && campo.value === '' && campo.tag !== 'select') campo.value = campo.type === 'date' ? '2026-12-01' : 'x'; }
          nav.clicar(form.querySelector('button[type="submit"]'));
          return {envios: nav.envios.length, cliente: nav.envios.length ? nav.envios[0].campos.cliente_id : null, alertas: nav.alertas};
        """, **self._tela())
        self.assertEqual((r["envios"], r["cliente"], r["alertas"]), (1, "41", []))

    def test_escolher_um_contrato_traz_o_cliente_e_sugere_o_valor_que_falta(self):
        cliente = self._cliente("Cliente do contrato livre")
        resposta, loc = self._gerar(cliente, [(self._equipamento("Cavalete do financeiro"), 2, "mes")])
        self.assertEqual(resposta.tipo, "success", resposta.msg)
        r = rodar_na_tela(self._pagina(), """
          const seletor = document.getElementById('receber-contrato');
          const opcoes = Array.from(seletor.options).filter(o => o.value);
          if (!opcoes.length) return {semContrato: true};
          const busca = document.getElementById('receber-cliente-busca'), valor = document.getElementById('receber-valor');
          seletor.value = opcoes[opcoes.length - 1].value;
          nav.mudar(seletor);
          const comContrato = {cliente: busca.value, somenteLeitura: busca.readOnly, valor: valor.value, max: valor.max, id: document.getElementById('receber-cliente-id').value};
          seletor.value = '';
          nav.mudar(seletor);
          return {comContrato, semContrato: false, depois: {somenteLeitura: busca.readOnly, max: valor.getAttribute('max')}};
        """, **self._tela())
        self.assertFalse(r["semContrato"], "o contrato recém-criado tem de aparecer na lista de contratos com valor livre")
        self.assertTrue(r["comContrato"]["somenteLeitura"])
        self.assertTrue(r["comContrato"]["cliente"])
        self.assertNotEqual(r["comContrato"]["valor"], "")
        self.assertEqual(float(r["comContrato"]["max"]), float(r["comContrato"]["valor"]))
        self.assertEqual(r["depois"], {"somenteLeitura": False, "max": None})


@precisa_de_node
class TestListaDeUnidadesNaOrdemDeServico(BaseComServidor):
    """5. A ordem de serviço nova: escolher o equipamento monta a lista das unidades (ou pede a quantidade, se não há unidade); o tipo muda o que se pede."""

    def _montar(self):
        com = self._equipamento("Roçadeira da OS")
        self.patrimonios = (f"BET-{self._n()}-A", f"BET-{self._n()}-B")
        self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?)", com, self.patrimonios[0])
        self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo, horimetro_atual) VALUES (?, ?, 1, 120.5)", com, self.patrimonios[1])
        sem = self._equipamento("Cavalete da OS")
        return com, sem, self._pedido("GET", "/manutencao/os/nova").corpo

    def test_equipamento_com_unidades_monta_a_lista_e_esconde_a_quantidade(self):
        com, sem, corpo = self._montar()
        r = rodar_na_tela(corpo, f"""
          const equip = document.getElementById('sel-equip'), unidade = document.getElementById('sel-unidade');
          equip.value = '{com}'; nav.mudar(equip);
          return {{opcoes: Array.from(unidade.options).map(o => o.textContent), obrigatorio: unidade.required, campoUnidade: document.getElementById('campo-unidade').style.display,
                   campoQuantidade: document.getElementById('campo-quantidade').style.display}};
        """, url=URL + "/manutencao/os/nova")
        self.assertEqual(r["opcoes"][0], "Selecione a unidade…")
        self.assertEqual(r["opcoes"][1], self.patrimonios[0])
        self.assertEqual(r["opcoes"][2], self.patrimonios[1] + " — 120,5 h")
        self.assertTrue(r["obrigatorio"])
        self.assertEqual((r["campoUnidade"], r["campoQuantidade"]), ("", "none"))

    def test_equipamento_sem_unidades_pede_a_quantidade(self):
        com, sem, corpo = self._montar()
        r = rodar_na_tela(corpo, f"""
          const equip = document.getElementById('sel-equip');
          equip.value = '{sem}'; nav.mudar(equip);
          return {{campoUnidade: document.getElementById('campo-unidade').style.display, campoQuantidade: document.getElementById('campo-quantidade').style.display,
                   obrigatorio: document.getElementById('sel-unidade').required}};
        """, url=URL + "/manutencao/os/nova")
        self.assertEqual((r["campoUnidade"], r["campoQuantidade"], r["obrigatorio"]), ("none", "", False))

    def test_unidade_com_horimetro_mostra_a_leitura_atual(self):
        com, sem, corpo = self._montar()
        r = rodar_na_tela(corpo, f"""
          const equip = document.getElementById('sel-equip'), unidade = document.getElementById('sel-unidade');
          equip.value = '{com}'; nav.mudar(equip);
          const antes = document.getElementById('campo-horimetro').style.display;
          unidade.selectedIndex = 2; nav.mudar(unidade);
          const com_horimetro = {{campo: document.getElementById('campo-horimetro').style.display, dica: document.getElementById('hint-horimetro').textContent}};
          unidade.selectedIndex = 1; nav.mudar(unidade);
          return {{antes, com_horimetro, sem_horimetro: document.getElementById('campo-horimetro').style.display}};
        """, url=URL + "/manutencao/os/nova")
        self.assertEqual(r["antes"], "none")
        self.assertEqual(r["com_horimetro"], {"campo": "", "dica": "Leitura atual: 120,5 h"})
        self.assertEqual(r["sem_horimetro"], "none")

    def test_o_tipo_corretiva_pede_o_problema_e_a_preventiva_o_plano(self):
        com, sem, corpo = self._montar()
        r = rodar_na_tela(corpo, """
          const tipo = document.getElementById('sel-tipo'), texto = document.getElementById('txt-problema');
          const estado = () => ({plano: document.getElementById('campo-plano').style.display, causa: document.getElementById('campo-causa').style.display, obrigatorio: texto.required,
                                 rotulo: document.getElementById('rotulo-problema').textContent});
          const saida = {};
          for (const t of ['corretiva', 'preventiva', 'inspecao']) { tipo.value = t; nav.mudar(tipo); saida[t] = estado(); }
          return saida;
        """, url=URL + "/manutencao/os/nova")
        self.assertEqual((r["corretiva"]["plano"], r["corretiva"]["causa"], r["corretiva"]["obrigatorio"]), ("none", "", True))
        self.assertIn("Descrição do problema", r["corretiva"]["rotulo"])
        self.assertEqual((r["preventiva"]["plano"], r["preventiva"]["causa"], r["preventiva"]["obrigatorio"]), ("", "none", False))
        self.assertEqual((r["inspecao"]["plano"], r["inspecao"]["causa"], r["inspecao"]["rotulo"]), ("none", "none", "Descrição (opcional)"))

    def test_o_equipamento_sem_quantidade_total_com_muitas_pecas_pede_a_confirmacao(self):
        com, sem, corpo = self._montar()
        r = rodar_na_tela(corpo, f"""
          const equip = document.getElementById('sel-equip'), qtd = document.getElementById('inp-quantidade'), caixa = document.getElementById('confirma-quantidade');
          equip.value = '{sem}'; nav.mudar(equip);
          nav.digitar(qtd, '2');
          const poucas = caixa.style.display;
          nav.digitar(qtd, '500');
          const muitas = caixa.style.display;
          caixa.querySelector('input').checked = true;
          nav.digitar(qtd, '3');
          return {{poucas, muitas, depois: caixa.style.display, marcada: caixa.querySelector('input').checked, aviso: document.getElementById('hint-quantidade').textContent}};
        """, url=URL + "/manutencao/os/nova")
        self.assertEqual((r["poucas"], r["muitas"], r["depois"], r["marcada"]), ("none", "", "none", False))
        self.assertIn("não tem a quantidade total cadastrada", r["aviso"])


@precisa_de_node
class TestNovoContrato(BaseComServidor):
    """1. A Calculadora (Novo contrato): a tela já abre com uma linha; adicionar e tirar item recalcula os valores na hora."""

    def _pagina(self):
        self.eq = self._equipamento("Cavalete do novo contrato", diaria=5.0, semana=19.0, quinzena=28.5, mes=60.0)
        return self._pedido("GET", "/calculadora").corpo

    def _preencher(self, equip):
        return f"""
          const preencher = (l, qtd) => {{
            l.querySelector('.l-equip').value = '{equip}'; nav.mudar(l.querySelector('.l-equip'));
            l.querySelector('.l-qtd').value = String(qtd); nav.mudar(l.querySelector('.l-qtd'));
            l.querySelector('.l-periodo').value = 'diaria'; nav.mudar(l.querySelector('.l-periodo'));
          }};
          const linhas = () => Array.from(document.querySelectorAll('#linhas .calc-line'));
          const total = () => document.getElementById('v-total').textContent;
        """

    def test_a_tela_abre_com_uma_linha_e_adicionar_cria_outra(self):
        corpo = self._pagina()
        r = rodar_na_tela(corpo, self._preencher(self.eq) + """
          const antes = linhas().length;
          nav.clicar(document.getElementById('add-linha'));
          return {antes, depois: linhas().length, ids: linhas().map(l => l.querySelector('.l-equip').tag)};
        """, url=URL + "/calculadora")
        self.assertEqual((r["antes"], r["depois"]), (1, 2))
        self.assertEqual(r["ids"], ["select", "select"])

    def test_preencher_a_linha_calcula_o_valor_dela_e_o_total(self):
        corpo = self._pagina()
        r = rodar_na_tela(corpo, self._preencher(self.eq) + """
          preencher(linhas()[0], 10);
          return {valorDaLinha: linhas()[0].querySelector('.l-valor').value, subtotal: document.getElementById('v-subtotal').textContent, total: total()};
        """, url=URL + "/calculadora")
        self.assertEqual(r["valorDaLinha"], "R$ 50,00")                  # 10 peças por R$ 5,00 a diária
        self.assertEqual((r["subtotal"], r["total"]), ("R$ 50,00", "R$ 50,00"))

    def test_adicionar_e_tirar_item_refaz_o_total(self):
        corpo = self._pagina()
        r = rodar_na_tela(corpo, self._preencher(self.eq) + """
          preencher(linhas()[0], 10);
          nav.clicar(document.getElementById('add-linha'));
          preencher(linhas()[1], 10);
          const comDois = total();
          nav.clicar(linhas()[1].querySelector('.l-remove'));
          const comUm = {linhas: linhas().length, total: total()};
          nav.clicar(linhas()[0].querySelector('.l-remove'));
          return {comDois, comUm, semNenhum: {linhas: linhas().length, total: total()}};
        """, url=URL + "/calculadora")
        self.assertEqual(r["comDois"], "R$ 100,00")
        self.assertEqual(r["comUm"], {"linhas": 1, "total": "R$ 50,00"})
        self.assertEqual(r["semNenhum"], {"linhas": 0, "total": "R$ 0,00"})

    def test_o_desconto_o_acrescimo_e_o_frete_entram_no_total(self):
        corpo = self._pagina()
        r = rodar_na_tela(corpo, self._preencher(self.eq) + """
          preencher(linhas()[0], 10);
          nav.digitar(document.getElementById('desconto'), '10');
          nav.digitar(document.getElementById('acrescimo'), '2');
          nav.digitar(document.getElementById('frete'), '3');
          return {total: total(), subtotal: document.getElementById('v-subtotal').textContent};
        """, url=URL + "/calculadora")
        self.assertEqual((r["subtotal"], r["total"]), ("R$ 50,00", "R$ 45,00"))             # 50 - 10 + 2 + 3

    def test_o_aviso_de_desconto_negativo_aparece_e_some(self):
        corpo = self._pagina()
        r = rodar_na_tela(corpo, """
          const campo = document.getElementById('desconto'), aviso = document.getElementById('aviso-valores');
          nav.digitar(campo, '-5');
          const com = {display: aviso.style.display, texto: aviso.textContent};
          nav.digitar(campo, '0');
          return {com, depois: aviso.style.display};
        """, url=URL + "/calculadora")
        self.assertEqual(r["com"]["display"], "")
        self.assertIn("não podem ser negativos", r["com"]["texto"])
        self.assertEqual(r["depois"], "none")



@precisa_de_node
class TestNovoRelatorio(BaseComServidor):
    """2 e 3. O Novo relatório: o tipo escolhido liga e desliga os blocos da tela (e a Devolução total já preenche o que está com o cliente); a prévia da cobrança vem do servidor."""

    def _montar(self):
        cliente = self._cliente("Cliente do relatório")
        self.eq = self._equipamento("Cavalete do relatório")
        resposta, self.loc = self._gerar(cliente, [(self.eq, 20, "mes")])
        self.assertEqual(resposta.tipo, "success", resposta.msg)
        self.url = f"{URL}/locacoes/{self.loc}/relatorio/novo"
        corpo = self._pedido("GET", f"/locacoes/{self.loc}/relatorio/novo").corpo
        self.assertIn('id="sel-tipo"', corpo)
        return corpo

    def _estado(self):
        return """
          const mostrar = (id) => document.getElementById(id).style.display;
          const estado = () => ({termino: mostrar('campo-termino-previsto'), novos: mostrar('bloco-remessa-novos'), motivo: mostrar('bloco-motivo'), assistencia: mostrar('bloco-assistencia'),
            defeito: mostrar('campo-com-defeito'), rotulo: document.getElementById('label-motivo').textContent, tabela: document.getElementById('tabela-itens').className,
            dicas: Array.from(document.querySelectorAll('[data-ajuda-tipo]')).filter(e => !e.hidden).map(e => e.dataset.ajudaTipo), pago: document.getElementById('hint-valor-pago').textContent});
          const tipo = document.getElementById('sel-tipo');
          const trocar = (t) => { tipo.value = t; nav.mudar(tipo); return estado(); };
        """

    def test_remessa_mostra_o_termino_e_os_equipamentos_novos(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + "return trocar('remessa');", url=self.url)
        self.assertEqual((r["termino"], r["novos"], r["motivo"], r["assistencia"], r["defeito"]), ("flex", "block", "none", "none", "none"))
        self.assertIn("tipo-remessa", r["tabela"])
        self.assertEqual(r["dicas"], ["remessa"])
        self.assertIn("A remessa não gera cobrança na entrega", r["pago"])

    def test_troca_mostra_o_motivo(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + "return trocar('troca_parcial');", url=self.url)
        self.assertEqual((r["termino"], r["novos"], r["motivo"], r["assistencia"], r["defeito"]), ("none", "none", "grid", "none", ""))
        self.assertEqual(r["rotulo"], "Motivo da troca")
        self.assertIn("tipo-troca", r["tabela"])
        self.assertEqual(r["dicas"], ["troca_parcial"])

    def test_assistencia_tecnica_pede_o_problema_identificado(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + "return trocar('assistencia_tecnica');", url=self.url)
        self.assertEqual((r["motivo"], r["assistencia"], r["rotulo"]), ("grid", "grid", "Problema identificado"))
        self.assertIn("A assistência técnica não gera cobrança automática", r["pago"])

    def test_voltar_para_devolucao_desliga_o_que_a_remessa_ligou(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + "trocar('remessa'); return trocar('devolucao_parcial');", url=self.url)
        self.assertEqual((r["termino"], r["novos"], r["motivo"], r["assistencia"], r["defeito"]), ("none", "none", "none", "none", ""))
        self.assertNotIn("tipo-remessa", r["tabela"])
        self.assertEqual(r["dicas"], ["devolucao_parcial"])
        self.assertIn("Pode ser só uma parte do valor calculado", r["pago"])

    def test_devolucao_total_ao_ser_escolhida_preenche_o_que_esta_com_o_cliente(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + """
          const campos = () => Array.from(document.querySelectorAll('#tabela-itens tbody input[name="quantidade"]'));
          const antes = campos().map(c => c.value);
          trocar('devolucao_total');
          return {antes, depois: campos().map(c => c.value), emPosse: campos().map(c => c.dataset.emPosse || '0')};
        """, url=self.url)
        self.assertTrue(r["emPosse"])
        self.assertEqual(r["depois"], r["emPosse"])

    def test_a_previa_pede_ao_servidor_depois_de_uma_pausa_e_mostra_as_linhas(self):
        corpo = self._montar()
        resposta = {"valor": 450.0, "pago": 100.0, "em_aberto": 350.0, "itens": [{"nome": "<b>Cavalete</b> do relatório", "valor": 450.0, "periodo": "mes", "desconto": 0, "acrescimo": 0, "frete": 0, "acessorios": 0, "total": 450.0}]}
        r = rodar_na_tela(corpo, self._estado() + """
          const simulacoes = () => nav.pedidos.map(p => p.url).filter(u => u.includes('/relatorio/simular'));
          const antes = simulacoes().length;
          tipo.value = 'devolucao_parcial'; nav.mudar(tipo);
          await nav.avancar(500);                                  // deixa passar a prévia que a própria tela pede ao abrir e ao trocar o tipo
          const antes2 = simulacoes().length;
          const quantidade = document.querySelector('#tabela-itens tbody input[name="quantidade"]');
          nav.digitar(quantidade, '5');
          await nav.avancar(100);
          nav.digitar(quantidade, '6');
          await nav.avancar(100);
          const logoDepois = simulacoes().length;
          await nav.avancar(400);
          const linhas = Array.from(document.querySelectorAll('.linha-valor-calculado'));
          return {antes: antes2, logoDepois, pedidos: simulacoes(), linhas: linhas.length, nome: linhas[0].firstElementChild.textContent, imagens: document.querySelectorAll('.linha-valor-calculado b').length,
                  total: document.querySelectorAll('.linha-total-calculado').length, semCalculo: document.getElementById('linha-sem-calculo').hidden, resumo: document.getElementById('resumo-pago').textContent};
        """, url=self.url, respostas=[("/locacoes/", resposta)])
        self.assertEqual((r["logoDepois"],), (r["antes"],))
        self.assertEqual(len(r["pedidos"]) - r["antes"], 1, "digitar duas vezes seguidas faz um pedido só")
        self.assertIn("tipo=devolucao_parcial", r["pedidos"][-1])
        self.assertIn("quantidade=6", r["pedidos"][-1])
        self.assertEqual((r["linhas"], r["total"], r["semCalculo"]), (1, 1, True))
        self.assertEqual(r["nome"], "<b>Cavalete</b> do relatório")
        self.assertEqual(r["imagens"], 0, "o nome do equipamento entra como texto")
        self.assertIn("pendentes, pelo valor calculado", r["resumo"])
        self.assertIn("R$ 350,00", r["resumo"])

    def test_sem_quantidade_a_previa_some_e_diz_porque(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + """
          tipo.value = 'devolucao_total'; nav.mudar(tipo);
          for (const c of document.querySelectorAll('#tabela-itens tbody input[name="quantidade"]')) { nav.digitar(c, '0'); }
          await nav.avancar(400);
          return {linhas: document.querySelectorAll('.linha-valor-calculado').length, semCalculo: document.getElementById('linha-sem-calculo').hidden, texto: document.getElementById('texto-sem-calculo').textContent};
        """, url=self.url)
        self.assertEqual((r["linhas"], r["semCalculo"]), (0, False))
        self.assertEqual(r["texto"], "Preencha a quantidade neste relatório para ver o valor calculado.")

    def test_se_o_servidor_falhar_a_previa_volta_ao_estado_sem_calculo(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + """
          tipo.value = 'devolucao_parcial'; nav.mudar(tipo);
          nav.digitar(document.querySelector('#tabela-itens tbody input[name="quantidade"]'), '5');
          await nav.avancar(400);
          return {linhas: document.querySelectorAll('.linha-valor-calculado').length, semCalculo: document.getElementById('linha-sem-calculo').hidden};
        """, url=self.url, respostas=[("/locacoes/", {"status": 500, "corpo": "erro"})], erros_esperados=True)
        self.assertEqual((r["linhas"], r["semCalculo"]), (0, False))

    def test_a_remessa_nao_tem_previa_de_cobranca(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._estado() + """
          tipo.value = 'remessa'; nav.mudar(tipo);
          await nav.avancar(400);
          return {linhas: document.querySelectorAll('.linha-valor-calculado').length, texto: document.getElementById('texto-sem-calculo').textContent};
        """, url=self.url)
        self.assertEqual(r["linhas"], 0)
        self.assertIn("A remessa só registra a entrega", r["texto"])


@precisa_de_node
class TestAvisoDeDocumentoRepetido(BaseComServidor):
    """11. No cadastro de cliente, quem digita um CPF/CNPJ que já existe vê o aviso embaixo do campo e é perguntada antes de salvar (o teste do trecho do script está em
    test_documento_repetido_antes_de_salvar; aqui ele roda ligado ao cadastro de verdade)."""

    ACHADO = {"repetido": True, "id": 5, "nome": "<i>Fulano</i> de Tal"}

    def _tela(self, achado=None, **extra):
        return dict(url=URL + "/clientes/novo", respostas=[("/clientes/documento-repetido.json", self.ACHADO if achado is None else achado)], **extra)

    def _preencher(self):
        return """
          const form = document.getElementById('campo-cpf-cnpj').form;
          const campo = document.getElementById('campo-cpf-cnpj'), aviso = document.getElementById('aviso-documento-repetido');
          const preencherObrigatorios = () => { for (const c of form.elements) {
            if (!c.required || c.type === 'hidden' || c.disabled || c.value !== '') continue;
            if (c.tag === 'select') { c.value = c.options.find(o => o.value).value; } else c.value = 'x';
          } };
          const consultas = () => nav.pedidos.map(p => p.url).filter(u => u.startsWith('/clientes/documento-repetido.json'));
        """

    def test_o_aviso_aparece_depois_da_pausa_com_o_nome_como_texto_e_o_link_do_cadastro(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          nav.digitar(campo, '111.444.777-35');
          await nav.avancar(300);
          const antes = {escondido: aviso.hidden, consultas: consultas().length};
          await nav.avancar(300);
          const link = aviso.querySelector('a');
          return {antes, escondido: aviso.hidden, texto: aviso.querySelector('strong').textContent, italicos: aviso.querySelectorAll('i').length, href: link.getAttribute('href'), alvo: link.target,
                  consultas: consultas()};
        """, **self._tela())
        self.assertEqual(r["antes"], {"escondido": True, "consultas": 0})
        self.assertFalse(r["escondido"])
        self.assertEqual(r["texto"], "Já existe um cliente ativo com este CPF/CNPJ: <i>Fulano</i> de Tal.")
        self.assertEqual((r["italicos"], r["href"], r["alvo"]), (0, "/clientes/5", "_blank"))
        self.assertEqual(r["consultas"], ["/clientes/documento-repetido.json?cpf_cnpj=111.444.777-35"])

    def test_o_aviso_some_quando_a_pessoa_muda_o_documento(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          nav.digitar(campo, '111.444.777-35'); await nav.avancar(600);
          const com = aviso.hidden;
          nav.digitar(campo, '111.444.777-3');
          return {com, depois: aviso.hidden};
        """, **self._tela())
        self.assertEqual((r["com"], r["depois"]), (False, True))

    def test_sem_repetido_nao_ha_aviso(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          nav.digitar(campo, '529.982.247-25'); await nav.avancar(600);
          return {escondido: aviso.hidden};
        """, **self._tela(achado={"repetido": False}))
        self.assertTrue(r["escondido"])

    def test_salvar_pergunta_e_cancelar_a_pergunta_nao_envia(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          preencherObrigatorios();
          nav.digitar(campo, '111.444.777-35'); await nav.avancar(600);
          nav.clicar(form.querySelector('button[type="submit"]'));
          await nav.aguardar();
          return {perguntas: nav.confirmacoes, envios: nav.envios.length, aviso: aviso.hidden};
        """, **self._tela(), confirmar=False)
        self.assertEqual(r["envios"], 0)
        self.assertEqual(r["perguntas"], ["Já existe um cliente ativo com este CPF/CNPJ: <i>Fulano</i> de Tal.\n\nCadastrar mesmo assim?"])
        self.assertFalse(r["aviso"])

    def test_responder_sim_envia_o_cadastro(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          preencherObrigatorios();
          nav.digitar(campo, '111.444.777-35'); await nav.avancar(600);
          nav.clicar(form.querySelector('button[type="submit"]'));
          await nav.aguardar();
          return {envios: nav.envios.length, documento: nav.envios.length ? nav.envios[0].campos.cpf_cnpj : null};
        """, **self._tela(), confirmar=True)
        self.assertEqual((r["envios"], r["documento"]), (1, "111.444.777-35"))

    def test_se_a_consulta_falhar_o_cadastro_segue_sem_aviso(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, self._preencher() + """
          preencherObrigatorios();
          nav.digitar(campo, '111.444.777-35'); await nav.avancar(600);
          nav.clicar(form.querySelector('button[type="submit"]'));
          await nav.aguardar();
          return {perguntas: nav.confirmacoes.length, envios: nav.envios.length, escondido: aviso.hidden};
        """, url=URL + "/clientes/novo", respostas=[("/clientes/documento-repetido.json", {"status": 500, "corpo": "erro"})])
        self.assertEqual((r["perguntas"], r["envios"], r["escondido"]), (0, 1, True))

    def test_a_mascara_do_cep_poe_o_hifen_sozinha(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes/novo").corpo, """
          const cep = document.getElementById('cep');
          const saida = [];
          for (const digitado of ['1301', '13010', '130100', '13010-000', '13010000999', 'ab12c']) { nav.digitar(cep, digitado); saida.push(cep.value); }
          return {saida};
        """, url=URL + "/clientes/novo")
        self.assertEqual(r["saida"], ["1301", "13010", "13010-0", "13010-000", "13010-000", "12"])


@precisa_de_node
class TestAFilaDeRevisao(BaseDaFila):
    """13 e 14. A Fila de revisão: os atalhos de teclado (a lógica que decide está testada à parte, em test_fila_ritmo_e_quadro) e o lugar guardado depois de cada ação."""

    def _montar(self):
        self._catalogo("Plataforma da fila")
        self.itens = [self._item_aberto(f"Item da fila {n}") for n in range(4)]
        return self._pedido("GET", "/pendencias").corpo

    def _base(self):
        return """
          const linhas = () => Array.from(document.querySelectorAll('#form-lote tbody tr')).filter(tr => tr.querySelector('.chk-pendencia'));
          const emFoco = () => linhas().filter(tr => tr.classList.contains('fila-em-foco')).map(tr => tr.querySelector('.chk-pendencia').value);
          const ids = () => linhas().map(tr => tr.querySelector('.chk-pendencia').value);
        """

    def test_j_e_k_andam_pelas_linhas_e_param_nas_pontas(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const ordem = ids(), passos = [];
          nav.tecla(document.body, 'k'); passos.push(emFoco());                  // sem linha em foco, o k vai para a última
          nav.tecla(document.body, 'j'); passos.push(emFoco());                  // e o j, na última, fica nela
          for (let i = 0; i < 10; i++) nav.tecla(document.body, 'k');
          passos.push(emFoco());                                                   // sobe até a primeira e para
          nav.tecla(document.body, 'j'); passos.push(emFoco());
          return {ordem, passos, total: linhas().length};
        """, url=URL + "/pendencias")
        ordem = r["ordem"]
        self.assertGreaterEqual(r["total"], 4)
        self.assertEqual(r["passos"], [[ordem[-1]], [ordem[-1]], [ordem[0]], [ordem[1]]])

    def test_x_marca_a_linha_em_foco_e_o_botao_de_lote_conta(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const botao = document.getElementById('btn-resolver-lote');
          const antes = {texto: botao.textContent, desabilitado: botao.disabled};
          nav.tecla(document.body, 'j'); nav.tecla(document.body, 'x');
          nav.tecla(document.body, 'j'); nav.tecla(document.body, 'x');
          const duas = {texto: botao.textContent, desabilitado: botao.disabled, marcadas: document.querySelectorAll('.chk-pendencia:checked').length};
          nav.tecla(document.body, 'x');
          return {antes, duas, depoisDeDesmarcar: botao.textContent};
        """, url=URL + "/pendencias")
        self.assertEqual(r["antes"], {"texto": "Marcar selecionados como resolvidos", "desabilitado": True})
        self.assertEqual(r["duas"], {"texto": "Marcar 2 selecionados como resolvidos", "desabilitado": False, "marcadas": 2})
        self.assertEqual(r["depoisDeDesmarcar"], "Marcar 1 selecionado como resolvido")

    def test_nao_age_enquanto_a_pessoa_digita_nem_com_ctrl(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const busca = document.getElementById('campo-busca-da-fila');
          busca.focus();
          nav.tecla(busca, 'j');
          const digitando = emFoco();
          document.activeElement.blur();
          nav.tecla(document.body, 'j', {ctrlKey: true});
          return {digitando, comCtrl: emFoco()};
        """, url=URL + "/pendencias")
        self.assertEqual((r["digitando"], r["comCtrl"]), ([], []))

    def test_a_barra_leva_o_foco_para_a_busca(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, """
          const livre = nav.tecla(document.body, '/');
          return {livre, foco: document.activeElement.id};
        """, url=URL + "/pendencias")
        self.assertEqual((r["livre"], r["foco"]), (False, "campo-busca-da-fila"))

    def test_o_r_resolve_a_linha_em_foco_e_clicar_numa_linha_a_poe_em_foco(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const segunda = linhas()[1];
          nav.clicar(segunda.querySelector('td'));
          const emFocoDepoisDoClique = emFoco();
          nav.tecla(document.body, 'r');
          const e = nav.envios[0];
          return {emFocoDepoisDoClique, id: segunda.querySelector('.chk-pendencia').value, envio: e ? {acao: e.acao, botao: e.botao && e.botao.getAttribute('formaction')} : null};
        """, url=URL + "/pendencias", confirmar=True)
        self.assertEqual(r["emFocoDepoisDoClique"], [r["id"]])
        self.assertIsNotNone(r["envio"], "o r clica no botão de resolver da linha em foco")
        self.assertTrue(r["envio"]["acao"].endswith("/resolver"))

    def test_marcar_todas_marca_as_que_se_veem_e_o_lote_sem_marcadas_nao_envia(self):
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const todas = document.getElementById('marcar-todas'), botao = document.getElementById('btn-resolver-lote'), form = document.getElementById('form-lote');
          nav.enviar(form);
          const semMarcar = {envios: nav.envios.length, alertas: nav.alertas.slice()};
          nav.clicar(todas);
          const marcadas = document.querySelectorAll('.chk-pendencia:checked').length;
          return {semMarcar, marcadas, total: linhas().length, texto: botao.textContent, habilitado: !botao.disabled};
        """, url=URL + "/pendencias")
        self.assertEqual(r["semMarcar"], {"envios": 0, "alertas": ["Selecione ao menos um item."]})
        self.assertEqual(r["marcadas"], r["total"])
        self.assertTrue(r["habilitado"])
        self.assertIn(f"Marcar {r['total']} selecionados como resolvidos", r["texto"])

    def test_depois_de_uma_acao_a_tela_volta_na_linha_seguinte(self):
        corpo = self._montar()
        guardado = rodar_na_tela(corpo, self._base() + """
          const ordem = ids(), segunda = linhas()[1];
          segunda.getBoundingClientRect = () => ({top: 300});
          nav.clicar(segunda.querySelector('button[formaction$="/resolver"]'));
          return {ordem, salvo: window.sessionStorage.getItem('fila-lugar'), envios: nav.envios.length};
        """, url=URL + "/pendencias", confirmar=True)
        self.assertEqual(guardado["envios"], 1)
        ordem = guardado["ordem"]
        salvo = json.loads(guardado["salvo"])
        self.assertEqual((salvo["atual"], salvo["proxima"]), (f"p:{ordem[1]}", f"p:{ordem[2]}"))
        self.assertEqual(salvo["topo"], 300)
        # o servidor resolve a linha e a tela volta com o aviso: a linha seguinte fica em foco e a tela rola até ela
        pendencia = self._sql("SELECT id FROM revisao_pendente WHERE id=?", int(ordem[1]))[0][0]
        self._pedido("POST", f"/pendencias/{pendencia}/resolver")
        volta = self._pedido("GET", "/pendencias?msg=Item+resolvido.&tipo=success").corpo
        r = rodar_na_tela(volta, self._base() + """
          return {emFoco: emFoco(), rolagens: nav.rolagensDaJanela.length, ids: ids()};
        """, url=URL + "/pendencias?msg=Item+resolvido.&tipo=success", opcoes={"sessionStorage": {"fila-lugar": guardado["salvo"]}})
        self.assertNotIn(ordem[1], r["ids"], "a linha resolvida saiu da fila")
        self.assertEqual(r["emFoco"], [ordem[2]])
        self.assertEqual(r["rolagens"], 1)

    def test_sem_o_aviso_ou_depois_de_muito_tempo_o_lugar_guardado_nao_vale(self):
        corpo = self._montar()
        ordem = rodar_na_tela(corpo, self._base() + "return ids();", url=URL + "/pendencias")
        salvo = json.dumps({"chave": "/pendencias?", "atual": f"p:{ordem[0]}", "proxima": f"p:{ordem[1]}", "topo": 200, "em": AGORA})
        sem_aviso = rodar_na_tela(corpo, self._base() + "return {emFoco: emFoco(), rolagens: nav.rolagensDaJanela.length};", url=URL + "/pendencias", opcoes={"sessionStorage": {"fila-lugar": salvo}})
        self.assertEqual((sem_aviso["emFoco"], sem_aviso["rolagens"]), ([], 0))
        velho = json.dumps({"chave": "/pendencias?", "atual": f"p:{ordem[0]}", "proxima": f"p:{ordem[1]}", "topo": 200, "em": AGORA - 200000})
        com_aviso_velho = rodar_na_tela(corpo, self._base() + "return {emFoco: emFoco()};", url=URL + "/pendencias?msg=ok&tipo=success", opcoes={"sessionStorage": {"fila-lugar": velho}})
        self.assertEqual(com_aviso_velho["emFoco"], [])


    def test_so_a_linha_em_foco_tem_botao_azul(self):
        """UI-04 (22/12/2026): nas linhas o botão nasce neutro; o principal da linha em foco (clique, teclado ou Tab) fica azul, e volta a ser neutro quando o foco muda de linha."""
        corpo = self._montar()
        r = rodar_na_tela(corpo, self._base() + """
          const azuis = () => linhas().map(tr => Array.from(tr.querySelectorAll('.btn-primary')).map(b => b.textContent.trim()));
          const passos = [azuis()];
          nav.clicar(linhas()[1].querySelector('td')); passos.push(azuis());
          nav.tecla(document.body, 'j'); passos.push(azuis());
          linhas()[0].querySelector('.fila-acao input').dispatchEvent(new window.Event('focusin', {bubbles: true})); passos.push(azuis());
          return {passos, neutros: linhas()[1].querySelector('.fila-acao button').className};
        """, url=URL + "/pendencias")
        azul = ["Aceitar"]                                                              # a linha tem sugestão: o principal é ela, e o "Ligar ao equipamento" ao lado fica neutro
        self.assertEqual(r["passos"], [[[], [], [], []], [[], azul, [], []], [[], [], azul, []], [azul, [], [], []]])
        self.assertEqual(r["neutros"], "btn btn-ghost btn-sm")


@precisa_de_node
class TestONavegadorDeMentira(unittest.TestCase):
    """O próprio navegador de mentira tem de se comportar como o de verdade nas coisas que os scripts usam, senão os testes acima não valem nada."""

    PAGINA = pagina_minima("""
      <main id="m" class="a b"><section class="s"><p id="p1" data-um-dois="x" hidden>um</p><p id="p2" class="alvo">dois <b>forte</b></p></section>
        <form id="f" method="post" action="/enviar" data-confirma="Certo?">
          <input name="nome" value="Ana" required><input name="nome" value="Bia"><input type="checkbox" name="cx" value="s" checked><input type="checkbox" name="cy" value="n">
          <select name="uf" id="uf"><option value="">--<option value="SP" selected>Minas<option value="SP">São Paulo</select>
          <textarea name="obs">linha</textarea><button type="submit" name="acao" value="a">A</button><button type="submit" name="acao" value="b">B</button></form>
        <template id="t"><li class="item">x</li><li class="item">y</li></template><ul id="lista"></ul></main>""")

    def _rodar(self, cenario, **extra):
        return rodar_na_tela(self.PAGINA, cenario, scripts_da_tela=False, **extra)

    def test_os_seletores_que_os_scripts_usam(self):
        r = self._rodar("""
          const q = (s) => Array.from(document.querySelectorAll(s)).map(e => e.id || e.tag);
          return {
            descendente: q('#m .s p'), filho: q('#m > .s'), neto_nao_e_filho: q('#m > p'), classes: q('.a.b'), atributo: q('p[data-um-dois]'), igual: q('input[name="nome"]'),
            semCaixa: q('form[method="POST" i]'), nao: q('input:not([type="checkbox"]):not([name="nome"])'), lista: q('#p1, #p2'), marcado: q('input:checked').length,
            fechar: document.getElementById('p2').closest('main').id, combina: document.getElementById('p2').matches('section .alvo'), primeiro: document.querySelector('p').id,
          };
        """)
        self.assertEqual(r["descendente"], ["p1", "p2"])
        self.assertEqual((r["filho"], r["neto_nao_e_filho"], r["classes"], r["atributo"]), (["section"], [], ["m"], ["p1"]))
        self.assertEqual((r["igual"], r["semCaixa"], r["lista"]), (["input", "input"], ["f"], ["p1", "p2"]))
        self.assertEqual(r["nao"], [])
        self.assertEqual((r["marcado"], r["fechar"], r["combina"], r["primeiro"]), (1, "m", True, "p1"))

    def test_o_html_sem_fechar_o_option_e_o_template(self):
        r = self._rodar("""
          const uf = document.getElementById('uf');
          const t = document.getElementById('t').content.cloneNode(true);
          document.getElementById('lista').appendChild(t);
          return {opcoes: uf.options.map(o => [o.value, o.textContent]), valor: uf.value, itens: document.querySelectorAll('#lista .item').length, sobrou: document.getElementById('t').childNodes.length,
                  html: document.getElementById('p2').innerHTML, texto: document.getElementById('p2').textContent};
        """)
        self.assertEqual(r["opcoes"], [["", "--"], ["SP", "Minas"], ["SP", "São Paulo"]])
        self.assertEqual((r["valor"], r["itens"], r["sobrou"]), ("SP", 2, 0))
        self.assertEqual((r["html"], r["texto"]), ("dois <b>forte</b>", "dois forte"))

    def test_os_eventos_descem_na_captura_e_sobem_na_bolha_e_param_quando_mandado(self):
        r = self._rodar("""
          const ordem = [], alvo = document.getElementById('p2');
          document.addEventListener('click', () => ordem.push('doc-captura'), true);
          document.getElementById('m').addEventListener('click', () => ordem.push('main-bolha'));
          alvo.addEventListener('click', (e) => { ordem.push('alvo'); });
          document.addEventListener('click', () => ordem.push('doc-bolha'));
          nav.clicar(alvo);
          const completa = ordem.slice(); ordem.length = 0;
          document.getElementById('m').addEventListener('click', (e) => e.stopPropagation(), {once: true});
          nav.clicar(alvo);
          const parou = ordem.slice(); ordem.length = 0;
          nav.clicar(alvo);
          return {completa, parou, depoisDoOnce: ordem.slice()};
        """)
        self.assertEqual(r["completa"], ["doc-captura", "alvo", "main-bolha", "doc-bolha"])
        self.assertEqual(r["parou"], ["doc-captura", "alvo", "main-bolha"], "o stopPropagation do main corta o que vem depois")
        self.assertEqual(r["depoisDoOnce"], ["doc-captura", "alvo", "main-bolha", "doc-bolha"])

    def test_o_formulario_e_o_que_ele_envia(self):
        r = self._rodar("""
          const f = document.getElementById('f');
          const botaoB = f.querySelectorAll('button')[1];
          document.addEventListener('submit', (e) => { e.preventDefault(); }, {once: true});
          nav.clicar(botaoB);
          const barrado = nav.envios.length;
          nav.clicar(botaoB);
          const e = nav.envios[0];
          return {barrado, acao: e.acao, dados: e.dados, nomeDoCampo: f.elements.nome.length, porNome: f.elements.uf.value, obs: f.elements.obs.value, form: botaoB.form === f, fd: Array.from(new window.FormData(f).entries())};
        """)
        self.assertEqual(r["barrado"], 0)
        self.assertEqual(r["acao"], "/enviar")
        self.assertEqual(r["dados"], [["nome", "Ana"], ["nome", "Bia"], ["cx", "s"], ["uf", "SP"], ["obs", "linha"], ["acao", "b"]])
        self.assertEqual((r["nomeDoCampo"], r["porNome"], r["obs"], r["form"]), (2, "SP", "linha", True))
        self.assertEqual(r["fd"], [["nome", "Ana"], ["nome", "Bia"], ["cx", "s"], ["uf", "SP"], ["obs", "linha"]])

    def test_campo_obrigatorio_vazio_barra_o_envio_e_avisa(self):
        r = self._rodar("""
          const f = document.getElementById('f'), nome = f.querySelector('input[required]'), avisos = [];
          document.addEventListener('invalid', (e) => avisos.push(e.target.name), true);
          nome.value = '';
          nav.clicar(f.querySelector('button'));
          const barrado = {envios: nav.envios.length, avisos: avisos.slice(), valido: nome.validity.valid, faltando: nome.validity.valueMissing};
          nome.setCustomValidity('Ruim.');
          nome.value = 'Ana';
          return {barrado, customizado: nome.validity.customError, mensagem: nome.validationMessage};
        """)
        self.assertEqual(r["barrado"], {"envios": 0, "avisos": ["nome"], "valido": False, "faltando": True})
        self.assertEqual((r["customizado"], r["mensagem"]), (True, "Ruim."))

    def test_dataset_estilo_e_classes(self):
        r = self._rodar("""
          const p = document.getElementById('p1');
          p.dataset.outroValor = '7'; delete p.dataset.umDois;
          p.style.display = 'none'; p.style.setProperty('margin-top', '4px');
          const alvo = document.getElementById('p2');
          alvo.classList.add('x'); alvo.classList.toggle('alvo'); alvo.classList.toggle('y', true);
          return {dataset: p.getAttribute('data-outro-valor'), semUmDois: p.hasAttribute('data-um-dois'), estilo: p.getAttribute('style'), cssText: p.style.cssText, classes: alvo.className,
                  escondido: p.hidden, naoMexido: document.getElementById('m').style.display};
        """)
        self.assertEqual((r["dataset"], r["semUmDois"], r["estilo"], r["classes"], r["escondido"], r["naoMexido"]), ("7", False, "display: none; margin-top: 4px", "x y", True, ""))

    def test_o_tempo_e_virtual_e_a_ordem_dos_temporizadores_vale(self):
        r = self._rodar("""
          const ordem = [];
          window.setTimeout(() => ordem.push('b'), 200); window.setTimeout(() => ordem.push('a'), 100); const c = window.setTimeout(() => ordem.push('cancelado'), 150); window.clearTimeout(c);
          const id = window.setInterval(() => ordem.push('i'), 100);
          await nav.avancar(99); const em99 = ordem.slice();
          await nav.avancar(1); const em100 = ordem.slice();
          await nav.avancar(250); window.clearInterval(id);
          const agora = window.Date.now();
          await nav.avancar(1000);
          return {em99, em100, ordem, passou: window.Date.now() - agora, pendentes: nav.temporizadoresPendentes()};
        """)
        self.assertEqual((r["em99"], r["em100"]), ([], ["a", "i"]))
        self.assertEqual(r["ordem"], ["a", "i", "b", "i", "i"])
        self.assertEqual((r["passou"], r["pendentes"]), (1000, 0))

    def test_script_que_da_erro_aparece_no_resultado_e_falha_o_teste(self):
        with self.assertRaises(AssertionError) as dentro:
            rodar_na_tela(self.PAGINA, "document.addEventListener('click', () => { throw new Error('quebrou'); }); nav.clicar(document.body); return 1;", scripts_da_tela=False)
        self.assertIn("quebrou", str(dentro.exception))
        r = rodar_na_tela(self.PAGINA, "document.addEventListener('click', () => { throw new Error('quebrou'); }); nav.clicar(document.body); return nav.erros.length;", scripts_da_tela=False, erros_esperados=True)
        self.assertEqual(r, 1)

    def test_um_seletor_que_o_navegador_de_mentira_nao_conhece_nao_passa_calado(self):
        with self.assertRaises(AssertionError) as dentro:
            rodar_na_tela(self.PAGINA, "return document.querySelectorAll('p:nth-child(2)').length;", scripts_da_tela=False)
        self.assertIn("não suportada", str(dentro.exception))


class TestOReadmeDoCod04(unittest.TestCase):
    def test_o_readme_explica_o_navegador_de_mentira(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Os scripts das telas têm teste do que fazem**")[1].split("\n- **")[0]
        for esperado in ("COD-04", "tests/ajuda_navegador.js", "tests/ajuda_navegador.py", "tests/test_scripts_das_telas.py", "nav.clicar", "nav.avancar", "nav.ocultar", "rodar_na_tela"):
            self.assertIn(esperado, trecho)

    def test_cada_um_dos_15_comportamentos_tem_sua_classe_de_teste(self):
        fonte = Path(__file__).read_text(encoding="utf-8")
        for classe in ("TestMenuDoCelular", "TestTrocaDeTema", "TestBuscaDoMenu", "TestDicaDoPontoDeInterrogacao", "TestMenuDeExportar", "TestRodinhaNoCampoDeDinheiro", "TestConfirmacaoAntesDeExcluir",
                       "TestBuscaDeClienteNoFinanceiro", "TestListaDeUnidadesNaOrdemDeServico", "TestNovoContrato", "TestNovoRelatorio", "TestAvisoDeDocumentoRepetido", "TestAFilaDeRevisao", "TestVoltarDepoisDeSair"):
            self.assertIn(f"class {classe}(", fonte)



@precisa_de_node
class TestVoltarDepoisDeSair(BaseComServidor):
    """COD-06. Depois de "Sair", o botão Voltar mostrava a última tela com os dados. O sistema NÃO manda `no-store` (decisão do dono em outubro: o Voltar continua como sempre); quando a tela volta do
    histórico, o script a esconde e confere o login: logado, ela reaparece como estava; saiu, a tela é recarregada e o servidor leva ao login."""

    LOGADO = ("/relogio.json", {"agora": 1795262400000, "tolerancia_minutos": 5}, {"redirect": "manual"})
    SAIU = ("/relogio.json", {"status": 0, "tipo": "opaqueredirect", "corpo": ""}, {"redirect": "manual"})
    OUTRO_PEDIDO = ("/relogio.json", {"agora": 1795262400000, "tolerancia_minutos": 5})                 # o relógio da própria tela, sem a opção `redirect`

    def _pagina(self):
        return self._pedido("GET", "/clientes").corpo

    def _estado(self):
        return """
          const raiz = document.documentElement;
          const conferencias = () => nav.pedidos.filter(p => p.init && p.init.redirect === 'manual');
          const voltarDoHistorico = (persistida) => window.dispatchEvent(Object.assign(new window.Event('pageshow'), {persisted: persistida}));
        """

    def test_tela_aberta_do_jeito_normal_nao_confere_nada(self):
        r = rodar_na_tela(self._pagina(), self._estado() + "await nav.avancar(100); return {conferencias: conferencias().length, visibilidade: raiz.style.visibility, recarregou: nav.navegacoes};",
                          url=URL + "/clientes", respostas=[self.LOGADO, self.OUTRO_PEDIDO])
        self.assertEqual((r["conferencias"], r["visibilidade"], r["recarregou"]), (0, "", []))

    def test_voltando_da_memoria_a_tela_some_ate_o_servidor_dizer_que_a_pessoa_continua_logada(self):
        r = rodar_na_tela(self._pagina(), self._estado() + """
          voltarDoHistorico(true);
          const durante = raiz.style.visibility;
          await nav.aguardar();
          return {durante, depois: raiz.style.visibility, conferencias: conferencias().map(p => ({url: p.url, opcoes: p.init})), recarregou: nav.navegacoes};
        """, url=URL + "/clientes", respostas=[self.LOGADO, self.OUTRO_PEDIDO])
        self.assertEqual((r["durante"], r["depois"], r["recarregou"]), ("hidden", "", []))
        self.assertEqual(r["conferencias"], [{"url": "/relogio.json", "opcoes": {"credentials": "same-origin", "cache": "no-store", "redirect": "manual"}}])

    def test_voltando_da_memoria_depois_de_sair_a_tela_fica_escondida_e_recarrega_para_o_login(self):
        r = rodar_na_tela(self._pagina(), self._estado() + """
          voltarDoHistorico(true);
          await nav.aguardar();
          await nav.avancar(5000);
          return {visibilidade: raiz.style.visibility, recarregou: nav.navegacoes};
        """, url=URL + "/clientes", respostas=[self.SAIU, self.OUTRO_PEDIDO])
        self.assertEqual(r["recarregou"], ["(recarregar)"])
        self.assertEqual(r["visibilidade"], "hidden", "a tela guardada não reaparece nem com o tempo: quem a troca é o login")

    def test_a_tela_montada_de_novo_pelo_historico_tambem_confere(self):
        saiu = rodar_na_tela(self._pagina(), self._estado() + "await nav.aguardar(); return {visibilidade: raiz.style.visibility, recarregou: nav.navegacoes, conferencias: conferencias().length};",
                             url=URL + "/clientes", respostas=[self.SAIU, self.OUTRO_PEDIDO], opcoes={"tipoDeNavegacao": "back_forward"})
        self.assertEqual((saiu["conferencias"], saiu["recarregou"], saiu["visibilidade"]), (1, ["(recarregar)"], "hidden"))
        logado = rodar_na_tela(self._pagina(), self._estado() + "await nav.aguardar(); return {visibilidade: raiz.style.visibility, recarregou: nav.navegacoes, conferencias: conferencias().length};",
                               url=URL + "/clientes", respostas=[self.LOGADO, self.OUTRO_PEDIDO], opcoes={"tipoDeNavegacao": "back_forward"})
        self.assertEqual((logado["conferencias"], logado["recarregou"], logado["visibilidade"]), (1, [], ""))

    def test_recarregar_ou_abrir_de_novo_nao_confere(self):
        for tipo in ("reload", "navigate", "prerender"):
            with self.subTest(tipo=tipo):
                r = rodar_na_tela(self._pagina(), self._estado() + "await nav.aguardar(); return {conferencias: conferencias().length, visibilidade: raiz.style.visibility};",
                                  url=URL + "/clientes", respostas=[self.SAIU, self.OUTRO_PEDIDO], opcoes={"tipoDeNavegacao": tipo})
                self.assertEqual((r["conferencias"], r["visibilidade"]), (0, ""))

    def test_servidor_que_nao_responde_nao_deixa_a_tela_escondida_para_sempre(self):
        r = rodar_na_tela(self._pagina(), self._estado() + """
          voltarDoHistorico(true);
          await nav.avancar(2900);
          const antes = raiz.style.visibility;
          await nav.avancar(200);
          return {antes, depois: raiz.style.visibility, recarregou: nav.navegacoes};
        """, url=URL + "/clientes", respostas=[("/relogio.json", {"pendente": True}, {"redirect": "manual"}), self.OUTRO_PEDIDO])
        self.assertEqual((r["antes"], r["depois"], r["recarregou"]), ("hidden", "", []))

    def test_rede_caida_mostra_a_tela_e_nao_recarrega(self):
        r = rodar_na_tela(self._pagina(), self._estado() + """
          voltarDoHistorico(true);
          await nav.aguardar();
          return {visibilidade: raiz.style.visibility, recarregou: nav.navegacoes};
        """, url=URL + "/clientes", respostas=[("/relogio.json", {"erro": True}, {"redirect": "manual"}), self.OUTRO_PEDIDO])
        self.assertEqual((r["visibilidade"], r["recarregou"]), ("", []))

    def test_a_tela_de_login_nunca_confere(self):
        r = rodar_na_tela(self._pedido("GET", "/clientes").corpo, self._estado() + """
          voltarDoHistorico(true);
          await nav.aguardar();
          return {conferencias: conferencias().length, visibilidade: raiz.style.visibility};
        """, url=URL + "/login", respostas=[self.SAIU, self.OUTRO_PEDIDO], opcoes={"tipoDeNavegacao": "back_forward"})
        self.assertEqual((r["conferencias"], r["visibilidade"]), (0, ""))

    def test_o_endereco_conferido_manda_para_o_login_quando_nao_ha_sessao(self):
        sem_sessao = self._pedido("GET", "/relogio.json", cabecalhos_extras={"Cookie": "locacao_sessao=sessao-que-nao-existe"})
        self.assertEqual(sem_sessao.status, 303)
        self.assertTrue(sem_sessao.local.startswith("/login"))
        com_sessao = self._pedido("GET", "/relogio.json")
        self.assertEqual(com_sessao.status, 200)

    def test_o_servidor_continua_sem_no_store_nas_telas_por_decisao_do_dono(self):
        for caminho in ("/clientes", "/financeiro", "/pendencias"):
            self.assertNotIn("no-store", self._pedido("GET", caminho).cabecalhos.get("cache-control", ""), caminho)

    def test_o_readme_explica_a_regra(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Voltar depois de Sair não mostra a tela guardada**")[1].split("\n- **")[0]
        for esperado in ("COD-06", "no-store", "decisão do dono", "back_forward", "/relogio.json", "location.reload", "tests/test_scripts_das_telas.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
