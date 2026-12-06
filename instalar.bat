@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title LumiControl - Instalacao
set "QUIET="
if /i "%~1"=="/quiet" set "QUIET=1"
echo ================================================================
echo   LumiControl - instalacao
echo ================================================================
echo.

rem ---- 1. Localiza o Python 3.11 ou superior
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto python_ok
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto python_ok

echo Python 3.11 ou superior nao foi encontrado neste computador.
if defined QUIET goto no_python
where winget >nul 2>&1
if errorlevel 1 goto no_python
choice /C SN /M "Deseja instalar o Python 3.12 agora (via winget)"
if errorlevel 2 goto no_python
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
echo.
echo Python instalado. FECHE esta janela e execute o instalar.bat novamente.
pause
exit /b 1

:no_python
echo Instale o Python em https://www.python.org/downloads/ (marque "Add python.exe to PATH")
echo e execute este instalador novamente.
if not defined QUIET pause
exit /b 1

:python_ok
echo [1/5] Python encontrado: %PY%

rem ---- 2. Ambiente virtual
if exist ".venv\Scripts\python.exe" goto venv_ok
echo [2/5] Criando ambiente virtual (.venv)...
%PY% -m venv .venv
if errorlevel 1 goto fail
:venv_ok
echo [2/5] Ambiente virtual pronto.

rem ---- 3. Dependencias
echo [3/5] Instalando dependencias (requer internet apenas nesta etapa)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check -q
if errorlevel 1 goto fail
echo       Instalando o aplicativo de bandeja (opcional)...
".venv\Scripts\python.exe" -m pip install -r requirements-tray.txt --disable-pip-version-check -q
if errorlevel 1 echo       Aviso: aplicativo de bandeja nao instalado; o servidor funcionara em uma janela.

rem ---- 4. Configuracao
if not exist "config.toml" copy /y "config.example.toml" "config.toml" >nul
if not exist "data" mkdir "data"
echo [4/5] Configuracao: config.toml

rem ---- 5. Atalho na area de trabalho
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\LumiControl.lnk'); $s.TargetPath='%~dp0iniciar.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0lumicontrol\web\favicon.ico'; $s.WindowStyle=7; $s.Description='LumiControl'; $s.Save()" >nul 2>&1
echo [5/5] Atalho "LumiControl" criado na area de trabalho.
echo.
echo ================================================================
echo   Instalacao concluida!
echo.
echo   - Para iniciar: iniciar.bat (ou o atalho na area de trabalho)
echo   - Para parar:   parar.bat
echo   - Na primeira execucao o Windows pode perguntar sobre o Firewall:
echo     permita o acesso em "Redes privadas" para encontrar as lampadas.
echo   - Ative o "Controle LAN" de cada lampada no app Yeelight.
echo ================================================================
echo.
if defined QUIET exit /b 0
choice /C SN /M "Deseja iniciar o LumiControl agora"
if errorlevel 2 exit /b 0
call "%~dp0iniciar.bat"
exit /b 0

:fail
echo.
echo ERRO durante a instalacao. Verifique a conexao com a internet e tente novamente.
pause
exit /b 1
