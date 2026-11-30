@echo off
title Sistema de Locacao - liberar o acesso dos outros computadores da rede
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
rem Normalmente NAO precisa abrir este arquivo: o "Iniciar Sistema de Locacao.bat" ja chama este aqui sozinho na primeira vez neste computador.
rem Use-o a mao se voce respondeu Nao quando o Windows pediu permissao e agora quer liberar, ou se os outros computadores deixaram de conseguir abrir.
rem Abre a porta 8740 do Windows SO para os computadores da mesma rede (Wi-Fi ou cabo), qualquer que seja o tipo da rede (Publica, Particular...).
rem Quem estiver fora dessa rede (internet, outra rede) continua sem acesso. O Windows pede permissao de administrador: responda Sim.
rem Com o argumento /auto (como o Iniciar chama) a janela fecha sozinha no fim, sem pedir uma tecla.

net session >nul 2>&1
if errorlevel 1 goto pedir_administrador

echo Liberando o acesso, so para os computadores da mesma rede...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$nome = 'Sistema de Locacao - acesso pela rede local (porta 8740)';" ^
  "Get-NetFirewallRule -DisplayName $nome -ErrorAction SilentlyContinue | Remove-NetFirewallRule;" ^
  "New-NetFirewallRule -DisplayName $nome -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8740 -RemoteAddress LocalSubnet -Profile Any | Out-Null;" ^
  "Get-NetFirewallRule -Direction Inbound -Enabled True -Action Allow | Where-Object { $_.DisplayName -like 'python*' } | Set-NetFirewallRule -RemoteAddress LocalSubnet;" ^
  "'Pronto. A porta 8740 aceita so computadores da mesma rede.'"
if exist "data\rede_recusada.txt" del "data\rede_recusada.txt"

if /i "%~1"=="/auto" goto fim
echo.
echo Nos outros computadores, abra o navegador no endereco mostrado na tela Configuracoes do sistema (Acesso de outros computadores).
echo.
pause
goto fim

:pedir_administrador
if /i not "%~1"=="/auto" echo O Windows vai pedir permissao de administrador. Responda Sim.
set "ARGS=/manual"
if /i "%~1"=="/auto" set "ARGS=/auto"
powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList '%ARGS%' -Verb RunAs -Wait } catch { }"
goto fim

:fim
exit /b
