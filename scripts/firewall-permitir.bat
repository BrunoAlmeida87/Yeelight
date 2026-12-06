@echo off
rem OPCIONAL: cria regras no Firewall do Windows para o Python do LumiControl
rem (somente redes PRIVADAS). Requer executar como administrador.
chcp 65001 >nul
cd /d "%~dp0.."
net session >nul 2>&1
if errorlevel 1 (
  echo Execute este arquivo como administrador (botao direito - Executar como administrador^).
  pause
  exit /b 1
)
echo Este script permitira conexoes de entrada para o LumiControl apenas em redes PRIVADAS.
choice /C SN /M "Continuar"
if errorlevel 2 exit /b 0
netsh advfirewall firewall delete rule name="LumiControl (python)" >nul 2>&1
netsh advfirewall firewall delete rule name="LumiControl (pythonw)" >nul 2>&1
netsh advfirewall firewall add rule name="LumiControl (python)" dir=in action=allow program="%cd%\.venv\Scripts\python.exe" profile=private enable=yes
netsh advfirewall firewall add rule name="LumiControl (pythonw)" dir=in action=allow program="%cd%\.venv\Scripts\pythonw.exe" profile=private enable=yes
netsh advfirewall firewall delete rule name="LumiControl (exe)" >nul 2>&1
if exist "%cd%\LumiControl.exe" netsh advfirewall firewall add rule name="LumiControl (exe)" dir=in action=allow program="%cd%\LumiControl.exe" profile=private enable=yes
echo Regras criadas. Para remover, execute este comando como administrador:
echo   netsh advfirewall firewall delete rule name="LumiControl (python)"
echo   (repita para "LumiControl (pythonw)" e "LumiControl (exe)")
pause
