"""Validate a Beatrice rc.0 model archive. No code or paths from an archive are loaded."""

from functools import lru_cache
from pathlib import Path, PureWindowsPath
import stat
import tempfile
import tomllib
import zipfile

from data.ModelSlot import BeatriceV2ModelSlot


formats = ("zip",)
VERSION = "2.0.0-rc.0"
WEIGHTS = {
    "phone_extractor.bin": 7244608,
    "pitch_estimator.bin": 3499136,
    "waveform_generator.bin": 7921664,
    "embedding_setter.bin": 264192,
}
EMBEDDINGS = "speaker_embeddings.bin"
MIB = 1024 * 1024
NATIVE = "beatrice"
OPEN = "beatrice-open"


@lru_cache(maxsize=1)
def _open_stream():
    # Optional CPU runtime. Importing the module never loads a model.
    try:
        from voice_changer.Beatrice.open_stream import Stream
    except (ImportError, OSError):
        return None
    return Stream


def backends():
    from voice_changer.Beatrice import stream
    engines = [OPEN] if _open_stream() is not None else []
    if stream.available():
        engines.append(NATIVE)
    return engines


def available():
    return bool(backends())


def preferred(saved=None):
    engines = backends()
    if saved in engines:
        return saved
    return engines[0] if engines else ""


def create_stream(backend, folder, speaker=0, pitch=0):
    if backend == OPEN:
        factory = _open_stream()
        if factory is not None:
            return factory(folder, speaker, pitch)
    elif backend == NATIVE:
        from voice_changer.Beatrice.stream import Stream
        return Stream(folder, speaker, pitch)
    raise RuntimeError("Unavailable Beatrice backend")


def describe(params, indexed, backend):
    if (indexed or params.get("version") != VERSION
            or PureWindowsPath(params["modelFile"]).suffix.lower() != ".zip"):
        raise ValueError("Unsupported Beatrice slot")
    return {
        "family": "BeatriceV2", "format": "zip", "version": VERSION, "precision": "fp32",
        "backends": backends(),
        "parameters": ["pitch", "speaker"], "convertTo": [],
    }


def _check(condition):
    if not condition:
        raise ValueError("Invalid Beatrice rc.0 model")


def _entries(archive):
    items = archive.infolist()
    _check(6 <= len(items) <= 1024 and sum(item.file_size for item in items) <= 384 * MIB)
    names = set()
    config, weights = None, {}
    for item in items:
        name = item.filename
        parts = name.removesuffix("/").split("/")
        mode = stat.S_IFMT(item.external_attr >> 16)
        _check(name == item.orig_filename and "\\" not in name and ":" not in name
               and len(name) <= 512 and not any(ord(c) < 32 for c in name)
               and all(part not in ("", ".", "..") and not part.endswith((" ", ".")) for part in parts)
               and not item.flag_bits & 1 and mode in (0, stat.S_IFREG, stat.S_IFDIR)
               and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
               and name.casefold() not in names)
        names.add(name.casefold())
        if item.is_dir():
            continue
        leaf = parts[-1]
        suffix = Path(leaf).suffix.lower()
        if suffix == ".toml":
            _check(config is None and 0 < item.file_size <= MIB)
            config = item
        elif suffix == ".bin":
            _check((leaf in WEIGHTS or leaf == EMBEDDINGS) and leaf not in weights)
            weights[leaf] = item
        else:
            # Only weights and TOML are read. Portrait and license files stay in the original ZIP.
            _check(suffix in (".png", ".jpg", ".jpeg", ".webp", ".txt", ".md", ".pdf"))
    _check(config is not None and weights.keys() == WEIGHTS.keys() | {EMBEDDINGS})
    prefix = config.filename.rpartition("/")[0]
    _check(all(item.filename.rpartition("/")[0] == prefix for item in weights.values()))
    return config, weights


def unpack(path: Path, folder: Path):
    _check(0 < path.stat().st_size <= 384 * MIB)
    # Bound the central directory before constructing a ZipInfo for every entry.
    with path.open("rb") as data:
        end = zipfile._EndRecData(data)
        _check(end and end[zipfile._ECD_ENTRIES_TOTAL] <= 1024 and end[zipfile._ECD_SIZE] <= 2 * MIB)
        with zipfile.ZipFile(data) as archive:
            config, items = _entries(archive)
            meta = tomllib.loads(archive.read(config).decode("utf-8-sig"))
            header, voices = meta.get("model"), meta.get("voice")
            _check(isinstance(header, dict) and header.get("version") == VERSION
                   and isinstance(voices, dict) and 1 <= len(voices) <= 256)
            speakers = {}
            for i in range(len(voices)):
                voice = voices.get(str(i))
                _check(isinstance(voice, dict))
                name = voice.get("name")
                _check(isinstance(name, str) and 0 < len(name.strip()) <= 128
                       and all(ord(c) >= 32 and ord(c) != 127 for c in name))
                speakers[str(i)] = name.strip()
            sizes = {**WEIGHTS, EMBEDDINGS: 4608 + 229888 * len(voices)}
            for leaf, size in sizes.items():
                item = items[leaf]
                _check(item.file_size == size)
                with archive.open(item) as stream, (folder / leaf).open("xb") as dest:
                    remaining = size
                    while remaining:
                        block = stream.read(min(remaining, MIB))
                        _check(block)
                        dest.write(block)
                        remaining -= len(block)
                    _check(not stream.read(1))
    return speakers


def inspect_model(path):
    with tempfile.TemporaryDirectory() as folder:
        speakers = unpack(path, Path(folder))
        # Validate the weights without requiring the optional native library.
        engine = create_stream(OPEN if _open_stream() is not None else NATIVE, Path(folder))
        try:
            _check(engine.speaker_count == len(speakers))
        finally:
            engine.close()
    return BeatriceV2ModelSlot(modelFile=path.name, speakers=speakers)


def inspect_retrieval(path, model):
    raise ValueError("Beatrice has no retrieval index")


def convert(source, destination, precision, params, calibration=None):
    raise ValueError("Beatrice cannot be exported as RVC")
