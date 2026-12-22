"""O aviso de campo errado não tira do lugar o que está sendo clicado (22/12/2026).

Na busca de cliente do contrato novo e da nova conta a receber, o primeiro clique num nome da lista não pegava: ao APERTAR o mouse o campo perdia o foco, o aviso "Digite o nome e escolha o
cliente na lista." aparecia embaixo dele e a lista descia 24 px antes de o botão SOLTAR. O navegador só conta como clique se apertar e soltar caírem no mesmo lugar. Medido no navegador de
verdade: 12 de 12 cliques perdidos com 80 ms entre apertar e soltar. Agora, com o mouse apertado, o aviso espera ele soltar (app/static/js/base.js); pelo teclado nada mudou.

Rodar com:
    python -m unittest tests.test_aviso_espera_o_mouse_soltar
"""
import unittest

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.test_scripts_das_telas import BaseComServidor

# a pessoa digita e aperta o mouse em outro lugar; o navegador de mentira não conhece :user-invalid, então o campo responde por ele
COMECO = """
  const busca = document.getElementById('%s'), casa = busca.matches.bind(busca);
  busca.matches = (s) => s === ':user-invalid' ? !busca.validity.valid : casa(s);
  const avisos = () => document.querySelectorAll('.campo-erro').length;
  const mouse = (tipo, el) => el.dispatchEvent(new window.Event(tipo, {bubbles: true}));
  nav.digitar(busca, 'ma'); await nav.avancar(300);
"""


@precisa_de_node
class TestAvisoEsperaOMouseSoltar(BaseComServidor):
    TELAS = (("/calculadora", "cliente-busca", "cliente-id", "cliente-resultados"), ("/financeiro?tab=receber", "receber-cliente-busca", "receber-cliente-id", "receber-cliente-resultados"))

    def _rodar(self, tela, cenario):
        endereco, busca, _, _ = tela
        return rodar_na_tela(self._pedido("GET", endereco).corpo, COMECO % busca + cenario, respostas=[("/clientes/buscar.json", [{"id": 41, "nome": "Maria Souza", "cpf_cnpj": ""}])])

    def test_apertar_o_mouse_no_nome_nao_mexe_na_tela_e_o_primeiro_clique_escolhe(self):
        for tela in self.TELAS:
            with self.subTest(tela=tela[0]):
                r = self._rodar(tela, """
                  const item = document.querySelector('#%s > div > div');
                  mouse('mousedown', item); busca.blur(); await nav.avancar(80);
                  const apertado = avisos();
                  mouse('mouseup', item); nav.clicar(item); await nav.avancar(50);
                  return {apertado, id: document.getElementById('%s').value, depois: avisos()};
                """ % (tela[3], tela[2]))
                self.assertEqual(r, {"apertado": 0, "id": "41", "depois": 0})

    def test_soltou_o_mouse_sem_escolher_o_aviso_aparece(self):
        r = self._rodar(self.TELAS[0], """
          mouse('mousedown', document.body); busca.blur(); await nav.avancar(80);
          const apertado = avisos();
          mouse('mouseup', document.body); await nav.avancar(50);
          return {apertado, depois: avisos()};
        """)
        self.assertEqual(r, {"apertado": 0, "depois": 1})

    def test_saindo_pelo_teclado_o_aviso_aparece_na_hora(self):
        r = self._rodar(self.TELAS[0], """
          mouse('mousedown', busca); mouse('mouseup', busca);        // um clique que já terminou não segura o aviso
          busca.blur(); await nav.avancar(1);
          return {avisos: avisos()};
        """)
        self.assertEqual(r, {"avisos": 1})


if __name__ == "__main__":
    unittest.main()
