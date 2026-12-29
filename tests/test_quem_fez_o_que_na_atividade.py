"""Testes da categoria "Atividade: quem fez o quê" (pedido do dono, 29/12/2026).

- Edição de contrato e de conta, lançamento novo no Caixa, situação do contrato da planilha antiga e exceção de restrição ficam na Atividade, com o antes e o depois.
- O nome de quem fez vem de um lugar fixo da linha: um número ou uma descrição digitada com " por outra pessoa:" não troca o nome.
- O endereço pedido entra limpo no registro de acessos.

Rodar com:
    python -m unittest tests.test_quem_fez_o_que_na_atividade
"""
import http.client
import logging
import sys
import unittest
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main as main_mod  # noqa: E402
from app.utils import filtrar_atividade, ler_atividade_recente  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402


class _Base(BaseComServidor):
    def _linhas_novas(self, fazer):
        """As linhas que a ação escreveu no arquivo da Atividade, como a tela as lê, da mais antiga para a mais nova."""
        arquivo = main_mod.LOG_DIR / "atividade.log"
        antes = len(ler_atividade_recente(arquivo, limite=None))
        self.resposta = fazer()
        linhas = ler_atividade_recente(arquivo, limite=None)
        return linhas[:len(linhas) - antes][::-1]

    def _uma(self, caminho, dados):
        (linha,) = self._linhas_novas(lambda: self._pedido("POST", caminho, dados))
        self.assertIn(self.resposta.tipo, ("success", "warning"), self.resposta.msg)
        self.assertEqual(linha["usuario"], "admin", linha)
        return linha["mensagem"]

    def _nenhuma(self, caminho, dados, tipo="success"):
        self.assertEqual(self._linhas_novas(lambda: self._pedido("POST", caminho, dados)), [])
        self.assertEqual(self.resposta.tipo, tipo, self.resposta.msg)


class TestEdicoesNaAtividade(_Base):
    def _contrato(self, **extra):
        self.cli, self.equip = self._cliente(), self._equipamento()
        r, loc = self._gerar(self.cli, [(self.equip, 2, "diaria")], **extra)
        self.assertEqual(r.tipo, "success", r.msg)
        return loc, self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)

    def _editar(self, loc, cliente, numero, **extra):
        return self._linhas_novas(lambda: self._editar_contrato(loc, cliente, numero, [(self._itens(loc)[0], self.equip, 2, "diaria")], **extra))

    def test_edicao_do_contrato_diz_o_que_mudou(self):
        loc, numero = self._contrato()
        self.assertEqual(self._editar(loc, self.cli, numero), [])                    # salvar igual não escreve
        self.assertEqual(self.resposta.tipo, "success", self.resposta.msg)
        valor = self._um("SELECT valor_original FROM locacoes WHERE id=?", loc)
        novo = self._cliente()
        nomes = [self._um("SELECT nome FROM clientes WHERE id=?", c) for c in (self.cli, novo)]
        linhas = self._editar(loc, novo, numero, inicio="2026-09-02T08:00", desconto="2")
        self.assertEqual(self.resposta.tipo, "success", self.resposta.msg)
        (linha,) = linhas
        self.assertEqual(linha["usuario"], "admin")
        texto = linha["mensagem"]
        self.assertTrue(texto.startswith(f"Contrato {numero} editado por admin: cliente {nomes[0]} → {nomes[1]}; início 01/09/2026 08:00 → 02/09/2026 08:00; desconto R$ 0,00 → R$ 2,00; valor "), texto)
        self.assertNotEqual(self._um("SELECT valor_original FROM locacoes WHERE id=?", loc), valor)
        self.assertNotIn("frete", texto)

    def test_edicao_recusada_nao_escreve(self):
        loc, numero = self._contrato()
        self.assertEqual(self._editar(loc, self.cli, ""), [])

    def test_excecao_de_restricao_aparece_e_a_troca_de_cliente_diz_que_ela_saiu(self):
        restrito, self.equip = self._cliente(), self._equipamento()
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='cheque' WHERE id=?", restrito)
        numero = f"EX-{self._n()}"
        (linha,) = self._linhas_novas(lambda: self._gerar(restrito, [(self.equip, 2, "diaria")], numero=numero, excecao_restricao="1", excecao_motivo="pagou adiantado"))
        self.assertTrue(linha["mensagem"].startswith(f"Exceção de restrição autorizada por admin: contrato {numero}, cliente "), linha)
        self.assertEqual(linha["usuario"], "admin")
        loc = self._um("SELECT id FROM locacoes WHERE numero_contrato=?", numero)
        (linha,) = self._editar(loc, self._cliente(), numero)
        self.assertIn("; saiu a exceção de restrição do cliente anterior, autorizada por admin (pagou adiantado)", linha["mensagem"])

    def test_contrato_da_planilha_registra_pagamento_e_situacao(self):
        loc = self._sql("INSERT INTO locacoes (cliente_id, numero_original, origem, status_financeiro, status_operacional) VALUES (?, 'P-9', 'migrado', 'pendente', 'aberto') RETURNING id",
                        self._cliente())[0][0]
        caminho = f"/locacoes/{loc}/status"
        pagamento, situacao = self._linhas_novas(lambda: self._pedido("POST", caminho, {"status_financeiro": "pago", "status_operacional": "encerrado"}))
        self.assertEqual(pagamento["mensagem"], "Pagamento do contrato P-9 ajustado por admin: de Pendente para Pago.")
        self.assertEqual(situacao["mensagem"], "Situação do contrato P-9 ajustada por admin: de Aberto para Devolvido.")
        self._nenhuma(caminho, {"status_financeiro": "pago", "status_operacional": "encerrado"})

    def test_contas_editadas_e_lancamento_novo(self):
        cli = self._cliente()
        d = f"avulsa {self._n()}"
        self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": cli, "descricao": d, "valor": "50", "vencimento": "2026-10-30", "forma_pagamento": "", "locacao_id": ""})
        conta = self._um("SELECT id FROM contas_receber WHERE descricao=?", d)
        dados = {"descricao": d, "valor": "40", "vencimento": "2026-11-05", "forma_pagamento": "PIX"}
        self.assertEqual(self._uma(f"/financeiro/receber/{conta}/editar", dados),
                         f"Conta a receber {conta} editada por admin: valor R$ 50,00 → R$ 40,00; vencimento 30/10/2026 → 05/11/2026; forma de pagamento — → PIX.")
        self._nenhuma(f"/financeiro/receber/{conta}/editar", dados)
        self._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": "", "descricao": d, "valor": "70", "vencimento": "2026-10-30", "categoria": "Peças"})
        conta = self._um("SELECT id FROM contas_pagar WHERE descricao=?", d)
        self.assertEqual(self._uma(f"/financeiro/pagar/{conta}/editar", {"descricao": "outra", "valor": "70", "vencimento": "2026-10-30", "categoria": ""}),
                         f"Conta a pagar {conta} editada por admin: descrição {d} → outra; categoria Peças → —.")
        texto = self._uma("/financeiro/movimentacao/novo", {"tipo": "saida", "valor": "30", "data": "2026-09-30", "categoria": "", "descricao": d})
        self.assertEqual(texto, f"Lançamento {self._um('SELECT id FROM movimentacoes WHERE descricao=?', d)} do caixa registrado por admin: saída de R$ 30,00 de 30/09/2026 ({d}).")
        self._nenhuma("/financeiro/movimentacao/novo", {"tipo": "saida", "valor": "0", "data": "2026-09-30", "categoria": "", "descricao": d}, "danger")

    def test_conta_de_contrato_editada(self):
        loc, _ = self._contrato()
        conta, valor = self._sql("SELECT id, valor FROM contas_receber WHERE locacao_id=?", loc)[0]
        texto = self._uma(f"/financeiro/receber/{conta}/editar", {"descricao": "", "valor": str(valor - 1), "vencimento": "2026-10-01", "forma_pagamento": ""})
        self.assertTrue(texto.startswith(f"Conta a receber {conta} editada por admin: valor R$ "), texto)


class TestONomeVemDoLugarFixo(_Base):
    def test_texto_digitado_nao_troca_o_nome(self):
        cli = self._cliente(f"X por outra: {self._n()}")
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='x' WHERE id=?", cli)
        d = f"pago por outra: {self._n()}"
        self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "30", "data": "2026-09-30", "categoria": "", "descricao": d})
        lancamento = self._um("SELECT id FROM movimentacoes WHERE descricao=?", d)
        self.assertIn("outra", self._uma(f"/financeiro/movimentacao/{lancamento}/excluir", {"motivo": "lançado errado"}))
        self.assertIn("outra", self._uma(f"/clientes/{cli}/liberar-restricao", {"motivo": "pagou tudo em dia", "motivo_liberacao": "pagou tudo em dia"}))

    def test_a_tela_e_o_filtro_usam_so_o_lugar_fixo(self):
        marca = f"marca {self._n()}"
        self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "30", "data": "2026-09-30", "categoria": "", "descricao": f"por outra: {marca}"})
        linhas = [l for l in ler_atividade_recente(main_mod.LOG_DIR / "atividade.log", limite=None) if marca in l["mensagem"]]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(filtrar_atividade(linhas, pessoa="outra"), [])
        self.assertEqual(filtrar_atividade(linhas, pessoa="ADMIN"), linhas)
        corpo = unescape(self._pedido("GET", "/config/atividade").corpo)
        self.assertIn(marca, corpo)
        self.assertNotIn("[por:", corpo)

    def test_aviso_do_proprio_sistema_fica_sem_nome(self):
        marca = f"aviso {self._n()}"
        logging.getLogger("locacao").error("[ATIVIDADE] Backup automático falhou por admin: %s", marca)      # fora de um pedido: ninguém logado
        (linha,) = [l for l in ler_atividade_recente(main_mod.LOG_DIR / "atividade.log", limite=None) if marca in l["mensagem"]]
        self.assertIsNone(linha["usuario"])

    def test_datas_inventadas_no_endereco_nao_entram_na_atividade(self):
        for relatorio in ("vendas-de-acessorios", "locacoes", "faturamento", "faturamento-equipamentos"):
            linhas = self._linhas_novas(lambda: self._pedido("GET", f"/relatorios/{relatorio}?formato=csv&inicio=2026-10-01+por+outra%3A+x&fim=por+outra"))
            self.assertEqual(len(linhas), 1, relatorio)
            self.assertNotIn("outra", linhas[0]["mensagem"], relatorio)


class TestRegistroDeAcessos(_Base):
    def test_o_endereco_entra_limpo_e_curto(self):
        for caminho in ("/x%20200%20admin%205ms%1b[2K", "/" + "y" * 5000):
            conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
            conn.request("GET", caminho)
            conn.getresponse().read()
            conn.close()
        ultimas = (main_mod.LOG_DIR / "acesso.log").read_text(encoding="utf-8").splitlines()[-2:]
        self.assertIn(" GET /x%20200%20admin%205ms%1B%5B2K 303 - ", ultimas[0])
        self.assertLess(len(ultimas[1]), 300)


if __name__ == "__main__":
    unittest.main()
