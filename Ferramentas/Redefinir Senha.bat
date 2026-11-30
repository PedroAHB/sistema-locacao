@echo off
title Redefinir senha - Sistema de Locacao
cd /d "%~dp0.."
rem Este arquivo fica na pasta Ferramentas; o sistema fica na pasta de cima (por isso o "..").
rem Para quem esqueceu a senha: define uma senha nova para um usuario. Funciona com o sistema aberto ou fechado.
rem Usa o ambiente isolado (.venv), se ele existir; senao, o Python do computador.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" tools\redefinir_senha.py
echo.
pause
