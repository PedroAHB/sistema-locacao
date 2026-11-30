"""Testes da segunda rodada de melhorias da Fila de revisão de 12/11/2026 (o "ritmo"): manter o lugar depois de cada ação, o quadro "Mesmo texto" numa linha por grupo (com "Mais opções"), os itens que
já estão nos grupos recolhidos, a barra de progresso e os atalhos de teclado.

O que se trava aqui:
- a barra de progresso: quantos já foram, quantos faltam e quantos hoje (só os resolvidos hoje, por qualquer caminho); o percentual nunca chega a 100 enquanto sobra item aberto;
- os itens que já aparecem num grupo "Mesmo texto" ganham a marca `data-agrupado` (a tela os recolhe; o servidor continua mandando todos) e a tela diz quantos são;
- cada grupo é uma linha: a melhor sugestão (ou o campo do equipamento, sem sugestão) à vista, e o resto em "Mais opções";
- o JavaScript (app/static/js/pendencias.js): as funções que decidem (qual tela é esta, para onde seguir, onde ficar, o que cada tecla faz) rodam no Node; a ligação com a tela é conferida à mão no
  navegador (não há navegador nos testes).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_ritmo_e_quadro
"""
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.database import SCHEMA_PATH  # noqa: E402
from app.routers.pendencias import _progresso_da_fila  # noqa: E402
from app.utils import MOTIVO_ITEM_NAO_MAPEADO  # noqa: E402
from tests.ajuda_fila import BaseDaFila  # noqa: E402

JS_DA_FILA = RAIZ / "app" / "static" / "js" / "pendencias.js"
TELA = "?motivo=" + quote(MOTIVO_ITEM_NAO_MAPEADO)


def _banco():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class TestAFuncaoDoProgresso(unittest.TestCase):
    def setUp(self):
        self.conn = _banco()

    def _resolvido(self, quando):
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido, resolvido_em) VALUES ('cliente', 1, 'm', 1, ?)", (quando,))

    def test_sem_nada_nunca_ha_progresso(self):
        self.assertIsNone(_progresso_da_fila(self.conn, 0, 0))

    def test_o_percentual_arredonda_para_baixo(self):
        self.assertEqual(_progresso_da_fila(self.conn, 3, 4)["percentual"], 57)             # 4 de 7
        self.assertEqual(_progresso_da_fila(self.conn, 1, 299)["percentual"], 99)           # não chega a 100 com item aberto
        self.assertEqual(_progresso_da_fila(self.conn, 250, 4)["percentual"], 1)
        self.assertEqual(_progresso_da_fila(self.conn, 250, 0)["percentual"], 0)

    def test_fila_vazia_vale_cem(self):
        p = _progresso_da_fila(self.conn, 0, 12)
        self.assertEqual((p["percentual"], p["abertos"], p["resolvidos"], p["total"]), (100, 0, 12, 12))

    def test_os_numeros_voltam_como_foram_dados(self):
        p = _progresso_da_fila(self.conn, 3, 4)
        self.assertEqual((p["abertos"], p["resolvidos"], p["total"]), (3, 4, 7))

    def test_hoje_conta_so_o_resolvido_hoje(self):
        self._resolvido(self.conn.execute("SELECT datetime('now','localtime')").fetchone()[0])
        self._resolvido(self.conn.execute("SELECT datetime('now','localtime')").fetchone()[0])
        self._resolvido("2020-01-01 10:00:00")
        self._resolvido(self.conn.execute("SELECT datetime('now','localtime','-1 day')").fetchone()[0])                      # ontem não conta
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido) VALUES ('cliente', 1, 'm', 1)")       # resolvido antes de o sistema guardar a data
        self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido) VALUES ('cliente', 1, 'm', 0)")
        self.assertEqual(_progresso_da_fila(self.conn, 1, 5)["hoje"], 2)


class TestABarraNaTela(BaseDaFila):
    def setUp(self):
        super().setUp()
        self._sql("DELETE FROM revisao_pendente")

    def _resolvido_hoje(self):
        self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido, resolvido_em) VALUES ('cliente', 1, 'm', 1, datetime('now','localtime'))")

    def _resolvido_antigo(self, n=1):
        for _ in range(n):
            self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido, resolvido_em) VALUES ('cliente', 1, 'm', 1, '2020-01-01 10:00:00')")

    def _abertos(self, n):
        for _ in range(n):
            self._pendencia("cliente", self._cliente(), "Nome de cliente muito longo", "x")

    def _bloco(self, consulta=""):
        achado = re.search(r'<div class="fila-progresso" id="progresso-da-fila">.*?</div>\s*</div>', self._tela(consulta), re.S)
        self.assertIsNotNone(achado, "a barra de progresso não está na tela")
        return re.sub(r"\s+", " ", achado.group(0))

    def test_mostra_quantos_ja_foram_quantos_hoje_e_o_percentual(self):
        self._abertos(3)
        self._resolvido_hoje()
        self._resolvido_antigo(2)
        self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, resolvido) VALUES ('cliente', 1, 'm', 1)")       # sem data
        bloco = self._bloco()
        self.assertIn("4 de 7 itens já resolvidos (57%)", bloco)
        self.assertIn("hoje: 1 item resolvido", bloco)
        self.assertIn('role="progressbar"', bloco)
        self.assertIn('aria-valuemin="0" aria-valuemax="7" aria-valuenow="4"', bloco)
        self.assertIn('<span style="width:57%">', bloco)

    def test_plural_de_hoje(self):
        self._abertos(1)
        self._resolvido_hoje(), self._resolvido_hoje()
        self.assertIn("hoje: 2 itens resolvidos", self._bloco())
        self._sql("DELETE FROM revisao_pendente WHERE resolvido=1")
        self.assertIn("hoje: 0 itens resolvidos", self._bloco())

    def test_fila_vazia_diz_que_esta_vazia(self):
        self._resolvido_antigo(3)
        bloco = self._bloco()
        self.assertIn("A fila está vazia: os 3 itens foram resolvidos.", bloco)
        self.assertIn('<span style="width:100%">', bloco)
        self.assertNotIn("itens já resolvidos (", bloco)

    def test_sem_nenhum_item_na_historia_nao_ha_barra(self):
        self.assertNotIn('id="progresso-da-fila"', self._tela())

    def test_o_progresso_acompanha_uma_acao(self):
        self._abertos(2)
        pid = self._pendencia("cliente", self._cliente(), "Nome de cliente muito longo", "x")
        self.assertIn("0 de 3 itens já resolvidos (0%)", self._bloco())
        self._pedido("POST", f"/pendencias/{pid}/resolver", {})
        bloco = self._bloco()
        self.assertIn("1 de 3 itens já resolvidos (33%)", bloco)
        self.assertIn("hoje: 1 item resolvido", bloco)

    def test_a_barra_tambem_aparece_na_aba_resolvidos_e_no_filtro(self):
        self._abertos(1)
        self._resolvido_antigo(1)
        for consulta in ("?situacao=resolvidos", "?entidade=cliente", "?motivo=" + quote("Nome de cliente muito longo")):
            self.assertIn("1 de 2 itens já resolvidos (50%)", self._bloco(consulta), consulta)

    def test_a_dica_dos_atalhos_lista_todas_as_teclas(self):
        self._abertos(1)
        corpo = self._tela()
        dica = re.search(r'<span class="ajuda-texto" role="tooltip" id="ajuda-atalhos-da-fila">(.*?)</span>\s*</span>', corpo, re.S).group(1)
        for tecla in ("j", "k", "x", "a", "r", "/", "n", "?"):
            self.assertIn(f"<strong>{tecla}</strong>", dica, tecla)
        self.assertIn("Depois de cada ação a tela volta para a linha seguinte.", dica)
        self.assertIn('aria-describedby="ajuda-atalhos-da-fila"', corpo)


class TestItensRecolhidosNosGrupos(BaseDaFila):
    def _pagina(self):
        return self._tela(TELA)

    def _marcados(self, corpo):
        """Os ids das pendências cuja caixinha leva a marca `data-agrupado`."""
        return sorted(int(i) for i in re.findall(r'name="ids" value="(\d+)" class="chk-pendencia" aria-label="Marcar este item" data-agrupado="1"', corpo))

    def test_o_item_que_esta_num_grupo_leva_a_marca_e_o_que_esta_sozinho_nao(self):
        a1, a2 = self._item_aberto("Esticadores")[1], self._item_aberto("Esticadores")[1]
        sozinho = self._item_aberto("Pistola de silicone")[1]
        corpo = self._pagina()
        self.assertEqual(self._marcados(corpo), sorted([a1, a2]))
        self.assertIn(sozinho, self._ids(corpo))
        self.assertNotIn(sozinho, self._marcados(corpo))

    def test_o_servidor_continua_mandando_todas_as_linhas(self):
        pids = [self._item_aberto("Esticadores")[1] for _ in range(3)] + [self._item_aberto("Caçamba")[1]]
        self.assertEqual(sorted(self._ids(self._pagina())), sorted(pids))                           # quem recolhe é a tela, nada some do servidor

    def test_o_aviso_diz_quantos_ficaram_recolhidos_e_tem_o_botao(self):
        for _ in range(3):
            self._item_aberto("Esticadores")
        corpo = self._pagina()
        aviso = re.search(r'<p class="faint fila-agrupados" id="aviso-agrupados">(.*?)</p>', corpo, re.S).group(1)
        self.assertIn("3 itens desta página já estão nos grupos “Mesmo texto” acima (ficaram recolhidos: o grupo resolve todos de uma vez).", re.sub(r"\s+", " ", aviso))
        self.assertIn('<button type="button" class="btn btn-ghost btn-sm" id="alternar-agrupados" aria-expanded="false">Mostrar também</button>', corpo)

    def test_sem_grupo_nao_ha_aviso_nem_marca(self):
        self._item_aberto("Esticadores")
        self._item_aberto("Caçamba")
        corpo = self._pagina()
        self.assertNotIn("aviso-agrupados", corpo)
        self.assertNotIn("data-agrupado", corpo)

    def test_na_busca_os_grupos_nao_existem_e_nada_e_marcado(self):
        for _ in range(2):
            self._item_aberto("Esticadores")
        corpo = self._tela(TELA + "&q=esticadores")
        self.assertNotIn('id="mesmo-texto"', corpo)
        self.assertNotIn("data-agrupado", corpo)

    def test_outro_motivo_nao_recebe_a_marca(self):
        for _ in range(2):
            self._item_aberto("Esticadores")
        self.assertNotIn("data-agrupado", self._tela())                                               # a visão "Todos" não mostra o quadro: nenhuma linha é recolhida

    def test_a_grafia_parecida_tambem_conta_como_do_grupo(self):
        a = self._item_aberto("Plataforas metálicas")[1]
        b = self._item_aberto("Plateformas metálicas")[1]
        self.assertEqual(self._marcados(self._pagina()), sorted([a, b]))

    def test_no_singular(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        pids = [self._item_aberto("Esticadores")[1], self._item_aberto("Esticadores")[1]]
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pids[1])                       # sobra um só aberto: já não forma grupo
        self.assertNotIn("aviso-agrupados", self._pagina())


class TestOCssDosItensRecolhidos(unittest.TestCase):
    def test_o_recolhimento_vale_ate_no_celular(self):
        """No celular a tabela da Fila vira cartões (`display:block` com seletor de id, mais forte que uma classe): sem `!important` as 40 linhas voltavam a aparecer (achado na conferência de 12/11/2026)."""
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.fila-esconde-agrupados \.fila-no-grupo\{display:none !important;\}")
        self.assertRegex(css, r"#form-lote > \.table-wrap > table > tbody > tr, ")                    # a regra do celular que, sem o !important, passava por cima

    def test_o_quadro_mesmo_texto_vira_cartoes_no_celular(self):
        """Achado de 12/11/2026 a 390 px: o quadro "Mesmo texto" seguia em duas colunas e o campo do equipamento ficava com ~140 px, cortando o texto de dica. No celular cada grupo vira um cartão (como a lista de baixo) e o campo ocupa a linha toda."""
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        inicio = css.index("@media (max-width:700px){\n  #form-lote")                                  # read_text já troca CRLF por LF
        celular = css[inicio:css.index("\n}", inicio)]
        self.assertRegex(celular, r"#mesmo-texto table, #mesmo-texto tbody, #mesmo-texto tr, #mesmo-texto td\{display:block;")
        self.assertIn("#mesmo-texto thead{display:none;}", celular)
        self.assertRegex(celular, r'#mesmo-texto \.fila-acao input\[type="text"\]\{flex:1 1 100%;\}')


class TestQuadroEmUmaLinhaPorGrupo(BaseDaFila):
    def _celula(self, corpo, descricao):
        """A célula "O que fazer" do grupo `descricao` no quadro, dividida em (parte à vista, parte dentro de "Mais opções")."""
        quadro = re.search(r'<div class="card" id="mesmo-texto">.*?(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S).group(0)
        for linha in re.findall(r"<tr>\s*<td><strong>.*?</tr>", quadro, re.S):
            if f"<strong>{descricao}</strong>" in linha:
                antes, _sep, depois = linha.partition('<details class="fila-mais">')
                return antes, depois
        self.fail(f"o grupo {descricao!r} não está no quadro")

    def test_com_sugestao_a_sugestao_fica_a_vista_e_o_resto_em_mais_opcoes(self):
        self._catalogo("Plataforma Metálica")
        for _ in range(2):
            self._item_aberto("Plataforas metálicas")
        a_vista, dentro = self._celula(self._tela(TELA), "Plataforas metálicas")
        self.assertIn("Parece ser <strong>Plataforma Metálica [Teste]</strong>", a_vista)
        self.assertIn("Aceitar para os 2 itens", a_vista)
        self.assertNotIn('class="fila-acao"', a_vista)                                                  # o campo do equipamento vai para dentro
        self.assertIn('class="fila-acao"', dentro)
        self.assertIn("Ligar os 2 itens", dentro)
        for saida in ("Cadastrar como equipamento novo", "É acessório", "Texto sem sentido"):
            self.assertIn(saida, dentro)
            self.assertNotIn(saida, a_vista)

    def test_sem_sugestao_o_campo_do_equipamento_fica_a_vista(self):
        for _ in range(2):
            self._item_aberto("Esticadores")
        a_vista, dentro = self._celula(self._tela(TELA), "Esticadores")
        self.assertIn('class="fila-acao"', a_vista)
        self.assertIn("Ligar os 2 itens", a_vista)
        self.assertNotIn('class="fila-acao"', dentro)                                                   # não repete o campo
        self.assertNotIn("Parece ser", a_vista + dentro)
        for saida in ("Cadastrar como equipamento novo", "É acessório", "Texto sem sentido"):
            self.assertIn(saida, dentro)

    def test_a_segunda_sugestao_vai_para_mais_opcoes(self):
        self._catalogo("Broca Carbeto SDS Plus 10x110x170mm")
        self._catalogo("Broca Carbeto SDS Plus 12x210x270mm")
        for _ in range(2):
            self._item_aberto("Brocas")
        a_vista, dentro = self._celula(self._tela(TELA), "Brocas")
        self.assertEqual(a_vista.count("Parece ser"), 1)
        self.assertEqual(dentro.count("Parece ser"), 1)

    def test_cada_grupo_tem_um_unico_mais_opcoes_fechado(self):
        for texto in ("Esticadores", "Maleta"):
            for _ in range(2):
                self._item_aberto(texto)
        corpo = self._tela(TELA)
        quadro = re.search(r'<div class="card" id="mesmo-texto">.*?(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S).group(0)
        self.assertEqual(len(re.findall(r'<details class="fila-mais">', quadro)), 2)
        self.assertEqual(len(re.findall(r"<tr>\s*<td><strong>", quadro)), 2)
        self.assertNotIn("<details class=\"fila-mais\" open", quadro)
        self.assertEqual(len(re.findall(r"<summary class=\"btn btn-ghost btn-sm\">Mais opções</summary>", quadro)), 2)

    def test_as_acoes_do_grupo_continuam_funcionando_pelos_mesmos_formularios(self):
        eq, rotulo = self._catalogo("Plataforma Metálica")
        itens = [self._item_aberto("Plataforas metálicas") for _ in range(2)]
        quadro = re.search(r'<div class="card" id="mesmo-texto">.*?(?=<form method="post" action="/pendencias/resolver-lote")', self._tela(TELA), re.S).group(0)
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', re.search(r'<form method="post" action="/pendencias/ligar-descricao" class="fila-sugestao">.*?</form>', quadro, re.S).group(0)))
        r = self._pedido("POST", "/pendencias/ligar-descricao", campos)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertTrue(all(self._equipamento_do_item(i) == eq for i, _p, _c in itens))


NODE = shutil.which("node")


def _node(script):
    r = subprocess.run([NODE, "-e", f"const L = require({json.dumps(JS_DA_FILA.as_posix())});\n{script}"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"o JavaScript quebrou ao rodar:\n{r.stderr[-1500:]}")
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "sem o Node.js não dá para rodar o JavaScript da Fila")
class TestOJavaScriptDaFila(unittest.TestCase):
    def test_o_arquivo_tem_sintaxe_valida(self):
        r = subprocess.run([NODE, "--check", str(JS_DA_FILA)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_chave_da_tela_ignora_o_aviso_e_a_ordem_dos_filtros(self):
        r = _node("console.log(JSON.stringify([L.chaveDaTela('/pendencias', '?motivo=x&msg=a&tipo=success&sig=z&entidade=y'), L.chaveDaTela('/pendencias', '?entidade=y&motivo=x'),"
                  "L.chaveDaTela('/pendencias', ''), L.chaveDaTela('/pendencias', '?msg=oi'), L.chaveDaTela('/pendencias', '?pagina=2&de=2010')]))")
        self.assertEqual(r[0], r[1])
        self.assertEqual(r[0], "/pendencias?entidade=y&motivo=x")
        self.assertEqual(r[2], r[3])                                                               # só o aviso: é a tela sem filtro
        self.assertNotEqual(r[0], r[2])
        self.assertEqual(r[4], "/pendencias?de=2010&pagina=2")                                    # a página faz parte de qual tela é

    def test_so_usa_o_lugar_guardado_quando_a_tela_abriu_por_causa_de_uma_acao(self):
        r = _node("console.log(JSON.stringify([L.veioDeUmAviso('?msg=algo&tipo=success&sig=x'), L.veioDeUmAviso('?motivo=x'), L.veioDeUmAviso(''), L.veioDeUmAviso(null)]))")
        self.assertEqual(r, [True, False, False, False])

    def test_para_onde_seguir_depois_de_uma_acao(self):
        r = _node("const ids = ['p:1', 'p:2', 'p:3', 'p:4'];"
                  "console.log(JSON.stringify([L.proximaDepoisDe(ids, 'p:2', ['p:2']), L.proximaDepoisDe(ids, 'p:4', ['p:4']), L.proximaDepoisDe(['p:1'], 'p:1', ['p:1']),"
                  "L.proximaDepoisDe(ids, 'p:1', ['p:1', 'p:2']), L.proximaDepoisDe(ids, 'p:3', ['p:3', 'p:4']), L.proximaDepoisDe(ids, 'p:9', ['p:9']), L.proximaDepoisDe([], 'p:1', []),"
                  "L.proximaDepoisDe(ids, 'p:2', undefined)]))")
        self.assertEqual(r, ["p:3", "p:3", None, "p:3", "p:2", None, None, "p:3"])
        # 1) a seguinte; 2) a última linha: a anterior; 3) a única: nenhuma; 4) pula as que também vão sumir; 5) sem seguinte livre, a anterior livre; 6) linha que não existe; 7) lista vazia; 8) sem lista de descartados

    def test_onde_ficar_quando_a_tela_volta(self):
        r = _node("console.log(JSON.stringify([L.escolherAlvo({atual: 'p:2', proxima: 'p:3'}, ['p:2', 'p:3']), L.escolherAlvo({atual: 'p:2', proxima: 'p:3'}, ['p:3']),"
                  "L.escolherAlvo({atual: 'p:2', proxima: 'p:3'}, ['p:9']), L.escolherAlvo({atual: null, proxima: 'p:3'}, ['p:3']), L.escolherAlvo(null, ['p:3']), L.escolherAlvo({atual: 'p:2'}, undefined)]))")
        self.assertEqual(r, ["p:2", "p:3", None, "p:3", None, None])
        # a própria linha, se ainda está aí (a ação não valeu); senão a seguinte; senão nenhuma

    def test_a_linha_volta_sempre_a_vista(self):
        r = _node("console.log(JSON.stringify([L.topoDesejado(300, 900), L.topoDesejado(5, 900), L.topoDesejado(2000, 900), L.topoDesejado(undefined, 900), L.topoDesejado(-50, 900), L.topoDesejado(300, 100)]))")
        self.assertEqual(r, [300, 80, 740, 120, 80, 80])

    def test_o_que_cada_tecla_faz(self):
        r = _node("const sem = {ctrl: false, meta: false, alt: false}; const t = k => L.acaoDaTecla(k, sem, false);"
                  "console.log(JSON.stringify(['j', 'k', 'x', 'a', 'r', '/', 'n', '?', 'J', 'X'].map(t)))")
        self.assertEqual(r, ["proxima", "anterior", "marcar", "aceitar", "resolver", "buscar", "proximo-motivo", "ajuda", "proxima", "marcar"])

    def test_nao_age_digitando_nem_com_ctrl_alt_ou_cmd_nem_em_teclas_de_outro_tipo(self):
        r = _node("const sem = {ctrl: false, meta: false, alt: false};"
                  "console.log(JSON.stringify([L.acaoDaTecla('r', sem, true), L.acaoDaTecla('r', {ctrl: true}, false), L.acaoDaTecla('r', {meta: true}, false), L.acaoDaTecla('r', {alt: true}, false),"
                  "L.acaoDaTecla('Enter', sem, false), L.acaoDaTecla('Escape', sem, false), L.acaoDaTecla(' ', sem, false), L.acaoDaTecla('constructor', sem, false),"
                  "L.acaoDaTecla('toString', sem, false), L.acaoDaTecla('__proto__', sem, false), L.acaoDaTecla(undefined, sem, false), L.acaoDaTecla('r', undefined, false)]))")
        self.assertEqual(r, [None, None, None, None, None, None, None, None, None, None, None, "resolver"])

    def test_todas_as_teclas_da_dica_existem_no_script(self):
        teclas = _node("console.log(JSON.stringify(Object.keys(L.TECLAS)))")
        self.assertEqual(sorted(teclas), sorted(["j", "k", "x", "a", "r", "/", "n", "?"]))

    def test_o_script_guarda_o_lugar_no_navegador_e_so_o_usa_depois_de_um_aviso(self):
        fonte = JS_DA_FILA.read_text(encoding="utf-8")
        self.assertIn("sessionStorage.setItem(CHAVE_DO_LUGAR", fonte)
        self.assertIn("veioDeUmAviso(location.search)", fonte)
        self.assertIn("'submit'", fonte)
        self.assertIn("catch(e)", fonte)                                                           # sem armazenamento, a tela só volta ao topo


if __name__ == "__main__":
    unittest.main()
