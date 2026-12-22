"""Host integration contract for the optional VCC 3 native payload."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.backend.base import RvcBackendConfig
from voice_changer.RVC.backend.native import NativeRvcBackend, compatible
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.RVC.RVCSettings import RVCSettings
from voice_changer.VoiceChangerV2 import VoiceChangerV2


class NativeStreamTest(unittest.TestCase):
    def setUp(self):
        self.slot = RVCModelSlot(modelType="pyTorchRVCv2", modelFile="test.pth",
                                 embChannels=768, samplingRate=48000)
        params = SimpleNamespace(model_dir="models", hubert_base="hubert_base.pt", rmvpe="rmvpe.pt")
        self.backend = NativeRvcBackend.__new__(NativeRvcBackend)
        self.backend.settings = RVCSettings(gpu=-1, tran=0, f0Detector="rmvpe", extraConvertSize=480000)
        self.backend.config = RvcBackendConfig(params, self.slot, self.backend.settings)
        self.backend.pipeline = None
        self.backend.set_sampling_rate(48000, 48000)
        self.backend.model = Path("models/test.pth")
        self.factory = self.enterContext(patch("voice_changer.RVC.backend.native.Stream"))

    def test_geometry_and_reset(self):
        b = self.backend
        self.assertTrue(b.prepare_native(9600, 4080))
        kw = self.factory.call_args.kwargs
        self.assertEqual((kw["chunk"], kw["context"], kw["fade"]), (.2, 10., .08))
        b.settings.tran = 2
        self.assertTrue(b.prepare_native(9600, 4080))
        self.factory.assert_called_once()
        b.reset_stream()
        self.factory.return_value.reset.assert_called_once()
        self.assertTrue(b.prepare_native(15360, 3840))
        self.assertEqual(self.factory.call_count, 2)

    def test_unsupported_inputs_take_compatibility_path(self):
        self.assertTrue(compatible(self.slot))
        self.slot.isONNX = True
        self.assertFalse(compatible(self.slot))
        self.slot.isONNX = False
        self.slot.override_embedder = "custom"
        self.assertFalse(compatible(self.slot))
        with patch.object(self.backend, "_legacy", return_value=False) as legacy:
            self.assertFalse(self.backend.prepare_native(4096, 3840))
            legacy.assert_called_once_with("packet timing")
        self.factory.assert_not_called()

    def test_host_leaves_native_pcm_untouched(self):
        params = SimpleNamespace()
        expected = np.arange(9600, dtype=np.int16)
        self.backend.infer = Mock(return_value=expected)
        with patch("voice_changer.RVC.RVCr2.create_rvc_backend", return_value=self.backend):
            model = RVCr2(params, self.slot)
        host = VoiceChangerV2(params)
        host.setModel(model)
        with patch.object(host, "_generate_strength", side_effect=AssertionError("double SOLA")):
            result, _ = host.on_request(np.zeros(9600, np.int16))
        np.testing.assert_array_equal(result, expected)
        self.assertEqual(self.backend.infer.call_args.args[0].crossfade_frame, 0)
