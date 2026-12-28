"""VCC v3 for standard RVC v2 streams. Keep Legacy for incompatible pipelines."""
from pathlib import Path

import numpy as np
import torch
from mods.log_control import VoiceChangaerLogger

from .legacy import LegacyRvcBackend
from .rvcn import ENGINE_VERSION, Stream

log = VoiceChangaerLogger.get_instance().getLogger()


def compatible(slot):
    return (not slot.isONNX and slot.modelType == "pyTorchRVCv2"
            and slot.embChannels == 768 and slot.embedder == "hubert_base"
            and not slot.override_embedder and slot.samplingRate in (32000, 40000, 48000)
            and Path(slot.modelFile).suffix.lower() == ".pth")


class NativeRvcBackend(LegacyRvcBackend):
    # Keep the legacy protocol identifier for existing clients and stored settings.
    # A native stream owns its graph and history. Never fork it as a CUDA pipeline.
    stream = None
    stream_key = None
    fallback = None

    def load_model(self):
        self.unload_model()
        self.fallback = None
        self.folder = Path(self.config.params.model_dir) / str(self.config.slot.slotIndex)
        self.model = self.folder / Path(self.config.slot.modelFile).name
        if not self.model.is_file():
            raise FileNotFoundError(self.model)
        self.metrics.reset()

    def warmup(self):
        # The first PCM request defines the native graph shape, including the
        # actual callback length and overlap. Do not compile a guessed shape.
        self._ready = True

    def _close_stream(self):
        if self.stream is not None:
            self.stream.close()
        self.stream = self.stream_key = None

    def unload_model(self):
        self._close_stream()
        super().unload_model()

    def reset_stream(self):
        if self.stream is not None:
            self.stream.reset()
        super().reset_stream()

    def _legacy(self, reason):
        self._close_stream()
        log.warning("VCC v3 using Legacy compatibility path: %s", reason)
        super().load_model()
        super().warmup()
        self.fallback = reason
        return False

    def change_embedder(self, key, persist):
        if self.pipeline is None:
            self._legacy("custom embedder")
        super().change_embedder(key, persist)

    def prepare_native(self, frames, overlap):
        if self._shared or (self.pipeline is not None and self.fallback not in ("packet timing", "pitch detector")):
            return False
        s = self.settings
        rate = self.input_sample_rate
        if s.f0Detector not in ("rmvpe", "rmvpe_onnx"):
            return False if self.pipeline else self._legacy("pitch detector")
        # The host has a fixed packet contract. Never pad or discard an
        # incomplete rvcn chunk, or silently add a packet of buffering.
        if (frames * 100 % rate or not 1 <= frames * 100 // rate <= 200
                or self.output_sample_rate % 100 or overlap <= 0
                or not 0 <= s.extraConvertSize <= 10 * rate):
            return False if self.pipeline else self._legacy("packet timing")
        chunk = frames * 100 // rate
        fade = min(chunk, 50, max(1, overlap * 100 // rate))
        context = round(s.extraConvertSize * 100 / rate)
        key = (rate, self.output_sample_rate, chunk, context, fade, s.dstId, bool(s.indexRatio))
        if self.stream_key == key:
            return True
        idx = self.config.slot.indexFile
        if s.indexRatio and not idx:
            return self._legacy("missing index")
        gpu = s.gpu if torch.cuda.is_available() else -1
        try:
            if gpu >= 0:
                torch.cuda.init()
            params = self.config.params
            stream = Stream(
                gpu, model=str(self.model).encode(), hubert=str(params.hubert_base).encode(),
                rmvpe=str(params.rmvpe).encode(), rate_in=rate, rate_out=self.output_sample_rate,
                chunk=chunk / 100, context=context / 100, fade=fade / 100, speaker=s.dstId,
                pitch=s.tran, protect=s.protect, ratio=s.indexRatio,
                index=str(self.folder / Path(idx).name).encode() if s.indexRatio else None,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            log.warning("rvcn stream unavailable: %s", exc)
            return self._legacy("native stream unavailable")
        self._close_stream()
        self.pipeline = self.fallback = None
        self.stream, self.stream_key = stream, key
        log.info("VCC v3 %s", stream.description)
        return True

    def _infer(self, request):
        if self.pipeline is not None:
            return super()._infer(request)
        s = self.settings
        try:
            self.stream.update(s.tran, s.indexRatio, s.protect)
            pcm = request.audio
            if s.silentThreshold > 0 and np.max(np.abs(pcm.astype(np.float32))) < s.silentThreshold * 32768:
                pcm = np.zeros_like(pcm)
            result = self.stream.process(pcm)
            if len(result) * request.input_sample_rate != len(pcm) * request.output_sample_rate:
                raise RuntimeError("Unexpected VCC v3 output duration")
            return result
        except Exception:
            self._close_stream()
            raise

    def get_model_info(self):
        info = super().get_model_info()
        if self.pipeline is not None:
            return dict(info, legacyReason=self.fallback)
        gpu = self.settings.gpu
        # IPC v1 verifies the selected hardware using the CUDA ordinal. The
        # execution API is separate and the adapter is matched by LUID.
        accelerated = gpu >= 0 and torch.cuda.is_available()
        return dict(info, nativeEngine=f"rvcn-{ENGINE_VERSION}",
                    device=f"cuda:{gpu}" if accelerated else "cpu",
                    executionProvider="DirectML" if accelerated else "CPU",
                    nativeStream=self.stream.description if self.stream else None,
                    effectiveOverlapMs=round(self.stream.info.join_crossfade_sec * 1000) if self.stream else None)
