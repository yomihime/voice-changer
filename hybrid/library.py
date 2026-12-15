"""Lease-scoped subset of the desktop library for the standalone Hybrid Worker."""

from importlib.util import find_spec
import json
from pathlib import Path
import sys
from types import SimpleNamespace

# Use the bundled source tree, never the data directory or a user-supplied path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from voice_changer.model_library import (
    LibraryError, ModelLibrary, SIZES, SUFFIXES, metadata, require, safe_stat, snapshot,
)


CAN_IMPORT = find_spec("onnx") is not None
CAN_UPLOAD_ICON = find_spec("PIL") is not None


class Library(ModelLibrary):
    def __init__(self, transport):
        self.transport = transport
        self.runtime = transport.runtime
        # Hybrid has neither a Server Device nor a second loaded VCC voice.
        super().__init__(SimpleNamespace(
            params=SimpleNamespace(model_dir=self.runtime.root),
            _model_registration_lock=transport.lock,
            serverDevice=SimpleNamespace(settings=SimpleNamespace(serverAudioStated=False),
                                         _active_streams=False, _device_owns_audio=False),
            voiceChanger=None,
        ))

    def execute(self, identity, data):
        writer, lease = identity
        t = self.transport
        with t.lock:
            require(writer > t.writer or (writer == t.writer and lease == t.lease), "stale_session", 409)
            require(writer > t.writer or not t.epoch, "busy", 409)
            t.writer, t.lease, t.epoch = writer, lease, None
            require(isinstance(data, dict) and data.get("op") in (
                "begin", "chunk", "commit", "abort", "edit", "export", "read", "move", "delete"
            ), "unsupported_model")
            return super().execute(lease, data)

    def begin(self, lease, data):
        require(data.get("family", "RVC") == "RVC", "unsupported_model")
        files = data.get("files")
        require(isinstance(files, list))
        for item in files:
            require(isinstance(item, dict))
            kind = item.get("kind")
            require(kind in ("model", "index", "icon"), "unsupported_model")
            if kind == "model":
                name = item.get("name")
                require(CAN_IMPORT and isinstance(name, str) and Path(name).suffix.lower() == ".onnx",
                        "hybrid_incompatible")
            if kind == "icon":
                require(CAN_UPLOAD_ICON, "invalid_icon")
        return super().begin(lease, data)

    @staticmethod
    def inspect(files, family, model=None):
        slot = ModelLibrary.inspect(files, family, model)
        if slot:
            require(slot.isONNX and slot.f0 and slot.samplingRate == 48000 and slot.embChannels == 768
                    and slot.embOutputLayer == 12 and not slot.useFinalProj
                    and slot.version in ("v2.1", "v2.2"), "hybrid_incompatible")
        return slot

    def inactive(self, number):
        require(number != self.runtime.slot, "active_model", 409)

    def empty(self, number):
        self.inactive(number)
        self.root.mkdir(exist_ok=True)
        return super().empty(number)

    def current(self, number, revision):
        # An unsupported slot is occupied but never managed through Hybrid,
        # even when a caller knows its revision from another Worker.
        require(number in self.runtime.slots, "hybrid_incompatible", 409)
        require(self.runtime.slots[number].metadata["revision"] == revision, "slot_changed", 409)
        return super().current(number, revision)

    @staticmethod
    def edit(slot, data, icon=None):
        # Pretty-printing a legacy file or adding a cover can exceed the
        # reader's 1 MiB limit. Check before moving the image or writing JSON.
        fields = metadata(data)
        if icon:
            fields["iconFile"] = "cover-" + "0"*24 + icon.suffix.lower()
        elif data.get("removeIcon"):
            fields["iconFile"] = ""
        text = json.dumps({**slot.params, **fields}, indent=4, ensure_ascii=False, allow_nan=False)
        require(len(text.encode()) + text.count("\n") <= SIZES["params"], "invalid_metadata")
        ModelLibrary.edit(slot, data, icon)

    def reload(self):
        runtime = self.runtime
        active = runtime.slots.get(runtime.slot)
        runtime._take_standby()
        runtime.refresh_catalog()
        if active is not None:
            refreshed = runtime.slots.get(runtime.slot)
            if not refreshed or refreshed.assets != active.assets:
                # An external replacement must not acquire the identity and
                # cached inference state of the already loaded model.
                runtime.close()
                runtime.slot = -1
                runtime.error = "slot_changed"
        runtime.publish()

    def cover(self, path):
        try:
            _, _, number, name = path.split("/")
            slot = self.runtime.slots[int(number)]
            if str(slot.number) == number and name and name == slot.metadata["iconFile"]:
                current = self.current(slot.number, slot.metadata["revision"])
                asset = current.files["icon"]
                if asset.suffix.lower() in SUFFIXES["icon"] and safe_stat(asset).st_size <= SIZES["icon"]:
                    with asset.open("rb") as image:
                        content = image.read(SIZES["icon"] + 1)
                    if len(content) <= SIZES["icon"]:
                        return content
        except (KeyError, OSError, ValueError, RecursionError, LibraryError):
            pass
        return None
