"""Base comum dos testes da Fila de revisão que sobem o sistema inteiro (a da análise de 12/11/2026: sugestões, saídas dos itens, filtro por ano, topo curto e união de cadastros). Não é um teste: o nome
não começa com "test", então o unittest não o coleta. Nunca toca o banco real.

Cada teste começa com a Fila vazia (`setUp` marca tudo como resolvido): os testes de uma classe dividem o mesmo banco temporário e não se atrapalham.
"""
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor  # noqa: E402

CPF_A, CPF_A_ERRADO = "111.444.777-35", "111.444.777-36"          # o primeiro é um CPF de exemplo válido; o segundo difere num dígito e não confere
CPF_B = "529.982.247-25"                                          # outro CPF válido, nada parecido com o primeiro


class BaseDaFila(BaseComServidor):
    def setUp(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")

    # ---- dados
    def _pendencia(self, tipo, entidade_id, motivo, detalhes=""):
        return self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?) RETURNING id", tipo, entidade_id, motivo, detalhes)[0][0]

    def _contrato_migrado(self, data="2020-05-10", cliente=None, origem="migrado", numero_original=None):
        cliente = cliente or self._cliente()
        numero_original = numero_original or f"N-{self._n()}"
        return self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_original, data_evento, status_revisao) VALUES (?, ?, 'encerrado', ?, ?, 'pendente') RETURNING id",
                         cliente, origem, numero_original, data)[0][0]

    def _item(self, contrato, descricao="Item", equipamento=None):
        return self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, equipamento_id, quantidade) VALUES (?, ?, ?, 1) RETURNING id", contrato, descricao, equipamento)[0][0]

    def _item_aberto(self, texto, data="2020-05-10", origem="migrado", motivo="Item não mapeado ao catálogo", cliente=None):
        """Um item sem equipamento com a pendência aberta: (id do item, id da pendência, id do contrato)."""
        contrato = self._contrato_migrado(data, cliente, origem)
        item = self._item(contrato, texto)
        return item, self._pendencia("locacao_item", item, motivo, texto), contrato

    def _catalogo(self, nome, categoria="Teste"):
        """Um equipamento no catálogo: (id, rótulo como a lista da tela mostra). Chamar de novo com o mesmo nome devolve o mesmo (os testes de uma classe dividem o catálogo, e dois equipamentos
        de nome parecido na lista mudariam as sugestões)."""
        achado = self._sql("SELECT id FROM equipamentos WHERE nome=? AND categoria=?", nome, categoria)
        if achado:
            return achado[0][0], f"{nome} [{categoria}]"
        ident = self._sql("INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes, status) "
                          "VALUES (?, ?, 'locacao', 'por_peca_dia', 'peça', 5, 19, 28.5, 60, 'disponivel') RETURNING id", nome, categoria)[0][0]
        return ident, f"{nome} [{categoria}]"

    def _aberta(self, pid):
        return self._um("SELECT resolvido FROM revisao_pendente WHERE id=?", pid) == 0

    def _decisao(self, pid):
        return self._um("SELECT decisao FROM revisao_pendente WHERE id=?", pid)

    def _selo(self, contrato):
        return self._um("SELECT status_revisao FROM locacoes WHERE id=?", contrato)

    def _equipamento_do_item(self, item):
        return self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item)

    # ---- a tela
    def _tela(self, consulta=""):
        return self._pedido("GET", "/pendencias" + consulta).corpo

    def _linha(self, corpo, pid):
        """O trecho HTML da linha da tabela do item `pid` (da caixinha dele até o fim da linha)."""
        achado = re.search(r'<tr>\s*<td><input type="checkbox" name="ids" value="%d".*?formaction="/pendencias/%d/resolver".*?</tr>' % (pid, pid), corpo, re.S)
        self.assertIsNotNone(achado, f"o item {pid} não está na tela")
        return achado.group(0)

    @staticmethod
    def _ids(corpo):
        return [int(i) for i in re.findall(r'name="ids" value="(\d+)"', corpo)]

    def _atividade(self, chamada):
        """Roda `chamada` e devolve as linhas "[ATIVIDADE]" que o sistema escreveu enquanto isso."""
        with self.assertLogs("locacao", level="WARNING") as capturado:
            logging.getLogger("locacao").warning("(marca de início do teste)")
            chamada()
        return [r.getMessage() for r in capturado.records if r.getMessage().startswith("[ATIVIDADE]")]
