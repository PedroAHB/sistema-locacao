"""run.py e os .bat de início (Fase 2): o sistema abre de novo sozinho se cair, não sobe dois, diz o motivo no data/logs/servidor.log e usa o ambiente .venv
quando ele existe. O laço de reinício do .bat é conferido por leitura (e à mão, matando o processo); aqui ficam os códigos de saída e a escolha da porta."""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time as time_real
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
FERRAMENTAS = RAIZ / "Ferramentas"          # todos os .bat ficam aqui
sys.path.insert(0, str(RAIZ))
import run  # noqa: E402


class _Fake(BaseHTTPRequestHandler):
    resposta = b""

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.resposta)

    def log_message(self, *a):
        pass


def _servidor_falso(corpo, teste):
    classe = type("H", (_Fake,), {"resposta": corpo})
    srv = HTTPServer(("127.0.0.1", 0), classe)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    teste.addCleanup(srv.server_close)
    teste.addCleanup(srv.shutdown)
    return srv


class SistemaNoAr(unittest.TestCase):
    def test_reconhece_o_locacao_pelo_saude(self):
        srv = _servidor_falso(json.dumps({"ok": True, "sistema": "locacao", "versao": "x"}).encode(), self)
        self.assertTrue(run.sistema_no_ar(srv.server_address[1]))

    def test_outro_programa_na_porta_nao_conta(self):
        srv = _servidor_falso(b'{"ok": true, "sistema": "outro"}', self)
        self.assertFalse(run.sistema_no_ar(srv.server_address[1]))
        srv2 = _servidor_falso(b"<html>nao e json</html>", self)
        self.assertFalse(run.sistema_no_ar(srv2.server_address[1]))

    def test_porta_sem_ninguem_nao_conta(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            livre = s.getsockname()[1]
        self.assertFalse(run.sistema_no_ar(livre, timeout=0.5))


class EscolherPorta(unittest.TestCase):
    def _relogio(self):
        t = [0.0]
        return (lambda: t[0]), (lambda s: t.__setitem__(0, t[0] + s))

    def test_porta_livre_e_a_preferida(self):
        agora, dormir = self._relogio()
        self.assertEqual(run.escolher_porta(8740, livre=lambda p: True, no_ar=lambda p: False, agora=agora, dormir=dormir), (8740, "livre"))

    def test_se_o_sistema_ja_esta_la_nao_sobe_outro(self):
        agora, dormir = self._relogio()
        self.assertEqual(run.escolher_porta(8740, livre=lambda p: False, no_ar=lambda p: True, agora=agora, dormir=dormir), (8740, "ja_no_ar"))

    def test_espera_o_servidor_anterior_se_despedir(self):
        agora, dormir = self._relogio()
        chamadas = []

        def livre(p):
            chamadas.append(agora())
            return len(chamadas) >= 4          # livre na 4ª olhada (3 segundos depois)

        self.assertEqual(run.escolher_porta(8740, livre=livre, no_ar=lambda p: False, agora=agora, dormir=dormir), (8740, "livre"))
        self.assertEqual(chamadas, [0, 1, 2, 3])

    def test_o_teste_de_porta_livre_enxerga_um_servidor_escutando_em_todas_as_interfaces(self):
        """O erro que o teste real do .bat achou: abrir só o 127.0.0.1 dava "livre" no Windows com o servidor em 0.0.0.0."""
        with socket.socket() as servidor:
            servidor.bind(("0.0.0.0", 0))
            servidor.listen()
            porta = servidor.getsockname()[1]
            self.assertFalse(run.porta_livre(porta))
        self.assertTrue(run.porta_livre(porta))

    def test_o_log_do_uvicorn_vai_para_o_arquivo_uma_vez_so(self):
        cfg = run.configuracao_de_log_do_uvicorn()
        self.assertIn("arquivo", cfg["loggers"]["uvicorn"]["handlers"])
        self.assertNotIn("arquivo", cfg["loggers"]["uvicorn.error"].get("handlers", []))

    def test_servidor_log_troca_de_arquivo_quando_enche_e_nao_perde_linhas(self):
        import logging.config
        import tempfile
        log = logging.getLogger("locacao.servidor")
        nossos, do_uvicorn = log.handlers[:], logging.getLogger("uvicorn").handlers[:]
        log.handlers.clear()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, mock.patch("run.pasta_dos_logs", lambda: Path(pasta)):
            try:
                run.log_do_servidor().info("abriu")
                logging.config.dictConfig(run.configuracao_de_log_do_uvicorn())
                run.log_do_servidor().info("sistema iniciado")                 # como no principal(): depois de o uvicorn abrir
                logging.getLogger("uvicorn").handlers = [h for h in logging.getLogger("uvicorn").handlers if hasattr(h, "baseFilename")]        # sem escrever na janela
                for i in range(1100):
                    logging.getLogger("uvicorn.error").warning("pedido malfeito %d %s", i, "x" * 1000)
                run.log_do_servidor().info("motivo da parada")
                textos = [(Path(pasta) / n).read_text(encoding="utf-8") for n in ("servidor.log.1", "servidor.log")]
            finally:
                for h in {*log.handlers, *logging.getLogger("uvicorn").handlers}:
                    h.close()
                log.handlers, logging.getLogger("uvicorn").handlers = nossos, do_uvicorn
        self.assertIn("INFO abriu", textos[0])
        self.assertIn("WARNING uvicorn: pedido malfeito 0 ", textos[0])
        self.assertIn("WARNING uvicorn: pedido malfeito 1099 ", textos[1])
        self.assertIn("INFO motivo da parada", textos[1])

    def test_porta_de_outro_programa_usa_outra_depois_de_esperar(self):
        agora, dormir = self._relogio()
        porta, situacao = run.escolher_porta(8740, espera=5, livre=lambda p: False, no_ar=lambda p: False, agora=agora, dormir=dormir, qualquer=lambda: 54321)
        self.assertEqual((porta, situacao), (54321, "outra"))
        self.assertGreaterEqual(agora(), 5)


class Principal(unittest.TestCase):
    def setUp(self):
        for alvo in ("time.sleep", "webbrowser.open"):
            p = mock.patch(f"run.{alvo}")
            self.__dict__[alvo.replace(".", "_")] = p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(run, "registrar_fim_do_console", return_value=None)      # o tratador de verdade ficaria registrado no processo dos testes
        p.start()
        self.addCleanup(p.stop)

    def _rodar(self, argv=()):
        with contextlib.redirect_stdout(io.StringIO()) as saida:
            codigo = run.principal(list(argv))
        return codigo, saida.getvalue()

    def test_sistema_ja_aberto_so_abre_o_navegador_e_sai_com_10(self):
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "ja_no_ar")):
            codigo, texto = self._rodar()
        self.assertEqual(codigo, run.COD_JA_ESTAVA_NO_AR)
        self.assertEqual(self.webbrowser_open.call_count, 1)
        self.assertIn("já está aberto", texto)

    def test_no_inicio_com_o_windows_nao_abre_o_navegador(self):
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "ja_no_ar")):
            self._rodar(["--sem-navegador"])
            self._rodar(["--reinicio"])
        self.webbrowser_open.assert_not_called()

    def test_erro_ao_carregar_o_sistema_sai_com_4_e_deixa_o_motivo_no_log(self):
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), mock.patch.dict(sys.modules, {"app.main": None}):
            codigo, texto = self._rodar()
        self.assertEqual(codigo, run.COD_FALHOU_AO_INICIAR)
        self.assertIn("servidor.log", texto)
        log = (run.pasta_dos_logs() / "servidor.log").read_text(encoding="utf-8")
        self.assertIn("não conseguiu abrir", log)

    def _servidor_que_para(self, erro):
        def falso(app, porta, resultado):
            resultado["erro"] = erro
        return mock.patch.object(run, "rodar_servidor", side_effect=falso)

    def test_servidor_que_cai_logo_ao_abrir_sai_com_4(self):
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), self._servidor_que_para("porta ocupada"):
            codigo, texto = self._rodar()
        self.assertEqual(codigo, run.COD_FALHOU_AO_INICIAR)
        self.assertIn("servidor.log", texto)
        self.assertIn("porta ocupada", (run.pasta_dos_logs() / "servidor.log").read_text(encoding="utf-8"))

    def test_servidor_que_cai_depois_de_um_tempo_sai_com_2_para_o_bat_abrir_de_novo(self):
        with mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), self._servidor_que_para("Traceback: algo quebrou"), mock.patch.object(run, "SEGUNDOS_DE_ABERTURA", -1):
            codigo, _ = self._rodar()
        self.assertEqual(codigo, run.COD_PAROU_SOZINHO)
        self.assertEqual(run.ler_batida_anterior()["estado"], "encerrado: o servidor parou")

    def test_ctrl_c_encerra_de_vez_com_0(self):
        class FioFalso:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass

            def is_alive(self):
                return True

            def join(self, timeout=None):
                raise KeyboardInterrupt

        with mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), mock.patch.object(run.threading, "Thread", FioFalso), \
                mock.patch.object(run, "fazer_backup_ao_fechar") as fechar:          # (o de verdade criaria um backup do banco da pasta onde o teste roda)
            codigo, texto = self._rodar()
        self.assertEqual(codigo, run.COD_ENCERRADO)
        self.assertIn("Sistema encerrado", texto)
        self.assertEqual(run.ler_batida_anterior()["estado"], "encerrado: Ctrl+C")                    # o próximo início sabe que foi de propósito
        fechar.assert_called_once()                                                                    # e o que foi lançado até agora fica num backup

    def test_porta_de_outro_programa_avisa_e_registra(self):
        with mock.patch.object(run, "escolher_porta", return_value=(54321, "outra")), mock.patch.dict(sys.modules, {"app.main": None}):
            _, texto = self._rodar()
        self.assertIn("54321", texto)
        self.assertIn("outro programa", texto)

    def test_a_porta_pode_ser_trocada_por_variavel_de_ambiente(self):
        with mock.patch.dict("os.environ", {"LOCACAO_PORTA": "8799"}), mock.patch.object(run, "escolher_porta", return_value=(8799, "ja_no_ar")) as esc:
            self._rodar()
        self.assertEqual(esc.call_args.args[0], 8799)


class ArquivosBat(unittest.TestCase):
    def test_todos_os_bat_ficam_na_pasta_ferramentas_e_nenhum_solto_na_raiz(self):
        self.assertEqual(sorted(p.name for p in RAIZ.glob("*.bat")), [], "os .bat ficam todos na pasta Ferramentas")
        self.assertEqual(sorted(p.name for p in FERRAMENTAS.glob("*.bat")), [
            "Criar Atalho na Area de Trabalho.bat", "Criar Usuario.bat", "Iniciar Sistema de Locacao.bat", "Iniciar com o Windows.bat", "Liberar Acesso em Rede.bat",
            "Nao iniciar com o Windows.bat", "Preparar Ambiente.bat", "Redefinir Senha.bat", "Restaurar Backup.bat"])

    def test_cada_bat_trabalha_na_pasta_de_cima_e_so_cita_arquivos_que_existem(self):
        for bat in sorted(FERRAMENTAS.glob("*.bat")):
            texto = bat.read_text(encoding="ascii")
            with self.subTest(bat=bat.name):
                self.assertIn('cd /d "%~dp0.."', texto, "o .bat fica em Ferramentas: a raiz do sistema é a pasta de cima")
                self.assertNotIn('cd /d "%~dp0"', texto)
                for citado in re.findall(r"(?:run\.py|tools\\[\w.]+|requirements-lock\.txt|app\\static\\img\\logo\.ico|Ferramentas\\[\w .]+\.bat)", texto):
                    self.assertTrue((RAIZ / citado.replace("\\", "/")).exists(), f"{bat.name} cita {citado}, que não existe")

    def test_todos_os_bat_sao_ascii_com_fim_de_linha_do_windows(self):
        bats = sorted(FERRAMENTAS.glob("*.bat"))
        self.assertGreaterEqual(len(bats), 5)
        for bat in bats:
            dados = bat.read_bytes()
            with self.subTest(bat=bat.name):
                dados.decode("ascii")                       # acento no .bat sai errado conforme a página de código da janela
                self.assertEqual(dados.count(b"\n"), dados.count(b"\r\n"), "fim de linha tem de ser CRLF")

    def test_o_laco_de_reinicio_do_iniciar_locacao(self):
        texto = (FERRAMENTAS / "Iniciar Sistema de Locacao.bat").read_text(encoding="ascii")
        self.assertIn(r".venv\Scripts\python.exe", texto)                 # usa o ambiente isolado quando existe
        self.assertIn('run.py %OPCOES%', texto)
        self.assertIn("--reinicio", texto)                                # sobe de novo sem abrir outra aba do navegador
        for codigo_final in ('"%CODIGO%"=="0"', '"%CODIGO%"=="10"'):
            self.assertIn(codigo_final, texto)                            # encerrou pela pessoa ou já estava aberto: não repete
        self.assertIn("%FALHAS% GEQ 3", texto)                            # não fica repetindo para sempre
        self.assertIn("%DUROU% GEQ 30", texto)                            # ...mas só conta como falha o que caiu logo ao abrir (queda de um sistema que rodava bem não conta)
        self.assertIn(r'>> "%LOGS%\servidor.log"', texto)                 # uma queda forçada não deixa log no run.py: o .bat registra a que viu
        for rotulo in re.findall(r"goto (\w+)", texto):
            self.assertRegex(texto, rf"(?m)^:{rotulo}\s*$")                # todo "goto" aponta para um rótulo que existe

    def test_o_inicio_com_o_windows_nao_abre_o_navegador_e_e_reversivel(self):
        ligar = (FERRAMENTAS / "Iniciar com o Windows.bat").read_text(encoding="ascii")
        self.assertIn("--sem-navegador", ligar)
        self.assertIn("Startup", ligar)
        desligar = (FERRAMENTAS / "Nao iniciar com o Windows.bat").read_text(encoding="ascii")
        self.assertIn("Remove-Item", desligar)
        nome = "Sistema de Locacao (inicio automatico).lnk"           # sem acento: o .bat é ASCII puro
        self.assertIn(nome, ligar)
        self.assertIn(nome, desligar)

    def test_liberar_acesso_em_rede_abre_a_porta_so_para_a_rede_local_e_pede_administrador(self):
        texto = (FERRAMENTAS / "Liberar Acesso em Rede.bat").read_text(encoding="ascii")
        self.assertIn("-LocalPort 8740", texto)
        self.assertIn("-RemoteAddress LocalSubnet", texto)                # nunca "Any": so computadores da mesma rede
        self.assertNotIn("-RemoteAddress Any", texto)
        self.assertIn("-Profile Any", texto)                              # Publica, Particular ou de Dominio: Wi-Fi ou cabo, tanto faz
        self.assertIn("-Verb RunAs", texto)                               # pede a permissao de administrador em vez de falhar
        self.assertIn("PORTA_PREFERIDA = 8740", (RAIZ / "run.py").read_text(encoding="utf-8"))      # a porta do .bat e a do sistema sao a mesma

    def test_o_arquivo_de_versoes_exatas_cobre_as_pecas_do_requirements(self):
        lock = (RAIZ / "requirements-lock.txt").read_text(encoding="utf-8").lower().replace("_", "-")
        for linha in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines():
            if linha.strip():
                self.assertIn(linha.strip().lower().replace("_", "-"), lock, linha)


@unittest.skipUnless(sys.platform == "win32", "os .bat só rodam no Windows")
class LiberarRedeNoIniciar(unittest.TestCase):
    """O Iniciar Sistema de Locacao.bat deixa o acesso dos outros computadores liberado sozinho (e só na primeira vez). Roda o .bat de verdade numa pasta temporária, mas com
    programas de MENTIRA no lugar do netsh (o firewall), do Python e do "Liberar Acesso em Rede.bat": o firewall do computador nunca é tocado."""

    def _rodar(self, regra_existe=False, liberar_cria=False, recusada=False, dados_de_teste=False):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            pasta = Path(pasta)
            raiz = pasta / "sistema"
            (raiz / "Ferramentas").mkdir(parents=True)
            (raiz / "data").mkdir()
            bin_ = pasta / "bin"
            bin_.mkdir()
            shutil.copyfile(FERRAMENTAS / "Iniciar Sistema de Locacao.bat", raiz / "Ferramentas" / "Iniciar Sistema de Locacao.bat")
            (raiz / "Ferramentas" / "Liberar Acesso em Rede.bat").write_bytes(
                b'@echo liberar %1>>"%STUB_REGISTRO%"\r\n@if defined STUB_CRIA type nul>"%STUB_REGRA%"\r\n@exit /b 0\r\n')
            (bin_ / "netsh.cmd").write_bytes(b'@if exist "%STUB_REGRA%" (exit /b 0) else (exit /b 1)\r\n')
            (bin_ / "python.cmd").write_bytes(b"@exit /b 0\r\n")
            regra, registro = pasta / "regra_existe.flag", pasta / "chamadas.txt"
            if regra_existe:
                regra.write_bytes(b"")
            if recusada:
                (raiz / "data" / "rede_recusada.txt").write_bytes(b"recusada\r\n")
            ambiente = {k: v for k, v in os.environ.items() if k not in ("LOCACAO_DADOS", "STUB_CRIA")}
            ambiente.update(PATH=str(bin_) + os.pathsep + os.environ.get("PATH", ""), STUB_REGRA=str(regra), STUB_REGISTRO=str(registro))
            if liberar_cria:
                ambiente["STUB_CRIA"] = "1"
            if dados_de_teste:
                ambiente["LOCACAO_DADOS"] = str(pasta / "dados")
            fim = subprocess.run(["cmd", "/c", str(raiz / "Ferramentas" / "Iniciar Sistema de Locacao.bat")], cwd=raiz, env=ambiente, capture_output=True, timeout=90)
            chamadas = registro.read_text(encoding="ascii").split() if registro.exists() else []
            return fim, chamadas, (raiz / "data" / "rede_recusada.txt").exists(), regra.exists()

    def test_com_a_regra_ja_criada_nada_e_perguntado_nem_chamado(self):
        fim, chamadas, recusada, regra = self._rodar(regra_existe=True)
        self.assertEqual((fim.returncode, chamadas, recusada, regra), (0, [], False, True))
        self.assertNotIn(b"Liberando", fim.stdout)

    def test_na_primeira_vez_chama_o_liberar_e_nao_pergunta_de_novo_depois_de_liberado(self):
        fim, chamadas, recusada, regra = self._rodar(liberar_cria=True)
        self.assertEqual((fim.returncode, chamadas, recusada, regra), (0, ["liberar", "/auto"], False, True))
        self.assertIn(b"Liberando o acesso", fim.stdout)

    def test_quem_recusa_a_permissao_abre_o_sistema_do_mesmo_jeito_e_nao_e_perguntado_de_novo(self):
        fim, chamadas, recusada, regra = self._rodar(liberar_cria=False)
        self.assertEqual((fim.returncode, chamadas, recusada, regra), (0, ["liberar", "/auto"], True, False))
        self.assertIn(b"so neste computador", fim.stdout)
        fim, chamadas, recusada, regra = self._rodar(recusada=True)          # na vez seguinte: sem chamar nada, sem aviso
        self.assertEqual((fim.returncode, chamadas), (0, []))
        self.assertNotIn(b"Liberando", fim.stdout)

    def test_com_dados_de_teste_o_firewall_nunca_e_tocado(self):
        fim, chamadas, recusada, regra = self._rodar(dados_de_teste=True)
        self.assertEqual((fim.returncode, chamadas, recusada, regra), (0, [], False, False))

    def _liberar(self, argumento="", quebra=False):
        """Roda o Liberar Acesso em Rede.bat de verdade, sem pedir administrador e com os comandos do firewall trocados por funções de MENTIRA, que só anotam o que receberam."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            raiz, registro = Path(pasta) / "a pasta", Path(pasta) / "chamadas.txt"
            (raiz / "Ferramentas").mkdir(parents=True)
            (raiz / "data").mkdir()
            (raiz / "data" / "rede_recusada.txt").write_bytes(b"recusada")
            for nome in ("net", "powershell"):                                # um programa posto na pasta do sistema por outra pessoa: nunca pode ser chamado
                (raiz / f"{nome}.bat").write_bytes(b'@echo INTRUSO>>"%STUB_REGISTRO%"\r\n@exit /b 0\r\n')
            mentira = ("function Anotar { Add-Content $env:STUB_REGISTRO ($args -join ' ') };"
                       "function Get-NetFirewallRule { [CmdletBinding()] param($DisplayName, $Direction, $Enabled, $Action) if ($DisplayName) { return };"
                       " 'python.exe=Any', 'python antigo=10.0.0.5', 'Outro programa=Any' | ForEach-Object { $n, $e = $_ -split '='; [pscustomobject]@{ DisplayName = $n; Endereco = $e } } };"
                       "function Get-NetFirewallAddressFilter { process { [pscustomobject]@{ RemoteAddress = $_.Endereco } } };"
                       "function Remove-NetFirewallRule { process { } };"
                       "function Set-NetFirewallRule { [CmdletBinding()] param([Parameter(ValueFromPipeline)]$r, $RemoteAddress) process { Anotar 'limitou' $r.DisplayName $RemoteAddress } };"
                       "function New-NetFirewallRule { [CmdletBinding()] param($DisplayName, $Direction, $Action, $Protocol, $LocalPort, $RemoteAddress, $Profile)"
                       " if ($env:STUB_QUEBRA) { throw 'recusado' }; Anotar 'criou' $Direction $Action $Protocol $LocalPort $RemoteAddress $Profile };")
            texto = (FERRAMENTAS / "Liberar Acesso em Rede.bat").read_text(encoding="ascii")
            for antes, depois in ((" -Verb RunAs", " -WindowStyle Hidden"), ('"$ErrorActionPreference = \'Stop\';"', f'"$ErrorActionPreference = \'Stop\';{mentira}"')):
                self.assertEqual(texto.count(antes), 1, antes)
                texto = texto.replace(antes, depois)
            (raiz / "Ferramentas" / "Liberar.bat").write_bytes(texto.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii"))
            ambiente = {**os.environ, "STUB_REGISTRO": str(registro), "STUB_QUEBRA": "1" if quebra else ""}
            fim = subprocess.run(["cmd", "/c", str(raiz / "Ferramentas" / "Liberar.bat"), *([argumento] if argumento else [])], cwd=raiz, env=ambiente, capture_output=True, stdin=subprocess.DEVNULL, timeout=90)
            return fim.stdout, registro.read_text(encoding="utf-8-sig").splitlines() if registro.exists() else [], (raiz / "data" / "rede_recusada.txt").exists()

    def test_o_liberar_cria_so_a_regra_do_sistema_e_nao_abre_mais_a_regra_de_outro_programa(self):
        for argumento in ("/auto", ""):
            with self.subTest(argumento):
                saida, chamadas, recusada = self._liberar(argumento)
                self.assertEqual(chamadas, ["criou Inbound Allow TCP 8740 LocalSubnet Any", "limitou python.exe LocalSubnet"], saida)
                self.assertFalse(recusada)
                self.assertEqual(b"Pronto. A porta 8740" in saida, argumento == "")

    def test_o_liberar_que_nao_deu_certo_avisa_e_guarda_a_recusa(self):
        for argumento in ("/auto", ""):
            with self.subTest(argumento):
                saida, chamadas, recusada = self._liberar(argumento, quebra=True)
                self.assertEqual((chamadas, recusada), ([], True), saida)
                self.assertEqual(b"nao foi liberado" in saida, argumento == "")

    def test_so_os_comandos_fixos_do_firewall_rodam_como_administrador(self):
        """O arquivo da pasta nunca se abre de novo como administrador, e o PowerShell é o do Windows, pelo caminho completo."""
        texto = (FERRAMENTAS / "Liberar Acesso em Rede.bat").read_text(encoding="ascii")
        self.assertNotIn("%~f0", texto)
        self.assertIn(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe", texto)
        comandos = [linha for linha in texto.splitlines() if not linha.startswith("rem ")]
        self.assertFalse([linha for linha in comandos if re.match(r"\s*(net|netsh|powershell)\b", linha)])

    def test_o_liberar_a_mao_pergunta_com_pausa_e_o_automatico_fecha_sozinho_e_apaga_a_recusa(self):
        texto = (FERRAMENTAS / "Liberar Acesso em Rede.bat").read_text(encoding="ascii")
        self.assertIn('"%~1"=="/auto"', texto)
        self.assertIn("pause", texto)
        self.assertIn(r'del "data\rede_recusada.txt"', texto)                 # liberar a mao depois de ter recusado limpa a recusa
        self.assertIn("-Wait", texto)                                         # o Iniciar espera a permissao ser dada antes de conferir
        iniciar = (FERRAMENTAS / "Iniciar Sistema de Locacao.bat").read_text(encoding="ascii")
        self.assertIn('call "%~dp0Liberar Acesso em Rede.bat" /auto', iniciar)
        self.assertIn("call :liberar_rede", iniciar)


class BackupAoFechar(unittest.TestCase):
    """fazer_backup_ao_fechar (REC-04): o backup na hora de fechar nunca atrapalha o fechamento do sistema."""

    def test_diz_no_registro_quando_fez_e_nao_diz_quando_nao_fez(self):
        log = mock.Mock()
        with mock.patch("app.backup.backup_ao_fechar", return_value=True):
            run.fazer_backup_ao_fechar(log)
        log.info.assert_called_once()
        log.reset_mock()
        with mock.patch("app.backup.backup_ao_fechar", return_value=False):
            run.fazer_backup_ao_fechar(log)
        log.info.assert_not_called()

    def test_um_erro_no_backup_vai_so_para_o_registro_e_o_fechamento_segue(self):
        log = mock.Mock()
        with mock.patch("app.backup.backup_ao_fechar", side_effect=RuntimeError("banco travado")):
            run.fazer_backup_ao_fechar(log)                           # não levanta
        log.exception.assert_called_once()


class BatidaDeVida(unittest.TestCase):
    """O diagnóstico das quedas sem aviso (Fase 6): data/logs/vivo.json diz quando o sistema esteve vivo pela última vez e como terminou."""

    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._pasta.cleanup)
        p = mock.patch.object(run, "pasta_dos_logs", return_value=Path(self._pasta.name))
        p.start()
        self.addCleanup(p.stop)
        self.log = mock.Mock()

    def _anterior(self, **campos):
        dado = {"pid": 4_000_001, "pid_pai": 1, "inicio": "2026-10-06 08:07:18", "batida": "2026-10-06 08:31:00", "estado": "rodando", **campos}
        (Path(self._pasta.name) / run.ARQUIVO_DA_BATIDA).write_text(json.dumps(dado), encoding="utf-8")

    def test_a_batida_grava_quem_quando_e_o_estado(self):
        self.assertTrue(run.gravar_batida("2026-10-06 08:00:00"))
        dado = run.ler_batida_anterior()
        self.assertEqual((dado["pid"], dado["inicio"], dado["estado"]), (os.getpid(), "2026-10-06 08:00:00", "rodando"))
        self.assertRegex(dado["batida"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertIn("pid_pai", dado)
        self.assertEqual([p.name for p in Path(self._pasta.name).iterdir()], [run.ARQUIVO_DA_BATIDA])         # nenhum arquivo provisório sobra

    def test_gravar_de_novo_troca_o_estado(self):
        run.gravar_batida("t")
        run.gravar_batida("t", "encerrado: a janela foi fechada")
        self.assertEqual(run.ler_batida_anterior()["estado"], "encerrado: a janela foi fechada")

    def test_erro_de_disco_nunca_derruba_o_sistema(self):
        arquivo = Path(self._pasta.name) / "e_um_arquivo"
        arquivo.write_text("x")
        with mock.patch.object(run, "pasta_dos_logs", return_value=arquivo / "dentro"):                 # uma pasta que não pode existir
            self.assertFalse(run.gravar_batida("t"))
            self.assertIsNone(run.ler_batida_anterior())

    def test_arquivo_estragado_ou_ausente_nao_atrapalha(self):
        self.assertIsNone(run.ler_batida_anterior())
        (Path(self._pasta.name) / run.ARQUIVO_DA_BATIDA).write_text("{não é json", encoding="utf-8")
        self.assertIsNone(run.ler_batida_anterior())
        (Path(self._pasta.name) / run.ARQUIVO_DA_BATIDA).write_text("[1, 2]", encoding="utf-8")
        self.assertIsNone(run.ler_batida_anterior())
        self.assertIsNone(run.avisar_se_o_anterior_sumiu(self.log))

    def test_o_anterior_que_sumiu_sem_aviso_e_denunciado_com_a_hora_da_ultima_batida(self):
        self._anterior()
        achou = run.avisar_se_o_anterior_sumiu(self.log, vivo=lambda pid: False)
        self.assertEqual(achou["batida"], "2026-10-06 08:31:00")
        self.log.warning.assert_called_once()
        texto = self.log.warning.call_args.args[0] % self.log.warning.call_args.args[1:]
        for trecho in ("SEM AVISO", "08:31:00", "08:07:18", "4000001", "encerramento à força"):
            self.assertIn(trecho, texto)

    def test_o_anterior_que_terminou_de_proposito_ou_segue_vivo_nao_e_denunciado(self):
        for estado in ("encerrado: Ctrl+C", "encerrado: a janela foi fechada", "encerrado: o servidor parou"):
            with self.subTest(estado=estado):
                self._anterior(estado=estado)
                self.assertIsNone(run.avisar_se_o_anterior_sumiu(self.log, vivo=lambda pid: False))
        self._anterior()                                                                                   # "rodando", mas o processo ainda existe: não é queda
        self.assertIsNone(run.avisar_se_o_anterior_sumiu(self.log, vivo=lambda pid: True))
        self._anterior(pid=os.getpid())                                                                    # o próprio processo
        self.assertIsNone(run.avisar_se_o_anterior_sumiu(self.log, vivo=lambda pid: False))
        self.log.warning.assert_not_called()

    def test_processo_vivo(self):
        self.assertTrue(run.processo_vivo(os.getpid()))
        self.assertFalse(run.processo_vivo(4_000_001))
        self.assertFalse(run.processo_vivo(0))
        self.assertFalse(run.processo_vivo(None))

    def test_as_batidas_se_repetem_ate_serem_paradas(self):
        chamadas = []
        with mock.patch.object(run, "gravar_batida", side_effect=lambda *a, **k: chamadas.append(a)):
            parar = run.iniciar_batidas("t0", intervalo=0.02)
            time_real.sleep(0.4)
            parar.set()
            time_real.sleep(0.1)
            n = len(chamadas)
            time_real.sleep(0.2)
        self.assertGreaterEqual(n, 4)                                  # a primeira, na hora, e várias depois
        self.assertEqual(len(chamadas), n)                             # depois de parada, não bate mais
        self.assertEqual({c for c in chamadas}, {("t0",)})

    @unittest.skipUnless(os.name == "nt", "os avisos do console são do Windows")
    def test_janela_fechada_logoff_e_desligamento_ficam_anotados(self):
        import ctypes
        with mock.patch.object(ctypes.windll.kernel32, "SetConsoleCtrlHandler") as registrar:
            tratador = run.registrar_fim_do_console(self.log, "2026-10-06 08:07:18")
        self.assertTrue(registrar.called)
        self.assertEqual(registrar.call_args.args[1], True)
        with mock.patch.object(run, "fazer_backup_ao_fechar") as fechar:          # (o de verdade criaria um backup do banco da pasta onde o teste roda)
            for evento, texto in run.EVENTOS_DO_CONSOLE.items():
                with self.subTest(evento=evento):
                    self.log.reset_mock()
                    fechar.reset_mock()
                    self.assertEqual(tratador(evento), 0)                  # 0: o Windows segue o caminho dele
                    self.assertIn(texto, self.log.warning.call_args.args[1])
                    self.assertEqual(run.ler_batida_anterior()["estado"], f"encerrado: {texto}")
                    fechar.assert_called_once_with(self.log)               # janela fechada, logoff e desligamento: um backup na hora de fechar
            self.log.reset_mock()
            fechar.reset_mock()
            run.gravar_batida("t")
            tratador(0)                                                    # Ctrl+C (evento 0) é tratado pelo Python: o tratador não anota
            self.log.warning.assert_not_called()
            fechar.assert_not_called()                                     # (o Ctrl+C faz o backup pelo caminho próprio, em principal)
            self.assertEqual(run.ler_batida_anterior()["estado"], "rodando")

    def test_o_inicio_conta_quem_abriu_e_se_esta_preso_a_um_job(self):
        self.assertIsInstance(run.preso_a_um_job(), bool)
        self.assertEqual(run.dados_da_batida("t")["pid_pai"], os.getppid())
        self.assertEqual(run.preso_a_um_job(), run.processo_em_job(os.getppid()))          # olha o PAI: o Python do .venv põe o servidor num job só dele, e isso é normal

    @unittest.skipUnless(os.name == "nt", "job é coisa do Windows")
    def test_a_deteccao_de_job_funciona_com_numeros_de_64_bits(self):
        """Antes de declarar os tipos das chamadas, o handle do processo (-1 como número de 64 bits) estourava e a resposta era sempre "não"."""
        import ctypes
        from ctypes import wintypes
        k = run._kernel32()
        dentro = wintypes.BOOL()
        self.assertTrue(k.IsProcessInJob(k.GetCurrentProcess(), None, ctypes.byref(dentro)))        # a chamada em si dá certo
        self.assertEqual(run.processo_em_job(os.getpid()), bool(dentro.value))
        self.assertFalse(run.processo_em_job(4_000_001))                                           # processo que não existe
        self.assertFalse(run.processo_em_job(None))

    @unittest.skipUnless(os.name == "nt", "job é coisa do Windows")
    def test_um_processo_dentro_de_um_job_de_verdade_e_reconhecido(self):
        """O pai se põe num job do Windows e abre um filho (que herda o job): o filho tem de se reconhecer como preso a um job."""
        import subprocess
        pai = (
            "import ctypes, subprocess, sys\n"
            "from ctypes import wintypes\n"
            "k = ctypes.WinDLL('kernel32', use_last_error=True)\n"
            "k.CreateJobObjectW.restype = wintypes.HANDLE\n"
            "k.GetCurrentProcess.restype = wintypes.HANDLE\n"
            "k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]\n"
            "job = k.CreateJobObjectW(None, None)\n"
            "k.AssignProcessToJobObject(job, k.GetCurrentProcess())\n"
            "filho = 'import sys; sys.path.insert(0, sys.argv[1]); import run; print(run.preso_a_um_job())'\n"
            "print(subprocess.run([sys.executable, '-c', filho, sys.argv[1]], capture_output=True, text=True).stdout.strip())\n"
        )
        r = subprocess.run([sys.executable, "-c", pai, str(RAIZ)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip().splitlines()[-1:], ["True"], r.stderr[-300:])

    def test_o_sistema_que_sumiu_e_denunciado_na_abertura_de_verdade(self):
        """Por dentro do principal(): o vivo.json deixado como "rodando" por um processo que não existe vira o aviso no servidor.log."""
        self._anterior()
        mensagens = []
        log = mock.Mock()
        log.warning.side_effect = lambda m, *a: mensagens.append(m % a)
        with mock.patch.object(run, "log_do_servidor", return_value=log), mock.patch.object(run, "escolher_porta", return_value=(8740, "livre")), \
                mock.patch.object(run, "rodar_servidor", side_effect=lambda app, porta, resultado: resultado.update(erro="x")), \
                mock.patch.object(run, "registrar_fim_do_console", return_value=None), mock.patch("run.time.sleep"), contextlib.redirect_stdout(io.StringIO()):
            run.principal(["--sem-navegador"])
        self.assertTrue(any("SEM AVISO" in m and "08:31:00" in m for m in mensagens), mensagens)


if __name__ == "__main__":
    unittest.main()
