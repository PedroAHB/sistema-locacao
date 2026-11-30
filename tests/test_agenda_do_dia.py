"""Testes: a agenda "Hoje e amanhã" do Dashboard e o campo "Entrega ou cliente retira?" do contrato (MKT-03 da comparação com o mercado de 21/10/2026).

Decidido com o dono: a maioria das entregas é na obra; o único campo novo é "Entrega ou cliente retira?" (opcional; num contrato novo já vem em "Entregamos na obra");
o quadro fica no Dashboard e lista Entregas (contratos que começam hoje ou amanhã), Retiradas (contratos que terminam hoje ou amanhã com equipamento ainda com o cliente),
Atrasados (prazo vencido antes de hoje) e Contas que vencem hoje. O campo NÃO muda valor, estoque nem prazo: só escolhe a etiqueta de cada linha.

Parte 1: o campo (gravar, editar, recusar valor inventado, banco antigo sem a coluna, aviso de edição simultânea). Parte 2: a agenda (quem entra, quem não entra, a ordem,
o vazio). Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_agenda_do_dia
"""
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.database as database_mod
from app.agenda import LIMITE_DE_ATRASADOS, agenda_do_dia
from app.edicao_simultanea import versao_do_registro
from app.validacao import MODOS_DE_ENTREGA, rotulo_do_modo_de_entrega, validar_modo_de_entrega
from tests.ajuda_servidor import BaseComServidor

HOJE = date.today()


def _dia(dias, hora="08:00"):
    """A data de `dias` dias a partir de hoje, no formato do campo de data e hora do formulário (2026-10-22T08:00)."""
    return f"{(HOJE + timedelta(days=dias)).isoformat()}T{hora}"


class TestOsDoisModos(unittest.TestCase):
    def test_a_lista_tem_so_entrega_e_retirada(self):
        self.assertEqual([chave for chave, _ in MODOS_DE_ENTREGA], ["entrega", "retirada"])

    def test_valida_aceita_as_chaves_e_o_vazio(self):
        for texto, esperado in (("entrega", "entrega"), ("retirada", "retirada"), (" Entrega ", "entrega"), ("RETIRADA", "retirada"), ("", None), (None, None), ("   ", None)):
            self.assertEqual(validar_modo_de_entrega(texto), (None, esperado), texto)

    def test_valor_que_nao_e_texto_vale_em_branco(self):
        # as chamadas diretas das rotas (sem formulário) deixam o campo com o padrão do FastAPI, que não é texto
        for valor in (object(), 5, ["entrega"], b"entrega"):
            self.assertEqual(validar_modo_de_entrega(valor), (None, None))

    def test_valida_recusa_valor_inventado(self):
        for texto in ("entregamos", "buscar", "1", "entrega;retirada", "<b>"):
            erro, chave = validar_modo_de_entrega(texto)
            self.assertIsNone(chave, texto)
            self.assertIn("entregamos na obra", erro)

    def test_rotulo_de_cada_chave(self):
        self.assertEqual(rotulo_do_modo_de_entrega("entrega"), "Entregamos na obra")
        self.assertEqual(rotulo_do_modo_de_entrega("retirada"), "Cliente retira na loja")
        self.assertEqual(rotulo_do_modo_de_entrega(None), "")
        self.assertEqual(rotulo_do_modo_de_entrega("qualquer coisa"), "")


class TestOCampoNoContrato(BaseComServidor):
    def _contrato(self, **extra):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 2, "semana")], inicio=_dia(0), termino=_dia(7), **extra)
        self.assertIsNotNone(loc, r.msg)
        return loc

    def _entrega(self, loc):
        return self._um("SELECT entrega FROM locacoes WHERE id=?", loc)

    def test_grava_entrega_e_retirada(self):
        self.assertEqual(self._entrega(self._contrato(entrega="entrega")), "entrega")
        self.assertEqual(self._entrega(self._contrato(entrega="retirada")), "retirada")

    def test_em_branco_fica_sem_informacao(self):
        self.assertIsNone(self._entrega(self._contrato(entrega="")))
        self.assertIsNone(self._entrega(self._contrato()))                 # o formulário antigo não manda o campo

    def test_valor_inventado_e_recusado_e_nada_e_gravado(self):
        numero = f"C-{self._n()}"
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 1, "diaria")], numero=numero, inicio=_dia(0), termino=_dia(1), entrega="de moto")
        self.assertIsNone(loc)
        self.assertEqual(r.tipo, "danger")
        self.assertIn("entregamos na obra", r.msg)

    def test_o_formulario_novo_ja_vem_em_entregamos_na_obra(self):
        corpo = self._pedido("GET", "/calculadora").corpo
        self.assertIn('id="campo-entrega"', corpo)
        self.assertRegex(corpo, r'<option value="entrega" selected>Entregamos na obra</option>')
        self.assertNotRegex(corpo, r'<option value="retirada" selected')
        self.assertNotRegex(corpo, r'<option value="" selected')

    def test_editar_o_contrato_mostra_e_troca_a_escolha(self):
        loc = self._contrato(entrega="retirada")
        corpo = self._pedido("GET", f"/calculadora?locacao_id={loc}").corpo
        self.assertRegex(corpo, r'<option value="retirada" selected>Cliente retira na loja</option>')
        cliente = self._um("SELECT cliente_id FROM locacoes WHERE id=?", loc)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        item = self._sql("SELECT id, equipamento_id, quantidade, periodo FROM locacao_itens WHERE locacao_id=?", loc)[0]
        r = self._editar_contrato(loc, cliente, numero, [item], inicio=_dia(0), termino=_dia(7), entrega="entrega",
                                  versao=self._versao(loc))
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._entrega(loc), "entrega")

    def _versao(self, loc):
        m = re.search(r'name="versao" value="([0-9a-f]{16})"', self._pedido("GET", f"/calculadora?locacao_id={loc}").corpo)
        return m.group(1) if m else ""

    def test_editar_sem_mandar_o_campo_deixa_em_branco(self):
        # o formulário sempre manda o campo; um pedido sem ele significa "Não informado", como nos outros campos opcionais
        loc = self._contrato(entrega="entrega")
        cliente = self._um("SELECT cliente_id FROM locacoes WHERE id=?", loc)
        numero = self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)
        item = self._sql("SELECT id, equipamento_id, quantidade, periodo FROM locacao_itens WHERE locacao_id=?", loc)[0]
        self._editar_contrato(loc, cliente, numero, [item], inicio=_dia(0), termino=_dia(7), versao=self._versao(loc))
        self.assertIsNone(self._entrega(loc))

    def test_a_ficha_do_contrato_mostra_a_escolha(self):
        self.assertIn("Entregamos na obra", self._pedido("GET", f"/locacoes/{self._contrato(entrega='entrega')}").corpo)
        self.assertIn("Cliente retira na loja", self._pedido("GET", f"/locacoes/{self._contrato(entrega='retirada')}").corpo)

    def test_o_campo_nao_muda_valor_nem_estoque(self):
        eq, cliente = self._equipamento(), self._cliente()
        valores = []
        for modo in ("entrega", "retirada", ""):
            r, loc = self._gerar(cliente, [(eq, 3, "semana")], inicio=_dia(0), termino=_dia(7), frete="40", entrega=modo)
            valores.append(self._sql("SELECT valor_original, valor_total, desconto, acrescimo, frete FROM locacoes WHERE id=?", loc)[0])
        self.assertEqual(valores[0], valores[1])
        self.assertEqual(valores[1], valores[2])

    def test_o_aviso_de_edicao_simultanea_enxerga_o_campo(self):
        loc = self._contrato(entrega="entrega")
        import app.database as bd
        conn = sqlite3.connect(bd.DB_PATH)
        conn.row_factory = sqlite3.Row
        antes = versao_do_registro(conn, "locacoes", loc)
        conn.execute("UPDATE locacoes SET entrega='retirada' WHERE id=?", (loc,))
        conn.commit()
        depois = versao_do_registro(conn, "locacoes", loc)
        conn.close()
        self.assertNotEqual(antes, depois)


class TestBancoAntigoSemAColuna(unittest.TestCase):
    def test_a_coluna_nasce_ao_abrir_um_banco_que_nao_tem(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "antigo.db"
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            conn.execute("ALTER TABLE locacoes DROP COLUMN entrega")          # como um backup de antes desta mudança
            conn.commit()
            self.assertNotIn("entrega", [r[1] for r in conn.execute("PRAGMA table_info(locacoes)")])
            conn.close()
            database_mod.atualizar_esquema_do_arquivo(caminho)
            conn = sqlite3.connect(caminho)
            colunas = {r[1]: r for r in conn.execute("PRAGMA table_info(locacoes)")}
            conn.close()
        self.assertIn("entrega", colunas)
        self.assertEqual(colunas["entrega"][3], 0)                              # pode ficar vazia: os contratos de antes não têm o dado


class _AjudaDaAgenda(BaseComServidor):
    """Os ajudantes dos testes da agenda (sem testes próprios): ler a agenda do banco de teste e criar contratos novos."""

    def _conn(self):
        conn = sqlite3.connect(database_mod.DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    def _agenda(self):
        conn = self._conn()
        try:
            return agenda_do_dia(conn, HOJE)
        finally:
            conn.close()

    def _numeros(self, linhas):
        return {l["numero_contrato"] for l in linhas}

    def _novo(self, inicio, termino, entrega="entrega", **extra):
        eq = self._equipamento(nome=f"Cavaletes {self._n()}")
        r, loc = self._gerar(self._cliente(nome=f"Cliente {self._n()}"), [(eq, 20, "semana")], inicio=inicio, termino=termino, entrega=entrega, **extra)
        self.assertIsNotNone(loc, r.msg)
        return loc, self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)


class TestAAgenda(_AjudaDaAgenda):
    """A agenda lê o banco de teste desta classe; cada teste cria contratos novos e procura SÓ os seus números (os dos outros testes ficam na lista)."""

    def test_entregas_sao_os_contratos_que_comecam_hoje_ou_amanha(self):
        _, hoje = self._novo(_dia(0, "08:00"), _dia(7))
        _, amanha = self._novo(_dia(1, "14:30"), _dia(8))
        _, depois = self._novo(_dia(2, "08:00"), _dia(9))
        _, ontem = self._novo(_dia(-1, "08:00"), _dia(6))
        entregas = self._numeros(self._agenda()["entregas"])
        self.assertIn(hoje, entregas)
        self.assertIn(amanha, entregas)
        self.assertNotIn(depois, entregas)
        self.assertNotIn(ontem, entregas)

    def test_a_ordem_e_pela_hora_e_o_quando_diz_hoje_ou_amanha(self):
        _, tarde = self._novo(_dia(0, "15:00"), _dia(7))
        _, manha = self._novo(_dia(0, "07:15"), _dia(7))
        _, amanha = self._novo(_dia(1, "06:00"), _dia(8))
        linhas = [l for l in self._agenda()["entregas"] if l["numero_contrato"] in (tarde, manha, amanha)]
        self.assertEqual([l["numero_contrato"] for l in linhas], [manha, tarde, amanha])
        self.assertEqual([l["quando"] for l in linhas], ["Hoje 07:15", "Hoje 15:00", "Amanhã 06:00"])

    def test_a_etiqueta_segue_o_campo_do_contrato(self):
        _, entrega = self._novo(_dia(0), _dia(7), entrega="entrega")
        _, retira = self._novo(_dia(0), _dia(7), entrega="retirada")
        _, sem = self._novo(_dia(0), _dia(7), entrega="")
        por_numero = {l["numero_contrato"]: l["etiqueta"] for l in self._agenda()["entregas"]}
        self.assertEqual(por_numero[entrega], "Entregar na obra")
        self.assertEqual(por_numero[retira], "Cliente vem buscar")
        self.assertEqual(por_numero[sem], "Entrega não informada")

    def test_cliente_que_retira_nao_mostra_o_endereco_da_obra(self):
        _, entrega = self._novo(_dia(0), _dia(7), entrega="entrega")
        _, retira = self._novo(_dia(0), _dia(7), entrega="retirada")
        por_numero = {l["numero_contrato"]: l["mostrar_endereco"] for l in self._agenda()["entregas"]}
        self.assertTrue(por_numero[entrega])
        self.assertFalse(por_numero[retira])

    def test_os_itens_aparecem_com_a_quantidade(self):
        _, numero = self._novo(_dia(0), _dia(7))
        linha = next(l for l in self._agenda()["entregas"] if l["numero_contrato"] == numero)
        self.assertRegex(linha["itens"], r"^20 × Cavaletes ")

    def test_retiradas_sao_os_contratos_que_terminam_hoje_ou_amanha(self):
        _, hoje = self._novo(_dia(-6), _dia(0, "23:00"))
        _, amanha = self._novo(_dia(-6), _dia(1, "10:00"))
        _, depois = self._novo(_dia(-6), _dia(2, "10:00"))
        retiradas = self._numeros(self._agenda()["retiradas"])
        self.assertIn(hoje, retiradas)
        self.assertIn(amanha, retiradas)
        self.assertNotIn(depois, retiradas)

    def test_a_etiqueta_da_retirada_segue_o_campo_do_contrato(self):
        _, entrega = self._novo(_dia(-6), _dia(1), entrega="entrega")
        _, retira = self._novo(_dia(-6), _dia(1), entrega="retirada")
        por_numero = {l["numero_contrato"]: l["etiqueta"] for l in self._agenda()["retiradas"]}
        self.assertEqual(por_numero[entrega], "Recolher na obra")
        self.assertEqual(por_numero[retira], "Cliente devolve na loja")

    def test_quem_ja_devolveu_tudo_nao_aparece_nas_retiradas_nem_nos_atrasados(self):
        loc, numero = self._novo(_dia(-6), _dia(1))
        itens = self._itens(loc)
        r = self._relatorio(loc, "devolucao_total", f"R-{self._n()}", _dia(-1, "09:00"), mov=[(itens[0], 20, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        agenda = self._agenda()
        self.assertNotIn(numero, self._numeros(agenda["retiradas"]))
        self.assertNotIn(numero, self._numeros(agenda["atrasados"]))

    def test_devolucao_parcial_continua_nas_retiradas(self):
        loc, numero = self._novo(_dia(-6), _dia(1))
        itens = self._itens(loc)
        r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", _dia(-1, "09:00"), mov=[(itens[0], 5, "semana")])
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertIn(numero, self._numeros(self._agenda()["retiradas"]))

    def test_atrasados_sao_os_de_antes_de_hoje_e_nunca_repetem_as_retiradas_de_hoje(self):
        _, atrasado = self._novo(_dia(-10), _dia(-3))
        _, venceu_hoje = self._novo(_dia(-10), _dia(0, "00:01"))
        agenda = self._agenda()
        self.assertIn(atrasado, self._numeros(agenda["atrasados"]) | {l["numero_contrato"] for l in agenda["atrasados"]})
        self.assertNotIn(venceu_hoje, self._numeros(agenda["atrasados"]))
        self.assertIn(venceu_hoje, self._numeros(agenda["retiradas"]))
        self.assertTrue(self._numeros(agenda["atrasados"]).isdisjoint(self._numeros(agenda["retiradas"])))

    def test_os_dias_de_atraso_contam_por_data(self):
        _, numero = self._novo(_dia(-10), _dia(-1, "20:00"))
        linha = next(l for l in self._agenda()["atrasados"] if l["numero_contrato"] == numero)
        self.assertEqual(linha["quando"], "1 dia de atraso")

    def test_contrato_encerrado_a_mao_ou_migrado_nao_entra(self):
        loc, numero = self._novo(_dia(0), _dia(7))
        self._sql("UPDATE locacoes SET status_operacional='encerrado' WHERE id=?", loc)
        migrado = self._sql(
            "INSERT INTO locacoes (cliente_id, numero_original, tipo_documento, data_evento, data_hora_inicio, data_devolucao_prevista, status_operacional, origem) "
            "VALUES (?, ?, 'relatorio', ?, ?, ?, 'aberto', 'migrado') RETURNING id", self._cliente(), f"M-{self._n()}", HOJE.isoformat(), f"{HOJE.isoformat()} 08:00", f"{HOJE.isoformat()} 18:00")[0][0]
        agenda = self._agenda()
        todos = agenda["entregas"] + agenda["retiradas"] + agenda["atrasados"]
        self.assertNotIn(numero, self._numeros(todos))
        self.assertNotIn(migrado, [l["id"] for l in todos])

    def test_contas_que_vencem_hoje_so_com_saldo_e_nunca_as_pagas_ou_canceladas(self):
        cliente = self._cliente(nome=f"Devedor {self._n()}")
        hoje, amanha = HOJE.isoformat(), (HOJE + timedelta(days=1)).isoformat()
        def conta(vencimento, valor, pago, status):
            return self._sql("INSERT INTO contas_receber (cliente_id, descricao, valor, valor_pago, vencimento, status) VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                             cliente, f"conta {self._n()}", valor, pago, vencimento, status)[0][0]
        aberta, parcial = conta(hoje, 266.0, 0.0, "aberto"), conta(hoje, 250.0, 100.0, "parcial")
        paga, cancelada, de_amanha = conta(hoje, 100.0, 100.0, "pago"), conta(hoje, 80.0, 0.0, "cancelado"), conta(amanha, 90.0, 0.0, "aberto")
        por_id = {c["id"]: c for c in self._agenda()["contas"]}
        self.assertEqual(por_id[aberta]["saldo"], 266.0)
        self.assertEqual(por_id[parcial]["saldo"], 150.0)                          # o saldo, não o valor cheio
        for fora in (paga, cancelada, de_amanha):
            self.assertNotIn(fora, por_id)

    def test_quadro_vazio_diz_que_nao_ha_nada(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(Path(database_mod.SCHEMA_PATH).read_text(encoding="utf-8"))
        agenda = agenda_do_dia(conn, HOJE)
        conn.close()
        self.assertTrue(agenda["vazia"])
        self.assertEqual((agenda["entregas"], agenda["retiradas"], agenda["atrasados"], agenda["contas"], agenda["atrasados_total"]), ([], [], [], [], 0))

    def test_o_dashboard_mostra_o_quadro_com_as_quatro_listas(self):
        _, numero = self._novo(_dia(0, "09:00"), _dia(7))
        corpo = self._pedido("GET", "/").corpo
        for titulo in ("Hoje e amanhã", "Entregas", "Retiradas", "Atrasados", "Contas que vencem hoje"):
            self.assertIn(titulo, corpo, titulo)
        self.assertIn(numero, corpo)
        self.assertIn("Hoje 09:00", corpo)
        self.assertIn("Entregar na obra", corpo)
        # o quadro vem antes do cartão de contratos pendentes de devolução (quando há) e depois dos números do topo
        self.assertLess(corpo.index('class="kpis-bloco"'), corpo.index('id="agenda-do-dia"'))
        self.assertLess(corpo.index('id="agenda-do-dia"'), corpo.index("<h2>Contratos por mês"))


class TestOLimiteDeAtrasados(_AjudaDaAgenda):
    """Um banco só dele: a lista de atrasados mostra as 8 primeiras linhas, e os outros testes precisam achar o seu contrato nela."""

    def test_os_mais_atrasados_vem_primeiro_e_a_lista_tem_limite(self):
        for dias in range(LIMITE_DE_ATRASADOS + 3):
            self._novo(_dia(-40), _dia(-20 + dias))
        agenda = self._agenda()
        self.assertEqual(len(agenda["atrasados"]), LIMITE_DE_ATRASADOS)
        self.assertEqual(agenda["atrasados_a_mais"], agenda["atrasados_total"] - LIMITE_DE_ATRASADOS)
        self.assertGreater(agenda["atrasados_a_mais"], 0)
        prazos = [l["data_devolucao_prevista"] for l in agenda["atrasados"]]
        self.assertEqual(prazos, sorted(prazos))


class TestOTextoDaAgendaNaoFicaEspremido(unittest.TestCase):
    """DEF-01 da análise do frontend de 16/11/2026: cada linha da agenda era uma grade de TRÊS colunas (hora, texto, etiqueta ou botão); a etiqueta "Entrega não informada" ocupa 156 px
    e a hora 120 px, e sobrava para o nome do cliente e o endereço **41 px** numa janela de 1456, 68 px a 1536 e 66 px a 1920: o nome quebrava a cada 4 letras e a linha passava de 300 px
    de altura. Agora a grade tem DUAS colunas (hora e texto) e a etiqueta (ou o botão "Registrar pagamento") desce para a linha de baixo, na coluna do texto. Como o menor bloco da agenda
    tem 340 px, o texto nunca fica com menos de 200 px (acima de 520 px de janela; abaixo disso a linha vira uma coluna só)."""

    @classmethod
    def setUpClass(cls):
        cls.css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")        # read_text já troca CRLF por LF

    def test_a_linha_tem_so_duas_colunas(self):
        self.assertRegex(self.css, r"\.agenda-lista li\{display:grid; grid-template-columns:7\.5em minmax\(0,1fr\);")

    def test_etiqueta_e_botao_descem_para_a_coluna_do_texto(self):
        self.assertRegex(self.css, r"\.agenda-lista li > \.pill, \.agenda-lista li > \.btn\{grid-column:2; justify-self:start;\}")

    def test_no_celular_a_linha_vira_uma_coluna_e_a_etiqueta_fica_nela(self):
        """Sem o `grid-column:1` a etiqueta pediria uma segunda coluna que o celular não tem e a grade ganharia uma coluna escondida."""
        celular = re.search(r"@media \(max-width:520px\)\{ \.agenda-lista li\{grid-template-columns:minmax\(0,1fr\);\} (.*?) \}\n", self.css)
        self.assertIsNotNone(celular, "a regra da agenda no celular sumiu")
        self.assertIn(".agenda-lista li > .pill, .agenda-lista li > .btn{grid-column:1; justify-self:start;}", celular.group(1))

    def test_o_texto_tem_pelo_menos_200_px_no_menor_bloco(self):
        minimo_do_bloco = int(re.search(r"\.agenda-blocos\{[^}]*minmax\(min\(100%,(\d+)px\),1fr\)", self.css).group(1))
        coluna_da_hora = float(re.search(r"\.agenda-lista li\{display:grid; grid-template-columns:([\d.]+)em ", self.css).group(1)) * 16          # a letra do corpo é 16 px
        espaco_entre_colunas = int(re.search(r"--sp-3:(\d+)px", self.css).group(1))
        self.assertGreaterEqual(minimo_do_bloco - coluna_da_hora - espaco_entre_colunas, 200)

    def test_no_modelo_a_etiqueta_e_o_botao_sao_filhos_diretos_da_linha(self):
        """A regra do CSS só alcança o que é filho direto de `li`."""
        modelo = (Path(__file__).resolve().parent.parent / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn('</span>\n  <span class="pill {{ c.etiqueta_classe }}">{{ c.etiqueta }}</span>\n</li>', modelo.replace("\r\n", "\n"))
        self.assertIn('</span>\n          <a class="btn btn-ghost btn-sm" href="/financeiro/receber/{{ c.id }}/pagamento">Registrar pagamento</a>\n        </li>', modelo.replace("\r\n", "\n"))


if __name__ == "__main__":
    unittest.main()
