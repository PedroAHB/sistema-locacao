-- Sistema de Locação — esquema do banco local (SQLite)
-- Convenção: datas em ISO-8601 (YYYY-MM-DD), valores monetários em REAL (reais, com centavos).

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo_pessoa TEXT NOT NULL DEFAULT 'PENDENTE' CHECK (tipo_pessoa IN ('PF','PJ','PENDENTE')),
    nome TEXT NOT NULL,
    nome_original TEXT,
    apelido TEXT,
    cpf_cnpj TEXT,
    documento_original TEXT,
    endereco TEXT,
    cidade TEXT,
    uf TEXT,
    cep TEXT,                                      -- opcional, sempre guardado como 00000-000
    inscricao_identidade TEXT,                     -- opcional: inscrição estadual (empresa) ou identidade/RG (pessoa física), texto livre
    observacoes TEXT,
    restricao INTEGER NOT NULL DEFAULT 0,          -- 1 = "não alugar mais" (vindo da planilha ou marcado manualmente)
    restricao_motivo TEXT,
    status_revisao TEXT NOT NULL DEFAULT 'confirmado' CHECK (status_revisao IN ('confirmado','pendente')),
    ativo INTEGER NOT NULL DEFAULT 1,
    origem TEXT NOT NULL DEFAULT 'sistema' CHECK (origem IN ('migrado','sistema')),
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_clientes_nome ON clientes(nome);
CREATE INDEX IF NOT EXISTS idx_clientes_cpf_cnpj ON clientes(cpf_cnpj);

CREATE TABLE IF NOT EXISTS cliente_telefones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
    telefone TEXT NOT NULL,
    nota TEXT
);
CREATE INDEX IF NOT EXISTS idx_cliente_telefones_cliente ON cliente_telefones(cliente_id);

CREATE TABLE IF NOT EXISTS equipamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    categoria TEXT,
    tipo_negocio TEXT NOT NULL DEFAULT 'locacao' CHECK (tipo_negocio IN ('locacao','venda')),
    tipo_precificacao TEXT CHECK (tipo_precificacao IN ('pacote_periodo','por_peca_dia', NULL)),
    unidade TEXT NOT NULL DEFAULT 'peça',
    preco_diaria REAL,
    preco_semana REAL,
    preco_quinzena REAL,
    preco_mes REAL,
    preco_venda REAL,                               -- para tipo_negocio = 'venda'
    patrimonio TEXT,
    valor_aquisicao REAL,                           -- valor físico/de compra do equipamento, para controle de inventário
    quantidade_total INTEGER,
    status TEXT NOT NULL DEFAULT 'disponivel' CHECK (status IN ('disponivel','alugado','manutencao','indisponivel','inativo')),
    observacoes TEXT,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_equipamentos_nome ON equipamentos(nome);

CREATE TABLE IF NOT EXISTS equipamento_preco_historico (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipamento_id INTEGER NOT NULL REFERENCES equipamentos(id) ON DELETE CASCADE,
    preco_diaria REAL, preco_semana REAL, preco_quinzena REAL, preco_mes REAL, preco_venda REAL,
    vigente_desde TEXT NOT NULL,
    registrado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Unidade física individual de um tipo de equipamento (ex.: o gerador de nº de
-- patrimônio "GER-014", dentro do tipo "Gerador 5 kVA"). Cadastro opcional
-- por equipamento — tipos mais simples (ex.: peças de cavalete) continuam controlados
-- só por quantidade_total, sem precisar de uma linha aqui por unidade. Onde essa
-- unidade está agora e o que já aconteceu com ela nunca ficam guardados aqui — são
-- calculados a partir de locacao_itens.numero_controle e
-- relatorio_movimentacoes.patrimonio_retirado/patrimonio_novo (ver
-- historico_unidade_equipamento em app/utils.py), que já são os campos onde o
-- patrimônio de uma unidade enviada é digitado no dia a dia.
CREATE TABLE IF NOT EXISTS equipamento_unidades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipamento_id INTEGER NOT NULL REFERENCES equipamentos(id) ON DELETE CASCADE,
    patrimonio TEXT NOT NULL,
    observacoes TEXT,
    ativo INTEGER NOT NULL DEFAULT 1,
    -- horímetro é opt-in por unidade (decidido caso a caso, não por tipo de
    -- equipamento) — só o grupo que a empresa escolher acompanhar liga isso.
    -- Campo simples: guarda só a leitura atual e quando foi atualizada, sem
    -- histórico de leituras anteriores.
    horimetro_ativo INTEGER NOT NULL DEFAULT 0,
    horimetro_atual REAL,
    horimetro_atualizado_em TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_equipamento_unidades_patrimonio ON equipamento_unidades(patrimonio);
CREATE INDEX IF NOT EXISTS idx_equipamento_unidades_equipamento ON equipamento_unidades(equipamento_id);

-- ---------------------------------------------------------------------------
-- MANUTENÇÃO — tudo ligado ao cadastro de equipamentos que já existe (nada de
-- cadastro paralelo). O que é sempre calculado na hora, nunca guardado aqui:
-- situação de um plano preventivo (próxima/vencida/em dia), status de
-- manutenção de uma unidade, custo total, horas desde a última manutenção.
-- ---------------------------------------------------------------------------

-- Histórico de leituras do horímetro de uma unidade individual. A coluna
-- equipamento_unidades.horimetro_atual continua sendo a leitura mais recente
-- (mantida em sincronia por app/manutencao.py:registrar_leitura).
CREATE TABLE IF NOT EXISTS horimetro_leituras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    unidade_id INTEGER NOT NULL REFERENCES equipamento_unidades(id) ON DELETE CASCADE,
    leitura REAL NOT NULL CHECK (leitura >= 0),
    data_leitura TEXT NOT NULL,                      -- 'YYYY-MM-DD'
    responsavel TEXT,                                 -- quem fez a leitura
    observacoes TEXT,
    origem TEXT NOT NULL DEFAULT 'manual' CHECK (origem IN ('manual','os','inicial')),
    os_id INTEGER REFERENCES manutencao_os(id) ON DELETE SET NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_horimetro_leituras_unidade ON horimetro_leituras(unidade_id, data_leitura);

-- Plano de manutenção preventiva. Pode ser por horímetro (intervalo_horas),
-- por dias em campo (intervalo_dias_campo: dias em que a unidade esteve com clientes, pelos
-- contratos — a base de uso de quem não tem horímetro), por tempo (intervalo_meses), por uma
-- data específica (data_limite) ou uma combinação — vale o critério que chegar primeiro.
-- base_horimetro/base_data dizem quando foi a última manutenção feita ANTES do plano
-- existir; depois disso, a referência passa a ser a última OS concluída ligada ao plano.
CREATE TABLE IF NOT EXISTS manutencao_planos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipamento_id INTEGER NOT NULL REFERENCES equipamentos(id) ON DELETE CASCADE,
    unidade_id INTEGER REFERENCES equipamento_unidades(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,
    intervalo_horas REAL CHECK (intervalo_horas IS NULL OR intervalo_horas > 0),
    intervalo_meses INTEGER CHECK (intervalo_meses IS NULL OR intervalo_meses > 0),
    intervalo_dias_campo INTEGER CHECK (intervalo_dias_campo IS NULL OR intervalo_dias_campo > 0),
    data_limite TEXT,                                 -- 'YYYY-MM-DD', uma única vez
    aviso_horas REAL,                                 -- avisa "próxima" quando faltar isso (padrão: 10% do intervalo)
    aviso_dias INTEGER,                               -- idem, em dias (padrão: 30)
    base_horimetro REAL,
    base_data TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_manutencao_planos_equipamento ON manutencao_planos(equipamento_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_planos_unidade ON manutencao_planos(unidade_id);

-- Ordem de Serviço de manutenção. unidade_id fica NULL para equipamento sem
-- unidades individuais cadastradas (aí vale `quantidade` de peças paradas);
-- `patrimonio` guarda uma cópia do número para o histórico sobreviver caso a
-- unidade seja excluída depois. locacao_id/relatorio_id ligam a OS ao
-- contrato/relatório onde a avaria foi percebida (Cliente → Contrato →
-- Relatório → Equipamento → Problema → Manutenção → Solução).
CREATE TABLE IF NOT EXISTS manutencao_os (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero TEXT UNIQUE,                               -- OS-000001, gerado logo após criar
    equipamento_id INTEGER NOT NULL REFERENCES equipamentos(id) ON DELETE CASCADE,
    unidade_id INTEGER REFERENCES equipamento_unidades(id) ON DELETE SET NULL,
    patrimonio TEXT,
    quantidade INTEGER NOT NULL DEFAULT 1 CHECK (quantidade > 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('preventiva','corretiva','inspecao')),
    plano_id INTEGER REFERENCES manutencao_planos(id) ON DELETE SET NULL,
    prioridade TEXT NOT NULL DEFAULT 'media' CHECK (prioridade IN ('baixa','media','alta','urgente')),
    status TEXT NOT NULL DEFAULT 'aberta' CHECK (status IN (
        'aberta','em_analise','em_manutencao','aguardando_peca','concluida','cancelada'
    )),
    problema TEXT,
    causa TEXT,
    servico_realizado TEXT,
    pecas_utilizadas TEXT,
    responsavel TEXT,
    oficina TEXT,                                     -- texto antigo da oficina (antes do vínculo com Fornecedores)
    fornecedor_id INTEGER REFERENCES fornecedores(id) ON DELETE SET NULL,  -- fornecedor/oficina externa, quando houver
    data_abertura TEXT NOT NULL,                      -- 'YYYY-MM-DD'
    data_prevista TEXT,                               -- 'YYYY-MM-DD' — manutenção agendada
    data_conclusao TEXT,                              -- 'YYYY-MM-DD'
    horimetro_abertura REAL,
    horimetro_conclusao REAL,
    locacao_id INTEGER REFERENCES locacoes(id) ON DELETE SET NULL,
    relatorio_id INTEGER REFERENCES relatorios_devolucao(id) ON DELETE SET NULL,
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_equipamento ON manutencao_os(equipamento_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_unidade ON manutencao_os(unidade_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_status ON manutencao_os(status);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_locacao ON manutencao_os(locacao_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_plano ON manutencao_os(plano_id);

-- Linhas de custo de uma OS (o custo total é sempre a soma, nunca guardado).
CREATE TABLE IF NOT EXISTS manutencao_custos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    os_id INTEGER NOT NULL REFERENCES manutencao_os(id) ON DELETE CASCADE,
    categoria TEXT NOT NULL CHECK (categoria IN ('mao_de_obra','pecas','servicos_externos','transporte','outros')),
    descricao TEXT,
    valor REAL NOT NULL CHECK (valor >= 0),
    -- conta a pagar gerada para este custo (peça ou serviço externo): quanto foi pago, e quando, vive na conta
    conta_pagar_id INTEGER REFERENCES contas_pagar(id) ON DELETE SET NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_manutencao_custos_os ON manutencao_custos(os_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_custos_conta ON manutencao_custos(conta_pagar_id);

-- Trilha de mudanças de status da OS (para a linha do tempo e o tempo em manutenção).
CREATE TABLE IF NOT EXISTS manutencao_os_historico (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    os_id INTEGER NOT NULL REFERENCES manutencao_os(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    usuario TEXT,
    nota TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_historico_os ON manutencao_os_historico(os_id);

CREATE TABLE IF NOT EXISTS locacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER REFERENCES clientes(id) ON DELETE SET NULL,
    numero_original TEXT,
    numero_sistema TEXT,                            -- gerado: LOC-000001, para locações criadas no sistema
    numero_contrato TEXT,                            -- número do contrato (obrigatório para locações criadas no sistema)
    tipo_documento TEXT CHECK (tipo_documento IN ('contrato','relatorio','pendente')),
    data_evento TEXT,                                -- pode ser NULL quando ilegível no histórico
    data_hora_inicio TEXT,                           -- datetime 'YYYY-MM-DD HH:MM' — locações criadas no sistema
    data_devolucao_prevista TEXT,                    -- datetime 'YYYY-MM-DD HH:MM' — término previsto do contrato
    data_devolucao_real TEXT,                        -- datetime 'YYYY-MM-DD HH:MM' — preenchido ao finalizar o relatório de devolução
    status_operacional TEXT NOT NULL DEFAULT 'encerrado' CHECK (status_operacional IN ('aberto','encerrado')),
    status_financeiro TEXT NOT NULL DEFAULT 'nao_aplicavel' CHECK (status_financeiro IN (
        'nao_aplicavel','pago','pendente','parcial','cortesia','nao_recebido'
    )),
    -- sinal permanente de "Não Devolvido" para locações migradas (origem != 'sistema'):
    -- elas não têm relatório/saldo rastreado item a item para calcular isso ao vivo como
    -- as do sistema, então esse fato fica gravado (ver status_contrato_efetivo em utils.py).
    -- Não usa status_financeiro pra isso desde que "perda" deixou de existir como opção.
    equipamento_nao_devolvido INTEGER NOT NULL DEFAULT 0,
    -- 1 = o SISTEMA encerrou o contrato sozinho porque todo o equipamento voltou, e por isso pode reabri-lo se
    -- voltar a haver equipamento com o cliente (nova remessa, relatório corrigido ou excluído). 0 = aberto, ou
    -- encerrado de outro jeito ("Não devolvido" marcado à mão, contrato migrado): esses nunca reabrem sozinhos
    -- (ver sincronizar_encerramento em utils.py).
    encerramento_automatico INTEGER NOT NULL DEFAULT 0,
    -- ajuste MANUAL da situação do contrato (como o status_financeiro manual): NULL = automática (pelos prazos e relatórios); 'nao_aplicavel' = a informação do contrato se perdeu ou está
    -- em dúvida. Vale sobre as outras situações, de qualquer origem, até a pessoa voltar para "Automático" (ver status_efetivo_sql).
    situacao_manual TEXT,
    situacao_original TEXT,
    observacoes TEXT,
    endereco_evento TEXT,
    -- como o equipamento chega ao cliente: 'entrega' (a loja leva até a obra e recolhe), 'retirada' (o cliente busca e devolve na loja) ou NULL (não informado). Só alimenta
    -- a agenda do Dashboard (app/agenda.py): nenhuma conta de valor, estoque ou prazo lê este campo
    entrega TEXT,
    valor_total REAL,                                -- NULL para histórico migrado (planilha não tinha valores);
                                                       -- para locações do sistema, é valor_original + remessas
    valor_original REAL,                              -- valor do contrato como assinado originalmente na
                                                       -- Calculadora — nunca é alterado por uma remessa
                                                       -- (só valor_total muda, recalculado a partir daqui)
    desconto REAL NOT NULL DEFAULT 0,
    acrescimo REAL NOT NULL DEFAULT 0,
    frete REAL NOT NULL DEFAULT 0,
    acessorios REAL NOT NULL DEFAULT 0,               -- soma dos acessórios do contrato (tabela locacao_acessorios): preço único, cobrado junto com
                                                       -- frete, acréscimo e desconto (ver calcular_valores_devolucoes)
    origem TEXT NOT NULL DEFAULT 'sistema' CHECK (origem IN ('migrado','sistema')),
    status_revisao TEXT NOT NULL DEFAULT 'confirmado' CHECK (status_revisao IN ('confirmado','pendente')),
    -- contrato feito para um cliente com restrição ("não alugar novamente"): só é aceito com uma exceção
    -- autorizada, e quem autorizou, quando e por quê ficam aqui (ver verificar_restricao_do_cliente)
    excecao_restricao_por TEXT,
    excecao_restricao_motivo TEXT,
    excecao_restricao_em TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_locacoes_cliente ON locacoes(cliente_id);
CREATE INDEX IF NOT EXISTS idx_locacoes_data ON locacoes(data_evento);
CREATE INDEX IF NOT EXISTS idx_locacoes_status_op ON locacoes(status_operacional);
CREATE INDEX IF NOT EXISTS idx_locacoes_numero_contrato ON locacoes(numero_contrato);
-- protege no banco (não só em Python) contra dois computadores criando/renomeando um contrato para o
-- mesmo número ao mesmo tempo; só entre contratos 'sistema' — migrados da planilha podem repetir/vir em branco
CREATE UNIQUE INDEX IF NOT EXISTS idx_locacoes_numero_contrato_unico ON locacoes(numero_contrato)
    WHERE origem='sistema' AND numero_contrato IS NOT NULL AND numero_contrato <> '';
CREATE INDEX IF NOT EXISTS idx_locacoes_status_financeiro ON locacoes(status_financeiro);
CREATE INDEX IF NOT EXISTS idx_locacoes_devolucao_prevista ON locacoes(data_devolucao_prevista);
-- composto para "SELECT ... WHERE origem='sistema' AND status_operacional='aberto'",
-- a consulta mais repetida do sistema (calcular_uso_equipamentos roda em quase toda página)
CREATE INDEX IF NOT EXISTS idx_locacoes_origem_status_op ON locacoes(origem, status_operacional);

-- Relatório de movimentação: 1 contrato pode ter N relatórios ao longo da sua vida
-- (remessa extra, devolução parcial/total, troca, assistência técnica — ver `tipo`).
-- Cada relatório representa uma movimentação já ocorrida (não um rascunho pendente);
-- os itens/quantidades efetivamente movimentados ficam em relatorio_movimentacoes.
CREATE TABLE IF NOT EXISTS relatorios_devolucao (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL DEFAULT 'devolucao_total' CHECK (tipo IN
        ('remessa','devolucao_total','devolucao_parcial','troca_parcial','troca_total','assistencia_tecnica')),
    numero TEXT NOT NULL UNIQUE,
    data_hora_devolucao TEXT,                        -- data/hora da movimentação
    condicao_equipamentos TEXT,
    responsavel_recebimento TEXT,
    observacoes TEXT,
    pendencias TEXT,
    finalizado INTEGER NOT NULL DEFAULT 0,
    valor_pago REAL,                                 -- quanto o cliente efetivamente pagou referente a
                                                       -- esta movimentação (digitado manualmente)
    forma_pagamento TEXT,                            -- como o valor pago foi pago (Boleto, Dinheiro, PIX ou TED); vazio = não informada
    quem_pagou TEXT,                                 -- nome de quem fez o pagamento (opcional)
    parte_outra_forma REAL,                          -- só quando o pagamento foi dividido: a fatia do valor_pago paga na outra forma
                                                       -- (valor_pago continua sendo o TOTAL; a primeira forma ficou com o resto)
    outra_forma_pagamento TEXT,                      -- a forma dessa fatia
    valor_manual REAL,                               -- substitui o valor calculado automaticamente da
                                                       -- movimentação, quando o usuário edita manualmente
                                                       -- (ex.: valor negociado de uma remessa)
    data_hora_prevista_termino TEXT,                  -- só remessa: término previsto do período próprio dela
    causa_provavel TEXT,                              -- só assistência técnica
    servico_realizado TEXT,                           -- só assistência técnica
    pecas_utilizadas TEXT,                            -- só assistência técnica
    resultado TEXT,                                   -- só assistência técnica
    com_defeito INTEGER NOT NULL DEFAULT 0,           -- 1 = algum equipamento deste relatório voltou com defeito (não vale na remessa); com tudo devolvido, o contrato vira "Devolvido danificado"
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_relatorios_devolucao_numero ON relatorios_devolucao(numero);
CREATE INDEX IF NOT EXISTS idx_relatorios_devolucao_locacao ON relatorios_devolucao(locacao_id);

CREATE TABLE IF NOT EXISTS locacao_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
    equipamento_id INTEGER REFERENCES equipamentos(id) ON DELETE SET NULL,
    descricao_original TEXT NOT NULL,
    quantidade INTEGER NOT NULL DEFAULT 1,
    periodo TEXT CHECK (periodo IN ('diaria','semana','quinzena','mes', NULL)),
    valor_unitario REAL,
    valor_calculado REAL,
    numero_controle TEXT,                            -- nº de inventário/patrimônio do equipamento físico
                                                       -- enviado (opcional, qualquer tipo de item)
    precos_json TEXT,                                -- preços do catálogo (4 faixas) na data em que o item entrou
                                                       -- no contrato: a cobrança da devolução usa esses
    -- só para o item que ENTROU NO LUGAR de outro numa Troca (ver _criar_substitutos_de_troca): o relatório da troca e
    -- o item do contrato que saiu. A cobrança do substituto depende disso (ver calcular_valores_devolucoes): o mesmo
    -- equipamento continua a cobrança do item original; um equipamento diferente é cobrado a partir do dia da troca
    troca_relatorio_id INTEGER REFERENCES relatorios_devolucao(id) ON DELETE SET NULL,
    troca_item_original_id INTEGER REFERENCES locacao_itens(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_locacao_itens_locacao ON locacao_itens(locacao_id);

-- Acessórios do contrato (ponteiras, talhadeiras, brocas...): itens de PREÇO ÚNICO (equipamentos com tipo_negocio='venda'), cobrados uma vez, junto com o frete, o
-- acréscimo e o desconto do contrato, e que ficam com o cliente. Por isso NÃO são itens do contrato (locacao_itens): não entram em remessa, devolução, troca,
-- estoque nem patrimônio. valor_unitario é o preço combinado no contrato (editar o contrato o mantém); locacoes.acessorios guarda a soma dos valor_total.
CREATE TABLE IF NOT EXISTS locacao_acessorios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
    equipamento_id INTEGER REFERENCES equipamentos(id) ON DELETE SET NULL,
    descricao TEXT NOT NULL,
    quantidade INTEGER NOT NULL CHECK (quantidade > 0),
    valor_unitario REAL NOT NULL CHECK (valor_unitario >= 0),
    valor_total REAL NOT NULL CHECK (valor_total >= 0),
    relatorio_id INTEGER REFERENCES relatorios_devolucao(id) ON DELETE CASCADE       -- a remessa que entregou o acessório (vazio: veio da Calculadora)
);
CREATE INDEX IF NOT EXISTS idx_locacao_acessorios_locacao ON locacao_acessorios(locacao_id);
CREATE INDEX IF NOT EXISTS idx_locacao_acessorios_relatorio ON locacao_acessorios(relatorio_id);

-- Quantas unidades de cada item do contrato um relatório movimentou (uma linha por
-- equipamento afetado). Semântica de `quantidade` depende do `tipo` do relatório pai:
-- remessa=entra no contratado; devolução=sai do em-posse; troca=sai do item original
-- (equipamento_substituto_id/quantidade_substituta registram o que entrou no lugar);
-- assistência técnica=só registra o conserto na obra: não sai do em-posse (o equipamento fica com o cliente). Saldo é sempre recalculado
-- a partir daqui, nunca armazenado (ver calcular_saldo_locacao em app/utils.py).
CREATE TABLE IF NOT EXISTS relatorio_movimentacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    relatorio_id INTEGER NOT NULL REFERENCES relatorios_devolucao(id) ON DELETE CASCADE,
    locacao_item_id INTEGER NOT NULL REFERENCES locacao_itens(id) ON DELETE CASCADE,
    quantidade INTEGER NOT NULL CHECK (quantidade > 0),
    periodo TEXT CHECK (periodo IN ('diaria','semana','quinzena','mes', NULL)),  -- só remessa
    equipamento_substituto_id INTEGER REFERENCES equipamentos(id) ON DELETE SET NULL,
    quantidade_substituta INTEGER,
    patrimonio_retirado TEXT,                        -- só troca: nº de patrimônio do que saiu (texto livre)
    patrimonio_novo TEXT,                             -- só troca: nº de patrimônio do substituto (texto livre)
    motivo TEXT,
    valor_calculado REAL,                            -- cobrança desta movimentação: só devolução tem valor (a
                                                       -- remessa apenas entrega, fica NULL). Recalculado a cada
                                                       -- relatório do contrato — ver calcular_valores_devolucoes
                                                       -- (app/utils.py): cada devolução depende das anteriores
    precos_json TEXT,                                -- só remessa: preços do catálogo na data da entrega (4 faixas
                                                       -- + tipo de precificação), para cobrar a devolução por eles
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_relatorio_mov_relatorio ON relatorio_movimentacoes(relatorio_id);
CREATE INDEX IF NOT EXISTS idx_relatorio_mov_item ON relatorio_movimentacoes(locacao_item_id);
CREATE INDEX IF NOT EXISTS idx_locacao_itens_equipamento ON locacao_itens(equipamento_id);

-- Renovações do contrato: cada uma estende o término previsto por N períodos (diária, semana,
-- quinzena ou mês) e lança a cobrança correspondente ao que o cliente ainda tem em posse do
-- contrato original. O valor entra em locacoes.valor_total enquanto o contrato está em aberto;
-- depois da devolução total vale o valor realizado pelos dias reais (ver calcular_valores_devolucoes).
CREATE TABLE IF NOT EXISTS locacao_renovacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locacao_id INTEGER NOT NULL REFERENCES locacoes(id) ON DELETE CASCADE,
    periodo TEXT NOT NULL CHECK (periodo IN ('diaria','semana','quinzena','mes')),
    vezes INTEGER NOT NULL DEFAULT 1,               -- quantos períodos foram renovados
    data_anterior TEXT,                             -- término previsto antes da renovação (para desfazer)
    data_nova TEXT NOT NULL,
    valor REAL NOT NULL DEFAULT 0,
    usuario TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_locacao_renovacoes_locacao ON locacao_renovacoes(locacao_id);

CREATE TABLE IF NOT EXISTS fornecedores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    razao_social TEXT NOT NULL,
    nome_fantasia TEXT,
    cnpj_cpf TEXT,
    telefone TEXT,
    email TEXT,
    endereco TEXT,
    categoria TEXT,
    observacoes TEXT,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS contas_receber (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER REFERENCES clientes(id) ON DELETE SET NULL,
    locacao_id INTEGER REFERENCES locacoes(id) ON DELETE SET NULL,
    -- 1 = a conta AUTOMÁTICA do contrato: o que ainda não foi separado em contas próprias (valor do contrato
    -- menos as outras contas dele). 0 = conta lançada à mão, ligada ou não a um contrato (ver locacao_id).
    automatica INTEGER NOT NULL DEFAULT 0,
    descricao TEXT,
    valor REAL NOT NULL,
    valor_pago REAL NOT NULL DEFAULT 0,
    vencimento TEXT NOT NULL,
    pagamento TEXT,
    -- "vencido" NÃO entra aqui: nunca é gravado, é só um filtro da tela (Financeiro), calculado na
    -- hora a partir de status IN ('aberto','parcial') AND vencimento < hoje (ver app/routers/financeiro.py)
    status TEXT NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto','pago','parcial','cancelado')),
    forma_pagamento TEXT,
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_contas_receber_cliente ON contas_receber(cliente_id);
CREATE INDEX IF NOT EXISTS idx_contas_receber_venc ON contas_receber(vencimento);
CREATE INDEX IF NOT EXISTS idx_contas_receber_locacao ON contas_receber(locacao_id);

CREATE TABLE IF NOT EXISTS contas_pagar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fornecedor_id INTEGER REFERENCES fornecedores(id) ON DELETE SET NULL,
    descricao TEXT,
    valor REAL NOT NULL,
    valor_pago REAL NOT NULL DEFAULT 0,
    vencimento TEXT NOT NULL,
    pagamento TEXT,
    -- "vencido" NÃO entra aqui: nunca é gravado, é só um filtro da tela (Financeiro), calculado na
    -- hora a partir de status IN ('aberto','parcial') AND vencimento < hoje (ver app/routers/financeiro.py)
    status TEXT NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto','pago','parcial','cancelado')),
    categoria TEXT,
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_contas_pagar_fornecedor ON contas_pagar(fornecedor_id);
CREATE INDEX IF NOT EXISTS idx_contas_pagar_venc ON contas_pagar(vencimento);

CREATE TABLE IF NOT EXISTS movimentacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL CHECK (tipo IN ('entrada','saida')),
    valor REAL NOT NULL,
    data TEXT NOT NULL,
    categoria TEXT,
    descricao TEXT,
    forma_pagamento TEXT,
    responsavel TEXT,                                -- quem pagou/recebeu esta movimentação específica
    relacionado_tipo TEXT CHECK (relacionado_tipo IN ('cliente','fornecedor', NULL)),
    relacionado_id INTEGER,
    conta_receber_id INTEGER REFERENCES contas_receber(id) ON DELETE SET NULL,
    conta_pagar_id INTEGER REFERENCES contas_pagar(id) ON DELETE SET NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    locacao_id INTEGER REFERENCES locacoes(id) ON DELETE SET NULL      -- só na saída que devolve ao cliente dinheiro pago a mais num contrato (o índice nasce na migração 10)
);
CREATE INDEX IF NOT EXISTS idx_movimentacoes_data ON movimentacoes(data);

-- Fluxo de caixa: os lançamentos da tabela movimentacoes MAIS cada pagamento registrado num relatório
-- de contrato (relatorios_devolucao.valor_pago), como entrada na data do relatório. Nada é copiado:
-- o pagamento continua guardado só no relatório e o caixa o enxerga por aqui — assim editar ou excluir
-- o relatório atualiza o caixa sozinho. É daqui que saem "total de entradas", "saldo" e a lista de
-- Movimentações do Financeiro. (Recriada a cada início do sistema, para acompanhar mudanças.)
DROP VIEW IF EXISTS v_fluxo_caixa;
CREATE VIEW v_fluxo_caixa AS
SELECT m.id AS id, m.tipo AS tipo, m.valor AS valor, m.data AS data, m.categoria AS categoria,
       m.descricao AS descricao, 'manual' AS origem, NULL AS locacao_id
FROM movimentacoes m
UNION ALL
SELECT -r.id, 'entrada', r.valor_pago, substr(COALESCE(r.data_hora_devolucao, r.criado_em), 1, 10), 'Locação',
       'Contrato ' || COALESCE(l.numero_contrato, l.numero_sistema, '#' || l.id) || ' — pagamento no relatório ' || r.numero,
       'contrato', l.id
FROM relatorios_devolucao r JOIN locacoes l ON l.id = r.locacao_id
WHERE r.valor_pago > 0;

CREATE TABLE IF NOT EXISTS revisao_pendente (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entidade_tipo TEXT NOT NULL,                     -- 'cliente' | 'locacao' | 'locacao_item'
    entidade_id INTEGER NOT NULL,
    motivo TEXT NOT NULL,
    detalhes TEXT,
    resolvido INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    resolvido_em TEXT,                               -- quando foi resolvido (vazio nos que já estavam resolvidos antes de o sistema guardar isto)
    resolvido_por TEXT,                              -- quem resolveu (vazio quando saiu da fila porque o dado foi corrigido pela ficha)
    decisao TEXT                                     -- o que foi decidido, em palavras (ligado a um equipamento, é acessório, texto sem sentido, histórico antigo, cadastros unidos...); vazio no "marcado como resolvido" comum
);
CREATE INDEX IF NOT EXISTS idx_revisao_pendente_resolvido ON revisao_pendente(resolvido);

-- Uniões de cadastros de clientes feitas pela Fila de revisão: cada linha guarda o que mudou, para a união poder ser desfeita (app/utils/uniao_de_clientes.py).
CREATE TABLE IF NOT EXISTS uniao_clientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mantido_id INTEGER NOT NULL,                     -- o cadastro que ficou
    removido_id INTEGER NOT NULL,                    -- o cadastro que foi unido a ele (fica inativo, nunca é apagado)
    usuario TEXT,
    feito_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    desfeito_em TEXT,
    desfeito_por TEXT,
    antes_json TEXT NOT NULL                         -- o que foi movido e o que mudou nos dois cadastros (contratos, contas, telefones, campos, itens da Fila)
);
CREATE INDEX IF NOT EXISTS idx_uniao_clientes_removido ON uniao_clientes(removido_id);
CREATE INDEX IF NOT EXISTS idx_uniao_clientes_mantido ON uniao_clientes(mantido_id);

CREATE TABLE IF NOT EXISTS config (
    chave TEXT PRIMARY KEY,
    valor TEXT
);

-- Login do sistema. Poucas contas fixas (a empresa não pediu autocadastro nem
-- perfis diferentes) — senha_hash nunca guarda a senha em texto puro, só o hash
-- (ver app/auth.py). As sessões logadas ficam na tabela sessoes, logo abaixo.
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_usuario TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Sessões de login: reiniciar o sistema não desconecta ninguém. Do token do cookie só o hash (SHA-256) é
-- guardado, então uma cópia do banco/backup não dá acesso a ninguém. `criado_em`/`expira_em` em epoch (s).
CREATE TABLE IF NOT EXISTS sessoes (
    token_hash TEXT PRIMARY KEY,
    usuario TEXT NOT NULL,
    criado_em INTEGER NOT NULL,
    expira_em INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessoes_expira ON sessoes(expira_em);

-- Códigos de envio já processados: cada formulário que grava leva um código único (campo oculto "envio_id"). O mesmo código chegando
-- de novo (clique duplo, Enter duplo, rede lenta) não grava outra vez: devolve o resultado do primeiro envio (`destino`, o endereço para
-- onde o primeiro pedido redirecionou). O código é guardado na mesma transação da gravação: se a gravação falha ou é recusada, ele some
-- junto e a pessoa pode tentar de novo. Os de mais de um dia são apagados de passagem.
CREATE TABLE IF NOT EXISTS envios_processados (
    token TEXT PRIMARY KEY,
    destino TEXT,
    criado_em INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_envios_processados_criado ON envios_processados(criado_em);


-- ================================================================================================================================
-- Travas do banco e índices (Fase 4 da auditoria de 05/10/2026: ACH-16). Idempotente (IF NOT EXISTS): roda a cada abertura e em todo backup
-- importado. Sem reconstruir tabela nenhuma, o banco passa a recusar sozinho o que o código já não grava:
--   - valor, preço ou quantidade NEGATIVO (gatilhos trg_nao_negativo_*: um erro futuro de código não grava mais um valor negativo);
--   - o que o esquema de um banco NOVO recusa e o banco antigo ainda aceitava: situação "perda" no contrato, "vencido" nas contas e período
--     inválido nos movimentos de relatório (gatilhos trg_status_* e trg_periodo_*). Só valem para o que entra ou muda DEPOIS: linhas antigas
--     com esses valores continuam como estão.
--   - índices nas 9 chaves estrangeiras que ainda não tinham (as consultas por conta e por troca ficam rápidas com o volume).
-- Quando um gatilho recusa, o sistema responde com a mensagem de conflito do banco (app/main.py), sem gravar nada.
-- ================================================================================================================================

CREATE INDEX IF NOT EXISTS idx_preco_historico_equipamento ON equipamento_preco_historico(equipamento_id);
CREATE INDEX IF NOT EXISTS idx_locacao_itens_troca_item_original ON locacao_itens(troca_item_original_id);
CREATE INDEX IF NOT EXISTS idx_locacao_itens_troca_relatorio ON locacao_itens(troca_relatorio_id);
CREATE INDEX IF NOT EXISTS idx_movimentacoes_conta_pagar ON movimentacoes(conta_pagar_id);
CREATE INDEX IF NOT EXISTS idx_movimentacoes_conta_receber ON movimentacoes(conta_receber_id);
CREATE INDEX IF NOT EXISTS idx_relatorio_mov_substituto ON relatorio_movimentacoes(equipamento_substituto_id);
CREATE INDEX IF NOT EXISTS idx_horimetro_leituras_os ON horimetro_leituras(os_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_fornecedor ON manutencao_os(fornecedor_id);
CREATE INDEX IF NOT EXISTS idx_manutencao_os_relatorio ON manutencao_os(relatorio_id);
-- A conta dos planos de manutenção (menu lateral de toda tela) procura pelo patrimônio e pelo plano. Só as linhas preenchidas: com quase tudo vazio, o SQLite deixaria de lado um índice comum.
CREATE INDEX IF NOT EXISTS idx_locacao_itens_numero_controle ON locacao_itens(numero_controle) WHERE numero_controle IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_relatorio_mov_patrimonio_novo ON relatorio_movimentacoes(patrimonio_novo) WHERE patrimonio_novo IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_manutencao_os_plano_preenchido ON manutencao_os(plano_id) WHERE plano_id IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_contas_receber_ins BEFORE INSERT ON contas_receber
WHEN NEW.valor < 0 OR NEW.valor_pago < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em contas_receber'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_contas_receber_upd BEFORE UPDATE OF valor, valor_pago ON contas_receber
WHEN NEW.valor < 0 OR NEW.valor_pago < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em contas_receber'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_contas_pagar_ins BEFORE INSERT ON contas_pagar
WHEN NEW.valor < 0 OR NEW.valor_pago < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em contas_pagar'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_contas_pagar_upd BEFORE UPDATE OF valor, valor_pago ON contas_pagar
WHEN NEW.valor < 0 OR NEW.valor_pago < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em contas_pagar'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_movimentacoes_ins BEFORE INSERT ON movimentacoes
WHEN NEW.valor < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em movimentacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_movimentacoes_upd BEFORE UPDATE OF valor ON movimentacoes
WHEN NEW.valor < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em movimentacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_equipamento_preco_historico_ins BEFORE INSERT ON equipamento_preco_historico
WHEN NEW.preco_diaria < 0 OR NEW.preco_semana < 0 OR NEW.preco_quinzena < 0 OR NEW.preco_mes < 0 OR NEW.preco_venda < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em equipamento_preco_historico'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_equipamento_preco_historico_upd BEFORE UPDATE OF preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda ON equipamento_preco_historico
WHEN NEW.preco_diaria < 0 OR NEW.preco_semana < 0 OR NEW.preco_quinzena < 0 OR NEW.preco_mes < 0 OR NEW.preco_venda < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em equipamento_preco_historico'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_equipamentos_ins BEFORE INSERT ON equipamentos
WHEN NEW.preco_diaria < 0 OR NEW.preco_semana < 0 OR NEW.preco_quinzena < 0 OR NEW.preco_mes < 0 OR NEW.preco_venda < 0 OR NEW.valor_aquisicao < 0 OR NEW.quantidade_total < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em equipamentos'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_equipamentos_upd BEFORE UPDATE OF preco_diaria, preco_semana, preco_quinzena, preco_mes, preco_venda, valor_aquisicao, quantidade_total ON equipamentos
WHEN NEW.preco_diaria < 0 OR NEW.preco_semana < 0 OR NEW.preco_quinzena < 0 OR NEW.preco_mes < 0 OR NEW.preco_venda < 0 OR NEW.valor_aquisicao < 0 OR NEW.quantidade_total < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em equipamentos'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacao_itens_ins BEFORE INSERT ON locacao_itens
WHEN NEW.quantidade < 0 OR NEW.valor_unitario < 0 OR NEW.valor_calculado < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacao_itens'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacao_itens_upd BEFORE UPDATE OF quantidade, valor_unitario, valor_calculado ON locacao_itens
WHEN NEW.quantidade < 0 OR NEW.valor_unitario < 0 OR NEW.valor_calculado < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacao_itens'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacao_renovacoes_ins BEFORE INSERT ON locacao_renovacoes
WHEN NEW.valor < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacao_renovacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacao_renovacoes_upd BEFORE UPDATE OF valor ON locacao_renovacoes
WHEN NEW.valor < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacao_renovacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacoes_ins BEFORE INSERT ON locacoes
WHEN NEW.valor_total < 0 OR NEW.valor_original < 0 OR NEW.desconto < 0 OR NEW.acrescimo < 0 OR NEW.frete < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_locacoes_upd BEFORE UPDATE OF valor_total, valor_original, desconto, acrescimo, frete ON locacoes
WHEN NEW.valor_total < 0 OR NEW.valor_original < 0 OR NEW.desconto < 0 OR NEW.acrescimo < 0 OR NEW.frete < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em locacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_relatorio_movimentacoes_ins BEFORE INSERT ON relatorio_movimentacoes
WHEN NEW.quantidade < 0 OR NEW.quantidade_substituta < 0 OR NEW.valor_calculado < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em relatorio_movimentacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_relatorio_movimentacoes_upd BEFORE UPDATE OF quantidade, quantidade_substituta, valor_calculado ON relatorio_movimentacoes
WHEN NEW.quantidade < 0 OR NEW.quantidade_substituta < 0 OR NEW.valor_calculado < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em relatorio_movimentacoes'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_relatorios_devolucao_ins BEFORE INSERT ON relatorios_devolucao
WHEN NEW.valor_pago < 0 OR NEW.valor_manual < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em relatorios_devolucao'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_relatorios_devolucao_upd BEFORE UPDATE OF valor_pago, valor_manual ON relatorios_devolucao
WHEN NEW.valor_pago < 0 OR NEW.valor_manual < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em relatorios_devolucao'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_manutencao_os_ins BEFORE INSERT ON manutencao_os
WHEN NEW.quantidade < 0 OR NEW.horimetro_abertura < 0 OR NEW.horimetro_conclusao < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em manutencao_os'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_manutencao_os_upd BEFORE UPDATE OF quantidade, horimetro_abertura, horimetro_conclusao ON manutencao_os
WHEN NEW.quantidade < 0 OR NEW.horimetro_abertura < 0 OR NEW.horimetro_conclusao < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em manutencao_os'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_manutencao_planos_ins BEFORE INSERT ON manutencao_planos
WHEN NEW.intervalo_horas < 0 OR NEW.intervalo_meses < 0 OR NEW.intervalo_dias_campo < 0 OR NEW.aviso_horas < 0 OR NEW.aviso_dias < 0 OR NEW.base_horimetro < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em manutencao_planos'); END;
CREATE TRIGGER IF NOT EXISTS trg_nao_negativo_manutencao_planos_upd BEFORE UPDATE OF intervalo_horas, intervalo_meses, intervalo_dias_campo, aviso_horas, aviso_dias, base_horimetro ON manutencao_planos
WHEN NEW.intervalo_horas < 0 OR NEW.intervalo_meses < 0 OR NEW.intervalo_dias_campo < 0 OR NEW.aviso_horas < 0 OR NEW.aviso_dias < 0 OR NEW.base_horimetro < 0
BEGIN SELECT RAISE(ABORT, 'valor ou quantidade negativa em manutencao_planos'); END;

CREATE TRIGGER IF NOT EXISTS trg_status_perda_locacoes_ins BEFORE INSERT ON locacoes
WHEN NEW.status_financeiro = 'perda'
BEGIN SELECT RAISE(ABORT, 'situação financeira "perda" não existe mais'); END;
CREATE TRIGGER IF NOT EXISTS trg_status_perda_locacoes_upd BEFORE UPDATE OF status_financeiro ON locacoes
WHEN NEW.status_financeiro = 'perda' AND OLD.status_financeiro IS NOT 'perda'
BEGIN SELECT RAISE(ABORT, 'situação financeira "perda" não existe mais'); END;
CREATE TRIGGER IF NOT EXISTS trg_status_vencido_contas_receber_ins BEFORE INSERT ON contas_receber
WHEN NEW.status = 'vencido'
BEGIN SELECT RAISE(ABORT, 'situação "vencido" não é gravada: é calculada pelo vencimento'); END;
CREATE TRIGGER IF NOT EXISTS trg_status_vencido_contas_receber_upd BEFORE UPDATE OF status ON contas_receber
WHEN NEW.status = 'vencido' AND OLD.status IS NOT 'vencido'
BEGIN SELECT RAISE(ABORT, 'situação "vencido" não é gravada: é calculada pelo vencimento'); END;
CREATE TRIGGER IF NOT EXISTS trg_status_vencido_contas_pagar_ins BEFORE INSERT ON contas_pagar
WHEN NEW.status = 'vencido'
BEGIN SELECT RAISE(ABORT, 'situação "vencido" não é gravada: é calculada pelo vencimento'); END;
CREATE TRIGGER IF NOT EXISTS trg_status_vencido_contas_pagar_upd BEFORE UPDATE OF status ON contas_pagar
WHEN NEW.status = 'vencido' AND OLD.status IS NOT 'vencido'
BEGIN SELECT RAISE(ABORT, 'situação "vencido" não é gravada: é calculada pelo vencimento'); END;
CREATE TRIGGER IF NOT EXISTS trg_periodo_relatorio_mov_ins BEFORE INSERT ON relatorio_movimentacoes
WHEN NEW.periodo IS NOT NULL AND NEW.periodo NOT IN ('diaria','semana','quinzena','mes')
BEGIN SELECT RAISE(ABORT, 'período inválido no movimento do relatório'); END;
CREATE TRIGGER IF NOT EXISTS trg_periodo_relatorio_mov_upd BEFORE UPDATE OF periodo ON relatorio_movimentacoes
WHEN NEW.periodo IS NOT NULL AND NEW.periodo NOT IN ('diaria','semana','quinzena','mes') AND NEW.periodo IS NOT OLD.periodo
BEGIN SELECT RAISE(ABORT, 'período inválido no movimento do relatório'); END;
