@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title LumiControl - Atualizacao
if exist ".venv\Scripts\python.exe" goto ready
echo Execute primeiro o instalar.bat.
pause
exit /b 1

:ready
if /i "%~1"=="/rollback" goto rollback

if not exist ".git" goto release_update
where git >nul 2>&1
if errorlevel 1 goto release_update
echo Instalacao via git: buscando a versao mais recente...
".venv\Scripts\python.exe" -m lumicontrol backup
call "%~dp0parar.bat"
git pull --ff-only
if errorlevel 1 goto fail
goto deps

:release_update
".venv\Scripts\python.exe" -m lumicontrol check-update
if errorlevel 1 goto fail
choice /C SN /M "Deseja atualizar agora (um backup completo sera criado antes)"
if errorlevel 2 exit /b 0
call "%~dp0parar.bat"
".venv\Scripts\python.exe" -m lumicontrol update
if errorlevel 1 goto fail

:deps
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check -q
echo.
echo Atualizacao concluida. Configuracoes, dispositivos, cenas e automacoes foram preservados.
echo Se algo nao funcionar, execute: atualizar.bat /rollback
choice /C SN /M "Iniciar o LumiControl agora"
if errorlevel 2 exit /b 0
call "%~dp0iniciar.bat"
exit /b 0

:rollback
echo Restaurando o ultimo backup de atualizacao (programa e banco de dados)...
call "%~dp0parar.bat"
".venv\Scripts\python.exe" -m lumicontrol rollback
if errorlevel 1 goto fail
echo Backup restaurado.
pause
exit /b 0

:fail
echo.
echo Nao foi possivel concluir. Seus dados nao foram alterados (ou foram restaurados do backup).
pause
exit /b 1
