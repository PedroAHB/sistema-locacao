"""O guia da Fila de revisão: para cada motivo que o sistema grava, o que ele quer dizer, o que a pessoa deve fazer e em qual grupo ele aparece na tela.

Antes (análise da Fila de 11/11/2026) a tela só listava o motivo e um texto técnico: nenhuma linha dizia o que fazer, e os 12 motivos ficavam misturados. Aqui cada motivo ganha:
- `categoria`: "faltam" (a planilha antiga não trouxe o dado), "errados" (o sistema desconfiou do dado) ou "repetidos" (pode ser a mesma pessoa ou o mesmo contrato lançado duas vezes);
- `o_que_e` e `o_que_fazer`: duas frases em português simples, que só falam do que o sistema de fato permite fazer;
- `resolver`: o texto do botão que tira o item da fila (para os repetidos é "São diferentes", para os outros "Está certo");
- `comparar`: "cliente" ou "contrato" quando a tela mostra os cadastros lado a lado (os citados no detalhe como [cliente:N] e [contrato:N]);
- `acao`: a correção que a própria fila oferece ("data", "numero", "equipamento"), ou None quando é preciso abrir a ficha.

Um motivo que o guia não conhece (um novo, criado por outra ferramenta) cai no GUIA_PADRAO e aparece no grupo "Outros": nunca some da tela.
Os textos dos motivos moram em quem os grava (app/importacao.py, app/database.py, tools/limpeza/limpeza.py); `tests/test_guia_da_revisao.py` confere que todos têm guia.
"""

CATEGORIAS = [
    ("faltam", "Dados que faltam", "A planilha antiga não trouxe estas informações. Preencha olhando o papel."),
    ("errados", "Dados que parecem errados", "O sistema desconfiou destes dados. Corrija, ou confirme que estão certos."),
    ("repetidos", "Possíveis repetidos", "Podem ser a mesma pessoa ou o mesmo contrato lançado duas vezes. Compare e decida."),
    ("outros", "Outros", "Casos que não são de nenhum dos grupos acima."),
]

MOTIVO_ITEM_NAO_MAPEADO = "Item não mapeado ao catálogo"
MOTIVO_CONTRATO_COM_PENDENCIA = "Contrato migrado com pendência"
MOTIVO_SEM_DATA = "Contrato sem data"
MOTIVO_SEM_NUMERO = "Contrato sem número"
MOTIVO_SEM_ITENS = "Contrato migrado sem nenhum item"
MOTIVO_ANO_DESTOA = "Ano do contrato destoa dos vizinhos"
MOTIVO_ITEM_INVALIDO = "Item de contrato com descrição inválida"
MOTIVO_DUPLICADO = "Possível cliente duplicado"
MOTIVO_DOCUMENTO_DE_OUTRO = "Documento da planilha já é de outro cadastro"
MOTIVO_CONTRATO_REPETIDO = "Possível contrato repetido"
MOTIVO_TIPO_TROCADO = "Tipo do cliente (PF/PJ) parece trocado"
MOTIVO_NOME_LONGO = "Nome de cliente muito longo"
MOTIVO_CLIENTE_SEM_DOCUMENTO = "Cliente sem CPF/CNPJ com múltiplas grafias de nome"
MOTIVO_SEM_PRECO_DE_VENDA = "Preço de venda não definido"

# `ordem` decide a posição dentro do grupo (o primeiro é o que mais convém fazer antes)
GUIA = {
    MOTIVO_SEM_DATA: {
        "categoria": "faltam", "ordem": 1, "acao": "data", "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "A planilha antiga não trazia a data deste contrato (ou ela estava ilegível).",
        "o_que_fazer": "Informe a data do contrato, olhando o papel. Ao salvar, o problema sai da fila.",
    },
    MOTIVO_SEM_NUMERO: {
        "categoria": "faltam", "ordem": 2, "acao": "numero", "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "A planilha antiga não trazia o número deste contrato.",
        "o_que_fazer": "Informe o número ou a identificação do contrato, olhando o papel. Ao salvar, o problema sai da fila.",
    },
    MOTIVO_ITEM_NAO_MAPEADO: {
        "categoria": "faltam", "ordem": 3, "acao": "equipamento", "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "O item veio da planilha com um texto (por exemplo, “Suportes”) e o sistema não achou o equipamento correspondente no catálogo.",
        "o_que_fazer": "Aceite o equipamento sugerido ou escolha outro do catálogo. Se o item não é do catálogo, cadastre um equipamento novo, ou marque “É acessório” ou “Texto sem sentido”. Itens com o mesmo texto (ou parecido) podem ser decididos todos de uma vez, no quadro “Mesmo texto” no alto.",
    },
    MOTIVO_ITEM_INVALIDO: {
        "categoria": "faltam", "ordem": 4, "acao": "equipamento", "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "A descrição do item é só um sinal ou um texto sem sentido (por exemplo, “,”).",
        "o_que_fazer": "Confira no papel qual era o material e escolha o equipamento do catálogo. Se não for um material, marque “Texto sem sentido”.",
    },
    MOTIVO_SEM_ITENS: {
        "categoria": "faltam", "ordem": 5, "acao": None, "comparar": None, "resolver": "Conferi, está certo",
        "o_que_e": "A planilha antiga não trazia nenhum item (material) neste contrato.",
        "o_que_fazer": "Abra a ficha e confira no papel. Se o contrato não existe de verdade, exclua-o na ficha (não dá para desfazer); se existe, marque como resolvido.",
    },
    MOTIVO_CONTRATO_COM_PENDENCIA: {
        "categoria": "faltam", "ordem": 6, "acao": "partes", "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "A importação da planilha não conseguiu ler alguma parte deste contrato (a data, o número ou o cliente). O que falta está listado em cada linha.",
        "o_que_fazer": "Corrija cada parte listada. Quando a mesma parte já aparece em “Contrato sem data” ou “Contrato sem número”, corrigir lá resolve as duas.",
    },
    MOTIVO_ANO_DESTOA: {
        "categoria": "errados", "ordem": 1, "acao": "data", "comparar": None, "resolver": "A data está certa",
        "o_que_e": "O ano da data deste contrato é muito diferente do dos contratos de número vizinho. Pode ser data digitada errada na planilha.",
        "o_que_fazer": "Se a data estiver errada, corrija-a aqui. Se estiver certa, marque “A data está certa”.",
    },
    MOTIVO_TIPO_TROCADO: {
        "categoria": "errados", "ordem": 2, "acao": None, "comparar": None, "resolver": "O tipo está certo",
        "o_que_e": "O cadastro está como pessoa física, mas o nome parece de empresa (ou o contrário).",
        "o_que_fazer": "Abra o cadastro e, se for o caso, troque o tipo em Editar cliente. Se estiver certo, marque “O tipo está certo”.",
    },
    MOTIVO_NOME_LONGO: {
        "categoria": "errados", "ordem": 3, "acao": None, "comparar": None, "resolver": "O nome está certo",
        "o_que_e": "O nome é bem maior que o normal. Pode ser mais de uma pessoa, ou um texto da planilha no lugar do nome.",
        "o_que_fazer": "Abra o cadastro e corrija o nome em Editar cliente. Se estiver certo, marque “O nome está certo”.",
    },
    MOTIVO_DUPLICADO: {
        "categoria": "repetidos", "ordem": 1, "acao": None, "comparar": "cliente", "resolver": "São pessoas diferentes",
        "o_que_e": "Há mais de um cadastro ativo com o mesmo nome. A tabela mostra os cadastros lado a lado.",
        "o_que_fazer": "Compare documento, telefone e cidade. Se forem pessoas diferentes, marque “São pessoas diferentes”. Se for a mesma pessoa, use “Manter este e unir o outro”: os contratos e os telefones passam para o cadastro que fica e dá para desfazer a união.",
    },
    MOTIVO_DOCUMENTO_DE_OUTRO: {
        "categoria": "repetidos", "ordem": 2, "acao": None, "comparar": "cliente", "resolver": "São pessoas diferentes",
        "o_que_e": "O texto da planilha trazia um CPF/CNPJ que já pertence a outro cadastro, então o documento não foi preenchido neste.",
        "o_que_fazer": "Compare os dois cadastros. Se for a mesma pessoa, use “Manter este e unir o outro”. Se não, confira o documento no papel e preencha em Editar cliente.",
    },
    MOTIVO_CONTRATO_REPETIDO: {
        "categoria": "repetidos", "ordem": 3, "acao": None, "comparar": "contrato", "resolver": "Não são repetidos",
        "o_que_e": "O mesmo cliente tem mais de um contrato com a mesma data e o mesmo número. Nada foi unido nem apagado.",
        "o_que_fazer": "Compare os contratos. Se forem o mesmo contrato lançado duas vezes, exclua o repetido na ficha (não dá para desfazer). Se não, marque “Não são repetidos”.",
    },
    MOTIVO_CLIENTE_SEM_DOCUMENTO: {
        "categoria": "repetidos", "ordem": 4, "acao": None, "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "Este cliente não tem CPF/CNPJ e a planilha o escrevia de jeitos diferentes (as variações estão no detalhe).",
        "o_que_fazer": "Abra o cadastro, confira o nome certo e preencha o CPF/CNPJ em Editar cliente; ao salvar com o documento, o item sai da fila.",
    },
    MOTIVO_SEM_PRECO_DE_VENDA: {
        "categoria": "outros", "ordem": 1, "acao": None, "comparar": None, "resolver": "Marcar como resolvido",
        "o_que_e": "Este equipamento de venda está sem preço.",
        "o_que_fazer": "Defina o preço em Equipamentos → Editar; ao salvar, o item sai da fila.",
    },
}

# O que a pessoa pode decidir sobre um item de contrato que não é um equipamento do catálogo (melhoria 3 da análise de 12/11/2026): a decisão fica escrita no item da Fila (coluna
# `decisao`), aparece na aba Resolvidos e na Atividade. O item continua sem equipamento: acessório e peça solta não têm controle de estoque.
DECISAO_ACESSORIO = "É acessório (sem controle de estoque)"
DECISAO_SEM_SENTIDO = "Texto sem sentido (não é um material)"
DECISAO_HISTORICO = "Histórico antigo: deixado como está"
DECISOES_DO_ITEM = {"acessorio": DECISAO_ACESSORIO, "sem_sentido": DECISAO_SEM_SENTIDO}

GUIA_PADRAO = {
    "categoria": "outros", "ordem": 99, "acao": None, "comparar": None, "resolver": "Marcar como resolvido",
    "o_que_e": "O sistema marcou este item para uma conferência manual.",
    "o_que_fazer": "Abra a ficha, confira o que o detalhe diz e, quando estiver certo, marque como resolvido.",
}


def guia_do_motivo(motivo):
    """O guia do motivo (um dicionário com todas as chaves), ou o GUIA_PADRAO para um motivo que o sistema não conhece."""
    return GUIA.get(motivo, GUIA_PADRAO)


def motivos_por_categoria(motivos):
    """Separa os motivos da tela em grupos: [(chave, nome, frase do grupo, [motivos]), ...] na ordem de CATEGORIAS, só com os grupos que têm algum motivo. `motivos` é uma lista de dicionários
    com a chave "motivo" (e quantos itens: "c"); dentro do grupo, a ordem do guia e, para o mesmo lugar, o que tem mais itens primeiro."""
    grupos = []
    for chave, nome, frase in CATEGORIAS:
        do_grupo = [m for m in motivos if guia_do_motivo(m["motivo"])["categoria"] == chave]
        do_grupo.sort(key=lambda m: (guia_do_motivo(m["motivo"])["ordem"], -m.get("c", 0), m["motivo"]))
        if do_grupo:
            grupos.append((chave, nome, frase, do_grupo))
    return grupos
