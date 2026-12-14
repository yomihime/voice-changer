"""Build the Windows launcher, engine ZIPs and runtime from local, pinned dependencies."""

import argparse
import base64
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import sysconfig
import zipfile

if __package__:
    from . import manage, offline_tools
else:
    import manage
    import offline_tools


ROOT = manage.ROOT
VERSION = "1.0.0"
RUNTIME_VERSION = "1.0.0"
RUNTIME_REVISION = "1"
LOCK = "server/requirements/windows-cuda.lock"
PLUGIN = f"vcc-engine-{VERSION}-windows-x64-cuda.zip"
OFFICIAL_VERSION = "1.0.0"
OFFICIAL = f"rvc-official-engine-{OFFICIAL_VERSION}-windows-x64-cuda.zip"
RUNTIME = f"vcc-runtime-{RUNTIME_VERSION}-windows-x64-cuda.zip"
LAUNCHER = "voice-changer-launcher-windows-x64.zip"
LICENSES = ("LICENSE", "LICENSE-CLA", "LICENSE-NOTICE")
HOST_TRANSITIVE = (
    "anyio", "certifi", "cffi", "click", "colorama", "h11", "httpcore", "idna",
    "pycparser", "typing-extensions", "packaging",
)
QT_MODULES = ("Core", "Gui", "Network", "Svg", "Widgets", "Xml")


def qt_file(path):
    # Only Qt Widgets is used. Keep the native styles, codecs and platform plugins.
    if path.parent.as_posix() == "PyQt6":
        return (path.name == "__init__.py" or path.name.startswith("sip.") or
                path.name in {f"Qt{module}.pyd" for module in QT_MODULES})
    if path.parent.as_posix() == "PyQt6/Qt6/bin":
        return (path.name.startswith(("msvcp", "vcruntime", "concrt", "d3dcompiler")) or
                path.name in {f"Qt6{module}.dll" for module in QT_MODULES})
    return path.parent.as_posix() in {
        "PyQt6/Qt6/plugins/platforms", "PyQt6/Qt6/plugins/styles",
        "PyQt6/Qt6/plugins/imageformats", "PyQt6/Qt6/plugins/iconengines",
    }


def pins(path):
    return dict(re.findall(r"^([\w.-]+)==(\S+)", path.read_text(encoding="utf-8"), re.MULTILINE))


def include_dependency(path):
    """Select only wheel-owned files, omitting scripts, test data and model weights."""
    # Windows wheels (e.g. scikit-learn) load native dependencies from .libs.
    if path.is_absolute() or any(
        (part.startswith(".") and part != ".libs") or part.casefold() in manage.PRIVATE_NAMES
        or part in {"__pycache__", "tests", "test", "sample_data"} for part in path.parts
    ):
        return False
    if path.name in {"RECORD", "direct_url.json", "INSTALLER", "REQUESTED", "uv_cache.json"}:
        return False
    if path.suffix.lower() in {".pyc", ".onnx", ".pt", ".safetensors", ".wav", ".ogg", ".flac", ".mp3"}:
        return False
    if path.suffix == ".pth" and path.name not in {"distutils-precedence.pth", "pywin32.pth"}:
        return False
    return not path.as_posix().startswith(("torch/include/", "torch/share/cmake/"))


def runtime_files(packages):
    base = Path(sys.base_prefix)
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        yield name, base / name, None
    for path in (base / "DLLs").iterdir():
        if path.suffix in {".dll", ".pyd"}:
            yield path.relative_to(base).as_posix(), path, None
    for path in (base / "Lib").rglob("*.py"):
        relative = path.relative_to(base)
        if "site-packages" not in relative.parts and include_dependency(relative):
            yield relative.as_posix(), path, None

    site = Path(sys.prefix) / "Lib/site-packages"
    for name, version in packages.items():
        dist = metadata.distribution(name)
        if dist.version != version or Path(dist.locate_file("")) != site:
            raise RuntimeError(f"Expected {name}=={version} in the project virtual environment")
        if not (files := dist.files):
            raise RuntimeError(f"Missing wheel record: {name}")
        for record in files:
            # Some Windows wheels use both separators in the same RECORD.
            item = PurePosixPath(str(record).replace("\\", "/"))
            # The About dialog reads the pywin32 licensing inventory from RECORD.
            if name == "pywin32" and item.name == "RECORD":
                yield f"Lib/site-packages/{item}", site / item, None
                continue
            if item.parts[0] == "PyQt6" and not qt_file(item):
                continue
            if not include_dependency(item):
                continue
            if not record.hash or record.hash.mode != "sha256":
                raise RuntimeError(f"Missing wheel checksum: {item}")
            digest = base64.urlsafe_b64decode(record.hash.value + "==").hex()
            yield f"Lib/site-packages/{item}", site / item, digest


def select_lock(wheel_lock):
    """Only an explicit trusted lock can replace source hashes with wheel hashes."""
    if wheel_lock is None:
        return manage.LOCK, manage.file_hash(manage.LOCK)
    path = wheel_lock.absolute()
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected an unlinked wheel lock: {path}")
    digest = manage.file_hash(path)
    if offline_tools.locked_hashes(path).keys() != offline_tools.locked_hashes(manage.LOCK).keys():
        raise ValueError("Wheel lock must keep exactly the default package names and versions")
    return path, digest


def wheel_files(directory, lock):
    """Check a complete, flat wheelhouse against the same pins as offline installation."""
    from packaging.tags import sys_tags
    from packaging.utils import parse_wheel_filename

    directory = directory.absolute()
    if not directory.is_dir() or directory.resolve() != directory:
        raise ValueError(f"Expected an unlinked wheel directory: {directory}")
    required = offline_tools.locked_hashes(lock)
    compatible = set(sys_tags())
    wheels = []
    for path in sorted(directory.iterdir()):
        if path.suffix.lower() != ".whl":
            continue
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", path.name)):
            raise ValueError(f"Expected a regular wheel: {path}")
        name, version, _, tags = parse_wheel_filename(path.name)
        allowed = required.pop((name, str(version)), None)
        if not allowed or not compatible.intersection(tags):
            raise ValueError(f"Unexpected, duplicate or incompatible wheel: {path.name}")
        digest = manage.file_hash(path)
        if digest not in allowed:
            raise ValueError(f"Wheel does not match dependency lock: {path.name}")
        # A lock may also include hashes for source archives. Renaming one is not a wheel build.
        try:
            with zipfile.ZipFile(path) as archive:
                if not any(re.fullmatch(r"[^/]+\.dist-info/WHEEL", n) for n in archive.namelist()):
                    raise ValueError(f"Missing wheel metadata: {path.name}")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Not a wheel archive: {path.name}") from exc
        wheels.append((f"wheels/{path.name}", path, digest))
    if required:
        raise ValueError("Missing wheels: " + ", ".join(f"{name}=={version}" for name, version in required))
    return wheels


def plugin_files(wheel_dir=None, lock=None, lock_digest=None, *, official=False):
    lock = lock or manage.LOCK
    if wheel_dir:
        yield from wheel_files(wheel_dir, lock)
    for path in manage.application_files():
        relative = path.relative_to(ROOT)
        if official and relative.as_posix() in {"server/voice_changer/RVC/backend/legacy.py",
                                                "server/voice_changer/RVC/backend/hybrid.py"}:
            continue
        if relative.parts[0] in {"server", "third_party"}:
            yield relative.as_posix(), path, None
    if official:
        yield "server/official_worker.py", ROOT / "server/official_worker.py", None
        yield "server/worker.json", ROOT / "server/official_worker.json", None
    else:
        yield "server/worker.json", ROOT / "server/worker.json", None
    for name in LICENSES:
        yield name, ROOT / name, None
    yield LOCK, lock, lock_digest


def environment_files(lock=None, lock_digest=None):
    lock = lock or manage.LOCK
    packages = dict(offline_tools.locked_hashes(lock).keys())
    for name in LICENSES:
        yield name, ROOT / name, None
    yield LOCK, lock, lock_digest
    for name, path, digest in runtime_files(packages):
        yield f"runtime/{name}", path, digest


def include_launcher_runtime(name):
    """Keep Qt and Windows integration, omit optional editors and the Tk GUI stack."""
    path = name.casefold()
    if "license" in path or "copyright" in path:
        return True
    if path.startswith(("lib/idlelib/", "lib/tkinter/", "lib/turtledemo/", "lib/site-packages/pythonwin/")):
        return False
    if path in {"lib/turtle.py", "dlls/_tkinter.pyd", "lib/site-packages/pywin32.chm"}:
        return False
    return not re.fullmatch(r"dlls/(?:tcl|tk)\d+t?\.dll", path)


def launcher_files(*, native=False):
    for name in (*LICENSES, "third_party/rvc/LICENSE", "scripts/offline.py", "scripts/offline_tools.py", "scripts/vcctl.py",
                 LOCK, "scripts/engines.py", "scripts/recipes.py", "scripts/windows-cuda-wheels.json", "scripts/bundle.py",
                 "scripts/downloads.py", "scripts/download_sources.py", "scripts/runtime-versions.json",
                 "scripts/server_gui.py", "scripts/server_gui/__init__.py", "scripts/server_gui/app.py",
                 "scripts/server_gui/view.py", "scripts/server_gui/i18n.py", "scripts/server_gui/runtime.py",
                 "scripts/server_gui/diagnostics.py", "scripts/server_gui/voice-changer.png"):
        if not native or not (name.startswith("scripts/server_gui") and name.endswith(".py")):
            yield name, ROOT / name, None
    for path in manage.application_files():
        if path.parent == ROOT / "host":
            yield path.relative_to(ROOT).as_posix(), path, None
    if native:
        return
    locked = pins(manage.LOCK)
    packages = pins(ROOT / "host/requirements.txt") | pins(manage.GUI_LOCK)
    packages.update({name: locked[name] for name in HOST_TRANSITIVE})
    for name, path, digest in runtime_files(packages):
        if include_launcher_runtime(name):
            yield f"_runtime/{name}", path, digest


def launcher_entries():
    def batch(command):
        return f"@echo off\r\nsetlocal\r\n{command} %*\r\nexit /b %errorlevel%\r\n".encode("ascii")

    ctl = r'"%~dp0_runtime\python.exe" -E -s -B "%~dp0scripts\vcctl.py"'
    gui = r'start "" "%~dp0_runtime\pythonw.exe" -E -s -B "%~dp0scripts\server_gui.py"'
    return {
        "StartServerGUI.bat": batch(gui),
        "StartServer.bat": batch(ctl + " host run"),
        "vcctl.bat": batch(ctl),
        "packages/": b"",
    }


def write_file(bundle, name, source, expected):
    wheel = expected and name == f"payload/wheels/{source.name}" and source.suffix == ".whl"
    lock = expected and name == f"payload/{LOCK}"
    if ((not wheel and not lock and not source.is_relative_to(ROOT)) or source.resolve() != source or not source.is_file()
            or any(part.casefold() in manage.PRIVATE_NAMES for part in source.parts)):
        raise RuntimeError(f"Missing, private or linked input: {source}")
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as reader, bundle.open(name, "w", force_zip64=source.stat().st_size >= 2**30) as writer:
        while block := reader.read(1024 * 1024):
            digest.update(block)
            size += writer.write(block)
    if expected and digest.hexdigest() != expected:
        raise RuntimeError(f"Build input checksum mismatch: {source}")
    return {"size": size, "sha256": digest.hexdigest()}


def package_metadata(files, kind, *, official=False):
    index = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    manifest = {
        "format": 2, "engine": "vcc", "kind": kind, "platform": "windows-x64",
        "version": VERSION if kind == "engine" else RUNTIME_VERSION,
        "profile": "cuda", "ipc": 1, "config_schema": 1, "weights": False,
        "files_sha256": hashlib.sha256(index).hexdigest(),
        "runtime": {"python": manage.VERSIONS["python"], "revision": RUNTIME_REVISION,
                    "lock_sha256": files[LOCK]["sha256"]},
    }
    if kind == "engine":
        manifest["resources"] = ["hubert_base.pt", "rmvpe.onnx", "rmvpe.pt"]
        if official:
            manifest.update(engine="rvc-official", version=OFFICIAL_VERSION, resources=[
                "rvc-upstream-hubert-base/config.json", "rvc-upstream-hubert-base/preprocessor_config.json",
                "rvc-upstream-hubert-base/pytorch_model.bin", "rmvpe.pt",
            ])
        manifest["wheels"] = any(name.startswith("wheels/") for name in files)
    return {"manifest.json": manage.manifest_bytes(manifest), "files.json": index}


def build(output, sources, *, kind, official=False, entries=None):
    partial = output.with_suffix(".zip.partial")
    prefix = "" if kind == "launcher" else "payload/"
    files = {}
    names = set()
    print(f"Building {output.name}", flush=True)
    level = 6 if kind == "launcher" else 1
    with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=level) as bundle:
        for name, source, digest in sources:
            if name.casefold() in names:
                raise RuntimeError(f"Duplicate package entry: {name}")
            names.add(name.casefold())
            files[name] = write_file(bundle, prefix + name, source, digest)
        if kind == "launcher":
            extras = launcher_entries() if entries is None else entries
        else:
            extras = package_metadata(files, kind, official=official)
        for name, data in extras.items():
            bundle.writestr(name, data)

    print(f"Verifying {len(files)} files...", flush=True)
    with zipfile.ZipFile(partial) as bundle:
        if len(bundle.infolist()) != len(files) + len(extras):
            raise RuntimeError("Unexpected package contents")
        for name, entry in files.items():
            with bundle.open(prefix + name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise RuntimeError(f"Archive checksum mismatch: {name}")
        for name, data in extras.items():
            if bundle.read(name) != data:
                raise RuntimeError(f"Archive checksum mismatch: {name}")
    partial.rename(output)
    return f"{manage.file_hash(output)}  {output.name}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("plugin", "official", "runtime", "launcher", "lightweight", "all"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--python-gui", action="store_true", help="Build the optional Qt launcher instead of native")
    parser.add_argument("--wheel-dir", type=Path)
    parser.add_argument("--wheel-lock", type=Path, help="trusted wheel hashes for the same complete set of pins")
    args = parser.parse_args()
    if args.python_gui and args.target != "launcher":
        parser.error("--python-gui requires launcher")
    if args.wheel_dir and args.target not in {"plugin", "official", "all"}:
        parser.error("--wheel-dir requires an engine build")
    if args.wheel_lock and not args.wheel_dir:
        parser.error("--wheel-lock requires --wheel-dir")
    if (sys.implementation.name != "cpython" or sysconfig.get_platform() != "win-amd64"
            or sys.version.split()[0] != manage.VERSIONS["python"] or
            Path(sys.prefix) != ROOT / ".venv" or not Path(sys.base_prefix).is_relative_to(ROOT / ".runtime/python")):
        raise RuntimeError(f"Use the project's local Windows x64 Python {manage.VERSIONS['python']} environment")
    # Bind both packages to the lock selected at the start of this build.
    lock, lock_digest = select_lock(args.wheel_lock)
    args.output.mkdir(parents=True)
    with (args.output / "SHA256SUMS").open("x", encoding="ascii", newline="\n") as sums:
        if args.target in {"plugin", "lightweight", "all"}:
            sums.write(build(args.output / PLUGIN, plugin_files(args.wheel_dir, lock, lock_digest), kind="engine"))
        if args.target in {"official", "lightweight", "all"}:
            sources = plugin_files(args.wheel_dir, lock, lock_digest, official=True)
            sums.write(build(args.output / OFFICIAL, sources, kind="engine", official=True))
        if args.target in {"runtime", "all"}:
            sums.write(build(args.output / RUNTIME, environment_files(lock, lock_digest), kind="runtime"))
        if args.target in {"launcher", "lightweight", "all"}:
            if args.python_gui:
                sums.write(build(args.output / LAUNCHER, launcher_files(), kind="launcher"))
            else:
                if __package__:
                    from . import build_native_server as native
                else:
                    import build_native_server as native
                sums.write(native.archive(native.BINARY_DIR, args.output, offline=args.target == "all"))
    print(f"Build complete: {args.output}")


if __name__ == "__main__":
    main()
