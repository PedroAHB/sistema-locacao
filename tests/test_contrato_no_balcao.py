"""Fase 3 da melhoria da interface (22/12/2026): a ficha do contrato e os lançamentos do balcão.

UI-08 "+ Novo relatório" e "Registrar devolução" ficam no cabeçalho da ficha; o segundo só com equipamento com o cliente, e abre a Devolução total;
UI-09 a ficha não repete o que já disse, e nenhuma informação some dela;
UI-10 a barra de salvar mostra sempre o mesmo total (ou as mesmas peças) da tela;
UI-11 cliente que não existe: o cadastro abre em outra aba e o contrato começado fica como está.

O lugar das peças (o navegador de mentira não desenha) foi medido no Edge; aqui se travam as regras que fazem isso.

Rodar com:
    python -m unittest tests.test_contrato_no_balcao
"""
import json
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8740"
CSS = re.sub(r"/\*.*?\*/", "", (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8"), flags=re.S)


class TestFichaDoContrato(BaseComServidor):
    def _contrato(self, quantidade=3, **extra):
        self.eq = self._equipamento("Betoneira do balcão")
        r, loc = self._gerar(self._cliente("Cliente do balcão"), [(self.eq, quantidade, "mes")], **extra)
        self.assertTrue(loc, r.msg)
        return loc

    def _antigo(self, descricao, equipamento=None):
        loc = self._sql("INSERT INTO locacoes (cliente_id, numero_original, data_evento, endereco_evento, situacao_original, tipo_documento, status_operacional, status_financeiro, origem) "
                        "VALUES (?, 'Contrato 7', '2021-05-05', 'Rua Antiga, 9', 'entregue e pago', 'relatorio', 'encerrado', 'pago', 'migrado') RETURNING id", self._cliente())[0][0]
        self._sql("INSERT INTO locacao_itens (locacao_id, equipamento_id, descricao_original, quantidade) VALUES (?, ?, ?, 1) RETURNING id", loc, equipamento, descricao)
        return loc

    def _ficha(self, loc):
        r = self._pedido("GET", f"/locacoes/{loc}")
        self.assertEqual(r.status, 200)
        cabecalho, resto = r.corpo.split('<div class="page-head">', 1)[1].split("<h2>", 1)
        return cabecalho, resto

    # ---- UI-08
    def test_as_acoes_do_balcao_ficam_no_cabecalho_e_uma_vez_so(self):
        loc = self._contrato()
        cabecalho, resto = self._ficha(loc)
        self.assertIn(f'<a class="btn btn-accent" href="/locacoes/{loc}/relatorio/novo">+ Novo relatório</a>', cabecalho)
        self.assertIn(f'href="/locacoes/{loc}/relatorio/novo?tipo=devolucao_total">Registrar devolução</a>', cabecalho)
        self.assertNotIn("/relatorio/novo", resto)

    def test_registrar_devolucao_some_quando_tudo_voltou(self):
        loc = self._contrato()
        r = self._relatorio(loc, "devolucao_total", f"D-{self._n()}", "2026-09-10T10:00", [(self._itens(loc)[0], 3, "")])
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        cabecalho, _ = self._ficha(loc)
        self.assertNotIn("Registrar devolução", cabecalho)
        self.assertIn("+ Novo relatório", cabecalho)

    def test_contrato_antigo_nao_recebe_relatorio(self):
        cabecalho, resto = self._ficha(self._antigo("Betoneira"))
        self.assertNotIn("/relatorio/novo", cabecalho + resto)

    # ---- UI-09
    def test_a_descricao_original_so_aparece_quando_diz_outra_coisa(self):
        loc = self._contrato()
        _, resto = self._ficha(loc)
        self.assertNotIn("Descrição original", resto)
        self.assertIn("<th>Equipamento</th>", resto)
        self._sql("UPDATE equipamentos SET nome='Nome trocado depois' WHERE id=? RETURNING id", self.eq)
        _, resto = self._ficha(loc)
        self.assertIn("<th>Descrição original</th>", resto)
        self.assertIn("<td>Betoneira do balcão</td>", resto)

    def test_item_antigo_sem_ligacao_com_o_catalogo_mostra_a_descricao(self):
        _, resto = self._ficha(self._antigo("betoneira 400l azul"))
        self.assertIn("<td>betoneira 400l azul</td>", resto)

    def test_o_endereco_vai_para_o_cabecalho_e_os_dados_originais_ficam_so_no_antigo(self):
        loc = self._contrato()
        endereco = self._um("SELECT endereco_evento FROM locacoes WHERE id=?", loc)
        self.assertTrue(endereco)
        cabecalho, resto = self._ficha(loc)
        self.assertIn(f"Obra: {endereco}", cabecalho)
        self.assertNotIn("Dados originais preservados", resto)
        _, antigo = self._ficha(self._antigo("Betoneira"))
        for guardado in ("Dados originais preservados", "Rua Antiga, 9", "entregue e pago", "relatorio"):
            self.assertIn(guardado, antigo)

    def test_ajustar_a_mao_vem_fechado_e_abre_sozinho_com_um_ajuste_valendo(self):
        loc = self._contrato()
        _, resto = self._ficha(loc)
        self.assertRegex(resto, r'<details [^>]*id="ajustar-a-mao">')
        self.assertLess(resto.index("Situação do pagamento"), resto.index('id="ajustar-a-mao"'), "a situação do pagamento fica à vista, fora do que se recolhe")
        self.assertEqual(self._pedido("POST", f"/locacoes/{loc}/status", {"situacao_manual": "nao_aplicavel", "status_financeiro": "pendente"}).tipo, "success")
        self.assertRegex(self._ficha(loc)[1], r'<details [^>]*id="ajustar-a-mao" open>')

    def test_o_contrato_antigo_mostra_a_situacao_do_pagamento_sem_abrir_o_ajuste(self):
        _, resto = self._ficha(self._antigo("Betoneira"))
        self.assertRegex(resto.split('id="ajustar-a-mao"')[0], r'<label>Situação do pagamento</label>\s*<div>\s*<span class="pill [^"]+">Pago</span>')

    def test_um_espaco_so_entre_os_cartoes(self):
        for grade in (".grid-2", ".grid-3", ".grid-4"):
            self.assertRegex(CSS, re.escape(grade) + r"\{display:grid; [^}]*gap:0 var\(--sp-4\);\}", "o cartão já traz o espaço de baixo")

    @precisa_de_node
    def test_depois_de_uma_recusa_o_formulario_recolhido_abre(self):
        loc = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}").corpo.replace('<main id="conteudo"', '<div class="flash danger">Recusado</div><main id="conteudo"', 1)
        self.assertIn("flash danger", corpo)
        guardado = {"pagina": f"/locacoes/{loc}", "action": f"/locacoes/{loc}/status", "quando": int(time.time() * 1000), "campos": [{"k": "status_financeiro", "i": 0, "v": "cortesia", "c": None}]}
        r = rodar_na_tela(corpo, "return document.getElementById('ajustar-a-mao').open;", url=f"{URL}/locacoes/{loc}",
                          opcoes={"referrer": f"{URL}/locacoes/{loc}", "sessionStorage": {"locacao_ultimo_envio": json.dumps(guardado)}})
        self.assertTrue(r)


@precisa_de_node
class TestBarraDeSalvar(BaseComServidor):
    def _contrato(self):
        self.eq = self._equipamento("Andaime da barra")
        _, loc = self._gerar(self._cliente(), [(self.eq, 20, "mes")])
        self.assertTrue(loc)
        return loc

    def test_relatorio_as_pecas_da_barra_sao_as_da_tela_em_todos_os_tipos(self):
        loc = self._contrato()
        corpo = self._pedido("GET", f"/locacoes/{loc}/relatorio/novo").corpo
        r = rodar_na_tela(corpo, """
          const barra = () => document.getElementById('resumo-da-barra').textContent, tipo = document.getElementById('sel-tipo'), lidos = {inicio: barra()};
          const campo = document.querySelector('#tabela-itens tbody input[name="quantidade"]');
          for(const o of Array.from(tipo.options)){ nav.digitar(campo, '4'); tipo.value = o.value; nav.mudar(tipo); lidos[o.value] = [barra(), o.textContent, campo.value]; }
          tipo.value = 'remessa'; nav.mudar(tipo); nav.digitar(campo, '1');
          nav.clicar(document.getElementById('add-linha-novo')); nav.digitar(document.querySelector('#linhas-novos .ln-qtd'), '6');
          lidos.comLinha = barra();
          tipo.value = 'devolucao_parcial'; nav.mudar(tipo); lidos.linhaNaoVale = barra();
          tipo.value = 'remessa'; nav.mudar(tipo); nav.clicar(document.querySelector('#linhas-novos .ln-remove')); lidos.semLinha = barra();
          return lidos;
        """, url=f"{URL}/locacoes/{loc}/relatorio/novo")
        self.assertEqual(r.pop("inicio"), "Remessa · 0 peças")
        self.assertEqual((r.pop("comLinha"), r.pop("linhaNaoVale"), r.pop("semLinha")), ("Remessa · 7 peças", "Devolução parcial · 1 peça", "Remessa · 1 peça"))
        self.assertEqual(len(r), 6)
        for tipo, (barra, rotulo, quantidade) in r.items():
            self.assertEqual(barra, f"{rotulo} · {quantidade} peças", tipo)
        self.assertEqual(r["devolucao_total"][2], "20")                                          # preenchida sozinha: a barra acompanha

    def test_contrato_o_total_da_barra_e_o_da_tela(self):
        self._equipamento("Placa da barra")
        r = rodar_na_tela(self._pedido("GET", "/calculadora").corpo, """
          const par = () => [document.getElementById('v-total').textContent, document.getElementById('barra-total').textContent], lidos = [par()];
          nav.digitar(document.querySelector('#linhas .l-qtd'), '3'); lidos.push(par());
          nav.digitar(document.getElementById('frete'), '50'); lidos.push(par());
          return lidos;
        """, url=URL + "/calculadora")
        for tela, barra in r:
            self.assertEqual(tela, barra)
        self.assertEqual(len({tela for tela, _ in r}), 3, r)

    def test_receber_mostra_quanto_falta(self):
        loc = self._contrato()
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", loc)
        corpo = self._pedido("GET", f"/financeiro/receber/{conta}/pagamento").corpo
        falta = re.search(r'Falta receber desta conta</th><td class="num mono">([^<]+)</td>', corpo).group(1)
        self.assertIn(f'<div class="barra-resumo">Falta receber desta conta <strong>{falta}</strong></div>', corpo)

    def test_ordem_de_servico_mostra_o_tipo_e_o_equipamento(self):
        eq = self._equipamento("Gerador da barra")
        r = rodar_na_tela(self._pedido("GET", "/manutencao/os/nova").corpo, """
          const barra = () => document.getElementById('resumo-da-barra').textContent, equip = document.getElementById('sel-equip'), tipo = document.getElementById('sel-tipo'), lidos = [barra()];
          equip.value = '%d'; nav.mudar(equip); lidos.push(barra());
          nav.digitar(document.getElementById('inp-quantidade'), '3'); lidos.push(barra());
          tipo.value = 'preventiva'; nav.mudar(tipo); lidos.push(barra());
          return lidos;
        """ % eq, url=URL + "/manutencao/os/nova")
        self.assertEqual(r, ["Corretiva · escolha o equipamento", "Corretiva · Gerador da barra — Teste", "Corretiva · Gerador da barra — Teste · 3 peças", "Preventiva · Gerador da barra — Teste · 3 peças"])

    def test_o_botao_da_barra_esta_dentro_do_formulario_que_ele_envia(self):
        loc = self._contrato()
        conta = self._um("SELECT id FROM contas_receber WHERE locacao_id=?", loc)
        for caminho in (f"/locacoes/{loc}/relatorio/novo", "/calculadora", f"/financeiro/receber/{conta}/pagamento", "/manutencao/os/nova"):
            r = rodar_na_tela(self._pedido("GET", caminho).corpo, """
              const barras = document.querySelectorAll('.barra-acoes');
              return Array.from(barras).map(b => [b.closest('form').method, b.querySelectorAll('button[type="submit"]').length, b.closest('form').querySelectorAll('button[type="submit"]').length]);
            """, url=URL + caminho)
            self.assertEqual(r, [["post", 1, 1]], caminho)

    def test_presa_so_na_tela_alta_e_sem_tapar_o_campo(self):
        bloco = CSS[CSS.index("@media screen and (min-height:480px){"):]
        self.assertIn(".barra-acoes{position:sticky; bottom:0;", bloco)
        self.assertIn("html:has(.barra-acoes):not(:has(.barra-acoes :focus)){scroll-padding-bottom:9rem;}", bloco)


@precisa_de_node
class TestClienteQueNaoExiste(BaseComServidor):
    def test_oferece_o_cadastro_em_outra_aba_e_refaz_a_busca_na_volta(self):
        self._equipamento("Placa do cliente novo")
        corpo = self._pedido("GET", "/calculadora").corpo
        abrir = """
          const busca = document.getElementById('cliente-busca'), caixa = document.getElementById('cliente-resultados'), buscas = () => nav.pedidos.filter(p => p.url.startsWith('/clientes/buscar.json')).length;
          nav.digitar(document.querySelector('#linhas .l-qtd'), '7');
          nav.digitar(busca, 'Fulano'); await nav.avancar(300);
        """
        r = rodar_na_tela(corpo, abrir + """
          const link = caixa.querySelector('a'), antes = buscas();
          document.dispatchEvent(new window.Event('visibilitychange')); window.dispatchEvent(new window.Event('focus')); await nav.avancar(300);      // os dois avisos juntos: uma busca só
          return {texto: caixa.textContent, href: link.getAttribute('href'), alvo: link.getAttribute('target'), rel: link.getAttribute('rel'), refez: buscas() - antes,
                  nome: busca.value, quantidade: document.querySelector('#linhas .l-qtd').value};
        """, url=URL + "/calculadora", respostas=[("/clientes/buscar.json", [])])
        self.assertIn("Nenhum cliente encontrado.", r["texto"])
        self.assertEqual((r["href"], r["alvo"], r["rel"]), ("/clientes/novo", "_blank", "noopener"))
        self.assertEqual((r["refez"], r["nome"], r["quantidade"]), (1, "Fulano", "7"))
        self.assertEqual(self._pedido("GET", "/clientes/novo").status, 200)

    def test_com_resultado_nao_ha_atalho_e_voltar_a_aba_nao_desfaz_a_escolha(self):
        self._equipamento("Placa do cliente achado")
        r = rodar_na_tela(self._pedido("GET", "/calculadora").corpo, """
          const busca = document.getElementById('cliente-busca'), caixa = document.getElementById('cliente-resultados');
          nav.digitar(busca, 'Maria'); await nav.avancar(300);
          const atalho = !!document.getElementById('cliente-novo');
          nav.clicar(caixa.querySelector('#cliente-resultados > div > div'));
          window.dispatchEvent(new window.Event('focus')); await nav.avancar(300);
          return {atalho, id: document.getElementById('cliente-id').value};
        """, url=URL + "/calculadora", respostas=[("/clientes/buscar.json", [{"id": 41, "nome": "Maria Souza", "cpf_cnpj": ""}])])
        self.assertEqual(r, {"atalho": False, "id": "41"})


if __name__ == "__main__":
    unittest.main()
