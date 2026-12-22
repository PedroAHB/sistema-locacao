"""A regra do número do contrato (Fase 5): número do contrato -> número original (da planilha antiga) -> número do sistema (LOC-000123), e um traço se nenhum.
Antes ela estava escrita à mão em 47 lugares (SQL, Python e templates), e 6 deles pulavam o número original ou usavam outro texto para "sem número".

- `numero_do_contrato(linha)` e `numero_do_contrato_sql(alias)` dão sempre o mesmo resultado (conferido sobre todas as combinações de campos preenchidos/vazios);
- o filtro `numero_do_contrato` dos templates é a mesma função;
- as telas mostram o traço quando o contrato não tem nenhum número, e o número original quando ele é o único que existe;
- trava: nenhum arquivo fora de app/utils/apresentacao.py escreve a ordem dos três campos por conta própria (as buscas por número, que procuram nos três, ficam de fora).

Rodar com:
    python -m unittest tests.test_numero_do_contrato
"""
import itertools
import re
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import CAMPOS_DO_NUMERO, SEM_NUMERO, numero_do_contrato, numero_do_contrato_sql
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent


class TestFuncao(unittest.TestCase):
    def test_a_ordem_e_contrato_original_sistema(self):
        self.assertEqual(numero_do_contrato({"numero_contrato": "C-1", "numero_original": "O-1", "numero_sistema": "LOC-000001"}), "C-1")
        self.assertEqual(numero_do_contrato({"numero_contrato": None, "numero_original": "O-1", "numero_sistema": "LOC-000001"}), "O-1")
        self.assertEqual(numero_do_contrato({"numero_contrato": None, "numero_original": None, "numero_sistema": "LOC-000001"}), "LOC-000001")

    def test_vazio_ou_so_espacos_vazios_nao_contam_como_numero(self):
        self.assertEqual(numero_do_contrato({"numero_contrato": "", "numero_original": "O-1", "numero_sistema": None}), "O-1")
        self.assertEqual(numero_do_contrato({"numero_contrato": None, "numero_original": "", "numero_sistema": ""}), SEM_NUMERO)

    def test_sem_nenhum_numero_e_um_traco(self):
        self.assertEqual(SEM_NUMERO, "—")
        self.assertEqual(numero_do_contrato({"numero_contrato": None, "numero_original": None, "numero_sistema": None}), "—")
        self.assertEqual(numero_do_contrato(None), "—")
        self.assertEqual(numero_do_contrato({}), "—")
        self.assertEqual(numero_do_contrato({"numero_contrato": None}, vazio=""), "")

    def test_aceita_linha_do_banco_dicionario_e_linha_com_menos_colunas(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        linha = conn.execute("SELECT NULL AS numero_contrato, 'O-9' AS numero_original").fetchone()        # numero_sistema nem foi selecionado
        self.assertEqual(numero_do_contrato(linha), "O-9")
        self.assertEqual(numero_do_contrato(conn.execute("SELECT 5 AS id").fetchone()), "—")
        conn.close()

    def test_so_os_tres_campos_contam(self):
        self.assertEqual(CAMPOS_DO_NUMERO, ("numero_contrato", "numero_original", "numero_sistema"))


class TestSql(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE locacoes (id INTEGER PRIMARY KEY, numero_contrato TEXT, numero_original TEXT, numero_sistema TEXT)")
        self.addCleanup(self.conn.close)

    def test_o_sql_e_a_funcao_dao_o_mesmo_numero_em_todas_as_combinacoes(self):
        valores = (None, "", "X")
        for contrato, original, sistema in itertools.product(valores, repeat=3):
            with self.subTest(contrato=contrato, original=original, sistema=sistema):
                self.conn.execute("DELETE FROM locacoes")
                self.conn.execute("INSERT INTO locacoes (id, numero_contrato, numero_original, numero_sistema) VALUES (1, ?, ?, ?)", (contrato, original, sistema))
                linha = self.conn.execute("SELECT * FROM locacoes").fetchone()
                esperado = numero_do_contrato(linha, vazio=None)
                # o SQL (COALESCE) só pula NULL: uma célula vazia ("") não é "sem número" para ele; o banco guarda NULL, nunca "" (conferido em dados reais)
                if "" not in (contrato, original, sistema):
                    self.assertEqual(self.conn.execute(f"SELECT {numero_do_contrato_sql('l')} AS n FROM locacoes l").fetchone()["n"], esperado)

    def test_com_e_sem_apelido_e_com_texto_para_vazio(self):
        self.conn.execute("INSERT INTO locacoes (id, numero_original) VALUES (1, 'O-1')")
        self.conn.execute("INSERT INTO locacoes (id) VALUES (2)")
        self.assertEqual(numero_do_contrato_sql("l"), "COALESCE(l.numero_contrato, l.numero_original, l.numero_sistema)")
        self.assertEqual(numero_do_contrato_sql(""), "COALESCE(numero_contrato, numero_original, numero_sistema)")
        sem_apelido = [r["n"] for r in self.conn.execute(f"SELECT {numero_do_contrato_sql('')} AS n FROM locacoes ORDER BY id")]
        self.assertEqual(sem_apelido, ["O-1", None])                                       # sem texto para vazio, o contrato sem número sai NULL (ligação opcional, ordenação)
        com_traco = [r["n"] for r in self.conn.execute(f"SELECT {numero_do_contrato_sql('l', SEM_NUMERO)} AS n FROM locacoes l ORDER BY id")]
        self.assertEqual(com_traco, ["O-1", "—"])


class TestTelas(BaseComServidor):
    def setUp(self):
        self.cliente = self._cliente("Cliente Sem Numero Xyz")
        self.sem_numero = self._sql("INSERT INTO locacoes (cliente_id, origem, data_evento) VALUES (?, 'migrado', '2020-01-01') RETURNING id", self.cliente)[0][0]
        self.so_original = self._sql("INSERT INTO locacoes (cliente_id, origem, data_evento, numero_original) VALUES (?, 'migrado', '2020-01-02', 'Relatórios 94660/94793') RETURNING id",
                                     self.cliente)[0][0]
        self.addCleanup(self._sql, "DELETE FROM locacoes WHERE id IN (?, ?)", self.sem_numero, self.so_original)

    def test_o_filtro_dos_templates_e_a_mesma_funcao(self):
        from app.main import templates
        modelo = templates.env.from_string("{{ x|numero_do_contrato }}|{{ y|numero_do_contrato }}|{{ z|numero_do_contrato }}")
        self.assertEqual(modelo.render(x={"numero_original": "O-1"}, y=None, z={"numero_contrato": "C-9", "numero_original": "O-1"}), "O-1|—|C-9")

    def test_a_ficha_mostra_o_original_e_o_traco(self):
        self.assertIn("Contrato Relatórios 94660/94793", self._pedido("GET", f"/locacoes/{self.so_original}").corpo)
        corpo = self._pedido("GET", f"/locacoes/{self.sem_numero}").corpo
        self.assertIn("Contrato —", corpo)
        self.assertNotIn("Contrato None", corpo)

    def test_a_lista_mostra_o_original_e_o_traco(self):
        corpo = self._pedido("GET", "/locacoes").corpo
        self.assertIn('<td data-rotulo="Contrato"><span class="plaqueta">Relatórios 94660/94793</span></td>', corpo)      # a plaqueta do visual de 14/12/2026
        self.assertIn('<td data-rotulo="Contrato">—</td>', corpo)
        self.assertNotIn(">None</td>", corpo)

    def test_a_busca_do_topo_acha_pelo_original_e_mostra_o_traco_sem_numero(self):
        import json
        achou = json.loads(self._pedido("GET", "/busca-global.json?q=Relat%C3%B3rios+94660").corpo)
        self.assertIn("Relatórios 94660/94793", [r["titulo"] for r in achou if r["tipo"] == "Contrato"])
        por_cliente = [r for r in json.loads(self._pedido("GET", "/busca-global.json?q=Sem+Numero+Xyz").corpo) if r["tipo"] == "Contrato"]
        self.assertIn("—", [r["titulo"] for r in por_cliente])


class TestTravaDaRegraUnica(unittest.TestCase):
    """Ninguém escreve a regra à mão de novo: usar numero_do_contrato (Python e templates) ou numero_do_contrato_sql (SQL)."""

    ARQUIVOS = [p for p in list((RAIZ / "app").rglob("*.py")) + list((RAIZ / "app" / "templates").glob("*.html")) if p.name != "apresentacao.py" and "migration" not in p.as_posix()]
    COALESCE = re.compile(r"COALESCE\s*\(\s*(?:\w+\.)?numero_(?:contrato|original)", re.I)
    OU = re.compile(r"""numero_(?:contrato|original|sistema)["']?\]?\s+or\s+[\w.\[\]"']*numero_(?:contrato|original|sistema)""")        # um campo "ou" outro campo

    def test_nenhum_arquivo_escreve_a_ordem_dos_tres_campos(self):
        achados = []
        for p in self.ARQUIVOS:
            for i, linha in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if self.COALESCE.search(linha) or self.OU.search(linha):
                    achados.append(f"{p.relative_to(RAIZ).as_posix()}:{i}: {linha.strip()[:100]}")
        self.assertEqual(achados, [], "regra do número do contrato escrita à mão: use numero_do_contrato / numero_do_contrato_sql (app/utils/apresentacao.py)")

    def test_a_trava_enxerga_a_regra_escrita_a_mao(self):
        self.assertTrue(self.COALESCE.search("COALESCE(l.numero_contrato, l.numero_sistema)"))
        self.assertTrue(self.OU.search('{{ x.numero_contrato or x.numero_original }}'))
        self.assertTrue(self.OU.search('r["numero_original"] or r["numero_sistema"]'))
        self.assertFalse(self.COALESCE.search("COALESCE(l.valor, 0)"))
        self.assertFalse(self.OU.search("l.numero_contrato LIKE ? OR l.numero_original LIKE ?"))
        self.assertFalse(self.OU.search("value=\"{{ locacao.numero_original or '' }}\""))             # valor padrão de um campo de edição não é a regra de exibição


if __name__ == "__main__":
    unittest.main()
