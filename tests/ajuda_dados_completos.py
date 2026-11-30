"""Dados de teste para as telas: um cadastro de cada coisa (cliente com telefone, fornecedor, equipamentos com e sem unidade, contrato com relatório e
renovação, contas a receber e a pagar, lançamento do caixa, pendência da Fila, ordem de serviço com custo, plano de manutenção e um backup), montado pelas
PRÓPRIAS rotas do sistema sobre o banco temporário de BaseComServidor. Não é um teste: o nome não começa com "test".

Uso (dentro de uma classe que herda de BaseComServidor):
    ids = montar_dados(self)        # devolve {"cli": ..., "loc": ..., "rel": ..., ...}
"""
import app.backup as backup_mod
import app.database as database_mod
from app.routers import config as config_router

CHAVES = ("cli", "tel", "forn", "equip", "unid", "equip_c", "loc", "item", "rel", "ren", "cr", "cr_avulsa", "cp", "mov", "pend", "os", "custo", "plano", "backup", "loc_mig")


def apontar_backups_para(teste, pasta):
    """Faz o sistema de teste guardar os backups em `pasta` (e não na pasta do sistema)."""
    from unittest import mock
    for modulo, alvo, valor in ((backup_mod, "DB_PATH", database_mod.DB_PATH), (backup_mod, "BACKUP_DIR", pasta), (config_router, "DB_PATH", database_mod.DB_PATH),
                                (config_router, "DATA_DIR", database_mod.DATA_DIR), (config_router, "BACKUP_DIR", pasta)):
        p = mock.patch.object(modulo, alvo, valor)
        p.start()
        teste.addCleanup(p.stop)


def montar_dados(t):
    """Cria os dados pelas rotas e devolve o dicionário de ids (veja CHAVES). `t` é o teste (BaseComServidor)."""
    ids = {}
    ids["cli"] = t._cliente(f"Cliente Telas {t._n()}")
    t._sql("INSERT INTO cliente_telefones (cliente_id, telefone) VALUES (?, '(19) 99999-1234')", ids["cli"])
    ids["tel"] = t._um("SELECT id FROM cliente_telefones WHERE cliente_id=?", ids["cli"])
    ids["forn"] = t._sql("INSERT INTO fornecedores (razao_social) VALUES (?) RETURNING id", f"Oficina Telas {t._n()}")[0][0]

    # equipamento com unidade (horímetro ligado) para a ficha da unidade, as OS e os planos; outro, sem unidade, para os contratos
    ids["equip"] = t._equipamento(nome=f"Gerador Telas {t._n()}")
    r = t._pedido("POST", f"/equipamentos/{ids['equip']}/unidades/novo", {"patrimonio": f"G-{t._n()}", "observacoes": "", "horimetro_ativo": "1", "horimetro_inicial": "100"})
    assert r.tipo == "success", r.msg
    ids["unid"] = t._um("SELECT id FROM equipamento_unidades WHERE equipamento_id=?", ids["equip"])
    ids["equip_c"] = t._equipamento(nome=f"Cavalete Telas {t._n()}")

    # contrato do sistema, com relatório de devolução parcial e uma renovação
    r, ids["loc"] = t._gerar(ids["cli"], [(ids["equip_c"], 10, "diaria")], numero=f"T-{t._n()}")
    assert r.tipo == "success", r.msg
    ids["item"] = t._itens(ids["loc"])[0]
    r = t._relatorio(ids["loc"], "devolucao_parcial", f"TR-{t._n()}", "2026-09-05T10:00", [(ids["item"], 2)])
    assert r.tipo in ("success", "warning"), r.msg
    ids["rel"] = t._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=? ORDER BY id LIMIT 1", ids["loc"])
    r = t._pedido("POST", f"/locacoes/{ids['loc']}/renovar", {"periodo": "semana", "vezes": "1"})
    assert r.tipo == "success", r.msg
    ids["ren"] = t._um("SELECT id FROM locacao_renovacoes WHERE locacao_id=? ORDER BY id DESC LIMIT 1", ids["loc"])

    # um contrato migrado (da planilha) com pendência na Fila de revisão
    ids["loc_mig"] = t._sql("INSERT INTO locacoes (cliente_id, numero_original, origem, data_evento, status_revisao) VALUES (?, ?, 'migrado', '2020-05-01', 'pendente') RETURNING id",
                            ids["cli"], f"Contrato {t._n()}")[0][0]
    t._sql("INSERT INTO locacao_itens (locacao_id, descricao_original, quantidade) VALUES (?, 'Talhadeira', 1)", ids["loc_mig"])
    ids["pend"] = t._sql("INSERT INTO revisao_pendente (entidade_tipo, entidade_id, motivo, detalhes) VALUES ('locacao', ?, 'Contrato migrado com pendência', 'x') RETURNING id",
                         ids["loc_mig"])[0][0]

    # financeiro
    ids["cr"] = t._um("SELECT id FROM contas_receber WHERE locacao_id=? AND automatica=1", ids["loc"])
    r = t._pedido("POST", "/financeiro/receber/novo", {"cliente_id": ids["cli"], "descricao": "avulsa", "valor": "50", "vencimento": "2026-10-30", "forma_pagamento": "", "locacao_id": ""})
    assert r.tipo == "success", r.msg
    ids["cr_avulsa"] = t._um("SELECT id FROM contas_receber WHERE descricao='avulsa'")
    r = t._pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": ids["forn"], "descricao": "peça", "valor": "70", "vencimento": "2026-10-30", "categoria": "Peças"})
    assert r.tipo == "success", r.msg
    ids["cp"] = t._um("SELECT id FROM contas_pagar WHERE descricao='peça'")
    r = t._pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "30", "data": "2026-09-30", "categoria": "Venda", "descricao": "caixa avulso"})
    assert r.tipo == "success", r.msg
    ids["mov"] = t._um("SELECT id FROM movimentacoes WHERE descricao='caixa avulso'")

    # manutenção: uma OS (com custo) e um plano preventivo na unidade
    r = t._pedido("POST", "/manutencao/os/nova", {"equipamento_id": ids["equip"], "unidade_id": ids["unid"], "tipo": "corretiva", "problema": "não liga", "quantidade": "1"})
    assert r.tipo == "success", r.msg
    ids["os"] = int(r.caminho.rsplit("/", 1)[1])
    r = t._pedido("POST", f"/manutencao/os/{ids['os']}/custos", {"categoria": "pecas", "valor": "20", "descricao": "vela", "gerar_conta": "", "fornecedor_id": "", "vencimento": ""})
    assert r.tipo == "success", r.msg
    ids["custo"] = t._um("SELECT id FROM manutencao_custos WHERE os_id=?", ids["os"])
    r = t._pedido("POST", "/manutencao/planos/novo", {"equipamento_id": ids["equip"], "unidade_id": ids["unid"], "nome": "Troca de óleo", "intervalo_horas": "", "intervalo_meses": "6",
                                                       "data_limite": "", "base_horimetro": "", "base_data": "", "aviso_horas": "", "aviso_dias": "", "observacoes": "",
                                                       "intervalo_dias_campo": ""})
    assert r.tipo == "success", r.msg
    ids["plano"] = t._um("SELECT id FROM manutencao_planos WHERE unidade_id=?", ids["unid"])

    # um backup para a lista de Configurações
    r = t._pedido("POST", "/config/backup")
    assert r.tipo == "success", r.msg
    ids["backup"] = r.msg.split("Backup criado: ")[1].strip()
    return ids
