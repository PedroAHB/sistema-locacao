@echo off
title Sistema de Locacao (nao feche esta janela)
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
rem Usa o ambiente isolado (.venv), se ele existir; senao, o Python do computador.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
set "OPCOES=%*"
set "FALHAS=0"
rem Pasta dos registros: a dos dados do sistema (a variavel LOCACAO_DADOS troca; o padrao e data).
set "LOGS=%CD%\data\logs"
if defined LOCACAO_DADOS set "LOGS=%LOCACAO_DADOS%\logs"

rem Deixa os outros computadores da mesma rede abrirem o sistema (a porta do Windows). So faz algo na primeira vez neste computador.
call :liberar_rede

:inicio
set "INI=0"
for /f %%s in ('powershell -NoProfile -Command "[int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()"') do set "INI=%%s"
"%PY%" run.py %OPCOES%
set "CODIGO=%errorlevel%"
rem 0 = a pessoa encerrou (Ctrl+C); 10 = o sistema ja estava aberto: nesses casos nao abre de novo.
if "%CODIGO%"=="0" goto fim
if "%CODIGO%"=="10" goto fim
rem Funcionou por mais de 30 segundos = nao foi falha ao abrir: zera a conta. Antes disso conta como falha; 3 seguidas e desiste.
set "FIM=0"
for /f %%s in ('powershell -NoProfile -Command "[int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()"') do set "FIM=%%s"
set /a DUROU=FIM-INI
if %DUROU% GEQ 30 (set "FALHAS=0") else (set /a FALHAS+=1)
if %FALHAS% GEQ 3 goto desistiu
echo.
echo O sistema parou (codigo %CODIGO%) depois de %DUROU% segundos. Abrindo de novo em 5 segundos...
echo O motivo fica registrado em data\logs\servidor.log.
if not exist "%LOGS%" mkdir "%LOGS%"
echo %date% %time:~0,8% [iniciar.bat] o sistema parou ^(codigo %CODIGO%, %DUROU% segundos^); abrindo de novo >> "%LOGS%\servidor.log"
timeout /t 5 /nobreak >nul
set "OPCOES=--reinicio %*"
goto inicio

:desistiu
echo.
echo O sistema nao conseguiu abrir 3 vezes seguidas. O motivo esta em data\logs\servidor.log.
echo Avise quem cuida do sistema.
pause
goto fim

:fim
exit /b

rem ---------------------------------------------------------------------------------------------------------------------------
rem (O "call" antes do netsh deixa os testes trocarem o netsh por um de mentira; no uso normal nao muda nada.)
rem Abre a porta do sistema no Windows so para os computadores da mesma rede (ver "Liberar Acesso em Rede.bat"). O Windows pede a
rem permissao de administrador UMA vez; depois a regra fica e isto nao faz mais nada. Quem responder Nao nao e perguntado de novo
rem (o arquivo data\rede_recusada.txt guarda isso): o sistema abre do mesmo jeito, so neste computador.
:liberar_rede
if defined LOCACAO_DADOS goto :eof
if exist "data\rede_recusada.txt" goto :eof
call netsh advfirewall firewall show rule name="Sistema de Locacao - acesso pela rede local (porta 8740)" >nul 2>&1
if not errorlevel 1 goto :eof
echo.
echo Liberando o acesso dos outros computadores da mesma rede (Wi-Fi ou cabo).
echo O Windows vai pedir permissao de administrador, so desta vez: responda Sim.
call "%~dp0Liberar Acesso em Rede.bat" /auto
call netsh advfirewall firewall show rule name="Sistema de Locacao - acesso pela rede local (porta 8740)" >nul 2>&1
if not errorlevel 1 goto :eof
if not exist data mkdir data
echo recusada> "data\rede_recusada.txt"
echo.
echo O acesso pela rede nao foi liberado: o sistema abre normalmente, so neste computador.
echo Para liberar depois, de duplo clique em "Liberar Acesso em Rede.bat" (pasta Ferramentas).
echo.
goto :eof
