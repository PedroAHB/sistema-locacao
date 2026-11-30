"""IDE-01 e IDE-02 da análise do frontend de 16/11/2026: o teclado certo nos campos de telefone e o navegador sem sugerir os dados do dono no cadastro de um cliente.

IDE-01. Os campos de telefone eram de texto comum: no celular abria o teclado de letras. Agora todo campo de telefone é `type="tel"` (o celular abre o teclado de números). O campo
de telefone da ficha do cliente continua dividindo a linha com o campo ao lado (a regra `.tel-form input[type=text]` ganhou a irmã `.tel-form input[type=tel]`), e a altura e o
aspecto são os de qualquer campo de uma linha (o `input[type=tel]` já estava nas regras gerais de campo).

IDE-02. Nos formulários de cadastro (cliente novo e editar, fornecedor novo e editar, e os dois formulários de telefone da ficha do cliente) o navegador podia oferecer os dados salvos de quem
usa o PC (endereço, CEP, telefone) como se fossem os do cliente. Agora o `<form>` leva `autocomplete="off"` e nenhum campo de dentro pede outro tipo de preenchimento (o CEP pedia `postal-code`).
Os dados da empresa (Configurações) ficam de fora de propósito: são os dados do próprio dono, e a sugestão ali ajuda.

Os testes leem os modelos e abrem as telas de verdade. Rodar com:
    python -m unittest tests.test_teclado_e_sugestoes_dos_campos
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_dados_completos import apontar_backups_para
from tests.ajuda_servidor import BaseComServidor
from tests.ajuda_cliente import dados_do_cliente

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = RAIZ / "app" / "templates"
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
CADASTROS = ("clientes_form.html", "fornecedores_form.html", "clientes_detalhe.html")
NOME_DE_TELEFONE = re.compile(r"(^|_)(telefone|celular|whatsapp|fone)(_|$)")


def _campos_de_telefone():
    """Todo <input> dos modelos cujo nome é de telefone: [(modelo, a tag inteira)]."""
    achados = []
    for arquivo in sorted(MODELOS.glob("*.html")):
        for tag in re.findall(r"<input\b[^>]*>", arquivo.read_text(encoding="utf-8")):
            nome = re.search(r'\bname="([^"]*)"', tag)
            if nome and NOME_DE_TELEFONE.search(nome.group(1)):
                achados.append((arquivo.name, tag))
    return achados


def _regra(seletor):
    m = re.search(re.escape(seletor) + r"\{([^}]*)\}", CSS)
    assert m, f"falta a regra {seletor}"
    return re.sub(r"\s+", "", m.group(1))


class TestOTeclado(unittest.TestCase):
    def test_todo_campo_de_telefone_e_type_tel(self):
        campos = _campos_de_telefone()
        self.assertGreaterEqual(len(campos), 5, "cliente novo, 2 na ficha do cliente, fornecedor e empresa")
        for modelo, tag in campos:
            self.assertRegex(tag, r'\btype="tel"', f"{modelo}: campo de telefone que não é type=\"tel\": {tag[:90]}")

    def test_os_cinco_lugares_conhecidos_estao_na_lista(self):
        modelos = sorted({m for m, _ in _campos_de_telefone()})
        self.assertEqual(modelos, ["clientes_detalhe.html", "clientes_form.html", "config.html", "fornecedores_form.html"])

    def test_o_campo_de_telefone_da_ficha_divide_a_linha_como_o_de_texto(self):
        for seletor in (".tel-form input[type=text]", ".tel-form input[type=tel]"):
            regra = _regra(seletor)
            self.assertIn("flex:11140px", regra, seletor)        # flex: 1 1 140px
            self.assertIn("width:auto", regra, seletor)
            self.assertIn("min-width:0", regra, seletor)

    def test_o_telefone_tem_a_altura_e_o_aspecto_de_qualquer_campo(self):
        gerais = [s for s in re.findall(r"([^{}]+)\{", CSS) if "input[type=text]" in s and "select" in s]          # as regras de campo de uma linha: aparência e altura
        self.assertGreaterEqual(len(gerais), 2)
        for lista in gerais:
            self.assertIn("input[type=tel]", lista)


class TestASugestaoDoNavegador(unittest.TestCase):
    def test_o_formulario_de_cada_cadastro_desliga_a_sugestao(self):
        for nome in ("clientes_form.html", "fornecedores_form.html"):
            formularios = re.findall(r"<form\b[^>]*>", (MODELOS / nome).read_text(encoding="utf-8"))
            principal = [f for f in formularios if 'class="card"' in f]
            self.assertEqual(len(principal), 1, nome)
            self.assertIn('autocomplete="off"', principal[0], nome)

    def test_os_formularios_de_telefone_da_ficha_do_cliente_desligam_a_sugestao(self):
        formularios = [f for f in re.findall(r"<form\b[^>]*>", (MODELOS / "clientes_detalhe.html").read_text(encoding="utf-8")) if "tel-form" in f]
        self.assertEqual(len(formularios), 2, "editar telefone e adicionar telefone")
        for f in formularios:
            self.assertIn('autocomplete="off"', f)

    def test_nenhum_campo_de_dentro_pede_outro_tipo_de_preenchimento(self):
        for nome in CADASTROS:
            valores = re.findall(r'\bautocomplete="([^"]*)"', (MODELOS / nome).read_text(encoding="utf-8"))
            self.assertTrue(valores, nome)
            self.assertEqual(set(valores), {"off"}, f"{nome}: um campo pede preenchimento do navegador ({sorted(set(valores) - {'off'})})")


class TestNaTela(BaseComServidor):
    def setUp(self):
        self._pasta_backups = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta_backups.cleanup)
        apontar_backups_para(self, Path(self._pasta_backups.name))                      # a tela Configurações lista os backups: nunca os do banco real

    def _forms(self, corpo):
        return re.findall(r"<form\b[^>]*>", corpo)

    def _telefones(self, corpo):
        return [t for t in re.findall(r"<input\b[^>]*>", corpo) if re.search(r'\bname="(telefone|empresa_telefone)"', t)]

    def test_cliente_novo_e_editar(self):
        cliente = self._cliente("Cliente do teclado")
        for caminho in ("/clientes/novo", f"/clientes/{cliente}/editar"):
            corpo = self._pedido("GET", caminho).corpo
            principal = [f for f in self._forms(corpo) if 'class="card"' in f]
            self.assertEqual(len(principal), 1, caminho)
            self.assertIn('autocomplete="off"', principal[0], caminho)
            self.assertNotIn("postal-code", corpo, caminho)
        novo = self._pedido("GET", "/clientes/novo").corpo
        self.assertEqual(len(self._telefones(novo)), 1)
        self.assertIn('type="tel"', self._telefones(novo)[0])

    def test_fornecedor_novo_e_editar(self):
        forn = self._sql("INSERT INTO fornecedores (razao_social) VALUES ('Fornecedor do teclado') RETURNING id")[0][0]
        for caminho in ("/fornecedores/novo", f"/fornecedores/{forn}/editar"):
            corpo = self._pedido("GET", caminho).corpo
            principal = [f for f in self._forms(corpo) if 'class="card"' in f]
            self.assertEqual(len(principal), 1, caminho)
            self.assertIn('autocomplete="off"', principal[0], caminho)
            telefones = self._telefones(corpo)
            self.assertEqual(len(telefones), 1, caminho)
            self.assertIn('type="tel"', telefones[0], caminho)

    def test_ficha_do_cliente_com_telefone(self):
        cliente = self._cliente("Cliente da ficha")
        self._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '19999990000')", cliente)
        corpo = self._pedido("GET", f"/clientes/{cliente}").corpo
        telefones = self._telefones(corpo)
        self.assertEqual(len(telefones), 2, "o telefone que já existe (editar) e o de adicionar")
        for t in telefones:
            self.assertIn('type="tel"', t)
        formularios = [f for f in self._forms(corpo) if "tel-form" in f]
        self.assertEqual(len(formularios), 2)
        for f in formularios:
            self.assertIn('autocomplete="off"', f)

    def test_dados_da_empresa_so_ganha_o_teclado(self):
        corpo = self._pedido("GET", "/config").corpo
        telefones = self._telefones(corpo)
        self.assertEqual(len(telefones), 1)
        self.assertIn('type="tel"', telefones[0])
        self.assertNotIn("autocomplete", telefones[0])                                  # os dados do próprio dono podem continuar sendo sugeridos

    def test_o_cadastro_continua_gravando_o_telefone_digitado(self):
        r = self._pedido("POST", "/clientes/novo", dados_do_cliente("Cliente que grava", telefone="(19) 99999-1234"))
        self.assertIn(r.status, (302, 303))
        guardado = self._sql("SELECT t.telefone FROM cliente_telefones t JOIN clientes c ON c.id = t.cliente_id WHERE c.nome = 'Cliente que grava'")
        self.assertEqual(len(guardado), 1)
        self.assertIn("999991234", re.sub(r"\D", "", guardado[0][0]))


if __name__ == "__main__":
    unittest.main()
