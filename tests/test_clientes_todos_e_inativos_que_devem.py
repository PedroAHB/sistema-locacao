"""Testes: a lista de Clientes ganha a opção "Todos" e um aviso dos clientes inativos que ainda devem (MEL-09 da revisão geral das telas de 10/11/2026).

O defeito: a lista abre só com os ativos. Os inativos que ainda devem ficam fora da vista (no ensaio, 7 inativos somavam R$ 15.346,20) e a soma da lista não bate com o Financeiro.

A regra:
  - o filtro "Todos" mostra ativos e inativos juntos;
  - o filtro "Inativos que devem" mostra só os inativos com saldo a receber maior que zero;
  - na lista padrão (Ativos) aparece um aviso "N clientes inativos ainda devem R$ X" com o caminho para vê-los; sem inativo devedor, nenhum aviso;
  - com uma busca na tela, o aviso conta só os inativos que combinam com a busca (quem procura "Maria" não lê a dívida de outro cliente);
  - nos outros filtros (Todos, Inativos, Inativos que devem, Revisão pendente) o aviso não aparece: a lista já mostra esses clientes.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_clientes_todos_e_inativos_que_devem
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor


class TestClientesTodosEInativosQueDevem(BaseComServidor):
    def _cliente_com_divida(self, valor=100.0, ativo=1, nome=None):
        """Cliente com um contrato em aberto de `valor` (uma conta a receber à parte), depois marcado como ativo ou inativo."""
        nome = nome or f"Devedor {self._n()}"
        cli, eq = self._cliente(nome), self._equipamento()
        r, loc = self._gerar(cli, [(eq, 1, "semana")], inicio="2031-01-05T08:00", termino="2031-01-20T08:00")
        self.assertTrue(loc, r.msg)
        self._sql("UPDATE contas_receber SET valor=?, valor_pago=0, status='aberto' WHERE locacao_id=?", valor, loc)
        self._sql("UPDATE clientes SET ativo=? WHERE id=?", ativo, cli)
        return nome, cli

    def _pagina(self, consulta=""):
        return self._pedido("GET", "/clientes" + consulta).corpo

    def _aviso(self, pagina):
        achado = re.search(r'<div class="flash warning" id="inativos-que-devem" role="status">(.*?)</div>\s*</div>', pagina, re.S)
        return achado.group(1) if achado else None

    # ---- a opção "Todos"
    def test_o_filtro_tem_as_opcoes_todos_e_inativos_que_devem(self):
        pagina = self._pagina()
        self.assertRegex(pagina, r'<option value="todos"[^>]*>Todos</option>')
        self.assertRegex(pagina, r'<option value="inativo_deve"[^>]*>Inativos que devem</option>')

    def test_todos_mostra_ativos_e_inativos(self):
        ativo, _ = self._cliente_com_divida(ativo=1)
        inativo, _ = self._cliente_com_divida(ativo=0)
        padrao = self._pagina("?q=Devedor")
        todos = self._pagina("?filtro=todos&q=Devedor")
        self.assertIn(ativo, padrao)
        self.assertNotIn(inativo, padrao)                                  # a lista padrão continua só com os ativos
        self.assertIn(ativo, todos)
        self.assertIn(inativo, todos)

    def test_todos_fica_marcado_no_seletor_e_vale_na_paginacao_e_no_total(self):
        for i in range(45):
            self._sql("INSERT INTO clientes (nome, origem, ativo) VALUES (?, 'sistema', ?)", f"Paginado Todos {self._n()}", i % 2)
        pagina = self._pagina("?filtro=todos&q=Paginado+Todos")
        self.assertRegex(pagina, r'<option value="todos"\s+selected>')
        self.assertIn("45 clientes encontrados", pagina)                   # ativos e inativos juntos
        self.assertIn("filtro=todos", re.search(r'<div class="pagination">.*?</div>', pagina, re.S).group(0))
        self.assertIn("22 clientes encontrados", self._pagina("?q=Paginado+Todos"))     # só os 22 ativos (os de número ímpar, de 0 a 44)

    def test_a_lista_padrao_e_a_de_inativos_nao_mudaram(self):
        ativo, _ = self._cliente_com_divida(ativo=1)
        inativo, _ = self._cliente_com_divida(ativo=0)
        so_inativos = self._pagina("?filtro=inativo&q=Devedor")
        self.assertIn(inativo, so_inativos)
        self.assertNotIn(ativo, so_inativos)

    # ---- o filtro "Inativos que devem"
    def test_inativos_que_devem_mostra_so_inativo_com_saldo(self):
        deve, _ = self._cliente_com_divida(valor=250.0, ativo=0)
        quitado, cli = self._cliente_com_divida(valor=80.0, ativo=0)
        self._sql("UPDATE contas_receber SET valor_pago=valor, status='pago' WHERE cliente_id=?", cli)
        ativo_que_deve, _ = self._cliente_com_divida(valor=90.0, ativo=1)
        sem_conta = f"Inativo Sem Conta {self._n()}"
        self._sql("INSERT INTO clientes (nome, origem, ativo) VALUES (?, 'sistema', 0)", sem_conta)
        pagina = self._pagina("?filtro=inativo_deve")
        self.assertIn(deve, pagina)
        self.assertNotIn(quitado, pagina)
        self.assertNotIn(ativo_que_deve, pagina)
        self.assertNotIn(sem_conta, pagina)
        self.assertRegex(pagina, r'<option value="inativo_deve"\s+selected>')

    def test_conta_paga_em_parte_conta_so_o_que_falta(self):
        nome, cli = self._cliente_com_divida(valor=100.0, ativo=0)
        self._sql("UPDATE contas_receber SET valor_pago=40, status='parcial' WHERE cliente_id=?", cli)
        pagina = self._pagina(f"?filtro=inativo_deve&q={nome.replace(' ', '+')}")
        self.assertIn(f'href="/clientes/{cli}"', pagina)                   # (o nome sozinho não prova nada: a busca o devolve no campo de busca)
        self.assertIn("60,00", pagina)                                     # o saldo, não o valor da conta

    def test_conta_com_o_saldo_zerado_mas_ainda_aberta_no_cadastro_nao_conta_como_divida(self):
        nome, cli = self._cliente_com_divida(valor=100.0, ativo=0, nome=f"Saldo Zero {self._n()}")
        self._sql("UPDATE contas_receber SET valor_pago=valor, status='parcial' WHERE cliente_id=?", cli)
        busca = nome.replace(" ", "+")
        self.assertNotIn(f'href="/clientes/{cli}"', self._pagina(f"?filtro=inativo_deve&q={busca}"))
        self.assertIsNone(self._aviso(self._pagina(f"?q={busca}")))

    def test_conta_que_nao_esta_aberta_nem_parcial_nao_conta_como_divida(self):
        nome, cli = self._cliente_com_divida(valor=100.0, ativo=0, nome=f"Conta Fechada {self._n()}")
        self._sql("UPDATE contas_receber SET status='pago' WHERE cliente_id=?", cli)          # mesmo sem o valor_pago: quem manda é a situação da conta, como no resto do sistema
        busca = nome.replace(" ", "+")
        self.assertNotIn(f'href="/clientes/{cli}"', self._pagina(f"?filtro=inativo_deve&q={busca}"))
        self.assertIsNone(self._aviso(self._pagina(f"?q={busca}")))

    def test_o_aviso_e_a_lista_que_ele_oferece_falam_dos_mesmos_clientes(self):
        for valor in (30.0, 45.5, 12.0):
            self._cliente_com_divida(valor=valor, ativo=0, nome=f"Mesma Conta {self._n()}")
        quitado, cli = self._cliente_com_divida(valor=20.0, ativo=0, nome=f"Mesma Conta Quitado {self._n()}")
        self._sql("UPDATE contas_receber SET valor_pago=valor, status='pago' WHERE cliente_id=?", cli)
        aviso = self._aviso(self._pagina("?q=Mesma+Conta"))
        self.assertIsNotNone(aviso)
        self.assertIn("3 clientes inativos", aviso)
        self.assertIn("87,50", aviso)                                                       # 30,00 + 45,50 + 12,00
        lista = self._pagina("?filtro=inativo_deve&q=Mesma+Conta")
        self.assertIn("3 clientes encontrados", lista)
        self.assertNotIn(quitado, lista)

    def test_busca_vale_dentro_de_inativos_que_devem(self):
        a, _ = self._cliente_com_divida(ativo=0, nome=f"Zorba Alfa {self._n()}")
        b, _ = self._cliente_com_divida(ativo=0, nome=f"Zorba Beta {self._n()}")
        pagina = self._pagina("?filtro=inativo_deve&q=Zorba+Alfa")
        self.assertIn(a, pagina)
        self.assertNotIn(b, pagina)

    # ---- o aviso
    def test_aviso_conta_os_inativos_que_devem_e_soma_o_que_devem(self):
        self._cliente_com_divida(valor=1234.5, ativo=0, nome=f"Aviso Soma Um {self._n()}")
        self._cliente_com_divida(valor=100.25, ativo=0, nome=f"Aviso Soma Dois {self._n()}")
        pagina = self._pagina("?q=Aviso+Soma")                              # a busca não acha ninguém ativo, mas o aviso conta os 2 que combinam
        aviso = self._aviso(pagina)
        self.assertIsNotNone(aviso, "o aviso dos inativos que devem tinha de aparecer")
        self.assertIn("2 clientes inativos", aviso)
        self.assertIn("1.334,75", aviso)                                    # 1.234,50 + 100,25

    def test_aviso_no_singular(self):
        nome, _ = self._cliente_com_divida(valor=77.0, ativo=0, nome=f"Aviso Unico {self._n()}")
        aviso = self._aviso(self._pagina("?q=Aviso+Unico"))
        self.assertIsNotNone(aviso)
        self.assertIn("1 cliente inativo ainda deve", aviso)
        self.assertIn("77,00", aviso)

    def test_aviso_leva_para_a_lista_dos_inativos_que_devem_com_a_mesma_busca(self):
        self._cliente_com_divida(ativo=0, nome=f"Aviso Link {self._n()}")
        aviso = self._aviso(self._pagina("?q=Aviso+Link"))
        self.assertIsNotNone(aviso)
        self.assertRegex(aviso, r'href="/clientes\?filtro=inativo_deve&amp;q=Aviso\+Link"|href="/clientes\?filtro=inativo_deve&amp;q=Aviso%20Link"')

    def test_aviso_na_lista_padrao_sem_busca_conta_todos_os_inativos_que_devem(self):
        self._cliente_com_divida(valor=10.0, ativo=0, nome=f"Aviso Geral {self._n()}")
        total_na_tela = self._aviso(self._pagina())
        self.assertIsNotNone(total_na_tela)
        quantos = self._um(
            "SELECT COUNT(DISTINCT c.id) FROM clientes c JOIN contas_receber cr ON cr.cliente_id = c.id "
            "WHERE c.ativo=0 AND cr.status IN ('aberto','parcial') AND ROUND((cr.valor - cr.valor_pago) * 100) > 0")
        self.assertIn(f"{quantos} cliente", total_na_tela)

    def test_busca_sem_inativo_devedor_nao_mostra_aviso(self):
        self._cliente_com_divida(ativo=1, nome=f"Aviso Nenhum {self._n()}")
        self.assertIsNone(self._aviso(self._pagina("?q=Aviso+Nenhum")))

    def test_inativo_quitado_nao_entra_no_aviso(self):
        nome, cli = self._cliente_com_divida(valor=50.0, ativo=0, nome=f"Aviso Quitado {self._n()}")
        self._sql("UPDATE contas_receber SET valor_pago=valor, status='pago' WHERE cliente_id=?", cli)
        self.assertIsNone(self._aviso(self._pagina("?q=Aviso+Quitado")))

    def test_o_aviso_so_aparece_na_lista_padrao(self):
        self._cliente_com_divida(ativo=0, nome=f"Aviso Filtros {self._n()}")
        self.assertIsNotNone(self._aviso(self._pagina("?q=Aviso+Filtros")))
        for filtro in ("todos", "inativo", "inativo_deve", "pendente"):
            with self.subTest(filtro=filtro):
                self.assertIsNone(self._aviso(self._pagina(f"?filtro={filtro}&q=Aviso+Filtros")))

    def test_o_aviso_traz_o_motivo_para_quem_nao_conhece_o_sistema(self):
        self._cliente_com_divida(ativo=0, nome=f"Aviso Texto {self._n()}")
        aviso = self._aviso(self._pagina("?q=Aviso+Texto"))
        self.assertIsNotNone(aviso)
        self.assertIn("não aparecem nesta lista", aviso)

    def test_nome_com_html_na_busca_nao_vira_html_no_aviso(self):
        pagina = self._pagina("?q=%3Cb%3Ezzz%3C%2Fb%3E")
        self.assertNotIn("<b>zzz</b>", pagina)

    def test_filtro_desconhecido_continua_caindo_na_lista_de_ativos(self):
        ativo, _ = self._cliente_com_divida(ativo=1)
        inativo, _ = self._cliente_com_divida(ativo=0)
        pagina = self._pagina("?filtro=lixo&q=Devedor")
        self.assertIn(ativo, pagina)
        self.assertNotIn(inativo, pagina)


if __name__ == "__main__":
    unittest.main()
