"""Testes: "Resolver" na Fila de revisão tira o selo "revisão pendente" do contrato e do cliente (app/routers/pendencias.py,
app/utils/: atualizar_revisao_depois_de_resolver).

Achado ACH-07 da auditoria de 05/10/2026: resolver a pendência de um contrato marcava só a linha da Fila (resolvido=1); o contrato continuava com
status_revisao='pendente' e as listas seguiam mostrando o selo e o filtro de pendentes — o trabalho de revisão não aparecia como feito. Decisão do
usuário: ao resolver a ÚLTIMA pendência aberta de um contrato (ou de um item dele) ou de um cliente, o próprio cadastro passa a "confirmado" SEMPRE,
mesmo que o problema ainda exista ("revisei e está como deve ficar"). Se ainda sobra outra pendência aberta, o selo continua.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_resolver_fila_tira_o_selo
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def _contrato_migrado(self, status="pendente", cliente=None):
        return self._sql(
            "INSERT INTO locacoes (cliente_id, numero_original, origem, status_revisao, atualizado_em) VALUES (?, ?, 'migrado', ?, '2020-01-01 00:00:00') RETURNING id",
            cliente, f"M-{self._n()}", status)[0][0]

    def _item(self, locacao_id):
        return self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'item', 1) RETURNING id", locacao_id)[0][0]

    def _pendencia(self, tipo, entidade_id, motivo="teste"):
        return self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, 'x') RETURNING id", tipo, entidade_id, motivo)[0][0]

    def _selo_contrato(self, locacao_id):
        return self._um("SELECT status_revisao FROM locacoes WHERE id=?", locacao_id)

    def _selo_cliente(self, cliente_id):
        return self._um("SELECT status_revisao FROM clientes WHERE id=?", cliente_id)

    def _resolver(self, pid):
        return self._pedido("POST", f"/pendencias/{pid}/resolver")

    def _lote(self, ids):
        return self._pedido("POST", "/pendencias/resolver-lote", {"ids": ids})


class TestResolverUmPorUm(_Base):
    def test_resolver_a_unica_pendencia_do_contrato_tira_o_selo(self):
        loc = self._contrato_migrado()
        pid = self._pendencia("locacao", loc)
        r = self._resolver(pid)
        self.assertEqual((r.status, r.caminho, r.tipo, r.msg), (303, "/pendencias", "success", "Item marcado como resolvido."))
        self.assertEqual(self._selo_contrato(loc), "confirmado")
        self.assertEqual(self._um("SELECT resolvido FROM revisao_pendente WHERE id=?", pid), 1)

    def test_o_selo_sai_mesmo_com_o_problema_ainda_no_cadastro(self):
        # "Resolver" = "revisei e está como deve ficar": contrato sem cliente, sem data e sem tipo de documento também confirma
        loc = self._contrato_migrado(cliente=None)
        self.assertIsNone(self._um("SELECT cliente_id FROM locacoes WHERE id=?", loc))
        self._resolver(self._pendencia("locacao", loc, "Locação migrada com pendência"))
        self.assertEqual(self._selo_contrato(loc), "confirmado")

    def test_com_outra_pendencia_aberta_o_selo_continua_ate_a_ultima(self):
        loc = self._contrato_migrado()
        item = self._item(loc)
        p_contrato = self._pendencia("locacao", loc)
        p_item = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo")
        self._resolver(p_contrato)
        self.assertEqual(self._selo_contrato(loc), "pendente")                  # ainda há a pendência do item
        self._resolver(p_item)
        self.assertEqual(self._selo_contrato(loc), "confirmado")                # a última aberta saiu

    def test_resolver_so_a_pendencia_do_item_tambem_conta_para_o_contrato(self):
        loc = self._contrato_migrado()
        item = self._item(loc)
        self._resolver(self._pendencia("locacao_item", item, "Item não mapeado ao catálogo"))
        self.assertEqual(self._selo_contrato(loc), "confirmado")

    def test_cliente_sem_outras_pendencias_tem_o_selo_retirado(self):
        cli = self._cliente()
        self._sql("UPDATE clientes SET status_revisao='pendente' WHERE id=?", cli)
        self._resolver(self._pendencia("cliente", cli, "Cliente sem CPF/CNPJ com múltiplas grafias de nome"))
        self.assertEqual(self._selo_cliente(cli), "confirmado")

    def test_cliente_com_duas_pendencias_so_sai_na_ultima(self):
        cli = self._cliente()
        self._sql("UPDATE clientes SET status_revisao='pendente' WHERE id=?", cli)
        p1, p2 = self._pendencia("cliente", cli), self._pendencia("cliente", cli)
        self._resolver(p1)
        self.assertEqual(self._selo_cliente(cli), "pendente")
        self._resolver(p2)
        self.assertEqual(self._selo_cliente(cli), "confirmado")

    def test_so_o_cadastro_da_pendencia_muda_os_outros_continuam_pendentes(self):
        a, b = self._contrato_migrado(), self._contrato_migrado()
        pa, pb = self._pendencia("locacao", a), self._pendencia("locacao", b)
        self._resolver(pa)
        self.assertEqual((self._selo_contrato(a), self._selo_contrato(b)), ("confirmado", "pendente"))
        self.assertEqual(self._um("SELECT resolvido FROM revisao_pendente WHERE id=?", pb), 0)

    def test_nao_mexe_na_data_de_atualizacao_do_contrato(self):
        loc = self._contrato_migrado()
        self._resolver(self._pendencia("locacao", loc))
        self.assertEqual(self._um("SELECT atualizado_em FROM locacoes WHERE id=?", loc), "2020-01-01 00:00:00")

    def test_pendencia_de_equipamento_resolve_sem_erro_e_sem_mexer_em_cadastros(self):
        loc = self._contrato_migrado()
        r = self._resolver(self._pendencia("equipamento", 999999))
        self.assertEqual((r.status, r.tipo), (303, "success"))
        self.assertEqual(self._selo_contrato(loc), "pendente")

    def test_pendencia_de_item_que_nao_existe_mais_nao_da_erro(self):
        r = self._resolver(self._pendencia("locacao_item", 987654))
        self.assertEqual((r.status, r.tipo), (303, "success"))

    def test_mensagens_de_item_inexistente_e_ja_resolvido_nao_mudaram(self):
        r = self._resolver(99999999)
        self.assertEqual((r.tipo, r.msg), ("danger", "Item não encontrado: a lista pode estar desatualizada."))
        loc = self._contrato_migrado()
        pid = self._pendencia("locacao", loc)
        self._resolver(pid)
        self.assertEqual(self._resolver(pid).tipo, "success")               # resolver de novo continua sendo inofensivo
        self.assertEqual(self._selo_contrato(loc), "confirmado")


class TestResolverEmLote(_Base):
    def test_lote_tira_o_selo_de_todos_os_contratos_e_clientes_resolvidos(self):
        a, b = self._contrato_migrado(), self._contrato_migrado()
        cli = self._cliente()
        self._sql("UPDATE clientes SET status_revisao='pendente' WHERE id=?", cli)
        ids = [self._pendencia("locacao", a), self._pendencia("locacao", b), self._pendencia("cliente", cli)]
        r = self._lote(ids)
        self.assertEqual((r.tipo, r.msg), ("success", "3 itens marcados como resolvidos."))
        self.assertEqual((self._selo_contrato(a), self._selo_contrato(b), self._selo_cliente(cli)), ("confirmado", "confirmado", "confirmado"))

    def test_lote_com_so_parte_das_pendencias_do_contrato_mantem_o_selo(self):
        loc = self._contrato_migrado()
        item = self._item(loc)
        p_contrato = self._pendencia("locacao", loc)
        self._pendencia("locacao_item", item, "Item não mapeado ao catálogo")      # fica de fora do lote
        self._lote([p_contrato])
        self.assertEqual(self._selo_contrato(loc), "pendente")

    def test_lote_com_as_duas_pendencias_do_contrato_confirma(self):
        loc = self._contrato_migrado()
        item = self._item(loc)
        self._lote([self._pendencia("locacao", loc), self._pendencia("locacao_item", item)])
        self.assertEqual(self._selo_contrato(loc), "confirmado")

    def test_lote_com_item_ja_resolvido_e_inexistente_conta_so_o_que_mudou(self):
        a = self._contrato_migrado()
        pa = self._pendencia("locacao", a)
        ja = self._pendencia("cliente", self._cliente())
        self._resolver(ja)
        r = self._lote([pa, ja, 88888888])
        self.assertEqual((r.tipo, r.msg), ("warning", "1 item marcado como resolvido. 2 dos escolhidos já estavam resolvidos ou não existem mais."))
        self.assertEqual(self._selo_contrato(a), "confirmado")


class TestListasDepoisDeResolver(_Base):
    def test_a_lista_de_clientes_pendentes_deixa_de_mostrar_o_cliente_resolvido(self):
        cli = self._cliente(f"Pendente {self._n()}")
        self._sql("UPDATE clientes SET status_revisao='pendente' WHERE id=?", cli)
        antes = self._pedido("GET", "/clientes?filtro=pendente").corpo
        self.assertIn(f'/clientes/{cli}"', antes)
        self._resolver(self._pendencia("cliente", cli))
        depois = self._pedido("GET", "/clientes?filtro=pendente").corpo
        self.assertNotIn(f'/clientes/{cli}"', depois)


if __name__ == "__main__":
    unittest.main()
