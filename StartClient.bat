@echo off
if not exist "%~dp0client\frontend\native\Start.bat" (
    echo Native client launcher missing. Check client\frontend\native\Start.bat.
    echo To initialize the frontend, run git submodule update --init client/frontend
    if "%~1"=="" pause
    exit /b 1
)
"%~dp0client\frontend\native\Start.bat" %*
