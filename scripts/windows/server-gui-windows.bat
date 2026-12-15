@echo off
setlocal
"%~dp0..\..\StartServer.bat" %*
exit /b %errorlevel%
