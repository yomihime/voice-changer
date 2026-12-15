"""Device-independent, single-owner RVC v2 F0 streaming engine."""
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np

if __package__:
    from .stream import Window, Timeline, coarse_pitch
else:
    from stream import Window, Timeline, coarse_pitch


@dataclass(frozen=True)
class Options:
    pitch: int = 0
    speaker: int = 0
    index_rate: float = 0.
    protect: float = .5
    rms_mix: float = .5

    def __post_init__(self):
        if not (type(self.pitch) is int and type(self.speaker) is int
                and -48 <= self.pitch <= 48 and 0 <= self.speaker <= 65535
                and 0 <= self.index_rate <= 1 and 0 <= self.protect <= .5
                and 0 <= self.rms_mix <= 1):
            raise ValueError("Invalid RVC options")


class Engine:
    def __init__(self, model: Path, pretrain: Path, profile="cpu", index=None,
                 *, seed=0, runtime=None, fallback=None):
        if runtime is None:
            if __package__:
                from .runtime import Runtime
            else:
                from runtime import Runtime
            runtime = Runtime(model=model, pretrain=pretrain, profile=profile, fallback=fallback)
        self.runtime = runtime
        self.index_path = index
        self._index = None
        self.seed = seed
        self.timeline = None
        self.last = {}
        self.closed = False
        self._frames = None
        self._external = False

    def reset(self):
        self.timeline = None
        self.last = {}

    def close(self):
        if not self.closed:
            self.reset()
            self._index = None
            self.runtime.close()
            self.closed = True

    def info(self):
        return {**self.runtime.info(), "stream": dict(self.last), "externalSources": self._external}

    def reuse_from(self, previous, standby):
        self.runtime.reuse_from(previous.runtime, standby)

    def decoder(self):
        return self.runtime.decoder()

    @property
    def can_share(self):
        return not self.closed and self._frames is not None and self._external and self.runtime.can_share

    def fork(self, model=None, index=None, *, separate_cuda=False):
        if not self.can_share:
            raise ValueError("Engine unavailable for sharing")
        child = Engine(None, None, index=self.index_path if model is None else index,
                       seed=self.seed, runtime=self.runtime.fork(model, separate_cuda=separate_cuda))
        child._frames = self._frames
        child._external = self._external
        if not child.runtime.info()["stages"]["rvc"]["reused"]:
            try:
                child.warmup(self._frames)
            except Exception:
                child.close()
                raise
            if not separate_cuda:
                self.runtime.remember_decoder(child.runtime)
        return child

    def warmup(self, frames, options=Options()):
        Window(frames)
        self.reset()
        try:
            tone = np.sin(np.arange(frames) * (2 * np.pi * 220 / 48000))
            self.process((tone * 4096).astype(np.int16), options)
        finally:
            self.reset()

    def _retrieve(self, features, pitch, options):
        if not options.index_rate:
            return features
        if not self.index_path:
            raise ValueError("An index is required for index mixing")
        if self._index is None:
            import faiss
            index = faiss.read_index(str(self.index_path))
            if index.d != 768 or not index.is_trained or index.ntotal < 1:
                raise ValueError("Expected a trained 768-dimensional RVC index")
            if hasattr(index, "make_direct_map"):
                index.make_direct_map()
            self._index = index
        _, ids = self._index.search(np.ascontiguousarray(features[::2]), 1)
        if (ids < 0).any():
            raise ValueError("No matching RVC index entry")
        nearest = np.stack([self._index.reconstruct(int(i)) for i in ids[:, 0]])
        ratio = np.full((len(features), 1), options.index_rate, dtype=np.float32)
        if options.protect < .5:
            ratio[pitch < 1] *= options.protect
        return features + (nearest.repeat(2, axis=0) - features) * ratio

    def _run(self, name, feed):
        result = np.asarray(self.runtime.run(name, feed), dtype=np.float32)
        if not np.isfinite(result).all():
            raise ValueError(f"Non-finite output from {name}")
        return result

    def process(self, pcm, options=Options()):
        if self.closed:
            raise RuntimeError("Closed stream")
        if pcm.dtype != np.int16 or pcm.ndim != 1:
            raise ValueError("Expected mono signed 16-bit PCM")
        win = Window(len(pcm))
        try:
            return self._convert(pcm, win, options)
        except Exception:
            # Never reuse a half-advanced pitch/noise/SOLA state after a failed block.
            self.reset()
            raise

    def _convert(self, pcm, win, options):
        start = perf_counter()
        if win.block != self._frames:
            self.reset()
            self._frames = None
            self.runtime.configure(win.block)
            inputs = self.runtime.info()["stages"]["rvc"]["inputs"]
            self._external = "noise" in inputs
            self._frames = win.block
        if self.timeline is None:
            self.timeline = Timeline(win, self.seed)
        state = self.timeline
        state.push(pcm)
        prep = perf_counter()
        bridge = getattr(self.runtime, "gpu_features", None)
        resident = bridge(state.audio[None]) if bridge and not options.index_rate else None
        if resident is None:
            units = self._run("vec", {"audio": state.audio[None]})
            if units.shape != (1, win.full // 2, 768):
                raise ValueError("Expected ContentVec layer 12 with 768 channels")
            features = np.repeat(units[0, -(win.decoded // 2):], 2, axis=0)
        encoded = perf_counter()
        f0 = self._run("f0", {
            "waveform": state.audio[None, -win.pitch_window * 160:],
            "threshold": np.array([.3], np.float32),
        })
        hz = state.update_pitch(f0, options.pitch)
        pitched = perf_counter()
        feed = {
            "feats": resident if resident is not None else self._retrieve(features, hz, options)[None],
            "pitch": coarse_pitch(hz)[None],
            "pitchf": hz[None],
            "p_len": np.array([win.decoded], np.int64),
            "sid": np.array([options.speaker], np.int64),
        }
        if self._external:
            feed.update(state.sources(hz))
        ready = perf_counter()
        decoded = self._run("rvc", feed)
        inferred = perf_counter()
        if not state.raw.any():
            decoded = np.zeros_like(decoded)
        wet = state.join(decoded, options.rms_mix)
        if not np.isfinite(wet).all():
            raise ValueError("Invalid output")
        pcm_out = np.clip(np.rint(wet * 32768.), -32768, 32767).astype(np.int16)
        end = perf_counter()
        timings = {
            "prepare": prep - start, "features": encoded - prep, "pitch": pitched - encoded,
            "condition": ready - pitched, "decode": inferred - ready, "output": end - inferred,
            "total": end - start,
        }
        self.last = {
            "endSample": state.position, "historyFrames": state.pitch.size,
            "decodedFrames": win.decoded, "solaOffset": state.offset,
            "gpuFeatures": resident is not None,
            "voicedFrames": int(np.count_nonzero(hz[-win.hop:] > 0)),
            "peak": float(np.max(np.abs(wet))), "clipped": int(np.count_nonzero(np.abs(wet) >= 1.)),
            "ms": {k: v * 1000 for k, v in timings.items()},
        }
        return pcm_out
