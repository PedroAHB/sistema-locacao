"""Testes: preços do equipamento (cadastro e edição).

- equipamento de locação com os 4 preços zerados (ou em branco) é RECUSADO: sem isso ele entrava na Calculadora cobrando R$ 0,00;
- acessório (item de preço único) sem preço, ou com preço zero, é RECUSADO;
- preços fora da ordem esperada do jeito de cobrar só AVISAM (o equipamento é salvo): pacote fechado com semana mais barata que a diária; taxa por peça e por dia
  que sobe da diária para o mês. Preço zerado (período que não se oferece) fica de fora da conta;
- o aviso se soma ao de "equipamento repetido".

Rodar com:
    python -m unittest tests.test_precos_do_equipamento
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validacao import aviso_da_ordem_dos_precos, validar_precos_do_equipamento
from tests.ajuda_servidor import BaseComServidor


class TestRegras(unittest.TestCase):
    def test_locacao_precisa_dos_quatro_precos_ou_os_quatro_em_zero(self):
        self.assertIsNotNone(validar_precos_do_equipamento("locacao", None, None, None, None, 99))
        for precos in ((10, None, 30, 40), (None, 2, 3, 4), (1, 2, "", 4), (0, 0, 0, None)):          # em branco não vale, nem junto com zeros
            self.assertIsNotNone(validar_precos_do_equipamento("locacao", *precos, None), precos)
        for precos in ((10, 0, 0, 0), (0, 0, 0, 5), (1, 2, 3, 0), (0, 2, 3, 4)):                       # misturar 0 com preço: um período de graça por engano
            self.assertIsNotNone(validar_precos_do_equipamento("locacao", *precos, None), precos)
        self.assertIsNone(validar_precos_do_equipamento("locacao", 1, 2, 3, 4, None))
        self.assertIsNone(validar_precos_do_equipamento("locacao", 0.01, 0.01, 0.01, 0.01, None))

    def test_os_quatro_em_zero_e_um_equipamento_em_cortesia(self):
        self.assertIsNone(validar_precos_do_equipamento("locacao", 0, 0, 0, 0, None))
        self.assertIsNone(validar_precos_do_equipamento("locacao", 0.0, 0.0, 0.0, 0.0, None))

    def test_a_mensagem_diz_quais_precos_faltam_ou_estao_em_zero(self):
        self.assertIn("Falta: semana e mês.", validar_precos_do_equipamento("locacao", 10, None, 30, None, None))
        self.assertIn("Falta: diária, semana, quinzena e mês.", validar_precos_do_equipamento("locacao", None, None, None, None, None))
        self.assertIn("Está em 0: mês.", validar_precos_do_equipamento("locacao", 1, 2, 3, 0, None))
        self.assertIn("Está em 0: diária, semana e quinzena.", validar_precos_do_equipamento("locacao", 0, 0, 0, 5, None))
        self.assertIn("quatro preços de locação", validar_precos_do_equipamento("locacao", 1, 2, 3, 0, None))
        self.assertIn("cortesia", validar_precos_do_equipamento("locacao", 1, 2, 3, 0, None))

    def test_acessorio_precisa_de_preco_maior_que_zero(self):
        for preco in (None, 0, 0.0):
            self.assertIn("preço do acessório", validar_precos_do_equipamento("venda", 0, 0, 0, 0, preco))
        self.assertIsNone(validar_precos_do_equipamento("venda", 0, 0, 0, 0, 25.0))

    def test_ordem_do_pacote_fechado(self):
        self.assertIsNone(aviso_da_ordem_dos_precos("pacote_periodo", 130, 270, 340, 430))
        self.assertIsNone(aviso_da_ordem_dos_precos("pacote_periodo", 100, 100, 100, 100), "iguais não são engano")
        self.assertIn("semana menor que diária", aviso_da_ordem_dos_precos("pacote_periodo", 300, 270, 350, 430))
        self.assertIn("mês menor que quinzena", aviso_da_ordem_dos_precos("pacote_periodo", 100, 200, 400, 300))

    def test_ordem_da_taxa_por_peca_e_dia(self):
        self.assertIsNone(aviso_da_ordem_dos_precos("por_peca_dia", 5.5, 2.0, 1.00, 0.62))
        self.assertIn("semana maior que diária", aviso_da_ordem_dos_precos("por_peca_dia", 1.0, 1.8, 0.9, 0.7))

    def test_periodo_nao_oferecido_fica_de_fora_da_conta(self):
        self.assertIsNone(aviso_da_ordem_dos_precos("pacote_periodo", 100, 0, 0, 400))
        self.assertIsNone(aviso_da_ordem_dos_precos("pacote_periodo", 0, 0, 0, 0))
        self.assertIn("mês menor que diária", aviso_da_ordem_dos_precos("pacote_periodo", 500, 0, 0, 400))


def _form(nome, **extra):
    dados = {"nome": nome, "categoria": "Teste", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade",
             "preco_diaria": "100", "preco_semana": "270", "preco_quinzena": "350", "preco_mes": "430", "preco_venda": "0"}
    dados.update(extra)
    return dados


class TestTelas(BaseComServidor):
    def test_cadastro_com_os_quatro_precos_em_zero_e_cortesia(self):
        r = self._pedido("POST", "/equipamentos/novo", _form("Zerado", preco_diaria="0", preco_semana="0", preco_quinzena="0", preco_mes="0"))
        self.assertEqual((r.msg, r.tipo), ("Equipamento cadastrado.", "success"))
        self.assertEqual(self._sql("SELECT preco_diaria, preco_semana, preco_quinzena, preco_mes FROM equipamentos WHERE nome='Zerado'")[0], (0.0, 0.0, 0.0, 0.0))

    def test_cadastro_com_os_quatro_em_branco_e_recusado(self):
        r = self._pedido("POST", "/equipamentos/novo", _form("Em Branco", preco_diaria="", preco_semana="", preco_quinzena="", preco_mes=""))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Falta: diária, semana, quinzena e mês.", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome='Em Branco'"), 0)

    def test_cadastro_com_um_preco_faltando_ou_zerado_sozinho_e_recusado(self):
        for campo, quem in (("preco_diaria", "diária"), ("preco_semana", "semana"), ("preco_quinzena", "quinzena"), ("preco_mes", "mês")):
            for vazio, frase in (("", f"Falta: {quem}."), ("0", f"Está em 0: {quem}.")):
                nome = f"Sem {quem} {vazio or 'branco'}"
                r = self._pedido("POST", "/equipamentos/novo", _form(nome, **{campo: vazio}))
                self.assertEqual(r.tipo, "danger", (campo, vazio))
                self.assertIn(frase, r.msg)
                self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome=?", nome), 0)

    def test_cadastro_com_os_quatro_precos_passa(self):
        r = self._pedido("POST", "/equipamentos/novo", _form("Com Os Quatro"))
        self.assertEqual((r.msg, r.tipo), ("Equipamento cadastrado.", "success"))

    def test_cadastro_de_acessorio_sem_preco_e_recusado(self):
        r = self._pedido("POST", "/equipamentos/novo", _form("Broca Sem Preco", tipo_negocio="venda", preco_venda="0"))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("preço do acessório", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome='Broca Sem Preco'"), 0)
        r = self._pedido("POST", "/equipamentos/novo", _form("Broca Com Preco", tipo_negocio="venda", preco_venda="25,50"))
        self.assertEqual((r.msg, r.tipo), ("Equipamento cadastrado.", "success"))
        self.assertEqual(self._um("SELECT preco_venda FROM equipamentos WHERE nome='Broca Com Preco'"), 25.5)

    def test_ordem_estranha_salva_e_avisa(self):
        r = self._pedido("POST", "/equipamentos/novo", _form("Ordem Estranha", preco_diaria="300", preco_semana="250"))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Equipamento cadastrado.", r.msg)
        self.assertIn("não seguem a ordem esperada", r.msg)
        self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome='Ordem Estranha'"), 1)

    def test_aviso_da_ordem_se_soma_ao_de_nome_repetido(self):
        self._pedido("POST", "/equipamentos/novo", _form("Nome Repetido"))
        r = self._pedido("POST", "/equipamentos/novo", _form("Nome Repetido", preco_diaria="300", preco_semana="250"))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("já existe um equipamento ativo chamado", r.msg)
        self.assertIn("não seguem a ordem esperada", r.msg)

    def test_edicao_recusa_zerar_tudo_e_avisa_a_ordem(self):
        self._pedido("POST", "/equipamentos/novo", _form("Para Editar"))
        eid = self._um("SELECT id FROM equipamentos WHERE nome='Para Editar'")
        base = {"nome": "Para Editar", "categoria": "Teste", "status": "disponivel", "tipo_precificacao": "pacote_periodo", "unidade": "unidade",
                "preco_diaria": "100", "preco_semana": "270", "preco_quinzena": "350", "preco_mes": "430", "preco_venda": ""}
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", dict(base, preco_mes="0"))                       # um só zerado recusa (os quatro em 0 seriam cortesia)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Está em 0: mês.", r.msg)
        self.assertEqual(self._um("SELECT preco_mes FROM equipamentos WHERE id=?", eid), 430, "nada foi gravado")
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", dict(base, preco_mes=""))                        # em branco também
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Falta: mês.", r.msg)
        self.assertEqual(self._um("SELECT preco_mes FROM equipamentos WHERE id=?", eid), 430, "nada foi gravado")
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", dict(base, preco_mes="200"))
        self.assertEqual(r.tipo, "warning")
        self.assertIn("Equipamento atualizado.", r.msg)
        self.assertIn("mês menor que quinzena", r.msg)
        self.assertEqual(self._um("SELECT preco_mes FROM equipamentos WHERE id=?", eid), 200, "salvou mesmo assim")
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", base)
        self.assertEqual((r.msg, r.tipo), ("Equipamento atualizado.", "success"))
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", dict(base, preco_diaria="0", preco_semana="0", preco_quinzena="0", preco_mes="0"))      # vira cortesia
        self.assertEqual((r.msg, r.tipo), ("Equipamento atualizado.", "success"))
        self.assertEqual(self._sql("SELECT preco_diaria, preco_mes FROM equipamentos WHERE id=?", eid)[0], (0.0, 0.0))

    def test_edicao_de_acessorio_nao_aceita_tirar_o_preco(self):
        self._pedido("POST", "/equipamentos/novo", _form("Acessorio A", tipo_negocio="venda", preco_venda="40"))
        eid = self._um("SELECT id FROM equipamentos WHERE nome='Acessorio A'")
        base = {"nome": "Acessorio A", "categoria": "Teste", "status": "disponivel", "tipo_precificacao": "pacote_periodo", "unidade": "unidade",
                "preco_diaria": "0", "preco_semana": "0", "preco_quinzena": "0", "preco_mes": "0", "preco_venda": "0"}
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", base)
        self.assertEqual(r.tipo, "danger")
        self.assertEqual(self._um("SELECT preco_venda FROM equipamentos WHERE id=?", eid), 40)
        r = self._pedido("POST", f"/equipamentos/{eid}/editar", dict(base, preco_venda="45"))
        self.assertEqual((r.msg, r.tipo), ("Equipamento atualizado.", "success"))
        self.assertEqual(self._um("SELECT preco_venda FROM equipamentos WHERE id=?", eid), 45)


if __name__ == "__main__":
    unittest.main()
