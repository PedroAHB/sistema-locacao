"""Semente do retrato: dados do SISTEMA NOVO (contratos com devolução, remessa, troca, assistência, renovação, contas, caixa, OS, plano, horímetro), criados
pelas PRÓPRIAS rotas sobre o banco de teste. Os nomes começam com "AUD" e as datas são fixas, para a semente sair igual toda vez. Usa uma CÓPIA do banco
(a real, ou um banco novo com o catálogo de equipamentos): nunca o banco da empresa."""


def semear(amb):
    """Devolve a lista de passos que falharam (vazia = semente completa)."""
    pedido, sql, um = amb.pedido, amb.sql, amb.um
    falhas = []

    def passo(rotulo, r, esperado_tipo="success"):
        ok = r.status == 303 and (esperado_tipo is None or r.tipo == esperado_tipo)
        if not ok:
            falhas.append(f"{rotulo}: {r.status} {r.tipo} {(r.msg or r.texto[:100])}")
        return r

    if not um("SELECT COUNT(*) FROM equipamentos"):
        from catalogo_de_exemplo import seed   # mora ao lado (tools/retrato está no sys.path)
        seed()                               # banco novo: catálogo de exemplo (o sistema nasce com o catálogo vazio)
    passo("cliente PF", pedido("POST", "/clientes/novo", {"nome": "AUD Cliente PF", "tipo_pessoa": "PF", "cpf_cnpj": "111.444.777-35", "endereco": "Rua A, 10", "cidade": "Campinas",
                                                          "uf": "SP", "telefone": "(19) 99999-1234", "observacoes": "", "cep": "13010-000", "inscricao_identidade": ""}))
    passo("cliente PJ", pedido("POST", "/clientes/novo", {"nome": "AUD Construtora Ltda", "tipo_pessoa": "PJ", "cpf_cnpj": "11.222.333/0001-81", "endereco": "Av. B, 200", "cidade": "Campinas",
                                                          "uf": "SP", "telefone": "(19) 3241-0000", "observacoes": "", "cep": "", "inscricao_identidade": ""}))
    passo("fornecedor", pedido("POST", "/fornecedores/novo", {"razao_social": "AUD Oficina Mecânica", "nome_fantasia": "AUD Oficina", "cnpj_cpf": "", "telefone": "(19) 3500-1111", "email": "",
                                                              "endereco": "", "categoria": "Oficina", "observacoes": ""}))
    cpf = um("SELECT id FROM clientes WHERE nome='AUD Cliente PF'")
    cnpj = um("SELECT id FROM clientes WHERE nome='AUD Construtora Ltda'")
    forn = um("SELECT id FROM fornecedores WHERE razao_social='AUD Oficina Mecânica'")

    EQ = amb.com_apelidos({r["nome"]: r["id"] for r in sql("SELECT id, nome FROM equipamentos")})            # (o catálogo aceita o nome de antes e o de agora)
    for nome, quantidade in (("Cavaletes", 200), ("Roçadeira", 3), ("Plataformas Metálicas", 50)):
        sql("UPDATE equipamentos SET quantidade_total=? WHERE id=?", quantidade, EQ[nome], commit=True)
    roçadeira = EQ["Roçadeira"]
    passo("unidade B-AUD-1", pedido("POST", f"/equipamentos/{roçadeira}/unidades/novo", {"patrimonio": "B-AUD-1", "observacoes": "", "horimetro_ativo": "1", "horimetro_inicial": "100"}))
    passo("unidade B-AUD-2", pedido("POST", f"/equipamentos/{roçadeira}/unidades/novo", {"patrimonio": "B-AUD-2", "observacoes": "", "horimetro_ativo": "1", "horimetro_inicial": "50"}))
    u1 = um("SELECT id FROM equipamento_unidades WHERE patrimonio='B-AUD-1'")
    u2 = um("SELECT id FROM equipamento_unidades WHERE patrimonio='B-AUD-2'")
    passo("equipamento descartável", pedido("POST", "/equipamentos/novo", {"nome": "AUD Equip descartável", "categoria": "Teste", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo",
                                                                           "unidade": "unidade", "preco_diaria": "10", "preco_semana": "50", "preco_quinzena": "90", "preco_mes": "150",
                                                                           "preco_venda": "0", "quantidade_total": "", "valor_aquisicao": ""}))

    def gerar(numero, cliente, itens, ini="2026-09-01T08:00", fim="2026-10-01T08:00", desconto="0", acrescimo="0", frete="0"):
        d = {"cliente_id": cliente, "numero_contrato": numero, "obra_rua": "Rua da Obra, 1", "obra_bairro": "Centro", "obra_cidade": "Campinas", "obra_uf": "SP",
             "data_hora_inicio": ini, "data_hora_termino_prevista": fim, "desconto": desconto, "acrescimo": acrescimo, "frete": frete,
             "equipamento_id": [i[0] for i in itens], "quantidade": [i[1] for i in itens], "periodo": [i[2] for i in itens], "numero_controle": [i[3] if len(i) > 3 else "" for i in itens]}
        return pedido("POST", "/calculadora/gerar", d)

    passo("contrato K1", gerar("AUD-K1", cpf, [(EQ["Cavaletes"], 40, "diaria"), (roçadeira, 1, "semana", "B-AUD-1")]))
    passo("contrato K2", gerar("AUD-K2", cnpj, [(EQ["Plataformas Metálicas"], 10, "quinzena")], "2026-09-10T08:00", "2026-09-25T08:00"))
    passo("contrato K3", gerar("AUD-K3", cpf, [(EQ["Rodízios Giratórios"], 6, "mes"), (EQ["Compressor de Ar"], 1, "diaria")], "2026-08-20T08:00", "2026-09-20T08:00", desconto="10", frete="20"))
    k = {r["numero_contrato"]: r["id"] for r in sql("SELECT id, numero_contrato FROM locacoes WHERE origem='sistema' AND numero_contrato LIKE 'AUD-%'")}
    itens = {n: [dict(r) for r in sql("SELECT * FROM locacao_itens WHERE locacao_id=? ORDER BY id", i)] for n, i in k.items()}

    def rel(loc, tipo, numero, data, itens_rel=(), **extra):
        d = {"tipo": tipo, "numero_relatorio": numero, "data_hora": data, "responsavel_recebimento": "Teste", "condicao_equipamentos": "ok", "observacoes": "", "motivo": "",
             "valor_pago": "", "valor_manual": "", "data_hora_prevista_termino": "", "confirmar_valor_pago": "", "causa_provavel": "", "servico_realizado": "", "pecas_utilizadas": "",
             "resultado": "", "locacao_item_id": [i[0] for i in itens_rel], "quantidade": [i[1] for i in itens_rel], "periodo": [i[2] if len(i) > 2 else "" for i in itens_rel],
             "equipamento_substituto_id": [i[3] if len(i) > 3 else "" for i in itens_rel], "patrimonio_retirado": [i[4] if len(i) > 4 else "" for i in itens_rel],
             "patrimonio_novo": [i[5] if len(i) > 5 else "" for i in itens_rel], "novo_equipamento_id": [], "nova_quantidade": [], "novo_periodo": [], "novo_numero_controle": [],
             "horimetro_leitura": [], "confirmar_leitura": ""}
        d.update(extra)
        return pedido("POST", f"/locacoes/{loc}/relatorio/novo", d)

    k1, it1 = k["AUD-K1"], itens["AUD-K1"]
    passo("K1 devolução parcial", rel(k1, "devolucao_parcial", "AUD-R1", "2026-09-12T10:00", [(it1[0]["id"], 15)]))
    passo("K1 remessa de equipamento novo", rel(k1, "remessa", "AUD-R2", "2026-09-14T09:00", [], novo_equipamento_id=[EQ["Rodízios Giratórios"]], nova_quantidade=[8], novo_periodo=["diaria"],
                                                 novo_numero_controle=[""], data_hora_prevista_termino="2026-09-30T09:00"))
    passo("K1 assistência técnica", rel(k1, "assistencia_tecnica", "AUD-R3", "2026-09-16T11:00", [(it1[1]["id"], 1)], causa_provavel="óleo", servico_realizado="troca de óleo"))
    passo("K1 troca parcial", rel(k1, "troca_parcial", "AUD-R4", "2026-09-18T11:00", [(it1[0]["id"], 5, "", EQ["Plataformas Metálicas"], "", "")]))
    k2, k3 = k["AUD-K2"], k["AUD-K3"]
    passo("K2 renovação", pedido("POST", f"/locacoes/{k2}/renovar", {"periodo": "quinzena", "vezes": "1"}))
    it3 = itens["AUD-K3"]
    passo("K3 devolução total", rel(k3, "devolucao_total", "AUD-R5", "2026-09-21T10:00", [(it3[0]["id"], it3[0]["quantidade"]), (it3[1]["id"], it3[1]["quantidade"])], valor_pago="100"))

    for n in ("AUD-K1", "AUD-K2", "AUD-K3"):
        cs = [dict(r) for r in sql("SELECT * FROM contas_receber WHERE locacao_id=? ORDER BY id", k[n])]
        if cs:
            passo(f"pagamento parcial {n}", pedido("POST", f"/financeiro/receber/{cs[0]['id']}/pagamento", {"valor": "50", "forma_pagamento": "PIX", "responsavel": "Maria", "data_hora": "2026-09-20T10:00"}))
    passo("conta a receber avulsa", pedido("POST", "/financeiro/receber/novo", {"cliente_id": cnpj, "descricao": "AUD avulsa", "valor": "300", "vencimento": "2026-10-20", "forma_pagamento": "Boleto", "locacao_id": ""}))
    passo("conta a pagar", pedido("POST", "/financeiro/pagar/novo", {"fornecedor_id": forn, "descricao": "AUD peça", "valor": "400", "vencimento": "2026-10-10", "categoria": "Manutenção"}))
    cp = um("SELECT id FROM contas_pagar WHERE descricao='AUD peça'")
    passo("pagamento parcial conta a pagar", pedido("POST", f"/financeiro/pagar/{cp}/pagamento", {"valor": "100", "forma_pagamento": "TED", "responsavel": "Renato", "data_hora": "2026-09-22T10:00"}))
    passo("lançamento avulso no caixa", pedido("POST", "/financeiro/movimentacao/novo", {"tipo": "entrada", "valor": "75", "data": "2026-09-23", "categoria": "Venda", "descricao": "AUD sucata"}))

    passo("OS corretiva", pedido("POST", "/manutencao/os/nova", {"equipamento_id": roçadeira, "unidade_id": u2, "quantidade": "1", "tipo": "corretiva", "prioridade": "alta", "problema": "não liga",
                                                                "data_abertura": "2026-09-25", "horimetro_abertura": "55", "origem_os": "", "confirmar_leitura": "1"}))
    os_id = um("SELECT id FROM manutencao_os ORDER BY id DESC LIMIT 1")
    passo("custo da OS com conta a pagar", pedido("POST", f"/manutencao/os/{os_id}/custos", {"categoria": "pecas", "valor": "80", "descricao": "vela", "gerar_conta": "1", "fornecedor_id": forn,
                                                                                          "vencimento": "2026-10-15"}))
    passo("plano preventivo", pedido("POST", "/manutencao/planos/novo", {"equipamento_id": roçadeira, "unidade_id": u1, "nome": "Troca de óleo", "intervalo_horas": "100", "intervalo_meses": "",
                                                                         "data_limite": "", "base_horimetro": "100", "base_data": "2026-09-01", "aviso_horas": "", "aviso_dias": "", "observacoes": "",
                                                                         "intervalo_dias_campo": ""}))
    passo("leitura de horímetro", pedido("POST", f"/manutencao/unidades/{u1}/leitura", {"leitura": "130", "data_leitura": "2026-09-26", "responsavel": "Teste", "observacoes": "",
                                                                                         "confirmar_leitura": "1"}))
    return falhas
