"""CPU stream tests with synthetic input. No audio devices or downloads."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from voice_changer.Beatrice.open_stream import Stream


def _tone(count):
    return (10000 * np.sin(np.arange(count) * 2 * np.pi * 193 / 48000)).astype(np.int16)


class OpenStreamTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        # Exactly the five exported tensors, no metadata or native runtime.
        for name, size in [
            ("speaker_embeddings", 4608 + 2 * 229888),
            ("phone_extractor", 7244608),
            ("pitch_estimator", 3499136),
            ("waveform_generator", 7921664),
            ("embedding_setter", 264192),
        ]:
            with (self.path / (name + ".bin")).open("wb") as file:
                file.truncate(size)

    def create(self):
        stream = Stream(self.path)
        self.addCleanup(stream.close)
        return stream

    def test_zero_network_inference_does_not_change_torch_state(self):
        rng, threads = torch.get_rng_state(), torch.get_num_threads()
        stream = self.create()
        self.assertEqual(stream.speaker_count, 2)
        for size in [0, 7680, 3840, 128, 1024, 1, 8192, 48001]:
            pcm = _tone(2 * size)[::2]
            before = pcm.copy()
            output = stream.process(pcm)
            self.assertEqual(output.dtype, np.int16)
            self.assertEqual(output.shape, pcm.shape)
            self.assertFalse(output.any())
            np.testing.assert_array_equal(pcm, before)
        stream.reset()
        stream.close()
        self.assertTrue(torch.equal(rng, torch.get_rng_state()))
        self.assertEqual(threads, torch.get_num_threads())

    def test_weight_sizes_and_values(self):
        with (self.path / "pitch_estimator.bin").open("r+b") as file:
            file.write(b"\x00\x7c")  # FP16 +infinity
        with self.assertRaisesRegex(ValueError, "pitch_estimator"):
            Stream(self.path)
        for length in (0, 4608, 4608 + 229889, 4608 + 257 * 229888):
            with (self.path / "speaker_embeddings.bin").open("wb") as file:
                file.truncate(length)
            with self.assertRaisesRegex(ValueError, "speaker"):
                Stream(self.path)

    def test_controls_validation_and_close(self):
        stream = self.create()
        stream.configure(1, 1.25)
        for speaker, pitch in [(True, 0), (2, 0), (-1, 0), (1, -25), (1, 25), (1, np.nan), (1, np.inf)]:
            with self.assertRaises(ValueError):
                stream.configure(speaker, pitch)
        self.assertEqual((stream.speaker, stream.pitch), (1, 1.25))
        for pcm in [np.zeros(1, np.float32), np.zeros((1, 2), np.int16)]:
            with self.assertRaisesRegex(ValueError, "mono"):
                stream.process(pcm)
        stream.close()
        stream.close()
        for operation in (stream.reset, lambda: stream.configure(0, 0), lambda: stream.process(_tone(0))):
            with self.assertRaisesRegex(RuntimeError, "closed"):
                operation()

    def test_invalid_output_restores_threads_and_resets_audio(self):
        stream = self.create()
        threads = torch.get_num_threads()
        with patch.object(stream, "_network", return_value=torch.full((11040,), float("nan"))):
            with self.assertRaisesRegex(RuntimeError, "invalid samples"):
                stream.process(_tone(7680))
        self.assertEqual(torch.get_num_threads(), threads)
        self.assertFalse(stream._input.any())
        self.assertFalse(stream.process(_tone(3840)).any())


@unittest.skipUnless(os.environ.get("VC_BEATRICE_TEST_MODEL"), "requires a local rc.0 model")
class OpenModelTest(unittest.TestCase):
    def test_independent_streams_reset_pitch_and_speaker(self):
        path = Path(os.environ["VC_BEATRICE_TEST_MODEL"])
        a, b = Stream(path), Stream(path)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        chunks = [_tone(size) for size in (7680, 128, 1024, 3840, 256, 11520)]
        first = []
        for chunk in chunks:
            out = a.process(chunk)
            np.testing.assert_array_equal(out, b.process(chunk))
            first.append(out)
        self.assertTrue(np.concatenate(first).any())
        a.reset()
        for chunk, expected in zip(chunks, first):
            np.testing.assert_array_equal(a.process(chunk), expected)
        a.configure(0, 3)
        b.configure(0, 3)
        a.reset()
        raised = a.process(chunks[0])
        self.assertFalse(np.array_equal(raised, first[0]))
        self.assertFalse(np.array_equal(raised, b.process(chunks[0])))
        if a.speaker_count > 1:
            a.configure(1, 0)
            b.configure(1, 0)
            changed = a.process(chunks[0])
            self.assertFalse(np.array_equal(changed, first[0]))
            np.testing.assert_array_equal(changed, b.process(chunks[0]))


if __name__ == "__main__":
    unittest.main()
