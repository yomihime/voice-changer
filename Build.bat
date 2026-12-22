@echo off
setlocal
if /i "%~1"=="-Latest" goto snapshot
if /i "%~1"=="-Tag" goto snapshot
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\desktop.ps1" -Action Build %*
set "result=%errorlevel%"
if "%~1"=="" if not "%result%"=="0" pause
exit /b %result%
:snapshot
"%~dp0.venv\Scripts\python.exe" -E -s -B -X utf8 "%~dp0scripts\source_manifest.py" build %*
exit /b %errorlevel%
