"""Beatrice rc.0 streaming CPU inference. The optional DLL is built locally."""

import ctypes as ct
import math
import os
import sys
import threading
import weakref
from functools import lru_cache
from pathlib import Path

import numpy as np


# A local build in .runtime is only a build artifact. Opt in by installing
# the bridge in the server's plugin directory or naming it explicitly.
_PLUGIN_DLL = Path(__file__).resolve().parents[2] / "plugins/beatrice/vc_beatrice_rc0.dll"
_PF_AVX2_INSTRUCTIONS_AVAILABLE = 40


@lru_cache(maxsize=1)
def _bind(path: Path):
    if not path.is_absolute() or not path.is_file():
        raise RuntimeError("Optional Beatrice bridge is not installed")
    if (
        sys.platform != "win32"
        or ct.sizeof(ct.c_void_p) != 8
        or not ct.windll.kernel32.IsProcessorFeaturePresent(_PF_AVX2_INSTRUCTIONS_AVAILABLE)
    ):
        raise RuntimeError("Beatrice requires Windows x64 with AVX2.")
    dll = ct.CDLL(str(path))
    dll.vc_beatrice_open.argtypes = [ct.c_wchar_p, ct.POINTER(ct.c_void_p), ct.POINTER(ct.c_int)]
    dll.vc_beatrice_reset.argtypes = [ct.c_void_p, ct.c_int]
    dll.vc_beatrice_process.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_double]
    dll.vc_beatrice_close.argtypes = [ct.c_void_p]
    dll.vc_beatrice_close.restype = None
    return dll


def _library():
    return _bind(Path(os.environ.get("VC_BEATRICE_DLL", _PLUGIN_DLL)))


def available() -> bool:
    try:
        _library()
    except (RuntimeError, OSError, AttributeError):
        return False
    return True


def _check(error: int, operation: str):
    if error:
        raise RuntimeError(f"Beatrice {operation} failed (code {error})")


class Stream:
    """One mono int16/48 kHz session, with independent resampling and model state."""

    def __init__(self, model_dir: Path, speaker: int = 0, pitch: float = 0):
        self._lock = threading.Lock()
        self._dll = _library()
        self._handle = ct.c_void_p()
        count = ct.c_int()
        directory = str(Path(model_dir).resolve())
        _check(self._dll.vc_beatrice_open(directory, ct.byref(self._handle), ct.byref(count)), "load")
        self._release = weakref.finalize(self, self._dll.vc_beatrice_close, self._handle)
        # Daemon worker threads can still be in a native call at interpreter shutdown.
        self._release.atexit = False
        self.speaker_count = count.value
        self.speaker = -1
        try:
            self.configure(speaker, pitch)
        except BaseException:
            self.close()
            raise

    def _require_open(self):
        if not self._release.alive:
            raise RuntimeError("Beatrice stream is closed")

    def configure(self, speaker: int, pitch: float):
        with self._lock:
            self._require_open()
            if not isinstance(speaker, int) or isinstance(speaker, bool) or not 0 <= speaker < self.speaker_count:
                raise ValueError("Beatrice speaker out of range")
            if not math.isfinite(pitch) or not -24 <= pitch <= 24:
                raise ValueError("Beatrice pitch must be between -24 and 24 semitones")
            if speaker != self.speaker:
                _check(self._dll.vc_beatrice_reset(self._handle, speaker), "select speaker")
            self.speaker, self.pitch = speaker, float(pitch)

    def reset(self):
        with self._lock:
            self._require_open()
            _check(self._dll.vc_beatrice_reset(self._handle, self.speaker), "reset")

    def process(self, pcm: np.ndarray) -> np.ndarray:
        with self._lock:
            self._require_open()
            if pcm.ndim != 1 or pcm.dtype != np.int16 or pcm.size > np.iinfo(np.int32).max:
                raise ValueError("Expected mono int16 PCM")
            if not pcm.size:
                return np.empty(0, np.int16)
            data = pcm.astype(np.float32, order="C")
            data *= 1 / 32768
            _check(self._dll.vc_beatrice_process(self._handle, data.ctypes.data, data.size, self.pitch), "process")
            if not np.isfinite(data).all():
                raise RuntimeError("Beatrice returned invalid samples")
            np.clip(data, -1, 32767 / 32768, out=data)
            return np.rint(data * 32768).astype(np.int16)

    def close(self):
        with self._lock:
            self._release()
