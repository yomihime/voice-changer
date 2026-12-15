@echo off
setlocal
set "APP=%~dp0..\..\.runtime\native-server\VoiceChangerServer.exe"
if not exist "%APP%" (
    echo Build the native server launcher with Build.bat -NativeServer first.
    exit /b 1
)
start "" "%APP%" --root "%~dp0..\.." %*
exit /b %errorlevel%
