"""Local engine packages. Integrity checks do not authenticate their publisher.

Only active.json publishes an installation. Each candidate has its own directory
on the destination volume and is probed before publication. The Host holds the
same process lock as the installer for its entire lifetime.
"""

from contextlib import contextmanager, ExitStack, nullcontext
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest, sha256
from itertools import batched
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import zipfile
import zlib


COMPATIBLE = {
    "format": 1, "engine": "vcc", "platform": "windows-x64", "profile": "cuda",
    "ipc": 1, "config_schema": 1, "weights": False,
}
REQUIRED = {"runtime/python.exe", "server/worker.json", "server/vcc_worker.py"}
ENGINES = {"vcc": "vcc_worker.py", "rvc-official": "official_worker.py", "rvc-hybrid": "hybrid_worker.py"}
LOCK_FILE = "server/requirements/windows-cuda.lock"
HYBRID_LOCK = "server/requirements/windows-hybrid.lock"
HYBRID_CUDA_LOCK = "server/requirements/windows-hybrid-cuda.lock"
HYBRID_TORCH_LOCK = "server/requirements/windows-hybrid-torch.lock"
HYBRID_RUNTIMES = {
    "cpu": ("ort", "ov"), "ov-only": ("ov",), "ort-only": ("ort",),
    "cuda-only": ("ort",), "cuda": ("ort", "ov"),
    "torch-cuda": ("torch",), "torch-ort": ("torch", "ort"),
    "torch-ov": ("torch", "ov"), "torch-all": ("torch", "ort", "ov"),
}
HYBRID_RTX_VARIANTS = {key.replace("torch-", "torch-rtx-"): key
                       for key in HYBRID_RUNTIMES if key.startswith("torch-")}
HYBRID_RUNTIMES.update({key: HYBRID_RUNTIMES[base] for key, base in HYBRID_RTX_VARIANTS.items()})
HYBRID_RUNTIMES["rtx-only"] = ("rtx",)
HYBRID_VARIANTS = tuple(HYBRID_RUNTIMES)
HYBRID_TORCH_VARIANTS = tuple(v for v, runtimes in HYBRID_RUNTIMES.items() if "torch" in runtimes)
HYBRID_CUDA_VARIANTS = ("cuda", "cuda-only", "rtx-only", *HYBRID_TORCH_VARIANTS)
HYBRID_LEGACY_RESOURCES = ("content_vec_500.onnx", "rmvpe.onnx")
HYBRID_RESOURCES = ("hubert_base.pt", "rmvpe.pt")
HYBRID_FRONT_FILES = ("hybrid/front_weights.py", "hybrid/front_graph.py", "hybrid/ov_history.py",
                      "hybrid/ov_decoder.py", "hybrid/ov_content.py")
RVC_CONVERTER = (
    "server/model_converter/__init__.py",
    "server/model_converter/__main__.py",
    "server/model_converter/cli.py",
    "server/model_converter/rvc/SynthesizerTrnMs256NSFsid_ONNX.py",
    "server/model_converter/rvc/SynthesizerTrnMs256NSFsid_nono_ONNX.py",
    "server/model_converter/rvc/SynthesizerTrnMs768NSFsid_ONNX.py",
    "server/model_converter/rvc/SynthesizerTrnMs768NSFsid_nono_ONNX.py",
    "server/model_converter/rvc/SynthesizerTrnMsNSFsidNono_webui_ONNX.py",
    "server/model_converter/rvc/SynthesizerTrnMsNSFsid_webui_ONNX.py",
    "server/model_converter/rvc/__init__.py",
    "server/model_converter/rvc/attentions.py",
    "server/model_converter/rvc/codec.py",
    "server/model_converter/rvc/commons.py",
    "server/model_converter/rvc/encoder.py",
    "server/model_converter/rvc/export.py",
    "server/model_converter/rvc/int8_graph.py",
    "server/model_converter/rvc/models.py",
    "server/model_converter/rvc/modules.py",
    "server/model_converter/rvc/quantize.py",
    "server/model_converter/rvc/stream_graph.py",
    "server/model_converter/rvc/transforms.py",
)
BEATRICE_FILES = (
    "hybrid/beatrice.py", "server/model_converter/beatrice/__init__.py",
    "server/model_converter/beatrice/portable.py", "server/model_converter/beatrice/filters.npz",
    *(f"server/model_converter/beatrice/rc0-{ms}.z" for ms in (80, 160, 200)),
)
HYBRID_BANK_FILES = ("hybrid/front_selection.py", "hybrid/front_bank.py", "hybrid/front_convert.py")
HYBRID_LIVE_FILES = ("hybrid/seamless.py", "hybrid/rtx_compile.py")
HYBRID_LIVE_GRAPH = "hybrid/live_graph.py"
HYBRID_NATIVE_FILES = (
    *HYBRID_LIVE_FILES, HYBRID_LIVE_GRAPH,
    "hybrid/rtx_native.py", "hybrid/rtx_graph.py", "hybrid/rtx_store.py",
    "hybrid/rtx_pitch.py", "hybrid/rtx_bridge.ptx",
    "server/model_converter/rvc/portable.py", "server/model_converter/rvc/rvc48.z",
    "server/model_converter/rvc/rvc32.z", "server/model_converter/rvc/rvc40.z",
)
HYBRID_FILES = (
    *HYBRID_BANK_FILES,
    *HYBRID_NATIVE_FILES,
    *HYBRID_FRONT_FILES,
    "hybrid/beatrice_ov.py",
    *BEATRICE_FILES,
    *RVC_CONVERTER,
    "hybrid/__init__.py", "hybrid/worker.json", "hybrid/hybrid_worker.py", "hybrid/catalog.py",
    "hybrid/engine.py", "hybrid/runtime.py", "hybrid/stream.py", "hybrid/transport.py", "hybrid/library.py",
    "hybrid/scheduling.py", "hybrid/policy.py", "hybrid/cuda_binding.py", "hybrid/precision.py",
    "hybrid/torch_backend.py", "hybrid/torch_front.py", "hybrid/rtx.py",
    "hybrid/rocm.py", "hybrid/ov_gpu.py", "hybrid/prepare.py", "server/voice_changer/RVC/stream_graph.py",
    "server/const.py", "server/data/ModelSlot.py", "server/voice_changer/model_library.py",
    "server/voice_changer/model_families.py", "server/voice_changer/beatrice_library.py",
    "server/voice_changer/RVC/library_files.py", "server/voice_changer/RVC/onnx_tools.py",
    "server/voice_changer/RVC/int8_graph.py", "server/voice_changer/RVC/embedder/profiles.py",
)
# v1 predated resource declarations. Empty installations and v2 have no implicit weights.
V1_RESOURCES = ("hubert_base.pt", "rmvpe.pt")
ROOT = Path(__file__).resolve().parents[1]
MAX_FILES = 100_000
MAX_BYTES = 32 * 1024**3
MANIFEST = "manifest.json"
INDEX = "files.json"
HASH = re.compile("[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", re.I)


def _object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate JSON key")
    return result


def _json(raw):
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    except RecursionError as exc:
        raise ValueError("invalid JSON nesting") from exc
    if not isinstance(result, dict):
        raise ValueError("expected JSON object")
    return result


def _matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def _plain(path, *, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    return _regular(path, info)


def _regular(path, info):
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        raise ValueError(f"links and special files are not allowed: {path}")
    return info


def _member(name):
    parts = name.split("/")
    if (len(parts) > 64 or re.search(r'[\x00-\x1f<>:"\\|?*\ud800-\udfff]', name)
            or any(not part or part.endswith((" ", ".")) or len(part) > 255
                   or DEVICE.fullmatch(part.partition(".")[0].rstrip()) for part in parts)):
        raise ValueError(f"invalid package path: {name!r}")


def lock_file(engine_id):
    return HYBRID_LOCK if engine_id == "rvc-hybrid" else LOCK_FILE


def hybrid_resources(version):
    if not _matches(VERSION, version) or len(version) > 100:
        raise ValueError("invalid Hybrid version")
    number = tuple(map(int, version.split("+")[0].split("-")[0].split(".")))
    return HYBRID_RESOURCES if number >= (1, 20, 0) else HYBRID_LEGACY_RESOURCES


def hybrid_variants(version):
    """Only engines from 1.3.0 onward can run with either provider absent."""
    if not _matches(VERSION, version) or len(version) > 100:
        return ()
    release, _, prerelease = version.partition("+")[0].partition("-")
    number = tuple(map(int, release.split(".")))
    if number >= (1, 20, 0):
        return HYBRID_VARIANTS
    previous = tuple(v for v in HYBRID_VARIANTS if v != "rtx-only")
    if number >= (1, 19, 0):
        return previous
    if number > (1, 16, 0) or (number == (1, 16, 0) and not prerelease):
        return tuple(v for v in previous if v not in HYBRID_RTX_VARIANTS)
    if number > (1, 3, 0) or (number == (1, 3, 0) and not prerelease):
        return tuple(v for v in previous if v not in HYBRID_TORCH_VARIANTS)
    return ()


def _manifest(raw):
    obj = _json(raw)
    expected = COMPATIBLE
    fields = {"version", "files_sha256"}
    if obj.get("format") == 2:
        expected = dict(COMPATIBLE, format=2)
        fields.update(("kind", "runtime"))
        spec = obj.get("runtime")
        if (not isinstance(spec, dict) or spec.keys() != {"python", "revision", "lock_sha256"}
                or spec["python"] != "3.12.14" or not _matches(r"[1-9][0-9]{0,7}", spec["revision"])
                or not _matches(HASH, spec["lock_sha256"])):
            raise ValueError("incompatible runtime requirements")
        if obj.get("kind") == "engine":
            if obj.get("engine") == "rvc-official":
                expected["engine"] = "rvc-official"
            elif obj.get("engine") == "rvc-hybrid":
                expected.update(engine="rvc-hybrid", profile="cpu")
                if obj.get("wheels") and obj.get("profile") in (hybrid_variants(obj.get("version")) or ("cpu", "cuda")):
                    expected["profile"] = obj["profile"]
                if obj.get("resources") != list(hybrid_resources(obj.get("version"))):
                    raise ValueError("invalid Hybrid resources")
            fields.update(("resources", "wheels"))
            names = obj.get("resources")
            if (type(obj.get("wheels")) is not bool or not isinstance(names, list)
                    or any(not isinstance(n, str) for n in names) or len(set(names)) != len(names)):
                raise ValueError("invalid engine requirements")
            for name in names:
                _member(name)
        elif obj.get("kind") != "runtime":
            raise ValueError("unsupported package kind")
    if (obj.keys() != expected.keys() | fields
            or any(type(obj[k]) is not type(v) or obj[k] != v for k, v in expected.items())
            or not _matches(VERSION, obj["version"]) or len(obj["version"]) > 100
            or not _matches(HASH, obj["files_sha256"])):
        raise ValueError("incompatible or invalid VCC package manifest")
    return obj


def _index(raw, manifest):
    if sha256(raw).hexdigest() != manifest["files_sha256"]:
        raise ValueError("files.json checksum mismatch")
    files = _json(raw)
    kind = manifest.get("kind", "legacy")
    hybrid = manifest["engine"] == "rvc-hybrid"
    lock = lock_file(manifest["engine"])
    required = REQUIRED
    if kind == "runtime":
        required = {"runtime/python.exe", LOCK_FILE}
        if any(not name.startswith("runtime/") and name not in
               (LOCK_FILE, "LICENSE", "LICENSE-CLA", "LICENSE-NOTICE") for name in files):
            raise ValueError("unexpected content in runtime package")
    elif kind == "engine":
        required = (REQUIRED - {"runtime/python.exe"}) | {LOCK_FILE}
        if hybrid:
            required = {*HYBRID_FILES, lock}
            # Earlier standalone RTX archives predate live switching.
            if not set(HYBRID_BANK_FILES).intersection(files):
                required.difference_update(HYBRID_BANK_FILES)
            if HYBRID_LIVE_GRAPH not in files:  # Earlier RTX-only handovers.
                required.discard(HYBRID_LIVE_GRAPH)
            if not set(HYBRID_LIVE_FILES).intersection(files):
                required.difference_update(HYBRID_LIVE_FILES)
            if "rtx-only" not in hybrid_variants(manifest["version"]):
                required.difference_update(HYBRID_NATIVE_FILES)
            if hybrid_resources(manifest["version"]) == HYBRID_LEGACY_RESOURCES:
                required.difference_update(HYBRID_FRONT_FILES)
            if "torch-rtx-cuda" not in hybrid_variants(manifest["version"]):
                required.discard("hybrid/rtx.py")
            version = manifest["version"].split("+")[0]
            if (tuple(map(int, version.split("-")[0].split("."))) < (1, 15, 0)
                    or version in ("1.15.0-rc.1", "1.15.0-rc.2", "1.15.0-rc.3")):
                required.discard("hybrid/beatrice_ov.py")
            if (tuple(map(int, version.split("-")[0].split("."))) < (1, 15, 0)
                    or version in ("1.15.0-rc.1", "1.15.0-rc.2")):
                required.difference_update(BEATRICE_FILES)
            if (tuple(map(int, version.split("-")[0].split("."))) < (1, 15, 0)
                    or version == "1.15.0-rc.1"):
                required.difference_update(RVC_CONVERTER)
            if tuple(map(int, manifest["version"].split("+")[0].split("-")[0].split("."))) < (1, 15, 0):
                required.discard("hybrid/rocm.py")
            # Early 1.15 packages contain only the MIGraphX adapter.
            torch_files = {"hybrid/torch_backend.py", "hybrid/torch_front.py"}
            if "torch-cuda" not in hybrid_variants(version) and torch_files.isdisjoint(files):
                required.difference_update(torch_files)
            if tuple(map(int, manifest["version"].split("+")[0].split("-")[0].split("."))) < (1, 9, 0):
                required.discard("server/voice_changer/RVC/stream_graph.py")
            if tuple(map(int, manifest["version"].split("+")[0].split("-")[0].split("."))) < (1, 8, 0):
                required.discard("hybrid/prepare.py")
            if tuple(map(int, manifest["version"].split("+")[0].split("-")[0].split("."))) < (1, 6, 0):
                required.discard("hybrid/ov_gpu.py")
            if tuple(map(int, manifest["version"].split("+")[0].split("-")[0].split("."))) < (1, 4, 0):
                required.discard("hybrid/precision.py")
            if manifest["version"] in ("1.0.0", "1.1.0"):
                required.discard("hybrid/policy.py")
                required.discard("hybrid/cuda_binding.py")
            if manifest["version"] == "1.0.0":
                required.discard("hybrid/scheduling.py")  # Earlier single-client packages.
        if manifest["engine"] == "vcc" and manifest["version"].startswith("3."):
            required.update({"server/voice_changer/RVC/backend/" + name
                             for name in ("native.py", "rvcn.py", "rvcn.dll")})
            required.update({"third_party/rvcn/LICENSE", "third_party/rvcn/third_party/DirectX-Headers/LICENSE"})
        if manifest["engine"] == "rvc-official":
            required.update({"server/official_worker.py", "third_party/rvc/UPSTREAM.md",
                             "third_party/rvc/LICENSE", "third_party/rvc/vendor-manifest.json",
                             "third_party/rvc/infer/rtrvc.py", "server/voice_changer/RVC/backend/upstream.py"})
        if any(name.casefold().startswith("runtime/") for name in files):
            raise ValueError("engine package contains a runtime")
        wheels = [n for n in files if n.casefold().startswith("wheels/")]
        if (bool(wheels) != manifest["wheels"]
                or any(not re.fullmatch(r"wheels/[A-Za-z0-9_.+-]+\.whl", n) for n in wheels)):
            raise ValueError("invalid offline wheel inventory")
        if hybrid and wheels:
            profile = manifest["profile"]
            packages = [n.split("/")[1].split("-")[0].casefold() for n in wheels]
            runtimes = HYBRID_RUNTIMES[profile]
            rtx = ["tensorrt_rtx_cu13_bindings", "tensorrt_rtx_cu13_libs"] if profile in HYBRID_RTX_VARIANTS or profile == "rtx-only" else []
            if sorted(n for n in packages if n.startswith("tensorrt")) != rtx:
                raise ValueError("Hybrid TensorRT-RTX wheels do not match the profile")
            ort = "onnxruntime_gpu" if profile in HYBRID_CUDA_VARIANTS else "onnxruntime"
            if [n for n in packages if n.startswith("onnxruntime")] != ([ort] if "ort" in runtimes else []):
                raise ValueError("Hybrid ONNX Runtime wheel does not match the profile")
            if "torch-cuda" in hybrid_variants(manifest["version"]):
                torch = [n for n in wheels if n.casefold().startswith("wheels/torch-")]
                if (len(torch) != int("torch" in runtimes)
                        or (torch and not re.match(r"wheels/torch-[0-9.]+\+cu[0-9]+-", torch[0]))):
                    raise ValueError("Hybrid PyTorch CUDA wheel does not match the profile")
            if hybrid_variants(manifest["version"]):
                ov = ["openvino", "openvino_telemetry"] if "ov" in runtimes else []
                if sorted(n for n in packages if n.startswith("openvino")) != ov:
                    raise ValueError("Hybrid OpenVINO wheels do not match the profile")
    if (len(files) > MAX_FILES or not required <= files.keys()
            or (kind != "runtime" and not hybrid and not any(name.startswith("third_party/rvc/") for name in files))):
        raise ValueError("incomplete or oversized VCC package")
    seen = set()
    total = 0
    for name, entry in files.items():
        _member(name)
        key = name.casefold()
        if (key in seen or not isinstance(entry, dict) or entry.keys() != {"size", "sha256"}
                or type(entry["size"]) is not int or entry["size"] < 0
                or not _matches(HASH, entry["sha256"])):
            raise ValueError(f"invalid file record: {name}")
        seen.add(key)
        total += entry["size"]
    if kind != "legacy" and files[lock]["sha256"] != manifest["runtime"]["lock_sha256"]:
        raise ValueError("runtime lock checksum mismatch")
    if total > MAX_BYTES:
        raise ValueError("VCC package exceeds extraction limit")
    return files, total


def _walk(directory, prefix=""):
    with os.scandir(directory) as entries:
        for entry in entries:
            info = _regular(entry.path, entry.stat(follow_symlinks=False))
            name = prefix + entry.name
            _member(name)
            if stat.S_ISDIR(info.st_mode):
                yield from _walk(entry.path, name + "/")
            else:
                yield name, info.st_size


def _zip_entries(archive):
    seen = set()
    for item in archive.infolist():
        name = item.orig_filename
        if (name != item.filename or name in seen or item.flag_bits & 1
                or item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFDIR, stat.S_IFREG)):
            raise ValueError(f"invalid ZIP member: {name!r}")
        seen.add(name)
        if item.is_dir():
            _member(name[:-1])
            if not name.startswith("payload/") or item.file_size:
                raise ValueError(f"unexpected ZIP directory: {name}")
        elif name not in (MANIFEST, INDEX):
            if not name.startswith("payload/"):
                raise ValueError(f"unexpected ZIP member: {name}")
            yield name[8:], item.file_size


class _Package:
    def __init__(self, root, archive, installed):
        self.root = root
        self.payload = root / ("p" if installed else "payload")
        self.archive = archive
        self.header = self.metadata(MANIFEST, 16 * 1024)
        self.manifest = _manifest(self.header)

    def metadata(self, name, limit):
        if self.archive:
            try:
                stream = self.archive.open(name)
            except KeyError as exc:
                raise ValueError(f"missing {name}") from exc
        else:
            _plain(self.root / name)
            stream = (self.root / name).open("rb")
        with stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError(f"oversized {name}")
        return raw

    def inspect(self):
        self.index = self.metadata(INDEX, 32 * 1024**2)
        self.files, size = _index(self.index, self.manifest)
        if self.archive:
            entries = _zip_entries(self.archive)
        else:
            _plain(self.payload)
            entries = _walk(self.payload)
        unmatched = set(self.files)
        for name, length in entries:
            if name not in unmatched or self.files[name]["size"] != length:
                raise ValueError(f"unexpected file or size: {name}")
            unmatched.remove(name)
        if unmatched:
            raise ValueError(f"missing file: {min(unmatched)}")
        # The same release candidate exists with and without live CPU graphs.
        # A new worker must carry its helper even when the ZIP index itself
        # was generated from an incomplete tree. Old workers remain usable.
        if self.manifest.get("engine") == "rvc-hybrid":
            missing = {*HYBRID_LIVE_FILES, HYBRID_LIVE_GRAPH} - self.files.keys()
            if missing:
                folder = "payload" if self.archive else self.payload.name
                worker = _json(self.metadata(folder + "/hybrid/worker.json", 64 * 1024))
                if worker.get("live_graph"):
                    raise ValueError(f"missing live switching module: {min(missing)}")
        digest = sha256(self.header).hexdigest()
        if self.archive:
            self.archive.fp.seek(0)
            digest = file_digest(self.archive.fp, "sha256").hexdigest()
        return dict(path=str(self.root), version=self.manifest["version"], size=size, sha256=digest)

    def verify(self, destination=None):
        """Hash as we copy. For rollback, verify the installed files in place."""
        if not destination and not self.archive:
            if self.files != _inventory(self.payload):
                raise ValueError("installed file checksum mismatch")
            return
        for name, entry in self.files.items():
            output = nullcontext()
            if destination:
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                output = target.open("xb")
            digest = sha256()
            remaining = entry["size"]
            with output as writer, (self.archive.open("payload/" + name) if self.archive
                                    else (self.payload / name).open("rb")) as reader:
                while chunk := reader.read(1024 * 1024):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError(f"file grew during import: {name}")
                    digest.update(chunk)
                    if writer:
                        writer.write(chunk)
            if remaining or digest.hexdigest() != entry["sha256"]:
                raise ValueError(f"checksum mismatch: {name}")


@contextmanager
def _source(path, installed=False):
    info = _plain(path)
    if stat.S_ISDIR(info.st_mode):
        yield _Package(path, None, installed)
    elif not installed and path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                yield _Package(path, archive, False)
        except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
            raise ValueError(f"invalid ZIP package: {exc}") from exc
    else:
        raise ValueError("expected a VCC ZIP or package directory")
    after = _plain(path)
    if (info.st_size, info.st_mtime_ns, info.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise ValueError("package changed during import")


def _candidates(folders):
    for folder in dict.fromkeys(folders):
        if not _plain(folder, optional=True) or not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            # The distribution directory also contains the launcher itself.
            if path.name.casefold() == "voice-changer-launcher-windows-x64.zip":
                continue
            if path.name.startswith((".", "~")) or path.suffix.lower() in {".partial", ".tmp", ".part"}:
                continue
            if path.suffix.lower() == ".zip" or (path / MANIFEST).is_file():
                yield path


def _catalog(paths):
    catalog = {}
    for path in dict.fromkeys(paths):
        try:
            with _source(path) as package:
                catalog[path] = package.manifest
        except (OSError, RuntimeError, ValueError) as exc:
            catalog[path] = {"error": str(exc)}
    return catalog


def _matching(data, manifest, catalog, *, planning=False):
    """Resolve by the complete requirement, never by the ZIP name or engine version."""
    spec = manifest["runtime"]
    state = _state(data)
    for item in _installations(state):
        binding = (item or {}).get("runtime")
        if binding and binding["spec"] == spec:
            # Scan stays cheap. A full package can rebuild damaged dependencies
            # instead of committing the installation plan to a broken runtime.
            repairable = planning and manifest["wheels"]
            try:
                _environment(data, binding, verify=repairable)
            except FileNotFoundError:
                continue
            except ValueError:
                if repairable:
                    return "wheels", None
                raise
            return "reused", binding
    matches = {m["files_sha256"]: path for path, m in catalog.items()
               if m.get("kind") == "runtime" and m["runtime"] == spec}
    if len(matches) == 1:
        return "available", next(iter(matches.values()))
    if not matches and manifest["wheels"]:
        return "wheels", None
    return ("conflict" if matches else "missing"), None


def _tools():
    if __package__:
        from . import offline_tools
    else:
        import offline_tools
    return offline_tools


def scan(launcher_dir: Path, data=None, package=None, *, tools_root=None) -> list[dict]:
    root = launcher_dir.absolute()
    folders = [root, root / "packages"]
    catalog = _catalog(_candidates(folders))
    manual = {}
    if package:
        package = package.absolute()
        if package not in catalog:
            manual = _catalog(_candidates([package.parent, package.parent / "packages"]))
            catalog.update(_catalog([package]))
    result = []
    for path, manifest in catalog.items():
        kind = manifest.get("kind", "legacy")
        row = dict(path=str(path), version=manifest.get("version", ""),
                   engine_id=manifest.get("engine", ""),
                   kind=kind, error=manifest.get("error", ""), runtime_state="")
        if kind == "engine":
            if manifest["engine"] == "rvc-hybrid":
                row.update(hybrid_variant=manifest["profile"], hybrid_cuda=manifest["profile"] in HYBRID_CUDA_VARIANTS)
                if not manifest["wheels"] and hybrid_variants(manifest["version"]):
                    row["hybrid_variants"] = list(hybrid_variants(manifest["version"]))
            mode, selected = _matching(data or root, manifest, catalog | manual if path == package else catalog)
            row["runtime_state"] = mode
            row["runtime"] = manifest["runtime"]
            if mode == "available":
                row["runtime_path"] = str(selected)
            if mode == "wheels":
                tools = _tools().managed_paths(tools_root or root, data or root)
                row["missing_tools"] = [tool for tool, paths in tools.items() if not any(p.is_file() for p in paths)]
        elif kind == "legacy" and not row["error"]:
            row["runtime_state"] = "bundled"
        result.append(row)
    return result


def _runtime_info(source, spec):
    if source.manifest.get("kind") != "runtime" or source.manifest["runtime"] != spec:
        raise ValueError("VCC runtime does not match the engine's Python, revision or dependency lock")
    return source.inspect()


def plan(data: Path, package: Path, *, root=ROOT, runtime=None, detect=None) -> dict:
    """Pin the exact engine and, when needed, a separate runtime object."""
    path = package.absolute()
    with _source(path) as source:
        manifest = source.manifest
        if manifest.get("kind") == "runtime":
            raise ValueError("Select the VCC engine package, not a runtime")
        result = source.inspect()
    if manifest["format"] == 1:
        if runtime:
            raise ValueError("Legacy packages already contain the runtime")
        return result
    if runtime:
        mode, selected = "available", runtime.absolute()
    else:
        folders = [root, root / "packages"]
        if path.parent not in folders:
            folders.extend((path.parent, path.parent / "packages"))
        mode, selected = _matching(data, manifest, _catalog(_candidates(folders)), planning=True)
    if mode == "conflict":
        raise ValueError("Multiple compatible VCC runtimes. Choose one with --runtime.")
    if detect and not manifest["wheels"]:
        # Metadata only. Never persist this as an applicable installation plan.
        if manifest["engine"] == "rvc-hybrid" and hybrid_variants(manifest["version"]):
            result["selectable"] = True
        if mode == "missing" or (result.get("selectable") and detect == "hybrid-all"):
            return dict(result, engine_id=manifest["engine"], runtime_state="recipe")
    if mode == "missing":
        if manifest["engine"] == "rvc-hybrid":
            raise ValueError("Missing Hybrid runtime. Prepare dependencies or use the full package with bundled wheels.")
        raise ValueError("Missing matching offline VCC runtime. Place it beside the engine or in packages/.")
    if mode == "available":
        with _source(selected) as runtime_source:
            selected = _runtime_info(runtime_source, manifest["runtime"])
    if manifest["engine"] == "rvc-hybrid":
        result["hybrid_variant"] = manifest["profile"]
    return dict(result, engine_id=manifest["engine"], runtime_state=mode, runtime=selected,
                requirements=manifest["runtime"], resources=manifest["resources"])


def _write(path, content):
    """Publish a complete file on the same volume, including after process exit."""
    temporary = path.with_name(secrets.token_hex(12) + ".tmp")
    stream = temporary.open("xb")
    try:
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _save(path, record):
    _write(path, json.dumps(record, indent=2).encode())


def _read(path):
    return path.read_bytes() if _plain(path, optional=True) else None


def _engine(item):
    # Format 1 and the original VCC format 2 receipts have no engine_id.
    return item.get("engine_id", "vcc") if item else ""


def _records(state):
    if not state["current"]:
        return {}
    record = {k: state[k] for k in ("current", "previous", "settings")}
    return {_engine(record["current"]): record, **state.get("inactive", {})}


def _installations(state):
    for record in _records(state).values():
        for item in (record["current"], record["previous"]):
            if item:
                yield item


def _publish(data, records, active_id):
    inactive = {key: record for key, record in records.items() if key != active_id}
    active = dict(records[active_id])
    if inactive:
        active["inactive"] = inactive
    _save(data / "state/active.json", active)


def _validate_record(record):
    if (not isinstance(record, dict) or record.keys() != {"current", "previous", "settings"}
            or not record["current"]):
        raise ValueError("invalid activation record")
    for item in (record["current"], record["previous"]):
        if item is not None and (
            not isinstance(item, dict) or not _matches(r"[a-f0-9]{12}", item.get("id"))
            or not _matches(HASH, item.get("sha256")) or not _matches(HASH, item.get("manifest"))
            or not _matches(VERSION, item.get("version")) or _engine(item) not in tuple(ENGINES)
            or (_engine(item) == "rvc-hybrid" and item.get("profile") not in
                (hybrid_variants(item["version"]) or ("cpu", "cuda")))
            or _engine(item) != _engine(record["current"])
        ):
            raise ValueError("invalid installation reference")


def _state(data):
    _plain(data / "state", optional=True)
    raw = _read(data / "state/active.json")
    if raw is None:
        return {"current": None, "previous": None}
    record = _json(raw)
    inactive = record.pop("inactive", {})
    _validate_record(record)
    if not isinstance(inactive, dict) or _engine(record["current"]) in inactive:
        raise ValueError("invalid inactive engine registry")
    for key, entry in inactive.items():
        _validate_record(entry)
        if key != _engine(entry["current"]):
            raise ValueError("inactive engine mismatch")
    if inactive:
        record["inactive"] = inactive
    return record


def _location(data, item):
    root = data.absolute() / "plugins"
    _plain(root)
    folder = root / item["id"]
    _plain(folder)
    _plain(folder / "p")
    if _json(_read(folder / "receipt.json") or b"") != item:
        raise ValueError("installation receipt mismatch")
    return folder


def _environment(data, binding, *, verify=False, report=None):
    if (not isinstance(binding, dict) or not _matches(r"[a-f0-9]{12}", binding.get("id"))
            or binding.get("mode") not in ("prebuilt", "wheels")
            or not _matches(HASH, binding.get("digest"))):
        raise ValueError("invalid runtime reference")
    root = data.absolute() / "envs"
    folder = root / binding["id"]
    payload = folder / "p"
    for path in (root, folder, payload):
        _plain(path)
    if _json(_read(folder / "receipt.json") or b"") != binding:
        raise ValueError("runtime receipt mismatch")
    if binding["mode"] == "prebuilt":
        exe = payload / "runtime/python.exe"
        _plain(exe.parent)
        if verify:
            with _source(folder, installed=True) as source:
                details = _runtime_info(source, binding["spec"])
                if details["sha256"] != binding["digest"]:
                    raise ValueError("installed runtime manifest checksum mismatch")
                source.verify()
    else:
        exe = payload / "venv/Scripts/python.exe"
        _plain(payload / "venv")
        _plain(exe.parent)
        if verify:
            index = _read(folder / INDEX)
            if not index or sha256(index).hexdigest() != binding["digest"] or _inventory(payload, report) != _json(index):
                raise ValueError("installed wheel environment checksum mismatch")
    _plain(exe)
    return exe


def _inventory(payload, report=None):
    # Start the largest DLLs first. Keep small files in batches so each tiny
    # module doesn't need a Future or a separate 256 KiB digest buffer.
    def digest(batch):
        result = {}
        for name, size in batch:
            with open(os.path.join(payload, name), "rb", buffering=0) as stream:
                if size < 256 * 1024:
                    block = stream.read(size + 1)
                    if len(block) != size:
                        raise ValueError("file changed during verification")
                    checksum = sha256(block)
                else:
                    checksum = file_digest(stream, "sha256")
            result[name] = dict(size=size, sha256=checksum.hexdigest())
        return result

    items = sorted(_walk(payload), key=lambda entry: -entry[1])
    large = sum(size >= 1024**2 for _, size in items)
    batches = [(item,) for item in items[:large]]
    batches.extend(batched(items[large:], 48))
    files = {}
    progress = 512
    with ThreadPoolExecutor(max_workers=8) as pool:
        for job in as_completed([pool.submit(digest, batch) for batch in batches]):
            files.update(job.result())
            if report and len(files) >= progress:
                report("verify", f"SHA-256 · {len(files):,} files")
                progress += 512
    return files


def worker_python(plugin):
    """Use the candidate's receipt even when probing in an empty data directory."""
    item = _json(_read(plugin.parent / "receipt.json") or b"")
    if item.get("runtime"):
        return _environment(plugin.parents[2], item["runtime"])
    _plain(plugin / "runtime")
    exe = plugin / "runtime/python.exe"
    _plain(exe)
    return exe


def engine_id(plugin):
    return _engine(_json(_read(plugin.parent / "receipt.json") or b""))


def worker_dir(plugin):
    return plugin / ("hybrid" if engine_id(plugin) == "rvc-hybrid" else "server")


def hybrid_distribution(plugin):
    item = _json(_read(plugin.parent / "receipt.json") or b"")
    if _engine(item) != "rvc-hybrid":
        return "", False
    return item["profile"], "torch-cuda" in hybrid_variants(item.get("version"))


def hybrid_variant(plugin):
    return hybrid_distribution(plugin)[0]


def is_hybrid_cuda(plugin):
    return hybrid_variant(plugin) in HYBRID_CUDA_VARIANTS


def active(data: Path, *, verify=False) -> Path | None:
    item = _state(data)["current"]
    if not item:
        return None
    return _plugin(data, item, verify=verify)


def _plugin(data, item, *, verify=False):
    plugin = (_verified(data, item) if verify else _location(data, item)) / "p"
    engine = _engine(item)
    directory = worker_dir(plugin)
    for path in (directory, directory / "worker.json", directory / ENGINES[engine]):
        _plain(path)
    if engine == "rvc-official":
        _plain(directory / "vcc_worker.py")
    if engine != "vcc":
        worker = _json((directory / "worker.json").read_bytes())
        if worker.get("engine_id") != engine or worker.get("entry") != ENGINES[engine]:
            raise ValueError(f"{engine} worker identity mismatch")
    worker_python(plugin)
    return plugin


def status(data: Path) -> dict:
    return _details(_state(data))


def _details(record):
    item = record["current"] or {}
    binding = item.get("runtime", {})
    return dict(engine_id=_engine(item), version=item.get("version", ""), sha256=item.get("sha256", ""),
                **(dict(hybrid_variant=item["profile"], hybrid_cuda=item["profile"] in HYBRID_CUDA_VARIANTS)
                   if _engine(item) == "rvc-hybrid" else {}),
                can_rollback=record["previous"] is not None, runtime_id=binding.get("id", ""),
                python_source=binding.get("python_source", ""), uv_source=binding.get("uv_source", ""),
                runtime_mode=binding.get("mode", "bundled" if item else ""),
                requirements=binding.get("spec"),
                resources=item.get("resources", list(V1_RESOURCES) if item else []))


def _settings(data, engine="vcc"):
    _plain(data / "server", optional=True)
    filename = f"stored_setting.{engine}.json" if engine in ("rvc-official", "rvc-hybrid") else "stored_setting.json"
    return data / "server" / filename


def _snapshot(data, engine="vcc"):
    content = _read(_settings(data, engine))
    if content is None:
        return None
    digest = sha256(content).hexdigest()
    _write(data / "state" / f"config-{digest}.bak", content)
    return digest


def _restore(data, digest, engine="vcc"):
    path = _settings(data, engine)
    current = _read(path)
    if digest is None:
        if current is not None:
            path.unlink()
        return
    if not _matches(HASH, digest):
        raise ValueError("invalid settings reference")
    content = _read(data / "state" / f"config-{digest}.bak")
    if content is None or sha256(content).hexdigest() != digest:
        raise ValueError("settings backup checksum mismatch")
    if current != content:
        path.parent.mkdir(exist_ok=True)
        _write(path, content)


def _recover(data):
    # A crash may have occurred between restoring settings and publishing
    # active.json. Only undo the settings if the old pointer still owns them.
    journal = data / "state/pending.json"
    raw = _read(journal)
    if raw is None:
        return
    pending = _json(raw)
    if pending.keys() != {"current", "settings", "target"}:
        raise ValueError("invalid pending transaction")
    engine = _engine(pending["current"])
    if pending["current"] == _records(_state(data)).get(engine, {}).get("current"):
        content = _read(_settings(data, engine))
        digest = None if content is None else sha256(content).hexdigest()
        # A manual edit made after the interrupted rollback takes precedence.
        if digest == pending["target"]:
            _restore(data, pending["settings"], engine)
    journal.unlink()


@contextmanager
def lock(data: Path):
    """Nonblocking, process-owned lock. Closing the handle releases it on crash."""
    state = data / "state"
    state.mkdir(parents=True, exist_ok=True)
    _plain(state)
    path = state / "component.lock"
    _plain(path, optional=True)
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("component busy: stop the Host or wait for installation") from exc
        _recover(data)
        yield


def _activate(data, item, probe, *, rollback=False, repair=False, selecting=False, keep_active=None):
    records = _records(_state(data))
    engine = _engine(item)
    old = records.get(engine, {"current": None, "previous": None, "settings": None})
    settings = _snapshot(data, engine)
    try:
        probe(_plugin(data, item))
    except BaseException:
        _restore(data, settings, engine)
        raise
    if selecting:
        _publish(data, records, engine)
        return status(data)
    previous = old["current"]
    if repair:
        previous, settings = old["previous"], old["settings"]
        if (previous and previous.get("runtime") and previous["runtime"] == old["current"].get("runtime")
                and previous["runtime"] != item.get("runtime")):
            # A replaced broken environment also invalidates its rollback.
            # A verified runtime reused to repair just the worker remains safe.
            previous, settings = None, None
    try:
        if rollback:
            _save(data / "state/pending.json",
                  dict(current=old["current"], settings=settings, target=old["settings"]))
            _restore(data, old["settings"], engine)
        records[engine] = dict(current=item, previous=previous, settings=settings)
        _publish(data, records, keep_active or engine)
    finally:
        _recover(data)
    return status(data)


def _discard_failed(data, folder, original):
    # A late error can happen after active.json was successfully replaced.
    # Only remove new candidates still owned exclusively by this transaction.
    state = _state(data)
    for item in _installations(state):
        if item and folder.name in (item["id"], item.get("runtime", {}).get("id")):
            return
    _plain(folder.parent)
    if (folder.resolve().parent in (data.resolve() / "plugins", data.resolve() / "envs")
            and original.st_ino and os.path.samestat(original, _plain(folder))):
        shutil.rmtree(folder)


def _candidate(data, name, staging):
    root = data.absolute() / name
    root.mkdir(exist_ok=True)
    _plain(root)
    folder = root / secrets.token_hex(6)
    folder.mkdir()
    staging.callback(_discard_failed, data, folder, _plain(folder))
    return folder


def _extract(source, folder, size):
    required = size + len(source.files) * 4096 + 32 * 1024**2
    if shutil.disk_usage(folder).free < required:
        raise RuntimeError("insufficient disk space for VCC installation")
    source.verify(folder / "p")
    (folder / MANIFEST).write_bytes(source.header)
    (folder / INDEX).write_bytes(source.index)


def _link_verified(source, target, record):
    """Replace only a staged copy, and only after hashing the actual link."""
    temp = target.with_name("." + secrets.token_hex(8) + ".link")
    try:
        if _plain(source).st_size != record["size"]:
            return False
        os.link(source, temp)
    except (OSError, ValueError):
        return False
    try:
        _plain(temp)
        with temp.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                return False
        temp.replace(target)
        return True
    except (OSError, ValueError):
        return False
    finally:
        temp.unlink(missing_ok=True)


def _share_wheels(folder, binding, plugin, *, shared=None):
    """Reuse immutable archives across otherwise independent environments."""
    if binding.get("mode") != "wheels" or not (plugin / "wheels").is_dir():
        return
    raw = _read(folder / "wheels.json")
    if not raw or sha256(raw).hexdigest() != binding.get("wheels_sha256"):
        return
    index = _json(raw)
    requested = _json(_read(plugin.parent / INDEX))
    _plain(folder / "wheels")
    for path in (plugin / "wheels").iterdir():
        name = "wheels/" + path.name
        if path.suffix != ".whl" or (shared is not None and name in shared):
            continue
        record = requested.get(name)
        if not record or index.get(name) != record:
            continue
        if _link_verified(folder / name, path, record) and shared is not None:
            shared.add(name)


def _wheel_environments(data, state):
    """Registered current and rollback environments, once per receipt."""
    seen = set()
    for item in _installations(state):
        binding = item.get("runtime") or {}
        if not isinstance(binding, dict) or binding.get("mode") != "wheels":
            continue
        key = binding.get("id")
        if not _matches(r"[a-f0-9]{12}", key) or key in seen:
            continue
        seen.add(key)
        folder = data / "envs" / key
        try:
            _plain(folder.parent)
            _plain(folder)
            if _json(_read(folder / "receipt.json") or b"{}") != binding:
                continue
        except (OSError, ValueError):
            continue
        yield folder, binding


def _share_binaries(environments, payload, inventory, python_version, report=None):
    """Share large immutable binaries only. Never link entire site-packages trees."""
    pending = {name: record for name, record in inventory.items()
               if record["size"] >= 1024**2 and name.startswith("venv/Lib/site-packages/")
               and name.lower().endswith((".dll", ".pyd", ".lib"))}
    for folder, binding in environments:
        if not pending:
            break
        if not isinstance(binding.get("spec"), dict) or binding["spec"].get("python") != python_version:
            continue
        try:
            raw = _read(folder / INDEX)
            if not raw or sha256(raw).hexdigest() != binding.get("digest"):
                continue
            existing = _json(raw)
        except (OSError, ValueError):
            continue
        for name, record in list(pending.items()):
            if existing.get(name) != record:
                continue
            # The name comes from the fresh, validated inventory, never the donor.
            source = folder / "p"
            try:
                _plain(source)
                for part in name.split("/")[:-1]:
                    source /= part
                    _plain(source)
            except (OSError, ValueError):
                continue
            if report:
                report("verify", name)
            if _link_verified(folder / "p" / name, payload / name, record):
                del pending[name]


def _prepare_environment(data, staging, manifest, plugin, plan_dict, *, python, uv, report=None):
    spec = manifest["runtime"]
    selected = plan_dict.get("runtime")
    mode = plan_dict.get("runtime_state")
    if mode == "reused":
        # A plan cannot introduce a new trusted path or an orphaned candidate.
        state = _state(data)
        if not any(item.get("runtime") == selected for item in _installations(state)):
            raise ValueError("runtime selection changed, create a new installation plan")
        if not selected or selected["spec"] != spec:
            raise ValueError("incompatible installed runtime")
        if report:
            report("reuse", "Verifying installed environment")
        _environment(data, selected, verify=True)
        _share_wheels(data / "envs" / selected["id"], selected, plugin)
        return selected

    folder = _candidate(data, "envs", staging)
    binding = dict(id=folder.name, spec=spec)
    if mode == "available" and isinstance(selected, dict) and isinstance(selected.get("path"), str):
        with _source(Path(selected["path"])) as source:
            if _runtime_info(source, spec) != selected:
                raise ValueError("runtime package changed since planning")
            if report:
                report("extract", "Unpacking offline runtime")
            _extract(source, folder, selected["size"])
            binding.update(mode="prebuilt", digest=sha256(source.header).hexdigest(),
                           version=source.manifest["version"])
    elif mode == "wheels" and manifest["wheels"] and selected is None:
        # Tool paths are explicit operator inputs, never supplied by a plugin or a plan.
        offline_tools = _tools()
        tools = offline_tools.resolve(ROOT, python, uv, data=data)
        payload = folder / "p"
        payload.mkdir()
        offline_tools.assemble(tools, plugin / "wheels", plugin / lock_file(manifest["engine"]),
                               payload / "venv", **({"report": report} if report else {}))
        environments = list(_wheel_environments(data, _state(data)))
        shared = set()
        for env, donor in environments:
            try:
                _share_wheels(env, donor, plugin, shared=shared)
            except (OSError, ValueError):
                continue  # A missing or damaged donor is never required.
        if report:
            report("verify", "Indexing installed files")
        # Retain the verified wheel set even after updating or removing its source engine.
        wheel_index = {}
        original = _json(_read(plugin.parent / INDEX))
        for name, record in original.items():
            if name.startswith("wheels/"):
                target = folder / name
                target.parent.mkdir(exist_ok=True)
                try:
                    os.link(plugin / name, target)
                except OSError:
                    shutil.copyfile(plugin / name, target)
                wheel_index[name] = record
        wheel_meta = json.dumps(wheel_index, sort_keys=True).encode()
        (folder / "wheels.json").write_bytes(wheel_meta)
        binding["wheels_sha256"] = sha256(wheel_meta).hexdigest()
        inventory = _inventory(payload, report)
        _share_binaries(environments, payload, inventory, spec["python"], report)
        index = json.dumps(inventory, sort_keys=True).encode()
        (folder / INDEX).write_bytes(index)
        binding.update(mode="wheels", digest=sha256(index).hexdigest(),
                       python_source=tools["python_source"], uv_source=tools["uv_source"])
    else:
        raise ValueError("invalid VCC runtime selection")
    _save(folder / "receipt.json", binding)
    _environment(data, binding)
    return binding


def apply(data: Path, plan_dict: dict, probe, *, python=None, uv=None, report=None, dependency_of=None) -> dict:
    if not isinstance(plan_dict, dict) or not isinstance(plan_dict.get("path"), str):
        raise ValueError("invalid installation plan")
    with lock(data), ExitStack() as staging:
        with _source(Path(plan_dict["path"]).absolute()) as source:
            if report:
                report("verify", "Checking package SHA-256")
            checked = source.inspect()
            manifest = source.manifest
            if manifest.get("kind") == "runtime":
                raise ValueError("cannot activate a runtime as an engine")
            if manifest["format"] == 2:
                checked.update(requirements=manifest["runtime"], resources=manifest["resources"],
                               runtime_state=plan_dict.get("runtime_state"), runtime=plan_dict.get("runtime"))
                if manifest["engine"] != "vcc" or "engine_id" in plan_dict:
                    checked["engine_id"] = manifest["engine"]
                if manifest["engine"] == "rvc-hybrid" and ("hybrid_variant" in plan_dict or hybrid_variants(manifest["version"])):
                    checked["hybrid_variant"] = manifest["profile"]
            if checked != plan_dict:
                raise ValueError("installation plan does not match package")
            state = _state(data)
            current = _records(state).get(manifest["engine"], {}).get("current")
            if dependency_of:
                if not current or dependency_of != current["sha256"] or current["version"] != manifest["version"]:
                    raise ValueError("Installed engine changed. Refresh Components.")
                with _source(_location(data, current), installed=True) as prior:
                    def code(files):
                        return {k: v for k, v in files.items()
                                if not k.startswith("wheels/") and k != lock_file(manifest["engine"])}
                    if prior.inspect()["sha256"] != current["manifest"] or code(prior.files) != code(source.files):
                        raise ValueError("Dependency update cannot replace worker code")
            same = current and current["sha256"] == checked["sha256"]
            repair = False
            if current:
                # Neither reinstall nor a same-lock upgrade should retain a
                # broken installation as the rollback target.
                replacement = (checked.get("runtime_state") in ("available", "wheels")
                               and current.get("runtime", {}).get("spec") == manifest.get("runtime"))
                # Reusing a verified environment says nothing about the worker
                # payload. Check its full inventory before rejecting a reinstall.
                # _prepare_environment verifies the shared runtime before use.
                # A repack of the same manifest can have a different ZIP digest
                # (for example, its timestamps differ). A damaged worker must
                # not displace the last working rollback in that case either.
                reinstall = (checked.get("runtime_state") == "reused"
                             and (same or current["manifest"] == sha256(source.header).hexdigest()))
                try:
                    if reinstall:
                        _verified(data, current, verify_runtime=False)
                    _plugin(data, current, verify=replacement)
                except FileNotFoundError:
                    repair = True
                except ValueError:
                    if not (replacement or reinstall):
                        raise
                    repair = True
            if same and not repair:
                raise RuntimeError(f"this {manifest['engine']} package is already installed")
            folder = _candidate(data, "plugins", staging)
            item = dict(id=folder.name, version=checked["version"], engine_id=manifest["engine"],
                        sha256=checked["sha256"], manifest=sha256(source.header).hexdigest())
            if manifest["engine"] == "rvc-hybrid":
                item["profile"] = manifest["profile"]
            if report:
                report("extract", f'{manifest["engine"]} {manifest["version"]}')
            _extract(source, folder, checked["size"])
        if manifest["format"] == 2:
            item["runtime"] = _prepare_environment(data, staging, manifest, folder / "p", checked,
                                                   python=python, uv=uv, report=report)
            item["resources"] = manifest["resources"]
        _save(folder / "receipt.json", item)
        if report:
            report("probe", "Checking Host / Worker IPC")
        result = _activate(data, item, probe, repair=repair,
                           keep_active=_engine(state["current"]) if current else None)
        staging.pop_all()
        return result


def _verified(data, item, *, verify_runtime=True):
    folder = _location(data, item)
    with _source(folder, installed=True) as source:
        if (source.inspect()["sha256"] != item["manifest"] or source.manifest["engine"] != _engine(item)
                or (_engine(item) == "rvc-hybrid" and source.manifest["profile"] != item["profile"])):
            raise ValueError("installed manifest checksum mismatch")
        source.verify()
        if source.manifest["format"] == 2:
            if item.get("runtime", {}).get("spec") != source.manifest["runtime"]:
                raise ValueError("installed runtime does not match engine")
            _environment(data, item["runtime"], verify=verify_runtime)
    return folder


def rollback(data: Path, probe, engine=None) -> dict:
    """Restore one engine and its settings without selecting an inactive engine."""
    with lock(data):
        state = _state(data)
        active_id = _engine(state["current"])
        record = _records(state).get(engine or active_id)
        if not record or record["previous"] is None:
            raise RuntimeError("no previous engine installation")
        item = record["previous"]
        _verified(data, item)
        return _activate(data, item, probe, rollback=True, keep_active=active_id)
