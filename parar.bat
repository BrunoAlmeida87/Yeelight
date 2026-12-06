@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto end
".venv\Scripts\python.exe" -m lumicontrol stop
rem Encerra tambem o aplicativo de bandeja, se estiver aberto
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*lumicontrol tray*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
:end
echo LumiControl encerrado.
timeout /t 3 >nul
exit /b 0
