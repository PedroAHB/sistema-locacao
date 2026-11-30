"""COD-05 da análise do frontend de 16/11/2026: a confirmação de quem apaga, cancela ou desfaz vale também no servidor.

Antes, a pergunta "Confirma o cancelamento desta conta?" só existia no JavaScript (`data-confirma`, em `base.js`). A análise mediu: sem o script, "Cancelar conta", "Excluir" e parecidos gravam
direto, sem pergunta. Agora o servidor só apaga, cancela ou desfaz se o pedido trouxer `confirmado=1` (`app/confirmacao.py`); o `base.js` põe o campo DEPOIS do OK da janela. Um clique sem script
chega sem o campo: o servidor não faz nada e volta para a tela de onde veio com o aviso "a ação não foi confirmada".

As 14 rotas (endereço terminado em /excluir, /cancelar ou /desfazer) e o cancelamento da ordem de serviço (pela troca de situação) estão cobertos. O que se trava aqui:
- toda rota POST que termina em /excluir, /cancelar ou /desfazer exige a confirmação (rota nova sem a exigência falha o teste);
- sem o campo (ou com um valor que não é 1) cada uma das rotas recusa e não chega a procurar o registro; com o campo passa para a regra de negócio de sempre;
- com dados de verdade: sem o campo nada muda (telefone, conta a receber, lançamento do caixa); com o campo a ação acontece;
- toda tela (os modelos e as telas montadas) tem a pergunta (`data-confirma` não vazio) em cada botão que apaga, cancela ou desfaz: sem ela o botão ficaria sem saída;
- o `base.js` põe o campo só depois do OK (isso é rodado no navegador de mentira, em tests/test_scripts_das_telas.py).

Rodar com:
    python -m unittest tests.test_confirmacao_no_servidor
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.confirmacao import CAMPO_DE_CONFIRMACAO, MENSAGEM_DE_CONFIRMACAO_AUSENTE
from tests.ajuda_confirmacao import botoes_de_apagar_sem_pergunta, com_confirmacao, exige_confirmacao, rotas_com_confirmacao, rotas_que_apagam
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))
INEXISTENTE = "999999"


def _concreto(caminho, id_=INEXISTENTE):
    return re.sub(r"\{[^}]+\}", id_, caminho)


class TestTodaRotaQueApagaExigeAConfirmacao(unittest.TestCase):
    def test_as_rotas_que_terminam_em_excluir_cancelar_ou_desfazer_exigem(self):
        sem = sorted(set(rotas_que_apagam()) - set(rotas_com_confirmacao()))
        self.assertEqual(sem, [], f"rota que apaga, cancela ou desfaz sem a exigência (`dependencies=[Depends(exigir_confirmacao)]` no decorador): {sem}")
        self.assertGreaterEqual(len(rotas_que_apagam()), 14)

    def test_a_lista_das_rotas_guardadas(self):
        self.assertEqual(sorted(rotas_com_confirmacao()), sorted([
            "/clientes/{cliente_id}/telefone/{telefone_id}/excluir", "/equipamentos/{equip_id}/excluir", "/equipamentos/{equip_id}/unidades/{unidade_id}/excluir",
            "/financeiro/movimentacao/{lancamento_id}/excluir", "/financeiro/pagar/{cid}/cancelar", "/financeiro/receber/{cid}/cancelar", "/financeiro/receber/{cid}/excluir",
            "/locacoes/{locacao_id}/excluir", "/locacoes/{locacao_id}/relatorio/{relatorio_id}/excluir", "/locacoes/{locacao_id}/renovacoes/{renovacao_id}/desfazer",
            "/manutencao/os/{os_id}/custos/{custo_id}/excluir", "/manutencao/os/{os_id}/excluir", "/manutencao/planos/{plano_id}/excluir", "/pendencias/unir/{uniao_id}/desfazer"]))


class TestOAjudanteDoTeste(unittest.TestCase):
    def test_o_pedido_do_teste_faz_o_papel_de_quem_respondeu_ok(self):
        self.assertEqual(com_confirmacao("/financeiro/receber/3/cancelar", {"a": "1"}), {"a": "1", CAMPO_DE_CONFIRMACAO: "1"})
        self.assertEqual(com_confirmacao("/financeiro/receber/3/cancelar", None), {CAMPO_DE_CONFIRMACAO: "1"})
        self.assertEqual(com_confirmacao("/financeiro/receber/3/cancelar", {CAMPO_DE_CONFIRMACAO: ""}), {CAMPO_DE_CONFIRMACAO: ""})        # o teste escolheu: prova a recusa
        self.assertEqual(com_confirmacao("/financeiro/receber/3/editar", {"a": "1"}), {"a": "1"})                                            # rota que não apaga fica como está
        self.assertTrue(exige_confirmacao("/clientes/1/telefone/2/excluir?x=1"))
        self.assertFalse(exige_confirmacao("/clientes/1/telefone/2"))

    def test_o_leitor_de_telas_acusa_o_botao_sem_pergunta(self):
        sem = '<form method="post" action="/financeiro/receber/3/cancelar"><button type="submit">Cancelar conta</button></form>'
        self.assertEqual(botoes_de_apagar_sem_pergunta(sem), [("/financeiro/receber/3/cancelar", 1)])
        vazia = '<form method="post" action="/x/1/excluir" data-confirma=""><button type="submit">Excluir</button></form>'
        self.assertEqual(len(botoes_de_apagar_sem_pergunta(vazia)), 1)
        no_form = '<form method="post" action="/x/1/excluir" data-confirma="Excluir?"><button type="submit">Excluir</button></form>'
        no_botao = '<form method="post" action="/x/1/editar"><button type="submit" formaction="/x/1/excluir" data-confirma="Excluir?">Excluir</button></form>'
        por_id = '<button type="submit" form="f" data-confirma="Excluir?">Excluir</button><form id="f" method="post" action="/x/1/excluir"></form>'
        for html in (no_form, no_botao, por_id):
            self.assertEqual(botoes_de_apagar_sem_pergunta(html), [], html)
        so_salvar = '<form method="post" action="/x/1/editar"><button type="submit">Salvar</button></form>'
        self.assertEqual(botoes_de_apagar_sem_pergunta(so_salvar), [])
        os_cancelar = '<form method="post" action="/manutencao/os/3/status"><input type="hidden" name="novo_status" value="cancelada"><button type="submit">Cancelar OS</button></form>'
        self.assertEqual(len(botoes_de_apagar_sem_pergunta(os_cancelar)), 1)
        os_outra = '<form method="post" action="/manutencao/os/3/status"><input type="hidden" name="novo_status" value="em_analise"><button type="submit">Analisar</button></form>'
        self.assertEqual(botoes_de_apagar_sem_pergunta(os_outra), [])


class TestAsTelasTemAPergunta(unittest.TestCase):
    def test_todo_botao_de_apagar_nos_modelos_tem_a_pergunta(self):
        total = 0
        for caminho in MODELOS:
            texto = caminho.read_text(encoding="utf-8")
            total += len(re.findall(r'(?:action|formaction)="[^"]*/(?:excluir|cancelar|desfazer)"', texto))
            self.assertEqual(botoes_de_apagar_sem_pergunta(texto), [], f"{caminho.name}: botão que apaga, cancela ou desfaz sem `data-confirma` (o servidor exige a confirmação e o botão ficaria sem saída)")
        self.assertGreaterEqual(total, 14)

    def test_o_cancelamento_da_ordem_de_servico_tem_a_pergunta(self):
        texto = (RAIZ / "app" / "templates" / "manutencao_os_detalhe.html").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r'name="novo_status" value="cancelada"', texto)), 1)
        self.assertEqual(botoes_de_apagar_sem_pergunta(texto), [])
        self.assertIn("Confirma o cancelamento desta ordem de serviço?", texto)

    def test_o_teste_que_abre_todas_as_telas_confere_a_pergunta(self):
        abertura = (RAIZ / "tests" / "test_abertura_de_todas_as_telas.py").read_text(encoding="utf-8")
        self.assertIn("from tests.ajuda_confirmacao import botoes_de_apagar_sem_pergunta", abertura)
        self.assertIn("botoes_de_apagar_sem_pergunta(corpo)", abertura)


class TestSemOCampoNadaEFeito(BaseComServidor):
    def _recusa(self, r):
        return MENSAGEM_DE_CONFIRMACAO_AUSENTE in unquote_plus(r.local) or MENSAGEM_DE_CONFIRMACAO_AUSENTE in r.msg

    def test_cada_rota_recusa_sem_o_campo_e_nao_chega_a_procurar_o_registro(self):
        for caminho in rotas_com_confirmacao():
            alvo = _concreto(caminho)
            for valor in ("", "0", "sim", "  ", "11"):
                with self.subTest(rota=caminho, valor=valor):
                    r = self._pedido("POST", alvo, {CAMPO_DE_CONFIRMACAO: valor}, {"Referer": f"http://127.0.0.1:{self.porta}/financeiro"})
                    self.assertEqual(r.status, 303)
                    self.assertTrue(self._recusa(r), f"{alvo} com confirmado={valor!r}: {r.status} {r.local[:160]}")
                    self.assertEqual(r.tipo, "danger")
                    self.assertTrue(r.local.startswith("/financeiro") or "/financeiro" in r.local, "volta para a tela de onde veio")

    def test_a_recusa_vale_tambem_sem_o_campo_nenhum(self):
        """Um clique sem o script não manda nem o nome do campo (o `_pedido` do teste põe o campo; aqui o pedido sai direto, como o navegador sem script)."""
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("POST", _concreto("/financeiro/receber/{cid}/cancelar"), body="envio_id=abc123", headers={
                "Cookie": f"locacao_sessao={self.token}", "Content-Type": "application/x-www-form-urlencoded", "Referer": f"http://127.0.0.1:{self.porta}/financeiro"})
            resposta = conn.getresponse()
            local = resposta.getheader("Location") or ""
            resposta.read()
        finally:
            conn.close()
        self.assertEqual(resposta.status, 303)
        self.assertIn(MENSAGEM_DE_CONFIRMACAO_AUSENTE, unquote_plus(local))

    def test_com_o_campo_a_rota_segue_para_a_regra_de_negocio(self):
        for caminho in rotas_com_confirmacao():
            alvo = _concreto(caminho)
            with self.subTest(rota=caminho):
                r = self._pedido("POST", alvo, {CAMPO_DE_CONFIRMACAO: "1"}, {"Referer": f"http://127.0.0.1:{self.porta}/financeiro"})
                self.assertFalse(self._recusa(r), f"{alvo}: com confirmado=1 não pode voltar a pedir a confirmação")

    def test_cancelar_a_ordem_de_servico_pede_a_confirmacao_e_as_outras_trocas_nao(self):
        alvo = f"/manutencao/os/{INEXISTENTE}/status"
        r = self._pedido("POST", alvo, {"novo_status": "cancelada", CAMPO_DE_CONFIRMACAO: ""})
        self.assertTrue(self._recusa(r), r.local)
        r = self._pedido("POST", alvo, {"novo_status": "cancelada", CAMPO_DE_CONFIRMACAO: "1"})
        self.assertFalse(self._recusa(r), r.local)
        r = self._pedido("POST", alvo, {"novo_status": "em_analise"})
        self.assertFalse(self._recusa(r), "trocar para outra situação não pede a confirmação")

    def test_telefone_do_cliente_so_some_com_a_confirmacao(self):
        cliente = self._cliente("Cliente do telefone")
        tel = self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 99999-0000') RETURNING id", cliente)[0][0]
        r = self._pedido("POST", f"/clientes/{cliente}/telefone/{tel}/excluir", {CAMPO_DE_CONFIRMACAO: ""})
        self.assertTrue(self._recusa(r))
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", tel), 1)
        r = self._pedido("POST", f"/clientes/{cliente}/telefone/{tel}/excluir")                # o pedido do teste leva o campo, como o navegador depois do OK
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE id=?", tel), 0)

    def test_conta_a_receber_so_e_cancelada_com_a_confirmacao(self):
        cliente = self._cliente("Cliente da conta")
        r = self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": cliente, "descricao": "conta do teste cod05", "valor": "50", "vencimento": "2026-10-30", "forma_pagamento": "", "locacao_id": ""})
        self.assertEqual(r.tipo, "success", r.msg)
        conta = self._um("SELECT id FROM contas_receber WHERE descricao='conta do teste cod05'")
        antes = self._um("SELECT status FROM contas_receber WHERE id=?", conta)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/cancelar", {CAMPO_DE_CONFIRMACAO: ""})
        self.assertTrue(self._recusa(r))
        self.assertEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), antes)
        r = self._pedido("POST", f"/financeiro/receber/{conta}/cancelar")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertNotEqual(self._um("SELECT status FROM contas_receber WHERE id=?", conta), antes)

    def test_lancamento_do_caixa_so_sai_com_a_confirmacao(self):
        r = self._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "30", "data": "2026-09-30", "categoria": "Venda", "descricao": "caixa do teste cod05"})
        self.assertEqual(r.tipo, "success", r.msg)
        lanc = self._um("SELECT id FROM movimentacoes WHERE descricao='caixa do teste cod05'")
        r = self._pedido("POST", f"/financeiro/movimentacao/{lanc}/excluir", {CAMPO_DE_CONFIRMACAO: "", "motivo": "conferindo a recusa"})
        self.assertTrue(self._recusa(r))
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE id=?", lanc), 1)
        r = self._pedido("POST", f"/financeiro/movimentacao/{lanc}/excluir", {"motivo": "conferindo a exclusão"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM movimentacoes WHERE id=?", lanc), 0)

    def test_contrato_so_e_excluido_com_a_confirmacao(self):
        cliente = self._cliente("Cliente do contrato")
        r, loc = self._gerar(cliente, [(self._equipamento("Cavalete do cod05"), 2, "mes")])
        self.assertEqual(r.tipo, "success", r.msg)
        r = self._pedido("POST", f"/locacoes/{loc}/excluir", {CAMPO_DE_CONFIRMACAO: "", "confirmar_exclusao": "1"})
        self.assertTrue(self._recusa(r))
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE id=?", loc), 1)
        r = self._pedido("POST", f"/locacoes/{loc}/excluir", {"confirmar_exclusao": "1"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE id=?", loc), 0)


class TestOReadmeEOCodigo(unittest.TestCase):
    def test_o_readme_explica_a_regra(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**A confirmação de apagar vale no servidor**")[1].split("\n- **")[0]
        for esperado in ("COD-05", "confirmado=1", "app/confirmacao.py", "exigir_confirmacao", "/excluir", "/cancelar", "/desfazer", "tests/test_confirmacao_no_servidor.py"):
            self.assertIn(esperado, trecho)

    def test_o_base_js_poe_o_campo_depois_do_ok(self):
        base = (RAIZ / "app" / "static" / "js" / "base.js").read_text(encoding="utf-8")
        self.assertIn("if(!confirm(mensagem)){ ev.preventDefault(); return; }\n    marcarComoConfirmado(form);".replace("\n", "\r\n" if "\r\n" in base else "\n"), base)
        self.assertIn(f"campo.name = '{CAMPO_DE_CONFIRMACAO}';", base)


if __name__ == "__main__":
    unittest.main()
