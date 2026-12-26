"""Os planos de manutenção não atrasam as telas quando o banco cresce (26/12/2026).

O menu lateral de toda tela conta as manutenções vencidas e próximas, e essa conta avalia cada plano ativo. Sem índice pelo patrimônio, cada plano lia todos os itens e todos os movimentos de
contrato: com 20 mil contratos e 150 planos, cada tela demorava 0,7 s a mais. Aqui se confere que nenhuma consulta da conta lê uma dessas tabelas inteira, mesmo quando nenhuma OS está ligada a um
plano (aí o índice comum de plano_id parece inútil ao SQLite e ele lia todas as OS concluídas: por isso o índice só das preenchidas).

Rodar com:
    python -m unittest tests.test_planos_de_manutencao_com_indice
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

import app.database as database_mod
from app.manutencao import planos_avaliados

INDICES = {"idx_locacao_itens_numero_controle": "locacao_itens", "idx_relatorio_mov_patrimonio_novo": "relatorio_movimentacoes", "idx_manutencao_os_plano_preenchido": "manutencao_os"}


class TestPlanosComIndice(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.arquivo = Path(self._tmp.name) / "teste.db"
        database_mod.atualizar_esquema_do_arquivo(self.arquivo)
        c = self.conn = sqlite3.connect(self.arquivo)
        c.row_factory = sqlite3.Row
        self.addCleanup(c.close)
        c.execute("INSERT INTO equipamentos (id, nome) VALUES (900, 'Betoneira')")
        c.executemany("INSERT INTO equipamento_unidades (id, equipamento_id, patrimonio) VALUES (?, 900, ?)", [(i, f"P{i}") for i in range(1, 11)])
        c.executemany("INSERT INTO locacoes (id, origem, numero_contrato, data_hora_inicio, status_operacional) VALUES (?, 'sistema', ?, '2026-11-01 08:00', 'aberto')", [(i, f"N{i}") for i in range(1, 301)])
        c.executemany("INSERT INTO locacao_itens (id, locacao_id, descricao_original, quantidade, numero_controle) VALUES (?, ?, 'x', 1, ?)", [(i, i, f"P{i}" if i < 6 else None) for i in range(1, 301)])
        c.executemany("INSERT INTO relatorios_devolucao (id, locacao_id, tipo, numero, data_hora_devolucao) VALUES (?, ?, 'troca_parcial', ?, '2026-11-11 08:00')", [(i, i, f"R{i}") for i in range(1, 301)])
        c.executemany("INSERT INTO relatorio_movimentacoes (relatorio_id, locacao_item_id, quantidade, patrimonio_novo) VALUES (?, ?, 1, ?)", [(i, i, "P9" if i == 9 else None) for i in range(1, 301)])
        c.executemany("INSERT INTO manutencao_os (numero, equipamento_id, tipo, status, data_abertura, data_conclusao) VALUES (?, 900, 'corretiva', ?, '2026-01-01', '2026-01-02')",
                      [(f"O{i}", ("aberta", "em_analise", "cancelada")[i % 3] if i % 5 == 0 else "concluida") for i in range(300)])
        c.executemany("INSERT INTO manutencao_planos (equipamento_id, unidade_id, nome, intervalo_dias_campo, base_data) VALUES (900, ?, 'Revisão', 30, '2026-10-01')", [(i,) for i in range(1, 11)])
        c.commit()
        c.execute("ANALYZE")                    # as estatísticas que o "PRAGMA optimize" da abertura guarda
        c.commit()

    def test_nenhuma_consulta_da_conta_le_a_tabela_inteira(self):
        feitas = set()
        self.conn.set_trace_callback(feitas.add)
        planos = planos_avaliados(self.conn, "2026-12-26", so_ativos=True)
        self.conn.set_trace_callback(None)
        self.assertEqual({p["patrimonio"]: p["avaliacao"]["dias_em_campo"] for p in planos}, {**{f"P{i}": 10 for i in range(1, 6)}, "P6": 0, "P7": 0, "P8": 0, "P9": 45, "P10": 0})
        ruins = [passo["detail"] for consulta in feitas if consulta.lstrip().upper().startswith("SELECT") for passo in self.conn.execute("EXPLAIN QUERY PLAN " + consulta)
                 if passo["detail"].startswith(("SCAN rm", "SCAN li", "SCAN l ", "SCAN r ", "SCAN manutencao_os")) or "idx_manutencao_os_status" in passo["detail"] or "idx_locacoes_origem_status_op" in passo["detail"]]
        self.assertEqual(ruins, [])

    def test_o_banco_que_ja_existia_ganha_os_indices_ao_abrir(self):
        for nome in INDICES:
            self.conn.execute(f"DROP INDEX IF EXISTS {nome}")
        self.conn.commit()
        database_mod.atualizar_esquema_do_arquivo(self.arquivo)
        achados = dict(self.conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index'").fetchall())
        self.assertEqual({n: achados.get(n) for n in INDICES}, INDICES)


if __name__ == "__main__":
    unittest.main()
