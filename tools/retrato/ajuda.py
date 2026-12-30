"""Ajuda comum da ferramenta de retrato (ver LEIAME no README, seção 10).

`Ambiente` sobe o sistema de uma pasta de CÓDIGO sobre uma CÓPIA de banco, dentro do próprio processo (uvicorn numa porta livre), com uma pasta de dados
TEMPORÁRIA: o banco real e a pasta `data/` nunca são abertos para escrita. Um processo só sobe UM código (o `app` importado fica na memória): para
comparar dois códigos, cada um roda no seu processo (ver retratar.py).
"""
import hashlib
import http.client
import os
import secrets
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlparse

# (nome de antes, nome de agora) dos equipamentos que a tabela de preços de 29/10/2026 renomeou e que a semente e os cenários de cobrança usam pelo nome
NOMES_DO_CATALOGO = (("Cavaletes", "Cavalete Tubular"), ("Roçadeira", "Roçadeira Elétrica"), ("Plataformas Metálicas", "Plataforma Metálica"), ("Rodízios Giratórios", "Rodízio Giratório"),
                     ("Sapatas Ajustáveis", "Sapata Ajustável"), ("Escoras Metálicas", "Escora Metálica"))
TOKEN = secrets.token_urlsafe(32)      # novo a cada uso: enquanto o retrato roda, a cópia do banco fica aberta neste computador
COOKIE = "locacao_sessao"


class Resp:
    def __init__(self, status, headers, corpo, ms):
        self.status, self.headers, self.corpo, self.ms = status, headers, corpo, ms
        self.local = headers.get("location", "") or ""
        partes = urlparse(self.local)
        consulta = parse_qs(partes.query)
        self.caminho = partes.path
        self.msg = consulta.get("msg", [""])[-1]
        self.tipo = consulta.get("tipo", [""])[-1]

    @property
    def texto(self):
        return self.corpo.decode("utf-8", "replace")


def rotas_planas(app):
    """As rotas do app uma a uma — `.path` (caminho completo), `.methods` e `.endpoint` (a função) —, em qualquer versão do FastAPI. Até a 0.133 `app.routes` já trazia todas as rotas
    dos roteadores incluídos; a partir da 0.142 `include_router` não copia mais as rotas: `app.routes` guarda um `_IncludedRouter` (com o roteador original e o prefixo da inclusão) e
    quem lê só o primeiro nível enxerga quase nada. Esta função entra nesses objetos. Ficam de fora o que não é rota de caminho+métodos (a montagem de /static, por exemplo)."""
    saida = []

    def andar(rotas, prefixo):
        for r in rotas:
            original = getattr(r, "original_router", None)
            if original is not None:
                andar(original.routes, prefixo + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
            elif hasattr(r, "methods") and hasattr(r, "path"):
                saida.append(SimpleNamespace(path=prefixo + r.path, methods=set(r.methods or ()), endpoint=getattr(r, "endpoint", None), name=getattr(r, "name", None)))

    andar(app.routes, "")
    return saida


def apagar_pasta(pasta):
    """Apaga uma pasta temporária (que pode ter a CÓPIA do banco), tentando de novo se o Windows ainda estiver segurando um arquivo; se não conseguir, avisa em vez de calar."""
    for _ in range(10):
        shutil.rmtree(pasta, ignore_errors=True)
        if not Path(pasta).exists():
            return
        time.sleep(0.3)
    print(f"AVISO: não consegui apagar {pasta} (tem cópia do banco): apague essa pasta à mão", file=sys.stderr)


def copiar_banco(origem, destino):
    """Cópia consistente pela API de backup do SQLite (a origem é aberta SÓ para leitura)."""
    origem = Path(origem)
    src = sqlite3.connect(f"file:{origem.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


class Ambiente:
    def __init__(self, codigo, banco_origem=None):
        self.codigo = Path(codigo).resolve()
        if not (self.codigo / "app" / "main.py").exists():
            raise SystemExit(f"Não achei app/main.py em {self.codigo}: a pasta do código está certa?")
        self.pasta = Path(tempfile.mkdtemp(prefix="retrato_"))
        self.db = self.pasta / "locacao.db"
        self.congelado = self.pasta / "congelado.db"
        if banco_origem:
            copiar_banco(banco_origem, self.db)
        # tudo isto ANTES de importar o sistema: importar cria/atualiza o banco, faz backup e grava o registro
        os.environ["LOCACAO_DADOS"] = str(self.pasta)
        os.environ["LOCACAO_SENHA_ADMIN"] = secrets.token_urlsafe(16)
        os.environ["LOCACAO_SENHA_OPERADOR"] = secrets.token_urlsafe(16)
        sys.path.insert(0, str(self.codigo))
        import app.database as database
        import app.main as main
        self.database, self.main = database, main
        # travas: o código é o pedido e os dados são os temporários (nunca a pasta data/ do sistema)
        assert Path(database.__file__).resolve().is_relative_to(self.codigo), f"o código importado não é o de {self.codigo}"
        assert Path(database.DB_PATH).resolve().is_relative_to(self.pasta.resolve()), f"o banco não está na pasta temporária: {database.DB_PATH}"
        assert Path(main.LOG_DIR).resolve().is_relative_to(self.pasta.resolve()), f"o log não está na pasta temporária: {main.LOG_DIR}"
        agora = int(time.time())
        c = sqlite3.connect(self.db)
        c.execute("INSERT OR REPLACE INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, 'admin', ?, ?)",
                  (hashlib.sha256(TOKEN.encode()).hexdigest(), agora, agora + 86400 * 30))
        c.commit()
        c.close()
        import uvicorn
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.porta = s.getsockname()[1]
        self.servidor = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=self.porta, log_level="critical"))
        self.thread = threading.Thread(target=self.servidor.run, daemon=True)
        self.thread.start()
        limite = time.time() + 30
        while not self.servidor.started and time.time() < limite:
            time.sleep(0.05)
        assert self.servidor.started, "o servidor do retrato não subiu"

    # ------------------------------------------------------------------ pedidos
    def pedido(self, metodo, caminho, dados=None, cookie=True, cabecalhos=None, timeout=120):
        t0 = time.perf_counter()
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=timeout)
        try:
            h = {"Cookie": f"{COOKIE}={TOKEN}"} if cookie else {}
            h.update(cabecalhos or {})
            corpo = None
            if metodo == "POST":
                corpo = urlencode(dados or {}, doseq=True).encode("utf-8")
                h.setdefault("Content-Type", "application/x-www-form-urlencoded")
            conn.request(metodo, caminho, body=corpo, headers=h)
            r = conn.getresponse()
            dados_r = r.read()
            return Resp(r.status, {k.lower(): v for k, v in r.getheaders()}, dados_r, (time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001
            return Resp(0, {"erro": repr(e)}, b"", (time.perf_counter() - t0) * 1000)
        finally:
            conn.close()

    # ------------------------------------------------------------------ banco de teste
    def sql(self, consulta, *args, commit=False):
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        try:
            linhas = c.execute(consulta, args).fetchall()
            if commit:
                c.commit()
            return linhas
        finally:
            c.close()

    def um(self, consulta, *args):
        linhas = self.sql(consulta, *args)
        return linhas[0][0] if linhas else None

    def com_apelidos(self, por_nome):
        """{nome: id} que também responde pelo outro nome do mesmo equipamento: o catálogo trocou de nomes em 29/10/2026 (tabela de preços nova) e a ferramenta funciona com os dois."""
        saida = dict(por_nome)
        for antigo, novo in NOMES_DO_CATALOGO:
            if antigo in saida and novo not in saida:
                saida[novo] = saida[antigo]
            if novo in saida and antigo not in saida:
                saida[antigo] = saida[novo]
        return saida

    def id_do_equipamento(self, nome):
        """O id do equipamento do catálogo pelo nome de antes ou pelo de agora (ver com_apelidos); None se não existe."""
        nomes = next(((a, n) for a, n in NOMES_DO_CATALOGO if nome in (a, n)), (nome,))
        for candidato in nomes:
            achado = self.um("SELECT id FROM equipamentos WHERE nome=?", candidato)
            if achado:
                return achado
        return None

    def congelar(self):
        """Guarda o estado atual do banco de teste para voltar a ele com restaurar()."""
        self.congelado.unlink(missing_ok=True)
        c = sqlite3.connect(self.db)
        d = sqlite3.connect(self.congelado)
        c.backup(d)
        d.close()
        c.close()

    def restaurar(self):
        s = sqlite3.connect(self.congelado)
        d = sqlite3.connect(self.db)
        s.backup(d)
        d.close()
        s.close()

    def salvar_banco_em(self, destino):
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.unlink(missing_ok=True)
        c = sqlite3.connect(self.db)
        d = sqlite3.connect(destino)
        c.backup(d)
        d.close()
        c.close()

    def parar(self):
        self.servidor.should_exit = True
        self.thread.join(timeout=20)
        shutil.rmtree(self.pasta, ignore_errors=True)
