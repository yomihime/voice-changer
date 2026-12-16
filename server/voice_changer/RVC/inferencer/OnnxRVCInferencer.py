import numpy as np
import onnxruntime
import torch

from const import EnumInferenceTypes
from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
from voice_changer.RVC.inferencer.Inferencer import Inferencer


class OnnxRVCInferencer(Inferencer):
    def loadModel(self, file: str, gpu: int, inferencerTypeVersion: str | None = None):
        self.setProps(EnumInferenceTypes.onnxRVC, file, True, gpu)
        manager = DeviceManager.get_instance()
        providers, options = manager.getOnnxExecutionProvider(gpu)
        if providers[0] == "CPUExecutionProvider" and manager.getDevice(gpu).type == "cuda":
            raise RuntimeError("RVC ONNX CUDA provider unavailable. Select CPU or install ONNX Runtime GPU.")
        session = onnxruntime.InferenceSession(
            file, sess_options=DeviceManager.onnx_options(providers),
            providers=providers, provider_options=options,
        )
        self.cuda_inputs = gpu >= 0 and session.get_providers()[0] == "CUDAExecutionProvider"
        if providers[0] == "CUDAExecutionProvider" and not self.cuda_inputs:
            raise RuntimeError("RVC ONNX CUDA provider failed to initialize")
        feature_type = next((item.type for item in session.get_inputs() if item.name == "feats"), None)
        if feature_type not in {"tensor(float16)", "tensor(float)"}:
            raise RuntimeError("Invalid ONNX feature input")
        self.isHalf = feature_type == "tensor(float16)"
        self.explicit_sources = any(item.name == "noise" for item in session.get_inputs())
        self.model = session
        self.inferencerTypeVersion = inferencerTypeVersion
        return self

    def _run(self, inputs):
        # Keep each contiguous allocation alive until ORT has finished with
        # its raw pointer. Feature views may be transposed or offset.
        tensors = {name: value.detach().to(dtype=dtype).contiguous()
                   for name, (value, dtype) in inputs.items()}
        if self.cuda_inputs:
            binding = self.model.io_binding()
            for name, value in tensors.items():
                if value.is_cuda and value.device.index == self.gpu:
                    dtype = {torch.float16: np.float16, torch.float32: np.float32,
                             torch.int64: np.int64}[value.dtype]
                    binding.bind_input(name, "cuda", self.gpu, dtype, tuple(value.shape), value.data_ptr())
                else:
                    binding.bind_cpu_input(name, value.cpu().numpy())
            # ORT has a separate stream. Wait for the producer once, without
            # moving the features through host memory. SOLA consumes CPU PCM.
            torch.cuda.current_stream(self.gpu).synchronize()
            binding.bind_output("audio", "cpu")
            self.model.run_with_iobinding(binding)
            audio = binding.get_outputs()[0].numpy()
        else:
            feeds = {name: value.cpu().numpy() for name, value in tensors.items()}
            audio = self.model.run(["audio"], feeds)[0]

        if audio.ndim == 3 and audio.shape[:2] == (1, 1):
            audio = audio[0, 0]
        if audio.ndim != 1 or not audio.size:
            raise RuntimeError("Invalid RVC ONNX audio output")
        # Scaling +1.0 by 32767.5 in half precision would wrap to -32768.
        return torch.from_numpy(audio).float().clamp_(-1, 1)

    def infer(self, feats, pitch_length, pitch, pitchf, sid, convert_length):
        if pitch is None or pitchf is None:
            raise RuntimeError("RVC pitch input missing")
        inputs = {
            "feats": (feats, torch.float16 if self.isHalf else torch.float32),
            "p_len": (pitch_length, torch.int64),
            "pitch": (pitch, torch.int64),
            "pitchf": (pitchf, torch.float32),
            "sid": (sid, torch.int64),
        }
        if getattr(self, "explicit_sources", False):
            # The eight-port export takes the same standard normal sources
            # that the five-port graph samples internally.
            n = feats.shape[1]
            inputs.update(
                noise=(torch.randn(1, 192, n, device=feats.device), torch.float32),
                excitation=(torch.randn(1, n * 480, 1, device=feats.device), torch.float32),
                phase=(torch.zeros(1, 1, 1, device=feats.device), torch.float32),
            )
        return self._run(inputs)

    def getInferencerInfo(self):
        info = super().getInferencerInfo()
        info["onnxExecutionProvider"] = self.model.get_providers()
        info["onnxInputBinding"] = "cuda" if self.cuda_inputs else "cpu"
        return info
