"""Confere um pacote que foi dividido em módulos com uma fachada (app/utils/, app/manutencao/). Não é um teste: o nome não começa com "test", então o unittest não o coleta.

Uso (num arquivo de teste):
    class TestPacote(ConferePacoteDividido, unittest.TestCase):
        PACOTE = "app.utils"
        CAMADAS = ["apresentacao", "cadastros", ...]        # do que não depende de ninguém para o que depende de todos

O que a classe garante, e por quê:
- a fachada (`__init__.py`) só junta: não define nada por conta própria, e entrega, para cada nome público (e para os privados que alguém de fora usa), o MESMO objeto do módulo — por isso
  `from app.utils import nome` e `manut.nome` nas páginas continuam funcionando como quando era um arquivo só;
- nenhum nome é definido em dois módulos, e nenhum módulo do pacote fica de fora da lista de camadas;
- cada módulo só importa de módulos que vêm antes na lista de camadas (nada de ciclo) e nunca da própria fachada (importar a fachada dentro do pacote cria ciclo).
"""
import ast
import importlib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _nomes_definidos(arvore):
    nomes = []
    for no in arvore.body:
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nomes.append(no.name)
        elif isinstance(no, (ast.Assign, ast.AnnAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            for alvo in alvos:
                nomes.extend(e.id for e in ast.walk(alvo) if isinstance(e, ast.Name))
    return nomes


class ConferePacoteDividido:
    PACOTE = ""
    CAMADAS = []

    @classmethod
    def _pasta(cls):
        return RAIZ / Path(*cls.PACOTE.split("."))

    def _arvore(self, modulo):
        return ast.parse((self._pasta() / f"{modulo}.py").read_text(encoding="utf-8"))

    def test_todo_arquivo_do_pacote_esta_na_lista_de_camadas(self):
        arquivos = sorted(p.stem for p in self._pasta().glob("*.py") if p.stem != "__init__")
        self.assertEqual(arquivos, sorted(self.CAMADAS), "um módulo novo precisa entrar em CAMADAS (na camada certa) e na fachada")

    def test_a_fachada_so_junta_e_entrega_o_mesmo_objeto_de_cada_nome(self):
        fachada = importlib.import_module(self.PACOTE)
        arvore = ast.parse((self._pasta() / "__init__.py").read_text(encoding="utf-8"))
        proprios = _nomes_definidos(arvore)
        self.assertEqual(proprios, [], f"a fachada não define nada por conta própria (achei {proprios})")
        for modulo in self.CAMADAS:
            real = importlib.import_module(f"{self.PACOTE}.{modulo}")
            for nome in _nomes_definidos(self._arvore(modulo)):
                if nome.startswith("_") and not hasattr(fachada, nome):
                    continue                                          # auxiliar privada de um módulo: só entra na fachada se alguém de fora a usa
                with self.subTest(modulo=modulo, nome=nome):
                    self.assertTrue(hasattr(fachada, nome), f"{nome} (de {modulo}) falta na fachada")
                    self.assertIs(getattr(fachada, nome), getattr(real, nome))

    def test_nenhum_nome_e_definido_em_dois_modulos(self):
        visto = {}
        for modulo in self.CAMADAS:
            for nome in _nomes_definidos(self._arvore(modulo)):
                self.assertNotIn(nome, visto, f"{nome} está em {visto.get(nome)} e em {modulo}")
                visto[nome] = modulo

    def test_cada_modulo_so_importa_das_camadas_de_baixo_e_nunca_da_fachada(self):
        for i, modulo in enumerate(self.CAMADAS):
            for no in ast.walk(self._arvore(modulo)):
                if isinstance(no, ast.ImportFrom) and no.module and (no.module == self.PACOTE or no.module.startswith(self.PACOTE + ".")):
                    with self.subTest(modulo=modulo, importa=no.module):
                        self.assertNotEqual(no.module, self.PACOTE, f"{modulo} importa da fachada: crie um ciclo; importe do módulo que define")
                        destino = no.module[len(self.PACOTE) + 1:]
                        self.assertIn(destino, self.CAMADAS)
                        self.assertLess(self.CAMADAS.index(destino), i, f"{modulo} importa de {destino}, que vem depois (ou é ele mesmo) na lista de camadas")
                elif isinstance(no, ast.Import):
                    for a in no.names:
                        self.assertNotEqual(a.name, self.PACOTE, f"{modulo}: 'import {self.PACOTE}' dentro do pacote cria ciclo")
