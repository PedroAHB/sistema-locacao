"""Testes: segurança, parte 1 (achados SEG-01, 03, 04, 06, 08, 09, 10, 11, 12, 13, 14, 15, 17 e 18 da auditoria de segurança de 05/10/2026).

- SEG-01/03: nenhum texto digitado vira HTML ou fecha um bloco de dados da tela (json_para_tela; sem innerHTML com texto de fora);
- SEG-04: cabeçalhos de segurança em toda resposta (sem "no-store", que mudaria o uso do navegador); /docs, /redoc e /openapi.json fechados;
- SEG-06: célula de CSV que começa com = + - @ não vira fórmula;
- SEG-08/09/18: quebra de linha e caractere de controle recusados nos campos de uma linha (e em qualquer campo, os de controle); nome da empresa obrigatório;
- SEG-10: usuário que não existe gasta o mesmo tempo de conta de senha que um que existe;
- SEG-11: pedido que grava e vem de outro site (Origin) é recusado;
- SEG-12/13: número enorme numa conta e id torto no endereço viram mensagem, não erro 500 nem laço de redirecionamentos;
- SEG-14: o aviso ("?msg=") só aparece se foi o próprio sistema que o criou (assinatura);
- SEG-15: backup manual, exportação, download e importação ficam no registro de atividade;
- SEG-17: nenhum CPF/CNPJ de verdade nos testes e ferramentas (só os números de exemplo conhecidos).

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real. Senhas só de teste.

Rodar com:
    python -m unittest tests.test_seguranca_parte1
"""
import asyncio
import json
import logging
import re
import subprocess
import sys
import timeit
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
import app.main as main_mod
from app.routers import config as config_router
from app.seguranca import campos_de_varias_linhas, pedido_de_outro_site, texto_aceito
from app.utils import celula_de_csv, flash_ctx, json_para_tela, url_com_aviso
from starlette.datastructures import UploadFile
from starlette.requests import Request
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_cliente import dados_do_cliente

RAIZ = Path(__file__).resolve().parent.parent


def _pedido_falso(cabecalhos=None, consulta=""):
    return Request({"type": "http", "method": "POST", "path": "/x", "query_string": consulta.encode(), "headers": [(k.lower().encode(), v.encode()) for k, v in (cabecalhos or {}).items()]})


class TestAvisosAssinados(unittest.TestCase):
    def _aviso(self, url):
        return flash_ctx(_pedido_falso(consulta=urlsplit(url).query))

    def test_o_aviso_que_o_sistema_criou_aparece(self):
        self.assertEqual(self._aviso(url_com_aviso("/clientes", "Salvo com sucesso.", "success")), {"msg": "Salvo com sucesso.", "tipo": "success"})

    def test_aviso_com_acento_e_simbolos_continua_valendo(self):
        texto = 'Cliente "João & Filhos" não encontrado — 100% <b>'
        self.assertEqual(self._aviso(url_com_aviso("/x?a=1", texto, "danger"))["msg"], texto)

    def test_aviso_montado_a_mao_nao_aparece(self):
        self.assertIsNone(flash_ctx(_pedido_falso(consulta="msg=Sistema+bloqueado%2C+ligue+para+0800&tipo=danger")))

    def test_aviso_com_texto_ou_tipo_trocado_nao_aparece(self):
        url = url_com_aviso("/clientes", "Salvo.", "success")
        sig = parse_qs(urlsplit(url).query)["sig"][0]
        self.assertIsNone(flash_ctx(_pedido_falso(consulta=f"msg=Outra+frase&tipo=success&sig={sig}")))
        self.assertIsNone(flash_ctx(_pedido_falso(consulta=f"msg=Salvo.&tipo=danger&sig={sig}")))

    def test_assinatura_torta_nao_da_erro(self):
        for sig in ("", "é", "%FF%FE", "a" * 500, "0" * 24):
            self.assertIsNone(flash_ctx(_pedido_falso(consulta=f"msg=Oi&tipo=success&sig={sig}")), sig)

    def test_sem_aviso_nenhum_devolve_nada(self):
        self.assertIsNone(flash_ctx(_pedido_falso()))

    def test_o_endereco_com_consulta_ganha_o_aviso_depois_dela(self):
        url = url_com_aviso("/clientes?ordenar=nome", "Oi", "success")
        self.assertTrue(url.startswith("/clientes?ordenar=nome&msg=Oi&tipo=success&sig="), url)


class TestJsonParaATela(unittest.TestCase):
    PERIGOSOS = ["</script><script>alert(1)</script>", "<!--<script>", "<!-- ", "a & b", "<img src=x onerror=alert(1)>", "]]>", "\u2028\u2029", "'\"\\"]

    def test_o_json_nao_tem_caractere_que_feche_ou_abra_um_bloco(self):
        for texto in self.PERIGOSOS:
            saida = json_para_tela({"nome": texto, "lista": [texto]})
            for proibido in "<>&":
                self.assertNotIn(proibido, saida, texto)

    def test_o_texto_lido_de_volta_e_o_mesmo(self):
        for texto in self.PERIGOSOS:
            self.assertEqual(json.loads(json_para_tela({"nome": texto}))["nome"], texto)

    def test_as_telas_nao_montam_mais_json_na_mao(self):
        """Proteger só o "</" não bastava (um "<!--<script>" faz o navegador ignorar o fechamento do bloco): todo JSON que vai para uma tela sai de json_para_tela."""
        for arquivo in [*(RAIZ / "app" / "routers").glob("*.py"), RAIZ / "app" / "utils" / "estoque.py"]:
            texto = arquivo.read_text(encoding="utf-8")
            self.assertNotIn('.replace("</"', texto, arquivo.name)
            self.assertIsNone(re.search(r"_json\"?\s*[:=]\s*json\.dumps\(", texto), arquivo.name)

    def test_blocos_de_dados_das_telas_usam_so_json_da_funcao_ou_tojson(self):
        """Dentro de <script type="application/json">, cada valor com |safe tem de vir de uma variável *_json (montada por json_para_tela) — nunca texto solto."""
        for tela in (RAIZ / "app" / "templates").glob("*.html"):
            for bloco in re.findall(r'<script id="dados-da-pagina" type="application/json">(.*?)</script>', tela.read_text(encoding="utf-8"), re.S):
                for variavel in re.findall(r"\{\{\s*([^}]*?)\s*\}\}", bloco):
                    if "|safe" in variavel:
                        self.assertRegex(variavel, r"^\w+_json\|safe$", f"{tela.name}: {variavel}")


class TestJavaScriptSemHtmlDeFora(unittest.TestCase):
    """O texto que veio do servidor ou foi digitado entra na tela com textContent, nunca montado dentro de um innerHTML."""

    PERMITIDOS = {"moeda", "celulaExtra", "NOMES_PERIODO_TABELA", "RESUMO_PAGO_CONTRATO", "pago", "emAberto", "it", "valor", "total", "desconto", "acrescimo", "frete", "periodo", "v", "data", "TEM_ACESSORIOS"}

    @staticmethod
    def _instrucoes(codigo):
        """(posição, texto) do que vem depois de `innerHTML =` até o ';' do fim da instrução (os ';' dentro de textos entre aspas não contam)."""
        for achado in re.finditer(r"innerHTML\s*=(?!=)", codigo):
            i, aspas, fim = achado.end(), None, None
            while i < len(codigo):
                c = codigo[i]
                if aspas:
                    if c == "\\":
                        i += 1
                    elif c == aspas:
                        aspas = None
                elif c in "'\"`":
                    aspas = c
                elif c == ";":
                    fim = i
                    break
                i += 1
            yield achado.start(), codigo[achado.end():fim]

    def test_nenhum_innerhtml_monta_texto_de_fora(self):
        problemas = []
        for js in sorted((RAIZ / "app" / "static" / "js").glob("*.js")):
            for pos, expressao in self._instrucoes(js.read_text(encoding="utf-8")):
                sem_textos = re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", "''", expressao)
                if "`" in sem_textos or "${" in sem_textos:
                    problemas.append(f"{js.name}: modelo com ${{...}} dentro de innerHTML")
                    continue
                for nome in re.findall(r"[A-Za-z_]\w*", re.sub(r"\b(?:it|data)\.\w+", "valor", sem_textos)):
                    if nome not in self.PERMITIDOS:
                        problemas.append(f"{js.name}: innerHTML usa {nome!r}: {' '.join(expressao.split())[:90]}")
        self.assertEqual(problemas, [])

    def test_o_nome_do_equipamento_e_o_numero_da_unidade_entram_como_texto(self):
        novo = (RAIZ / "app" / "static" / "js" / "relatorio-novo.js").read_text(encoding="utf-8")
        self.assertIn("firstElementChild.textContent = it.nome", novo)
        self.assertNotIn("it.nome +", novo)
        calc = (RAIZ / "app" / "static" / "js" / "calculadora.js").read_text(encoding="utf-8")
        self.assertIn("negrito.textContent = numero", calc)


class TestCsvSemFormula(unittest.TestCase):
    def test_textos_que_comecam_como_formula_ganham_apostrofo(self):
        for texto in ("=1+1", "=HYPERLINK(\"http://x\",\"a\")", "+1+1", "-1+1", "@SUM(A1)", "\tcmd", "\rcmd", "-cmd|' /C calc'!A0"):
            self.assertEqual(celula_de_csv(texto), "'" + texto, repr(texto))

    def test_o_que_nao_e_formula_nao_muda(self):
        for valor in ("Maria", "", "-", "-1.234,50", "+5519999", "12%", "R$ 10,00", "2026-10-06", "a=b", 5, -3.2, 0, None):
            self.assertEqual(celula_de_csv(valor), valor, repr(valor))

    def test_formula_depois_de_uma_virgula_no_meio_do_texto_tambem_ganha_apostrofo(self):
        """Um programa que separa as colunas por vírgula (Excel em inglês) abriria uma célula nova ali."""
        for texto, certo in (("Foo,=1+1", "Foo,'=1+1"), ("Foo, =HYPERLINK(A1)", "Foo, '=HYPERLINK(A1)"), ("a;@SUM(A1)", "a;'@SUM(A1)"), ("a\t+cmd|'x'!A0", "a\t'+cmd|'x'!A0"),
                             ("=1,=2", "'=1,'=2"), ("Foo\n=1+1", "Foo\n'=1+1"), ("a, -LOG10(A1)", "a, '-LOG10(A1)"), ("a,-Plan1!A1", "a,'-Plan1!A1")):
            self.assertEqual(celula_de_csv(texto), certo, repr(texto))
        for texto in ("Rua A, -3 (fundos)", "Ana, +55 (38) 99999-0000", "Bia, +55(38)99999-0000", "Loja, @maria", "Casa, - cuidado!", "Ana, +55 38 99999-0000", "Casa, - fundos", "Obra; a=b", "ana@x.com, bia@x.com", "1.234,-", "Silva, Souza e Cia"):
            self.assertEqual(celula_de_csv(texto), texto, repr(texto))
        self.assertLess(min(timeit.repeat(lambda: celula_de_csv(",+\t " * 20000), number=1, repeat=3)), 1)      # texto gigante não trava

    def test_o_csv_do_relatorio_sai_sem_formula(self):
        from app.routers import relatorios
        resposta = relatorios.csv_response(["Nome", "=H"], [("=1+1", 3, "-5,00"), ("Ana", -2, "@x")], "t.csv")
        corpo = asyncio.run(_ler(resposta))
        self.assertIn("'=H", corpo)
        self.assertIn("'=1+1;3;-5,00", corpo)
        self.assertIn("Ana;-2;'@x", corpo)


async def _ler(resposta):
    return "".join([parte.decode("utf-8") if isinstance(parte, bytes) else parte async for parte in resposta.body_iterator])


class TestTextoDigitado(unittest.TestCase):
    def test_caractere_de_controle_nunca_passa(self):
        for lixo in ("a\x00b", "a\x01b", "a\x08b", "a\x0bb", "a\x0cb", "a\x1bb", "a\x7fb", "a\x85b", "a\u2028b", "a\u2029b", "a\u202eb", "a\u2066b"):
            self.assertFalse(texto_aceito("nome", lixo), repr(lixo))
            self.assertFalse(texto_aceito("observacoes", lixo), repr(lixo))

    def test_quebra_de_linha_so_nas_caixas_de_varias_linhas(self):
        self.assertFalse(texto_aceito("nome", "a\nb"))
        self.assertFalse(texto_aceito("nome", "a\rb"))
        self.assertFalse(texto_aceito("numero_contrato", "1\r\n2"))
        for caixa in ("observacoes", "problema", "servico_realizado", "condicao_equipamentos"):
            self.assertTrue(texto_aceito(caixa, "linha 1\nlinha 2\r\nlinha 3"), caixa)

    def test_texto_normal_acentos_tabulacao_e_emoji_passam(self):
        for texto in ("João da Silva", "Rua A, 10 — Centro", "col1\tcol2", "ok 🙂", "", " "):
            self.assertTrue(texto_aceito("nome", texto), repr(texto))

    def test_campos_de_senha_ficam_de_fora(self):
        for campo in ("senha", "nova_senha", "senha_atual", "confirmar_senha"):
            self.assertTrue(texto_aceito(campo, "a\nb\x00c"), campo)

    def test_as_caixas_de_varias_linhas_sao_as_das_telas(self):
        self.assertEqual(campos_de_varias_linhas(), {"observacoes", "servico_realizado", "condicao_equipamentos", "problema"})

    def test_toda_caixa_de_texto_das_telas_tem_nome_fixo(self):
        """Uma caixa com nome montado pelo Jinja (name="obs_{{ id }}") não seria vista pela conferência: ela recusaria a quebra de linha que a caixa promete aceitar."""
        for tela in (RAIZ / "app" / "templates").glob("*.html"):
            texto = tela.read_text(encoding="utf-8")
            todas = len(re.findall(r"<textarea\b", texto))
            fixas = len(re.findall(r"""<textarea\b[^>]*\bname=["'][^"'{}]+["']""", texto))
            self.assertEqual(todas, fixas, tela.name)


class TestOrigemDoPedido(unittest.TestCase):
    def _de(self, **cabecalhos):
        return pedido_de_outro_site(_pedido_falso({"Host": "192.168.0.10:8740", **{k.replace("_", "-"): v for k, v in cabecalhos.items()}}))

    def test_do_mesmo_endereco_passa(self):
        self.assertFalse(self._de(Origin="http://192.168.0.10:8740"))

    def test_de_outro_endereco_ou_porta_e_recusado(self):
        for origem in ("http://evil.example", "http://192.168.0.10:9999", "http://192.168.0.11:8740", "https://192.168.0.10:8740.evil.example", "null", "", "lixo", "file://"):
            self.assertTrue(self._de(Origin=origem), origem)

    def test_sem_origin_vale_o_aviso_do_navegador(self):
        self.assertFalse(self._de())
        self.assertFalse(self._de(Sec_Fetch_Site="same-origin"))
        self.assertFalse(self._de(Sec_Fetch_Site="none"))
        self.assertTrue(self._de(Sec_Fetch_Site="cross-site"))

    def test_maiusculas_no_endereco_nao_atrapalham(self):
        self.assertFalse(pedido_de_outro_site(_pedido_falso({"Host": "PC-Da-Loja:8740", "Origin": "http://pc-da-loja:8740"})))


class TestUsuarioQueNaoExisteGastaOMesmoTempo(unittest.TestCase):
    def setUp(self):
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)

    def _autenticar(self, achado):
        conexao = mock.MagicMock()
        conexao.execute.return_value.fetchone.return_value = achado
        with mock.patch.object(auth, "get_connection", return_value=conexao), mock.patch.object(auth, "_confere_hash", return_value=False) as conferiu:
            resultado = auth.autenticar("alguem", "senha-so-de-teste-1")
        return resultado, conferiu

    def test_usuario_que_nao_existe_tambem_passa_pela_conta_de_senha(self):
        resultado, conferiu = self._autenticar(None)
        self.assertIsNone(resultado)
        self.assertEqual(conferiu.call_count, 1)

    def test_usuario_que_existe_confere_uma_vez_so(self):
        resultado, conferiu = self._autenticar({"nome_usuario": "admin", "senha_hash": "aa:bb"})
        self.assertIsNone(resultado)
        self.assertEqual(conferiu.call_count, 1)

    def test_o_hash_de_mentira_gasta_o_trabalho_de_verdade_e_nunca_confere(self):
        _, voltas, salt, resultado = auth._HASH_SEM_USUARIO.split("$")
        self.assertEqual(int(voltas), auth._ITERACOES)          # o mesmo trabalho de um hash de verdade
        self.assertEqual((len(bytes.fromhex(salt)), len(bytes.fromhex(resultado))), (16, 32))
        for senha in ("", "0", "senha-so-de-teste-1", "x" * 200):
            self.assertFalse(auth._confere_hash(senha, auth._HASH_SEM_USUARIO))


class TestRegistroDeAtividadeEmUmaLinha(unittest.TestCase):
    def _filtrar(self, mensagem, *args):
        registro = logging.LogRecord("locacao", logging.WARNING, __file__, 1, mensagem, args, None)
        main_mod._AtividadeEmUmaLinha().filter(registro)
        return registro.getMessage()

    def test_quebra_de_linha_dentro_de_uma_atividade_vira_espaco(self):
        saida = self._filtrar("[ATIVIDADE] Contrato %s excluído por %s.", "1\n2025-01-01 10:00:00,000 INFO [ATIVIDADE] Fraude por X", "admin")
        self.assertNotIn("\n", saida)
        self.assertIn("Fraude", saida)

    def test_outras_linhas_do_log_nao_mudam(self):
        self.assertEqual(self._filtrar("Erro com traceback\nlinha 2"), "Erro com traceback\nlinha 2")


class TestSemDadosReaisNosTestes(unittest.TestCase):
    EXEMPLOS = {"11144477735", "52998224725", "11222333000181"}      # CPF e CNPJ de exemplo, os números clássicos de quem escreve testes

    @staticmethod
    def _cpf_valido(d):
        if len(d) != 11 or len(set(d)) == 1:
            return False
        for n in (9, 10):
            if (sum(int(d[i]) * (n + 1 - i) for i in range(n)) * 10 % 11) % 10 != int(d[n]):
                return False
        return True

    @staticmethod
    def _cnpj_valido(d):
        if len(d) != 14 or len(set(d)) == 1:
            return False
        for n, pesos in ((12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]), (13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])):
            resto = sum(int(d[i]) * pesos[i] for i in range(n)) % 11
            if (0 if resto < 2 else 11 - resto) != int(d[n]):
                return False
        return True

    def test_so_ha_cpf_e_cnpj_de_exemplo_nos_testes_e_ferramentas(self):
        achados = []
        padrao = re.compile(r"(?<!\d)(\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})(?!\d)")
        for pasta in ("tests", "tools"):
            for arquivo in (RAIZ / pasta).rglob("*.py"):
                for numero, linha in enumerate(arquivo.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    for achado in padrao.finditer(linha):
                        digitos = re.sub(r"\D", "", achado.group(1))
                        if (self._cpf_valido(digitos) or self._cnpj_valido(digitos)) and digitos not in self.EXEMPLOS:
                            achados.append(f"{arquivo.relative_to(RAIZ)}:{numero}: {achado.group(1)}")
        self.assertEqual(achados, [], "documento com cara de verdadeiro: troque por um número de exemplo (111.444.777-35, 529.982.247-25 ou 11.222.333/0001-81)")


class TestImportacaoNoRegistro(unittest.TestCase):
    def test_arquivo_recusado_fica_no_registro_com_quem_pediu(self):
        pedido = mock.MagicMock()
        pedido.state.usuario = "admin"
        arquivo = UploadFile(file=BytesIO(b"isto nao e um banco de dados"), filename="meu\nbackup.db")
        with self.assertLogs("locacao", level="WARNING") as registro:
            resposta = config_router.importar_banco(arquivo=arquivo, confirmar="1", request=pedido)
        self.assertEqual(resposta.status_code, 303)
        linhas = [l for l in registro.output if "[ATIVIDADE]" in l]
        self.assertEqual(len(linhas), 1)
        self.assertIn("Importação de backup recusada por admin", linhas[0])


class _Servidor(BaseComServidor):
    def _no_mesmo_site(self, **extra):
        return {"Origin": f"http://127.0.0.1:{self.porta}", **extra}


class TestCabecalhosEDocumentacao(_Servidor):
    ESPERADOS = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "same-origin"}

    def _confere(self, r, rotulo):
        for nome, valor in self.ESPERADOS.items():
            self.assertEqual(r.cabecalhos.get(nome), valor, f"{rotulo}: {nome}")
        # a trava de conteúdo, em qualquer modo (observar ou bloquear), sempre começa proibindo moldura de outro site
        self.assertTrue(r.cabecalhos.get("content-security-policy", "").startswith("frame-ancestors 'none'"), f"{rotulo}: content-security-policy")

    def test_toda_resposta_leva_os_cabecalhos(self):
        self._confere(self._pedido("GET", "/clientes"), "tela")
        self._confere(self._pedido("GET", "/static/css/style.css"), "arquivo estático")
        self._confere(self._pedido("GET", "/saude"), "saúde")
        self._confere(self._pedido("GET", "/login"), "login")
        self._confere(self._pedido("GET", "/clientes/abc"), "redirecionamento")
        self._confere(self._pedido("POST", "/clientes/novo", {}), "recusa de formulário")
        self._confere(self._pedido("POST", "/clientes/novo", {}, {"Origin": "http://evil.example"}), "pedido recusado")

    def test_o_uso_do_navegador_nao_muda_sem_no_store(self):
        """Decisão do dono: nada de "Cache-Control: no-store" nas telas (o botão Voltar e o histórico continuam como sempre)."""
        self.assertNotIn("no-store", self._pedido("GET", "/clientes").cabecalhos.get("cache-control", ""))
        self.assertEqual(self._pedido("GET", "/static/css/style.css").cabecalhos.get("cache-control"), "no-cache")

    def test_a_lista_tecnica_das_rotas_esta_fechada(self):
        for caminho in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
            r = self._pedido("GET", caminho)
            self.assertNotEqual(r.status, 200, caminho)
            self.assertNotIn("swagger", r.corpo.lower(), caminho)
            self.assertNotIn('"paths"', r.corpo, caminho)
        self.assertNotEqual(self._pedido("GET", "/openapi.json", cabecalhos_extras={"Cookie": ""}).status, 200)


class TestOrigemNoServidor(_Servidor):
    def _clientes(self):
        return self._um("SELECT COUNT(*) FROM clientes")

    def test_pedido_de_outro_site_e_recusado_e_nada_e_gravado(self):
        antes = self._clientes()
        for origem in ("http://evil.example", "null", f"http://127.0.0.1:{self.porta + 1}"):
            r = self._pedido("POST", "/clientes/novo", {"nome": "Intruso"}, {"Origin": origem})
            self.assertEqual(r.status, 403, origem)
            self.assertIn("Pedido recusado", r.corpo)
        r = self._pedido("POST", "/clientes/novo", {"nome": "Intruso"}, {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status, 403)
        self.assertEqual(self._clientes(), antes)

    def test_o_login_tambem_nao_aceita_pedido_de_outro_site(self):
        r = self._pedido("POST", "/login", {"nome_usuario": "admin", "senha": "senha-so-de-teste-1"}, {"Origin": "http://evil.example", "Cookie": ""})
        self.assertEqual(r.status, 403)
        self.assertNotIn("set-cookie", r.cabecalhos)

    def test_arquivo_pedido_por_outro_site_e_recusado_e_nao_entra_na_atividade(self):
        meu, navegador = f"http://127.0.0.1:{self.porta}", {"Accept": "text/html,*/*;q=0.8"}
        arquivos = [f"/relatorios/clientes?formato={f}&busca=intruso" for f in ("csv", "xlsx", "pdf")] + ["/config/backups/qualquer.db/baixar"]
        de_fora = ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Referer": "http://evil.example/"}, {"Referer": f"http://127.0.0.1:{self.porta}0/"},
                   {"Referer": "http://[torto"}, navegador)      # o último: pela rede o navegador não manda Sec-Fetch-Site, e a página de fora pode esconder o Referer
        with self.assertNoLogs("locacao", level="ERROR"):
            for caminho in arquivos:
                for cabecalhos in de_fora:
                    with self.subTest(caminho=caminho, **cabecalhos), self.assertLogs("locacao", level="WARNING") as registro:
                        r = self._pedido("GET", caminho, None, cabecalhos)
                        self.assertEqual(r.status, 403)
                        self.assertIn("Pedido recusado", r.corpo)
                    self.assertNotIn("[ATIVIDADE]", " ".join(registro.output))
        for cabecalhos in ({"Sec-Fetch-Site": "same-origin", **navegador}, {"Sec-Fetch-Site": "none", **navegador}, {"Referer": meu + "/relatorios/clientes", **navegador}, {}):
            for caminho in arquivos:
                with self.subTest(caminho=caminho, **cabecalhos):
                    self.assertIn(self._pedido("GET", caminho, None, cabecalhos).status, (200, 303))
        self.assertEqual(self._pedido("GET", "/relatorios/clientes", None, {"Sec-Fetch-Site": "cross-site"}).status, 200)      # só abrir uma tela continua igual

    def test_pedido_do_proprio_sistema_passa(self):
        r = self._pedido("POST", "/clientes/novo", dados_do_cliente(f"Cliente {self._n()}"), self._no_mesmo_site())
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "success", r.msg)

    def test_pedido_sem_origin_passa_como_sempre(self):
        r = self._pedido("POST", "/clientes/novo", dados_do_cliente(f"Cliente {self._n()}"))
        self.assertEqual((r.status, r.tipo), (303, "success"))

    def test_consulta_de_outro_site_nao_e_recusada(self):
        self.assertEqual(self._pedido("GET", "/clientes", cabecalhos_extras={"Origin": "http://evil.example"}).status, 200)


class TestAvisosNoServidor(_Servidor):
    def test_a_recusa_volta_com_aviso_assinado_que_aparece(self):
        r = self._pedido("POST", "/clientes/novo", {})
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        self.assertIn("&sig=", r.local)
        tela = self._pedido("GET", r.local)
        self.assertIn(r.msg, tela.corpo.replace("&#39;", "'").replace("&#34;", '"'))

    def test_aviso_falso_no_endereco_nao_aparece(self):
        tela = self._pedido("GET", "/clientes?msg=" + quote("Sistema bloqueado, ligue para 0800") + "&tipo=danger")
        self.assertEqual(tela.status, 200)
        self.assertNotIn('<div class="flash', tela.corpo)
        tela = self._pedido("GET", "/clientes?msg=Falso&tipo=success&sig=" + "0" * 24)
        self.assertNotIn('<div class="flash', tela.corpo)

    def test_mensagem_e_assinatura_antigas_da_tela_de_origem_nao_viram_duas(self):
        antigo = url_com_aviso("/financeiro?tab=receber", "Aviso velho", "success")
        r = self._pedido("POST", "/financeiro/receber/novo", {}, {"Referer": f"http://127.0.0.1:{self.porta}{antigo}"})
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual({k: len(v) for k, v in consulta.items()}, {"tab": 1, "msg": 1, "tipo": 1, "sig": 1})
        self.assertNotIn("velho", r.local)


class TestEnderecoComIdTorto(_Servidor):
    def test_id_que_nao_e_numero_abre_a_lista_com_nao_encontrado_sem_laco(self):
        for caminho, lista in (("/clientes/abc", "/clientes"), ("/locacoes/xyz", "/locacoes"), ("/equipamentos/x/editar", "/equipamentos"),
                               ("/fornecedores/1.5/editar", "/fornecedores"), ("/manutencao/os/abc", "/manutencao")):
            r = self._pedido("GET", caminho)
            self.assertEqual((r.status, r.caminho, r.msg, r.tipo), (303, lista, "Registro não encontrado.", "danger"), caminho)
            destino = self._pedido("GET", r.local)
            self.assertEqual(destino.status, 200, f"{caminho} -> {r.local}")
            self.assertIn("Registro não encontrado.", destino.corpo)

    def test_consulta_com_valor_ruim_continua_abrindo_a_mesma_tela_sem_a_consulta(self):
        r = self._pedido("GET", "/clientes?pagina=abc")
        self.assertEqual((r.status, r.caminho), (303, "/clientes"))
        self.assertEqual(self._pedido("GET", r.local).status, 200)


class TestNumeroEnormeNaConta(_Servidor):
    GIGANTE = "9" * 26

    def test_quantidade_de_26_digitos_na_calculadora_vira_mensagem(self):
        cliente, equip = self._cliente(), self._equipamento()
        antes = self._um("SELECT COUNT(*) FROM locacoes")
        r, loc = self._gerar(cliente, [(equip, self.GIGANTE, "diaria")])
        self.assertEqual(r.status, 303)
        self.assertEqual(r.tipo, "danger", r.local)
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes"), antes)

    def test_valor_pago_de_26_digitos_no_relatorio_vira_mensagem(self):
        cliente, equip = self._cliente(), self._equipamento()
        r, loc = self._gerar(cliente, [(equip, 2, "diaria")])
        self.assertIsNotNone(loc, r.local)
        (item,) = self._itens(loc)
        antes = self._um("SELECT COUNT(*) FROM relatorios_devolucao")
        for campo in ("valor_pago", "valor_manual"):
            resposta = self._relatorio(loc, "devolucao_total", f"R-{self._n()}", "2026-09-05T10:00", [(item, 2, "diaria")], **{campo: self.GIGANTE})
            self.assertEqual(resposta.status, 303, campo)
            self.assertEqual(resposta.tipo, "danger", f"{campo}: {resposta.local}")
        self.assertEqual(self._um("SELECT COUNT(*) FROM relatorios_devolucao"), antes)


class TestTextoDigitadoNoServidor(_Servidor):
    FRASE = "quebra de linha ou um caractere invisível"

    def _novo_cliente(self, **campos):
        return self._pedido("POST", "/clientes/novo", dados_do_cliente(campos.pop("nome", None) or f"Cliente {self._n()}", **campos), self._no_mesmo_site())

    def test_quebra_de_linha_num_campo_de_uma_linha_e_recusada(self):
        antes = self._um("SELECT COUNT(*) FROM clientes")
        for campo, valor in (("nome", "Maria\nSilva"), ("nome", "Maria\rSilva"), ("endereco", "Rua A\n[ATIVIDADE] falso"), ("cidade", "Dia\r\nmantina")):
            r = self._novo_cliente(**{campo: valor})
            self.assertEqual((r.status, r.tipo), (303, "danger"), campo)
            self.assertIn(self.FRASE, r.msg)
            self.assertIn("Nada foi gravado", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes"), antes)

    def test_caractere_nulo_ou_de_controle_e_recusado_ate_na_caixa_de_varias_linhas(self):
        antes = self._um("SELECT COUNT(*) FROM clientes")
        for valor in ("a\x00b", "a\x1bb", "a\u202eb"):
            for campo in ("nome", "observacoes"):
                r = self._novo_cliente(**{campo: valor})
                self.assertEqual((r.status, r.tipo), (303, "danger"), f"{campo} {valor!r}")
                self.assertIn(self.FRASE, r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes"), antes)

    def test_o_tipo_do_pedido_em_maiusculas_nao_escapa_da_conferencia(self):
        nome, codigo = f"Cliente {self._n()}", f"codigo-de-envio-{self._n()}"[:64]
        with mock.patch("tests.ajuda_servidor.TIPO_DO_FORMULARIO", "Application/X-WWW-Form-URLencoded"):
            self.assertIn(self.FRASE, self._novo_cliente(nome="a\x1bb").msg)
            for _ in range(2):                       # e o código que evita gravar duas vezes o mesmo envio também é lido
                self.assertEqual(self._novo_cliente(nome=nome, envio_id=codigo).status, 303)
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes WHERE nome=?", nome), 1)

    def test_a_caixa_de_observacoes_aceita_varias_linhas(self):
        nome = f"Cliente {self._n()}"
        r = self._pedido("POST", "/clientes/novo", dados_do_cliente(nome, observacoes="linha 1\nlinha 2\r\nlinha 3"), self._no_mesmo_site())
        self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
        self.assertEqual(self._um("SELECT observacoes FROM clientes WHERE nome=?", nome).replace("\r", ""), "linha 1\nlinha 2\nlinha 3")

    def test_o_login_com_texto_torto_so_diz_que_esta_incorreto(self):
        r = self._pedido("POST", "/login", {"nome_usuario": "adm\x00in", "senha": "x"}, {"Cookie": ""})
        self.assertEqual((r.status, r.local), (303, "/login?erro=1"))

    def test_senha_com_quebra_de_linha_nao_e_recusada_pelo_filtro(self):
        r = self._pedido("POST", "/conta/senha", {"senha_atual": "errada\nmesmo", "nova_senha": "x\ny", "confirmar_senha": "x\ny"}, self._no_mesmo_site())
        self.assertNotIn(self.FRASE, r.msg)


class TestConfigNoServidor(_Servidor):
    def test_nome_da_empresa_e_obrigatorio(self):
        antes = self._sql("SELECT valor FROM config WHERE chave='empresa_nome'")
        r = self._pedido("POST", "/config/empresa", {"empresa_nome": "   ", "empresa_endereco": "Rua X", "empresa_telefone": "", "empresa_cnpj": ""})
        self.assertEqual((r.status, r.tipo, r.msg), (303, "danger", "Informe o nome da empresa."))
        self.assertEqual(self._sql("SELECT valor FROM config WHERE chave='empresa_nome'"), antes)
        r = self._pedido("POST", "/config/empresa", {"empresa_nome": "  Minha Empresa  ", "empresa_endereco": "", "empresa_telefone": "", "empresa_cnpj": ""})
        self.assertEqual((r.status, r.tipo), (303, "success"))
        self.assertEqual(self._um("SELECT valor FROM config WHERE chave='empresa_nome'"), "Minha Empresa")      # os outros campos continuam livres para ficar em branco

    def test_a_unidade_do_equipamento_perde_os_espacos_e_nunca_fica_vazia(self):
        base = {"categoria": "Teste", "tipo_precificacao": "pacote_periodo", "preco_diaria": "5", "preco_semana": "19", "preco_quinzena": "28", "preco_mes": "60", "preco_venda": "0"}
        for digitado, esperado in (("  m²  ", "m²"), ("   ", "unidade"), ("", "unidade")):
            nome = f"Equip {self._n()}"
            r = self._pedido("POST", "/equipamentos/novo", {**base, "nome": nome, "unidade": digitado}, self._no_mesmo_site())
            self.assertEqual((r.status, r.tipo), (303, "success"), r.msg)
            self.assertEqual(self._um("SELECT unidade FROM equipamentos WHERE nome=?", nome), esperado, repr(digitado))

    def test_backup_exportacao_e_download_ficam_no_registro_com_o_nome_de_quem_fez(self):
        with self.assertLogs("locacao", level="WARNING") as registro:
            self._pedido("POST", "/config/backup", {}, self._no_mesmo_site())
            exportado = self._pedido("POST", "/config/exportar", {}, self._no_mesmo_site())
        self.assertEqual(exportado.status, 200)
        texto = "\n".join(registro.output)
        self.assertIn("[ATIVIDADE] Backup manual criado por admin:", texto)
        self.assertIn("[ATIVIDADE] Cópia completa do banco exportada para levar a outro computador por admin:", texto)
        nome = re.search(r"exportada para levar a outro computador por admin: (\S+)\.", texto).group(1)
        with self.assertLogs("locacao", level="WARNING") as registro:
            baixado = self._pedido("GET", f"/config/backups/{quote(nome)}/baixar")
        self.assertEqual(baixado.status, 200)
        self.assertIn(f"[ATIVIDADE] Backup baixado por admin: {nome}.", "\n".join(registro.output))


if __name__ == "__main__":
    unittest.main()
