from torch import device

from const import EmbedderType
from voice_changer.RVC.embedder.Embedder import Embedder
from voice_changer.RVC.embedder.FairseqContentvec import FairseqContentvec
from voice_changer.RVC.embedder.FairseqHubert import FairseqHubert
from voice_changer.RVC.embedder.FairseqHubertJp import FairseqHubertJp
from voice_changer.RVC.embedder.OnnxContentvec import OnnxContentvec
from voice_changer.RVC.embedder.Whisper import Whisper
from voice_changer.utils.VoiceChangerParams import VoiceChangerParams


class EmbedderManager:
    currentEmbedder: Embedder | None = None
    params: VoiceChangerParams

    @classmethod
    def initialize(cls, params: VoiceChangerParams):
        cls.params = params

    @classmethod
    def getEmbedder(cls, embederType: EmbedderType, isHalf: bool, dev: device) -> Embedder:
        if cls.currentEmbedder is None:
            print("[Voice Changer] generate new embedder. (no embedder)")
            cls.currentEmbedder = cls.loadEmbedder(embederType, isHalf, dev)
        elif cls.currentEmbedder.matchCondition(embederType) is False:
            print("[Voice Changer] generate new embedder. (not match)")
            cls.currentEmbedder = cls.loadEmbedder(embederType, isHalf, dev)
        else:
            print("[Voice Changer] generate new embedder. (anyway)")
            cls.currentEmbedder = cls.loadEmbedder(embederType, isHalf, dev)

            # cls.currentEmbedder.setDevice(dev)
            # cls.currentEmbedder.setHalf(isHalf)
        return cls.currentEmbedder

    @classmethod
    def override(cls, profile, isHalf, dev):
        from voice_changer.RVC.embedder.ApplioHubert import ApplioHubert

        loader = {"hubert_base": FairseqHubert, "hubert-base-japanese": FairseqHubertJp,
                  "contentvec": OnnxContentvec, "whisper": Whisper, "applio": ApplioHubert}[profile.kind]
        return loader().loadModel(str(profile.path), dev, isHalf)

    @classmethod
    def loadEmbedder(cls, embederType: EmbedderType, isHalf: bool, dev: device) -> Embedder:
        # Preserve the historical Fairseq default. Do not switch existing voices to ONNX.
        if embederType == "hubert-base-japanese":
            return FairseqHubertJp().loadModel(cls.params.hubert_base_jp, dev, isHalf)
        if embederType == "whisper":
            return Whisper().loadModel(cls.params.whisper_tiny, dev, isHalf)
        loader = FairseqContentvec if embederType == "contentvec" else FairseqHubert
        return loader().loadModel(cls.params.hubert_base, dev, isHalf)
