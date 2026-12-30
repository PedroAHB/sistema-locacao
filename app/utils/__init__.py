"""Funções de apoio do sistema, divididas por assunto em módulos deste pacote. Este arquivo (a "fachada") só junta tudo de volta: `from app.utils import nome`
continua funcionando para qualquer nome, como quando isto era um arquivo só.

Camadas (cada módulo só usa os que vêm antes nesta lista):
- guia_da_revisao    — o que cada motivo da Fila de revisão quer dizer e o que fazer (só texto e dados; não usa ninguém);
- semelhanca         — o quanto dois textos se parecem: sugestão de equipamento e grupos de grafias parecidas (só conta; não usa ninguém);
- apresentacao       — como as telas, os CSV e os endereços mostram as coisas (formatos, rótulos, filtros, mensagens, contexto das páginas);
- cadastros          — clientes, fornecedores e equipamentos: documentos, telefones, e-mail, CEP, duplicidade e exclusão de equipamento;
- cobranca           — preço por período e a cobrança das devoluções (diária, semana, quinzena, mês);
- contratos          — o contrato em si: status, cronologia dos relatórios, saldo em campo, acessórios, pendências de revisão e restrição do cliente;
- uniao_de_clientes  — unir dois cadastros de cliente e desfazer a união (usa cadastros e contratos);
- estoque            — equipamentos em campo: uso, estoque, patrimônios, situação e histórico das unidades;
- contas_do_contrato — o dinheiro do contrato: valor, contas a receber, recebimentos e parcelas.

Se for acrescentar uma função nova, ponha no módulo do assunto dela; `tests/test_pacote_utils.py` confere que a fachada e as camadas continuam em ordem.
"""

from app.utils.guia_da_revisao import (
    CATEGORIAS, GUIA, GUIA_PADRAO, DECISAO_ACESSORIO, DECISAO_SEM_SENTIDO, DECISAO_HISTORICO, DECISOES_DO_ITEM, guia_do_motivo, motivos_por_categoria, MOTIVO_ITEM_NAO_MAPEADO, MOTIVO_CONTRATO_COM_PENDENCIA, MOTIVO_SEM_DATA,
    MOTIVO_SEM_NUMERO, MOTIVO_SEM_ITENS, MOTIVO_ANO_DESTOA, MOTIVO_ITEM_INVALIDO, MOTIVO_DUPLICADO, MOTIVO_DOCUMENTO_DE_OUTRO, MOTIVO_CONTRATO_REPETIDO, MOTIVO_TIPO_TROCADO,
    MOTIVO_NOME_LONGO, MOTIVO_CLIENTE_SEM_DOCUMENTO, MOTIVO_SEM_PRECO_DE_VENDA,
)  # noqa: F401
from app.utils.semelhanca import (
    LIMITE_DA_SUGESTAO, LIMITE_DO_BEM_PARECIDO, LIMITE_DO_GRUPO, LIMITE_DE_TEXTOS_COMPARADOS, LIMITE_DE_CONTAS_CUIDADOSAS, LIMITE_DE_SUGESTOES, FOLGA_DO_SEGUNDO, palavras_do_texto, numeros_do_texto, pontos_de_semelhanca,
    numeros_em_conflito, sugerir, agrupar_textos,
)  # noqa: F401
from app.utils.apresentacao import (
    CAMPOS_DO_NUMERO, SEM_NUMERO, numero_do_contrato, numero_do_contrato_sql, fmt_moeda, fmt_inteiro, fmt_decimal, plural, fmt_data, fmt_data_hora, intervalo_periodo, lan_ip, endereco_rede_local, STATUS_LABELS, FINANCEIRO_PILL, FINANCEIRO_LABELS,
    EQUIPAMENTO_STATUS_LABELS, rotulo_da_situacao_do_equipamento, CONTA_STATUS_LABELS, ENTIDADE_TIPO_LABELS, marcou, pagina_valida, redirect_msg, url_com_aviso, json_para_tela, celula_de_csv, flash_ctx, resolver_ordenacao,
    th_sort, _PADRAO_LINHA_ATIVIDADE, _PADRAO_USUARIO_NA_MENSAGEM, LIMITE_ATIVIDADE_RECENTE, arquivo_da_atividade, com_quem_fez, usuario_do_pedido, anotar_na_atividade, o_que_mudou, ler_atividade_recente, filtrar_atividade, base_ctx,
)  # noqa: F401
from app.utils.cadastros import (
    normalizar_documento, classificar_documentos_duplicados, cadastro_com_mesmo_documento, cliente_com_mesmo_documento, fornecedor_com_mesmo_documento, equipamento_com_mesmo_nome,
    categorias_dos_equipamentos, categoria_na_grafia_cadastrada,
    _com_numero, _lista_em_texto, vinculos_do_equipamento, motivo_para_nao_excluir_equipamento, aviso_de_exclusao_do_equipamento,
    excluir_equipamento, _RE_TELEFONE_DDD, _RE_EMAIL, validar_documento, LIMITE_INSCRICAO_IDENTIDADE,
    validar_inscricao_identidade, validar_cep, formatar_cep, formatar_documento, SO_NUMEROS_E_SINAIS, MINIMO_DE_DIGITOS, sem_pontuacao_sql, digitos_da_busca,
    validar_email, partes_telefone, formatar_telefone, link_whatsapp, telefones_do_cliente, telefones_cadastrados,
    salvar_telefone, linhas_dos_telefones, ultimos_digitos_do_telefone, digitos_verificadores_conferem,
)  # noqa: F401
from app.utils.cobranca import (
    PERIODOS, calcular_valor_item, equipamento_em_cortesia, item_em_cortesia, PERIODO_DIAS, _NOME_PERIODO, _CHAVES_PRECO, _TIPOS_CONSUMO, TIPOS_COBRADOS,
    _para_datetime, dias_cobrados, _add_meses, _meses_e_sobra, valor_por_dias, snapshot_precos, _precos_gravados, _lotes_do_substituto,
    calcular_valores_devolucoes, recalcular_valores_devolucoes, valor_relatorio, valor_do_contrato_com,
    calcular_renovacao, dia_de_ancora_da_renovacao, novo_termino_da_renovacao, valor_da_renovacao,
    contar_devolucoes_cobradas, movimentacao_que_leva_os_extras, MINIMO_PARA_O_LOTE, contratos_em_lote, linhas_do_contrato,
)  # noqa: F401
from app.utils.contratos import (
    FINANCEIRO_MOTIVO_RESTRICAO, aplicar_restricao_por_financeiro, DESCONTO_ALTO_PERCENTUAL, validar_valores_do_contrato, PENDENCIA_DATA,
    LIMITE_QUANTIDADE_ACESSORIO, acessorios_do_contrato, acessorios_para_a_calculadora, ler_acessorios_do_formulario, gravar_acessorios, gravar_acessorios_da_remessa,
    PENDENCIA_CLIENTE, PENDENCIA_PREFIXO, EM_BRANCO, valor_do_original, detalhe_da_pendencia_da_locacao, validar_data_do_contrato_antigo,
    resolver_pendencia_da_locacao, atualizar_revisao_da_locacao, atualizar_revisao_do_cliente, atualizar_revisao_depois_de_resolver,
    MOTIVO_MINIMO_EXCECAO, verificar_restricao_do_cliente, gravar_excecao_de_restricao, somar_excecao_de_restricao, SQL_SALDOS, SQL_EM_POSSE_DO_ITEM, sql_em_posse, sql_devolvido, sql_com_defeito, status_efetivo_sql, status_do_contrato, TIPOS_RELATORIO, AJUDA_DOS_TIPOS_RELATORIO,
    violacoes_de_cronologia, validar_cronologia_dos_relatorios, calcular_saldo_locacao, contrato_totalmente_devolvido, rebaixar_total_sem_cobertura,
    sincronizar_encerramento, locacao_com_cliente, ids_dos_contratos_nao_devolvidos, quantos_nao_devolvidos_vencidos,
    resolver_pendencias_do_contrato, itens_abertos_sem_equipamento, gravar_data_do_contrato_migrado, gravar_numero_do_contrato_migrado, ligar_itens_ao_equipamento, marcar_pendencias_resolvidas,
    reabrir_pendencias_resolvidas,
)  # noqa: F401
from app.utils.uniao_de_clientes import (
    PREENCHE_SE_VAZIO, ROTULOS_DOS_CAMPOS, LIMITE_DAS_OBSERVACOES_DO_OUTRO, LIMITE_DE_DIGITOS_DIFERENTES, documentos_parecidos, documentos_permitem_unir, previa_da_uniao, unir_clientes, desfazer_uniao, unioes_recentes, uniao_do_cadastro_que_saiu,
)  # noqa: F401
from app.utils.estoque import (
    calcular_uso_equipamentos, equip_json_com_uso, equip_com_uso, itens_acima_do_estoque, validar_estoque, registrar_excecao_de_estoque,
    _unidades_trocadas_em_posse, mapa_patrimonios_em_posse, patrimonios_em_posse, status_atual_unidade, equipamentos_com_unidades,
    unidades_para_selecao, validar_patrimonios, situacao_equipamentos, contar_equipamentos_disponiveis, historico_unidade_equipamento,
    permanencias_da_unidade, dias_em_campo,
)  # noqa: F401
from app.utils.contas_do_contrato import (
    DO_CONTRATO_NO_CAIXA, STATUS_FINANCEIRO_MANUAIS, pagamento_registrado_no_contrato, excluir_locacao, recalcular_cobranca_do_contrato, valor_realizado_do_contrato,
    calcular_financeiro_locacao, valor_pago_no_contrato, valor_disponivel_para_pagamento, composicao_valor_contrato, valor_exibicao_locacao, valores_de_exibicao, MINIMO_PARA_CALCULAR_EM_LOTE, MINIMO_PARA_LER_TODOS,
    parcelas_lancadas_a_mao, recusa_parcelas_acima_do_contrato, aviso_de_parcelas_acima_do_contrato, recalcular_valor_total_contrato,
    total_em_aberto, total_vencido, saldo_receber_por_cliente, acompanhar_vencimento, recebido_na_conta, valor_livre_do_contrato,
    sincronizar_conta_receber_contrato, _contrato_aceita_conta, lancar_conta_do_contrato, registrar_recebimento_do_contrato,
    editar_conta_do_contrato, saldo_a_receber_do_contrato, saldos_a_receber_dos_contratos, marcar_nao_devolvido, cancelar_conta_do_contrato, excluir_conta_a_receber,
    lancar_entrada_no_caixa, contrato_so_de_cortesia, zero_decidido, cobranca_do_nao_devolvido,
    CATEGORIA_DEVOLUCAO_AO_CLIENTE, contratos_com_pagamento_a_mais, devolvido_ao_cliente, lancamentos_do_contrato, pago_a_mais_do_contrato, registrar_devolucao_ao_cliente,
)  # noqa: F401
