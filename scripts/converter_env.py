"""Opt-in CPU export environment. Never install torch into the Host or Worker."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

if __package__:
    from . import downloads, offline, offline_tools, recipes
else:
    import downloads
    import offline
    import offline_tools
    import recipes


CATALOG = Path(__file__).with_name("windows-converter-wheels.json")


def _folder(data):
    # BOM/CRLF changes in a checkout must not invalidate a working environment.
    key = sha256(CATALOG.read_text(encoding="utf-8-sig").encode()).hexdigest()[:16]
    return data / "tools" / ("converter-" + key)


def interpreter(data):
    if not CATALOG.is_file():
        return None
    folder = _folder(data)
    exe = folder / "Scripts/python.exe"
    downloads._check_path(data, exe)
    if (folder / "ready").is_file() and exe.is_file():
        return exe.resolve()
    return None


def install(data, network, *, online=False, transfer=None):
    transfer = transfer or downloads.Transfer()
    with offline.lock(data):
        folder = _folder(data)
        if interpreter(data):
            return {"installed": True, "reused": True}
        if folder.exists():
            raise ValueError("Incomplete converter environment: " + str(folder))
        tools = offline_tools.resolve(offline.ROOT, data=data)
        rows = json.loads(CATALOG.read_bytes())
        progress = recipes._Progress(transfer, sum(r["size"] for r in rows if not recipes._cached(data, r)))
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
            stage = Path(temp)
            wheels = stage / "wheels"
            wheels.mkdir()
            pins = []
            for row in rows:
                transfer.check()
                name, version = recipes._pin(row["filename"])
                index = downloads.wheel_index(network, name, version)
                asset = downloads.Artifact(row["size"], row["sha256"], (index,), row["filename"])
                transfer.event("wheel", row["filename"])
                source, _ = downloads.acquire(data, asset, network=network, online=online,
                                               transfer=progress.file(dict(row, name=name, version=version)))
                shutil.copyfile(source, wheels / row["filename"])
                pins.append(f"{name}=={version} --hash=sha256:{asset.digest}")
            lock = stage / "converter.lock"
            lock.write_text("\n".join(pins) + "\n", encoding="ascii")
            transfer.check()
            env = stage / "env"
            offline_tools.assemble(tools, wheels, lock, env, report=transfer.event)
            transfer.event("verify", "PyTorch CPU + ONNX")
            offline_tools._run([env / "Scripts/python.exe", "-I", "-B", "-c",
                                "import torch, onnx, numpy; assert torch.version.cuda is None"], stage, timeout=90)
            transfer.check()
            (env / "ready").write_text("1", encoding="ascii")
            env.rename(folder)
        return {"installed": True, "reused": False}
