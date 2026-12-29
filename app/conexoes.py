"""Limite de conexões ao mesmo tempo, por aparelho e no total: um aparelho da rede com defeito (ou de má-fé) não prende o sistema dos outros.

Um navegador abre no máximo 6 conexões com o mesmo endereço, então os limites ficam bem acima do uso do escritório. O run.py entrega esta classe ao uvicorn."""
import logging
from collections import Counter

from uvicorn.protocols.http.h11_impl import H11Protocol

CONEXOES_POR_APARELHO = 60
CONEXOES_NO_TOTAL = 400               # o próprio computador do sistema (127.0.0.1) entra mesmo com o total cheio: quem cuida dele não fica de fora
SEGUNDOS_SEM_RECEBER_NADA = 60        # um pedido que parou no meio, ou uma conexão que nunca pediu nada (o notebook saiu da rede), não ocupa lugar para sempre
_abertas = Counter()                  # aparelho -> conexões abertas; só o laço do servidor mexe aqui, então não precisa de trava
_log = logging.getLogger("uvicorn.error")          # vai para o data/logs/servidor.log


class ConexaoComLimite(H11Protocol):
    contada = False
    vigia = None

    def connection_made(self, transport):
        self.aparelho = (transport.get_extra_info("peername") or ("?",))[0]
        if _abertas[self.aparelho] >= CONEXOES_POR_APARELHO or (_abertas.total() >= CONEXOES_NO_TOTAL and self.aparelho != "127.0.0.1"):
            transport.abort()
            return
        _abertas[self.aparelho] += 1
        self.contada = True
        if _abertas[self.aparelho] == CONEXOES_POR_APARELHO:
            _log.warning("o aparelho %s chegou a %s conexões ao mesmo tempo: as próximas dele são recusadas até alguma fechar", self.aparelho, CONEXOES_POR_APARELHO)
        super().connection_made(transport)
        self.ultimo_dado = self.loop.time()
        self.vigia = self.loop.call_later(SEGUNDOS_SEM_RECEBER_NADA, self._conferir_se_parou)

    def data_received(self, data):
        if self.contada:
            self.ultimo_dado = self.loop.time()
            super().data_received(data)

    def connection_lost(self, exc):
        if not self.contada:
            return
        self.contada = False
        self.vigia.cancel()
        _abertas[self.aparelho] -= 1
        if _abertas[self.aparelho] <= 0:
            del _abertas[self.aparelho]
        super().connection_lost(exc)

    def _conferir_se_parou(self):
        """Fecha a conexão que está há tempo demais esperando o aparelho. Nunca a que espera o sistema: um relatório ou uma importação demorada termina."""
        if self.transport.is_closing():
            return
        esperando_o_aparelho = self.cycle is None or self.cycle.response_complete or (self.cycle.more_body and not self.flow.read_paused)
        falta = SEGUNDOS_SEM_RECEBER_NADA - (self.loop.time() - self.ultimo_dado)
        if esperando_o_aparelho and falta <= 0:
            self.transport.close()
            return
        self.vigia = self.loop.call_later(falta if falta > 0 else SEGUNDOS_SEM_RECEBER_NADA, self._conferir_se_parou)
