"""Testes das melhorias 2 e 3 da análise da Fila de revisão de 12/11/2026: a sugestão de equipamento (e os grupos de grafias parecidas) e as saídas dos itens que não são do catálogo.

Melhoria 2: ao lado de cada texto aparece o equipamento do catálogo mais parecido, com o botão Aceitar; grafias parecidas ("Plataforas metálicas", "Platafoas metálicas") formam um grupo só no quadro
"Mesmo texto"; o sistema nunca liga sozinho, e quando os números não batem (2 toneladas contra 1 tonelada) a tela avisa e pede confirmação.
Melhoria 3: três saídas para o item que não é do catálogo: "É acessório", "Texto sem sentido" e "Cadastrar como equipamento novo". A decisão fica escrita no item (aba Resolvidos) e na Atividade; o item
continua sem equipamento.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_sugestoes_e_saidas
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import equipamentos as roteador_de_equipamentos  # noqa: E402
from app.utils import DECISAO_ACESSORIO, DECISAO_SEM_SENTIDO, MOTIVO_ITEM_INVALIDO, MOTIVO_ITEM_NAO_MAPEADO  # noqa: E402
from tests.ajuda_fila import BaseDaFila  # noqa: E402

TELA = "?motivo=" + quote(MOTIVO_ITEM_NAO_MAPEADO)


def _quadro(corpo):
    """O quadro "Mesmo texto" da tela (do começo dele até o formulário do lote)."""
    achado = re.search(r'<div class="card" id="mesmo-texto">.*?(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S)
    assert achado, "o quadro Mesmo texto não está na tela"
    return achado.group(0)


def _formularios(trecho, acao):
    """Os formulários do trecho que enviam para `acao`: cada um como {campo escondido: valor} mais "_html"."""
    achados = []
    for m in re.finditer(r'<form method="post" action="%s"[^>]*>.*?</form>' % re.escape(acao), trecho, re.S):
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', m.group(0)))
        campos["_html"] = m.group(0)
        achados.append(campos)
    return achados


class TestSugestaoNaLinha(BaseDaFila):
    def setUp(self):
        super().setUp()
        self.eq, self.rotulo = self._catalogo("Plataforma Metálica")

    def test_texto_parecido_mostra_a_sugestao_e_o_botao_aceitar(self):
        item, pid, _c = self._item_aberto("Plataforas metálicas")
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn(f"Parece ser <strong>{self.rotulo}</strong>", linha)
        self.assertIn("(bem parecido)", linha)
        self.assertRegex(linha, r'<button class="btn btn-primary btn-sm" type="submit" formaction="/pendencias/%d/aceitar" name="equipamento" value="%s">Aceitar</button>' % (pid, re.escape(self.rotulo)))
        self.assertNotIn("Confira os números", linha)

    def test_texto_sem_relacao_nao_tem_sugestao(self):
        _i, pid, _c = self._item_aberto("Suportes")
        linha = self._linha(self._tela(TELA), pid)
        self.assertNotIn("Parece ser", linha)
        self.assertNotIn("/aceitar", linha)

    def test_numero_que_nao_bate_avisa_e_pede_confirmacao(self):
        self._catalogo("Guincho manual 1 tonelada")
        _i, pid, _c = self._item_aberto("Guincho manual 2 toneladas")
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn("Confira os números: o texto fala em 2 e o equipamento em 1.", linha)
        self.assertIn('data-confirma="Os números não batem (o texto fala em 2 e o equipamento em 1). Ligar mesmo assim?"', linha)
        self.assertIn("(parecido)", linha)                                                    # com aviso nunca é "bem parecido"

    def test_contrato_do_sistema_nao_ganha_sugestao(self):
        _i, pid, _c = self._item_aberto("Plataforma Metálica", origem="sistema")
        linha = self._linha(self._tela(TELA), pid)
        self.assertNotIn("Parece ser", linha)
        self.assertIn("Contrato feito no sistema: corrija pela ficha.", linha)

    def test_a_sugestao_vale_tambem_para_o_item_de_descricao_invalida(self):
        _i, pid, _c = self._item_aberto("Plataformas metálicas", motivo=MOTIVO_ITEM_INVALIDO)
        self.assertIn("Parece ser", self._linha(self._tela("?motivo=" + quote(MOTIVO_ITEM_INVALIDO)), pid))

    def test_o_mesmo_texto_so_e_comparado_uma_vez_mas_aparece_em_todas_as_linhas(self):
        pids = [self._item_aberto("Plataformas metálicas")[1] for _ in range(3)]
        corpo = self._tela(TELA)
        for pid in pids:
            self.assertIn("Parece ser", self._linha(corpo, pid))


class TestAceitar(BaseDaFila):
    def setUp(self):
        super().setUp()
        self.eq, self.rotulo = self._catalogo("Barra Diagonal")

    def test_aceitar_liga_o_item_e_resolve_com_a_decisao_escrita(self):
        item, pid, contrato = self._item_aberto("Barras diagonais")
        r = self._pedido("POST", f"/pendencias/{pid}/aceitar", {"equipamento": self.rotulo})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._equipamento_do_item(item), self.eq)
        self.assertFalse(self._aberta(pid))
        self.assertEqual(self._decisao(pid), "Ligado ao equipamento “Barra Diagonal”")
        self.assertEqual(self._selo(contrato), "confirmado")
        self.assertIn("ligado ao equipamento do catálogo", r.msg)

    def test_rotulo_que_nao_existe_nao_liga_nada(self):
        item, pid, _c = self._item_aberto("Barras diagonais")
        r = self._pedido("POST", f"/pendencias/{pid}/aceitar", {"equipamento": "Equipamento que não existe [Teste]"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Escolha um equipamento da lista do catálogo", r.msg)
        self.assertIsNone(self._equipamento_do_item(item))
        self.assertTrue(self._aberta(pid))

    def test_item_ja_resolvido_nao_e_ligado(self):
        item, pid, _c = self._item_aberto("Barras diagonais")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pid)
        r = self._pedido("POST", f"/pendencias/{pid}/aceitar", {"equipamento": self.rotulo})
        self.assertEqual(r.tipo, "danger")
        self.assertIsNone(self._equipamento_do_item(item))

    def test_contrato_do_sistema_nao_e_ligado_pela_fila(self):
        item, pid, _c = self._item_aberto("Barras diagonais", origem="sistema")
        r = self._pedido("POST", f"/pendencias/{pid}/aceitar", {"equipamento": self.rotulo})
        self.assertEqual(r.tipo, "danger")
        self.assertIsNone(self._equipamento_do_item(item))

    def test_volta_para_o_mesmo_ponto_da_fila(self):
        item, pid, _c = self._item_aberto("Barras diagonais")
        r = self._pedido("POST", f"/pendencias/{pid}/aceitar", {"equipamento": self.rotulo, "entidade": "locacao_item", "motivo": MOTIVO_ITEM_NAO_MAPEADO, "pagina": "1", "q": "barras",
                                                                "de": "2015", "ate": "2022", "ordem": "recentes"})
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["entidade"], consulta["motivo"], consulta["q"], consulta["de"], consulta["ate"], consulta["ordem"]),
                         (["locacao_item"], [MOTIVO_ITEM_NAO_MAPEADO], ["barras"], ["2015"], ["2022"], ["recentes"]))

    def test_aceitar_sem_o_campo_nao_quebra(self):
        item, pid, _c = self._item_aberto("Barras diagonais")
        self.assertEqual(self._pedido("POST", f"/pendencias/{pid}/aceitar", {}).tipo, "danger")
        self.assertEqual(self._pedido("POST", "/pendencias/999999/aceitar", {"equipamento": self.rotulo}).tipo, "danger")


class TestGruposDeGrafias(BaseDaFila):
    def setUp(self):
        super().setUp()
        self.eq, self.rotulo = self._catalogo("Plataforma Metálica")
        self.itens = {}
        for texto, quantos in (("Platafoas metálicas", 2), ("Plataforas metálicas", 2), ("Plateformas metálicas", 1)):
            self.itens[texto] = [self._item_aberto(texto) for _ in range(quantos)]
        self.todos = [i for lista in self.itens.values() for i, _p, _c in lista]

    def test_as_tres_grafias_formam_um_grupo_so_com_o_texto_mais_frequente_a_frente(self):
        quadro = _quadro(self._tela(TELA))
        self.assertEqual(len(re.findall(r"<tr>\s*<td><strong>", quadro)), 1)
        self.assertIn("<strong>Platafoas metálicas</strong><div class=\"faint\">5 itens · grafias: Platafoas metálicas (2), Plataforas metálicas (2), Plateformas metálicas (1)", quadro)

    def test_o_formulario_do_grupo_leva_o_numero_de_todos_os_itens(self):
        campos = [f for f in _formularios(_quadro(self._tela(TELA)), "/pendencias/ligar-descricao") if f["descricao"] == "Platafoas metálicas"]
        self.assertTrue(campos)
        self.assertTrue(all(f["quantos"] == "5" for f in campos))

    def test_ligar_o_grupo_liga_as_tres_grafias_e_diz_que_eram_parecidas(self):
        mensagens = []
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._pedido("POST", "/pendencias/ligar-descricao", {"descricao": "Platafoas metálicas", "quantos": "5", "equipamento": self.rotulo})))
        res = r["res"]
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertTrue(all(self._equipamento_do_item(i) == self.eq for i in self.todos))
        self.assertIn("5 itens com o texto “Platafoas metálicas” (e grafias parecidas) ligados ao equipamento", res.msg)
        self.assertTrue(any("(e grafias parecidas)" in m and "5 itens" in m for m in mensagens), mensagens)
        for lista in self.itens.values():
            for _i, pid, _c in lista:
                self.assertFalse(self._aberta(pid))
                self.assertTrue(self._decisao(pid).startswith("Ligado ao equipamento “"))

    def test_o_numero_que_a_pessoa_viu_precisa_bater(self):
        r = self._pedido("POST", "/pendencias/ligar-descricao", {"descricao": "Platafoas metálicas", "quantos": "4", "equipamento": self.rotulo})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("A lista mudou", r.msg)
        self.assertTrue(all(self._equipamento_do_item(i) is None for i in self.todos))

    def test_a_sugestao_do_grupo_tem_o_botao_aceitar_que_liga_todos(self):
        quadro = _quadro(self._tela(TELA))
        aceitar = [f for f in _formularios(quadro, "/pendencias/ligar-descricao") if f.get("equipamento") == self.rotulo]
        self.assertEqual(len(aceitar), 1)
        self.assertIn("Aceitar para os 5 itens", aceitar[0]["_html"])
        res = self._pedido("POST", "/pendencias/ligar-descricao", {k: v for k, v in aceitar[0].items() if k != "_html"})              # o que o navegador mandaria
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertTrue(all(self._equipamento_do_item(i) == self.eq for i in self.todos))

    def test_grafias_com_numeros_diferentes_nunca_formam_um_grupo(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        for _ in range(2):
            self._item_aberto("Guincho manual de 2 toneladas")
            self._item_aberto("Guincho manual de 3 toneladas")
        quadro = _quadro(self._tela(TELA))
        self.assertEqual(len(re.findall(r"<tr>\s*<td><strong>", quadro)), 2)
        self.assertNotIn("grafias:", quadro)

    def test_grafia_sozinha_continua_fora_do_quadro(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._item_aberto("Plataforas metálicas")
        self.assertNotIn('id="mesmo-texto"', self._tela(TELA))

    def test_sugestao_do_grupo_com_numero_diferente_pede_confirmacao(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._catalogo("Guincho manual 1 tonelada")
        for _ in range(2):
            self._item_aberto("Guincho manual 2 toneladas")
        formulario = [f for f in _formularios(_quadro(self._tela(TELA)), "/pendencias/ligar-descricao") if f.get("equipamento", "").startswith("Guincho manual 1 tonelada")][0]
        self.assertIn('data-confirma="Os números não batem (o texto fala em 2 e o equipamento em 1). Ligar os 2 itens mesmo assim?"', formulario["_html"])

    def test_o_endereco_de_cadastrar_equipamento_novo_leva_todos_os_itens_do_grupo(self):
        quadro = _quadro(self._tela(TELA))
        href = re.search(r'href="(/equipamentos/novo\?[^"]*)"', quadro).group(1).replace("&amp;", "&")
        consulta = parse_qs(urlsplit(href).query)
        self.assertEqual(consulta["nome"], ["Platafoas metálicas"])
        self.assertEqual(sorted(int(i) for i in consulta["ligar"][0].split(",")), sorted(self.todos))


class TestSaidasDosItens(BaseDaFila):
    def _decidir(self, pid, decisao, **extra):
        return self._pedido("POST", f"/pendencias/{pid}/decidir", {"decisao": decisao, **extra})

    def test_e_acessorio_resolve_escreve_a_decisao_e_nao_liga_equipamento(self):
        item, pid, contrato = self._item_aberto("Suportes")
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._decidir(pid, "acessorio")))
        res = r["res"]
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertEqual(res.msg, f"Item “Suportes” marcado: {DECISAO_ACESSORIO}.")
        self.assertFalse(self._aberta(pid))
        self.assertEqual(self._decisao(pid), DECISAO_ACESSORIO)
        self.assertIsNone(self._equipamento_do_item(item))                                    # o item continua sem equipamento
        self.assertEqual(self._selo(contrato), "confirmado")
        self.assertTrue(any("admin" in m and "“Suportes”" in m and DECISAO_ACESSORIO in m for m in mensagens), mensagens)

    def test_texto_sem_sentido(self):
        item, pid, _c = self._item_aberto(",", motivo=MOTIVO_ITEM_INVALIDO)
        res = self._decidir(pid, "sem_sentido")
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertEqual(self._decisao(pid), DECISAO_SEM_SENTIDO)
        self.assertIsNone(self._equipamento_do_item(item))

    def test_resolve_todos_os_motivos_abertos_do_mesmo_item(self):
        item, p1, contrato = self._item_aberto("Suportes")
        p2 = self._pendencia("locacao_item", item, MOTIVO_ITEM_INVALIDO, "x")
        self._decidir(p1, "acessorio")
        self.assertFalse(self._aberta(p1))
        self.assertFalse(self._aberta(p2))
        self.assertEqual(self._decisao(p2), DECISAO_ACESSORIO)

    def test_o_selo_do_contrato_so_sai_quando_era_a_ultima_pendencia(self):
        item, pid, contrato = self._item_aberto("Suportes")
        outra = self._pendencia("locacao", contrato, "Contrato sem data", "x")
        self._decidir(pid, "acessorio")
        self.assertEqual(self._selo(contrato), "pendente")
        self.assertTrue(self._aberta(outra))

    def test_decisao_que_nao_existe_e_recusada(self):
        item, pid, _c = self._item_aberto("Suportes")
        for ruim in ("", "apagar", "ACESSORIO", "acessorio; DROP TABLE"):
            r = self._decidir(pid, ruim)
            self.assertEqual(r.tipo, "danger", ruim)
        self.assertTrue(self._aberta(pid))

    def test_item_que_ja_tem_equipamento_nao_pode_ser_decidido(self):
        eq, _r = self._catalogo(f"Equip {self._n()}")
        contrato = self._contrato_migrado()
        item = self._item(contrato, "Suportes", equipamento=eq)
        pid = self._pendencia("locacao_item", item, MOTIVO_ITEM_NAO_MAPEADO, "x")
        r = self._decidir(pid, "acessorio")
        self.assertEqual(r.tipo, "danger")
        self.assertTrue(self._aberta(pid))

    def test_contrato_do_sistema_nao_pode_ser_decidido_pela_fila(self):
        item, pid, _c = self._item_aberto("Suportes", origem="sistema")
        self.assertEqual(self._decidir(pid, "acessorio").tipo, "danger")
        self.assertTrue(self._aberta(pid))

    def test_item_ja_resolvido_ou_inexistente_ou_de_cliente_e_recusado(self):
        item, pid, _c = self._item_aberto("Suportes")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pid)
        self.assertEqual(self._decidir(pid, "acessorio").tipo, "danger")
        self.assertEqual(self._decidir(999999, "acessorio").tipo, "danger")
        cliente_pid = self._pendencia("cliente", self._cliente(), "Nome de cliente muito longo", "x")
        self.assertEqual(self._decidir(cliente_pid, "acessorio").tipo, "danger")
        self.assertTrue(self._aberta(cliente_pid))

    def test_a_decisao_volta_para_o_mesmo_ponto_da_fila(self):
        item, pid, _c = self._item_aberto("Suportes")
        r = self._decidir(pid, "acessorio", motivo=MOTIVO_ITEM_NAO_MAPEADO, entidade="locacao_item", de="2018", ordem="antigos")
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["motivo"], consulta["entidade"], consulta["de"], consulta["ordem"]), ([MOTIVO_ITEM_NAO_MAPEADO], ["locacao_item"], ["2018"], ["antigos"]))

    def test_em_lote_so_muda_o_que_pode_e_diz_quantos_ficaram_de_fora(self):
        bons = [self._item_aberto(f"Peça {i}") for i in range(3)]
        sistema = self._item_aberto("Do sistema", origem="sistema")
        eq, _r = self._catalogo(f"Equip {self._n()}")
        contrato = self._contrato_migrado()
        ligado = self._item(contrato, "Já ligado", equipamento=eq)
        p_ligado = self._pendencia("locacao_item", ligado, MOTIVO_ITEM_NAO_MAPEADO, "x")
        ids = [p for _i, p, _c in bons] + [sistema[1], p_ligado]
        r = self._pedido("POST", "/pendencias/decidir-lote", {"ids": ids, "decisao": "sem_sentido"})
        self.assertEqual(r.tipo, "warning", r.msg)
        self.assertIn(f"3 itens marcados: {DECISAO_SEM_SENTIDO}.", r.msg)
        self.assertIn("2 escolhidos ficaram de fora", r.msg)
        for _i, p, _c in bons:
            self.assertFalse(self._aberta(p))
            self.assertEqual(self._decisao(p), DECISAO_SEM_SENTIDO)
        self.assertTrue(self._aberta(sistema[1]))
        self.assertTrue(self._aberta(p_ligado))

    def test_em_lote_sem_nenhum_que_possa_ser_decidido_diz_que_nada_foi_marcado(self):
        item, pid, _c = self._item_aberto("Do sistema", origem="sistema")
        r = self._pedido("POST", "/pendencias/decidir-lote", {"ids": [pid], "decisao": "acessorio"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Nenhum item foi marcado", r.msg)

    def test_em_lote_todos_certos_e_mensagem_de_sucesso(self):
        pids = [self._item_aberto(f"Coisa {i}")[1] for i in range(2)]
        r = self._pedido("POST", "/pendencias/decidir-lote", {"ids": pids, "decisao": "acessorio"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(r.msg, f"2 itens marcados: {DECISAO_ACESSORIO}.")

    def test_em_lote_decisao_invalida_nao_muda_nada(self):
        item, pid, _c = self._item_aberto("Suportes")
        self.assertEqual(self._pedido("POST", "/pendencias/decidir-lote", {"ids": [pid], "decisao": "x"}).tipo, "danger")
        self.assertTrue(self._aberta(pid))

    def test_por_texto_decide_o_grupo_inteiro_com_as_grafias_parecidas(self):
        todos = [self._item_aberto(t) for t in ("Plataforas metálicas", "Plataforas metálicas", "Plateformas metálicas")]
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._pedido("POST", "/pendencias/decidir-descricao", {"descricao": "Plataforas metálicas", "decisao": "acessorio", "quantos": "3"})))
        self.assertEqual(r["res"].tipo, "success", r["res"].msg)
        self.assertIn("3 itens com o texto “Plataforas metálicas” (e grafias parecidas) marcados", r["res"].msg)
        for _i, p, _c in todos:
            self.assertEqual(self._decisao(p), DECISAO_ACESSORIO)
        self.assertTrue(any("(e grafias parecidas)" in m and DECISAO_ACESSORIO in m for m in mensagens), mensagens)

    def test_por_texto_confere_o_numero_visto_e_o_texto(self):
        a = self._item_aberto("Esticadores")
        b = self._item_aberto("Esticadores")
        r = self._pedido("POST", "/pendencias/decidir-descricao", {"descricao": "Esticadores", "decisao": "acessorio", "quantos": "5"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("A lista mudou", r.msg)
        r = self._pedido("POST", "/pendencias/decidir-descricao", {"descricao": "Texto que não existe", "decisao": "acessorio", "quantos": "2"})
        self.assertEqual(r.tipo, "danger")
        r = self._pedido("POST", "/pendencias/decidir-descricao", {"descricao": "Esticadores", "decisao": "ruim", "quantos": "2"})
        self.assertEqual(r.tipo, "danger")
        self.assertTrue(self._aberta(a[1]) and self._aberta(b[1]))

    def test_a_aba_resolvidos_mostra_a_decisao_e_reabrir_apaga_ela(self):
        item, pid, _c = self._item_aberto("Suportes")
        self._decidir(pid, "acessorio")
        corpo = self._tela("?situacao=resolvidos")
        self.assertIn(f'<div class="fila-decisao">{DECISAO_ACESSORIO}</div>', corpo)
        r = self._pedido("POST", f"/pendencias/{pid}/reabrir", {})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertTrue(self._aberta(pid))
        self.assertIsNone(self._decisao(pid))
        self.assertNotIn(DECISAO_ACESSORIO, self._tela("?situacao=resolvidos"))

    def test_a_linha_mostra_as_tres_saidas_e_o_resolver_comum(self):
        item, pid, _c = self._item_aberto("Suportes")
        linha = self._linha(self._tela(TELA), pid)
        self.assertRegex(linha, r'<a class="btn btn-ghost btn-sm" href="/equipamentos/novo\?nome=Suportes&amp;ligar=%d"' % item)
        self.assertIn(f'formaction="/pendencias/{pid}/decidir" name="decisao" value="acessorio"', linha)
        self.assertIn(f'formaction="/pendencias/{pid}/decidir" name="decisao" value="sem_sentido"', linha)
        self.assertIn(f'formaction="/pendencias/{pid}/resolver"', linha)

    def test_texto_sem_letras_nao_vai_como_nome_do_equipamento_novo(self):
        item, pid, _c = self._item_aberto(",", motivo=MOTIVO_ITEM_INVALIDO)
        linha = self._linha(self._tela("?motivo=" + quote(MOTIVO_ITEM_INVALIDO)), pid)
        self.assertRegex(linha, r'href="/equipamentos/novo\?nome=&amp;ligar=%d"' % item)

    def test_a_barra_do_lote_so_tem_as_decisoes_quando_a_tela_tem_itens_para_decidir(self):
        self._item_aberto("Suportes")
        com = self._tela(TELA)
        self.assertIn('formaction="/pendencias/decidir-lote" name="decisao" value="acessorio" data-precisa-marcar disabled', com)
        self.assertIn('formaction="/pendencias/decidir-lote" name="decisao" value="sem_sentido" data-precisa-marcar disabled', com)
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._pendencia("cliente", self._cliente(), "Nome de cliente muito longo", "x")
        self.assertNotIn("decidir-lote", self._tela("?entidade=cliente"))

    def test_o_guia_diz_as_saidas(self):
        item, pid, _c = self._item_aberto("Suportes")
        corpo = self._tela(TELA)
        self.assertIn("Se o item não é do catálogo, cadastre um equipamento novo, ou marque “É acessório” ou “Texto sem sentido”.", corpo)


class TestEquipamentoNovoPelaFila(BaseDaFila):
    CAMPOS = {"categoria": "Teste", "tipo_negocio": "locacao", "tipo_precificacao": "por_peca_dia", "unidade": "peça", "preco_diaria": "10", "preco_semana": "8", "preco_quinzena": "6", "preco_mes": "5",
              "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}

    def _salvar(self, nome, **extra):
        return self._pedido("POST", "/equipamentos/novo", {**self.CAMPOS, "nome": nome, **extra})

    def test_o_formulario_abre_com_o_nome_e_os_itens_da_fila(self):
        a, pa, _ = self._item_aberto("Suportes")
        b, pb, _ = self._item_aberto("Suportes")
        corpo = self._pedido("GET", f"/equipamentos/novo?nome=Suportes&ligar={a},{b}").corpo
        self.assertRegex(corpo, r'<input id="campo-nome" type="text" name="nome" required value="Suportes" data-foco-inicial maxlength="120">')
        self.assertIn(f'<input type="hidden" name="ligar" value="{a},{b}">', corpo)
        self.assertIn("Cadastrando um equipamento para 2 itens da Fila de revisão.", corpo)
        self.assertIn("“Suportes”, “Suportes”", corpo)

    def test_o_formulario_comum_continua_igual(self):
        corpo = self._pedido("GET", "/equipamentos/novo").corpo
        self.assertNotIn("aviso-ligar-itens-da-fila", corpo)
        self.assertNotIn('name="ligar"', corpo)
        self.assertRegex(corpo, r'name="nome" required value=""')

    def test_item_ja_resolvido_ou_com_equipamento_nao_entra_no_aviso(self):
        a, pa, _ = self._item_aberto("Suportes")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pa)
        corpo = self._pedido("GET", f"/equipamentos/novo?nome=Suportes&ligar={a}").corpo
        self.assertNotIn('name="ligar"', corpo)
        self.assertNotIn("aviso-ligar-itens-da-fila", corpo)

    def test_lixo_no_ligar_e_ignorado(self):
        corpo = self._pedido("GET", "/equipamentos/novo?nome=X&ligar=abc,-1,;DROP,,9999999").corpo
        self.assertNotIn('name="ligar"', corpo)

    def test_salvar_cria_o_equipamento_liga_os_itens_e_volta_para_a_fila(self):
        a, pa, ca = self._item_aberto("Suportes de teste")
        b, pb, cb = self._item_aberto("Suportes de teste")
        nome = f"Suporte {self._n()}"
        r = self._salvar(nome, ligar=f"{a},{b}")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(urlsplit(r.local).path, "/pendencias")
        self.assertEqual(parse_qs(urlsplit(r.local).query)["motivo"], [MOTIVO_ITEM_NAO_MAPEADO])
        self.assertEqual(r.msg, "Equipamento cadastrado e 2 itens da Fila de revisão ligados a ele.")
        novo = self._um("SELECT id FROM equipamentos WHERE nome=?", nome)
        self.assertEqual((self._equipamento_do_item(a), self._equipamento_do_item(b)), (novo, novo))
        for pid in (pa, pb):
            self.assertFalse(self._aberta(pid))
            self.assertEqual(self._decisao(pid), f"Cadastrado como equipamento novo “{nome}”")
        self.assertEqual((self._selo(ca), self._selo(cb)), ("confirmado", "confirmado"))

    def test_so_os_itens_que_ainda_estao_abertos_sao_ligados(self):
        a, pa, _ = self._item_aberto("Suportes")
        b, pb, _ = self._item_aberto("Suportes")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pb)
        nome = f"Suporte {self._n()}"
        r = self._salvar(nome, ligar=f"{a},{b}")
        self.assertEqual(r.msg, "Equipamento cadastrado e 1 item da Fila de revisão ligado a ele.")
        self.assertIsNone(self._equipamento_do_item(b))

    def test_sem_ligar_o_cadastro_e_o_de_sempre(self):
        r = self._salvar(f"Equip {self._n()}")
        self.assertEqual((r.tipo, r.msg, urlsplit(r.local).path), ("success", "Equipamento cadastrado.", "/equipamentos"))

    def test_ligar_sem_nenhum_item_valido_tambem_e_o_cadastro_de_sempre(self):
        a, pa, _ = self._item_aberto("Suportes")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pa)
        r = self._salvar(f"Equip {self._n()}", ligar=str(a))
        self.assertEqual((r.msg, urlsplit(r.local).path), ("Equipamento cadastrado.", "/equipamentos"))

    def test_erro_no_formulario_volta_com_o_nome_e_os_itens(self):
        a, pa, _ = self._item_aberto("Suportes")
        r = self._pedido("POST", "/equipamentos/novo", {**self.CAMPOS, "nome": "Suporte sem categoria", "categoria": "", "ligar": str(a)})
        self.assertEqual(r.tipo, "danger")
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual(urlsplit(r.local).path, "/equipamentos/novo")
        self.assertEqual((consulta["nome"], consulta["ligar"]), (["Suporte sem categoria"], [str(a)]))
        self.assertTrue(self._aberta(pa))
        self.assertIsNone(self._equipamento_do_item(a))

    def test_erro_sem_ligar_volta_para_o_formulario_limpo(self):
        r = self._pedido("POST", "/equipamentos/novo", {**self.CAMPOS, "nome": "Sem categoria", "categoria": ""})
        self.assertEqual((urlsplit(r.local).path, urlsplit(r.local).query.startswith("msg=")), ("/equipamentos/novo", True))

    def test_nome_repetido_avisa_e_liga_do_mesmo_jeito(self):
        a, pa, _ = self._item_aberto("Suportes")
        nome = f"Repetido {self._n()}"
        self._salvar(nome)
        r = self._salvar(nome, ligar=str(a))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Equipamento cadastrado e 1 item da Fila de revisão ligado a ele.", r.msg)
        self.assertIn(f'já existe um equipamento ativo chamado "{nome}"', r.msg)
        self.assertFalse(self._aberta(pa))

    def test_a_lista_de_itens_tem_limite(self):
        ids = ",".join(str(i) for i in range(1, 301))
        self.assertEqual(len(roteador_de_equipamentos._itens_da_fila(ids)), 100)
        self.assertEqual(roteador_de_equipamentos._itens_da_fila("3,3,x,4"), [3, 4])
        self.assertEqual(roteador_de_equipamentos._itens_da_fila(None), [])


if __name__ == "__main__":
    unittest.main()
