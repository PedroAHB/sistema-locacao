"""UI-03 (22/12/2026): a pergunta antes de excluir, cancelar, inativar ou desfazer aparece na janela do próprio sistema (um <dialog> montado pelo base.js), não na caixa do navegador.

O que se trava: o título diz o nome do registro, o texto diz o que sai junto e o botão diz a ação; o cursor começa no botão que não faz nada; Esc e Cancelar não mudam nada; confirmar envia UMA vez,
pelo mesmo botão e com `confirmado=1`; os atalhos da tela de trás não valem com a janela aberta; e nenhum script volta a usar `confirm` ou `alert`. O servidor continua recusando sem a confirmação
(tests/test_confirmacao_no_servidor.py) e num navegador sem <dialog> vale o `confirm` (tests/test_scripts_das_telas.py roda assim).

Rodar com:
    python -m unittest tests.test_janela_de_pergunta
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_navegador import pagina_minima, precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
SCRIPTS = sorted((RAIZ / "app" / "static" / "js").glob("*.js"))
URL = "http://127.0.0.1:8740"
JANELA = """
          const janela = () => document.querySelector('dialog.janela');
          const foto = () => { const j = janela(); const [nao, sim] = Array.from(j.querySelectorAll('button')); const t = j.querySelector('#janela-texto');
            return {aberta: j.open, titulo: j.querySelector('#janela-titulo').textContent, texto: t.hidden ? '' : t.textContent, nao: nao.textContent, sim: sim.hidden ? '' : sim.textContent, cor: sim.className,
                    foco: document.activeElement.textContent}; };
          const responder = async (i) => { nav.clicar(janela().querySelectorAll('button')[i]); await nav.aguardar(); };
"""


def _na_janela(html, cenario, **extra):
    return rodar_na_tela(html, JANELA + cenario, opcoes={"janela": True, **extra.pop("opcoes", {})}, **extra)


@precisa_de_node
class TestAJanela(unittest.TestCase):
    EXCLUIR = pagina_minima('<form method="post" action="/x/1/editar"><input name="motivo" value="m"><button type="submit">Salvar</button>'
                            '<button type="submit" name="acao" value="apagar" class="btn btn-danger" formaction="/x/1/excluir" data-confirma="Este contrato tem R$ 1.200,00 de pagamento. Excluir apaga tudo. Excluir mesmo assim?"'
                            ' data-confirma-titulo="Excluir o contrato 2026-7?" data-confirma-acao="Excluir contrato">Excluir</button></form>')

    def _rodar(self, cenario, html=None):
        return _na_janela(html or self.EXCLUIR, cenario, scripts=["base.js"], scripts_da_tela=False)

    def test_titulo_texto_botoes_e_onde_o_cursor_comeca(self):
        r = self._rodar("nav.clicar(document.querySelectorAll('button')[1]); await nav.aguardar(); return {f: foto(), envios: nav.envios.length, confirms: nav.confirmacoes.length};")
        self.assertEqual(r["f"], {"aberta": True, "titulo": "Excluir o contrato 2026-7?", "texto": "Este contrato tem R$ 1.200,00 de pagamento. Excluir apaga tudo.", "nao": "Cancelar", "sim": "Excluir contrato",
                                  "cor": "btn btn-danger", "foco": "Cancelar"})
        self.assertEqual((r["envios"], r["confirms"]), (0, 0))

    def test_confirmar_envia_uma_vez_pelo_mesmo_botao_e_com_o_campo(self):
        r = self._rodar("""
          const b = document.querySelectorAll('button')[1];
          nav.clicar(b); await nav.aguardar(); await responder(1);
          return {n: nav.envios.length, acao: nav.envios[0].acao, campos: nav.envios[0].todos, aberta: janela().open, travado: b.disabled, sobra: 'respondido' in b.form.dataset};
        """)
        self.assertEqual((r["n"], r["acao"], r["aberta"], r["travado"], r["sobra"]), (1, "/x/1/excluir", False, True, False))
        self.assertEqual((r["campos"]["confirmado"], r["campos"]["acao"]), (["1"], ["apagar"]))

    def test_cancelar_e_esc_nao_mudam_nada_e_da_para_tentar_de_novo(self):
        r = self._rodar("""
          const b = document.querySelectorAll('button')[1];
          nav.clicar(b); await nav.aguardar(); await responder(0);
          const cancelou = {envios: nav.envios.length, travado: b.disabled, campo: b.form.querySelector('[name="confirmado"]') !== null, foco: janela().open};
          nav.clicar(b); await nav.aguardar(); nav.tecla(document.activeElement, 'Escape'); await nav.aguardar();
          const esc = {envios: nav.envios.length, travado: b.disabled, aberta: janela().open};
          nav.clicar(b); await nav.aguardar(); await responder(1);
          return {cancelou, esc, envios: nav.envios.length};
        """)
        self.assertEqual(r["cancelou"], {"envios": 0, "travado": False, "campo": False, "foco": False})
        self.assertEqual(r["esc"], {"envios": 0, "travado": False, "aberta": False})
        self.assertEqual(r["envios"], 1)

    def test_um_segundo_envio_com_a_janela_aberta_nao_passa(self):
        r = self._rodar("""
          const b = document.querySelectorAll('button')[1];
          nav.clicar(b); await nav.aguardar(); nav.clicar(b); await nav.aguardar();
          const antes = nav.envios.length; await responder(1);
          return {antes, depois: nav.envios.length};
        """)
        self.assertEqual((r["antes"], r["depois"]), (0, 1))

    def test_cancelar_uma_conta_tem_voltar_do_lado_e_nao_dois_cancelar(self):
        html = pagina_minima('<form method="post" action="/c/1/cancelar" data-confirma="Confirma o cancelamento desta conta?" data-confirma-acao="Cancelar a conta"><button type="submit" class="btn btn-ghost">Cancelar</button></form>')
        r = self._rodar("nav.clicar(document.querySelector('button')); await nav.aguardar(); return foto();", html)
        self.assertEqual((r["titulo"], r["texto"], r["nao"], r["sim"], r["cor"]), ("Confirma o cancelamento desta conta?", "", "Voltar", "Cancelar a conta", "btn btn-primary"))

    def test_a_pergunta_do_comeco_ou_do_fim_vira_o_titulo(self):
        r = self._rodar("""
          const saida = [];
          for (const texto of ['Excluir "Andaime 1.5"? Ele não está em nenhum contrato. Serão apagados junto: 2 unidades. Excluir mesmo assim?', 'Já existe um cliente: Maria.\\n\\nCadastrar mesmo assim?',
                               'Os números não batem (o texto fala em 2). Ligar mesmo assim?', 'Desconto de 35% (R$ 1.050,00 sobre R$ 3.000,00).\\n\\nO desconto está certo?', 'Só um recado.']) {
            window.perguntar(texto); await nav.aguardar(); const f = foto(); saida.push([f.titulo, f.texto]); await responder(0);
          }
          return {saida};
        """)
        self.assertEqual(r["saida"], [
            ['Excluir "Andaime 1.5"?', "Ele não está em nenhum contrato. Serão apagados junto: 2 unidades."], ["Cadastrar mesmo assim?", "Já existe um cliente: Maria."],
            ["Ligar mesmo assim?", "Os números não batem (o texto fala em 2)."], ["O desconto está certo?", "Desconto de 35% (R$ 1.050,00 sobre R$ 3.000,00)."], ["Confirma?", "Só um recado."]])

    def test_o_nome_entra_como_texto_e_nao_como_html(self):
        r = self._rodar("window.perguntar('Certo?', {titulo: 'Inativar <b>Ana</b>?'}); await nav.aguardar(); return {titulo: foto().titulo, negritos: janela().querySelectorAll('b').length};")
        self.assertEqual((r["titulo"], r["negritos"]), ("Inativar <b>Ana</b>?", 0))

    def test_o_recado_tem_um_botao_so(self):
        r = self._rodar("let fim = false; window.avisar('Selecione ao menos um item.').then(() => { fim = true; }); await nav.aguardar(); const f = foto(); await responder(0); return {f, fim, alertas: nav.alertas.length};")
        self.assertEqual((r["f"]["titulo"], r["f"]["texto"], r["f"]["nao"], r["f"]["sim"], r["f"]["foco"]), ("Antes de continuar", "Selecione ao menos um item.", "Entendi", "", "Entendi"))
        self.assertEqual((r["fim"], r["alertas"]), (True, 0))

    def test_os_atalhos_da_tela_de_tras_nao_valem_com_a_janela_aberta(self):
        r = self._rodar("""
          const teclas = []; document.addEventListener('keydown', ev => teclas.push(ev.key));
          window.perguntar('Certo?'); await nav.aguardar();
          nav.tecla(document.activeElement, 'r'); nav.tecla(document.body, 'j');
          return {teclas};
        """)
        self.assertEqual(r["teclas"], ["j"])


@precisa_de_node
class TestNasTelasDeVerdade(BaseComServidor):
    def _abrir(self, caminho, seletor, cenario="return foto();"):
        corpo = self._pedido("GET", caminho).corpo
        return _na_janela(corpo, f"nav.clicar(document.querySelector({seletor!r})); await nav.aguardar();" + cenario, url=URL + caminho)

    def test_o_contrato_diz_o_numero(self):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 1, "mes")])
        self.assertEqual(r.tipo, "success", r.msg)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        f = self._abrir(f"/locacoes/{loc}", 'form[action$="/excluir"] button')
        self.assertEqual((f["titulo"], f["texto"], f["sim"]), (f"Excluir o contrato {numero}?", "Essa ação não pode ser desfeita.", "Excluir contrato"))

    def test_o_cliente_diz_o_nome(self):
        cid = self._cliente("Ana & Filhos")
        f = self._abrir(f"/clientes/{cid}", 'form[action$="/inativar"] button')
        self.assertEqual((f["titulo"], f["texto"], f["sim"], f["cor"]), ("Inativar Ana & Filhos?", "", "Inativar", "btn btn-danger"))

    def test_o_novo_contrato_faz_as_perguntas_uma_de_cada_vez(self):
        """Desconto alto e início mais de 1 ano à frente: duas janelas seguidas; o "não" na segunda não envia, e com os dois "sim" o formulário vai uma vez, com as duas respostas."""
        eq = self._equipamento("Andaime das perguntas")
        corpo = self._pedido("GET", "/calculadora").corpo
        self.assertIn("Andaime das perguntas", corpo)
        r = _na_janela(corpo, """
          const form = document.getElementById('calc-form'), botao = form.querySelector('button[type="submit"]');
          document.getElementById('cliente-id').value = '1';
          form.checkValidity = () => true;                                                                    // o que se testa é a sequência de perguntas, não o preenchimento
          const linha = document.querySelector('.calc-line');
          nav.mudar(linha.querySelector(".l-equip"), String(%d));
          nav.mudar(linha.querySelector('input[name="quantidade"]'), '10');
          nav.digitar(document.getElementById('desconto'), '20');
          nav.mudar(document.getElementById('data-hora-inicio'), '2090-01-01T08:00');
          const respostas = () => [document.getElementById('confirmar-desconto').value, document.getElementById('confirmar-inicio-distante').value];
          nav.clicar(botao); await nav.aguardar();
          const um = foto().titulo; await responder(1);
          const dois = foto().titulo; await responder(0);
          const parou = {envios: nav.envios.length, travado: botao.disabled};
          nav.clicar(botao); await nav.aguardar(); await responder(1); await responder(1);
          return {um, dois, parou, envios: nav.envios.length, respostas: respostas(), aberta: janela().open};
        """ % eq, url=URL + "/calculadora")
        self.assertEqual((r["um"], r["dois"]), ("O desconto está certo?", "A data está certa?"))
        self.assertEqual(r["parou"], {"envios": 0, "travado": False})
        self.assertEqual((r["envios"], r["respostas"], r["aberta"]), (1, ["1", "1"], False))


class TestNinguemVoltaParaACaixaDoNavegador(unittest.TestCase):
    def test_nenhum_script_usa_confirm_nem_alert(self):
        for script in SCRIPTS:
            texto = "\n".join(linha.split("//")[0] if "http" not in linha else linha for linha in script.read_text(encoding="utf-8").splitlines())
            achados = re.findall(r"(?<![\w.])(?:confirm|alert)\(", texto)
            self.assertEqual(len(achados), 2 if script.name == "base.js" else 0, f"{script.name}: use perguntar() ou avisar(); a reserva para navegador antigo mora só no base.js")

    def test_as_mensagens_nao_falam_mais_do_ok(self):
        for modelo in MODELOS:
            self.assertNotIn("Aperte OK", modelo.read_text(encoding="utf-8"), modelo.name)

    def test_titulo_e_acao_so_existem_junto_de_uma_pergunta(self):
        for modelo in MODELOS:
            texto = modelo.read_text(encoding="utf-8")
            if "data-confirma-titulo=" in texto or "data-confirma-acao=" in texto:
                self.assertRegex(texto, r'data-confirma(-modelo)?="', modelo.name)


if __name__ == "__main__":
    unittest.main()
