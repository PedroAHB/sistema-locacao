@echo off
title Restaurar backup - Sistema de Locacao
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
rem Troca o banco de dados pelo de um backup (o banco de agora nao e apagado). Feche o sistema (a janela preta) antes de usar.
rem Serve para um computador novo (com o backup do pendrive) e para o computador de sempre quando o banco deu problema.
rem Usa o ambiente isolado (.venv), se ele existir; senao, o Python do computador.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" tools\restaurar_backup.py
echo.
pause
