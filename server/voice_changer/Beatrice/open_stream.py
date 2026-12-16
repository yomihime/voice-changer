"""Experimental Beatrice rc.0 stream. CPU only, 48 kHz signed mono PCM."""

from contextlib import contextmanager
import math
from pathlib import Path
import threading

import numpy as np
import soxr
import torch

from .open_network import Network


_HOP = 480
_HISTORY = 24 * _HOP
_LOOKAHEAD = 6 * _HOP
_MAX_BLOCK = 48000
_THREAD_LOCK = threading.Lock()


@contextmanager
def _cpu_inference():
    # The small layers suffer from oversubscription. Serialize temporary
    # changes between streams and always restore the caller's thread count.
    with _THREAD_LOCK, torch.inference_mode():
        previous = torch.get_num_threads()
        try:
            if previous > 2:
                torch.set_num_threads(2)
            yield
        finally:
            if previous > 2:
                torch.set_num_threads(previous)


class _Excitation:
    """Keep phase and noise aligned to the same 24 kHz synthesis timeline."""

    def __init__(self):
        self.rng = torch.Generator(device="cpu").manual_seed(442)
        self.samples = torch.empty(1, 0, device="cpu", dtype=torch.float32)
        self.phase = 0.0
        self.advance = 0

    def phase_origin(self, frequency):
        start = _HISTORY // 2
        origin = (self.phase - frequency[0, 1:start].double().sum().item()) % 1
        self.phase = (self.phase + frequency[0, start : start + self.advance].double().sum().item()) % 1
        return origin

    def noise(self, count):
        missing = count - self.samples.size(1)
        if missing > 0:
            fresh = torch.rand(1, missing, generator=self.rng, device="cpu", dtype=torch.float32)
            self.samples = torch.cat((self.samples, fresh), dim=1)
        result = self.samples[:, :count]
        self.samples = self.samples[:, self.advance :].clone()
        return result


class Stream:
    """One session with 240 ms of history, 60 ms lookahead and 10 ms overlap."""

    def __init__(self, model_dir: Path, speaker: int = 0, pitch: float = 0, *, network_factory=Network):
        self._lock = threading.Lock()
        self._network = network_factory(Path(model_dir))
        self.speaker_count = self._network.speaker_count
        self._blend = np.sin(np.linspace(0, np.pi / 2, _HOP, dtype=np.float32)) ** 2
        self.speaker = -1
        self.configure(speaker, pitch)

    def _require_open(self):
        if self._network is None:
            raise RuntimeError("Beatrice stream is closed")

    def configure(self, speaker: int, pitch: float):
        with self._lock:
            self._require_open()
            if type(speaker) is not int or not 0 <= speaker < self.speaker_count:
                raise ValueError("Beatrice speaker out of range")
            if not math.isfinite(pitch) or not -24 <= pitch <= 24:
                raise ValueError("Beatrice pitch must be between -24 and 24 semitones")
            if speaker != self.speaker:
                self._reset()
            self.speaker, self.pitch = speaker, float(pitch)

    def _reset(self):
        self._input = np.zeros(_HISTORY + _LOOKAHEAD, dtype=np.float32)
        self._tail = None
        self._excitation = _Excitation()

    def reset(self):
        with self._lock:
            self._require_open()
            self._reset()

    def _convert(self, pcm):
        # Round the sliding window start down to the network's 10 ms grid.
        # Carry sub-hop samples into the next window even if block size changes.
        offset = self._input.size - _LOOKAHEAD - _HISTORY
        advance = (offset + pcm.size) // _HOP * _HOP
        window = np.concatenate((self._input, pcm))
        self._input = window[advance:].copy()
        if window.size % _HOP:
            window = np.pad(window, (0, -window.size % _HOP))
        wave = torch.from_numpy(soxr.resample(window, 48000, 16000))[None, None]
        self._excitation.advance = advance // 2
        audio = self._network(wave, self.speaker, self.pitch, self._excitation)
        upsampled = soxr.resample(audio.numpy(), 24000, 48000)
        start = _HISTORY + offset
        out = upsampled[start : start + pcm.size + _HOP]
        if out.size != pcm.size + _HOP or not np.isfinite(out).all():
            raise RuntimeError("Beatrice returned invalid samples")
        if self._tail is not None:
            out[:_HOP] = self._tail * (1 - self._blend) + out[:_HOP] * self._blend
        self._tail = out[-_HOP:].copy()
        return out[: pcm.size]

    def process(self, pcm: np.ndarray) -> np.ndarray:
        with self._lock:
            self._require_open()
            if (
                not isinstance(pcm, np.ndarray)
                or pcm.ndim != 1
                or pcm.dtype != np.int16
                or pcm.size > np.iinfo(np.int32).max
            ):
                raise ValueError("Expected mono int16 PCM")
            result = np.empty(pcm.size, np.int16)
            if not pcm.size:
                return result
            try:
                with _cpu_inference():
                    for start in range(0, pcm.size, _MAX_BLOCK):
                        chunk = pcm[start : start + _MAX_BLOCK].astype(np.float32) * (1 / 32768)
                        converted = self._convert(chunk)
                        result[start : start + chunk.size] = np.rint(
                            np.clip(converted * 32768, -32768, 32767)
                        )
            except Exception:
                self._reset()
                raise
            return result

    def close(self):
        with self._lock:
            self._network = None
            self._input = self._tail = self._excitation = None
