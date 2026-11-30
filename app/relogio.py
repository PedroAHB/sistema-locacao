"""O relógio do computador: quanto o sistema aceita de diferença entre dois relógios antes de dizer que um deles está errado.

Um relógio errado (pilha da placa fraca, data mexida à mão, fuso trocado) não perde dado nenhum, mas faz o sistema errar sem avisar: o aviso de "data que ainda não chegou", os dias de
atraso, os vencimentos e a validade do login usam o relógio do servidor (o computador onde o sistema roda), e as datas que as pessoas digitam nos formulários saem do relógio de quem
está com a tela aberta. A tolerância é a mesma em todo lugar (achado DAT-07 do teste de datas de 19/10/2026):

- backup com data do futuro (app/backup.py: o aviso amarelo do Dashboard);
- login com data do futuro, que deixa de valer (app/auth.py);
- relógio do navegador diferente do do servidor (a faixa de aviso de todas as telas: app/routers/relogio.py e app/static/js/relogio.js).
"""
import time

TOLERANCIA_DO_RELOGIO_MINUTOS = 10      # até 10 minutos de diferença ainda é "o mesmo relógio" (sincronia do Windows, segundos de rede, um backup feito agora)


def agora_em_milissegundos():
    """A hora do servidor, em milissegundos desde 1970 (não depende de fuso: serve para comparar com o relógio de outro computador)."""
    return int(time.time() * 1000)
