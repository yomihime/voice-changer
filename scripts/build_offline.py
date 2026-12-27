"""Build the Windows launcher, engine ZIPs and runtime from local, pinned dependencies."""

import argparse
import os
import base64
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

if __package__:
    from . import manage, offline, offline_tools
else:
    import manage
    import offline
    import offline_tools


ROOT = manage.ROOT
VERSION = "3.0.0"
RUNTIME_VERSION = "1.0.0"
RUNTIME_REVISION = "1"
LOCK = offline.LOCK_FILE
PLUGIN = f"vcc-engine-{VERSION}-windows-x64-cuda.zip"
OFFICIAL_VERSION = "1.2.0"
OFFICIAL = f"rvc-official-engine-{OFFICIAL_VERSION}-windows-x64-cuda.zip"
# Stable rebuilds have different payloads from the legacy downloads. Keep the
# revision in both the ZIP name and the embedded installer manifest.
STABLE_ENGINES = {"vcc": "3.0.1", "rvc-official": "1.2.1"}


def hybrid_version(source):
    version = (source / "VERSION").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", version):
        raise ValueError("Invalid Hybrid VERSION")
    return version


HYBRID_ROOT = ROOT / "hybrid"
HYBRID_VERSION = hybrid_version(HYBRID_ROOT) if (HYBRID_ROOT / "VERSION").is_file() else None
HYBRID = f"rvc-hybrid-engine-{HYBRID_VERSION}-windows-x64-cpu.zip"
HYBRID_CUDA = f"rvc-hybrid-engine-{HYBRID_VERSION}-windows-x64-cuda.zip"
RUNTIME = f"vcc-runtime-{RUNTIME_VERSION}-windows-x64-cuda.zip"
LAUNCHER = "voice-changer-launcher-windows-x64.zip"
LICENSES = ("LICENSE", "LICENSE-CLA", "LICENSE-NOTICE")
HOST_TRANSITIVE = manage.HOST_TRANSITIVE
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


NATIVE_RVC = "server/voice_changer/RVC/backend"


def build_vcc(output, wheel_dir, lock, lock_digest, *, version=VERSION):
    # Build outside the source tree. Never reuse a DLL found in a working installation.
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="build-rvcn-") as directory:
        subprocess.run([str(ROOT / "scripts/rvcn/build.cmd")], cwd=directory, check=True)
        sources = plugin_files(wheel_dir, lock, lock_digest, native=Path(directory) / "rvcn.dll")
        archive = output / f"vcc-engine-{version}-windows-x64-cuda.zip"
        return build(archive, sources, kind="engine", engine_version=version)


def plugin_files(wheel_dir=None, lock=None, lock_digest=None, *, official=False, native=None):
    lock = lock or manage.LOCK
    if wheel_dir:
        yield from wheel_files(wheel_dir, lock)
    for path in manage.application_files():
        relative = path.relative_to(ROOT)
        if official and relative.as_posix() in {
            f"{NATIVE_RVC}/rvcn.py", f"{NATIVE_RVC}/native.py",
            "server/voice_changer/RVC/backend/legacy.py", "server/voice_changer/RVC/backend/hybrid.py",
            "server/voice_changer/Beatrice/open_stream.py", "server/voice_changer/Beatrice/open_network.py",
            "server/model_converter/beatrice/network.py",
        }:
            continue
        if relative.parts[0] in {"server", "third_party"}:
            yield relative.as_posix(), path, None
    if official:
        yield "server/official_worker.py", ROOT / "server/official_worker.py", None
        yield "server/worker.json", ROOT / "server/official_worker.json", None
    else:
        yield "server/worker.json", ROOT / "server/worker.json", None
        if native:
            yield f"{NATIVE_RVC}/rvcn.dll", native, manage.file_hash(native)
            for name in ("LICENSE", "third_party/DirectX-Headers/LICENSE", "UPSTREAM.md"):
                yield f"third_party/rvcn/{name}", ROOT / "third_party/rvcn" / name, None
    for name in LICENSES:
        yield name, ROOT / name, None
    yield LOCK, lock, lock_digest


def hybrid_files(wheel_dir=None, *, cuda=False, source=HYBRID_ROOT):
    lock = ROOT / (offline.HYBRID_CUDA_LOCK if cuda else offline.HYBRID_LOCK)
    digest = manage.file_hash(lock)
    if wheel_dir:
        yield from wheel_files(wheel_dir, lock)
    elif cuda:
        raise ValueError("The Hybrid CUDA variant requires the complete offline wheel set")
    variants = offline.hybrid_variants(hybrid_version(source))
    worker = json.loads((source / "worker.json").read_text("utf-8"))
    live = "rtx-only" in variants and worker.get("rtx_fast")
    for name in (*LICENSES, *offline.HYBRID_FILES):
        if name in offline.HYBRID_BANK_FILES and not worker.get("front_bank"):
            continue
        if name == offline.HYBRID_LIVE_GRAPH and not worker.get("live_graph"):
            continue
        if name in offline.HYBRID_LIVE_FILES and not live:
            continue
        if name in offline.HYBRID_NATIVE_FILES and "rtx-only" not in variants:
            continue
        if name.startswith("hybrid/"):
            path = source / name.removeprefix("hybrid/")
            if (name in offline.HYBRID_FRONT_FILES and
                    offline.hybrid_resources(hybrid_version(source)) == offline.HYBRID_LEGACY_RESOURCES):
                continue
            if name == "hybrid/rtx.py" and "torch-rtx-cuda" not in offline.hybrid_variants(hybrid_version(source)):
                continue
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Missing or linked Hybrid source: {name}")
            yield name, path, manage.file_hash(path)
        else:
            yield name, ROOT / name, None
    yield offline.HYBRID_LOCK, lock, digest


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
    # Desktop Center manages the launcher's recipes under scripts/.
    yield "scripts/windows-hybrid-cuda.lock", ROOT / offline.HYBRID_CUDA_LOCK, None
    yield "scripts/windows-hybrid-torch.lock", ROOT / offline.HYBRID_TORCH_LOCK, None
    for name in (*LICENSES, "third_party/rvc/LICENSE", "scripts/offline.py", "scripts/offline_tools.py", "scripts/vcctl.py",
                 LOCK, offline.HYBRID_LOCK,
                 "scripts/hybrid_profiles.py", "scripts/hybrid_weights.py", "scripts/windows-hybrid-wheels.json",
                 "scripts/converter_env.py", "scripts/windows-converter-wheels.json",
                 "scripts/engines.py", "scripts/storage.py", "scripts/recipes.py", "scripts/windows-cuda-wheels.json", "scripts/bundle.py",
                 "scripts/downloads.py", "scripts/download_sources.py", "scripts/runtime-versions.json", "scripts/lan_control.py",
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


def server_entry(gui):
    return ('@echo off\r\nsetlocal\r\n'
            'if /i "%~1"=="-Console" goto console\r\n'
            f'{gui} %*\r\nexit /b %errorlevel%\r\n'
            ':console\r\n'
            'if not "%~2"=="" (\r\n'
            '    echo For additional options use vcctl.bat host run --help\r\n'
            '    exit /b 2\r\n'
            ')\r\n'
            '"%~dp0vcctl.bat" host run\r\n').encode("ascii")


def launcher_entries():
    def batch(command):
        return f"@echo off\r\nsetlocal\r\n{command} %*\r\nexit /b %errorlevel%\r\n".encode("ascii")

    ctl = r'"%~dp0_runtime\python.exe" -E -s -B "%~dp0scripts\vcctl.py"'
    gui = r'start "" "%~dp0_runtime\pythonw.exe" -E -s -B "%~dp0scripts\server_gui.py"'
    return {
        "StartServer.bat": server_entry(gui),
        "vcctl.bat": batch(ctl),
        "packages/": b"",
    }


def write_file(bundle, name, source, expected):
    wheel = expected and name == f"payload/wheels/{source.name}" and source.suffix == ".whl"
    lock = expected and name == f"payload/{LOCK}"
    engine_file = (expected and name.startswith("payload/hybrid/") and name[8:] in offline.HYBRID_FILES
                   and source.name == PurePosixPath(name).name)
    if ((not wheel and not lock and not engine_file and not source.is_relative_to(ROOT)) or source.resolve() != source or not source.is_file()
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


def package_metadata(files, kind, *, official=False, hybrid=None, official_version=OFFICIAL_VERSION, engine_version=None):
    index = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    manifest = {
        "format": 2, "engine": "vcc", "kind": kind, "platform": "windows-x64",
        "version": VERSION if kind == "engine" else RUNTIME_VERSION,
        "profile": hybrid or "cuda", "ipc": 1, "config_schema": 1, "weights": False,
        "files_sha256": hashlib.sha256(index).hexdigest(),
        "runtime": {"python": manage.VERSIONS["python"], "revision": RUNTIME_REVISION,
                    "lock_sha256": files[offline.HYBRID_LOCK if hybrid else LOCK]["sha256"]},
    }
    if kind == "engine":
        manifest["resources"] = ["hubert_base.pt", "rmvpe.onnx", "rmvpe.pt"]
        if hybrid:
            version = engine_version or HYBRID_VERSION
            manifest.update(engine="rvc-hybrid", version=version, resources=list(offline.hybrid_resources(version)))
        elif official:
            manifest.update(engine="rvc-official", version=official_version, resources=[
                "rvc-upstream-hubert-base/config.json", "rvc-upstream-hubert-base/preprocessor_config.json",
                "rvc-upstream-hubert-base/pytorch_model.bin", "rmvpe.pt",
            ])
        elif engine_version:
            manifest["version"] = engine_version
        manifest["wheels"] = any(name.startswith("wheels/") for name in files)
    return {"manifest.json": manage.manifest_bytes(manifest), "files.json": index}


def build(output, sources, *, kind, official=False, hybrid=None, entries=None, official_version=OFFICIAL_VERSION, engine_version=None):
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
            extras = package_metadata(files, kind, official=official, hybrid=hybrid, official_version=official_version,
                                      engine_version=engine_version)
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
    parser.add_argument("target", choices=("plugin", "official", "hybrid", "hybrid-cuda", "runtime", "launcher",
                                            "lightweight", "all"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--stable", action="store_true", help="Use Stable revisions for lightweight VCC or Official")
    parser.add_argument("--python-gui", action="store_true", help="Build the optional Qt launcher instead of native")
    parser.add_argument("--hybrid-source", type=Path, help="Independent Hybrid source checkout")
    parser.add_argument("--wheel-dir", type=Path)
    parser.add_argument("--hybrid-wheel-dir", type=Path, help="include Hybrid CPU wheels in the all target")
    parser.add_argument("--wheel-lock", type=Path, help="trusted wheel hashes for the same complete set of pins")
    args = parser.parse_args()
    if args.stable and (args.target not in ("plugin", "official") or args.wheel_dir):
        parser.error("--stable requires plugin or official without bundled wheels")
    if args.hybrid_source and args.target not in ("hybrid", "hybrid-cuda"):
        parser.error("--hybrid-source requires a Hybrid build")
    if args.python_gui and args.target != "launcher":
        parser.error("--python-gui requires launcher")
    if args.wheel_dir and args.target not in {"plugin", "official", "hybrid", "hybrid-cuda", "all"}:
        parser.error("--wheel-dir requires an engine build")
    if args.hybrid_wheel_dir and args.target != "all":
        parser.error("--hybrid-wheel-dir requires all")
    if args.target == "hybrid-cuda" and not args.wheel_dir:
        parser.error("hybrid-cuda requires --wheel-dir")
    if args.target in {"hybrid", "hybrid-cuda"} and args.wheel_lock:
        parser.error("Hybrid uses the pinned Hybrid wheel lock")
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
        # Reuse the previous catalog unless this build explicitly upgrades VCC.
        include_vcc = not os.environ.get("VC_DESKTOP_FEED") or os.environ.get("VC_VCC_RELEASE") in {"first", "v3"}
        # With a previous catalog, only build explicitly selected engine updates.
        include_engines = args.target == "lightweight" and not os.environ.get("VC_DESKTOP_PREVIOUS")
        if args.target in {"plugin", "all"} or (args.target == "lightweight" and include_vcc):
            version = STABLE_ENGINES["vcc"] if args.stable else VERSION
            sums.write(build_vcc(args.output, args.wheel_dir, lock, lock_digest, version=version))
        if args.target in {"official", "all"} or include_engines:
            sources = plugin_files(args.wheel_dir, lock, lock_digest, official=True)
            version = STABLE_ENGINES["rvc-official"] if args.stable else OFFICIAL_VERSION
            archive = args.output / f"rvc-official-engine-{version}-windows-x64-cuda.zip"
            sums.write(build(archive, sources, kind="engine", official=True, official_version=version))
        if (args.target in {"hybrid", "hybrid-cuda"} or include_engines or args.hybrid_wheel_dir
                or (args.target == "lightweight" and os.environ.get("VC_BUILD_HYBRID") == "1")):
            cuda = args.target == "hybrid-cuda"
            source = (args.hybrid_source or HYBRID_ROOT).resolve()
            if not (source / "VERSION").is_file():
                parser.error("Initialize the Hybrid submodule: git submodule update --init hybrid")
            version = hybrid_version(source)
            profile = "cuda" if cuda else "cpu"
            sources = hybrid_files(args.hybrid_wheel_dir or args.wheel_dir, cuda=cuda, source=source)
            archive = args.output / f"rvc-hybrid-engine-{version}-windows-x64-{profile}.zip"
            sums.write(build(archive, sources, kind="engine", hybrid=profile, engine_version=version))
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
                sums.write(native.archive(native.BINARY_DIR, args.output, offline=args.target == "all",
                                          include_uv=bool(args.hybrid_wheel_dir)))
    print(f"Build complete: {args.output}")


if __name__ == "__main__":
    main()
