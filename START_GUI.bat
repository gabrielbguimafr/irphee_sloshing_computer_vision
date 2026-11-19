@echo off
REM ======================================================================
REM  slosh - INICIA A INTERFACE GRAFICA (Windows)
REM
REM  Uso: de dois cliques neste arquivo.
REM       Tambem da para arrastar a pasta de um ensaio sobre ele: a
REM       interface ja abre nessa pasta.
REM
REM  Na primeira vez ele prepara o ambiente sozinho (cria a pasta .venv e
REM  instala o programa com a interface). Isso leva alguns minutos e
REM  precisa de internet. Nas vezes seguintes a janela abre direto.
REM
REM  Requisito: Python 3.10 ou mais novo (https://www.python.org/downloads/)
REM ======================================================================
setlocal
chcp 65001 >nul
title slosh - interface gráfica
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_PYW=.venv\Scripts\pythonw.exe"

if exist "%VENV_PY%" goto verificar

echo ==============================================================
echo  slosh - primeira execução: preparando o ambiente
echo  Isso só acontece uma vez e pode levar alguns minutos.
echo ==============================================================
echo.

REM --- procura um Python 3.10+ (lançador "py" ou "python" no PATH) ---
set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY goto sem_python

echo [1/2] Criando o ambiente Python em .venv ...
%PY% -m venv .venv
if errorlevel 1 goto erro

:verificar
REM --- o ambiente tem tudo o que a interface precisa? ---
"%VENV_PY%" -c "import slosh.gui.app, PySide6, cv2, scipy, matplotlib" >nul 2>nul
if not errorlevel 1 goto abrir

echo [2/2] Instalando o slosh e as dependências da interface ...
echo       (OpenCV, NumPy, SciPy, Matplotlib, PySide6)
echo.
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -e ".[gui]"
if errorlevel 1 goto erro
"%VENV_PY%" -c "import slosh.gui.app" >nul 2>nul
if errorlevel 1 goto erro
echo.
echo Pronto! Abrindo a interface...

:abrir
REM pythonw = sem janela de console; o "start" libera esta janela na hora
if exist "%VENV_PYW%" (
    start "" "%VENV_PYW%" -m slosh.gui %*
) else (
    start "" "%VENV_PY%" -m slosh.gui %*
)
exit /b 0

:sem_python
echo Não encontrei o Python 3.10 ou mais novo neste computador.
echo.
echo  1. Instale pelo site https://www.python.org/downloads/
echo  2. Na instalação, marque "Add python.exe to PATH".
echo  3. Depois, dê dois cliques neste arquivo de novo.
echo.
pause
exit /b 1

:erro
echo.
echo ==============================================================
echo  Algo deu errado ao preparar o ambiente (veja as mensagens acima).
echo  Verifique a conexão com a internet e tente de novo.
echo  Se continuar, apague a pasta .venv e rode este arquivo outra vez.
echo ==============================================================
pause
exit /b 1
