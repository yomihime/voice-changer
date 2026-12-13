"""Local VCClient ContentVec 500 graph. Only used by explicit overrides."""

import torch
from voice_changer.RVC.embedder.Embedder import Embedder


class OnnxContentvec(Embedder):
    def loadModel(self, file, dev, isHalf=False):
        import onnxruntime as ort

        config = ort.SessionOptions()
        config.intra_op_num_threads = 2
        config.inter_op_num_threads = 1
        providers = ["CPUExecutionProvider"]
        if dev.type == "cuda":
            providers.insert(0, ("CUDAExecutionProvider", {"device_id": dev.index or 0}))
        self.session = ort.InferenceSession(file, sess_options=config, providers=providers)
        if dev.type == "cuda" and self.session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("ContentVec CUDA provider unavailable")
        self.setProps("contentvec", file, dev, isHalf)
        return self

    def extractFeatures(self, feats, embOutputLayer=9, useFinalProj=True):
        output = {(9, True): "units9", (12, False): "unit12"}[embOutputLayer, useFinalProj]
        audio = feats.detach().float().cpu().contiguous().numpy()
        result, = self.session.run([output], {"audio": audio})
        return torch.from_numpy(result).to(self.dev, dtype=torch.float16 if self.isHalf else torch.float32)
