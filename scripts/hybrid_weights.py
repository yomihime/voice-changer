"""Optional Hybrid front ends. No downloads on discovery, selection or generation."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

if __package__:
    from . import hybrid_profiles, offline
else:
    import hybrid_profiles
    import offline

CATALOG = Path(__file__).with_name("runtime-versions.json")
HEADER = struct.Struct("<8s16s32sQ32s")


def _plugin(data, *, verify=False):
    if offline.status(data)["engine_id"] == "rvc-hybrid":
        plugin = offline.active(data, verify=verify)
        if plugin and hybrid_profiles.supports_front_bank(plugin):
            return plugin
    return None


def _asset(item):
    # Compact files are not distributed with the app. Only a complete release
    # pin in the Server's catalog can enable the optional online path.
    if not item.get("url") or not item.get("sha256"):
        return None
    if __package__:
        from .downloads import Artifact
    else:
        from downloads import Artifact
    urls = (item["url"], *item.get("mirrors", ()))
    if any(not url.startswith("https://") for url in urls):
        raise ValueError("Expected HTTPS for a Hybrid weight source")
    return Artifact(item["size"], item["sha256"], urls)


def _present(path, item, source_hash):
    try:
        if offline._plain(path).st_size != item["size"] or not path.is_file():
            return False
        with path.open("rb") as fp:
            magic, tag, base, length, _ = HEADER.unpack(fp.read(HEADER.size))
        return (magic == b"VCFRONT1" and tag == item["tag"].encode().ljust(16, b"\0")
                and base.hex() == source_hash and length + HEADER.size == item["size"])
    except (OSError, ValueError, struct.error):
        return False


def _describe(root, name, item, original):
    path = root / name
    source = root / item["base"]
    installed = _present(path, item, original["sha256"])
    available = (source.is_file() and not source.is_symlink()
                 and source.stat().st_size == original["size"])
    return dict(item, name=name, path=str(path), installed=installed, invalid=not installed and path.exists(),
                can_generate=available, needs_base=not available and item.get("requires_base", False),
                downloadable=_asset(item) is not None)


def inventory(data):
    if _plugin(data) is None:
        return []
    registry = json.loads(CATALOG.read_bytes())
    return [_describe(data / "resources/pretrain", name, item, registry["vcc_resources"][item["base"]])
            for name, item in registry["hybrid_weights"].items()]


def plan(data, name):
    found = next((p for p in inventory(data) if p["name"] == name), None)
    if not found:
        raise ValueError("Optional weights require a compatible active Hybrid engine")
    if found["invalid"]:
        raise ValueError("Existing weight differs. Move it aside before installing a replacement.")
    return found


def _convert(plugin, output, tag, source_dir, progress):
    """Run NumPy only inside the verified worker environment, with no user data or audio."""
    converter = plugin / "hybrid/front_convert.py"
    cmd = [str(offline.worker_python(plugin)), "-IBu", str(converter), tag, str(output)]
    if source_dir:
        cmd += ["--pretrain", str(source_dir)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    progress.check()
    # A file avoids blocking on a pipe during sparse progress and permits prompt cancellation.
    log = output.with_name("progress.txt")
    deadline = time.monotonic() + 3600
    with log.open("wb") as stream, subprocess.Popen(
            cmd, cwd=output.parent, creationflags=flags, stdin=subprocess.DEVNULL,
            stdout=stream, stderr=subprocess.STDOUT) as process:
        try:
            while process.poll() is None:
                progress.check()
                if time.monotonic() > deadline:
                    raise RuntimeError("Hybrid weight preparation timed out")
                try:
                    process.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    if source_dir:
                        lines = log.read_bytes().splitlines()
                        if lines and lines[-1].isdigit():
                            progress.progress = (min(99, int(lines[-1])), 100)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        reason = "Check the original weight and free memory" if source_dir else "Not a valid Hybrid compact weight"
        raise ValueError(f"{output.name}: {reason}")


def install(data, name, *, generate=False, archive=None, online=False, network=None, transfer=None):
    if __package__:
        from . import downloads
    else:
        import downloads
    if sum((generate, online, archive is not None)) != 1:
        raise ValueError("Choose --generate, --archive or --online")
    progress = transfer or downloads.Transfer()
    with offline.lock(data):
        progress.check()
        item = plan(data, name)
        target = Path(item["path"])
        downloads._check_path(data, target)
        if item["installed"]:
            return dict(item, source="installed")
        if item["needs_base"] or (generate and not item["can_generate"]):
            raise ValueError(f"Install {item['base']} first")
        asset = _asset(item)
        if online and asset is None:
            raise ValueError("No direct source for this weight. Use --generate or --archive.")
        progress.event("prepare", name)
        plugin = _plugin(data, verify=True)
        if not plugin:
            raise ValueError("Hybrid weight tools unavailable")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            output = Path(folder) / name
            if generate:
                downloads._check_path(data, target.parent / item["base"])
                progress.progress = (0, 100)
                progress.event("generate", name)
                source = "generated"
                _convert(plugin, output, item["tag"], target.parent, progress)
            else:
                path, source = archive, "archive"
                if online:
                    path, source = downloads.acquire(data, asset, online=True, network=network, transfer=progress)
                if offline._plain(path).st_size != item["size"] or not path.is_file():
                    raise ValueError("Wrong Hybrid weight file size")
                shutil.copyfile(path, output)
                progress.event("verify", name)
                _convert(plugin, output, item["tag"], None, progress)
            if offline._plain(output).st_size != item["size"]:
                raise ValueError("Incorrect generated weight size")
            progress.check()
            downloads._check_path(data, target)
            if os.name == "nt":
                output.rename(target)
            else:
                os.link(output, target)
        progress.progress = (100, 100)
        progress.event("verified", name)
        return dict(item, installed=True, source=source)
