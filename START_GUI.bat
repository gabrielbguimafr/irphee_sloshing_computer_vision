@echo off
REM ======================================================================
REM  slosh - STARTS THE GRAPHICAL INTERFACE (Windows)
REM
REM  Usage: double-click this file.
REM         You can also drop an experiment folder onto it: the interface
REM         then opens directly in that folder.
REM
REM  The first time, it prepares everything by itself (creates the .venv
REM  folder and installs the program with the interface). This takes a few
REM  minutes and needs internet. Afterwards the window opens right away.
REM
REM  Requirement: Python 3.10 or newer (https://www.python.org/downloads/)
REM ======================================================================
setlocal
chcp 65001 >nul
title slosh - graphical interface
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_PYW=.venv\Scripts\pythonw.exe"

if exist "%VENV_PY%" goto check

echo ==============================================================
echo  slosh - first run: preparing the environment
echo  This only happens once and may take a few minutes.
echo ==============================================================
echo.

REM --- look for Python 3.10+ ("py" launcher or "python" on the PATH) ---
set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY goto no_python

echo [1/2] Creating the Python environment in .venv ...
%PY% -m venv .venv
if errorlevel 1 goto failed

:check
REM --- does the environment have everything the interface needs? ---
"%VENV_PY%" -c "import slosh.gui.app, PySide6, cv2, scipy, matplotlib, tomlkit, av" >nul 2>nul
if not errorlevel 1 goto open

echo [2/2] Installing slosh and the interface dependencies ...
echo       (OpenCV, PyAV, NumPy, SciPy, Matplotlib, PySide6, tomlkit)
echo.
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -e ".[gui]"
if errorlevel 1 goto failed
"%VENV_PY%" -c "import slosh.gui.app" >nul 2>nul
if errorlevel 1 goto failed
echo.
echo Done! Opening the interface...

:open
REM pythonw = no console window; "start" releases this window immediately
if exist "%VENV_PYW%" (
    start "" "%VENV_PYW%" -m slosh.gui %*
) else (
    start "" "%VENV_PY%" -m slosh.gui %*
)
exit /b 0

:no_python
echo Python 3.10 or newer was not found on this computer.
echo.
echo  1. Install it from https://www.python.org/downloads/
echo  2. During the installation, tick "Add python.exe to PATH".
echo  3. Then double-click this file again.
echo.
pause
exit /b 1

:failed
echo.
echo ==============================================================
echo  Something went wrong while preparing the environment
echo  (see the messages above). Check the internet connection and
echo  try again. If it keeps failing, delete the .venv folder and
echo  run this file once more.
echo ==============================================================
pause
exit /b 1
