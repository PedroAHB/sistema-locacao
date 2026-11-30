"""PAD-05 da análise do frontend de 16/11/2026: o botão vermelho de apagar tem um lugar só por tipo de tela.

Antes (medido nos modelos): "Excluir" ficava no TOPO, à direita, no contrato, no relatório, na ordem de serviço, na conta a receber e no equipamento; "Inativar" ficava no FIM do formulário no
cliente (editar) e no topo na ficha do cliente; e no lançamento do caixa o "Excluir lançamento" era um botão de largura toda embaixo do "Cancelar". Risco: clicar errado por hábito.

Regra (escolhida pelo dono em 17/11/2026, entre três):
- FICHA (tela de consulta: contrato, relatório, ordem de serviço, cliente): no TOPO, à direita, ao lado do "Editar", dentro do cabeçalho da página;
- FORMULÁRIO DE EDITAR (cliente, conta a receber, equipamento, lançamento do caixa): no FIM do formulário, à direita (`btn-canto-direito`), na fileira do "Salvar" e depois dele, nunca no cabeçalho.
Só vale para apagar/inativar O REGISTRO; o "Excluir" pequeno de uma linha de tabela (telefone, unidade, custo, plano) fica na própria linha.
Mudaram de lugar a conta a receber e o equipamento (do topo para o fim do formulário); o lançamento do caixa passou para a mesma fileira do Salvar, como o cliente.
"""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = RAIZ / "app" / "templates"
README = (RAIZ / "README.md").read_text(encoding="utf-8")
FICHAS = ("locacoes_detalhe.html", "locacoes_relatorio_detalhe.html", "manutencao_os_detalhe.html", "clientes_detalhe.html")
FORMULARIOS = ("clientes_form.html", "financeiro_editar.html", "equipamentos_form.html", "financeiro_movimentacao_editar.html")
APAGAR = re.compile(r"Excluir|Inativar|Reativar")
VAZIOS = {"input", "br", "hr", "img", "meta", "link", "source", "wbr"}


class _Cacador(HTMLParser):
    """Acha os botões vermelhos (btn-danger) que não são de linha de tabela (btn-sm) e diz onde estão: dentro de qual cabeçalho/fileira."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pilha, self.botoes, self._aberto = [], [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag in VAZIOS:
            return
        self.pilha.append((tag, classes))
        if tag == "button" and "btn-danger" in classes and "btn-sm" not in classes:
            self._aberto = {"classes": classes, "attrs": a, "texto": "", "no_cabecalho": any("page-head" in c for _t, c in self.pilha),
                            "na_fileira": any("page-actions" in c for _t, c in self.pilha[:-1])}

    def handle_data(self, data):
        if self._aberto is not None:
            self._aberto["texto"] += data

    def handle_endtag(self, tag):
        if tag in VAZIOS:
            return
        if tag == "button" and self._aberto is not None:
            self.botoes.append(self._aberto)
            self._aberto = None
        while self.pilha:
            if self.pilha.pop()[0] == tag:
                break


def botoes_de_apagar(nome):
    cacador = _Cacador()
    cacador.feed((MODELOS / nome).read_text(encoding="utf-8"))
    return [b for b in cacador.botoes if APAGAR.search(b["texto"])]


class TestFichaTemOApagarNoTopo(unittest.TestCase):
    def test_o_botao_esta_no_cabecalho_da_pagina(self):
        for nome in FICHAS:
            achados = botoes_de_apagar(nome)
            self.assertTrue(achados, f"{nome}: sumiu o botão de apagar/inativar")
            for b in achados:
                self.assertTrue(b["no_cabecalho"], f"{nome}: {b['texto'].strip()!r} numa ficha fica no cabeçalho da página, à direita")


class TestFormularioDeEditarTemOApagarNoFim(unittest.TestCase):
    def test_o_botao_esta_na_fileira_do_salvar_no_canto_direito_e_nao_no_cabecalho(self):
        for nome in FORMULARIOS:
            achados = botoes_de_apagar(nome)
            esperado = 2 if nome == "equipamentos_form.html" else 1               # (o equipamento com histórico mostra o botão apagado em vez do ativo: são duas versões do mesmo botão)
            self.assertEqual(len(achados), esperado, f"{nome}: tem de haver um (e só um) botão de apagar/inativar do registro")
            for b in achados:
                self.assertFalse(b["no_cabecalho"], f"{nome}: o apagar não fica no cabeçalho de um formulário de editar")
                self.assertTrue(b["na_fileira"], f"{nome}: o apagar fica na fileira de botões do formulário (.page-actions)")
                self.assertIn("btn-canto-direito", b["classes"], f"{nome}: o apagar fica no canto direito da fileira")

    def test_vem_depois_do_salvar_e_do_cancelar(self):
        for nome in FORMULARIOS:
            texto = (MODELOS / nome).read_text(encoding="utf-8")
            apagar = re.search(r'<button class="btn btn-danger btn-canto-direito"', texto)
            self.assertIsNotNone(apagar, nome)
            antes = texto[:apagar.start()]
            self.assertIn("Cancelar", antes, nome)
            self.assertRegex(antes, r'class="btn btn-primary"', nome)
            self.assertLess(antes.rindex('class="btn btn-primary"'), apagar.start())

    def test_o_botao_que_envia_outro_formulario_aponta_para_um_formulario_que_existe(self):
        """Um formulário não pode ficar dentro de outro: o Excluir/Inativar, que está na fileira do formulário de editar, envia o formulário vazio de baixo (atributo form=)."""
        for nome in ("clientes_form.html", "financeiro_editar.html", "equipamentos_form.html"):
            texto = (MODELOS / nome).read_text(encoding="utf-8")
            for alvo in re.findall(r'<button[^>]*btn-danger[^>]*\sform="([^"]+)"', texto):
                self.assertRegex(texto, r'<form id="' + re.escape(alvo) + r'" method="post" action="[^"]*(excluir|inativar)"', f"{nome}: falta o formulário {alvo}")

    def test_o_lancamento_do_caixa_troca_o_destino_do_proprio_formulario(self):
        texto = (MODELOS / "financeiro_movimentacao_editar.html").read_text(encoding="utf-8")
        self.assertIn('formaction="/financeiro/movimentacao/{{ m.id }}/excluir"', texto)

    def test_nenhum_formulario_dentro_de_outro(self):
        for nome in ("clientes_form.html", "financeiro_editar.html", "equipamentos_form.html", "financeiro_movimentacao_editar.html"):
            profundidade = 0
            for m in re.finditer(r"<(/?)form\b", (MODELOS / nome).read_text(encoding="utf-8")):
                profundidade += -1 if m.group(1) else 1
                self.assertIn(profundidade, (0, 1), nome)


class TestTelaNovaPrecisaEscolherUmLado(unittest.TestCase):
    def test_nenhuma_outra_tela_tem_botao_de_apagar_o_registro(self):
        """Quem criar uma tela com Excluir/Inativar do registro tem de decidir: ficha (topo) ou formulário de editar (fim) e entrar numa das duas listas deste teste."""
        fora = []
        for caminho in sorted(MODELOS.glob("*.html")):
            if caminho.name in FICHAS or caminho.name in FORMULARIOS:
                continue
            for b in botoes_de_apagar(caminho.name):
                fora.append((caminho.name, b["texto"].strip()))
        self.assertEqual(fora, [])


class TestARegraEstaEscrita(unittest.TestCase):
    def test_o_readme_traz_a_regra(self):
        secao = README.split("### Rodando em modo de desenvolvimento")[0]
        self.assertIn("**Onde fica o Excluir**", secao)
        trecho = secao.split("**Onde fica o Excluir**")[1].split("\n- **")[0]
        for esperado in ("ficha", "topo", "formulário", "fim", "direita", "tests/test_lugar_do_excluir.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
