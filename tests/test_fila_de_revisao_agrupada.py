"""Testes do MEL-08 (revisão geral das telas de 10/11/2026): a Fila de revisão agrupada por motivo, com o nome ou o número em cada linha, 40 itens por página e o botão "resolver todos
deste motivo".

No achado, a fila tinha todos os itens numa página só, com os motivos misturados, e linhas sem nome nem número: a um minuto
por item eram horas de trabalho.

O que se trava aqui:
- cada linha diz quem ou qual é (cliente: o nome; contrato: o número e o cliente; item: a descrição, o contrato e o cliente), com o link, e um registro que não existe mais não quebra a tela;
- a lista sai agrupada por motivo (o com mais itens primeiro), com a linha de título de cada grupo e quantos itens ele tem, 40 por página, com a contagem "1 a 40 de N" e os links de
  página que guardam o filtro; a tela inteira deixa de crescer com a fila;
- "Por motivo" resume os motivos (só os do tipo escolhido) e leva a cada um; a tela de um motivo mostra o bloco de "resolver todos";
- "resolver todos deste motivo": só com a confirmação e com o número de itens que a pessoa viu (lista que mudou não é marcada), só os do motivo (e do tipo, se filtrado), tira o selo de
  revisão do que ficou sem pendência, e deixa uma linha na Atividade com quem fez, o motivo e quantos eram;
- resolver um item ou um grupo marcado volta para a mesma tela (o mesmo filtro e a mesma página); sem filtro volta para "/pendencias".

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_de_revisao_agrupada
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import Form

from app.routers import pendencias
from app.routers.pendencias import PAGE_SIZE, url_da_fila
from tests.ajuda_servidor import BaseComServidor


class TestUrlDaFila(unittest.TestCase):
    def test_sem_nada_e_a_fila_inteira(self):
        self.assertEqual(url_da_fila(), "/pendencias")
        self.assertEqual(url_da_fila("", "", 1), "/pendencias")
        self.assertEqual(url_da_fila("", "", "1"), "/pendencias")

    def test_tipo_motivo_e_pagina(self):
        self.assertEqual(url_da_fila("cliente"), "/pendencias?entidade=cliente")
        self.assertEqual(url_da_fila("", "Contrato sem data"), "/pendencias?motivo=Contrato+sem+data")
        self.assertEqual(url_da_fila("locacao", "Contrato sem data", 3), "/pendencias?entidade=locacao&motivo=Contrato+sem+data&pagina=3")
        self.assertEqual(url_da_fila("", "", "2"), "/pendencias?pagina=2")

    def test_o_que_nao_serve_e_ignorado(self):
        self.assertEqual(url_da_fila("tipo-inventado", "", 1), "/pendencias")
        self.assertEqual(url_da_fila("", "x" * 500, 1), "/pendencias")
        self.assertEqual(url_da_fila("", "   ", 1), "/pendencias")
        for pagina in ("abc", "", None, "0", "-3", 0, -3, "1.5", object()):
            self.assertEqual(url_da_fila("", "", pagina), "/pendencias", repr(pagina))

    def test_motivo_com_acento_e_sinais_vai_codificado(self):
        endereco = url_da_fila("", "Item não mapeado & outro? sim=1")
        self.assertEqual(parse_qs(urlsplit(endereco).query)["motivo"], ["Item não mapeado & outro? sim=1"])
        self.assertNotIn(" ", endereco)

    def test_quem_chama_a_rota_direto_recebe_o_padrao_do_form_como_objeto(self):
        self.assertEqual(pendencias._voltar_para_a_fila(Form(""), Form(""), Form("")), "/pendencias")
        self.assertEqual(pendencias._voltar_para_a_fila("cliente", "Motivo", "2"), "/pendencias?entidade=cliente&motivo=Motivo&pagina=2")


class _Base(BaseComServidor):
    # ---- dados de teste
    def _pendencia(self, tipo, entidade_id, motivo, detalhes=""):
        return self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?) RETURNING id", tipo, entidade_id, motivo, detalhes)[0][0]

    def _motivo(self, rotulo="Motivo"):
        return f"{rotulo} {self._n()}"

    def _pendencia_de_cliente(self, motivo, nome=None, detalhes=""):
        cliente = self._cliente(nome)
        return cliente, self._pendencia("cliente", cliente, motivo, detalhes)

    def _contrato_migrado(self, cliente=None, numero=None, revisao="pendente"):
        cliente = cliente or self._cliente()
        return self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_contrato, status_revisao) VALUES (?, 'migrado', 'encerrado', ?, ?) RETURNING id",
                         cliente, numero or f"C-{self._n()}", revisao)[0][0], cliente

    def _item(self, contrato, descricao):
        return self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, ?, 1) RETURNING id", contrato, descricao)[0][0]

    def _abertas(self, motivo):
        return self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND motivo=?", motivo)

    # ---- leitura da tela
    def _tela(self, consulta=""):
        return self._pedido("GET", "/pendencias" + consulta).corpo

    @staticmethod
    def _ids(corpo):
        return [int(i) for i in re.findall(r'name="ids" value="(\d+)"', corpo)]

    @staticmethod
    def _grupos(corpo):
        """Os títulos de grupo da página, na ordem, sem marcação: ['Motivo A · 45 itens', ...]."""
        return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)).strip() for t in re.findall(r'<tr class="fila-grupo"><th colspan="4" scope="colgroup">(.*?)</th></tr>', corpo, re.S)]

    def _com_atividade(self, chamada):
        with self.assertLogs("locacao", level="WARNING") as capturado:
            __import__("logging").getLogger("locacao").warning("(marca de início do teste)")
            chamada()
        return [r.getMessage() for r in capturado.records if r.getMessage().startswith("[ATIVIDADE]")]


class TestOQueCadaLinhaE(_Base):
    def test_cliente_mostra_o_nome_com_link(self):
        motivo = self._motivo()
        cliente, _ = self._pendencia_de_cliente(motivo, "Maria das Dores Construções")
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn(f'<a href="/clientes/{cliente}"><strong>Maria das Dores Construções</strong></a>', corpo)
        self.assertEqual(corpo.count(f'href="/clientes/{cliente}"'), 1)              # o do próprio item: um só link (o nome)

    def test_contrato_mostra_o_numero_e_o_cliente(self):
        motivo = self._motivo()
        contrato, cliente = self._contrato_migrado(self._cliente("José Ferreira"), "CT-2020-077")
        self._pendencia("locacao", contrato, motivo, "A planilha não trazia a data deste contrato.")
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn(f'<a class="numero-do-contrato" href="/locacoes/{contrato}"><strong>CT-2020-077</strong></a>', corpo)
        self.assertIn(f'<a href="/clientes/{cliente}">José Ferreira</a>', corpo)

    def test_item_mostra_a_descricao_o_contrato_e_o_cliente(self):
        motivo = self._motivo()
        contrato, cliente = self._contrato_migrado(self._cliente("Ana Souza"), "CT-2021-010")
        item = self._item(contrato, "Cavalete fachadeiro 1,5 m")
        self._pendencia("locacao_item", item, motivo, "Cavalete fachadeiro 1,5 m")
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn("<strong>Cavalete fachadeiro 1,5 m</strong>", corpo)
        self.assertIn(f'no contrato <a class="numero-do-contrato" href="/locacoes/{contrato}">CT-2021-010</a>', corpo)
        self.assertIn(f'<a href="/clientes/{cliente}">Ana Souza</a>', corpo)

    def test_contrato_sem_cliente_so_mostra_o_numero(self):
        motivo = self._motivo()
        contrato = self._sql("INSERT INTO locacoes (origem, status_operacional, numero_contrato, status_revisao) VALUES ('migrado', 'encerrado', 'CT-SEM-CLIENTE', 'pendente') RETURNING id")[0][0]
        self._pendencia("locacao", contrato, motivo)
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn("<strong>CT-SEM-CLIENTE</strong>", corpo)

    def test_registro_que_nao_existe_mais_nao_quebra_a_tela(self):
        motivo = self._motivo()
        self._pendencia("locacao", 987654321, motivo)
        self._pendencia("locacao_item", 987654322, motivo)
        self._pendencia("cliente", 987654323, motivo)
        pedido = self._pedido("GET", "/pendencias?motivo=" + quote(motivo))
        self.assertEqual(pedido.status, 200)
        self.assertIn("Contrato que não existe mais", pedido.corpo)
        self.assertIn("Item sem descrição", pedido.corpo)
        self.assertIn("Cadastro sem nome", pedido.corpo)
        self.assertNotIn("None", pedido.corpo)

    def test_nome_com_marcacao_vai_escapado(self):
        motivo = self._motivo()
        self._pendencia_de_cliente(motivo, "<script>alert(1)</script> & Cia")
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertNotIn("<script>alert(1)", corpo)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; Cia", corpo)

    def test_as_citacoes_da_limpeza_continuam_virando_links(self):
        motivo = self._motivo()
        a, b = self._cliente("Maria"), self._cliente("Maria")
        self._pendencia("cliente", a, motivo, f"O mesmo nome está em 2 cadastros: [cliente:{a}], [cliente:{b}].")
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn(f'<a href="/clientes/{b}">ver cadastro {b} →</a>', corpo)
        self.assertNotIn("[cliente:", corpo)


class TestAgrupadaEPaginada(_Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._pronto = False

    def _cenario(self):
        """45 itens de um motivo (itens de contrato), 5 de outro (contratos) e 3 de um terceiro (clientes): 53 no total, 2 páginas."""
        cls = type(self)
        if cls._pronto:
            return cls._c
        grande, medio, pequeno = "Item não mapeado ao catálogo", "Contrato sem data", "Nome de cliente muito longo"
        contrato, _ = self._contrato_migrado(self._cliente("Cliente do contrato grande"), "CT-GRANDE")
        itens = [self._pendencia("locacao_item", self._item(contrato, f"Peça avulsa {i:02d}"), grande, f"Peça avulsa {i:02d}") for i in range(45)]
        contratos = [self._pendencia("locacao", self._contrato_migrado(numero=f"CT-MEDIO-{i}")[0], medio) for i in range(5)]
        clientes = [self._pendencia_de_cliente(pequeno)[1] for i in range(3)]
        cls._c, cls._pronto = {"grande": grande, "medio": medio, "pequeno": pequeno, "itens": itens, "contratos": contratos, "clientes": clientes}, True
        return cls._c

    def test_a_primeira_pagina_tem_40_itens_na_ordem_do_guia(self):
        c = self._cenario()
        corpo = self._tela()
        self.assertEqual(len(self._ids(corpo)), PAGE_SIZE)
        self.assertEqual(self._grupos(corpo), ["Contrato sem data · 5 itens Ver só estes", "Item não mapeado ao catálogo · 45 itens Ver só estes"])
        self.assertEqual(set(self._ids(corpo)), set(c["contratos"]) | set(sorted(c["itens"], reverse=True)[:35]))
        self.assertIn("página 1 de 2", corpo)
        self.assertIn("1 a 40 de 53 itens.", re.sub(r"\s+", " ", corpo))

    def test_a_segunda_pagina_repete_o_titulo_do_grupo_e_traz_os_outros_motivos(self):
        c = self._cenario()
        corpo = self._tela("?pagina=2")
        self.assertEqual(len(self._ids(corpo)), 13)
        self.assertEqual(self._grupos(corpo), ["Item não mapeado ao catálogo · 45 itens Ver só estes", "Nome de cliente muito longo · 3 itens Ver só estes"])
        self.assertIn("página 2 de 2", corpo)
        self.assertIn("41 a 53 de 53 itens.", re.sub(r"\s+", " ", corpo))
        primeira = set(self._ids(self._tela()))
        self.assertTrue(primeira.isdisjoint(self._ids(corpo)), "um item não pode aparecer em duas páginas")
        self.assertEqual(primeira | set(self._ids(corpo)), set(c["itens"]) | set(c["contratos"]) | set(c["clientes"]))

    def test_dentro_do_motivo_o_mais_novo_vem_primeiro(self):
        c = self._cenario()
        ids = self._ids(self._tela())
        self.assertEqual(ids, sorted(c["contratos"], reverse=True) + sorted(c["itens"], reverse=True)[:PAGE_SIZE - 5])

    def test_a_ordem_e_a_do_guia_e_nao_a_do_tamanho(self):
        """O motivo com mais itens (45) vem DEPOIS do que o guia manda fazer primeiro (Contrato sem data, 5 itens), e os "errados" vêm depois dos que "faltam"."""
        self._cenario()
        grupos = self._grupos(self._tela()) + self._grupos(self._tela("?pagina=2"))
        nomes = [g.split(" · ")[0] for g in grupos]
        self.assertEqual(nomes, ["Contrato sem data", "Item não mapeado ao catálogo", "Item não mapeado ao catálogo", "Nome de cliente muito longo"])

    def test_pagina_fora_do_que_existe_abre_a_primeira_ou_a_ultima(self):
        self._cenario()
        self.assertEqual(self._ids(self._tela("?pagina=99")), self._ids(self._tela("?pagina=2")))
        self.assertEqual(self._ids(self._tela("?pagina=0")), self._ids(self._tela()))
        self.assertEqual(self._ids(self._tela("?pagina=-5")), self._ids(self._tela()))

    def test_links_de_pagina_guardam_o_filtro(self):
        self._cenario()
        corpo = self._tela("?motivo=" + quote("Item não mapeado ao catálogo"))
        self.assertIn('href="?motivo=Item%20n%C3%A3o%20mapeado%20ao%20cat%C3%A1logo&amp;pagina=2"', corpo.replace("+", "%20"))
        self.assertIn("página 1 de 2", corpo)

    def test_links_de_pagina_guardam_o_tipo(self):
        self._cenario()
        corpo = self._tela("?entidade=locacao_item")
        self.assertRegex(corpo, r'href="\?entidade=locacao_item&(amp;)?pagina=2"')
        corpo = self._tela("?entidade=locacao_item&motivo=" + quote("Item não mapeado ao catálogo") + "&pagina=2")
        self.assertRegex(corpo, r'href="\?entidade=locacao_item&(amp;)?motivo=[^"]*&(amp;)?pagina=1"')

    def test_com_uma_pagina_so_nao_ha_paginacao(self):
        c = self._cenario()
        corpo = self._tela("?motivo=" + quote(c["medio"]))
        self.assertNotIn('class="pagination"', corpo)
        self.assertNotIn("contagem-da-fila", corpo)
        self.assertNotIn('class="pagination"', self._tela("?entidade=cliente"))

    def test_a_pagina_nao_cresce_com_a_fila(self):
        """O achado: a fila inteira numa página só. Agora cada página tem no máximo 40 linhas, então o tamanho é o de 40 e não o de toda a fila."""
        self._cenario()
        corpo = self._tela()
        self.assertEqual(corpo.count('name="ids"'), PAGE_SIZE)
        self.assertLess(len(corpo.encode("utf-8")), 120_000)        # 40 linhas com os campos e formulários de correção; uma fila de centenas de itens em uma página só passava de 400 kb

    def test_o_botao_todos_conta_a_fila_inteira(self):
        self._cenario()
        corpo = self._tela("?entidade=cliente")
        self.assertRegex(corpo, r'href="/pendencias">Todos \(53\)</a>')
        self.assertRegex(corpo, r'entidade=locacao_item">[^<]*\(45\)</a>')

    def test_por_onde_comecar_separa_os_motivos_em_grupos_com_o_link_de_cada_um(self):
        self._cenario()
        corpo = self._tela()
        guia = re.search(r'<div id="guia-da-fila" class="card">.*?</div>\s*(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S).group(0)
        grupos = re.findall(r'<div class="fila-grupo-guia" id="grupo-(\w+)">', guia)
        self.assertEqual(grupos, ["faltam", "errados"])                                          # só os grupos que têm motivo, na ordem do guia
        faltam = re.search(r'<div class="fila-grupo-guia" id="grupo-faltam">.*?</ul>', guia, re.S).group(0)
        linhas = re.findall(r"<strong>([^<]+)</strong><span class=.faint.> · ([^<]*)</span>.*?<span class=.num mono.>([^<]*)</span>\s*<span class=.actions.><a [^>]*href=.([^\"']*)", faltam, re.S)
        self.assertEqual([(m, t, n) for m, t, n, _ in linhas], [("Contrato sem data", "Contrato", "5"), ("Item não mapeado ao catálogo", "Item de contrato", "45")])
        self.assertEqual(linhas[1][3], "/pendencias?motivo=Item%20n%C3%A3o%20mapeado%20ao%20cat%C3%A1logo")
        self.assertIn("A planilha antiga não trazia a data deste contrato", faltam)                # o que é
        self.assertIn("Informe a data do contrato, olhando o papel", faltam)                        # o que fazer

    def test_por_motivo_so_mostra_os_do_tipo_escolhido(self):
        self._cenario()
        corpo = self._tela("?entidade=cliente")
        guia = re.search(r'<div id="guia-da-fila" class="card">.*?</div>\s*(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S).group(0)
        self.assertIn("Nome de cliente muito longo", guia)
        self.assertNotIn("Item não mapeado", guia)
        self.assertIn("entidade=cliente&amp;motivo=", guia)
        self.assertEqual(len(self._ids(corpo)), 3)

    def test_a_tela_de_um_motivo_mostra_so_ele_e_o_bloco_de_resolver_todos(self):
        c = self._cenario()
        corpo = self._tela("?motivo=" + quote(c["medio"]))
        self.assertEqual(sorted(self._ids(corpo)), sorted(c["contratos"]))
        self.assertNotIn('id="guia-da-fila"', corpo)
        self.assertIn('id="motivo-escolhido"', corpo)
        self.assertIn("A planilha antiga não trazia a data deste contrato", re.search(r'id="guia-do-motivo".*?</div>\s*</div>', corpo, re.S).group(0))
        self.assertIn("5 itens abertos com este motivo", corpo)
        bloco = re.search(r'<form method="post" action="/pendencias/resolver-motivo".*?</form>', corpo, re.S).group(0)
        self.assertIn('<input type="hidden" name="quantos" value="5">', bloco)
        self.assertIn('<input type="hidden" name="motivo" value="Contrato sem data">', bloco)
        self.assertIn('<input type="hidden" name="entidade" value="">', bloco)
        self.assertIn("Marcar os 5 itens como resolvidos", corpo)
        self.assertRegex(corpo, r'<input type="checkbox" name="confirmar" value="1" required>')
        self.assertEqual(self._grupos(corpo), ["Contrato sem data · 5 itens"])                  # no motivo já escolhido não tem o "Ver só estes"

    def test_motivo_sem_item_aberto_diz_que_nao_ha(self):
        self._cenario()
        corpo = self._tela("?motivo=" + quote("Motivo que nunca existiu"))
        self.assertEqual(self._ids(corpo), [])
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertNotIn("form-resolver-motivo", corpo)
        self.assertIn("0 itens abertos com este motivo", corpo)

    def test_o_motivo_com_texto_enorme_no_endereco_nao_e_motivo(self):
        self._cenario()
        corpo = self._tela("?motivo=" + "x" * 500)
        self.assertEqual(len(self._ids(corpo)), PAGE_SIZE)                                       # vale como sem filtro de motivo

    def test_um_item_so_com_o_motivo_usa_o_singular(self):
        motivo = self._motivo("Motivo único")
        self._pendencia_de_cliente(motivo)
        corpo = self._tela("?motivo=" + quote(motivo))
        self.assertIn("1 item aberto com este motivo", corpo)
        self.assertIn("Marcar o item como resolvido", corpo)
        self.assertIn("Conferi o item e quero tirar ele da fila", corpo)

    def test_o_marcar_todas_vale_so_para_a_pagina(self):
        self._cenario()
        corpo = self._tela()
        self.assertIn('aria-label="Marcar todos os itens desta página"', corpo)
        self.assertIn("Os itens marcados valem só para esta página.", corpo)


class TestResolverTodosDoMotivo(_Base):
    def _resolver(self, motivo, quantos, confirmar="1", tipo=""):
        return self._pedido("POST", "/pendencias/resolver-motivo", {"motivo": motivo, "quantos": quantos, "confirmar": confirmar, "entidade": tipo})

    def _fila(self, n, tipo="cliente", rotulo="Motivo"):
        motivo = self._motivo(rotulo)
        ids = []
        for _ in range(n):
            if tipo == "cliente":
                ids.append(self._pendencia_de_cliente(motivo)[1])
            else:
                ids.append(self._pendencia("locacao", self._contrato_migrado()[0], motivo))
        return motivo, ids

    def test_marca_todos_do_motivo_e_so_eles(self):
        motivo, ids = self._fila(7)
        outro, ids_de_outro = self._fila(3)
        r = self._resolver(motivo, "7")
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/pendencias", "success"))
        self.assertEqual(r.msg, f"7 itens com o motivo “{motivo}” marcados como resolvidos.")
        self.assertEqual(self._abertas(motivo), 0)
        self.assertEqual(self._abertas(outro), 3)                                              # o outro motivo não foi tocado
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=1 AND id IN (%s)" % ",".join(map(str, ids))), 7)

    def test_a_mensagem_de_um_item_so_usa_o_singular(self):
        motivo, _ = self._fila(1)
        self.assertEqual(self._resolver(motivo, "1").msg, f"1 item com o motivo “{motivo}” marcado como resolvido.")

    def test_sem_a_confirmacao_nada_e_marcado(self):
        motivo, _ = self._fila(4)
        for confirmar in ("", "   "):
            r = self._resolver(motivo, "4", confirmar=confirmar)
            self.assertEqual((r.tipo, r.caminho), ("danger", "/pendencias"))
            self.assertIn("Marque a confirmação", r.msg)
            self.assertIn("Nada foi marcado", r.msg)
        self.assertEqual(self._abertas(motivo), 4)
        self.assertEqual(parse_qs(urlsplit(self._resolver(motivo, "4", confirmar="").local).query).get("tipo", [""])[0], "danger")
        self.assertIn(quote(motivo, safe="").replace("%20", "+"), self._resolver(motivo, "4", confirmar="").local)       # volta para a tela do motivo

    def test_lista_que_mudou_nao_e_marcada(self):
        motivo, ids = self._fila(5)
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", ids[0])             # outra pessoa resolveu um item enquanto a tela estava aberta
        r = self._resolver(motivo, "5")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("A lista mudou desde que você abriu a tela (eram 5 itens, agora são 4)", r.msg)
        self.assertEqual(self._abertas(motivo), 4)
        outro, _ = self._fila(2)
        self._pendencia_de_cliente(outro)                                                    # apareceu um item novo
        r = self._resolver(outro, "2")
        self.assertIn("eram 2 itens, agora são 3", r.msg)
        self.assertEqual(self._abertas(outro), 3)

    def test_numero_visto_ausente_ou_torto_nao_marca(self):
        motivo, _ = self._fila(3)
        for quantos in ("", "abc", "-3", "3.0", "três", " "):
            r = self._resolver(motivo, quantos)
            self.assertEqual(r.tipo, "danger", quantos)
            self.assertIn("A lista mudou", r.msg)
        self.assertEqual(self._abertas(motivo), 3)

    def test_motivo_ausente_ou_enorme_ou_que_nao_existe(self):
        r = self._resolver("", "1")
        self.assertEqual((r.tipo, r.caminho), ("danger", "/pendencias"))
        self.assertIn("Escolha o motivo", r.msg)
        r = self._resolver("x" * 500, "1")
        self.assertIn("Escolha o motivo", r.msg)
        r = self._resolver("Motivo que nunca existiu", "1")
        self.assertIn("Nenhum item aberto com este motivo", r.msg)

    def test_motivo_que_ja_foi_resolvido_diz_que_nao_ha_item_aberto(self):
        motivo, _ = self._fila(2)
        self.assertEqual(self._resolver(motivo, "2").tipo, "success")
        r = self._resolver(motivo, "2")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Nenhum item aberto com este motivo", r.msg)

    def test_o_tipo_da_tela_limita_o_que_e_marcado(self):
        motivo = self._motivo("Mesmo motivo nos dois tipos")
        for _ in range(2):
            self._pendencia_de_cliente(motivo)
        for _ in range(3):
            self._pendencia("locacao", self._contrato_migrado()[0], motivo)
        r = self._resolver(motivo, "2", tipo="cliente")                                      # a tela filtrada por cliente viu 2
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND motivo=? AND entidade_tipo='locacao'", motivo), 3)
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE resolvido=0 AND motivo=? AND entidade_tipo='cliente'", motivo), 0)
        r = self._resolver(motivo, "3")                                                      # sem filtro de tipo: o que sobrou
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._abertas(motivo), 0)

    def test_tipo_inventado_e_ignorado_e_vale_todos(self):
        motivo, _ = self._fila(2)
        self.assertEqual(self._resolver(motivo, "2", tipo="tipo-inventado").tipo, "success")
        self.assertEqual(self._abertas(motivo), 0)

    def test_tira_o_selo_de_revisao_de_quem_ficou_sem_pendencia(self):
        motivo = self._motivo()
        sem_outra, _ = self._contrato_migrado(revisao="pendente")
        com_outra, _ = self._contrato_migrado(revisao="pendente")
        self._pendencia("locacao", sem_outra, motivo)
        self._pendencia("locacao", com_outra, motivo)
        self._pendencia("locacao", com_outra, self._motivo("Outro motivo do mesmo contrato"))        # este contrato ainda tem outra pendência aberta
        cliente = self._sql("INSERT INTO clientes (nome, origem, status_revisao) VALUES ('Cliente em revisão', 'sistema', 'pendente') RETURNING id")[0][0]
        self._pendencia("cliente", cliente, motivo)
        self._resolver(motivo, "3")
        self.assertEqual(self._um("SELECT status_revisao FROM locacoes WHERE id=?", sem_outra), "confirmado")
        self.assertEqual(self._um("SELECT status_revisao FROM locacoes WHERE id=?", com_outra), "pendente")
        self.assertEqual(self._um("SELECT status_revisao FROM clientes WHERE id=?", cliente), "confirmado")

    def test_deixa_uma_linha_na_atividade_com_quem_o_motivo_e_quantos(self):
        motivo, _ = self._fila(4)
        linhas = self._com_atividade(lambda: self._resolver(motivo, "4"))
        self.assertEqual(linhas, [f"[ATIVIDADE] Itens da fila de revisão marcados como resolvidos de uma vez por admin: 4 itens com o motivo “{motivo}”. Nenhum dado foi corrigido; os itens só saíram da fila."])

    def test_o_que_foi_recusado_nao_deixa_linha_na_atividade(self):
        motivo, _ = self._fila(2)
        self.assertEqual(self._com_atividade(lambda: (self._resolver(motivo, "2", confirmar=""), self._resolver(motivo, "9"))), [])

    def test_a_atividade_acha_quem_marcou(self):
        from app.utils.apresentacao import _PADRAO_USUARIO_NA_MENSAGEM
        texto = "Itens da fila de revisão marcados como resolvidos de uma vez por admin: 4 itens com o motivo “Contrato sem data”. Nenhum dado foi corrigido."
        self.assertEqual(_PADRAO_USUARIO_NA_MENSAGEM.search(texto).group(1), "admin")


class TestResolverUmEVoltarParaATela(_Base):
    def test_resolver_um_item_volta_para_o_mesmo_filtro_e_pagina(self):
        motivo = self._motivo()
        pid = self._pendencia_de_cliente(motivo)[1]
        r = self._pedido("POST", f"/pendencias/{pid}/resolver", {"entidade": "cliente", "motivo": motivo, "pagina": "3"})
        self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, "/pendencias", "success", "Item marcado como resolvido."))
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["entidade"], consulta["motivo"], consulta["pagina"]), (["cliente"], [motivo], ["3"]))

    def test_sem_filtro_volta_para_a_fila_de_sempre(self):
        pid = self._pendencia_de_cliente(self._motivo())[1]
        r = self._pedido("POST", f"/pendencias/{pid}/resolver")
        self.assertEqual((r.caminho, r.tipo), ("/pendencias", "success"))
        self.assertEqual(set(parse_qs(urlsplit(r.local).query)) - {"msg", "tipo", "sig"}, set())

    def test_o_que_nao_serve_no_formulario_e_ignorado(self):
        pid = self._pendencia_de_cliente(self._motivo())[1]
        r = self._pedido("POST", f"/pendencias/{pid}/resolver", {"entidade": "tipo-inventado", "motivo": "x" * 500, "pagina": "abc"})
        self.assertEqual(set(parse_qs(urlsplit(r.local).query)) - {"msg", "tipo", "sig"}, set())
        self.assertEqual(r.tipo, "success")

    def test_item_que_nao_existe_volta_para_a_mesma_tela_com_o_aviso(self):
        r = self._pedido("POST", "/pendencias/999999999/resolver", {"motivo": "Algum motivo", "pagina": "2"})
        self.assertEqual((r.tipo, r.caminho), ("danger", "/pendencias"))
        self.assertIn("Item não encontrado", r.msg)
        self.assertEqual(parse_qs(urlsplit(r.local).query)["motivo"], ["Algum motivo"])

    def test_resolver_um_grupo_marcado_volta_para_a_mesma_tela(self):
        motivo = self._motivo()
        ids = [self._pendencia_de_cliente(motivo)[1] for _ in range(3)]
        r = self._pedido("POST", "/pendencias/resolver-lote", {"ids": ids[:2], "entidade": "cliente", "motivo": motivo, "pagina": "2"})
        self.assertEqual((r.caminho, r.tipo, r.msg), ("/pendencias", "success", "2 itens marcados como resolvidos."))
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["entidade"], consulta["motivo"], consulta["pagina"]), (["cliente"], [motivo], ["2"]))
        self.assertEqual(self._abertas(motivo), 1)

    def test_o_lote_sem_filtro_volta_para_a_fila_de_sempre(self):
        ids = [self._pendencia_de_cliente(self._motivo())[1] for _ in range(2)]
        r = self._pedido("POST", "/pendencias/resolver-lote", {"ids": ids})
        self.assertEqual((r.caminho, r.tipo), ("/pendencias", "success"))
        self.assertEqual(set(parse_qs(urlsplit(r.local).query)) - {"msg", "tipo", "sig"}, set())

    def test_a_tela_manda_o_filtro_e_a_pagina_junto_com_cada_botao(self):
        motivo = self._motivo()
        self._pendencia_de_cliente(motivo)
        corpo = self._tela_de(motivo)
        formulario = re.search(r'<form method="post" action="/pendencias/resolver-lote" id="form-lote">(.*?)<table>', corpo, re.S).group(1)
        self.assertIn('<input type="hidden" name="entidade" value="">', formulario)
        self.assertIn(f'<input type="hidden" name="motivo" value="{motivo}">', formulario)
        self.assertIn('<input type="hidden" name="pagina" value="1">', formulario)

    def _tela_de(self, motivo):
        return self._pedido("GET", "/pendencias?motivo=" + quote(motivo)).corpo


class TestAvisoENaoFiltro(_Base):
    """`tipo` é a palavra do aviso do sistema ("success", "danger"...) e era também o filtro da fila: depois de resolver um item a fila abria VAZIA, com o aviso em cima."""

    def test_a_fila_nao_fica_vazia_depois_de_resolver_um_item(self):
        motivo = self._motivo()
        a, b = self._pendencia_de_cliente(motivo)[1], self._pendencia_de_cliente(motivo)[1]
        r = self._pedido("POST", f"/pendencias/{a}/resolver")
        tela = self._pedido("GET", r.local)
        self.assertIn("Item marcado como resolvido.", tela.corpo)
        self.assertEqual(self._ids(tela.corpo).count(b), 1, "o outro item da fila sumiu da tela depois do aviso")

    def test_resolver_com_filtro_mostra_o_aviso_e_continua_no_filtro(self):
        motivo = self._motivo()
        a, b = self._pendencia_de_cliente(motivo)[1], self._pendencia_de_cliente(motivo)[1]
        r = self._pedido("POST", f"/pendencias/{a}/resolver", {"entidade": "cliente", "motivo": motivo, "pagina": "1"})
        tela = self._pedido("GET", r.local)
        self.assertIn("Item marcado como resolvido.", tela.corpo)
        self.assertEqual(self._ids(tela.corpo), [b])
        self.assertIn('id="motivo-escolhido"', tela.corpo)

    def test_o_aviso_no_endereco_nao_vira_filtro(self):
        motivo = self._motivo()
        pid = self._pendencia_de_cliente(motivo)[1]
        for aviso in ("success", "danger", "warning", "info"):
            corpo = self._tela(f"?tipo={aviso}&msg=algo&sig=x")
            self.assertIn(pid, self._ids(corpo), aviso)

    def test_o_endereco_antigo_com_tipo_continua_valendo(self):
        motivo = self._motivo()
        cliente, pid_cliente = self._pendencia_de_cliente(motivo)
        pid_contrato = self._pendencia("locacao", self._contrato_migrado()[0], motivo)
        self.assertEqual(self._ids(self._tela("?tipo=cliente&motivo=" + quote(motivo))), [pid_cliente])
        self.assertEqual(self._ids(self._tela("?tipo=locacao&motivo=" + quote(motivo))), [pid_contrato])

    def test_entidade_vale_mais_que_o_tipo_antigo(self):
        motivo = self._motivo()
        _, pid_cliente = self._pendencia_de_cliente(motivo)
        pid_contrato = self._pendencia("locacao", self._contrato_migrado()[0], motivo)
        self.assertEqual(self._ids(self._tela("?entidade=locacao&tipo=cliente&motivo=" + quote(motivo))), [pid_contrato])

    def test_entidade_inventada_vale_todas(self):
        motivo = self._motivo()
        _, pid = self._pendencia_de_cliente(motivo)
        self.assertEqual(self._ids(self._tela("?entidade=inventada&motivo=" + quote(motivo))), [pid])


class TestFilaVazia(_Base):
    def test_a_mensagem_de_fila_vazia_continua(self):
        self._sql("DELETE FROM revisao_pendente")
        corpo = self._pedido("GET", "/pendencias").corpo
        self.assertIn("Nenhum item na fila de revisão.", corpo)
        self.assertNotIn("guia-da-fila", corpo)
        self.assertNotIn("btn-resolver-lote", corpo)

    def test_filtro_sem_resultado_diz_o_que_fazer(self):
        self._sql("DELETE FROM revisao_pendente")
        corpo = self._pedido("GET", "/pendencias?tipo=cliente").corpo
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertIn('<a href="/pendencias">Ver a fila inteira</a>', corpo)


if __name__ == "__main__":
    unittest.main()
