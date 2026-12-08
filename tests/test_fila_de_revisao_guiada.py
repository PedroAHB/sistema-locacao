"""Testes da análise da Fila de revisão de 11/11/2026 (depois do MEL-08): o guia de cada motivo, a busca, os outros problemas da mesma ficha, os repetidos lado a lado, as partes da pendência
composta, a correção feita na própria linha (data, número e equipamento), a ligação de vários itens de uma vez pelo mesmo texto e a Fila que se limpa sozinha quando o dado é corrigido.

A análise de uma fila real mostrou: itens repetidos entre "Contrato sem data"/"Contrato sem número" e a pendência composta do mesmo contrato; corrigir a data na ficha não
resolvia "Contrato sem data" e corrigir o número não resolvia nada; os 57 itens "não mapeados" tinham só 29 textos diferentes ("Suportes" 17 vezes); nenhuma linha dizia o que fazer.

O que se trava aqui:
- o guia (app/utils/guia_da_revisao.py) cobre todo motivo que o sistema grava, tem os campos de que a tela precisa, e um motivo desconhecido cai no padrão (grupo "Outros");
- a tela: os grupos "faltam / errados / repetidos", a explicação do motivo escolhido, a busca (nome, número, item, texto; sinais % e _ valem como letras), "Também nesta ficha", a tabela que compara os
  cadastros e os contratos citados, as partes da pendência composta, os campos de correção ligados aos formulários pelo atributo form e o que a Fila não corrige (contrato do sistema);
- `POST /pendencias/{id}/corrigir`: confere antes de gravar, só para contrato da planilha, o que depende do dado sai junto, o contexto da tela (filtro, busca, página) volta;
- `POST /pendencias/ligar-descricao`: só textos com letras e dois ou mais itens, o número visto na tela, o equipamento do catálogo, a Atividade;
- as três rotas da ficha do contrato (data, número, equipamento) limpam a Fila do mesmo jeito que a própria Fila.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_fila_de_revisao_guiada
"""
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.routers import pendencias  # noqa: E402
from app.utils import GUIA, GUIA_PADRAO, CATEGORIAS, guia_do_motivo, motivos_por_categoria  # noqa: E402
from tests.ajuda_servidor import BaseComServidor  # noqa: E402
from tools.limpeza import limpeza as L  # noqa: E402

CPF_A = "111.444.777-35"          # os documentos de exemplo que o teste de dados reais aceita
CNPJ_A = "11.222.333/0001-81"
HOJE = date.today()


class TestGuiaDosMotivos(unittest.TestCase):
    MOTIVOS_DA_LIMPEZA = (L.MOTIVO_DUPLICADO, L.MOTIVO_DOCUMENTO_DE_OUTRO, L.MOTIVO_CONTRATO_REPETIDO, L.MOTIVO_SEM_DATA, L.MOTIVO_SEM_NUMERO, L.MOTIVO_SEM_ITENS, L.MOTIVO_ANO_DESTOA,
                          L.MOTIVO_ITEM_INVALIDO, L.MOTIVO_NOME_LONGO, L.MOTIVO_TIPO_TROCADO)
    MOTIVOS_DA_IMPORTACAO = (("MOTIVO_ITEM_NAO_MAPEADO", "Item não mapeado ao catálogo"), ("MOTIVO_CONTRATO_COM_PENDENCIA", "Contrato migrado com pendência"),
                             ("MOTIVO_SEM_ITENS", "Contrato migrado sem nenhum item"))
    MOTIVOS_DA_MIGRACAO = tuple(texto for _nome, texto in MOTIVOS_DA_IMPORTACAO)

    def test_todo_motivo_que_o_sistema_grava_tem_guia(self):
        for motivo in self.MOTIVOS_DA_LIMPEZA + self.MOTIVOS_DA_MIGRACAO:
            self.assertIn(motivo, GUIA, f"{motivo!r} grava na Fila mas o guia não o conhece")

    def test_os_motivos_da_importacao_estao_mesmo_no_codigo_que_os_grava(self):
        import app.utils.guia_da_revisao as guia_mod
        fonte = (RAIZ / "app" / "importacao.py").read_text(encoding="utf-8")
        for nome, texto in self.MOTIVOS_DA_IMPORTACAO:
            with self.subTest(motivo=texto):
                self.assertEqual(getattr(guia_mod, nome), texto)
                self.assertIn(f"_pendencia(conn, ", fonte)
                self.assertRegex(fonte, rf"_pendencia\(conn, \"locacao(_item)?\", [^,]+, {nome},", f"{texto!r} não é mais gravado pela importação: tire do teste")

    def test_cada_guia_tem_o_que_a_tela_precisa(self):
        categorias = {chave for chave, _n, _f in CATEGORIAS}
        for motivo, g in list(GUIA.items()) + [("(padrão)", GUIA_PADRAO)]:
            with self.subTest(motivo=motivo):
                self.assertIn(g["categoria"], categorias)
                self.assertIn(g["acao"], (None, "data", "numero", "equipamento", "partes"))
                self.assertIn(g["comparar"], (None, "cliente", "contrato"))
                for chave in ("o_que_e", "o_que_fazer", "resolver"):
                    self.assertTrue(g[chave].strip(), chave)
                self.assertIsInstance(g["ordem"], int)

    def test_a_ordem_dentro_de_cada_grupo_nao_se_repete(self):
        for chave, _n, _f in CATEGORIAS:
            ordens = [g["ordem"] for g in GUIA.values() if g["categoria"] == chave]
            self.assertEqual(len(ordens), len(set(ordens)), chave)

    def test_motivo_desconhecido_cai_no_padrao_e_no_grupo_outros(self):
        self.assertIs(guia_do_motivo("Um motivo que ninguém conhece"), GUIA_PADRAO)
        self.assertIs(guia_do_motivo(None), GUIA_PADRAO)
        grupos = motivos_por_categoria([{"motivo": "Um motivo que ninguém conhece", "c": 3}])
        self.assertEqual([(c, [m["motivo"] for m in ms]) for c, _n, _f, ms in grupos], [("outros", ["Um motivo que ninguém conhece"])])

    def test_os_grupos_saem_na_ordem_do_guia_e_so_os_que_tem_motivo(self):
        motivos = [{"motivo": m, "c": c} for m, c in (("Possível cliente duplicado", 25), ("Contrato sem data", 28), ("Item não mapeado ao catálogo", 57), ("Nome de cliente muito longo", 5), ("Contrato sem número", 7))]
        grupos = motivos_por_categoria(motivos)
        self.assertEqual([c for c, _n, _f, _m in grupos], ["faltam", "errados", "repetidos"])
        self.assertEqual([m["motivo"] for m in grupos[0][3]], ["Contrato sem data", "Contrato sem número", "Item não mapeado ao catálogo"])    # a ordem do guia, não a do tamanho

    def test_o_guia_so_promete_o_que_o_sistema_faz(self):
        """Os motivos com correção na própria Fila são exatamente os que têm rota para corrigir; os que comparam têm a tabela."""
        com_acao = {m for m, g in GUIA.items() if g["acao"]}
        self.assertEqual(com_acao, {"Contrato sem data", "Contrato sem número", "Item não mapeado ao catálogo", "Item de contrato com descrição inválida", "Contrato migrado com pendência",
                                    "Ano do contrato destoa dos vizinhos"})
        self.assertEqual({m for m, g in GUIA.items() if g["comparar"]}, {"Possível cliente duplicado", "Documento da planilha já é de outro cadastro", "Possível contrato repetido"})


class _Base(BaseComServidor):
    # ---- dados de teste
    def _motivo_novo(self, rotulo="Motivo"):
        return f"{rotulo} {self._n()}"

    def _pendencia(self, tipo, entidade_id, motivo, detalhes=""):
        return self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES (?, ?, ?, ?) RETURNING id", tipo, entidade_id, motivo, detalhes)[0][0]

    def _contrato(self, numero=None, cliente=None, origem="migrado", data="2020-05-10", revisao="pendente", numero_original=None):
        cliente = cliente or self._cliente()
        return self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_contrato, numero_original, data_evento, status_revisao) VALUES (?, ?, 'encerrado', ?, ?, ?, ?) RETURNING id",
                         cliente, origem, numero if numero_original is None else None, numero_original, data, revisao)[0][0]

    def _item(self, contrato, descricao="Item", equipamento=None):
        return self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, equipamento_id, quantidade) VALUES (?, ?, ?, 1) RETURNING id", contrato, descricao, equipamento)[0][0]

    def _aberta(self, pid):
        return self._um("SELECT resolvido FROM revisao_pendente WHERE id=?", pid) == 0

    def _selo(self, contrato):
        return self._um("SELECT status_revisao FROM locacoes WHERE id=?", contrato)

    # ---- a tela
    def _tela(self, consulta=""):
        return self._pedido("GET", "/pendencias" + consulta).corpo

    def _linha(self, corpo, pid):
        """O trecho HTML da linha da tabela do item `pid` (da caixinha dele até o fim da linha)."""
        achado = re.search(r'<tr>\s*<td><input type="checkbox" name="ids" value="%d".*?formaction="/pendencias/%d/resolver".*?</tr>' % (pid, pid), corpo, re.S)
        self.assertIsNotNone(achado, f"o item {pid} não está na tela")
        return achado.group(0)

    @staticmethod
    def _ids(corpo):
        return [int(i) for i in re.findall(r'name="ids" value="(\d+)"', corpo)]

    def _corrigir(self, pid, acao, valor, **contexto):
        return self._pedido("POST", f"/pendencias/{pid}/corrigir", {"acao": acao, "valor": valor, **contexto})

    def _atividade(self, chamada):
        with self.assertLogs("locacao", level="WARNING") as capturado:
            __import__("logging").getLogger("locacao").warning("(marca de início do teste)")
            chamada()
        return [r.getMessage() for r in capturado.records if r.getMessage().startswith("[ATIVIDADE]")]


class TestBusca(_Base):
    def _dados(self):
        motivo = self._motivo_novo("Busca")
        cliente = self._cliente("Dona Aparecida Nunes")
        contrato = self._contrato("CT-BUSCA-777", cliente)
        item = self._item(contrato, "Cavalete fachadeiro raro")
        p_cli = self._pendencia("cliente", self._cliente("Joaquim 50% Silva_Filho"), motivo, "Texto de teste com unicórnio dentro")
        p_loc = self._pendencia("locacao", contrato, motivo, "sem data")
        p_item = self._pendencia("locacao_item", item, motivo, "Detalhe sem a descrição do item")
        return motivo, p_cli, p_loc, p_item

    def _achados(self, motivo, q):
        return self._ids(self._tela(f"?motivo={quote(motivo)}&q={quote(q)}"))

    def test_acha_pelo_nome_do_cliente_pelo_numero_pelo_item_e_pelo_texto(self):
        motivo, p_cli, p_loc, p_item = self._dados()
        self.assertEqual(self._achados(motivo, "Aparecida"), [p_item, p_loc] if p_item > p_loc else [p_loc, p_item])      # o cliente do contrato acha o contrato e o item dele
        self.assertEqual(sorted(self._achados(motivo, "CT-BUSCA-777")), sorted([p_loc, p_item]))
        self.assertEqual(self._achados(motivo, "fachadeiro raro"), [p_item])                      # só a descrição do item tem esse texto
        self.assertEqual(self._achados(motivo, "unicórnio"), [p_cli])

    def test_nao_diferencia_maiuscula_nem_acento(self):
        motivo, p_cli, p_loc, p_item = self._dados()
        self.assertEqual(self._achados(motivo, "UNICÓRNIO"), [p_cli])
        self.assertEqual(self._achados(motivo, "unicornio"), [p_cli])                 # sem o acento
        self.assertEqual(self._achados(motivo, "UNICORNIO"), [p_cli])
        self.assertEqual(sorted(self._achados(motivo, "aparecida NUNES")), sorted([p_loc, p_item]))
        self.assertEqual(sorted(self._achados(motivo, "ct-busca-777")), sorted([p_loc, p_item]))

    def test_sinais_de_percentual_e_sublinhado_valem_como_letras(self):
        motivo, p_cli, _l, _i = self._dados()
        self.assertEqual(self._achados(motivo, "50%"), [p_cli])
        self.assertEqual(self._achados(motivo, "Silva_Filho"), [p_cli])
        self.assertEqual(self._achados(motivo, "Silva Filho"), [])                    # o "_" não vale por "qualquer letra"
        self.assertEqual(self._achados(motivo, "%"), [p_cli])                         # e o "%" sozinho não traz tudo: só o que tem o sinal
        self.assertEqual(self._achados(motivo, "_"), [p_cli])

    def test_o_que_nao_acha_diz_que_nao_ha(self):
        motivo, *_ = self._dados()
        corpo = self._tela(f"?motivo={quote(motivo)}&q=nada-disso-existe")
        self.assertEqual(self._ids(corpo), [])
        self.assertIn("Nenhum item na fila com este filtro.", corpo)
        self.assertIn("0 itens combinam com “nada-disso-existe”.", corpo)

    def test_a_contagem_usa_o_singular_e_o_plural(self):
        motivo, *_ = self._dados()
        self.assertIn("1 item combina com “unicórnio”.", re.sub(r"\s+", " ", self._tela(f"?motivo={quote(motivo)}&q=unic%C3%B3rnio")))
        self.assertIn("2 itens combinam com “CT-BUSCA-777”.", self._tela(f"?motivo={quote(motivo)}&q=CT-BUSCA-777"))

    def test_com_busca_some_o_guia_e_a_tela_guarda_a_busca_nos_formularios(self):
        motivo, p_cli, *_ = self._dados()
        corpo = self._tela(f"?motivo={quote(motivo)}&q=unic%C3%B3rnio")
        self.assertNotIn('id="guia-da-fila"', corpo)
        self.assertRegex(corpo, r'<input id="campo-busca-da-fila" type="search" name="q" value="unicórnio" maxlength="100"')        # o campo de busca volta preenchido
        lote = re.search(r'<form method="post" action="/pendencias/resolver-lote" id="form-lote">.*?<div class="table-wrap">', corpo, re.S).group(0)
        self.assertIn('<input type="hidden" name="q" value="unicórnio">', lote)
        self.assertIn(f'name="q" value="unicórnio"', corpo)
        self.assertRegex(corpo, r'<a class="btn btn-ghost" href="/pendencias\?motivo=[^"]*">Limpar busca</a>')

    def test_a_busca_vale_em_todos_os_motivos_e_o_guia_volta_sem_ela(self):
        self._dados()
        com = self._tela("?q=unic%C3%B3rnio")
        self.assertNotIn('id="guia-da-fila"', com)
        self.assertIn('id="guia-da-fila"', self._tela())
        self.assertNotIn('name="q" value="unic', self._tela())

    def test_busca_enorme_ou_so_de_espacos_vale_como_sem_busca(self):
        self._dados()
        for q in ("   ", "x" * 150):
            corpo = self._tela("?q=" + quote(q))
            self.assertNotIn("resultado-da-busca", corpo, q[:5])
            self.assertIn('id="guia-da-fila"', corpo)

    def test_as_paginas_guardam_a_busca(self):
        motivo = self._motivo_novo("Muitos")
        for i in range(45):
            self._pendencia("cliente", self._cliente(f"Cliente da série {i:02d}"), motivo)
        corpo = self._tela(f"?motivo={quote(motivo)}&q=s%C3%A9rie")
        self.assertRegex(corpo, r'href="\?motivo=[^"]*&(amp;)?q=s%C3%A9rie&(amp;)?pagina=2"')
        self.assertEqual(len(self._ids(corpo)), pendencias.PAGE_SIZE)


class TestResumoDoAlto(_Base):
    def _fila_limpa(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1")

    def _resumo(self):
        return re.sub(r"\s+", " ", re.search(r'<div class="faint[^"]*" id="resumo-da-fila"[^>]*>(.*?)</div>', self._tela(), re.S).group(1)).strip()

    def test_diz_quantos_itens_e_em_quantas_fichas(self):
        self._fila_limpa()
        cliente = self._cliente()
        contrato = self._contrato("CT-RESUMO")
        item = self._item(contrato, "Peça")
        self._pendencia("cliente", cliente, self._motivo_novo())
        self._pendencia("locacao", contrato, self._motivo_novo())
        self._pendencia("locacao_item", item, self._motivo_novo())                       # o contrato e o item dele são a mesma ficha
        self.assertEqual(self._resumo(), "3 itens abertos em 2 fichas (clientes e contratos).")

    def test_no_singular(self):
        self._fila_limpa()
        self._pendencia("cliente", self._cliente(), self._motivo_novo())
        self.assertEqual(self._resumo(), "1 item aberto em 1 ficha (clientes e contratos).")

    def test_fila_vazia_diz_zero_itens(self):
        self._fila_limpa()
        self.assertEqual(self._resumo(), "0 itens abertos.")

    def test_o_mesmo_cliente_com_dois_problemas_e_uma_ficha_so(self):
        self._fila_limpa()
        cliente = self._cliente()
        self._pendencia("cliente", cliente, self._motivo_novo())
        self._pendencia("cliente", cliente, self._motivo_novo())
        self.assertEqual(self._resumo(), "2 itens abertos em 1 ficha (clientes e contratos).")


class TestOutrosProblemasEComparacao(_Base):
    def test_a_linha_diz_os_outros_problemas_da_mesma_ficha(self):
        m1, m2 = self._motivo_novo("Um"), self._motivo_novo("Dois")
        contrato = self._contrato("CT-DUPLO")
        item = self._item(contrato, "Peça")
        p1, p2 = self._pendencia("locacao", contrato, m1), self._pendencia("locacao_item", item, m2)
        corpo = self._tela("?motivo=" + quote(m1))
        linha = self._linha(corpo, p1)
        self.assertIn("Também nesta ficha:", linha)
        self.assertIn(f'<span class="pill pill-muted">{m2}</span>', linha)
        self.assertNotIn(f'<span class="pill pill-muted">{m1}</span>', linha)                      # o próprio motivo não se repete
        self.assertIn(f'<span class="pill pill-muted">{m1}</span>', self._linha(self._tela("?motivo=" + quote(m2)), p2))

    def test_ficha_com_um_problema_so_nao_tem_a_linha(self):
        m = self._motivo_novo()
        p = self._pendencia("cliente", self._cliente(), m)
        self.assertNotIn("Também nesta ficha", self._linha(self._tela("?motivo=" + quote(m)), p))

    def test_cliente_e_contrato_nao_se_misturam_na_mesma_ficha(self):
        m1, m2 = self._motivo_novo("Cli"), self._motivo_novo("Loc")
        cliente = self._cliente()
        contrato = self._contrato("CT-DO-CLIENTE", cliente)
        p1, _p2 = self._pendencia("cliente", cliente, m1), self._pendencia("locacao", contrato, m2)
        self.assertNotIn("Também nesta ficha", self._linha(self._tela("?motivo=" + quote(m1)), p1))

    def test_cliente_e_contrato_com_o_mesmo_numero_de_id_nao_sao_a_mesma_ficha(self):
        m1, m2, m3 = self._motivo_novo("Cli"), self._motivo_novo("Loc"), self._motivo_novo("Item")
        numero = 880000 + int(self._n().split("-")[1])
        self._sql("INSERT INTO clientes (id, nome, origem) VALUES (?, 'Cliente de id igual', 'sistema')", numero)
        self._sql("INSERT INTO locacoes (id, cliente_id, origem, status_operacional, numero_contrato) VALUES (?, ?, 'migrado', 'encerrado', 'CT-ID-IGUAL')", numero, numero)
        item = self._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Peça', 1) RETURNING id", numero)[0][0]
        p_cli, p_loc, p_item = self._pendencia("cliente", numero, m1), self._pendencia("locacao", numero, m2), self._pendencia("locacao_item", item, m3)
        self.assertNotIn("Também nesta ficha", self._linha(self._tela("?motivo=" + quote(m1)), p_cli))          # o cliente 880xxx não é o contrato 880xxx
        self.assertIn(m3, self._linha(self._tela("?motivo=" + quote(m2)), p_loc))                                   # mas o item É do contrato
        self.assertNotIn(m1, self._linha(self._tela("?motivo=" + quote(m2)), p_loc))
        self.assertIn(m2, self._linha(self._tela("?motivo=" + quote(m3)), p_item))

    def test_cadastros_repetidos_aparecem_lado_a_lado(self):
        a = self._sql("INSERT INTO clientes (nome, cpf_cnpj, cidade, tipo_pessoa, origem) VALUES ('Maria Souza', ?, 'Campinas', 'PF', 'sistema') RETURNING id", CPF_A)[0][0]
        b = self._sql("INSERT INTO clientes (nome, cidade, ativo, origem) VALUES ('Maria Souza', 'Sorocaba', 0, 'sistema') RETURNING id")[0][0]
        self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 99999-1111')", a)
        self._contrato("CT-DA-MARIA", a)
        p = self._pendencia("cliente", a, L.MOTIVO_DUPLICADO, f"O mesmo nome está em 2 cadastros ativos: [cliente:{a}] (1 contrato), [cliente:{b}] (0 contratos).")
        linha = self._linha(self._tela("?motivo=" + quote(L.MOTIVO_DUPLICADO)), p)
        tabela = re.search(r'<div class="table-wrap fila-comparar">.*?</table>', linha, re.S).group(0)
        self.assertEqual(re.findall(r'<a href="/clientes/(\d+)"><strong>', tabela), [str(a), str(b)])
        self.assertIn("(este item)", tabela)
        self.assertEqual(tabela.count("(este item)"), 1)
        self.assertIn(CPF_A, tabela)
        self.assertIn("(19) 99999-1111", tabela)
        self.assertIn("Campinas", tabela)
        self.assertIn("Sorocaba", tabela)
        self.assertIn('<span class="pill pill-muted">inativo</span>', tabela)
        self.assertRegex(tabela, r'<td class="num">1</td>')
        self.assertIn("São pessoas diferentes", linha)                                              # o botão diz a decisão, não "resolvido"

    def test_contratos_repetidos_aparecem_lado_a_lado(self):
        cliente = self._cliente("Obras do Vale")
        a, b = self._contrato("CT-94002", cliente, data="2021-02-11"), self._contrato("CT-94002", cliente, data="2021-02-11")
        self._item(a, "Roçadeira 400 L")
        p = self._pendencia("locacao", a, L.MOTIVO_CONTRATO_REPETIDO, f"O contrato Contrato 94002 está lançado mais de uma vez: este e [contrato:{b}].")
        linha = self._linha(self._tela("?motivo=" + quote(L.MOTIVO_CONTRATO_REPETIDO)), p)
        tabela = re.search(r'<div class="table-wrap fila-comparar">.*?</table>', linha, re.S).group(0)
        self.assertEqual(re.findall(r'href="/locacoes/(\d+)"', tabela), [str(a), str(b)])
        self.assertIn("11/02/2021", tabela)
        self.assertIn("Obras do Vale", tabela)
        self.assertIn("Roçadeira 400 L", tabela)
        self.assertIn('<span class="faint">sem itens</span>', tabela)                                # o outro não tem item
        self.assertIn("Não são repetidos", linha)

    def test_sem_citacao_nao_ha_o_que_comparar(self):
        c = self._cliente("Sem par")
        p = self._pendencia("cliente", c, L.MOTIVO_DUPLICADO, "O mesmo nome está em outro cadastro.")
        self.assertNotIn("fila-comparar", self._linha(self._tela("?motivo=" + quote(L.MOTIVO_DUPLICADO)), p))

    def test_cadastro_citado_que_nao_existe_mais_nao_quebra(self):
        c = self._cliente("Com par apagado")
        p = self._pendencia("cliente", c, L.MOTIVO_DOCUMENTO_DE_OUTRO, "O documento já é do cadastro [cliente:987654321].")
        pedido = self._pedido("GET", "/pendencias?motivo=" + quote(L.MOTIVO_DOCUMENTO_DE_OUTRO))
        self.assertEqual(pedido.status, 200)
        self.assertNotIn("fila-comparar", self._linha(pedido.corpo, p))

    def test_compara_no_maximo_quatro_cadastros(self):
        ids = [self._cliente(f"Pessoa {i}") for i in range(7)]
        citados = ", ".join(f"[cliente:{i}]" for i in ids[1:])
        p = self._pendencia("cliente", ids[0], L.MOTIVO_DUPLICADO, f"O mesmo nome está em 7 cadastros: {citados}.")
        tabela = re.search(r'<div class="table-wrap fila-comparar">.*?</table>', self._linha(self._tela("?motivo=" + quote(L.MOTIVO_DUPLICADO)), p), re.S).group(0)
        self.assertEqual(len(re.findall(r'<a href="/clientes/\d+"><strong>', tabela)), pendencias.LIMITE_DOS_COMPARADOS)

    def test_citacao_de_contrato_nao_vira_cadastro_para_comparar(self):
        a, outro = self._cliente("Beltrano"), self._cliente("Fulano")
        p = self._pendencia("cliente", a, L.MOTIVO_DUPLICADO, f"O mesmo nome: [contrato:{outro}] não é um cadastro de cliente.")
        self.assertNotIn("fila-comparar", self._linha(self._tela("?motivo=" + quote(L.MOTIVO_DUPLICADO)), p))
        c1, c2 = self._contrato("CT-X1"), self._contrato("CT-X2")
        p2 = self._pendencia("locacao", c1, L.MOTIVO_CONTRATO_REPETIDO, f"repetido com [cliente:{c2}]")
        self.assertNotIn("fila-comparar", self._linha(self._tela("?motivo=" + quote(L.MOTIVO_CONTRATO_REPETIDO)), p2))

    def test_so_os_motivos_que_comparam_mostram_a_tabela(self):
        a, b = self._cliente("Fulano"), self._cliente("Fulano")
        m = self._motivo_novo("Outro")
        p = self._pendencia("cliente", a, m, f"cita [cliente:{b}]")
        self.assertNotIn("fila-comparar", self._linha(self._tela("?motivo=" + quote(m)), p))


class TestOrdemDosMotivos(_Base):
    def test_o_motivo_desconhecido_vem_depois_dos_do_guia(self):
        desconhecido = self._motivo_novo("Aaa motivo novo")                                          # começa com A: pela ordem alfabética viria primeiro
        p_novo = self._pendencia("cliente", self._cliente(), desconhecido)
        p_conhecido = self._pendencia("cliente", self._cliente(), L.MOTIVO_NOME_LONGO)
        ids = self._ids_da_tela_toda()
        self.assertLess(ids.index(p_conhecido), ids.index(p_novo))

    def test_cada_grupo_do_guia_vem_na_ordem(self):
        ps = {m: self._pendencia("cliente", self._cliente(), m) for m in (L.MOTIVO_DUPLICADO, L.MOTIVO_NOME_LONGO, L.MOTIVO_SEM_DATA)}
        ids = self._ids_da_tela_toda()
        self.assertLess(ids.index(ps[L.MOTIVO_SEM_DATA]), ids.index(ps[L.MOTIVO_NOME_LONGO]))           # faltam -> errados
        self.assertLess(ids.index(ps[L.MOTIVO_NOME_LONGO]), ids.index(ps[L.MOTIVO_DUPLICADO]))          # errados -> repetidos

    def _ids_da_tela_toda(self):
        ids = []
        for pagina in range(1, 20):
            achados = self._ids(self._tela(f"?pagina={pagina}"))
            if not achados or achados[0] in ids:
                break
            ids += achados
        return ids


class TestPartesDaPendenciaComposta(_Base):
    def _composta(self, detalhes, extra=None):
        contrato = self._contrato("CT-COMPOSTO")
        pid = self._pendencia("locacao", contrato, "Contrato migrado com pendência", detalhes)
        if extra:
            self._pendencia("locacao", contrato, extra, "A planilha não trazia.")
        return contrato, pid

    def _linha_da_composta(self, pid):
        return self._linha(self._tela("?motivo=" + quote("Contrato migrado com pendência")), pid)

    def test_cada_parte_aparece_em_palavras_simples_com_o_que_veio_da_planilha(self):
        _c, pid = self._composta("data ilegível/implausível no original: '31/02/2026'; prefixo do número não reconhecido: 'Jair 000022'; cliente não identificado")
        linha = self._linha_da_composta(pid)
        self.assertIn("A data da planilha não pôde ser lida", linha)
        self.assertIn("(estava assim: “31/02/2026”)", linha)                                       # só as aspas da tela (antes: “'31/02/2026'”, com as do registro também)
        self.assertNotIn("&#39;31/02/2026", linha)
        self.assertIn("O número do contrato veio num formato que o sistema não reconheceu", linha)
        self.assertIn("O cliente do contrato não foi identificado", linha)
        self.assertNotIn("data ilegível/implausível no original", linha)                          # o texto técnico não aparece

    def test_o_valor_da_planilha_sai_sem_as_aspas_do_registro(self):
        # o registro guarda o valor como valor_do_original escreve (repr): entre aspas simples, ou duplas quando o texto tem apóstrofo; número sem aspas
        _c, pid = self._composta("prefixo do número não reconhecido: \"D'Ávila 12\"")
        linha = self._linha_da_composta(pid)
        self.assertIn("(estava assim: “D&#39;Ávila 12”)", linha)
        _c, pid = self._composta("data ilegível/implausível no original: 45000")
        self.assertIn("(estava assim: “45000”)", self._linha_da_composta(pid))
        _c, pid = self._composta("prefixo do número não reconhecido: 'aspas sem fim")
        self.assertIn("(estava assim: “&#39;aspas sem fim”)", self._linha_da_composta(pid))       # não é um texto inteiro entre aspas: fica como está

    def test_valor_em_branco_diz_em_branco(self):
        _c, pid = self._composta("prefixo do número não reconhecido: (em branco)")
        linha = self._linha_da_composta(pid)
        self.assertIn("(estava em branco)", linha)
        self.assertNotIn("(em branco)”", linha)

    def test_cada_parte_corrigivel_tem_o_seu_campo_e_o_seu_formulario(self):
        _c, pid = self._composta("data ilegível/implausível no original: '31/02/2026'; prefixo do número não reconhecido: 'Jair 000022'; cliente não identificado")
        corpo = self._tela("?motivo=" + quote("Contrato migrado com pendência"))
        linha = self._linha(corpo, pid)
        self.assertIn(f'<input type="date" name="valor" form="a{pid}-data"', linha)
        self.assertIn(f'<input type="text" name="valor" form="a{pid}-numero"', linha)
        self.assertEqual(linha.count('form="a%d-' % pid), 4)                                       # dois campos e dois botões; o cliente não tem correção aqui
        self.assertRegex(corpo, r'<form method="post" action="/pendencias/%d/corrigir" id="a%d-data">' % (pid, pid))
        self.assertRegex(corpo, r'<form method="post" action="/pendencias/%d/corrigir" id="a%d-numero">' % (pid, pid))
        self.assertNotIn(f'id="a{pid}-cliente"', corpo)

    def test_parte_que_outro_item_ja_cobre_nao_ganha_segundo_campo(self):
        _c, pid = self._composta("data ilegível/implausível no original: (em branco); prefixo do número não reconhecido: (em branco)", extra=None)
        contrato = self._um("SELECT entidade_id FROM revisao_pendente WHERE id=?", pid)
        self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "A planilha não trazia a data.")
        corpo = self._tela("?motivo=" + quote("Contrato migrado com pendência"))
        linha = self._linha(corpo, pid)
        self.assertIn("O mesmo problema aparece em “Contrato sem data”: corrigir lá resolve os dois.", linha)
        self.assertNotIn('type="date"', linha)                                                       # a data só se corrige uma vez, no outro item
        self.assertIn(f'form="a{pid}-numero"', linha)                                                # o número continua tendo o seu campo
        self.assertNotIn(f'id="a{pid}-data"', corpo)

    def test_o_motivo_da_data_e_o_do_numero_cobrem_cada_um_a_sua_parte(self):
        contrato = self._contrato("CT-COBERTO")
        pid = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "prefixo do número não reconhecido: (em branco)")
        self._pendencia("locacao", contrato, L.MOTIVO_SEM_NUMERO, "A planilha não trazia o número.")
        linha = self._linha_da_composta(pid)
        self.assertIn("corrigir lá resolve os dois", linha)
        self.assertIn("“Contrato sem número”", linha)


class TestCamposDeCorrecaoNaLinha(_Base):
    def test_contrato_sem_data_tem_o_campo_de_data_ligado_ao_formulario(self):
        contrato = self._contrato("CT-SEM-DATA", data=None)
        pid = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "A planilha não trazia a data.")
        corpo = self._tela("?motivo=" + quote(L.MOTIVO_SEM_DATA))
        linha = self._linha(corpo, pid)
        self.assertRegex(linha, r'<input type="date" name="valor" form="a%d" aria-label="Data do contrato CT-SEM-DATA" required value="">' % pid)
        self.assertRegex(linha, r'<button class="btn btn-primary btn-sm" type="submit" form="a%d">Salvar a data</button>' % pid)
        self.assertIn(f'<form method="post" action="/pendencias/{pid}/corrigir" id="a{pid}">', corpo)
        formulario = re.search(r'<form method="post" action="/pendencias/%d/corrigir" id="a%d">.*?</form>' % (pid, pid), corpo, re.S).group(0)
        self.assertIn('<input type="hidden" name="acao" value="data">', formulario)

    def test_ano_destoa_mostra_a_data_que_esta_e_o_campo_ja_vem_com_ela(self):
        contrato = self._contrato("CT-ANO", data="2022-04-09")
        pid = self._pendencia("locacao", contrato, L.MOTIVO_ANO_DESTOA, "O ano destoa.")
        linha = self._linha(self._tela("?motivo=" + quote(L.MOTIVO_ANO_DESTOA)), pid)
        self.assertIn("Data que está no contrato: 09/04/2022", linha)
        self.assertIn('value="2022-04-09"', linha)
        self.assertIn("A data está certa", linha)                                                    # o botão de resolver diz a decisão

    def test_contrato_sem_numero_tem_o_campo_de_numero(self):
        contrato = self._contrato(None, numero_original=None)
        pid = self._pendencia("locacao", contrato, L.MOTIVO_SEM_NUMERO, "A planilha não trazia o número.")
        linha = self._linha(self._tela("?motivo=" + quote(L.MOTIVO_SEM_NUMERO)), pid)
        self.assertIn(f'<input type="text" name="valor" form="a{pid}" aria-label="Número do contrato" placeholder="Número do contrato" maxlength="40" required>', linha)
        self.assertIn(">Salvar o número</button>", linha)

    def test_o_formulario_da_correcao_leva_o_contexto_da_tela(self):
        contrato = self._contrato("CT-CONTEXTO", data=None)
        pid = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "x")
        consulta = f"?entidade=locacao&motivo={quote(L.MOTIVO_SEM_DATA)}&q=CONTEXTO"
        corpo = self._tela(consulta)
        formulario = re.search(r'<form method="post" action="/pendencias/%d/corrigir" id="a%d">.*?</form>' % (pid, pid), corpo, re.S).group(0)
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', formulario))
        self.assertEqual(campos, {"acao": "data", "entidade": "locacao", "motivo": L.MOTIVO_SEM_DATA, "pagina": "1", "q": "CONTEXTO"})

    def test_item_nao_mapeado_tem_o_campo_do_equipamento_com_a_lista_do_catalogo(self):
        equipamento = self._equipamento(nome=f"Serra de bancada {self._n()}")
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)
        contrato = self._contrato("CT-ITEM")
        item = self._item(contrato, "Serra")
        pid = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Serra")
        corpo = self._tela("?motivo=" + quote("Item não mapeado ao catálogo"))
        linha = self._linha(corpo, pid)
        self.assertIn(f'form="a{pid}"', linha)
        self.assertIn('list="catalogo-de-equipamentos"', linha)
        self.assertIn(">Ligar ao equipamento</button>", linha)
        self.assertEqual(corpo.count('<datalist id="catalogo-de-equipamentos">'), 1)                  # uma lista só para a página inteira
        self.assertIn(f'<option value="{rotulo}"></option>', corpo)

    def test_sem_linha_que_use_o_catalogo_a_lista_nao_vai_na_pagina(self):
        m = self._motivo_novo()
        self._pendencia("cliente", self._cliente(), m)
        self.assertNotIn("catalogo-de-equipamentos", self._tela("?motivo=" + quote(m)))

    def test_contrato_do_sistema_nao_ganha_campo_so_o_aviso(self):
        contrato = self._contrato("CT-SISTEMA", origem="sistema")
        pid = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "x")
        linha = self._linha(self._tela("?motivo=" + quote(L.MOTIVO_SEM_DATA)), pid)
        self.assertNotIn('type="date"', linha)
        self.assertIn("Contrato feito no sistema: corrija pela ficha.", linha)

    def test_cliente_tem_o_link_para_editar_e_o_repetido_nao(self):
        c = self._cliente("Fulano de Tal")
        p_tipo = self._pendencia("cliente", c, L.MOTIVO_TIPO_TROCADO, "O tipo parece trocado.")
        p_dup = self._pendencia("cliente", c, L.MOTIVO_DUPLICADO, "O mesmo nome.")
        self.assertIn(f'<a href="/clientes/{c}/editar">Editar o cadastro →</a>', self._linha(self._tela("?motivo=" + quote(L.MOTIVO_TIPO_TROCADO)), p_tipo))
        self.assertNotIn("Editar o cadastro", self._linha(self._tela("?motivo=" + quote(L.MOTIVO_DUPLICADO)), p_dup))

    def test_cada_linha_tem_o_botao_de_resolver_com_a_decisao_do_guia(self):
        for motivo, esperado in ((L.MOTIVO_DUPLICADO, "São pessoas diferentes"), (L.MOTIVO_TIPO_TROCADO, "O tipo está certo"), (L.MOTIVO_NOME_LONGO, "O nome está certo"),
                                 (L.MOTIVO_SEM_ITENS, "Conferi, está certo"), ("Um motivo qualquer", "Marcar como resolvido")):
            pid = self._pendencia("cliente", self._cliente(), motivo)
            self.assertRegex(self._linha(self._tela("?motivo=" + quote(motivo)), pid), r'formaction="/pendencias/%d/resolver"[^>]*>%s</button>' % (pid, esperado), motivo)

    def test_a_explicacao_do_motivo_aparece_na_tela_do_motivo(self):
        for motivo, g in GUIA.items():
            self._pendencia("cliente", self._cliente(), motivo)
            corpo = self._tela("?motivo=" + quote(motivo))
            bloco = re.search(r'<div id="guia-do-motivo".*?</div>\s*</div>', corpo, re.S).group(0)
            self.assertIn(g["o_que_e"].replace("“", "“"), bloco.replace("&#34;", '"'), motivo)
            self.assertIn("O que fazer:", bloco)

    def test_motivo_desconhecido_mostra_o_guia_padrao_e_o_grupo_outros(self):
        motivo = self._motivo_novo("Motivo novo")
        self._pendencia("cliente", self._cliente(), motivo)
        self.assertIn(GUIA_PADRAO["o_que_fazer"], self._tela("?motivo=" + quote(motivo)))
        grupo = re.search(r'<div class="fila-grupo-guia" id="grupo-outros">.*?</ul>', self._tela(), re.S).group(0)
        self.assertIn(motivo, grupo)


class TestCorrigirNaPropriaFila(_Base):
    def _contrato_com(self, *motivos, data=None, numero_original="X-1", revisao="pendente"):
        contrato = self._contrato(None, numero_original=numero_original, data=data, revisao=revisao)
        return contrato, {m: self._pendencia("locacao", contrato, m, "detalhe") for m in motivos}

    def test_a_data_corrige_o_contrato_e_tira_da_fila_tudo_o_que_dependia_dela(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA, L.MOTIVO_ANO_DESTOA, L.MOTIVO_SEM_NUMERO)
        composta = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "data ilegível/implausível no original: (em branco); cliente não identificado")
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-07-04")
        self.assertEqual((r.status, r.tipo), (303, "success"))
        self.assertEqual(self._um("SELECT data_evento FROM locacoes WHERE id=?", contrato), "2019-07-04")
        self.assertFalse(self._aberta(p[L.MOTIVO_SEM_DATA]))
        self.assertFalse(self._aberta(p[L.MOTIVO_ANO_DESTOA]))
        self.assertTrue(self._aberta(p[L.MOTIVO_SEM_NUMERO]))                                       # o número não dependia da data
        self.assertEqual(self._um("SELECT detalhes FROM revisao_pendente WHERE id=?", composta), "cliente não identificado")   # só a parte da data saiu da composta
        self.assertTrue(self._aberta(composta))
        self.assertEqual(self._selo(contrato), "pendente")                                          # ainda tem pendência aberta
        self.assertEqual(r.msg, "Data do contrato corrigida. 2 itens saíram da fila.")

    def test_corrigir_um_contrato_nao_mexe_nos_outros_com_o_mesmo_motivo(self):
        um, p1 = self._contrato_com(L.MOTIVO_SEM_DATA, L.MOTIVO_SEM_NUMERO)
        outro, p2 = self._contrato_com(L.MOTIVO_SEM_DATA, L.MOTIVO_SEM_NUMERO, numero_original=None)
        self._corrigir(p1[L.MOTIVO_SEM_DATA], "data", "2019-07-04")
        self._corrigir(p1[L.MOTIVO_SEM_NUMERO], "numero", "CT-1")
        self.assertTrue(self._aberta(p2[L.MOTIVO_SEM_DATA]))
        self.assertTrue(self._aberta(p2[L.MOTIVO_SEM_NUMERO]))
        self.assertEqual(self._selo(outro), "pendente")
        self.assertIsNone(self._um("SELECT data_evento FROM locacoes WHERE id=?", outro))

    def test_a_ultima_pendencia_resolvida_tira_o_selo_de_revisao(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-07-04")
        self.assertEqual(r.msg, "Data do contrato corrigida. 1 item saiu da fila.")
        self.assertEqual(self._selo(contrato), "confirmado")

    def test_data_invalida_nao_grava_nada(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        futuro = (HOJE + timedelta(days=2)).isoformat()
        for valor in ("", "abc", "2026-13-45", "1985-01-01", futuro, "31/02/2026"):
            r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", valor)
            self.assertEqual(r.tipo, "danger", valor)
        self.assertIsNone(self._um("SELECT data_evento FROM locacoes WHERE id=?", contrato))
        self.assertTrue(self._aberta(p[L.MOTIVO_SEM_DATA]))

    def test_o_numero_corrige_o_contrato_e_tira_o_que_dependia_dele(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_NUMERO, numero_original=None)
        composta = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "prefixo do número não reconhecido: (em branco)")
        r = self._corrigir(p[L.MOTIVO_SEM_NUMERO], "numero", "  CT-2016-0042  ")
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._um("SELECT numero_original FROM locacoes WHERE id=?", contrato), "CT-2016-0042")
        self.assertFalse(self._aberta(p[L.MOTIVO_SEM_NUMERO]))
        self.assertFalse(self._aberta(composta))                                                    # a composta só tinha essa parte
        self.assertEqual(self._selo(contrato), "confirmado")
        self.assertIn("2 itens saíram da fila", r.msg)
        self.assertIn("“CT-2016-0042”", r.msg)

    def test_numero_em_branco_ou_grande_demais_nao_grava(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_NUMERO, numero_original=None)
        for valor in ("", "   ", "N" * 41):
            self.assertEqual(self._corrigir(p[L.MOTIVO_SEM_NUMERO], "numero", valor).tipo, "danger", valor[:5])
        self.assertIsNone(self._um("SELECT numero_original FROM locacoes WHERE id=?", contrato))
        self.assertTrue(self._aberta(p[L.MOTIVO_SEM_NUMERO]))

    def test_o_equipamento_liga_o_item_e_tira_os_dois_motivos_dele(self):
        equipamento = self._equipamento(nome=f"Guincho manual {self._n()}")
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)
        contrato = self._contrato("CT-EQUIP")
        item = self._item(contrato, ",")
        p1 = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", ",")
        p2 = self._pendencia("locacao_item", item, L.MOTIVO_ITEM_INVALIDO, "A descrição é só “,”.")
        r = self._corrigir(p1, "equipamento", rotulo.upper())                                        # sem diferenciar maiúscula
        self.assertEqual(r.tipo, "success")
        self.assertEqual(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item), equipamento)
        self.assertFalse(self._aberta(p1))
        self.assertFalse(self._aberta(p2))
        self.assertEqual(self._selo(contrato), "confirmado")
        self.assertIn("2 itens saíram da fila", r.msg)

    def test_equipamento_que_nao_esta_na_lista_nao_liga(self):
        self._equipamento(nome="Talha de teste")
        contrato = self._contrato("CT-EQUIP-2")
        item = self._item(contrato, "Talha")
        p = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Talha")
        for valor in ("", "Equipamento que não existe", "Talha de teste", "1"):                       # sem o "[categoria]" do rótulo e o número do id também não valem
            r = self._corrigir(p, "equipamento", valor)
            self.assertEqual(r.tipo, "danger", valor)
            self.assertIn("Escolha um equipamento da lista do catálogo", r.msg)
        self.assertIsNone(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item))
        self.assertTrue(self._aberta(p))

    def test_rotulo_que_serve_para_dois_equipamentos_e_recusado(self):
        nome = f"Gêmeo {self._n()}"
        a, b = self._equipamento(nome=nome), self._equipamento(nome=nome)
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", a)
        contrato = self._contrato("CT-GEMEOS")
        item = self._item(contrato, "Gêmeo")
        p = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Gêmeo")
        self.assertEqual(self._corrigir(p, "equipamento", rotulo).tipo, "danger")
        self.assertIsNone(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item))

    def test_cada_correcao_so_vale_para_o_tipo_de_item_dela(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        item = self._item(contrato, "Peça")
        p_item = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Peça")
        equipamento = self._equipamento(nome=f"Qualquer {self._n()}")
        rotulo = self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)
        self.assertEqual(self._corrigir(p_item, "data", "2019-01-01").tipo, "danger")             # a data é do contrato, não do item
        self.assertEqual(self._corrigir(p_item, "numero", "X-9").tipo, "danger")
        self.assertEqual(self._corrigir(p[L.MOTIVO_SEM_DATA], "equipamento", rotulo).tipo, "danger")   # o equipamento é do item
        self.assertEqual(self._corrigir(p[L.MOTIVO_SEM_DATA], "inventada", "x").tipo, "danger")
        self.assertIsNone(self._um("SELECT data_evento FROM locacoes WHERE id=?", contrato))

    def test_contrato_do_sistema_nao_e_corrigido_pela_fila(self):
        contrato = self._contrato("CT-DO-SISTEMA", origem="sistema", data=None)
        p = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "x")
        r = self._corrigir(p, "data", "2019-01-01")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("não é de um contrato da planilha antiga", r.msg)
        self.assertIsNone(self._um("SELECT data_evento FROM locacoes WHERE id=?", contrato))

    def test_item_inexistente_ou_ja_resolvido_e_recusado(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        self.assertEqual(self._corrigir(999999999, "data", "2019-01-01").tipo, "danger")
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE id=?", p[L.MOTIVO_SEM_DATA])
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-01-01")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("já resolvido", r.msg)
        self.assertIsNone(self._um("SELECT data_evento FROM locacoes WHERE id=?", contrato))

    def test_pendencia_cujo_contrato_sumiu_e_recusada(self):
        p = self._pendencia("locacao", 987654321, L.MOTIVO_SEM_DATA, "x")
        self.assertEqual(self._corrigir(p, "data", "2019-01-01").tipo, "danger")

    def test_a_tela_volta_para_o_mesmo_filtro_busca_e_pagina(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-07-04", entidade="locacao", motivo=L.MOTIVO_SEM_DATA, pagina="3", q="CT")
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["entidade"], consulta["motivo"], consulta["pagina"], consulta["q"]), (["locacao"], [L.MOTIVO_SEM_DATA], ["3"], ["CT"]))
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-07-05", motivo=L.MOTIVO_SEM_DATA, q="CT")          # já resolvido: a recusa também volta para a mesma tela
        self.assertEqual(parse_qs(urlsplit(r.local).query)["motivo"], [L.MOTIVO_SEM_DATA])
        self.assertEqual(r.caminho, "/pendencias")

    def test_a_correcao_vira_o_aviso_da_tela_sem_virar_filtro(self):
        contrato, p = self._contrato_com(L.MOTIVO_SEM_DATA)
        r = self._corrigir(p[L.MOTIVO_SEM_DATA], "data", "2019-07-04", motivo=L.MOTIVO_SEM_DATA)
        tela = self._pedido("GET", r.local).corpo
        self.assertIn("Data do contrato corrigida.", tela)
        self.assertIn("Nenhum item na fila com este filtro.", tela)                                  # o motivo não tem mais itens: a tela diz, e não quebra


class TestLigarPeloMesmoTexto(_Base):
    def _itens_com_texto(self, texto, n, migrado=True, motivo="Item não mapeado ao catálogo"):
        ids = []
        for _ in range(n):
            contrato = self._contrato(f"CT-{self._n()}", origem="migrado" if migrado else "sistema")
            item = self._item(contrato, texto)
            ids.append((item, contrato, self._pendencia("locacao_item", item, motivo, texto)))
        return ids

    def _equipamento_e_rotulo(self, nome=None):
        equipamento = self._equipamento(nome=nome or f"Suporte de cavalete {self._n()}")
        return equipamento, self._um("SELECT nome || ' [' || categoria || ']' FROM equipamentos WHERE id=?", equipamento)

    def _ligar(self, descricao, rotulo, quantos, **contexto):
        return self._pedido("POST", "/pendencias/ligar-descricao", {"descricao": descricao, "equipamento": rotulo, "quantos": str(quantos), **contexto})

    def _quadro(self):
        corpo = self._tela("?motivo=" + quote("Item não mapeado ao catálogo"))
        achado = re.search(r'<div class="card" id="mesmo-texto">.*?</table>', corpo, re.S)
        return corpo, (achado.group(0) if achado else "")

    def _limpar_fila_de_itens(self):
        self._sql("UPDATE revisao_pendente SET resolvido=1 WHERE entidade_tipo='locacao_item'")

    def test_o_quadro_agrupa_so_textos_com_letras_e_dois_ou_mais_itens_da_planilha(self):
        self._limpar_fila_de_itens()
        self._itens_com_texto("Suportes", 3)
        self._itens_com_texto("Maleta", 2)
        self._itens_com_texto("Brocas", 1)                              # um só: a própria linha resolve
        self._itens_com_texto(",", 4)                                   # sem letras: não diz que equipamento é
        self._itens_com_texto("Do sistema", 2, migrado=False)          # contrato do sistema: a Fila não corrige
        ja_ligado = self._equipamento_e_rotulo()[0]
        for _i, _c, p in self._itens_com_texto("Ligado", 2):
            self._sql("UPDATE locacao_itens SET equipamento_id=? WHERE id=(SELECT entidade_id FROM revisao_pendente WHERE id=?)", ja_ligado, p)
        corpo, quadro = self._quadro()
        textos = re.findall(r"<strong>([^<]+)</strong><div class=\"faint\">(\d+) itens</div>", quadro)
        self.assertEqual(textos, [("Suportes", "3"), ("Maleta", "2")])                                  # do que mais se repete para o que menos
        self.assertIn('<datalist id="catalogo-de-equipamentos">', corpo)
        self.assertIn("Ligar os 3 itens", quadro)

    def test_o_quadro_so_aparece_na_tela_do_motivo_sem_busca(self):
        self._limpar_fila_de_itens()
        self._itens_com_texto("Suportes", 2)
        self.assertNotIn('id="mesmo-texto"', self._tela())
        self.assertNotIn('id="mesmo-texto"', self._tela("?motivo=" + quote("Contrato sem data")))
        self.assertNotIn('id="mesmo-texto"', self._tela("?motivo=" + quote("Item não mapeado ao catálogo") + "&q=Supor"))
        self.assertIn('id="mesmo-texto"', self._tela("?motivo=" + quote("Item não mapeado ao catálogo")))

    def test_o_formulario_do_quadro_leva_o_numero_certo_e_serve_para_ligar(self):
        self._limpar_fila_de_itens()
        itens = self._itens_com_texto("Esticadores", 3)
        _e, rotulo = self._equipamento_e_rotulo()
        corpo, quadro = self._quadro()
        formulario = re.search(r'<form method="post" action="/pendencias/ligar-descricao" class="fila-acao">(?:(?!</form>).)*Esticadores.*?</form>', quadro, re.S).group(0)
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', formulario))
        self.assertEqual((campos["descricao"], campos["quantos"], campos["motivo"]), ("Esticadores", "3", "Item não mapeado ao catálogo"))      # o quadro só existe na tela deste motivo
        enviado = self._pedido("POST", "/pendencias/ligar-descricao", {**campos, "equipamento": rotulo})            # o que o navegador mandaria
        self.assertEqual(enviado.tipo, "success", enviado.msg)
        self.assertTrue(all(not self._aberta(p) for _i, _c, p in itens))

    def test_liga_todos_os_itens_do_texto_e_tira_da_fila_os_dois_motivos(self):
        self._limpar_fila_de_itens()
        itens = self._itens_com_texto("Suportes", 4)
        invalido = [self._pendencia("locacao_item", item, L.MOTIVO_ITEM_INVALIDO, "x") for item, _c, _p in itens[:2]]          # dois deles também são "descrição inválida"
        outros = self._itens_com_texto("Esticadores", 2)
        equipamento, rotulo = self._equipamento_e_rotulo()
        r = self._ligar("Suportes", rotulo, 4, motivo="Item não mapeado ao catálogo", pagina="2", q="")
        self.assertEqual((r.status, r.tipo), (303, "success"))
        self.assertIn(f"4 itens com o texto “Suportes” ligados ao equipamento “{rotulo}”.", r.msg)
        for item, contrato, p in itens:
            self.assertEqual(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item), equipamento)
            self.assertFalse(self._aberta(p))
            self.assertEqual(self._selo(contrato), "confirmado")
        for p in invalido:
            self.assertFalse(self._aberta(p))
        for item, _c, p in outros:                                                                       # o outro texto não foi tocado
            self.assertIsNone(self._um("SELECT equipamento_id FROM locacao_itens WHERE id=?", item))
            self.assertTrue(self._aberta(p))
        consulta = parse_qs(urlsplit(r.local).query)
        self.assertEqual((consulta["motivo"], consulta["pagina"]), (["Item não mapeado ao catálogo"], ["2"]))

    def test_deixa_uma_linha_na_atividade(self):
        self._limpar_fila_de_itens()
        self._itens_com_texto("Suportes", 3)
        _e, rotulo = self._equipamento_e_rotulo()
        linhas = self._atividade(lambda: self._ligar("Suportes", rotulo, 3))
        self.assertEqual(linhas, [f"[ATIVIDADE] Itens da fila de revisão ligados de uma vez a um equipamento por admin: 3 itens com o texto “Suportes” agora são “{rotulo}”."])

    def test_lista_que_mudou_nao_liga_nada(self):
        self._limpar_fila_de_itens()
        itens = self._itens_com_texto("Suportes", 3)
        _e, rotulo = self._equipamento_e_rotulo()
        for quantos in ("2", "4", "", "abc", "-3"):
            r = self._ligar("Suportes", rotulo, quantos)
            self.assertEqual(r.tipo, "danger", quantos)
            self.assertIn("A lista mudou desde que você abriu a tela", r.msg)
        self.assertTrue(all(self._aberta(p) for _i, _c, p in itens))
        self.assertEqual(self._atividade(lambda: self._ligar("Suportes", rotulo, 2)), [])

    def test_equipamento_fora_da_lista_nao_liga_nada(self):
        self._limpar_fila_de_itens()
        itens = self._itens_com_texto("Suportes", 2)
        for rotulo in ("", "Nada a ver", "1"):
            r = self._ligar("Suportes", rotulo, 2)
            self.assertEqual(r.tipo, "danger", rotulo)
            self.assertIn("Escolha um equipamento da lista do catálogo", r.msg)
        self.assertTrue(all(self._aberta(p) for _i, _c, p in itens))

    def test_texto_que_nao_e_um_grupo_nao_liga_nada(self):
        self._limpar_fila_de_itens()
        unico = self._itens_com_texto("Brocas", 1)
        lixo = self._itens_com_texto(",", 3)
        _e, rotulo = self._equipamento_e_rotulo()
        for descricao, n in (("Brocas", 1), (",", 3), ("Texto inventado", 2), ("", 1)):
            r = self._ligar(descricao, rotulo, n)
            self.assertEqual(r.tipo, "danger", descricao)
            self.assertIn("Não há mais itens abertos com esse texto", r.msg)
        self.assertTrue(all(self._aberta(p) for _i, _c, p in unico + lixo))

    def test_contrato_do_sistema_e_item_ja_ligado_ficam_de_fora(self):
        self._limpar_fila_de_itens()
        sistema = self._itens_com_texto("Mistura", 2, migrado=False)
        equipamento, rotulo = self._equipamento_e_rotulo()
        r = self._ligar("Mistura", rotulo, 2)
        self.assertEqual(r.tipo, "danger")
        self.assertTrue(all(self._aberta(p) for _i, _c, p in sistema))

    def test_so_o_motivo_nao_mapeado_entra_no_grupo(self):
        self._limpar_fila_de_itens()
        outros_motivos = self._itens_com_texto("Texto repetido", 3, motivo=L.MOTIVO_ITEM_INVALIDO)
        _e, rotulo = self._equipamento_e_rotulo()
        self.assertEqual(self._ligar("Texto repetido", rotulo, 3).tipo, "danger")
        self.assertTrue(all(self._aberta(p) for _i, _c, p in outros_motivos))


class TestFichaDoContratoLimpaAFilaDoMesmoJeito(_Base):
    """As três rotas da ficha usam as mesmas gravações da Fila: o que dependia do dado sai junto, venha a correção de onde vier."""

    def _pelo_site(self, caminho, dados):
        return self._pedido("POST", caminho, dados)

    def test_data_pela_ficha_resolve_sem_data_ano_destoa_e_a_parte_da_composta(self):
        contrato = self._contrato(None, numero_original="N-1", data=None)
        a = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "x")
        b = self._pendencia("locacao", contrato, L.MOTIVO_ANO_DESTOA, "x")
        c = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "data ilegível/implausível no original: (em branco)")
        r = self._pelo_site(f"/locacoes/{contrato}/data", {"data_evento": "2018-02-03"})
        self.assertEqual(r.tipo, "success")
        self.assertEqual([self._aberta(x) for x in (a, b, c)], [False, False, False])
        self.assertEqual(self._selo(contrato), "confirmado")

    def test_numero_pela_ficha_resolve_sem_numero_e_a_parte_da_composta(self):
        contrato = self._contrato(None, numero_original=None, data="2018-02-03")
        a = self._pendencia("locacao", contrato, L.MOTIVO_SEM_NUMERO, "x")
        b = self._pendencia("locacao", contrato, "Contrato migrado com pendência", "prefixo do número não reconhecido: (em branco)")
        r = self._pelo_site(f"/locacoes/{contrato}/numero_original", {"numero_original": "CT-77"})
        self.assertEqual(r.tipo, "success")
        self.assertEqual([self._aberta(x) for x in (a, b)], [False, False])
        self.assertEqual(self._selo(contrato), "confirmado")

    def test_numero_pela_ficha_nao_mexe_no_que_nao_depende_dele(self):
        contrato = self._contrato(None, numero_original="N-1", data=None)
        data = self._pendencia("locacao", contrato, L.MOTIVO_SEM_DATA, "x")
        self._pelo_site(f"/locacoes/{contrato}/numero_original", {"numero_original": "CT-78"})
        self.assertTrue(self._aberta(data))
        self.assertEqual(self._selo(contrato), "pendente")

    def test_data_pela_ficha_nao_mexe_no_numero(self):
        contrato = self._contrato(None, numero_original=None, data=None)
        numero = self._pendencia("locacao", contrato, L.MOTIVO_SEM_NUMERO, "x")
        self._pelo_site(f"/locacoes/{contrato}/data", {"data_evento": "2018-02-03"})
        self.assertTrue(self._aberta(numero))

    def test_equipamento_pela_ficha_resolve_os_dois_motivos_do_item(self):
        equipamento = self._equipamento(nome=f"Qualquer coisa {self._n()}")
        contrato = self._contrato("CT-FICHA")
        item = self._item(contrato, ",")
        a = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", ",")
        b = self._pendencia("locacao_item", item, L.MOTIVO_ITEM_INVALIDO, "x")
        r = self._pelo_site(f"/locacoes/{contrato}/equipamentos", {"item_id": [item], "equipamento_id": [str(equipamento)]})
        self.assertEqual(r.tipo, "success")
        self.assertEqual([self._aberta(x) for x in (a, b)], [False, False])
        self.assertEqual(self._selo(contrato), "confirmado")

    def test_tirar_o_equipamento_nao_resolve_nada(self):
        equipamento = self._equipamento(nome=f"Outra coisa {self._n()}")
        contrato = self._contrato("CT-FICHA-2")
        item = self._item(contrato, "Peça", equipamento=equipamento)
        p = self._pendencia("locacao_item", item, "Item não mapeado ao catálogo", "Peça")
        self._pelo_site(f"/locacoes/{contrato}/equipamentos", {"item_id": [item], "equipamento_id": [""]})
        self.assertTrue(self._aberta(p))


class TestBuscaPorLikeEEnderecoDaFila(unittest.TestCase):
    def test_url_da_fila_guarda_a_busca(self):
        self.assertEqual(pendencias.url_da_fila("", "", 1, "Maria"), "/pendencias?q=Maria")
        self.assertEqual(pendencias.url_da_fila("cliente", "Motivo", 3, "a b"), "/pendencias?entidade=cliente&motivo=Motivo&q=a+b&pagina=3")
        self.assertEqual(pendencias.url_da_fila("", "", 1, "x" * 150), "/pendencias")
        self.assertEqual(pendencias.url_da_fila("", "", 1, "   "), "/pendencias")

    def test_como_escapa_os_sinais_do_like(self):
        self.assertEqual(pendencias._como("50%"), "%50\\%%")
        self.assertEqual(pendencias._como("a_b"), "%a\\_b%")
        self.assertEqual(pendencias._como("a\\b"), "%a\\\\b%")


if __name__ == "__main__":
    unittest.main()
