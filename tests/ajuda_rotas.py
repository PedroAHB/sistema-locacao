"""As rotas do sistema, uma a uma, para os testes que precisam percorrer todas. Não é um teste: o nome não começa com "test", então o unittest não o coleta.

A função é a da ferramenta de retrato (tools/retrato/ajuda.py: `rotas_planas`), carregada pelo caminho do arquivo — uma só, que vale para qualquer versão do FastAPI. Por quê: a partir
da 0.142 `include_router` não copia as rotas para `app.routes` (guarda um `_IncludedRouter`), e quem lia só `app.routes` passou a achar quase nenhuma.

    from tests.ajuda_rotas import rotas_planas
    caminhos = sorted({r.path for r in rotas_planas(app) if "GET" in r.methods})
"""
import importlib.util
from pathlib import Path

_ARQUIVO = Path(__file__).resolve().parent.parent / "tools" / "retrato" / "ajuda.py"
_espec = importlib.util.spec_from_file_location("ajuda_do_retrato", _ARQUIVO)
_modulo = importlib.util.module_from_spec(_espec)
_espec.loader.exec_module(_modulo)

rotas_planas = _modulo.rotas_planas
