@echo off
setlocal
if not exist "%~dp0client\frontend\native\Start.bat" (
    echo Native client launcher missing. Check client\frontend\native\Start.bat.
    echo To initialize the frontend, run git submodule update --init client/frontend
    if "%~1"=="" pause
    exit /b 1
)
cd /d "%~dp0client\frontend\native" || exit /b 1
if not defined VC_BUILD_DIR set "VC_BUILD_DIR=..\build\native-x64"
if not exist "%VC_BUILD_DIR%\VoiceChangerNative.exe" (
    echo Build the desktop first with Build.bat or use client\frontend\native\Build.bat.
    exit /b 1
)
"%~dp0client\frontend\native\Start.bat" %*
