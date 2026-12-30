"""Base comum dos testes que sobem o sistema inteiro (uvicorn numa porta livre, banco temporário, sessão de teste) e chamam cada rota de
verdade. Não é um teste: o nome não começa com "test", então o unittest não o coleta. Nunca toca o banco real.

Uso:
    from tests.ajuda_servidor import BaseComServidor
    class TestAlgo(BaseComServidor):
        def test_x(self):
            r = self._pedido("POST", "/rota", {...})
"""
import hashlib
import http.client
import os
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

import uvicorn

import app.database as database_mod
from app.main import app
from tests.ajuda_confirmacao import com_confirmacao


TIPO_DO_FORMULARIO = "application/x-www-form-urlencoded"


class Resposta:
    def __init__(self, status, local, corpo=b"", cabecalhos=None):
        self.status = status
        self.local = local
        self.cabecalhos = {k.lower(): v for k, v in (cabecalhos or [])}      # nomes em minúsculas
        partes = urlparse(local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[-1]
        self.tipo = consulta.get("tipo", [""])[-1]
        self.bytes = corpo                     # o corpo como veio (arquivos Excel e PDF não são texto)
        self.corpo = corpo.decode("utf-8", "replace")


class BaseComServidor(unittest.TestCase):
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
        cls.token = f"token-de-teste-{cls.__name__}"
        agora = int(time.time())
        conn = sqlite3.connect(database_mod.DB_PATH)
        # o sistema nasce só com o "admin"; os testes que precisam de duas contas usam um segundo usuário, como um criado pelo Criar Usuario.bat
        from app.auth import hash_senha
        conn.execute("INSERT OR IGNORE INTO usuarios (nome_usuario, senha_hash) VALUES ('operador', ?)", (hash_senha(os.environ["LOCACAO_SENHA_OPERADOR"]),))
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

    # ---- pedidos e banco
    def _pedido(self, metodo, caminho, dados=None, cabecalhos_extras=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            # nas rotas que apagam, cancelam ou desfazem o teste faz o papel de quem respondeu OK na janela (o base.js manda confirmado=1); {"confirmado": ""} prova a recusa (COD-05)
            corpo = urlencode(com_confirmacao(caminho, dados) or {}, doseq=True) if metodo == "POST" else None
            cabecalhos = {"Cookie": f"locacao_sessao={self.token}", **(cabecalhos_extras or {})}
            if corpo is not None:
                cabecalhos["Content-Type"] = TIPO_DO_FORMULARIO
            conn.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = conn.getresponse()
            return Resposta(r.status, r.getheader("Location") or "", r.read(), r.getheaders())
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

    # ---- dados de teste
    def _n(self):
        self._contador = getattr(self, "_contador", 0) + 1
        return f"{time.time_ns()}-{self._contador}"

    def _cliente(self, nome=None):
        return self._sql("INSERT INTO clientes (nome, origem) VALUES (?, 'sistema') RETURNING id", nome or f"Cliente {self._n()}")[0][0]

    def _equipamento(self, nome=None, tipo="por_peca_dia", diaria=5.0, semana=19.0, quinzena=28.5, mes=60.0):
        return self._sql(
            "INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes, status) "
            "VALUES (?, 'Teste', 'locacao', ?, 'peça', ?, ?, ?, ?, 'disponivel') RETURNING id", nome or f"Equip {self._n()}", tipo, diaria, semana, quinzena, mes)[0][0]

    def _gerar(self, cliente, itens, numero=None, inicio="2026-09-01T08:00", termino="2026-10-01T08:00", **extra):
        """Cria um contrato pela Calculadora. `itens` = [(equipamento_id, quantidade, periodo)]. Devolve (resposta, id do contrato ou None)."""
        numero = numero or f"C-{self._n()}"
        dados = {"cliente_id": cliente, "numero_contrato": numero, "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP",
                 "data_hora_inicio": inicio, "data_hora_termino_prevista": termino, "desconto": "0", "acrescimo": "0", "frete": "0",
                 "equipamento_id": [i[0] for i in itens], "quantidade": [i[1] for i in itens], "periodo": [i[2] for i in itens], "numero_controle": ["" for _ in itens],
                 "confirmar_inicio_distante": "1"}                      # como a pessoa que respondeu "sim" à pergunta de um início muito à frente (tests/test_data_a_frente.py manda vazio)
        dados.update(extra)
        r = self._pedido("POST", "/calculadora/gerar", dados)
        achado = self._sql("SELECT id FROM locacoes WHERE numero_contrato=?", numero)
        return r, (achado[0][0] if achado else None)

    def _dados_relatorio(self, tipo, numero, data_hora, mov=(), **extra):
        """Campos do formulário de relatório. `mov` = [(item_id, quantidade, periodo, substituto_id)] (os dois últimos opcionais)."""
        dados = {"tipo": tipo, "numero_relatorio": numero, "data_hora": data_hora, "responsavel_recebimento": "", "condicao_equipamentos": "", "observacoes": "", "motivo": "",
                 "valor_pago": "", "valor_manual": "", "data_hora_prevista_termino": "", "confirmar_valor_pago": "", "causa_provavel": "", "servico_realizado": "", "pecas_utilizadas": "",
                 "resultado": "", "locacao_item_id": [m[0] for m in mov], "quantidade": [m[1] for m in mov], "periodo": [(m[2] if len(m) > 2 else "") for m in mov],
                 "equipamento_substituto_id": [(m[3] if len(m) > 3 else "") for m in mov], "patrimonio_retirado": ["" for _ in mov], "patrimonio_novo": ["" for _ in mov],
                 "novo_equipamento_id": [], "nova_quantidade": [], "novo_periodo": [], "novo_numero_controle": [], "horimetro_leitura": [], "confirmar_leitura": "",
                 "confirmar_data_distante": "1"}                         # como a pessoa que respondeu "sim" à pergunta de uma data muito à frente (tests/test_data_a_frente.py manda vazio)
        dados.update(extra)
        return dados

    def _relatorio(self, loc, tipo, numero, data_hora, mov=(), **extra):
        """Cria um relatório pelo formulário (ver _dados_relatorio)."""
        return self._pedido("POST", f"/locacoes/{loc}/relatorio/novo", self._dados_relatorio(tipo, numero, data_hora, mov, **extra))

    def _editar_relatorio(self, loc, rid, tipo, numero, data_hora, mov=(), **extra):
        return self._pedido("POST", f"/locacoes/{loc}/relatorio/{rid}/editar", self._dados_relatorio(tipo, numero, data_hora, mov, **extra))

    def _editar_contrato(self, loc, cliente, numero, itens, inicio="2026-09-01T08:00", termino="2026-10-01T08:00", **extra):
        """Edita o contrato pela Calculadora. `itens` = [(item_id, equipamento_id, quantidade, periodo)]."""
        dados = {"cliente_id": cliente, "numero_contrato": numero, "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP",
                 "data_hora_inicio": inicio, "data_hora_termino_prevista": termino, "desconto": "0", "acrescimo": "0", "frete": "0",
                 "equipamento_id": [i[1] for i in itens], "quantidade": [i[2] for i in itens], "periodo": [i[3] for i in itens],
                 "numero_controle": ["" for _ in itens], "item_id": [i[0] for i in itens],
                 "confirmar_inicio_distante": "1"}                      # como a pessoa que respondeu "sim" à pergunta de um início muito à frente
        dados.update(extra)
        return self._pedido("POST", f"/calculadora/{loc}/editar", dados)

    def _parcela(self, loc, valor):
        """Lança uma conta à parte (parcela) do contrato pelo Financeiro."""
        return self._pedido("POST", "/financeiro/receber/novo", {"cliente_id": "", "descricao": "parcela", "valor": str(valor), "vencimento": "2026-10-30",
                                                                 "forma_pagamento": "", "locacao_id": loc})

    def _itens(self, loc):
        return [r[0] for r in self._sql("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id", loc)]
