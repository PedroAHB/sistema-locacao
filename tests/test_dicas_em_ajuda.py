"""Teste do ajuste "textos explicativos no ícone ? em todo o sistema".

- os textos explicativos que ficavam soltos abaixo de um campo (a "hint") ou abaixo do título de um cartão
  viraram o ícone "?" (componente .ajuda) ao lado do rótulo ou do título, com a explicação numa dica ao passar
  o mouse, focar pelo teclado ou tocar. São 35 textos em 14 telas, todos com o TEXTO EXATO de antes
  (a tabela abaixo foi conferida, palavra por palavra, contra o commit anterior);
- o ícone é gerado por um macro só (app/templates/_ajuda.html), que devolve a mesma estrutura do componente
  que a tela "Novo relatório" já usava;
- ficam visíveis, de propósito, os avisos que carregam um dado ou uma decisão (número de devoluções, o que o
  JavaScript preenche sobre a unidade escolhida) e os que têm um link: dentro de uma dica, o link ficaria
  difícil de clicar;
- a dica abre embaixo do ícone; um pequeno script (base.html) só a empurra para dentro da tela quando o ícone
  está perto da borda (celular, coluna da direita).

Só verifica a estrutura, sem tocar em rota, cálculo ou texto de negócio.

Rodar com:
    python -m unittest discover -s tests
"""
import re
import unittest
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from tests.ajuda_js import com_o_javascript
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

RAIZ = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = RAIZ / "app" / "templates"
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")

# (template, id da dica, texto exato)
TEXTOS = [
    ('calculadora.html', 'ajuda-endereco-obra',
     'Também serve para identificar a obra/local — é por esses campos que o filtro "Obra/local" da lista de contratos busca.'),
    ('calculadora.html', 'ajuda-termino-previsto',
     'Passando do prazo com equipamento ainda com o cliente, o contrato aparece como "Pendente de devolução". Ele só se encerra quando todo o equipamento voltar (o sistema o encerra sozinho). Remessas, devoluções e trocas são lançadas depois, na tela do contrato, em "+ Novo relatório".'),
    ('calculadora.html', 'ajuda-itens-do-contrato',
     'O preço combinado no contrato é mantido nos itens que você não alterar — só itens novos, ou com equipamento ou período trocado, usam o preço do catálogo de hoje. Itens que já estão em relatórios (remessa, devolução, troca) ficam só para leitura (só o número de patrimônio pode ser corrigido): para mudar a quantidade deles, lance um relatório.'),
    ('config.html', 'ajuda-acesso-em-rede',
     'Esse endereço muda se este computador se reconectar à rede (Wi-Fi, por exemplo) — se parar de funcionar para os outros, volte a esta tela e confira se o endereço mudou. O sistema libera sozinho a entrada dos outros computadores da mesma rede (Wi-Fi ou cabo): na primeira vez que for aberto pelo ícone da Área de Trabalho, o Windows pede permissão de administrador — responda <strong>Sim</strong>. Só computadores da mesma rede conseguem entrar. Se você respondeu Não e quer liberar depois, dê duplo clique em <strong>Liberar Acesso em Rede.bat</strong> (pasta Ferramentas).'),
    ('config.html', 'ajuda-exportar-backup',
     '<strong>Exportar Backup</strong> cria uma cópia nova na hora e baixa esse arquivo, que contém tudo o que foi lançado até o clique — leve-o a outro computador (por pendrive, por exemplo) para usar os mesmos dados por lá, sem precisar de rede. O arquivo não leva as senhas de ninguém.'),
    ('config.html', 'ajuda-atividade-do-sistema',
     'Ações sensíveis, com data e quem fez: exclusões, cadastros criados e alterados, contratos marcados como não devolvidos, restrições liberadas, exceções de estoque, correções do Caixa, devolução de dinheiro ao cliente, exportações, backups, entradas no sistema, senhas erradas e trocas de senha.'),
    ('dashboard.html', 'ajuda-pendentes-de-devolucao',
     'O prazo contratado terminou e ainda há equipamento com o cliente. Entram os contratos em que nada voltou ainda (Pendente de devolução) e os que já devolveram só uma parte (Devolvido parcial). A lista completa, com o que falta voltar, está em Documentos → Devoluções vencidas. Esse documento mostra também os contratos marcados como Não devolvido (o equipamento ficou com o cliente e o contrato foi encerrado à mão), que não entram nesta tabela; por isso o total de lá pode ser maior.'),
    ('dashboard.html', 'ajuda-maior-faturamento',
     'Só considera contratos criados no sistema — contratos migrados da planilha nunca tiveram valor monetário registrado.'),
    ('equipamento_unidade_detalhe.html', 'ajuda-leituras-do-horimetro',
     'O horímetro só aumenta: não é possível registrar uma leitura menor que a última.'),
    ('equipamentos_form.html', 'ajuda-status-equipamento',
     'Disponível, parcial, alugado e em manutenção são calculados sozinhos pelos contratos e pelas ordens de serviço.'),
    ('equipamentos_form.html', 'ajuda-valor-aquisicao',
     'Quanto custou comprar o equipamento, só para controle (inventário). Não entra no cálculo da locação.'),
    ('equipamentos_form.html', 'ajuda-unidades-individuais',
     'Cadastro por número de patrimônio, para equipamentos em que vale acompanhar cada unidade (ex.: geradores, motores). Não é obrigatório — sem nenhuma unidade aqui, o equipamento continua controlado só por quantidade total, como hoje.'),
    ('equipamentos_form.html', 'ajuda-historico-manutencao',
     'Tudo o que já aconteceu com este equipamento: ordens de serviço, problemas, reparos, peças, custos, inspeções e leituras de horímetro.'),
    ('financeiro.html', 'ajuda-contrato-da-conta',
     'Para dividir um contrato em mais de uma conta (uma parte agora, o resto depois): o valor sai do que ainda não tem conta.'),
    ('financeiro.html', 'ajuda-lancamento-avulso',
     'Os pagamentos registrados nos relatórios dos contratos já entram na tabela abaixo sozinhos, como entrada, na data do relatório. Aqui só se lança o que não vem de um contrato.'),
    ('financeiro_pagamento.html', 'ajuda-valor-pago',
     'Pode ser só uma parte — o restante continua pendente nesta conta.'),
    ('locacoes_detalhe.html', 'ajuda-renovacoes',
     'Cada renovação soma a cobrança do que o cliente ainda tem do contrato original ao valor do contrato e move o vencimento da conta a receber. Depois da devolução total, vale o valor calculado pelos dias reais.'),
    ('locacoes_relatorio_novo.html', 'ajuda-termino-remessa',
     'Só para controle — a cobrança usa a data real da devolução, não esta data.'),
    ('locacoes_relatorio_novo.html', 'ajuda-equipamento-novo',
     'Equipamento que ainda não faz parte deste contrato. Ele passa a valer no contrato daqui para a frente e é cobrado na devolução, pelos dias em que ficar com o cliente.'),
    ('manutencao_indicadores.html', 'ajuda-mais-problemas',
     'Contagem de manutenções corretivas (problemas que aconteceram).'),
    ('manutencao_indicadores.html', 'ajuda-maior-custo',
     'Soma dos custos lançados nas ordens de serviço.'),
    ('manutencao_indicadores.html', 'ajuda-por-unidade',
     '"Horas entre manutenções" só aparece para unidades com horímetro e pelo menos duas manutenções concluídas.'),
    ('manutencao_os_detalhe.html', 'ajuda-horimetro-conclusao',
     'Em branco = usa a última leitura registrada.'),
    ('manutencao_os_detalhe.html', 'ajuda-concluir-os',
     'Ao concluir, o equipamento é liberado automaticamente para novos contratos.'),
    ('manutencao_os_detalhe.html', 'ajuda-custos-da-manutencao',
     'Peças e serviços comprados de fornecedor: marque "Gerar conta a pagar" — o pagamento é registrado em Financeiro → Contas a pagar, e o custo da manutenção passa a aparecer no caixa.'),
    ('manutencao_os_form.html', 'ajuda-origem-da-os',
     'Fica registrado o caminho Cliente → Contrato → Relatório → Equipamento → Problema → Manutenção → Solução.'),
    ('manutencao_os_form.html', 'ajuda-quantidade-de-pecas',
     'Este equipamento não tem unidades cadastradas — informe quantas peças estão paradas.'),
    ('manutencao_os_form.html', 'ajuda-plano-preventivo',
     'Ao concluir esta OS, o plano volta a contar a partir da nova leitura/data.'),
    ('manutencao_os_form.html', 'ajuda-agendada-para',
     'Manutenção preventiva ou inspeção marcada para uma data futura ainda permite alugar o equipamento até o dia chegar.'),
    ('manutencao_painel.html', 'ajuda-manutencoes-atencao',
     'Planos preventivos já vencidos ou perto do limite (por horímetro, tempo ou data).'),
    ('manutencao_plano_form.html', 'ajuda-unidade-do-plano',
     'Para regras por horas, a unidade precisa ter o controle de horímetro ativado (em Equipamentos → Editar).'),
    ('manutencao_plano_form.html', 'ajuda-intervalo-horas',
     'Só para unidades com controle de horímetro.'),
    ('manutencao_plano_form.html', 'ajuda-intervalo-dias-campo',
     'Conta os dias em que a unidade esteve com clientes, pelos contratos — para quem não tem horímetro.'),
    ('manutencao_plano_form.html', 'ajuda-base-horimetro',
     'Ex.: se o óleo foi trocado com o horímetro em 1.000 h, digite 1000.'),
    ('manutencao_plano_form.html', 'ajuda-base-data',
     'Os meses e os dias em campo passam a contar a partir desta data.'),
]

# os avisos que continuam visíveis na tela (a "hint" original ficou onde estava)
AVISOS_QUE_FICAM = {
    "calculadora.html": ['Este contrato já tem {{ devolucoes_cobradas|plural("devolução lançada", "devoluções lançadas") }}'],
    "manutencao_os_form.html": ['id="hint-unidade"', 'id="hint-quantidade"', 'id="hint-horimetro"', "Vem do cadastro de <a href="],
    "manutencao_os_detalhe.html": ["Esta OS foi lançada com a oficina", "Do cadastro de <a href="],
}


def _ler(nome):
    return (TEMPLATES_DIR / nome).read_text(encoding="utf-8").replace("\r\n", "\n")


def _norm(s):
    return " ".join(s.split())


CALL = re.compile(r'\{% call ajuda\("([^"]+)", "([^"]*)"\) %\}(.*?)\{% endcall %\}', re.S)


class TestTextosMovidos(unittest.TestCase):
    def test_cada_texto_esta_numa_dica_com_o_id_certo_e_so_uma_vez(self):
        for nome, id_, texto in TEXTOS:
            chamadas = {i: _norm(t) for i, _titulo, t in CALL.findall(_ler(nome))}
            self.assertIn(id_, chamadas, f"{nome}: falta a dica {id_}")
            self.assertEqual(chamadas[id_], texto, f"{nome}: o texto de {id_} mudou")
            self.assertEqual(_norm(_ler(nome)).count(texto), 1, f"{nome}: o texto de {id_} aparece mais de uma vez")

    def test_ids_das_dicas_sao_unicos_na_pagina(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            ids = re.findall(r'\{% call ajuda\("([^"]+)"', arquivo.read_text(encoding="utf-8"))
            self.assertEqual(len(ids), len(set(ids)), f"{arquivo.name}: id repetido {ids}")

    def test_ids_nao_colidem_com_os_da_dica_literal_da_mesma_tela(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            html = arquivo.read_text(encoding="utf-8")
            usados = re.findall(r'\{% call ajuda\("([^"]+)"', html)
            literais = re.findall(r'<span class="ajuda-texto"[^>]*id="([^"]+)"', html)
            self.assertEqual(set(usados) & set(literais), set(), arquivo.name)

    def test_todo_template_que_usa_o_macro_o_importa(self):
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            if arquivo.name == "_ajuda.html":
                continue
            html = arquivo.read_text(encoding="utf-8")
            if "{% call ajuda(" in html:
                self.assertIn('{% from "_ajuda.html" import ajuda %}', html, arquivo.name)

    def test_sao_35_textos_em_14_telas(self):
        self.assertEqual(len(TEXTOS), 35)
        self.assertEqual(len({nome for nome, _i, _t in TEXTOS}), 14)


class TestNenhumaHintSoltaAlemDasQueFicam(unittest.TestCase):
    def test_so_restam_as_hints_da_lista(self):
        restantes = {}
        for arquivo in TEMPLATES_DIR.glob("*.html"):
            linhas = [l for l in arquivo.read_text(encoding="utf-8").splitlines() if '<div class="hint"' in l]
            if linhas:
                restantes[arquivo.name] = linhas
        self.assertEqual(sorted(restantes), sorted(AVISOS_QUE_FICAM), "hint solta em tela fora da lista")
        for nome, linhas in restantes.items():
            trechos = AVISOS_QUE_FICAM[nome]
            self.assertEqual(len(linhas), len(trechos), f"{nome}: número de hints diferente do esperado")
            for trecho in trechos:
                self.assertTrue(any(trecho in l for l in linhas), f"{nome}: falta a hint com {trecho!r}")


class TestMacro(unittest.TestCase):
    def setUp(self):
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)

    def _render(self, fonte):
        return self.env.from_string('{% from "_ajuda.html" import ajuda %}' + fonte).render()

    def test_estrutura_igual_a_do_componente_da_tela_novo_relatorio(self):
        html = self._render('{% call ajuda("ajuda-x", "Campo X") %}Explicação.{% endcall %}')
        self.assertEqual(
            html.strip(),
            '<span class="ajuda" tabindex="0" role="img" aria-label="Ajuda sobre Campo X" aria-describedby="ajuda-x">'
            '<span class="ajuda-icone" aria-hidden="true">?</span>'
            '<span class="ajuda-texto" role="tooltip" id="ajuda-x">Explicação.</span></span>',
        )

    def test_texto_com_html_do_conteudo_e_preservado(self):
        html = self._render('{% call ajuda("ajuda-y", "Y") %}Use <strong>"Permitir acesso"</strong>.{% endcall %}')
        self.assertIn('Use <strong>"Permitir acesso"</strong>.', html)

    def test_titulo_com_aspas_nao_quebra_o_atributo(self):
        html = self._render('{% call ajuda("ajuda-z", \'Ele disse "oi"\') %}t{% endcall %}')
        self.assertIn('aria-label="Ajuda sobre Ele disse &#34;oi&#34;"', html)


class TestTelasCompilam(unittest.TestCase):
    def test_todos_os_templates_alterados_compilam(self):
        from app.main import templates  # o ambiente real, com os filtros do sistema

        for nome in sorted({nome for nome, _i, _t in TEXTOS}):
            templates.env.get_template(nome)


class TestScriptEEstilo(unittest.TestCase):
    def test_script_que_encaixa_a_dica_na_tela(self):
        base = com_o_javascript(_ler("base.html"))
        self.assertIn(".ajuda-texto", base)
        self.assertIn("document.addEventListener('mouseover'", base)
        self.assertIn("document.addEventListener('focusin'", base)
        self.assertIn("clientWidth", base)

    def test_dica_abre_embaixo_do_icone_e_nao_no_cartao(self):
        self.assertNotIn(":has(.ajuda)", CSS)
        texto = re.search(r"\.ajuda-texto\{([^}]*)\}", CSS, re.S).group(1).replace(" ", "").replace("\n", "")
        self.assertIn("left:0", texto)
        self.assertIn("top:calc(100%+8px)", texto)

    def test_rotulo_e_titulo_com_ajuda(self):
        self.assertIn(".rotulo-com-ajuda{display:flex; align-items:center;}", CSS)
        self.assertIn(".titulo-com-ajuda{display:flex; align-items:center; margin-bottom:var(--sp-3);}", CSS)


if __name__ == "__main__":
    unittest.main()
