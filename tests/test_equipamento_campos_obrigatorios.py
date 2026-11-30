"""Testes dos campos obrigatórios do cadastro de equipamento (pedido do dono em 12/10/2026): a categoria, o tipo de precificação (a escolher, sem vir
pré-selecionado) e os QUATRO preços de locação (diária, semana, quinzena e mês, todos maiores que zero). Antes bastava um preço, a categoria podia ficar em
branco e o tipo vinha como "Pacote fechado por período".

O acessório (preço único) não tem tipo de precificação nem os quatro preços: nele o que é obrigatório é a categoria e o preço dele (que já era).

Sobe o sistema inteiro com um banco temporário e confere as duas pontas: o formulário (campos com `required`, sem o 0 de enfeite) e a gravação (o servidor
recusa mesmo que o navegador deixe passar). Nunca toca o banco real.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
LOCACAO = {"tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade", "preco_diaria": "10", "preco_semana": "50", "preco_quinzena": "90",
           "preco_mes": "150", "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}
ACESSORIO = {"tipo_negocio": "venda", "tipo_precificacao": "", "unidade": "unidade", "preco_diaria": "", "preco_semana": "", "preco_quinzena": "", "preco_mes": "",
             "preco_venda": "25", "quantidade_total": "", "valor_aquisicao": ""}
PRECOS = ("campo-preco-diaria", "campo-preco-semana", "campo-preco-quinzena", "campo-preco-mes")


def _campo(corpo, id_, tag="input"):
    achado = re.search(rf'<{tag} [^>]*id="{id_}"[^>]*>', corpo)
    assert achado, f"não achei o campo {id_}"
    return achado.group(0)


def _exige(campo):
    return re.search(r"\brequired\b", campo) is not None


class TestGravacao(BaseComServidor):
    def _novo(self, nome, **dados):
        return self._pedido("POST", "/equipamentos/novo", {"nome": f"{nome} {self._n()}", "categoria": "Teste", **dados})

    def _id(self, nome_prefixo):
        return self._um("SELECT id FROM equipamentos WHERE nome LIKE ? ORDER BY id DESC LIMIT 1", nome_prefixo + "%")

    def _dados_de_edicao(self, equip, **extra):
        nome, categoria, tipo, unidade = self._sql("SELECT nome, categoria, tipo_precificacao, unidade FROM equipamentos WHERE id=?", equip)[0]
        return {"nome": nome, "categoria": categoria, "status": "disponivel", "tipo_precificacao": tipo or "pacote_periodo", "unidade": unidade, "preco_diaria": "10",
                "preco_semana": "50", "preco_quinzena": "90", "preco_mes": "150", "preco_venda": "", "quantidade_total": "", "valor_aquisicao": "", "observacoes": "",
                "versao": "", **extra}

    # ---------------------------------------------------------------- categoria
    def test_cadastro_sem_categoria_e_recusado(self):
        for vazio in ("", "   "):
            nome = f"SemCat {self._n()}"
            r = self._pedido("POST", "/equipamentos/novo", {**LOCACAO, "nome": nome, "categoria": vazio})
            self.assertEqual(r.tipo, "danger", repr(vazio))
            self.assertIn("Informe a categoria do equipamento", r.msg)
            self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome=?", nome), 0)

    def test_acessorio_tambem_exige_categoria(self):
        r = self._pedido("POST", "/equipamentos/novo", {**ACESSORIO, "nome": f"BrocaSemCat {self._n()}", "categoria": ""})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Informe a categoria", r.msg)

    def test_edicao_sem_categoria_e_recusada_e_nada_muda(self):
        self._novo("EditaCat", **LOCACAO)
        equip = self._id("EditaCat")
        r = self._pedido("POST", f"/equipamentos/{equip}/editar", self._dados_de_edicao(equip, categoria=""))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Informe a categoria do equipamento", r.msg)
        self.assertEqual(self._um("SELECT categoria FROM equipamentos WHERE id=?", equip), "Teste")

    # ---------------------------------------------------------------- tipo de precificação
    def test_locacao_sem_tipo_de_precificacao_e_recusada(self):
        for tipo in ("", None):
            dados = {**LOCACAO, "nome": f"SemTipo {self._n()}", "categoria": "Teste"}
            if tipo is None:
                del dados["tipo_precificacao"]                      # o campo nem chega
            else:
                dados["tipo_precificacao"] = tipo
            r = self._pedido("POST", "/equipamentos/novo", dados)
            self.assertEqual(r.tipo, "danger", repr(tipo))
            self.assertIn("Escolha como o equipamento é cobrado", r.msg)
            self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome=?", dados["nome"]), 0)

    def test_os_dois_tipos_de_precificacao_continuam_validos(self):
        for tipo in ("pacote_periodo", "por_peca_dia"):
            r = self._novo(f"Tipo {tipo}", **{**LOCACAO, "tipo_precificacao": tipo})
            self.assertIn(r.tipo, ("success", "warning"), r.msg)
            self.assertEqual(self._um("SELECT tipo_precificacao FROM equipamentos WHERE id=?", self._id(f"Tipo {tipo}")), tipo)

    def test_edicao_de_locacao_sem_tipo_e_recusada(self):
        self._novo("EditaTipo", **LOCACAO)
        equip = self._id("EditaTipo")
        r = self._pedido("POST", f"/equipamentos/{equip}/editar", self._dados_de_edicao(equip, tipo_precificacao=""))
        self.assertEqual(r.tipo, "danger")
        self.assertIn("Escolha como o equipamento é cobrado", r.msg)

    # ---------------------------------------------------------------- acessório: nada de tipo nem dos quatro preços
    def test_acessorio_nao_precisa_de_tipo_nem_dos_precos_de_locacao(self):
        r = self._novo("Broca", **ACESSORIO)
        self.assertEqual((r.tipo, r.msg), ("success", "Equipamento cadastrado."))
        equip = self._id("Broca")
        self.assertEqual(self._sql("SELECT tipo_negocio, preco_venda FROM equipamentos WHERE id=?", equip)[0], ("venda", 25.0))
        # e a edição dele também salva (os campos de locação chegam em branco)
        r = self._pedido("POST", f"/equipamentos/{equip}/editar", self._dados_de_edicao(equip, tipo_precificacao="", preco_diaria="", preco_semana="", preco_quinzena="", preco_mes="",
                                                                                          preco_venda="30"))
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT preco_venda FROM equipamentos WHERE id=?", equip), 30.0)

    def test_acessorio_continua_exigindo_o_preco_dele(self):
        r = self._novo("BrocaSemPreco", **{**ACESSORIO, "preco_venda": ""})
        self.assertEqual(r.tipo, "danger")
        self.assertIn("preço do acessório", r.msg)

    # ---------------------------------------------------------------- os quatro preços
    def test_cada_preco_de_locacao_precisa_ser_preenchido_e_o_zero_so_vale_nos_quatro(self):
        for campo, quem in (("preco_diaria", "diária"), ("preco_semana", "semana"), ("preco_quinzena", "quinzena"), ("preco_mes", "mês")):
            for vazio, frase in (("", f"Falta: {quem}."), ("0", f"Está em 0: {quem}."), ("0,00", f"Está em 0: {quem}.")):
                nome = f"SemPreco {quem} {self._n()}"
                r = self._pedido("POST", "/equipamentos/novo", {**LOCACAO, "nome": nome, "categoria": "Teste", campo: vazio})
                self.assertEqual(r.tipo, "danger", (campo, vazio))
                self.assertIn(frase, r.msg)
                self.assertEqual(self._um("SELECT COUNT(*) FROM equipamentos WHERE nome=?", nome), 0)

    def test_equipamento_que_ja_tem_os_quatro_precos_edita_normalmente(self):
        self._novo("EditaOk", **LOCACAO)
        equip = self._id("EditaOk")
        r = self._pedido("POST", f"/equipamentos/{equip}/editar", self._dados_de_edicao(equip, preco_mes="160"))
        self.assertIn(r.tipo, ("success", "warning"), r.msg)
        self.assertEqual(self._um("SELECT preco_mes FROM equipamentos WHERE id=?", equip), 160.0)


class TestFormulario(BaseComServidor):
    def test_formulario_novo_marca_os_campos_como_obrigatorios(self):
        corpo = self._pedido("GET", "/equipamentos/novo").corpo
        self.assertTrue(_exige(_campo(corpo, "campo-categoria")))
        select = _campo(corpo, "sel-tipo-precificacao", "select")
        self.assertTrue(_exige(select))
        # o tipo não vem escolhido: a primeira opção é o "Escolha..." (sem valor), selecionada e que não dá para escolher de novo
        self.assertRegex(corpo, r'<option value="" selected disabled>Escolha como cobrar\.\.\.</option>')
        for id_ in PRECOS:
            campo = _campo(corpo, id_)
            self.assertTrue(_exige(campo), id_)
            self.assertIn('min="0"', campo)                        # 0 vale (os quatro em 0 são cortesia)
            self.assertIn('value=""', campo)                       # sem o 0 de enfeite
        self.assertFalse(_exige(_campo(corpo, "campo-preco-venda")))      # o preço do acessório só é exigido quando o tipo é Acessório (o script liga)
        self.assertEqual(corpo.count('<span class="req">obrigatório</span>'), 1 + 1 + 1 + 4 + 1)      # nome, categoria, tipo, 4 preços de locação, preço do acessório

    def test_formulario_de_edicao_de_locacao_traz_os_valores_e_exige(self):
        self._pedido("POST", "/equipamentos/novo", {**LOCACAO, "nome": f"FormLoc {self._n()}", "categoria": "Teste", "tipo_precificacao": "por_peca_dia"})
        equip = self._um("SELECT id FROM equipamentos WHERE nome LIKE 'FormLoc%' ORDER BY id DESC LIMIT 1")
        corpo = self._pedido("GET", f"/equipamentos/{equip}/editar").corpo
        self.assertTrue(_exige(_campo(corpo, "campo-categoria")))
        self.assertTrue(_exige(_campo(corpo, "sel-tipo-precificacao", "select")))
        self.assertNotIn("Escolha como cobrar...", corpo)          # na edição o tipo já está escolhido
        self.assertRegex(corpo, r'<option value="por_peca_dia" selected>')
        for id_, valor in zip(PRECOS, ("10.0", "50.0", "90.0", "150.0")):
            campo = _campo(corpo, id_)
            self.assertTrue(_exige(campo), id_)
            self.assertIn(f'value="{valor}"', campo)

    def test_formulario_de_edicao_de_acessorio_exige_so_o_preco_dele(self):
        self._pedido("POST", "/equipamentos/novo", {**LOCACAO, "tipo_negocio": "venda", "preco_venda": "25", "nome": f"FormAcess {self._n()}", "categoria": "Teste"})
        equip = self._um("SELECT id FROM equipamentos WHERE nome LIKE 'FormAcess%' ORDER BY id DESC LIMIT 1")
        corpo = self._pedido("GET", f"/equipamentos/{equip}/editar").corpo
        self.assertTrue(_exige(_campo(corpo, "campo-preco-venda")))
        self.assertFalse(_exige(_campo(corpo, "sel-tipo-precificacao", "select")))      # oculto: não pode travar o envio
        for id_ in PRECOS:
            self.assertFalse(_exige(_campo(corpo, id_)), id_)

    def test_o_script_do_tipo_liga_e_desliga_a_exigencia(self):
        # o que está oculto não pode ser obrigatório (o navegador não deixaria enviar): o script troca o `required` junto com a visibilidade
        js = (RAIZ / "app" / "static" / "js" / "equipamentos-form-tipo.js").read_text(encoding="utf-8")
        self.assertIn("campo.required = !ehVenda", js)
        self.assertIn("campoPrecoVenda.required = ehVenda", js)
        self.assertIn("#bloco-preco-locacao input, #sel-tipo-precificacao", js)


if __name__ == "__main__":
    unittest.main()
