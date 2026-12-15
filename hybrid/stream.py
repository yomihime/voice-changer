"""48 kHz mono timeline. Only the decoder view loses its leading context."""
from dataclasses import dataclass
from math import pi

import numpy as np


BLOCKS = (5760, 9600)
HOP = 480
OVERLAP = 2400
SEARCH = 576
CONTEXT = 7680
# 97-tap causal low-pass with a 48-sample group delay, decimated by three.
DELAY = 48
_t = np.arange(-DELAY, DELAY + 1)
_kernel = np.sinc(_t * (7200 / 24000)) * np.kaiser(len(_t), 8.0)
FIR = (_kernel / _kernel.sum()).astype(np.float32)
FADE = np.sin(np.linspace(0, pi / 2, OVERLAP, dtype=np.float32)) ** 2


@dataclass(frozen=True)
class Window:
    block: int

    def __post_init__(self):
        if self.block not in BLOCKS:
            raise ValueError("Hybrid requires a 120 or 200 ms block at 48 kHz")

    @property
    def hop(self):
        return self.block // HOP

    @property
    def full(self):
        return (self.block + CONTEXT + OVERLAP + SEARCH + HOP - 1) // HOP

    @property
    def decoded(self):
        # Repeat 20 ms features, drop 7 leading feature frames.
        return 2 * (self.full // 2 - 7)

    @property
    def pitch_window(self):
        return self.full - CONTEXT // HOP


def coarse_pitch(hz):
    low, high = np.log1p(np.array([50., 1100.]) / 700.)
    bins = 1 + (np.log1p(hz / 700.) - low) * (254 / (high - low))
    return np.rint(np.clip(bins, 1, 255)).astype(np.int64)


def match_level(wet, dry, mix):
    """Interpolate local RMS ratios on the aligned grid. Never boost silence."""
    if mix == 1:
        return wet
    def envelope(x):
        frames = x.reshape(-1, HOP)
        power = (frames * frames).mean(axis=1)
        return np.sqrt(np.convolve(np.pad(power, 2, mode="edge"), np.ones(5) / 5, mode="valid"))
    src, dst = envelope(dry), envelope(wet)
    ratio = np.clip(src / np.maximum(dst, 1e-4), 0., 4.)
    ratio[dst < 1e-4] = np.minimum(1., ratio[dst < 1e-4])
    centers = (np.arange(len(src)) + .5) * HOP
    return wet * np.interp(np.arange(len(wet)), centers, ratio ** (1 - mix)).astype(np.float32)


class Timeline:
    def __init__(self, window, seed):
        self.window = window
        self.position = 0
        self.raw = np.zeros(window.full * HOP + len(FIR) - 1, np.float32)
        self.audio = np.zeros(window.full * 160, np.float32)
        self.pitch = np.zeros(window.full, np.float32)
        self.tail = None
        self.offset = 0
        self.rng = np.random.default_rng(seed)
        self.noise = None
        self.excitation = None
        self.phase = 0.

    def push(self, pcm):
        n = self.window.block
        self.raw[:-n] = self.raw[n:]
        self.raw[-n:] = pcm.astype(np.float32) / 32768.
        # FIR windows end at input indices 0, 3, 6 ... relative to this block.
        windows = np.lib.stride_tricks.sliding_window_view(
            self.raw[-n - len(FIR) + 1:], len(FIR)
        )[::3]
        self.audio[:-n//3] = self.audio[n//3:]
        self.audio[-n//3:] = windows @ FIR
        h = self.window.hop
        self.pitch[:-h] = self.pitch[h:]
        self.pitch[-h:] = 0
        self.position += n

    def update_pitch(self, hz, semitones):
        n = self.window.pitch_window
        if hz.size != n + 1 or np.any(hz < 0) or np.any(hz > 8000):
            raise ValueError("Invalid RMVPE result")
        # Center padding emits an extra frame at the right boundary.
        self.pitch[-n:] = hz.reshape(-1)[:n]
        return self.pitch[-self.window.decoded:] * np.float32(2 ** (semitones / 12))

    def sources(self, hz):
        """Explicit sources only for graphs prepared with the streaming converter."""
        frames = self.window.decoded
        hop = self.window.hop
        if self.noise is None:
            self.noise = self.rng.standard_normal((1, 192, frames), dtype=np.float32)
            self.excitation = self.rng.standard_normal((1, frames * HOP, 1), dtype=np.float32)
        else:
            self.noise[:, :, :-hop] = self.noise[:, :, hop:]
            self.noise[:, :, -hop:] = self.rng.standard_normal((1, 192, hop), dtype=np.float32)
            block = self.window.block
            self.excitation[:, :-block] = self.excitation[:, block:]
            self.excitation[:, -block:] = self.rng.standard_normal((1, block, 1), dtype=np.float32)
        phase = np.full((1, 1, 1), self.phase * 2 * pi, np.float32)
        self.phase = (self.phase + float(hz[:hop].sum(dtype=np.float64)) / 100) % 1.
        return dict(noise=self.noise, excitation=self.excitation, phase=phase)

    def join(self, decoded, mix):
        n = self.window.block
        if decoded.size != self.window.decoded * HOP:
            raise ValueError("Expected a 48 kHz RVC v2 window")
        reference = self.raw[-decoded.size - DELAY:-DELAY]
        wet = match_level(decoded.reshape(-1), reference, mix)
        candidate = wet[-n - OVERLAP - SEARCH:]
        offset = 0
        if self.tail is not None:
            # Normalized SOLA, once per block. Retain the unweighted tail.
            search = candidate[:OVERLAP + SEARCH]
            corr = np.correlate(search, self.tail, mode="valid")
            power = np.concatenate(([0.], np.cumsum(search * search, dtype=np.float64)))
            energy = np.maximum(power[OVERLAP:] - power[:-OVERLAP], 1e-10)
            if np.dot(self.tail, self.tail) > 1e-8 and corr.max() > 0:
                offset = int(np.argmax(corr / np.sqrt(energy)))
        block = candidate[offset:offset+n].copy()
        if self.tail is None:
            block[:OVERLAP] *= FADE
        else:
            block[:OVERLAP] = self.tail * (1 - FADE) + block[:OVERLAP] * FADE
        self.tail = candidate[offset+n:offset+n+OVERLAP].copy()
        self.offset = offset
        return block
