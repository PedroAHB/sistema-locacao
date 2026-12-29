"""Módulo de Manutenção — regras e cálculos.

Tudo aqui trabalha sobre o cadastro de equipamentos que já existe (equipamentos +
equipamento_unidades): não há cadastro paralelo de máquinas para manutenção. Duas
decisões de desenho valem para o módulo inteiro:

- O que dá para calcular nunca é guardado: situação de um plano preventivo, status de
  manutenção de uma unidade, custo total e horas desde a última manutenção saem sempre
  de consultas na hora (mesmo princípio já usado em saldo de contrato e histórico de
  unidade). Assim nada fica dessincronizado.
- "Bloqueia locação" tem uma regra só, em _SQL_BLOQUEANTE: uma OS em análise, em
  manutenção ou aguardando peça segura a unidade; uma OS ainda "aberta" também segura,
  exceto a preventiva/inspeção agendada para uma data futura (essa ainda permite alugar
  até chegar o dia).

Este módulo foi dividido por assunto em arquivos deste pacote; este arquivo (a "fachada") só junta tudo de volta, e `from app import manutencao as manut` (e
`manut.nome` nas páginas) continua funcionando para qualquer nome, como quando isto era um arquivo só.

Camadas (cada módulo só usa os que vêm antes nesta lista):
- base             — rótulos, limites e pequenas funções de apoio (datas, números, textos);
- disponibilidade  — "bloqueia locação": o que segura uma unidade ou um equipamento por causa de uma OS;
- horimetro        — leituras do horímetro das unidades;
- planos           — planos preventivos: situação, avaliação, atenção e gravação;
- ordens           — ordens de serviço: criar, andamento, custos e histórico;
- painel           — resumos do Dashboard, alertas e indicadores.

Se for acrescentar uma função nova, ponha no módulo do assunto dela; `tests/test_pacote_manutencao.py` confere que a fachada e as camadas continuam em ordem.
"""

from app.manutencao.base import (
    LIMITE_SALTO_HORIMETRO, LIMITE_QUANTIDADE_SEM_TOTAL, TIPOS_OS, STATUS_OS, STATUS_FLUXO, STATUS_ABERTOS, PRIORIDADES, CATEGORIAS_CUSTO,
    SITUACAO_PLANO_LABELS, SITUACAO_FROTA_LABELS, PILL_STATUS_OS, PILL_SITUACAO_PLANO, PILL_PRIORIDADE, fmt_horas, _fmt_num, _plural, _hoje, _data,
    data_valida, _passou_do_limite, _ler_float, _br,
)  # noqa: F401
from app.manutencao.disponibilidade import (
    STATUS_EM_MANUTENCAO, _SQL_BLOQUEANTE, bloqueios, resumo_equipamentos, validar_disponibilidade, patrimonios_bloqueados,
    anexar_manutencao_ao_catalogo,
)  # noqa: F401
from app.manutencao.horimetro import (
    _log, _aviso_de_salto, registrar_leitura, ultima_leitura, _data_br, corrigir_ultima_leitura, leituras_unidade, resumo_horimetro,
    ultima_manutencao_concluida,
)  # noqa: F401
from app.manutencao.planos import (
    _ORDEM_SITUACAO, _mensagem_criterio, avaliar_plano, resumo_uso_em_campo, planos_avaliados, salvar_plano, _limite_texto, atencao,
)  # noqa: F401
from app.manutencao.ordens import (
    criar_os, CAMPOS_EDITAVEIS_OS, atualizar_os, _registrar_status, mudar_status, concluir_os, o_que_sai_com_a_exclusao, excluir_os, _MSG_CONTA_PAGA, _conta_do_custo_paga,
    _apagar_conta_do_custo, adicionar_custo, remover_custo, custos_da_os, historico_status_os, historico, custos_resumo, os_do_contexto,
    SQL_OS_COM_CUSTO, custos_por_categoria, TIPOS_DE_TROCA, unidade_do_atalho, atalhos_de_manutencao_do_relatorio,
)  # noqa: F401
from app.manutencao.painel import DIAS_LIBERADO_RECENTE, resumo_dashboard, contagem_alertas, indicadores  # noqa: F401
