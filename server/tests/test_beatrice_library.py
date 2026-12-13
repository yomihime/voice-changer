"""Archive validation and per-family preferences without any model assets."""

from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import json
import unittest
from unittest.mock import Mock, patch
import zipfile

from voice_changer import beatrice_library as bea
from voice_changer.VoiceChangerManager import AudioStreamBusyError, VoiceChangerManager, VoiceChangerManagerSettings


class BeatriceLibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "voice.zip"
        self.meta = b'[model]\nversion="2.0.0-rc.0"\n[voice.0]\nname="A"\n'
        self.files = {"model.toml": self.meta, "portrait.png": b"unused",
                      **{name: b"x" for name in bea.WEIGHTS},
                      bea.EMBEDDINGS: bytes(4608 + 229888)}
        self.enterContext(patch.dict(bea.WEIGHTS, dict.fromkeys(bea.WEIGHTS, 1)))

    def unpack(self, **changes):
        with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in {**self.files, **changes}.items():
                z.writestr("voice/" + name, data)
        dest = self.root / str(len(list(self.root.iterdir())))
        dest.mkdir()
        return bea.unpack(self.archive, dest), set(p.name for p in dest.iterdir())

    def test_only_known_binary_files_are_extracted(self):
        speakers, files = self.unpack()
        self.assertEqual(speakers, {"0": "A"})
        self.assertEqual(files, bea.WEIGHTS.keys() | {bea.EMBEDDINGS})

    def test_reject_archive_paths_duplicates_versions_speaker_mismatch_and_code(self):
        for name, data in [
            ("../voice.txt", b""), ("..\\a.png", b""), ("b:d.txt", b""),
            ("sub/phone_extractor.bin", b"x"), ("pitch_estimator.BIN", b"x"),
            ("other.toml", self.meta), ("evil.dll", b""),
            ("model.toml", self.meta.replace(b"rc.0", b"beta.1")),
            ("model.toml", self.meta.replace(b"voice.0", b"voice.1")),
            ("model.toml", self.meta + b'[voice.1]\nname="B"'),
            (bea.EMBEDDINGS, b"x"), ("embedding_setter.bin", b"xx"),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.unpack(**{name: data})

    def test_stream_and_device_settings_are_independent(self):
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        manager.stored_setting = {"gpu": 1, "serverReadChunkSize": 75, "modelSlotIndex": 7}
        state = {}
        manager.update_settings = lambda k, v: state.update({k: v})
        model = SimpleNamespace(voiceChangerType="BeatriceV2")
        manager.voiceChanger = SimpleNamespace(voiceChanger=model)
        manager._restore_settings()
        self.assertEqual(state["serverReadChunkSize"], 30)
        with patch("voice_changer.VoiceChangerManager.STORED_SETTING_FILE", self.root / "settings.json"):
            manager.store_setting("serverReadChunkSize", 15)
            model.voiceChangerType = "RVC"
            model.slotInfo = SimpleNamespace(isONNX=True, precision="int8")
            manager._restore_settings()
            self.assertEqual(state, {"gpu": -1, "serverReadChunkSize": 75})
            manager.store_setting("gpu", -1)
            model.slotInfo.precision = "fp32"
            manager._restore_settings()
            self.assertEqual(state, {"gpu": 1, "serverReadChunkSize": 75})
            model.voiceChangerType = "BeatriceV2"
            manager._restore_settings()
            self.assertEqual(state["serverReadChunkSize"], 15)
            model.backend = bea.OPEN
            manager._restore_settings()
            self.assertEqual(state["serverReadChunkSize"], 60)
            manager.store_setting("serverReadChunkSize", 45)
            model.backend = bea.NATIVE
            manager._restore_settings()
            self.assertEqual(state["serverReadChunkSize"], 15)
            model.backend = bea.OPEN
            manager._restore_settings()
            self.assertEqual(state, {"gpu": 1, "serverReadChunkSize": 45})
            manager.stored_setting["beatriceOpenReadChunkSize"] = "15"
            manager._restore_settings()
            self.assertEqual(state["serverReadChunkSize"], 60)

    def test_available_backends_and_preference(self):
        with patch("voice_changer.Beatrice.stream.available") as native, patch.object(bea, "_open_stream") as cpu:
            for dll, factory, expected in [
                (False, None, []), (False, Mock(), [bea.OPEN]), (True, None, [bea.NATIVE]),
                (True, Mock(), [bea.OPEN, bea.NATIVE]),
            ]:
                native.return_value, cpu.return_value = dll, factory
                self.assertEqual(bea.available(), bool(expected))
                self.assertEqual(bea.preferred(), expected[0] if expected else "")
                self.assertEqual(bea.preferred(bea.OPEN), expected[0] if expected else "")
                self.assertEqual(bea.preferred(bea.NATIVE), expected[-1] if expected else "")
                params = {"version": bea.VERSION, "modelFile": "test.zip"}
                self.assertEqual(bea.describe(params, False, "legacy")["backends"], expected)

    def test_import_without_optional_dll(self):
        self.unpack()
        with patch.object(bea, "_open_stream") as factory, patch("voice_changer.Beatrice.stream.Stream") as dll:
            engine = factory.return_value.return_value
            engine.speaker_count = 1
            self.assertEqual(bea.inspect_model(self.archive).speakers, {"0": "A"})
            engine.close.assert_called_once()
            dll.assert_not_called()

    def test_selection_preserves_live_controls_and_rejects_failed_replacements(self):
        from data.ModelSlot import BeatriceV2ModelSlot
        self.unpack()
        folder = self.root / "7"
        folder.mkdir()
        self.archive.rename(folder / self.archive.name)
        slot = BeatriceV2ModelSlot(slotIndex=7, modelFile=self.archive.name, speakers={"0": "A"})
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        manager._model_registration_lock = threading.RLock()
        manager.voiceChanger = None
        manager.settings = VoiceChangerManagerSettings()
        manager.stored_setting = {"rvcBackend": "legacy", "serverReadChunkSize": 75}
        manager.get_info = Mock(return_value={})
        manager.params = SimpleNamespace(model_dir=str(self.root))
        manager.serverDevice = SimpleNamespace(settings=SimpleNamespace(serverAudioStated=0),
                                             _active_streams=(), _device_owns_audio=False, update_settings=Mock())
        manager.modelSlotManager = Mock()
        manager.modelSlotManager.get_slot_info.return_value = slot
        path = self.root / "settings.json"
        self.enterContext(patch("voice_changer.VoiceChangerManager.STORED_SETTING_FILE", path))
        engines = self.enterContext(patch.object(bea, "backends", return_value=[bea.NATIVE, bea.OPEN]))
        native, cpu = (Mock(speaker_count=1, speaker=0, pitch=4) for _ in range(2))
        create = self.enterContext(patch.object(bea, "create_stream", side_effect=[native, cpu, RuntimeError()]))
        def select(value):
            return manager.update_settings("beatriceSelection", value)

        select("7:beatrice")
        select("7:beatrice-open")
        cpu.configure.assert_called_once_with(0, 4)
        manager.serverDevice.update_settings.assert_called_with("serverReadChunkSize", 60)
        active = manager.voiceChanger
        self.assertEqual(active.get_info()["pipelineInfo"]["backend"], bea.OPEN)
        saved = json.loads(path.read_text())
        self.assertEqual(saved["beatriceBackend"], bea.OPEN)
        self.assertEqual(saved["serverReadChunkSize"], 75)
        for block in ("15", 29, 376, -1, "nan", 30.5):
            with self.assertRaises(ValueError):
                manager.update_settings("serverReadChunkSize", block)
        manager.serverDevice.update_settings.assert_called_with("serverReadChunkSize", 60)
        self.assertEqual(manager._open_block("30"), 30)
        self.assertEqual(manager._open_block(375), 375)
        for bad in ("-1:beatrice", "500:beatrice", "7:bad", "7:beatrice-open:extra", "3:beatrice"):
            with self.assertRaises(ValueError):
                select(bad)
        manager.serverDevice._device_owns_audio = True
        with self.assertRaises(AudioStreamBusyError):
            select("7:beatrice")
        manager.serverDevice._device_owns_audio = False
        with self.assertRaises(RuntimeError):
            select("7:beatrice")
        engines.return_value = [bea.OPEN]
        with self.assertRaises(RuntimeError):
            select("7:beatrice")
        self.assertEqual(create.call_count, 3)
        self.assertIs(manager.voiceChanger, active)
        self.assertEqual(manager.stored_setting, saved)
        self.assertEqual(json.loads(path.read_text()), saved)
