"""Testes da semelhança entre textos da Fila de revisão (melhoria 2 da análise de 12/11/2026): sugerir o equipamento do catálogo parecido com o texto de um item da planilha antiga e
juntar grafias parecidas do mesmo texto. Só conta de texto: não sobe o sistema nem toca em banco.

Exemplos de textos "não mapeados" (inventados, no formato dos que uma planilha traz): "Platafoas metálicas", "Plataforas metálicas" e "Plateformas metálicas" são o mesmo texto, e "Guincho manual de
2 toneladas" lembra "Guincho 1 Tonelada", que é outro equipamento (o número pesa).

Rodar com:
    python -m unittest tests.test_semelhanca_de_textos
"""
import random
import sys
import time
import unittest
from difflib import SequenceMatcher
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils import semelhanca  # noqa: E402
from app.utils import (  # noqa: E402
    LIMITE_DA_SUGESTAO, LIMITE_DO_BEM_PARECIDO, LIMITE_DO_GRUPO, agrupar_textos, numeros_do_texto, numeros_em_conflito, palavras_do_texto, pontos_de_semelhanca, sugerir,
)

CATALOGO = [{"id": i, "nome": nome, "rotulo": f"{nome} [{cat}]"} for i, (nome, cat) in enumerate((
    ("Plataforma Metálica", "Cavaletes"), ("Escora Metálica", "Cavaletes"), ("Barra Diagonal", "Cavaletes"), ("Martelo Rotativo", "Demolição"),
    ("Martelo Rompedor 7kg", "Demolição"), ("Guincho 1 Tonelada", "Içamento"), ("Lixadeira Angular", "Ferramentas Elétricas"), ("Policorte", "Corte"),
    ("Broca Carbeto SDS Plus 10x110x170mm", "Acessórios"), ("Roçadeira 52cc", "Construção")), start=1)]


class TestPalavrasENumeros(unittest.TestCase):
    def test_tira_acento_maiuscula_sinal_e_o_plural_de_um_s(self):
        self.assertEqual(palavras_do_texto("Plataforas METÁLICAS, (novas)"), ["platafora", "metalica", "nova"])
        self.assertEqual(palavras_do_texto("Brocas de Carbeto SDS-Plus"), ["broca", "de", "carbeto", "sds", "plus"])

    def test_palavra_curta_nao_perde_o_s(self):
        self.assertEqual(palavras_do_texto("gás SDS os"), ["gas", "sds", "os"])

    def test_texto_vazio_ou_ausente_nao_tem_palavra(self):
        self.assertEqual(palavras_do_texto(""), [])
        self.assertEqual(palavras_do_texto(None), [])
        self.assertEqual(palavras_do_texto(" , ; "), [])

    def test_os_numeros_do_texto(self):
        self.assertEqual(numeros_do_texto("2 toneladas"), {"2"})
        self.assertEqual(numeros_do_texto("Broca 6x100x160mm"), {"6", "100", "160"})
        self.assertEqual(numeros_do_texto("sem número"), set())
        self.assertEqual(numeros_do_texto(None), set())


class TestPontos(unittest.TestCase):
    def test_texto_igual_vale_um(self):
        self.assertEqual(pontos_de_semelhanca("Plataforma Metálica", "plataforma metalica"), 1.0)

    def test_erro_de_digitacao_fica_acima_do_bem_parecido(self):
        for erro in ("Platafoas metálicas", "Plataforas metálicas", "Plateformas metálicas"):
            self.assertGreaterEqual(pontos_de_semelhanca(erro, "Plataforma Metálica"), LIMITE_DO_BEM_PARECIDO, erro)

    def test_textos_sem_relacao_ficam_abaixo_do_limite(self):
        for texto in ("Suportes", "Esticadores", "Caçamba", "Maleta", "Pistola de silicone", "Cicrano de Tal Souza", ","):
            for o in CATALOGO:
                self.assertLess(pontos_de_semelhanca(texto, o["nome"]), LIMITE_DA_SUGESTAO, (texto, o["nome"]))

    def test_vazio_vale_zero(self):
        self.assertEqual(pontos_de_semelhanca("", "Plataforma"), 0.0)
        self.assertEqual(pontos_de_semelhanca("Plataforma", None), 0.0)

    def test_a_ordem_dos_dois_textos_nao_muda_muito(self):
        a, b = pontos_de_semelhanca("Brocas de Carbeto SDS-Plus", "Broca Carbeto SDS Plus 10x110x170mm"), pontos_de_semelhanca("Broca Carbeto SDS Plus 10x110x170mm", "Brocas de Carbeto SDS-Plus")
        self.assertLess(abs(a - b), 0.001)


class TestNumerosEmConflito(unittest.TestCase):
    def test_numeros_que_nao_batem_avisam(self):
        self.assertEqual(numeros_em_conflito("Guincho manual de 2 toneladas", "Guincho 1 Tonelada"), "o texto fala em 2 e o equipamento em 1")

    def test_numero_so_de_um_lado_nao_e_conflito(self):
        self.assertEqual(numeros_em_conflito("Martelos rompedores", "Martelo Rompedor 7kg"), "")
        self.assertEqual(numeros_em_conflito("Guincho de 2 toneladas", "Guincho manual"), "")

    def test_um_numero_dentro_do_outro_nao_e_conflito(self):
        self.assertEqual(numeros_em_conflito("Broca 6x100", "Broca 6x100x160"), "")

    def test_os_mesmos_numeros_nao_sao_conflito(self):
        self.assertEqual(numeros_em_conflito("Talha 2 toneladas", "Talha 2 Tonelada"), "")

    def test_os_numeros_saem_em_ordem_de_numero_e_nao_de_texto(self):
        self.assertEqual(numeros_em_conflito("Peça 10 e 9", "Peça 100"), "o texto fala em 9, 10 e o equipamento em 100")


class TestSugerir(unittest.TestCase):
    def test_o_parecido_sai_primeiro_e_forte(self):
        s = sugerir("Plataforas metálicas", CATALOGO)
        self.assertEqual(s[0]["rotulo"], "Plataforma Metálica [Cavaletes]")
        self.assertTrue(s[0]["forte"])
        self.assertEqual(s[0]["aviso"], "")

    def test_o_segundo_so_sai_quando_esta_perto_do_primeiro(self):
        """"Escora Metálica" parece com "Plataforas metálicas" só pela palavra "metálica": não vira segunda sugestão."""
        self.assertEqual([x["rotulo"] for x in sugerir("Plataforas metálicas", CATALOGO)], ["Plataforma Metálica [Cavaletes]"])

    def test_dois_candidatos_parecidos_saem_os_dois(self):
        catalogo = [{"id": 1, "nome": "Broca Carbeto SDS Plus 10x110x170mm", "rotulo": "A"}, {"id": 2, "nome": "Broca Carbeto SDS Plus 12x210x270mm", "rotulo": "B"}]
        self.assertEqual([x["rotulo"] for x in sugerir("Brocas", catalogo)], ["A", "B"])         # empate: pela ordem do rótulo

    def test_o_limite_de_sugestoes_vale(self):
        catalogo = [{"id": i, "nome": f"Broca Carbeto tipo {i}", "rotulo": f"R{i}"} for i in range(5)]
        self.assertEqual(len(sugerir("Broca Carbeto tipo", catalogo)), 2)
        self.assertEqual(len(sugerir("Broca Carbeto tipo", catalogo, limite=3)), 3)

    def test_numero_que_nao_bate_vira_aviso_e_tira_o_forte(self):
        catalogo = [{"id": 1, "nome": "Guincho manual 1 tonelada", "rotulo": "Talha"}]
        s = sugerir("Guincho manual 2 toneladas", catalogo)
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["aviso"], "o texto fala em 2 e o equipamento em 1")
        self.assertFalse(s[0]["forte"])                                                         # com número que não bate nunca é "bem parecido"

    def test_sem_nada_parecido_a_lista_vem_vazia(self):
        self.assertEqual(sugerir("Suportes", CATALOGO), [])
        self.assertEqual(sugerir("", CATALOGO), [])
        self.assertEqual(sugerir("Plataforma", []), [])

    def test_o_erro_de_digitacao_de_um_equipamento_do_banco_real(self):
        self.assertEqual(sugerir("Lizadeira angular", CATALOGO)[0]["rotulo"], "Lixadeira Angular [Ferramentas Elétricas]")
        self.assertEqual(sugerir("Maretelete rotativo", CATALOGO)[0]["rotulo"], "Martelo Rotativo [Demolição]")

    def test_cada_sugestao_traz_os_campos_que_a_tela_usa(self):
        for s in sugerir("Barras diagonais", CATALOGO):
            self.assertEqual(sorted(s), ["aviso", "forte", "id", "pontos", "rotulo"])


class TestAgruparTextos(unittest.TestCase):
    def test_as_tres_grafias_de_plataformas_viram_um_grupo(self):
        grupos = agrupar_textos(["Platafoas metálicas", "Plataforas metálicas", "Plateformas metálicas", "Suportes"])
        self.assertEqual(grupos, [["Platafoas metálicas", "Plataforas metálicas", "Plateformas metálicas"], ["Suportes"]])

    def test_o_primeiro_de_cada_grupo_e_o_que_o_representa(self):
        self.assertEqual(agrupar_textos(["Furadeira Profissional com maleta", "Furadeira Profisional com maleta"])[0][0], "Furadeira Profissional com maleta")

    def test_numeros_diferentes_nunca_se_juntam(self):
        self.assertEqual(agrupar_textos(["Guincho manual de 2 toneladas", "Guincho manual de 3 toneladas"]), [["Guincho manual de 2 toneladas"], ["Guincho manual de 3 toneladas"]])

    def test_textos_diferentes_continuam_separados(self):
        textos = ["Martelo perfurador", "Martelo demolidor", "Barras diagonais", "Barras diagonais curtas"]
        self.assertEqual(agrupar_textos(textos), [[t] for t in textos])

    def test_sem_encadear(self):
        """A parecido com B e B parecido com C não põe A com C: cada texto é comparado só com quem representa o grupo."""
        a, b, c = "Plataforma metalica leve", "Plataforma metalica leva", "Plataforma metalica lava"
        self.assertGreaterEqual(pontos_de_semelhanca(a, b), LIMITE_DO_GRUPO)
        grupos = agrupar_textos([a, b, c])
        for g in grupos:
            for t in g[1:]:
                self.assertGreaterEqual(pontos_de_semelhanca(g[0], t), LIMITE_DO_GRUPO - 0.05)          # todo membro é parecido com o representante

    def test_o_grupo_e_o_mesmo_de_comparar_cada_texto_com_todos(self):
        """Os atalhos (só os mesmos números, a conta rápida antes da cuidadosa) não mudam nenhum grupo."""
        sorteio = random.Random(7)
        nomes = ["Plataforma metálica", "Andaime tubular", "Guincho manual", "Martelo perfurador", "Martelo demolidor", "Escora", "Suportes"]
        textos = []
        for _ in range(250):
            t = list(sorteio.choice(nomes) + sorteio.choice(["", " 1", " 2", " de 2 toneladas"]))
            t[sorteio.randrange(len(t))] = sorteio.choice("axé ")
            textos.append("".join(t))
        textos = list(dict.fromkeys(textos))
        esperado = []
        for t in textos:
            for g in esperado:
                if (semelhanca.numeros_do_texto(t) == semelhanca.numeros_do_texto(g[0])
                        and SequenceMatcher(None, *(" ".join(semelhanca.palavras_do_texto(x)) for x in (t, g[0]))).ratio() >= LIMITE_DO_GRUPO):
                    g.append(t)
                    break
            else:
                esperado.append([t])
        self.assertTrue(20 < len(esperado) < len(textos) - 50)
        self.assertEqual(agrupar_textos(textos), esperado)

    def test_texto_demais_nao_vira_conta_sem_fim(self):
        """Com dezenas de milhares de textos diferentes a Fila parava o sistema: só os mais frequentes são comparados, e o resto fica sozinho, sem sumir."""
        sorteio = random.Random(7)
        letras = list("abcdefghijklmnopqrstuvwxyz" * 4)
        for nome, textos in (("muitos", [f"{sorteio.getrandbits(200):x}".translate(str.maketrans("0123456789", "ghijklmnop")) for _ in range(20_000)]),
                             ("mesmas letras", ["".join(sorteio.sample(letras, 104)) for _ in range(1_000)])):
            with self.subTest(nome):
                inicio = time.perf_counter()
                grupos = agrupar_textos(textos)
                self.assertLess(time.perf_counter() - inicio, 15)
                self.assertEqual(sorted(t for g in grupos for t in g), sorted(textos))

    def test_so_os_mais_frequentes_sao_comparados(self):
        with mock.patch.object(semelhanca, "LIMITE_DE_TEXTOS_COMPARADOS", 2):
            self.assertEqual(agrupar_textos(["Compressor grande", "Compresor grande", "Compressor grnde"]), [["Compressor grande", "Compresor grande"], ["Compressor grnde"]])

    def test_lista_vazia_e_um_texto_so(self):
        self.assertEqual(agrupar_textos([]), [])
        self.assertEqual(agrupar_textos(["Suportes"]), [["Suportes"]])

    def test_a_ordem_de_entrada_decide_o_representante(self):
        self.assertEqual(agrupar_textos(["Plateformas metálicas", "Platafoas metálicas"])[0][0], "Plateformas metálicas")


if __name__ == "__main__":
    unittest.main()
