param([string]$Source, [string]$Destination, [switch]$Standard)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $python)) {
    $data = Join-Path $root ".runtime\offline"
    $state = Get-Content -LiteralPath "$data\state\active.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $vcc = if ($state.current.engine_id -eq "vcc") { $state.current } else { $state.inactive.vcc.current }
    $id = $vcc.runtime.id
    if ($id -notmatch '^[0-9a-f]{12}$') { throw "Install the VCC runtime first." }
    $python = "$data\envs\$id\p\venv\Scripts\python.exe"
}
if (!$Source) {
    Add-Type -AssemblyName System.Windows.Forms
    $pick = New-Object System.Windows.Forms.OpenFileDialog
    $pick.Title = "RVC to ONNX - Choose a trusted RVC checkpoint"
    $pick.Filter = "RVC (*.pth)|*.pth"
    if ($pick.ShowDialog() -ne "OK") { exit 0 }
    $Source = $pick.FileName
    $save = New-Object System.Windows.Forms.SaveFileDialog
    $save.Title = "Save as a new ONNX file"
    $save.Filter = "ONNX (*.onnx)|*.onnx"
    $save.InitialDirectory = Split-Path $Source
    $suffix = if ($Standard) { ".onnx" } else { ".hybrid.onnx" }
    $save.FileName = [IO.Path]::GetFileNameWithoutExtension($Source) + $suffix
    if ($save.ShowDialog() -ne "OK") { exit 0 }
    $Destination = $save.FileName
}
$params = @()
if ($Standard) { $params += "--standard" }
$params += "--"
$params += $Source
if ($Destination) { $params += $Destination }
& $python -I -B -X utf8 "$PSScriptRoot\convert_rvc.py" @params
exit $LASTEXITCODE
