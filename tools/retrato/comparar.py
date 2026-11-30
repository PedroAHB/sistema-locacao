"""Compara dois retratos (o "antes" e o "depois" de uma mudança) e diz, em português simples, o que mudou.

    python tools/retrato/comparar.py PASTA_ANTES PASTA_DEPOIS [--ignorar-telas REGEX ...] [--esperar-nome REGEX ...] [--ignorar-estaticos REGEX ...] [--ignorar-trecho REGEX ...]

Sai com código 0 quando NADA que importa mudou (rotas, nomes públicos, HTML das telas, arquivos estáticos, cobrança) e com código 1 quando algo mudou.
Mudança que VOCÊ quis (ex.: uma tela nova ou um texto trocado) aparece como diferença: confira que é só ela e, se for, passe `--ignorar-telas` para a tela
prevista (e `--esperar-nome` / `--ignorar-estaticos` para um nome público ou um arquivo estático que você quis tirar ou mudar; o que bate
vira “esperado” e não conta como diferença). Tempos mais lentos e testes a menos são avisos (não derrubam o código de saída)."""
import argparse
import difflib
import json
import re
import sys
from pathlib import Path


def _ler(p, padrao=None):
    p = Path(p)
    if not p.exists():
        return padrao
    return json.loads(p.read_text(encoding="utf-8"))


class Relatorio:
    def __init__(self):
        self.erros, self.avisos, self.infos = [], [], []

    def erro(self, t):
        self.erros.append(t)

    def aviso(self, t):
        self.avisos.append(t)

    def info(self, t):
        self.infos.append(t)


def _qualname(funcao):
    return funcao.rsplit(".", 1)[-1]


def comparar_rotas(a, b, rel, esperar=()):
    ra, rb = _ler(a / "rotas.json"), _ler(b / "rotas.json")
    if ra is None or rb is None:
        rel.aviso("rotas.json ausente em um dos retratos: rotas não comparadas")
        return
    ka = {(r["caminho"], tuple(r["metodos"])): r for r in ra["rotas"]}
    kb = {(r["caminho"], tuple(r["metodos"])): r for r in rb["rotas"]}
    for k in sorted(set(ka) - set(kb)):
        rel.erro(f"rota SUMIU: {','.join(k[1])} {k[0]}")
    for k in sorted(set(kb) - set(ka)):
        rel.info(f"rota nova: {','.join(k[1])} {k[0]}")
    for k in sorted(set(ka) & set(kb)):
        x, y = ka[k], kb[k]
        if x["assinatura"] != y["assinatura"]:
            rel.erro(f"rota {','.join(k[1])} {k[0]}: os campos que ela recebe mudaram\n      antes:  {x['assinatura'][:300]}\n      depois: {y['assinatura'][:300]}")
        if _qualname(x["funcao"]) != _qualname(y["funcao"]):
            rel.erro(f"rota {','.join(k[1])} {k[0]}: a função mudou de nome ({_qualname(x['funcao'])} -> {_qualname(y['funcao'])})")
        elif x["funcao"] != y["funcao"]:
            rel.info(f"rota {','.join(k[1])} {k[0]}: mudou de arquivo ({x['funcao']} -> {y['funcao']})")
    esperados = [re.compile(p) for p in esperar]

    def estrutura(chave, texto):
        """Middlewares e tratadores de erro: `--esperar-nome '^middlewares$'` (ou '^tratadores_de_erro$') diz que a mudança foi de propósito."""
        if any(p.search(chave) for p in esperados):
            rel.info("esperado — " + texto)
        else:
            rel.erro(texto)

    if ra["middlewares"] != rb["middlewares"]:
        estrutura("middlewares", f"a ordem ou a lista de middlewares mudou: {ra['middlewares']} -> {rb['middlewares']}")
    if ra["tratadores_de_erro"] != rb["tratadores_de_erro"]:
        estrutura("tratadores_de_erro", f"os tratadores de erro mudaram: {ra['tratadores_de_erro']} -> {rb['tratadores_de_erro']}")


def comparar_nomes(a, b, rel, esperar=()):
    na, nb = _ler(a / "nomes.json"), _ler(b / "nomes.json")
    if na is None or nb is None:
        rel.aviso("nomes.json ausente em um dos retratos: nomes públicos não comparados")
        return
    esperados = [re.compile(p) for p in esperar]

    def diferenca(chave, texto):
        """Uma diferença de nome público; se você disse que era esperada (--esperar-nome), vira só uma anotação."""
        if any(p.search(chave) for p in esperados):
            rel.info("esperado — " + texto.splitlines()[0])
        else:
            rel.erro(texto)

    for mod, nomes in na.items():
        if mod not in nb:
            rel.erro(f"módulo SUMIU: {mod}")
            continue
        for nome, d in nomes.items():
            if nome == "__erro_de_importacao__":
                continue
            novo = nb[mod].get(nome)
            if novo is None:
                if d.get("origem") == "app" or d.get("tipo") in ("função", "classe", "valor"):
                    if d.get("origem") == "externo" and d.get("tipo") == "módulo":
                        continue          # um "import re" que não é mais preciso não quebra ninguém
                    diferenca(f"{mod}.{nome}", f"{mod}.{nome} SUMIU ({d.get('tipo')})")
                continue
            if d.get("tipo") != novo.get("tipo"):
                diferenca(f"{mod}.{nome}", f"{mod}.{nome}: o tipo mudou ({d.get('tipo')} -> {novo.get('tipo')})")
            elif d.get("tipo") == "função" and d.get("assinatura") != novo.get("assinatura"):
                diferenca(f"{mod}.{nome}", f"{mod}.{nome}: a assinatura mudou\n      antes:  {d.get('assinatura')}\n      depois: {novo.get('assinatura')}")
            elif d.get("tipo") == "classe" and d.get("metodos") != novo.get("metodos"):
                diferenca(f"{mod}.{nome}", f"{mod}.{nome}: os métodos da classe mudaram")
            elif d.get("tipo") == "valor" and d.get("origem") == "app" and d.get("valor") != novo.get("valor"):
                diferenca(f"{mod}.{nome}", f"{mod}.{nome}: o valor da constante mudou\n      antes:  {d.get('valor')}\n      depois: {novo.get('valor')}")
    for mod in nb:
        if mod not in na:
            rel.info(f"módulo novo: {mod} ({len(nb[mod])} nomes)")
        else:
            novos = [n for n in nb[mod] if n not in na[mod] and nb[mod][n].get("origem") == "app" and nb[mod][n].get("tipo") != "módulo"]
            if novos:
                rel.info(f"{mod}: {len(novos)} nome(s) novo(s): {', '.join(novos[:8])}{'…' if len(novos) > 8 else ''}")


def comparar_telas(a, b, rel, ignorar, pasta_diferencas, trechos=()):
    """`trechos`: expressões regulares de um pedaço de HTML que você quis mudar em MUITAS telas (um link novo no menu, por exemplo). Ele é tirado das duas
    versões antes de comparar (também do endereço para onde a tela redireciona): a tela que só difere nele conta como esperada; qualquer outra diferença na mesma tela
    continua sendo diferença."""
    ta, tb = _ler(a / "telas.json"), _ler(b / "telas.json")
    if ta is None or tb is None:
        rel.aviso(f"telas.json ausente em {a.name} ou {b.name}: telas não comparadas")
        return 0, 0
    padroes = [re.compile(p) for p in ignorar]
    sem_trecho = [re.compile(p) for p in trechos]

    def limpar(texto):
        for p in sem_trecho:
            texto = p.sub("", texto)
        return texto

    esperadas = 0
    comparadas = diferentes = 0
    pasta_diferencas.mkdir(parents=True, exist_ok=True)
    for url, x in sorted(ta["telas"].items()):
        if any(p.search(url) for p in padroes):
            continue
        y = tb["telas"].get(url)
        if y is None:
            rel.erro(f"tela SUMIU: {url}")
            continue
        comparadas += 1
        if (x["status"], limpar(x["local"]), x["tipo"], x["disposicao"]) != (y["status"], limpar(y["local"]), y["tipo"], y["disposicao"]):
            diferentes += 1
            rel.erro(f"tela {url}: a resposta mudou\n      antes:  {x['status']} {x['local'][:90]} {x['tipo']}\n      depois: {y['status']} {y['local'][:90]} {y['tipo']}")
        elif x["local"] != y["local"] and x["sha"] == y["sha"]:      # o redirecionamento só difere no trecho previsto (o texto da página, quando há, é o mesmo)
            esperadas += 1
        elif x["sha"] != y["sha"]:
            fa, fb = a / "telas" / x["arquivo"], b / "telas" / y["arquivo"]
            ta_, tb_ = (fa.read_text(encoding="utf-8") if fa.exists() else ""), (fb.read_text(encoding="utf-8") if fb.exists() else "")
            if sem_trecho and limpar(ta_) == limpar(tb_) and ta_ != tb_:
                esperadas += 1
                continue
            diferentes += 1
            la, lb = limpar(ta_).splitlines(), limpar(tb_).splitlines()
            dif = list(difflib.unified_diff(la, lb, "antes", "depois", lineterm="", n=1))
            (pasta_diferencas / (x["arquivo"] + ".diff")).write_text("\n".join(dif), encoding="utf-8")
            trecho = [l for l in dif if l[:1] in "+-" and l[:3] not in ("+++", "---")][:6]
            rel.erro(f"tela {url}: o HTML mudou ({len(dif)} linhas de diferença; completo em diferencas/{x['arquivo']}.diff)\n" + "\n".join("      " + l[:200] for l in trecho))
    for url in tb["telas"]:
        if url not in ta["telas"] and not any(p.search(url) for p in padroes):
            rel.info(f"tela nova: {url}")
    if esperadas:
        rel.info(f"esperado — {esperadas} tela(s) de '{a.name}' só diferem no trecho previsto (--ignorar-trecho)")
    return comparadas, diferentes


def comparar_estaticos(a, b, rel, ignorar=()):
    ea, eb = _ler(a / "estaticos.json"), _ler(b / "estaticos.json")
    if ea is None or eb is None:
        return
    padroes = [re.compile(p) for p in ignorar]
    for k in sorted(set(ea) | set(eb)):
        esperado = any(p.search(k) for p in padroes)
        marca = "esperado — " if esperado else ""
        if k not in eb:
            (rel.info if esperado else rel.erro)(marca + f"arquivo estático SUMIU: {k}")
        elif k not in ea:
            rel.info(f"arquivo estático novo: {k}")
        elif ea[k] != eb[k]:
            (rel.info if esperado else rel.erro)(marca + f"arquivo estático mudou: {k}")


def comparar_cobranca(a, b, rel):
    pa, pb = a / "cobranca" / "cobranca.jsonl", b / "cobranca" / "cobranca.jsonl"
    if not pa.exists() or not pb.exists():
        rel.aviso("cobrança não comparada (falta em um dos retratos)")
        return None
    la = [json.loads(x) for x in pa.read_text(encoding="utf-8").splitlines() if x.strip()]
    lb = [json.loads(x) for x in pb.read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(la) != len(lb):
        rel.erro(f"cobrança: {len(la)} cenários no antes e {len(lb)} no depois (rode os dois com o mesmo --cenarios)")
    dif = 0
    for x, y in zip(la, lb):
        if x != y:
            dif += 1
            if dif <= 5:
                campos = [k for k in sorted(set(x) | set(y)) if x.get(k) != y.get(k)]
                detalhe = ""
                if "banco" in campos and isinstance(x.get("banco"), dict) and isinstance(y.get("banco"), dict):
                    detalhe = " (no banco: " + ", ".join(k for k in sorted(set(x["banco"]) | set(y["banco"])) if x["banco"].get(k) != y["banco"].get(k)) + ")"
                rel.erro(f"cobrança, cenário {x.get('cenario')} ({x.get('numero')}): mudou em {campos}{detalhe}")
    if dif > 5:
        rel.erro(f"cobrança: mais {dif - 5} cenários diferentes (de {len(la)})")
    divergem = sum(1 for r in lb if r.get("problemas"))
    if divergem:
        rel.erro(f"cobrança: {divergem} cenário(s) do DEPOIS divergem do modelo independente")
    return len(la), dif


def comparar_suite(a, b, rel):
    sa, sb = _ler(a / "suite.json"), _ler(b / "suite.json")
    if sa is None or sb is None:
        return
    if sb.get("falhas") or sb.get("erros"):
        rel.erro(f"suíte do DEPOIS com falhas: {sb.get('falhas')} falha(s), {sb.get('erros')} erro(s)")
    if sb.get("testes", 0) < sa.get("testes", 0):
        rel.aviso(f"menos testes no depois ({sb.get('testes')}) do que no antes ({sa.get('testes')})")
    if sa.get("cobertura") and sb.get("cobertura") and sb["cobertura"] < sa["cobertura"] - 0.5:
        rel.aviso(f"a cobertura caiu de {sa['cobertura']}% para {sb['cobertura']}%")


def comparar_tempos(a, b, rel):
    for nome in ("real", "semente"):
        ta, tb = _ler(a / nome / "tempos.json"), _ler(b / nome / "tempos.json")
        if not ta or not tb:
            continue
        lentos = [(u, ta[u], tb[u]) for u in ta if u in tb and ta[u] >= 20 and tb[u] > 2 * ta[u] and tb[u] - ta[u] > 100]
        for u, x, y in lentos[:6]:
            rel.aviso(f"tela mais lenta ({nome}): {u} {x:.0f} ms -> {y:.0f} ms")


def comparar(antes, depois, ignorar=(), esperar_nomes=(), ignorar_estaticos=(), ignorar_trechos=()):
    a, b = Path(antes), Path(depois)
    rel = Relatorio()
    ma, mb = _ler(a / "meta.json", {}), _ler(b / "meta.json", {})
    if ma.get("data") and mb.get("data") and ma["data"] != mb["data"]:
        rel.aviso(f"os dois retratos são de DIAS diferentes ({ma['data']} e {mb['data']}): telas que dependem de “hoje” podem diferir sem ter mudado nada")
    resumo = {"antes": ma.get("codigo_commit"), "depois": mb.get("codigo_commit")}
    comparar_rotas(a, b, rel, esperar_nomes)
    comparar_nomes(a, b, rel, esperar_nomes)
    tot = {}
    for nome in ("real", "semente"):
        if (a / nome / "telas.json").exists() or (b / nome / "telas.json").exists():
            tot[nome] = comparar_telas(a / nome, b / nome, rel, ignorar, b / "diferencas" / nome, ignorar_trechos)
    comparar_estaticos(a / "real", b / "real", rel, ignorar_estaticos) if (a / "real" / "estaticos.json").exists() else comparar_estaticos(a / "semente", b / "semente", rel, ignorar_estaticos)
    cob = comparar_cobranca(a, b, rel)
    comparar_suite(a, b, rel)
    comparar_tempos(a, b, rel)
    resumo.update({"telas_comparadas": tot, "cobranca_cenarios": cob})
    return rel, resumo


def imprimir(rel, resumo):
    linhas = []
    linhas.append(f"Retrato ANTES: {resumo.get('antes')}   DEPOIS: {resumo.get('depois')}")
    for nome, (n, d) in (resumo.get("telas_comparadas") or {}).items():
        linhas.append(f"  telas ({nome}): {n} comparadas, {d} diferentes")
    if resumo.get("cobranca_cenarios"):
        n, d = resumo["cobranca_cenarios"]
        linhas.append(f"  cobrança: {n} cenários comparados, {d} diferentes")
    if rel.erros:
        linhas.append(f"\nDIFERENÇAS ({len(rel.erros)}) — algo que importa mudou:")
        linhas += ["  ✗ " + e for e in rel.erros]
    if rel.avisos:
        linhas.append(f"\nAVISOS ({len(rel.avisos)}):")
        linhas += ["  ! " + e for e in rel.avisos]
    if rel.infos:
        linhas.append(f"\nNOVIDADES ({len(rel.infos)}) — não contam como diferença:")
        linhas += ["  + " + e for e in rel.infos[:60]]
    linhas.append("\n" + ("RESULTADO: IGUAL — nada que importa mudou." if not rel.erros else "RESULTADO: DIFERENTE."))
    return "\n".join(linhas)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("antes")
    ap.add_argument("depois")
    ap.add_argument("--ignorar-telas", action="append", default=[], help="expressão regular de endereços que podem mudar (uma tela que você quis mudar)")
    ap.add_argument("--esperar-nome", action="append", default=[], help="expressão regular de 'modulo.nome' que você quis tirar ou mudar")
    ap.add_argument("--ignorar-estaticos", action="append", default=[], help="expressão regular de arquivos estáticos que você quis mudar")
    ap.add_argument("--ignorar-trecho", action="append", default=[], help="expressão regular de um pedaço de HTML que você quis mudar em muitas telas (ex.: um link novo no menu)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    rel, resumo = comparar(a.antes, a.depois, a.ignorar_telas, a.esperar_nome, a.ignorar_estaticos, a.ignorar_trecho)
    texto = imprimir(rel, resumo)
    print(texto)
    (Path(a.depois) / "comparacao.txt").write_text(texto, encoding="utf-8")
    sys.exit(1 if rel.erros else 0)


if __name__ == "__main__":
    main()
