"""No devices, network, pretrain files or user model directories."""

import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import faiss
import numpy as np
from PIL import Image
import torch

from data.ModelSlot import RVCModelSlot, loadSlotInfo
from voice_changer.model_families import model_formats
from voice_changer.model_library import CHUNK, LibraryError, ModelLibrary, add_revisions, snapshot
from voice_changer.VoiceChangerManager import VoiceChangerManager


def checkpoint(version="v2", extra=None):
    config = [1025, 32, 192, 192, 768, 2, 6, 3, 0, "1", [3], [[1, 3, 5]],
              [12, 10, 2, 2], 512, [24, 20, 4, 4], 1, 256, 48000]
    weights = {"emb_g.weight": torch.zeros(1, 256),
               "enc_p.emb_phone.weight": torch.zeros(192, 768 if version == "v2" else 256)}
    data = io.BytesIO()
    torch.save({"config": config, "weight": weights, "version": version, "f0": 1, "extra": extra}, data)
    return data.getvalue()


def cover():
    data = io.BytesIO()
    Image.new("RGB", (16, 16)).save(data, "PNG")
    return data.getvalue()


def index(channels=768, *, ivf=False):
    model = faiss.IndexFlatL2(channels)
    vectors = np.zeros((400, channels), dtype="float32")
    if ivf:
        model = faiss.IndexIVFFlat(model, channels, 1)
        model.train(vectors)
    model.add(vectors)
    return bytes(faiss.serialize_index(model))


class NonTensorMetadata:
    """A custom pickle class forbidden by the weights-only loader."""


class ModelLibraryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "model_dir"
        self.root.mkdir()
        self.manager = SimpleNamespace(
            _model_registration_lock=threading.RLock(), modelSlotManager=Mock(),
            voiceChanger=None, params=SimpleNamespace(model_dir=str(self.root)),
            serverDevice=SimpleNamespace(settings=SimpleNamespace(serverAudioStated=0),
                                         _active_streams=(), _device_owns_audio=False),
            settings=SimpleNamespace(modelSlotIndex=-1),
        )
        self.library = ModelLibrary(self.manager)
        self.addCleanup(self.library.discard)

    def command(self, op, **fields):
        return self.library.execute("lease", {"op": op, **fields})

    def stage(self, files, model_name="声.pth", **kwargs):
        names = {"model": model_name, "index": "lookup.index", "icon": "cover.png",
                 "calibration": "calibration.wav"}
        manifest = [{"name": names[k], "size": len(data), "kind": k} for k, data in files.items()]
        identity = self.command("begin", slot=0, files=manifest, **kwargs)["id"]
        for kind, data in files.items():
            for offset in range(0, len(data), CHUNK):
                part = data[offset:offset + CHUNK]
                result = self.command("chunk", id=identity, kind=kind, offset=offset,
                                      data=base64.b64encode(part).decode("ascii"))
                self.assertEqual(result["offset"], offset + len(part))
        return identity

    def commit(self, identity):
        self.command("commit", id=identity, name=" 音声 ", description="sample\nfixture")

    def test_embedder_compatibility(self):
        from voice_changer.RVC.embedder.profiles import APPLIO, KEYS, options, resolve

        params = self.manager.params
        for field in ("hubert_base", "hubert_base_jp", "content_vec_500_onnx", "whisper_tiny"):
            path = self.root / field
            setattr(params, field, str(path))
            path.touch()
        for name in APPLIO:
            folder = self.root / name
            folder.mkdir()
            (folder / "config.json").touch()
            self.assertNotIn(name, options(params, 768))
            (folder / "model.safetensors").touch()
        self.assertEqual(len(KEYS), 9)
        self.assertEqual(options(params, 256), ["hubert_base_l9fp", "contentvec", "hubert_base_japanese_l9fp"])
        self.assertEqual(set(options(params, 768)), {k for k in KEYS if not k.endswith("_l9fp")})
        self.assertFalse(options(params, 512))
        self.assertIsNone(resolve(params, "../hubert_base", 768))
        self.assertTrue(resolve(params, "contentvec", 256).project)
        self.assertFalse(resolve(params, "contentvec", 768).project)

    def test_embedder_requires_active_slot_and_successful_validation(self):
        self.commit(self.stage({"model": checkpoint()}))
        original = snapshot(self.root, 0)
        def apply(key, revision=original.revision):
            self.command("embedder", slot=0, revision=revision, override_embedder=key)

        with self.assertRaisesRegex(LibraryError, "embedder_inactive"):
            apply(None)
        params = self.manager.params
        params.hubert_base = str(self.root / "hubert_base.pt")
        Path(params.hubert_base).touch()
        params.hubert_base_jp = params.content_vec_500_onnx = params.whisper_tiny = str(self.root / "missing")
        self.manager.settings = SimpleNamespace(modelSlotIndex=0, passThrough=False)
        voice = SimpleNamespace(slotInfo=SimpleNamespace(slotIndex=0, embChannels=768), change_embedder=Mock())
        reset = Mock()
        self.manager.voiceChanger = SimpleNamespace(voiceChanger=voice, reset_stream=reset, _processing_lock=threading.RLock())
        with self.assertRaisesRegex(LibraryError, "embedder_incompatible"):
            apply("hubert_base_l9fp")
        voice.change_embedder.assert_not_called()
        voice.change_embedder.side_effect = RuntimeError("validation failed")
        with self.assertRaisesRegex(LibraryError, "embedder_failed"):
            apply("hubert_base_l12")
        reset.assert_not_called()
        self.assertEqual(snapshot(self.root, 0).revision, original.revision)
        voice.change_embedder.side_effect = lambda key, persist: persist()
        apply("hubert_base_l12")
        reset.assert_called_once()
        current = snapshot(self.root, 0)
        self.assertEqual(current.params, {**original.params, "override_embedder": "hubert_base_l12"})
        with self.assertRaisesRegex(LibraryError, "slot_changed"):
            apply(None)
        apply(None, current.revision)
        self.assertIsNone(snapshot(self.root, 0).params["override_embedder"])

    def test_import_export_roundtrip(self):
        files = {"model": checkpoint(), "index": index(ivf=True), "icon": cover()}
        self.commit(self.stage(files))
        slot = snapshot(self.root, 0)
        self.assertEqual(slot.params["name"], "音声")
        self.assertEqual(slot.params["description"], "sample\nfixture")
        self.assertEqual(slot.params["version"], "v2")
        self.assertEqual(slot.params["samplingRate"], 48000)
        self.assertEqual(self.manager.settings.modelSlotIndex, -1)
        self.manager.modelSlotManager.getAllSlotInfo.assert_called_once_with(reload=True)
        files["params"] = (slot.folder / "params.json").read_bytes()
        result = self.command("export", slot=0, revision=slot.revision)
        self.assertEqual(len(result["files"]), 4)
        for part in result["files"]:
            chunks = []
            for offset in range(0, part["size"], CHUNK):
                reply = self.command("read", slot=0, revision=slot.revision, kind=part["kind"], offset=offset)
                chunks.append(base64.b64decode(reply["data"], validate=True))
            self.assertEqual(b"".join(chunks), files[part["kind"]])
        (slot.folder / "声.pth").write_bytes(b"replacement")
        with self.assertRaisesRegex(LibraryError, "slot_changed"):
            self.command("read", slot=0, revision=slot.revision, kind="model", offset=0)

    def test_weights_only_download_with_missing_index(self):
        self.commit(self.stage({"model": checkpoint(), "index": index()}))
        (self.root / "0" / "lookup.index").unlink()
        request = {"slot": 0, "revision": snapshot(self.root, 0).revision}
        with self.assertRaisesRegex(LibraryError, "invalid_file"):
            self.command("export", **request)
        result = self.command("export", onlyModel=True, **request)
        self.assertEqual([item["kind"] for item in result["files"]], ["model"])
        block = self.command("read", onlyModel=True, kind="model", offset=0, **request)
        self.assertEqual(base64.b64decode(block["data"]), (self.root / "0" / "声.pth").read_bytes())
        with self.assertRaisesRegex(LibraryError, "invalid_request"):
            self.command("read", onlyModel=True, kind="params", offset=0, **request)

    def test_empty_catalog_with_saved_selection(self):
        module = "voice_changer.VoiceChangerManager"
        settings = self.root.parent / "stored_setting.json"
        with (patch(module + ".STORED_SETTING_FILE", settings),
              patch(module + ".ModelSlotManager.get_instance") as get_slots,
              patch(module + ".ServerDevice"), patch(module + ".threading.Thread"),
              patch.object(VoiceChangerManager, "_get_gpuInfos", return_value=[])):
            get_slots.return_value.getAllSlotInfo.return_value = [SimpleNamespace(slotIndex=0, voiceChangerType=None)]
            for selection in (-1, 0, 999):
                contents = json.dumps({"modelSlotIndex": selection, "gpu": 0})
                settings.write_text(contents)
                manager = VoiceChangerManager(self.manager.params)
                self.assertEqual(manager.settings.modelSlotIndex, -1)
                self.assertEqual(settings.read_text(), contents)
        self.manager.settings.modelSlotIndex = 0
        self.commit(self.stage({"model": checkpoint()}))
        self.assertEqual(snapshot(self.root, 0).params["modelFile"], "声.pth")

    def test_active_cover_preserves_runtime_and_old_asset(self):
        self.commit(self.stage({"model": checkpoint("v1"), "icon": cover()}))
        self.manager.settings.modelSlotIndex = 0
        voice = self.manager.voiceChanger = object()
        slot = snapshot(self.root, 0)
        self.assertEqual(slot.params["version"], "v1")
        self.commit(self.stage({"icon": cover()}, revision=slot.revision))
        changed = snapshot(self.root, 0)
        self.assertNotEqual(slot.files["icon"], changed.files["icon"])
        self.assertEqual(slot.files["icon"].read_bytes(), changed.files["icon"].read_bytes())
        for op in ("move", "delete"):
            with self.assertRaisesRegex(LibraryError, "active_model"):
                self.command(op, slot=0, target=1, revision=changed.revision)
        self.command("edit", slot=0, name="updated", description="", revision=changed.revision, removeIcon=True)
        self.assertEqual(snapshot(self.root, 0).params["iconFile"], "")
        self.assertIs(self.manager.voiceChanger, voice)

    def test_move_delete_and_rename_failure_track_shared_selections(self):
        self.commit(self.stage({"model": checkpoint()}))
        paths = [self.root.parent / f"stored_setting{suffix}.json" for suffix in ("", ".rvc-hybrid", ".rvc-official")]
        for file, slot in zip(paths, (0, 0, 9)):
            file.write_text(json.dumps(dict(modelSlotIndex=slot, pitch=2)))
        before = [file.read_bytes() for file in paths]
        args = dict(slot=0, target=4, revision=snapshot(self.root, 0).revision)
        with patch.object(Path, "rename", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.command("move", **args)
        self.assertEqual([file.read_bytes() for file in paths], before)
        self.command("move", **args)
        for file in paths[:2]:
            self.assertEqual(json.loads(file.read_bytes()), dict(modelSlotIndex=4, pitch=2))
        self.command("delete", slot=4, revision=snapshot(self.root, 4).revision)
        for file in paths[:2]:
            self.assertEqual(json.loads(file.read_bytes()), dict(pitch=2))
        self.assertEqual(paths[2].read_bytes(), before[2])

    def test_import_and_move_do_not_overwrite(self):
        identity = self.stage({"model": checkpoint()})
        (self.root / "0").mkdir()
        (self.root / "0" / "params.json").write_text(json.dumps({"voiceChangerType": "RVC", "test": 3}))
        with self.assertRaisesRegex(LibraryError, "slot_occupied"):
            self.commit(identity)
        existing = snapshot(self.root, 0)
        self.assertEqual(existing.params["test"], 3)
        (self.root / "1").mkdir()
        with self.assertRaisesRegex(LibraryError, "slot_occupied"):
            self.command("move", slot=0, revision=existing.revision, target=1)
        self.assertEqual(existing.revision, snapshot(self.root, 0).revision)

    def test_reject_bad_files_without_publishing(self):
        for kind, bad in [("icon", b"<html>"), ("index", b"unknown"), ("index", index(256)),
                          ("index", index()[:-16]), ("model", checkpoint(extra=NonTensorMetadata())),
                          ("model", b"broken checkpoint")]:
            with self.subTest(kind=kind):
                files = {"model": checkpoint()}
                files[kind] = bad
                with self.assertRaisesRegex(LibraryError, "invalid_" + kind):
                    self.commit(self.stage(files))
                self.assertFalse((self.root / "0").exists())
                self.assertFalse(list(self.root.parent.glob(".model_dir-stage-*")))

    def test_slot_file_and_upload_guards(self):
        good = {"name": "voice.pth", "kind": "model", "size": 3}
        for name in ["../file.pth", r"C:\file.pth", "https://invalid/file.pth", "NUL.pth",
                     "foo:alt.pth", "bad.pt", ".hidden.onnx", "e" * 201 + ".pth"]:
            with self.assertRaisesRegex(LibraryError, "invalid_file"):
                self.command("begin", slot=0, files=[{**good, "name": name}])
        for number in [-1, True, "0", 500, "Beatrice-JVS"]:
            with self.assertRaisesRegex(LibraryError, "invalid_request"):
                self.command("begin", slot=number, files=[good])
        identity = self.command("begin", slot=0, files=[good])["id"]
        for offset, data in [(1, "YWJj"), (0, "YWJjYQ=="), (0, "")]:
            with self.assertRaisesRegex(LibraryError, "invalid_request"):
                self.command("chunk", id=identity, kind="model", offset=offset, data=data)
        with self.assertRaisesRegex(LibraryError, "incomplete_upload"):
            self.commit(identity)
        identity = self.command("begin", slot=0, files=[good])["id"]
        self.command("abort", id=identity)
        with self.assertRaisesRegex(LibraryError, "upload_expired"):
            self.commit(identity)
        self.manager.serverDevice._device_owns_audio = True
        with self.assertRaisesRegex(LibraryError, "busy"):
            self.command("begin", slot=0, files=[good])

    def codec(self):
        def inspect(path, *, hybrid=False):
            precision = path.read_text()
            if precision not in ("fp16", "fp32", "int8"):
                raise ValueError("Codec rejected model")
            return RVCModelSlot(modelFile=path.name, version="v2.1", precision=precision,
                                modelType="onnxRVC", isONNX=True, embChannels=768, samplingRate=48000)

        codec = SimpleNamespace(
            inspect_onnx=Mock(side_effect=inspect),
            convert_onnx=Mock(side_effect=lambda source, dest, precision: dest.write_text(precision)),
        )
        self.enterContext(patch.dict(sys.modules, {"voice_changer.RVC.onnx_tools": codec}))
        return codec

    def descriptor(self, number, backend="legacy"):
        item = {"slotIndex": number, "voiceChangerType": "RVC"}
        add_revisions(self.root, [item], backend)
        self.assertTrue(item["revision"])
        return item["descriptor"]

    def test_onnx_registration_validates_before_publication(self):
        codec = self.codec()
        with patch("voice_changer.beatrice_library.available", return_value=False):
            self.assertEqual(model_formats(), {"RVC": ["pth", "onnx"]})
        for family in ("unknown", []):
            with self.assertRaisesRegex(LibraryError, "unsupported_model"):
                self.stage({"model": b"fp16"}, "voice.onnx", family=family)
        with self.assertRaisesRegex(LibraryError, "invalid_onnx"):
            self.commit(self.stage({"model": b"invalid"}, "voice.onnx"))
        with self.assertRaisesRegex(LibraryError, "invalid_index"):
            self.commit(self.stage({"model": b"fp16", "index": index(256)}, "voice.onnx"))
        self.assertFalse((self.root / "0").exists())
        self.assertFalse(list(self.root.parent.glob(".model_dir-stage-*")))
        self.commit(self.stage({"model": b"fp16"}, "声.ONNX", family="RVC"))
        self.assertEqual(loadSlotInfo(str(self.root), 0).precision, "fp16")
        self.assertEqual(self.descriptor(0), {
            "family": "RVC", "format": "onnx", "version": "v2.1", "precision": "fp16",
            "backends": ["legacy"], "parameters": ["pitch", "detector"], "convertTo": [],
        })
        self.assertEqual(codec.inspect_onnx.call_count, 3)
        slot = snapshot(self.root, 0)
        with self.assertRaisesRegex(LibraryError, "unsupported_model"):
            self.command("convert", slot=0, revision=slot.revision, target=1, precision="fp32")
        codec.convert_onnx.assert_not_called()

    def test_convert_active_model_copies_related_files_without_switching(self):
        self.codec()
        self.commit(self.stage({"model": checkpoint(), "icon": cover(), "index": index()}))
        source = snapshot(self.root, 0)
        self.command("edit", slot=0, revision=source.revision, name="声" * 128, description="demo")
        source = snapshot(self.root, 0)
        self.manager.settings.modelSlotIndex = 0
        voice = self.manager.voiceChanger = SimpleNamespace(
            voiceChanger=SimpleNamespace(settings=SimpleNamespace(rvcBackend="legacy")))
        self.assertEqual(self.descriptor(0), {
            "family": "RVC", "format": "pth", "version": "v2", "precision": "auto",
            "backends": ["legacy", "official"], "parameters": ["pitch", "index", "protect", "detector"],
            "convertTo": ["fp32", "fp16", "int8"],
        })
        self.assertNotIn("protect", self.descriptor(0, "official")["parameters"])
        for target, precision in enumerate(("fp32", "fp16"), 1):
            self.command("convert", slot=0, revision=source.revision, precision=precision, target=target)
            result = snapshot(self.root, target)
            self.assertEqual(result.params["modelFile"], "声.onnx")
            self.assertEqual(result.params["description"], "demo")
            self.assertEqual(len(result.params["name"]), 128)
            self.assertTrue(result.params["name"].endswith(f" (ONNX {precision.upper()})"))
            self.assertEqual(self.descriptor(target)["precision"], precision)
            for kind in ("index", "icon"):
                self.assertEqual(result.files[kind].read_bytes(), source.files[kind].read_bytes())
                self.assertFalse(result.files[kind].samefile(source.files[kind]))
            self.assertEqual(snapshot(self.root, 0).revision, source.revision)
            self.assertIs(self.manager.voiceChanger, voice)
            self.assertEqual(self.manager.settings.modelSlotIndex, 0)

    def test_parameters_depend_on_f0_and_available_index(self):
        self.commit(self.stage({"model": checkpoint(), "index": index()}))
        slot = snapshot(self.root, 0)
        params = {**slot.params, "f0": False, "modelType": "pyTorchRVCv2Nono"}
        slot.files["params"].write_text(json.dumps(params))
        self.assertEqual(self.descriptor(0)["parameters"], ["index"])
        slot.files["index"].unlink()
        self.assertEqual(self.descriptor(0)["parameters"], [])
        with self.assertRaisesRegex(LibraryError, "invalid_file"):
            self.command("convert", slot=0, revision=snapshot(self.root, 0).revision,
                         precision="fp16", target=1)
        self.assertFalse((self.root / "1").exists())

    def test_conversion_rolls_back_errors_and_detects_races(self):
        codec = self.codec()
        self.commit(self.stage({"model": checkpoint()}))
        source = snapshot(self.root, 0)
        request = dict(slot=0, revision=source.revision, precision="fp32", target=1)
        self.manager.voiceChanger = SimpleNamespace(
            voiceChanger=SimpleNamespace(settings=SimpleNamespace(rvcBackend="official")))
        self.assertEqual(self.descriptor(0, "official")["convertTo"], [])
        with self.assertRaisesRegex(LibraryError, "unsupported_model"):
            self.command("convert", **request)
        self.manager.voiceChanger = None
        for change, error in [({"target": 0}, "slot_occupied"), ({"precision": "int8"}, "invalid_calibration"),
                              ({"revision": "expired"}, "slot_changed")]:
            with self.assertRaisesRegex(LibraryError, error):
                self.command("convert", **{**request, **change})
        codec.convert_onnx.assert_not_called()
        for failure in (RuntimeError("failed"), lambda src, dest, precision: dest.write_text("fp16")):
            codec.convert_onnx.side_effect = failure
            with self.assertRaisesRegex(LibraryError, "conversion_failed"):
                self.command("convert", **request)
            self.assertFalse((self.root / "1").exists())
            self.assertEqual(snapshot(self.root, 0).revision, source.revision)
            self.assertFalse(list(self.root.parent.glob(".model_dir-stage-*")))

        def competing_write(src, dest, precision):
            dest.write_text(precision)
            (self.root / "1").mkdir()

        codec.convert_onnx.side_effect = competing_write
        with self.assertRaisesRegex(LibraryError, "slot_occupied"):
            self.command("convert", **request)
        self.assertFalse(list((self.root / "1").iterdir()))

        def changed_source(src, dest, precision):
            dest.write_text(precision)
            src.write_bytes(b"replacement")

        codec.convert_onnx.side_effect = changed_source
        with self.assertRaisesRegex(LibraryError, "slot_changed"):
            self.command("convert", **{**request, "target": 2})
        self.assertFalse((self.root / "2").exists())

    def test_int8_calibration_is_bound_to_source_and_never_exported(self):
        import wave
        wav = io.BytesIO()
        with wave.open(wav, "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", ""))
            audio.writeframes(b"\x01\x02" * 48000)

        def encode(source, dest, precision, *, calibration):
            self.assertEqual(source, self.root / "0/声.pth")
            self.assertEqual(calibration.read_bytes(), wav.getvalue())
            dest.write_text(precision)

        self.codec().convert_onnx.side_effect = encode
        self.commit(self.stage({"model": checkpoint()}))
        rev = snapshot(self.root, 0).revision
        with self.assertRaisesRegex(LibraryError, "invalid_calibration"):
            self.stage({"calibration": b"test", "icon": cover()}, revision=rev)
        for blob, target, code in [(b"bad", 1, "invalid_calibration"), (wav.getvalue(), 0, "slot_occupied")]:
            uid = self.stage({"calibration": blob}, revision=rev)
            with self.assertRaisesRegex(LibraryError, code):
                self.command("commit", id=uid, precision="int8", target=target)
            self.assertFalse(list(self.root.parent.glob(".model_dir-stage-*")))
        uid = self.stage({"calibration": wav.getvalue()}, revision=rev)
        self.assertFalse(list(self.root.parent.rglob("*.wav")))
        self.command("commit", id=uid, precision="int8", target=1, slot=2)
        self.assertEqual(self.descriptor(1)["precision"], "int8")
        self.assertEqual(snapshot(self.root, 0).revision, rev)
        self.assertEqual(set(snapshot(self.root, 1).files), {"params", "model"})
        self.assertFalse(list(self.root.parent.rglob("*.wav")))
        uid = self.stage({"calibration": wav.getvalue()}, revision=rev)
        (self.root / "0/声.pth").write_bytes(b"replaced")
        with self.assertRaisesRegex(LibraryError, "slot_changed"):
            self.command("commit", id=uid, precision="int8", target=2)

    def test_beatrice_optional_runtime_and_archive_lifecycle(self):
        from data.ModelSlot import BeatriceV2ModelSlot
        with patch("voice_changer.beatrice_library.backends", return_value=[]):
            with self.assertRaisesRegex(LibraryError, "beatrice_unavailable"):
                self.stage({"model": b"test"}, "jvs.zip", family="BeatriceV2")
        with patch("voice_changer.beatrice_library.backends", return_value=["beatrice"]):
            self.assertEqual(model_formats()["BeatriceV2"], ["zip"])
            with self.assertRaisesRegex(LibraryError, "invalid_index"):
                self.stage({"model": b"test", "index": b"bad"}, "jvs.zip", family="BeatriceV2")
            with self.assertRaisesRegex(LibraryError, "invalid_model"):
                self.commit(self.stage({"model": b"invalid"}, "jvs.zip", family="BeatriceV2"))
            slot = BeatriceV2ModelSlot(modelFile="jvs.zip", speakers={"0": "test"})
            with patch("voice_changer.beatrice_library.inspect_model", return_value=slot):
                self.commit(self.stage({"model": b"test"}, "jvs.zip", family="BeatriceV2"))
            self.assertEqual(self.descriptor(0)["backends"], ["beatrice"])
        with patch("voice_changer.beatrice_library.backends", return_value=[]):
            self.assertEqual(self.descriptor(0)["backends"], [])
            self.command("move", slot=0, revision=snapshot(self.root, 0).revision, target=1)
            self.assertEqual(loadSlotInfo(self.root, 1).speakers, {"0": "test"})
            args = dict(slot=1, revision=snapshot(self.root, 1).revision)
            self.assertEqual(self.command("export", **args, onlyModel=True)["files"][0]["name"], "jvs.zip")
            self.command("delete", **args)
            self.assertFalse((self.root / "1").exists())
        self.assertFalse(list(self.root.parent.glob(".model_dir-stage-*")))
