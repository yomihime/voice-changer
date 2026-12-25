"""Windows CUDA recipe for explicitly requested, local-only engine assembly.

The launcher chooses every index, filename and digest. The engine contributes
code and a matching dependency lock, never build instructions or URLs.
"""
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock, Event
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import zipfile

from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import parse_wheel_filename

if __package__:
    from . import download_sources, downloads, offline, offline_tools
else:
    import download_sources
    import downloads
    import offline
    import offline_tools


LOCK = offline.ROOT / offline.LOCK_FILE
CATALOG = Path(__file__).with_name("windows-cuda-wheels.json")
HYBRID_CATALOG = Path(__file__).with_name("windows-hybrid-wheels.json")
# Direct native bindings and runtime from PyPI. Neither metadata sdist is needed.
RTX_WHEELS = (
    dict(filename="tensorrt_rtx_cu13_bindings-1.8.2.18-cp312-none-win_amd64.whl", size=825452,
         sha256="0281834a3f26b9b66ed205468c8a70a0c1c1cb6baa09966208f3dbd6e117133c"),
    dict(filename="tensorrt_rtx_cu13_libs-1.8.2.18-py3-none-win_amd64.whl", size=85428647,
         sha256="a098f3b91b182c9b8871d2d1e3f5ca4fb54f886234fa0501126df8958a3108c3"),
)
TAGS = set(cpython_tags((3, 12), ["cp312"], ["win_amd64"]))
TAGS.update(compatible_tags((3, 12), "cp312", ["win_amd64"]))
ANTLR = ("antlr4-python3-runtime", "4.9.3")
ANTLR_SOURCE = {
    "filename": "antlr4-python3-runtime-4.9.3.tar.gz", "size": 117034,
    "sha256": "f224469b4168294902bb1efa80a8bf7855f24c99aef99cbefc1bcd3cce77881b",
}


def _antlr_wheel(source):
    """Only the pure Python 4.9.3 runtime. No setup.py, CLI scripts or extraction."""
    info = "antlr4_python3_runtime-4.9.3.dist-info/"
    files = {}
    prefix = ANTLR_SOURCE["filename"].removesuffix(".tar.gz") + "/"
    with tarfile.open(source, "r:gz") as archive:
        for item in archive:
            if not item.isfile() or not item.name.startswith(prefix):
                continue
            name = item.name[len(prefix):]
            if name == "PKG-INFO":
                name = info + "METADATA"
            elif re.fullmatch(r"src/antlr4/(?:(?:atn|dfa|error|tree|xpath)/)?[a-zA-Z0-9_]+\.py", name):
                name = name[4:]
            else:
                continue
            if name in files or len(files) >= 57 or not 0 <= item.size <= 256 * 1024:
                raise ValueError("Unexpected ANTLR source contents")
            with archive.extractfile(item) as stream:
                files[name] = stream.read()
    if len(files) != 57 or info + "METADATA" not in files:
        raise ValueError("Incomplete ANTLR runtime")
    files[info + "WHEEL"] = b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    files[info + "top_level.txt"] = b"antlr4\n"
    output = BytesIO()
    records = []
    with zipfile.ZipFile(output, "w") as wheel:
        for name, body in sorted(files.items()):
            digest = urlsafe_b64encode(sha256(body).digest()).rstrip(b"=").decode("ascii")
            records.append(f"{name},sha256={digest},{len(body)}\n")
        records.append(f"{info}RECORD,,\n")
        files[info + "RECORD"] = "".join(records).encode("ascii")
        for name, body in sorted(files.items()):
            # Fixed fields and ZIP_STORED keep the pinned digest platform-independent.
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            wheel.writestr(entry, body)
    return output.getvalue()


def _pin(filename):
    if not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", filename):
        raise ValueError("Invalid wheel filename")
    name, version, _, tags = parse_wheel_filename(filename)
    if not TAGS.intersection(tags):
        raise ValueError(f"Expected CPython 3.12 Windows x64 wheel: {filename}")
    return name, str(version)


def _recipe(manifest, variant=None):
    name = offline.lock_file(manifest["engine"])
    if manifest["engine"] == "rvc-hybrid":
        if variant in offline.HYBRID_CUDA_VARIANTS:
            bundled = HYBRID_CATALOG.with_name("windows-hybrid-cuda.lock")
            return name, bundled if bundled.is_file() else offline.ROOT / offline.HYBRID_CUDA_LOCK, HYBRID_CATALOG
        return name, offline.ROOT / name, HYBRID_CATALOG
    return name, LOCK, CATALOG


def _catalog(pins, catalog=None, *, excluded=None, subset=False):
    result = {}
    for row in json.loads((catalog or CATALOG).read_bytes()):
        if row.keys() != {"filename", "size", "sha256"}:
            raise ValueError("Unexpected wheel recipe fields")
        pin = _pin(row["filename"])
        if subset and pin not in pins:
            continue
        # The Hybrid catalog contains both mutually exclusive ONNX Runtime builds.
        if catalog == HYBRID_CATALOG and pin[0] in ("onnxruntime", "onnxruntime-gpu") and pin not in pins:
            if excluded is not None:
                excluded.add(pin)
            continue
        digest = ANTLR_SOURCE["sha256"] if pin == ANTLR else row["sha256"]
        if pin in result or digest not in pins.get(pin, ()):
            raise ValueError(f"Recipe differs from dependency lock: {row['filename']}")
        downloads.Artifact(row["size"], row["sha256"], ())
        result[pin] = row
    if result.keys() != pins.keys():
        raise ValueError("Incomplete Windows wheel recipe")
    return result


def _check_wheel(path, pin):
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            items = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/WHEEL", n)]
            if len(items) == 1:
                prefix = items[0].removesuffix("WHEEL")
                stem = prefix.removesuffix(".dist-info/")
                if (_pin(stem + "-py3-none-any.whl") == pin
                        and {prefix + "METADATA", prefix + "RECORD"} <= names):
                    return
    except zipfile.BadZipFile as exc:
        raise ValueError("Not a wheel archive") from exc
    raise ValueError(f"Expected wheel metadata for {pin[0]}=={pin[1]}")


def _local_wheels(wheel_dir, pins, transfer, *, excluded=()):
    if wheel_dir is None:
        return {}
    root = wheel_dir.absolute()
    if root.resolve() != root or not root.is_dir():
        raise ValueError("Expected an unlinked wheel directory")
    local = {}
    for path in root.glob("*.whl"):
        transfer.check()
        pin = _pin(path.name)
        if pin in excluded:
            continue
        if pin not in pins or pin in local:
            raise ValueError(f"Unexpected or duplicate wheel: {path.name}")
        info = offline._plain(path)
        digest = offline_tools._sha256(path)
        if digest not in pins[pin]:
            raise ValueError(f"Untrusted wheel: {path.name}. Supply a trusted --wheel-lock.")
        _check_wheel(path, pin)
        local[pin] = dict(filename=path.name, size=info.st_size, sha256=digest, archive=str(path))
    return local


def _cached(data, row):
    item = downloads.Artifact(row["size"], row["sha256"], ())
    path = item.cache_path(data)
    downloads._check_path(data, path)
    return downloads._valid(path, item.digest, item.size)


def _selection(manifest, variant):
    _, trusted_lock, catalog = _recipe(manifest, variant)
    variants = manifest["engine"] == "rvc-hybrid" and offline.hybrid_variants(manifest["version"])
    pins = offline_tools.locked_hashes(trusted_lock)
    excluded = set()
    registered = _catalog(pins, catalog, excluded=excluded if variants else None)
    if variants:
        runtimes = offline.HYBRID_RUNTIMES[variant]
        for wheel in RTX_WHEELS:
            pin = _pin(wheel["filename"])
            if variant in offline.HYBRID_RTX_VARIANTS or variant == "rtx-only":
                pins[pin] = {wheel["sha256"]}
                registered[pin] = wheel
            else:
                excluded.add(pin)
        bundled = HYBRID_CATALOG.with_name("windows-hybrid-torch.lock")
        if "torch-cuda" in variants:
            extra = offline_tools.locked_hashes(bundled if bundled.is_file() else offline.ROOT / offline.HYBRID_TORCH_LOCK)
            if "torch" in runtimes:
                # The CUDA catalog already pins these exact Windows wheels.
                registered.update(_catalog(extra, CATALOG, subset=True))
                pins.update(extra)
            else:
                excluded.update(extra)
        omit = set()
        if "ort" not in runtimes:
            omit.update(("onnxruntime", "onnxruntime-gpu", "flatbuffers"))
        if "ov" not in runtimes:
            omit.update(("openvino", "openvino-telemetry"))
        # A local wheelhouse can contain the complete set for several variants.
        for pin in [pin for pin in pins if pin[0] in omit]:
            excluded.add(pin)
            del pins[pin], registered[pin]
    if ANTLR in registered:
        pins[ANTLR].add(registered[ANTLR]["sha256"])
    return pins, registered, excluded


def choices(engine, version):
    """The UI can only select combinations backed by the launcher's own locks."""
    variants = offline.hybrid_variants(version) if engine == "rvc-hybrid" else ()
    groups = {}
    for variant in variants or ("fixed",):
        _, rows, _ = _selection(dict(engine=engine, version=version), variant)
        for (name, release), wheel in rows.items():
            entry = groups.setdefault(name, dict(name=name, version=release, size=wheel["size"], variants=[]))
            entry["variants"].append(variant)
    return list(groups.values())


def _recommend_hybrid():
    """Preselect only. Manual choices also work on a separate staging machine."""
    if os.name != "nt":
        return "ov-only"
    import ctypes
    try:
        driver = ctypes.WinDLL("nvcuda.dll", winmode=0x800)
        version, count = ctypes.c_int(), ctypes.c_int()
        if (not driver.cuInit(0) and not driver.cuDriverGetVersion(ctypes.byref(version))
                and version.value >= 13000 and not driver.cuDeviceGetCount(ctypes.byref(count))
                and count.value > 0):
            device, major, tcc = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            name = ctypes.create_string_buffer(256)
            for ordinal in range(count.value):
                if (not driver.cuDeviceGet(ctypes.byref(device), ordinal)
                        and not driver.cuDeviceGetName(name, len(name), device)
                        and b"RTX" in name.value.upper().split()
                        and not driver.cuDeviceGetAttribute(ctypes.byref(major), 75, device)
                        and major.value >= 8
                        and not driver.cuDeviceGetAttribute(ctypes.byref(tcc), 35, device) and not tcc.value):
                    return "torch-rtx-cuda"
            return "torch-cuda"
    except (OSError, AttributeError):
        pass
    return "ov-only"


def _prepare(data, source, network, transfer, wheel_dir, wheel_lock, variant, *, reuse=None):
    transfer.check()
    manifest = source.manifest
    if not source.archive or manifest.get("kind") != "engine" or manifest["wheels"]:
        raise ValueError("Select an engine ZIP without bundled wheels")
    package = source.inspect()
    name, trusted_lock, _ = _recipe(manifest)
    raw = source.metadata("payload/" + name, 4 * 1024**2)
    if (sha256(raw).hexdigest() != manifest["runtime"]["lock_sha256"]
            or raw.replace(b"\r\n", b"\n") != trusted_lock.read_bytes().replace(b"\r\n", b"\n")):
        raise ValueError("Engine lock differs from the launcher recipe")
    variants = offline.hybrid_variants(manifest["version"]) if manifest["engine"] == "rvc-hybrid" else ()
    if variant is not None and variant not in variants:
        raise ValueError("Select a supported variant of a Hybrid 1.3.0 or newer lightweight engine")
    if variants:
        if variant is None:
            variant = _recommend_hybrid() if "torch-cuda" in variants else "cpu"
            if variant == "torch-rtx-cuda" and "rtx-only" in variants:
                variant = "rtx-only"
        if variant not in variants:
            variant = offline.HYBRID_RTX_VARIANTS.get(variant, variant)
    pins, registered, excluded = _selection(manifest, variant)
    # A lock supplied explicitly by the operator only authorizes additional local files.
    if wheel_lock is not None:
        offline._plain(wheel_lock)
        supplied = offline_tools.locked_hashes(wheel_lock)
        if not supplied.keys() <= pins.keys():
            raise ValueError("Local wheel lock changes a package name or version")
        for pin, hashes in supplied.items():
            if pin == ANTLR and ANTLR_SOURCE["sha256"] in hashes:
                hashes.add(registered[pin]["sha256"])
            pins[pin] = hashes
    local = _local_wheels(wheel_dir, pins, transfer, excluded=excluded)
    rows, missing = [], []
    roots = _wheel_roots(data)
    reused_bytes = 0
    for pin, known in registered.items():
        transfer.check()
        name, version = pin
        wheel = local.get(pin, known)
        required = pin not in local and wheel["sha256"] not in pins[pin]
        if required:
            missing.append(f"{name}=={version}")
        source_file = ANTLR_SOURCE if pin == ANTLR and pin not in local else wheel
        cached = _cached(data, wheel)
        if not cached and not required and pin not in local:
            existing = _installed_wheel(roots, wheel)
            if existing is not None:
                cached = True
                reused_bytes += wheel["size"]
                if reuse is not None:
                    reuse[wheel["filename"]] = existing
        source_cached = cached or (wheel is not source_file and _cached(data, source_file))
        url = "" if pin in local or required else downloads.wheel_index(network, name, version)
        rows.append(dict(wheel, name=name, version=version, url=url, cached=cached,
                         source_file=source_file["filename"], source_sha256=source_file["sha256"],
                         source_size=source_file["size"], source_cached=source_cached,
                         download_bytes=0 if source_cached or not url else source_file["size"]))
    key = sha256((package["sha256"] + "".join(row["filename"] + row["sha256"] for row in rows)).encode()).hexdigest()
    output = data / "cache/recipes" / (key + ".zip")
    downloads._check_path(data, output)
    return dict(engine=manifest["engine"], version=manifest["version"], package=package["path"],
                sha256=package["sha256"], output=str(output), count=len(rows), wheels=rows,
                cached=sum(row["cached"] for row in rows), downloaded=0, reused_wheel_bytes=reused_bytes,
                download_bytes=sum(row["download_bytes"] for row in rows),
                unresolved=missing, local_required=missing, ready=not missing,
                mode=network.mode, source_id=network.pypi,
                **(dict(variant=variant, hybrid_variants=list(variants)) if variants else {}))


def _wheel_roots(data):
    """Use registered environments and full engine packages, never an arbitrary venv."""
    state = offline._state(data)
    roots = [folder / "wheels" for folder, _ in offline._wheel_environments(data, state)]
    for item in offline._installations(state):
        try:
            roots.append(offline._location(data, item) / "p/wheels")
        except (OSError, ValueError):
            continue
    return roots


def _installed_wheel(roots, wheel):
    for root in roots:
        try:
            if not offline._plain(root, optional=True):
                continue
            path = root / wheel["filename"]
            if downloads._valid(path, wheel["sha256"], wheel["size"]):
                return path
        except (OSError, ValueError):
            continue
    return None


def installed_dependencies(data, engine, expected, *, prepare=None, report=None):
    """Inspect the installed release, even when it is not the active engine."""
    with offline.lock(data):
        state = offline._state(data)
        item = offline._records(state).get(engine, {}).get("current")
        if not item or item["sha256"] != expected:
            raise ValueError("Installed engine changed. Refresh Components.")
        folder = offline._location(data, item)
        with offline._source(folder, installed=True) as source:
            info = source.inspect()
            manifest = source.manifest
            if (info["sha256"] != item["manifest"] or manifest["engine"] != engine
                    or manifest["version"] != item["version"]):
                raise ValueError("Installed engine identity mismatch")
            if manifest.get("kind") != "engine":
                return dict(bundled=True)
            if engine == "rvc-hybrid" and manifest["profile"] != item.get("profile"):
                raise ValueError("Installed profile mismatch")
            profile = manifest["profile"] if engine == "rvc-hybrid" else "fixed"
            variants = offline.hybrid_variants(item["version"]) if engine == "rvc-hybrid" else ()
            if not variants:
                profile = "fixed"
            name, base_lock, _ = _recipe(manifest)
            lock_path = source.payload / name
            raw = lock_path.read_bytes()
            if (sha256(raw).hexdigest() != manifest["runtime"]["lock_sha256"]
                    or item.get("runtime", {}).get("spec") != manifest["runtime"]):
                raise ValueError("Installed dependency lock changed")
            pins, registered, _ = _selection(manifest, profile)
            installed = offline_tools.locked_hashes(lock_path)
            # A locally pinned wheel or a different release must not silently
            # migrate to the current launcher's recipe.
            if installed.keys() != pins.keys() or any(
                    not hashes <= pins[key] or
                    (registered[key]["sha256"] not in hashes and key != ANTLR)
                    for key, hashes in installed.items()):
                return dict(bundled=True)
            if prepare is None:
                return dict(engine=engine, version=item["version"], variant=profile,
                            packages=choices(engine, item["version"]))
            if prepare not in (variants or ("fixed",)):
                raise ValueError("Unsupported dependency selection")
            if prepare == profile:
                try:
                    if report:
                        report("verify", f"{engine} {item['version']}")
                    offline._environment(data, item["runtime"], verify=True, report=report)
                except (FileNotFoundError, ValueError):
                    pass  # A fresh candidate can repair a damaged environment.
                else:
                    return dict(complete=True)
            # Preserve the exact installed worker. Rebuild its lightweight form
            # from indexed code only, never from a ZIP matching just the version.
            lock = base_lock.read_bytes()
            files = {k: v for k, v in source.files.items() if not k.startswith("wheels/")}
            files[name] = dict(size=len(lock), sha256=sha256(lock).hexdigest())
            index = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
            header = dict(manifest, wheels=False, files_sha256=sha256(index).hexdigest(),
                          runtime=dict(manifest["runtime"], lock_sha256=files[name]["sha256"]))
            if engine == "rvc-hybrid":
                header["profile"] = "cpu"
            offline._index(index, header)
            directory = data / "cache/recipes"
            downloads._check_path(data, directory)
            directory.mkdir(parents=True, exist_ok=True)
            transfer = downloads.Transfer()
            with tempfile.TemporaryDirectory(dir=directory) as staging:
                tmp = Path(staging) / "source.zip"
                with zipfile.ZipFile(tmp, "x") as archive:
                    for key, record in files.items():
                        if key != name:
                            with (source.payload / key).open("rb") as reader:
                                _copy(archive, key, reader, record, transfer)
                    for key, body in (("payload/" + name, lock), (offline.INDEX, index),
                                      (offline.MANIFEST, json.dumps(header, sort_keys=True).encode())):
                        archive.writestr(zipfile.ZipInfo(key), body)
                digest = offline_tools._sha256(tmp)
                package = directory / (digest + ".zip")
                downloads._check_path(data, package)
                if not downloads._valid(package, digest):
                    tmp.replace(package)
            # The normal plan/fetch path reads retained wheels directly.
            return dict(package=str(package), sha256=digest)


def plan(data, package, *, wheel_dir=None, wheel_lock=None, online=False, network=None, transfer=None, variant=None):
    """Always local and read-only. Even online plans use the launcher's fixed catalog."""
    with offline._source(package.absolute()) as source:
        return _prepare(data, source, network or download_sources.load(data),
                        transfer or downloads.Transfer(), wheel_dir, wheel_lock, variant)


class _Progress:
    """Each download owns one counter, including retries and range restarts."""
    def __init__(self, transfer, total):
        self.transfer, self.total = transfer, total
        self.lock, self.stop = Lock(), Event()
        self.active = {}
        self.offset = 0
        transfer.progress = (0, total)

    def file(self, row):
        parent = self

        class Counter:
            progress_bytes = 0
            event = staticmethod(parent.transfer.event)

            def check(self):
                parent.transfer.check()
                if parent.stop.is_set():
                    raise downloads.Cancelled("Another dependency failed")

            @property
            def progress(self):
                return self.progress_bytes, parent.total

            @progress.setter
            def progress(self, value):
                with parent.lock:
                    parent.offset += value[0] - self.progress_bytes
                    self.progress_bytes = value[0]
                    parent.transfer.progress = (parent.offset, parent.total)
                    key = row["name"]
                    if value[0] < value[1]:
                        parent.active[key] = f'{key} {row["version"]}'
                    else:
                        parent.active.pop(key, None)
                    parent.transfer.active = "  ·  ".join(parent.active.values())
        return Counter()


def _acquire(data, row, online, network, progress):
    wheel = downloads.Artifact(row["size"], row["sha256"], ())
    if row["cached"]:
        return wheel.cache_path(data), "cache"
    artifact = downloads.Artifact(row["source_size"], row["source_sha256"],
                                  (row["url"],) if row["url"] else (), row["source_file"])
    result, origin = downloads.acquire(data, artifact, online=online and bool(row["download_bytes"]),
                                       archive=Path(row["archive"]) if "archive" in row else None,
                                       network=network, transfer=progress)
    if artifact.digest != wheel.digest:
        progress.check()
        body = _antlr_wheel(result)
        result = wheel.cache_path(data)
        downloads._publish(result, (body,), wheel.digest, wheel.size)
    return result, origin


def _metadata(source, wheels, variant=None):
    # Keep the release lock identity for lightweight updates and the other engine.
    # A local override has a different trust root and must use a separate runtime.
    name, trusted_lock, catalog = _recipe(source.manifest, variant)
    trusted = _catalog(offline_tools.locked_hashes(trusted_lock), catalog)
    if variant not in offline.HYBRID_TORCH_VARIANTS and len(wheels) == len(trusted) and all(
            row["sha256"] == trusted[row["name"], row["version"]]["sha256"] for row in wheels):
        lock = trusted_lock.read_bytes() if variant == "cuda" else source.metadata("payload/" + name, 4 * 1024**2)
    else:
        lock = "".join(f"{row['name']}=={row['version']} --hash=sha256:{row['sha256']}\n"
                       for row in wheels).encode("ascii")
    files = dict(source.files)
    digest = sha256(lock).hexdigest()
    files[name] = dict(size=len(lock), sha256=digest)
    for row in wheels:
        files["wheels/" + row["filename"]] = dict(size=row["size"], sha256=row["sha256"])
    index = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    manifest = dict(source.manifest, wheels=True, files_sha256=sha256(index).hexdigest(),
                    profile=variant or source.manifest["profile"],
                    runtime=dict(source.manifest["runtime"], lock_sha256=digest))
    offline._index(index, manifest)
    return lock, index, manifest


def _copy(bundle, name, stream, expected, transfer):
    digest = sha256()
    total = 0
    with bundle.open("payload/" + name, "w", force_zip64=expected["size"] >= 2**30) as writer:
        while block := stream.read(1024 * 1024):
            transfer.check()
            total += writer.write(block)
            digest.update(block)
    if total != expected["size"] or digest.hexdigest() != expected["sha256"]:
        raise ValueError(f"Assembly checksum mismatch: {name}")


def _assemble(output, source, wheels, paths, transfer, metadata):
    lock, index, manifest = metadata
    lock_name = offline.lock_file(manifest["engine"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        partial = Path(folder) / "engine.zip"
        with zipfile.ZipFile(partial, "x") as bundle:
            for name, record in source.files.items():
                if name != lock_name:
                    with source.archive.open("payload/" + name) as reader:
                        _copy(bundle, name, reader, record, transfer)
            for row, path in zip(wheels, paths, strict=True):
                with path.open("rb") as reader:
                    _copy(bundle, "wheels/" + row["filename"], reader, row, transfer)
            bundle.writestr("payload/" + lock_name, lock)
            bundle.writestr(offline.INDEX, index)
            bundle.writestr(offline.MANIFEST, json.dumps(manifest, sort_keys=True))
        transfer.check()
        if os.name == "nt":
            partial.rename(output)
        else:
            os.link(partial, output)


def _confirmed(plan, actual):
    # A saved plan may never introduce an artifact or permit a larger download.
    if not isinstance(plan, dict) or not isinstance(plan.get("wheels"), list):
        return False
    if any(plan.get(key) != actual[key] for key in ("package", "sha256", "source_id", "mode", "count", "ready")):
        return False
    if plan.get("variant") != actual.get("variant") or len(plan["wheels"]) != actual["count"]:
        return False
    for before, row in zip(plan["wheels"], actual["wheels"]):
        if not isinstance(before, dict) or before.get("download_bytes") not in (row["download_bytes"], row["source_size"]):
            return False
        if any(before.get(k) != v for k, v in row.items() if k not in ("cached", "source_cached", "download_bytes")):
            return False
    return plan.get("download_bytes") == sum(row["download_bytes"] for row in plan["wheels"])


def _space(data, output, source, wheels):
    # Account for both the persistent download cache and the uncompressed ZIP.
    parent = next(path for path in output.parents if path.exists())
    if not parent.is_dir():
        raise ValueError("Expected a directory for ZIP output")
    archive = sum(item["size"] for item in source.files.values()) + sum(row["size"] for row in wheels)
    cache = sum(row["size"] for row in wheels if not row["cached"])
    cache += sum(row["download_bytes"] for row in wheels if row["source_sha256"] != row["sha256"])
    if parent.stat().st_dev == data.stat().st_dev:
        archive += cache
    if shutil.disk_usage(parent).free < archive or shutil.disk_usage(data).free < cache:
        raise OSError("Insufficient free space for the wheel cache and engine ZIP")


def fetch(data, package, *, wheel_dir=None, wheel_lock=None, online=False, network=None,
          transfer=None, output=None, plan=None, variant=None, jobs=1):
    """Only fetch explicitly requested files. This never installs or activates code."""
    network = network or download_sources.load(data)
    transfer = transfer or downloads.Transfer()
    transfer.check()
    with offline.lock(data), offline._source(package.absolute()) as source:
        # Resolve paths again under the install lock. A saved plan never supplies them.
        reuse = {}
        result = _prepare(data, source, network, transfer, wheel_dir, wheel_lock, variant, reuse=reuse)
        if plan is not None and not _confirmed(plan, result):
            raise ValueError("Recipe changed. Review a new plan before downloading.")
        if not result["ready"]:
            raise ValueError("Missing trusted local wheels: " + ", ".join(result["local_required"]))
        output = output.absolute() if output else Path(result["output"])
        if output.suffix.lower() != ".zip":
            raise ValueError("Expected a new .zip output")
        transfer.event("verify", result["engine"] + " " + result["version"])
        source.verify()
        rows = result["wheels"]
        metadata = _metadata(source, rows, result.get("variant"))
        if offline._plain(output, optional=True):
            with offline._source(output) as existing:
                if existing.manifest != metadata[2]:
                    raise ValueError("Output exists and differs from this recipe")
                transfer.event("reuse", "Offline ZIP · SHA-256")
                existing.inspect()
                existing.verify()
            transfer.check()
            return dict(result, output=str(output), download_bytes=0, downloaded_bytes=0, reused=True)
        if result["download_bytes"] and not online:
            raise ValueError("Missing wheels. Supply --wheel-dir or explicitly allow --online.")
        _space(data, output, source, rows)
        progress = _Progress(transfer, result["download_bytes"])
        paths = [None] * len(rows)
        completed = 0
        lock = Lock()
        transfer.event("prepare", f'{len(rows)} packages · {result["cached"]} cached · {network.pypi}')

        def acquire(index):
            nonlocal completed
            row = rows[index]
            counter = progress.file(row)
            counter.check()
            if row["filename"] in reuse:
                path, origin = reuse[row["filename"]], "installed"
            else:
                path, origin = _acquire(data, row, online, network, counter)
            _check_wheel(path, (row["name"], row["version"]))
            paths[index] = path
            row.update(cached=True, source_cached=True, download_bytes=0, origin=origin)
            with lock:
                result["downloaded"] += int(origin == "download")
                completed += 1
                transfer.event("verified", f'{completed}/{len(rows)}  {row["name"]}=={row["version"]}  '
                               f'({origin}, SHA-256 {row["sha256"][:12]}…)')

        # Separate cache keys only. Keep local work and CLI defaults sequential.
        if (jobs > 1 and online and len({row["source_sha256"] for row in rows}) == len(rows)):
            with ThreadPoolExecutor(max_workers=min(jobs, 3)) as pool:
                pending = [pool.submit(acquire, i) for i in range(len(rows))]
                try:
                    for future in as_completed(pending):
                        future.result()
                except BaseException:
                    progress.stop.set()
                    for future in pending:
                        future.cancel()
                    raise
        else:
            for i in range(len(rows)):
                acquire(i)
        transfer.check()
        transfer.progress = (0, 0)
        transfer.event("assemble", f'{len(rows)} wheels · {result["engine"]}')
        _assemble(output, source, rows, paths, transfer, metadata)
        result.update(output=str(output), cached=len(rows), download_bytes=0, downloaded_bytes=progress.offset)
    return result
