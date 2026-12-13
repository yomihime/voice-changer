@echo off
call "%~dp0..\..\Start.bat" -ClientOnly %*
exit /b %errorlevel%
