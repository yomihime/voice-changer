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
if exist "%~dp0.runtime\portable\python.exe" goto portable
"%~dp0StartServerNative.bat"

:portable
"%~dp0StartServerPython.bat"
