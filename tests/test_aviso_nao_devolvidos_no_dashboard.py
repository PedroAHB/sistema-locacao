"""Testes do MEL-15 (revisão geral das telas de 10/11/2026): o Dashboard diz que o documento Devoluções vencidas inclui os contratos "Não devolvido".

No achado, o Dashboard contava os contratos pendentes de devolução e o documento listava mais: os mesmos e também os marcados como Não devolvido (o equipamento ficou com o cliente e o
contrato foi encerrado à mão). A conta não muda; a tela passa a dizer quantos são e onde eles aparecem.

O que se trava aqui:
- `quantos_nao_devolvidos_vencidos` conta só os contratos do sistema em Não devolvido com o prazo vencido: não conta pendente, devolvido parcial, encerrado, Não devolvido com prazo
  no futuro nem contrato antigo da planilha (esse tem a sua própria seção no documento);
- o número é exatamente o de linhas "Não devolvido" que o documento traz, e a tabela do Dashboard mais esse número fecha com o total do documento;
- o Dashboard mostra o aviso (com o número certo, no singular e no plural, e o link para o documento) só quando há contrato nessa situação, e a ajuda da tabela explica a diferença.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_aviso_nao_devolvidos_no_dashboard
"""
import re
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.relatorios_dados import devolucoes_vencidas
from app.routers.dashboard import _numeros_do_painel, _pendencias_do_painel
from app.utils import quantos_nao_devolvidos_vencidos
from tests.ajuda_servidor import BaseComServidor

HOJE = date.today()


def _dia(dias, hora="08:00"):
    return f"{(HOJE + timedelta(days=dias)).isoformat()}T{hora}"


class _Base(BaseComServidor):
    @classmethod
    def _banco(cls):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    def _contrato(self, inicio, termino, quantidade=10):
        equipamento = self._equipamento(nome=f"Cavaletes {self._n()}")
        r, loc = self._gerar(self._cliente(), [(equipamento, quantidade, "semana")], inicio=inicio, termino=termino)
        self.assertIsNotNone(loc, r.msg)
        return loc

    def _nao_devolvido(self, inicio=None, termino=None):
        loc = self._contrato(inicio or _dia(-20), termino or _dia(-10))
        r = self._pedido("POST", f"/locacoes/{loc}/nao-devolvido")
        self.assertEqual(r.tipo, "success", r.msg)
        return loc

    def _aviso(self):
        """O trecho do aviso no Dashboard (vazio se não aparece)."""
        corpo = self._pedido("GET", "/").corpo
        achado = re.search(r'<span id="aviso-nao-devolvidos">(.*?)</span>', corpo, re.S)
        return re.sub(r"<[^>]+>", "", achado.group(1)) if achado else ""


class TestSemNenhumNaoDevolvido(_Base):
    def test_a_contagem_e_zero_e_o_aviso_nao_aparece(self):
        self._contrato(_dia(-12), _dia(-3))          # só um pendente comum
        conn = self._banco()
        try:
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn), 0)
        finally:
            conn.close()
        corpo = self._pedido("GET", "/").corpo
        self.assertNotIn("aviso-nao-devolvidos", corpo)
        self.assertNotIn("marcados como Não devolvidos", corpo.replace("marcados como Não devolvido (o equipamento", ""))

    def test_a_ajuda_da_tabela_explica_a_diferenca(self):
        self._contrato(_dia(-12), _dia(-3))
        corpo = self._pedido("GET", "/").corpo
        self.assertIn("Esse documento mostra também os contratos marcados como Não devolvido", corpo)
        self.assertIn("por isso o total de lá pode ser maior", corpo)


class TestComNaoDevolvidos(_Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cenario_pronto = False

    def _cenario(self):
        """Um pendente, um devolvido parcial, dois Não devolvido vencidos, um Não devolvido cujo prazo foi mudado para o futuro, um encerrado normal e um contrato antigo da planilha."""
        cls = type(self)
        if cls._cenario_pronto:
            return cls._ids
        ids = {"pendente": self._contrato(_dia(-12), _dia(-3)), "andamento": self._contrato(_dia(-2), _dia(10))}
        ids["parcial"] = self._contrato(_dia(-12), _dia(-2))
        item = self._itens(ids["parcial"])[0]
        r = self._relatorio(ids["parcial"], "devolucao_parcial", f"R-{self._n()}", _dia(-8, "09:00"), mov=[(item, 4, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        ids["devolvido"] = self._contrato(_dia(-20), _dia(-13))
        item = self._itens(ids["devolvido"])[0]
        r = self._relatorio(ids["devolvido"], "devolucao_total", f"R-{self._n()}", _dia(-13, "09:00"), mov=[(item, 10, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        ids["nao_devolvido_1"], ids["nao_devolvido_2"], ids["nao_devolvido_futuro"] = self._nao_devolvido(), self._nao_devolvido(_dia(-30), _dia(-15)), self._nao_devolvido()
        self._sql("UPDATE locacoes SET data_devolucao_prevista=? WHERE id=?", _dia(5).replace("T", " "), ids["nao_devolvido_futuro"])     # prazo mudado depois: ainda não venceu
        ids["antigo"] = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, equipamento_nao_devolvido, data_devolucao_prevista) VALUES (?, 'migrado', 'encerrado', 1, ?) RETURNING id",
                                  self._cliente(), (HOJE - timedelta(days=400)).isoformat() + " 08:00")[0][0]
        cls._ids, cls._cenario_pronto = ids, True
        return ids

    def test_conta_so_os_do_sistema_em_nao_devolvido_com_o_prazo_vencido(self):
        self._cenario()
        conn = self._banco()
        try:
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn), 2)
        finally:
            conn.close()

    def test_o_corte_e_o_instante_de_agora_e_o_prazo_igual_nao_conta(self):
        ids = self._cenario()
        conn = self._banco()
        try:
            prazos = sorted(r[0] for r in conn.execute("SELECT data_devolucao_prevista FROM locacoes WHERE id IN (?, ?)", (ids["nao_devolvido_1"], ids["nao_devolvido_2"])).fetchall())
            antigo, recente = prazos
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn, agora=antigo), 0)                       # nenhum prazo é menor que o corte: o igual não conta
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn, agora=recente), 1)                      # só o mais antigo
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn, agora=recente.replace(recente[:10], (HOJE + timedelta(days=1)).isoformat())), 2)
        finally:
            conn.close()

    def test_e_exatamente_o_numero_de_linhas_nao_devolvido_do_documento(self):
        self._cenario()
        conn = self._banco()
        try:
            linhas = devolucoes_vencidas(conn)
            do_documento = [l for l in linhas if l["situacao"] == "nao_devolvido"]
            self.assertEqual(quantos_nao_devolvidos_vencidos(conn), len(do_documento))
            painel = _pendencias_do_painel(conn, HOJE)
            # a tabela do Dashboard mais os Não devolvidos fecha com o total do documento
            self.assertEqual(len(painel["contratos_pendentes_devolucao"]) + quantos_nao_devolvidos_vencidos(conn), len(linhas))
        finally:
            conn.close()

    def test_no_pedido_do_dashboard_nao_ha_nova_varredura_dos_contratos(self):
        """OTM-01: o Dashboard não pode crescer com o histórico. O indicador de equipamentos (_numeros_do_painel) já calcula a lista dos Não devolvidos neste pedido e a guarda na
        memória da conexão; a contagem do aviso parte dela e faz UMA consulta, sem passar de novo por todos os contratos encerrados."""
        self._cenario()
        conn = database_mod.get_connection()
        try:
            _numeros_do_painel(conn)
            self.assertIn("nao_devolvidos", conn.memoria, "o indicador de equipamentos deixou de guardar a lista dos Não devolvidos: a contagem do aviso passaria a varrer os contratos de novo")
            consultas = []
            conn.set_trace_callback(consultas.append)
            try:
                self.assertEqual(quantos_nao_devolvidos_vencidos(conn), 2)
            finally:
                conn.set_trace_callback(None)
        finally:
            conn.close()
        self.assertEqual(len(consultas), 1, consultas)
        self.assertIn("json_each", consultas[0])

    def test_o_dashboard_diz_quantos_sao_e_onde_estao(self):
        self._cenario()
        corpo = self._pedido("GET", "/").corpo
        texto = self._aviso()
        self.assertIn("2 contratos marcados como Não devolvidos", texto)
        self.assertIn("fora da contagem de pendentes de devolução", texto)
        self.assertIn("Devoluções vencidas", texto)
        self.assertIn('<a href="/relatorios/devolucoes-vencidas">Devoluções vencidas</a>', corpo)

    def test_no_singular_quando_e_um_so(self):
        self._cenario()
        self._sql("UPDATE locacoes SET data_devolucao_prevista=? WHERE id=?", _dia(5).replace("T", " "), type(self)._ids["nao_devolvido_2"])
        try:
            self.assertIn("1 contrato marcado como Não devolvido:", self._aviso())
        finally:
            self._sql("UPDATE locacoes SET data_devolucao_prevista=? WHERE id=?", _dia(-15).replace("T", " "), type(self)._ids["nao_devolvido_2"])

    def test_o_documento_realmente_lista_os_nao_devolvidos(self):
        ids = self._cenario()
        corpo = self._pedido("GET", "/relatorios/devolucoes-vencidas").corpo
        for chave in ("nao_devolvido_1", "nao_devolvido_2"):
            self.assertIn(f'href="/locacoes/{ids[chave]}"', corpo)
        self.assertNotIn(f'href="/locacoes/{ids["nao_devolvido_futuro"]}"', corpo)


if __name__ == "__main__":
    unittest.main()
