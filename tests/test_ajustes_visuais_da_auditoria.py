"""Testes dos ajustes da auditoria visual de 12/10/2026 (390, 768 e 1440 px, tema claro e escuro, só com o teclado).

Decisões do dono:
- Contraste: a borda dos campos (input, select, textarea) tem 3:1 ou mais contra o cartão, o fundo e os cinzas dos dois temas; o texto de exemplo (placeholder) tem 4,5:1 ou mais,
  inclusive sobre o fundo rosado do campo com erro. O cinza claro (botão de abrir algo novo e selo do menu) leva texto azul-marinho (dono, 13/10).
- Texto cortado: o selo de restrição do cliente quebra em linhas (a página não rola de lado a 390 px); os rótulos dos 12 meses do gráfico ficam na vertical no celular; na
  ficha do contrato os cartões Itens e Status empilham em tela de até 1650 px, para os valores e os totais não ficarem atrás da rolagem do cartão.
- Teclado: link "Pular para o conteúdo" como primeiro item da tela; Esc fecha o menu do celular e a dica do "?"; todo campo de formulário tem nome (rótulo ligado por for/id,
  aria-label, ou o único campo do .field com um <label>, que o base.js liga ao abrir a tela).
- Tabelas e valores: tabela de menos de 5 colunas não tem o piso de 560px; o valor em R$ das listas não quebra em duas linhas.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_ajustes_visuais_da_auditoria
"""
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
CSS = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
BASE_JS = (RAIZ / "app" / "static" / "js" / "base.js").read_text(encoding="utf-8")
CSS_SEM_ESPACO = re.sub(r"\s+", " ", CSS)


def _bloco(seletor):
    """O texto de dentro das chaves da primeira regra que começa em `seletor` (sem regras aninhadas)."""
    i = CSS.index(seletor + "{")
    j = CSS.index("}", i)
    return CSS[i + len(seletor) + 1:j]


def _tokens(bloco):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+);", bloco)}


CLARO = _tokens(_bloco(":root"))
ESCURO = {**CLARO, **_tokens(_bloco(':root[data-theme="dark"]'))}


def _rgb(cor):
    cor = cor.strip().lstrip("#")
    return tuple(int(cor[i:i + 2], 16) for i in (0, 2, 4))


def _luminancia(cor):
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(cor)
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def razao(a, b):
    la, lb = _luminancia(a), _luminancia(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _cor(tokens, nome):
    valor = tokens[nome]
    while valor.startswith("var("):
        valor = tokens[valor[4:-1].strip()]
    return valor


class TestContrasteDosTokens(unittest.TestCase):
    def test_borda_do_campo_tem_3_para_1_nos_dois_temas(self):
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            borda = _cor(tokens, "--border-campo")
            for fundo in ("--surface", "--bg", "--surface-2"):
                self.assertGreaterEqual(razao(borda, _cor(tokens, fundo)), 3.0, f"{tema}: borda do campo sobre {fundo}")

    def test_placeholder_tem_4_5_para_1_sobre_o_campo_e_sobre_o_campo_com_erro(self):
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            ph = _cor(tokens, "--placeholder")
            for fundo in ("--surface", "--bad-bg"):
                self.assertGreaterEqual(razao(ph, _cor(tokens, fundo)), 4.5, f"{tema}: placeholder sobre {fundo}")

    def test_o_texto_da_lista_vazia_tem_4_5_para_1_nos_dois_temas(self):
        """ACE-03 da análise do frontend de 16/11/2026: "Nenhum equipamento encontrado." (.empty-state) saía em --text-faint, 3,43:1 sobre o fundo do tema claro (o único texto abaixo dos 4,5:1 entre
        74.299 medidos). O dono escolheu (19/11/2026) o cinza das outras listas vazias (.table-empty): --text-muted, 6,7:1 no claro e 8,7:1 no escuro."""
        regra = _bloco(".empty-state")
        cor = re.search(r"(?<![\w-])color:\s*var\((--[\w-]+)\)", regra).group(1)
        self.assertEqual(cor, "--text-muted")
        self.assertEqual(re.search(r"(?<![\w-])color:\s*var\((--[\w-]+)\)", _bloco(".table-empty")).group(1), cor)          # o mesmo cinza das outras listas vazias
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            for fundo in ("--bg", "--surface"):
                self.assertGreaterEqual(razao(_cor(tokens, cor), _cor(tokens, fundo)), 4.5, f"{tema}: texto da lista vazia sobre {fundo}")

    def test_so_a_setinha_decorativa_usa_o_cinza_apagado(self):
        """--text-faint (3,43:1 no tema claro) só pode colorir a setinha entre as etapas da ordem de serviço (uma figura: 3:1 basta). Texto de verdade usa --text-muted (4,5:1 ou mais)."""
        sem_comentarios = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
        usam = [seletor.strip() for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", sem_comentarios) if "var(--text-faint)" in corpo]
        # (visual de 14/12/2026) além da setinha, os ícones do menu, a lupa da busca e o ícone dos cartões de Documentos: também são figuras (3:1 basta); texto nenhum
        self.assertEqual(sorted(usam), sorted([".sidebar-busca-icon", ".nav-icon", ".card-icone", ".os-seta"]))
        for tema, tokens in (("claro", CLARO), ("escuro", ESCURO)):
            for fundo in ("--bg", "--surface"):
                self.assertGreaterEqual(razao(_cor(tokens, "--text-faint"), _cor(tokens, fundo)), 3.0, f"{tema}: setinha sobre {fundo}")

    def test_o_botao_cinza_claro_e_o_selo_do_menu_levam_texto_azul_marinho(self):
        # as cores do sistema: azul-marinho (principal) e cinza claro (secundária, sempre com texto azul-marinho fixo)
        self.assertIn(".btn-accent{background:var(--secundaria); color:var(--brand-navy); border-color:var(--secundaria-borda);}", CSS_SEM_ESPACO)
        self.assertIn(".btn-accent:hover{background:var(--secundaria-hover);}", CSS_SEM_ESPACO)
        # a contagem ao lado do item do menu deixou de ser um selo cinza claro com texto azul (visual de 14/12/2026): é um número discreto no cinza do texto
        self.assertRegex(CSS_SEM_ESPACO, r"\.nav-badge\{[^}]*color:var\(--text-muted\);")
        for antiga in ("--" + "orange", "#f35" + "82b"):
            self.assertNotIn(antiga, CSS.lower())

    def test_as_regras_de_campo_usam_os_tokens(self):
        self.assertIn("border:1px solid var(--border-campo);", _bloco("input[type=text], input[type=search], input[type=date], input[type=number],\ninput[type=email], input[type=password], input[type=datetime-local], input[type=time],\ninput[type=tel], input[type=url], input[type=month], input[type=file], select, textarea".replace("\n", "\r\n" if "\r\n" in CSS else "\n")))
        self.assertIn("input::placeholder, textarea::placeholder{color:var(--placeholder); opacity:1;}", CSS_SEM_ESPACO)


class TestRegrasDeTela(unittest.TestCase):
    def test_tabela_pequena_nao_tem_piso_de_560px(self):
        self.assertIn(".table-wrap table{min-width:560px;}", CSS_SEM_ESPACO)
        self.assertIn(".table-wrap table:not(:has(tr > :nth-child(5))){min-width:0;}", CSS_SEM_ESPACO)

    def test_o_valor_em_reais_das_listas_nao_quebra(self):
        self.assertIn(".table-wrap th.num, .table-wrap td.num{white-space:nowrap;}", CSS_SEM_ESPACO)

    def test_no_celular_a_celula_da_tabela_encolhe_o_respiro_lateral(self):
        self.assertRegex(CSS_SEM_ESPACO, r"@media \(max-width:480px\)\{ \.table-wrap thead th, \.table-wrap tbody td, \.table-wrap tbody th\[scope=\"row\"\]\{padding-left:var\(--sp-2\); padding-right:var\(--sp-2\);\} \}")

    def test_selo_de_restricao_quebra_em_linhas(self):
        self.assertRegex(CSS_SEM_ESPACO, r"\.pill-quebra\{white-space:normal; max-width:100%; overflow-wrap:anywhere;")
        corpo = (RAIZ / "app" / "templates" / "clientes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('<span class="pill pill-bad pill-quebra">restrição: {{ cliente.restricao_motivo }}</span>', corpo)

    def test_rotulos_do_grafico_de_meses_ficam_na_vertical_no_celular(self):
        self.assertRegex(CSS_SEM_ESPACO, r"@media \(max-width:700px\)\{ \.trend-label\{writing-mode:vertical-rl; transform:rotate\(180deg\);\} \}")

    def test_itens_e_status_do_contrato_empilham_ate_1650px(self):
        self.assertIn("@media (max-width:1650px){.grid-itens-status{grid-template-columns:1fr;}}", CSS_SEM_ESPACO)
        corpo = (RAIZ / "app" / "templates" / "locacoes_detalhe.html").read_text(encoding="utf-8")
        self.assertIn('<div class="grid-2 grid-itens-status">', corpo)

    def test_nome_de_backup_comprido_quebra_em_qualquer_ponto(self):
        self.assertIn(".quebra-tudo{overflow-wrap:anywhere;}", CSS_SEM_ESPACO)
        self.assertIn('<th scope="row" class="quebra-tudo">{{ b.nome }}</th>', (RAIZ / "app" / "templates" / "config.html").read_text(encoding="utf-8"))


class TestTeclado(unittest.TestCase):
    def test_esc_fecha_o_menu_do_celular_e_devolve_o_foco_ao_botao(self):
        self.assertIn("if(ev.key !== 'Escape' || !sidebar.classList.contains('open')) return;", BASE_JS)
        trecho = BASE_JS.split("if(ev.key !== 'Escape' || !sidebar.classList.contains('open')) return;")[1].split("});")[0]
        self.assertIn("sidebar.classList.remove('open');", trecho)
        self.assertIn("btn.setAttribute('aria-expanded', 'false');", trecho)
        self.assertIn("btn.focus();", trecho)

    def test_esc_fecha_a_dica_do_ponto_de_interrogacao_sem_mexer_no_foco(self):
        self.assertIn("a.classList.add('ajuda-fechada')", BASE_JS)
        self.assertIn("a.classList.remove('ajuda-fechada')", BASE_JS)
        self.assertIn(".ajuda.ajuda-fechada .ajuda-texto{display:none;}", CSS_SEM_ESPACO)

    def test_o_rotulo_solto_do_field_e_ligado_ao_campo_ao_abrir_a_tela_e_nas_linhas_novas(self):
        self.assertIn("r.setAttribute('for', c.id);", BASE_JS)
        self.assertIn("new MutationObserver(", BASE_JS)


class _Campos(HTMLParser):
    """Lê o HTML e diz quais campos de formulário ficam sem nome: nem <label for>, nem <label> em volta, nem aria-label/aria-labelledby/title, e que também não são o único
    campo de um .field com <label> (esse o base.js liga)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.labels_for = set()
        self.dentro_de_label = 0
        self.pilha_divs = []              # cada <div> aberto: o dicionário do .field, ou None
        self.campos = []                  # {"attrs", "field": dict | None, "em_label": bool}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div":
            eh_field = "field" in (a.get("class") or "").split()
            self.pilha_divs.append({"labels": 0, "campos": []} if eh_field else None)
        elif tag == "label":
            self.dentro_de_label += 1
            if a.get("for"):
                self.labels_for.add(a["for"])
            for d in reversed(self.pilha_divs):
                if d is not None:
                    d["labels"] += 1
                    break
        elif tag in ("input", "select", "textarea"):
            tipo = (a.get("type") or "text").lower()
            if tag == "input" and tipo in ("hidden", "submit", "button", "image", "reset"):
                return
            if "hidden" in a:
                return
            campo = {"attrs": a, "field": None, "em_label": self.dentro_de_label > 0}
            for d in reversed(self.pilha_divs):
                if d is not None:
                    campo["field"] = d
                    d["campos"].append(campo)
                    break
            self.campos.append(campo)

    def handle_endtag(self, tag):
        if tag == "div" and self.pilha_divs:
            self.pilha_divs.pop()
        elif tag == "label" and self.dentro_de_label:
            self.dentro_de_label -= 1

    def sem_nome(self):
        ruins = []
        for c in self.campos:
            a = c["attrs"]
            if c["em_label"] or a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or (a.get("id") and a["id"] in self.labels_for):
                continue
            f = c["field"]
            if f is not None and f["labels"] >= 1 and len([x for x in f["campos"] if not x["em_label"]]) == 1:
                continue                   # o único campo de um .field com rótulo: o base.js liga os dois
            ruins.append(f'{a.get("name") or a.get("id") or a.get("class")}')
        return ruins


class TestCamposComNome(BaseComServidor):
    def _pagina(self, caminho):
        r = self._pedido("GET", caminho)
        self.assertEqual(r.status, 200, caminho)
        return r.corpo

    def test_todo_campo_das_telas_tem_nome(self):
        cliente = self._cliente()
        equip = self._equipamento()
        r, loc = self._gerar(cliente, [(equip, 2, "diaria")])
        self.assertTrue(loc, r.msg)
        self._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('cliente', ?, 'Teste', 'detalhe')", cliente)
        self._sql("INSERT INTO fornecedores (razao_social) VALUES ('Oficina de teste')")
        telas = ["/calculadora", f"/calculadora?locacao_id={loc}", "/clientes", "/clientes/novo", f"/clientes/{cliente}", f"/clientes/{cliente}/editar", "/equipamentos",
                 "/equipamentos/novo", f"/equipamentos/{equip}/editar", "/financeiro", "/financeiro?tab=pagar", "/financeiro?tab=caixa", "/fornecedores", "/fornecedores/novo",
                 "/locacoes", f"/locacoes/{loc}", f"/locacoes/{loc}/relatorio/novo", "/manutencao/os/nova", "/manutencao/planos/novo", "/pendencias", "/config", "/conta",
                 "/relatorios/locacoes", "/relatorios/clientes", "/relatorios/faturamento"]
        faltas = {}
        for tela in telas:
            p = _Campos()
            p.feed(self._pagina(tela))
            ruins = p.sem_nome()
            if ruins:
                faltas[tela] = ruins
        self.assertEqual(faltas, {}, "campos sem nome: dê um <label for> ou um aria-label")

    def test_a_tela_tem_o_link_de_pular_para_o_conteudo_antes_do_menu(self):
        corpo = self._pagina("/clientes")
        self.assertIn('<a class="pular-conteudo" href="#conteudo">Pular para o conteúdo</a>', corpo)
        self.assertLess(corpo.index('class="pular-conteudo"'), corpo.index('id="sidebar"'))
        self.assertIn('<main id="conteudo" tabindex="-1">', corpo)
        self.assertIn(".pular-conteudo:focus{transform:none; text-decoration:none;}", CSS_SEM_ESPACO)


if __name__ == "__main__":
    unittest.main()
