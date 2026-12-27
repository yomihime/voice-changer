"""The VCC Worker's private, lease-scoped desktop model library."""

import asyncio
import base64
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import secrets
import shutil
import stat
import tempfile

from starlette.requests import Request
from starlette.responses import JSONResponse

from const import MAX_SLOT_NUM
from voice_changer.model_families import FAMILIES, ModelFamily, model_formats, rvc


CHUNK = 1024**2
SIZES = {"model": 512 * CHUNK, "index": 2048 * CHUNK, "icon": 4 * CHUNK, "params": CHUNK,
         "calibration": 16 * CHUNK}
SUFFIXES = {"model": {"." + ext for adapter in FAMILIES.values() for ext in adapter.formats},
            "index": {".index"}, "icon": {".png", ".jpg", ".jpeg", ".bmp"}, "calibration": {".wav"}}


class LibraryError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status


def require(valid, code="invalid_request", status=400):
    if not valid:
        raise LibraryError(code, status)


def slot_number(value):
    require(type(value) is int and 0 <= value < MAX_SLOT_NUM)
    return value


def filename(kind, name, *, importing=False):
    require(isinstance(name, str) and 0 < len(name.encode()) <= (200 if importing else 255)
            and name == name.strip() and not name.startswith(".")
            and not any(c in '<>:"/\\|?*' or ord(c) < 32 or ord(c) == 127 for c in name)
            and not PureWindowsPath(name).is_reserved()
            and (not importing or Path(name).suffix.lower() in SUFFIXES[kind]), "invalid_file")
    return name


def metadata(data):
    name, description = data.get("name"), data.get("description")
    require(isinstance(name, str) and 0 < len(name.strip()) <= 128
            and isinstance(description, str) and len(description) <= 2048
            and all(ord(c) >= 32 and ord(c) != 127 for c in name)
            and all(c in "\t\r\n" or ord(c) >= 32 and ord(c) != 127 for c in description),
            "invalid_metadata")
    return {"name": name.strip(), "description": description}


def inspect_icon(path):
    from PIL import Image

    expected = {".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP", ".png": "PNG"}
    with Image.open(path, formats=[expected[path.suffix.lower()]]) as image:
        if max(image.size) > 4096 or image.width * image.height > 8388608:
            raise ValueError("Oversized cover")
        image.verify()
    with Image.open(path, formats=[expected[path.suffix.lower()]]) as image:
        image.load()


def safe_stat(path, *, folder=False):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
            "invalid_file")
    return info


@dataclass
class Slot:
    folder: Path
    params: dict
    revision: str
    files: dict

    def describe(self, backend):
        model = self.files.get("model")
        require(model and model.is_file(), "invalid_file")
        indexed = "index" in self.files and self.files["index"].is_file()
        return FAMILIES[self.params["voiceChangerType"]].describe(self.params, indexed, backend)


def snapshot(root, number):
    """Identify an observed slot, including same-name file replacement."""
    folder = root / str(slot_number(number))
    safe_stat(root, folder=True)
    safe_stat(folder, folder=True)
    config = folder / "params.json"
    require(safe_stat(config).st_size <= SIZES["params"], "invalid_file")
    raw = config.read_bytes()
    params = json.loads(raw)
    require(isinstance(params, dict) and isinstance(params.get("voiceChangerType"), str)
            and params["voiceChangerType"] in FAMILIES, "unsupported_model")
    digest = hashlib.sha256(raw)
    digest.update(str(number).encode())
    files = {"params": config}
    for kind in ("model", "index", "icon"):
        name = params.get(kind + "File")
        if name:
            # Older slots sometimes store a full path. As in the RVC
            # pipeline, resolve only the leaf under the registered slot.
            require(isinstance(name, str), "invalid_file")
            files[kind] = folder / filename(kind, PureWindowsPath(name).name)
    observed = list(files.values())
    if params.get("hybridFile"):
        require(params["voiceChangerType"] == "RVC" and "model" in files
                and params["hybridFile"] == files["model"].with_suffix(".hybrid.onnx").name,
                "invalid_file")
        observed.append(folder / params["hybridFile"])
    for path in observed:
        try:
            info = safe_stat(path)
            digest.update(str((info.st_ino, info.st_mtime_ns, info.st_size)).encode())
        except FileNotFoundError:
            digest.update(b"missing")
    return Slot(folder, params, digest.hexdigest(), files)


def add_revisions(model_dir, slots, backend="legacy", params=None):
    for slot in slots:
        family = slot.get("voiceChangerType")
        if isinstance(family, str) and family in FAMILIES:
            slot.pop("descriptor", None)
            slot["revision"] = ""
            try:
                current = snapshot(Path(model_dir), slot["slotIndex"])
                slot["revision"] = current.revision
                slot["descriptor"] = current.describe(backend)
                if getattr(params, "official_only", False) is True:
                    descriptor = slot["descriptor"]
                    descriptor["backends"] = [b for b in descriptor["backends"] if b == "official"]
                    descriptor["convertTo"] = []
                if params is not None and family == "RVC" and backend == "legacy":
                    from voice_changer.RVC.embedder.profiles import options
                    slot["embedderOptions"] = options(params, slot.get("embChannels"))
            except (LibraryError, OSError, ValueError, TypeError, KeyError):
                # A legacy slot may have unsupported assets. Do not make
                # the entire catalog or audio unavailable in this case.
                continue


def save_params(folder, params):
    # A failed write must not truncate the catalog entry.
    temporary = folder / (secrets.token_hex(16) + ".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(params, stream, indent=4, ensure_ascii=False, allow_nan=False)
    temporary.replace(folder / "params.json")


def relocate(slot, number, destination, target):
    """Follow an explicit move across engines. A reused slot must not inherit a saved selection."""
    root = slot.folder.parent
    updates = []
    if root.name == "model_dir":
        for name in ("stored_setting.json", "stored_setting.rvc-official.json", "stored_setting.rvc-hybrid.json"):
            path = root.parent / name
            try:
                require(safe_stat(path).st_size <= SIZES["params"], "invalid_file")
                raw = path.read_bytes()
            except FileNotFoundError:
                continue
            prefs = json.loads(raw)
            require(isinstance(prefs, dict), "invalid_file")
            saved = prefs.get("modelSlotIndex")
            if type(saved) not in (str, int) or not str(saved).isdecimal() or int(saved) % 1000 != number:
                continue
            if target is None:
                del prefs["modelSlotIndex"]
            else:
                prefs["modelSlotIndex"] = target
            updates.append((path, raw, json.dumps(prefs, ensure_ascii=False, allow_nan=False).encode()))

    def replace(path, expected, body):
        temporary = path.with_name(secrets.token_hex(16) + ".tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(body)
            safe_stat(path)
            require(path.read_bytes() == expected, "slot_changed", 409)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    applied = []
    try:
        for path, old, new in updates:
            replace(path, old, new)
            applied.append((path, old, new))
        # On Windows rename is atomic and never overwrites a directory.
        slot.folder.rename(destination)
    except BaseException:
        for path, old, new in reversed(applied):
            replace(path, new, old)
        raise


@dataclass
class Upload:
    lease: str
    id: str
    slot: int
    revision: str | None
    stage: tempfile.TemporaryDirectory
    files: dict
    sizes: dict
    family: ModelFamily
    calibration: bytearray = field(default_factory=bytearray)


class ModelLibrary:
    def __init__(self, manager):
        self.manager = manager
        self.root = Path(manager.params.model_dir).absolute()
        self.upload = None

    async def handle(self, scope, receive, send, lease):
        request = Request(scope, receive)
        try:
            require(request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json")
            body = bytearray()
            async for chunk in request.stream():
                require(len(chunk) + len(body) <= 2 * CHUNK)
                body.extend(chunk)
            result = await asyncio.to_thread(self.execute, lease, json.loads(body))
            response = JSONResponse({"ok": True, **result}, headers={"Cache-Control": "no-store"})
        except LibraryError as exc:
            response = JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)
        except (ValueError, TypeError, RecursionError):
            response = JSONResponse({"error": {"code": "invalid_request"}}, status_code=400)
        except OSError:
            response = JSONResponse({"error": {"code": "storage_error"}}, status_code=500)
        await response(scope, receive, send)

    def execute(self, lease, data):
        require(isinstance(data, dict))
        with self.manager._model_registration_lock:
            device = self.manager.serverDevice
            require(not getattr(self.manager, "_shared_active", False), "busy", 409)
            require(not (device.settings.serverAudioStated or device._active_streams
                         or device._device_owns_audio), "busy", 409)
            if self.upload and self.upload.lease != lease:
                self.discard()
            op = data.get("op")
            if op == "begin":
                return self.begin(lease, data)
            if op in ("chunk", "commit", "abort"):
                upload = self.upload
                require(upload and data.get("id") == upload.id, "upload_expired", 409)
                if op == "chunk":
                    return self.chunk(upload, data)
                try:
                    if op == "commit":
                        self.commit(upload, data)
                    return {}
                finally:
                    self.discard()

            require(op in ("move", "delete", "edit", "export", "read", "convert", "embedder"))
            number = slot_number(data.get("slot"))
            slot = self.current(number, data.get("revision"))
            if op in ("export", "read"):
                return self.export(slot, data)
            if op == "embedder":
                self.change_embedder(number, slot, data)
            elif op == "convert":
                self.convert(slot, data)
            elif op == "edit":
                self.edit(slot, data)
            else:
                self.inactive(number)
                if op == "move":
                    destination = self.empty(slot_number(data.get("target")))
                else:
                    trash = self.root.with_name(f".{self.root.name}-trash")
                    trash.mkdir(exist_ok=True)
                    safe_stat(trash, folder=True)
                    destination = trash / f"{number}-{secrets.token_hex(16)}"
                relocate(slot, number, destination, data["target"] if op == "move" else None)
            self.reload()
            return {}

    def reload(self):
        self.manager.modelSlotManager.getAllSlotInfo(reload=True)

    def change_embedder(self, number, slot, data):
        from voice_changer.RVC.embedder.profiles import options

        require("override_embedder" in data)
        key = data["override_embedder"]
        wrapper = self.manager.voiceChanger
        voice = getattr(wrapper, "voiceChanger", None)
        require(slot.params["voiceChangerType"] == "RVC" and voice is not None and
                self.manager.settings.modelSlotIndex == number and not self.manager.settings.passThrough
                and getattr(getattr(voice, "slotInfo", None), "slotIndex", None) == number,
                "embedder_inactive", 409)
        require(key is None or key in options(self.manager.params, voice.slotInfo.embChannels),
                "embedder_incompatible", 422)

        def persist():
            self.current(number, slot.revision)
            save_params(slot.folder, {**slot.params, "override_embedder": key})

        try:
            with wrapper._processing_lock:
                voice.change_embedder(key, persist)
                wrapper.reset_stream()
        except (LibraryError, OSError):
            raise
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("RVC embedder validation failed")
            raise LibraryError("embedder_failed", 422) from exc

    def inactive(self, number):
        voice = getattr(self.manager.voiceChanger, "voiceChanger", None)
        loaded = getattr(getattr(voice, "slotInfo", None), "slotIndex", None)
        require(number not in (self.manager.settings.modelSlotIndex, loaded), "active_model", 409)

    def empty(self, number):
        if self.manager.voiceChanger is not None:
            self.inactive(number)
        safe_stat(self.root, folder=True)
        destination = self.root / str(number)
        require(not os.path.lexists(destination), "slot_occupied", 409)
        return destination

    def current(self, number, revision):
        try:
            slot = snapshot(self.root, number)
        except FileNotFoundError:
            raise LibraryError("slot_changed", 409) from None
        require(revision == slot.revision, "slot_changed", 409)
        return slot

    def discard(self):
        if self.upload:
            self.upload.stage.cleanup()
            self.upload = None

    def beatrice_enabled(self):
        return "BeatriceV2" in model_formats()

    def begin(self, lease, data):
        number, files = slot_number(data.get("slot")), data.get("files")
        family = data.get("family", "RVC")
        require(isinstance(family, str) and family in FAMILIES, "unsupported_model")
        require(isinstance(files, list) and 1 <= len(files) <= 3)
        names, sizes = {}, {}
        for entry in files:
            require(isinstance(entry, dict))
            kind, size = entry.get("kind"), entry.get("size")
            require(isinstance(kind, str) and kind in SUFFIXES and kind not in names
                    and type(size) is int and 0 < size <= SIZES[kind], "invalid_file")
            names[kind] = filename(kind, entry.get("name"), importing=True)
            sizes[kind] = size
        revision = data.get("revision")
        if "calibration" in names:
            require(set(names) == {"calibration"} and family == "RVC", "invalid_calibration")
            require(self.current(number, revision).params["voiceChangerType"] == family, "unsupported_model")
        elif set(names) == {"icon"}:
            self.current(number, revision)
        else:
            require("model" in names and revision is None)
            require(Path(names["model"]).suffix.lower()[1:] in FAMILIES[family].formats, "unsupported_model")
            if family == "BeatriceV2":
                require(self.beatrice_enabled(), "beatrice_unavailable")
                require(sizes["model"] <= 384 * CHUNK, "invalid_file")
                require("index" not in names, "invalid_index")
            self.empty(number)
        self.discard()
        stage = tempfile.TemporaryDirectory(dir=self.root.parent, prefix=f".{self.root.name}-stage-")
        paths = {kind: Path(stage.name) / name for kind, name in names.items()}
        self.upload = Upload(lease, secrets.token_hex(16), number, revision, stage, paths, sizes, FAMILIES[family])
        for kind, path in paths.items():
            if kind != "calibration":
                path.touch(exist_ok=False)
        return {"id": self.upload.id}

    @staticmethod
    def chunk(upload, data):
        kind, offset, encoded = data.get("kind"), data.get("offset"), data.get("data")
        require(isinstance(kind, str) and kind in upload.files and type(offset) is int
                and isinstance(encoded, str) and 0 < len(encoded) <= 4 * ((CHUNK + 2) // 3))
        part = base64.b64decode(encoded, validate=True)
        path = upload.files[kind]
        size = len(upload.calibration) if kind == "calibration" else safe_stat(path).st_size
        require(0 < len(part) <= CHUNK and offset == size
                and offset + len(part) <= upload.sizes[kind])
        if kind == "calibration":
            # A disconnected client must not leave a partial WAV on disk.
            upload.calibration.extend(part)
        else:
            with path.open("ab") as stream:
                stream.write(part)
        return {"offset": offset + len(part)}

    @staticmethod
    def inspect(files, family, model=None):
        kind = "icon"
        try:
            if "icon" in files:
                inspect_icon(files["icon"])
            if "model" in files and model is None:
                kind = "onnx" if files["model"].suffix.lower() == ".onnx" else "model"
                model = family.inspect_model(files["model"])
            if "index" in files:
                kind = "index"
                family.inspect_retrieval(files["index"], model)
            if model and "icon" in files:
                model.iconFile = files["icon"].name
            return model
        except Exception as exc:
            raise LibraryError("invalid_" + kind) from exc

    def prepare_slot(self, files, model):
        """Keep the imported file canonical. A derived graph is rebuildable."""
        params = asdict(model)
        if (params.get("voiceChangerType") != "RVC" or model.samplingRate not in (32000, 40000, 48000)
                or model.embChannels != 768 or model.embOutputLayer != 12
                or model.useFinalProj or (not model.isONNX and not getattr(model, "can_prepare_stream", False))
                or (model.isONNX and (model.precision != "fp32" or not model.f0
                                      or model.samplingRate not in (40000, 48000)))):
            return params
        from voice_changer.RVC.onnx_tools import convert_onnx, inspect_onnx
        from voice_changer.RVC.stream_graph import prepare_stream_graph
        source = files["model"]
        destination = source.with_suffix(".hybrid.onnx")
        with tempfile.TemporaryDirectory(dir=source.parent) as temp:
            graph = source
            if not model.isONNX:
                graph = Path(temp) / "export.onnx"
                convert_onnx(source, graph, "fp32")
            try:
                if model.f0 and model.samplingRate in (40000, 48000):
                    prepare_stream_graph(graph, destination)
                else:
                    graph.rename(destination)
            except ValueError:
                # An already prepared graph or an alternative ONNX export can
                # still be played directly, without an additional cache file.
                if model.isONNX and not destination.exists():
                    return params
                raise
            require(0 < safe_stat(destination).st_size <= SIZES["model"], "invalid_onnx")
            inspect_onnx(destination, hybrid=True)
            params["hybridFile"] = destination.name
            if model.f0 and model.samplingRate == 40000:
                params["hybridGrid"] = 1
        return params

    def commit(self, upload, data):
        files = upload.files
        if "calibration" in files:
            require(data.get("precision") == "int8", "invalid_calibration")
            require(len(upload.calibration) == upload.sizes["calibration"], "incomplete_upload")
            slot = self.current(upload.slot, upload.revision)
            with files["calibration"].open("xb") as stream:
                stream.write(upload.calibration)
            upload.calibration.clear()
            self.convert(slot, {**data, "slot": upload.slot}, calibration=files["calibration"])
            self.reload()
            return
        require(all(safe_stat(path).st_size == upload.sizes[kind] for kind, path in files.items()),
                "incomplete_upload")
        fields = metadata(data)
        model = self.inspect(files, upload.family)
        if "model" in files:
            folder = Path(upload.stage.name)
            if getattr(self.manager.params, "official_only", False) is True:
                require(upload.family is rvc and (not model.isONNX or rvc.official_onnx(asdict(model))),
                        "unsupported_model")
            try:
                params = self.prepare_slot(files, model)
            except (ValueError, RuntimeError, KeyError, ImportError, OSError) as exc:
                raise LibraryError("pth_export_failed" if not model.isONNX else "invalid_onnx", 422) from exc
            save_params(folder, {**params, **fields})
            folder.rename(self.empty(upload.slot))
        else:
            slot = self.current(upload.slot, upload.revision)
            self.edit(slot, data, files["icon"])
        self.reload()

    def convert(self, slot, data, *, calibration=None):
        target, precision = slot_number(data.get("target")), data.get("precision")
        require(precision in ("fp16", "fp32", "int8"))
        require((precision == "int8") == (calibration is not None), "invalid_calibration")
        self.empty(target)
        voice = getattr(self.manager.voiceChanger, "voiceChanger", None)
        backend = getattr(getattr(voice, "settings", None), "rvcBackend",
                          getattr(self.manager, "stored_setting", {}).get("rvcBackend", "legacy"))
        try:
            descriptor = slot.describe(backend)
        except ValueError:
            raise LibraryError("unsupported_model") from None
        require(precision in descriptor["convertTo"], "unsupported_model")
        family = FAMILIES[slot.params["voiceChangerType"]]
        if calibration is not None:
            require(family is rvc, "unsupported_model")
            try:
                rvc.validate_calibration(calibration)
            except ValueError as exc:
                raise LibraryError("invalid_calibration") from exc
        source = slot.files["model"]
        suffix = f" (ONNX {precision.upper()})"
        name = slot.params.get("name") or source.stem
        require(isinstance(name, str), "invalid_metadata")
        fields = metadata({"name": name.strip()[:128 - len(suffix)] + suffix,
                           "description": slot.params.get("description", "")})
        # The source and runtime stay in place. Only publish the reviewed
        # staging directory, on the same volume, after checking both slots again.
        with tempfile.TemporaryDirectory(dir=self.root.parent, prefix=f".{self.root.name}-stage-") as stage:
            folder = Path(stage)
            output = folder / filename("model", source.with_suffix(".onnx").name)
            files = {"model": output}
            for entry in self.manifest(slot.files):
                kind = entry["kind"]
                if kind in ("index", "icon"):
                    path = files[kind] = folder / entry["name"]
                    with slot.files[kind].open("rb") as src, path.open("xb") as dst:
                        shutil.copyfileobj(src, dst, CHUNK)
                    require(safe_stat(path).st_size == entry["size"], "slot_changed", 409)
            try:
                kwargs = {"calibration": calibration} if calibration else {}
                model = family.convert(source, output, precision, slot.params, **kwargs)
                require(0 < safe_stat(output).st_size <= SIZES["model"])
                require(set(folder.iterdir()) == set(files.values()))
            except Exception as exc:
                raise LibraryError("conversion_failed") from exc
            self.inspect(files, family, model)
            save_params(folder, {**asdict(model), **fields})
            self.current(data["slot"], slot.revision)
            folder.rename(self.empty(target))

    @staticmethod
    def edit(slot, data, icon=None):
        fields = metadata(data)
        require(type(data.get("removeIcon", False)) is bool)
        if icon:
            name = "cover-" + secrets.token_hex(12) + icon.suffix.lower()
            icon.rename(slot.folder / name)
            fields["iconFile"] = name
        elif data.get("removeIcon"):
            fields["iconFile"] = ""
        # Keep the previous file and all unknown legacy metadata.
        save_params(slot.folder, {**slot.params, **fields})

    @staticmethod
    def manifest(resources):
        files = []
        for kind, path in resources.items():
            require(kind == "params" or path.suffix.lower() in SUFFIXES[kind], "invalid_file")
            try:
                size = safe_stat(path).st_size
            except FileNotFoundError:
                raise LibraryError("invalid_file") from None
            require(0 < size <= SIZES[kind], "invalid_file")
            files.append({"kind": kind, "name": path.name, "size": size})
        return files

    @staticmethod
    def export(slot, data):
        require("model" in slot.files, "invalid_file")
        only_model = data.get("onlyModel", False)
        require(type(only_model) is bool)
        resources = {"model": slot.files["model"]} if only_model else slot.files
        files = ModelLibrary.manifest(resources)
        if data["op"] == "export":
            return {"files": files}
        kind, offset = data.get("kind"), data.get("offset")
        require(isinstance(kind, str) and kind in resources and type(offset) is int)
        with resources[kind].open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            require(0 <= offset < size)
            stream.seek(offset)
            block = stream.read(CHUNK)
            require(len(block) == min(size - offset, CHUNK), "slot_changed", 409)
            return {"data": base64.b64encode(block).decode("ascii")}
