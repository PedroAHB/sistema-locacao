"""Roteiro de requisições MALFORMADAS contra todas as rotas, para provar que uma troca de biblioteca (FastAPI, Starlette, Uvicorn...) não mudou o que o sistema responde.

Manda, para cada rota, endereços com ids estranhos (texto, número gigante, vazio), consultas com valores estranhos (nulo, texto enorme, parâmetro repetido, porcentagem inválida), formulários com
campo faltando, com tipo errado, repetido, em multipart, em JSON e sem tipo de conteúdo, e ainda métodos que não existem, endereços perigosos, arquivos estáticos (cabeçalhos condicionais e faixa)
e a tela de entrada sem sessão. Tudo sobre um banco de TESTE com a semente do retrato (nunca o banco da empresa), e o resultado de cada requisição (status, tipo, redirecionamento,
corpo dos erros, assinatura do HTML) vai para um arquivo. Rode o MESMO roteiro em dois ambientes e compare:

    python tools/retrato/fuzz.py --codigo . --saida antigo.json          (com o python do ambiente antigo)
    python tools/retrato/fuzz.py --codigo . --saida novo.json            (com o python do ambiente novo)
    python tools/retrato/fuzz.py --comparar antigo.json novo.json        (sai com 0 se são iguais, 1 se não)

Em 06/10/2026 (fastapi 0.133 → 0.142, starlette 1.0 → 1.7, uvicorn 0.34 → 0.54) foram 4.338 requisições, todas iguais."""
import argparse
import hashlib
import http.client
import inspect
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlencode

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

VALORES = ["", "abc", "0", "1", "-1", "99999999999999999999", "1e309", "nan", "inf", "x" * 3000, "\x00", "é🙂", "<b>&amp;</b>", "2026-02-30", "2026-10-06T10:00", " 5 ", "1,5", "--"]
IDS = ["1", "2", "0", "-1", "abc", "99999999999999999999", "é", "1.5"]
DATAS = [
    (re.compile(r"\d{2}/\d{2}/\d{4}(?: às| )? ?\d{2}:\d{2}"), "DATA_HORA"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?"), "DATA_HORA"),
    (re.compile(r"\d{8}_\d{6}"), "DATA_HORA"),
]


def urlenc(pares):
    return urlencode(pares, doseq=True, errors="replace").encode("utf-8")


def multipart(pares):
    limite = "----fuzz"
    partes = [f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in pares]
    return ("".join(partes) + f"--{limite}--\r\n").encode("utf-8", "replace"), f"multipart/form-data; boundary={limite}"


def campos_de(endpoint):
    """(nome, tipo) de cada parâmetro de formulário/arquivo/consulta que a função da rota declara."""
    achados = []
    try:
        params = inspect.signature(endpoint).parameters
    except (TypeError, ValueError):
        return achados
    for nome, p in params.items():
        classe = type(p.default).__name__
        if classe in ("Form", "File", "Query"):
            achados.append((nome, classe))
        elif nome != "request" and p.default is not inspect.Parameter.empty and classe in ("str", "int", "float", "bool", "NoneType", "list"):
            achados.append((nome, "Query"))
    return achados


def rodar(codigo, saida):
    import ajuda
    from ajuda import Ambiente, rotas_planas
    from capturar import normalizar
    from semear import semear

    amb = Ambiente(codigo)
    falhas = semear(amb)
    if falhas:
        raise SystemExit("a semente falhou: " + "; ".join(falhas))
    app = amb.main.app
    sorteio = random.Random(20261006)

    def limpo(texto):
        texto = normalizar(texto)
        texto = re.sub(r"retrato_PASTA(?:[\\/]+retrato_PASTA)+", "retrato_PASTA", texto)       # a pasta dos dados de teste fica dentro da pasta temporária própria deste processo
        for rx, sub in DATAS:
            texto = rx.sub(sub, texto)
        return texto

    def pedir(metodo, caminho, corpo=None, tipo=None, cookie=True, extra=None):
        conn = http.client.HTTPConnection("127.0.0.1", amb.porta, timeout=60)
        try:
            h = {"Cookie": f"{ajuda.COOKIE}={ajuda.TOKEN}"} if cookie else {}
            if tipo:
                h["Content-Type"] = tipo
            h.update(extra or {})
            conn.request(metodo, caminho, body=corpo, headers=h)
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        except Exception as e:  # noqa: BLE001  (uma falha de conexão também é um resultado que tem de ser igual)
            return 0, {}, repr(e)[:80].encode()
        finally:
            conn.close()

    def resumo(status, cab, dados):
        texto = dados.decode("utf-8", "replace")
        tipo = cab.get("content-type", "")
        if tipo.startswith("application/json") or status >= 400 or tipo.startswith("text/plain"):
            corpo = limpo(texto)[:400]            # erros e JSON: o texto inteiro importa
        elif tipo.startswith("text/html"):
            corpo = "html:" + hashlib.sha1(limpo(texto).encode()).hexdigest()[:10]
        else:
            corpo = f"{tipo}:{len(dados) // 1000}k"
        return [status, tipo.split(";")[0], limpo(cab.get("location", "")), cab.get("allow", ""), cab.get("cache-control", ""), corpo]

    resultado, n = {}, 0
    for r in sorted(rotas_planas(app), key=lambda x: (x.path, sorted(x.methods))):
        if r.path == "/logout" or r.path.startswith("/static"):
            continue
        nomes = re.findall(r"\{(\w+)\}", r.path)
        campos = campos_de(r.endpoint)
        form = [nome for nome, c in campos if c in ("Form", "File")]
        consulta = [nome for nome, c in campos if c == "Query" and nome not in nomes]
        for metodo in sorted(m for m in r.methods if m in ("GET", "POST")):
            for ident in (IDS if metodo == "GET" else IDS[:1] + IDS[4:6]):
                caminho = r.path
                for nome in nomes:
                    caminho = caminho.replace("{" + nome + "}", quote(ident))
                variacoes = []
                if metodo == "GET":
                    variacoes.append(("", None, None))
                    for c in consulta[:4]:
                        for v in sorted(sorteio.sample(VALORES, 5)):
                            variacoes.append((f"?{c}={quote(v)}", None, None))
                    variacoes += [("?a=1&a=2&a=3", None, None), ("?x=%zz", None, None), ("?q=" + "z" * 3000, None, None), ("?q=%00&ord=zzz&dir=zzz", None, None)]
                else:
                    if form:
                        for v in ("", "abc", "1", "-1", "99999999999999999999", "x" * 2000):
                            variacoes.append(("", urlenc([(c, v) for c in form]), "application/x-www-form-urlencoded"))
                        for c in form[:6]:
                            for v in sorted(sorteio.sample(VALORES, 3)):
                                variacoes.append(("", urlenc([(k, (v if k == c else "1")) for k in form]), "application/x-www-form-urlencoded"))
                        variacoes.append(("", urlenc([(c, v) for c in form for v in ("1", "2")]), "application/x-www-form-urlencoded"))   # chave repetida
                        corpo, tipo = multipart([(c, "1") for c in form])
                        variacoes.append(("", corpo, tipo))
                    variacoes += [("", b"", "application/x-www-form-urlencoded"), ("", b"", None), ("", b'{"a": 1}', "application/json"), ("", b"texto solto", "text/plain"),
                                  ("", b"%zz=1&&==", "application/x-www-form-urlencoded")]
                for sufixo, corpo, tipo in variacoes:
                    n += 1
                    resultado[f"{metodo} {caminho}{sufixo}#{n}"] = resumo(*pedir(metodo, caminho + sufixo, corpo, tipo))
                if not nomes:
                    break

    extras = [("HEAD", "/saude"), ("OPTIONS", "/saude"), ("PUT", "/clientes"), ("DELETE", "/clientes/1"), ("GET", "/nao-existe"), ("GET", "//"), ("GET", "/clientes//1"), ("GET", "/clientes/1/"),
              ("GET", "/clientes/"), ("GET", "/%2e%2e/%2e%2e/etc/passwd"), ("GET", "/static/../app/main.py"), ("GET", "/static/css/style.css"), ("GET", "/static/js/base.js"),
              ("GET", "/static/nao.js"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/favicon.ico"), ("GET", "/" + "a" * 5000), ("GET", "/saude?x=" + "b" * 9000)]
    for metodo, caminho in extras:
        for cookie in (True, False):
            resultado[f"{metodo} {caminho[:60]} cookie={cookie}"] = resumo(*pedir(metodo, caminho, cookie=cookie))
    st, cab, _ = pedir("GET", "/static/js/base.js")
    etag, mod = cab.get("etag"), cab.get("last-modified")
    resultado["estatico:cabecalhos"] = [bool(etag), bool(mod), cab.get("content-type"), cab.get("cache-control"), cab.get("accept-ranges")]
    if etag:
        resultado["estatico:304-etag"] = resumo(*pedir("GET", "/static/js/base.js", extra={"If-None-Match": etag}))
    if mod:
        resultado["estatico:304-data"] = resumo(*pedir("GET", "/static/js/base.js", extra={"If-Modified-Since": mod}))
    resultado["estatico:faixa"] = resumo(*pedir("GET", "/static/js/base.js", extra={"Range": "bytes=0-99"}))
    resultado["login:sem-corpo"] = resumo(*pedir("POST", "/login", b"", "application/x-www-form-urlencoded", cookie=False))
    resultado["login:senha-errada"] = resumo(*pedir("POST", "/login", urlenc([("nome_usuario", "admin"), ("senha", "errada-so-de-teste")]), "application/x-www-form-urlencoded", cookie=False))
    resultado["login:json"] = resumo(*pedir("POST", "/login", b'{"nome_usuario": "x"}', "application/json", cookie=False))
    resultado["upload:multipart-sem-arquivo"] = resumo(*pedir("POST", "/config/importar", *multipart([("confirmar", "1")])))
    Path(saida).write_text(json.dumps(resultado, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    print(len(resultado), "requisições")
    amb.parar()


def comparar(a, b):
    """Devolve a lista de diferenças entre dois arquivos de resultado (vazia = iguais)."""
    ra, rb = json.loads(Path(a).read_text(encoding="utf-8")), json.loads(Path(b).read_text(encoding="utf-8"))
    dif = [f"só em {Path(a).name}: {k}" for k in sorted(set(ra) - set(rb))] + [f"só em {Path(b).name}: {k}" for k in sorted(set(rb) - set(ra))]
    dif += [f"{k}\n      antes:  {str(ra[k])[:200]}\n      depois: {str(rb[k])[:200]}" for k in sorted(set(ra) & set(rb)) if ra[k] != rb[k]]
    return dif


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo", default=".")
    ap.add_argument("--saida")
    ap.add_argument("--comparar", nargs=2, metavar=("ANTES", "DEPOIS"))
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.comparar:
        dif = comparar(*a.comparar)
        print(f"{len(dif)} diferença(s)")
        for d in dif[:40]:
            print("  ✗", d)
        sys.exit(1 if dif else 0)
    if not a.saida:
        raise SystemExit("Diga --saida ARQUIVO.json (ou --comparar ANTES DEPOIS).")
    if not os.environ.get("FUZZ_FILHO"):
        # o sistema de teste cria uma pasta temporária com a CÓPIA do banco e, no Windows, o próprio processo não consegue apagá-la (um log ainda aberto a segura):
        # roda de verdade num processo filho, com uma pasta temporária só dele, e apaga essa pasta depois que ele terminou
        from ajuda import apagar_pasta
        pasta = tempfile.mkdtemp(prefix="retrato_fuzz_")
        try:
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
                               env={**os.environ, "TEMP": pasta, "TMP": pasta, "TMPDIR": pasta, "FUZZ_FILHO": "1"})
        finally:
            apagar_pasta(pasta)
        sys.exit(r.returncode)
    sys.path.insert(0, str(Path(a.codigo).resolve()))
    rodar(Path(a.codigo).resolve(), a.saida)


if __name__ == "__main__":
    main()
