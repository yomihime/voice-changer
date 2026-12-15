"""Standalone Hybrid RVC Worker. The Host supplies a private IPC endpoint token."""

from collections import deque
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from uuid import uuid4


def join_job(name):
    # Assign the actual interpreter, which can differ from the Windows venv launcher.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenJobObjectW.restype = wintypes.HANDLE
    kernel.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.OpenJobObjectW(1, False, name)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(job)


ENGINE_ID = "rvc-hybrid"
CAPABILITIES = ["client_device", "pcm_v1"]
STOPPED = {"requested": False, "active": False, "ownsAudio": False, "state": "stopped"}


def _close(engine):
    if engine is not None:
        try:
            engine.close()
        except Exception:
            print("Hybrid engine cleanup failed", file=sys.stderr)


class Runtime:
    """All model operations are serialized by the transport. Reads use snapshots."""

    def __init__(self, data, pretrain, profile, requested, engine_type, options_type):
        if __package__:
            from . import catalog, library
        else:
            import catalog, library
        self.catalog = catalog
        self.capabilities = {"audioEpoch": True, "modelFormats": {"RVC": ["onnx"] if library.CAN_IMPORT else []},
                             "coverUpload": library.CAN_UPLOAD_ICON}
        self.root = data / "model_dir"
        self.refresh_catalog()
        self.pretrain = pretrain
        self.profile = profile
        self.engine_type = engine_type
        self.options_type = options_type
        self.engine = None
        self._standby = None
        self._timer = None
        self._cache_lock = threading.Lock()
        self.slot = -1
        self.chunk = 75
        self.options = options_type()
        self.error = "no_model"
        self.epoch = uuid4().hex
        self.times = deque(maxlen=100)
        self.count = self.failures = 0
        if requested is not None or self.slots:
            try:
                self.select(int(requested) if requested is not None else catalog.preferred_slot(data, self.slots))
            except Exception as exc:
                self.error = "model_load_failed"
                print(f"Hybrid model selection failed ({type(exc).__name__}). Check model, weights and profile.",
                      file=sys.stderr)
        self.publish()

    def refresh_catalog(self):
        self.occupied = self.catalog.occupied(self.root)
        self.slots = self.catalog.discover(self.root, self.occupied)

    @property
    def frames(self):
        return self.chunk * 128

    def _take_standby(self, number=None, chunk=None):
        with self._cache_lock:
            saved, self._standby = self._standby, None
            if self._timer:
                self._timer.cancel()
                self._timer = None
        if saved and saved[:2] == (number, chunk) and time.monotonic() < saved[2]:
            return saved[3]
        return None

    def expire_standby(self, now=None):
        # Release a stale decoder outside the audio lock and never let an old
        # timer evict the decoder from a later switch.
        with self._cache_lock:
            saved = self._standby
            if saved and saved[2] <= (time.monotonic() if now is None else now):
                self._standby = None
                self._timer.cancel()
                self._timer = None

    def _remember(self, graph):
        if graph is None:
            return
        timer = threading.Timer(30, self.expire_standby)
        timer.daemon = True
        with self._cache_lock:
            self._standby = self.slot, self.chunk, time.monotonic() + 30, graph
            self._timer = timer
        try:
            timer.start()
        except RuntimeError:
            self._take_standby()

    def select(self, number, *, chunk=None):
        slot = self.slots[number]
        if self.catalog.read_slot(self.root, number) != slot:
            raise ValueError("Slot changed on disk")
        # A shape change recompiles the sessions. Keep the last working engine
        # intact until the replacement has run a complete block.
        options = self.options if chunk else self.options_type()
        candidate = self.engine_type(model=slot.model, pretrain=self.pretrain, profile=self.profile, index=slot.index)
        previous = self.engine
        reusable = previous is not None and not self.error
        try:
            if reusable:
                candidate.reuse_from(previous, self._take_standby(number, chunk or self.chunk))
            else:
                self._take_standby()
            candidate.warmup((chunk or self.chunk) * 128, options)
            candidate.reset()
            if self.catalog.read_slot(self.root, number) != slot:
                raise ValueError("Slot changed during warmup")
            if not candidate.info()["device"]:
                raise ValueError("Unknown model device")
        except Exception:
            _close(candidate)
            raise
        if reusable and (number != self.slot or chunk):
            self._remember(previous.decoder())
        self.engine, self.options, self.slot = candidate, options, number
        self.error = None
        if chunk:
            self.chunk = chunk
        else:
            self.epoch = uuid4().hex
            self.count = self.failures = 0
            self.times.clear()
        _close(previous)
        info = candidate.info()
        if info.get("fallback"):
            print(info["fallback"], file=sys.stderr)
        print(f"Hybrid ready | slot {number} | {info['device']} | {self.frames // 48} ms", file=sys.stderr)

    def update(self, key, value):
        if key == "modelSlotIndex":
            self.select(int(value))
            self.catalog.remember_slot(self.root.parent, self.slot)
        elif self.engine is None:
            raise ValueError("No active model")
        elif key == "serverReadChunkSize":
            chunk = int(value)
            if chunk not in (45, 75):
                raise ValueError("Invalid block size")
            if self.chunk != chunk:
                self.select(self.slot, chunk=chunk)
        else:
            slot = self.slots[self.slot]
            limits = {
                "tran": ("pitch", int, -24, 24),
                "dstId": ("speaker", int, 0, len(slot.metadata["speakers"]) - 1),
                "rmsMixRate": ("rms_mix", float, 0, 1),
            }
            if "index" in slot.metadata["descriptor"]["parameters"]:
                limits["indexRatio"] = ("index_rate", float, 0, 1)
                limits["protect"] = ("protect", float, 0, .5)
            field, parse, lower, upper = limits[key]
            parsed = parse(value)
            if not lower <= parsed <= upper:
                raise ValueError("Invalid setting")
            candidate = replace(self.options, **{field: parsed})
            if key in ("indexRatio", "dstId"):
                if candidate.index_rate and self.catalog.read_slot(self.root, self.slot) != slot:
                    raise ValueError("Slot changed on disk")
                self.engine.warmup(self.frames, candidate)
            self.options = candidate
        self.publish()

    def reset(self):
        if self.engine is None:
            raise ValueError("No active model")
        self.engine.reset()
        self.error = None
        self.publish()

    def process(self, pcm):
        import numpy as np
        started = time.perf_counter()
        self.count += 1
        try:
            output = self.engine.process(pcm, self.options)
            if output.dtype != np.int16 or output.shape != pcm.shape:
                raise ValueError("Invalid engine output")
            audio = output.tobytes()
            self.error = None
        except Exception:
            self.failures += 1
            self.error = "inference_failed"
            audio = bytes(pcm.nbytes)
            try:
                self.engine.reset()
            except Exception:
                self.close()
        self.times.append((time.perf_counter() - started) * 1000)
        self.publish()
        return audio

    def publish(self):
        options = self.options
        info = self.engine.info() if self.engine is not None else {}
        # Keep per-block audio levels and voicing in offline reports only.
        stream = info.pop("stream", {})
        ready_ms = stream.get("ms")
        if ready_ms and self.times and self.error is None:
            info["stageMs"] = {name: ready_ms[key] for name, key in (
                ("vec", "features"), ("f0", "pitch"), ("rvc", "decode")
            ) if key in ready_ms}
        ready = self.engine is not None and self.error is None
        device = info.get("device")
        durations = sorted(self.times)
        metrics = {
            "inferenceMetricsEpoch": self.epoch, "inferenceWindowSize": len(durations),
            "inferenceCount": self.count, "inferenceFailureCount": self.failures,
            "meanInferenceMs": sum(durations) / len(durations) if durations else None,
            "p50InferenceMs": durations[len(durations) // 2] if durations else None,
            "p95InferenceMs": durations[(len(durations) * 95 - 1) // 100] if durations else None,
        }
        self.status = {
            "engine_id": ENGINE_ID, "ipc_version": 1, "pid": os.getpid(), "capabilities": CAPABILITIES,
            "model_management": {"version": 1},
            "model": {"ready": ready, "slot": self.slot, "backend": "hybrid", "device": device, "error": self.error},
            "server_device": STOPPED, "metrics": metrics,
        }
        self.info = {
            "status": "OK", "clientCapabilities": self.capabilities, "occupiedModelSlots": self.occupied,
            "modelSlots": [slot.metadata for slot in self.slots.values()], "modelSlotIndex": self.slot,
            "rvcBackend": "hybrid", "backendError": self.error,
            "pipelineInfo": {**info, **metrics, "backend": "hybrid", "ready": ready, "device": device},
            "hostRuntimeInfo": {"metricsEpoch": self.epoch},
            "serverDeviceRuntimeInfo": STOPPED, "enableServerAudio": 0, "serverAudioStated": 0,
            "recordIO": 0, "passThrough": False, "inputSampleRate": 48000, "outputSampleRate": 48000,
            "gpu": -1, "gpus": [], "serverReadChunkSize": self.chunk,
            "extraConvertSize": 7680, "crossFadeOverlapSize": 2400, "f0Detector": "rmvpe_onnx",
            "tran": options.pitch, "dstId": options.speaker, "indexRatio": options.index_rate,
            "protect": options.protect, "rmsMixRate": options.rms_mix,
        }

    def close(self):
        self._take_standby()
        _close(self.engine)
        self.engine = None


def main():
    # Keep the single startup reply separate even from native writes to fd 1.
    reply = os.fdopen(os.dup(1), "w", encoding="ascii")
    os.dup2(2, 1)
    config = json.loads(sys.stdin.buffer.readline(16384))
    if config["ipc_version"] != 1 or config["engine_id"] != ENGINE_ID or not config["token"]:
        raise SystemExit("Unsupported Host IPC")
    if sys.platform == "win32":
        join_job(config["job"])

    import uvicorn
    from functools import partial
    from engine import Engine, Options
    from transport import Transport

    if os.environ.get("VC_CHECK_RVC_IMPORTS") == "1":
        # Probe the managed installation on an empty data directory. Import
        # native extensions without constructing a model or opening a device.
        from importlib import import_module
        for name in ("runtime", "openvino", "onnxruntime", "faiss", "PIL.Image", "voice_changer.RVC.onnx_tools",
                     "voice_changer.RVC.int8_graph"):
            import_module(name)

    factory = partial(Engine, fallback="cpu") if os.environ.get("VC_HYBRID_FALLBACK") == "cpu" else Engine
    runtime = Runtime(Path.cwd(), Path(config["pretrain_dir"]), os.environ.get("VC_HYBRID_PROFILE", "cpu"),
                      os.environ.get("VC_HYBRID_SLOT"), factory, Options)
    transport = Transport(runtime, config["token"])
    try:
        server = uvicorn.Server(uvicorn.Config(
            transport, lifespan="off", proxy_headers=False, access_log=False,
            log_level="warning", timeout_graceful_shutdown=2, ws_max_queue=2, ws_per_message_deflate=False,
        ))

        def watch_host():
            os.read(sys.stdin.fileno(), 1)
            server.should_exit = True

        threading.Thread(target=watch_host, daemon=True).start()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with reply:
                print(json.dumps({"ipc_version": 1, "engine_id": ENGINE_ID, "pid": os.getpid(),
                                  "port": listener.getsockname()[1]}), file=reply)
            server.run(sockets=[listener])
    finally:
        runtime.close()
        transport.library.discard()


if __name__ == "__main__":
    main()
