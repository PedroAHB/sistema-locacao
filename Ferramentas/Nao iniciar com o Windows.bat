@echo off
title Sistema de Locacao - nao iniciar junto com o Windows
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$atalho = Join-Path ([Environment]::GetFolderPath('Startup')) 'Sistema de Locacao (inicio automatico).lnk';" ^
  "if (Test-Path $atalho) { Remove-Item $atalho -Force; 'Inicio automatico removido.' } else { 'O inicio automatico nao estava ligado.' }"

echo.
pause
