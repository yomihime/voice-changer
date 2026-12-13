import torch
from torch import device
from voice_changer.RVC.embedder.Embedder import Embedder

from voice_changer.RVC.embedder.whisper.audio import log_mel_spectrogram
from .whisper.whisper import load_model
import torch.nn.functional as F


class Whisper(Embedder):
    def loadModel(self, file: str, dev: device, isHalf: bool = True) -> Embedder:
        super().setProps("whisper", file, dev, isHalf)

        whisper = load_model(file).eval().to(dev)

        self.model = whisper
        return self

    @torch.no_grad()
    def extractFeatures(self, audio: torch.Tensor, embOutputLayer=0, useFinalProj=False) -> torch.Tensor:
        audio = torch.as_tensor(audio, device=self.dev, dtype=torch.float32)
        if audio.ndim == 2:
            audio = audio.squeeze(0)
        if audio.ndim != 1:
            raise ValueError("Whisper expects one mono stream")
        mel = log_mel_spectrogram(audio).to(self.model.device)
        features = self.model.encoder(mel.unsqueeze(0))
        if features.shape[-1] != 384:
            raise ValueError("Expected Whisper tiny")
        padded = F.pad(features, (0, 384))
        return padded.half() if self.isHalf else padded.float()
