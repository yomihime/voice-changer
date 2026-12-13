@echo off
setlocal
if /i "%~1"=="-Gui" goto panel
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\desktop.ps1" -Action Start -ServerOnly %*
set "result=%errorlevel%"
if "%~1"=="" if not "%result%"=="0" pause
exit /b %result%

:panel
if not "%~2"=="" (
    echo Usage: StartServer.bat -Gui
    exit /b 2
)
start "Voice Changer Server" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\server-gui.ps1"
exit /b %errorlevel%
