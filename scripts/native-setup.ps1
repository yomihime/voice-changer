param(
    [Parameter(Mandatory)][ValidateSet('Download','Import','Existing','Repair')][string]$Action,
    [string]$Archive, [string]$Proxy, [switch]$Direct,
    [ValidateSet('official','github','ustc','nju')][string]$Source,
    [string]$DataDir, [string]$CancelFile, [string]$ProgressFile
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$versions = Get-Content -LiteralPath "$PSScriptRoot/runtime-versions.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$pin = $versions.python_archive
if (!$DataDir) { $DataDir = $root }
$DataDir = [IO.Path]::GetFullPath($DataDir)
$cache = Join-Path $DataDir "cache/downloads/$($pin.sha256)"
$runtime = Join-Path $root '_runtime'
$stage = Join-Path $root ('.setup-' + [guid]::NewGuid().ToString('N'))
$env:PYTHONUTF8 = '1'

function Assert-Archive([string]$Path) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf) -or
        (Get-Item -LiteralPath $Path).Length -ne $pin.size) {
        throw 'Expected the pinned Windows CPython archive. Size or SHA-256 mismatch.'
    }
    # Get-FileHash can be unavailable in a hidden Windows PowerShell process.
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead((Get-Item -LiteralPath $Path).FullName)
        try { $digest = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
    if ($digest -ne $pin.sha256) {
        throw 'Expected the pinned Windows CPython archive. Size or SHA-256 mismatch.'
    }
}

function Test-Cancel {
    if ($CancelFile -and (Test-Path -LiteralPath $CancelFile)) { throw 'Cancelled' }
}

function Receive-PythonArchive([string]$Destination) {
    # Only the Download action can enter this function. Redirects keep the same proxy policy.
    $saved = Join-Path $DataDir 'state/downloads.json'
    if (Test-Path -LiteralPath $saved) {
        $net = Get-Content -LiteralPath $saved -Raw -Encoding UTF8 | ConvertFrom-Json
        if (!$Source) { $Source = $net.python }
        if (!$Proxy -and !$Direct) {
            if ($net.mode -eq 'proxy') {
                $Proxy = $net.proxy
                if (!$Proxy) { throw 'Missing proxy address.' }
            } elseif ($net.mode -eq 'direct') { $Direct = $true }
            elseif ($net.mode -ne 'system') { throw 'Invalid saved proxy policy.' }
        }
    }
    if (!$Source) { $Source = 'official' }
    $prefix = @{
        official = 'https://releases.astral.sh/github/python-build-standalone/releases/download/'
        github = 'https://github.com/astral-sh/python-build-standalone/releases/download/'
        ustc = 'https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone/'
        nju = 'https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone/'
    }
    if (!$prefix.ContainsKey($Source) -or !$pin.url.StartsWith($prefix.official)) { throw 'Unknown Python source.' }
    $url = [uri]($prefix[$Source] + $pin.url.Substring($prefix.official.Length))
    Add-Type -AssemblyName System.Net.Http
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    if ($Proxy) {
        $address = [uri]$Proxy
        if ($Direct -or $address.Scheme -notin @('http','https') -or !$address.Host -or $address.UserInfo -or
            $address.PathAndQuery -ne '/' -or $address.Fragment -or $address.Port -le 0) { throw 'Invalid proxy address.' }
        $handler.Proxy = [Net.WebProxy]::new($address, $false)
        $handler.UseProxy = $true
    } elseif ($Direct) { $handler.UseProxy = $false }
    $client = [Net.Http.HttpClient]::new($handler)
    try {
        for ($hop = 0; $hop -lt 6; $hop++) {
            Test-Cancel
            if ($url.Scheme -ne 'https' -or $url.UserInfo) { throw 'Unexpected download URL.' }
            $response = $client.GetAsync($url, [Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
            try {
                if ([int]$response.StatusCode -in @(301,302,303,307,308)) {
                    $url = [uri]::new($url, $response.Headers.Location)
                    continue
                }
                if ([int]$response.StatusCode -ne 200) { throw "HTTP $([int]$response.StatusCode)" }
                $reader = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
                $writer = [IO.File]::Open($Destination, 'CreateNew', 'Write')
                try {
                    if ($reader.CanTimeout) { $reader.ReadTimeout = 30000 }
                    $buffer = [byte[]]::new(262144)
                    while (($n = $reader.Read($buffer,0,$buffer.Length)) -gt 0) {
                        Test-Cancel
                        if ($writer.Length + $n -gt $pin.size) { throw 'Unexpected download size.' }
                        $writer.Write($buffer,0,$n)
                        if ($ProgressFile) {
                            [IO.File]::WriteAllText($ProgressFile, (@{current=$writer.Length;total=$pin.size} | ConvertTo-Json -Compress))
                        }
                    }
                } finally { $writer.Dispose(); $reader.Dispose() }
                return
            } finally { $response.Dispose() }
        }
        throw 'Too many redirects.'
    } finally { $client.Dispose() }
}

try {
    $support = Join-Path $root '_support'
    if (!(Test-Path -LiteralPath "$support/site-packages/httpx/__init__.py")) { throw 'Restore the native launcher ZIP before setup.' }
    if (Test-Path -LiteralPath $runtime) {
        if (!(Test-Path -LiteralPath "$runtime/.native-runtime") -or
            ((Get-Item -LiteralPath $runtime).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Existing runtime belongs to another launcher. Use a separate folder.'
        }
    }
    [void][IO.Directory]::CreateDirectory($stage)
    $candidate = Join-Path $stage 'python'
    if ($Action -eq 'Existing') {
        if (!$Archive -or ![IO.Path]::IsPathRooted($Archive) -or !(Test-Path -LiteralPath $Archive -PathType Leaf)) {
            throw 'Choose an absolute path to python.exe.'
        }
        $probe = & $Archive -I -S -B -c "import sys,sysconfig,pathlib; assert not pathlib.Path(sys._base_executable).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve()), 'Choose a Python installation outside _runtime'; print(sys.implementation.name, sys.version.split()[0], sysconfig.get_platform())" $runtime
        if ($LASTEXITCODE -or $probe -ne "cpython $($versions.python) win-amd64") { throw "Expected CPython $($versions.python) x64." }
        & $Archive -I -B -m venv --without-pip $candidate
        if ($LASTEXITCODE) { throw 'Failed to create an isolated Python environment.' }
    } else {
        if ($Action -eq 'Import') {
            if (!$Archive) { throw 'Choose a CPython install_only_stripped.tar.gz file.' }
            $package = $Archive
        } else {
            $package = $cache
            if ($Action -eq 'Download') {
                try { Assert-Archive $cache } catch {
                    $download = Join-Path $stage 'python.tar.gz'
                    Receive-PythonArchive $download
                    Assert-Archive $download
                    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $cache))
                    Copy-Item -LiteralPath $download -Destination $cache -Force
                }
            }
        }
        $local = Join-Path $stage 'verified.tar.gz'
        Copy-Item -LiteralPath $package -Destination $local
        Assert-Archive $local
        & "$env:SystemRoot\System32\tar.exe" -xzf $local -C $stage
        if ($LASTEXITCODE) { throw 'Python extraction failed.' }
    }
    Test-Cancel
    [void][IO.Directory]::CreateDirectory("$candidate/Lib/site-packages")
    Get-ChildItem -LiteralPath "$support/site-packages" -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination "$candidate/Lib/site-packages" -Recurse -Force
    }
    $exe = if ($Action -eq 'Existing') { "$candidate/Scripts/python.exe" } else { "$candidate/python.exe" }
    & $exe -I -B -c "import sys, psutil, httpx, cryptography, packaging, starlette, uvicorn, websockets; assert sys.version.split()[0]=='$($versions.python)'"
    if ($LASTEXITCODE) { throw 'Host dependencies failed validation.' }
    Set-Content -LiteralPath "$candidate/.native-runtime" -Value $versions.python -Encoding ASCII
    Test-Cancel
    $previous = $null
    if (Test-Path -LiteralPath $runtime) {
        $previous = Join-Path $root ('.previous-python-' + [guid]::NewGuid().ToString('N'))
        [IO.Directory]::Move($runtime, $previous)
    }
    try {
        [IO.Directory]::Move($candidate, $runtime)
        $installed = if ($Action -eq 'Existing') { "$runtime/Scripts/python.exe" } else { "$runtime/python.exe" }
        & $installed -I -B -c "import sys, psutil, httpx, cryptography, packaging, starlette, uvicorn, websockets; assert sys.version.split()[0]=='$($versions.python)'"
        if ($LASTEXITCODE) { throw 'The installed Python environment failed validation.' }
    } catch {
        if (!(Test-Path -LiteralPath $candidate) -and (Test-Path -LiteralPath $runtime)) {
            [IO.Directory]::Move($runtime, $candidate)
        }
        if ($previous) { [IO.Directory]::Move($previous, $runtime) }
        throw
    }
    Write-Output 'Python ready.'
} catch {
    Write-Error $_.Exception.Message
    exit 1
} finally {
    if ((Split-Path -Parent $stage) -eq $root -and (Split-Path -Leaf $stage) -match '^\.setup-[0-9a-f]{32}$' -and
        (Test-Path -LiteralPath $stage)) {
        Remove-Item -LiteralPath $stage -Force -Recurse -ErrorAction SilentlyContinue
    }
}
