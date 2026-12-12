"""CPU-only checks for the Legacy streaming fast paths."""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import resampy
import torch

from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.RVCSettings import RVCSettings
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.RVC.backend.base import RvcInferenceRequest
from voice_changer.RVC.backend.legacy import LegacyRvcBackend
from voice_changer.RVC.pipeline.Pipeline import Pipeline
from voice_changer.VoiceChangerV2 import VoiceChangerV2, _sola_offset


def backend_with_index(index, ratio=0.0):
    backend = LegacyRvcBackend.__new__(LegacyRvcBackend)
    backend.config = SimpleNamespace(
        params=None, slot=SimpleNamespace(embChannels=4, f0=True, samplingRate=48000)
    )
    backend.settings = RVCSettings(indexRatio=ratio)
    backend.metrics = Mock()
    pipeline = Pipeline(None, None, None, index, 48000, torch.device("cpu"), False)
    with patch("voice_changer.RVC.backend.legacy.createPipeline", return_value=pipeline):
        backend.load_model()
    backend.warmup()
    return backend


class LegacyStreamCostTest(unittest.TestCase):
    def test_silence_supplies_full_sola_window_without_extra_context(self):
        for size, overlap in ((4096, 4800), (4096, 9600), (9600, 9600)):
            with self.subTest(size=size, overlap=overlap):
                backend = backend_with_index(None)
                backend.settings.extraConvertSize = 0
                with patch("voice_changer.RVC.RVCr2.create_rvc_backend", return_value=backend):
                    model = RVCr2(SimpleNamespace(), RVCModelSlot(samplingRate=48000))
                model.settings = backend.settings
                host = VoiceChangerV2(SimpleNamespace())
                host.settings.crossFadeOverlapSize = overlap
                host.setModel(model)
                silence = np.zeros(size, np.int16)
                with patch.object(backend.pipeline, "exec") as infer, patch(
                    "voice_changer.RVC.backend.legacy.resampy.resample", wraps=resampy.resample
                ) as resample:
                    for _ in range(3):
                        result, _ = host.on_request(silence)
                        np.testing.assert_array_equal(result, silence)
                        self.assertEqual(len(host.sola_buffer), min(size, overlap))
                    infer.assert_not_called()
                    self.assertEqual(resample.call_count, 1)  # first input primes the resampler
                self.assertEqual(host._host_failure_count, 0)

    def test_silent_window_covers_output_rate_and_unrounded_request(self):
        # Model -> output resampling and 16 kHz rounding must not shorten
        # the Legacy host's block, crossfade or search slices.
        for rate, output, model, extra, block, fade, search, expected in (
            (48000, 48000, 48000, 0, 4096, 4096, 576, 9120),
            (48000, 48000, 40000, 0, 4225, 4225, 192, 8642),
            (44100, 48000, 32000, 0, 4410, 4410, 441, 10080),
            (48000, 24000, 40000, 0, 4096, 4096, 480, 8672),
            (24000, 48000, 48000, 24000, 2400, 2400, 240, 10080),
            (24000, 48000, 48000, 0, 2401, 2401, 240, 10084),
        ):
            with self.subTest(rate=rate, output=output, model=model, block=block):
                backend = backend_with_index(None)
                backend.settings.extraConvertSize = extra
                backend.config.slot.samplingRate = model
                request = RvcInferenceRequest(
                    np.zeros(block, np.int16), fade, search, rate, output
                )
                result = backend.infer(request)
                self.assertEqual(result.shape, (expected,))
                self.assertFalse(result.any())

    def test_digital_silence_skips_only_warmed_48k_linear_resampling(self):
        backend = backend_with_index(None)
        audio = np.zeros(5762, dtype=np.int16)
        reference = resampy.resample(audio, 48000, 16000, filter="kaiser_fast")
        with patch("voice_changer.RVC.backend.legacy.resampy.resample", wraps=resampy.resample) as run:
            for _ in range(2):
                output = backend._resample_input(audio, 48000)
                np.testing.assert_array_equal(output, reference)
                self.assertEqual(output.dtype, reference.dtype)
            self.assertEqual(run.call_count, 1)
            backend._resample_input(audio, 44100)
            audio[-1] = 1
            backend._resample_input(audio, 48000)
            self.assertEqual(run.call_count, 3)
            backend.reset_stream()
            backend._resample_input(np.zeros_like(audio), 48000)
            self.assertEqual(run.call_count, 4)

    def test_index_reconstruction_tracks_enabled_state(self):
        index = Mock(ntotal=25)
        index.reconstruct_n.side_effect = lambda *args: np.zeros((25, 4), dtype=np.float32)
        backend = backend_with_index(index)
        index.reconstruct_n.assert_not_called()
        backend.update_settings("indexRatio", 0.2)
        first = backend.pipeline.big_npy
        self.assertEqual(first.shape, (25, 4))
        backend.update_settings("indexRatio", 0.9)
        backend.reset_stream()
        self.assertIs(first, backend.pipeline.big_npy)
        index.reconstruct_n.assert_called_once_with(0, 25)
        backend.update_settings("indexRatio", 0.0)
        self.assertIsNone(backend.pipeline.big_npy)
        self.assertIs(index, backend.pipeline.index)
        backend.update_settings("indexRatio", 0.4)
        self.assertEqual(index.reconstruct_n.call_count, 2)
        loaded = backend_with_index(index, ratio=0.4)
        self.assertIsNotNone(loaded.pipeline.big_npy)
        self.assertEqual(index.reconstruct_n.call_count, 3)

    def test_failed_index_activation_rolls_back_at_host(self):
        index = Mock(ntotal=25)
        index.reconstruct_n.side_effect = MemoryError()
        model = RVCr2.__new__(RVCr2)
        model._lifecycle_lock = threading.RLock()
        model.backend = backend_with_index(index)
        model.settings = model.backend.settings
        self.assertFalse(model.update_settings("indexRatio", 0.5))
        self.assertEqual(model.settings.indexRatio, 0)
        self.assertIsNone(model.backend.pipeline.big_npy)
        self.assertTrue(model.backend._ready)
        index.reconstruct_n.side_effect = None
        index.reconstruct_n.return_value = np.zeros((25, 4), dtype=np.float32)
        self.assertTrue(model.update_settings("indexRatio", 0.5))
        self.assertIsNotNone(model.backend.pipeline.big_npy)

    def test_without_index_no_feature_window_is_copied(self):
        backend = backend_with_index(None)
        for _ in range(3):
            data = backend._generate_input(np.ones(1920), 300, 160, 1290)
            self.assertIsNone(data[2])
            self.assertIsNone(backend.feature_buffer)
            self.assertIsNotNone(data[1])

    def test_window_matches_prior_padding_and_trimming_with_disabled_index(self):
        backend = backend_with_index(Mock())
        previous = np.zeros((0, 4))
        previous_audio = 0
        for n, extra, result_rows in [(1920, 1365, 20), (2112, 1365, 19),
                                      (37, 3000, 12), (2560, 900, 15), (500, 7100, 18)]:
            data = backend._generate_input(np.ones(n), 320, 192, extra)
            samples = data[3]
            previous = np.concatenate([previous, np.zeros((n // 160, 4))])
            if previous_audio + n < samples:
                previous = np.concatenate([np.zeros((samples // 160, 4)), previous])
            previous = previous[-samples // 160:]
            np.testing.assert_array_equal(data[2], previous.astype(np.float32))
            self.assertEqual(data[2].dtype, np.float32)
            previous_audio = samples
            previous = torch.arange(result_rows * 4, dtype=torch.float32).reshape(result_rows, 4)
            backend.feature_buffer = previous


class SolaCostTest(unittest.TestCase):
    def test_silent_overlap_keeps_first_offset_without_convolution(self):
        with patch("voice_changer.VoiceChangerV2.np.convolve") as convolve:
            self.assertEqual(_sola_offset(np.zeros(4672), np.arange(4096), 4096), 0)
            convolve.assert_not_called()

    def test_nonzero_overlap_including_quiet_samples_preserves_offset(self):
        rng = np.random.default_rng(211)
        for scale in (1e-20, 0.0001, 1.0, 32000.0):
            overlap = rng.normal(size=640) * scale
            previous = overlap[23:503].copy()
            numerator = np.convolve(overlap, np.flip(previous), "valid")
            norm = np.sqrt(np.convolve(overlap ** 2, np.ones(480), "valid") + 1e-3)
            self.assertEqual(_sola_offset(overlap, previous, 480), np.argmax(numerator / norm))
