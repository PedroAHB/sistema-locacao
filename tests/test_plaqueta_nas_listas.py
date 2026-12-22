"""UI-19 do plano da interface (22/12/2026): em lista ou tabela, o número do contrato e o do patrimônio vão sempre na plaqueta (o contorno fino); em frase e título continuam texto.
Antes a mesma tela usava os dois jeitos.

Rodar com:
    python -m unittest tests.test_plaqueta_nas_listas
"""
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

MODELOS = sorted((Path(__file__).resolve().parent.parent / "app" / "templates").glob("*.html"))
NUMERO = re.compile(r"\{\{\s*[\w.]+(?:\|numero_do_contrato|(?<=\.patrimonio)|(?<=\.numero_controle))\s*\}\}")


def fora_da_plaqueta(html):
    """Os números de contrato e de patrimônio escritos numa célula ou item de lista sem a plaqueta em volta (o que está dentro de um atributo, como a pergunta de um botão, não conta)."""
    achados = []
    for celula in re.findall(r"<(?:td|li)\b[^>]*>.*?</(?:td|li)>", html, re.S):
        for m in NUMERO.finditer(celula):
            antes = celula[:m.start()]
            if antes.rfind("<") > antes.rfind(">"):
                continue
            if "plaqueta" not in antes[antes.rfind("<"):]:
                achados.append(m.group(0))
    return achados


class TestTravaDosModelos(unittest.TestCase):
    def test_nenhuma_lista_mostra_o_numero_como_texto_comum(self):
        self.assertEqual({p.name: fora_da_plaqueta(p.read_text(encoding="utf-8")) for p in MODELOS if fora_da_plaqueta(p.read_text(encoding="utf-8"))}, {})

    def test_a_trava_enxerga(self):
        self.assertEqual(len(fora_da_plaqueta('<td><a href="/x">{{ c|numero_do_contrato }}</a></td><li>patrimônio {{ o.patrimonio }}</li>')), 2)
        self.assertEqual(fora_da_plaqueta('<td><a class="plaqueta" href="/x">{{ c|numero_do_contrato }}</a><button data-confirma="Excluir {{ u.patrimonio }}?">Excluir</button></td>'), [])


class TestNasTelas(BaseComServidor):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eu = cls("runTest")
        eu.runTest = lambda: None
        cls.cli = eu._cliente("Cliente da plaqueta")
        dia = lambda n: f"{(date.today() + timedelta(days=n)).isoformat()}T08:00"
        r, cls.loc = eu._gerar(cls.cli, [(eu._equipamento(nome="Betoneira de teste", tipo="unidade"), 1, "semana")], inicio=dia(-9), termino=dia(-2))
        assert cls.loc, r.msg
        cls.numero = eu._um("SELECT numero_contrato FROM locacoes WHERE id=?", cls.loc)

    def runTest(self):
        pass

    def test_relatorios_ficha_do_cliente_e_resumo(self):
        for tela in ("/relatorios/locacoes", "/relatorios/devolucoes-vencidas", f"/clientes/{self.cli}", "/financeiro?tab=receber", "/"):
            corpo = self._pedido("GET", tela).corpo
            self.assertRegex(corpo, rf'<(a|span) class="plaqueta"[^>]*>{re.escape(self.numero)}</\1>', tela)
        self.assertIn(f'class="plaqueta">{self.numero}</label>', self._pedido("GET", f"/relatorios/resumo-de-locacao?cliente={self.cli}").corpo)

    def test_no_relatorio_o_contrato_sem_numero_e_so_um_traco(self):
        sem = self._sql("INSERT INTO locacoes (cliente_id, origem, data_evento) VALUES (?, 'migrado', '2020-01-01') RETURNING id", self.cli)[0][0]
        self.addCleanup(self._sql, "DELETE FROM locacoes WHERE id=?", sem)
        corpo = self._pedido("GET", "/relatorios/locacoes").corpo
        self.assertRegex(corpo, r"<td class=\"\">(<a href=\"[^\"]*\">)?—(</a>)?</td>")
        self.assertNotRegex(corpo, r'class="plaqueta"[^>]*>—<')

    @precisa_de_node
    def test_na_busca_do_menu_so_o_contrato_ganha_a_plaqueta(self):
        achados = [{"tipo": t, "titulo": x, "subtitulo": "", "url": "/x"} for t, x in (("Contrato", "2026-065"), ("Contrato", "—"), ("Cliente", "<b>Ana</b>"))]
        titulos = rodar_na_tela(self._pedido("GET", "/clientes").corpo, """
          nav.digitar(document.getElementById('busca-global-input'), 'ana'); await nav.avancar(300);
          return Array.from(document.querySelectorAll('.sidebar-busca-titulo')).map(t => [t.textContent, !!t.querySelector('.plaqueta')]);
        """, url="http://127.0.0.1:8740/clientes", respostas=[("/busca-global.json", achados)])
        self.assertEqual(titulos, [["2026-065", True], ["—", False], ["<b>Ana</b>", False]])


if __name__ == "__main__":
    unittest.main()
