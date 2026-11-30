"""Testes: OBSERVAÇÕES do contrato (anotações avulsas da locação).

- no formulário da Calculadora (contrato novo e edição) o campo "Observações" fica no fim, acima dos botões; o texto vai para locacoes.observacoes (até 500 caracteres,
  quebra de linha aceita, espaços das pontas cortados, em branco = nenhuma);
- a ficha do contrato mostra o cartão "Observações" logo abaixo dos dados do topo, só quando há texto (contrato do sistema); sem texto a ficha fica como era;
- o contrato antigo (da planilha), que não abre na Calculadora, mostra o cartão sempre, com o botão Editar e um formulário que salva na própria ficha;
- o aviso de edição simultânea olha as observações: quem abriu a tela de edição antes de outra pessoa mudar o texto é avisado;
- o texto digitado nunca vira HTML.

Rodar com:
    python -m unittest tests.test_observacoes_do_contrato
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import LIMITE_OBSERVACOES, texto_de_varias_linhas
from tests.ajuda_servidor import BaseComServidor

TOKEN = re.compile(r'name="versao" value="([0-9a-f]{16})"')


class TestTextoDeVariasLinhas(unittest.TestCase):
    def test_a_quebra_de_linha_conta_um_caractere(self):
        self.assertEqual(texto_de_varias_linhas("a\r\nb\rc\nd"), "a\nb\nc\nd")
        self.assertEqual(len(texto_de_varias_linhas("a\r\n" * 10)), 20)

    def test_o_que_nao_e_texto_vira_em_branco(self):
        for valor in (None, 5, object(), ["x"]):
            self.assertEqual(texto_de_varias_linhas(valor), "")
        self.assertEqual(texto_de_varias_linhas(""), "")


class TestObservacoesDoContrato(BaseComServidor):
    def _novo(self, observacoes=None, **extra):
        cli, eq = self._cliente(), self._equipamento()
        if observacoes is not None:
            extra["observacoes"] = observacoes
        r, loc = self._gerar(cli, [(eq, 2, "diaria")], **extra)
        return r, loc, cli, eq

    def _obs(self, loc):
        return self._um("SELECT observacoes FROM locacoes WHERE id=?", loc)

    # ---------------------------------------------------------------------------------- Calculadora
    def test_o_formulario_tem_o_campo_no_fim_acima_dos_botoes(self):
        cli = self._cliente()
        pagina = self._pedido("GET", f"/calculadora?cliente_id={cli}").corpo
        self.assertIn('<textarea id="campo-observacoes" name="observacoes"', pagina)
        self.assertLess(pagina.index('name="frete"'), pagina.index('name="observacoes"'))
        self.assertLess(pagina.index('name="observacoes"'), pagina.index("Gerar contrato</button>"))

    def test_contrato_novo_guarda_o_texto_cortando_as_pontas(self):
        r, loc, _c, _e = self._novo("  Entregar na portaria B.\nCliente paga na entrega.  ")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._obs(loc), "Entregar na portaria B.\nCliente paga na entrega.")

    def test_em_branco_nao_guarda_nada(self):
        for texto in (None, "", "   \n  "):
            r, loc, _c, _e = self._novo(texto)
            self.assertEqual(r.tipo, "success", r.msg)
            self.assertIsNone(self._obs(loc), repr(texto))

    def test_o_limite_de_500_caracteres(self):
        r, loc, _c, _e = self._novo("x" * LIMITE_OBSERVACOES)
        self.assertEqual(r.tipo, "success", r.msg)
        numero = f"LIM-{self._n()}"
        cli, eq = self._cliente(), self._equipamento()
        r, loc2 = self._gerar(cli, [(eq, 1, "diaria")], numero=numero, observacoes="x" * (LIMITE_OBSERVACOES + 1))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("O campo observações", r.msg)
        self.assertIsNone(loc2, "recusado: o contrato não foi criado")

    def test_a_caixa_de_texto_nao_deixa_digitar_alem_do_limite(self):
        cli = self._cliente()
        calculadora = self._pedido("GET", f"/calculadora?cliente_id={cli}").corpo
        self.assertRegex(calculadora, rf'<textarea id="campo-observacoes" name="observacoes" maxlength="{LIMITE_OBSERVACOES}"')
        antigo = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-05-01') RETURNING id", f"M-{self._n()}")[0][0]
        ficha = self._pedido("GET", f"/locacoes/{antigo}").corpo
        self.assertRegex(ficha, rf'<textarea name="observacoes" maxlength="{LIMITE_OBSERVACOES}"')

    def test_o_navegador_manda_a_quebra_de_linha_com_dois_caracteres_e_o_limite_conta_um(self):
        """Um texto de 500 caracteres com 10 quebras de linha: a caixa (maxlength) o aceita, o navegador o envia com CRLF (510 no envio) e o sistema tem de aceitar também."""
        texto_do_navegador = ("a" * 49 + "\r\n") * 10                      # 49 letras + 1 quebra, dez vezes = 500 caracteres na caixa
        r, loc, _c, _e = self._novo(texto_do_navegador)
        self.assertEqual(r.tipo, "success", r.msg)
        guardado = self._obs(loc)
        self.assertNotIn("\r", guardado)
        self.assertEqual(len(guardado), 499)                                # (as pontas são cortadas: a última quebra sai)
        # com 501 caracteres na caixa continua recusado
        cli, eq = self._cliente(), self._equipamento()
        r, loc2 = self._gerar(cli, [(eq, 1, "diaria")], numero=f"CRLF-{self._n()}", observacoes=("a" * 49 + "\r\n") * 10 + "b")
        self.assertEqual(r.tipo, "danger")
        self.assertIsNone(loc2)

    def test_na_ficha_do_contrato_antigo_vale_a_mesma_regra(self):
        antigo = self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-05-01') RETURNING id", f"M-{self._n()}")[0][0]
        r = self._pedido("POST", f"/locacoes/{antigo}/observacoes", {"observacoes": ("a" * 49 + "\r\n") * 10})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertNotIn("\r", self._obs(antigo))

    def test_caractere_de_controle_e_recusado(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "diaria")], observacoes="ab\x00cd")
        self.assertNotEqual(r.tipo, "success")
        self.assertIsNone(loc)

    def test_editar_troca_o_texto_e_limpa(self):
        r, loc, cli, eq = self._novo("primeira")
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        item = self._itens(loc)[0]
        r = self._editar_contrato(loc, cli, numero, [(item, eq, 2, "diaria")], observacoes="segunda\nlinha 2")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._obs(loc), "segunda\nlinha 2")
        r = self._editar_contrato(loc, cli, numero, [(item, eq, 2, "diaria")], observacoes="")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIsNone(self._obs(loc))

    def test_a_tela_de_edicao_traz_o_texto_escapado(self):
        r, loc, cli, eq = self._novo("<b>negrito</b> & \"aspas\"")
        pagina = self._pedido("GET", f"/calculadora?locacao_id={loc}").corpo
        self.assertIn("&lt;b&gt;negrito&lt;/b&gt; &amp; &#34;aspas&#34;", pagina)
        self.assertNotIn("<b>negrito</b>", pagina)

    def test_editar_recusado_nao_muda_o_texto(self):
        r, loc, cli, eq = self._novo("fica assim")
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, cli, numero, [(self._itens(loc)[0], eq, 2, "diaria")], observacoes="y" * (LIMITE_OBSERVACOES + 1))
        self.assertEqual(r.tipo, "danger")
        self.assertEqual(self._obs(loc), "fica assim")

    def test_a_edicao_simultanea_olha_as_observacoes(self):
        r, loc, cli, eq = self._novo("texto original")
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        item = self._itens(loc)[0]
        versao = TOKEN.search(self._pedido("GET", f"/calculadora?locacao_id={loc}").corpo).group(1)
        self._editar_contrato(loc, cli, numero, [(item, eq, 2, "diaria")], observacoes="outra pessoa mudou")        # (sem versão: passa)
        r = self._editar_contrato(loc, cli, numero, [(item, eq, 2, "diaria")], observacoes="minha versão", versao=versao)
        self.assertEqual(r.tipo, "warning")
        self.assertIn("alterado por outra pessoa", r.msg)
        self.assertEqual(self._obs(loc), "outra pessoa mudou")

    # ---------------------------------------------------------------------------------- ficha
    def test_a_ficha_mostra_o_cartao_logo_abaixo_dos_dados_do_topo(self):
        r, loc, _c, _e = self._novo("Entregar na portaria B.\nLigar antes.")
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn('id="cartao-observacoes"', pagina)
        self.assertIn("Entregar na portaria B.\nLigar antes.", pagina)
        self.assertIn("white-space:pre-line", pagina)
        self.assertGreater(pagina.index('id="cartao-observacoes"'), pagina.index("Equipamentos com o cliente"))
        self.assertLess(pagina.index('id="cartao-observacoes"'), pagina.index("<h2>Itens</h2>"))
        self.assertNotIn("Salvar observações", pagina, "contrato do sistema se edita pela Calculadora")

    def test_contrato_do_sistema_sem_texto_nao_ganha_cartao(self):
        r, loc, _c, _e = self._novo()
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertNotIn("cartao-observacoes", pagina)
        self.assertNotIn("Nenhuma observação", pagina)

    def test_o_texto_da_ficha_e_escapado(self):
        r, loc, _c, _e = self._novo("<script>alert(1)</script>")
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", pagina)
        self.assertNotIn("<script>alert(1)</script>", pagina)

    # ---------------------------------------------------------------------------------- contrato antigo (da planilha)
    def _antigo(self):
        return self._sql("INSERT INTO locacoes (numero_original, origem, data_evento) VALUES (?, 'migrado', '2020-05-01') RETURNING id", f"M-{self._n()}")[0][0]

    def test_contrato_antigo_mostra_o_cartao_sempre_com_o_botao_editar(self):
        loc = self._antigo()
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn('id="cartao-observacoes"', pagina)
        self.assertIn("Nenhuma observação.", pagina)
        self.assertIn(f'action="/locacoes/{loc}/observacoes"', pagina)
        self.assertIn("Salvar observações", pagina)

    def test_contrato_antigo_salva_na_propria_ficha(self):
        loc = self._antigo()
        r = self._pedido("POST", f"/locacoes/{loc}/observacoes", {"observacoes": "  Contrato antigo: cliente pediu desconto.\nVer com admin.  "})
        self.assertEqual((r.tipo, r.msg), ("success", "Observações salvas."))
        self.assertEqual(self._obs(loc), "Contrato antigo: cliente pediu desconto.\nVer com admin.")
        pagina = self._pedido("GET", f"/locacoes/{loc}").corpo
        self.assertIn("Contrato antigo: cliente pediu desconto.", pagina)
        self.assertNotIn("Nenhuma observação.", pagina)
        # em branco limpa
        r = self._pedido("POST", f"/locacoes/{loc}/observacoes", {"observacoes": ""})
        self.assertEqual(r.tipo, "success")
        self.assertIsNone(self._obs(loc))

    def test_contrato_antigo_so_muda_as_observacoes(self):
        loc = self._antigo()
        self._sql("UPDATE locacoes SET valor_total=123.0, situacao_original='x' WHERE id=?", loc)
        antes = [tuple(r) for r in self._sql("SELECT numero_original, data_evento, valor_total, situacao_original, status_financeiro, origem FROM locacoes WHERE id=?", loc)]
        self._pedido("POST", f"/locacoes/{loc}/observacoes", {"observacoes": "uma nota"})
        depois = [tuple(r) for r in self._sql("SELECT numero_original, data_evento, valor_total, situacao_original, status_financeiro, origem FROM locacoes WHERE id=?", loc)]
        self.assertEqual(antes, depois)

    def test_limite_e_recusas_da_rota(self):
        loc = self._antigo()
        r = self._pedido("POST", f"/locacoes/{loc}/observacoes", {"observacoes": "z" * (LIMITE_OBSERVACOES + 1)})
        self.assertEqual(r.tipo, "danger")
        self.assertIsNone(self._obs(loc))
        r = self._pedido("POST", "/locacoes/99999999/observacoes", {"observacoes": "x"})
        self.assertEqual((r.tipo, r.msg), ("danger", "Contrato não encontrado. Volte à lista e abra de novo."))
        r, sistema, _c, _e = self._novo("do sistema")
        r = self._pedido("POST", f"/locacoes/{sistema}/observacoes", {"observacoes": "tentando por aqui"})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("botão Editar", r.msg)
        self.assertEqual(self._obs(sistema), "do sistema")


if __name__ == "__main__":
    unittest.main()
