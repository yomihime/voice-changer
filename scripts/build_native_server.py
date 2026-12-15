"""Portable native Server. Package the Host dependencies, leave Python to explicit setup."""
from pathlib import Path
import argparse

if __package__:
    from . import build_offline as packages
else:
    import build_offline as packages

BINARY_DIR = packages.ROOT / ".runtime/native-server"
NAME = "voice-changer-server-native-windows-x64.zip"
BAT = r"""@echo off
setlocal
set "PY=%~dp0_runtime\python.exe"
if not exist "%PY%" set "PY=%~dp0_runtime\Scripts\python.exe"
if not exist "%PY%" (
    echo Open VoiceChangerServer.exe and prepare Python first.
    exit /b 1
)
"%PY%" -E -s -B "%~dp0scripts\vcctl.py" %*
exit /b %errorlevel%
"""


def sources(binary_dir, *, offline=False, include_uv=False):
    for name in ("VoiceChangerServer.exe", "Native-Notices.txt"):
        yield name, binary_dir / name, None
    yield "scripts/native-setup.ps1", packages.ROOT / "scripts/native-setup.ps1", None
    yield from packages.launcher_files(native=True)
    if include_uv:
        # Hybrid is assembled from wheels even when the launcher ships with Python.
        yield "third_party/uv/LICENSE-MIT", packages.ROOT / "third_party/uv/LICENSE-MIT", None
        yield "_runtime/uv.exe", packages.ROOT / ".runtime/uv/uv.exe", packages.offline_tools.uv_pin()["exe_sha256"]
    pins = packages.pins(packages.ROOT / "host/requirements.txt")
    pins["psutil"] = packages.pins(packages.manage.GUI_LOCK)["psutil"]
    lock = packages.pins(packages.manage.LOCK)
    pins.update({name: lock[name] for name in packages.HOST_TRANSITIVE})
    for name, path, digest in packages.runtime_files(pins):
        if name.startswith("Lib/site-packages/"):
            yield "_support/" + name[4:], path, digest
        if offline and packages.include_launcher_runtime(name):
            yield "_runtime/" + name, path, digest


def archive(binary_dir, output, *, offline=False, include_uv=False):
    entries = {
        "vcctl.bat": BAT.replace("\n", "\r\n").encode("ascii"),
        "StartServer.bat": packages.server_entry('start "" "%~dp0VoiceChangerServer.exe"'),
        "packages/": b"",
    }
    if offline:
        entries["_runtime/.native-runtime"] = packages.manage.VERSIONS["python"].encode("ascii")
    return packages.build(output / NAME, sources(binary_dir, offline=offline, include_uv=include_uv),
                          kind="launcher", entries=entries)


def build(binary_dir, output):
    output.mkdir(parents=True, exist_ok=False)
    (output / "SHA256SUMS").write_text(archive(binary_dir, output), encoding="ascii")
    target = output / NAME
    print(target, target.stat().st_size, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.binary_dir.resolve(), args.output.resolve())
