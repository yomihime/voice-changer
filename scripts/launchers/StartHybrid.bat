@echo off
setlocal
cd /d "%~dp0..\.." || exit /b 1
if /i "%~1"=="--setup" goto setup
if /i "%~1"=="--setup-compact" goto setup
if not defined VC_HYBRID_PYTHON set "VC_HYBRID_PYTHON=%CD%\.runtime\hybrid\Scripts\python.exe"
if not exist "%VC_HYBRID_PYTHON%" (
    echo Missing Hybrid environment. Run scripts\launchers\StartHybrid.bat --setup or set VC_HYBRID_PYTHON.
    exit /b 1
)
"%VC_HYBRID_PYTHON%" -B -s -m hybrid.launch %*
exit /b %errorlevel%

:setup
set "UV=uv.exe"
if exist ".runtime\uv\uv.exe" set "UV=%CD%\.runtime\uv\uv.exe"
if not exist ".runtime\hybrid\Scripts\python.exe" (
    "%UV%" venv --no-python-downloads --python 3.12 .runtime\hybrid || exit /b 1
)
set "EXTRA="
if /i "%~1"=="--setup-compact" (
    if exist ".runtime\hybrid\Lib\site-packages\onnxruntime_gpu-*.dist-info" (
        echo Keeping existing ONNX Runtime GPU. It also supports cpu-compact.
    ) else (
        set "EXTRA=onnxruntime==1.29.0"
    )
)
"%UV%" pip install --python .runtime\hybrid\Scripts\python.exe -r host\requirements.txt -r hybrid\requirements.txt %EXTRA%
exit /b %errorlevel%
