@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "NUMBA_CACHE_DIR=%CD%\.runtime\numba-cache"
set "PATH=%CD%\.runtime\bin;%PATH%"
set "PY=.runtime\portable\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Python runtime missing. Complete the Windows setup or unpack the portable server first.
    pause
    exit /b 1
)
"%PY%" -B -m host --lan %*
if errorlevel 1 (
    pause
    exit /b 1
)
