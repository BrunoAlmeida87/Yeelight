@echo off
rem Executa o servidor em primeiro plano e o reinicia quando solicitado (codigo 3).
chcp 65001 >nul
cd /d "%~dp0.."
title LumiControl - servidor
:loop
".venv\Scripts\python.exe" -m lumicontrol run %*
if %errorlevel%==3 goto loop
