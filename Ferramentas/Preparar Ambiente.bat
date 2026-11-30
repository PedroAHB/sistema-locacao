@echo off
title Sistema de Locacao - preparar o ambiente do sistema (so uma vez)
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
echo.
echo Este programa cria o ambiente isolado do sistema (a pasta .venv) e instala as pecas
echo que ele usa, nas versoes exatas de requirements-lock.txt. Precisa de internet so agora.
echo.
if not exist ".venv\Scripts\python.exe" (
  echo Criando a pasta .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo.
    echo Nao foi possivel criar o ambiente. O Python esta instalado? ^(veja o manual, secao 2.2^)
    pause
    exit /b 1
  )
)
echo Instalando as pecas ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-lock.txt
if errorlevel 1 (
  echo.
  echo Nao foi possivel instalar as pecas. Confira a internet e tente de novo.
  pause
  exit /b 1
)
echo.
echo Pronto. Agora o "Iniciar Sistema de Locacao.bat" usa este ambiente automaticamente.
pause
