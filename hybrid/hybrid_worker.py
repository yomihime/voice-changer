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

if __package__:
    from .policy import Policy, RUNTIMES, uses_precision
else:
    from policy import Policy, RUNTIMES, uses_precision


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
    """One stream per instance. Only the base instance owns model selection and storage."""

    max_lanes = 5

    def __init__(self, data, pretrain, profile, requested, engine_type, options_type, *,
                 shared_from=None, lane=0, route_base=None):
        if __package__:
            from . import catalog, library
        else:
            import catalog, library
        self.catalog = catalog
        self.shared = shared_from is not None
        self.parent = shared_from
        self.root_runtime = (shared_from.root_runtime if shared_from else route_base or self)
        self.policy = self.root_runtime.policy if self.root_runtime is not self else Policy(profile)
        self.routes = {}
        self.prepare_needed = False
        self.rollback = None
        self.switch_state = ""
        self.warmed = {}
        self.capabilities = {
            "audioEpoch": True,
            "modelFormats": {"RVC": ["onnx"] if library.CAN_IMPORT else []},
            "coverUpload": library.CAN_UPLOAD_ICON and not self.shared,
        }
        self.root = data / "model_dir"
        self.pretrain = pretrain
        self.profile = self.policy.initial if self.root_runtime is self else profile
        self.precision_supported = False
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
        if self.shared:
            # Model library mutations are fenced until the final lane retires.
            self.occupied, self.slots = shared_from.occupied, shared_from.slots
            self.chunk, self.slot = shared_from.chunk, requested
            if self.slot == shared_from.slot:
                self.options = replace(self.root_runtime.options)
                if lane and shared_from.parallel == "streams":
                    self.engine = shared_from.engine.fork(separate_cuda=True)
                else:
                    self.engine = shared_from.engine.fork()
            else:
                slot = self.slots[self.slot]
                self.engine = shared_from.engine.fork(slot.model, slot.index)
            self.error = None
        elif route_base:
            self.occupied, self.slots = route_base.occupied, route_base.slots
            self.chunk = route_base.chunk
            self.options = replace(route_base.options)
            self.select(route_base.slot, chunk=self.chunk)
        else:
            self.refresh_catalog()
        if not self.shared and not route_base and (requested is not None or self.slots):
            try:
                self.select(int(requested) if requested is not None else catalog.preferred_slot(data, self.slots))
            except Exception as exc:
                self.error = "model_load_failed"
                print(f"Hybrid model selection failed ({type(exc).__name__}). Check model, weights and profile.",
                      file=sys.stderr)
        self.publish()

    @property
    def parallel(self):
        return self.info["pipelineInfo"].get("parallelMode")

    def fork(self, slot=None, *, lane=0):
        number = self.slot if slot is None else slot
        if (self.shared or not self.status.get("shared_capacity") or type(number) is not int
                or (self.parallel == "streams" and number != self.slot)
                or number not in self.slots or self.catalog.read_slot(self.root, number) != self.slots[number]):
            raise ValueError("Shared model unavailable")
        child = Runtime(self.root.parent, self.pretrain, self.profile, number,
                        self.engine_type, self.options_type, shared_from=self, lane=lane)
        try:
            if self.catalog.read_slot(self.root, number) != self.slots[number]:
                raise ValueError("Slot changed during admission")
        except Exception:
            child.close()
            raise
        return child

    def clear_routes(self):
        for route in self.routes.values():
            route.close()
        self.routes.clear()

    def create_route(self, profile):
        if self.root_runtime is not self or not self.policy.enabled or not self.policy.permits(self, profile):
            raise ValueError("Profile not permitted")
        route = Runtime(self.root.parent, self.pretrain, profile, None, self.engine_type,
                        self.options_type, route_base=self)
        if not route.status.get("shared_capacity"):
            route.close()
            raise ValueError("Profile is not shareable")
        self.routes[profile] = route
        self.publish()
        return route

    def refresh_catalog(self):
        self.clear_routes()
        self.warmed.clear()
        self.prepare_needed = True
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

    def select(self, number, *, chunk=None, profile=None):
        slot = self.slots[number]
        if self.catalog.read_slot(self.root, number) != slot:
            raise ValueError("Slot changed on disk")
        # A shape change recompiles the sessions. Keep the last working engine
        # intact until the replacement has run a complete block.
        options = self.options if chunk else self.options_type()
        candidate = self.engine_type(model=slot.model, pretrain=self.pretrain,
                                     profile=profile or self.profile, index=slot.index)
        previous = self.engine
        reusable = previous is not None and not self.error
        try:
            # Probe only on model changes, never from a telemetry/audio callback.
            supported = False
            if self.policy.mixed_precision or uses_precision(profile or self.profile):
                if self.root_runtime is not self:
                    supported = self.root_runtime.precision_supported
                elif reusable and number == self.slot:
                    supported = self.precision_supported
                else:
                    if __package__:
                        from .precision import supports_decoder
                    else:
                        from precision import supports_decoder
                    supported = supports_decoder(slot.model)
                if uses_precision(profile or self.profile) and not supported:
                    raise ValueError("Unsupported decoder for the selected precision")
            if self.policy.enabled:
                root = self.root_runtime
                for source in (root, *root.routes.values()):
                    if source is not self and source.engine and not source.error:
                        candidate.reuse_from(source.engine, None)
            if reusable:
                candidate.reuse_from(previous, self._take_standby(number, chunk or self.chunk))
            else:
                self._take_standby()
            candidate.warmup((chunk or self.chunk) * 128, options)
            candidate.reset()
            if self.catalog.read_slot(self.root, number) != slot:
                raise ValueError("Slot changed during warmup")
            if not candidate.info()["device"] or (self.policy.enabled and candidate.info().get("fallback")):
                raise ValueError("Unknown model device")
        except Exception:
            _close(candidate)
            raise
        if reusable and not self.parallel and not profile and (number != self.slot or chunk):
            self._remember(previous.decoder())
        self.clear_routes()
        if profile:
            self.profile = profile
        self.warmed.clear()
        self.prepare_needed = True
        self.engine, self.options, self.slot = candidate, options, number
        self.precision_supported = supported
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

    def _restore(self):
        candidate = self.engine
        self.engine, self.options, self.slot = self.rollback
        self.rollback = None
        self.error = None
        _close(candidate)

    def _switch_shared(self, number):
        """Called under the lane lock and the shared decoder admission lock."""
        if number == self.slot:
            return
        if self.parallel == "streams" or number not in self.slots:
            raise ValueError("Unsupported shared slot")
        if self.rollback:
            # Until a real block succeeds only the original slot is known good.
            self._restore()
            if number == self.slot:
                self.switch_state = "ok"
                self.publish()
                return
        options = self.options_type(pitch=self.options.pitch, rms_mix=self.options.rms_mix)
        try:
            child = self.parent.fork(number)
            try:
                child.engine.warmup(self.frames, options)
                if self.catalog.read_slot(self.root, number) != self.slots[number]:
                    raise ValueError("Slot changed during warmup")
                self.engine.reset()
            except Exception:
                child.close()
                raise
        except Exception as exc:
            self.switch_state = "failed"
            self.publish()
            raise RuntimeError("Shared model preparation failed") from exc
        self.rollback = self.engine, self.options, self.slot
        self.engine, self.options, self.slot = child.engine, options, number
        child.engine = None
        self.switch_state, self.error = "pending", None
        self.publish()

    def update(self, key, value):
        if key == "hybridProfile":
            if (self.shared or not self.policy.enabled or not self.policy.permits(self, value)
                    or self.engine is None):
                raise ValueError("Profile not permitted")
            if value != self.profile:
                self.select(self.slot, chunk=self.chunk, profile=value)
                self.epoch = uuid4().hex
                self.count = self.failures = 0
                self.times.clear()
                self.publish()
            return
        if self.shared and key == "modelSlotIndex":
            self._switch_shared(int(value))
            return
        if self.shared and key == "serverReadChunkSize":
            if int(value) != self.info[key]:
                raise ValueError("Shared streams require the loaded block size")
            return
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
            if self.rollback:
                previous, self.rollback = self.rollback, None
                self.switch_state = "ok"
                _close(previous[0])
        except Exception:
            self.failures += 1
            self.error = "inference_failed"
            audio = bytes(pcm.nbytes)
            if self.rollback:
                self._restore()
                self.switch_state = "failed"
            else:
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
        capacity = self.max_lanes if ready and self.engine.can_share else 0
        self.status = {
            "engine_id": ENGINE_ID, "ipc_version": 1, "pid": os.getpid(), "capabilities": CAPABILITIES,
            "model_management": None if self.shared else {"version": 1},
            **({"shared_capacity": capacity} if capacity else {}),
            "model": {"ready": ready, "slot": self.slot, "backend": "hybrid", "device": device, "error": self.error},
            "server_device": STOPPED, "metrics": metrics,
        }
        self.info = {
            "status": "OK", "clientCapabilities": self.capabilities, "occupiedModelSlots": self.occupied,
            "modelSlots": [slot.metadata for slot in self.slots.values()], "modelSlotIndex": self.slot,
            "rvcBackend": "hybrid", "backendError": self.error,
            "pipelineInfo": {**info, **metrics, "backend": "hybrid", "ready": ready, "device": device,
                             "inference": self.policy.describe(self.root_runtime, capacity),
                             "warmSlots": sorted((self.parent or self).warmed),
                             "sharedSwitch": bool(capacity and info.get("parallelMode") != "streams"),
                             "switchState": self.switch_state},
            "hostRuntimeInfo": {"metricsEpoch": self.epoch},
            "serverDeviceRuntimeInfo": STOPPED, "enableServerAudio": 0, "serverAudioStated": 0,
            "recordIO": 0, "passThrough": False, "inputSampleRate": 48000, "outputSampleRate": 48000,
            "gpu": -1, "gpus": [], "serverReadChunkSize": self.chunk,
            "extraConvertSize": 7680, "crossFadeOverlapSize": 2400, "f0Detector": "rmvpe_onnx",
            "tran": options.pitch, "dstId": options.speaker, "indexRatio": options.index_rate,
            "protect": options.protect, "rmsMixRate": options.rms_mix,
        }

    def close(self):
        self.clear_routes()
        self.warmed.clear()
        self._take_standby()
        if self.rollback:
            _close(self.rollback[0])
            self.rollback = None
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
        required = RUNTIMES[os.environ.get("VC_HYBRID_VARIANT", "cuda")]
        for name in ("runtime", *required, "faiss", "PIL.Image", "voice_changer.RVC.onnx_tools",
                     "voice_changer.RVC.int8_graph"):
            import_module(name)

    fallback = os.environ.get("VC_HYBRID_FALLBACK") == "cpu" and "VC_HYBRID_POLICY" not in os.environ
    factory = partial(Engine, fallback="cpu") if fallback else Engine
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
        transport.close()


if __name__ == "__main__":
    main()
