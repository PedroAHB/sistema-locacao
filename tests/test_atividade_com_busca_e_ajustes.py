"""Testes do MEL-12 (revisão geral das telas de 10/11/2026): a tela Atividade ganha busca por pessoa, período e texto, e passa a registrar os ajustes manuais do pagamento do contrato
(Cortesia, Não aplicável, Não recebido), o ajuste da situação do contrato e a troca do valor pago de um relatório.

No achado, esses ajustes tiram o contrato do faturamento e não deixavam linha nenhuma; e a lista não tinha filtro (só as 200 últimas linhas, sem dizer quantas eram).

O que se trava aqui:
- `filtrar_atividade` (função pura): pessoa (o usuário extraído ou o "por <nome>" do texto, sem confundir "admin" com "admina"), texto, período com os dois dias inclusive, e os filtros juntos;
- a tela: o filtro, o que ela mostra com cada combinação, a contagem ("N de M registros combinam"), o corte nas 200 mais recentes com o aviso, a mensagem de lista vazia que diz o que fazer, o
  nome inventado no endereço que vale "todas", a data torta que é ignorada e o texto digitado que não vira marcação;
- as linhas novas: quem ajustou, de qual valor para qual, o pagamento já registrado que foi confirmado, e só quando algo mudou de verdade; a extração do usuário continua achando a pessoa.

Sobe o sistema inteiro num banco temporário (tests/ajuda_servidor.py); nunca toca o banco real nem o registro real (o registro é o do teste).

Rodar com:
    python -m unittest tests.test_atividade_com_busca_e_ajustes
"""
import re
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import config as config_router
from app.utils import filtrar_atividade, ler_atividade_recente
from app.utils.apresentacao import LIMITE_ATIVIDADE_RECENTE, _PADRAO_USUARIO_NA_MENSAGEM
from tests.ajuda_servidor import BaseComServidor

HOJE = date.today()


def _linha(data_hora, mensagem, usuario=None):
    return {"data_hora": data_hora, "usuario": usuario, "mensagem": mensagem}


LINHAS = [
    _linha("2026-11-10 09:00:00", "Contrato 12 excluído por admin com R$ 150,00 de pagamento já registrado (confirmado explicitamente).", "admin"),
    _linha("2026-11-09 18:30:00", "Contrato 7 marcado como não devolvido por operador: 2 equipamentos com o cliente, cobrados em R$ 300,00.", "operador"),
    _linha("2026-11-09 08:00:00", "Backup manual criado por admina: locacao_manual.db.", "admina"),
    _linha("2026-11-08 12:00:00", "Banco de dados SUBSTITUÍDO por um arquivo importado por admin: 'x.db' (10 bytes).", "um arquivo importado por admin"),
    _linha("2026-11-07 07:00:00", "Limpeza dos backups: 3 backups com mais de 30 dias apagados.", None),
    _linha("2026-11-05 07:00:00", "Pagamento do contrato C-100 ajustado por operador: de Pendente para Cortesia.", "operador"),
]


class TestFiltrarAtividade(unittest.TestCase):
    def test_sem_filtro_devolve_tudo_na_mesma_ordem(self):
        self.assertEqual(filtrar_atividade(LINHAS), LINHAS)
        self.assertEqual(filtrar_atividade(LINHAS, "", "", None, None), LINHAS)
        self.assertEqual(filtrar_atividade(LINHAS, None, None), LINHAS)
        self.assertEqual(filtrar_atividade(LINHAS, "   ", "  "), LINHAS)

    def test_pessoa_pelo_usuario_ou_pelo_por_do_texto(self):
        achadas = filtrar_atividade(LINHAS, pessoa="admin")
        self.assertEqual([l["data_hora"] for l in achadas], ["2026-11-10 09:00:00", "2026-11-08 12:00:00"])     # a segunda só tem "importado por admin:" no texto

    def test_pessoa_nao_confunde_nome_parecido(self):
        self.assertEqual([l["usuario"] for l in filtrar_atividade(LINHAS, pessoa="admina")], ["admina"])
        self.assertEqual([l["usuario"] for l in filtrar_atividade(LINHAS, pessoa="admin")], ["admin", "um arquivo importado por admin"])
        self.assertEqual(filtrar_atividade(LINHAS, pessoa="adm"), [])

    def test_pessoa_sem_diferenciar_maiuscula(self):
        achadas = filtrar_atividade(LINHAS, pessoa="OPERADOR")
        self.assertEqual([l["data_hora"] for l in achadas], ["2026-11-09 18:30:00", "2026-11-05 07:00:00"])

    def test_pessoa_pelo_texto_sem_diferenciar_maiuscula(self):
        achadas = filtrar_atividade(LINHAS, pessoa="ADMIN")                              # o usuário extraído desta linha está errado ("um arquivo importado por admin"); vale o "por admin" do texto
        self.assertIn("2026-11-08 12:00:00", [l["data_hora"] for l in achadas])
        self.assertEqual(len(achadas), 2)

    def test_pessoa_pelo_usuario_da_linha_sem_diferenciar_maiuscula(self):
        so_com_usuario = _linha("2026-11-01 01:00:00", "Texto que não cita ninguém.", "admin")
        self.assertEqual(filtrar_atividade([so_com_usuario], pessoa="ADMIN"), [so_com_usuario])
        self.assertEqual(filtrar_atividade([so_com_usuario], pessoa="admina"), [])

    def test_pessoa_nao_pega_o_fim_de_outra_palavra(self):
        self.assertEqual(filtrar_atividade([_linha("2026-11-01 01:00:00", "Aviso xpor admin: nada a ver.")], pessoa="admin"), [])
        self.assertEqual(len(filtrar_atividade([_linha("2026-11-01 01:00:00", "Aviso por admin: algo.")], pessoa="admin")), 1)

    def test_pessoa_com_sinal_de_regex_nao_quebra(self):
        for nome in ("ad(min", "[admin", "admin.*", "\\", "a+b"):
            self.assertEqual(filtrar_atividade(LINHAS, pessoa=nome), [], nome)

    def test_linha_sem_usuario_so_aparece_sem_filtro_de_pessoa(self):
        sem_usuario = _linha("2026-11-01 01:00:00", "Alguma coisa do sistema.")
        self.assertEqual(filtrar_atividade([sem_usuario], pessoa="admin"), [])
        self.assertEqual(filtrar_atividade([sem_usuario]), [sem_usuario])

    def test_texto_sem_diferenciar_maiuscula(self):
        self.assertEqual(len(filtrar_atividade(LINHAS, busca="CONTRATO")), 3)                    # contrato 12, contrato 7 e C-100 (do "contrato C-100")
        self.assertEqual(len(filtrar_atividade(LINHAS, busca="backup")), 2)
        self.assertEqual(filtrar_atividade(LINHAS, busca="não existe"), [])
        (achada,) = filtrar_atividade(LINHAS, busca=" R$ 300 ")
        self.assertTrue(achada["mensagem"].startswith("Contrato 7 marcado como não devolvido"))

    def test_periodo_com_os_dois_dias_inclusive(self):
        achadas = filtrar_atividade(LINHAS, inicio="2026-11-08", fim="2026-11-09")
        self.assertEqual([l["data_hora"] for l in achadas], ["2026-11-09 18:30:00", "2026-11-09 08:00:00", "2026-11-08 12:00:00"])
        self.assertEqual(len(filtrar_atividade(LINHAS, inicio="2026-11-10")), 1)
        self.assertEqual(len(filtrar_atividade(LINHAS, fim="2026-11-05")), 1)
        self.assertEqual(filtrar_atividade(LINHAS, inicio="2026-11-11"), [])
        self.assertEqual(filtrar_atividade(LINHAS, inicio="2026-11-09", fim="2026-11-08"), [])      # início depois do fim: nada

    def test_o_dia_da_acao_e_o_que_conta_nao_a_hora(self):
        ultima_hora = [_linha("2026-11-09 23:59:59", "A"), _linha("2026-11-09 00:00:00", "B")]
        self.assertEqual(len(filtrar_atividade(ultima_hora, inicio="2026-11-09", fim="2026-11-09")), 2)

    def test_os_filtros_valem_juntos(self):
        achadas = filtrar_atividade(LINHAS, pessoa="admin", busca="contrato", inicio="2026-11-09", fim="2026-11-30")
        self.assertEqual([l["data_hora"] for l in achadas], ["2026-11-10 09:00:00"])
        self.assertEqual(filtrar_atividade(LINHAS, pessoa="operador", busca="Backup"), [])


class _Base(BaseComServidor):
    def _com_registro(self, linhas):
        """Aponta a tela de Atividade para um registro de teste com essas linhas (data, hora, texto), e desfaz no fim."""
        arquivo = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        arquivo.write("".join(f"{d} {h},000 WARNING [ATIVIDADE] {texto}\n" for d, h, texto in linhas))
        arquivo.close()
        self.addCleanup(lambda: Path(arquivo.name).unlink(missing_ok=True))
        padrao = mock.patch.object(config_router, "LOG_PATH", Path(arquivo.name))
        padrao.start()
        self.addCleanup(padrao.stop)
        self._sql("DELETE FROM config WHERE chave='atividade_desde'")

    def _tela(self, consulta=""):
        return self._pedido("GET", "/config/atividade" + consulta).corpo

    def _tela_com(self, **parametros):
        return self._tela("?" + urlencode(parametros))

    def _confere(self, corpo, *inicios):
        """A tabela tem exatamente estas linhas, na ordem, cada uma começando pelo texto dado."""
        textos = self._textos_da_tabela(corpo)
        self.assertEqual(len(textos), len(inicios), textos)
        for texto, inicio in zip(textos, inicios):
            self.assertTrue(texto.startswith(inicio), f"{texto!r} não começa com {inicio!r}")

    @staticmethod
    def _textos_da_tabela(corpo):
        """O texto da última coluna de cada linha da tabela (o 'o que aconteceu')."""
        return [re.sub(r"<[^>]+>", "", t).strip() for t in re.findall(r'<td>((?:(?!</td>).)*)</td>\s*</tr>', corpo, re.S) if "table-empty" not in t]


class TestTelaDaAtividade(_Base):
    def setUp(self):
        # o sistema nasce só com o admin; um segundo usuário (criado pelo Criar Usuario.bat) para a lista de pessoas ter mais de um nome
        self._sql("INSERT OR IGNORE INTO usuarios (nome_usuario, senha_hash) VALUES ('operador', 'hash-que-nao-entra')")
        self._com_registro([
            ("2026-11-05", "07:00:00", "Pagamento do contrato C-100 ajustado por operador: de Pendente para Cortesia."),
            ("2026-11-08", "12:00:00", "Banco de dados SUBSTITUÍDO por um arquivo importado por admin: 'x.db' (10 bytes)."),
            ("2026-11-09", "08:00:00", "Backup manual criado por admina: locacao_manual.db."),
            ("2026-11-09", "18:30:00", "Contrato 7 marcado como não devolvido por operador: 2 equipamentos com o cliente."),
            ("2026-11-10", "09:00:00", "Contrato 12 excluído por admin com R$ 150,00 de pagamento já registrado (confirmado explicitamente)."),
        ])

    def test_sem_filtro_mostra_tudo_mais_recente_primeiro_sem_contagem(self):
        corpo = self._tela()
        textos = self._textos_da_tabela(corpo)
        self.assertEqual(len(textos), 5)
        self.assertTrue(textos[0].startswith("Contrato 12 excluído"))
        self.assertTrue(textos[-1].startswith("Pagamento do contrato C-100"))
        self.assertNotIn("contagem-da-atividade", corpo)
        self.assertNotIn("Limpar filtros", corpo)
        self.assertNotIn("corte-da-atividade", corpo)
        self.assertIn('class="field-inline periodo-custom" style="display:none;', corpo)         # as datas do período personalizado só aparecem quando ele é escolhido

    def test_o_campo_pessoa_oferece_quem_tem_acesso(self):
        corpo = self._tela()
        opcoes = re.findall(r'<select id="campo-pessoa".*?</select>', corpo, re.S)[0]
        self.assertEqual(re.findall(r'<option value="([^"]*)"', opcoes), ["", "admin", "operador"])
        self.assertIn("data-envia-ao-mudar", opcoes)

    def test_filtrar_por_pessoa(self):
        corpo = self._tela("?pessoa=admin")
        textos = self._textos_da_tabela(corpo)
        self._confere(corpo, "Contrato 12 excluído", "Banco de dados SUBSTITUÍDO")
        self.assertRegex(corpo, r'<option value="admin" selected>')
        self.assertIn("2 de 5 registros combinam com o filtro.", re.sub(r"\s+", " ", corpo))
        self.assertIn("Limpar filtros", corpo)

    def test_pessoa_que_nao_existe_vale_todas(self):
        corpo = self._tela("?pessoa=admina")                  # a admina aparece no registro mas não tem acesso: o endereço não filtra por ela
        self.assertEqual(len(self._textos_da_tabela(corpo)), 5)
        self.assertNotIn("contagem-da-atividade", corpo)
        corpo = self._tela("?pessoa=" + "x" * 500)
        self.assertEqual(len(self._textos_da_tabela(corpo)), 5)

    def test_filtrar_por_texto(self):
        corpo = self._tela("?busca=contrato%2012")
        self.assertEqual(len(self._textos_da_tabela(corpo)), 1)
        self.assertIn('value="contrato 12"', corpo)
        self.assertIn("1 de 5 registros combinam com o filtro.", re.sub(r"\s+", " ", corpo))

    def test_o_texto_digitado_nao_vira_marcacao(self):
        corpo = self._tela("?busca=%22%3E%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertNotIn("<script>alert(1)", corpo)
        self.assertIn("&lt;script&gt;alert(1)", corpo)

    def test_periodo_personalizado_com_os_dois_dias_inclusive(self):
        corpo = self._tela("?periodo=personalizado&periodo_inicio=2026-11-08&periodo_fim=2026-11-09")
        self._confere(corpo, "Contrato 7 marcado", "Backup manual criado", "Banco de dados SUBSTITUÍDO")
        self.assertIn('value="2026-11-08"', corpo)
        self.assertIn('value="2026-11-09"', corpo)
        self.assertRegex(corpo, r'<option value="personalizado" selected>')
        self.assertIn('class="field-inline periodo-custom" style="display:flex;', corpo)

    def test_periodo_so_com_o_inicio_ou_so_com_o_fim(self):
        self.assertEqual(len(self._textos_da_tabela(self._tela("?periodo=personalizado&periodo_inicio=2026-11-10"))), 1)
        self.assertEqual(len(self._textos_da_tabela(self._tela("?periodo=personalizado&periodo_fim=2026-11-05"))), 1)

    def test_data_torta_e_ignorada(self):
        for torta in ("abc", "2026-13-45x", "11/11/2026", "2026-1-1", "' OR 1=1 --"):
            corpo = self._tela_com(periodo="personalizado", periodo_inicio=torta, periodo_fim=torta)
            self.assertEqual(len(self._textos_da_tabela(corpo)), 5, torta)
            self.assertNotIn("contagem-da-atividade", corpo, torta)

    def test_periodo_desconhecido_vale_todos(self):
        self.assertEqual(len(self._textos_da_tabela(self._tela("?periodo=ontem"))), 5)

    def test_periodo_hoje_e_este_mes(self):
        hoje = HOJE.isoformat()
        self._com_registro([(hoje, "08:00:00", "Backup manual criado por admin: de hoje."), ((HOJE - timedelta(days=400)).isoformat(), "08:00:00", "Backup manual criado por admin: velho.")])
        self.assertEqual([t[:30] for t in self._textos_da_tabela(self._tela("?periodo=hoje"))], ["Backup manual criado por admin"])
        self.assertEqual(len(self._textos_da_tabela(self._tela("?periodo=mes"))), 1)
        self.assertEqual(len(self._textos_da_tabela(self._tela("?periodo=semana"))), 1)
        self.assertEqual(len(self._textos_da_tabela(self._tela())), 2)

    def test_os_filtros_juntos(self):
        corpo = self._tela("?pessoa=operador&busca=cortesia&periodo=personalizado&periodo_inicio=2026-11-01&periodo_fim=2026-11-06")
        self._confere(corpo, "Pagamento do contrato C-100")
        self.assertIn("1 de 5 registros combinam com o filtro.", re.sub(r"\s+", " ", corpo))

    def test_lista_vazia_com_filtro_diz_o_que_fazer(self):
        corpo = self._tela("?busca=nada-disso")
        self.assertEqual(self._textos_da_tabela(corpo), [])
        self.assertIn("Nenhum registro combina com o filtro.", corpo)
        self.assertIn("Limpar filtros", corpo)
        self.assertIn("0 de 5 registros combinam com o filtro.", re.sub(r"\s+", " ", corpo))
        self.assertNotIn("Nenhuma ação sensível registrada ainda.", corpo)

    def test_registro_vazio_sem_filtro_mantem_a_mensagem_de_sempre(self):
        self._com_registro([])
        corpo = self._tela()
        self.assertIn("Nenhuma ação sensível registrada ainda.", corpo)
        self.assertNotIn("Nenhum registro combina", corpo)

    def test_o_marco_de_inicio_do_registro_continua_valendo(self):
        self._sql("INSERT INTO config (chave, valor) VALUES ('atividade_desde', '2026-11-09 00:00:00')")
        corpo = self._tela()
        self.assertEqual(len(self._textos_da_tabela(corpo)), 3)
        self.assertIn("Mostrando só o que aconteceu desde", corpo)
        self.assertEqual(len(self._textos_da_tabela(self._tela("?pessoa=admin"))), 1)       # o filtro parte do que o marco deixa ver
        self._sql("DELETE FROM config WHERE chave='atividade_desde'")

    def test_a_pagina_carrega_o_script_do_periodo(self):
        self.assertIn('src="/static/js/financeiro-periodo.js"', self._tela())


class TestCorteNasMaisRecentes(_Base):
    def test_mostra_as_mais_recentes_e_diz_quantas_sao(self):
        self._com_registro([("2026-10-01", f"{i // 60:02d}:{i % 60:02d}:00", f"Backup manual criado por admin: n{i:03d}.") for i in range(LIMITE_ATIVIDADE_RECENTE + 5)])
        corpo = self._tela()
        textos = self._textos_da_tabela(corpo)
        self.assertEqual(len(textos), LIMITE_ATIVIDADE_RECENTE)
        self.assertIn(f"n{LIMITE_ATIVIDADE_RECENTE + 4:03d}", textos[0])               # a mais recente primeiro
        self.assertNotIn("n000.", " ".join(textos))                                   # as 5 mais antigas ficaram de fora
        self.assertIn(f"Mostrando os {LIMITE_ATIVIDADE_RECENTE} mais recentes de {LIMITE_ATIVIDADE_RECENTE + 5}.", re.sub(r"\s+", " ", corpo))

    def test_o_filtro_alcanca_o_que_ficou_de_fora_do_corte(self):
        linhas = [("2026-10-01", f"{i // 60:02d}:{i % 60:02d}:00", f"Backup manual criado por admin: n{i:03d}.") for i in range(LIMITE_ATIVIDADE_RECENTE + 5)]
        linhas.insert(0, ("2026-09-01", "08:00:00", "Backup manual criado por admin: o mais velho de todos."))
        self._com_registro(linhas)
        corpo = self._tela("?busca=mais%20velho")
        self.assertEqual(len(self._textos_da_tabela(corpo)), 1)
        self.assertNotIn("corte-da-atividade", corpo)
        corpo = self._tela("?periodo=personalizado&periodo_inicio=2026-09-01&periodo_fim=2026-09-30")
        self.assertEqual(len(self._textos_da_tabela(corpo)), 1)

    def test_no_limite_exato_nao_diz_que_cortou(self):
        self._com_registro([("2026-10-01", f"{i // 60:02d}:{i % 60:02d}:00", f"Backup manual criado por admin: n{i:03d}.") for i in range(LIMITE_ATIVIDADE_RECENTE)])
        corpo = self._tela()
        self.assertEqual(len(self._textos_da_tabela(corpo)), LIMITE_ATIVIDADE_RECENTE)
        self.assertNotIn("corte-da-atividade", corpo)


class TestLinhasNovasDaAtividade(BaseComServidor):
    def _contrato(self, numero=None):
        r, loc = self._gerar(self._cliente(), [(self._equipamento(), 2, "semana")], numero=numero, inicio="2026-09-01T08:00", termino="2026-09-20T08:00")
        self.assertIsNotNone(loc, r.msg)
        return loc

    def _numero(self, loc):
        return self._um("SELECT numero_contrato FROM locacoes WHERE id=?", loc)

    def _atividade(self, chamada):
        """As linhas [ATIVIDADE] que o sistema escreveu durante `chamada()` (sem tocar o registro real: o logger é capturado)."""
        with self.assertLogs("locacao", level="WARNING") as capturado:
            logging_nada = __import__("logging").getLogger("locacao")
            logging_nada.warning("(marca de início do teste)")
            chamada()
        return [r.getMessage() for r in capturado.records if r.getMessage().startswith("[ATIVIDADE]")]

    def _status(self, loc, financeiro, **extra):
        return self._pedido("POST", f"/locacoes/{loc}/status", {"status_financeiro": financeiro, **extra})

    # ----------------------------------------------------------------- ajuste do pagamento
    def test_cortesia_deixa_linha_com_quem_fez_e_de_onde_para_onde(self):
        loc = self._contrato()
        linhas = self._atividade(lambda: self._status(loc, "cortesia"))
        self.assertEqual(linhas, [f"[ATIVIDADE] Pagamento do contrato {self._numero(loc)} ajustado por admin: de Pendente para Cortesia."])

    def test_cada_ajuste_manual_tem_o_seu_texto(self):
        for novo, rotulo in (("nao_aplicavel", "Não aplicável"), ("nao_recebido", "Não recebido"), ("cortesia", "Cortesia")):
            loc = self._contrato()
            linhas = self._atividade(lambda: self._status(loc, novo))
            self.assertEqual(len(linhas), 1, novo)
            self.assertIn(f"de Pendente para {rotulo}.", linhas[0])

    def test_voltar_do_ajuste_tambem_deixa_linha(self):
        loc = self._contrato()
        self._status(loc, "cortesia")
        linhas = self._atividade(lambda: self._status(loc, "pendente"))
        self.assertEqual(len(linhas), 1)
        self.assertIn("de Cortesia para Pendente.", linhas[0])

    def test_trocar_um_ajuste_por_outro(self):
        loc = self._contrato()
        self._status(loc, "cortesia")
        linhas = self._atividade(lambda: self._status(loc, "nao_aplicavel"))
        self.assertIn("de Cortesia para Não aplicável.", linhas[0])

    def test_sem_mudanca_nao_deixa_linha(self):
        loc = self._contrato()
        self._status(loc, "cortesia")
        self.assertEqual(self._atividade(lambda: self._status(loc, "cortesia")), [])
        loc2 = self._contrato()
        self.assertEqual(self._atividade(lambda: self._status(loc2, "pendente")), [])          # o contrato já estava Pendente

    def test_no_contrato_da_planilha_toda_mudanca_de_pagamento_deixa_linha(self):
        """No contrato antigo da planilha o pagamento é sempre escolhido à mão, também Pago, Pendente e Parcial (pedido do dono, 29/12/2026)."""
        loc = self._sql("INSERT INTO locacoes (cliente_id, origem, status_operacional, status_financeiro, numero_contrato) VALUES (?, 'migrado', 'encerrado', 'pendente', ?) RETURNING id",
                        self._cliente(), f"M-{self._n()}")[0][0]
        self.assertIn("de Pendente para Pago.", self._atividade(lambda: self._status(loc, "pago"))[0])
        self.assertIn("de Pago para Parcial.", self._atividade(lambda: self._status(loc, "parcial"))[0])
        linhas = self._atividade(lambda: self._status(loc, "cortesia"))
        self.assertIn("de Parcial para Cortesia.", linhas[0])

    def test_pedido_recusado_nao_deixa_linha(self):
        loc = self._contrato()
        self.assertEqual(self._atividade(lambda: self._status(loc, "inventado")), [])
        self.assertEqual(self._atividade(lambda: self._status(loc, "cortesia", situacao_manual="x")), [])
        self.assertEqual(self._um("SELECT status_financeiro FROM locacoes WHERE id=?", loc), "pendente")

    def test_com_pagamento_registrado_a_linha_diz_que_o_ajuste_foi_confirmado(self):
        loc = self._contrato()
        item = self._itens(loc)[0]
        r = self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", mov=[(item, 1, "semana")], valor_pago="20")
        self.assertEqual(r.tipo, "success", r.msg)
        self.assertEqual(self._atividade(lambda: self._status(loc, "cortesia")), [])           # sem confirmar: recusado, sem linha
        linhas = self._atividade(lambda: self._status(loc, "cortesia", confirmar_ajuste="1"))
        self.assertEqual(len(linhas), 1)
        self.assertIn("O contrato já tinha R$ 20,00 de pagamento registrado e o ajuste foi confirmado.", linhas[0])

    def test_nao_recebido_nao_fala_de_confirmacao(self):
        loc = self._contrato()
        item = self._itens(loc)[0]
        self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", mov=[(item, 1, "semana")], valor_pago="20")
        linhas = self._atividade(lambda: self._status(loc, "nao_recebido"))
        self.assertEqual(len(linhas), 1)
        self.assertNotIn("confirmado", linhas[0])

    # ----------------------------------------------------------------- ajuste da situação do contrato
    def test_ajuste_da_situacao_para_nao_aplicavel_e_de_volta(self):
        loc = self._contrato()
        linhas = self._atividade(lambda: self._status(loc, "pendente", situacao_manual="nao_aplicavel"))
        self.assertEqual(linhas, [f"[ATIVIDADE] Situação do contrato {self._numero(loc)} ajustada por admin: de Automático para Não aplicável."])
        linhas = self._atividade(lambda: self._status(loc, "pendente", situacao_manual="automatico"))
        self.assertEqual(linhas, [f"[ATIVIDADE] Situação do contrato {self._numero(loc)} ajustada por admin: de Não aplicável para Automático."])

    def test_situacao_sem_mudanca_ou_sem_o_campo_nao_deixa_linha(self):
        loc = self._contrato()
        self.assertEqual(self._atividade(lambda: self._status(loc, "pendente", situacao_manual="automatico")), [])
        self.assertEqual(self._atividade(lambda: self._status(loc, "pendente", situacao_manual="")), [])
        self.assertEqual(self._atividade(lambda: self._status(loc, "pendente")), [])            # formulário antigo, sem o campo
        self._status(loc, "pendente", situacao_manual="nao_aplicavel")
        self.assertEqual(self._atividade(lambda: self._status(loc, "pendente", situacao_manual="nao_aplicavel")), [])
        self.assertEqual(self._atividade(lambda: self._status(loc, "pendente")), [])            # sem o campo, o ajuste que existe fica como está

    def test_os_dois_ajustes_no_mesmo_envio_deixam_duas_linhas(self):
        loc = self._contrato()
        linhas = self._atividade(lambda: self._status(loc, "cortesia", situacao_manual="nao_aplicavel"))
        self.assertEqual(len(linhas), 2)
        self.assertIn("Pagamento do contrato", linhas[0])
        self.assertIn("Situação do contrato", linhas[1])

    # ----------------------------------------------------------------- a troca do valor pago
    def _contrato_com_relatorio(self, valor_pago="20"):
        loc = self._contrato()
        item = self._itens(loc)[0]
        numero = f"R-{self._n()}"
        r = self._relatorio(loc, "devolucao_parcial", numero, "2026-09-05T10:00", mov=[(item, 1, "semana")], valor_pago=valor_pago)
        self.assertEqual(r.tipo, "success", r.msg)
        rid = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? AND numero=?", loc, numero)
        return loc, rid, numero, item

    def _corrigir(self, loc, rid, numero, item, valor_pago):
        return self._editar_relatorio(loc, rid, "devolucao_parcial", numero, "2026-09-05T10:00", mov=[(item, 1, "semana")], valor_pago=valor_pago)

    def test_trocar_o_valor_pago_deixa_linha(self):
        loc, rid, numero, item = self._contrato_com_relatorio("20")
        linhas = self._atividade(lambda: self._corrigir(loc, rid, numero, item, "12,50"))
        self.assertEqual(linhas, [f"[ATIVIDADE] Valor pago do relatório {numero} do contrato {self._numero(loc)} alterado por admin: de R$ 20,00 para R$ 12,50."])
        self.assertEqual(self._um("SELECT valor_pago FROM relatorios_devolucao WHERE id=?", rid), 12.5)

    def test_zerar_o_valor_pago_deixa_linha(self):
        loc, rid, numero, item = self._contrato_com_relatorio("20")
        linhas = self._atividade(lambda: self._corrigir(loc, rid, numero, item, ""))
        self.assertEqual(len(linhas), 1)
        self.assertIn("de R$ 20,00 para R$ 0,00.", linhas[0])

    def test_incluir_um_valor_pago_que_nao_havia_deixa_linha(self):
        loc, rid, numero, item = self._contrato_com_relatorio("")
        linhas = self._atividade(lambda: self._corrigir(loc, rid, numero, item, "15,50"))
        self.assertEqual(len(linhas), 1)
        self.assertIn("de R$ 0,00 para R$ 15,50.", linhas[0])

    def test_corrigir_sem_mudar_o_valor_pago_nao_deixa_linha(self):
        loc, rid, numero, item = self._contrato_com_relatorio("20")
        self.assertEqual(self._atividade(lambda: self._corrigir(loc, rid, numero, item, "20")), [])
        self.assertEqual(self._atividade(lambda: self._corrigir(loc, rid, numero, item, "20,00")), [])
        loc2, rid2, numero2, item2 = self._contrato_com_relatorio("")
        self.assertEqual(self._atividade(lambda: self._corrigir(loc2, rid2, numero2, item2, "")), [])

    def test_correcao_recusada_nao_deixa_linha(self):
        loc, rid, numero, item = self._contrato_com_relatorio("20")
        linhas = self._atividade(lambda: self._corrigir(loc, rid, numero, item, "999999"))          # passa do que o relatório cobra, sem a confirmação
        self.assertEqual(linhas, [])
        self.assertEqual(self._um("SELECT valor_pago FROM relatorios_devolucao WHERE id=?", rid), 20)

    def test_criar_um_relatorio_com_pagamento_nao_e_troca(self):
        loc = self._contrato()
        item = self._itens(loc)[0]
        linhas = self._atividade(lambda: self._relatorio(loc, "devolucao_parcial", f"R-{self._n()}", "2026-09-05T10:00", mov=[(item, 1, "semana")], valor_pago="20"))
        self.assertEqual([l for l in linhas if "Valor pago" in l], [])

    # ----------------------------------------------------------------- a extração de quem fez
    def test_a_tela_acha_quem_fez_nas_linhas_novas(self):
        for texto in ("Pagamento do contrato C-1 ajustado por admin: de Pendente para Cortesia.", "Situação do contrato C-1 ajustada por operador: de Automático para Não aplicável.",
                      "Valor pago do relatório R-1 do contrato C-1 alterado por Maria das Dores: de R$ 20,00 para R$ 12,50."):
            self.assertIsNotNone(_PADRAO_USUARIO_NA_MENSAGEM.search(texto), texto)
        arquivo = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        arquivo.write("2026-11-11 10:00:00,000 WARNING [ATIVIDADE] Pagamento do contrato C-1 ajustado por admin: de Pendente para Cortesia.\n")
        arquivo.close()
        self.addCleanup(lambda: Path(arquivo.name).unlink(missing_ok=True))
        (linha,) = ler_atividade_recente(arquivo.name)
        self.assertEqual(linha["usuario"], "admin")


if __name__ == "__main__":
    unittest.main()
