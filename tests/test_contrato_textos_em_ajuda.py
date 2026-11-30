"""Teste do PASSO 4.4 do plano visual (Fase 4 — Telas densas): textos da tela do Contrato.

- os três parágrafos explicativos longos dos cartões Status e Financeiro do contrato viraram o
  componente .ajuda (ícone "?" com dica) que a tela "Novo relatório" já usava, com o TEXTO EXATO de antes:
    1. Status: "A situação do contrato (em andamento, ...) é calculada sozinha ..." -> "?" ao lado do título;
    2. Status: dica do "Ajuste manual" ("Os pagamentos são lançados no campo ...") -> "?" ao lado do rótulo;
    3. Financeiro do contrato: "Valor realizado" é a soma ... -> "?" ao lado do título;
- nada mais saiu da tela: os avisos que carregam um valor ou uma decisão (situação do pagamento, confirmação
  de ajuste, saldo em posse, renovações, links do Financeiro) continuam visíveis;
- a dica abre embaixo do ícone; se ela passaria da borda da tela (celular, coluna da direita), um pequeno
  script da base.html a empurra para dentro dela.

Só verifica a estrutura do CSS/HTML, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
HTML = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")

# os três textos, letra por letra, como estavam na tela antes deste passo
TEXTO_SITUACAO = (
    'A situação do contrato (em andamento, pendente de devolução, devolvido parcial, devolvido, devolvido danificado...) é '
    'calculada sozinha pelos prazos e pelos relatórios: ele passa a "devolvido" assim que todo o equipamento volta, sem '
    'precisar fechar nada. Se algum relatório foi marcado com "Algum equipamento voltou com defeito", ao voltar tudo ele passa a '
    '"devolvido danificado" (enquanto ainda há peça com o cliente, só aparece a etiqueta "com defeito"). '
    'Só "não devolvido" é uma decisão sua, pelo botão "Marcar como não devolvido", que aparece lá embaixo depois do prazo.'
)
TEXTO_AJUSTE = (
    'Os pagamentos são lançados no campo "valor pago" dos relatórios do contrato ou em "Registrar pagamento", '
    'nas contas a receber do Financeiro (pode ser só uma parte); o Pago, o Parcial e o Pendente mudam sozinhos. '
    'Cortesia ou Não aplicável tiram o contrato do faturamento e do ranking do Dashboard. '
    'Use "Não aplicável" quando há dúvida sobre o pagamento ou alguma informação do contrato se perdeu.'
)
TEXTO_REALIZADO = (
    '"Valor realizado" é a soma do que já foi calculado nos relatórios registrados — pode ser menor que o valor '
    'contratado quando o equipamento volta antes, ou maior quando fica além do prazo: a devolução é cobrada '
    'pelos dias em que o equipamento ficou com o cliente. A remessa só registra a entrega; o valor dela nasce na '
    'devolução. No contrato marcado como não devolvido, entra também o equipamento que não voltou, cobrado pelos '
    'dias até a marcação.'
)


def _dica(id_):
    m = re.search(
        r'<span class="ajuda" tabindex="0" role="img" aria-label="([^"]+)" aria-describedby="' + re.escape(id_) + r'">\s*'
        r'<span class="ajuda-icone" aria-hidden="true">\?</span>\s*'
        r'<span class="ajuda-texto" role="tooltip" id="' + re.escape(id_) + r'">(.*?)</span>\s*</span>',
        HTML,
        re.S,
    )
    assert m, f"não achei o componente .ajuda de id {id_}"
    return m.group(1), m.group(2)


class TestTextosViraramAjuda(unittest.TestCase):
    def test_texto_exato_das_tres_dicas(self):
        self.assertEqual(_dica("ajuda-situacao-contrato")[1], TEXTO_SITUACAO)
        self.assertEqual(_dica("ajuda-ajuste-manual")[1], TEXTO_AJUSTE)
        self.assertEqual(_dica("ajuda-valor-realizado")[1], TEXTO_REALIZADO)

    def test_cada_texto_aparece_uma_so_vez(self):
        for texto in (TEXTO_SITUACAO, TEXTO_AJUSTE, TEXTO_REALIZADO):
            self.assertEqual(HTML.count(texto), 1, texto[:40])

    def test_os_paragrafos_avulsos_sairam(self):
        self.assertNotRegex(HTML, r'<p class="faint"[^>]*>\s*A situação do contrato')
        self.assertNotRegex(HTML, r'<div class="hint">\s*Os pagamentos são lançados')
        self.assertNotRegex(HTML, r'<p class="faint"[^>]*>\s*"Valor realizado"')

    def test_cada_ajuda_tem_nome_acessivel_e_ids_unicos(self):
        ids = ("ajuda-situacao-contrato", "ajuda-ajuste-manual", "ajuda-valor-realizado")
        for i in ids:
            rotulo, _ = _dica(i)
            self.assertTrue(rotulo.strip())
            self.assertEqual(len(re.findall(r'\bid="' + i + '"', HTML)), 1)


class TestOndeCadaIconeFica(unittest.TestCase):
    def test_status_tem_o_icone_ao_lado_do_titulo_so_no_contrato_do_sistema(self):
        m = re.search(
            r"\{% if locacao\.origem == 'sistema' %\}\s*<div class=\"titulo-com-ajuda\">\s*<h2>Situação</h2>\s*"
            r'<span class="ajuda"[^>]*aria-describedby="ajuda-situacao-contrato">.*?</div>\s*'
            r"\{% else %\}\s*<h2>Situação</h2>\s*\{% endif %\}",
            HTML,
            re.S,
        )
        self.assertIsNotNone(m, "o título Status precisa ter o '?' no contrato do sistema e ficar simples no migrado")

    def test_ajuste_manual_tem_o_icone_ao_lado_do_rotulo(self):
        self.assertRegex(
            HTML,
            r'<div class="rotulo-com-ajuda">\s*<label>Ajuste manual</label>\s*'
            r'<span class="ajuda"[^>]*aria-describedby="ajuda-ajuste-manual">',
        )

    def test_financeiro_tem_o_icone_ao_lado_do_titulo(self):
        self.assertRegex(
            HTML,
            r'<div class="titulo-com-ajuda">\s*<h2>Financeiro do contrato</h2>\s*'
            r'<span class="ajuda"[^>]*aria-describedby="ajuda-valor-realizado">',
        )

    def test_os_dois_cartoes_nao_precisam_de_classe_para_ancorar_a_dica(self):
        # desde o ajuste "textos explicativos em todo o sistema" a ancoragem no cartão é automática (:has)
        self.assertNotIn("card-ajuda", HTML)


class TestNadaMaisSaiuDaTela(unittest.TestCase):
    def test_avisos_com_valor_ou_decisao_continuam_visiveis(self):
        for trecho in (
            "calculada dos pagamentos registrados (nos relatórios e no Financeiro):",
            "já recebido antes deste ajuste manual — o ajuste muda só a cobrança do contrato",
            "Confirmo mudar para Cortesia/Não aplicável mesmo já tendo",
            "Ainda há {{ saldo_total_em_posse|plural('equipamento', 'equipamentos') }} com o cliente",
            "Ver as contas a receber no Financeiro →",
            "Lançar outra conta a receber deste contrato",
            "(o cliente paga uma parte agora e o resto depois)",
        ):
            self.assertIn(trecho, HTML, trecho)

    def test_contrato_migrado_continua_com_os_dois_selects_do_status(self):
        self.assertIn('<label for="campo-status-operacional">Situação do contrato</label>', HTML)
        self.assertIn("<label>Situação do pagamento</label>", HTML)


class TestCssDaDica(unittest.TestCase):
    def _regra(self, seletor):
        m = re.search(re.escape(seletor) + r"\{([^}]*)\}", CSS)
        self.assertIsNotNone(m, f"não achei a regra {seletor}")
        return m.group(1).replace(" ", "")

    def test_titulo_com_ajuda_alinha_e_passa_a_margem_para_o_conjunto(self):
        regra = self._regra(".titulo-com-ajuda")
        self.assertIn("display:flex", regra)
        self.assertIn("align-items:center", regra)
        self.assertIn("margin-bottom:var(--sp-3)", regra)
        self.assertIn("margin-bottom:0", self._regra(".titulo-com-ajuda h2"))

    def test_dica_nao_e_mais_ancorada_no_cartao(self):
        # a ancoragem no cartão deixava a dica longe do ícone (num campo da coluna da direita ela abria na esquerda,
        # cobrindo outro campo); agora a dica abre embaixo do ícone e um script só a empurra para dentro da tela
        self.assertNotIn(".card:has(.ajuda)", CSS)
        self.assertNotIn(".card-ajuda", CSS)

    def test_componente_original_da_ajuda_nao_mudou(self):
        # a tela "Novo relatório" continua usando o mesmo componente, com a dica ancorada no ícone
        regra = self._regra(".ajuda")
        self.assertIn("position:relative", regra)
        texto = self._regra(".ajuda-texto")
        self.assertIn("width:360px", texto)
        self.assertIn("left:0", texto)
        self.assertIn("top:calc(100%+8px)", texto)
        self.assertIn("max-width:80vw", texto)


if __name__ == "__main__":
    unittest.main()
