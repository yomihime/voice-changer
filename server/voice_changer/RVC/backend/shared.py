"""Same-slot RVC scheduling. Only the parent owns weights and CUDA graphs."""

from contextlib import contextmanager
from copy import copy
from dataclasses import replace
from threading import Lock, RLock

import torch

from voice_changer.RVC.backend.exceptions import RvcIndexLoadError
from voice_changer.RVC.backend.upstream import UpstreamRvcBackend
from voice_changer.RVC.pipeline.Pipeline import Pipeline


class SharedStages:
    """A worker has one loaded model and one set of default torch generators."""

    def __init__(self, device):
        self.device = device
        self.initial = torch.get_rng_state(), torch.cuda.get_rng_state(device)
        self.pitch = Lock()
        self.features = Lock()
        self.decoder = RLock()
        self.index_lock = Lock()
        self.index_matrix = None


class LaneRandom:
    def __init__(self, stages):
        self.stages = stages
        self.reset()

    def reset(self):
        self.state = self.stages.initial

    @contextmanager
    def decoding(self):
        # Only the decoder draws torch noise in Legacy's rmvpe/eval path.
        # Serialize the entire save/swap/draw/restore, including on failure.
        device = self.stages.device
        with self.stages.decoder, torch.random.fork_rng(devices=[device]):
            torch.set_rng_state(self.state[0])
            torch.cuda.set_rng_state(self.state[1], device)
            yield
            self.state = torch.get_rng_state(), torch.cuda.get_rng_state(device)


class SharedPipeline(Pipeline):
    """Share the loaded FAISS index and its read-only reconstruction."""

    def __init__(self, source, rng):
        # exec writes padding here, while module identities stay unchanged.
        self.__dict__.update(vars(source))
        self.rng = rng

    def set_index_enabled(self, enabled):
        # The ratio gates retrieval. Disabling it must not drop a parent's
        # matrix and force a private reconstruction on the next enable.
        if not enabled or self.index is None or self.big_npy is not None:
            return
        stages = self.rng.stages
        with stages.index_lock:
            if stages.index_matrix is None:
                super().set_index_enabled(True)
                stages.index_matrix = self.big_npy
            else:
                self.big_npy = stages.index_matrix


class StagedPipeline(SharedPipeline):
    """Allow distinct Legacy stages to overlap, never re-enter a shared module."""

    def extractPitch(self, *args, **kwargs):
        with self.rng.stages.pitch:
            return super().extractPitch(*args, **kwargs)

    def extractFeatures(self, *args, **kwargs):
        with self.rng.stages.features:
            return super().extractFeatures(*args, **kwargs)

    def infer(self, *args, **kwargs):
        with self.rng.decoding():
            return super().infer(*args, **kwargs)


class OfficialStream(UpstreamRvcBackend):
    """Reuse upstream inference with private clocks, buffers and pitch history."""

    def __init__(self, parent, rng):
        if not parent._ready or parent.engine is None:
            raise ValueError("Official backend unavailable")
        self.rng = rng
        super().__init__(replace(parent.config, settings=replace(parent.settings)))
        self.device = parent.device
        self.input_sample_rate = parent.input_sample_rate
        self.output_sample_rate = parent.output_sample_rate
        with rng.stages.decoder:
            self.engine = copy(parent.engine)
            self.engine.cache_pitch = torch.zeros_like(parent.engine.cache_pitch)
            self.engine.cache_pitchf = torch.zeros_like(parent.engine.cache_pitchf)
            self.engine.resample_kernel = {}
            self.engine.infer_count = 0
        self._ready = True

    def update_settings(self, key, value):
        if key != "indexRatio":
            return super().update_settings(key, value)
        # Upstream change_index_rate reads the index file again on every
        # zero-to-positive transition. Shared lanes use the loaded pair only.
        if value and (getattr(self.engine, "index", None) is None
                      or getattr(self.engine, "big_npy", None) is None):
            raise RvcIndexLoadError("Official shared index is not loaded")
        self.engine.index_rate = float(value)

    def _reset_stream_state(self):
        # Even zero_ on a different lane can interfere with graph capture.
        with self.rng.stages.decoder:
            super()._reset_stream_state()

    def _infer_window(self, *args, **kwargs):
        # Upstream captures CUDA graphs lazily by shape. Keep its entire GPU
        # window exclusive, allowing input resampling and host SOLA to overlap.
        with self.rng.decoding():
            return super()._infer_window(*args, **kwargs)

    def unload_model(self):
        # The parent is responsible for invalidating the shared graph caches.
        with self.rng.stages.decoder:
            self._ready = False
            self.engine = None
            self._reset_stream_state()
