"""Build a private Windows x64 Beatrice adapter. Does not install or bundle models."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
DLL = "vc_beatrice_rc0.dll"
SOURCE = "https://raw.githubusercontent.com/prj-beatrice/beatrice-vst/e66048ee1e533782184bc7732d477c3e662b4c3b/"
# Same inference library as the project's Makefile. The VST's MIT license
# does not apply to this library. See LICENSES_BUNDLED.txt before use.
FILES = {
    "LICENSE.txt": (
        SOURCE + "LICENSE.txt",
        "4310d202e6e23f8314ea521ac4711bdb8895e5b5e1f5fa0807f10191ec3580a3",
    ),
    "LICENSES_BUNDLED.txt": (
        SOURCE + "LICENSES_BUNDLED.txt",
        "b43c103c2c59eda7d2e5af592962d80babbea401c4f1735bf5b469c93b0a74a4",
    ),
    "beatrice.h": (
        SOURCE + "lib/beatricelib/beatrice.h",
        "bb300e32514cf81be389a0d26b2718e42332375eb6de4dd2794a099809923a34",
    ),
    "resample.h": (
        SOURCE + "src/common/resample.h",
        "e9f98fd9e4ccbf38e0d82baa7fe114942d548d7f8326dc1e8854c27a876d74df",
    ),
    "beatrice.lib": (
        "https://huggingface.co/fierce-cats/beatrice-2.0.0-alpha/resolve/rc.2/rc.0/beatrice.lib",
        "42b420822e273fcce15ab53a4e3be21221f36a0f647dce6d09ea1c306b823956",
    ),
}


def fetch(work: Path, offline: Path | None):
    for name, (url, expected) in FILES.items():
        source = (offline / name).open("rb") if offline else urllib.request.urlopen(url, timeout=60)
        with source:
            data = source.read(1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"SHA-256 mismatch for {name}")
        (work / name).write_bytes(data)


def build(work: Path):
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output(
        [vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath", "-utf8"],
        encoding="utf-8",
    ).strip()
    if not install:
        raise RuntimeError("Install Visual Studio Build Tools with the x64 C++ toolset and Windows SDK.")
    shutil.copyfile(ROOT / "server/voice_changer/Beatrice/bridge.cpp", work / "bridge.cpp")
    (work / "build.cmd").write_text(
        '@echo off\ncall "%VC_SETUP%" || exit /b 1\n'
        'cl.exe /nologo /std:c++20 /LD /O2 /MT /EHsc /DNDEBUG /utf-8 /arch:AVX2 '
        f'bridge.cpp beatrice.lib /link /OUT:{DLL}\n',
        encoding="ascii",
    )
    setup = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    subprocess.run(
        [Path(os.environ["SystemRoot"]) / "System32/cmd.exe", "/d", "/c", "build.cmd"],
        cwd=work, check=True, env={**os.environ, "VC_SETUP": str(setup)},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / ".runtime/beatrice")
    parser.add_argument("--offline-dir", type=Path, help="Supply pinned files locally: " + ", ".join(FILES))
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This adapter requires Windows x64 and AVX2.")
    out = args.output_dir.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if (out / DLL).exists():
        parser.error(f"Refusing to overwrite {out / DLL}. Choose another --output-dir.")
    print("Private local build only. Do not redistribute the inference library.")
    print(SOURCE + "LICENSES_BUNDLED.txt")
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        fetch(work, args.offline_dir)
        build(work)
        for name in ("LICENSE.txt", "LICENSES_BUNDLED.txt"):
            target = out / name
            if not target.exists():
                (work / name).rename(target)
            elif (work / name).read_bytes() != target.read_bytes():
                raise FileExistsError(target)
        (work / DLL).rename(out / DLL)
    print(f"VC_BEATRICE_DLL={out / DLL}")
    print("SHA-256", hashlib.sha256((out / DLL).read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
