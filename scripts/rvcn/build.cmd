@echo off
setlocal
set "TOOLS=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq tokens=*" %%i in (`"%TOOLS%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT exit /b 1
call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "SRC=%~dp0..\..\third_party\rvcn"
if /I "%~1"=="test" goto test
cl /nologo /MP /O2 /MT /std:c++20 /EHsc /utf-8 /arch:AVX2 /fp:precise /DNDEBUG /DRVCN_WITH_DIRECTML /DRVCN_BUILD_SHARED ^
 /I"%SRC%\include" /I"%SRC%\src" /I"%SRC%\third_party\DirectX-Headers\include" /FI"%~dp0msvc.h" ^
 /LD "%SRC%\src\rvcn_c.cpp" "%SRC%\src\rvcn_stream.cpp" "%SRC%\src\rvcn_directml_backend.cpp" "%~dp0adapter.cpp" ^
 d3d12.lib dxgi.lib dxguid.lib winmm.lib /link /OUT:rvcn.dll
exit /b %errorlevel%

:test
cl /nologo /O2 /MT /std:c++20 /EHsc /utf-8 /arch:AVX2 /fp:precise /DNDEBUG ^
 /I"%SRC%\include" /FI"%~dp0msvc.h" "%~dp0test_causal_silence.cpp" winmm.lib || exit /b 1
if "%~2"=="" (
  .\test_causal_silence.exe
) else (
  .\test_causal_silence.exe "%~2"
)
exit /b %errorlevel%
