"""Teste de app/schema.sql + app/routers/calculadora.py: "Número do contrato" só tinha proteção de
unicidade em Python (um SELECT antes do INSERT/UPDATE) — sem nada no banco, dois computadores usando
o sistema ao mesmo tempo pela rede podiam checar o mesmo número livre e gravar os dois, criando
contratos duplicados. Agora existe um índice único parcial (só entre origem='sistema'; migrados
podem repetir ou vir em branco) protegendo no banco, e as rotas capturam o IntegrityError da
corrida e devolvem a mesma mensagem amigável, em vez de um erro 500.

Roda sobre um banco SQLite em memória criado a partir de app/schema.sql — nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.routers import calculadora


class _NoCloseConnection(sqlite3.Connection):
    def close(self):
        pass


class _ConexaoComCorrida(_NoCloseConnection):
    """Simula a janela de corrida: a checagem em Python (o SELECT que procura o número em uso)
    sempre diz que está livre, mas o INSERT/UPDATE de verdade ainda esbarra no índice único do
    banco — exatamente o que aconteceria se outro computador tivesse gravado o mesmo número um
    instante antes, entre a checagem e a gravação deste."""

    def execute(self, sql, params=()):
        if "SELECT id FROM locacoes WHERE origem='sistema' AND numero_contrato=?" in sql:
            return super().execute("SELECT 1 WHERE 0")
        return super().execute(sql, params)


def _conn(factory=_NoCloseConnection):
    conn = sqlite3.connect(":memory:", factory=factory)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


def _msg(resposta):
    local = resposta.headers["location"]
    return unquote_plus(parse_qs(urlparse(local).query).get("msg", [""])[0])


class _RequestFake:
    class state:
        usuario = "Teste"


def _locacao_sistema(conn, numero_contrato, cliente_id):
    return conn.execute(
        """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro,
                                 data_evento, data_hora_inicio, data_devolucao_prevista, valor_total, valor_original)
           VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-01', '2026-09-01 08:00', '2026-10-01 10:00', 100, 100)""",
        (cliente_id, numero_contrato),
    ).lastrowid


class TestIndiceUnicoNoBanco(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid

    def test_dois_contratos_sistema_com_o_mesmo_numero_sao_recusados_pelo_banco(self):
        _locacao_sistema(self.conn, "90111", self.cli)
        with self.assertRaises(sqlite3.IntegrityError):
            _locacao_sistema(self.conn, "90111", self.cli)

    def test_contratos_migrados_podem_repetir_numero_livremente(self):
        self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento)
               VALUES (?, '6819', 'migrado', 'encerrado', 'pago', '2020-01-01')""",
            (self.cli,),
        )
        # não deve levantar: migrados ficam fora do índice único
        self.conn.execute(
            """INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento)
               VALUES (?, '6819', 'migrado', 'encerrado', 'pago', '2020-01-01')""",
            (self.cli,),
        )

    def test_varios_contratos_sistema_sem_numero_nao_colidem_entre_si(self):
        # numero_contrato NULL/'' fica fora do índice (WHERE numero_contrato IS NOT NULL AND <> '')
        _locacao_sistema(self.conn, None, self.cli)
        _locacao_sistema(self.conn, None, self.cli)
        _locacao_sistema(self.conn, "", self.cli)
        _locacao_sistema(self.conn, "", self.cli)


class TestRotaCapturaACorridaEDevolveMensagemAmigavel(unittest.TestCase):
    def setUp(self):
        self.conn = _conn(factory=_ConexaoComCorrida)
        patcher = mock.patch.object(calculadora, "get_connection", lambda: self.conn)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cli = self.conn.execute("INSERT INTO clientes (nome) VALUES ('Cliente')").lastrowid
        self.equip = self.conn.execute(
            "INSERT INTO equipamentos (nome, tipo_negocio, tipo_precificacao, preco_diaria) "
            "VALUES ('Roçadeira', 'locacao', 'pacote_periodo', 1000)"
        ).lastrowid

    def test_gerar_captura_a_corrida_e_nao_derruba_com_erro_500(self):
        # já existe um contrato "90111" — a checagem em Python (enganada pela conexão de teste)
        # não vê isso, então só o índice único do banco barra a gravação
        _locacao_sistema(self.conn, "90111", self.cli)
        self.conn.commit()  # a rota faz rollback() ao capturar a corrida — sem commit, isso apagaria a fixture
        antes = self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0]
        resp = calculadora.gerar(
            _RequestFake(), cliente_id=self.cli, numero_contrato="90111",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"], numero_controle=[""],
        )
        self.assertIn("já está em uso", _msg(resp))
        depois = self.conn.execute("SELECT COUNT(*) FROM locacoes").fetchone()[0]
        self.assertEqual(depois, antes)  # nada novo foi gravado

    def test_editar_captura_a_corrida_e_nao_derruba_com_erro_500(self):
        loc_a = _locacao_sistema(self.conn, "90111", self.cli)
        loc_b = _locacao_sistema(self.conn, "54222", self.cli)
        self.conn.execute(
            "INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo, "
            "valor_unitario, valor_calculado) VALUES (?, ?, 'Roçadeira', 1, 'diaria', 100, 100)",
            (loc_b, self.equip),
        )
        item_id = self.conn.execute("SELECT id FROM locacao_itens WHERE locacao_id=?", (loc_b,)).fetchone()[0]
        self.conn.commit()  # a rota faz rollback() ao capturar a corrida — sem commit, isso apagaria a fixture
        # tenta renomear o contrato B para o número que o A já usa — a checagem em Python
        # (enganada) não vê o conflito; só o índice único do banco barra
        resp = calculadora.editar(
            _RequestFake(), loc_b, cliente_id=self.cli, numero_contrato="90111",
            obra_rua="", obra_bairro="", obra_cidade="", obra_uf="",
            data_hora_inicio="2026-09-01T08:00", data_hora_termino_prevista="2026-10-01T10:00",
            desconto=0, acrescimo=0, frete=0,
            equipamento_id=[self.equip], quantidade=[1], periodo=["diaria"],
            numero_controle=[""], item_id=[str(item_id)],
        )
        self.assertIn("já está em uso", _msg(resp))
        numero_atual = self.conn.execute("SELECT numero_contrato FROM locacoes WHERE id=?", (loc_b,)).fetchone()[0]
        self.assertEqual(numero_atual, "54222")  # não foi alterado


if __name__ == "__main__":
    unittest.main()
