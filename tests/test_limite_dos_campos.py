"""COD-08 da análise do frontend de 16/11/2026: o campo de texto barra a digitação no mesmo limite que o servidor aplica.

Antes, só inscrição, CEP e UF do cliente tinham `maxlength`: um nome de 400 letras era aceito no campo e recusado pelo servidor, com a frase certa, depois de enviar (260 dos 282 campos de texto
das telas montadas não tinham limite). Agora cada campo de texto cujo servidor limita o tamanho (README 9.1: nomes e descrições 120, endereços e motivos 200, observações e textos longos 500,
números e códigos 40, telefone e CNPJ da empresa e unidade de medida 30) leva `maxlength="{{ limite_do_campo('nome-do-campo') }}"`, e o número vem de UMA tabela (`LIMITE_POR_CAMPO`,
em `app/validacao.py`) montada com as mesmas constantes que o servidor usa.

O navegador CORTA em silêncio o texto colado que passa do `maxlength`, e o sistema nunca corta texto sem avisar: por isso o `base.js` mostra um aviso embaixo do campo quando alguém cola mais do que cabe.

O que se trava aqui:
- cada campo de texto dos modelos que está na tabela pede exatamente o limite dele (`limite_do_campo` com o PRÓPRIO nome do campo), e o número da tabela é o que o servidor usa na gravação (conferido
  no código das rotas e provado com pedidos de verdade: um caractere a mais é recusado, o limite exato passa);
- campo de texto novo, com `name`, sem limite na tabela nem justificativa em EXCECOES, falha o teste (é preciso decidir);
- toda tela montada tem o limite certo nos seus campos (conferido pelo teste que abre todas as telas, `tests/ajuda_limites.py`);
- o campo de patrimônio que o script refaz leva o limite junto (mesmo depois de ter sido uma lista de unidades); o aviso do texto colado aparece e some como deve.

Rodar com:
    python -m unittest tests.test_limite_dos_campos
"""
import json
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import validacao
from app.validacao import LIMITE_CODIGO, LIMITE_CONTATO, LIMITE_EMAIL, LIMITE_ENDERECO, LIMITE_MOTIVO, LIMITE_NOME, LIMITE_OBSERVACOES, LIMITE_POR_CAMPO, LIMITE_TELEFONE, limite_do_campo
from tests.ajuda_cliente import dados_do_cliente
from tests.ajuda_limites import campos_com_limite_errado, campos_de_texto
from tests.ajuda_navegador import pagina_minima, precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = sorted((RAIZ / "app" / "templates").glob("*.html"))

# campo de texto com `name`, fora da tabela e sem maxlength, e por quê (o servidor não limita o tamanho dele, ou o campo não grava texto livre)
EXCECOES = {
    "q": "caixa de busca das listas (o servidor só procura; não grava)", "q_pagar": "caixa de busca do Financeiro", "q_receber": "caixa de busca do Financeiro", "busca": "caixa de busca",
    "obra": "filtro da lista de contratos (só procura)", "cpf_cnpj": "o servidor confere os dígitos do documento, não o tamanho do texto", "cnpj_cpf": "o servidor confere os dígitos do documento",
    "nome_usuario": "login (usuários fixos)",
    "pasta": "caminho da cópia de segurança: o servidor confere se a pasta existe", "equipamento": "nome de um equipamento do catálogo, escolhido da lista",
    "valor": "escolha da correção na Fila (equipamento do catálogo, ou o número do contrato, que já tem 40)", "{{ c.nome }}": "campo de filtro montado a partir da definição de cada relatório",
    "inscricao_identidade": "já tinha limite próprio (40)", "cep": "já tem limite próprio (9, com o hífen)", "uf": "já tem limite próprio (2)", "obra_uf": "já tem limite próprio (2)",
}
CONSTANTES = {"LIMITE_NOME": LIMITE_NOME, "LIMITE_ENDERECO": LIMITE_ENDERECO, "LIMITE_OBSERVACOES": LIMITE_OBSERVACOES, "LIMITE_CODIGO": LIMITE_CODIGO, "LIMITE_CONTATO": LIMITE_CONTATO,
              "LIMITE_MOTIVO": LIMITE_MOTIVO, "LIMITE_EMAIL": LIMITE_EMAIL, "LIMITE_TELEFONE": LIMITE_TELEFONE}


class TestATabela(unittest.TestCase):
    def test_a_tabela_usa_as_constantes_do_servidor(self):
        grupos = [
            (LIMITE_NOME, {"nome", "apelido", "razao_social", "nome_fantasia", "categoria", "descricao", "responsavel", "responsavel_recebimento", "quem_pagou", "pessoa", "empresa_nome", "obra_bairro", "obra_cidade"}),
            (LIMITE_ENDERECO, {"endereco", "cidade", "empresa_endereco", "obra_rua"}), (LIMITE_MOTIVO, {"motivo", "motivo_estoque", "excecao_motivo"}),
            (LIMITE_OBSERVACOES, {"observacoes", "problema", "causa", "causa_provavel", "servico_realizado", "pecas_utilizadas", "condicao_equipamentos", "resultado"}),
            (LIMITE_CODIGO, {"numero_contrato", "numero_controle", "novo_numero_controle", "numero_original", "numero_relatorio", "patrimonio", "patrimonio_novo", "patrimonio_retirado"}),
            (LIMITE_CONTATO, {"empresa_telefone", "empresa_cnpj", "unidade"}), (LIMITE_TELEFONE, {"telefone"}), (LIMITE_EMAIL, {"email"}),
        ]
        esperado = {nome: limite for limite, nomes in grupos for nome in nomes}
        self.assertEqual(LIMITE_POR_CAMPO, esperado)
        self.assertEqual({120, 200, 500, 40, 30, 150, 254}, set(LIMITE_POR_CAMPO.values()), "os números do README 9.1")

    def test_campo_que_nao_esta_na_tabela_nao_tem_limite_pedido(self):
        with self.assertRaises(KeyError):
            limite_do_campo("campo_que_nao_existe")
        self.assertEqual(limite_do_campo("descricao"), 120)

    def test_os_modelos_pedem_o_numero_pela_funcao(self):
        env = __import__("app.main", fromlist=["templates"]).templates.env
        self.assertIs(env.globals["limite_do_campo"], limite_do_campo)


class TestOsModelos(unittest.TestCase):
    def test_cada_campo_da_tabela_pede_o_limite_dele_pelo_proprio_nome(self):
        total = 0
        for caminho in MODELOS:
            for c in campos_de_texto(caminho.read_text(encoding="utf-8")):
                if c["nome"] in LIMITE_POR_CAMPO:
                    total += 1
                    self.assertEqual(c["maxlength"], "{{ limite_do_campo('%s') }}" % c["nome"], f"{caminho.name}:{c['linha']} campo {c['nome']}: {c['tag'][:140]}")
        self.assertGreaterEqual(total, 79)

    def test_campo_de_texto_novo_sem_limite_nem_justificativa_falha(self):
        for caminho in MODELOS:
            for c in campos_de_texto(caminho.read_text(encoding="utf-8")):
                if c["nome"] and c["nome"] not in LIMITE_POR_CAMPO and not c["maxlength"]:
                    self.assertIn(c["nome"], EXCECOES, f"{caminho.name}:{c['linha']} o campo de texto \"{c['nome']}\" não tem limite: ponha-o em LIMITE_POR_CAMPO (app/validacao.py) se o servidor limita o "
                                                       f"tamanho, ou justifique em EXCECOES se não limita")

    def test_a_lista_de_excecoes_nao_guarda_campo_que_nao_existe_mais(self):
        usados = {c["nome"] for caminho in MODELOS for c in campos_de_texto(caminho.read_text(encoding="utf-8")) if c["nome"]}
        sobrando = sorted(set(EXCECOES) - usados)
        self.assertEqual(sobrando, [], "tire de EXCECOES o que não existe mais nos modelos")

    def test_nenhum_campo_da_tabela_tem_limite_escrito_a_mao(self):
        for caminho in MODELOS:
            for c in campos_de_texto(caminho.read_text(encoding="utf-8")):
                if c["nome"] in LIMITE_POR_CAMPO:
                    self.assertNotRegex(c["maxlength"] or "", r"^\d+$", f"{caminho.name}:{c['linha']} {c['nome']}: o número vem de limite_do_campo, não escrito à mão")


class TestOServidorUsaOsMesmosNumeros(unittest.TestCase):
    def test_as_rotas_aplicam_a_cada_campo_a_mesma_constante_da_tabela(self):
        """Lê o código: cada (campo, LIMITE_X) que as rotas e os validadores passam para a conferência de tamanho tem de bater com a tabela, quando o campo está nela."""
        achados = {}
        padroes = (r'\(\s*"[^"]*"\s*,\s*([a-z_]+)\s*,\s*(LIMITE_[A-Z_]+)\s*\)',                      # ("A descrição", descricao, LIMITE_NOME)
                   r'validar_tamanho\(\s*([a-z_]+)\s*,\s*"[^"]*"\s*,\s*(LIMITE_[A-Z_]+)\s*\)',        # validar_tamanho(endereco, "O endereço", LIMITE_ENDERECO)
                   r'\(\s*"([a-z_]+)"\s*,\s*"[^"]*"\s*,\s*(LIMITE_[A-Z_]+)\s*\)')                      # ("problema", "O problema", LIMITE_OBSERVACOES)
        for caminho in sorted((RAIZ / "app").rglob("*.py")):
            texto = caminho.read_text(encoding="utf-8")
            for padrao in padroes:
                for campo, constante in re.findall(padrao, texto):
                    achados.setdefault(campo, set()).add(CONSTANTES[constante])
        comparados = 0
        for campo, limites in achados.items():
            if campo in LIMITE_POR_CAMPO:
                comparados += 1
                self.assertEqual(limites, {LIMITE_POR_CAMPO[campo]}, f"o campo {campo}: a tabela diz {LIMITE_POR_CAMPO[campo]} e o servidor aplica {sorted(limites)}")
        self.assertGreaterEqual(comparados, 25, "o teste tem de ter achado os campos nas rotas")


class TestComPedidosDeVerdade(BaseComServidor):
    """Um caractere a mais é recusado pelo servidor com o máximo certo; o limite exato passa da conferência de tamanho."""

    def _recusa(self, r, limite):
        texto = unquote_plus(r.local) + r.msg
        return f"o máximo é {limite}" in texto

    def _confere(self, caminho, campo, limite, base):
        grande = self._pedido("POST", caminho, {**base, campo: "x" * (limite + 1)})
        self.assertTrue(self._recusa(grande, limite), f"{campo}: com {limite + 1} caracteres: {grande.status} {grande.msg[:160]}")
        exato = self._pedido("POST", caminho, {**base, campo: "x" * limite})
        self.assertFalse(self._recusa(exato, limite), f"{campo}: com exatamente {limite} caracteres não pode recusar por tamanho: {exato.msg[:160]}")

    def test_cliente(self):
        for campo, chave in (("nome", "nome"), ("endereco", "endereco"), ("cidade", "cidade"), ("observacoes", "observacoes"), ("apelido", "apelido")):
            with self.subTest(campo=campo):
                self._confere("/clientes/novo", campo, limite_do_campo(chave), dados_do_cliente(f"Cliente do limite {self._n()}"))

    def test_conta_a_receber_e_lancamento_do_caixa(self):
        cliente = self._cliente("Cliente do limite financeiro")
        base = {"cliente_id": cliente, "descricao": "ok", "valor": "10", "vencimento": "2026-12-01", "forma_pagamento": "", "locacao_id": ""}
        self._confere("/financeiro/receber/novo", "descricao", limite_do_campo("descricao"), base)
        caixa = {"tipo": "entrada", "valor": "5", "data": "2026-09-30", "categoria": "Venda", "descricao": "ok"}
        self._confere("/financeiro/movimentacao/novo", "categoria", limite_do_campo("categoria"), caixa)

    def test_dados_da_empresa(self):
        base = {"empresa_nome": "Campinas", "empresa_endereco": "Rua A", "empresa_telefone": "(19) 3500-0000", "empresa_cnpj": "00.000.000/0001-00"}
        for campo in ("empresa_nome", "empresa_endereco", "empresa_telefone", "empresa_cnpj"):
            with self.subTest(campo=campo):
                self._confere("/config/empresa", campo, limite_do_campo(campo), base)

    def test_as_telas_montadas_chegam_com_o_limite(self):
        corpo = self._pedido("GET", "/clientes/novo").corpo
        for nome, esperado in (("nome", 120), ("endereco", 200), ("observacoes", 500)):
            campos = [c for c in campos_de_texto(corpo) if c["nome"] == nome]
            self.assertEqual([c["maxlength"] for c in campos], [str(esperado)], nome)
        self.assertEqual(campos_com_limite_errado(corpo), [])
        self.assertEqual(campos_com_limite_errado(self._pedido("GET", "/config").corpo), [])
        telefone = [c for c in campos_de_texto(self._pedido("GET", "/config").corpo) if c["nome"] == "empresa_telefone"]
        self.assertEqual([c["maxlength"] for c in telefone], ["30"])

    def test_o_leitor_acusa_limite_que_falta_ou_diverge(self):
        self.assertEqual(campos_com_limite_errado('<input type="text" name="descricao" maxlength="120">'), [])
        self.assertEqual(len(campos_com_limite_errado('<input type="text" name="descricao">')), 1)
        self.assertEqual(len(campos_com_limite_errado('<input type="text" name="descricao" maxlength="119">')), 1)
        self.assertEqual(campos_com_limite_errado('<input type="text" name="q"><input type="hidden" name="descricao"><input type="number" name="descricao">'), [])
        self.assertEqual(len(campos_com_limite_errado('<textarea name="observacoes"></textarea>')), 1)


@precisa_de_node
class TestNoNavegador(unittest.TestCase):
    def test_o_campo_de_patrimonio_refeito_leva_o_limite_junto_mesmo_depois_de_ser_lista(self):
        html = pagina_minima('<input id="p" name="patrimonio_novo" class="ln-controle" maxlength="40">')
        r = rodar_na_tela(html, """
          const lista = [{patrimonio: 'B-1', livre: true, motivo: ''}];
          let campo = document.getElementById('p');
          campo = window.montarCampoPatrimonio(campo, lista, '', null, true);                    // vira uma lista de unidades
          const comoLista = {tag: campo.tag, limiteGuardado: campo.dataset.limite, maxlength: campo.getAttribute('maxlength')};
          campo = window.montarCampoPatrimonio(campo, [], 'X-9', null, false);                   // volta a ser um campo de texto
          const deNovoTexto = {tag: campo.tag, maxlength: campo.getAttribute('maxlength'), valor: campo.value};
          campo = window.montarCampoPatrimonio(campo, [], '', null, false);
          return {comoLista, deNovoTexto, aindaTexto: campo.getAttribute('maxlength')};
        """, scripts=["patrimonio.js"], scripts_da_tela=False)
        self.assertEqual(r["comoLista"], {"tag": "select", "limiteGuardado": "40", "maxlength": None})
        self.assertEqual(r["deNovoTexto"], {"tag": "input", "maxlength": "40", "valor": "X-9"})
        self.assertEqual(r["aindaTexto"], "40")

    def test_campo_sem_limite_continua_sem_limite(self):
        html = pagina_minima('<input id="p" name="patrimonio_novo" class="ln-controle">')
        r = rodar_na_tela(html, "const c = window.montarCampoPatrimonio(document.getElementById('p'), [], '', null, false); return {maxlength: c.getAttribute('maxlength')};", scripts=["patrimonio.js"], scripts_da_tela=False)
        self.assertIsNone(r["maxlength"])

    def _colar(self, texto_atual, colado, limite=10, tag="input"):
        campo = f'<input id="c" name="descricao" maxlength="{limite}" value="{texto_atual}">' if tag == "input" else f'<textarea id="c" name="observacoes" maxlength="{limite}">{texto_atual}</textarea>'
        return rodar_na_tela(pagina_minima('<div class="field">' + campo + "</div>"), """
          const campo = document.getElementById('c');
          const colar = (texto) => campo.dispatchEvent(Object.assign(new window.Event('paste', {bubbles: true, cancelable: true}), {clipboardData: {getData: () => texto}}));
          colar(TEXTO);
          const aviso = () => { const a = document.querySelector('.campo-erro'); return a ? {texto: a.textContent, papel: a.getAttribute('role'), depoisDoCampo: campo.nextElementSibling === a} : null; };
          const primeiro = aviso();
          nav.tecla(campo, 'a');
          const depoisDeDigitar = aviso();
          return {primeiro, depoisDeDigitar, quantos: document.querySelectorAll('.campo-erro').length};
        """.replace("TEXTO", json.dumps(colado)), scripts=["base.js"], scripts_da_tela=False)

    def test_texto_colado_que_passa_do_limite_avisa_quantos_ficaram_de_fora(self):
        r = self._colar("abc", "x" * 12)                                                          # 3 + 12 = 15; cabem 10; 5 ficam de fora
        self.assertEqual(r["primeiro"], {"texto": "O texto colado passa do limite deste campo (10 caracteres): 5 caracteres ficaram de fora. Confira se falta alguma coisa.", "papel": "status", "depoisDoCampo": True})
        self.assertIsNone(r["depoisDeDigitar"], "o aviso sai quando a pessoa aperta uma tecla")

    def test_um_caractere_a_mais_fala_no_singular(self):
        r = self._colar("", "x" * 11)
        self.assertIn("1 caractere ficou de fora", r["primeiro"]["texto"])

    def test_texto_colado_que_cabe_nao_avisa(self):
        self.assertIsNone(self._colar("abc", "x" * 7)["primeiro"])                               # 3 + 7 = 10: cabe exato

    def test_o_trecho_selecionado_que_o_colar_troca_nao_conta(self):
        campo = '<input id="c" name="descricao" maxlength="10" value="abcdefghij">'
        r = rodar_na_tela(pagina_minima('<div class="field">' + campo + "</div>"), """
          const campo = document.getElementById('c');
          campo.selectionStart = 0; campo.selectionEnd = 10;                                  // tudo selecionado: colar troca tudo
          campo.dispatchEvent(Object.assign(new window.Event('paste', {bubbles: true}), {clipboardData: {getData: () => 'x'.repeat(10)}}));
          return {avisos: document.querySelectorAll('.campo-erro').length};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(r["avisos"], 0)

    def test_campo_sem_limite_ou_de_outro_tipo_nao_avisa(self):
        html = pagina_minima('<div class="field"><input id="a" name="q"><input id="b" type="number" name="v"></div>')
        r = rodar_na_tela(html, """
          for (const id of ['a', 'b']) document.getElementById(id).dispatchEvent(Object.assign(new window.Event('paste', {bubbles: true}), {clipboardData: {getData: () => 'x'.repeat(5000)}}));
          return {avisos: document.querySelectorAll('.campo-erro').length};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(r["avisos"], 0)

    def test_colar_de_novo_troca_o_aviso_em_vez_de_empilhar(self):
        self.assertEqual(self._colar("", "x" * 15, limite=10)["primeiro"]["texto"].count("caracteres"), 2)
        r = rodar_na_tela(pagina_minima('<div class="field"><textarea id="c" name="observacoes" maxlength="10"></textarea></div>'), """
          const campo = document.getElementById('c');
          const colar = (n) => campo.dispatchEvent(Object.assign(new window.Event('paste', {bubbles: true}), {clipboardData: {getData: () => 'x'.repeat(n)}}));
          colar(15); colar(30);
          const depois = Array.from(document.querySelectorAll('.campo-erro')).map(a => a.textContent);
          colar(5);
          return {depois, final: document.querySelectorAll('.campo-erro').length};
        """, scripts=["base.js"], scripts_da_tela=False)
        self.assertEqual(len(r["depois"]), 1)
        self.assertIn("20 caracteres ficaram de fora", r["depois"][0])
        self.assertEqual(r["final"], 0, "um colar que cabe tira o aviso que ficou")


class TestOReadme(unittest.TestCase):
    def test_o_readme_explica_a_regra(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        trecho = readme.split("**Limite de tamanho nos campos de texto**")[1].split("\n- **")[0]
        for esperado in ("COD-08", "maxlength", "limite_do_campo", "LIMITE_POR_CAMPO", "app/validacao.py", "EXCECOES", "colado", "tests/test_limite_dos_campos.py"):
            self.assertIn(esperado, trecho)
        nove_um = readme.split("### 9.1. Limites dos campos")[1].split("---")[0]
        self.assertIn("o próprio campo para de aceitar", nove_um)


if __name__ == "__main__":
    unittest.main()
