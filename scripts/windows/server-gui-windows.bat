@echo off
setlocal
"%~dp0..\..\StartServerGUI.bat" %*
exit /b %errorlevel%
