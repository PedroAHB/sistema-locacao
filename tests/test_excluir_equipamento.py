"""Testes: excluir um equipamento (botão vermelho na tela de editar, com confirmação e aviso).

Antes não havia como excluir um equipamento cadastrado por engano. Agora a tela de editar tem o botão vermelho Excluir, que
pede confirmação com o aviso do que sai junto, e a rota só exclui se o equipamento não tiver histórico:

- equipamento que aparece em contratos, que entrou numa troca ou que tem ordem de serviço NÃO se exclui (o contrato ficaria sem
  a ligação com ele e as ordens de serviço e seus custos seriam apagadas): o botão fica apagado, a tela explica o motivo e
  manda marcar como Inativo; quem forçar o pedido recebe a mesma recusa e nada é apagado;
- equipamento sem histórico sai com o que é só dele: unidades, leituras de horímetro, planos de manutenção, histórico de preço
  e os itens dele na Fila de revisão;
- sem a confirmação marcada a rota recusa.

Parte roda em banco SQLite em memória (app/schema.sql) e parte sobe o sistema inteiro (uvicorn, porta livre, banco temporário).
Nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_excluir_equipamento
"""
import hashlib
import http.client
import json
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import html as html_lib

import uvicorn

import app.database as database_mod
from app.database import SCHEMA_PATH
from app.main import app
from app.utils import (
    aviso_de_exclusao_do_equipamento, excluir_equipamento, motivo_para_nao_excluir_equipamento, vinculos_do_equipamento,
)
from tests.ajuda_confirmacao import com_confirmacao

SEM_VINCULOS = {"contratos": 0, "trocas": 0, "os": 0, "unidades": 0, "leituras": 0, "planos": 0, "precos": 0}


# ===================================================================================== a regra, em banco em memória
def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _Dados:
    """Monta, num banco qualquer (em memória ou o do servidor de teste), um equipamento e o que pode estar ligado a ele."""
    def __init__(self, sql):
        self.sql = sql      # função (consulta, *args) -> linhas
        self.n = 0

    def _proximo(self):
        self.n += 1
        return f"{time.time_ns()}-{self.n}"

    def equipamento(self, nome=None, tipo="locacao"):
        nome = nome or f"Equipamento {self._proximo()}"
        return self.sql(
            "INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, status) "
            "VALUES (?, 'Teste', ?, 'pacote_periodo', 'unidade', 10, 'disponivel') RETURNING id", nome, tipo)[0][0]

    def unidade(self, equip, com_leituras=0):
        uid = self.sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio, horimetro_ativo) VALUES (?, ?, 1) RETURNING id",
                       equip, f"PAT-{self._proximo()}")[0][0]
        for i in range(com_leituras):
            self.sql("INSERT INTO horimetro_leituras (unidade_id, leitura, data_leitura) VALUES (?, ?, '2026-09-20')", uid, 10.0 * (i + 1))
        return uid

    def plano(self, equip):
        return self.sql("INSERT INTO manutencao_planos (equipamento_id, nome, intervalo_meses, base_data) VALUES (?, 'Revisão', 6, '2026-09-01') RETURNING id", equip)[0][0]

    def preco(self, equip):
        return self.sql("INSERT INTO equipamento_preco_historico (equipamento_id, preco_diaria, vigente_desde) VALUES (?, 8, '2026-09-01') RETURNING id", equip)[0][0]

    def pendencia(self, entidade_id, tipo="equipamento"):
        return self.sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo) VALUES (?, ?, 'teste') RETURNING id", tipo, entidade_id)[0][0]

    def contrato(self, equip=None):
        cli = self.sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", f"Cliente {self._proximo()}")[0][0]
        loc = self.sql(
            "INSERT INTO locacoes (cliente_id, numero_contrato, origem, status_operacional, status_financeiro, data_evento, data_hora_inicio, "
            "data_devolucao_prevista, valor_total, valor_original) VALUES (?, ?, 'sistema', 'aberto', 'pendente', '2026-09-20', "
            "'2026-09-20 08:00', '2026-10-20 08:00', 0, 0) RETURNING id", cli, f"C-{self._proximo()}")[0][0]
        item = None
        if equip:
            item = self.sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo) "
                            "VALUES (?, ?, 'item', 2, 'diaria') RETURNING id", loc, equip)[0][0]
        return loc, item

    def troca_com_substituto(self, substituto):
        loc, item = self.contrato(self.equipamento())
        rel = self.sql("INSERT INTO relatorios_devolucao (locacao_id, tipo, numero) VALUES (?, 'troca_parcial', ?) RETURNING id",
                       loc, f"R-{self._proximo()}")[0][0]
        self.sql("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, equipamento_substituto_id, quantidade_substituta) "
                 "VALUES (?, ?, 1, ?, 1)", rel, item, substituto)
        return rel

    def os(self, equip):
        return self.sql("INSERT INTO manutencao_os (numero, equipamento_id, tipo, data_abertura) VALUES (?, ?, 'corretiva', '2026-09-20') RETURNING id",
                        f"OS-T-{self._proximo()}", equip)[0][0]


def _dados_em_memoria():
    conn = _conn()

    def sql(consulta, *args):
        cur = conn.execute(consulta, args)
        return cur.fetchall()
    return conn, _Dados(sql)


class TestVinculosEMotivos(unittest.TestCase):
    def setUp(self):
        self.conn, self.d = _dados_em_memoria()

    def test_equipamento_sem_nada_ligado(self):
        e = self.d.equipamento()
        self.assertEqual(vinculos_do_equipamento(self.conn, e), SEM_VINCULOS)
        self.assertIsNone(motivo_para_nao_excluir_equipamento("X", SEM_VINCULOS))

    def test_conta_cada_tipo_de_ligacao(self):
        e = self.d.equipamento()
        self.d.unidade(e, com_leituras=3)
        self.d.unidade(e)
        self.d.plano(e)
        self.d.preco(e)
        self.d.preco(e)
        self.d.contrato(e)
        self.d.contrato(e)
        self.d.troca_com_substituto(e)
        self.d.os(e)
        v = vinculos_do_equipamento(self.conn, e)
        self.assertEqual(v, {"contratos": 2, "trocas": 1, "os": 1, "unidades": 2, "leituras": 3, "planos": 1, "precos": 2})

    def test_dois_itens_no_mesmo_contrato_contam_um_contrato(self):
        e = self.d.equipamento()
        loc, _ = self.d.contrato(e)
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, 'outro item', 1)", (loc, e))
        self.assertEqual(vinculos_do_equipamento(self.conn, e)["contratos"], 1)

    def test_nao_conta_o_que_e_de_outro_equipamento(self):
        e, outro = self.d.equipamento(), self.d.equipamento()
        self.d.unidade(outro, com_leituras=2)
        self.d.plano(outro)
        self.d.contrato(outro)
        self.d.os(outro)
        self.assertEqual(vinculos_do_equipamento(self.conn, e), SEM_VINCULOS)

    def test_motivo_singular_e_plural(self):
        um = motivo_para_nao_excluir_equipamento("Cavalete", {**SEM_VINCULOS, "contratos": 1})
        self.assertIn('Não dá para excluir "Cavalete": aparece em 1 contrato.', um)
        varios = motivo_para_nao_excluir_equipamento("Cavalete", {**SEM_VINCULOS, "contratos": 967})
        self.assertIn("aparece em 967 contratos.", varios)

    def test_motivo_junta_as_razoes(self):
        texto = motivo_para_nao_excluir_equipamento("Roçadeira", {**SEM_VINCULOS, "contratos": 3, "trocas": 1, "os": 2})
        self.assertIn("aparece em 3 contratos, entrou no lugar de outro equipamento em 1 troca e tem 2 ordens de serviço de manutenção.", texto)
        self.assertIn('mude a situação dele para "Inativo"', texto)
        so_os = motivo_para_nao_excluir_equipamento("Roçadeira", {**SEM_VINCULOS, "os": 1})
        self.assertIn("tem 1 ordem de serviço de manutenção.", so_os)

    def test_o_que_e_so_do_cadastro_nao_impede(self):
        v = {**SEM_VINCULOS, "unidades": 4, "leituras": 20, "planos": 2, "precos": 5}
        self.assertIsNone(motivo_para_nao_excluir_equipamento("X", v))

    def test_aviso_da_confirmacao_lista_o_que_sai_junto(self):
        v = {**SEM_VINCULOS, "unidades": 2, "leituras": 5, "planos": 1, "precos": 3}
        aviso = aviso_de_exclusao_do_equipamento("Gerador", v)
        self.assertIn('Excluir "Gerador" permanentemente?', aviso)
        self.assertIn("nenhum histórico se perde", aviso)
        self.assertIn("Serão apagados junto: 2 unidades cadastradas (com 5 leituras de horímetro), 1 plano de manutenção e 3 alterações de preço no histórico.", aviso)
        self.assertIn("Essa ação não pode ser desfeita.", aviso)
        self.assertIn('prefira mudar a situação para "Inativo"', aviso)
        self.assertTrue(aviso.endswith("Excluir mesmo assim?"))

    def test_aviso_singular_e_sem_nada_junto(self):
        aviso = aviso_de_exclusao_do_equipamento("Gerador", {**SEM_VINCULOS, "unidades": 1, "leituras": 1})
        self.assertIn("Serão apagados junto: 1 unidade cadastrada (com 1 leitura de horímetro).", aviso)
        vazio = aviso_de_exclusao_do_equipamento("Gerador", SEM_VINCULOS)
        self.assertNotIn("Serão apagados junto", vazio)


class TestExcluirEquipamento(unittest.TestCase):
    def setUp(self):
        self.conn, self.d = _dados_em_memoria()

    def _existe(self, tabela, coluna, valor):
        return self.conn.execute(f"SELECT COUNT(*) FROM {tabela} WHERE {coluna}=?", (valor,)).fetchone()[0]

    def test_nao_encontrado(self):
        self.assertEqual(excluir_equipamento(self.conn, 999999, confirmado=True), ("Equipamento não encontrado. Volte à lista e abra de novo.", None))

    def test_sem_confirmacao_nao_exclui(self):
        e = self.d.equipamento()
        erro, info = excluir_equipamento(self.conn, e)
        self.assertEqual(erro, "Confirme a exclusão pelo botão Excluir, na tela do equipamento.")
        self.assertIsNone(info)
        self.assertEqual(self._existe("equipamentos", "id", e), 1)

    def test_exclui_equipamento_sem_nada(self):
        e = self.d.equipamento()
        erro, info = excluir_equipamento(self.conn, e, confirmado=True)
        self.assertIsNone(erro)
        self.assertEqual(self._existe("equipamentos", "id", e), 0)
        self.assertEqual(info["vinculos"], SEM_VINCULOS)

    def test_exclui_equipamento_de_venda(self):
        e = self.d.equipamento(tipo="venda")
        self.assertIsNone(excluir_equipamento(self.conn, e, confirmado=True)[0])
        self.assertEqual(self._existe("equipamentos", "id", e), 0)

    def test_leva_junto_o_que_e_so_do_cadastro(self):
        e = self.d.equipamento()
        u1, u2 = self.d.unidade(e, com_leituras=2), self.d.unidade(e)
        self.d.plano(e)
        self.d.preco(e)
        self.d.pendencia(e)
        erro, info = excluir_equipamento(self.conn, e, confirmado=True)
        self.assertIsNone(erro)
        self.assertTrue(info["nome"].startswith("Equipamento "))
        self.assertEqual((info["vinculos"]["unidades"], info["vinculos"]["leituras"], info["vinculos"]["planos"], info["vinculos"]["precos"]), (2, 2, 1, 1))
        for tabela, coluna in (("equipamento_unidades", "equipamento_id"), ("manutencao_planos", "equipamento_id"),
                               ("equipamento_preco_historico", "equipamento_id")):
            self.assertEqual(self._existe(tabela, coluna, e), 0, tabela)
        for u in (u1, u2):
            self.assertEqual(self._existe("horimetro_leituras", "unidade_id", u), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_tipo='equipamento' AND entidade_id=?", (e,)).fetchone()[0], 0)

    def test_nao_mexe_no_que_e_de_outro_equipamento(self):
        e, outro = self.d.equipamento(), self.d.equipamento()
        self.d.unidade(outro, com_leituras=2)
        self.d.plano(outro)
        self.d.preco(outro)
        self.d.pendencia(outro)
        self.d.pendencia(e, tipo="cliente")          # outro tipo de entidade com o mesmo número: fica
        self.assertIsNone(excluir_equipamento(self.conn, e, confirmado=True)[0])
        self.assertEqual(self._existe("equipamentos", "id", outro), 1)
        self.assertEqual(self._existe("equipamento_unidades", "equipamento_id", outro), 1)
        self.assertEqual(self._existe("manutencao_planos", "equipamento_id", outro), 1)
        self.assertEqual(self._existe("equipamento_preco_historico", "equipamento_id", outro), 1)
        self.assertEqual(self._existe("revisao_pendente", "entidade_id", outro), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_tipo='cliente' AND entidade_id=?", (e,)).fetchone()[0], 1)

    def test_com_contrato_nao_exclui_nem_com_confirmacao(self):
        e = self.d.equipamento()
        loc, item = self.d.contrato(e)
        self.d.unidade(e)
        erro, info = excluir_equipamento(self.conn, e, confirmado=True)
        self.assertIn("aparece em 1 contrato", erro)
        self.assertIsNone(info)
        self.assertEqual(self._existe("equipamentos", "id", e), 1)
        self.assertEqual(self.conn.execute("SELECT equipamento_id FROM locacao_itens WHERE id=?", (item,)).fetchone()[0], e)   # a ligação do contrato fica
        self.assertEqual(self._existe("equipamento_unidades", "equipamento_id", e), 1)

    def test_que_entrou_numa_troca_nao_exclui(self):
        e = self.d.equipamento()
        rel = self.d.troca_com_substituto(e)
        erro, _ = excluir_equipamento(self.conn, e, confirmado=True)
        self.assertIn("entrou no lugar de outro equipamento em 1 troca", erro)
        self.assertEqual(self._existe("equipamentos", "id", e), 1)
        self.assertEqual(self.conn.execute("SELECT equipamento_substituto_id FROM relatorio_movimentacoes WHERE relatorio_id=?", (rel,)).fetchone()[0], e)

    def test_com_ordem_de_servico_nao_exclui(self):
        e = self.d.equipamento()
        os_id = self.d.os(e)
        erro, _ = excluir_equipamento(self.conn, e, confirmado=True)
        self.assertIn("tem 1 ordem de serviço de manutenção", erro)
        self.assertEqual(self._existe("equipamentos", "id", e), 1)
        self.assertEqual(self._existe("manutencao_os", "id", os_id), 1)

    def test_recusa_vem_antes_da_confirmacao(self):
        e = self.d.equipamento()
        self.d.contrato(e)
        erro, _ = excluir_equipamento(self.conn, e)
        self.assertIn("Não dá para excluir", erro)


# ===================================================================================== o sistema de verdade
class _Resposta:
    def __init__(self, status, local, corpo=b""):
        self.status = status
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[0]
        self.tipo = consulta.get("tipo", [""])[0]
        self.corpo = corpo.decode("utf-8", "replace")


class TestNoSistema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._db_antigo, cls._dir_antigo = database_mod.DB_PATH, database_mod.DATA_DIR
        database_mod.DATA_DIR = Path(cls._tmp.name)
        database_mod.DB_PATH = Path(cls._tmp.name) / "teste.db"
        # senhas só de teste durante toda a classe (o servidor também liga o banco ao subir): nada é gerado nem escrito na tela
        cls._senhas = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1", "LOCACAO_SENHA_OPERADOR": "senha-so-de-teste-2"})
        cls._senhas.start()
        database_mod.atualizar_esquema_do_arquivo(database_mod.DB_PATH)
        cls.token = "token-de-teste-excluir-equipamento"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.execute("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
                     (hashlib.sha256(cls.token.encode()).hexdigest(), agora, agora + 3600))
        conn.commit()
        conn.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.porta = s.getsockname()[1]
        cls.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cls.porta, log_level="critical"))
        cls.thread = threading.Thread(target=cls.servidor.run, daemon=True)
        cls.thread.start()
        limite = time.time() + 15
        while not cls.servidor.started and time.time() < limite:
            time.sleep(0.05)
        assert cls.servidor.started, "o servidor de teste não subiu"

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.thread.join(timeout=15)
        database_mod.DB_PATH, database_mod.DATA_DIR = cls._db_antigo, cls._dir_antigo
        cls._senhas.stop()
        cls._tmp.cleanup()

    def setUp(self):
        self.d = _Dados(self._sql)

    def _pedido(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            corpo = urlencode(com_confirmacao(caminho, dados) or {}, doseq=True) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}"}
            if corpo is not None:
                cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            return _Resposta(r.status, r.getheader("Location") or "", r.read())
        finally:
            conn.close()

    def _sql(self, consulta, *args):
        conn = sqlite3.connect(database_mod.DB_PATH)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            cur = conn.execute(consulta, args)
            linhas = cur.fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _um(self, consulta, *args):
        return self._sql(consulta, *args)[0][0]

    def _tela(self, equip):
        resp = self._pedido("GET", f"/equipamentos/{equip}/editar")
        self.assertEqual(resp.status, 200)
        return resp.corpo

    @staticmethod
    def _texto_da_confirmacao(html):
        achou = re.search(r'<button class="btn btn-danger btn-canto-direito" type="submit" form="form-excluir-equipamento" data-confirma="([^"]*)"', html)          # (PAD-05: o botão fica no fim do formulário e envia o de baixo)
        return html_lib.unescape(achou.group(1)) if achou else None

    def _excluir(self, equip, **dados):
        dados = {"confirmar_exclusao": "1", **dados}
        return self._pedido("POST", f"/equipamentos/{equip}/excluir", {k: v for k, v in dados.items() if v is not None})

    # ---- a tela
    def test_equipamento_sem_historico_mostra_o_botao_vermelho_com_o_aviso(self):
        e = self.d.equipamento("Rodízio de teste")
        self.d.unidade(e, com_leituras=2)
        self.d.plano(e)
        self.d.preco(e)
        html = self._tela(e)
        self.assertIn(f'<form id="form-excluir-equipamento" method="post" action="/equipamentos/{e}/excluir" data-confirma-acao="Excluir equipamento"><input type="hidden" name="confirmar_exclusao" value="1"></form>', html)
        self.assertRegex(html, r'<button class="btn btn-danger btn-canto-direito" type="submit" form="form-excluir-equipamento" data-confirma="[^"]*">Excluir</button>')
        self.assertNotIn("motivo-nao-excluir", html)
        self.assertLess(html.index(">Cancelar</a>"), html.index('form="form-excluir-equipamento"'), "o Excluir vem depois do Salvar e do Cancelar (fim do formulário, à direita; PAD-05)")
        texto = self._texto_da_confirmacao(html)
        self.assertEqual(texto, aviso_de_exclusao_do_equipamento("Rodízio de teste", {**SEM_VINCULOS, "unidades": 1, "leituras": 2, "planos": 1, "precos": 1}))
        self.assertIn("1 unidade cadastrada (com 2 leituras de horímetro), 1 plano de manutenção e 1 alteração de preço no histórico", texto)

    def test_equipamento_com_contrato_mostra_o_botao_apagado_e_o_motivo(self):
        e = self.d.equipamento("Cavalete de teste")
        self.d.contrato(e)
        self.d.contrato(e)
        html = self._tela(e)
        self.assertNotIn("/excluir", html)
        self.assertRegex(html, r'<button class="btn btn-danger btn-canto-direito" type="button" disabled aria-describedby="motivo-nao-excluir">Excluir</button>')
        self.assertIn('id="motivo-nao-excluir"', html)
        self.assertLess(html.index('aria-describedby="motivo-nao-excluir"'), html.index('id="motivo-nao-excluir"'), "o motivo aparece logo abaixo do botão apagado (PAD-05)")
        self.assertIn("aparece em 2 contratos", html)
        self.assertIn("Inativo", html)

    def test_equipamento_novo_nao_tem_botao_de_excluir(self):
        resp = self._pedido("GET", "/equipamentos/novo")
        self.assertEqual(resp.status, 200)
        self.assertNotIn("/excluir", resp.corpo)
        self.assertNotIn("btn btn-danger", resp.corpo)

    def test_nome_com_aspas_e_html_nao_quebra_a_confirmacao(self):
        e = self.d.equipamento("Serra 5\" <b>x</b> d'água")
        html = self._tela(e)
        self.assertNotIn("<b>x</b>", html)
        self.assertEqual(self._texto_da_confirmacao(html), aviso_de_exclusao_do_equipamento("Serra 5\" <b>x</b> d'água", SEM_VINCULOS))

    # ---- a exclusão
    def test_exclui_e_volta_para_a_lista_com_aviso_verde(self):
        e = self.d.equipamento("Equipamento para excluir")
        u = self.d.unidade(e, com_leituras=2)
        self.d.plano(e)
        self.d.preco(e)
        self.d.pendencia(e)
        resp = self._excluir(e)
        self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, "/equipamentos", "success"), resp.msg)
        self.assertEqual(resp.msg, 'Equipamento "Equipamento para excluir" excluído.')
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", e), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE equipamento_id=?", e), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id=?", u), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_planos WHERE equipamento_id=?", e), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_preco_historico WHERE equipamento_id=?", e), 0)
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente WHERE entidade_tipo='equipamento' AND entidade_id=?", e), 0)
        self.assertEqual(self._pedido("GET", f"/equipamentos/{e}/editar").status, 303)      # a tela dele não existe mais
        self.assertNotIn("Equipamento para excluir", self._pedido("GET", "/equipamentos").corpo)

    def test_so_exclui_o_pedido(self):
        e, outro = self.d.equipamento(), self.d.equipamento("Fica aqui")
        self.d.unidade(outro)
        self._excluir(e)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", outro), 1)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamento_unidades WHERE equipamento_id=?", outro), 1)

    def test_sem_a_confirmacao_a_rota_recusa(self):
        e = self.d.equipamento()
        for dados in ({"confirmar_exclusao": None}, {"confirmar_exclusao": ""}, {"confirmar_exclusao": "   "}):
            with self.subTest(dados=dados):
                resp = self._excluir(e, **dados)
                self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, f"/equipamentos/{e}/editar", "danger"), resp.msg)
                self.assertIn("Confirme a exclusão", resp.msg)
                self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", e), 1)

    def test_equipamento_com_contrato_e_recusado_e_nada_e_apagado(self):
        e = self.d.equipamento("Com contrato")
        _, item = self.d.contrato(e)
        u = self.d.unidade(e, com_leituras=1)
        resp = self._excluir(e)
        self.assertEqual((resp.status, resp.caminho, resp.tipo), (303, f"/equipamentos/{e}/editar", "danger"))
        self.assertIn('Não dá para excluir "Com contrato": aparece em 1 contrato.', resp.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", e), 1)
        self.assertEqual(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item), e)
        self.assertEqual(self._um("SELECT COUNT(*) FROM horimetro_leituras WHERE unidade_id=?", u), 1)

    def test_equipamento_com_troca_ou_ordem_de_servico_e_recusado(self):
        e = self.d.equipamento("Trocado")
        self.d.troca_com_substituto(e)
        resp = self._excluir(e)
        self.assertEqual(resp.tipo, "danger")
        self.assertIn("entrou no lugar de outro equipamento em 1 troca", resp.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE id=?", e), 1)
        o = self.d.equipamento("Com OS")
        os_id = self.d.os(o)
        resp = self._excluir(o)
        self.assertIn("tem 1 ordem de serviço de manutenção", resp.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM manutencao_os WHERE id=?", os_id), 1)

    def test_equipamento_que_nao_existe(self):
        resp = self._excluir(99999999)
        self.assertEqual((resp.status, resp.caminho, resp.tipo, resp.msg), (303, "/equipamentos", "danger", "Equipamento não encontrado. Volte à lista e abra de novo."))

    def test_inativar_continua_sendo_o_caminho_para_quem_tem_historico(self):
        e = self.d.equipamento("Vai ficar inativo")
        self.d.contrato(e)
        resp = self._pedido("POST", f"/equipamentos/{e}/editar", {
            "nome": "Vai ficar inativo", "categoria": "Teste", "status": "inativo", "tipo_precificacao": "pacote_periodo", "unidade": "unidade",
            "preco_diaria": "10", "preco_semana": "50", "preco_quinzena": "90", "preco_mes": "150"})
        self.assertEqual((resp.status, resp.tipo), (303, "success"), resp.msg)
        self.assertEqual(self._um("SELECT status FROM equipamentos WHERE id=?", e), "inativo")
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacao_itens WHERE equipamento_id=?", e), 1)


if __name__ == "__main__":
    unittest.main()
