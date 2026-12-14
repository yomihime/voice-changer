@echo off
setlocal
start "Voice Changer Server (Python)" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\server-gui.ps1" %*
exit /b %errorlevel%
