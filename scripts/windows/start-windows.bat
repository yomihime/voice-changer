@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\windows.ps1" -Action start %*
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
