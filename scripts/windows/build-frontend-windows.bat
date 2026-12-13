@echo off
call "%~dp0..\..\Build.bat" -ClientOnly %*
exit /b %errorlevel%
