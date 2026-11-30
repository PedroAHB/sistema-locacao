"""Testes do campo Categoria do equipamento (pedido do dono em 12/10/2026): o campo oferece as categorias que já existem para escolher, e escrever uma que não existe cria a
categoria sozinha — não há cadastro de categorias à parte: a categoria é o texto gravado no equipamento, então "criar" é gravar, e ela passa a aparecer na lista na vez seguinte.

Para não nascer uma segunda categoria só por diferença de acento, maiúscula ou espaço ("cavaletes" ao lado de "Cavaletes"), quem escreve uma categoria igual a uma que já existe
fica com a grafia que já está cadastrada.

Roda em dois níveis: as funções sobre um banco SQLite em memória (schema.sql) e o formulário e a gravação com o sistema inteiro no ar (banco temporário). Nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_PATH
from app.utils import categoria_na_grafia_cadastrada, categorias_dos_equipamentos
from tests.ajuda_servidor import BaseComServidor


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn


class TestFuncoesDasCategorias(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.addCleanup(self.conn.close)

    def _equip(self, nome, categoria):
        self.conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio) VALUES (?, ?, 'locacao')", (nome, categoria))

    def test_sem_nenhuma_categoria_a_lista_vem_vazia(self):
        self._equip("Sem categoria", None)
        self._equip("Em branco", "   ")
        self.assertEqual(categorias_dos_equipamentos(self.conn), [])

    def test_uma_por_categoria_em_ordem_alfabetica_sem_acento(self):
        for i, categoria in enumerate(["Energia", "Decoração e iluminação", "Cavaletes", "Cavaletes", "cavaletes", "Construção", "Ferramentas elétricas"]):
            self._equip(f"E{i}", categoria)
        # "Decoração" fica entre "Construção" e "Energia" (o acento não joga a letra para o fim); "cavaletes" é a mesma categoria que "Cavaletes"
        self.assertEqual(categorias_dos_equipamentos(self.conn), ["Cavaletes", "Construção", "Decoração e iluminação", "Energia", "Ferramentas elétricas"])

    def test_a_mesma_categoria_escrita_de_dois_jeitos_vale_o_jeito_mais_usado(self):
        for i in range(3):
            self._equip(f"A{i}", "Acessórios")
        self._equip("B", "acessorios")
        self.assertEqual(categorias_dos_equipamentos(self.conn), ["Acessórios"])

    def test_empate_vale_a_primeira_em_ordem_alfabetica(self):
        self._equip("A", "zeta")
        self._equip("B", "Zeta")
        self.assertEqual(categorias_dos_equipamentos(self.conn), ["Zeta"])

    def test_grafia_ja_cadastrada_vence_o_que_foi_digitado(self):
        self._equip("A", "Cavaletes")
        self._equip("B", "Decoração e iluminação")
        grafia = lambda texto: categoria_na_grafia_cadastrada(self.conn, texto)
        self.assertEqual(grafia("cavaletes"), "Cavaletes")
        self.assertEqual(grafia("  CAVALETES  "), "Cavaletes")
        self.assertEqual(grafia("decoracao   E  iluminacao"), "Decoração e iluminação")
        self.assertEqual(grafia("Cavaletes"), "Cavaletes")

    def test_categoria_nova_entra_como_foi_digitada_com_os_espacos_arrumados(self):
        self._equip("A", "Cavaletes")
        grafia = lambda texto: categoria_na_grafia_cadastrada(self.conn, texto)
        self.assertEqual(grafia("Escoramento"), "Escoramento")
        self.assertEqual(grafia("  Nova   categoria "), "Nova categoria")
        self.assertEqual(grafia("cavaletes metálicos"), "cavaletes metálicos")       # parecida não é igual: é outra categoria

    def test_em_branco_e_sem_categoria(self):
        self.assertIsNone(categoria_na_grafia_cadastrada(self.conn, ""))
        self.assertIsNone(categoria_na_grafia_cadastrada(self.conn, "    "))
        self.assertIsNone(categoria_na_grafia_cadastrada(self.conn, None))


class TestFormularioEGravacao(BaseComServidor):
    BASE = {"tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade", "preco_diaria": "10", "preco_semana": "50", "preco_quinzena": "90",
            "preco_mes": "150", "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}

    def _novo(self, nome, categoria, **extra):
        r = self._pedido("POST", "/equipamentos/novo", {**self.BASE, "nome": f"{nome} {self._n()}", "categoria": categoria, **extra})
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        id_, nome_gravado, categoria_gravada = self._sql("SELECT id, nome, categoria FROM equipamentos ORDER BY id DESC LIMIT 1")[0]
        return {"id": id_, "nome": nome_gravado, "categoria": categoria_gravada}

    def _sugestoes(self, caminho="/equipamentos/novo"):
        corpo = self._pedido("GET", caminho).corpo
        lista = re.search(r'<datalist id="categorias-existentes">(.*?)</datalist>', corpo, re.S)
        self.assertIsNotNone(lista, "o formulário não traz a lista de categorias")
        self.assertRegex(corpo, r'<input id="campo-categoria"[^>]*list="categorias-existentes"')
        return re.findall(r'<option value="([^"]*)">', lista.group(1))

    def test_o_formulario_novo_oferece_as_categorias_existentes(self):
        self._novo("Peça", "Categoria Alfa Teste")
        self._novo("Peça", "Categoria Beta Teste")
        sugestoes = self._sugestoes()
        self.assertIn("Categoria Alfa Teste", sugestoes)
        self.assertIn("Categoria Beta Teste", sugestoes)
        self.assertLess(sugestoes.index("Categoria Alfa Teste"), sugestoes.index("Categoria Beta Teste"))
        self.assertEqual(len(sugestoes), len(set(sugestoes)))               # nenhuma repetida

    def test_o_formulario_de_edicao_tambem_oferece(self):
        equip = self._novo("Peça", "Categoria Gama Teste")
        self.assertIn("Categoria Gama Teste", self._sugestoes(f"/equipamentos/{equip['id']}/editar"))

    def test_categoria_escrita_de_outro_jeito_usa_a_ja_cadastrada(self):
        self._novo("Peça", "Cavaletes Teste")
        igual = self._novo("Peça", "  cavaletes   TESTE ")
        self.assertEqual(igual["categoria"], "Cavaletes Teste")
        self.assertEqual(self._sugestoes().count("Cavaletes Teste"), 1)
        self.assertNotIn("cavaletes teste", self._sugestoes())

    def test_categoria_nova_e_criada_e_aparece_na_lista(self):
        self.assertNotIn("Escoramento Teste", self._sugestoes())
        novo = self._novo("Peça", "Escoramento Teste")
        self.assertEqual(novo["categoria"], "Escoramento Teste")
        self.assertIn("Escoramento Teste", self._sugestoes())

    def test_acessorio_tambem_cria_categoria(self):
        novo = self._novo("Broca", "Consumíveis Teste", tipo_negocio="venda", preco_venda="12")
        self.assertEqual(novo["categoria"], "Consumíveis Teste")
        self.assertIn("Consumíveis Teste", self._sugestoes())

    def test_em_branco_e_recusado(self):
        antes = self._um("SELECT COUNT(*) FROM equipamentos")
        for vazio in ("", "   "):
            r = self._pedido("POST", "/equipamentos/novo", {**self.BASE, "nome": f"Sem categoria {self._n()}", "categoria": vazio})
            self.assertEqual(r.tipo, "danger", repr(vazio))
            self.assertIn("Informe a categoria do equipamento", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos"), antes)

    def test_editar_usa_a_grafia_cadastrada_e_cria_a_nova(self):
        self._novo("Peça", "Ferramentas Teste")
        equip = self._novo("Peça", "Outra Teste")
        dados = {**self.BASE, "nome": equip["nome"], "status": "disponivel", "observacoes": "", "versao": ""}
        r = self._pedido("POST", f"/equipamentos/{equip['id']}/editar", {**dados, "categoria": "FERRAMENTAS teste"})
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT categoria FROM equipamentos WHERE id=?", equip["id"]), "Ferramentas Teste")
        r = self._pedido("POST", f"/equipamentos/{equip['id']}/editar", {**dados, "categoria": "Categoria Criada Na Edicao"})
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT categoria FROM equipamentos WHERE id=?", equip["id"]), "Categoria Criada Na Edicao")
        self.assertIn("Categoria Criada Na Edicao", self._sugestoes())


if __name__ == "__main__":
    unittest.main()
