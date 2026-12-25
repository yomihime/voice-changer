@echo off
setlocal
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" (
  "%PY%" -IB "%~dp0score_kit.py" --demo
  pause
  exit /b
)
"%PY%" -IB "%~dp0score_kit.py" %*
exit /b %errorlevel%
