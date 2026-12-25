@echo off
setlocal
set "PY=python"
if exist "%~dp0..\scripts\build_scorekit.py" if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
"%PY%" -IB "%~dp0score_web.py" %*
if errorlevel 1 pause
