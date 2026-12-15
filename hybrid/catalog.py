"""Local model_dir entries playable and manageable by Hybrid."""

from dataclasses import dataclass
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from uuid import uuid4

if __package__:
    from .library import LibraryError, SUFFIXES, safe_stat, snapshot
else:
    from library import LibraryError, SUFFIXES, safe_stat, snapshot


INDEX_AVAILABLE = find_spec("faiss") is not None
SETTINGS = "stored_setting.rvc-hybrid.json"


def _settings(path):
    try:
        if safe_stat(path).st_size > 65536:
            raise ValueError("Oversized Hybrid settings")
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Invalid Hybrid settings")
    return data


def preferred_slot(data, slots):
    try:
        saved = _settings(data / SETTINGS).get("modelSlotIndex")
        if type(saved) is int and saved in slots:
            return saved
    except (ValueError, RecursionError, LibraryError, OSError):
        print("Hybrid settings unreadable. Using first compatible slot.", file=sys.stderr)
    return min(slots, default=None)


def remember_slot(data, number):
    # A read-only or damaged preference file must not invalidate a live switch.
    path = data / SETTINGS
    temporary = data / (SETTINGS + "." + uuid4().hex + ".tmp")
    try:
        settings = _settings(path)
        settings["modelSlotIndex"] = number
        raw = json.dumps(settings, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > 65536:
            raise ValueError("Oversized Hybrid settings")
        with temporary.open("xb") as out:
            out.write(raw)
        temporary.replace(path)
    except (ValueError, RecursionError, LibraryError, OSError):
        print("Could not save Hybrid slot. Existing settings kept.", file=sys.stderr)


@dataclass(frozen=True)
class Slot:
    number: int
    model: Path
    index: Path | None
    metadata: dict
    assets: tuple


def _asset(entry, kind, extensions):
    path = entry.files[kind]
    if path.name != entry.params[kind + "File"] or path.suffix.lower() not in extensions:
        raise ValueError("Invalid slot filename")
    if not safe_stat(path).st_size:
        raise ValueError("Empty asset")
    return path


def _label(value, fallback="", limit=128):
    if isinstance(value, str) and value and len(value) <= limit and value.isprintable():
        return value
    return fallback


def read_slot(root, number):
    if not 0 <= number < 500:
        raise ValueError("Invalid slot number")
    try:
        entry = snapshot(root, number)
    except LibraryError as exc:
        raise ValueError("Invalid slot") from exc
    data = entry.params
    if (not isinstance(data, dict) or data.get("voiceChangerType") != "RVC"
            or data.get("version") not in ("v2", "v2.0", "v2.1", "v2.2")
            or data.get("samplingRate") != 48000 or data.get("isONNX") is not True
            or data.get("f0") is not True or data.get("embChannels", 768) != 768
            or data.get("embOutputLayer", 12) != 12 or data.get("useFinalProj", False) is not False):
        raise ValueError("Unsupported RVC slot")
    model = _asset(entry, "model", {".onnx"})
    icon = _asset(entry, "icon", SUFFIXES["icon"]) if "icon" in entry.files else None
    index = None
    parameters = ["pitch", "rms_mix"]
    if data.get("indexFile") not in ("", None):
        index = _asset(entry, "index", {".index"})
        if INDEX_AVAILABLE:
            parameters.extend(["index", "protect"])
    speakers = data.get("speakers") or {"0": "target"}
    if (not isinstance(speakers, dict) or len(speakers) > 256
            or any(str(i) not in speakers for i in range(len(speakers)))):
        raise ValueError("Invalid speaker map")
    if len(speakers) > 1:
        parameters.append("speaker")
    name, description = data.get("name", ""), data.get("description", "")
    if (not isinstance(name, str) or len(name) > 128 or not isinstance(description, str)
            or len(description) > 2048):
        raise ValueError("Invalid metadata")
    (name + description).encode("utf-8")
    assets = []
    for path in (model, index):
        if path:
            info = safe_stat(path)
            assets.append((path, info.st_ino, info.st_size, info.st_mtime_ns))
    return Slot(number, model, index, {
        "slotIndex": number, "voiceChangerType": "RVC", "samplingRate": 48000,
        "modelFile": model.name, "indexFile": index.name if index else "",
        "name": name or model.stem, "description": description, "iconFile": icon.name if icon else "",
        "speakers": {key: _label(value, "#" + key) for key, value in speakers.items()},
        "isONNX": True, "f0": True, "embChannels": 768, "embOutputLayer": 12, "useFinalProj": False,
        "revision": entry.revision,
        "descriptor": {
            "family": "RVC", "format": "onnx", "version": data["version"],
            "precision": _label(data.get("precision")), "backends": ["hybrid"], "parameters": parameters,
        },
    }, tuple(assets))


def occupied(root):
    try:
        safe_stat(root, folder=True)
        names = {entry.name for entry in root.iterdir()}
    except (OSError, LibraryError):
        return []
    return [number for number in range(500) if str(number) in names]


def discover(root, numbers=None):
    slots = {}
    for number in occupied(root) if numbers is None else numbers:
        try:
            slots[number] = read_slot(root, number)
        except (OSError, ValueError, KeyError, RecursionError, LibraryError):
            # A bad or incomplete slot must not block other models.
            continue
    return slots
