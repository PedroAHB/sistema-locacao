@echo off
title Sistema de Locacao - iniciar junto com o Windows
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$destino = Join-Path ([Environment]::GetFolderPath('Startup')) 'Sistema de Locacao (inicio automatico).lnk';" ^
  "$atalho = $ws.CreateShortcut($destino);" ^
  "$atalho.TargetPath = (Resolve-Path 'Ferramentas\Iniciar Sistema de Locacao.bat').Path;" ^
  "$atalho.Arguments = '--sem-navegador';" ^
  "$atalho.WorkingDirectory = (Get-Location).Path;" ^
  "$atalho.WindowStyle = 7;" ^
  "$atalho.IconLocation = (Resolve-Path 'app\static\img\logo.ico').Path;" ^
  "$atalho.Description = 'Abre o Sistema de Locacao ao entrar no Windows';" ^
  "$atalho.Save();"

if errorlevel 1 (
  echo.
  echo Nao foi possivel configurar o inicio automatico. Veja a mensagem acima.
) else (
  echo.
  echo Pronto! O sistema vai abrir sozinho, minimizado, sempre que alguem entrar no Windows
  echo neste computador ^(o navegador nao abre sozinho: use o icone da Area de Trabalho^).
  echo Para desfazer, de duplo clique em "Nao iniciar com o Windows.bat".
)
echo.
pause
