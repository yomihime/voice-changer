"""Local, content-addressed engine migration. No user data or venv paths are exported."""
from contextlib import ExitStack
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import shutil
import tempfile
import zipfile

if __package__:
    from . import offline, offline_tools, downloads
else:
    import offline
    import offline_tools
    import downloads


def _allowed(name):
    path = Path(name.lower())
    if name == "runtime/Lib/site-packages/certifi/cacert.pem":
        return
    if (set(path.parts) & {".agent-workspace", ".git", "agents.md", "agents.override.md",
                           "model_dir", "recordings", "stored_setting.json", "downloads.json", ".env"}
            or path.suffix in {".wav", ".ogg", ".flac", ".mp3", ".pt", ".onnx", ".safetensors",
                               ".pem", ".key", ".pfx", ".ckpt"}
            or (path.suffix == ".pth" and path.name not in {"distutils-precedence.pth", "pywin32.pth"})
            or name.startswith(("server/pretrain/", "server/upload_dir/", "server/stored_setting."))):
        raise ValueError(f"Not eligible for migration: {name}")


def _stream(reader, writer, record):
    remaining = record["size"]
    digest = sha256()
    while block := reader.read(1024**2):
        remaining -= len(block)
        if remaining < 0:
            raise ValueError("Object size changed")
        digest.update(block)
        writer.write(block)
    if remaining or digest.hexdigest() != record["sha256"]:
        raise ValueError(f"Bundle object checksum mismatch: {record['sha256']}")


def export(data, output):
    """Only read files in the installed engine/runtime manifests, never scan user folders."""
    output = output.absolute()
    if output.exists() or output.suffix.lower() != ".zip":
        raise ValueError("Choose a new .zip file")
    with offline.lock(data), ExitStack() as stack:
        item = offline._state(data)["current"]
        if not item:
            raise ValueError("Install an engine first")
        roots = {"engine": (offline._location(data, item), item["manifest"])}
        binding = item.get("runtime", {})
        if binding:
            offline._environment(data, binding)
            if binding["mode"] == "prebuilt":
                roots["runtime"] = (data / "envs" / binding["id"], binding["digest"])
        entries = {}
        objects = {}
        meta = {}
        for key, (folder, expected) in roots.items():
            source = stack.enter_context(offline._source(folder, installed=True))
            if source.inspect()["sha256"] != expected:
                raise ValueError("Installed manifest changed")
            entries[key] = expected
            meta[key + "/manifest.json"] = source.header
            meta[key + "/files.json"] = source.index
            for name, record in source.files.items():
                _allowed(name)
                objects.setdefault(record["sha256"], (source.payload / name, record))
        # A lightweight update can share a venv without carrying its wheels.
        # Rebuild the engine inventory from the runtime's preserved, pinned set.
        if binding.get("mode") == "wheels" and not source.manifest.get("wheels"):
            folder = data / "envs" / binding["id"]
            raw = offline._read(folder / "wheels.json")
            if not raw or sha256(raw).hexdigest() != binding.get("wheels_sha256"):
                raise ValueError("Missing verified wheels. Install the engine package with bundled wheels first.")
            wheels = offline._json(raw)
            if not wheels or not all(name.startswith("wheels/") for name in wheels):
                raise ValueError("Invalid wheel inventory")
            index = json.dumps({**source.files, **wheels}, sort_keys=True).encode()
            manifest = dict(source.manifest, wheels=True, files_sha256=sha256(index).hexdigest())
            offline._index(index, manifest)
            header = json.dumps(manifest, sort_keys=True).encode()
            entries["engine"] = sha256(header).hexdigest()
            meta["engine/manifest.json"] = header
            meta["engine/files.json"] = index
            offline._plain(folder / "wheels")
            for name, record in wheels.items():
                objects.setdefault(record["sha256"], (folder / name, record))
        if any(output.is_relative_to(path) for path, _ in roots.values()):
            raise ValueError("Export outside the installed packages")
        uv = None
        if binding.get("mode") == "wheels":
            pin = offline_tools.uv_pin()
            path = data / "cache/downloads" / pin["sha256"]
            downloads._check_path(data, path)
            if downloads._valid(path, pin["sha256"], pin["size"]):
                uv = dict(size=pin["size"], sha256=pin["sha256"])
                objects[pin["sha256"]] = (path, uv)
        manifest = json.loads(meta["engine/manifest.json"])
        lock = dict(format=1, engine=manifest["engine"], version=manifest["version"],
                    platform=manifest["platform"], profile=manifest["profile"], packages=entries, uv=uv)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent) as directory:
            partial = Path(directory) / "transfer.zip"
            with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                archive.writestr("bundle.lock", json.dumps(lock, sort_keys=True))
                for key, content in meta.items():
                    archive.writestr(key, content)
                for digest, (path, record) in sorted(objects.items()):
                    offline._plain(path)
                    with path.open("rb") as reader, archive.open("objects/" + digest, "w", force_zip64=True) as writer:
                        _stream(reader, writer, record)
            with partial.open("rb") as stream:
                checksum = file_digest(stream, "sha256").hexdigest()
            if os.name == "nt":
                partial.rename(output)
            else:
                os.link(partial, output)
        return dict(lock, objects=len(objects), path=str(output), sha256=checksum, size=output.stat().st_size)


def _read(archive, name, limit):
    if archive.getinfo(name).file_size > limit:
        raise ValueError(f"Oversized {name}")
    return archive.read(name)


def _inspect(archive):
    names = set(archive.namelist())
    if len(names) != len(archive.infolist()):
        raise ValueError("Duplicate bundle member")
    lock = offline._json(_read(archive, "bundle.lock", 16384))
    packages = lock.get("packages")
    if (lock.keys() != {"format", "packages", "uv", "engine", "platform", "profile", "version"}
            or lock["format"] != 1 or not isinstance(packages, dict)
            or set(packages) not in ({"engine"}, {"engine", "runtime"})):
        raise ValueError("Invalid migration lock")
    expected = {"bundle.lock"}
    plan = {}
    total = 0
    for key in ("engine", "runtime"):
        if key not in packages:
            continue
        header = _read(archive, key + "/manifest.json", 16384)
        index = _read(archive, key + "/files.json", 32 * 1024**2)
        expected.update({key + "/manifest.json", key + "/files.json"})
        if sha256(header).hexdigest() != packages[key]:
            raise ValueError("Migration manifest mismatch")
        manifest = offline._manifest(header)
        if key == "engine":
            if manifest.get("kind") == "runtime" or any(manifest[k] != lock[k] for k in ("engine", "version", "platform", "profile")):
                raise ValueError("Unexpected migration engine")
            engine = manifest
        elif manifest.get("kind") != "runtime" or manifest["runtime"] != engine.get("runtime"):
            raise ValueError("Incompatible migration runtime")
        files, size = offline._index(index, manifest)
        total += size
        for name, record in files.items():
            _allowed(name)
            obj = "objects/" + record["sha256"]
            if archive.getinfo(obj).file_size != record["size"]:
                raise ValueError(f"Wrong size: {name}")
            expected.add(obj)
        plan[key] = (header, index, files)
    if engine.get("kind") == "engine" and not engine["wheels"] and "runtime" not in plan:
        raise ValueError("Bundle lacks runtime")
    if lock["uv"] is not None:
        pin = offline_tools.uv_pin()
        if lock["uv"] != dict(size=pin["size"], sha256=pin["sha256"]) or not engine.get("wheels"):
            raise ValueError("Untrusted uv object")
        expected.add("objects/" + pin["sha256"])
    if names != expected:
        raise ValueError("Missing or unexpected migration members")
    return lock, plan, total


def restore(data, package, probe, *, root=offline.ROOT, digest=None):
    """Verify every object before passing a local package to the normal activation transaction."""
    data.mkdir(parents=True, exist_ok=True)
    offline._plain(package)
    with package.open("rb") as stream, zipfile.ZipFile(stream) as archive, \
            tempfile.TemporaryDirectory(dir=data, prefix="migration-") as tmp:
        if digest:
            stream.seek(0)
            if file_digest(stream, "sha256").hexdigest() != digest.lower():
                raise ValueError("Bundle SHA-256 mismatch")
        lock, plan, total = _inspect(archive)
        if shutil.disk_usage(data).free < 2 * total:
            raise OSError("Insufficient disk space for migration")
        stage = Path(tmp)
        for key, (header, index, files) in plan.items():
            folder = stage / key
            folder.mkdir()
            (folder / "manifest.json").write_bytes(header)
            (folder / "files.json").write_bytes(index)
            for name, record in files.items():
                target = folder / "payload" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open("objects/" + record["sha256"]) as reader, target.open("xb") as writer:
                    _stream(reader, writer, record)
        if lock["uv"]:
            uv = stage / "uv.zip"
            with archive.open("objects/" + lock["uv"]["sha256"]) as reader, uv.open("xb") as writer:
                _stream(reader, writer, lock["uv"])
            downloads.install_uv(root, data, archive=uv)
        selection = offline.plan(data, stage / "engine", root=root,
                                 runtime=stage / "runtime" if "runtime" in plan else None)
        return offline.apply(data, selection, probe)
