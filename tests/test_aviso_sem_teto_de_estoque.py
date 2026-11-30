"""Teste de estrutura de app/templates/calculadora.html e app/templates/locacoes_relatorio_novo.html
(PASSO A.2 da auditoria funcional): quando o equipamento escolhido não tem nem "quantidade total"
cadastrada nem unidades individuais cadastradas (equip.quantidade_total_efetiva vindo nulo de
app/utils/estoque.py:equip_json_com_uso — ver PASSO A.1), o formulário mostra um aviso curto e não bloqueante
ao lado da linha, em vez de ficar em silêncio sobre não conseguir calcular excesso.

Só verifica a estrutura do template (o texto do aviso, a condição usada e a ordem dos ramos
else-if): testar o comportamento do JavaScript em si exigiria um navegador, fora do que os
outros testes deste projeto fazem para essas telas (ver test_relatorio_ajuda_e_resumo.py).

Rodar com:
    python -m unittest discover -s tests
"""
import unittest
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from tests.ajuda_js import ler_tela
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"
TEXTO_AVISO = 'Este equipamento não tem quantidade total cadastrada — não é possível avisar se a quantidade excede o estoque real.'
RAMO_NOVO = "} else if(equip && equip.quantidade_total_efetiva == null){"


class TestAvisoSemTetoDeEstoque(unittest.TestCase):
    def _html(self, nome_arquivo):
        return ler_tela(nome_arquivo)

    def _checar(self, html):
        self.assertIn(TEXTO_AVISO, html, "falta o texto do aviso de sem-teto")
        self.assertIn(RAMO_NOVO, html, "falta o ramo else-if pelo teto efetivo")
        self.assertIn("nunca bloqueia", html, "falta deixar claro que o aviso não bloqueia o envio")
        # o ramo novo precisa vir DEPOIS do ramo que já checa o teto efetivo ("quantidade_total_efetiva != null": a quantidade
        # cadastrada ou as unidades; senão um equipamento COM teto também cairia aqui) e encadeado no mesmo
        # else-if (senão os dois avisos poderiam aparecer ao mesmo tempo, um por cima do outro)
        pos_existente = html.index("equip.quantidade_total_efetiva != null")
        pos_novo = html.index(RAMO_NOVO)
        self.assertLess(pos_existente, pos_novo, "o aviso de sem-teto precisa vir depois do aviso de excesso")

    def test_calculadora_mostra_o_aviso_de_sem_teto(self):
        self._checar(self._html("calculadora.html"))

    def test_remessa_mostra_o_aviso_de_sem_teto(self):
        self._checar(self._html("locacoes_relatorio_novo.html"))


if __name__ == "__main__":
    unittest.main()
