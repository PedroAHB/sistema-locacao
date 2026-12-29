"""Ponto de entrada do Sistema de Locação — inicia o servidor local e abre o sistema no
navegador padrão do computador.

Este computador funciona como o "principal": os dados ficam salvos aqui, e outros
computadores da empresa podem acessar o mesmo sistema abrindo um navegador e digitando
o endereço de rede mostrado na tela de Configurações — sem precisar instalar nada.

Esta janela de comando precisa continuar aberta enquanto o sistema estiver em uso —
fechá-la desliga o sistema para todo mundo que estiver usando (inclusive outros
computadores da rede).

Quem inicia é o "Iniciar Sistema de Locacao.bat", que roda este arquivo de novo se o servidor cair sozinho. Por isso o código de saída diz o que aconteceu:
0 = a pessoa encerrou (Ctrl+C); 10 = o sistema já estava aberto (só abriu o navegador); 2 = o servidor parou sozinho; 4 = falhou logo ao iniciar. O que
acontece fica em data/logs/servidor.log. Opções: --sem-navegador (não abre o navegador; usado no início com o Windows) e --reinicio (o .bat usa quando
sobe de novo depois de uma queda). A variável de ambiente LOCACAO_PORTA troca a porta (padrão 8740).

Para saber por que o sistema parou quando ninguém viu: a cada minuto este arquivo regrava data/logs/vivo.json (a "batida de vida": o processo, a hora e o estado). Se a janela é
fechada, a pessoa sai do Windows ou o computador desliga, isso fica no servidor.log e no vivo.json; e na próxima abertura o servidor.log diz quando foi a última batida do
sistema anterior se ele sumiu sem avisar (encerrado à força, por exemplo pelo app que o iniciou ao fechar, pelo Gerenciador de Tarefas ou por falta de energia).
"""
import argparse
import copy
import datetime
import http.client
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
HOST = "0.0.0.0"          # aceita conexões de outros computadores da rede local
HOST_LOCAL = "127.0.0.1"  # o navegador deste computador sempre usa o endereço local
PORTA_PREFERIDA = 8740

COD_ENCERRADO = 0
COD_PAROU_SOZINHO = 2
COD_FALHOU_AO_INICIAR = 4
COD_JA_ESTAVA_NO_AR = 10
SEGUNDOS_DE_ABERTURA = 20    # servidor que cai antes disso é "falha ao iniciar" (o .bat desiste depois de 3 seguidas)
SEGUNDOS_PARA_A_PORTA = 20   # espera a porta ficar livre (o servidor anterior ainda pode estar se despedindo) antes de usar outra
ARQUIVO_DA_BATIDA = "vivo.json"
SEGUNDOS_ENTRE_BATIDAS = 60
EVENTOS_DO_CONSOLE = {2: "a janela foi fechada", 5: "a pessoa saiu do Windows (logoff)", 6: "o Windows está desligando"}   # CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT


def explicar_banco_danificado(erro):
    """Se o sistema não abriu porque o arquivo do banco está ilegível (queda de energia no meio de uma troca, disco com defeito...), devolve o passo a passo
    para voltar ao último backup que abre; senão, None. Não restaura nada sozinho: trocar o banco é decisão de quem cuida do sistema."""
    texto = ""
    atual, passos = erro, 0
    while atual is not None and passos < 6:
        texto += " " + str(atual).lower()
        atual, passos = atual.__cause__ or atual.__context__, passos + 1
    if "malformed" not in texto and "not a database" not in texto:
        return None
    try:
        from app.backup import ultimo_backup_que_abre
        backup = ultimo_backup_que_abre()
    except Exception:  # noqa: BLE001
        backup = None
    if backup is None:
        return "O banco de dados está danificado e nenhum backup da pasta data\\backups abre. Avise quem cuida do sistema; não apague nada."
    return (f"O banco de dados está danificado (arquivo ilegível). O backup mais recente que abre é {backup.name}. Para voltar a ele:\n"
            "  1. Feche esta janela.\n"
            f"  2. Na pasta data, apague locacao.db, locacao.db-wal e locacao.db-shm (se existirem) e copie data\\backups\\{backup.name} para data, "
            "trocando o nome da cópia para locacao.db.\n"
            "  3. Abra o sistema de novo. Só o que foi lançado depois da hora desse backup precisa ser lançado outra vez.")


def pasta_dos_logs():
    return Path(os.environ.get("LOCACAO_DADOS") or BASE_DIR / "data") / "logs"


class _FormatoDoServidor(logging.Formatter):
    """Diz quais linhas do servidor.log são do uvicorn."""

    def format(self, record):
        record.de_quem = "uvicorn: " if record.name.startswith("uvicorn") else ""
        return super().format(record)


def log_do_servidor():
    """Registro de início, queda e encerramento (data/logs/servidor.log), com rodízio de arquivos."""
    lg = logging.getLogger("locacao.servidor")
    if not lg.handlers:
        pasta = pasta_dos_logs()
        pasta.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(pasta / "servidor.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(_FormatoDoServidor("%(asctime)s %(levelname)s %(de_quem)s%(message)s"))
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.propagate = False
    return lg


# ------------------------------------------------------------------------------------------ batida de vida
def _agora():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _kernel32():
    """A kernel32 com os tipos das chamadas declarados (sem isso, um número de 64 bits estoura e a chamada falha em silêncio). Instância própria: não mexe na que o resto do Python usa."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    return k


def processo_vivo(pid):
    """Existe um processo com esse número agora? (No Windows não dá para usar os.kill(pid, 0): o 0 lá é um Ctrl+C.)"""
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = _kernel32()
    h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        codigo = wintypes.DWORD()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(codigo))) and codigo.value == 259      # 259 = STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def processo_em_job(pid):
    """O processo `pid` está num "job" do Windows (um grupo de processos que morrem juntos)? False se não dá para saber ou se não é Windows."""
    if os.name != "nt" or not pid:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k = _kernel32()
        h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            dentro = wintypes.BOOL()
            return bool(k.IsProcessInJob(h, None, ctypes.byref(dentro))) and bool(dentro.value)
        finally:
            k.CloseHandle(h)
    except Exception:  # noqa: BLE001
        return False


def preso_a_um_job():
    """True se o programa que ABRIU o sistema está num job do Windows: quando esse job se fecha (o app que o criou foi fechado ou atualizado), tudo que está nele cai junto. Foi o que
    derrubou o sistema aberto por dentro de outro programa. Olha o pai e não o próprio processo, porque o Python do .venv sempre põe o servidor num job SEU (que é normal)."""
    return processo_em_job(os.getppid())


def dados_da_batida(inicio, estado="rodando"):
    return {"pid": os.getpid(), "pid_pai": os.getppid(), "inicio": inicio, "batida": _agora(), "estado": estado}


def gravar_batida(inicio, estado="rodando"):
    """Regrava data/logs/vivo.json (num arquivo ao lado, que depois troca o de verdade: nunca fica pela metade). Um erro de disco nunca derruba o sistema."""
    try:
        pasta = pasta_dos_logs()
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / ARQUIVO_DA_BATIDA
        provisorio = pasta / (ARQUIVO_DA_BATIDA + ".novo")
        provisorio.write_text(json.dumps(dados_da_batida(inicio, estado), ensure_ascii=False), encoding="utf-8")
        os.replace(provisorio, alvo)
        return True
    except OSError:
        return False


def ler_batida_anterior():
    try:
        dado = json.loads((pasta_dos_logs() / ARQUIVO_DA_BATIDA).read_text(encoding="utf-8"))
        return dado if isinstance(dado, dict) else None
    except (OSError, ValueError):
        return None


def avisar_se_o_anterior_sumiu(log, vivo=processo_vivo):
    """Ao abrir: se o vivo.json do sistema anterior ainda diz "rodando" e o processo dele não existe mais, ele foi encerrado à força, sem passar por nenhum aviso. Devolve a
    batida anterior nesse caso (para os testes), senão None."""
    antes = ler_batida_anterior()
    if not antes or antes.get("estado") != "rodando" or antes.get("pid") == os.getpid() or vivo(antes.get("pid")):
        return None
    log.warning("o sistema anterior (pid %s, aberto às %s) parou SEM AVISO: a última batida de vida foi às %s, então ele sumiu até 1 minuto depois disso. Não foi janela fechada, "
                "saída do Windows nem desligamento (esses ficam registrados): foi um encerramento à força (o programa que o abriu foi fechado, o Gerenciador de Tarefas, queda de "
                "energia ou falha do Windows).", antes.get("pid"), antes.get("inicio"), antes.get("batida"))
    return antes


def anotar_queda_para_a_tela(log, anterior, sumiu_sem_aviso, reinicio):
    """Se o sistema anterior caiu e este abriu de novo (ver app/queda_do_sistema.py), anota o aviso que o Dashboard mostra até alguém marcar "Entendi". Um erro aqui
    só vai para o registro: avisar na tela nunca impede o sistema de abrir."""
    try:
        from app.queda_do_sistema import anotar_ao_abrir
        if anotar_ao_abrir(anterior, sumiu_sem_aviso, reinicio, pasta_dos_logs()):
            log.warning("a queda foi anotada para o aviso do Dashboard (fica lá até alguém marcar \"Entendi\")")
    except Exception:  # noqa: BLE001
        log.exception("não foi possível anotar a queda para o aviso do Dashboard")


def iniciar_batidas(inicio, intervalo=SEGUNDOS_ENTRE_BATIDAS):
    """Grava a batida já e depois a cada `intervalo` segundos, numa thread que acaba com o processo. Devolve o Event que a para."""
    parar = threading.Event()
    gravar_batida(inicio)

    def laco():
        while not parar.wait(intervalo):          # Event.wait (e não time.sleep): não é afetado por quem troca o sleep nos testes
            gravar_batida(inicio)

    threading.Thread(target=laco, daemon=True, name="batida-de-vida").start()
    return parar


def fazer_backup_ao_fechar(log):
    """Um backup rápido (0,03 s) na hora de fechar o sistema: o que foi lançado desde o último backup fica guardado mesmo que o computador seja desligado em seguida (ele é desligado toda
    noite). Nunca atrapalha o fechamento: qualquer erro vai só para o registro."""
    try:
        from app.backup import backup_ao_fechar
        if backup_ao_fechar():
            log.info("backup feito ao fechar o sistema")
    except Exception:  # noqa: BLE001
        log.exception("não foi possível fazer o backup ao fechar o sistema")


def registrar_fim_do_console(log, inicio):
    """No Windows, fechar a janela, sair da conta ou desligar o computador encerra o sistema sem passar pelo código normal. Aqui o aviso do Windows é anotado antes: no
    servidor.log e no vivo.json. Devolve a função registrada (quem chama precisa guardá-la: se o Python a apagar, o Windows chama o nada)."""
    if os.name != "nt":
        return None
    import ctypes

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def tratador(evento):
        motivo = EVENTOS_DO_CONSOLE.get(evento)
        if motivo:
            try:
                log.warning("o sistema vai parar: %s", motivo)
                gravar_batida(inicio, f"encerrado: {motivo}")
            except Exception:  # noqa: BLE001
                pass
            fazer_backup_ao_fechar(log)          # o Windows dá uns 5 segundos antes de encerrar de vez: o backup leva 0,03 s
        return 0                                  # 0 = deixa o Windows seguir o caminho dele (encerrar)

    ctypes.windll.kernel32.SetConsoleCtrlHandler(tratador, True)
    return tratador


# ------------------------------------------------------------------------------------------ porta
def porta_livre(porta):
    """A porta está livre para o servidor? Testa no MESMO endereço em que o servidor escuta (todas as interfaces): no Windows, abrir só o 127.0.0.1
    dá "livre" mesmo com o sistema escutando em 0.0.0.0, e o segundo sistema falharia ao subir."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((HOST, porta))
        return True
    except OSError:
        return False
    finally:
        s.close()


def porta_qualquer():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((HOST_LOCAL, 0))
        return s.getsockname()[1]
    finally:
        s.close()


def sistema_no_ar(porta, timeout=2.0):
    """True se já há um Sistema de Locação respondendo em /saude nessa porta."""
    conn = http.client.HTTPConnection(HOST_LOCAL, porta, timeout=timeout)
    try:
        conn.request("GET", "/saude")
        r = conn.getresponse()
        return json.loads(r.read().decode("utf-8", "replace")).get("sistema") == "locacao"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def escolher_porta(preferida, espera=SEGUNDOS_PARA_A_PORTA, dormir=time.sleep, agora=time.monotonic, livre=porta_livre, no_ar=sistema_no_ar, qualquer=porta_qualquer):
    """(porta, situação): "livre" (a preferida está livre), "ja_no_ar" (o sistema já está respondendo nela) ou "outra" (a preferida está com outro programa
    e foi usada uma porta qualquer). Se a preferida está ocupada por algo que não responde (o servidor anterior ainda se despedindo), espera até `espera`
    segundos antes de desistir dela."""
    limite = agora() + espera
    while True:
        if no_ar(preferida):
            return preferida, "ja_no_ar"
        if livre(preferida):
            return preferida, "livre"
        if agora() >= limite:
            return qualquer(), "outra"
        dormir(1)


# ------------------------------------------------------------------------------------------ servidor
def configuracao_de_log_do_uvicorn():
    """A de sempre do uvicorn, com um arquivo a mais (data/logs/servidor.log): erros do servidor que antes só apareciam na janela agora ficam guardados."""
    import uvicorn
    cfg = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    # o mesmo gravador do log_do_servidor: com dois no mesmo arquivo, o Windows não deixa trocar de arquivo quando ele enche, e as linhas seguintes se perdem
    cfg["handlers"]["arquivo"] = {"()": lambda: log_do_servidor().handlers[0]}
    # só no "uvicorn": o "uvicorn.error" passa tudo para ele, e nos dois a mesma linha sairia repetida
    cfg["loggers"]["uvicorn"]["handlers"] = list(cfg["loggers"]["uvicorn"].get("handlers", [])) + ["arquivo"]
    return cfg


def rodar_servidor(app, porta, resultado):
    """Roda o uvicorn até ele parar e diz por quê em `resultado` (nenhum erro some em silêncio: o uvicorn chama sys.exit ao falhar, e numa thread isso
    passaria sem barulho)."""
    import uvicorn
    try:
        from app.conexoes import ConexaoComLimite
        uvicorn.run(app, host=HOST, port=porta, http=ConexaoComLimite, log_level="warning", log_config=configuracao_de_log_do_uvicorn())
        resultado["erro"] = "o uvicorn terminou sem erro (alguém mandou parar?)"
    except SystemExit as e:
        resultado["erro"] = f"o uvicorn encerrou com o código {e.code} (porta ocupada ou erro ao iniciar; veja as linhas acima no servidor.log)"
    except BaseException:  # noqa: BLE001
        resultado["erro"] = traceback.format_exc()


def ler_argumentos(argv=None):
    ap = argparse.ArgumentParser(description="Inicia o Sistema de Locação.")
    ap.add_argument("--sem-navegador", action="store_true", help="não abre o navegador")
    ap.add_argument("--reinicio", action="store_true", help="subiu de novo depois de uma queda (não abre o navegador)")
    return ap.parse_args(argv)


def principal(argv=None):
    """Devolve o código de saída (ver o começo deste arquivo)."""
    args = ler_argumentos(argv)
    abrir_navegador = not (args.sem_navegador or args.reinicio)
    log = log_do_servidor()
    preferida = int(os.environ.get("LOCACAO_PORTA") or PORTA_PREFERIDA)
    porta, situacao = escolher_porta(preferida)
    endereco = f"http://{HOST_LOCAL}:{porta}"
    if situacao == "ja_no_ar":
        print(f"O sistema já está aberto ({endereco}).")
        log.info("o sistema já estava no ar na porta %s: nada a fazer", porta)
        if abrir_navegador:
            webbrowser.open(endereco)
        return COD_JA_ESTAVA_NO_AR
    if situacao == "outra":
        print(f"A porta {preferida} está sendo usada por outro programa; usando a {porta}. (Outros computadores precisam do endereço novo, mostrado em Configurações.)")
        log.warning("a porta %s está ocupada por outro programa: usando a %s", preferida, porta)

    try:
        from app.main import app
    except Exception as erro:  # noqa: BLE001
        log.error("o sistema não conseguiu abrir (erro ao carregar):\n%s", traceback.format_exc())
        print("\nO sistema não conseguiu abrir. O detalhe está em data\\logs\\servidor.log.")
        ajuda = explicar_banco_danificado(erro)
        if ajuda:
            log.error("%s", ajuda)
            print("\n" + ajuda)
        return COD_FALHOU_AO_INICIAR

    resultado = {}
    inicio = time.monotonic()
    thread = threading.Thread(target=rodar_servidor, args=(app, porta, resultado), daemon=True)
    thread.start()
    time.sleep(0.8)
    if abrir_navegador:
        webbrowser.open(endereco)

    print("=" * 56)
    print(" Sistema de Locação")
    print("=" * 56)
    print(f" Endereço neste computador: {endereco}")
    print()
    print(" NÃO FECHE esta janela enquanto estiver usando o sistema.")
    print(" Se o sistema cair, ela tenta abrir de novo sozinha.")
    print(" Para encerrar o sistema, feche esta janela (ou Ctrl+C).")
    print("=" * 56)
    log.info("sistema iniciado na porta %s (pid %s, aberto por %s%s%s)", porta, os.getpid(), os.getppid(), "; reinício automático" if args.reinicio else "",
             "; ABERTO POR UM PROGRAMA QUE ESTÁ NUM JOB DO WINDOWS: se esse programa for fechado ou atualizado, o sistema cai junto" if preso_a_um_job() else "")
    abertura = _agora()
    anterior = ler_batida_anterior()          # antes de iniciar_batidas regravar o arquivo
    sumiu = avisar_se_o_anterior_sumiu(log)
    anotar_queda_para_a_tela(log, anterior, sumiu is not None, args.reinicio)
    parar_batidas = iniciar_batidas(abertura)
    tratador_do_console = registrar_fim_do_console(log, abertura)      # noqa: F841 — precisa ficar guardado enquanto o sistema roda

    try:
        while thread.is_alive():
            thread.join(0.5)          # em pedaços: um join sem prazo não deixa o Ctrl+C passar no Windows
    except KeyboardInterrupt:
        log.info("sistema encerrado pela pessoa (Ctrl+C)")
        parar_batidas.set()
        gravar_batida(abertura, "encerrado: Ctrl+C")
        fazer_backup_ao_fechar(log)
        print("\nSistema encerrado.")
        return COD_ENCERRADO
    vivo = time.monotonic() - inicio
    motivo = resultado.get("erro") or "o servidor terminou sem dizer por quê"
    log.error("o servidor parou depois de %.0f segundos: %s", vivo, motivo)
    parar_batidas.set()
    gravar_batida(abertura, "encerrado: o servidor parou")
    print(f"\nO servidor parou ({vivo:.0f} segundos depois de abrir). O detalhe está em data\\logs\\servidor.log.")
    return COD_FALHOU_AO_INICIAR if vivo < SEGUNDOS_DE_ABERTURA else COD_PAROU_SOZINHO


if __name__ == "__main__":
    sys.exit(principal())
