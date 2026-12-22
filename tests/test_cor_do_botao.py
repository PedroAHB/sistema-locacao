"""PAD-04 da análise do frontend de 16/11/2026: a cor do botão principal passa a ter uma regra escrita.

Antes (medido nos modelos): 19 botões cinza claro e 64 azuis, sem regra uniforme. "Gerar contrato", "Salvar relatório" e "Abrir ordem de serviço" eram cinza claro, mas o "Salvar" do cliente novo e o "Lançar"
da conta nova, que também criam algo, eram azuis; "Gerar backup agora" e "+ Lançar custo" eram cinza claro e gravam um formulário como qualquer outro.

Regra (escolhida pelo dono em 17/11/2026, entre três): CINZA CLARO (`btn-accent`) só para ABRIR ou COMEÇAR algo novo: o link "+ Novo ..." que leva a uma tela de cadastro, ou o botão que só
acrescenta uma linha num formulário ainda não enviado. Todo botão que GRAVA um formulário (Salvar, Gerar contrato, Salvar relatório, Abrir ordem de serviço, Lançar, Confirmar...) é AZUL
(`btn-primary`), igual ao criar e ao editar. Seis botões mudaram de cinza claro para azul; os outros 13 cinza claro já eram de abrir algo novo.
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
README = (RAIZ / "README.md").read_text(encoding="utf-8")
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")


def _fim_da_tag(texto, pos):
    """Posição do `>` que fecha a tag que começa antes de `pos` (sem confundir com o `>` de dentro de {{ }} e {% %})."""
    aspas, i = None, pos
    while i < len(texto):
        if texto.startswith("{{", i) or texto.startswith("{%", i):
            i = texto.index("}}" if texto.startswith("{{", i) else "%}", i) + 2
            continue
        c = texto[i]
        if aspas:
            aspas = None if c == aspas else aspas
        elif c in "\"'":
            aspas = c
        elif c == ">":
            return i
        i += 1
    raise ValueError("tag sem fim")


def botoes_com(classe):
    """[(modelo, tag, texto)] dos elementos `<a|button|input>` que têm a classe `classe` (também quando ela vem de um {{ ... }})."""
    achados = []
    for caminho in MODELOS:
        texto = caminho.read_text(encoding="utf-8")
        for m in re.finditer(r"<(a|button|input)\b", texto):
            fim = _fim_da_tag(texto, m.end())
            tag = texto[m.start():fim + 1]
            if re.search(r"\b" + re.escape(classe) + r"\b", tag):
                rotulo = re.sub(r"\s+", " ", re.match(r"[^<]*", texto[fim + 1:]).group(0)).strip()
                achados.append((caminho.name, tag, rotulo))
    return achados


class TestCinzaClaroSoParaAbrirAlgoNovo(unittest.TestCase):
    def test_botao_que_grava_nunca_e_cinza_claro(self):
        grava = [(m, r) for m, tag, r in botoes_com("btn-accent") if tag.startswith("<input") or 'type="submit"' in tag or ("<button" in tag and 'type="button"' not in tag)]
        self.assertEqual(grava, [], "cinza claro só abre ou começa algo novo; botão que grava o formulário é azul (btn-primary)")

    def test_cinza_claro_e_link_ou_botao_que_so_acrescenta_linha(self):
        for modelo, tag, rotulo in botoes_com("btn-accent"):
            self.assertTrue(tag.startswith("<a ") or 'type="button"' in tag, f"{modelo}: {rotulo!r}")

    def test_a_cor_do_botao_nao_muda_com_o_modo_nem_com_a_conta_a_ser_criada_ou_editada(self):
        """Salvar criando e salvar editando são o mesmo botão azul: antes a Calculadora e o relatório trocavam de cor conforme o texto."""
        for nome in ("calculadora.html", "locacoes_relatorio_novo.html"):
            texto = (RAIZ / "app" / "templates" / nome).read_text(encoding="utf-8")
            self.assertNotIn("'btn-accent'", texto, nome)                       # o `{{ 'btn-primary' if ... else 'btn-accent' }}` de antes

    def test_os_seis_botoes_que_gravam_agora_sao_azuis(self):
        azuis = {"Gerar contrato": "calculadora.html", "Salvar relatório": "locacoes_relatorio_novo.html", "Abrir ordem de serviço": "manutencao_os_form.html",
                 "+ Adicionar unidade": "equipamentos_form.html", "+ Lançar custo": "manutencao_os_detalhe.html", "Gerar backup agora": "config.html"}
        for rotulo, modelo in azuis.items():
            azul = [r for m, _t, r in botoes_com("btn-primary") if m == modelo and rotulo in r]          # (em "Gerar contrato" o texto vem de um {{ ... if ... else ... }})
            cinza_claro = [r for m, _t, r in botoes_com("btn-accent") if m == modelo and rotulo in r]
            self.assertTrue(azul, f"{modelo}: {rotulo!r} deveria ser btn-primary")
            self.assertEqual(cinza_claro, [], f"{modelo}: {rotulo!r} não pode ser btn-accent")

    def test_os_botoes_de_abrir_algo_novo_continuam_cinza_claro(self):
        cinza_claro = {rotulo for _m, _t, rotulo in botoes_com("btn-accent")}
        for esperado in ("+ Novo cliente", "+ Novo contrato", "+ Novo equipamento", "+ Novo fornecedor", "+ Nova ordem de serviço", "+ Novo plano", "+ Novo relatório",
                         "+ Novo plano preventivo", "+ Ordem de serviço", "+ Adicionar equipamento novo", "Precisa de manutenção → abrir OS corretiva"):
            self.assertIn(esperado, cinza_claro)
        self.assertEqual(len([b for b in botoes_com("btn-accent") if b[0] != "config_pecas.html"]), 13)           # (o Guia de peças tem 2 amostras cinza claro, que não contam)

    def test_o_cinza_claro_que_grava_nao_volta_a_aparecer_em_um_cadastro_novo(self):
        """O "Salvar" do cliente, do fornecedor e do equipamento novos e o "Lançar" do Financeiro continuam azuis (eram azuis e a regra agora os confirma)."""
        for modelo, rotulo in (("clientes_form.html", "Salvar"), ("fornecedores_form.html", "Salvar"), ("equipamentos_form.html", "Salvar")):
            texto = (RAIZ / "app" / "templates" / modelo).read_text(encoding="utf-8")
            self.assertRegex(texto, r'class="btn btn-primary"[^>]*>' + rotulo + "<", modelo)
        self.assertEqual(sum(1 for m, _t, r in botoes_com("btn-primary") if m == "financeiro.html" and r == "Lançar"), 3)


class TestAFilaDeRevisaoTemUmAzulPorVez(unittest.TestCase):
    """UI-04 (22/12/2026): na Fila o mesmo botão se repete em cada linha (eram dezenas de azuis na tela). Ali ele nasce neutro e o pendencias.js pinta só o principal da linha em foco."""

    def test_nenhum_botao_pequeno_de_linha_nasce_azul(self):
        pequenos = [(r, tag) for m, tag, r in botoes_com("btn-primary") if m == "pendencias.html" and "btn-sm" in tag and "{{" not in tag.split(">")[0].split("class=")[1][:12]]
        self.assertEqual([r for r, tag in pequenos if "<button" in tag], [])

    def test_o_script_pinta_so_o_da_linha_em_foco(self):
        js = (RAIZ / "app" / "static" / "js" / "pendencias.js").read_text(encoding="utf-8")
        for trecho in ("pintar(emFoco, false)", "pintar(tr, true)", "'btn-primary', azul", "'btn-ghost', !azul"):
            self.assertIn(trecho, js)


class TestARegraEstaEscrita(unittest.TestCase):
    def test_o_css_diz_para_que_serve_o_cinza_claro(self):
        trecho = re.search(r"/\*[^*]*(?:\*(?!/)[^*]*)*\*/\s*\.btn-primary\{", CSS)
        self.assertIsNotNone(trecho, "falta o comentário com a regra das cores antes de .btn-primary")
        self.assertIn("cinza claro", trecho.group(0).lower())
        self.assertIn("grava", trecho.group(0).lower())

    def test_o_readme_traz_a_regra(self):
        secao = README.split("### Rodando em modo de desenvolvimento")[0]
        self.assertIn("**Cor dos botões**", secao)
        trecho = secao.split("**Cor dos botões**")[1].split("\n- **")[0]
        for esperado in ("cinza claro", "azul", "grava", "tests/test_cor_do_botao.py"):
            self.assertIn(esperado, trecho)


if __name__ == "__main__":
    unittest.main()
