"""ACE-08 da análise do frontend de 16/11/2026: o que só aparece ao passar o mouse (`title`) não é o único lugar de um texto essencial.

O atributo `title` não aparece no toque nem no teclado. A análise contou 919 deles nas telas montadas (a maioria nos botões das 304 linhas da Fila de revisão); nos modelos são 20 lugares. O levantamento:
- **campo de formulário com `title`** (a dica do valor e da data da devolução ao cliente, na ficha do contrato, e a repetição do valor do Registrar pagamento, que já tinha o `?`): a dica foi para o `?`
  (componente `ajuda`) e o `title` saiu; nenhum campo leva `title`;
- **a explicação da Cortesia e do "Em uso (N)"** da lista de equipamentos: foi para o `?` da linha "Em dúvida sobre a Situação?", acima das tabelas (dentro do cabeçalho da tabela a dica seria cortada
  pela rolagem do `.table-wrap`: o teste trava que nenhum `?` fique dentro de uma tabela com rolagem);
- **os botões da Fila de revisão**: ficam com a dica do mouse, mas as frases vêm de UMA fonte (`textos_dos_botoes`, no alto de `pendencias.html`) e a MESMA lista aparece no `?` "O que cada botão faz" do
  alto da Fila (para o toque e o teclado);
- **ficaram só** os `title` que repetem o texto da tela (os links "Ordens de serviço em aberto deste equipamento" e "Ver as contas vencidas no Financeiro") e os dois lápis do contrato, que também têm `aria-label`.

Os testes travam: nenhum campo com `title`, o limite de `title` por tela (um novo precisa de decisão), a fonte única da Fila e a legenda com todas as frases, e os `?` que receberam as dicas.

Rodar com:
    python -m unittest tests.test_dicas_so_ao_passar_o_mouse
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_fila import BaseDaFila
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
README = (RAIZ / "README.md").read_text(encoding="utf-8")
TITLE = re.compile(r"<(?!title\b)(\w+)\b([^>]*?)\btitle=\"([^\"]*)\"([^>]*)>")
# quantos title="..." cada modelo pode ter (um modelo que não está aqui não pode ter nenhum); só pode descer
LIMITE_POR_MODELO = {"dashboard.html": 1, "equipamentos_lista.html": 2, "locacoes_detalhe.html": 2, "pendencias.html": 10}
TEXTOS_DA_FILA = {
    "equipamento_novo": "Abre o cadastro de equipamento com o nome já preenchido; ao salvar, o item (ou os itens do grupo) passa a usar o equipamento novo.",
    "unir": "Abre a conferência: este cadastro fica e os outros cadastros ativos desta tabela são unidos a ele.",
    "acessorio": "Acessório ou peça solta: sem controle de estoque. O item continua sem equipamento e a decisão fica escrita.",
    "sem_sentido": "Não é um material (nome de pessoa, sinal solto). O item continua sem equipamento e a decisão fica escrita.",
    "resolver": "Tira o item da fila sem corrigir nada.",
    "reabrir": "Põe o item de volta na fila.",
    "lote": "Só vale para itens de contrato da planilha sem equipamento.",
}


def _titulos(texto):
    return [(m.group(1), m.group(3)) for m in TITLE.finditer(texto) if m.group(1) not in ("svg", "path")]


class TestOsModelos(unittest.TestCase):
    def test_nenhum_campo_de_formulario_leva_title(self):
        for caminho in MODELOS:
            for tag, titulo in _titulos(caminho.read_text(encoding="utf-8")):
                self.assertNotIn(tag, ("input", "select", "textarea"), f"{caminho.name}: o campo tem title=\"{titulo[:50]}\" (a dica vai no ?)")

    def test_o_limite_de_title_por_modelo(self):
        for caminho in MODELOS:
            n = len(_titulos(caminho.read_text(encoding="utf-8")))
            self.assertLessEqual(n, LIMITE_POR_MODELO.get(caminho.name, 0), f"{caminho.name} tem {n} title=\"...\": a explicação vai num ? (ajuda), o title só repete o texto da tela")

    def test_o_limite_acompanha_a_descida(self):
        folgas = {c.name: (LIMITE_POR_MODELO.get(c.name, 0), len(_titulos(c.read_text(encoding="utf-8")))) for c in MODELOS
                  if len(_titulos(c.read_text(encoding="utf-8"))) < LIMITE_POR_MODELO.get(c.name, 0)}
        self.assertEqual(folgas, {}, "baixe o número em LIMITE_POR_MODELO")

    def test_nenhum_ponto_de_interrogacao_dentro_de_tabela_com_rolagem(self):
        """A dica do `?` abre como um balão solto; dentro do `.table-wrap` (que tem rolagem) ela seria cortada na borda da tabela. O `?` da tabela fica numa linha ACIMA dela."""
        for caminho in MODELOS:
            for corpo in re.findall(r'class="table-wrap[^"]*"[^>]*>(.*?)</table>', caminho.read_text(encoding="utf-8"), re.S):
                self.assertNotRegex(corpo, r"\bajuda\(|class=\"ajuda\b", f"{caminho.name}: há um ? dentro de uma tabela com rolagem (ponha-o numa linha acima da tabela)")

    def test_os_lapis_do_contrato_ficam_com_aria_label(self):
        tela = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
        for botao in ("btn-editar-numero", "btn-editar-data"):
            self.assertIn("aria-label=", re.search(r'<button\b[^>]*id="' + botao + r'"[^>]*>', tela).group(0), botao)

    def test_as_dicas_que_estavam_so_no_title_estao_nos_pontos_de_interrogacao(self):
        contrato = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('{% call ajuda("ajuda-valor-devolvido", "Valor devolvido") %}Pode ser só uma parte do que foi pago a mais.{% endcall %}', contrato)
        self.assertIn('{% call ajuda("ajuda-data-da-devolucao", "Data e hora da devolução") %}Em branco vale agora.{% endcall %}', contrato)
        equipamentos = (RAIZ / "app" / "templates" / "equipamentos_lista.html").read_text(encoding="utf-8")
        legenda = re.search(r'<div class="faint u-mb-3" id="legenda-da-situacao">.*?\{% endcall %\}</div>', equipamentos, re.S).group(0)
        self.assertIn('{% call ajuda("ajuda-situacao-dos-equipamentos"', legenda)
        for esperado in ("Cortesia — não cobrado:", "só entra nos contratos para controlar a quantidade", "Em uso (N):", "cadastre-a em Editar"):
            self.assertIn(esperado, legenda)
        pagamento = (RAIZ / "app" / "templates" / "financeiro_pagamento.html").read_text(encoding="utf-8")
        self.assertIn('{% call ajuda("ajuda-valor-pago", "Valor pago") %}Pode ser só uma parte', pagamento)


class TestAFilaTemUmaFonteSo(unittest.TestCase):
    def test_o_dicionario_do_modelo_tem_as_frases_do_teste(self):
        fonte = (RAIZ / "app" / "templates" / "pendencias.html").read_text(encoding="utf-8")
        achadas = dict(re.findall(r'"(\w+)": "([^"]*)",', fonte.split("{% set textos_dos_botoes = {", 1)[1].split("} %}", 1)[0]))
        self.assertEqual(achadas, TEXTOS_DA_FILA)

    def test_todo_title_da_fila_vem_do_dicionario(self):
        fonte = (RAIZ / "app" / "templates" / "pendencias.html").read_text(encoding="utf-8")
        for tag, titulo in _titulos(fonte):
            self.assertRegex(titulo, r"^\{\{ (?:textos_dos_botoes\.\w+|ajuda_do_botao) \}\}$", titulo)
        self.assertEqual(len(re.findall(r'"/pendencias/decidir-descricao", "\w+", "[^"]+", textos_dos_botoes\.\w+\)', fonte)), 2)


class TestNaTela(BaseDaFila):
    def _com_itens_na_fila(self):
        """Itens sem equipamento (dois com o mesmo texto, formando um grupo, e um solto) e um já resolvido (aba Resolvidos): é o que faz a Fila mostrar os botões."""
        self._catalogo("Plataforma Metálica")
        self._item_aberto("Plataforas metálicas")
        self._item_aberto("Plataforas metálicas")
        self._item_aberto("Caçamba")
        _item, pendencia, _contrato = self._item_aberto("Suportes")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", pendencia)

    def test_a_legenda_da_fila_diz_o_que_cada_botao_faz(self):
        corpo = self._pedido("GET", "/pendencias").corpo
        legenda = re.search(r'id="legenda-dos-botoes">(.*?)</div>', corpo, re.S)
        self.assertIsNotNone(legenda, "a Fila não tem a legenda dos botões")
        self.assertIn('id="ajuda-botoes-da-fila"', legenda.group(1))
        for chave, frase in TEXTOS_DA_FILA.items():
            self.assertIn(frase, legenda.group(1), chave)
        for rotulo in ("Cadastrar como equipamento novo", "Manter este e unir", "É acessório", "Texto sem sentido", "Reabrir"):
            self.assertIn(rotulo, legenda.group(1))

    def test_a_dica_do_mouse_continua_nos_botoes_da_fila_e_todas_estao_na_legenda(self):
        self._com_itens_na_fila()
        corpo = self._pedido("GET", "/pendencias").corpo
        legenda = re.search(r'id="legenda-dos-botoes">(.*?)</div>', corpo, re.S).group(1)
        titulos = [t for _tag, t in _titulos(corpo.split('id="legenda-dos-botoes"', 1)[1])]
        usados = set(titulos) & set(TEXTOS_DA_FILA.values())
        for esperado in ("equipamento_novo", "acessorio", "sem_sentido", "resolver", "lote"):
            self.assertIn(TEXTOS_DA_FILA[esperado], usados, f"o botão '{esperado}' ficou sem a dica do mouse")
        for titulo in titulos:
            self.assertIn(titulo, TEXTOS_DA_FILA.values(), f"title que não vem da lista única da Fila: {titulo[:70]}")
            self.assertIn(titulo, legenda, f"title ausente da legenda do toque e do teclado: {titulo[:70]}")

    def test_a_aba_resolvidos_tem_a_dica_do_reabrir(self):
        self._com_itens_na_fila()
        corpo = self._pedido("GET", "/pendencias?situacao=resolvidos").corpo
        self.assertIn(f'title="{TEXTOS_DA_FILA["reabrir"]}"', corpo)


class TestNaFichaDoContrato(BaseComServidor):
    def test_a_devolucao_ao_cliente_tem_os_dois_pontos_de_interrogacao_e_nenhum_campo_com_title(self):
        """Só um contrato pago a mais (devolvido antes do prazo) mostra o formulário "Registrar devolução do dinheiro"."""
        cliente = self._cliente()
        equipamento = self._equipamento(diaria=5.5, semana=2.0, quinzena=1.00, mes=0.62)
        numero = f"A-{self._n()}"
        r, loc = self._gerar(cliente, [(equipamento, 20, "quinzena")], numero=numero)
        self.assertEqual(r.tipo, "success", r.msg)
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", loc)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/pagamento", {"valor": "285", "forma_pagamento": "PIX", "responsavel": "Cliente", "data_hora": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        r = self._relatorio(loc, "devolucao_total", f"{numero}-R1", "2026-09-03T10:00", [(self._itens(loc)[0], 20)])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Registrar devolução do dinheiro", corpo)
        formulario = corpo.split("Registrar devolução do dinheiro", 1)[1].split("</form>", 1)[0]
        for ajuda_id, texto in (("ajuda-valor-devolvido", "Pode ser só uma parte do que foi pago a mais."), ("ajuda-data-da-devolucao", "Em branco vale agora.")):
            self.assertIn(f'id="{ajuda_id}"', formulario)
            self.assertIn(texto, formulario)
        self.assertEqual([t for t in _titulos(formulario) if t[0] in ("input", "select", "textarea")], [])
        for campo in ("devolucao-valor", "devolucao-data"):
            self.assertIn(f'for="{campo}"', formulario)
            self.assertIn(f'id="{campo}"', formulario)


class TestOReadme(unittest.TestCase):
    def test_o_readme_explica_a_regra(self):
        trecho = README.split("**`title` é só reforço, nunca o único lugar de um texto**")[1].split("\n- **")[0]
        for esperado in ("toque", "teclado", "textos_dos_botoes", "O que cada botão faz", "Cortesia", "tests/test_dicas_so_ao_passar_o_mouse.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
