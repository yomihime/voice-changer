"""Portable reader and graph guards. No PyTorch or real voice is needed."""
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
import zlib

import numpy as np
import onnx

from model_converter.rvc import portable
from model_converter.cli import convert


class PortableRVC(unittest.TestCase):
    def test_reference_reduction(self):
        v = np.arange(128, dtype=np.float32).reshape(2, 8, 8) / 13
        g = np.array([2., 3.], np.float32).reshape(2, 1, 1)
        out = portable._fold(v, g)
        np.testing.assert_allclose(np.linalg.norm(out, axis=(1, 2)), g.flatten(), rtol=1.e-6)
        with self.assertRaises(ValueError):
            portable._fold(np.zeros_like(v), g)

    def test_weight_free_template(self):
        data = Path(portable.__file__).with_name("rvc48.z").read_bytes()
        graph = onnx.load_from_string(zlib.decompress(data)).graph
        self.assertEqual(len(graph.initializer), 354)
        self.assertEqual([t.name for t in graph.initializer if t.raw_data or t.float_data],
                         ["/dec/m_source/l_sin_gen/RandomUniformLike_output_0"])
        self.assertEqual({p.name for p in graph.input},
                         {"noise", "phase", "excitation", "feats", "p_len", "pitch", "pitchf", "sid"})

    def test_other_sample_grids_and_protocol_four(self):
        import json
        for rate in (32000, 40000):
            data = Path(portable.__file__).with_name(f"rvc{rate // 1000}.z").read_bytes()
            model = onnx.load_from_string(zlib.decompress(data))
            meta = {p.key: p.value for p in model.metadata_props}
            self.assertEqual(json.loads(meta["metadata"])["samplingRate"], rate)
            self.assertTrue(any("vc_excitation_grid" in node.output for node in model.graph.node))
            self.assertFalse(any(t.raw_data for t in model.graph.initializer))
        # STACK_GLOBAL must reject unrecognized names, even with a valid frame.
        with self.assertRaisesRegex(ValueError, "Unknown RVC symbol"):
            portable._decode(b"\x80\x04\x8c\x02os\x8c\x06system\x93.")

    def test_reject_unknown_records_without_publishing(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "model.pth"
            out = source.with_suffix(".onnx")
            for meta in (b"\x80\x02cbuiltins\nlist\n)R.", b"\x80\x02}", b"x" * (2**20 + 1)):
                with ZipFile(source, "w") as z:
                    z.writestr("root/data.pkl", meta)
                with self.assertRaises(ValueError):
                    convert(source, out, portable=True)
                self.assertFalse(out.exists())
            out.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                convert(source, out, portable=True)
            self.assertEqual(out.read_bytes(), b"keep")
