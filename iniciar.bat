@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title LumiControl
if exist ".venv\Scripts\python.exe" goto ready
echo O LumiControl ainda nao foi instalado. Execute primeiro o instalar.bat.
pause
exit /b 1

:ready
set "SILENT="
if /i "%~1"=="/silent" set "SILENT=1"

rem Ja esta em execucao? Apenas abre a interface.
".venv\Scripts\python.exe" -m lumicontrol status >nul 2>&1
if errorlevel 1 goto start_server
if not defined SILENT ".venv\Scripts\python.exe" -m lumicontrol open
if not defined SILENT ".venv\Scripts\python.exe" -m lumicontrol status
exit /b 0

:start_server
rem Com o aplicativo de bandeja (sem janelas abertas)
if defined LUMICONTROL_NO_TRAY goto console_mode
".venv\Scripts\python.exe" -c "import pystray, PIL" >nul 2>&1
if errorlevel 1 goto console_mode
if defined SILENT (
  start "" ".venv\Scripts\pythonw.exe" -m lumicontrol tray --no-browser
) else (
  start "" ".venv\Scripts\pythonw.exe" -m lumicontrol tray
)
if defined SILENT exit /b 0
echo Iniciando o LumiControl (icone na bandeja do sistema, perto do relogio)...
timeout /t 4 /nobreak >nul
echo.
echo Enderecos de acesso:
".venv\Scripts\python.exe" -m lumicontrol urls
echo.
echo Para encerrar use o icone da bandeja ou o parar.bat.
timeout /t 8 >nul
exit /b 0

:console_mode
rem Sem bandeja: servidor em uma janela minimizada (reinicia sozinho quando solicitado)
if defined SILENT (
  start "LumiControl - servidor" /min cmd /c ""%~dp0scripts\servidor.bat" --no-browser"
) else (
  start "LumiControl - servidor" /min cmd /c ""%~dp0scripts\servidor.bat""
)
exit /b 0
