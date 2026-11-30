"""Testes da estrutura do HTML das telas da Fila de revisão (e das telas que ela alcança): toda tag que abre fecha no lugar certo.

Achado de 12/11/2026: ao acrescentar a barra de progresso, um `</div>` ficou faltando no cabeçalho da Fila; o resto da página inteira (a busca, os filtros, o guia) passou a ficar DENTRO do cabeçalho,
que alinha os filhos lado a lado, e a tela abriu com a metade da esquerda vazia. Os testes do conteúdo não viam isso, porque o texto estava todo lá. Aqui o HTML de cada tela é lido tag por tag.

O que se trava aqui:
- em cada tela, as tags do conteúdo (`<main>`) abrem e fecham em pares, sem sobrar nem faltar;
- o cabeçalho da página (`.page-head`) tem só os filhos dele (o título e, quando há, as ações), e a busca, os filtros e o resto vêm DEPOIS dele, no nível da página.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_html_equilibrado
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import MOTIVO_DUPLICADO, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_SEM_DATA  # noqa: E402
from tests.ajuda_fila import CPF_A, CPF_A_ERRADO, BaseDaFila  # noqa: E402
from tests.ajuda_html import Estrutura, conteudo as _conteudo, estrutura_de  # noqa: E402,F401   (o leitor mora em tests/ajuda_html.py: o teste de abertura de todas as telas também o usa, COD-02)


class TestOLeitorDeEstrutura(unittest.TestCase):
    """O leitor tem de acusar o defeito de verdade, senão os testes de baixo não valem nada."""

    def _ler(self, html):
        e = Estrutura()
        e.feed(html)
        e.close()
        return e

    def test_acusa_a_tag_que_nunca_fecha(self):
        e = self._ler('<div class="page-head"><div><h1>x</h1></div><form><input></form>')
        self.assertEqual(e.erros, [])
        self.assertEqual(e.sobrou(), ["<div> da linha 1 nunca fecha"])

    def test_acusa_a_tag_de_fechar_sem_par(self):
        self.assertTrue(self._ler("<div><p>oi</div></p>").erros)
        self.assertTrue(self._ler("</div>").erros)

    def test_o_que_esta_certo_passa(self):
        e = self._ler('<div class="page-head"><div><h1>x</h1><svg><path d="m"/></svg><br><img src="a"></div><div class="page-actions"><a>b</a></div></div><form><input></form>')
        self.assertEqual((e.erros, e.sobrou()), ([], []))
        self.assertEqual(e.filhos_do_cabecalho, [["div", "div"]])

    def test_o_option_pode_ficar_sem_fechar(self):
        e = self._ler('<datalist id="x"><option value="a"><option value="b"></datalist><select><option>1</option><option>2</option></select>')
        self.assertEqual((e.erros, e.sobrou()), ([], []))

    def test_ve_os_filhos_do_cabecalho(self):
        e = self._ler('<div class="page-head"><div>a</div><form>b</form></div>')
        self.assertEqual(e.filhos_do_cabecalho, [["div", "form"]])


class TestAEstruturaDasTelas(BaseDaFila):
    def _montar(self):
        """Dados para as telas mostrarem tudo o que sabem mostrar: o guia, um grupo com sugestão, repetidos lado a lado, contrato sem data e uma união feita (aba Resolvidos)."""
        self._sql("UPDATE uniao_clientes SET desfeito_em=datetime('now','localtime') WHERE desfeito_em IS NULL")
        self._catalogo("Plataforma Metálica")
        self.itens = [self._item_aberto("Plataforas metálicas") for _ in range(3)] + [self._item_aberto("Suportes") for _ in range(2)] + [self._item_aberto("Caçamba")]
        a, b = self._cliente("Dup Mesmo Nome"), self._cliente("Dup Mesmo Nome")
        self._sql("UPDATE clientes SET cpf_cnpj=? WHERE id=?", CPF_A, a)
        self._sql("UPDATE clientes SET cpf_cnpj=? WHERE id=?", CPF_A_ERRADO, b)
        for cli in (a, b):
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 99999-1111')", cli)
        self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"[cliente:{a}] (1 contrato), [cliente:{b}] (1 contrato). Eles têm telefone em comum: provavelmente é a mesma pessoa.")
        self._pendencia("locacao", self._contrato_migrado(data=None), MOTIVO_SEM_DATA, "x")
        self._pendencia("locacao", self._contrato_migrado(data="2012-04-01"), MOTIVO_SEM_DATA, "x")
        c, d = self._cliente("Unida Fica"), self._cliente("Unida Sai")
        self._contrato_migrado(cliente=d)
        self._pedido("POST", "/pendencias/unir", {"manter": c, "unir": [d], "conferido": [_c for _c in re.findall(r'name="conferido" value="([^"]*)"', self._pedido("GET", f"/pendencias/unir?manter={c}&unir={d}").corpo)], "confirmar": "1"})
        self.a, self.b, self.c, self.d = a, b, c, d

    def _confere(self, caminho):
        corpo = self._pedido("GET", caminho).corpo
        e = estrutura_de(corpo)
        self.assertEqual(e.erros, [], f"{caminho}: {e.erros}")
        self.assertEqual(e.sobrou(), [], f"{caminho}: {e.sobrou()}")
        for filhos in e.filhos_do_cabecalho:
            self.assertLessEqual(len(filhos), 2, f"{caminho}: o cabeçalho tem filhos demais ({filhos}): o resto da página ficou dentro dele")
            self.assertNotIn("form", filhos, f"{caminho}: um formulário ficou dentro do cabeçalho")
        return corpo

    def test_a_fila_inteira_e_cada_um_dos_modos(self):
        self._montar()
        for caminho in ("/pendencias", "/pendencias?entidade=cliente", "/pendencias?entidade=locacao_item", "/pendencias?situacao=resolvidos", "/pendencias?de=2010&ate=2030&ordem=recentes",
                        "/pendencias?q=plataforas", "/pendencias?motivo=" + quote(MOTIVO_ITEM_NAO_MAPEADO), "/pendencias?motivo=" + quote(MOTIVO_DUPLICADO),
                        "/pendencias?motivo=" + quote(MOTIVO_SEM_DATA), "/pendencias?motivo=" + quote(MOTIVO_SEM_DATA) + "&ate=2020", "/pendencias?motivo=Motivo+que+nao+existe"):
            with self.subTest(caminho=caminho):
                self._confere(caminho)

    def test_a_fila_vazia(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")
        self._confere("/pendencias")

    def test_a_fila_sem_nada_na_historia(self):
        self._sql("DELETE FROM revisao_pendente")
        self._confere("/pendencias")

    def test_a_tela_da_uniao(self):
        self._montar()
        for caminho in (f"/pendencias/unir?manter={self.a}&unir={self.b}", f"/pendencias/unir?manter={self.a}&unir=99999999"):
            with self.subTest(caminho=caminho):
                self._confere(caminho)

    def test_a_ficha_do_cadastro_unido_e_o_cadastro_de_equipamento_novo(self):
        self._montar()
        self._confere(f"/clientes/{self.d}")
        self._confere(f"/equipamentos/novo?nome=Suportes&ligar={self.itens[3][0]}")

    def test_o_cabecalho_da_fila_tem_so_a_coluna_do_titulo(self):
        self._montar()
        e = estrutura_de(self._pedido("GET", "/pendencias").corpo)
        self.assertEqual(e.filhos_do_cabecalho[0], ["div"])                                         # só o bloco do título, do resumo e da barra de progresso
        corpo = _conteudo(self._pedido("GET", "/pendencias").corpo)
        self.assertLess(corpo.index('class="page-head"'), corpo.index('id="busca-da-fila"'))
        depois_do_cabecalho = corpo.split('id="busca-da-fila"')[0]
        self.assertEqual(depois_do_cabecalho.count("<div"), depois_do_cabecalho.count("</div>"), "tudo o que vem antes da busca tem de estar fechado: a busca é do nível da página")


if __name__ == "__main__":
    unittest.main()
