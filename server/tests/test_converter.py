"""Exercise the portable converter without a server process or an audio device."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import onnxruntime as ort
import torch

from model_converter.beatrice.export import export
from model_converter.rvc.codec import inspect_onnx


class ConverterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "voice.onnx"

    def test_package_without_server(self):
        folder = Path(__file__).resolve().parents[1] / "model_converter"
        shutil.copytree(folder, self.root / "model_converter", ignore=shutil.ignore_patterns("__pycache__"))
        code = """import sys
sys.path.insert(0, sys.argv[1])
from model_converter.rvc import codec, stream_graph, quantize
assert 'torch' not in sys.modules
from model_converter.rvc import export
from model_converter.beatrice import export
assert not {'voice_changer', 'const', 'data.ModelSlot', 'hybrid'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-B", "-c", code, str(self.root)],
                       cwd=self.root, check=True, timeout=60)

    def test_fixed_window_and_format_boundary(self):
        self.addCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(2)
        for name, size in (("speaker_embeddings", 4608 + 229888), ("phone_extractor", 7244608),
                           ("pitch_estimator", 3499136), ("waveform_generator", 7921664),
                           ("embedding_setter", 264192)):
            with (self.root / (name + ".bin")).open("wb") as f:
                f.truncate(size)
        for kwargs in (dict(block_ms=81), dict(speaker=1)):
            with self.assertRaises(ValueError):
                export(self.root, self.output, **kwargs)
            self.assertFalse(self.output.exists())
        export(self.root, self.output, block_ms=80)
        with self.assertRaises(FileExistsError):
            export(self.root, self.output)
        with self.assertRaises(ValueError):
            inspect_onnx(self.output, hybrid=True)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        session = ort.InferenceSession(str(self.output), options, providers=["CPUExecutionProvider"])
        feed = dict(wave=np.zeros((1, 1, 6080), np.float32), noise=np.zeros((1, 9360), np.float32),
                    phase=np.array([0.2], np.float64), shift_bins=np.array([0], np.int64))
        audio, phase = session.run(None, feed)
        self.assertEqual(audio.shape, (9120,))
        self.assertFalse(audio.any())
        self.assertTrue(0 <= phase[0] < 1)
        feed["phase"] = phase
        _, next_phase = session.run(None, feed)
        self.assertNotEqual(phase[0], next_phase[0])


@unittest.skipUnless(os.environ.get("VC_BEATRICE_TEST_MODEL"), "requires a local rc.0 model")
class RealModelTest(unittest.TestCase):
    def test_reference_match_with_shift(self):
        from voice_changer.Beatrice.open_stream import Stream
        from unittest.mock import patch
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2]), *sys.path]):
            from scripts.benchmark_beatrice import Decoder

        folder = Path(os.environ["VC_BEATRICE_TEST_MODEL"])
        graph = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rc0.onnx"
        self.addCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(2)
        export(folder, graph)
        reference = Stream(folder, pitch=3)
        candidate = Stream(folder, pitch=3, network_factory=lambda _: Decoder(graph, "cpu", 0, 160))
        self.addCleanup(reference.close)
        self.addCleanup(candidate.close)
        blocks = (9000 * np.sin(np.arange(7680 * 6) * 2 * np.pi * 195 / 48000)).astype(np.int16).reshape(6, -1)
        x = np.concatenate([reference.process(v) for v in blocks]).astype(float)
        y = np.concatenate([candidate.process(v) for v in blocks]).astype(float)
        self.assertGreater(np.linalg.norm(x), 0)
        self.assertLess(np.linalg.norm(x - y), 0.01 * np.linalg.norm(x))
        candidate.reset()
        np.testing.assert_array_equal(candidate.process(blocks[0]), y[:7680])
