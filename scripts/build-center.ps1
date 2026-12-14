param([Parameter(Mandatory)][string]$OutputDirectory, [string[]]$Options = @())
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Prepare the local build environment first (scripts\windows\install-windows.bat).' }
& $python -E -s -B "$PSScriptRoot/build_desktop.py" $OutputDirectory @Options
if ($LASTEXITCODE) { throw 'Desktop Center build failed.' }
