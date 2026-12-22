"""PAD-01 da análise do frontend de 16/11/2026: os `style="..."` escritos direto nas telas.

Antes: 333 estilos em 35 modelos (os maiores: ficha do contrato 51, unidade 25, Novo relatório 24, Dashboard 23) e 84 deles com espaço fora da régua (10, 14, 18, 6, 2 px…), porque o teste
da régua só olhava o `style.css`. Agora o que se repete virou uma peça pequena (`u-mt-3`, `u-flex`, `u-negrito`… no fim do `style.css`) e os espaços que sobraram escritos na tela estão na régua
(4, 8, 12, 16, 24, 32 px). Sobraram 126 estilos, de propósito: o `display:none` que um script liga e desliga, os valores calculados no servidor (largura de barra, cor de legenda) e os tamanhos
únicos de uma tela só (a largura de um campo, por exemplo).

Prova da troca (feita à parte, no navegador, em todas as telas, em 1440 e 390 px): a posição, o tamanho e 40 propriedades de estilo de cada elemento ficaram IGUAIS depois da troca por peças;
depois de levar os espaços para a régua só mudaram os próprios espaços (10→12, 14→16, 18→16, 6→8, 2→4 px…): a altura de uma tela mudou entre −4 e +14 px.

Esta trava impede que a conta volte a subir: nenhum modelo pode ganhar `style`, nenhum espaço fora da régua entra, o que já tem peça não se escreve de novo e peça sem uso sai do CSS.
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")

# quantos style="..." cada modelo tem HOJE; só pode descer (um modelo que não está aqui não pode ter nenhum)
LIMITE_POR_MODELO = {
    "_excecao_estoque.html": 1, "_observacoes_do_contrato.html": 1, "base.html": 1, "calculadora.html": 12, "clientes_detalhe.html": 4, "clientes_lista.html": 1, "config.html": 6,
    "config_atividade.html": 1, "dashboard.html": 7, "equipamento_unidade_detalhe.html": 9, "equipamentos_form.html": 3, "financeiro.html": 9,
    "financeiro_pagamento.html": 2, "locacoes_detalhe.html": 8, "locacoes_lista.html": 1, "locacoes_relatorio_novo.html": 14, "manutencao_indicadores.html": 4, "manutencao_os_detalhe.html": 7,
    "manutencao_os_form.html": 7, "manutencao_plano_form.html": 1, "pendencias.html": 7, "relatorio_tabela.html": 2, "relatorios.html": 1,
}
LIMITE_TOTAL = 109
NA_REGUA = {"0", "1px", "-1px", "4px", "-4px", "8px", "12px", "16px", "24px", "32px"}              # os 6 passos da régua (e o -4 px de duas margens negativas) e a linha fina de 1 px
ESTILO = re.compile(r'style="([^"]*)"')
# declarações que já têm peça pronta: um style feito só delas (fora o display:none, que o script liga e desliga) tem de usar a peça
COM_PECA = re.compile(r"^(margin(-top|-bottom)?:(0|4px|8px|12px|16px|24px|var\(--sp-[1-5]\))|display:flex|flex-direction:column|flex-wrap:wrap|align-items:(center|flex-start|flex-end|baseline)"
                      r"|justify-content:space-between|gap:(8px|12px)|font-size:var\(--fs-(xs|sm|md|lg)\)|font-weight:(400|600)|white-space:nowrap|cursor:pointer|text-decoration:underline|width:fit-content|display:inline)$")


def estilos_do(caminho):
    return ESTILO.findall(caminho.read_text(encoding="utf-8"))


class TestContagemDeStyle(unittest.TestCase):
    def test_nenhum_modelo_ganha_style(self):
        for caminho in MODELOS:
            n = len(estilos_do(caminho))
            limite = LIMITE_POR_MODELO.get(caminho.name, 0)
            self.assertLessEqual(n, limite, f"{caminho.name} tem {n} style=\"...\" e o limite é {limite}: use uma peça u-* do style.css (ou crie uma) em vez de escrever o estilo na tela")

    def test_o_total_nao_sobe(self):
        self.assertLessEqual(sum(len(estilos_do(c)) for c in MODELOS), LIMITE_TOTAL)

    def test_o_limite_acompanha_a_descida(self):
        """Quando um modelo perde estilo, o limite dele desce junto (senão a folga deixa um novo entrar escondido)."""
        folgas = {c.name: (LIMITE_POR_MODELO.get(c.name, 0), len(estilos_do(c))) for c in MODELOS if len(estilos_do(c)) < LIMITE_POR_MODELO.get(c.name, 0)}
        self.assertEqual(folgas, {}, "baixe o número em LIMITE_POR_MODELO (e LIMITE_TOTAL)")
        self.assertEqual(sum(LIMITE_POR_MODELO.values()), LIMITE_TOTAL)


class TestLargurasDeCorte(unittest.TestCase):
    def test_a_tela_muda_de_forma_em_poucas_larguras(self):
        """UI-21 do plano da interface: eram 14 larguras, várias quase iguais (480, 520 e 600; 1200 e 1300). Regra nova usa uma das quatro: 480, 700, 900 ou 1200 px (e o +1 de quem começa logo depois).
        Ficaram duas exceções medidas: quatro quadros lado a lado só cabem acima de 1300 px, e Itens ao lado da situação, na ficha do contrato, só acima de 1650 px. (`@container` mede o quadro, não a tela.)"""
        larguras = {int(n) for media in re.findall(r"@media[^{]*", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)) for n in re.findall(r"(?:min|max)-width:\s*(\d+)px", media)}
        self.assertEqual(sorted(larguras - {480, 481, 700, 701, 900, 901, 1200, 1300, 1650}), [])


class TestEspacosDosStyleNaRegua(unittest.TestCase):
    def test_nenhum_espaco_fora_da_regua_dentro_de_style(self):
        sobrando = []
        for caminho in MODELOS:
            for estilo in estilos_do(caminho):
                for decl in re.finditer(r"(?<![\w-])((?:padding|margin)(?:-(?:top|bottom|left|right))?|gap)\s*:\s*([^;{}]+)", estilo):
                    for tok in re.findall(r"-?\d+(?:\.\d+)?px", decl.group(2)):
                        if tok not in NA_REGUA:
                            sobrando.append((caminho.name, decl.group(0).strip()))
        self.assertEqual(sobrando, [], "espaço fora da régua (4, 8, 12, 16, 24, 32 px) escrito na tela")

    def test_o_que_ja_tem_peca_nao_e_escrito_de_novo(self):
        repetidos = []
        for caminho in MODELOS:
            for estilo in estilos_do(caminho):
                if "{" in estilo:
                    continue
                decls = [re.sub(r"\s+", "", d).lower() for d in estilo.split(";") if d.strip()]
                util = [d for d in decls if d != "display:none"]
                if util and all(COM_PECA.match(d) for d in util):
                    repetidos.append((caminho.name, estilo.strip()))
        self.assertEqual(repetidos, [], "esse estilo já tem peça u-*: troque o style por class")


class TestPecasUtilitarias(unittest.TestCase):
    def _definidas(self):
        return set(re.findall(r"\.(u-[a-z0-9-]+)\s*\{", CSS))                    # (sem confundir com "menu-exportar": o u- tem de começar a palavra)

    def _usadas(self):
        usadas = set()
        for caminho in MODELOS + sorted((RAIZ / "app" / "static" / "js").glob("*.js")):
            for valor in re.findall(r'class="([^"]*)"|classList\.\w+\(([^)]*)\)', caminho.read_text(encoding="utf-8")):
                for parte in valor:
                    usadas.update(re.findall(r"(?<![\w-])u-[a-z0-9-]+", parte))
        return usadas

    def test_toda_peca_usada_existe_no_css(self):
        self.assertEqual(sorted(self._usadas() - self._definidas()), [], "classe u-* usada numa tela e não definida no style.css")

    def test_toda_peca_do_css_e_usada(self):
        """O sistema não tem classe morta (analise de 16/11/2026): peça que nenhuma tela usa sai do CSS."""
        self.assertEqual(sorted(self._definidas() - self._usadas()), [])

    def test_as_pecas_de_espaco_usam_a_regua(self):
        for m in re.finditer(r"\.u-(mt|mb|gap)-(\d)\{([^}]*)\}", CSS):
            tipo, n, corpo = m.groups()
            propriedade = {"mt": "margin-top", "mb": "margin-bottom", "gap": "gap"}[tipo]
            esperado = "0" if n == "0" else f"var(--sp-{n})"
            self.assertIn(f"{propriedade}:{esperado}", corpo.replace(" ", ""), f".u-{tipo}-{n}")

    def test_as_pecas_vencem_a_regra_da_tela_menos_as_de_display(self):
        """O style="..." que a peça substitui vencia qualquer regra de tela (um `.field label{font-weight:600}` ganhava de `.u-normal` sem `!important`). Já o display fica sem: um script o muda com
        `style.display` e o atributo `hidden` precisa continuar valendo."""
        corpo_da_peca = {m.group(1): m.group(2) for m in re.finditer(r"\.(u-[a-z0-9-]+)\{([^}]*)\}", CSS)}
        for nome, corpo in corpo_da_peca.items():
            if nome in ("u-flex", "u-inline"):
                self.assertNotIn("!important", corpo, nome)
                self.assertRegex(corpo, r"^display:")
            else:
                for decl in [d for d in corpo.split(";") if d.strip()]:
                    self.assertIn("!important", decl, f"{nome}: {decl}")

    def test_o_display_none_dos_scripts_continua_escrito_na_tela(self):
        """Os elementos que um script liga e desliga seguem com `style="display:none"` (e não com uma peça): com `style.display = ''` o script os mostra de novo."""
        total = sum(estilo.count("display:none") for c in MODELOS for estilo in estilos_do(c))
        self.assertGreaterEqual(total, 25)


if __name__ == "__main__":
    unittest.main()
