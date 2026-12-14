@echo off
setlocal
set "OUT=%~f1"
if not defined OUT set "OUT=%~dp0..\.runtime\native-server"
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto missing
for /f "tokens=*" %%i in ('"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do set "VCDIR=%%i"
if not defined VCDIR goto missing
call "%VCDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "CMT=%VCDIR%\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "PATH=%CMT%\CMake\bin;%CMT%\Ninja;%PATH%"
if not defined VC_DEPS set "VC_DEPS=%~dp0..\.runtime\native-deps"
cmake -S "%~dp0." -B "%OUT%" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_TRY_COMPILE_CONFIGURATION=Release "-DVC_DEPS=%VC_DEPS%" || exit /b 1
cmake --build "%OUT%" --parallel 2 || exit /b 1
if /i "%~2"=="-Integration" cmake --build "%OUT%" --target server_host_check || exit /b 1
ctest --test-dir "%OUT%" --output-on-failure || exit /b 1
exit /b 0
:missing
echo Visual Studio x64 C++ Build Tools with CMake and Ninja required.
exit /b 1
