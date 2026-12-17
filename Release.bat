@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Prepare the project Python environment first.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -E -s -B -X utf8 "%~dp0scripts\release.py" %*
exit /b %errorlevel%
