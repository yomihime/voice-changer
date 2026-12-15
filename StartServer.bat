@echo off
setlocal
if "%~1"=="" goto panel
if /i "%~1"=="-Gui" if "%~2"=="" goto panel
if /i "%~1"=="-Python" if "%~2"=="" goto python
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\desktop.ps1" -Action Start -ServerOnly %*
set "result=%errorlevel%"
if "%~1"=="" if not "%result%"=="0" pause
exit /b %result%

:panel
if exist "%~dp0.runtime\portable\python.exe" if not exist "%~dp0.runtime\native-server\VoiceChangerServer.exe" goto portable
"%~dp0scripts\launchers\StartServerNative.bat"
:python
if exist "%~dp0.runtime\portable\python.exe" goto portable
"%~dp0scripts\launchers\StartServerPython.bat" -Launcher
:portable
"%~dp0scripts\launchers\StartServerPython.bat"
