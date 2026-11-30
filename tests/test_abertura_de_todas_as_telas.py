"""Testes: TODA tela do sistema abre (nunca dá erro 500) e nenhuma abre sem login.

Achado ACH-10 da auditoria de 05/10/2026: a suíte nunca abria o Dashboard, a Busca global, vários relatórios, a Fila de revisão, Configurações e quase todas as telas
de Manutenção; um erro numa dessas telas só aparecia quando alguém a abria (já aconteceu: um nome sem import deu erro 500 na ficha do cliente e os testes não viram).

- monta, pelas rotas do sistema, um cadastro de cada coisa (tests/ajuda_dados_completos.py) e abre cada rota GET com dados de verdade, com e sem filtros, em HTML,
  JSON e CSV: o status é o esperado, não sobra nenhum "{{" nem "{%" de modelo sem preencher e não aparece rastro de erro;
- TRAVA contra rota esquecida: o teste lê as rotas que o sistema registra e FALHA se existir uma rota GET que a lista deste arquivo não abre (acrescentou uma tela
  nova? acrescente a linha dela em TELAS);
- sem o cookie de login, toda rota GET e toda rota POST manda para /login (exceto /login, /saude e os arquivos estáticos) e nada é gravado.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_abertura_de_todas_as_telas
"""
import http.client
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app
from tests.ajuda_avisos import avisos_sem_papel
from tests.ajuda_confirmacao import botoes_de_apagar_sem_pergunta
from tests.ajuda_etiquetas import etiquetas_sem_forma
from tests.ajuda_html import problemas_de_estrutura
from tests.ajuda_limites import campos_com_limite_errado
from tests.ajuda_nomes import controles_sem_nome
from tests.ajuda_tabelas import tabelas_sem_cabecalho
from tests.ajuda_rotulos import problemas_de_rotulos
from tests.ajuda_js import problemas_do_javascript
from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_rotas import rotas_planas

# rotas que o próprio FastAPI cria para a documentação da API (nenhuma tela do sistema); só abrem com login e não são de uso da empresa
ROTAS_DO_FASTAPI = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}

# rota GET -> endereços que a abrem, com os ids dos dados de teste ({cli}, {loc}...). Um endereço pode ter filtros, ordenação, página e formato.
TELAS = {
    "/login": ["/login", "/login?erro=1", "/login?erro=bloqueado&espera=30"],
    "/saude": ["/saude"],
    "/relogio.json": ["/relogio.json"],
    "/conta": ["/conta", "/conta?msg=Senha+trocada.&tipo=success", "/conta?msg=A+senha+atual+est%C3%A1+incorreta.&tipo=danger"],
    "/": ["/"],
    "/clientes/buscar.json": ["/clientes/buscar.json?q=Cliente", "/clientes/buscar.json?q=a"],
    "/clientes/documento-repetido.json": ["/clientes/documento-repetido.json?cpf_cnpj=52998224725", "/clientes/documento-repetido.json?cpf_cnpj=&excluir=1", "/clientes/documento-repetido.json"],
    "/clientes": ["/clientes", "/clientes?q=Telas", "/clientes?filtro=inativo", "/clientes?filtro=pendente", "/clientes?ordenar=nome&direcao=desc&pagina=1"],
    "/clientes/novo": ["/clientes/novo"],
    "/clientes/{cliente_id}": ["/clientes/{cli}", "/clientes/{cli}?pagina=1"],
    "/clientes/{cliente_id}/editar": ["/clientes/{cli}/editar"],
    "/locacoes": ["/locacoes", "/locacoes?q=T-", "/locacoes?origem=migrado", "/locacoes?origem=sistema", "/locacoes?status_operacional=aberto", "/locacoes?status_financeiro=pendente",
                  "/locacoes?periodo=mes", "/locacoes?obra=Rua", "/locacoes?ordenar=valor&direcao=desc", "/locacoes?ordenar=cliente&direcao=asc&pagina=2"],
    "/locacoes/{locacao_id}": ["/locacoes/{loc}", "/locacoes/{loc_mig}"],
    "/locacoes/{locacao_id}/renovar/previa": ["/locacoes/{loc}/renovar/previa?periodo=semana&vezes=1", "/locacoes/{loc}/renovar/previa?periodo=mes&vezes=2", "/locacoes/{loc}/renovar/previa"],
    "/locacoes/{locacao_id}/relatorio/novo": ["/locacoes/{loc}/relatorio/novo", "/locacoes/{loc}/relatorio/novo?tipo=remessa", "/locacoes/{loc}/relatorio/novo?tipo=troca_parcial",
                                                "/locacoes/{loc}/relatorio/novo?tipo=assistencia_tecnica", "/locacoes/{loc}/relatorio/novo?tipo=devolucao_total"],
    "/locacoes/{locacao_id}/relatorio/simular": [
        "/locacoes/{loc}/relatorio/simular?tipo=devolucao_parcial&data_hora=2026-09-06T10:00&locacao_item_id={item}&quantidade=1&periodo=diaria",
        "/locacoes/{loc}/relatorio/simular?tipo=remessa&data_hora=2026-09-06T10:00"],
    "/locacoes/{locacao_id}/relatorio/{relatorio_id}": ["/locacoes/{loc}/relatorio/{rel}"],
    "/locacoes/{locacao_id}/relatorio/{relatorio_id}/editar": ["/locacoes/{loc}/relatorio/{rel}/editar"],
    "/equipamentos": ["/equipamentos", "/equipamentos?q=Gerador", "/equipamentos?status=disponivel"],
    "/equipamentos/novo": ["/equipamentos/novo"],
    "/equipamentos/{equip_id}/editar": ["/equipamentos/{equip}/editar", "/equipamentos/{equip_c}/editar"],
    "/equipamentos/{equip_id}/unidades/{unidade_id}": ["/equipamentos/{equip}/unidades/{unid}"],
    "/calculadora": ["/calculadora", "/calculadora?cliente_id={cli}", "/calculadora?locacao_id={loc}"],
    "/fornecedores": ["/fornecedores", "/fornecedores?q=Oficina", "/fornecedores?ordenar=razao_social&direcao=desc"],
    "/fornecedores/novo": ["/fornecedores/novo"],
    "/fornecedores/{fid}/editar": ["/fornecedores/{forn}/editar"],
    "/financeiro": ["/financeiro", "/financeiro?tab=receber", "/financeiro?tab=pagar", "/financeiro?tab=movimentacoes", "/financeiro?tab=receber&status_receber=aberto&periodo_receber=mes",
                    "/financeiro?tab=receber&ord_receber=valor&dir_receber=desc", "/financeiro?tab=receber&locacao_id={loc}"],
    "/financeiro/receber/{cid}/pagamento": ["/financeiro/receber/{cr}/pagamento"],
    "/financeiro/receber/{cid}/editar": ["/financeiro/receber/{cr_avulsa}/editar", "/financeiro/receber/{cr}/editar"],
    "/financeiro/pagar/{cid}/pagamento": ["/financeiro/pagar/{cp}/pagamento"],
    "/financeiro/pagar/{cid}/editar": ["/financeiro/pagar/{cp}/editar"],
    "/config/pecas": ["/config/pecas"],
    "/financeiro/movimentacao/{lancamento_id}/editar": ["/financeiro/movimentacao/{mov}/editar"],
    "/relatorios": ["/relatorios"],
    "/relatorios/clientes": ["/relatorios/clientes", "/relatorios/clientes?formato=csv", "/relatorios/clientes?formato=xlsx", "/relatorios/clientes?formato=pdf", "/relatorios/clientes?pagina=1", "/relatorios/clientes?situacao=inativos&restricao=com",
                              "/relatorios/clientes?situacao=ativos&restricao=sem&formato=xlsx", "/relatorios/clientes?situacao=lixo&restricao=lixo"],
    "/relatorios/locacoes": ["/relatorios/locacoes", "/relatorios/locacoes?inicio=2020-01-01&fim=2026-12-31", "/relatorios/locacoes?formato=csv", "/relatorios/locacoes?formato=xlsx&inicio=2020-01-01&fim=2026-12-31", "/relatorios/locacoes?formato=pdf", "/relatorios/locacoes?pagina=2",
                              "/relatorios/locacoes?cliente=silva&situacao=encerrado&pagamento=pago", "/relatorios/locacoes?cliente=50%25_x&situacao=pendente&formato=csv",
                              "/relatorios/locacoes?situacao=andamento&pagamento=cortesia&formato=pdf", "/relatorios/locacoes?situacao=lixo&pagamento=lixo"],
    "/relatorios/equipamentos-mais-alugados": ["/relatorios/equipamentos-mais-alugados", "/relatorios/equipamentos-mais-alugados?formato=csv", "/relatorios/equipamentos-mais-alugados?formato=xlsx", "/relatorios/equipamentos-mais-alugados?formato=pdf"],
    "/relatorios/inadimplencia": ["/relatorios/inadimplencia", "/relatorios/inadimplencia?formato=csv", "/relatorios/inadimplencia?formato=xlsx", "/relatorios/inadimplencia?formato=pdf"],
    "/relatorios/faturamento": ["/relatorios/faturamento", "/relatorios/faturamento?inicio=2020-01-01&fim=2026-12-31", "/relatorios/faturamento?formato=csv", "/relatorios/faturamento?formato=xlsx", "/relatorios/faturamento?formato=pdf&inicio=2020-01-01&fim=2026-12-31"],
    "/relatorios/equipamentos-em-campo": ["/relatorios/equipamentos-em-campo", "/relatorios/equipamentos-em-campo?formato=csv", "/relatorios/equipamentos-em-campo?formato=xlsx",
                                          "/relatorios/equipamentos-em-campo?formato=pdf"],
    "/relatorios/devolucoes-vencidas": ["/relatorios/devolucoes-vencidas", "/relatorios/devolucoes-vencidas?formato=csv", "/relatorios/devolucoes-vencidas?formato=xlsx",
                                        "/relatorios/devolucoes-vencidas?formato=pdf"],
    "/relatorios/vendas-de-acessorios": ["/relatorios/vendas-de-acessorios", "/relatorios/vendas-de-acessorios?inicio=2020-01-01&fim=2026-12-31", "/relatorios/vendas-de-acessorios?formato=csv",
                                         "/relatorios/vendas-de-acessorios?formato=xlsx", "/relatorios/vendas-de-acessorios?formato=pdf"],
    "/relatorios/contas-a-pagar-vencidas": ["/relatorios/contas-a-pagar-vencidas", "/relatorios/contas-a-pagar-vencidas?formato=csv", "/relatorios/contas-a-pagar-vencidas?formato=xlsx",
                                            "/relatorios/contas-a-pagar-vencidas?formato=pdf"],
    "/relatorios/faturamento-equipamentos": ["/relatorios/faturamento-equipamentos", "/relatorios/faturamento-equipamentos?formato=csv", "/relatorios/faturamento-equipamentos?formato=xlsx", "/relatorios/faturamento-equipamentos?formato=pdf"],
    "/relatorios/resumo-de-locacao": ["/relatorios/resumo-de-locacao", "/relatorios/resumo-de-locacao?busca=Cliente", "/relatorios/resumo-de-locacao?busca=nenhum+cliente+assim",
                                      "/relatorios/resumo-de-locacao?cliente={cli}", "/relatorios/resumo-de-locacao?cliente={cli}&inicio=2020-01-01&fim=2026-12-31"],
    "/relatorios/resumo-de-locacao/clientes.json": ["/relatorios/resumo-de-locacao/clientes.json", "/relatorios/resumo-de-locacao/clientes.json?busca=Cliente"],
    "/pendencias": ["/pendencias", "/pendencias?tipo=locacao", "/pendencias?tipo=cliente", "/pendencias?tipo=locacao_item", "/pendencias?situacao=resolvidos", "/pendencias?de=2010&ate=2030&ordem=recentes",
                    "/pendencias?ordem=cliente", "/pendencias?motivo=Contrato%20migrado%20com%20pend%C3%AAncia&de=2000"],
    "/pendencias/unir": ["/pendencias/unir?manter={cli}&unir=99999999"],          # a conferência da união de cadastros (aqui com o cadastro a unir que não existe: abre a tela com o motivo)
    "/config": ["/config"],
    "/config/atividade": ["/config/atividade"],
    "/config/importar-planilha": ["/config/importar-planilha", "/config/importar-planilha?msg=Importa%C3%A7%C3%A3o+feita.&tipo=success"],
    "/config/importar-planilha/modelo.xlsx": ["/config/importar-planilha/modelo.xlsx"],
    "/config/backups/{nome}/baixar": ["/config/backups/{backup}/baixar"],
    "/busca-global.json": ["/busca-global.json?q=Cliente", "/busca-global.json?q=T-", "/busca-global.json?q=Gerador", "/busca-global.json?q=a", "/busca-global.json?q=Oficina"],
    "/manutencao": ["/manutencao"],
    "/manutencao/os": ["/manutencao/os", "/manutencao/os?status=abertas", "/manutencao/os?status=todas&q=Gerador", "/manutencao/os?tipo=corretiva&prioridade=media"],
    "/manutencao/os/nova": ["/manutencao/os/nova", "/manutencao/os/nova?equipamento_id={equip}&unidade_id={unid}&tipo=corretiva", "/manutencao/os/nova?locacao_id={loc}"],
    "/manutencao/os/{os_id}": ["/manutencao/os/{os}"],
    "/manutencao/planos": ["/manutencao/planos", "/manutencao/planos?situacao=vencida", "/manutencao/planos?q=oleo"],
    "/manutencao/planos/novo": ["/manutencao/planos/novo", "/manutencao/planos/novo?equipamento_id={equip}&unidade_id={unid}"],
    "/manutencao/planos/{plano_id}/editar": ["/manutencao/planos/{plano}/editar"],
    "/manutencao/indicadores": ["/manutencao/indicadores", "/manutencao/indicadores?periodo=ano", "/manutencao/indicadores?periodo=6"],
}

TIPOS_ESPERADOS = {".json": "application/json", "formato=csv": "text/csv", "formato=xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "modelo.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "formato=pdf": "application/pdf"}


def _rotas(metodo):
    return sorted({r.path for r in rotas_planas(app) if hasattr(r, "methods") and metodo in r.methods and r.path not in ROTAS_DO_FASTAPI})


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))
        self.ids = montar_dados(self)

    def _abrir(self, caminho, cookie=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=60)
        try:
            conn.request("GET", caminho, headers={"Cookie": f"locacao_sessao={self.token}"} if cookie else {})
            r = conn.getresponse()
            return r.status, r.getheader("Content-Type") or "", r.getheader("Location") or "", r.read().decode("utf-8", "replace")
        finally:
            conn.close()


class TestToda_rota_GET_tem_tela_na_lista(unittest.TestCase):
    def test_a_lista_cobre_exatamente_as_rotas_que_o_sistema_registra(self):
        registradas, listadas = set(_rotas("GET")), set(TELAS)
        self.assertEqual(sorted(registradas - listadas), [], "rota GET nova sem abertura neste teste: acrescente a linha dela em TELAS")
        self.assertEqual(sorted(listadas - registradas), [], "a lista abre uma rota que não existe mais")

    def test_cada_rota_tem_ao_menos_um_endereco(self):
        for rota, enderecos in TELAS.items():
            self.assertTrue(enderecos, rota)


class TestTodasAsTelasAbrem(_Base):
    def test_cada_endereco_abre_sem_erro_e_sem_modelo_por_preencher(self):
        total = 0
        for rota, enderecos in TELAS.items():
            for modelo in enderecos:
                caminho = modelo.format(**self.ids)
                with self.subTest(caminho=re.sub(r"\d{6,}", "N", caminho)):
                    status, tipo, local, corpo = self._abrir(caminho)
                    total += 1
                    self.assertEqual(status, 200, f"{caminho} -> {status} {local[:120]}")
                    for marca, esperado in TIPOS_ESPERADOS.items():
                        if marca in caminho:
                            self.assertTrue(tipo.startswith(esperado), f"{caminho}: tipo {tipo}")
                    if tipo.startswith("text/html"):
                        sem_cabecalho = tabelas_sem_cabecalho(corpo)
                        self.assertEqual(sem_cabecalho, [], f"{caminho}: tabela sem cabeçalho (uma tabela de lista tem <thead>; a de rótulo e valor, <th scope=\"row\" na primeira coluna): {sem_cabecalho}")
                        sem_campo, repetidos = problemas_de_rotulos(corpo)
                        self.assertEqual(avisos_sem_papel(corpo), [], f"{caminho}: aviso sem o papel que o leitor de tela anuncia (role=\"alert\" no vermelho, role=\"status\" nos outros)")
                        self.assertEqual(botoes_de_apagar_sem_pergunta(corpo), [], f"{caminho}: botão que apaga, cancela ou desfaz sem a pergunta `data-confirma` (o servidor exige a confirmação e o botão ficaria sem saída)")
                        self.assertEqual(etiquetas_sem_forma(corpo), [], f"{caminho}: etiqueta colorida sem a classe-base `pill` (sem ela não há forma, nem a borda do alto contraste do Windows)")
                        self.assertEqual(campos_com_limite_errado(corpo), [], f"{caminho}: campo de texto sem o limite do servidor (maxlength=\"{{{{ limite_do_campo('nome') }}}}\"; ver LIMITE_POR_CAMPO)")
                        self.assertEqual(problemas_de_estrutura(corpo), [], f"{caminho}: HTML mal montado (tag que não fecha, formulário dentro de formulário, cabeçalho com o resto da página dentro)")
                        sem_nome = controles_sem_nome(corpo)
                        self.assertEqual(sem_nome, [], f"{caminho}: campo ou botão sem nome próprio (rótulo, aria-label ou texto; placeholder e title não contam): {sem_nome}")
                        self.assertEqual(sem_campo, [], f"{caminho}: rótulo que aponta para um campo que não existe")
                        self.assertEqual(repetidos, [], f"{caminho}: id repetido na mesma página")
                        self.assertNotIn("{{", corpo, f"{caminho}: modelo por preencher")
                        self.assertNotIn("{%", corpo, f"{caminho}: modelo por preencher")
                        self.assertNotIn("Traceback", corpo, caminho)
                        self.assertNotIn("Algo deu errado", corpo, caminho)
                        self.assertEqual(problemas_do_javascript(corpo), [], f"{caminho}: JavaScript dentro da tela (ou bloco de dados inválido)")
        self.assertGreaterEqual(total, 100)

    def test_cada_rota_tem_um_nome_de_aba_so_dela(self):
        """PAD-08 da análise do frontend de 16/11/2026: o nome da aba do navegador (<title>) era igual em rotas diferentes ("Clientes" na lista e no relatório de Documentos; "Registrar pagamento"
        e "Editar conta" para receber e para pagar): quem tem várias abas abertas não sabia qual era qual. Escolha do dono (17/11/2026, entre opções): só o nome da ABA muda; o título na tela, o
        cartão em Documentos e os botões do Financeiro seguem como estavam."""
        por_titulo, abas = {}, {}
        for rota, enderecos in TELAS.items():
            for modelo in enderecos:
                status, tipo, _local, corpo = self._abrir(modelo.format(**self.ids))
                achou = re.search(r"<title>(.*?)</title>", corpo, re.S) if status == 200 and tipo.startswith("text/html") else None
                if achou:
                    titulo = re.sub(r"\s+", " ", achou.group(1)).strip().replace(" — Sistema de Locação", "")
                    por_titulo.setdefault(titulo, set()).add(rota)
                    abas.setdefault(rota, titulo)
                    break
        repetidos = {titulo: sorted(rotas) for titulo, rotas in por_titulo.items() if len(rotas) > 1}
        self.assertEqual(repetidos, {}, "duas rotas com o mesmo nome de aba")
        self.assertGreaterEqual(len(abas), 40)
        esperado = {"/relatorios/clientes": "Relatório de clientes", "/clientes": "Clientes", "/financeiro/receber/{cid}/pagamento": "Registrar recebimento",
                    "/financeiro/pagar/{cid}/pagamento": "Registrar pagamento a fornecedor", "/financeiro/receber/{cid}/editar": "Editar conta a receber", "/financeiro/pagar/{cid}/editar": "Editar conta a pagar"}
        for rota, titulo in esperado.items():
            self.assertEqual(abas.get(rota), titulo, rota)

    def test_o_readme_traz_a_regra_do_nome_da_aba(self):
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Nome da aba do navegador**")[1].split("\n- **")[0]
        for esperado in ("<title>", "titulo_da_aba", "Registrar recebimento", "tests/test_abertura_de_todas_as_telas.py"):
            self.assertIn(esperado, trecho)

    def test_so_a_aba_mudou_o_titulo_na_tela_e_o_cartao_continuam(self):
        i = self.ids
        relatorio = self._abrir("/relatorios/clientes")[3]
        self.assertIn("<h1>Clientes</h1>", relatorio)
        self.assertIn('href="/relatorios/clientes"', self._abrir("/relatorios")[3])
        self.assertIn("<h1>Registrar pagamento</h1>", self._abrir(f"/financeiro/receber/{i['cr']}/pagamento")[3])
        self.assertIn("<h1>Registrar pagamento</h1>", self._abrir(f"/financeiro/pagar/{i['cp']}/pagamento")[3])

    def test_as_telas_mostram_os_dados_montados(self):
        i = self.ids
        self.assertIn("Cliente Telas", self._abrir("/clientes")[3])
        self.assertIn(f"/locacoes/{i['loc']}", self._abrir("/locacoes")[3])
        self.assertIn("Gerador Telas", self._abrir("/equipamentos")[3])
        self.assertIn("Oficina Telas", self._abrir("/fornecedores")[3])
        self.assertIn("Troca de óleo", self._abrir("/manutencao/planos")[3])
        self.assertIn("não liga", self._abrir(f"/manutencao/os/{i['os']}")[3])
        self.assertIn("caixa avulso", self._abrir("/financeiro?tab=movimentacoes")[3])
        self.assertIn("Contrato migrado com pendência", self._abrir("/pendencias")[3])
        self.assertIn(i["backup"], self._abrir("/config")[3])
        self.assertIn("Visão geral", self._abrir("/")[3])

    def test_a_busca_global_acha_cada_tipo_de_registro(self):
        import json
        for termo in ("Cliente Telas", "Gerador Telas", "Oficina Telas"):
            status, tipo, _, corpo = self._abrir("/busca-global.json?q=" + termo.replace(" ", "%20"))
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(corpo), termo)

    def test_o_csv_de_cada_relatorio_tem_cabecalho_e_linhas(self):
        for caminho in ("/relatorios/clientes", "/relatorios/locacoes", "/relatorios/equipamentos-mais-alugados"):
            status, tipo, _, corpo = self._abrir(caminho + "?formato=csv")
            self.assertEqual(status, 200)
            self.assertGreaterEqual(len(corpo.strip().splitlines()), 2, caminho)

    def test_baixar_backup_que_nao_existe_volta_com_mensagem(self):
        status, _, local, _ = self._abrir("/config/backups/nao_existe.db/baixar")
        self.assertEqual(status, 303)
        self.assertIn("/config", local)


class TestNadaAbreSemLogin(_Base):
    def _preencher(self, rota):
        return re.sub(r"\{(\w+)\}", "1", rota)

    def test_toda_rota_get_sem_cookie_manda_para_o_login(self):
        for rota in _rotas("GET"):
            if rota in ("/login", "/saude"):          # /saude abre sem login de propósito (e não mostra dado nenhum: ver tests/test_saude_e_acesso.py)
                continue
            with self.subTest(rota=rota):
                status, _, local, _ = self._abrir(self._preencher(rota), cookie=False)
                self.assertEqual((status, local), (303, "/login"), rota)

    def test_toda_rota_post_sem_cookie_manda_para_o_login_e_nao_grava(self):
        antes = {t: self._um(f"SELECT COUNT(*) FROM {t}") for t in ("clientes", "locacoes", "contas_receber", "movimentacoes", "equipamentos")}
        for rota in _rotas("POST"):
            if rota == "/login":
                continue
            with self.subTest(rota=rota):
                conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
                try:
                    conn.request("POST", self._preencher(rota), body="nome=x&valor=1", headers={"Content-Type": "application/x-www-form-urlencoded"})
                    r = conn.getresponse()
                    r.read()
                    self.assertEqual((r.status, r.getheader("Location")), (303, "/login"), rota)
                finally:
                    conn.close()
        depois = {t: self._um(f"SELECT COUNT(*) FROM {t}") for t in antes}
        self.assertEqual(depois, antes)

    def test_cookie_falso_tambem_nao_entra(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/clientes", headers={"Cookie": "locacao_sessao=token-que-nao-existe"})
            r = conn.getresponse()
            r.read()
            self.assertEqual((r.status, r.getheader("Location")), (303, "/login"))
        finally:
            conn.close()

    def test_os_arquivos_estaticos_abrem_sem_login(self):
        status, tipo, _, _ = self._abrir("/static/css/style.css", cookie=False)
        self.assertEqual(status, 200)
        self.assertIn("css", tipo)


if __name__ == "__main__":
    unittest.main()
