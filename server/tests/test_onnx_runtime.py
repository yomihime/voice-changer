"""ONNX feed and PCM regression tests. No weights or physical devices."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import torch

from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
from voice_changer.RVC.inferencer.OnnxRVCInferencer import OnnxRVCInferencer
from voice_changer.RVC.inferencer.OnnxRVCInferencerNono import OnnxRVCInferencerNono
from voice_changer.RVC.pipeline.Pipeline import Pipeline


class OnnxRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.features = torch.zeros(1, 256, 5).transpose(1, 2)
        self.length = torch.tensor([5])
        self.sid = torch.tensor([0])
        self.pitch = torch.ones((1, 5), dtype=torch.int64)

    def engine(self, cls=OnnxRVCInferencer):
        engine = cls()
        engine.model = Mock()
        engine.cuda_inputs = False
        engine.isHalf = True
        engine.model.run.return_value = [np.array([1, -1, 0], dtype=np.float16)]
        return engine

    def test_fp16_features_noncontiguous_and_positive_full_scale(self):
        engine = self.engine()
        output = engine.infer(self.features, self.length, self.pitch, self.pitch, self.sid, None)
        feeds = engine.model.run.call_args.args[1]
        self.assertEqual(feeds["feats"].dtype, np.float16)
        self.assertTrue(feeds["feats"].flags.c_contiguous)
        self.assertEqual(feeds["pitchf"].dtype, np.float32)
        self.assertEqual(feeds["pitch"].dtype, np.int64)
        self.assertEqual((output * 32767.5).short().tolist(), [32767, -32767, 0])

    def test_no_f0_legacy_shape_and_clip(self):
        engine = self.engine(OnnxRVCInferencerNono)
        engine.isHalf = False
        engine.model.run.return_value = [np.array([[[-2, 3]]], dtype=np.float32)]
        result = engine.infer(self.features, self.length, None, None, self.sid, None)
        self.assertEqual(result.tolist(), [-1, 1])
        feeds = engine.model.run.call_args.args[1]
        self.assertEqual(set(feeds), {"feats", "sid", "p_len"})
        self.assertEqual(feeds["feats"].dtype, np.float32)

    def test_missing_pitch_and_bad_output_are_errors(self):
        engine = self.engine()
        with self.assertRaises(RuntimeError):
            engine.infer(self.features, self.length, None, None, self.sid, None)
        engine.model.run.assert_not_called()
        engine.model.run.return_value = [np.zeros((2, 1, 3), dtype=np.float32)]
        with self.assertRaises(RuntimeError):
            engine.infer(self.features, self.length, self.pitch, self.pitch, self.sid, None)

    def test_unexpected_provider_fallback_fails_at_load(self):
        with patch.object(DeviceManager, "getOnnxExecutionProvider",
                          return_value=(["CUDAExecutionProvider"], [{"device_id": 0}])), \
                patch("onnxruntime.InferenceSession") as session:
            session.return_value.get_providers.return_value = ["CPUExecutionProvider"]
            with self.assertRaisesRegex(RuntimeError, "CUDA"):
                OnnxRVCInferencer().loadModel("test.onnx", 0)

    def test_cpu_package_cannot_silently_run_requested_cuda_decoder(self):
        with patch.object(DeviceManager, "getOnnxExecutionProvider",
                          return_value=(["CPUExecutionProvider"], [{}])), \
                patch.object(DeviceManager, "getDevice", return_value=torch.device("cuda:0")), \
                patch("onnxruntime.InferenceSession") as session:
            with self.assertRaisesRegex(RuntimeError, "CUDA"):
                OnnxRVCInferencer().loadModel("test.onnx", 0)
            session.assert_not_called()

    def test_retrieval_protect_uses_original_unvoiced_features_only(self):
        index = Mock()
        index.search.return_value = (None, np.array([[0], [0]]))
        pipeline = Pipeline(None, None, None, index, 48000, torch.device("cpu"), False)
        pipeline.big_npy = np.ones((1, 3), dtype=np.float32)
        pipeline.extractFeatures = Mock(return_value=torch.zeros(1, 2, 3))
        pipeline.infer = Mock(return_value=torch.zeros(4))
        for f0, expected in ((True, [1, 0.25, 1, 0.25]), (False, [1, 1, 1, 1])):
            pitch = torch.tensor([[100., 0., 100., 0.]]) if f0 else None
            pipeline.extractPitch = Mock(return_value=(pitch, pitch))
            pipeline.exec(0, torch.zeros(640), None, np.zeros((4, 3)), 0,
                          1.0, f0, 0, 12, False, 0, protect=0.25)
            actual = pipeline.infer.call_args.args[0][0, :, 0]
            self.assertEqual(actual.tolist(), expected)

    def test_long_history_is_not_trimmed_again_on_next_onnx_block(self):
        pipeline = Pipeline(None, self.engine(), None, None, 48000, torch.device("cpu"), False)
        pipeline.extractFeatures = Mock(return_value=torch.zeros(1, 165, 3))
        pitch = torch.ones(1, 330)
        pipeline.extractPitch = Mock(return_value=(pitch, pitch))
        pipeline.infer = Mock(return_value=torch.zeros(14400))
        _, history, features = pipeline.exec(0, torch.zeros(330 * 160), None, np.zeros((330, 3)), 0,
                                              0., True, 3., 12, False, 0, out_size=14400)
        self.assertEqual(len(history), 330)
        self.assertEqual(len(features), 330)
        self.assertGreaterEqual(pipeline.infer.call_args.args[0].shape[1], 30)
        self.assertLess(pipeline.infer.call_args.args[0].shape[1], 330)

    def test_explicit_source_inputs_match_decoder_length(self):
        engine = self.engine()
        engine.explicit_sources = True
        engine.infer(self.features, self.length, self.pitch, self.pitch, self.sid, None)
        feeds = engine.model.run.call_args.args[1]
        self.assertEqual(feeds["noise"].shape, (1, 192, 5))
        self.assertEqual(feeds["excitation"].shape, (1, 2400, 1))
        self.assertEqual(feeds["phase"].shape, (1, 1, 1))

    def test_bounded_compute_pool(self):
        for provider in ("CUDAExecutionProvider", "CPUExecutionProvider"):
            options = DeviceManager.onnx_options([provider])
            self.assertIn(options.intra_op_num_threads, range(1, 5))
            self.assertEqual(options.get_session_config_entry("session.intra_op.allow_spinning"), "0")

    def test_feature_precision_independent_of_input_order(self):
        with patch("onnxruntime.InferenceSession") as session:
            session.return_value.get_providers.return_value = ["CPUExecutionProvider"]
            session.return_value.get_inputs.return_value = [
                SimpleNamespace(name="p_len", type="tensor(int64)"),
                SimpleNamespace(name="feats", type="tensor(float16)"),
            ]
            engine = OnnxRVCInferencer().loadModel("test.onnx", -1)
            self.assertTrue(engine.isHalf)
