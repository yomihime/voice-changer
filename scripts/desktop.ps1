param(
    [Parameter(Mandatory)][ValidateSet('Start', 'Build')][string]$Action,
    [switch]$ServerOnly, [switch]$ClientOnly, [switch]$NativeOnly, [switch]$DryRun,
    [switch]$Console, [switch]$Gui, [switch]$Tauri, [switch]$WithTauri,
    [switch]$NativeServer, [switch]$PythonLauncher, [switch]$OfficialOnly, [switch]$HybridOnly, [switch]$HybridCudaOnly, [switch]$Bundle, [switch]$Desktop, [switch]$Alpha,
    [switch]$Lightweight, [switch]$Offline, [switch]$LauncherOnly, [switch]$PluginOnly, [switch]$RuntimeOnly,
    [string]$WheelDir, [string]$WheelLock, [string]$HybridWheelDir,
    [ValidateRange(1, 65535)][int]$Port = 18888,
    [string]$DataDir, [string]$ProfileDir, [string]$StableInputs,
    [switch]$Browser, [switch]$DenyMedia, [switch]$Hidden
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = Split-Path -Parent $PSScriptRoot
if ($WheelDir) { $WheelDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WheelDir) }
if ($HybridWheelDir) { $HybridWheelDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($HybridWheelDir) }
if ($WheelLock) { $WheelLock = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WheelLock) }
Set-Location -LiteralPath $root
$portable = Test-Path -LiteralPath '.runtime/portable/python.exe'
$frontend = Join-Path $root 'client/frontend'
$release = Join-Path $frontend 'src-tauri/target/release'
$exe = Join-Path $(if ($portable) { $root } else { $release }) 'voice-changer-client.exe'
$bootstrap = Join-Path $PSScriptRoot 'windows.ps1'
$stamp = Join-Path $root '.runtime/client-build.sha256'
$nativeBuilder = Join-Path $frontend 'native/Build.bat'
$nativeZip = 'voice-changer-native-windows-x64.zip'
if ($Alpha) {
    if ($Action -ne 'Build' -or $WithTauri -or $Console -or $Gui -or $Browser) { throw 'Use Build.bat -Alpha alone.' }
    if ($env:VC_DESKTOP_SIGNING_KEY -or $env:VC_DESKTOP_PREVIOUS) { throw 'First unsigned Alpha requires a clean publishing environment.' }
    $Desktop = $true
    $env:VC_DESKTOP_VERSION = '0.1.0-alpha.1'
    $env:VC_DESKTOP_SEQUENCE = '2'
    $env:VC_DESKTOP_UNSIGNED_ALPHA = '1'
    $env:VC_DESKTOP_FEED = 'https://raw.githubusercontent.com/yomihime/voice-changer/updates/alpha/windows-x64/desktop.json'
    $env:VC_DESKTOP_ASSETS = "https://github.com/yomihime/voice-changer/releases/download/v$env:VC_DESKTOP_VERSION"
    $env:VC_DESKTOP_NOTES = 'Windows x64 Alpha 1. Unsigned portable desktop with Hybrid 1.15.0 and optional CPU PTH conversion.'
    $env:VC_VCC_RELEASE = 'first'
}
$zipVersion = if ($env:VC_DESKTOP_VERSION) { $env:VC_DESKTOP_VERSION } else { '0.0.0-local' }

. (Join-Path $PSScriptRoot 'windows-launcher.ps1')

function Get-ClientInputs {
    $assets = Get-Content -LiteralPath "$frontend/assets.json" -Raw | ConvertFrom-Json
    $paths = @('assets.json', 'build.cjs', 'package.json', 'package-lock.json', 'src-tauri/Cargo.toml',
        'src-tauri/Cargo.lock', 'src-tauri/build.rs', 'src-tauri/tauri.conf.json', 'src-tauri/src',
        'src-tauri/capabilities', 'src-tauri/permissions', 'src-tauri/bootstrap')
    $paths += @($assets.files) + @($assets.directories.PSObject.Properties.Name)
    foreach ($relative in $paths) {
        $entry = Get-Item -LiteralPath (Join-Path $frontend $relative)
        if ($entry.PSIsContainer) { Get-ChildItem -LiteralPath $entry.FullName -Recurse -File -Force }
        else { $entry }
    }
}

function Get-ClientFingerprint {
    # Include paths so removals/renames invalidate a prior build, even when Cargo reuses the EXE timestamp.
    $entries = @(Get-ClientInputs) + @(Get-Item -LiteralPath $exe)
    $lines = foreach ($item in ($entries | Sort-Object FullName)) {
        if ($item.FullName -match '(?i)[\\/](AGENTS(\.override)?\.md|\.agent-workspace|\.kagent)([\\/]|$)' -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Invalid client input: $item" }
        (Get-VCFileSha256 $item.FullName) + ' ' + $item.FullName.Substring($frontend.Length)
    }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes(($lines -join "`n")))) }
    finally { $sha.Dispose() }
}

function Test-ClientStale {
    if (Test-Path -LiteralPath $stamp) {
        return (Get-Content -LiteralPath $stamp -Raw).Trim() -ne (Get-ClientFingerprint)
    }
    # Respect an independently built client when no wrapper stamp exists.
    $built = (Get-Item -LiteralPath $exe).LastWriteTimeUtc
    foreach ($file in Get-ClientInputs) {
        if ($file.LastWriteTimeUtc -gt $built) { return $true }
    }
    return $false
}

function Build-NativeClient {
    # Keep the release cache separate from StartClient.bat and its user data.
    $build = Join-Path $root '.runtime/native-release-x64'
    $previous = $env:VC_BUILD_DIR
    try {
        $env:VC_BUILD_DIR = $build
        & $nativeBuilder '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded' '-DUSE_MSVC_RUNTIME_LIBRARY_DLL=OFF'
        if ($LASTEXITCODE) { throw 'Native client build or CTest failed.' }
    } finally {
        $env:VC_BUILD_DIR = $previous
    }
    if (!(Select-String -LiteralPath "$build/CMakeCache.txt" -Pattern '^CMAKE_BUILD_TYPE:STRING=Release$' -Quiet)) {
        throw 'Native client packaging requires a Release build.'
    }

    # The ZIP can be extracted next to the server without replacing its LICENSE.
    $files = [ordered]@{
        'VoiceChangerNative.exe' = "$build/VoiceChangerNative.exe"
        'licenses/VoiceChangerNative/LICENSE' = "$frontend/LICENSE"
        'licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt' = "$build/THIRD-PARTY-NOTICES.txt"
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $target = Join-Path $output $nativeZip
    $zip = [IO.Compression.ZipFile]::Open("$target.partial", 'Create')
    try {
        foreach ($name in $files.Keys) {
            $item = Get-Item -LiteralPath $files[$name]
            if ($item.PSIsContainer -or !$item.Length -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Invalid native package input: $item"
            }
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $item.FullName, $name)
        }
    } finally { $zip.Dispose() }
    $zip = [IO.Compression.ZipFile]::OpenRead("$target.partial")
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        if ($zip.Entries.Count -ne $files.Count) { throw 'Unexpected native ZIP contents.' }
        foreach ($name in $files.Keys) {
            $stream = $zip.GetEntry($name).Open()
            try { $digest = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
            finally { $stream.Dispose() }
            if ($digest -ne (Get-VCFileSha256 $files[$name])) { throw "Native ZIP verification failed: $name" }
        }
    } finally { $sha.Dispose(); $zip.Dispose() }
    [IO.File]::Move("$target.partial", $target)
}

function Complete-DesktopPackages {
    $options = @()
    if ($Desktop -or ($withNative -and $withServer)) { $options += '--combined' }
    if ($Offline) { $options += '--offline' }
    & "$PSScriptRoot/build-center.ps1" -OutputDirectory $output -Options $options
    if ($LASTEXITCODE) { throw 'Desktop packaging failed.' }
}

function Build-DesktopClient {
    $versions = Get-Content -Raw -LiteralPath 'scripts/runtime-versions.json' | ConvertFrom-Json
    $node = Join-Path $root ".runtime/node-$($versions.node.version)-win-x64"
    if (Test-Path -LiteralPath "$node/node.exe") { $env:PATH = "$node;$env:PATH" }
    if (Test-Path -LiteralPath '.runtime/cargo/bin/cargo.exe') {
        $env:CARGO_HOME = Join-Path $root '.runtime/cargo'
        $env:RUSTUP_HOME = Join-Path $root '.runtime/rustup'
        $env:PATH = "$env:CARGO_HOME\bin;$env:PATH"
    }
    if (!(Get-Command cargo.exe -ErrorAction SilentlyContinue)) {
        throw 'Install Rust (MSVC x64) and Visual Studio C++ Build Tools. See docs/windows-setup.md.'
    }
    if (!(Get-Command npm.cmd -ErrorAction SilentlyContinue) -or !(Get-Command node.exe -ErrorAction SilentlyContinue) -or
        (& node.exe -p "Number(process.versions.node.split('.')[0])===24 && Number(process.versions.node.split('.')[1])>=20") -ne 'true') {
        throw 'Install Node.js 24.20 or later (24.x) with npm 11.'
    }
    $env:npm_config_cache = Join-Path $root '.runtime/npm-cache'
    $env:CARGO_TARGET_DIR = Join-Path $frontend 'src-tauri/target'
    $binaries = @($exe)
    if ($Action -eq 'Build') {
        $config = Get-Content -LiteralPath "$frontend/src-tauri/tauri.conf.json" -Raw | ConvertFrom-Json
        $installer = Join-Path $release "bundle/nsis/$($config.productName)_$($config.version)_x64-setup.exe"
        $binaries += $installer
    }
    # Cargo and NSIS reuse their output paths. Preserve the previous binaries before either can replace them.
    $backup = Join-Path $root ('.runtime/client-backups/' + [guid]::NewGuid().ToString('N'))
    foreach ($path in $binaries) {
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            New-Item -ItemType Directory -Path $backup -Force | Out-Null
            Copy-Item -LiteralPath $path -Destination $backup
        }
    }
    Push-Location -LiteralPath $frontend
    try {
        if (!(Test-Path -LiteralPath 'node_modules/.bin/tauri.cmd')) {
            & npm.cmd ci --no-audit --no-fund
            if ($LASTEXITCODE) { throw 'Client dependency installation failed.' }
        }
        $started = [DateTime]::UtcNow.AddSeconds(-2)
        if ($Action -eq 'Build') { & npm.cmd run desktop:build -- --ci }
        else { & '.\node_modules\.bin\tauri.cmd' build --no-bundle --ci }
        if ($LASTEXITCODE) { throw 'Client build failed.' }
        if ($Action -eq 'Build' -and (Get-Item -LiteralPath $installer).LastWriteTimeUtc -lt $started) {
            throw 'NSIS did not produce a new installer.'
        }
    } finally {
        Pop-Location
    }
    foreach ($path in $binaries) {
        if (!(Get-Item -LiteralPath $path).Length) { throw "Empty artifact: $path" }
        if ($Action -eq 'Build') {
            $target = Join-Path $output (Split-Path -Leaf $path)
            Copy-Item -LiteralPath $path -Destination $target
            if ((Get-VCFileSha256 $path) -ne (Get-VCFileSha256 $target)) {
                throw "Client copy failed verification: $target"
            }
        }
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $stamp) -Force | Out-Null
    Set-Content -LiteralPath $stamp -Value (Get-ClientFingerprint) -Encoding ASCII
}

try {
    $withNative = $false
    $withServer = $false
    # release.py signs each publisher separately after collecting the native ZIPs.
    if ($StableInputs) {
        if ($Action -ne 'Build' -or $portable -or ($ServerOnly -eq $NativeOnly) -or $PSBoundParameters.Count -ne 3) {
            throw 'Use -StableInputs with -Action Build and either -ServerOnly or -NativeOnly.'
        }
        $output = $StableInputs
        if ($ServerOnly) {
            & "$PSScriptRoot/build-server.ps1" -Target launcher -OutputDirectory $output
        } else {
            New-Item -ItemType Directory -Path $output | Out-Null
            Build-NativeClient
        }
        exit $LASTEXITCODE
    }
    if ($Action -eq 'Build' -and !$WithTauri -and !($ServerOnly -or $ClientOnly -or $NativeOnly -or
        $NativeServer -or $PythonLauncher -or $OfficialOnly -or $HybridOnly -or $HybridCudaOnly -or $Bundle -or
        $Lightweight -or $Offline -or $LauncherOnly -or $PluginOnly -or $RuntimeOnly)) { $Desktop = $true }
    if ($Action -eq 'Build' -and ($Console -or $Gui -or $Tauri)) { throw 'Use Start.bat for launch options.' }
    if ($Console -and ($Gui -or !$ServerOnly)) { throw 'Use StartServer.bat -Console.' }
    if ($WithTauri -and ($Desktop -or $Action -ne 'Build')) { throw 'Use Build.bat -WithTauri.' }
    if ($HybridWheelDir -and !$Offline) { throw 'Use -HybridWheelDir with -Offline.' }
    if ($HybridCudaOnly -and !$WheelDir) { throw 'Use -HybridCudaOnly with -WheelDir.' }
    if (($HybridOnly -or $HybridCudaOnly) -and $WheelLock) { throw 'Hybrid requires the pinned wheel lock.' }
    if ($Desktop -and ($Action -ne 'Build' -or $ClientOnly -or $ServerOnly -or $NativeOnly -or
        $NativeServer -or $PythonLauncher -or $OfficialOnly -or $HybridOnly -or $HybridCudaOnly -or $Bundle -or $Lightweight -or $Offline -or
        $LauncherOnly -or $PluginOnly -or $RuntimeOnly)) { throw 'Use Build.bat -Desktop alone.' }
    if ($NativeOnly -and $Action -ne 'Build') { throw 'Use Build.bat -NativeOnly or StartClient.bat.' }
    if (($ServerOnly -and $ClientOnly) -or ($NativeOnly -and ($ClientOnly -or $ServerOnly))) {
        throw 'Choose only one of -ServerOnly, -ClientOnly or -NativeOnly.'
    }
    if ($Hidden -and !$DenyMedia) { throw '-Hidden requires -DenyMedia.' }
    if ($Browser -and ($ServerOnly -or $ClientOnly -or $DenyMedia -or $Hidden -or $ProfileDir)) {
        throw '-Browser is a separate launch mode.'
    }
    if ($portable -and $Action -eq 'Build') { throw 'Build requires a source checkout.' }
    if ($Action -eq 'Build' -and ($Browser -or $ProfileDir -or ($DataDir -and !$Bundle) -or $Hidden -or $DenyMedia -or $PSBoundParameters.ContainsKey('Port'))) {
        throw 'Use Start.bat for launch options.'
    }
    if ($PythonLauncher) {
        if ($Bundle -or $NativeServer -or $LauncherOnly) { throw 'Use -PythonLauncher alone.' }
        $LauncherOnly = $true
    }
    if ($NativeServer) {
        if ($LauncherOnly -or $Bundle) { throw 'Use -NativeServer alone.' }
        $LauncherOnly = $true
    }
    if ($Bundle) {
        if ($Action -ne 'Build' -or ($Bundle -and $NativeServer) -or $ServerOnly -or $ClientOnly -or
            $NativeOnly -or $OfficialOnly -or $HybridOnly -or $HybridCudaOnly -or $Lightweight -or $Offline -or $LauncherOnly -or $PluginOnly -or
            $RuntimeOnly -or $WheelDir -or $WheelLock) { throw 'Use one dedicated build target at a time.' }
        $stampName = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
        if (!$DataDir) { throw 'Use Build.bat -Bundle -DataDir <installed launcher data folder>.' }
        $output = Join-Path $root "dist/bundle-$stampName/voice-changer-offline.zip"
        Write-Host "Local migration bundle: $output"
        if ($DryRun) { exit 0 }
        & '.venv/Scripts/python.exe' -E -s -B scripts/vcctl.py bundle export --data-dir $DataDir --out $output --offline --no-input --json
        exit $LASTEXITCODE
    }
    if ($PSBoundParameters.ContainsKey('WheelDir') -and (!$WheelDir -or !($Offline -or $PluginOnly -or $OfficialOnly -or $HybridOnly -or $HybridCudaOnly))) {
        throw 'Use -WheelDir with -Offline, -PluginOnly, -OfficialOnly, -HybridOnly or -HybridCudaOnly.'
    }
    if ($PSBoundParameters.ContainsKey('WheelLock') -and (!$WheelLock -or !$WheelDir)) {
        throw 'Use -WheelLock only with -WheelDir.'
    }
    $offlineTargets = @($Lightweight, $Offline, $LauncherOnly, $PluginOnly, $OfficialOnly, $HybridOnly, $HybridCudaOnly, $RuntimeOnly | Where-Object { $_ })
    if ($offlineTargets.Count) {
        if ($Action -ne 'Build' -or $ServerOnly -or $ClientOnly -or $NativeOnly -or
            $offlineTargets.Count -ne 1) {
            throw 'Choose one Build.bat target: -Lightweight, -Offline, -LauncherOnly, -PluginOnly, -OfficialOnly, -HybridOnly, -HybridCudaOnly or -RuntimeOnly.'
        }
        $target = if ($HybridOnly) { 'hybrid' } elseif ($HybridCudaOnly) { 'hybrid-cuda' } elseif ($OfficialOnly) { 'official' } elseif ($Lightweight) { 'lightweight' } elseif ($LauncherOnly) { 'launcher' } elseif ($PluginOnly) { 'plugin' } elseif ($RuntimeOnly) { 'runtime' } else { 'all' }
        $prefix = if ($PythonLauncher) { 'python-launcher' } elseif ($LauncherOnly) { 'native-server' } elseif ($Lightweight) { 'lightweight' } else { 'offline' }
        $output = Join-Path $root ("dist/$prefix-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
        if ($Lightweight) { Write-Host "Lightweight build ($target): $output" }
        else { Write-Host "Offline build ($target): $output" }
        $nativeGui = !$PythonLauncher -and ($Lightweight -or $LauncherOnly -or $Offline)
        if ($nativeGui) { Write-Host 'Windows GUI: VoiceChangerServer.exe' }
        if ($PythonLauncher) { Write-Host 'Optional Python GUI: scripts/server_gui.py' }
        if ($DryRun) { exit 0 }
        if ($nativeGui) {
            & "$PSScriptRoot/build-server.ps1" -Target $target -OutputDirectory $output -WheelDir $WheelDir -WheelLock $WheelLock -HybridWheelDir $HybridWheelDir
            if ($LASTEXITCODE) { exit $LASTEXITCODE }
            Complete-DesktopPackages
            exit $LASTEXITCODE
        }
        $options = @()
        if ($PythonLauncher) { $options += '--python-gui' }
        if ($HybridWheelDir) { $options += @('--hybrid-wheel-dir', $HybridWheelDir) }
        if ($WheelDir) { $options += @('--wheel-dir', $WheelDir) }
        if ($WheelLock) { $options += @('--wheel-lock', $WheelLock) }
        & '.venv/Scripts/python.exe' -E -s -B 'scripts/build_offline.py' $target $output @options
        if ($LASTEXITCODE) { exit $LASTEXITCODE }
        if (($HybridOnly -or $OfficialOnly -or ($PluginOnly -and $env:VC_VCC_RELEASE -eq 'v3')) -and $env:VC_DESKTOP_FEED -and !$WheelDir) {
            & "$PSScriptRoot/build-center.ps1" -OutputDirectory $output -Options @('--catalog-only')
            if ($HybridOnly -and $env:VC_DESKTOP_VERIFY -eq '1') {
                & "$root/.venv/Scripts/python.exe" -E -s -B -X utf8 "$PSScriptRoot/release.py" hybrid --previous $env:VC_DESKTOP_PREVIOUS --sequence $env:VC_DESKTOP_SEQUENCE --verify $output
                if ($LASTEXITCODE) { throw 'Hybrid release audit failed.' }
            }
        }
        exit $LASTEXITCODE
    }
    if ($ClientOnly -and $DataDir) { throw '-DataDir is a server option.' }
    if ($ServerOnly -and ($ProfileDir -or $Hidden -or $DenyMedia)) { throw 'Client options require a Client.' }
    if ($Action -eq 'Start' -and !$portable -and !$DataDir -and !$Browser -and !$ClientOnly -and
        !$Tauri -and !$ProfileDir -and !$Hidden -and !$DenyMedia) {
        $options = @()
        if ($PSBoundParameters.ContainsKey('Port')) { $options += @('--port', [string]$Port) }
        if ($Console) {
            if ($DryRun) { Write-Host "Managed Host: vcctl host run $options"; exit 0 }
            & '.venv/Scripts/python.exe' -E -s -B 'scripts/vcctl.py' host run @options
            exit $LASTEXITCODE
        }
        if ($DryRun) {
            Write-Host "VoiceChangerServer.exe $options"
            if (!$ServerOnly) { Write-Host "VoiceChangerNative.exe $options" }
            exit 0
        }
        & "$PSScriptRoot/launchers/StartServerNative.bat" @options
        if ($LASTEXITCODE -or $ServerOnly) { exit $LASTEXITCODE }
        if (!$options.Count) { $options = @('--local-server') }
        & "$root/StartClient.bat" @options
        exit $LASTEXITCODE
    }
    if ($portable -and !$ClientOnly -and !(Test-Path -LiteralPath $exe)) { $ServerOnly = $true }
    $withClient = !$Desktop -and !$ServerOnly -and !$NativeOnly -and !$Browser
    $withNative = $Action -eq 'Build' -and !$ServerOnly -and !$ClientOnly
    $withServer = !$ClientOnly -and !$NativeOnly
    if ($Action -eq 'Start' -and $Port -eq 80) { throw 'Choose a port other than HTTP default port 80.' }
    $url = "http://127.0.0.1:$Port/"
    if ($withClient -and !$portable -and !(Test-Path -LiteralPath "$frontend/package-lock.json")) {
        throw 'Missing client/frontend. Run git submodule update --init client/frontend or use -ServerOnly.'
    }
    if ($Action -eq 'Build') {
        if ($withNative -and !(Test-Path -LiteralPath $nativeBuilder -PathType Leaf)) {
            throw 'Missing native client. Run git submodule update --init client/frontend.'
        }
        $output = Join-Path $root ("dist/windows-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
        Write-Host "Output: $output"
        if ($withServer) { Write-Host "Server: voice-changer-server-native-$zipVersion-windows-x64.zip + Official RVC + Hybrid RVC" }
        if ($withNative) { Write-Host "Native: voice-changer-native-$zipVersion-windows-x64.zip (C++ Release + licenses)" }
        if ($withServer -and $withNative) { Write-Host "Desktop: voice-changer-desktop-$zipVersion-windows-x64.zip + desktop.json" }
        if ($withClient) { Write-Host 'Client: voice-changer-client.exe + NSIS installer' }
        if (!$DryRun) {
            if ($withServer) {
                & "$PSScriptRoot/build-server.ps1" -Target lightweight -OutputDirectory $output
                if ($LASTEXITCODE) { exit $LASTEXITCODE }
            } else { New-Item -ItemType Directory -Path $output | Out-Null }
        }
    } else {
        if (!$ClientOnly) { Write-Host "Host + Worker: $url" }
        if ($Browser) { Write-Host "Browser: $url" }
        if ($withClient) { Write-Host "Client: $exe --connect $url" }
    }
    $missing = !(Test-Path -LiteralPath $exe -PathType Leaf)
    $stale = $Action -eq 'Start' -and $withClient -and !$portable -and !$missing -and (Test-ClientStale)
    if ($DryRun) {
        if ($Action -eq 'Start' -and $withClient) {
            if ($portable -and $missing) { throw "Missing Client: $exe" }
            if ($missing) { Write-Host 'Client action: run Build.bat -ClientOnly first' }
            else { Write-Host 'Client action: reuse existing EXE' }
        }
        exit 0
    }
    if ($Action -eq 'Start' -and $withClient) {
        if ($missing) { throw "Missing Client: $exe. Run Build.bat -ClientOnly separately." }
        if ($stale) { Write-Host 'Using existing Client. To update it, run Build.bat -ClientOnly.' }
    }
    if ($withClient -and $Action -eq 'Build') {
        Build-DesktopClient
    }
    if ($Action -eq 'Build') {
        if ($withNative) { Build-NativeClient }
        if ($withNative -or $withServer) { Complete-DesktopPackages }
        if ($Desktop -and !$Alpha -and !$env:VC_DESKTOP_FEED) {
            # Keep StartClient and Desktop Center on the same path, preserving user settings.
            $dev = Join-Path $frontend 'build/native-x64'
            New-Item -ItemType Directory -Path $dev -Force | Out-Null
            Copy-Item -LiteralPath "$root/.runtime/native-release-x64/VoiceChangerNative.exe" -Destination $dev -Force
        }
        $hashes = Get-ChildItem -LiteralPath $output -File | Where-Object Name -ne 'SHA256SUMS' | ForEach-Object {
            (Get-VCFileSha256 $_.FullName) + '  ' + $_.Name
        }
        Set-Content -LiteralPath (Join-Path $output 'SHA256SUMS') -Value $hashes -Encoding ASCII
        if ($env:VC_DESKTOP_VERIFY -eq '1') {
            $auditOptions = @()
            if ($env:VC_VCC_RELEASE -eq 'v3') { $auditOptions += '--vcc-v3' }
            & "$root/.venv/Scripts/python.exe" -E -s -B -X utf8 "$PSScriptRoot/release.py" $zipVersion --previous $env:VC_DESKTOP_PREVIOUS --sequence $env:VC_DESKTOP_SEQUENCE --verify $output @auditOptions
            if ($LASTEXITCODE) { throw 'Signed release audit failed.' }
        } elseif ($Alpha) {
            & "$root/.venv/Scripts/python.exe" -E -s -B "$PSScriptRoot/alpha.py" verify $output
            if ($LASTEXITCODE) { throw 'Alpha package audit failed.' }
        }
        Write-Host "Build complete: $output" -ForegroundColor Green
        exit 0
    }
    $clientArgs = @('--connect', $url)
    if ($ProfileDir) { $clientArgs += @('--profile-dir', $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ProfileDir)) }
    if ($Hidden) { $clientArgs += '--hidden' }
    if ($DenyMedia) { $clientArgs += '--deny-media' }
    if ($ClientOnly) {
        Start-Process -FilePath $exe -ArgumentList (Join-VCClientCommandLine $clientArgs)
        exit 0
    }
    $options = @('--port', [string]$Port)
    if ($DataDir) { $options += @('--data-dir', $DataDir) }
    if ($Browser) { $options += '--browser' }
    if ($withClient) { $options += @('--client', $exe) + $clientArgs }
    & $bootstrap -Action launch @options
    exit $LASTEXITCODE
} catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
