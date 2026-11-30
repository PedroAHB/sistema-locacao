"""Testes das recusas e dos contextos de tela que a suíte nunca executava (achado ACH-10 da auditoria de 05/10/2026): a Calculadora (contrato novo e editado) com datas e
cliente inválidos, número já usado, unidade em manutenção e troca de cliente com exceção; o Dashboard com mais de 6 equipamentos no mês; a lista e o formulário de ordem de
serviço com filtros e com o contexto de plano, relatório, contrato e OS de origem; telefone em branco; cadastro de equipamento com valor inválido; e a importação de backup grande demais.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_recusas_e_contextos_das_telas
"""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import config as config_router
from tests.ajuda_dados_completos import apontar_backups_para, montar_dados
from tests.ajuda_servidor import BaseComServidor


class _Base(BaseComServidor):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        apontar_backups_para(self, Path(self._pasta.name))
        self.ids = montar_dados(self)

    def recusa(self, r, trecho):
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIn(trecho, r.msg)


class TestCalculadoraContratoNovo(_Base):
    def setUp(self):
        super().setUp()
        self.eq = self._equipamento(nome=f"Cavalete {self._n()}")

    def _gerar_com(self, **extra):
        return self._gerar(self.ids["cli"], [(self.eq, 1, "diaria")], numero=extra.pop("numero", f"CN-{self._n()}"), **extra)

    def test_numero_do_contrato_em_branco(self):
        r, loc = self._gerar_com(numero="   ")
        self.recusa(r, "Número do contrato é obrigatório.")
        self.assertIsNone(loc)

    def test_datas_invalidas_ou_fora_de_ordem(self):
        r, loc = self._gerar_com(data_hora_inicio="", data_hora_termino_prevista="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        r, loc = self._gerar_com(inicio="2026-10-01T08:00", termino="2026-09-01T08:00")
        self.recusa(r, "O término previsto deve ser depois do início.")
        r, loc = self._gerar_com(inicio="2026-10-01T08:00", termino="2026-10-01T08:00")
        self.recusa(r, "O término previsto deve ser depois do início.")
        r, loc = self._gerar_com(data_hora_inicio="31/12/2026 08:00")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)

    def test_unidade_obrigatoria_e_unidade_em_manutencao(self):
        equip, un = self.ids["equip"], self.ids["unid"]
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", un)
        r, loc = self._gerar(self.ids["cli"], [(equip, 1, "diaria")], numero=f"CU-{self._n()}")
        self.recusa(r, "Escolha a unidade")                                                    # o equipamento tem unidade cadastrada
        r, loc = self._gerar(self.ids["cli"], [(equip, 1, "diaria")], numero=f"CU-{self._n()}", numero_controle=[patrimonio])
        self.recusa(r, "em manutenção")                                                        # a unidade tem uma OS em aberto
        self.assertIsNone(loc)

    def test_equipamento_inteiro_em_manutencao(self):
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": self.eq, "tipo": "corretiva", "problema": "parou", "quantidade": "1"})
        self.assertEqual(r.tipo, "success", r.msg)
        r, loc = self._gerar_com()
        self.recusa(r, "em manutenção")
        self.assertIsNone(loc)

    def test_cliente_que_nao_existe_ou_inativo(self):
        r, loc = self._gerar(999999, [(self.eq, 1, "diaria")], numero=f"CI-{self._n()}")
        self.recusa(r, "Selecione um cliente válido")
        inativo = self._cliente()
        self._sql("UPDATE clientes SET ativo=0 WHERE id=?", inativo)
        r, loc = self._gerar(inativo, [(self.eq, 1, "diaria")], numero=f"CI-{self._n()}")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIsNone(loc)

    def test_cliente_com_restricao_exige_excecao_com_motivo(self):
        restrito = self._cliente()
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='Contrato com pagamento não recebido' WHERE id=?", restrito)
        r, loc = self._gerar(restrito, [(self.eq, 1, "diaria")], numero=f"CR-{self._n()}")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.assertIsNone(loc)
        r, loc = self._gerar(restrito, [(self.eq, 1, "diaria")], numero=f"CR-{self._n()}", excecao_restricao="1", excecao_motivo="cliente quitou a dívida antiga")
        self.assertEqual(r.tipo, "success", r.msg)

    def test_numero_de_contrato_ja_em_uso(self):
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", self.ids["loc"])
        r, _ = self._gerar_com(numero=numero)
        self.recusa(r, "já está em uso")
        self.assertEqual(self._um("SELECT COUNT(*) FROM locacoes WHERE numero_contrato=?", numero), 1)

    def test_contrato_migrado_nao_abre_para_editar(self):
        r = self._pedido("GET", f"/calculadora?locacao_id={self.ids['loc_mig']}")
        self.recusa(r, "Este contrato veio da planilha antiga e só aceita correção de número, data e observações, na tela dele.")


class TestCalculadoraContratoEditado(_Base):
    def _dados(self, **extra):
        i = self.ids
        item = self._itens(i["loc"])[0]
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", i["loc"])
        dados = {"cliente_id": i["cli"], "numero_contrato": numero, "obra_rua": "R", "obra_bairro": "B", "obra_cidade": "C", "obra_uf": "SP", "data_hora_inicio": "2026-09-01T08:00",
                 "data_hora_termino_prevista": "2026-10-01T08:00", "desconto": "0", "acrescimo": "0", "frete": "0", "equipamento_id": [i["equip_c"]], "quantidade": [10],
                 "periodo": ["diaria"], "numero_controle": [""], "item_id": [item]}
        dados.update(extra)
        return dados

    def _editar(self, **extra):
        return self._pedido("POST", f"/calculadora/{self.ids['loc']}/editar", self._dados(**extra))

    def test_contrato_que_nao_existe_ou_migrado(self):
        r = self._pedido("POST", "/calculadora/99999999/editar", self._dados())
        self.recusa(r, "Contrato não encontrado. Volte à lista e abra de novo.")
        r = self._pedido("POST", f"/calculadora/{self.ids['loc_mig']}/editar", self._dados())
        self.recusa(r, "Este contrato veio da planilha antiga e só aceita correção de número, data e observações, na tela dele.")

    def test_cliente_invalido(self):
        self.recusa(self._editar(cliente_id=999999), "Selecione um cliente válido.")

    def test_numero_em_branco_e_datas_ruins(self):
        self.recusa(self._editar(numero_contrato="  "), "Número do contrato é obrigatório.")
        r = self._editar(data_hora_inicio="", data_hora_termino_prevista="")
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        self.recusa(self._editar(data_hora_inicio="2026-10-02T08:00", data_hora_termino_prevista="2026-10-01T08:00"), "A data de início ou a de término não existe. Digite dia, mês e ano.")

    def test_numero_ja_usado_por_outro_contrato(self):
        r, outro = self._gerar(self.ids["cli"], [(self.ids["equip_c"], 1, "diaria")], numero="OUTRO-CONTRATO")
        self.assertEqual(r.tipo, "success", r.msg)
        self.recusa(self._editar(numero_contrato="OUTRO-CONTRATO"), "já está em uso")

    def test_trocar_o_cliente_para_um_com_restricao_exige_a_excecao_e_registra(self):
        restrito = self._cliente()
        self._sql("UPDATE clientes SET restricao=1, restricao_motivo='Contrato com pagamento não recebido' WHERE id=?", restrito)
        r = self._editar(cliente_id=restrito)
        self.assertEqual((r.status, r.tipo), (303, "danger"), r.msg)
        with self.assertLogs("locacao", level="WARNING") as registro:
            r = self._editar(cliente_id=restrito, excecao_restricao="1", excecao_motivo="cliente voltou a pagar em dia")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn("Exceção de restrição autorizada por admin", "\n".join(registro.output))
        self.assertEqual(self._um("SELECT cliente_id FROM locacoes WHERE id=?", self.ids["loc"]), restrito)

    def test_mudar_o_termino_leva_o_vencimento_da_conta_junto(self):
        r = self._editar(data_hora_termino_prevista="2026-10-25T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._um("SELECT vencimento FROM contas_receber WHERE id=?", self.ids["cr"])[:10], "2026-10-25")

    def test_corrigir_o_numero_de_controle_de_um_item_que_ja_tem_relatorio(self):
        equip = self._equipamento(nome=f"Com unidades {self._n()}")
        patrimonios = []
        for _ in range(2):
            patrimonios.append(f"P-{self._n()}")
            self.assertEqual(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": patrimonios[-1], "observacoes": ""}).tipo, "success")
        r, loc = self._gerar(self.ids["cli"], [(equip, 1, "diaria")], numero=f"CTL-{self._n()}", numero_controle=[patrimonios[0]])
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        self.assertIn(self._relatorio(loc, "devolucao_total", f"CTLR-{self._n()}", "2026-09-05T10:00", [(item, 1)]).tipo, ("success", "warning"))
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        r = self._editar_contrato(loc, self.ids["cli"], numero, [(item, equip, 1, "diaria")], numero_controle=[patrimonios[1]])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT numero_controle FROM locacao_itens WHERE id=?", item), patrimonios[1])

    def test_unidade_em_manutencao_ao_incluir_um_item_novo(self):
        i = self.ids
        patrimonio = self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", i["unid"])
        item = self._itens(i["loc"])[0]
        r = self._pedido("POST", f"/calculadora/{i['loc']}/editar", self._dados(equipamento_id=[i["equip_c"], i["equip"]], quantidade=[10, 1], periodo=["diaria", "diaria"],
                                                                                  numero_controle=["", patrimonio], item_id=[item, ""]))
        self.recusa(r, "em manutenção")

    def test_item_novo_de_equipamento_com_unidade_exige_escolher_a_unidade(self):
        i = self.ids
        item = self._itens(i["loc"])[0]
        com_unidades = self._equipamento(nome=f"Com unidades {self._n()}")
        for _ in range(2):
            self.assertEqual(self._pedido("POST", f"/equipamentos/{com_unidades}/unidades/novo", {"patrimonio": f"P-{self._n()}", "observacoes": ""}).tipo, "success")
        r = self._pedido("POST", f"/calculadora/{i['loc']}/editar", self._dados(equipamento_id=[i["equip_c"], com_unidades], quantidade=[10, 1], periodo=["diaria", "diaria"],
                                                                                  numero_controle=["", ""], item_id=[item, ""]))
        self.recusa(r, "Escolha a unidade")


class TestDashboard(_Base):
    def test_mais_de_seis_equipamentos_no_mes_somam_em_outros(self):
        hoje = date.today()
        inicio = f"{hoje:%Y-%m}-01T08:00"
        fim = f"{hoje:%Y-%m}-02T08:00"
        for n in range(8):
            equip = self._equipamento(nome=f"Equip do mês {n}")
            r, loc = self._gerar(self.ids["cli"], [(equip, n + 1, "diaria")], numero=f"DM-{self._n()}", inicio=inicio, termino=fim)
            self.assertEqual(r.tipo, "success", r.msg)
        corpo = self._pedido("GET", "/").corpo
        self.assertIn("Outros", corpo)
        self.assertIn("Equip do mês 7", corpo)

    def test_sem_contratos_no_mes_o_dashboard_abre(self):
        self.assertEqual(self._pedido("GET", "/").status, 200)


class TestManutencaoLista(_Base):
    def test_filtros_da_lista_de_os(self):
        i = self.ids
        corpo = self._pedido("GET", f"/manutencao/os?status=aberta&equipamento_id={i['equip']}&tipo=corretiva&prioridade=media").corpo
        self.assertIn("não liga", corpo)
        self.assertNotIn("não liga", self._pedido("GET", "/manutencao/os?status=cancelada").corpo)
        self.assertNotIn("não liga", self._pedido("GET", f"/manutencao/os?equipamento_id={self._equipamento()}").corpo)
        self.assertNotIn("não liga", self._pedido("GET", "/manutencao/os?tipo=preventiva").corpo)
        self.assertNotIn("não liga", self._pedido("GET", "/manutencao/os?prioridade=urgente").corpo)
        self.assertIn("não liga", self._pedido("GET", "/manutencao/os?q=liga").corpo)
        self.assertNotIn("não liga", self._pedido("GET", "/manutencao/os?q=zzzz-nada").corpo)


class TestManutencaoOsComContexto(_Base):
    def test_formulario_vindo_de_um_plano(self):
        i = self.ids
        corpo = self._pedido("GET", f"/manutencao/os/nova?plano_id={i['plano']}").corpo
        self.assertIn(f'"planoInicial": {i["plano"]}', corpo)                            # o plano chega marcado, com o equipamento e a unidade dele
        self.assertIn(f'"unidadeInicial": {i["unid"]}', corpo)
        self.assertRegex(corpo, r'<option value="preventiva" selected>')
        self.assertEqual(self._pedido("GET", "/manutencao/os/nova?plano_id=99999999").status, 200)

    def test_formulario_vindo_de_um_relatorio_e_de_um_contrato(self):
        i = self.ids
        numero_contrato = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", i["loc"])
        corpo = self._pedido("GET", f"/manutencao/os/nova?relatorio_id={i['rel']}").corpo
        self.assertIn(numero_contrato, corpo)
        self.assertIn(numero_contrato, self._pedido("GET", f"/manutencao/os/nova?locacao_id={i['loc']}").corpo)
        self.assertEqual(self._pedido("GET", "/manutencao/os/nova?relatorio_id=99999999&locacao_id=99999999").status, 200)

    def test_formulario_vindo_de_outra_os(self):
        i = self.ids
        numero_os = self._um("SELECT numero FROM manutencao_os WHERE id=?", i["os"])
        self.assertIn(numero_os, self._pedido("GET", f"/manutencao/os/nova?origem_os={i['os']}&equipamento_id={i['equip']}").corpo)

    def test_os_aberta_a_partir_de_outra_guarda_a_origem_nas_observacoes(self):
        i = self.ids
        numero_os = self._um("SELECT numero FROM manutencao_os WHERE id=?", i["os"])
        equip = self._equipamento(nome=f"Outro {self._n()}")
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": equip, "tipo": "corretiva", "problema": "voltou", "quantidade": "1", "origem_os": i["os"]})
        self.assertEqual(r.tipo, "success", r.msg)
        os_id = int(r.caminho.rsplit("/", 1)[1])
        self.assertIn(f"Aberta a partir da {numero_os}", self._um("SELECT observacoes FROM manutencao_os WHERE id=?", os_id))

    def test_os_com_erro_volta_para_o_formulario_com_o_contexto(self):
        i = self.ids
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": i["equip"], "unidade_id": i["unid"], "tipo": "corretiva", "problema": "", "quantidade": "1",
                                                         "locacao_id": i["loc"], "relatorio_id": i["rel"]})
        self.recusa(r, "Descreva o problema")
        self.assertIn(f"locacao_id={i['loc']}", r.local)
        self.assertIn(f"relatorio_id={i['rel']}", r.local)

    def test_os_ligada_a_contrato_e_relatorio_mostra_os_dois_na_ficha(self):
        i = self.ids
        equip = self._equipamento(nome=f"Ligada {self._n()}")
        r = self._pedido("POST", "/manutencao/os/nova", {"equipamento_id": equip, "tipo": "corretiva", "problema": "danificou no cliente", "quantidade": "1",
                                                         "locacao_id": i["loc"], "relatorio_id": i["rel"]})
        self.assertEqual(r.tipo, "success", r.msg)
        os_id = int(r.caminho.rsplit("/", 1)[1])
        corpo = self._pedido("GET", f"/manutencao/os/{os_id}").corpo
        self.assertIn(self._um("SELECT numero_contrato FROM locacoes WHERE id=?", i["loc"]), corpo)
        self.assertIn(self._um("SELECT numero FROM relatorios_devolucao WHERE id=?", i["rel"]), corpo)

    def test_editar_os_sem_mudar_nada(self):
        i = self.ids
        r = self._pedido("POST", f"/manutencao/os/{i['os']}/editar", {"prioridade": "", "problema": "", "causa": "", "servico_realizado": "", "pecas_utilizadas": "", "responsavel": "",
                                                                      "fornecedor_id": "", "data_prevista": "", "observacoes": ""})
        self.assertEqual((r.status, r.caminho), (303, f"/manutencao/os/{i['os']}"))

    def test_plano_novo_so_com_a_unidade_descobre_o_equipamento(self):
        i = self.ids
        corpo = self._pedido("GET", f"/manutencao/planos/novo?unidade_id={i['unid']}").corpo
        self.assertIn(self._um("SELECT patrimonio FROM equipamento_unidades WHERE id=?", i["unid"]), corpo)
        self.assertEqual(self._pedido("GET", "/manutencao/planos/novo?unidade_id=99999999").status, 200)


class TestCadastrosComValorInvalido(_Base):
    def _equip(self, **extra):
        dados = {"nome": f"Equip {self._n()}", "categoria": "Teste", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade", "preco_diaria": "1",
                 "preco_semana": "1", "preco_quinzena": "1", "preco_mes": "1", "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}
        dados.update(extra)
        return self._pedido("POST", "/equipamentos/novo", dados)

    def test_valor_de_aquisicao_negativo_ou_preco_invalido(self):
        self.recusa(self._equip(valor_aquisicao="-5"), "valor de compra não pode ser negativo")
        self.recusa(self._equip(preco_diaria="nan"), "Digite os preços só com números")
        self.recusa(self._equip(preco_diaria="-1"), "Nenhum preço pode ser negativo")

    def test_editar_equipamento_com_valor_invalido_ou_inexistente(self):
        equip = self.ids["equip_c"]
        base = {"nome": "Novo nome", "categoria": "Teste", "status": "disponivel", "tipo_precificacao": "pacote_periodo", "unidade": "unidade", "preco_diaria": "1", "preco_semana": "1",
                "preco_quinzena": "1", "preco_mes": "1", "preco_venda": "", "quantidade_total": "", "valor_aquisicao": "", "observacoes": ""}
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/editar", {**base, "preco_diaria": "nan"}), "Digite os preços só com números")
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/editar", {**base, "valor_aquisicao": "-5"}), "valor de compra não pode ser negativo")
        self.recusa(self._pedido("POST", "/equipamentos/99999999/editar", base), "Equipamento não encontrado. Volte à lista e abra de novo.")

    def test_unidade_sem_patrimonio(self):
        equip = self.ids["equip_c"]
        self.recusa(self._pedido("POST", f"/equipamentos/{equip}/unidades/novo", {"patrimonio": "   ", "observacoes": ""}), "Informe o número de patrimônio.")
        self.recusa(self._pedido("POST", "/equipamentos/99999999/unidades/novo", {"patrimonio": "X", "observacoes": ""}), "Equipamento não encontrado. Volte à lista e abra de novo.")

    def test_telefone_em_branco_no_cliente(self):
        i = self.ids
        self.recusa(self._pedido("POST", f"/clientes/{i['cli']}/telefone", {"telefone": "   ", "pessoa": ""}), "Informe um telefone.")
        self.recusa(self._pedido("POST", f"/clientes/{i['cli']}/telefone/{i['tel']}/editar", {"telefone": "   ", "pessoa": ""}), "Informe um telefone.")

    def test_fornecedor_com_documento_repetido_avisa(self):
        base = {"razao_social": f"Forn {self._n()}", "nome_fantasia": "", "cnpj_cpf": "11.222.333/0001-81", "telefone": "", "email": "", "endereco": "", "categoria": "", "observacoes": ""}
        self.assertEqual(self._pedido("POST", "/fornecedores/novo", base).tipo, "success")
        r = self._pedido("POST", "/fornecedores/novo", {**base, "razao_social": f"Forn {self._n()}"})
        self.assertEqual((r.status, r.tipo), (303, "warning"), r.msg)
        self.assertIn("mesmo", r.msg)

    def test_importar_backup_grande_demais(self):
        import http.client
        limite = "----g"
        corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="confirmar"\r\n\r\n1\r\n'.encode()
                 + f'--{limite}\r\nContent-Disposition: form-data; name="arquivo"; filename="x.db"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
                 + b"SQLite format 3\x00" + b"0" * 5000 + b"\r\n" + f"--{limite}--\r\n".encode())
        with mock.patch.object(config_router, "LIMITE_IMPORTACAO_BYTES", 1000):
            conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
            try:
                conn.request("POST", "/config/importar", body=corpo, headers={"Cookie": f"locacao_sessao={self.token}", "Content-Type": f"multipart/form-data; boundary={limite}"})
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 303)
                self.assertIn("grande+demais", r.getheader("Location"))
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
