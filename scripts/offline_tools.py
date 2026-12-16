"""Resolve trusted local tools and assemble a new Windows venv from locked wheels."""

from hashlib import file_digest
import os
import json
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import threading


PYTHON = "3.12.14"
UV = "0.12.7"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PYTHON_PROBE = (
    "import sys, sysconfig; "
    "print(sys.implementation.name, sys.version.split()[0], sys.platform, sysconfig.get_platform())"
)


def _sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _select(name, candidates, explicit):
    for path in candidates:
        if path.is_file():
            return path.resolve(), "managed"
    if explicit is None or not explicit.is_absolute() or not explicit.is_file():
        raise ValueError(f"Missing {name}. Supply an absolute --{name} executable path.")
    return explicit.resolve(), "explicit"


def _run(args, cwd, timeout=20, *, report=None):
    # In particular never inherit UV_TARGET, UV_SYSTEM_PYTHON, UV_FIND_LINKS,
    # virtual environment selectors, Python paths or arbitrary user configuration.
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
    env.update({key: str(cwd) for key in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "USERPROFILE")})
    if report:
        # Only offline uv commands run here. Keep the timeout while draining both streams.
        with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", creationflags=HIDDEN) as proc:
            watchdog = threading.Timer(timeout, proc.kill)
            watchdog.start()
            try:
                for line in proc.stdout:
                    line = re.sub(r"(?i)(?:https?|file)://\S+", "[source]", line.strip())
                    if line:
                        report("uv", line[:480])
                code = proc.wait()
                if code:
                    raise RuntimeError(f"uv failed ({code})")
            finally:
                watchdog.cancel()
                if proc.poll() is None:
                    proc.kill()
        return ""
    result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=timeout, creationflags=HIDDEN)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-1500:]
        raise RuntimeError(f"{Path(args[0]).name} failed ({result.returncode}): {detail}")
    return result.stdout.strip()


def uv_pin():
    pin = json.loads(Path(__file__).with_name("runtime-versions.json").read_bytes())["uv"]
    if pin["version"] != UV or not re.fullmatch("[0-9a-f]{64}", pin["exe_sha256"]):
        raise ValueError("Invalid managed uv version or checksum")
    return pin


def managed_uv(data):
    return data / "tools" / f"uv-{UV}" / "uv.exe"


def managed_paths(root: Path, data=None):
    uv = (root / "_runtime/uv.exe", root / ".runtime/uv/uv.exe")
    if data is not None:
        uv += (managed_uv(data),)
    return {
        "python": (root / "_runtime/python.exe", root / "_runtime/Scripts/python.exe",
                   root / f".runtime/python/cpython-{PYTHON}-windows-x86_64-none/python.exe"),
        "uv": uv,
    }


def resolve(root: Path, python: Path | None = None, uv: Path | None = None, *, data=None) -> dict:
    """Resolve each tool independently. A broken managed tool is an error."""
    paths = managed_paths(root, data)
    python, python_source = _select("python", paths["python"], python)
    uv, uv_source = _select("uv", paths["uv"], uv)
    uv_hash = _sha256(uv)
    if (data is not None and uv_source == "managed" and uv == managed_uv(data).resolve()
            and uv_hash != uv_pin()["exe_sha256"]):
        raise ValueError("Managed uv checksum mismatch. Run tools install uv to repair.")
    with tempfile.TemporaryDirectory() as temp:
        if _run([python, "-I", "-S", "-B", "-c", PYTHON_PROBE], temp) != f"cpython {PYTHON} win32 win-amd64":
            raise ValueError(f"Expected CPython {PYTHON} Windows x64: {python}")
        if _run([uv, "--version"], temp).split()[:2] != ["uv", UV]:
            raise ValueError(f"Expected uv {UV}: {uv}")
    return dict(python=str(python), python_source=python_source, python_version=PYTHON,
                python_sha256=_sha256(python), uv=str(uv), uv_source=uv_source,
                uv_version=UV, uv_sha256=uv_hash)


def locked_hashes(lock: Path) -> dict[tuple[str, str], set[str]]:
    """Parse the generated lock into normalized name/version pairs and SHA-256 sets."""
    pins = {}
    names = set()
    tokens = []
    for line in lock.read_text(encoding="utf-8-sig").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        tokens.extend(line.removesuffix("\\").split())
        if line.endswith("\\"):
            continue
        if (len(tokens) < 2 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][A-Za-z0-9.+_-]*", tokens[0])
                or not all(re.fullmatch(r"--hash=sha256:[0-9a-f]{64}", value) for value in tokens[1:])):
            raise ValueError("Offline lock requires exact package versions and SHA-256 hashes only")
        name, version = tokens[0].split("==")
        name = re.sub(r"[-_.]+", "-", name.lower())
        if name in names:
            raise ValueError(f"Duplicate pin in offline lock: {name}")
        names.add(name)
        pins[name, version] = {value.removeprefix("--hash=sha256:") for value in tokens[1:]}
        tokens.clear()
    if tokens or not pins:
        raise ValueError("Empty or incomplete offline lock")
    return pins


def assemble(tools: dict, wheel_dir: Path, lock: Path, destination: Path, *, report=None) -> None:
    """The installer owns the unique staging directory and its cleanup on failure."""
    requirements = locked_hashes(lock)
    # Only the launcher's own recipe may turn the ANTLR source pin into a wheel.
    if ("antlr4-python3-runtime", "4.9.3") in requirements:
        if __package__:
            from . import recipes
        else:
            import recipes
        if lock.read_bytes().replace(b"\r\n", b"\n") == recipes.LOCK.read_bytes().replace(b"\r\n", b"\n"):
            catalog = recipes._catalog(requirements)
            requirements[recipes.ANTLR].add(catalog[recipes.ANTLR]["sha256"])
    if wheel_dir.is_symlink() or wheel_dir.is_junction():
        raise ValueError(f"Linked wheel directory: {wheel_dir}")
    for path in wheel_dir.iterdir():
        info = path.lstat()
        if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not stat.S_ISREG(info.st_mode) or path.suffix != ".whl"):
            raise ValueError(f"Expected a local directory of regular wheels: {path}")
    for name in ("python", "uv"):
        path = Path(tools[name])
        if not path.is_absolute() or _sha256(path) != tools[f"{name}_sha256"]:
            raise ValueError(f"Offline tool changed: {name}")

    destination = destination.absolute()
    destination.mkdir(parents=True)
    interpreter = destination / "Scripts/python.exe"
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        pins = Path(temp) / "requirements.txt"
        # Never pass raw requirements (potentially containing directives) to uv.
        with pins.open("w", encoding="ascii") as stream:
            for (name, version), hashes in requirements.items():
                options = " ".join(f"--hash=sha256:{digest}" for digest in sorted(hashes))
                print(f"{name}=={version} {options}", file=stream)
        uv = [tools["uv"], "--offline", "--no-config", "--no-python-downloads", "--no-cache", "--no-progress"]
        def run(args, timeout=20):
            if report:
                report("uv", "uv " + ("venv" if "venv" in args else "pip " + args[args.index("pip")+1]))
                return _run(args, temp, timeout=timeout, report=report)
            return _run(args, temp, timeout=timeout)

        run([*uv, "venv", "--no-project", "--no-index", "--python", tools["python"], destination])
        # The lock lists the entire closure. Do not follow direct references in
        # wheel metadata. Check dependency completeness separately after install.
        run([*uv, "pip", "install", "--python", interpreter, "--no-index", "--find-links", wheel_dir.resolve().as_uri(),
              "--only-binary", ":all:", "--no-deps", "--require-hashes", "--link-mode", "copy", "-r", pins],
             timeout=1800)
        run([*uv, "pip", "check", "--python", interpreter], timeout=120)
