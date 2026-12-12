"""CPU-only RVC conversion tests with generated, small networks."""

from contextlib import chdir
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np
import onnx
import onnxruntime as ort
import torch

from voice_changer.RVC.onnx_tools import convert_onnx, inspect_onnx
from voice_changer.RVC.onnxExporter import export2onnx as exporter
from voice_changer.RVC.int8_export import _quantize
from voice_changer.RVC.library_files import validate_calibration
from voice_changer.VoiceChangerParamsManager import VoiceChangerParamsManager


def checkpoint(version, f0):
    config = [17, 4, 8, 8, 16, 2, 1, 3, 0, "1", [3], [[1, 3, 5]],
              [10, 8, 2, 2], 32, [20, 16, 4, 4], 1, 8, 32000]
    network = {
        ("v1", True): exporter.SynthesizerTrnMs256NSFsid_ONNX,
        ("v1", False): exporter.SynthesizerTrnMs256NSFsid_nono_ONNX,
        ("v2", True): exporter.SynthesizerTrnMs768NSFsid_ONNX,
        ("v2", False): exporter.SynthesizerTrnMs768NSFsid_nono_ONNX,
    }[version, f0](*config, is_half=False)
    del network.enc_q
    return dict(config=config, version=version, f0=int(f0), weight=network.state_dict())


class OnnxToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.addClassCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)
        cls.source = cls.root / "声.pth"
        cls.good = cls.root / "声.onnx"
        torch.save(checkpoint("v2", True), cls.source)
        convert_onnx(cls.source, cls.good, "fp32")

    def test_round_trip_and_dynamic_lengths(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        for version, f0, precision in [
            ("v2", True, "fp32"), ("v2", False, "fp16"),
            ("v1", True, "fp16"), ("v1", False, "fp32"),
        ]:
            with self.subTest(version=version, f0=f0, precision=precision):
                result = self.good
                if (version, f0) != ("v2", True):
                    source = self.root / "other.pth"
                    torch.save(checkpoint(version, f0), source)
                    result = self.root / f"{version}-{f0}.onnx"
                    convert_onnx(source, result, precision)
                slot = inspect_onnx(result)
                self.assertTrue(slot.isONNX)
                self.assertEqual((slot.modelFile, slot.precision, slot.version, slot.f0),
                                 (result.name, precision, version + ".1", f0))
                runtime = ort.InferenceSession(str(result), options, providers=["CPUExecutionProvider"])
                dtype = np.float16 if precision == "fp16" else np.float32
                for frames in (17, 32):
                    feeds = dict(feats=np.zeros((1, frames, slot.embChannels), dtype=dtype),
                                 p_len=np.array([frames], np.int64), sid=np.array([0], np.int64))
                    if f0:
                        feeds.update(pitch=np.ones((1, frames), np.int64),
                                     pitchf=np.full((1, frames), 120, np.float32))
                    audio, = runtime.run(None, feeds)
                    self.assertEqual(audio.shape, (frames * 320,))
                    self.assertEqual(audio.dtype, dtype)
                    self.assertTrue(np.isfinite(audio).all())

    def reject(self, model):
        path = self.root / "invalid.onnx"
        path.write_bytes(model.SerializeToString())
        with self.assertRaises(ValueError):
            inspect_onnx(path)

    def test_requires_matching_metadata_and_signature(self):
        for key, bad in (("application", "other"), ("version", "9"), ("samplingRate", 40000), ("precision", "int8"),
                         ("f0", 1), ("embChannels", 256), ("modelType", "onnxRVCNono")):
            with self.subTest(key=key):
                model = onnx.load(self.good)
                prop = model.metadata_props[0]
                prop.value = json.dumps({**json.loads(prop.value), key: bad})
                self.reject(model)
        model = onnx.load(self.good)
        model.graph.input[3].type.tensor_type.elem_type = onnx.TensorProto.FLOAT16
        self.reject(model)
        model = onnx.load(self.good)
        model.graph.input[0].type.tensor_type.shape.dim[1].dim_value = 16
        self.reject(model)
        model = onnx.load(self.good)
        model.graph.output[0].name = "other"
        self.reject(model)

    def test_rejects_external_and_nested_tensors_before_checker(self):
        for location in ("initializer", "constant", "subgraph", "function"):
            with self.subTest(location=location), patch.object(onnx.checker, "check_model") as checker:
                model = onnx.load(self.good)
                if location == "initializer":
                    tensor = model.graph.initializer[0]
                elif location == "constant":
                    tensor = next(n.attribute[0].t for n in model.graph.node if n.op_type == "Constant")
                elif location == "subgraph":
                    tensor = model.graph.node[0].attribute.add().g.initializer.add()
                else:
                    tensor = model.functions.add().node.add().attribute.add().t
                tensor.data_location = onnx.TensorProto.EXTERNAL
                tensor.external_data.add(key="location", value="../other")
                self.reject(model)
                checker.assert_not_called()

    def test_rejects_unrelated_graph_with_copied_metadata(self):
        model = onnx.load(self.good)
        model.graph.ClearField("node")
        model.graph.ClearField("initializer")
        model.graph.node.add(op_type="Identity", input=["feats"], output=["audio"])
        self.reject(model)

    def test_calibration_limits(self):
        path = self.root / "calibration.wav"

        def write(rate=16000, seconds=3, channels=1, width=2):
            with wave.open(str(path), "wb") as wav:
                wav.setparams((channels, width, rate, 0, "NONE", ""))
                wav.writeframes(bytes(rate * seconds * channels * width))

        for kwargs in ({}, dict(channels=2, rate=96000, seconds=30)):
            write(**kwargs)
            validate_calibration(path)
        for kwargs in (dict(rate=15999), dict(rate=96001), dict(seconds=2), dict(seconds=31),
                       dict(channels=3), dict(width=1), dict(width=3)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                write(**kwargs)
                validate_calibration(path)
        write()
        good = path.read_bytes()
        for bad in (good[:-1], good + b"extra", good[:34] + b"\x0f" + good[35:],
                    good[:20] + b"\x03" + good[21:], good[:28] + bytes(4) + good[32:]):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                validate_calibration(path)
        with self.assertRaises(ValueError):
            convert_onnx(self.source, self.root / "bad.onnx", "fp32", calibration=path)

    def test_timed_out_calibration_leaves_no_output(self):
        path = self.root / "sample.wav"
        dest = self.root / "timeout.onnx"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(96000))
        params = SimpleNamespace(hubert_base=str(self.good), rmvpe_onnx="pretrain/rmvpe.onnx")
        with patch.object(VoiceChangerParamsManager.get_instance(), "params", params), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 180)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                convert_onnx(self.source, dest, "int8", calibration=path)
        options = run.call_args.kwargs
        self.assertEqual(options["cwd"].parent, self.root.resolve())
        self.assertEqual(options["env"]["CUDA_VISIBLE_DEVICES"], "-1")
        self.assertEqual(options["timeout"], 180)
        self.assertFalse(options["cwd"].exists())
        self.assertFalse(dest.exists())

    def test_static_s8s8_conv_and_rejection_of_malformed_qdq(self):
        inputs = dict(feats=np.ones((1, 24, 768), np.float32),
                      p_len=np.array([24], np.int64), sid=np.array([0], np.int64),
                      pitch=np.ones((1, 24), np.int64), pitchf=np.full((1, 24), 125, np.float32))
        path = self.root / "static.onnx"
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        # ORT's native shape inference needs ASCII filenames on Windows.
        with chdir(self.root):
            base = Path("base.onnx")
            base.write_bytes(self.good.read_bytes())
            _quantize(base, Path(path.name), [inputs], options)
        self.assertEqual(inspect_onnx(path).precision, "int8")
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        runtime = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        audio, = runtime.run(None, inputs)
        self.assertEqual(audio.shape, (24 * 320,))
        self.assertTrue(np.isfinite(audio).all())
        for damage in ("axis", "scale", "unsigned", "bypass", "name", "mismatch", "external"):
            with self.subTest(damage=damage), patch.object(onnx.checker, "check_model") as checker:
                model = onnx.load(path)
                nodes = model.graph.node
                weights = {w.name: w for w in model.graph.initializer}
                dq = next(n for n in nodes if n.op_type == "DequantizeLinear"
                          and n.input[0] == "enc_p.proj.weight_quantized")
                if damage == "axis":
                    dq.attribute[0].i = 1
                elif damage == "scale":
                    scale = weights[dq.input[1]]
                    scale.CopyFrom(onnx.numpy_helper.from_array(np.full(scale.dims, np.nan, np.float32), scale.name))
                elif damage == "unsigned":
                    weights[dq.input[0]].data_type = onnx.TensorProto.UINT8
                elif damage == "bypass":
                    next(n for n in nodes if n.op_type == "Conv").input[0] = "feats"
                elif damage == "name":
                    weights[dq.input[0]].name = dq.input[0] = "other"
                elif damage == "mismatch":
                    next(n for n in nodes if n.op_type == "QuantizeLinear").input[1] = dq.input[1]
                elif damage == "external":
                    weights[dq.input[1]].external_data.add(key="location", value="external")
                self.reject(model)
                checker.assert_not_called()

    def test_no_overwrite_or_unsafe_retry(self):
        original = self.source.read_bytes()
        with self.assertRaises(FileExistsError):
            convert_onnx(self.source, self.source, "fp32")
        self.assertEqual(original, self.source.read_bytes())
        result = self.root / "failure.onnx"
        with patch.object(torch, "load", side_effect=RuntimeError()) as load:
            with self.assertRaises(RuntimeError):
                convert_onnx(self.source, result, "fp16")
            load.assert_called_once_with(self.source, map_location="cpu", weights_only=True)
        with self.assertRaises(ValueError):
            convert_onnx(self.source, result, "int8")
        bad = checkpoint("v1", True)
        bad["weight"].pop("emb_g.weight")
        source = self.root / "incomplete.pth"
        torch.save(bad, source)
        with self.assertRaises(RuntimeError):
            convert_onnx(source, result, "fp16")
        self.assertFalse(result.exists())
