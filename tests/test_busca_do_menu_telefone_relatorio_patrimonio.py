"""Testes: a busca do menu acha telefone, número de relatório, CPF/CNPJ sem pontos e leva o patrimônio à ficha da máquina (MEL-02 da revisão geral das telas de 10/11/2026).

O defeito: a busca do topo do menu só olhava nome, apelido e CPF/CNPJ do jeito que está escrito. "99628" (parte de um telefone), "R008-2" (um relatório) e "22704287" (CNPJ sem pontos) não achavam
nada; "BET-01" (patrimônio de uma máquina) só achava a ordem de serviço, nunca a máquina.

A regra:
  - Cliente: acha também pelo TELEFONE e pelo CPF/CNPJ sem pontuação, quando o que foi digitado só tem números e sinais de telefone ou documento (dígitos, espaço, parênteses, ponto, traço,
    barra, +) e pelo menos 3 dígitos. Uma busca com letra ("R008-2") nunca procura em telefone nem documento, para não trazer clientes à toa. O resultado mostra o telefone que combinou;
  - Relatório: acha pelo número do relatório (qualquer pedaço, sem diferença de maiúscula) e leva à ficha do relatório, dizendo o tipo, o contrato e o cliente;
  - Máquina: acha pelo número de patrimônio (qualquer pedaço) e leva à ficha da unidade (/equipamentos/{id}/unidades/{id}); a ordem de serviço do patrimônio continua aparecendo;
  - cada tipo mostra no máximo 5 resultados, como antes, e busca com menos de 2 letras continua sem resposta.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_busca_do_menu_telefone_relatorio_patrimonio
"""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class TestBuscaDoMenu(BaseComServidor):
    def _busca(self, termo):
        r = self._pedido("GET", "/busca-global.json?q=" + quote(termo))
        self.assertEqual(r.status, 200, termo)
        return json.loads(r.corpo)

    def _do_tipo(self, termo, tipo):
        return [r for r in self._busca(termo) if r["tipo"] == tipo]

    def _urls(self, termo, tipo):
        return [r["url"] for r in self._do_tipo(termo, tipo)]

    def _cliente_com(self, nome=None, documento=None, telefones=(), ativo=1):
        nome = nome or f"Cliente Busca {self._n()}"
        cid = self._sql("INSERT INTO clientes (nome, cpf_cnpj, ativo, origem) VALUES (?, ?, ?, 'sistema') RETURNING id", nome, documento, ativo)[0][0]
        for tel in telefones:
            self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, ?)", cid, tel)
        return cid, nome

    # ---------------------------------------------------------------- cliente: CPF/CNPJ sem pontos
    def test_cnpj_sem_pontos_acha_o_cliente_que_tem_o_cnpj_com_pontos(self):
        cid, nome = self._cliente_com(documento="11.222.333/0001-81")
        meu = next((a for a in self._do_tipo("11222333000181", "Cliente") if a["url"] == f"/clientes/{cid}"), None)
        self.assertIsNotNone(meu, "o cliente do CNPJ não apareceu")
        self.assertEqual(meu["titulo"], nome)

    def test_um_pedaco_dos_numeros_do_documento_tambem_acha(self):
        cid, _ = self._cliente_com(documento="11.222.333/0001-81")
        self.assertIn(f"/clientes/{cid}", self._urls("22233300", "Cliente"))
        self.assertIn(f"/clientes/{cid}", self._urls("0001-81", "Cliente"))          # com o sinal que está escrito, como antes

    def test_cpf_sem_pontos_acha(self):
        cid, _ = self._cliente_com(documento="529.982.247-25")
        self.assertIn(f"/clientes/{cid}", self._urls("52998224725", "Cliente"))
        self.assertIn(f"/clientes/{cid}", self._urls("529.982.247-25", "Cliente"))

    def test_documento_escrito_sem_pontos_no_cadastro_acha_com_pontos(self):
        cid, _ = self._cliente_com(documento="52998224725")
        self.assertIn(f"/clientes/{cid}", self._urls("529.982.247", "Cliente"))

    # ---------------------------------------------------------------- cliente: telefone
    def test_pedaco_do_telefone_acha_o_cliente_e_mostra_o_telefone(self):
        cid, _ = self._cliente_com(telefones=["(19) 99628-1234"])
        meu = next((a for a in self._do_tipo("99628", "Cliente") if a["url"] == f"/clientes/{cid}"), None)
        self.assertIsNotNone(meu, "o cliente do telefone não apareceu")
        self.assertIn("(19) 99628-1234", meu["subtitulo"])

    def test_telefone_digitado_com_ddd_parenteses_espaco_e_traco_acha(self):
        cid, _ = self._cliente_com(telefones=["(19) 99628-1234"])
        for termo in ("(19) 99628-1234", "19 99628-12", "1999628", "99628-1234", "(19) 99628"):
            self.assertIn(f"/clientes/{cid}", self._urls(termo, "Cliente"), termo)

    def test_o_segundo_telefone_do_cliente_tambem_vale(self):
        cid, _ = self._cliente_com(telefones=["(19) 3241-0000", "(19) 98877-6655"])
        meu = next((a for a in self._do_tipo("98877", "Cliente") if a["url"] == f"/clientes/{cid}"), None)
        self.assertIsNotNone(meu, "o cliente do 2º telefone não apareceu")
        self.assertIn("(19) 98877-6655", meu["subtitulo"])

    def test_telefone_com_nota_da_pessoa_continua_achando(self):
        cid, _ = self._cliente_com(telefones=["(19) 99628-1234 (Dona Maria)"])
        self.assertIn(f"/clientes/{cid}", self._urls("996281234", "Cliente"))

    def test_cliente_inativo_nao_aparece_nem_pelo_telefone(self):
        cid, _ = self._cliente_com(telefones=["(19) 91111-2222"], ativo=0)
        self.assertNotIn(f"/clientes/{cid}", self._urls("91111", "Cliente"))

    def test_dois_numeros_ou_menos_nao_procuram_em_telefone(self):
        cid, _ = self._cliente_com(nome="Fulano Sem Numero Nenhum", telefones=["(19) 99528-4477"])            # sem dígito no nome: o número gerado pelo relógio, às vezes, tem "52" e o cliente seria achado pelo nome
        self.assertNotIn(f"/clientes/{cid}", self._urls("52", "Cliente"))             # 2 dígitos: muito curto, traria todo mundo
        self.assertIn(f"/clientes/{cid}", self._urls("528-44", "Cliente"))            # com 3 ou mais, acha

    def test_busca_com_letra_nunca_procura_em_telefone_nem_documento(self):
        cid, _ = self._cliente_com(documento="11.222.333/0001-81", telefones=["(19) 90081-0082"])
        for termo in ("R008-2", "x0081", "BET-0081", "Obra 3333", "tel 90081"):
            self.assertNotIn(f"/clientes/{cid}", self._urls(termo, "Cliente"), termo)

    def test_nome_continua_achando_como_antes(self):
        cid, nome = self._cliente_com(nome="Zelia Construcoes Busca")
        self.assertIn(f"/clientes/{cid}", self._urls("zelia constr", "Cliente"))

    def test_no_maximo_5_clientes_por_busca(self):
        for i in range(8):
            self._cliente_com(telefones=[f"(19) 97654-{i:04d}"])
        self.assertEqual(len(self._do_tipo("97654", "Cliente")), 5)

    # ---------------------------------------------------------------- relatório
    def _contrato_com_relatorio(self, numero_relatorio, cliente_nome=None, numero_contrato=None):
        cli, eq = self._cliente(cliente_nome), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 2, "semana")], numero=numero_contrato, inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        self.assertEqual(r.tipo, "success", r.msg)
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", numero_relatorio, "2026-09-04T10:00", [(item, 1, "")])
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE numero=?", numero_relatorio)
        return loc, rid

    def test_numero_do_relatorio_acha_o_relatorio_e_leva_a_ficha_dele(self):
        loc, rid = self._contrato_com_relatorio("R008-2-BUSCA", cliente_nome="Cliente do R008", numero_contrato="CT-R008")
        achados = self._do_tipo("R008-2", "Relatório")
        self.assertEqual([a["url"] for a in achados], [f"/locacoes/{loc}/relatorio/{rid}"])
        self.assertEqual(achados[0]["titulo"], "R008-2-BUSCA")
        self.assertIn("Devolução parcial", achados[0]["subtitulo"])
        self.assertIn("CT-R008", achados[0]["subtitulo"])
        self.assertIn("Cliente do R008", achados[0]["subtitulo"])

    def test_o_relatorio_acha_por_um_pedaco_e_sem_diferenca_de_maiuscula(self):
        loc, rid = self._contrato_com_relatorio("RD-2026-00458-BUSCA")
        for termo in ("rd-2026-00458", "00458-busca", "RD-2026"):
            self.assertIn(f"/locacoes/{loc}/relatorio/{rid}", [a["url"] for a in self._do_tipo(termo, "Relatório")], termo)

    def test_a_ficha_do_relatorio_achado_abre(self):
        loc, rid = self._contrato_com_relatorio("RD-ABRE-1")
        url = self._do_tipo("RD-ABRE-1", "Relatório")[0]["url"]
        r = self._pedido("GET", url)
        self.assertEqual(r.status, 200)
        self.assertIn("RD-ABRE-1", r.corpo)

    def test_relatorio_que_nao_existe_nao_acha(self):
        self.assertEqual(self._do_tipo("R999-NAO-EXISTE", "Relatório"), [])

    def test_no_maximo_5_relatorios_e_os_mais_novos_primeiro(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 9, "semana")], inicio="2026-09-01T08:00", termino="2026-09-08T08:00")
        item = self._itens(loc)[0]
        for i in range(7):
            self.assertEqual(self._relatorio(loc, "devolucao_parcial", f"LOTE-BUSCA-{i}", f"2026-09-0{i + 2}T10:00", [(item, 1, "")]).tipo, "success")
        achados = self._do_tipo("LOTE-BUSCA", "Relatório")
        self.assertEqual(len(achados), 5)
        self.assertEqual(achados[0]["titulo"], "LOTE-BUSCA-6")

    # ---------------------------------------------------------------- máquina (patrimônio)
    def _maquina(self, patrimonio, nome="Roçadeira 400L"):
        eq = self._equipamento(nome)
        uid = self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?) RETURNING id", eq, patrimonio)[0][0]
        return eq, uid

    def test_patrimonio_acha_a_maquina_e_leva_a_ficha_da_unidade(self):
        eq, uid = self._maquina("BET-01-BUSCA", "Roçadeira 400L Busca")
        achados = self._do_tipo("BET-01", "Máquina")
        self.assertEqual([a["url"] for a in achados], [f"/equipamentos/{eq}/unidades/{uid}"])
        self.assertEqual(achados[0]["titulo"], "BET-01-BUSCA — Roçadeira 400L Busca")

    def test_o_patrimonio_acha_por_pedaco_e_sem_diferenca_de_maiuscula(self):
        eq, uid = self._maquina("SERRA-77-BUSCA")
        for termo in ("serra-77", "77-busca", "SERRA"):
            self.assertIn(f"/equipamentos/{eq}/unidades/{uid}", [a["url"] for a in self._do_tipo(termo, "Máquina")], termo)

    def test_a_ficha_da_unidade_achada_abre(self):
        eq, uid = self._maquina("ABRE-77-BUSCA", "Serra de bancada Abre")
        url = self._do_tipo("ABRE-77", "Máquina")[0]["url"]
        r = self._pedido("GET", url)
        self.assertEqual(r.status, 200)
        self.assertIn("ABRE-77-BUSCA", r.corpo)

    def test_patrimonio_que_nao_existe_nao_acha_maquina(self):
        self.assertEqual(self._do_tipo("ZZ-NAO-EXISTE-9", "Máquina"), [])

    def test_no_maximo_5_maquinas(self):
        eq = self._equipamento("Compactador Busca")
        for i in range(8):
            self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?)", eq, f"COMP-BUSCA-{i}")
        self.assertEqual(len(self._do_tipo("COMP-BUSCA", "Máquina")), 5)

    # ---------------------------------------------------------------- o que não pode mudar
    def test_busca_curta_continua_sem_resposta(self):
        self.assertEqual(self._busca("a"), [])
        self.assertEqual(self._busca(" "), [])

    def test_o_contrato_continua_achando_pelo_numero(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], numero="CT-BUSCA-ANTIGO-1")
        self.assertEqual([a["url"] for a in self._do_tipo("CT-BUSCA-ANTIGO-1", "Contrato")], [f"/locacoes/{loc}"])

    def test_numero_so_com_digitos_ainda_acha_o_contrato(self):
        cli, eq = self._cliente(), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], numero="5550123")
        self.assertIn(f"/locacoes/{loc}", [a["url"] for a in self._do_tipo("5550123", "Contrato")])

    def test_a_ordem_de_servico_do_patrimonio_continua_aparecendo_junto_com_a_maquina(self):
        eq, uid = self._maquina("OS-PAT-BUSCA", "Serra da Oficina Busca")
        os_id = self._sql("INSERT INTO manutencao_os (numero, equipamento_id, unidade_id, patrimonio, tipo, status, problema, data_abertura) "
                          "VALUES ('OS-BUSCA-001', ?, ?, 'OS-PAT-BUSCA', 'corretiva', 'aberta', 'Motor falhando', '2026-10-01') RETURNING id", eq, uid)[0][0]
        achados = self._busca("OS-PAT-BUSCA")
        self.assertEqual({a["tipo"] for a in achados}, {"Máquina", "Manutenção"})
        self.assertEqual([a["url"] for a in achados if a["tipo"] == "Manutenção"], [f"/manutencao/os/{os_id}"])
        self.assertEqual([a["url"] for a in achados if a["tipo"] == "Máquina"], [f"/equipamentos/{eq}/unidades/{uid}"])

    def test_a_mesma_busca_pode_trazer_varios_tipos_juntos(self):
        eq, uid = self._maquina("MIX-9-BUSCA", "Equipamento Mix Busca")
        cid, _ = self._cliente_com(nome="Cliente Mix Busca", documento=None)
        tipos = {r["tipo"] for r in self._busca("Mix")}
        self.assertTrue({"Cliente", "Equipamento"} <= tipos, tipos)
        self.assertIn("Máquina", {r["tipo"] for r in self._busca("MIX-9")})


if __name__ == "__main__":
    unittest.main()
