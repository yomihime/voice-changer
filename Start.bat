@echo off
setlocal
if not "%~1"=="" goto options
if exist "%~dp0.runtime\portable\python.exe" if not exist "%~dp0.runtime\native-server\VoiceChangerServer.exe" goto options
call "%~dp0StartServer.bat" || exit /b 1
"%~dp0StartClient.bat" --local-server
:options
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\desktop.ps1" -Action Start %*
set "result=%errorlevel%"
if "%~1"=="" if not "%result%"=="0" pause
exit /b %result%
