"""Testes: aviso de edição simultânea (app/edicao_simultanea.py) — duas pessoas abrem o mesmo registro para editar, uma salva, e a outra NÃO apaga em silêncio o que a primeira salvou.

Para cada tela de edição (cliente, fornecedor, equipamento, unidade, conta a receber, conta a pagar, lançamento do caixa, ordem de serviço, plano de manutenção, contrato e
relatório do contrato):
- a tela traz uma "versão" escondida do registro, que não muda enquanto ninguém mexe nele;
- a pessoa B salva (certo); a pessoa A, que abriu a tela antes, tenta salvar: NADA é gravado, volta para a mesma tela de edição com um aviso amarelo;
- com a tela aberta de novo (versão nova), A salva normalmente;
- sem a versão no formulário (tela aberta antes desta função, programa de teste), salva como sempre salvou.

Travas: toda rota de edição do sistema tem de ter o campo `versao` (ou estar na lista dos poucos casos que ficam de fora), e todo formulário de edição leva o campo escondido.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_edicao_simultanea
"""
import inspect
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.edicao_simultanea as edicao
from app.main import app
from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_rotas import rotas_planas
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
TOKEN = re.compile(r'name="versao" value="([0-9a-f]{16})"')
AVISO = "alterado por outra pessoa"


def _banco_de_teste():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript((RAIZ / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


class TestVersaoDoRegistro(unittest.TestCase):
    def setUp(self):
        self.conn = _banco_de_teste()
        self.addCleanup(self.conn.close)
        self.id = self.conn.execute("INSERT INTO clientes (nome, cpf_cnpj, observacoes) VALUES ('Maria', '111', 'x') RETURNING id").fetchone()[0]

    def _versao(self):
        return edicao.versao_do_registro(self.conn, "clientes", self.id)

    def test_a_versao_e_estavel_e_curta(self):
        self.assertEqual(self._versao(), self._versao())
        self.assertRegex(self._versao(), r"^[0-9a-f]{16}$")

    def test_mudar_um_campo_que_a_tela_edita_muda_a_versao(self):
        for campo, valor in (("nome", "Maria B"), ("cpf_cnpj", "222"), ("observacoes", "outra"), ("cidade", "Campinas"), ("cep", "13010-000"), ("uf", "SP")):
            antes = self._versao()
            self.conn.execute(f"UPDATE clientes SET {campo}=? WHERE id=?", (valor, self.id))
            self.assertNotEqual(self._versao(), antes, campo)

    def test_mudar_o_que_a_tela_nao_edita_nao_muda_a_versao(self):
        antes = self._versao()
        self.conn.execute("UPDATE clientes SET ativo=0, restricao=1, status_revisao='confirmado', atualizado_em='2030-01-01' WHERE id=?", (self.id,))
        self.assertEqual(self._versao(), antes)

    def test_registro_que_nao_existe_tem_versao_vazia_e_nunca_e_conflito(self):
        self.assertEqual(edicao.versao_do_registro(self.conn, "clientes", 999), "")
        self.assertFalse(edicao.alterado_por_outra_pessoa(self.conn, "clientes", 999, "abc123"))

    def test_sem_versao_no_formulario_nunca_barra(self):
        from fastapi import Form
        for ausente in ("", None, "   ", Form("")):      # o último é o que uma rota chamada direto (sem o formulário) recebe no lugar do texto
            self.assertFalse(edicao.alterado_por_outra_pessoa(self.conn, "clientes", self.id, ausente))

    def test_versao_igual_passa_e_diferente_barra(self):
        atual = self._versao()
        self.assertFalse(edicao.alterado_por_outra_pessoa(self.conn, "clientes", self.id, atual))
        self.assertFalse(edicao.alterado_por_outra_pessoa(self.conn, "clientes", self.id, f"  {atual}  "))
        self.assertTrue(edicao.alterado_por_outra_pessoa(self.conn, "clientes", self.id, "0" * 16))

    def test_a_lista_de_itens_do_contrato_entra_na_versao_mas_o_valor_calculado_nao(self):
        cli = self.id
        loc = self.conn.execute("INSERT INTO locacoes (cliente_id, origem, data_evento) VALUES (?, 'sistema', '2026-09-01') RETURNING id", (cli,)).fetchone()[0]
        item = self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade, valor_calculado) VALUES (?, 'Cavalete', 1, 10) RETURNING id", (loc,)).fetchone()[0]
        v = lambda: edicao.versao_do_registro(self.conn, "locacoes", loc)      # noqa: E731
        antes = v()
        self.conn.execute("UPDATE locacao_itens SET valor_calculado=99, precos_json='{}' WHERE id=?", (item,))
        self.assertEqual(v(), antes)                                           # contas do sistema não são "o que a pessoa editou"
        self.conn.execute("UPDATE locacao_itens SET quantidade=2 WHERE id=?", (item,))
        self.assertNotEqual(v(), antes)
        depois = v()
        self.conn.execute("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Escora', 1)", (loc,))
        self.assertNotEqual(v(), depois)                                       # um item novo (por exemplo, de uma troca) também conta

    def test_toda_tabela_listada_existe_com_as_colunas_listadas(self):
        for tabela, colunas in edicao.COLUNAS.items():
            existentes = {r[1] for r in self.conn.execute(f"PRAGMA table_info({tabela})")}
            self.assertEqual(set(colunas) - existentes, set(), tabela)
        for tabela, consultas in edicao.FILHOS.items():
            for consulta in consultas:
                self.conn.execute(consulta, (0,)).fetchall()           # a consulta é válida


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        apontar_backups_para(self, Path(self._pasta.name))
        self.ids = montar_dados(self)

    # ---- a versão que a tela traz
    def _versao_da_tela(self, caminho, depois_de=None):
        html = self._pedido("GET", caminho).corpo
        if depois_de:
            html = html.split(depois_de, 1)[1]
        achado = TOKEN.search(html)
        self.assertIsNotNone(achado, f"{caminho} não traz a versão")
        return achado.group(1)

    def _conflito(self, resposta, tela_de_edicao):
        self.assertEqual((resposta.status, resposta.tipo, resposta.caminho), (303, "warning", tela_de_edicao), resposta.msg)
        self.assertIn(AVISO, resposta.msg)
        self.assertIn("Nada foi gravado", resposta.msg)

    def _sem_conflito(self, resposta):
        self.assertNotIn(AVISO, resposta.msg)
        self.assertIn(resposta.tipo, ("success", "warning"), resposta.msg)

    def _roteiro(self, tela, postar, ler, valor_b="Salvo por B", valor_a="Salvo por A"):
        """`postar(valor, versao)` salva o registro (devolve a resposta); `ler()` lê o valor gravado. O roteiro inteiro do aviso."""
        v_aberta = self._versao_da_tela(tela)
        self.assertEqual(self._versao_da_tela(tela), v_aberta, "a versão muda sozinha")
        # B abre a mesma tela e salva primeiro
        self._sem_conflito(postar(valor_b, v_aberta))
        self.assertEqual(ler(), valor_b)
        # A, que abriu antes, tenta salvar: recusado, nada gravado, volta para a tela de edição
        self._conflito(postar(valor_a, v_aberta), tela.split("?")[0])
        self.assertEqual(ler(), valor_b, "o que A tentou salvar passou por cima do que B salvou")
        # A abre de novo (versão nova) e salva
        v_nova = self._versao_da_tela(tela)
        self.assertNotEqual(v_nova, v_aberta)
        self._sem_conflito(postar(valor_a, v_nova))
        self.assertEqual(ler(), valor_a)
        # sem a versão no formulário, salva como sempre salvou
        self._sem_conflito(postar(valor_b, ""))
        self.assertEqual(ler(), valor_b)


class TestTelasDeEdicao(_Base):
    def test_cliente(self):
        cli = self.ids["cli"]
        self._roteiro(f"/clientes/{cli}/editar",
                      lambda v, ver: self._pedido("POST", f"/clientes/{cli}/editar", {"nome": v, "tipo_pessoa": "PF", "versao": ver}),
                      lambda: self._um("SELECT nome FROM clientes WHERE id=?", cli))

    def test_fornecedor(self):
        forn = self.ids["forn"]
        self._roteiro(f"/fornecedores/{forn}/editar",
                      lambda v, ver: self._pedido("POST", f"/fornecedores/{forn}/editar", {"razao_social": v, "versao": ver}),
                      lambda: self._um("SELECT razao_social FROM fornecedores WHERE id=?", forn))

    def _dados_do_equipamento(self, equip, **mudancas):
        e = self._sql("SELECT nome, categoria, status, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, quantidade_total, "
                      "valor_aquisicao, observacoes FROM equipamentos WHERE id=?", equip)[0]
        campos = ("nome", "categoria", "status", "tipo_precificacao", "unidade", "preco_diaria", "preco_semana", "preco_quinzena", "preco_mes", "preco_venda",
                  "quantidade_total", "valor_aquisicao", "observacoes")
        dados = {c: ("" if v is None else v) for c, v in zip(campos, e)}
        dados.update(mudancas)
        return dados

    def test_equipamento(self):
        equip = self.ids["equip"]
        self._roteiro(f"/equipamentos/{equip}/editar",
                      lambda v, ver: self._pedido("POST", f"/equipamentos/{equip}/editar", self._dados_do_equipamento(equip, nome=v, versao=ver)),
                      lambda: self._um("SELECT nome FROM equipamentos WHERE id=?", equip))

    def test_unidade_do_equipamento_cada_unidade_tem_a_sua_versao(self):
        equip, unid = self.ids["equip"], self.ids["unid"]
        tela = f"/equipamentos/{equip}/editar"
        acao = f'action="/equipamentos/{equip}/unidades/{unid}/editar"'

        def postar(valor, versao):
            return self._pedido("POST", f"/equipamentos/{equip}/unidades/{unid}/editar", {"patrimonio": valor, "observacoes": "", "horimetro_ativo": "1", "versao": versao})

        v_aberta = self._versao_da_tela(tela, depois_de=acao)
        self.assertNotEqual(v_aberta, self._versao_da_tela(tela))                  # a da unidade não é a do equipamento
        self._sem_conflito(postar(f"B-{self._n()}", v_aberta))
        self._conflito(postar(f"A-{self._n()}", v_aberta), tela)
        self.assertTrue(self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", unid).startswith("B-"))
        self._sem_conflito(postar(f"A-{self._n()}", self._versao_da_tela(tela, depois_de=acao)))
        self._sem_conflito(postar(f"C-{self._n()}", ""))

    def test_conta_a_receber(self):
        cr = self.ids["cr_avulsa"]
        self._roteiro(f"/financeiro/receber/{cr}/editar",
                      lambda v, ver: self._pedido("POST", f"/financeiro/receber/{cr}/editar", {"descricao": v, "valor": "50", "vencimento": "2026-10-30", "forma_pagamento": "", "versao": ver}),
                      lambda: self._um("SELECT descricao FROM contas_receber WHERE id=?", cr))

    def test_conta_a_pagar(self):
        cp = self.ids["cp"]
        self._roteiro(f"/financeiro/pagar/{cp}/editar",
                      lambda v, ver: self._pedido("POST", f"/financeiro/pagar/{cp}/editar", {"descricao": v, "valor": "70", "vencimento": "2026-10-30", "categoria": "Peças", "versao": ver}),
                      lambda: self._um("SELECT descricao FROM contas_pagar WHERE id=?", cp))

    def test_lancamento_do_caixa(self):
        mov = self.ids["mov"]
        self._roteiro(f"/financeiro/movimentacao/{mov}/editar",
                      lambda v, ver: self._pedido("POST", f"/financeiro/movimentacao/{mov}/editar", {
                          "tipo": "entrada", "valor": "30", "data": "2026-09-30", "categoria": "Venda", "descricao": v, "forma_pagamento": "", "responsavel": "",
                          "motivo": "Correção feita pelo teste automático", "versao": ver}),
                      lambda: self._um("SELECT descricao FROM movimentacoes WHERE id=?", mov))

    def test_ordem_de_servico(self):
        os_id = self.ids["os"]
        prioridade = self._um("SELECT prioridade FROM manutencao_os WHERE id=?", os_id)
        self._roteiro(f"/manutencao/os/{os_id}",
                      lambda v, ver: self._pedido("POST", f"/manutencao/os/{os_id}/editar", {
                          "prioridade": prioridade, "problema": "não liga", "causa": "", "servico_realizado": "", "pecas_utilizadas": "", "responsavel": "",
                          "fornecedor_id": "", "data_prevista": "", "observacoes": v, "versao": ver}),
                      lambda: self._um("SELECT observacoes FROM manutencao_os WHERE id=?", os_id))

    def test_plano_de_manutencao(self):
        plano = self.ids["plano"]
        self._roteiro(f"/manutencao/planos/{plano}/editar",
                      lambda v, ver: self._pedido("POST", f"/manutencao/planos/{plano}/editar", {
                          "nome": v, "intervalo_horas": "", "intervalo_meses": "6", "data_limite": "", "base_horimetro": "", "base_data": "", "aviso_horas": "",
                          "aviso_dias": "", "observacoes": "", "intervalo_dias_campo": "", "versao": ver}),
                      lambda: self._um("SELECT nome FROM manutencao_planos WHERE id=?", plano))

    def test_contrato(self):
        loc, cli, item, equip_c = self.ids["loc"], self.ids["cli"], self.ids["item"], self.ids["equip_c"]
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        self._roteiro(f"/calculadora?locacao_id={loc}",
                      lambda v, ver: self._editar_contrato(loc, cli, numero, [(item, equip_c, 10, "diaria")], obra_rua=v, versao=ver),
                      lambda: self._um("SELECT endereco_evento FROM locacoes WHERE id=?", loc).split(",")[0].strip())

    def test_contrato_que_ganhou_um_item_de_outra_forma_tambem_e_conflito(self):
        """Mudar só a lista de itens (sem tocar nos campos do contrato) também conta como "alguém mexeu"."""
        loc, cli, item, equip_c = self.ids["loc"], self.ids["cli"], self.ids["item"], self.ids["equip_c"]
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        v_aberta = self._versao_da_tela(f"/calculadora?locacao_id={loc}")
        self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade, periodo) VALUES (?, ?, 'Item de outro computador', 1, 'diaria')", loc, equip_c)
        r = self._editar_contrato(loc, cli, numero, [(item, equip_c, 10, "diaria")], versao=v_aberta)
        self._conflito(r, "/calculadora")
        self.assertIn(f"locacao_id={loc}", r.local)

    def test_relatorio_do_contrato(self):
        loc, rel, item = self.ids["loc"], self.ids["rel"], self.ids["item"]
        numero = self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", rel)
        self._roteiro(f"/locacoes/{loc}/relatorio/{rel}/editar",
                      lambda v, ver: self._editar_relatorio(loc, rel, "devolucao_parcial", numero, "2026-09-05T10:00", [(item, 2)], observacoes=v, versao=ver),
                      lambda: self._um("SELECT observacoes FROM relatorios_devolucao WHERE id=?", rel))

    def test_cadastro_que_sumiu_continua_dando_a_mensagem_de_nao_encontrado(self):
        r = self._pedido("POST", "/clientes/99999999/editar", {"nome": "X", "tipo_pessoa": "PF", "versao": "abcdef0123456789"})
        self.assertEqual((r.tipo, r.msg), ("danger", "Cliente não encontrado. Volte à lista e abra de novo."))


class TestTravas(unittest.TestCase):
    SEM_AVISO = {"/clientes/{cliente_id}/telefone/{telefone_id}/editar"}      # um telefone solto da ficha: trocar o número não perde nada do cadastro

    def test_toda_rota_de_edicao_tem_o_campo_versao_ou_esta_na_lista_dos_que_ficam_de_fora(self):
        rotas = {r.path: r for r in rotas_planas(app) if "POST" in r.methods and r.path.endswith("/editar")}
        sem = sorted(p for p, r in rotas.items() if p not in self.SEM_AVISO and "versao" not in inspect.signature(r.endpoint).parameters)
        self.assertEqual(sem, [], "rota de edição sem o aviso de edição simultânea (acrescente `versao` e a conferência, ou justifique em SEM_AVISO)")
        self.assertGreaterEqual(len(rotas), 11)

    def test_todo_formulario_de_edicao_leva_a_versao_escondida(self):
        problemas = []
        for tela in sorted((RAIZ / "app" / "templates").glob("*.html")):
            texto = tela.read_text(encoding="utf-8")
            for achado in re.finditer(r"<form\b[^>]*action=\"[^\"]*editar[^\"]*\"[^>]*>", texto):
                if "telefone" in achado.group(0):
                    continue
                trecho = texto[achado.end():achado.end() + 500]
                if 'name="versao"' not in trecho:
                    problemas.append(f"{tela.name}: {achado.group(0)[:80]}")
        self.assertEqual(problemas, [])


if __name__ == "__main__":
    unittest.main()
