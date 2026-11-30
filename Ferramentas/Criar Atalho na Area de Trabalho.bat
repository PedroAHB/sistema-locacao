@echo off
title Sistema de Locacao - Criar atalho na Area de Trabalho
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$destino = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Sistema de Locacao.lnk';" ^
  "$atalho = $ws.CreateShortcut($destino);" ^
  "$atalho.TargetPath = (Resolve-Path 'Ferramentas\Iniciar Sistema de Locacao.bat').Path;" ^
  "$atalho.WorkingDirectory = (Get-Location).Path;" ^
  "$atalho.IconLocation = (Resolve-Path 'app\static\img\logo.ico').Path;" ^
  "$atalho.Description = 'Abrir o Sistema de Locacao';" ^
  "$atalho.Save();"

if errorlevel 1 (
  echo.
  echo Nao foi possivel criar o atalho. Veja a mensagem acima.
) else (
  echo.
  echo Pronto! O atalho "Sistema de Locacao" foi criado na Area de Trabalho, com a logo do sistema.
  echo Pode usar esse atalho a partir de agora para abrir o sistema.
)
echo.
pause
