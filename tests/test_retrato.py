"""A ferramenta de RETRATO (tools/retrato): compara dois retratos e acha o que mudou; e, rodando de verdade sobre o sistema, dá o MESMO retrato duas vezes (sem
ruído) — sem isso, ela não prova nada numa refatoração. O retrato completo (banco real, 700 cenários) é feito à mão com tools/retrato/antes_depois.py."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FERRAMENTA = RAIZ / "tools" / "retrato"
sys.path.insert(0, str(FERRAMENTA))
import comparar  # noqa: E402


def escrever(pasta, nome, dado):
    p = Path(pasta) / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")


def retrato_de_mentira(pasta, rotas=None, nomes=None, telas=None, cobranca=None, meta=None):
    pasta = Path(pasta)
    escrever(pasta, "meta.json", meta or {"data": "2026-10-05", "codigo_commit": "abc"})
    escrever(pasta, "rotas.json", {"rotas": rotas if rotas is not None else [
        {"caminho": "/a", "metodos": ["GET"], "funcao": "app.routers.a.ver", "assinatura": "(request: Request, id: int)"}], "middlewares": ["M"], "tratadores_de_erro": ["404"]})
    escrever(pasta, "nomes.json", nomes if nomes is not None else {"app.utils": {
        "soma": {"tipo": "função", "origem": "app", "assinatura": "(a, b)"}, "LIMITE": {"tipo": "valor", "origem": "app", "valor": 5}}})
    t = telas if telas is not None else {"/a?id=1": "<html>um</html>"}
    indice = {}
    for url, html in t.items():
        arq = f"t{abs(hash(url)) % 10 ** 6}.html"
        (pasta / "semente" / "telas").mkdir(parents=True, exist_ok=True)
        (pasta / "semente" / "telas" / arq).write_text(html, encoding="utf-8")
        indice[url] = {"status": 200, "tipo": "text/html", "local": "", "arquivo": arq, "bytes": len(html), "sha": str(hash(html)), "disposicao": ""}
    escrever(pasta / "semente", "telas.json", {"total": len(indice), "sem_resolver_de_ids": [], "telas": indice})
    if cobranca is not None:
        (pasta / "cobranca").mkdir(parents=True, exist_ok=True)
        (pasta / "cobranca" / "cobranca.jsonl").write_text("\n".join(json.dumps(c, sort_keys=True) for c in cobranca), encoding="utf-8")


class RuidoQueNaoContaComoMudanca(unittest.TestCase):
    def test_a_versao_do_sistema_nao_conta_nem_no_saude_nem_na_configuracao(self):
        import capturar
        self.assertEqual(capturar.normalizar('{"ok":true,"sistema":"locacao","versao":"dab3e2a de 06/10/2026"}'), '{"ok":true,"sistema":"locacao","versao":"VERSAO"}')
        self.assertEqual(capturar.normalizar("<p>Versão do sistema: 67de616 de 06/10/2026</p>"), "<p>Versão do sistema: VERSAO</p>")
        self.assertEqual(capturar.normalizar('{"versao": "x"}'), '{"versao": "VERSAO"}')
        self.assertEqual(capturar.normalizar('{"ok":false}'), '{"ok":false}')               # o que não é versão fica como está

    def test_a_hora_do_servidor_da_rota_do_relogio_nao_conta(self):
        import capturar
        self.assertEqual(capturar.normalizar('{"agora":1792586070281,"tolerancia_minutos":10}'), '{"agora":HORA,"tolerancia_minutos":10}')
        self.assertEqual(capturar.normalizar('{"agora": 1792586081439, "tolerancia_minutos": 10}'), '{"agora": HORA, "tolerancia_minutos": 10}')
        self.assertEqual(capturar.normalizar('{"agora":5,"tolerancia_minutos":10}'), '{"agora":5,"tolerancia_minutos":10}')     # só o número de hora de verdade (13 dígitos) é ruído


class SegredosDaCopiaDeTeste(unittest.TestCase):
    def test_o_codigo_de_entrada_e_as_senhas_sao_novos_a_cada_uso(self):
        # a cópia fica aberta (só neste computador) enquanto o retrato roda: um código escrito no programa deixaria qualquer outro programa daqui entrar nela
        codigo = "import sys; sys.path.insert(0, sys.argv[1]); import ajuda; print(ajuda.TOKEN)"
        usos = [subprocess.run([sys.executable, "-c", codigo, str(FERRAMENTA)], capture_output=True, text=True, check=True).stdout.strip() for _ in range(2)]
        self.assertNotEqual(usos[0], usos[1])
        self.assertTrue(all(len(uso) >= 40 for uso in usos))
        self.assertNotRegex((FERRAMENTA / "ajuda.py").read_text(encoding="utf-8"), r'_SENHA_\w+"\] = "')


class ComparacaoDeRetratos(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.a, self.b = Path(self._tmp.name) / "antes", Path(self._tmp.name) / "depois"
        self.addCleanup(self._tmp.cleanup)

    def _comparar(self, **kw):
        rel, _ = comparar.comparar(self.a, self.b, **kw)
        return rel

    def test_retratos_iguais_nao_tem_diferenca(self):
        cob = [{"cenario": 0, "banco": {"contrato": {"valor_total": 10.0}}, "problemas": []}]
        retrato_de_mentira(self.a, cobranca=cob)
        retrato_de_mentira(self.b, cobranca=cob)
        rel = self._comparar()
        self.assertEqual(rel.erros, [])

    def test_rota_que_some_e_erro_e_rota_nova_e_novidade(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b, rotas=[{"caminho": "/b", "metodos": ["GET"], "funcao": "app.routers.b.x", "assinatura": "()"}])
        rel = self._comparar()
        self.assertTrue(any("rota SUMIU" in e and "/a" in e for e in rel.erros))
        self.assertTrue(any("rota nova" in i and "/b" in i for i in rel.infos))

    def test_funcao_que_so_muda_de_arquivo_nao_e_erro(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b, rotas=[{"caminho": "/a", "metodos": ["GET"], "funcao": "app.routers.novo_arquivo.ver", "assinatura": "(request: Request, id: int)"}])
        rel = self._comparar()
        self.assertEqual(rel.erros, [])
        self.assertTrue(any("mudou de arquivo" in i for i in rel.infos))

    def test_campo_novo_na_rota_e_erro(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b, rotas=[{"caminho": "/a", "metodos": ["GET"], "funcao": "app.routers.a.ver", "assinatura": "(request: Request, id: int, extra: str = '')"}])
        self.assertTrue(any("campos que ela recebe mudaram" in e for e in self._comparar().erros))

    def test_nome_publico_que_some_ou_muda_e_erro_e_nome_novo_nao(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b, nomes={"app.utils": {"soma": {"tipo": "função", "origem": "app", "assinatura": "(a, b, c)"}, "nova": {"tipo": "função", "origem": "app", "assinatura": "()"}}})
        erros = self._comparar().erros
        self.assertTrue(any("app.utils.soma: a assinatura mudou" in e for e in erros))
        self.assertTrue(any("app.utils.LIMITE SUMIU" in e for e in erros))
        self.assertFalse(any("nova" in e for e in erros))

    def test_html_diferente_e_erro_com_diferenca_gravada(self):
        retrato_de_mentira(self.a, telas={"/a?id=1": "<p>linha 1</p>\n<p>valor R$ 10,00</p>"})
        retrato_de_mentira(self.b, telas={"/a?id=1": "<p>linha 1</p>\n<p>valor R$ 10,01</p>"})
        rel = self._comparar()
        self.assertTrue(any("o HTML mudou" in e and "R$ 10,01" in e for e in rel.erros))
        self.assertTrue(list((self.b / "diferencas" / "semente").glob("*.diff")))

    def test_tela_prevista_pode_ser_ignorada_por_padrao(self):
        retrato_de_mentira(self.a, telas={"/a?id=1": "um", "/b": "x"})
        retrato_de_mentira(self.b, telas={"/a?id=1": "dois", "/b": "x"})
        self.assertTrue(self._comparar().erros)
        self.assertEqual(self._comparar(ignorar=[r"^/a\?"]).erros, [])

    def test_nome_que_voce_quis_tirar_vira_esperado(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b, nomes={"app.utils": {"soma": {"tipo": "função", "origem": "app", "assinatura": "(a)"}}})
        self.assertEqual(len(self._comparar().erros), 2)        # LIMITE sumiu e soma mudou de assinatura
        rel = self._comparar(esperar_nomes=[r"^app\.utils\.(LIMITE|soma)$"])
        self.assertEqual(rel.erros, [])
        self.assertEqual(sum(1 for i in rel.infos if i.startswith("esperado")), 2)

    def test_arquivo_estatico_que_voce_quis_mudar_vira_esperado(self):
        for pasta, h in ((self.a, "1"), (self.b, "2")):
            retrato_de_mentira(pasta)
            escrever(Path(pasta) / "real", "estaticos.json", {"app/static/css/style.css": h, "app/static/js/x.js": "9"})
        self.assertTrue(any("style.css" in e for e in self._comparar().erros))
        self.assertEqual(self._comparar(ignorar_estaticos=[r"style\.css$"]).erros, [])

    def test_middleware_novo_e_erro_ate_voce_dizer_que_era_esperado(self):
        retrato_de_mentira(self.a)
        retrato_de_mentira(self.b)
        escrever(self.b, "rotas.json", {"rotas": [{"caminho": "/a", "metodos": ["GET"], "funcao": "app.routers.a.ver", "assinatura": "(request: Request, id: int)"}],
                                         "middlewares": ["M", "N"], "tratadores_de_erro": ["404"]})
        self.assertTrue(any("middlewares mudou" in e for e in self._comparar().erros))
        rel = self._comparar(esperar_nomes=["^middlewares$"])
        self.assertEqual(rel.erros, [])
        self.assertTrue(any(i.startswith("esperado") and "middlewares" in i for i in rel.infos))

    def test_trecho_previsto_em_muitas_telas_vira_esperado_mas_so_ele(self):
        link = '<a href="/conta">Minha conta</a>'
        retrato_de_mentira(self.a, telas={"/a?id=1": "<p>um</p>", "/b": "<p>dois</p>", "/c": "<p>tres</p>"})
        retrato_de_mentira(self.b, telas={"/a?id=1": "<p>um</p>" + link, "/b": "<p>dois</p>" + link, "/c": "<p>TRES</p>" + link})
        self.assertEqual(len(self._comparar().erros), 3)                                          # sem dizer nada, as três telas diferem
        rel = self._comparar(ignorar_trechos=[r'<a href="/conta">Minha conta</a>'])
        self.assertEqual(len(rel.erros), 1)                                                       # a /c tem OUTRA mudança além do link: continua sendo diferença
        self.assertIn("/c", rel.erros[0])
        self.assertNotIn("Minha conta", rel.erros[0])                                             # e o diff mostra só o que importa
        self.assertTrue(any(i.startswith("esperado") and "2 tela(s)" in i for i in rel.infos))

    def test_trecho_previsto_nao_esconde_a_tela_que_sumiu_nem_a_resposta_que_mudou(self):
        retrato_de_mentira(self.a, telas={"/a?id=1": "<p>um</p>", "/b": "x"})
        retrato_de_mentira(self.b, telas={"/a?id=1": "<p>um</p>"})
        self.assertTrue(any("SUMIU" in e for e in self._comparar(ignorar_trechos=[".*"]).erros))

    def test_tela_que_some_e_erro(self):
        retrato_de_mentira(self.a, telas={"/a?id=1": "um", "/b": "x"})
        retrato_de_mentira(self.b, telas={"/a?id=1": "um"})
        self.assertTrue(any("tela SUMIU: /b" in e for e in self._comparar().erros))

    def test_cobranca_que_muda_um_centavo_e_erro(self):
        antes = [{"cenario": 0, "numero": "ORC-0", "banco": {"contrato": {"valor_total": 100.0}}, "problemas": []}]
        depois = [{"cenario": 0, "numero": "ORC-0", "banco": {"contrato": {"valor_total": 100.01}}, "problemas": []}]
        retrato_de_mentira(self.a, cobranca=antes)
        retrato_de_mentira(self.b, cobranca=depois)
        erros = self._comparar().erros
        self.assertTrue(any("cobrança, cenário 0" in e and "contrato" in e for e in erros))

    def test_cobranca_que_diverge_do_modelo_no_depois_e_erro(self):
        c = [{"cenario": 0, "banco": {}, "problemas": [{"relatorio": "R", "esperado": 1.0, "sistema": 2.0}]}]
        retrato_de_mentira(self.a, cobranca=c)
        retrato_de_mentira(self.b, cobranca=c)
        self.assertTrue(any("divergem do modelo" in e for e in self._comparar().erros))

    def test_suite_com_falha_e_erro_e_dias_diferentes_e_aviso(self):
        retrato_de_mentira(self.a, meta={"data": "2026-10-05", "codigo_commit": "a"})
        retrato_de_mentira(self.b, meta={"data": "2026-10-06", "codigo_commit": "b"})
        escrever(self.a, "suite.json", {"testes": 100, "falhas": 0, "erros": 0, "cobertura": 96.8})
        escrever(self.b, "suite.json", {"testes": 90, "falhas": 1, "erros": 0, "cobertura": 90.0})
        rel = self._comparar()
        self.assertTrue(any("suíte do DEPOIS com falhas" in e for e in rel.erros))
        self.assertTrue(any("DIAS diferentes" in a for a in rel.avisos))
        self.assertTrue(any("menos testes" in a for a in rel.avisos))
        self.assertTrue(any("cobertura caiu" in a for a in rel.avisos))


class ComparadorDoFuzz(unittest.TestCase):
    """tools/retrato/fuzz.py --comparar: acha diferença de resposta e requisição que só existe de um lado (o roteiro em si roda à mão, em dois ambientes)."""

    def test_acha_diferenca_chave_que_falta_e_aceita_iguais(self):
        import fuzz
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp)
            base = {"GET /a#1": [200, "text/html", "", "", "", "html:abc"], "GET /b#2": [303, "", "/x?msg=oi", "", "", ""]}
            escrever(tmp, "um.json", base)
            escrever(tmp, "igual.json", base)
            escrever(tmp, "dif.json", {"GET /a#1": [200, "text/html", "", "", "", "html:abc"], "GET /b#2": [303, "", "/x?msg=outra", "", "", ""], "GET /c#3": [404, "", "", "", "", ""]})
            self.assertEqual(fuzz.comparar(tmp / "um.json", tmp / "igual.json"), [])
            dif = fuzz.comparar(tmp / "um.json", tmp / "dif.json")
            self.assertEqual(len(dif), 2)
            self.assertTrue(any("GET /c#3" in d for d in dif) and any("msg=outra" in d for d in dif))


class RetratoDeVerdade(unittest.TestCase):
    """Roda a ferramenta inteira (num processo à parte, sobre um banco NOVO com a semente) e confere que ela enxerga o sistema e dá o mesmo retrato duas vezes."""

    @staticmethod
    def _pastas_temporarias_do_retrato():
        return {p.name for p in Path(tempfile.gettempdir()).glob("retrato_*") if p.is_dir()}

    def test_o_mesmo_codigo_da_o_mesmo_retrato(self):
        antes = self._pastas_temporarias_do_retrato()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp)
            comuns = [sys.executable, str(FERRAMENTA / "retratar.py"), "--codigo", str(RAIZ), "--sem-real", "--cenarios", "6", "--bancos", str(tmp / "bancos")]
            for nome in ("um", "dois"):
                r = subprocess.run([*comuns, "--saida", str(tmp / nome)], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(RAIZ), timeout=600)
                self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            rotas = json.loads((tmp / "um" / "rotas.json").read_text(encoding="utf-8"))["rotas"]
            self.assertGreater(len(rotas), 100)
            telas = json.loads((tmp / "um" / "semente" / "telas.json").read_text(encoding="utf-8"))
            self.assertGreater(telas["total"], 150)
            self.assertEqual(telas["sem_resolver_de_ids"], [])
            self.assertTrue(all(t["status"] in (200, 303, 307) for t in telas["telas"].values()), "alguma tela deu erro")
            resumo = json.loads((tmp / "um" / "cobranca" / "cobranca_resumo.json").read_text(encoding="utf-8"))
            self.assertEqual(resumo["cenarios"], 6)
            self.assertEqual(resumo["divergem_do_modelo"], 0)
            rel, _ = comparar.comparar(tmp / "um", tmp / "dois")
            self.assertEqual(rel.erros, [], "dois retratos do MESMO código deveriam ser iguais:\n" + "\n".join(rel.erros[:6]))
        # cada rodada sobe o sistema numa pasta temporária que tem uma CÓPIA do banco: nenhuma pode sobrar depois (no Windows um log aberto impedia apagar)
        self.assertEqual(sorted(self._pastas_temporarias_do_retrato() - antes), [], "o retrato deixou pasta temporária (com cópia do banco) para trás")


class TestCatalogoComOsDoisNomes(unittest.TestCase):
    """A tabela de preços de 29/10/2026 renomeou equipamentos do catálogo real ("Roçadeira" virou "Roçadeira Elétrica"...) e a semente do retrato, que procurava "Roçadeira" pelo nome, parou de
    rodar sobre uma cópia do banco real. A ferramenta agora acha o equipamento pelo nome de antes ou pelo de agora."""

    def test_o_catalogo_responde_pelos_dois_nomes(self):
        from ajuda import Ambiente
        agora = Ambiente.com_apelidos(None, {"Cavalete Tubular": 1, "Roçadeira Elétrica": 2, "Compressor de Ar": 3})
        self.assertEqual((agora["Cavaletes"], agora["Roçadeira"], agora["Compressor de Ar"]), (1, 2, 3))
        antes = Ambiente.com_apelidos(None, {"Cavaletes": 1, "Roçadeira": 2})
        self.assertEqual((antes["Cavalete Tubular"], antes["Roçadeira Elétrica"]), (1, 2))

    def test_o_id_vem_pelo_nome_de_antes_ou_de_agora_e_nome_que_nao_existe_da_none(self):
        from ajuda import Ambiente

        class Falso:
            um = lambda self, consulta, nome: {"Roçadeira Elétrica": 7}.get(nome)
        for nome in ("Roçadeira", "Roçadeira Elétrica"):
            self.assertEqual(Ambiente.id_do_equipamento(Falso(), nome), 7, nome)
        self.assertIsNone(Ambiente.id_do_equipamento(Falso(), "Cavaletes"))
        self.assertIsNone(Ambiente.id_do_equipamento(Falso(), "Equipamento que nao existe"))


if __name__ == "__main__":
    unittest.main()
