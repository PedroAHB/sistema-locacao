"""Testes da melhoria 1 da análise da Fila de revisão de 12/11/2026: o topo mais curto.

Antes, cada motivo ocupava uma tabela com a explicação inteira: na visão "Todos" o guia tinha 1.800 px e a primeira linha de trabalho só aparecia a 2.181 px (no celular, 5.406 px). Agora cada motivo é
uma linha com o número de itens e o botão "Ver estes"; a explicação fica no ícone "?" (o mesmo componente das outras telas) e aparece inteira quando o motivo é escolhido. Um botão "Começar" leva ao
primeiro motivo, e a tela de cada motivo aponta para o próximo (quando o motivo acaba, diz que acabou e leva ao seguinte).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_topo_curto
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers.pendencias import _proximo_motivo  # noqa: E402
from app.utils import GUIA, MOTIVO_ANO_DESTOA, MOTIVO_DUPLICADO, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_SEM_DATA, motivos_por_categoria  # noqa: E402
from tests.ajuda_fila import BaseDaFila  # noqa: E402


def _guia(corpo):
    achado = re.search(r'<div id="guia-da-fila" class="card">.*?</div>\s*(?=<form method="post" action="/pendencias/resolver-lote")', corpo, re.S)
    assert achado, "o topo da fila não está na tela"
    return achado.group(0)


def _link(motivo, entidade=""):
    return "/pendencias?" + (f"entidade={entidade}&amp;" if entidade else "") + "motivo=" + quote(motivo)


class _BaseDoTopo(BaseDaFila):
    def setUp(self):
        super().setUp()
        self.sem_data = [self._pendencia("locacao", self._contrato_migrado(data=None), MOTIVO_SEM_DATA, "x") for _ in range(2)]
        self.nao_mapeado = [self._item_aberto(f"Texto {i}")[1] for i in range(3)]
        self.destoa = self._pendencia("locacao", self._contrato_migrado(), MOTIVO_ANO_DESTOA, "x")
        self.duplicado = self._pendencia("cliente", self._cliente(), MOTIVO_DUPLICADO, "x")


class TestTopoCurto(_BaseDoTopo):
    def test_nao_tem_tabela_e_cada_motivo_e_uma_linha(self):
        guia = _guia(self._tela())
        self.assertNotIn("<table", guia)
        self.assertEqual(len(re.findall(r"<li>", guia)), 4)

    def test_os_tres_grupos_ficam_lado_a_lado_na_ordem_do_guia(self):
        guia = _guia(self._tela())
        self.assertIn('<div class="fila-grupos">', guia)
        self.assertEqual(re.findall(r'<div class="fila-grupo-guia" id="grupo-(\w+)">', guia), ["faltam", "errados", "repetidos"])

    def test_dentro_do_grupo_a_ordem_e_a_do_guia_e_nao_a_do_tamanho(self):
        faltam = re.search(r'<div class="fila-grupo-guia" id="grupo-faltam">.*?</ul>', _guia(self._tela()), re.S).group(0)
        nomes = re.findall(r"<strong>([^<]+)</strong><span class=.faint.> · ", faltam)
        self.assertEqual(nomes, [MOTIVO_SEM_DATA, MOTIVO_ITEM_NAO_MAPEADO])                    # 2 itens e 3 itens: pelo guia, o "sem data" vem antes

    def test_cada_linha_tem_o_motivo_o_tipo_o_numero_e_o_botao_ver_estes(self):
        faltam = re.search(r'<div class="fila-grupo-guia" id="grupo-faltam">.*?</ul>', _guia(self._tela()), re.S).group(0)
        linhas = re.findall(r'<li>\s*<span class="fila-motivo-nome"><strong>([^<]+)</strong><span class="faint"> · ([^<]*)</span>.*?<span class="num mono">(\d+)</span>\s*'
                            r'<span class="actions"><a class="btn btn-ghost btn-sm" href="([^"]+)">Ver estes</a>', faltam, re.S)
        self.assertEqual([(m, t, n) for m, t, n, _h in linhas], [(MOTIVO_SEM_DATA, "Contrato", "2"), (MOTIVO_ITEM_NAO_MAPEADO, "Item de contrato", "3")])
        self.assertEqual(linhas[1][3], _link(MOTIVO_ITEM_NAO_MAPEADO))

    def test_a_explicacao_inteira_fica_no_icone_de_ajuda(self):
        guia = _guia(self._tela())
        for motivo in (MOTIVO_SEM_DATA, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_ANO_DESTOA, MOTIVO_DUPLICADO):
            g = GUIA[motivo]
            self.assertIn(g["o_que_e"], guia.replace("&#34;", '"'), motivo)
            self.assertIn("<strong>O que fazer:</strong> " + g["o_que_fazer"].split(" ", 1)[0], guia, motivo)
        self.assertEqual(guia.count('role="tooltip"'), 4 + 3)                                  # um por motivo e um por grupo

    def test_cada_dica_tem_um_id_so_e_o_icone_aponta_para_ele(self):
        guia = _guia(self._tela())
        ids = re.findall(r'<span class="ajuda-texto" role="tooltip" id="([^"]+)">', guia)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sorted(re.findall(r'aria-describedby="([^"]+)"', guia)), sorted(ids))

    def test_o_guia_so_mostra_os_motivos_que_tem_item(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE motivo=?", MOTIVO_ANO_DESTOA)
        guia = _guia(self._tela())
        self.assertNotIn(MOTIVO_ANO_DESTOA, guia)
        self.assertNotIn('id="grupo-errados"', guia)

    def test_o_filtro_por_tipo_limita_os_motivos_e_vai_no_endereco(self):
        guia = _guia(self._tela("?entidade=cliente"))
        self.assertIn(MOTIVO_DUPLICADO, guia)
        self.assertNotIn(MOTIVO_ITEM_NAO_MAPEADO, guia)
        self.assertIn("entidade=cliente&amp;motivo=", guia)

    def test_o_guia_some_com_motivo_busca_ou_ano(self):
        for consulta in ("?motivo=" + quote(MOTIVO_SEM_DATA), "?q=texto", "?de=2010", "?ate=2030"):
            self.assertNotIn('id="guia-da-fila"', self._tela(consulta), consulta)

    def test_sem_nenhum_item_nao_ha_guia_nem_botao_comecar(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        corpo = self._tela()
        self.assertNotIn('id="guia-da-fila"', corpo)
        self.assertNotIn('id="btn-comecar"', corpo)
        self.assertIn("Nenhum item na fila de revisão.", corpo)


class TestComecar(_BaseDoTopo):
    def test_o_botao_leva_ao_primeiro_motivo_na_ordem_do_guia_com_o_numero_de_itens(self):
        corpo = self._tela()
        self.assertIn(f'<a class="btn btn-primary" id="btn-comecar" href="{_link(MOTIVO_SEM_DATA)}">Começar: {MOTIVO_SEM_DATA} (2)</a>', corpo)

    def test_o_primeiro_muda_quando_acabam_os_itens_dele(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE motivo=?", MOTIVO_SEM_DATA)
        self.assertIn(f'href="{_link(MOTIVO_ITEM_NAO_MAPEADO)}">Começar: {MOTIVO_ITEM_NAO_MAPEADO} (3)</a>', self._tela())

    def test_com_o_filtro_por_tipo_o_botao_guarda_o_tipo(self):
        corpo = self._tela("?entidade=locacao_item")
        self.assertIn(f'id="btn-comecar" href="{_link(MOTIVO_ITEM_NAO_MAPEADO, "locacao_item")}">', corpo)

    def test_o_botao_leva_de_fato_a_uma_tela_com_itens(self):
        corpo = self._tela("?motivo=" + quote(MOTIVO_SEM_DATA))
        self.assertEqual(sorted(self._ids(corpo)), sorted(self.sem_data))


class TestProximoMotivo(_BaseDoTopo):
    def test_a_tela_do_motivo_aponta_para_o_proximo_na_ordem_do_guia(self):
        corpo = self._tela("?motivo=" + quote(MOTIVO_SEM_DATA))
        self.assertIn(f'<a id="proximo-motivo" href="{_link(MOTIVO_ITEM_NAO_MAPEADO)}">Próximo: {MOTIVO_ITEM_NAO_MAPEADO} (3) →</a>', corpo)
        corpo = self._tela("?motivo=" + quote(MOTIVO_ITEM_NAO_MAPEADO))
        self.assertIn(f'href="{_link(MOTIVO_ANO_DESTOA)}">Próximo: {MOTIVO_ANO_DESTOA} (1) →</a>', corpo)          # do grupo "faltam" para o "errados"

    def test_depois_do_ultimo_volta_ao_primeiro(self):
        corpo = self._tela("?motivo=" + quote(MOTIVO_DUPLICADO))
        self.assertIn(f'href="{_link(MOTIVO_SEM_DATA)}">Próximo: {MOTIVO_SEM_DATA} (2) →</a>', corpo)

    def test_com_um_motivo_so_nao_ha_proximo(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE motivo<>?", MOTIVO_SEM_DATA)
        self.assertNotIn('id="proximo-motivo"', self._tela("?motivo=" + quote(MOTIVO_SEM_DATA)))

    def test_o_proximo_respeita_o_filtro_por_tipo(self):
        corpo = self._tela("?entidade=locacao&motivo=" + quote(MOTIVO_SEM_DATA))
        self.assertIn(f'href="{_link(MOTIVO_ANO_DESTOA, "locacao")}">Próximo: {MOTIVO_ANO_DESTOA} (1) →</a>', corpo)       # "Item não mapeado" é de item, não de contrato

    def test_quando_o_motivo_acaba_a_tela_diz_que_acabou_e_leva_ao_seguinte(self):
        r = self._pedido("POST", "/pendencias/resolver-lote", {"ids": self.sem_data, "motivo": MOTIVO_SEM_DATA})
        self.assertEqual(r.tipo, "success", r.msg)
        corpo = self._tela("?motivo=" + quote(MOTIVO_SEM_DATA))
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertIn(f'Acabaram os itens deste motivo: <a id="ir-para-o-proximo" href="{_link(MOTIVO_ITEM_NAO_MAPEADO)}">ir para o próximo, {MOTIVO_ITEM_NAO_MAPEADO} (3) →</a>', corpo)

    def test_busca_sem_resultado_dentro_de_um_motivo_que_ainda_tem_itens_nao_diz_que_acabou(self):
        corpo = self._tela("?motivo=" + quote(MOTIVO_SEM_DATA) + "&q=nada-disso-existe")
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertNotIn("Acabaram os itens deste motivo", corpo)

    def test_fila_inteira_vazia_nao_oferece_proximo(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        corpo = self._tela("?motivo=" + quote(MOTIVO_SEM_DATA))
        self.assertNotIn("ir-para-o-proximo", corpo)
        self.assertNotIn("proximo-motivo", corpo)

    def test_o_proximo_nao_aparece_na_aba_resolvidos(self):
        self.assertNotIn("proximo-motivo", self._tela("?situacao=resolvidos"))

    def test_a_funcao_do_proximo(self):
        grupos = motivos_por_categoria([{"motivo": m, "c": 1} for m in (MOTIVO_DUPLICADO, MOTIVO_SEM_DATA, MOTIVO_ANO_DESTOA)])
        self.assertEqual(_proximo_motivo(grupos, MOTIVO_SEM_DATA)["motivo"], MOTIVO_ANO_DESTOA)
        self.assertEqual(_proximo_motivo(grupos, MOTIVO_DUPLICADO)["motivo"], MOTIVO_SEM_DATA)               # volta ao primeiro
        self.assertEqual(_proximo_motivo(grupos, "Motivo que acabou")["motivo"], MOTIVO_SEM_DATA)            # o aberto já não tem itens: o primeiro
        self.assertIsNone(_proximo_motivo([], MOTIVO_SEM_DATA))
        so_um = motivos_por_categoria([{"motivo": MOTIVO_SEM_DATA, "c": 1}])
        self.assertIsNone(_proximo_motivo(so_um, MOTIVO_SEM_DATA))


if __name__ == "__main__":
    unittest.main()
