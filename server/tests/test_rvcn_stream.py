"""Host integration contract for the optional VCC 3 native payload."""
import ctypes as c
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.backend import rvcn
from voice_changer.RVC.backend.base import RvcBackendConfig
from voice_changer.RVC.backend.native import NativeRvcBackend, compatible
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.RVC.RVCSettings import RVCSettings
from voice_changer.VoiceChangerV2 import VoiceChangerV2


class BindingTest(unittest.TestCase):
    @unittest.skipUnless(c.sizeof(c.c_void_p) == 8, "Windows x64 binding")
    def test_abi_matches_native_static_assertions(self):
        self.assertEqual(rvcn.ABI_VERSION, 7)
        self.assertEqual((c.sizeof(rvcn._Config), rvcn._Config.lite_mode.offset,
                          rvcn._Config.causal_hubert_path.offset), (160, 144, 152))
        self.assertEqual((c.sizeof(rvcn._Info), rvcn._Info.join_crossfade_sec.offset,
                          rvcn._Info.causal_hubert.offset), (360, 344, 352))

    def test_old_library_rejected_before_struct_initialization(self):
        with patch.object(rvcn.c, "CDLL") as library:
            library.return_value.rvcn_abi_version.return_value = 5
            with self.assertRaisesRegex(RuntimeError, "ABI 5.*ABI 7"):
                rvcn.Stream(-1)
            library.return_value.rvcn_stream_config_init.assert_not_called()

    def test_actual_join_and_causal_status_are_reported_by_the_engine(self):
        for backend in (-1, 0):
            with self.subTest(gpu=backend), patch.object(rvcn, "_library") as loader:
                lib = loader.return_value
                lib.rvcn_dxgi_index.return_value = 1

                def create(config, handle):
                    values = c.cast(config, c.POINTER(rvcn._Config)).contents
                    self.assertEqual(values.lite_mode, 2)
                    self.assertEqual(values.causal_hubert_path, b"causal.pt")
                    c.cast(handle, c.POINTER(c.c_void_p))[0] = 1
                    return 0

                def info(handle, destination):
                    values = c.cast(destination, c.POINTER(rvcn._Info)).contents
                    values.chunk_in_samples = 9600
                    values.lite_mode = 2
                    values.index_loaded = 1
                    values.causal_hubert = int(backend < 0)
                    values.join_crossfade_sec = .01
                    return 0

                lib.rvcn_stream_create.side_effect = create
                lib.rvcn_stream_get_info.side_effect = info
                lib.rvcn_stream_set_pitch_shift.return_value = 0
                lib.rvcn_stream_set_index.return_value = 0
                stream = rvcn.Stream(backend, lite_mode=2, causal_hubert_path=b"causal.pt")
                self.assertEqual(stream.causal_hubert, backend < 0)
                self.assertEqual((stream.chunk, stream.info.join_crossfade_sec), (9600, .01))
                stream.update(0, 0., .5)
                lib.rvcn_stream_set_index.assert_called_once_with(stream.handle, 0., .5)
                stream.close()
                stream.close()
                lib.rvcn_stream_destroy.assert_called_once()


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
        self.assertNotIn("causal_hubert_path", kw)
        self.assertEqual(kw.get("lite_mode", 0), 0)
        self.factory.return_value.info.join_crossfade_sec = .08
        with patch("voice_changer.RVC.backend.native.LegacyRvcBackend.get_model_info", return_value={}):
            info = b.get_model_info()
        self.assertEqual((info["nativeEngine"], info["effectiveOverlapMs"]), ("rvcn-3.0.3", 80))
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
