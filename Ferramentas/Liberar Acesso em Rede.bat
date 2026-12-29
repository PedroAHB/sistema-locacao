@echo off
title Sistema de Locacao - liberar o acesso dos outros computadores da rede
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
rem Normalmente NAO precisa abrir este arquivo: o "Iniciar Sistema de Locacao.bat" ja chama este aqui sozinho na primeira vez neste computador.
rem Use-o a mao se voce respondeu Nao quando o Windows pediu permissao e agora quer liberar, ou se os outros computadores deixaram de conseguir abrir.
rem Abre a porta 8740 do Windows SO para os computadores da mesma rede (Wi-Fi ou cabo), qualquer que seja o tipo da rede (Publica, Particular...).
rem Quem estiver fora dessa rede (internet, outra rede) continua sem acesso. O Windows pede permissao de administrador: responda Sim.
rem Com o argumento /auto (como o Iniciar chama) a janela fecha sozinha no fim, sem pedir uma tecla.

rem So os comandos do firewall escritos aqui embaixo rodam como administrador, pelo PowerShell do proprio Windows (caminho completo). Este arquivo nunca roda como
rem administrador: quem pudesse trocar um arquivo desta pasta ganharia esse poder.
rem As regras "python" que o Windows criou sozinho abertas para qualquer endereco passam a valer so para a mesma rede; as que ja tem endereco escolhido ficam como estao.
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if /i not "%~1"=="/auto" echo O Windows vai pedir permissao de administrador. Responda Sim.
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command ^
  "$comandos = {" ^
  "$ErrorActionPreference = 'Stop';" ^
  "$nome = 'Sistema de Locacao - acesso pela rede local (porta 8740)';" ^
  "Get-NetFirewallRule -DisplayName $nome -ErrorAction SilentlyContinue | Remove-NetFirewallRule;" ^
  "New-NetFirewallRule -DisplayName $nome -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8740 -RemoteAddress LocalSubnet -Profile Any | Out-Null;" ^
  "Get-NetFirewallRule -Direction Inbound -Enabled True -Action Allow | Where-Object { $_.DisplayName -like 'python*' -and ($_ | Get-NetFirewallAddressFilter).RemoteAddress -eq 'Any' } | Set-NetFirewallRule -RemoteAddress LocalSubnet -ErrorAction SilentlyContinue" ^
  "}.ToString();" ^
  "try { $p = Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -Command ' + $comandos) -Verb RunAs -Wait -PassThru; exit $p.ExitCode } catch { exit 1 }"
if errorlevel 1 goto nao_liberou
if exist "data\rede_recusada.txt" del "data\rede_recusada.txt"

if /i "%~1"=="/auto" goto fim
echo.
echo Pronto. A porta 8740 aceita so computadores da mesma rede.
echo Nos outros computadores, abra o navegador no endereco mostrado na tela Configuracoes do sistema (Acesso de outros computadores).
echo.
pause
goto fim

:nao_liberou
if /i "%~1"=="/auto" goto fim
echo.
echo O acesso nao foi liberado: a permissao foi recusada ou o Windows nao deixou criar a regra. Abra este arquivo de novo e responda Sim.
echo.
pause
goto fim

:fim
exit /b
