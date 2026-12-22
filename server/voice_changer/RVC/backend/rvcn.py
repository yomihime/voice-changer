"""Minimal binding for w-okada rvcn stream ABI 5 (Windows x64)."""
import ctypes as c
from pathlib import Path

import numpy as np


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
    ]


class _Info(c.Structure):
    _fields_ = [
        ("config", c.c_int * 10), ("times", c.c_double * 8),
        ("description", c.c_char * 192), ("index", c.c_int * 2),
        ("sizes", c.c_int64 * 3), ("index_ms", c.c_double),
    ]


def _library():
    lib = c.CDLL(str(Path(__file__).with_name("rvcn.dll")))
    if lib.rvcn_abi_version() != 5:
        raise RuntimeError("Unsupported rvcn ABI")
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
        self.check(self.lib.rvcn_stream_get_info(self.handle, c.byref(info)))
        self.description = info.description.decode(errors="replace")
        self.chunk = info.config[8]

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
        if ratio:
            self.check(self.lib.rvcn_stream_set_index(self.handle, ratio, protect))

    def reset(self):
        self.check(self.lib.rvcn_stream_reset(self.handle))

    def close(self):
        if getattr(self, "handle", None):
            self.lib.rvcn_stream_destroy(self.handle)
            self.handle = None

    def __del__(self):
        self.close()
