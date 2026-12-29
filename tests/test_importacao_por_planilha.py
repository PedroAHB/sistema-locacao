"""Testes da importação por planilha (app/importacao.py e Configurações → Importar planilha, app/routers/importacao_planilha.py).

O que fica travado:
- a planilha modelo tem a aba de instruções e as três abas com os títulos de COLUNAS (obrigatórios com *), e o próprio modelo é lido sem erro;
- a leitura acha as colunas pelo título (sem acento, sem maiúscula, com ou sem *, em qualquer ordem) e recusa o que não é planilha;
- a conferência não grava nada; a importação grava o que a conferência aprovou, e nada é descartado em silêncio (cada linha de fora vira um problema);
- importar a mesma planilha de novo não duplica nada;
- as telas: baixar o modelo, conferir (sem gravar), confirmar (com backup antes), código vencido ou inválido, arquivo que não é planilha.

Para rodar só estes testes:
    python -m unittest tests.test_importacao_por_planilha
"""
import http.client
import io
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.backup as backup_mod
import app.database as database_mod
from app.importacao import COLUNAS, NOMES_DAS_ABAS, PlanilhaInvalida, conferir, gerar_modelo, importar, ler_planilha
from app.utils.guia_da_revisao import MOTIVO_CONTRATO_COM_PENDENCIA, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_SEM_ITENS
from tests.ajuda_servidor import BaseComServidor

CPF = "111.444.777-35"
CPF_2 = "529.982.247-25"
CNPJ = "11.222.333/0001-81"


def planilha(catalogo=None, clientes=None, locacoes=None):
    """Bytes de um .xlsx com as abas pedidas; cada aba é uma lista de linhas, a primeira com os títulos."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nome, linhas in (("Catálogo", catalogo), ("Clientes", clientes), ("Locações", locacoes)):
        if linhas is not None:
            ws = wb.create_sheet(nome)
            for linha in linhas:
                ws.append(list(linha))
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


CATALOGO = [
    ["Nome *", "Categoria *", "Tipo", "Cobrança", "Unidade", "Diária", "Semana", "Quinzena", "Mês", "Preço de venda", "Quantidade total"],
    ["Gerador 3000 W", "Energia", "Locação", "Por período", "unidade", 100, 300, 450, 550, None, 3],
    ["Cavaletes", "Estruturas", "Locação", "Por peça e dia", "peça", 5.5, 2.0, 1.0, 0.62, None, 200],
    ["Disco de Corte", "Acessórios", "Venda", None, None, None, None, None, None, "25,50", None],
]
CLIENTES = [
    ["Nome *", "Tipo", "CPF/CNPJ", "Telefone", "Endereço", "Cidade", "UF", "CEP", "Restrição", "Motivo da restrição"],
    ["Fulano de Tal", "PF", CPF, "(11) 99999-1234", "Rua A, 10", "Campinas", "SP", "13010000", None, None],
    ["Construtora Exemplo Ltda", None, CNPJ, "(11) 3333-4444", "Av. B, 200", "Campinas", "sp", "13015-000", "Sim", "Cheque devolvido"],
]
LOCACOES = [
    ["Contrato *", "Cliente *", "Data *", "Equipamento *", "Quantidade", "Situação", "Endereço da obra"],
    ["100", CPF, datetime(2024, 3, 10), "Gerador 3000 W", 1, "Pago", "Rua da Obra, 1"],
    ["100", CPF, datetime(2024, 3, 10), "Cavaletes", 40, "Pago", "Rua da Obra, 1"],
    ["101", "construtora exemplo ltda", "15/04/2024", "Cavaletes", 20, "Não devolvido", None],
]


class _BaseDoBanco(unittest.TestCase):
    """Um banco novo, vazio, numa pasta temporária (sem servidor)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        pasta = Path(self._tmp.name)
        for alvo, valor in (("DB_PATH", pasta / "locacao.db"), ("DATA_DIR", pasta)):
            patcher = mock.patch.object(database_mod, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, {"LOCACAO_SENHA_ADMIN": "senha-so-de-teste-1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        database_mod.init_db()
        self.conn = database_mod.get_connection()
        self.addCleanup(self.conn.close)

    def _importar(self, conteudo):
        r = importar(ler_planilha(conteudo), self.conn)
        self.conn.commit()
        return r

    def _um(self, consulta, *args):
        return self.conn.execute(consulta, args).fetchone()[0]

    def _pendencias(self, motivo):
        return [row[0] for row in self.conn.execute("SELECT detalhes FROM revisao_pendente WHERE motivo=? AND resolvido=0 ORDER BY id", (motivo,))]


class TestPlanilhaModelo(unittest.TestCase):
    def test_o_modelo_tem_a_aba_de_instrucoes_e_as_tres_abas_com_os_titulos(self):
        wb = openpyxl.load_workbook(io.BytesIO(gerar_modelo()))
        self.assertEqual(wb.sheetnames, ["Leia-me", "Catálogo", "Clientes", "Locações"])
        for aba, colunas in COLUNAS.items():
            with self.subTest(aba=aba):
                titulos = [c.value for c in wb[NOMES_DAS_ABAS[aba]][1]]
                self.assertEqual(titulos, [nome + (" *" if obrigatorio else "") for _, nome, obrigatorio, _ in colunas])
        instrucoes = " ".join(str(c.value) for linha in wb["Leia-me"].iter_rows() for c in linha if c.value)
        for _aba, colunas in COLUNAS.items():
            for _, nome, _, explicacao in colunas:
                if explicacao:
                    self.assertIn(explicacao, instrucoes)

    def test_o_modelo_sai_identico_a_cada_download(self):
        """Sem a hora do momento dentro do arquivo: o retrato do comportamento (tools/retrato) compara a tela do modelo sem diferença falsa."""
        primeiro = gerar_modelo()
        with mock.patch("time.localtime", return_value=time.localtime(time.time() + 86400 * 400)):
            self.assertEqual(gerar_modelo(), primeiro)

    def test_o_modelo_em_branco_e_lido_sem_erro_e_nao_traz_nada(self):
        lido = ler_planilha(gerar_modelo())
        self.assertEqual(lido, {"catalogo": [], "clientes": [], "locacoes": []})

    def test_toda_coluna_tem_chave_unica_e_os_obrigatorios_sao_os_combinados(self):
        for aba, colunas in COLUNAS.items():
            chaves = [c[0] for c in colunas]
            self.assertEqual(len(chaves), len(set(chaves)), aba)
        obrigatorios = {aba: [c[0] for c in colunas if c[2]] for aba, colunas in COLUNAS.items()}
        self.assertEqual(obrigatorios, {"catalogo": ["nome", "categoria"], "clientes": ["nome"], "locacoes": ["contrato", "cliente", "data", "equipamento"]})


class TestLeitura(unittest.TestCase):
    def test_o_que_nao_e_planilha_e_recusado_com_explicacao(self):
        for conteudo, trecho in ((b"", "não é uma planilha do Excel"), (b"nome;telefone\nFulano;1234", "não é uma planilha do Excel"),
                                 (b"PK\x03\x04 isto nao e um zip de verdade","Não consegui ler a planilha")):
            with self.subTest(conteudo=conteudo[:12]):
                with self.assertRaises(PlanilhaInvalida) as erro:
                    ler_planilha(conteudo)
                self.assertIn(trecho, str(erro.exception))

    def test_planilha_sem_nenhuma_das_abas_e_recusada(self):
        wb = openpyxl.Workbook()
        wb.active.title = "Planilha1"
        wb.active.append(["Nome", "Telefone"])
        saida = io.BytesIO()
        wb.save(saida)
        with self.assertRaises(PlanilhaInvalida) as erro:
            ler_planilha(saida.getvalue())
        self.assertIn("nenhuma das abas", str(erro.exception))

    def test_titulos_em_qualquer_ordem_sem_acento_sem_asterisco_e_linhas_vazias_puladas(self):
        conteudo = planilha(clientes=[["  telefone ", "NOME", "cpf/cnpj"], ["(11) 99999-1234", "Fulano", CPF], [None, None, None], ["", "Beltrano", None]])
        wb = openpyxl.load_workbook(io.BytesIO(conteudo))
        wb["Clientes"].title = "clientes "                 # o nome da aba também é achado sem diferença de maiúscula e espaço
        saida = io.BytesIO()
        wb.save(saida)
        lido = ler_planilha(saida.getvalue())
        self.assertEqual([(n, r["nome"], r["telefone"], r["documento"]) for n, r in lido["clientes"]],
                         [(2, "Fulano", "(11) 99999-1234", CPF), (4, "Beltrano", None, None)])
        self.assertNotIn("catalogo", lido)


class TestConferirNaoGrava(_BaseDoBanco):
    def test_a_conferencia_conta_tudo_e_nao_grava_nada(self):
        r = conferir(ler_planilha(planilha(CATALOGO, CLIENTES, LOCACOES)), self.conn)
        self.assertEqual({k: r.contagens[k] for k in ("equipamentos_novos", "clientes_novos", "contratos_novos", "itens", "itens_sem_equipamento")},
                         {"equipamentos_novos": 3, "clientes_novos": 2, "contratos_novos": 2, "itens": 3, "itens_sem_equipamento": 0})
        self.assertEqual(r.problemas, [])
        for tabela in ("equipamentos", "clientes", "locacoes", "locacao_itens", "revisao_pendente"):
            self.assertEqual(self._um(f"SELECT COUNT(*) FROM {tabela}"), 0, tabela)


class TestImportarTudoCerto(_BaseDoBanco):
    def setUp(self):
        super().setUp()
        self.r = self._importar(planilha(CATALOGO, CLIENTES, LOCACOES))

    def test_o_catalogo_entra_com_os_precos_e_a_forma_de_cobrar(self):
        linhas = {row["nome"]: dict(row) for row in self.conn.execute("SELECT * FROM equipamentos")}
        self.assertEqual(set(linhas), {"Gerador 3000 W", "Cavaletes", "Disco de Corte"})
        g, c, d = linhas["Gerador 3000 W"], linhas["Cavaletes"], linhas["Disco de Corte"]
        self.assertEqual((g["tipo_negocio"], g["tipo_precificacao"], g["preco_diaria"], g["preco_mes"], g["quantidade_total"]), ("locacao", "pacote_periodo", 100, 550, 3))
        self.assertEqual((c["tipo_precificacao"], c["unidade"], c["preco_semana"]), ("por_peca_dia", "peça", 2.0))
        self.assertEqual((d["tipo_negocio"], d["preco_venda"], d["tipo_precificacao"]), ("venda", 25.5, None))

    def test_os_clientes_entram_com_documento_formatado_telefone_e_restricao(self):
        f = self.conn.execute("SELECT * FROM clientes WHERE nome='Fulano de Tal'").fetchone()
        self.assertEqual((f["tipo_pessoa"], f["cpf_cnpj"], f["uf"], f["cep"], f["origem"], f["restricao"]), ("PF", CPF, "SP", "13010-000", "migrado", 0))
        e = self.conn.execute("SELECT * FROM clientes WHERE nome='Construtora Exemplo Ltda'").fetchone()
        self.assertEqual((e["tipo_pessoa"], e["cpf_cnpj"], e["uf"], e["restricao"], e["restricao_motivo"]), ("PJ", CNPJ, "SP", 1, "Cheque devolvido"))
        self.assertEqual(self._um("SELECT COUNT(*) FROM cliente_telefones WHERE cliente_id=?", f["id"]), 1)

    def test_as_locacoes_entram_como_historico_agrupadas_pelo_numero(self):
        contratos = {row["numero_original"]: dict(row) for row in self.conn.execute("SELECT * FROM locacoes")}
        self.assertEqual(set(contratos), {"100", "101"})
        k100, k101 = contratos["100"], contratos["101"]
        for k in (k100, k101):
            self.assertEqual((k["origem"], k["status_operacional"], k["tipo_documento"], k["status_revisao"]), ("migrado", "encerrado", "contrato", "confirmado"))
        self.assertEqual((k100["data_evento"], k100["status_financeiro"], k100["endereco_evento"], k100["equipamento_nao_devolvido"]), ("2024-03-10", "pago", "Rua da Obra, 1", 0))
        self.assertEqual((k101["data_evento"], k101["status_financeiro"], k101["equipamento_nao_devolvido"], k101["situacao_original"]), ("2024-04-15", "nao_recebido", 1, "Não devolvido"))
        self.assertEqual(self._um("SELECT nome FROM clientes WHERE id=?", k101["cliente_id"]), "Construtora Exemplo Ltda")     # achado pelo nome, sem diferença de maiúscula
        itens = [tuple(row) for row in self.conn.execute(
            "SELECT e.nome, li.quantidade FROM locacao_itens li JOIN equipamentos e ON e.id=li.equipamento_id WHERE li.locacao_id=? ORDER BY li.id", (k100["id"],))]
        self.assertEqual(itens, [("Gerador 3000 W", 1), ("Cavaletes", 40)])
        self.assertEqual(self._um("SELECT COUNT(*) FROM revisao_pendente"), 0)
        self.assertEqual(self.r.contagens["pendencias"], 0)

    def test_importar_a_mesma_planilha_de_novo_nao_duplica_nada(self):
        antes = {t: self._um(f"SELECT COUNT(*) FROM {t}") for t in ("equipamentos", "clientes", "locacoes", "locacao_itens", "cliente_telefones", "revisao_pendente")}
        r = self._importar(planilha(CATALOGO, CLIENTES, LOCACOES))
        depois = {t: self._um(f"SELECT COUNT(*) FROM {t}") for t in antes}
        self.assertEqual(depois, antes)
        self.assertEqual({k: r.contagens[k] for k in ("equipamentos_novos", "equipamentos_existentes", "clientes_novos", "clientes_existentes", "contratos_novos", "contratos_existentes")},
                         {"equipamentos_novos": 0, "equipamentos_existentes": 3, "clientes_novos": 0, "clientes_existentes": 2, "contratos_novos": 0, "contratos_existentes": 2})
        self.assertEqual(r.problemas, [])                        # o que já existe fica como está, sem aviso (o resumo conta)

    def test_os_contratos_importados_aparecem_nas_telas_como_historico(self):
        loc = self._um("SELECT id FROM locacoes WHERE numero_original='100'")
        self.assertEqual(self._um("SELECT COUNT(*) FROM contas_receber WHERE locacao_id=?", loc), 0)       # histórico: sem cobrança nova


class TestNadaSomeEmSilencio(_BaseDoBanco):
    def test_linhas_do_catalogo_que_ficam_de_fora_viram_problema_grave(self):
        catalogo = [
            ["Nome", "Categoria", "Tipo", "Diária", "Semana", "Quinzena", "Mês", "Preço de venda"],
            [None, "Energia", None, 1, 1, 1, 1, None],                       # 2: sem nome
            ["Sem Categoria", None, None, 1, 1, 1, 1, None],                 # 3
            ["Faltam Preços", "Obras", None, 10, None, 30, 40, None],         # 4
            ["Venda Sem Preço", "Acessórios", "Venda", None, None, None, None, None],   # 5
            ["Tipo Estranho", "Obras", "Empréstimo", 1, 1, 1, 1, None],      # 6
            ["Preço Texto", "Obras", None, "dez reais", 1, 1, 1, None],      # 7
            ["Preço Negativo", "Obras", None, -5, 1, 1, 1, None],            # 8
            ["Cortesia", "Obras", None, 0, 0, 0, 0, None],                   # 9: entra (0 nos quatro = cortesia)
            ["cortesia", "Obras", None, 1, 1, 1, 1, None],                   # 10: repetido (sem diferença de maiúscula)
            ["Preço com Vírgula", "obras", None, "1.234,56", "R$ 2.000,00", 3000, 4000, None],   # 11: entra
        ]
        r = self._importar(planilha(catalogo=catalogo))
        graves = {p.linha: p.texto for p in r.graves}
        self.assertEqual(sorted(graves), [2, 3, 4, 5, 6, 7, 8, 10])
        self.assertIn("Sem o nome", graves[2])
        self.assertIn("sem a categoria", graves[3])
        self.assertIn("quatro preços", graves[4])
        self.assertIn("preço de venda", graves[5])
        self.assertIn("Empréstimo", graves[6])
        self.assertIn("não é um número", graves[7])
        self.assertIn("fora do permitido", graves[8])
        self.assertIn("linha 9", graves[10])
        for texto in graves.values():
            self.assertTrue(texto.lower().endswith("linha fica de fora."), texto)
            self.assertNotIn(".:", texto)
        precos = self.conn.execute("SELECT preco_diaria, preco_semana, categoria FROM equipamentos WHERE nome='Preço com Vírgula'").fetchone()
        self.assertEqual(tuple(precos), (1234.56, 2000.0, "Obras"))         # a categoria fica na grafia da primeira ("Obras", não "obras")
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos"), 2)

    def test_cliente_com_documento_invalido_entra_sem_documento_e_guarda_o_texto(self):
        clientes = [["Nome", "CPF/CNPJ", "UF", "CEP", "Telefone", "Tipo"],
                    [None, CPF, None, None, None, None],                         # 2: sem nome
                    ["Doc Curto", "123.456", None, None, None, None],            # 3: entra sem documento
                    ["UF Errada", None, "XX", "123", "12", "Empresa"],           # 4: entra sem UF, sem CEP, sem tipo, telefone como veio
                    ["Repetido Pelo CPF", CPF_2, None, None, None, None],        # 5
                    ["Outro Nome Mesmo CPF", "52998224725", None, None, None, None]]   # 6: mesmo CPF do 5: não duplica
        r = self._importar(planilha(clientes=clientes))
        self.assertEqual([p.linha for p in r.graves], [2])
        avisos = {}
        for p in r.avisos:
            avisos.setdefault(p.linha, []).append(p.texto)
        self.assertEqual(sorted(avisos), [3, 4])
        self.assertTrue(any("entra sem documento" in t for t in avisos[3]))
        self.assertEqual(len(avisos[4]), 4, avisos[4])            # tipo, UF, CEP e telefone
        curto = self.conn.execute("SELECT cpf_cnpj, documento_original, tipo_pessoa FROM clientes WHERE nome='Doc Curto'").fetchone()
        self.assertEqual(tuple(curto), (None, "123.456", "PENDENTE"))
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes WHERE cpf_cnpj=?", CPF_2), 1)
        self.assertEqual((r.contagens["clientes_novos"], r.contagens["clientes_existentes"]), (3, 1))

    def test_telefone_comprido_demais_deixa_a_linha_de_fora(self):
        r = self._importar(planilha(clientes=[["Nome", "Telefone", "Telefone 2"], ["Primeiro", "(a" * 500, None], ["Segundo", None, "(a" * 500], ["Terceiro", "(11) 99999-1234", None]]))
        self.assertEqual([(p.linha, "o máximo é 150" in p.texto) for p in r.graves], [(2, True), (3, True)])
        self.assertEqual(r.contagens["clientes_novos"], 1)

    def test_reimportar_nao_repete_o_aviso_de_quem_ja_esta_cadastrado(self):
        conteudo = planilha(clientes=[["Nome", "CPF/CNPJ", "UF"], ["Doc Curto", "123", "XX"]])
        self.assertEqual(len(self._importar(conteudo).avisos), 2)
        r = self._importar(conteudo)
        self.assertEqual((r.problemas, r.contagens["clientes_existentes"]), ([], 1))

    def test_cliente_sem_documento_com_o_mesmo_nome_nao_e_duplicado(self):
        self._importar(planilha(clientes=[["Nome"], ["José da Silva"]]))
        r = self._importar(planilha(clientes=[["Nome"], ["jose da silva"], ["Maria Souza"]]))
        self.assertEqual((r.contagens["clientes_novos"], r.contagens["clientes_existentes"]), (1, 1))
        self.assertEqual(self._um("SELECT COUNT(*) FROM clientes"), 2)

    def test_o_que_nao_e_achado_vai_para_a_fila_de_revisao(self):
        self._importar(planilha(CATALOGO, CLIENTES))
        locacoes = [["Contrato", "Cliente", "Data", "Equipamento", "Quantidade", "Situação"],
                    ["200", "Cliente Que Não Existe", "10/05/2024", "Cavaletes", 10, None],     # cliente não achado
                    ["201", CPF, "31/02/2024", "Betume Mágico", 2, "Parcial"],                  # data que não existe e equipamento fora do catálogo
                    ["202", CPF, "01/06/2024", None, None, "Cortesia"],                         # sem equipamento
                    ["203", CPF, "02/06/2024", "Cavaletes", "x", "Talvez"],                     # quantidade inválida e situação desconhecida
                    [None, CPF, "02/06/2024", "Cavaletes", 1, None]]                            # sem número: fica de fora
        r = self._importar(planilha(locacoes=locacoes))
        self.assertEqual([p.linha for p in r.graves], [6])
        self.assertEqual(r.contagens["contratos_novos"], 4)
        k = {row["numero_original"]: row for row in self.conn.execute("SELECT * FROM locacoes")}
        self.assertIsNone(k["200"]["cliente_id"])
        self.assertIsNone(k["201"]["data_evento"])
        self.assertEqual((k["200"]["status_revisao"], k["201"]["status_revisao"], k["202"]["status_revisao"], k["203"]["status_revisao"]),
                         ("pendente", "pendente", "pendente", "confirmado"))
        self.assertEqual((k["201"]["status_financeiro"], k["202"]["status_financeiro"], k["203"]["status_financeiro"]), ("parcial", "cortesia", "pendente"))
        self.assertEqual(self._um("SELECT quantidade FROM locacao_itens WHERE locacao_id=?", k["203"]["id"]), 1)
        com_pendencia = self._pendencias(MOTIVO_CONTRATO_COM_PENDENCIA)
        self.assertEqual(len(com_pendencia), 2)
        self.assertEqual(com_pendencia[0], "cliente não identificado: Cliente Que Não Existe")
        self.assertNotIn("None", " ".join(com_pendencia))
        self.assertEqual(self._pendencias(MOTIVO_ITEM_NAO_MAPEADO), ["Betume Mágico"])
        self.assertEqual(len(self._pendencias(MOTIVO_SEM_ITENS)), 1)
        self.assertEqual(r.contagens["pendencias"], 4)
        textos = " ".join(p.texto for p in r.problemas)
        for trecho in ("Cliente Que Não Existe", 'Data "31/02/2024" ilegível. O contrato 201 entra sem data', "Betume Mágico", "não tem nenhum equipamento", "quantidade 1", "Talvez"):
            self.assertIn(trecho, textos)
        self.assertNotIn(".:", textos)

    def test_data_futura_ou_antiga_demais_entra_sem_data(self):
        self._importar(planilha(clientes=[["Nome", "CPF/CNPJ"], ["Fulano", CPF]]))
        r = self._importar(planilha(locacoes=[["Contrato", "Cliente", "Data", "Equipamento"], ["300", CPF, "01/01/2999", "Algo"], ["301", CPF, "01/01/1950", "Algo"],
                                              ["302", CPF, None, "Algo"]]))
        datas = [row[0] for row in self.conn.execute("SELECT data_evento FROM locacoes ORDER BY numero_original")]
        self.assertEqual(datas, [None, None, None])
        textos = [p.texto for p in r.problemas if "sem data" in p.texto]
        self.assertEqual(len(textos), 3)
        self.assertIn("Sem a data.", textos[2])

    def test_a_importacao_nao_da_commit_sozinha(self):
        importar(ler_planilha(planilha(CATALOGO, CLIENTES, LOCACOES)), self.conn)
        self.conn.rollback()
        for tabela in ("equipamentos", "clientes", "locacoes"):
            self.assertEqual(self._um(f"SELECT COUNT(*) FROM {tabela}"), 0, tabela)

    def test_texto_acima_do_limite_fica_de_fora_com_a_explicacao(self):
        r = self._importar(planilha(clientes=[["Nome", "Observações"], ["Fulano", "x" * 5000]]))
        self.assertEqual(len(r.graves), 1)
        self.assertIn("o máximo é", r.graves[0].texto)
        self.assertTrue(r.graves[0].texto.endswith("Escreva de forma mais curta. A linha fica de fora."))


class TestTelasDaImportacao(BaseComServidor):
    def setUp(self):
        self.pasta_backups = Path(database_mod.DATA_DIR) / "backups"
        for alvo, valor in (("DB_PATH", database_mod.DB_PATH), ("BACKUP_DIR", self.pasta_backups)):
            patcher = mock.patch.object(backup_mod, alvo, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pasta_das_conferencias = Path(database_mod.DATA_DIR) / "importacoes"

    def _enviar(self, conteudo, nome="dados.xlsx"):
        limite = "----fronteira-da-importacao"
        corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="arquivo"; filename="{nome}"\r\n'
                 "Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n").encode() + conteudo + f"\r\n--{limite}--\r\n".encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=60)
        try:
            conn.request("POST", "/config/importar-planilha/conferir", body=corpo,
                         headers={"Cookie": f"locacao_sessao={self.token}", "Content-Type": f"multipart/form-data; boundary={limite}"})
            r = conn.getresponse()
            return r.status, r.getheader("Location") or "", r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    @staticmethod
    def _codigo(html):
        achou = re.search(r'name="codigo" value="([0-9a-f]{32})"', html)
        return achou.group(1) if achou else None

    def test_a_tela_tem_o_modelo_e_o_envio(self):
        r = self._pedido("GET", "/config/importar-planilha")
        self.assertEqual(r.status, 200)
        self.assertIn('href="/config/importar-planilha/modelo.xlsx"', r.corpo)
        self.assertIn('enctype="multipart/form-data"', r.corpo)
        self.assertIn('accept=".xlsx"', r.corpo)
        self.assertIn('href="/config/importar-planilha"', self._pedido("GET", "/config").corpo)        # o cartão em Configurações

    def test_baixar_o_modelo(self):
        r = self._pedido("GET", "/config/importar-planilha/modelo.xlsx")
        self.assertEqual(r.status, 200)
        self.assertTrue(r.cabecalhos["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
        self.assertIn('filename="modelo-de-importacao.xlsx"', r.cabecalhos["content-disposition"])
        self.assertEqual(openpyxl.load_workbook(io.BytesIO(r.bytes)).sheetnames, ["Leia-me", "Catálogo", "Clientes", "Locações"])

    def test_conferir_mostra_o_resumo_sem_gravar_e_confirmar_grava_com_backup(self):
        nomes = ("Gerador de Tela", "Cavaletes de Tela")
        catalogo = [CATALOGO[0], [nomes[0], "Energia", None, None, None, 1, 2, 3, 4, None, None], [nomes[1], "Estruturas", None, None, None, 1, 2, 3, 4, None, None],
                    [None, "Sem nome", None, None, None, 1, 1, 1, 1, None, None]]
        status, local, html = self._enviar(planilha(catalogo=catalogo), nome="minha planilha.xlsx")
        self.assertEqual((status, local), (200, ""))
        self.assertIn("Conferência da importação", html)
        self.assertIn("minha planilha.xlsx", html)
        self.assertIn("Fica de fora", html)
        self.assertIn("Sem o nome do equipamento", html)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome IN (?, ?)", *nomes), 0)     # conferir não grava
        codigo = self._codigo(html)
        self.assertIsNotNone(codigo)
        self.assertTrue((self.pasta_das_conferencias / f"{codigo}.xlsx").exists())
        backups_antes = set(self.pasta_backups.glob("*antes-importacao*")) if self.pasta_backups.exists() else set()
        r = self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": codigo})
        self.assertEqual((r.status, r.caminho, r.tipo), (303, "/config/importar-planilha", "success"), r.msg)
        self.assertIn("2 equipamentos", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome IN (?, ?)", *nomes), 2)
        self.assertEqual(len(set(self.pasta_backups.glob("*antes-importacao*")) - backups_antes), 1)
        self.assertFalse((self.pasta_das_conferencias / f"{codigo}.xlsx").exists())
        de_novo = self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": codigo})          # o mesmo código não importa duas vezes
        self.assertEqual((de_novo.status, de_novo.tipo), (303, "danger"))
        self.assertIn("não vale mais", de_novo.msg)

    def test_contrato_com_pendencia_avisa_em_amarelo(self):
        n = self._n()
        conteudo = planilha(locacoes=[["Contrato", "Cliente", "Data", "Equipamento"], [f"T-{n}", "Ninguém Conhecido", "10/05/2024", "Coisa Que Não Existe"]])
        _status, _local, html = self._enviar(conteudo)
        self.assertIn("Entra com ressalva", html)
        r = self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": self._codigo(html)})
        self.assertEqual((r.status, r.tipo), (303, "warning"))
        self.assertIn("Importação feita: 0 equipamentos, 0 clientes e 1 contrato.", r.msg)
        self.assertIn("2 itens foram para a Fila de revisão.", r.msg)

    def test_com_um_so_de_cada_o_texto_fica_no_singular(self):
        n = self._n()
        self._equipamento(nome=f"Já existe {n}")
        linha = lambda nome: [nome, "Energia", None, None, None, 1, 2, 3, 4, None, None]
        html = self._enviar(planilha(catalogo=[CATALOGO[0], linha(f"Só um {n}"), linha(f"Já existe {n}")]))[2]
        self.assertIn('data-confirma="Importar 1 equipamento, 0 clientes e 0 contratos agora?', html)
        self.assertIn("1 já estava no catálogo", html)

    def test_planilha_sem_nada_novo_nao_oferece_o_botao_de_importar(self):
        _status, _local, html = self._enviar(planilha(catalogo=[["Nome", "Categoria"], [None, "Só categoria"]]))
        self.assertIn("Nada novo para importar", html)
        self.assertNotIn("/config/importar-planilha/confirmar", html)

    def test_arquivo_que_nao_e_planilha_volta_com_o_motivo(self):
        status, local, _html = self._enviar(b"nome;telefone\nFulano;123", nome="clientes.csv")
        self.assertEqual(status, 303)
        consulta = parse_qs(urlparse(local).query)
        self.assertEqual(urlparse(local).path, "/config/importar-planilha")
        self.assertEqual(consulta["tipo"], ["danger"])
        self.assertIn("não é uma planilha do Excel", consulta["msg"][0])

    def test_codigo_invalido_ou_inventado_nao_importa_nada(self):
        for codigo in ("", "../../locacao", "0" * 32, "ABC"):
            with self.subTest(codigo=codigo):
                r = self._pedido("POST", "/config/importar-planilha/confirmar", {"codigo": codigo})
                self.assertEqual((r.status, r.tipo), (303, "danger"))

    def test_conferencias_esquecidas_somem_depois_de_um_dia(self):
        self.pasta_das_conferencias.mkdir(parents=True, exist_ok=True)
        velho = self.pasta_das_conferencias / ("a" * 32 + ".xlsx")
        velho.write_bytes(b"PK")
        dois_dias = time.time() - 48 * 3600
        os.utime(velho, (dois_dias, dois_dias))
        self._enviar(planilha(catalogo=[["Nome", "Categoria"]]))
        self.assertFalse(velho.exists())


if __name__ == "__main__":
    unittest.main()
