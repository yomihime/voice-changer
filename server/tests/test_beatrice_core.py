"""Core contract tests. Optional integration tests use synthetic PCM only."""

import ctypes as ct
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np

from voice_changer.Beatrice import stream


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.dll = Mock()

        def load(directory, handle, count):
            ct.cast(count, ct.POINTER(ct.c_int))[0] = 2
            return 0

        self.dll.vc_beatrice_open.side_effect = load
        self.dll.vc_beatrice_reset.return_value = 0
        self.dll.vc_beatrice_process.return_value = 0
        patcher = patch.object(stream, "_library", return_value=self.dll)
        patcher.start()
        self.addCleanup(patcher.stop)

    def create(self):
        session = stream.Stream(Path("model"))
        self.addCleanup(session.close)
        return session

    def test_signed_pcm_scale_clip_and_strided_input(self):
        session = self.create()
        pcm = np.array([32767, 8, -32768, 0], np.int16)[::2]

        def convert(handle, ptr, count, pitch):
            samples = (ct.c_float * count).from_address(ptr)
            self.assertEqual(list(samples), [32767 / 32768, -1.0])
            samples[:] = [1.2, -1.2]
            return 0

        self.dll.vc_beatrice_process.side_effect = convert
        np.testing.assert_array_equal(session.process(pcm), pcm)
        self.assertEqual(session.process(pcm[:0]).size, 0)
        self.dll.vc_beatrice_process.assert_called_once()

    def test_pitch_preserves_state_speaker_resets_it(self):
        session = self.create()
        session.configure(0, 1.25)
        self.dll.vc_beatrice_reset.assert_called_once()
        session.configure(1, -24)
        self.assertEqual(self.dll.vc_beatrice_reset.call_count, 2)
        for speaker, pitch in [(2, 0), (-1, 0), (0, 25), (0, float("nan"))]:
            with self.assertRaises(ValueError):
                session.configure(speaker, pitch)
        self.assertEqual((session.speaker, session.pitch), (1, -24))

    def test_errors_and_close_are_explicit(self):
        session = self.create()
        for pcm in (np.zeros(1, np.float32), np.zeros((2, 1), np.int16)):
            with self.assertRaises(ValueError):
                session.process(pcm)
        self.dll.vc_beatrice_process.return_value = -1
        with self.assertRaisesRegex(RuntimeError, "process"):
            session.process(np.zeros(1, np.int16))
        session.close()
        session.close()
        self.dll.vc_beatrice_close.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            session.reset()

    def test_invalid_initial_speaker_releases_model(self):
        with self.assertRaises(ValueError):
            stream.Stream(Path("model"), speaker=2)
        self.dll.vc_beatrice_close.assert_called_once()


class LibraryTest(unittest.TestCase):
    def test_default_only_probes_the_server_plugin(self):
        plugin = Path(stream.__file__).resolve().parents[2] / "plugins/beatrice/vc_beatrice_rc0.dll"
        with patch.dict(os.environ), patch.object(stream, "_bind", side_effect=OSError) as bind:
            os.environ.pop("VC_BEATRICE_DLL", None)
            self.assertFalse(stream.available())
            bind.assert_called_once_with(plugin)

    def test_explicit_override_does_not_fall_back_to_plugin_or_build_cache(self):
        path = Path(__file__).resolve().parent / "external" / "vc_beatrice_rc0.dll"
        with patch.dict(os.environ, VC_BEATRICE_DLL=str(path)), patch.object(stream, "_bind") as bind:
            self.assertTrue(stream.available())
            bind.assert_called_once_with(path)
            bind.side_effect = AttributeError("Missing bridge export")
            self.assertFalse(stream.available())
            self.assertEqual(bind.call_count, 2)

    def test_relative_dll_path_is_rejected(self):
        with patch.dict(os.environ, VC_BEATRICE_DLL="test.dll"), patch.object(ct, "CDLL") as load:
            self.assertFalse(stream.available())
            load.assert_not_called()


@unittest.skipUnless(os.environ.get("VC_BEATRICE_TEST_MODEL") and stream.available(),
                     "requires a local rc.0 model and the optional bridge")
class NativeStreamTest(unittest.TestCase):
    def test_reset_and_chunk_boundaries(self):
        session = stream.Stream(Path(os.environ["VC_BEATRICE_TEST_MODEL"]))
        self.addCleanup(session.close)
        x = (10000 * np.sin(np.arange(24073) * 2 * np.pi * 193 / 48000)).astype(np.int16)
        y = session.process(x)
        self.assertEqual(y.shape, x.shape)
        self.assertEqual(y.dtype, x.dtype)
        self.assertTrue(np.any(y))
        session.reset()
        chunks = np.split(x, [1, 479, 480, 481, 981, 10600, 20200, len(x) - 1])
        np.testing.assert_array_equal(np.concatenate([session.process(c) for c in chunks]), y)
        session.configure(0, 5)
        session.reset()
        self.assertFalse(np.array_equal(session.process(x), y))
        if session.speaker_count > 1:
            session.configure(session.speaker_count - 1, 0)
            self.assertFalse(np.array_equal(session.process(x), y))


if __name__ == "__main__":
    unittest.main()
