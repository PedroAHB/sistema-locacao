"""Rótulos ligados aos campos (Fase 5): clicar no nome de um campo ("Nome", "CNPJ"...) leva o cursor até ele, e o leitor de tela sabe o nome de cada campo.
Cada <label> ganhou `for="campo-..."` e o campo o `id` igual, nos formulários em que isso é seguro: nome do campo fixo e único na tela, fora das linhas que se repetem
(itens de um contrato, linhas de um relatório, que o JavaScript clona) e dos trechos reaproveitados (_*.html). Os outros ficam como estavam.

- o detector de problemas numa página funciona (rótulo apontando para o nada, id repetido);
- em todo template, todo `for` aponta para um `id` que existe no próprio arquivo, e nenhum id fixo aparece duas vezes;
- nas telas de verdade (formulário de cliente, de conta, de contrato...) o rótulo e o campo estão ligados;
- a conferência de todas as telas montadas fica em tests/test_abertura_de_todas_as_telas.py.

Rodar com:
    python -m unittest tests.test_rotulos_ligados
"""
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_rotulos import problemas_de_rotulos
from tests.ajuda_servidor import BaseComServidor

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"
MINIMO_DE_ROTULOS_LIGADOS = 120      # hoje são 140; se cair muito, alguém desfez o trabalho sem querer


class TestDetector(unittest.TestCase):
    def test_pagina_certa(self):
        self.assertEqual(problemas_de_rotulos('<label for="a">A</label><input id="a"><label>B <input id="b"></label>'), ([], []))

    def test_rotulo_que_aponta_para_o_nada(self):
        self.assertEqual(problemas_de_rotulos('<label for="x">X</label><input id="y">'), (["x"], []))

    def test_id_repetido(self):
        self.assertEqual(problemas_de_rotulos('<input id="a"><select id="a"></select><input id="b">'), ([], ["a"]))

    def test_id_do_proprio_rotulo_nao_conta_como_campo_repetido(self):
        self.assertEqual(problemas_de_rotulos('<label id="r" for="a">A</label><input id="a">'), ([], []))


class TestTemplates(unittest.TestCase):
    def _arquivos(self):
        return sorted(p for p in TEMPLATES.glob("*.html"))

    def test_todo_for_aponta_para_um_id_do_mesmo_arquivo_ou_de_um_trecho_reaproveitado(self):
        dos_trechos = set()                                                  # os _*.html (macros) fabricam ids que as telas que os usam apontam
        for p in self._arquivos():
            if p.name.startswith("_"):
                dos_trechos |= set(re.findall(r'\sid="([^"{]+)"', p.read_text(encoding="utf-8")))
        for p in self._arquivos():
            texto = p.read_text(encoding="utf-8")
            ids = set(re.findall(r'\sid="([^"{]+)"', texto)) | dos_trechos
            ids |= set(re.findall(r"""campo_forma_pagamento\([^)]*?["']([^"'{]+)["']""", texto))      # o id que a tela passa para o campo "Forma de pagamento" (macro)
            for alvo in re.findall(r'<label\b[^>]*\sfor="([^"{]+)"', texto):
                with self.subTest(arquivo=p.name, alvo=alvo):
                    self.assertIn(alvo, ids, f'{p.name}: <label for="{alvo}"> sem um campo com esse id')

    def test_nenhum_id_fixo_se_repete_no_mesmo_arquivo_fora_de_ramos_diferentes(self):
        for p in self._arquivos():
            texto = p.read_text(encoding="utf-8")
            ids = Counter(re.findall(r'<(?!label\b)[a-z][^>]*?\sid="(campo-[^"{]+)"', texto))
            repetidos = sorted(i for i, n in ids.items() if n > 1)
            with self.subTest(arquivo=p.name):
                self.assertEqual(repetidos, [], f"{p.name}: id gerado repetido (o mesmo nome de campo duas vezes: não pode ser ligado)")

    def test_quantos_rotulos_estao_ligados(self):
        ligados = sum(len(re.findall(r'<label\b[^>]*\sfor="', p.read_text(encoding="utf-8"))) for p in self._arquivos())
        self.assertGreaterEqual(ligados, MINIMO_DE_ROTULOS_LIGADOS)


class TestTelas(BaseComServidor):
    def test_formulario_de_cliente(self):
        corpo = self._pedido("GET", "/clientes/novo").corpo
        for nome in ("nome", "cpf-cnpj", "telefone", "endereco"):
            self.assertIn(f'<label for="campo-{nome}"', corpo)
            self.assertRegex(corpo, rf'<(?:input|select|textarea) id="campo-{nome}"')
        self.assertEqual(problemas_de_rotulos(corpo), ([], []))

    def test_o_login_tambem(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conn.request("GET", "/login")
            corpo = conn.getresponse().read().decode("utf-8")
        finally:
            conn.close()
        self.assertIn('<label for="campo-nome-usuario">Usuário</label>', corpo)
        self.assertIn('<input id="campo-nome-usuario" type="text" name="nome_usuario"', corpo)
        self.assertIn('<label for="campo-senha">Senha</label>', corpo)

    def test_o_formulario_de_senha_da_conta(self):
        corpo = self._pedido("GET", "/conta").corpo
        self.assertEqual(problemas_de_rotulos(corpo), ([], []))             # já nasceu ligado (for/id escritos à mão)
        self.assertIn('<label for="senha-atual">', corpo)


if __name__ == "__main__":
    unittest.main()
