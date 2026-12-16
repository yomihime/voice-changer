"""Windows source installation and relocatable distribution management."""

from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
LOCK = ROOT / "server/requirements/windows-cuda.lock"
GUI_LOCK = ROOT / "server/requirements/windows-gui.lock"
VERSIONS = json.loads((ROOT / "scripts/runtime-versions.json").read_text(encoding="utf-8"))
PACKAGE_SUPPORT_FILES = (
    "Start.bat",
    "StartServer.bat",
    "scripts/launchers/StartServerPython.bat",
    "LICENSE",
    "LICENSE-CLA",
    "LICENSE-NOTICE",
    "scripts/windows/start-windows.bat",
    "scripts/windows/start-client-windows.bat",
    "scripts/windows/server-gui-windows.bat",
    "scripts/desktop.ps1",
    "scripts/launch.py",
    "scripts/windows.ps1",
    "scripts/windows-launcher.ps1",
    "scripts/start-client.ps1",
    "scripts/server-gui.ps1",
    "scripts/server_gui.py",
    "scripts/server_gui/__init__.py",
    "scripts/server_gui/app.py",
    "scripts/server_gui/view.py",
    "scripts/server_gui/i18n.py",
    "scripts/server_gui/voice-changer.png",
    "scripts/server_gui/diagnostics.py",
    "scripts/server_gui/runtime.py",
    "scripts/manage.py",
    "scripts/check_environment.py",
    "scripts/runtime-versions.json",
    "host/requirements.txt",
    "server/requirements/windows-cuda.lock",
    "server/requirements/windows-gui.lock",
    "server/worker.json",
    "docs/server-gui.md",
    "docs/server-reference.zh-CN.md",
    "docs/windows-setup.md",
)
PRIVATE_NAMES = {".agent-workspace", "agents.md", "agents.override.md", ".kagent", ".architecture-refactor"}


def run(args, *, cwd=ROOT, env=None):
    print("+", subprocess.list2cmdline([str(x) for x in args]), flush=True)
    options = {}
    if os.environ.get("VC_GUI_DIAGNOSTIC") == "1":
        # Forward diagnostics into the launcher's report even with a detached Windows console.
        options.update(creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                       stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=subprocess.STDOUT)
        options["timeout"] = 1800 if args[1:3] == ["pip", "install"] else 180
    subprocess.run([str(x) for x in args], cwd=cwd, env=env, check=True, **options)


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified_download(url, sha256, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        partial = destination.with_suffix(destination.suffix + ".partial")
        with urllib.request.urlopen(url, timeout=600) as response, partial.open("wb") as output:
            shutil.copyfileobj(response, output)
        if file_hash(partial) != sha256:
            raise RuntimeError(f"Download checksum mismatch: {url}")
        partial.replace(destination)
    if file_hash(destination) != sha256:
        raise RuntimeError(f"Cached download checksum mismatch: {destination}")


def frontend_fingerprint():
    """Fingerprint the untouched upstream compatibility assets, not client sources."""
    source = ROOT / "client/demo/dist"
    digest = hashlib.sha256()
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or path.is_junction() or path.name.casefold() in PRIVATE_NAMES:
            raise RuntimeError("Linked compatibility assets are not supported")
        if path.is_file():
            digest.update(path.relative_to(source).as_posix().encode())
            digest.update(bytes.fromhex(file_hash(path)))
    return digest.hexdigest()


def build_frontend():
    """Stage the upstream prebuilt UI without installing or compiling legacy clients."""
    source = ROOT / "client/demo/dist"
    if source.is_symlink() or not (source / "index.html").is_file():
        raise RuntimeError("Upstream compatibility UI assets are missing or linked")
    fingerprint = frontend_fingerprint()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    destination = RUNTIME / "frontend"
    if destination.is_symlink() or destination.resolve().parent != RUNTIME.resolve():
        raise RuntimeError("Compatibility UI destination escaped the runtime directory")
    backup = RUNTIME / f"frontend-backup-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix="upstream-ui-", dir=RUNTIME) as temporary:
        stage = Path(temporary) / "frontend"
        copy_tree(source, stage)
        if destination.exists():
            destination.rename(backup)
        try:
            stage.rename(destination)
        except OSError:
            if backup.exists():
                backup.rename(destination)
            raise
    (RUNTIME / "frontend.sha256").write_text(fingerprint, encoding="ascii")


def install(*, repair=False):
    if sys.version_info[:2] != (3, 12) or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise RuntimeError("Run scripts/windows/install-windows.bat to create the Python 3.12 environment")
    uv = RUNTIME / "uv/uv.exe"
    if repair and (RUNTIME / "portable/python.exe").is_file():
        raise RuntimeError("Portable environments must be restored from the distribution.")
    # Repair pinned packages without pruning unrelated tools in a developer's venv.
    packages = ["install", "-r", LOCK, "-r", GUI_LOCK] if repair else ["sync", LOCK, GUI_LOCK]
    run([uv, "pip", *packages, "--python", sys.executable, "--require-hashes",
         "--index", VERSIONS["torch_index"], "--index-strategy", "unsafe-best-match"])
    run([uv, "pip", "check", "--python", sys.executable])
    if not repair:
        build_frontend()
    check()
    (RUNTIME / "installed.sha256").write_text(file_hash(LOCK), encoding="ascii")
    print("Installation verified. Run Start.bat.")


HOST_TRANSITIVE = (
    "anyio", "certifi", "cffi", "click", "colorama", "h11", "httpcore", "idna",
    "pycparser", "typing-extensions", "packaging",
)


def gui_requirements():
    """Reuse the distribution's Host pins and hashes without installing the inference stack."""
    direct = dict(re.findall(r"^([\w.-]+)==(\S+)", (ROOT / "host/requirements.txt").read_text("utf-8"), re.M))
    required = set(direct).union(HOST_TRANSITIVE)
    blocks = {}
    for block in re.split(r"(?=^[\w.-]+==)", LOCK.read_text("utf-8"), flags=re.M):
        pin = re.match(r"([\w.-]+)==(\S+)", block)
        if pin and pin[1] in required:
            if pin[1] in direct and direct[pin[1]] != pin[2]:
                raise RuntimeError(f"Host lock version mismatch: {pin[1]}")
            blocks[pin[1]] = block
    if blocks.keys() != required:
        raise RuntimeError("Host lock is incomplete.")
    return GUI_LOCK.read_text("utf-8") + "\n" + "\n".join(blocks.values())


def gui_dependencies_ready():
    """Check the pinned UI distributions without loading Qt or CUDA."""
    for name, version in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s]+)", gui_requirements(), re.MULTILINE):
        try:
            if metadata.version(name) != version:
                return False
        except metadata.PackageNotFoundError:
            return False
    return True


def install_gui():
    if gui_dependencies_ready():
        return
    if (RUNTIME / "portable/python.exe").is_file():
        raise RuntimeError("Portable GUI dependencies are incomplete; restore the complete distribution.")
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise RuntimeError("GUI installation requires the repository virtual environment.")
    with tempfile.TemporaryDirectory(dir=RUNTIME) as temp:
        lock = Path(temp) / "panel.lock"
        lock.write_text(gui_requirements(), encoding="utf-8")
        run([RUNTIME / "uv/uv.exe", "pip", "install", "--python", sys.executable,
             "--require-hashes", "-r", lock, "--index-url", "https://pypi.org/simple/"],
            env={**os.environ, "UV_CACHE_DIR": str(RUNTIME / "cache")})
    if not gui_dependencies_ready():
        raise RuntimeError("Voice Changer Server GUI dependency verification failed.")


def check(python=sys.executable, root=ROOT):
    # Imports may create a log and temp directories. Keep them outside server data and the ZIP.
    with tempfile.TemporaryDirectory(prefix="vc-check-") as directory:
        run([python, "-I", "-B", root / "scripts/check_environment.py"], cwd=directory,
            env={**os.environ, "NUMBA_CACHE_DIR": directory})


def ensure_installed():
    if sys.platform != "win32":
        # Source users supply their own interpreter and packages outside Windows.
        if not (RUNTIME / "frontend/index.html").is_file() and (ROOT / "client/demo/dist/index.html").is_file():
            build_frontend()
        return
    if (RUNTIME / "portable/python.exe").is_file():
        return
    stamp = RUNTIME / "installed.sha256"
    if not stamp.is_file() or stamp.read_text(encoding="ascii") != file_hash(LOCK):
        raise RuntimeError("Server environment missing or outdated. Run scripts/windows/install-windows.bat first.")
    else:
        frontend_stamp = RUNTIME / "frontend.sha256"
        if (not (RUNTIME / "frontend/index.html").is_file() or not frontend_stamp.is_file()
                or frontend_stamp.read_text(encoding="ascii") != frontend_fingerprint()):
            build_frontend()


def launch_env():
    env = os.environ.copy()
    env["VC_FRONTEND_DIR"] = str(RUNTIME / "frontend")
    env["PYTHONUTF8"] = "1"
    env["NUMBA_CACHE_DIR"] = str(RUNTIME / "numba-cache")
    if sys.platform != "win32":
        return env
    import imageio_ffmpeg
    ffmpeg = RUNTIME / "bin/ffmpeg.exe"
    if not ffmpeg.is_file():
        ffmpeg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), ffmpeg)
    env["PATH"] = str(ffmpeg.parent) + os.pathsep + env.get("PATH", "")
    return env


def start(extra):
    ensure_installed()
    # Backend settings/model slots continue to be owned by the application.
    run([sys.executable, "MMVCServerSIO.py", "--no-native-client", "--no-reload", "--skip-downloads", *extra],
        cwd=ROOT / "server", env=launch_env())


def copy_tree(source, destination):
    def excluded(directory, names):
        skip = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", ".ruff_cache")(directory, names)
        for name in names:
            path = Path(directory) / name
            if name.casefold() in PRIVATE_NAMES:
                skip.add(name)
            elif path.is_symlink() or path.is_junction():
                raise RuntimeError(f"Refusing linked package input: {path}")
        return skip

    if Path(source).is_symlink() or Path(source).is_junction():
        raise RuntimeError(f"Refusing linked package source: {source}")
    shutil.copytree(source, destination, ignore=excluded, dirs_exist_ok=True)


def prune_portable_runtime(portable):
    """Remove build/test-only payloads that cause long Windows ZIP paths."""
    portable = Path(portable).resolve()
    relative_paths = (
        "Lib/site-packages/onnx/backend/test",
        "Lib/site-packages/onnx/test",
        "Lib/site-packages/pkg_resources/tests",
        "Lib/site-packages/torch/include",
        "Lib/site-packages/torch/share/cmake",
    )
    for relative in relative_paths:
        target = (portable / relative).resolve()
        if not target.is_relative_to(portable):
            raise RuntimeError(f"Portable prune target escaped runtime: {target}")
        if target.is_dir():
            shutil.rmtree(target)


def application_files():
    """Allowlist application sources; never traverse user model/config folders."""
    files = [ROOT / "host" / name for name in
             ("__init__.py", "__main__.py", "gateway.py", "sessions.py", "pcm.py", "supervisor.py", "windows_job.py", "lan.py", "lan_admin.py")]
    files.extend(ROOT / "server" / name for name in
                 ("MMVCServerSIO.py", "Exceptions.py", "GetModelInfo.py", "const.py", "vcc_worker.py",
                  "voice_changer/RVC/embedder/whisper/assets/mel_filters.npz"))
    for name in ("data", "downloader", "mods", "restapi", "sio", "voice_changer", "tools"):
        files.extend((ROOT / "server" / name).rglob("*.py"))
    for name in ("__init__.py", "__main__.py", "cli.py", "beatrice/__init__.py", "beatrice/network.py"):
        files.append(ROOT / "server/model_converter" / name)
    files.extend((ROOT / "server/model_converter/rvc").glob("*.py"))
    vendor = ROOT / "third_party/rvc"
    for pattern in ("**/*.py", "LICENSE", "README.upstream.md", "UPSTREAM.md", "vendor-manifest.json",
                    "configs/**/*.json", "i18n/locale/*.json", "patches/*.patch", "patches/*.md",
                    "requirements-upstream-*.txt"):
        files.extend(vendor.glob(pattern))
    return sorted({p for p in files if p.is_file() and p.resolve() == p
                   and not any(part.startswith(".") or part.casefold() in PRIVATE_NAMES
                               for part in p.relative_to(ROOT).parts)})


def verify_archive(path, manifest):
    """Read each compressed entry back and verify its exact name, CRC and SHA-256."""
    root = "vcclient-windows-cuda/"
    expected = {root + name: digest for name, digest in manifest["files"].items()}
    expected[root + "package-manifest.json"] = hashlib.sha256(manifest_bytes(manifest)).hexdigest()
    with zipfile.ZipFile(path) as bundle:
        if len(expected) != len(bundle.infolist()) or set(expected) != set(bundle.namelist()):
            raise RuntimeError("Package file list does not match the manifest")
        for name, digest in expected.items():
            with bundle.open(name) as entry:
                if hashlib.file_digest(entry, "sha256").hexdigest() != digest:
                    raise RuntimeError(f"Archive checksum mismatch: {name}")


def manifest_bytes(manifest):
    return (json.dumps(manifest, indent=2) + "\n").encode()


def build(output):
    ensure_installed()
    if not gui_dependencies_ready():
        raise RuntimeError("Missing GUI dependencies. Run scripts/windows/install-windows.bat first.")
    check()
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise RuntimeError("Build requires the verified source virtual environment")
    output = output.resolve()
    if output.exists():
        raise RuntimeError(f"Output already exists; choose a new --output path: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = ROOT / "build"
    stage_parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vcclient-", dir=stage_parent) as temporary:
        if not Path(temporary).resolve().is_relative_to(stage_parent.resolve()):
            raise RuntimeError("Packaging temporary directory escaped the build directory")
        stage = Path(temporary) / "vcclient-windows-cuda"
        stage.mkdir()
        for path in [*application_files(), *(ROOT / name for name in PACKAGE_SUPPORT_FILES)]:
            if path.resolve() != path:
                raise RuntimeError(f"Refusing linked package input: {path}")
            target = stage / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        # Never package mutable files from the running server's UI directory.
        for name in (ROOT / "scripts/windows/browser-files.txt").read_text(encoding="utf-8").splitlines():
            source = ROOT / "client/demo/dist" / name
            if (Path(name).is_absolute() or source.resolve() != source
                    or any(part.casefold() in PRIVATE_NAMES for part in Path(name).parts)):
                raise RuntimeError(f"Invalid browser asset: {name}")
            target = stage / ".runtime/frontend" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        print("Copying the portable Python runtime and dependencies...", flush=True)
        # Copy a relocatable standalone interpreter, never the absolute-path venv.
        portable = stage / ".runtime/portable"
        copy_tree(Path(sys.base_prefix), portable)
        copy_tree(Path(sys.prefix) / "Lib/site-packages", portable / "Lib/site-packages")
        prune_portable_runtime(portable)
        for name in ("host/__main__.py", "host/__init__.py", "host/gateway.py", "host/supervisor.py",
                     "host/windows_job.py", "server/vcc_worker.py", "server/MMVCServerSIO.py"):
            if not (stage / name).is_file():
                raise RuntimeError(f"Missing entry: {name}")
        # Test after relocation, before creating the distributable archive.
        check(portable / "python.exe", stage)
        print("Creating the file manifest and ZIP archive...", flush=True)
        manifest = {"python": VERSIONS["python"], "requirementsSha256": file_hash(LOCK),
                    "guiRequirementsSha256": file_hash(GUI_LOCK),
                    "files": {p.relative_to(stage).as_posix(): file_hash(p)
                              for p in sorted(stage.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}}
        (stage / "package-manifest.json").write_bytes(manifest_bytes(manifest))
        partial = output.with_suffix(output.suffix + f".{uuid.uuid4().hex}.partial")
        try:
            with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as bundle:
                for name in (*manifest["files"], "package-manifest.json"):
                    bundle.write(stage / name, f"{stage.name}/{name}")
            print("Checking archive contents...", flush=True)
            verify_archive(partial, manifest)
            partial.rename(output)
        finally:
            partial.unlink(missing_ok=True)
    print(f"Portable package: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install")
    sub.add_parser("repair")
    sub.add_parser("gui-install")
    sub.add_parser("gui-check")
    sub.add_parser("check")
    sub.add_parser("start").add_argument("server_args", nargs=argparse.REMAINDER)
    sub.add_parser("build").add_argument("--output", type=Path, default=ROOT / "dist/vcclient-windows-cuda.zip")
    args = parser.parse_args()
    if args.action == "install":
        install()
    elif args.action == "repair":
        install(repair=True)
    elif args.action == "gui-install":
        install_gui()
    elif args.action == "gui-check":
        if not gui_dependencies_ready():
            sys.exit(3)
    elif args.action == "check":
        check()
    elif args.action == "build":
        build(args.output)
    else:
        extra = args.server_args
        start(extra[1:] if extra[:1] == ["--"] else extra)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
