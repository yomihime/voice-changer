param(
    [Parameter(Mandatory)][ValidateSet('launcher','lightweight','all')][string]$Target,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$WheelDir, [string]$WheelLock, [string]$HybridWheelDir
)
$ErrorActionPreference = 'Stop'
if ($HybridWheelDir -and $Target -ne 'all') { throw 'Use -HybridWheelDir only with the all target.' }
$root = Split-Path -Parent $PSScriptRoot
& "$root/native-server/Build.bat" "$root/.runtime/native-server"
if ($LASTEXITCODE) { throw 'Native Server build or self-test failed.' }
$options = @()
if ($WheelDir) { $options += @('--wheel-dir', $WheelDir) }
if ($WheelLock) { $options += @('--wheel-lock', $WheelLock) }
if ($HybridWheelDir) { $options += @('--hybrid-wheel-dir', $HybridWheelDir) }
& "$root/.venv/Scripts/python.exe" -E -s -B "$PSScriptRoot/build_offline.py" $Target $OutputDirectory @options
if ($LASTEXITCODE) { throw 'Server package verification failed.' }
