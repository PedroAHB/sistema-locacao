"""Uma captura do retrato, num processo próprio (o código do sistema fica na memória do processo). Quem chama é retratar.py; dá para rodar sozinho:

    python tools/retrato/capturar.py --codigo PASTA_DO_CODIGO --modo rotas   --saida ARQ.json
    python tools/retrato/capturar.py --codigo PASTA_DO_CODIGO --modo nomes   --saida ARQ.json
    python tools/retrato/capturar.py --codigo PASTA_DO_CODIGO --modo telas   --banco COPIA.db --saida PASTA
    python tools/retrato/capturar.py --codigo PASTA_DO_CODIGO --modo semear  [--banco COPIA.db] --saida SEMENTE.db
    python tools/retrato/capturar.py --codigo PASTA_DO_CODIGO --modo cobranca --banco SEMENTE.db --cenarios 700 --semente 20261005 --saida PASTA

Os bancos são sempre COPIAS (o sistema roda numa pasta temporária; o banco da empresa nunca é aberto para escrita)."""
import argparse
import hashlib
import importlib
import inspect
import json
import pkgutil
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ajuda import Ambiente, rotas_planas  # noqa: E402

# ------------------------------------------------------------------------------------------ o que varia de uma rodada para outra
RUIDOS = [
    (re.compile(r'(name="envio_id"[^>]*value=")[^"]*(")'), r"\1ENVIO\2"),
    (re.compile(r'(value=")[A-Za-z0-9_-]{16,64}(" name="envio_id")'), r"\1ENVIO\2"),
    (re.compile(r"locacao_(?:[\w-]+?_)?\d{8}_\d{6}\.db"), "locacao_DATA_HORA.db"),
    (re.compile(r"retrato_[A-Za-z0-9_]+"), "retrato_PASTA"),
    (re.compile(r"Versão do sistema: [^<]*"), "Versão do sistema: VERSAO"),
    (re.compile(r'("versao":\s*")[^"]*(")'), r"\1VERSAO\2"),             # /saude: o código curto do commit muda a cada versão
    (re.compile(r"Último backup: \d{2}/\d{2}/\d{4} às \d{2}:\d{2}"), "Último backup: DATA"),
    (re.compile(r"(locacao_DATA_HORA\.db</t[dh]><td class=\"faint\">)\d{2}/\d{2}/\d{4} \d{2}:\d{2}"), r"\1DATA_HORA"),   # </th> desde a ACE-04 (1ª célula = cabeçalho da linha)
    (re.compile(r"https?://\d{1,3}(?:\.\d{1,3}){3}:\d+"), "http://IP:PORTA"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}:\d{4,5}\b"), "IP:PORTA"),
    (re.compile(r"\bsig=[0-9a-f]{24}"), "sig=ASSINATURA"),               # a assinatura dos avisos nasce de uma chave nova a cada vez que o sistema abre
    (re.compile(r'("agora":\s*)\d{10,}'), r"\1HORA"),                      # /relogio.json: a hora do servidor, em milissegundos, muda a cada pedido
]


def normalizar(texto):
    for rx, sub in RUIDOS:
        texto = rx.sub(sub, texto)
    return texto


def slug(url):
    s = re.sub(r"[^A-Za-z0-9]+", "_", url).strip("_")[:40] or "raiz"          # curto: o Windows não aceita caminho com mais de 260 letras
    return f"{s}_{hashlib.sha1(url.encode()).hexdigest()[:8]}"


# ------------------------------------------------------------------------------------------ rotas e nomes públicos
def capturar_rotas(amb):
    app = amb.main.app
    rotas = []
    for r in rotas_planas(app):
        if not hasattr(r, "methods") or not hasattr(r, "path"):
            continue
        ep = getattr(r, "endpoint", None)
        try:
            assinatura = re.sub(r"0x[0-9a-fA-F]+", "0x…", str(inspect.signature(ep))) if ep else ""
        except (TypeError, ValueError):
            assinatura = "?"
        rotas.append({"caminho": r.path, "metodos": sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS")), "funcao": f"{getattr(ep, '__module__', '?')}.{getattr(ep, '__qualname__', '?')}",
                      "assinatura": assinatura})
    rotas.sort(key=lambda x: (x["caminho"], x["metodos"]))
    return {"rotas": rotas, "middlewares": [getattr(m.cls, "__name__", str(m.cls)) for m in app.user_middleware], "tratadores_de_erro": sorted(str(k) for k in app.exception_handlers)}


def _resumo_valor(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return {"valor": v if not isinstance(v, str) or len(v) < 400 else v[:400] + "…"}
    if isinstance(v, (tuple, list)):
        return {"valor": re.sub(r"0x[0-9a-fA-F]+", "0x…", repr(v))[:600]}
    if isinstance(v, (set, frozenset)):
        return {"valor": repr(sorted(map(repr, v)))[:600]}
    if isinstance(v, dict):
        return {"valor": re.sub(r"0x[0-9a-fA-F]+", "0x…", repr(v))[:800]}
    if isinstance(v, re.Pattern):
        return {"valor": "regex:" + v.pattern}
    if isinstance(v, Path):
        return {"valor": "caminho"}
    return {"valor": f"<{type(v).__name__}>"}


def capturar_nomes(amb):
    """Para cada módulo de app/: cada nome (função, classe, constante, importado) com assinatura/valor. A comparação ignora o que vem de fora do app."""
    import app as pacote
    saida = {}
    nomes_mod = sorted({m.name for m in pkgutil.walk_packages(pacote.__path__, "app.")} | {"app"})
    for nm in nomes_mod:
        try:
            mod = importlib.import_module(nm)
        except Exception as e:  # noqa: BLE001
            saida[nm] = {"__erro_de_importacao__": repr(e)[:200]}
            continue
        d = {}
        for nome in sorted(dir(mod)):
            if nome.startswith("__") and nome.endswith("__"):
                continue
            obj = getattr(mod, nome)
            if inspect.ismodule(obj):
                d[nome] = {"tipo": "módulo", "origem": "externo" if not getattr(obj, "__name__", "").startswith("app") else "app"}
                continue
            origem = "app" if str(getattr(obj, "__module__", "") or "").startswith("app") else "externo"
            if inspect.isfunction(obj):
                try:
                    ass = re.sub(r"0x[0-9a-fA-F]+", "0x…", str(inspect.signature(obj)))
                except (TypeError, ValueError):
                    ass = "?"
                d[nome] = {"tipo": "função", "origem": origem, "assinatura": ass}
            elif inspect.isclass(obj):
                metodos = {}
                for mn, mv in sorted(vars(obj).items()):
                    if inspect.isfunction(mv) and not (mn.startswith("__") and mn.endswith("__")):
                        try:
                            metodos[mn] = re.sub(r"0x[0-9a-fA-F]+", "0x…", str(inspect.signature(mv)))
                        except (TypeError, ValueError):
                            metodos[mn] = "?"
                d[nome] = {"tipo": "classe", "origem": origem, "metodos": metodos}
            else:
                # valor definido AQUI (constante) ou importado de outro lugar (o nome precisa continuar existindo)
                d[nome] = {"tipo": "valor", "origem": "app" if nome in vars(mod) and not callable(obj) else "externo", **_resumo_valor(obj)}
        saida[nm] = d
    return saida


# ------------------------------------------------------------------------------------------ telas
AMOSTRAS = {"pagina": ["2"], "q": ["silva"], "busca": ["a"], "obra": ["rua"], "formato": ["csv"], "direcao": ["desc"],
            "ordenar": ["valor", "data", "nome", "cliente", "contrato", "vencimento"], "status": ["disponivel", "aberta"], "status_operacional": ["encerrado", "aberto"],
            "status_financeiro": ["pago", "pendente"], "origem": ["sistema", "migrado"], "periodo": ["mes", "personalizado"], "prioridade": ["alta"],
            "tipo": ["corretiva", "remessa", "devolucao_parcial", "devolucao_total", "troca_parcial", "assistencia_tecnica"], "situacao": ["vencida"], "filtro": ["inativos"]}

# variações que NÃO aparecem na assinatura das rotas (ordenação e períodos são lidos do pedido) e endereços que não existem (como o sistema responde a eles)
EXTRAS_POR_ROTA = {
    "/clientes": ["?ordenar=nome&direcao=desc", "?ordenar=documento", "?ordenar=cidade&direcao=desc", "?ordenar=locacoes&direcao=desc", "?q=a&filtro=inativos&pagina=2"],
    "/locacoes": ["?ordenar=valor&direcao=desc", "?ordenar=valor&direcao=asc", "?ordenar=data&direcao=asc", "?ordenar=cliente", "?ordenar=contrato&direcao=desc", "?ordenar=relatorio",
                  "?status_operacional=encerrado&status_financeiro=pago&origem=migrado", "?status_financeiro=nao_recebido", "?periodo=personalizado&periodo_inicio=2025-01-01&periodo_fim=2025-12-31",
                  "?q=AUD&origem=sistema", "?pagina=3&ordenar=valor"],
    "/fornecedores": ["?ordenar=razao_social&direcao=desc", "?ordenar=cnpj", "?ordenar=telefone", "?ordenar=categoria"],
    "/financeiro": ["?ord_receber=vencimento&dir_receber=desc", "?ord_pagar=valor&dir_pagar=desc", "?ord_mov=valor&dir_mov=asc", "?tab=pagar", "?tab=caixa", "?status_receber=aberto",
                    "?status_pagar=aberto", "?periodo_receber=personalizado&periodo_inicio_receber=2026-01-01&periodo_fim_receber=2026-12-31", "?q_receber=AUD"],
    "/relatorios/locacoes": ["?inicio=2025-01-01&fim=2025-12-31", "?inicio=2026-01-01&fim=2026-12-31&formato=csv"],
    "/relatorios/faturamento": ["?inicio=2026-01-01&fim=2026-12-31", "?inicio=2026-01-01&fim=2026-12-31&formato=csv"],
    "/relatorios/faturamento-equipamentos": ["?inicio=2026-01-01&fim=2026-12-31", "?inicio=2026-01-01&fim=2026-12-31&formato=csv"],
    "/manutencao/os": ["?status=aberta&tipo=corretiva&prioridade=alta"],
    "/manutencao/planos": ["?situacao=em_dia", "?situacao=vencida"],
}
EXTRAS_FIXOS = ["/login", "/login?erro=1", "/login?erro=bloqueado&espera=30", "/clientes/99999999", "/clientes/abc", "/locacoes/99999999", "/equipamentos/99999999/editar",
                "/calculadora?locacao_id=99999999", "/rota-que-nao-existe", "/clientes?pagina=abc", "/locacoes?pagina=99999"]


def _ids(amb, consulta, *args):
    return [tuple(r) for r in amb.sql(consulta, *args)]


def combinacoes_de_ids(amb, caminho, nomes):
    """Valores reais de ids para os parâmetros do caminho (até 3 combinações), escolhidos no banco de teste. [] se não souber resolver."""
    n = tuple(nomes)
    cli = [x[0] for x in _ids(amb, """SELECT id FROM clientes WHERE id IN (
        (SELECT MIN(id) FROM clientes), (SELECT MAX(id) FROM clientes), (SELECT cliente_id FROM locacoes GROUP BY cliente_id ORDER BY COUNT(*) DESC, cliente_id LIMIT 1),
        (SELECT id FROM clientes WHERE nome='AUD Cliente PF'), (SELECT MIN(id) FROM clientes WHERE restricao=1)) ORDER BY id""")]
    loc = [x[0] for x in _ids(amb, """SELECT id FROM locacoes WHERE id IN (
        (SELECT locacao_id FROM locacao_itens GROUP BY locacao_id ORDER BY COUNT(*) DESC, locacao_id LIMIT 1), (SELECT MIN(id) FROM locacoes WHERE origem='sistema'),
        (SELECT MAX(id) FROM locacoes WHERE origem='sistema'), (SELECT MIN(id) FROM locacoes WHERE origem='migrado' AND status_financeiro='nao_recebido')) ORDER BY id""")]
    if n == ("cliente_id",):
        return [{"cliente_id": c} for c in cli]
    if n == ("cliente_id", "telefone_id"):
        return [{"cliente_id": c, "telefone_id": t} for c, t in _ids(amb, "SELECT cliente_id, MIN(id) FROM cliente_telefones GROUP BY cliente_id ORDER BY cliente_id LIMIT 2")]
    if n == ("locacao_id",):
        return [{"locacao_id": x} for x in loc]
    if n == ("locacao_id", "relatorio_id"):
        return [{"locacao_id": a, "relatorio_id": b} for a, b in _ids(amb, "SELECT locacao_id, id FROM relatorios_devolucao ORDER BY id LIMIT 3")]
    if n == ("locacao_id", "renovacao_id"):
        return [{"locacao_id": a, "renovacao_id": b} for a, b in _ids(amb, "SELECT locacao_id, id FROM locacao_renovacoes ORDER BY id LIMIT 2")]
    if n == ("equip_id",):
        return [{"equip_id": e} for (e,) in _ids(amb, "SELECT id FROM equipamentos WHERE nome IN ('Roçadeira','Cavaletes') OR id=(SELECT MIN(id) FROM equipamentos) OR tipo_negocio='venda' GROUP BY id ORDER BY id LIMIT 4")]
    if n == ("equip_id", "unidade_id"):
        return [{"equip_id": a, "unidade_id": b} for a, b in _ids(amb, "SELECT equipamento_id, id FROM equipamento_unidades ORDER BY id LIMIT 3")]
    if n == ("unidade_id",):
        return [{"unidade_id": u} for (u,) in _ids(amb, "SELECT id FROM equipamento_unidades ORDER BY id LIMIT 3")]
    if n == ("fid",):
        return [{"fid": f} for (f,) in _ids(amb, "SELECT id FROM fornecedores ORDER BY id LIMIT 2")]
    if n == ("cid",):
        tabela = "contas_pagar" if "/pagar/" in caminho else "contas_receber"
        return [{"cid": c} for (c,) in _ids(amb, f"SELECT id FROM {tabela} ORDER BY id LIMIT 3")]
    if n == ("lancamento_id",):
        return [{"lancamento_id": m} for (m,) in _ids(amb, "SELECT id FROM movimentacoes ORDER BY id LIMIT 3")]
    if n == ("os_id",):
        return [{"os_id": o} for (o,) in _ids(amb, "SELECT id FROM manutencao_os ORDER BY id LIMIT 3")]
    if n == ("os_id", "custo_id"):
        return [{"os_id": a, "custo_id": b} for a, b in _ids(amb, "SELECT os_id, id FROM manutencao_custos ORDER BY id LIMIT 2")]
    if n == ("plano_id",):
        return [{"plano_id": p} for (p,) in _ids(amb, "SELECT id FROM manutencao_planos ORDER BY id LIMIT 3")]
    if n == ("pid",):
        return [{"pid": p} for (p,) in _ids(amb, "SELECT id FROM revisao_pendente ORDER BY id LIMIT 2")]
    if n == ("nome",):
        arqs = sorted((amb.pasta / "backups").glob("*.db"))
        return [{"nome": a.name} for a in arqs[:1]]
    return []


def capturar_telas(amb, saida, repeticoes=2):
    """Abre TODAS as telas de consulta (GET) com ids reais do banco de teste e variações de busca/filtro/ordem; guarda o HTML normalizado e o tempo."""
    saida = Path(saida)
    pasta = saida / "telas"
    pasta.mkdir(parents=True, exist_ok=True)
    app = amb.main.app
    alvos, sem_id = [], []
    for r in rotas_planas(app):
        if not hasattr(r, "methods") or "GET" not in r.methods or r.path in ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc") or r.path.startswith("/static") or r.path == "/login":
            continue
        nomes = re.findall(r"\{(\w+)\}", r.path)
        try:
            params = [p for p in inspect.signature(r.endpoint).parameters if p not in nomes and p != "request"]
        except (TypeError, ValueError):
            params = []
        combos = [{}] if not nomes else combinacoes_de_ids(amb, r.path, nomes)
        if not combos:
            sem_id.append(r.path)
            continue
        for combo in combos:
            base = r.path.format(**combo)
            alvos.append(base)
            for p in params:
                for v in AMOSTRAS.get(p, []):
                    alvos.append(f"{base}?{p}={v}")
    for rota, extras in EXTRAS_POR_ROTA.items():
        alvos += [rota + e for e in extras]
    alvos += EXTRAS_FIXOS
    # variações que dependem dos dados da semente (se ela existir): editar contrato, devolução simulada, OS com equipamento escolhido
    k1 = amb.um("SELECT id FROM locacoes WHERE numero_contrato='AUD-K1'")
    aud = amb.um("SELECT id FROM clientes WHERE nome='AUD Cliente PF'")
    if k1:
        item = amb.um("SELECT id FROM locacao_itens WHERE locacao_id=? ORDER BY id LIMIT 1", k1)
        alvos += [f"/locacoes/{k1}/renovar/previa?periodo={p}&vezes={n}" for p, n in (("diaria", 1), ("semana", 1), ("quinzena", 2), ("mes", 1), ("mes", 3))]
        alvos += [f"/calculadora?locacao_id={k1}", f"/calculadora?cliente_id={aud}",
                  f"/locacoes/{k1}/relatorio/simular?tipo=devolucao_parcial&data_hora=2026-09-25T10:00&locacao_item_id={item}&quantidade=3&periodo=",
                  f"/locacoes/{k1}/relatorio/simular?tipo=remessa&data_hora=2026-09-25T10:00&locacao_item_id={item}&quantidade=2&periodo=semana"]
    bet = amb.id_do_equipamento("Roçadeira")
    if bet:
        un = amb.um("SELECT id FROM equipamento_unidades WHERE equipamento_id=? ORDER BY id LIMIT 1", bet)
        alvos += [f"/manutencao/os/nova?equipamento_id={bet}&unidade_id={un}&tipo=preventiva", f"/manutencao/planos/novo?equipamento_id={bet}&unidade_id={un}"]
    alvos = sorted(set(alvos))
    indice, tempos = {}, {}
    for url in alvos:
        r = None
        ms = []
        for _ in range(repeticoes):
            r = amb.pedido("GET", url)
            ms.append(r.ms)
        chave = normalizar(url)                 # o endereço de um backup tem a data e a hora no nome: a chave não pode variar
        corpo = normalizar(r.texto) if r.status != 0 else ""
        if "/baixar" in url:
            corpo = f"<arquivo binário de {len(r.corpo) // 1024} KB>"        # o backup muda a cada abertura: só conta que o download sai
        ctype = (r.headers.get("content-type") or "").split(";")[0]
        arq = f"{slug(chave)}.{'csv' if 'csv' in ctype else ('json' if 'json' in ctype else ('html' if 'html' in ctype else 'txt'))}"
        if r.status == 200:
            (pasta / arq).write_text(corpo, encoding="utf-8")
        indice[chave] = {"status": r.status, "tipo": ctype, "local": normalizar(r.local), "arquivo": arq if r.status == 200 else None, "bytes": len(corpo.encode("utf-8")),
                       "sha": hashlib.sha256(corpo.encode("utf-8")).hexdigest()[:16], "disposicao": normalizar(r.headers.get("content-disposition", ""))}
        tempos[chave] = round(min(ms[1:] or ms), 1)
    (saida / "telas.json").write_text(json.dumps({"total": len(indice), "sem_resolver_de_ids": sem_id, "telas": indice}, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (saida / "tempos.json").write_text(json.dumps(tempos, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    # arquivos estáticos (CSS, JS, fontes, imagens) lidos do disco do código
    estaticos = {}
    for p in sorted((amb.codigo / "app" / "static").rglob("*")):
        if p.is_file():
            dados = p.read_bytes()
            if p.suffix.lower() in (".css", ".js", ".txt", ".html", ".svg", ".json", ".md"):
                dados = dados.replace(bytes([13, 10]), bytes([10]))        # fim de linha do Windows (CRLF) x do Git (LF) não é mudança
            estaticos[p.relative_to(amb.codigo).as_posix()] = hashlib.sha256(dados).hexdigest()[:16]
    (saida / "estaticos.json").write_text(json.dumps(estaticos, indent=1, sort_keys=True), encoding="utf-8")
    return len(indice), sem_id


# ------------------------------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo", required=True)
    ap.add_argument("--modo", required=True, choices=["rotas", "nomes", "telas", "semear", "cobranca"])
    ap.add_argument("--banco")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--cenarios", type=int, default=700)
    ap.add_argument("--semente", type=int, default=20261005)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    amb = Ambiente(a.codigo, a.banco)
    try:
        saida = Path(a.saida)
        if a.modo == "rotas":
            saida.parent.mkdir(parents=True, exist_ok=True)
            saida.write_text(json.dumps(capturar_rotas(amb), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            print("rotas:", len(json.loads(saida.read_text(encoding="utf-8"))["rotas"]))
        elif a.modo == "nomes":
            saida.parent.mkdir(parents=True, exist_ok=True)
            d = capturar_nomes(amb)
            saida.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            print("módulos:", len(d), "| nomes:", sum(len(v) for v in d.values()))
        elif a.modo == "telas":
            n, sem_id = capturar_telas(amb, saida)
            print("telas:", n, "| rotas sem como resolver os ids:", sem_id)
        elif a.modo == "semear":
            from semear import semear
            falhas = semear(amb)
            if falhas:
                print("A semente teve falhas:\n  " + "\n  ".join(falhas))
                sys.exit(2)
            amb.salvar_banco_em(saida)
            print("semente salva:", saida, f"({saida.stat().st_size // 1024} KB)")
        else:
            from cobranca import resumo, rodar_cenarios
            amb.congelar()
            regs = rodar_cenarios(amb, a.cenarios, a.semente)
            saida.mkdir(parents=True, exist_ok=True)
            with open(saida / "cobranca.jsonl", "w", encoding="utf-8") as f:
                for r in regs:
                    f.write(json.dumps(r, ensure_ascii=False, sort_keys=True, default=str) + "\n")
            (saida / "cobranca_resumo.json").write_text(json.dumps(resumo(regs), ensure_ascii=False, indent=1), encoding="utf-8")
            print("cobrança:", resumo(regs))
    finally:
        amb.parar()


if __name__ == "__main__":
    main()
