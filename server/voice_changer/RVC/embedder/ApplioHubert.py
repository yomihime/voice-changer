"""Offline, local Hugging Face HuBERT directories with safetensors weights."""

import torch
from voice_changer.RVC.embedder.Embedder import Embedder


class ApplioHubert(Embedder):
    def loadModel(self, file, dev, isHalf):
        from transformers import HubertModel

        self.setProps("applio", file, dev, isHalf)
        self.model = HubertModel.from_pretrained(file, local_files_only=True, use_safetensors=True).eval().to(dev)
        if self.model.config.hidden_size != 768 or self.model.config.num_hidden_layers != 12:
            raise ValueError("Expected 12-layer 768-channel HuBERT")
        if isHalf:
            self.model.half()
        return self

    @torch.no_grad()
    def extractFeatures(self, feats, embOutputLayer, useFinalProj):
        return self.model(feats.to(dtype=self.model.dtype)).last_hidden_state
