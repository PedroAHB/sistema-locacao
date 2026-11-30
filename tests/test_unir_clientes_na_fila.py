"""Testes da melhoria 7 da análise da Fila de revisão de 12/11/2026, no sistema inteiro: unir cadastros de clientes repetidos pela Fila (as regras da união em si estão em tests/test_uniao_de_clientes.py).

Numa planilha real, os avisos de cliente repetido costumam ter CPF/CNPJ diferentes, quase todos com cara de erro de digitação; o sistema não une pessoas com documentos diferentes, mas deixa a pessoa escolher
qual de dois documentos PARECIDOS está certo (e mostra qual confere nos dígitos verificadores).

O que se trava aqui:
- a tabela de comparação: o botão "Manter este e unir o outro" só aparece quando dá para unir; as pistas ("telefone em comum", "mesmo CPF/CNPJ", "CPF/CNPJ parecidos") e o aviso de documentos diferentes;
- `GET /pendencias/unir`: a conferência (o que fica, o que é movido, o que muda), a escolha do documento, a recusa com o motivo, o endereço de volta só da própria Fila (ou da ficha de um cliente);
- `POST /pendencias/unir`: confirmação, situação igual à conferida, tudo ou nada, mensagem, Atividade, itens da Fila resolvidos;
- o aviso na ficha do cadastro unido, a lista de uniões na aba Resolvidos e `POST /pendencias/unir/{id}/desfazer`.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_unir_clientes_na_fila
"""
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers.pendencias_unir import _voltar_valido  # noqa: E402
from app.utils import MOTIVO_DUPLICADO  # noqa: E402
from tests.ajuda_fila import CPF_A, CPF_A_ERRADO, CPF_B, BaseDaFila  # noqa: E402

TELA = "?motivo=" + quote(MOTIVO_DUPLICADO)


class _BaseDaUniao(BaseDaFila):
    def setUp(self):
        super().setUp()
        self._sql("UPDATE uniao_clientes SET desfeito_em=datetime('now','localtime') WHERE desfeito_em IS NULL")       # as uniões de outros testes da classe não contam aqui

    def _cli(self, nome=None, doc=None, telefones=(), ativo=1, tipo="PENDENTE", **campos):
        cid = self._cliente(nome)
        self._sql("UPDATE clientes SET cpf_cnpj=?, ativo=?, tipo_pessoa=? WHERE id=?", doc, ativo, tipo, cid)
        for campo, valor in campos.items():
            self._sql(f"UPDATE clientes SET {campo}=? WHERE id=?", valor, cid)
        for t in telefones:
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", cid, t)
        return cid

    def _par(self, doc_a=None, doc_b=None, tel_a=(), tel_b=(), nome="Fulano Repetido"):
        """Dois cadastros de mesmo nome com o aviso de repetido no primeiro: (a, b, id do aviso)."""
        a, b = self._cli(f"{nome} {self._n()}", doc_a, tel_a), self._cli(None, doc_b, tel_b)
        self._sql("UPDATE clientes SET nome=(SELECT nome FROM clientes WHERE id=?) WHERE id=?", a, b)
        pid = self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"O mesmo nome está em 2 cadastros ativos: [cliente:{a}] (1 contrato), [cliente:{b}] (1 contrato).")
        return a, b, pid

    def _contratos(self, cliente, n=1):
        return [self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, numero_original, data_evento) VALUES (?, 'migrado', 'encerrado', ?, '2019-01-01') RETURNING id", cliente, f"N-{self._n()}")[0][0]
                for _ in range(n)]

    def _conferir(self, manter, *unir, voltar="/pendencias"):
        consulta = f"manter={manter}&" + "&".join(f"unir={u}" for u in unir) + f"&voltar={quote(voltar, safe='')}"
        return self._pedido("GET", "/pendencias/unir?" + consulta)

    def _unir(self, manter, unir, corpo_da_conferencia=None, **extra):
        """Une como o navegador faria: o que a conferência mandou (a situação conferida de cada cadastro) mais a confirmação."""
        conferencia = corpo_da_conferencia or self._conferir(manter, *unir).corpo
        dados = {"manter": manter, "unir": list(unir), "conferido": re.findall(r'name="conferido" value="([^"]*)"', conferencia), "confirmar": "1", "voltar": "/pendencias"}
        dados.update(extra)
        return self._pedido("POST", "/pendencias/unir", dados)

    def _dono(self, contrato):
        return self._um("SELECT cliente_id FROM locacoes WHERE id=?", contrato)

    def _ativo(self, cliente):
        return self._um("SELECT ativo FROM clientes WHERE id=?", cliente)

    def _unioes(self):
        return self._um("SELECT COUNT(*) FROM uniao_clientes WHERE desfeito_em IS NULL")


class TestTabelaDeComparacao(_BaseDaUniao):
    def _links(self, corpo, pid):
        return [h.replace("&amp;", "&") for h in re.findall(r'<a class="btn btn-ghost btn-sm" href="(/pendencias/unir\?[^"]*)"', self._linha(corpo, pid))]

    def test_cada_cadastro_ativo_tem_o_botao_de_manter_e_unir_o_outro(self):
        a, b, pid = self._par(tel_a=["(19) 99999-1111"], tel_b=["(19) 99999-1111"])
        links = self._links(self._tela(TELA), pid)
        self.assertEqual(len(links), 2)
        self.assertEqual(sorted(parse_qs(urlsplit(h).query)["manter"][0] for h in links), sorted([str(a), str(b)]))
        for h in links:
            consulta = parse_qs(urlsplit(h).query)
            outro = b if consulta["manter"] == [str(a)] else a
            self.assertEqual(consulta["unir"], [str(outro)])
            self.assertTrue(consulta["voltar"][0].startswith("/pendencias?motivo="))                  # volta para a mesma tela da Fila
        self.assertIn("Manter este e unir o outro", self._linha(self._tela(TELA), pid))

    def test_sem_outro_cadastro_ativo_nao_ha_botao(self):
        a, b, pid = self._par()
        self._sql("UPDATE clientes SET ativo=0 WHERE id=?", b)
        self.assertEqual(self._links(self._tela(TELA), pid), [])

    def test_o_cadastro_inativo_aparece_marcado_e_sem_botao_proprio(self):
        a, b, pid = self._par()
        self._sql("UPDATE clientes SET ativo=0 WHERE id=?", b)
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn('<span class="pill pill-muted">inativo</span>', linha)

    def test_pista_de_telefone_em_comum_mesmo_com_o_nono_digito(self):
        a, b, pid = self._par(tel_a=["(19) 99900-2639 (vivo)"], tel_b=["(19) 9900-2639 (vivo)"])
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn('<span class="pill pill-ok">telefone em comum</span>', linha)
        self.assertIn("provavelmente é a mesma pessoa", linha)

    def test_pista_de_mesmo_documento(self):
        a, b, pid = self._par(doc_a=CPF_A, doc_b=CPF_A)
        self.assertIn('<span class="pill pill-ok">mesmo CPF/CNPJ</span>', self._linha(self._tela(TELA), pid))

    def test_pista_de_documentos_parecidos(self):
        a, b, pid = self._par(doc_a=CPF_A, doc_b=CPF_A_ERRADO)
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn('<span class="pill pill-ok">CPF/CNPJ parecidos (erro de digitação?)</span>', linha)
        self.assertEqual(len(self._links(self._tela(TELA), pid)), 2)                                  # parecidos deixam unir: a pessoa escolhe qual está certo

    def test_sem_nada_em_comum_nao_tem_pista(self):
        a, b, pid = self._par(tel_a=["(19) 99999-1111"], tel_b=["(19) 98888-2222"])
        self.assertNotIn('class="fila-pistas"', self._linha(self._tela(TELA), pid))

    def test_documentos_bem_diferentes_avisam_e_nao_oferecem_o_botao(self):
        a, b, pid = self._par(doc_a=CPF_A, doc_b=CPF_B, tel_a=["(19) 99999-1111"], tel_b=["(19) 99999-1111"])
        linha = self._linha(self._tela(TELA), pid)
        self.assertIn("CPF/CNPJ diferentes: o sistema não une pessoas com documentos diferentes (se um deles estiver errado, corrija em Editar cliente)", linha)
        self.assertEqual(self._links(self._tela(TELA), pid), [])
        self.assertNotIn("provavelmente é a mesma pessoa", linha)                                     # com o aviso, a frase otimista não aparece

    def test_grupo_de_tres_o_botao_une_os_outros_dois(self):
        a, b, c = self._cli("Trio X", None), self._cli("Trio X", None), self._cli("Trio X", None)
        pid = self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"[cliente:{a}], [cliente:{b}], [cliente:{c}]")
        links = self._links(self._tela(TELA), pid)
        self.assertEqual(len(links), 3)
        daqui = [h for h in links if parse_qs(urlsplit(h).query)["manter"] == [str(a)]][0]
        self.assertEqual(sorted(parse_qs(urlsplit(daqui).query)["unir"]), sorted([str(b), str(c)]))
        self.assertIn("Manter este e unir os outros", self._linha(self._tela(TELA), pid))

    def test_no_trio_dois_documentos_que_nao_combinam_nao_vao_juntos(self):
        a = self._cli("Trio Y", None)
        b, c = self._cli("Trio Y", "11.222.333/0001-81"), self._cli("Trio Y", "99.888.777/0001-66")
        pid = self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"[cliente:{a}], [cliente:{b}], [cliente:{c}]")
        links = self._links(self._tela(TELA), pid)
        daqui = [h for h in links if parse_qs(urlsplit(h).query)["manter"] == [str(a)]][0]
        self.assertEqual(parse_qs(urlsplit(daqui).query)["unir"], [str(b)])                          # o primeiro que combina entra; o que briga com ele fica de fora

    def test_o_aviso_de_documento_de_outro_cadastro_tambem_tem_o_botao(self):
        from app.utils import MOTIVO_DOCUMENTO_DE_OUTRO
        a, b = self._cli("Doc X", CPF_A), self._cli("Doc X", None)
        pid = self._pendencia("cliente", b, MOTIVO_DOCUMENTO_DE_OUTRO, f"O documento já é do cadastro [cliente:{a}].")
        self.assertEqual(len(self._links(self._tela("?motivo=" + quote(MOTIVO_DOCUMENTO_DE_OUTRO)), pid)), 2)


class TestConferencia(_BaseDaUniao):
    def test_mostra_o_que_fica_o_que_e_movido_e_o_que_muda(self):
        a = self._cli("Fica Aqui", CPF_A, ["(19) 99999-1111"], cidade="Campinas")
        b = self._cli("Vai Embora", None, ["(19) 99999-1111", "(19) 98888-2222"], endereco="Rua 1")
        self._contratos(b, 2)
        r = self._conferir(a, b)
        self.assertEqual(r.status, 200)
        corpo = r.corpo
        self.assertIn(f'<a href="/clientes/{a}"><strong>Fica Aqui</strong></a>', corpo)
        self.assertIn(f"CPF/CNPJ {CPF_A} · Campinas", corpo)
        self.assertIn("Unir <strong>Vai Embora</strong>", corpo)
        self.assertIn("<strong>2</strong> contratos passam para o cadastro que fica.", corpo)
        self.assertIn("<strong>0</strong> contas a receber passam", corpo)
        self.assertIn("<strong>1</strong> de 2 telefones são acrescentados", corpo)
        self.assertIn("Endereço: Rua 1", corpo)
        self.assertIn("Este cadastro fica <strong>inativo</strong>", corpo)

    def test_singular(self):
        a, b = self._cli("A Sing"), self._cli("B Sing")
        self._contratos(b, 1)
        self.assertIn("<strong>1</strong> contrato passa para o cadastro que fica.", self._conferir(a, b).corpo)

    def test_a_conferencia_nao_grava_nada(self):
        a, b = self._cli("A Nada"), self._cli("B Nada")
        contrato = self._contratos(b)[0]
        self._conferir(a, b)
        self.assertEqual((self._dono(contrato), self._ativo(b), self._unioes()), (b, 1, 0))

    def test_o_formulario_leva_o_que_fica_a_volta_a_caixa_marcada_e_a_situacao_conferida(self):
        a, b = self._cli("A Form"), self._cli("B Form")
        corpo = self._conferir(a, b, voltar="/pendencias?motivo=x").corpo
        form = re.search(r'<form method="post" action="/pendencias/unir" id="form-unir">.*?</form>', corpo, re.S).group(0)
        self.assertIn(f'<input type="hidden" name="manter" value="{a}">', form)
        self.assertIn('<input type="hidden" name="voltar" value="/pendencias?motivo=x">', form)
        self.assertIn(f'<input type="checkbox" name="unir" value="{b}" checked>', form)
        self.assertRegex(form, r'<input type="hidden" name="conferido" value="%d:0:0:0:[^"]*">' % b)
        self.assertRegex(form, r'<input type="checkbox" name="confirmar" value="1" required>')
        self.assertIn("Unir os cadastros", form)
        self.assertIn(f'<a class="btn btn-ghost" href="/pendencias?motivo=x">Cancelar</a>', form)

    def test_a_restricao_que_passa_e_avisada(self):
        a = self._cli("A Restr")
        b = self._cli("B Restr", restricao=1, restricao_motivo="Não devolveu")
        self.assertIn("Atenção:</strong> este cadastro está com restrição", self._conferir(a, b).corpo)

    def test_documentos_parecidos_perguntam_qual_esta_certo_e_pre_marcam_o_que_confere(self):
        a, b = self._cli("A Doc", CPF_A_ERRADO), self._cli("B Doc", CPF_A)
        corpo = self._conferir(a, b).corpo
        self.assertIn("Qual CPF/CNPJ está certo?", corpo)
        self.assertRegex(corpo, r'<input type="radio" name="documento_certo" value="%d:mantido">\s*<span><strong>%s</strong> <span class="faint">\(do cadastro que fica\) · os dígitos verificadores não conferem' % (b, re.escape(CPF_A_ERRADO)))
        self.assertRegex(corpo, r'<input type="radio" name="documento_certo" value="%d:removido" checked>\s*<span><strong>%s</strong> <span class="faint">\(do cadastro unido\) · os dígitos verificadores conferem' % (b, re.escape(CPF_A)))
        self.assertNotIn("Um dos cadastros tem CPF e o outro CNPJ", corpo)

    def test_cpf_e_cnpj_juntos_explicam_que_o_cnpj_vira_o_documento(self):
        a, b = self._cli("A Cnpj", CPF_A, tipo="PF"), self._cli("B Cnpj", "11.222.333/0001-81", tipo="PJ")
        corpo = self._conferir(a, b).corpo
        self.assertIn("Um dos cadastros tem CPF e o outro CNPJ: é a mesma pessoa, e o CNPJ passa a ser o documento.", corpo)
        self.assertNotIn("Qual CPF/CNPJ está certo?", corpo)

    def test_documentos_bem_diferentes_mostram_o_motivo_e_nenhum_formulario(self):
        a, b = self._cli("A Dif", CPF_A), self._cli("B Dif", CPF_B)
        corpo = self._conferir(a, b).corpo
        self.assertIn("Não pode ser unido: Os dois cadastros têm CPF/CNPJ diferentes (e nada parecidos)", corpo)
        self.assertNotIn('id="form-unir"', corpo)
        self.assertIn("Voltar para a Fila", corpo)

    def test_um_que_pode_e_outro_que_nao_pode(self):
        a = self._cli("A Misto", CPF_A)
        b, c = self._cli("B Misto", None), self._cli("C Misto", CPF_B)
        corpo = self._conferir(a, b, c).corpo
        self.assertIn(f'<input type="checkbox" name="unir" value="{b}" checked>', corpo)
        self.assertNotIn(f'name="unir" value="{c}"', corpo)
        self.assertIn("Não pode ser unido", corpo)

    def test_pedidos_sem_o_que_precisa_voltam_para_a_fila_com_aviso(self):
        a = self._cli("A Vazio")
        for consulta in ("", "?manter=%d" % a, "?unir=%d" % a, "?manter=%d&unir=%d" % (a, a), "?manter=0&unir=0"):
            r = self._pedido("GET", "/pendencias/unir" + consulta)
            self.assertEqual((r.status, r.tipo), (303, "danger"), consulta)

    def test_cadastro_que_nao_existe_nao_quebra(self):
        a = self._cli("A Existe")
        r = self._conferir(999999, a)
        self.assertEqual((r.status, r.tipo), (303, "danger"))
        r = self._conferir(a, 888888)
        self.assertEqual(r.status, 200)
        self.assertIn("Não pode ser unido: Um dos cadastros não existe mais", r.corpo)

    def test_no_maximo_tres_cadastros_sao_unidos_de_uma_vez(self):
        a = self._cli("A Muitos")
        outros = [self._cli(f"B{i} Muitos") for i in range(5)]
        corpo = self._conferir(a, *outros).corpo
        self.assertEqual(len(re.findall(r'name="unir" value="\d+"', corpo)), 3)

    def test_o_endereco_de_volta_so_pode_ser_da_fila_ou_da_ficha(self):
        for valido in ("/pendencias", "/pendencias?motivo=x", "/pendencias?situacao=resolvidos", "/clientes/12"):
            self.assertEqual(_voltar_valido(valido), valido)
        for ruim in ("https://evil.example/x", "//evil.example", "/clientes/abc", "/clientes/12/editar", "/financeiro", "", None, "/pendencias\nSet-Cookie: x", "/pendencias" + "a" * 600, "/clientes/1234567890"):
            self.assertEqual(_voltar_valido(ruim), "/pendencias", repr(ruim)[:40])
        r = self._conferir(self._cli("A V"), self._cli("B V"), voltar="https://evil.example/x")
        self.assertIn('<input type="hidden" name="voltar" value="/pendencias">', r.corpo)


class TestUnir(_BaseDaUniao):
    def test_une_move_tudo_diz_o_que_aconteceu_e_volta_para_a_tela(self):
        a = self._cli("Quem Fica", telefones=["(19) 99999-1111"])
        b = self._cli("Quem Sai", telefones=["(19) 98888-2222"], cidade="Campinas")
        contratos = self._contratos(b, 2)
        pid = self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"[cliente:{a}], [cliente:{b}]")
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._unir(a, [b], voltar="/pendencias?motivo=x")))
        res = r["res"]
        self.assertEqual(res.tipo, "success", res.msg)
        self.assertEqual(urlsplit(res.local).path + "?" + "motivo=x", "/pendencias?motivo=x")
        self.assertEqual(res.msg, f"“Quem Sai” (cadastro {b}) foi unido a “Quem Fica” (cadastro {a}): 2 contratos passaram para ele (0 contas a receber, 1 telefone novo). "
                                  "O cadastro unido ficou inativo. Para desfazer, abra a aba Resolvidos da Fila (ou a ficha do cadastro unido).")
        self.assertEqual([self._dono(c) for c in contratos], [a, a])
        self.assertEqual((self._ativo(a), self._ativo(b)), (1, 0))
        self.assertFalse(self._aberta(pid))
        self.assertEqual(self._decisao(pid), f"Unido ao cadastro #{a} “Quem Fica”")
        self.assertEqual(self._unioes(), 1)
        self.assertTrue(any("Cadastros de clientes unidos por admin" in m and f"#{b}" in m and f"#{a}" in m and "2 contratos" in m for m in mensagens), mensagens)

    def test_une_dois_de_uma_vez_e_a_mensagem_conta_os_dois(self):
        a, b, c = self._cli("Chefe"), self._cli("Um"), self._cli("Dois")
        self._contratos(b, 1), self._contratos(c, 2)
        r = self._unir(a, [b, c])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn(f"2 cadastros foram unidos a “Chefe” (cadastro {a}): 3 contratos passaram para ele", r.msg)
        self.assertEqual(self._unioes(), 2)

    def test_une_dois_de_uma_vez_mesmo_quando_a_primeira_uniao_mexe_no_cadastro_que_fica(self):
        """Achado de 12/11/2026 (uma falha que só aparecia quando o segundo virava no meio do teste): a situação conferida era comparada de cada cadastro DEPOIS de a união do anterior ter mexido
        no cadastro que fica (preencher a cidade em branco muda a data de alteração dele); com a tela aberta há mais de um segundo, a segunda união sempre era recusada com 'os cadastros mudaram'."""
        a, b, c = self._cli(f"Chefe {self._n()}"), self._cli(f"Um {self._n()}", cidade="Campinas"), self._cli(f"Dois {self._n()}", telefones=["(19) 97777-3333"])
        self._contratos(b, 1), self._contratos(c, 1)
        self._sql("UPDATE clientes SET atualizado_em='2000-01-01 00:00:00' WHERE id=?", a)                 # a tela é aberta com a data antiga do cadastro que fica
        conferencia = self._conferir(a, b, c).corpo
        r = self._unir(a, [b, c], corpo_da_conferencia=conferencia)
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual((self._ativo(a), self._ativo(b), self._ativo(c)), (1, 0, 0))
        self.assertEqual(self._unioes(), 2)

    def test_se_mexerem_no_cadastro_que_fica_depois_da_conferencia_nada_e_unido(self):
        """A trava continua valendo: alteração feita DEPOIS de a tela abrir (por outra pessoa) recusa a união inteira, mesmo com dois cadastros."""
        a, b, c = self._cli(f"Chefe {self._n()}"), self._cli(f"Um {self._n()}"), self._cli(f"Dois {self._n()}")
        contratos = self._contratos(b, 1) + self._contratos(c, 1)
        self._sql("UPDATE clientes SET atualizado_em='2000-01-01 00:00:00' WHERE id=?", a)
        conferencia = self._conferir(a, b, c).corpo
        self._sql("UPDATE clientes SET atualizado_em='2001-02-03 04:05:06' WHERE id=?", a)                 # outra pessoa editou o cadastro que fica
        r = self._unir(a, [b, c], corpo_da_conferencia=conferencia)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("mudaram desde que você abriu", r.msg)
        self.assertEqual([self._dono(x) for x in contratos], [b, c])
        self.assertEqual((self._ativo(b), self._ativo(c)), (1, 1))

    def test_sem_a_confirmacao_nada_e_unido_e_volta_para_a_conferencia(self):
        a, b = self._cli("A Conf"), self._cli("B Conf")
        contrato = self._contratos(b)[0]
        r = self._unir(a, [b], confirmar="")
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Marque a confirmação", r.msg)
        self.assertEqual(urlsplit(r.local).path, "/pendencias/unir")
        self.assertEqual(parse_qs(urlsplit(r.local).query)["manter"], [str(a)])
        self.assertEqual((self._dono(contrato), self._ativo(b)), (b, 1))

    def test_sem_a_situacao_conferida_nada_e_unido(self):
        a, b = self._cli("A Sit"), self._cli("B Sit")
        contrato = self._contratos(b)[0]
        r = self._unir(a, [b], conferido=[])
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Os cadastros mudaram desde que você abriu esta tela", r.msg)
        self.assertEqual((self._dono(contrato), self._ativo(b)), (b, 1))

    def test_se_alguem_mexeu_nos_cadastros_depois_da_conferencia_nada_e_unido(self):
        a, b = self._cli("A Mex"), self._cli("B Mex")
        contrato = self._contratos(b)[0]
        conferencia = self._conferir(a, b).corpo
        self._contratos(b, 1)                                                                          # alguém lançou outro contrato para o cadastro que ia sair
        r = self._unir(a, [b], conferencia)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Os cadastros mudaram", r.msg)
        self.assertEqual((self._dono(contrato), self._ativo(b), self._unioes()), (b, 1, 0))

    def test_se_o_cadastro_foi_editado_depois_da_conferencia_nada_e_unido(self):
        a, b = self._cli("A Edi"), self._cli("B Edi")
        conferencia = self._conferir(a, b).corpo
        self._sql("UPDATE clientes SET atualizado_em='2000-01-01 00:00:00' WHERE id=?", a)
        self.assertEqual(self._unir(a, [b], conferencia).tipo, "danger")
        self.assertEqual(self._unioes(), 0)

    def test_tudo_ou_nada_um_recusado_barra_os_dois(self):
        a = self._cli("A Tudo", CPF_A)
        b, c = self._cli("B Tudo", None), self._cli("C Tudo", CPF_B)
        conferencia = self._conferir(a, b).corpo                                                      # a conferência de b está certa
        contrato = self._contratos(b)[0]
        dados = {"manter": a, "unir": [b, c], "conferido": re.findall(r'name="conferido" value="([^"]*)"', conferencia), "confirmar": "1", "voltar": "/pendencias"}
        r = self._pedido("POST", "/pendencias/unir", dados)
        self.assertEqual(r.tipo, "danger")
        self.assertEqual((self._ativo(b), self._ativo(c), self._unioes()), (1, 1, 0))

    def test_documentos_parecidos_sem_escolha_voltam_para_a_conferencia(self):
        a, b = self._cli("A Esc", CPF_A_ERRADO), self._cli("B Esc", CPF_A)
        r = self._unir(a, [b])
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Escolha qual CPF/CNPJ está certo", r.msg)
        self.assertEqual((self._ativo(b), self._unioes()), (1, 0))

    def test_com_a_escolha_o_documento_certo_fica_no_cadastro_que_permanece(self):
        a, b = self._cli("A Esc2", CPF_A_ERRADO), self._cli("B Esc2", CPF_A)
        r = self._unir(a, [b], documento_certo=[f"{b}:removido"])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT cpf_cnpj FROM clientes WHERE id=?", a), CPF_A)
        self.assertIn(f"Outro documento: {CPF_A_ERRADO}.", self._um("SELECT observacoes FROM clientes WHERE id=?", a))

    def test_escolha_malformada_vale_como_sem_escolha(self):
        a, b = self._cli("A Mal", CPF_A_ERRADO), self._cli("B Mal", CPF_A)
        for ruim in (["removido"], [f"{b}:talvez"], ["x:removido"], [""]):
            self.assertEqual(self._unir(a, [b], documento_certo=ruim).tipo, "danger", ruim)
        self.assertEqual(self._unioes(), 0)

    def test_documentos_bem_diferentes_nao_unem_nem_com_o_pedido_a_mao(self):
        a, b = self._cli("A Maos", CPF_A), self._cli("B Maos", CPF_B)
        contrato = self._contratos(b)[0]
        r = self._pedido("POST", "/pendencias/unir", {"manter": a, "unir": [b], "conferido": [], "confirmar": "1", "voltar": "/pendencias", "documento_certo": [f"{b}:removido"]})
        self.assertEqual(r.tipo, "danger")
        self.assertEqual((self._dono(contrato), self._ativo(b)), (b, 1))

    def test_pedido_sem_o_que_precisa(self):
        a = self._cli("A Sem")
        for dados in ({}, {"manter": a}, {"unir": [a]}, {"manter": a, "unir": [a], "confirmar": "1"}):
            r = self._pedido("POST", "/pendencias/unir", {"voltar": "/pendencias", **dados})
            self.assertEqual((r.status, r.tipo), (303, "danger"), dados)

    def test_o_endereco_de_volta_e_sanitizado_tambem_no_post(self):
        a, b = self._cli("A San"), self._cli("B San")
        r = self._unir(a, [b], voltar="https://evil.example/x")
        self.assertEqual(urlsplit(r.local).path, "/pendencias")
        self.assertEqual(urlsplit(r.local).netloc, "")

    def test_um_cadastro_ja_unido_nao_e_unido_de_novo(self):
        a, b, c = self._cli("A Dup"), self._cli("B Dup"), self._cli("C Dup")
        self.assertEqual(self._unir(a, [b]).tipo, "success")
        r = self._unir(c, [b])
        self.assertEqual(r.tipo, "danger")
        self.assertIn("já foi unido", r.msg)


class TestFichaEResolvidos(_BaseDaUniao):
    def _unido(self):
        a, b = self._cli("Ficha Fica"), self._cli("Ficha Sai")
        self.contrato = self._contratos(b)[0]
        self.a, self.b = a, b
        self.assertEqual(self._unir(a, [b]).tipo, "success")
        self.uniao = self._um("SELECT id FROM uniao_clientes WHERE removido_id=?", b)

    def test_a_ficha_do_cadastro_unido_avisa_e_oferece_desfazer(self):
        self._unido()
        corpo = self._pedido("GET", f"/clientes/{self.b}").corpo
        self.assertIn('id="aviso-uniao"', corpo)
        self.assertIn("Este cadastro foi unido a outro", corpo)
        self.assertIn(f'<a href="/clientes/{self.a}">Ficha Fica</a>', corpo)
        self.assertIn(f'<form method="post" action="/pendencias/unir/{self.uniao}/desfazer"', corpo)
        self.assertIn(f'<input type="hidden" name="voltar" value="/clientes/{self.b}">', corpo)

    def test_a_ficha_do_cadastro_que_ficou_nao_tem_o_aviso(self):
        self._unido()
        self.assertNotIn('id="aviso-uniao"', self._pedido("GET", f"/clientes/{self.a}").corpo)

    def test_a_aba_resolvidos_lista_a_uniao_com_o_botao_de_desfazer(self):
        self._unido()
        corpo = self._tela("?situacao=resolvidos")
        self.assertIn('id="unioes-feitas"', corpo)
        self.assertIn(f'<a href="/clientes/{self.b}">Ficha Sai</a> foi unido a <a href="/clientes/{self.a}">Ficha Fica</a>', corpo)
        self.assertIn("1 contrato e 0 telefones passaram para o cadastro que ficou.", corpo)
        self.assertIn(f'action="/pendencias/unir/{self.uniao}/desfazer"', corpo)
        self.assertIn("admin", corpo)

    def test_sem_uniao_a_aba_nao_tem_o_quadro(self):
        self.assertNotIn('id="unioes-feitas"', self._tela("?situacao=resolvidos"))
        self.assertNotIn('id="unioes-feitas"', self._tela())

    def test_desfazer_pela_aba_devolve_tudo_e_some_da_lista(self):
        self._unido()
        r = self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {"voltar": "/pendencias?situacao=resolvidos"})
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(r.msg, "União desfeita: “Ficha Sai” voltou a ser um cadastro à parte (1 contrato voltou para ele).")
        self.assertEqual((self._dono(self.contrato), self._ativo(self.b)), (self.b, 1))
        self.assertNotIn('id="unioes-feitas"', self._tela("?situacao=resolvidos"))
        self.assertNotIn('id="aviso-uniao"', self._pedido("GET", f"/clientes/{self.b}").corpo)

    def test_desfazer_pela_ficha_volta_para_a_ficha(self):
        self._unido()
        r = self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {"voltar": f"/clientes/{self.b}"})
        self.assertEqual(urlsplit(r.local).path, f"/clientes/{self.b}")

    def test_desfazer_fica_na_atividade(self):
        self._unido()
        r = {}
        mensagens = self._atividade(lambda: r.update(res=self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {"voltar": "/pendencias"})))
        self.assertTrue(any("União de cadastros de clientes desfeita por admin" in m and "Ficha Sai" in m for m in mensagens), mensagens)

    def test_desfazer_duas_vezes_ou_o_que_nao_existe_nao_quebra(self):
        self._unido()
        self.assertEqual(self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {"voltar": "/pendencias"}).tipo, "success")
        r = self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {"voltar": "/pendencias"})
        self.assertEqual((r.tipo, "já foi desfeita" in r.msg), ("danger", True))
        r = self._pedido("POST", "/pendencias/unir/999999/desfazer", {"voltar": "/pendencias"})
        self.assertEqual((r.status, r.tipo), (303, "danger"))

    def test_desfazer_sem_o_endereco_de_volta_volta_para_a_fila(self):
        self._unido()
        r = self._pedido("POST", f"/pendencias/unir/{self.uniao}/desfazer", {})
        self.assertEqual(urlsplit(r.local).path, "/pendencias")

    def test_o_item_da_fila_que_a_uniao_resolveu_volta_ao_desfazer(self):
        a, b = self._cli("Pend Fica"), self._cli("Pend Sai")
        pid = self._pendencia("cliente", a, MOTIVO_DUPLICADO, f"[cliente:{a}], [cliente:{b}]")
        self._unir(a, [b])
        self.assertFalse(self._aberta(pid))
        uniao = self._um("SELECT id FROM uniao_clientes WHERE removido_id=?", b)
        self._pedido("POST", f"/pendencias/unir/{uniao}/desfazer", {"voltar": "/pendencias"})
        self.assertTrue(self._aberta(pid))
        self.assertIn(pid, self._ids(self._tela(TELA)))


if __name__ == "__main__":
    unittest.main()
