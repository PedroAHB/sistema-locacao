"""Teste do ajuste "campo vazio não vira o texto None" nos formulários de editar cliente, fornecedor e equipamento.

Um valor NULL do banco (CPF/CNPJ, UF, observações... de um cliente da planilha, por exemplo) era impresso pelo
Jinja como o texto "None" dentro do campo. Quem abrisse o cadastro e clicasse em Salvar gravava a palavra "None" no
lugar do campo vazio (no UF, nas observações, no CPF/CNPJ...). Agora o campo fica vazio, como deve ser.

Renderiza as telas de verdade (com uma base mínima no lugar do menu e do rodapé) e confere o HTML que sai: nenhum
campo, nenhuma área de texto e nenhuma opção com o texto "None", e os valores que existem continuam aparecendo.

Roda só sobre templates (importa app.main para ter os mesmos filtros do sistema): sem rota e sem tocar em dados.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest

from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader

def _env():
    """O ambiente de verdade do sistema (com os filtros e funções dele), só que com uma base mínima no lugar do menu e do
    rodapé. ChainableUndefined: o formulário de equipamento também mostra históricos e indicadores que não interessam aqui."""
    from app.main import templates
    base = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    return templates.env.overlay(loader=ChoiceLoader([base, templates.env.loader]), undefined=ChainableUndefined)


class _Zeros:
    """Um indicador qualquer que vale 0 em tudo (o formulário de equipamento mostra custos de manutenção)."""

    def __getattr__(self, nome):
        return 0


def _render(nome, **ctx):
    if nome == "equipamentos_form.html":
        ctx.setdefault("custos_manut", _Zeros())
        ctx.setdefault("aviso_exclusao", "Excluir este equipamento?")      # texto da confirmação do botão Excluir (vem da rota)
    return _env().get_template(nome).render(**ctx)


def _tem_none(html):
    """True se algum campo/área de texto mostra a palavra None (o texto solto da página não conta)."""
    return bool(re.search(r'value="None"|<textarea[^>]*>\s*None\s*</textarea>', html))


CLIENTE_VAZIO = {"id": 7, "nome": "ACME", "tipo_pessoa": "PENDENTE", "cpf_cnpj": None, "endereco": None, "cidade": None,
                 "uf": None, "observacoes": None, "restricao": 0, "ativo": 1}
FORNECEDOR_VAZIO = {"id": 3, "razao_social": "Casa do Cavalete", "nome_fantasia": None, "cnpj_cpf": None, "telefone": None,
                    "email": None, "endereco": None, "categoria": None, "observacoes": None}
EQUIP_VAZIO = {"id": 5, "nome": "Roçadeira", "categoria": None, "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo",
               "unidade": "unidade", "preco_diaria": 0, "preco_semana": 0, "preco_quinzena": 0, "preco_mes": 0, "preco_venda": 0,
               "quantidade_total": None, "valor_aquisicao": None, "status": "disponivel"}


class TestCampoVazioNaoViraNone(unittest.TestCase):
    def test_editar_cliente_com_campos_vazios(self):
        html = _render("clientes_form.html", cliente=CLIENTE_VAZIO)
        self.assertFalse(_tem_none(html), re.findall(r'<[^>]*None[^>]*>', html))
        for campo in ("cpf_cnpj", "endereco", "cidade", "uf"):
            self.assertRegex(html, rf'name="{campo}"[^>]*value=""')
        self.assertRegex(html, r'<textarea id="campo-observacoes" name="observacoes" maxlength="500"></textarea>')

    def test_editar_fornecedor_com_campos_vazios(self):
        html = _render("fornecedores_form.html", fornecedor=FORNECEDOR_VAZIO)
        self.assertFalse(_tem_none(html), re.findall(r'<[^>]*None[^>]*>', html))
        for campo in ("nome_fantasia", "cnpj_cpf", "telefone", "email", "endereco", "categoria"):
            self.assertRegex(html, rf'name="{campo}"[^>]*value=""')
        self.assertRegex(html, r'<textarea id="campo-observacoes" name="observacoes" maxlength="500"></textarea>')

    def test_editar_equipamento_sem_categoria(self):
        html = _render("equipamentos_form.html", equip=EQUIP_VAZIO, unidades=[])
        self.assertFalse(_tem_none(html), re.findall(r'<[^>]*None[^>]*>', html))
        self.assertRegex(html, r'name="categoria"[^>]*value=""')

    def test_cadastro_novo_continua_com_os_campos_vazios(self):
        self.assertFalse(_tem_none(_render("clientes_form.html", cliente=None)))
        self.assertFalse(_tem_none(_render("fornecedores_form.html", fornecedor=None)))

    def test_os_valores_que_existem_continuam_aparecendo(self):
        cliente = dict(CLIENTE_VAZIO, cpf_cnpj="123.456.789-00", endereco="Rua A, 10", cidade="Campinas", uf="SP",
                       observacoes="Paga em dia")
        html = _render("clientes_form.html", cliente=cliente)
        for valor in ("123.456.789-00", "Rua A, 10", "Campinas", "SP", "Paga em dia"):
            self.assertIn(valor, html)
        fornecedor = dict(FORNECEDOR_VAZIO, nome_fantasia="Cavaletes Ltda", telefone="(19) 3241-0000", email="a@b.com.br")
        html = _render("fornecedores_form.html", fornecedor=fornecedor)
        for valor in ("Cavaletes Ltda", "(19) 3241-0000", "a@b.com.br"):
            self.assertIn(valor, html)
        equip = dict(EQUIP_VAZIO, categoria="Cavaletes")
        self.assertIn('value="Cavaletes"', _render("equipamentos_form.html", equip=equip, unidades=[]))

    def test_campo_com_zero_ou_texto_falso_nao_some(self):
        # "0" é um valor de verdade (não é o mesmo que vazio): só None vira campo vazio
        html = _render("clientes_form.html", cliente=dict(CLIENTE_VAZIO, endereco="0"))
        self.assertRegex(html, r'name="endereco"[^>]*value="0"')


if __name__ == "__main__":
    unittest.main()
