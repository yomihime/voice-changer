"""Dedicated worker selection with simulated slots and no device activity."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.VoiceChangerManager import VoiceChangerManager, VoiceChangerManagerSettings


class OfficialWorkerTests(unittest.TestCase):
    def test_verified_onnx_decoder_uses_requested_suffix(self):
        import torch
        from voice_changer.RVC.backend.upstream import _OnnxSynthesizer
        from voice_changer.RVC.backend.exceptions import RvcInferenceError
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        manager.official_only = True
        slot = RVCModelSlot(modelFile="v.onnx", modelType="onnxRVC", isONNX=True,
                            version="v2.1", samplingRate=48000, f0=True, embChannels=768,
                            embOutputLayer=12, useFinalProj=False)
        self.assertTrue(manager._supports_slot(slot))
        slot.f0 = False
        self.assertFalse(manager._supports_slot(slot))
        slot.modelType = "onnxRVCNono"
        self.assertTrue(manager._supports_slot(slot))
        decoder = _OnnxSynthesizer.__new__(_OnnxSynthesizer)
        decoder.hop = 480
        decoder.decoder = Mock()
        decoder.decoder.infer.return_value = torch.arange(5 * 480)
        inputs = torch.zeros(1, 5)
        result, = decoder.infer(inputs, None, inputs, inputs, None, 3, 2, 2)
        self.assertEqual(result.shape, (1, 1, 960))
        self.assertEqual(result[0, 0, 0], 1440)
        self.assertTrue(torch.equal(result, decoder.infer(inputs, None, None, 3, 2, 2)[0]))
        with self.assertRaises(RvcInferenceError):
            decoder.infer(inputs, None, inputs, inputs, None, 3, 3, 3)

    def test_saved_json_and_form_passthrough_values(self):
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        manager.official_only = True
        manager.settings = VoiceChangerManagerSettings()
        manager.serverDevice = Mock()
        manager.voiceChanger = None
        manager.store_setting = Mock()
        manager.get_info = Mock()
        for value, expected in [(False, False), ("true", True), ("false", False), (True, True), (False, False)]:
            manager.update_settings("passThrough", value)
            self.assertIs(manager.settings.passThrough, expected)
        with self.assertRaises(ValueError):
            manager.update_settings("passThrough", "unexpected")
        self.assertFalse(manager.settings.passThrough)

    def test_first_backend_is_official_and_legacy_cannot_be_selected(self):
        with patch("voice_changer.RVC.RVCr2.create_rvc_backend") as create:
            backend = create.return_value
            backend.name = "official"
            model = RVCr2(SimpleNamespace(official_only=True), RVCModelSlot())
            self.assertEqual(model.settings.rvcBackend, "official")
            self.assertEqual(model.settings.f0Detector, "rmvpe")
            self.assertFalse(model.update_settings("rvcBackend", "legacy"))
            self.assertEqual(create.call_count, 1)
            self.assertEqual(create.call_args.args[0], "official")

    def test_legacy_settings_are_read_only_and_incompatible_slot_is_skipped(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = root / "stored_setting.json"
        before = json.dumps(dict(modelSlotIndex=8, gpu=-1, f0Detector="rmvpe_onnx",
                                 rvcBackend="legacy", extraConvertSize=8192, silentThreshold=0.1))
        settings.write_text(before)
        module = "voice_changer.VoiceChangerManager."
        self.enterContext(patch(module + "STORED_SETTING_FILE", settings))
        self.enterContext(patch(module + "ServerDevice"))
        self.enterContext(patch(module + "threading.Thread"))
        self.enterContext(patch.object(VoiceChangerManager, "_get_gpuInfos", return_value=[]))
        slots = self.enterContext(patch(module + "ModelSlotManager.get_instance")).return_value
        onnx = RVCModelSlot(slotIndex=8, modelFile="test.onnx", isONNX=True)
        slots.getAllSlotInfo.return_value = [onnx]
        slots.get_slot_info.return_value = onnx
        manager = VoiceChangerManager(SimpleNamespace(official_only=True, model_dir=str(root)))
        self.assertIsNone(manager.voiceChanger)
        self.assertEqual(manager.settings.modelSlotIndex, -1)
        for key, value in (("rvcBackend", "legacy"), ("beatriceSelection", "8:beatrice"),
                           ("modelSlotIndex", 8), ("f0Detector", "rmvpe_onnx")):
            with self.assertRaises(ValueError):
                manager.update_settings(key, value)
        manager.store_setting("gpu", 0)
        self.assertEqual(settings.read_text(), before)
        saved = json.loads((root / "stored_setting.rvc-official.json").read_bytes())
        self.assertEqual((saved["gpu"], saved["f0Detector"], saved["rvcBackend"]), (0, "rmvpe", "official"))
        manager.update_settings = Mock()
        manager._restore_settings()
        calls = [call.args for call in manager.update_settings.call_args_list]
        self.assertEqual(calls[0], ("gpu", 0))
        self.assertIn(("f0Detector", "rmvpe"), calls)
        self.assertNotIn(("silentThreshold", 0.1), calls)
        self.assertNotIn(("rvcBackend", "official"), calls)
