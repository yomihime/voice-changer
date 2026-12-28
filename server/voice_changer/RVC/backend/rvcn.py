"""Minimal binding for w-okada rvcn stream ABI 7 (Windows x64)."""
import ctypes as c
from pathlib import Path

import numpy as np


ABI_VERSION = 7
ENGINE_VERSION = "3.0.3"


class _Config(c.Structure):
    _fields_ = [
        ("size", c.c_uint32), ("backend", c.c_int),
        *((key, c.c_char_p) for key in ("model", "hubert", "rmvpe", "cache")),
        ("rate_in", c.c_int), ("rate_out", c.c_int),
        *((key, c.c_double) for key in ("chunk", "context", "fade", "sola")),
        ("pitch", c.c_float), ("speaker", c.c_int), ("index", c.c_char_p),
        ("ratio", c.c_float), ("protect", c.c_float),
        *((key, c.c_int) for key in ("f0", "precision", "device", "threads")),
        ("cpus", c.c_void_p), ("count", c.c_int), ("spin", c.c_int), ("seed", c.c_uint64),
        ("lite_mode", c.c_int), ("causal_hubert_path", c.c_char_p),
    ]


class _Info(c.Structure):
    _fields_ = [
        *((key, c.c_int) for key in ("backend", "model_sample_rate", "in_sample_rate",
          "out_sample_rate", "has_f0", "n_speakers", "speaker_needs_rebuild",
          "window_samples", "chunk_in_samples", "chunk_out_samples")),
        *((key, c.c_double) for key in ("chunk_sec", "context_sec", "crossfade_sec", "sola_sec",
          "latency_sec", "resample_delay_in_sec", "resample_delay_out_sec", "build_ms")),
        ("description", c.c_char * 192),
        ("index_loaded", c.c_int), ("index_queries", c.c_int),
        ("index_vectors", c.c_int64), ("index_lists", c.c_int64), ("index_bytes", c.c_int64),
        ("index_load_ms", c.c_double), ("lite_mode", c.c_int),
        ("join_crossfade_sec", c.c_double), ("causal_hubert", c.c_int),
    ]


def _library():
    lib = c.CDLL(str(Path(__file__).with_name("rvcn.dll")))
    abi = lib.rvcn_abi_version()
    if abi != ABI_VERSION:
        raise RuntimeError(f"rvcn ABI {abi} does not match the expected ABI {ABI_VERSION}")
    ptr, integer = c.c_void_p, c.c_int
    lib.rvcn_dxgi_index.argtypes = [integer]
    lib.rvcn_last_error.argtypes = [ptr]
    lib.rvcn_last_error.restype = c.c_char_p
    lib.rvcn_stream_config_init.argtypes = [c.POINTER(_Config)]
    lib.rvcn_stream_config_init.restype = None
    lib.rvcn_stream_create.argtypes = [c.POINTER(_Config), c.POINTER(ptr)]
    lib.rvcn_stream_get_info.argtypes = [ptr, c.POINTER(_Info)]
    lib.rvcn_stream_output_bound.argtypes = [ptr, c.c_int64]
    lib.rvcn_stream_output_bound.restype = c.c_int64
    lib.rvcn_stream_process.argtypes = [ptr, ptr, integer, ptr, integer, c.POINTER(integer)]
    lib.rvcn_stream_destroy.argtypes = [ptr]
    lib.rvcn_stream_destroy.restype = None
    lib.rvcn_stream_reset.argtypes = [ptr]
    lib.rvcn_stream_set_pitch_shift.argtypes = [ptr, c.c_float]
    lib.rvcn_stream_set_index.argtypes = [ptr, c.c_float, c.c_float]
    return lib


class Stream:
    def __init__(self, gpu, **params):
        self.lib = _library()
        self.handle = c.c_void_p()
        config = _Config()
        self.lib.rvcn_stream_config_init(c.byref(config))
        if gpu >= 0:
            config.backend = 2  # DirectML
            config.device = self.lib.rvcn_dxgi_index(gpu)
            if config.device < 0:
                raise RuntimeError("Could not match the selected CUDA device to a DXGI adapter")
        for key, value in params.items():
            if not hasattr(_Config, key):
                raise ValueError(key)
            setattr(config, key, value)
        self.check(self.lib.rvcn_stream_create(c.byref(config), c.byref(self.handle)))
        info = _Info()
        try:
            self.check(self.lib.rvcn_stream_get_info(self.handle, c.byref(info)))
        except Exception:
            self.close()
            raise
        self.info = info
        self.description = info.description.decode(errors="replace")
        self.chunk = info.chunk_in_samples
        self.causal_hubert = bool(info.causal_hubert)

    def check(self, code):
        if code:
            msg = self.lib.rvcn_last_error(None) or b"Unknown rvcn error"
            raise RuntimeError(msg.decode(errors="replace"))

    def process(self, pcm):
        x = np.ascontiguousarray(pcm, dtype=np.float32) * (1 / 32768.)
        capacity = self.lib.rvcn_stream_output_bound(self.handle, x.size)
        y = np.empty(capacity, np.float32)
        count = c.c_int()
        self.check(self.lib.rvcn_stream_process(self.handle, x.ctypes.data, x.size,
                                                y.ctypes.data, y.size, c.byref(count)))
        return np.clip(y[:count.value] * 32768., -32768, 32767).astype(np.int16)

    def update(self, pitch, ratio, protect):
        self.check(self.lib.rvcn_stream_set_pitch_shift(self.handle, pitch))
        if self.info.index_loaded or ratio:
            self.check(self.lib.rvcn_stream_set_index(self.handle, ratio, protect))

    def reset(self):
        self.check(self.lib.rvcn_stream_reset(self.handle))

    def close(self):
        if getattr(self, "handle", None):
            self.lib.rvcn_stream_destroy(self.handle)
            self.handle = None

    def __del__(self):
        self.close()
