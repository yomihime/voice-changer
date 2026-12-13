import torch
from const import EnumInferenceTypes
from voice_changer.RVC.inferencer.OnnxRVCInferencer import OnnxRVCInferencer


class OnnxRVCInferencerNono(OnnxRVCInferencer):
    def loadModel(self, file: str, gpu: int, inferencerTypeVersion: str | None = None):
        super().loadModel(file, gpu, inferencerTypeVersion)
        self.setProps(EnumInferenceTypes.onnxRVCNono, file, self.isHalf, gpu)
        return self

    def infer(self, feats, pitch_length, pitch, pitchf, sid, convert_length):
        return self._run({
            "feats": (feats, torch.float16 if self.isHalf else torch.float32),
            "p_len": (pitch_length, torch.int64),
            "sid": (sid, torch.int64),
        })
