"""Testes do passo B.2 do teste de volume (30/09/2026): teto de R$ 100 milhões em preços de equipamento, valor de aquisição
e valor manual do relatório.

Antes, Equipamentos aceitava preço da diária de R$ 1 quatrilhão, preço do mês de R$ 100.000.001 e valor de aquisição de
R$ 1 quatrilhão (só conferia "finito e não negativo"), e o relatório aceitava valor manual de R$ 1 quatrilhão, que entra
no valor realizado do contrato, no faturamento e na conta a receber. O Financeiro já recusava acima de R$ 100 milhões
desde o passo 2.2. Agora o mesmo teto vale nesses campos, com a mesma mensagem ("... passa do limite de
R$ 100.000.000,00. Confira se não sobrou algum zero."). Zero e campo em branco continuam permitidos: o teto é a única
regra nova, e o valor do teto em si é aceito (um centavo acima é recusado). Valores já gravados não mudam.

Roda sobre bancos SQLite em memória criados a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import equipamentos, relatorios_devolucao
from app.validacao import TETO_VALOR, validar_teto, validar_valor


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


def _conn():
    conn = sqlite3.connect(":memory:", factory=_NoCloseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _RequestFake:
    class state:
        usuario = "admin"


def _consulta(resposta):
    return parse_qs(urlparse(resposta.headers["location"]).query)


def _msg(resposta):
    return _consulta(resposta).get("msg", [""])[0]


def _tipo(resposta):
    return _consulta(resposta).get("tipo", [""])[0]


def _passou(rotulo):
    return f"{rotulo} passa do limite de R$ 100.000.000,00. Confira se não sobrou algum zero."


class TestValidarTeto(unittest.TestCase):
    def test_vazio_zero_e_o_proprio_teto_passam(self):
        for valor in (None, 0, 0.0, 12.5, TETO_VALOR, float(TETO_VALOR)):
            self.assertIsNone(validar_teto(valor, "O valor"), valor)

    def test_um_centavo_acima_do_teto_e_recusado(self):
        for valor in (TETO_VALOR + 0.01, TETO_VALOR + 1, 1e15, 1e30, float("inf")):
            self.assertEqual(validar_teto(valor, "O preço da diária"), _passou("O preço da diária"), valor)

    def test_nao_numero_e_recusado(self):
        self.assertIn("precisa ser um número válido", validar_teto(float("nan"), "O valor"))

    def test_a_mensagem_e_a_mesma_do_financeiro(self):
        self.assertEqual(validar_teto(1e15, "O valor"), validar_valor(1e15, "O valor"))

    def test_o_financeiro_continua_exigindo_maior_que_zero(self):
        self.assertIn("maior que zero", validar_valor(0, "O valor"))
        self.assertIsNone(validar_teto(0, "O valor"))


class TestEquipamentos(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(equipamentos, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _n(self):
        return self.conn.execute("SELECT COUNT(*) FROM equipamentos").fetchone()[0]

    def _novo(self, **extra):
        # nome diferente a cada cadastro: o mesmo nome de novo só acrescenta o aviso de duplicidade, que não é o assunto aqui
        dados = dict(nome=f"Roçadeira {self._n()}", categoria="Teste", tipo_negocio="locacao", tipo_precificacao="pacote_periodo", unidade="unidade",
                     preco_diaria=60, preco_semana=250, preco_quinzena=400, preco_mes=700, preco_venda=0,
                     quantidade_total="", valor_aquisicao="")
        dados.update(extra)
        return equipamentos.novo_salvar(**dados)

    def _criar(self, **extra):
        resp = self._novo(**extra)
        self.assertEqual(_tipo(resp), "success", _msg(resp))
        self.conn.commit()
        return self.conn.execute("SELECT id FROM equipamentos ORDER BY id DESC LIMIT 1").fetchone()[0]

    def _editar(self, equip_id, **extra):
        dados = dict(nome="Roçadeira", categoria="Teste", status="disponivel", tipo_precificacao="pacote_periodo", unidade="unidade",
                     preco_diaria=60, preco_semana=250, preco_quinzena=400, preco_mes=700, preco_venda="",
                     quantidade_total="", valor_aquisicao="", observacoes="")
        dados.update(extra)
        return equipamentos.editar_salvar(equip_id, **dados)

    # ------------------------------------------------------------------ cadastro novo
    def test_cada_campo_recusa_um_centavo_acima_do_teto_e_nao_grava(self):
        casos = (("preco_diaria", "O preço da diária"), ("preco_semana", "O preço da semana"), ("preco_quinzena", "O preço da quinzena"),
                 ("preco_mes", "O preço do mês"), ("valor_aquisicao", "O valor de compra"))
        for campo, rotulo in casos:
            for valor in ((str(TETO_VALOR + 0.01), "1000000000000000") if campo == "valor_aquisicao" else (TETO_VALOR + 0.01, 1e15)):
                resp = self._novo(**{campo: valor})
                self.assertEqual(_tipo(resp), "danger", (campo, valor))
                self.assertEqual(_msg(resp), _passou(rotulo), (campo, valor))
        self.assertEqual(self._n(), 0)

    def test_o_preco_de_venda_tambem_tem_teto(self):
        resp = self._novo(tipo_negocio="venda", preco_venda=1e15)
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", _passou("O preço de venda")))
        self.assertEqual(self._n(), 0)

    def test_o_valor_do_proprio_teto_e_aceito(self):
        for campo in ("preco_diaria", "preco_semana", "preco_quinzena", "preco_mes"):
            self.assertIn(_tipo(self._novo(**{campo: TETO_VALOR})), ("success", "warning"), campo)      # (aviso: o resto do exemplo fica fora da ordem dos preços)
        self.assertEqual(_tipo(self._novo(valor_aquisicao=str(TETO_VALOR))), "success")
        self.assertEqual(_tipo(self._novo(tipo_negocio="venda", preco_venda=TETO_VALOR)), "success")

    def test_zero_e_em_branco_do_valor_de_aquisicao_continuam_permitidos_mas_os_quatro_precos_sao_obrigatorios(self):
        resp = self._novo(valor_aquisicao="")                                                                       # o valor de aquisição é opcional
        self.assertEqual(_tipo(resp), "success")
        resp = self._novo(preco_diaria=0, preco_semana=0, preco_quinzena=0, preco_mes=500, valor_aquisicao="")       # preço zerado cobraria R$ 0,00 naquele período: recusado
        self.assertEqual(_tipo(resp), "danger")
        self.assertIn("quatro preços de locação", _msg(resp))

    def test_as_recusas_de_antes_continuam(self):
        self.assertEqual(_msg(self._novo(preco_diaria=-1)), "Nenhum preço pode ser negativo.")
        self.assertEqual(_msg(self._novo(preco_diaria=float("inf"))), "Digite os preços só com números, por exemplo 250,00.")

    # ------------------------------------------------------------------ editar
    def test_editar_recusa_acima_do_teto_e_o_equipamento_nao_muda(self):
        equip = self._criar()
        for campo, valor, rotulo in (("preco_diaria", 1e15, "O preço da diária"), ("preco_mes", 100000001, "O preço do mês"),
                                     ("valor_aquisicao", "1e15", "O valor de compra")):
            resp = self._editar(equip, **{campo: valor})
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", _passou(rotulo)), campo)
        linha = self.conn.execute("SELECT preco_diaria, preco_mes, valor_aquisicao FROM equipamentos WHERE id=?", (equip,)).fetchone()
        self.assertEqual((linha["preco_diaria"], linha["preco_mes"], linha["valor_aquisicao"]), (60, 700, None))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM equipamento_preco_historico").fetchone()[0], 0)

    def test_editar_o_preco_de_venda_acima_do_teto_e_recusado(self):
        equip = self._criar(tipo_negocio="venda", preco_venda=50)
        resp = self._editar(equip, preco_venda="1e15")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", _passou("O preço de venda")))

    def test_editar_com_valores_normais_continua_funcionando(self):
        equip = self._criar()
        resp = self._editar(equip, preco_diaria=65, preco_mes=TETO_VALOR, valor_aquisicao="15000")
        self.assertEqual((_tipo(resp), _msg(resp)), ("success", "Equipamento atualizado."))
        linha = self.conn.execute("SELECT preco_diaria, preco_mes, valor_aquisicao FROM equipamentos WHERE id=?", (equip,)).fetchone()
        self.assertEqual((linha["preco_diaria"], linha["preco_mes"], linha["valor_aquisicao"]), (65, TETO_VALOR, 15000))


class TestValorManualDoRelatorio(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        patcher = mock.patch.object(relatorios_devolucao, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Maria Construções')").lastrowid
        equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 60)").lastrowid
        self.loc = self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento,
                                     data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
               VALUES (?, 'C-1', 'sistema', 'aberto', 'pendente', '2026-09-20', '2026-09-20 08:00', '2026-10-20 08:00', 400, 400)""",
            (cli,)).lastrowid
        self.item = self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo) VALUES (?, ?, 'item', 6, 'diaria')",
            (self.loc, equip)).lastrowid
        self.conn.commit()      # (as rotas desfazem o que ficou sem commit quando dão erro)

    def _form(self, numero, quantidade=1, **extra):
        dados = dict(
            tipo="devolucao_parcial", numero_relatorio=numero, data_hora="2026-09-25T10:00", responsavel_recebimento="",
            condicao_equipamentos="", observacoes="", motivo="", valor_pago="", valor_manual="",
            data_hora_prevista_termino="", confirmar_valor_pago="",
            causa_provavel="", servico_realizado="", pecas_utilizadas="", resultado="",
            locacao_item_id=[self.item], quantidade=[quantidade], periodo=[""],
            equipamento_substituto_id=[""], patrimonio_retirado=[""], patrimonio_novo=[""],
            novo_equipamento_id=[], nova_quantidade=[], novo_periodo=[], novo_numero_controle=[], horimetro_leitura=[""])
        dados.update(extra)
        return dados

    def _novo(self, numero, **extra):
        return relatorios_devolucao.relatorio_novo_salvar(_RequestFake(), self.loc, **self._form(numero, **extra))

    def _editar(self, rel, numero, **extra):
        return relatorios_devolucao.relatorio_editar_salvar(_RequestFake(), self.loc, rel, **self._form(numero, **extra))

    def _n(self):
        return self.conn.execute("SELECT COUNT(*) FROM relatorios_devolucao").fetchone()[0]

    def test_um_quatrilhao_e_recusado_sem_gravar(self):
        for texto in ("1e15", "1000000000000000", "100000000.01", "1000000000000000,00"):
            resp = self._novo("R-1", valor_manual=texto)
            self.assertEqual((_tipo(resp), _msg(resp)), ("danger", _passou("O valor manual do relatório")), texto)
        self.assertEqual(self._n(), 0)

    def test_o_valor_do_teto_zero_e_um_valor_normal_sao_aceitos(self):
        for numero, texto in (("R-1", "100000000"), ("R-2", "0"), ("R-3", "245,50"), ("R-4", "")):
            resp = self._novo(numero, valor_manual=texto, quantidade=1)
            self.assertEqual(_tipo(resp), "success", (texto, _msg(resp)))
        self.assertEqual(self._n(), 4)

    def test_editar_o_relatorio_tambem_recusa_e_nao_muda(self):
        self.assertEqual(_tipo(self._novo("R-1", valor_manual="200")), "success")
        rel = self.conn.execute("SELECT id FROM relatorios_devolucao WHERE numero='R-1'").fetchone()[0]
        resp = self._editar(rel, "R-1", valor_manual="1e15")
        self.assertEqual((_tipo(resp), _msg(resp)), ("danger", _passou("O valor manual do relatório")))
        self.assertEqual(self.conn.execute("SELECT valor_manual FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone()[0], 200.0)
        resp = self._editar(rel, "R-1", valor_manual="300")
        self.assertEqual(_tipo(resp), "success")
        self.assertEqual(self.conn.execute("SELECT valor_manual FROM relatorios_devolucao WHERE id=?", (rel,)).fetchone()[0], 300.0)

    def test_a_remessa_ignora_valor_manual_como_sempre(self):
        resp = self._novo("R-R", tipo="remessa", valor_manual="1e15", periodo=["semana"])
        self.assertNotEqual(_msg(resp), _passou("O valor manual do relatório"))

    def test_as_recusas_de_antes_continuam(self):
        resp = self._novo("R-1", valor_manual="-5")
        self.assertEqual(_msg(resp), "O valor pago e o valor manual não podem ser negativos.")


if __name__ == "__main__":
    unittest.main()
