"""Testes da união de cadastros de clientes (melhoria 7 da análise de 12/11/2026): app/utils/uniao_de_clientes.py, num banco na memória (nunca toca o banco real).

O que se trava aqui:
- a regra de documento (a decisão de 15/09/2026): dois CPFs (ou dois CNPJs) diferentes e nada parecidos são pessoas diferentes e a união é recusada; CPF de um lado e CNPJ do outro é a
  mesma pessoa (o CNPJ vira o documento); documentos PARECIDOS (erro de digitação) só unem depois de a pessoa dizer qual está certo;
- tudo o que o cadastro que sai tinha vai para o que fica (contratos, contas, telefones que ainda não existem lá) e o que estava em branco é preenchido; o que já estava preenchido não é trocado;
- a restrição ("não alugar mais") nunca se perde; o cadastro que sai fica inativo e nada é apagado; a nota cabe no limite das observações;
- as pendências da Fila que a união resolveu saem, com a decisão escrita;
- desfazer devolve só o que ainda está no lugar (contrato que foi passado a outro cliente depois, e campo que alguém editou depois, ficam como estão).

Rodar com:
    python -m unittest tests.test_uniao_de_clientes
"""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.database import SCHEMA_PATH  # noqa: E402
from app.utils import (  # noqa: E402
    MOTIVO_DOCUMENTO_DE_OUTRO, MOTIVO_DUPLICADO, aplicar_restricao_por_financeiro, desfazer_uniao, digitos_verificadores_conferem, documentos_parecidos, documentos_permitem_unir, previa_da_uniao,
    ultimos_digitos_do_telefone, unioes_recentes, uniao_do_cadastro_que_saiu, unir_clientes,
)
from app.validacao import LIMITE_OBSERVACOES  # noqa: E402

CPF_A, CPF_A_ERRADO = "111.444.777-35", "111.444.777-36"          # o primeiro é um CPF de exemplo válido; o segundo difere num dígito e não confere
CPF_B = "529.982.247-25"                                          # outro CPF válido, nada parecido com o primeiro
CNPJ_A, CNPJ_A_ERRADO = "11.222.333/0001-81", "11.222.333/0001-82"
CNPJ_B_DIFERENTE = "99.888.777/0001-66"                           # nada parecido com o CNPJ_A (e com dígito verificador errado: não é um CNPJ de verdade)


def _banco():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


class _Base(unittest.TestCase):
    def setUp(self):
        self.conn = _banco()

    def _cli(self, nome="Fulano de Tal", doc=None, tipo="PENDENTE", telefones=(), ativo=1, **campos):
        colunas = ["nome", "cpf_cnpj", "tipo_pessoa", "ativo", *campos]
        cid = self.conn.execute(f"INSERT INTO clientes ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))}) RETURNING id", [nome, doc, tipo, ativo, *campos.values()]).fetchone()[0]
        for t in telefones:
            self.conn.execute("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", (cid, t))
        return cid

    def _loc(self, cli, origem="migrado"):
        return self.conn.execute("INSERT INTO locacoes (cliente_id, origem, status_operacional, status_revisao) VALUES (?, ?, 'encerrado', 'confirmado') RETURNING id", (cli, origem)).fetchone()[0]

    def _conta(self, cli, loc=None, valor=100.0):
        return self.conn.execute("INSERT INTO contas_receber (cliente_id, locacao_id, valor, vencimento) VALUES (?, ?, ?, '2026-12-01') RETURNING id", (cli, loc, valor)).fetchone()[0]

    def _pend(self, cli, motivo=MOTIVO_DUPLICADO, detalhes="x", resolvido=0):
        return self.conn.execute("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes, resolvido) VALUES ('cliente', ?, ?, ?, ?) RETURNING id",
                                 (cli, motivo, detalhes, resolvido)).fetchone()[0]

    def _c(self, cli):
        return self.conn.execute("SELECT * FROM clientes WHERE id=?", (cli,)).fetchone()

    def _donos_dos_contratos(self, *contratos):
        return [self.conn.execute("SELECT cliente_id FROM locacoes WHERE id=?", (c,)).fetchone()[0] for c in contratos]

    def _tels(self, cli):
        return [r[0] for r in self.conn.execute("SELECT telefone FROM cliente_telefones WHERE cliente_id=? ORDER BY id", (cli,))]

    def _pe(self, pid):
        return self.conn.execute("SELECT * FROM revisao_pendente WHERE id=?", (pid,)).fetchone()

    def _unir(self, a, b, **kw):
        r, erro = unir_clientes(self.conn, a, b, "admin", **kw)
        self.assertIsNone(erro, erro)
        return r


class TestAjudantesDeDocumentoETelefone(unittest.TestCase):
    def test_digitos_verificadores(self):
        self.assertTrue(digitos_verificadores_conferem(CPF_A))
        self.assertFalse(digitos_verificadores_conferem(CPF_A_ERRADO))
        self.assertTrue(digitos_verificadores_conferem(CNPJ_A))
        self.assertFalse(digitos_verificadores_conferem(CNPJ_A_ERRADO))
        self.assertTrue(digitos_verificadores_conferem("52998224725"))                    # sem pontuação também vale

    def test_sem_11_nem_14_numeros_ou_todos_iguais_nao_ha_resposta(self):
        for texto in (None, "", "123", "11111111111", "00000000000000", "abc"):
            self.assertIsNone(digitos_verificadores_conferem(texto), texto)

    def test_documentos_parecidos(self):
        self.assertTrue(documentos_parecidos(CPF_A, CPF_A_ERRADO))
        self.assertTrue(documentos_parecidos(CPF_A, "111.444.777-53"))                    # dois dígitos trocados de lugar
        self.assertTrue(documentos_parecidos("111.111.111-11", "111.111.222-11"))         # 3 dígitos diferentes: ainda é parecido
        self.assertFalse(documentos_parecidos("111.111.111-11", "111.111.222-22"))        # 6 diferentes: não
        self.assertFalse(documentos_parecidos(CPF_A, CPF_A))                              # igual não é "parecido": é o mesmo
        self.assertFalse(documentos_parecidos(CPF_A, CNPJ_A))                             # tamanhos diferentes
        self.assertFalse(documentos_parecidos(CPF_A, None))
        self.assertFalse(documentos_parecidos("", ""))

    def test_quando_a_uniao_e_permitida_pelos_documentos(self):
        self.assertTrue(documentos_permitem_unir(None, CPF_A))                            # em branco de um lado
        self.assertTrue(documentos_permitem_unir(CPF_A, CPF_A))                           # o mesmo documento
        self.assertTrue(documentos_permitem_unir(CPF_A, CNPJ_A))                          # CPF e CNPJ: a mesma pessoa
        self.assertTrue(documentos_permitem_unir(CPF_A, CPF_A_ERRADO))                    # parecidos: a pessoa escolhe
        self.assertFalse(documentos_permitem_unir(CPF_A, CPF_B))                          # dois CPFs bem diferentes: pessoas diferentes
        self.assertFalse(documentos_permitem_unir(CNPJ_A, CNPJ_B_DIFERENTE))

    def test_telefone_com_e_sem_o_nono_digito_e_com_anotacao_e_o_mesmo(self):
        a, b = ultimos_digitos_do_telefone("(19) 99900-2639 (vivo)"), ultimos_digitos_do_telefone("(19) 9900-2639")
        self.assertEqual((a, b), ("99002639", "99002639"))
        self.assertIsNone(ultimos_digitos_do_telefone("12345"))
        self.assertIsNone(ultimos_digitos_do_telefone(None))
        self.assertEqual(ultimos_digitos_do_telefone("(19) 98000-7444 (Paulo 2)"), "80007444")  # o "2" da anotação não conta


class TestPrevia(_Base):
    def test_conta_o_que_vai_ser_movido(self):
        a, b = self._cli("A", telefones=["(19) 99999-1111"]), self._cli("B", telefones=["(19) 99999-1111", "(19) 98888-2222"])
        self._loc(b), self._loc(b), self._conta(b)
        p = previa_da_uniao(self.conn, a, b)
        self.assertIsNone(p["erro"])
        self.assertEqual((p["contratos"], p["contas"], p["telefones"], p["telefones_novos"]), (2, 1, 2, 1))                 # o telefone que já existe não conta como novo
        self.assertEqual(p["mantido"]["id"], a)
        self.assertEqual(p["removido"]["id"], b)
        self.assertIsNone(p["escolha_de_documento"])

    def test_a_previa_nao_grava_nada(self):
        a, b = self._cli("A"), self._cli("B", cidade="Campinas")
        self._loc(b)
        previa_da_uniao(self.conn, a, b)
        self.assertEqual(self._donos_dos_contratos(1), [b])
        self.assertEqual(self._c(b)["ativo"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM uniao_clientes").fetchone()[0], 0)

    def test_mostra_o_que_sera_preenchido(self):
        a, b = self._cli("A"), self._cli("B", cidade="Campinas", endereco="Rua 1", doc=CPF_A)
        p = previa_da_uniao(self.conn, a, b)
        self.assertEqual(sorted(p["campos"]), sorted([("Cidade", "Campinas"), ("Endereço", "Rua 1"), ("CPF/CNPJ", CPF_A)]))

    def test_recusas(self):
        a, b = self._cli("A"), self._cli("B")
        for mantido, removido, trecho in ((a, a, "ele mesmo"), (a, 9999, "não existe"), (9999, a, "não existe")):
            with self.subTest(mantido=mantido, removido=removido):
                p = previa_da_uniao(self.conn, mantido, removido)
                self.assertIn(trecho, p["erro"])
        inativo = self._cli("Inativo", ativo=0)
        self.assertIn("inativo", previa_da_uniao(self.conn, inativo, a)["erro"])

    def test_cadastro_ja_unido_nao_e_unido_de_novo_nem_fica(self):
        a, b, c = self._cli("A"), self._cli("B"), self._cli("C")
        self._unir(a, b)
        self.assertIn("já foi unido", previa_da_uniao(self.conn, c, b)["erro"])           # b já está unido a a
        self.assertIn("inativo", previa_da_uniao(self.conn, b, c)["erro"])                # b ficou inativo: não pode ser o que fica
        self.conn.execute("UPDATE clientes SET ativo=1 WHERE id=?", (b,))                 # reativado à mão, mas a união ainda vale
        self.assertIn("já foi unido a outro e não pode ser o que fica", previa_da_uniao(self.conn, b, c)["erro"])

    def test_dois_cpfs_bem_diferentes_sao_pessoas_diferentes(self):
        a, b = self._cli("A", doc=CPF_A), self._cli("B", doc=CPF_B)
        p = previa_da_uniao(self.conn, a, b)
        self.assertIn("pessoas diferentes", p["erro"])
        self.assertIn("Editar cliente", p["erro"])
        self.assertIsNone(unir_clientes(self.conn, a, b)[0])

    def test_documentos_parecidos_pedem_a_escolha_e_sugerem_o_que_confere(self):
        a, b = self._cli("A", doc=CPF_A_ERRADO), self._cli("B", doc=CPF_A)
        e = previa_da_uniao(self.conn, a, b)["escolha_de_documento"]
        self.assertEqual((e["mantido"]["documento"], e["mantido"]["confere"], e["removido"]["documento"], e["removido"]["confere"]), (CPF_A_ERRADO, False, CPF_A, True))
        self.assertEqual(e["sugerido"], "removido")

    def test_sem_sugestao_quando_os_dois_conferem_ou_nenhum_confere(self):
        for doc_a, doc_b in (("111.444.777-35", "111.444.777-36"), ("111.444.777-36", "111.444.777-37")):
            a, b = self._cli("A", doc=doc_a), self._cli("B", doc=doc_b)
            e = previa_da_uniao(self.conn, a, b)["escolha_de_documento"]
            self.assertEqual(e["sugerido"] is None, digitos_verificadores_conferem(doc_a) == digitos_verificadores_conferem(doc_b))

    def test_cpf_e_cnpj_juntos_nao_pedem_escolha_e_o_cnpj_prevalece(self):
        a, b = self._cli("A", doc=CPF_A, tipo="PF"), self._cli("B", doc=CNPJ_A, tipo="PJ")
        p = previa_da_uniao(self.conn, a, b)
        self.assertIsNone(p["erro"])
        self.assertIsNone(p["escolha_de_documento"])
        self.assertEqual(p["documento_antigo"], CPF_A)
        self.assertIn(("CPF/CNPJ", CNPJ_A), p["campos"])

    def test_a_restricao_que_passa_aparece_na_previa(self):
        a, b = self._cli("A"), self._cli("B", restricao=1, restricao_motivo="Não pagou")
        self.assertTrue(previa_da_uniao(self.conn, a, b)["restricao_passa"])
        self.assertFalse(previa_da_uniao(self.conn, b, a)["restricao_passa"])


class TestUnir(_Base):
    def test_move_contratos_contas_e_telefones_novos(self):
        a, b = self._cli("A", telefones=["(19) 99999-1111"]), self._cli("B", telefones=["(19) 98888-2222"])
        l1, l2 = self._loc(b), self._loc(b)
        c1 = self._conta(b, l1)
        r = self._unir(a, b)
        self.assertEqual(self._donos_dos_contratos(l1, l2), [a, a])
        self.assertEqual(self.conn.execute("SELECT cliente_id FROM contas_receber WHERE id=?", (c1,)).fetchone()[0], a)
        self.assertEqual(self._tels(a), ["(19) 99999-1111", "(19) 98888-2222"])
        self.assertEqual(self._tels(b), [])
        self.assertEqual((r["contratos"], r["contas"], r["telefones"]), (2, 1, 1))
        self.assertEqual((r["mantido"], r["removido"]), ("A", "B"))

    def test_telefone_que_o_cadastro_que_fica_ja_tem_nao_se_repete_nem_com_o_nono_digito(self):
        a, b = self._cli("A", telefones=["(19) 99900-2639 (vivo)"]), self._cli("B", telefones=["(19) 9900-2639 (vivo)", "(19) 98888-2222"])
        self._unir(a, b)
        self.assertEqual(self._tels(a), ["(19) 99900-2639 (vivo)", "(19) 98888-2222"])
        self.assertEqual(self._tels(b), ["(19) 9900-2639 (vivo)"])                        # o repetido fica no cadastro unido: nada é apagado

    def test_nada_e_apagado_e_o_cadastro_que_sai_fica_inativo_com_a_nota(self):
        a, b = self._cli("A", observacoes="Já tinha uma observação."), self._cli("B", observacoes="Cliente antigo.")
        antes = self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0]
        self._unir(a, b)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], antes)
        self.assertEqual(self._c(b)["ativo"], 0)
        self.assertIn("foi unido ao #%d" % a, self._c(b)["observacoes"])
        self.assertTrue(self._c(b)["observacoes"].startswith("Cliente antigo."))         # o que ele tinha continua
        obs = self._c(a)["observacoes"]
        self.assertTrue(obs.startswith("Já tinha uma observação."))
        self.assertIn("O cadastro #%d “B” foi unido a este." % b, obs)
        self.assertIn("Observações dele: Cliente antigo.", obs)

    def test_so_o_que_estava_em_branco_e_preenchido(self):
        a = self._cli("A", cidade="Campinas", endereco=None, apelido="  ")
        b = self._cli("B", cidade="Outra cidade", endereco="Rua 1, 10", apelido="Zé", uf="SP", cep="13010-000", inscricao_identidade="SP-1")
        self._unir(a, b)
        c = self._c(a)
        self.assertEqual((c["cidade"], c["endereco"], c["apelido"], c["uf"], c["cep"], c["inscricao_identidade"]), ("Campinas", "Rua 1, 10", "Zé", "SP", "13010-000", "SP-1"))

    def test_documento_so_de_um_lado_passa_para_quem_fica(self):
        a, b = self._cli("A"), self._cli("B", doc=CPF_A, tipo="PF", documento_original="111.444.777-35 (planilha)")
        self._unir(a, b)
        c = self._c(a)
        self.assertEqual((c["cpf_cnpj"], c["tipo_pessoa"], c["documento_original"]), (CPF_A, "PF", "111.444.777-35 (planilha)"))
        self.assertEqual(self._c(b)["cpf_cnpj"], CPF_A)                                   # o cadastro unido guarda o dele

    def test_tipo_de_pessoa_pendente_e_preenchido_mas_o_definido_nao_muda(self):
        a, b = self._cli("A", tipo="PENDENTE"), self._cli("B", tipo="PJ")
        self._unir(a, b)
        self.assertEqual(self._c(a)["tipo_pessoa"], "PJ")
        c, d = self._cli("C", tipo="PF"), self._cli("D", tipo="PJ")
        self._unir(c, d)
        self.assertEqual(self._c(c)["tipo_pessoa"], "PF")

    def test_cpf_e_cnpj_da_mesma_pessoa_o_cnpj_vira_o_documento(self):
        a, b = self._cli("A", doc=CPF_A, tipo="PF"), self._cli("B", doc=CNPJ_A, tipo="PJ")
        self._unir(a, b)
        c = self._c(a)
        self.assertEqual((c["cpf_cnpj"], c["tipo_pessoa"]), (CNPJ_A, "PJ"))
        self.assertIn(f"Outro documento: {CPF_A}.", c["observacoes"])

    def test_se_quem_fica_ja_tem_o_cnpj_ele_continua_e_o_cpf_vai_para_a_nota(self):
        a, b = self._cli("A", doc=CNPJ_A, tipo="PJ"), self._cli("B", doc=CPF_A, tipo="PF")
        self._unir(a, b)
        c = self._c(a)
        self.assertEqual((c["cpf_cnpj"], c["tipo_pessoa"]), (CNPJ_A, "PJ"))
        self.assertIn(f"Outro documento: {CPF_A}.", c["observacoes"])

    def test_documentos_parecidos_sem_a_escolha_nao_unem_e_nada_muda(self):
        a, b = self._cli("A", doc=CPF_A_ERRADO), self._cli("B", doc=CPF_A)
        l = self._loc(b)
        resultado, erro = unir_clientes(self.conn, a, b, "admin")
        self.assertIsNone(resultado)
        self.assertIn("Escolha qual CPF/CNPJ está certo", erro)
        self.assertEqual(self._donos_dos_contratos(l), [b])
        self.assertEqual((self._c(b)["ativo"], self._c(a)["cpf_cnpj"]), (1, CPF_A_ERRADO))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM uniao_clientes").fetchone()[0], 0)

    def test_escolha_invalida_vale_como_sem_escolha(self):
        a, b = self._cli("A", doc=CPF_A_ERRADO), self._cli("B", doc=CPF_A)
        self.assertIsNone(unir_clientes(self.conn, a, b, "admin", documento_certo="qualquer")[0])
        self.assertIsNone(unir_clientes(self.conn, a, b, "admin", documento_certo="")[0])

    def test_escolher_o_do_cadastro_unido_troca_o_documento_de_quem_fica(self):
        a, b = self._cli("A", doc=CPF_A_ERRADO), self._cli("B", doc=CPF_A)
        self._unir(a, b, documento_certo="removido")
        c = self._c(a)
        self.assertEqual(c["cpf_cnpj"], CPF_A)
        self.assertIn(f"Outro documento: {CPF_A_ERRADO}.", c["observacoes"])

    def test_escolher_o_de_quem_fica_mantem_e_anota_o_outro(self):
        a, b = self._cli("A", doc=CPF_A), self._cli("B", doc=CPF_A_ERRADO)
        self._unir(a, b, documento_certo="mantido")
        c = self._c(a)
        self.assertEqual(c["cpf_cnpj"], CPF_A)
        self.assertIn(f"Outro documento: {CPF_A_ERRADO}.", c["observacoes"])
        self.assertEqual(self._c(b)["cpf_cnpj"], CPF_A_ERRADO)                            # o cadastro unido guarda o documento dele

    def test_documentos_bem_diferentes_recusam_mesmo_com_escolha(self):
        a, b = self._cli("A", doc=CPF_A), self._cli("B", doc=CPF_B)
        l = self._loc(b)
        self.assertIsNone(unir_clientes(self.conn, a, b, "admin", documento_certo="removido")[0])
        self.assertEqual(self._donos_dos_contratos(l), [b])

    def test_a_restricao_de_quem_sai_passa_para_quem_fica(self):
        a, b = self._cli("A"), self._cli("B", restricao=1, restricao_motivo="Não devolveu a roçadeira")
        self._unir(a, b)
        self.assertEqual((self._c(a)["restricao"], self._c(a)["restricao_motivo"]), (1, "Não devolveu a roçadeira"))

    def test_restricao_sem_motivo_ganha_um_motivo(self):
        a, b = self._cli("A"), self._cli("B", restricao=1)
        self._unir(a, b)
        self.assertEqual(self._c(a)["restricao"], 1)
        self.assertIn("#%d" % b, self._c(a)["restricao_motivo"])

    def test_quem_fica_ja_com_restricao_guarda_o_motivo_dele(self):
        a, b = self._cli("A", restricao=1, restricao_motivo="Motivo A"), self._cli("B", restricao=1, restricao_motivo="Motivo B")
        self._unir(a, b)
        self.assertEqual(self._c(a)["restricao_motivo"], "Motivo A")

    def test_quem_sai_sem_restricao_nao_tira_a_de_quem_fica(self):
        a, b = self._cli("A", restricao=1, restricao_motivo="Motivo A"), self._cli("B")
        self._unir(a, b)
        self.assertEqual(self._c(a)["restricao"], 1)

    def test_pendencias_do_cadastro_que_sai_e_o_aviso_de_repetido_do_que_fica_saem_da_fila(self):
        a, b = self._cli("A"), self._cli("B")
        p_b = self._pend(b, MOTIVO_DUPLICADO, f"[cliente:{b}] e [cliente:{a}]")
        p_a = self._pend(a, MOTIVO_DUPLICADO, f"[cliente:{a}] e [cliente:{b}]")
        outra = self._pend(a, "Nome de cliente muito longo", "x")
        self._unir(a, b)
        for pid in (p_a, p_b):
            self.assertEqual(self._pe(pid)["resolvido"], 1)
            self.assertEqual(self._pe(pid)["resolvido_por"], "admin")
            self.assertEqual(self._pe(pid)["decisao"], f"Unido ao cadastro #{a} “A”")
        self.assertEqual(self._pe(outra)["resolvido"], 0)                                 # as de outros motivos não são tocadas

    def test_o_aviso_do_que_fica_continua_quando_ainda_ha_outro_cadastro_ativo_citado(self):
        a, b, c = self._cli("A"), self._cli("B"), self._cli("C")
        p_a = self._pend(a, MOTIVO_DUPLICADO, f"[cliente:{a}], [cliente:{b}], [cliente:{c}]")
        self._unir(a, b)
        self.assertEqual(self._pe(p_a)["resolvido"], 0)                                   # c ainda está ativo
        self._unir(a, c)
        self.assertEqual(self._pe(p_a)["resolvido"], 1)                                   # agora não sobrou nenhum

    def test_o_documento_da_planilha_que_ja_era_de_outro_cadastro_sai_da_fila(self):
        a, b = self._cli("A", doc=CPF_A), self._cli("B")
        p = self._pend(b, MOTIVO_DOCUMENTO_DE_OUTRO, f"O documento já é do cadastro [cliente:{a}]")
        self._unir(a, b)
        self.assertEqual(self._pe(p)["resolvido"], 1)

    def test_o_selo_de_revisao_acompanha_as_pendencias(self):
        a, b = self._cli("A", status_revisao="pendente"), self._cli("B", status_revisao="pendente")
        self._pend(a, MOTIVO_DUPLICADO, f"[cliente:{a}] e [cliente:{b}]"), self._pend(b, MOTIVO_DUPLICADO, f"[cliente:{b}] e [cliente:{a}]")
        self._unir(a, b)
        self.assertEqual((self._c(a)["status_revisao"], self._c(b)["status_revisao"]), ("confirmado", "confirmado"))

    def test_a_nota_encolhe_para_caber_no_limite_das_observacoes(self):
        longo = "x" * (LIMITE_OBSERVACOES - 200)
        a, b = self._cli("A", observacoes=longo), self._cli("B", observacoes="Observação do outro cadastro, bem longa " * 5)
        self._unir(a, b)
        obs = self._c(a)["observacoes"]
        self.assertLessEqual(len(obs), LIMITE_OBSERVACOES)
        self.assertTrue(obs.startswith(longo))
        self.assertIn("#%d" % b, obs)                                                     # coube a versão sem as observações do outro, ou a curta

    def test_sem_lugar_nenhum_as_observacoes_ficam_como_estao(self):
        cheio = "y" * (LIMITE_OBSERVACOES - 5)
        a, b = self._cli("A", observacoes=cheio), self._cli("B")
        self._unir(a, b)
        self.assertEqual(self._c(a)["observacoes"], cheio)                                # o cadastro continua salvando; a nota fica no histórico da união
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM uniao_clientes").fetchone()[0], 1)

    def test_observacao_enorme_do_outro_vai_cortada_na_nota(self):
        a, b = self._cli("A"), self._cli("B", observacoes="z" * 400)
        self._unir(a, b)
        obs = self._c(a)["observacoes"]
        self.assertIn("z" * 150 + "…", obs)
        self.assertNotIn("z" * 151, obs)

    def test_o_historico_da_uniao_guarda_o_que_mudou(self):
        a, b = self._cli("A", telefones=["(19) 99999-1111"]), self._cli("B", telefones=["(19) 98888-2222"], cidade="Campinas")
        loc = self._loc(b)
        conta = self._conta(b)
        p = self._pend(b)
        r = self._unir(a, b)
        linha = self.conn.execute("SELECT * FROM uniao_clientes WHERE id=?", (r["uniao_id"],)).fetchone()
        antes = json.loads(linha["antes_json"])
        self.assertEqual((linha["mantido_id"], linha["removido_id"], linha["usuario"], linha["desfeito_em"]), (a, b, "admin", None))
        self.assertEqual((antes["contratos"], antes["contas"], len(antes["telefones"]), antes["pendencias"]), ([loc], [conta], 1, [p]))
        self.assertEqual(antes["mantido"]["cidade"], [None, "Campinas"])                # [valor de antes, valor que a união gravou]
        self.assertEqual(antes["removido"]["ativo"], 1)

    def test_o_cadastro_que_fica_ganha_a_data_de_alteracao(self):
        a, b = self._cli("A"), self._cli("B")
        self.conn.execute("UPDATE clientes SET atualizado_em='2000-01-01 00:00:00' WHERE id IN (?, ?)", (a, b))
        loc = self._loc(b)
        self.conn.execute("UPDATE locacoes SET atualizado_em='2000-01-01 00:00:00' WHERE id=?", (loc,))
        self._unir(a, b)
        self.assertNotEqual(self._c(a)["atualizado_em"], "2000-01-01 00:00:00")           # quem estava editando vê o aviso de "alterado por outra pessoa"
        self.assertNotEqual(self.conn.execute("SELECT atualizado_em FROM locacoes WHERE id=?", (loc,)).fetchone()[0], "2000-01-01 00:00:00")

    def test_uniao_em_cadeia_no_mesmo_cadastro(self):
        a, b, c = self._cli("A"), self._cli("B"), self._cli("C")
        l1, l2 = self._loc(b), self._loc(c)
        self._unir(a, b)
        self._unir(a, c)
        self.assertEqual(self._donos_dos_contratos(l1, l2), [a, a])
        self.assertEqual([self._c(i)["ativo"] for i in (a, b, c)], [1, 0, 0])

    def test_recusada_nao_grava_nada(self):
        a, b = self._cli("A", doc=CPF_A), self._cli("B", doc=CPF_B)
        self._loc(b)
        self.assertIsNone(unir_clientes(self.conn, a, b)[0])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM uniao_clientes").fetchone()[0], 0)
        self.assertEqual(self._c(b)["observacoes"], None)


class TestDesfazer(_Base):
    def _unido(self, **extras):
        a = self._cli("A", telefones=["(19) 99999-1111"], status_revisao="pendente")
        b = self._cli("B", telefones=["(19) 98888-2222"], cidade="Campinas", observacoes="Obs do B", **extras)
        self.l1, self.l2, self.conta = self._loc(b), self._loc(b), None
        self.conta = self._conta(b, self.l1)
        self.p = self._pend(b)
        self.a, self.b = a, b
        self.uniao = self._unir(a, b)["uniao_id"]

    def test_devolve_tudo(self):
        self._unido()
        r, erro = desfazer_uniao(self.conn, self.uniao, "operador")
        self.assertIsNone(erro)
        self.assertEqual((r["contratos"], r["contas"], r["telefones"]), (2, 1, 1))
        self.assertEqual(self._donos_dos_contratos(self.l1, self.l2), [self.b, self.b])
        self.assertEqual(self.conn.execute("SELECT cliente_id FROM contas_receber WHERE id=?", (self.conta,)).fetchone()[0], self.b)
        self.assertEqual((self._tels(self.a), self._tels(self.b)), (["(19) 99999-1111"], ["(19) 98888-2222"]))
        a, b = self._c(self.a), self._c(self.b)
        self.assertEqual((b["ativo"], b["observacoes"], a["cidade"], a["observacoes"]), (1, "Obs do B", None, None))
        self.assertEqual(self.conn.execute("SELECT desfeito_por, desfeito_em IS NOT NULL FROM uniao_clientes").fetchone()[:], ("operador", 1))

    def test_os_itens_da_fila_voltam_a_abrir_com_o_selo(self):
        self._unido()
        self.assertEqual(self._pe(self.p)["resolvido"], 1)
        desfazer_uniao(self.conn, self.uniao)
        linha = self._pe(self.p)
        self.assertEqual((linha["resolvido"], linha["resolvido_em"], linha["resolvido_por"], linha["decisao"]), (0, None, None, None))
        self.assertEqual(self._c(self.b)["status_revisao"], "pendente")

    def test_contrato_que_foi_passado_a_outro_cliente_depois_fica_onde_esta(self):
        self._unido()
        outro = self._cli("Outro")
        self.conn.execute("UPDATE locacoes SET cliente_id=? WHERE id=?", (outro, self.l1))
        r, _ = desfazer_uniao(self.conn, self.uniao)
        self.assertEqual(r["contratos"], 1)
        self.assertEqual(self._donos_dos_contratos(self.l1, self.l2), [outro, self.b])

    def test_contrato_novo_do_cadastro_que_ficou_continua_com_ele(self):
        self._unido()
        novo = self._loc(self.a)
        desfazer_uniao(self.conn, self.uniao)
        self.assertEqual(self._donos_dos_contratos(novo), [self.a])

    def test_campo_editado_depois_da_uniao_nao_e_desfeito(self):
        self._unido()
        self.conn.execute("UPDATE clientes SET cidade='Jundiaí' WHERE id=?", (self.a,))      # alguém corrigiu a cidade depois
        desfazer_uniao(self.conn, self.uniao)
        self.assertEqual(self._c(self.a)["cidade"], "Jundiaí")

    def test_observacoes_do_cadastro_unido_editadas_depois_nao_sao_desfeitas(self):
        self._unido()
        self.conn.execute("UPDATE clientes SET observacoes='Escrevi outra coisa' WHERE id=?", (self.b,))
        desfazer_uniao(self.conn, self.uniao)
        self.assertEqual(self._c(self.b)["observacoes"], "Escrevi outra coisa")
        self.assertEqual(self._c(self.b)["ativo"], 1)

    def test_o_documento_trocado_pela_escolha_volta(self):
        a, b = self._cli("A", doc=CPF_A_ERRADO), self._cli("B", doc=CPF_A)
        uniao = self._unir(a, b, documento_certo="removido")["uniao_id"]
        self.assertEqual(self._c(a)["cpf_cnpj"], CPF_A)
        desfazer_uniao(self.conn, uniao)
        self.assertEqual(self._c(a)["cpf_cnpj"], CPF_A_ERRADO)

    def test_a_restricao_que_passou_volta(self):
        a, b = self._cli("A"), self._cli("B", restricao=1, restricao_motivo="Motivo B")
        uniao = self._unir(a, b)["uniao_id"]
        desfazer_uniao(self.conn, uniao)
        self.assertEqual((self._c(a)["restricao"], self._c(a)["restricao_motivo"]), (0, None))
        self.assertEqual(self._c(b)["restricao"], 1)

    def _nao_recebido(self, contrato):
        """O contrato marcado "Não recebido", como a tela faz: grava a situação e chama a restrição automática de quem é o dono agora."""
        self.conn.execute("UPDATE locacoes SET status_financeiro='nao_recebido' WHERE id=?", (contrato,))
        aplicar_restricao_por_financeiro(self.conn, self._donos_dos_contratos(contrato)[0], "nao_recebido")

    def _restricao(self, cli):
        c = self._c(cli)
        return c["restricao"], c["restricao_motivo"], c["ativo"]

    def test_quem_ficou_com_contrato_nao_recebido_continua_com_restricao(self):
        a, b = self._cli("A"), self._cli("B", restricao=1, restricao_motivo="Motivo B")
        contrato = self._loc(a)
        uniao = self._unir(a, b)["uniao_id"]
        self._nao_recebido(contrato)
        r, _ = desfazer_uniao(self.conn, uniao)
        self.assertEqual(self._restricao(a), (1, "Contrato com pagamento não recebido", 0))
        self.assertEqual(r["com_restricao"], ["A", "B"])

    def test_a_restricao_acompanha_o_contrato_nao_recebido_que_volta(self):
        a, b = self._cli("A"), self._cli("B")
        contrato = self._loc(b)
        uniao = self._unir(a, b)["uniao_id"]
        self._nao_recebido(contrato)
        r, _ = desfazer_uniao(self.conn, uniao)
        self.assertEqual(self._restricao(b), (1, "Contrato com pagamento não recebido", 0))
        self.assertEqual(r["com_restricao"], ["A", "B"])

    def test_restricao_que_alguem_liberou_depois_da_uniao_nao_volta(self):
        a, b = self._cli("A"), self._cli("B")
        contrato = self._loc(b)
        uniao = self._unir(a, b)["uniao_id"]
        self._nao_recebido(contrato)
        self.conn.execute("UPDATE clientes SET restricao=0, restricao_motivo=NULL, ativo=1 WHERE id=?", (a,))
        r, _ = desfazer_uniao(self.conn, uniao)
        self.assertEqual((self._c(a)["restricao"], self._c(b)["restricao"], r["com_restricao"]), (0, 0, []))

    def test_outro_cadastro_restrito_ainda_unido_mantem_a_restricao_e_so_o_ultimo_a_tira(self):
        a, b, c = self._cli("A"), self._cli("B", restricao=1, restricao_motivo="Motivo B"), self._cli("C", restricao=1, restricao_motivo="Motivo C")
        u1, u2 = self._unir(a, b)["uniao_id"], self._unir(a, c)["uniao_id"]
        r, _ = desfazer_uniao(self.conn, u1)
        self.assertEqual(self._restricao(a), (1, "Motivo C", 1))
        self.assertEqual(r["com_restricao"], ["A", "B"])
        r, _ = desfazer_uniao(self.conn, u2)
        self.assertEqual((self._restricao(a), r["com_restricao"]), ((0, None, 1), ["C"]))

    def test_desfazer_duas_vezes_e_uniao_que_nao_existe(self):
        self._unido()
        self.assertIsNone(desfazer_uniao(self.conn, self.uniao)[1])
        self.assertIn("já foi desfeita", desfazer_uniao(self.conn, self.uniao)[1])
        self.assertIn("não encontrada", desfazer_uniao(self.conn, 9999)[1])

    def test_nao_desfaz_enquanto_quem_ficou_foi_unido_a_outro(self):
        self._unido()
        c = self._cli("C")
        segunda = self._unir(c, self.a)["uniao_id"]
        resultado, erro = desfazer_uniao(self.conn, self.uniao)
        self.assertIsNone(resultado)
        self.assertIn("Desfaça essa união primeiro", erro)
        self.assertIsNone(desfazer_uniao(self.conn, segunda)[1])                            # desfeita a de cima...
        self.assertIsNone(desfazer_uniao(self.conn, self.uniao)[1])                         # ...a de baixo pode

    def test_depois_de_desfazer_da_para_unir_de_novo(self):
        self._unido()
        desfazer_uniao(self.conn, self.uniao)
        nova = self._unir(self.a, self.b)
        self.assertNotEqual(nova["uniao_id"], self.uniao)
        self.assertEqual(self._donos_dos_contratos(self.l1, self.l2), [self.a, self.a])

    def test_o_historico_antigo_nao_e_apagado(self):
        self._unido()
        desfazer_uniao(self.conn, self.uniao)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM uniao_clientes").fetchone()[0], 1)


class TestListagens(_Base):
    def test_unioes_recentes_so_as_que_valem_da_mais_nova_para_a_mais_antiga(self):
        a, b, c, d = (self._cli(n) for n in "ABCD")
        self._loc(b)
        u1 = self._unir(a, b)["uniao_id"]
        u2 = self._unir(a, c)["uniao_id"]
        u3 = self._unir(a, d)["uniao_id"]
        desfazer_uniao(self.conn, u2)
        lista = unioes_recentes(self.conn)
        self.assertEqual([u["id"] for u in lista], [u3, u1])
        self.assertEqual((lista[1]["mantido_nome"], lista[1]["removido_nome"], lista[1]["contratos"], lista[1]["usuario"]), ("A", "B", 1, "admin"))

    def test_o_limite_da_lista_vale(self):
        a = self._cli("A")
        for i in range(5):
            self._unir(a, self._cli(f"B{i}"))
        self.assertEqual(len(unioes_recentes(self.conn, limite=3)), 3)

    def test_o_cadastro_que_saiu_sabe_a_que_foi_unido(self):
        a, b = self._cli("A"), self._cli("B")
        self.assertIsNone(uniao_do_cadastro_que_saiu(self.conn, b))
        u = self._unir(a, b)["uniao_id"]
        achada = uniao_do_cadastro_que_saiu(self.conn, b)
        self.assertEqual((achada["id"], achada["mantido_id"], achada["mantido_nome"], achada["usuario"]), (u, a, "A", "admin"))
        self.assertIsNone(uniao_do_cadastro_que_saiu(self.conn, a))                      # o que ficou não foi unido a ninguém
        desfazer_uniao(self.conn, u)
        self.assertIsNone(uniao_do_cadastro_que_saiu(self.conn, b))


if __name__ == "__main__":
    unittest.main()
