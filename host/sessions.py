"""Host-side ownership of exclusive and shared audio sessions."""

import asyncio
from contextlib import contextmanager
import math
import re
import secrets
import time

import httpx
from starlette.responses import JSONResponse


RESOURCE_ERRORS = ("shared_overload", "shared_memory", "shared_vram")
WEIGHT_PAIR = re.compile(r"(?:full|v384)\.(?:full|w256|core32)")
PROFILE = re.compile(r"(?=.{1,40}$)[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
MODEL_TIMEOUT = httpx.Timeout(300, connect=3)


def inference_load(telemetry):
    # Only the explicit public sample is shareable. Never substitute resource
    # measurements from the administrator's private pool if this is absent.
    sample = telemetry.get("inference_load")
    if not isinstance(sample, dict):
        return None
    result = {}
    for key in ("cpu_percent", "gpu_percent", "memory_free_mib", "vram_free_mib"):
        value = sample.get(key)
        maximum = 100 if key.endswith("_percent") else 2**53
        valid = type(value) in (int, float) and 0 <= value <= maximum and math.isfinite(value)
        result[key] = value if valid else None
    return result


def error(code, status):
    return JSONResponse({"error": {"code": code, "source": "host"}}, status_code=status)


class AudioSession:
    """One per exclusive writer or shared lane. All admission decisions run on the Host's event loop.

    A transfer can outlast the idle timeout. Only count idle time after
    completion, including when a client cancels and immediately releases.
    Legacy REST clients have no stop message. They keep their original epoch
    semantics with each other and reserve the channel between audio blocks.
    """

    idle_seconds = 12

    def __init__(self, endpoint, lane=None):
        self.lane = lane
        self.retiring = False
        self.endpoint = endpoint
        self.token = None
        self.remote = False
        self.deadline = 0
        self.startup_grace = 0.
        self.active = 0
        self.library_active = False
        self.closing = False
        self.changing = False
        self.stream = None
        self.transport = None
        self.binding = object()
        self.frame_active = False
        self.legacy_socket = None
        self.legacy_http = False
        self.writer_generation = 0

    def expire(self):
        if not self.active and self.deadline <= time.monotonic() and (self.deadline or self.token):
            self.token = None
            self.deadline = 0
            self.legacy_socket = None
            self.legacy_http = False
            if self.lane is None:
                self.writer_generation += 1
            self.invalidate()

    def invalidate(self):
        self.stream = None
        self.transport = None
        self.binding = object()
        self.frame_active = False

    @property
    def busy(self):
        self.expire()
        return bool(self.active or self.deadline)

    def acquire(self, *, remote=False):
        if self.busy:
            return error("session_busy", 409)
        self.remote = remote
        self.token = secrets.token_hex(32)
        self.writer_generation += 1
        self.lease_id = secrets.token_hex(16)
        self.deadline = time.monotonic() + self.idle_seconds
        self.closing = False
        return JSONResponse({"token": self.token}, headers={"Cache-Control": "no-store"})

    def ipc_headers(self):
        headers = {"x-vcc-writer": str(self.writer_generation), "x-vcc-lease": self.lease_id}
        if self.lane is not None:
            headers["x-vcc-lane"] = str(self.lane)
        return headers

    def owns(self, headers):
        self.expire()
        return self.token is not None and not self.closing and headers.getlist("x-vcc-session") == [self.token]

    def release(self):
        self.closing = True
        self.invalidate()
        self.deadline = 0
        self.expire()
        return JSONResponse({"released": True})

    @contextmanager
    def transfer(self, *, audio, library=False, changing=False, frame=False):
        self.active += 1
        if changing:
            self.changing = True
            self.invalidate()
        if library:
            self.library_active = True
        binding = self.binding
        if frame:
            self.frame_active = True
            self.startup_grace = 0.
        try:
            yield
        finally:
            if frame and binding is self.binding:
                self.frame_active = False
            if changing:
                self.changing = False
            if library:
                self.library_active = False
            self.active -= 1
            if self.token and self.closing:
                self.expire()
            elif audio and binding is self.binding:
                self.deadline = max(self.startup_grace, time.monotonic() + self.idle_seconds)


class SharedSessions:
    """One pool per Worker generation. Never recycle an unacknowledged lane."""

    def __init__(self, worker, client, exclusive, *, limit=5, lan_enabled=False):
        self.worker = worker
        self.client = client
        self.exclusive = exclusive
        self.lanes = {}
        self.limit = limit
        self.lan_enabled = lan_enabled

    def pool(self, snapshot):
        if snapshot["engines"][0]["engine_id"] == "rvc-hybrid":
            pool = self.worker.telemetry.get("shared_pool")
            if isinstance(pool, dict) and pool.get("mode") in ("cpu", "threads", "serial", "streams"):
                return pool

    def capacity(self, snapshot):
        if not snapshot["worker"]["telemetry_fresh"] or snapshot["model"]["ready"] is not True:
            return 0
        engine = snapshot["engines"][0]["engine_id"]
        model = snapshot["model"]
        if engine in ("vcc", "rvc-official"):
            allowed = ("official",) if engine == "rvc-official" else ("legacy", "official")
            device = snapshot.get("server_device") or {}
            if (model.get("backend") not in allowed or not re.fullmatch(r"cuda:[0-9]+", str(model.get("device")))
                    or any(device.get(k) for k in ("active", "requested", "ownsAudio"))):
                return 0
        elif engine != "rvc-hybrid":
            return 0
        elif any((snapshot.get("server_device") or {}).get(k) for k in ("active", "requested", "ownsAudio")):
            return 0
        limit = self.worker.telemetry.get("shared_capacity")
        if type(limit) is int and 1 <= limit <= 5:
            return min(limit, self.limit) if self.pool(snapshot) else limit
        return 0

    def describe(self, snapshot, *, local, admin):
        capacity = self.capacity(snapshot)
        pool = self.pool(snapshot)
        if not capacity or (not local and not (pool and self.lan_enabled)):
            return {}
        state = {"shared_capacity": capacity, "shared_active": len(self.lanes)}
        if not pool:
            for key, choices in (("shared_execution", ("serial", "threads")),
                                 ("shared_inference", ("serial", "staged"))):
                value = self.worker.telemetry.get(key)
                if value in choices:
                    state[key] = value
            return state
        reason = pool.get("reason") if pool.get("reason") in RESOURCE_ERRORS else ""
        state.update(shared_switch=pool["mode"] != "streams",
                     shared_reason="shared_capacity" if len(self.lanes) >= capacity else reason)
        if local and admin:
            details = {k: pool.get(k) for k in ("mode", "cpu_percent", "gpu_percent",
                                                "memory_free_mib", "vram_free_mib")}
            lanes = []
            for row in pool.get("lanes", []):
                if not isinstance(row, dict) or type(row.get("lane")) is not int:
                    continue
                session = self.lanes.get(row["lane"])
                if (not session or session.closing or not session.busy or type(row.get("writer")) is not int
                        or session.writer_generation != row["writer"]):
                    continue
                metrics = {k: row.get(k) for k in ("lane", "slot", "rtf", "queue_ms", "blocks", "failures")}
                for key in ("late_blocks", "longest_late_run"):
                    if type(row.get(key)) is int and row[key] >= 0:
                        metrics[key] = row[key]
                lanes.append(dict(metrics, id=session.stop_id, remote=session.remote))
            state["shared_pool"] = dict(details, lanes=lanes, limit=self.limit, lan_enabled=self.lan_enabled,
                                        reason=reason)
        return state

    def revoke_remote(self):
        # Invalidate every credential before yielding, including pending opens.
        for session in self.lanes.values():
            if session.remote:
                session.release()

    async def configure(self, limit, lan_enabled):
        if limit < len(self.lanes):
            return error("shared_capacity", 409)
        self.limit, self.lan_enabled = limit, lan_enabled
        if not lan_enabled:
            self.revoke_remote()
            await asyncio.gather(*(self.retire(s) for s in self.lanes.values() if s.remote))

    async def stop(self, stop_id):
        for session in self.lanes.values():
            if session.stop_id == stop_id and not session.closing and session.busy:
                session.release()
                await self.retire(session)
                return
        return error("session_expired", 409)

    def owner(self, headers):
        return next((s for s in self.lanes.values() if s.owns(headers)), None)

    async def control(self, session, action, slot=None, profile=None, runtime=None, weights=None):
        endpoint = session.endpoint
        headers = {**endpoint.headers(), **session.ipc_headers(), "x-vcc-control": "sessions"}
        if slot is not None:
            headers["x-vcc-slot"] = str(slot)
        # Even a warm lane may be admitted behind a cold decoder compilation.
        timeout = httpx.Timeout(60, connect=3) if action == "open" else 3
        if action == "open" and runtime is not None:
            headers["x-vcc-runtime"] = runtime
        if action == "open" and weights is not None:
            headers["x-vcc-weights"] = weights
            timeout = MODEL_TIMEOUT
        if action == "open" and profile is not None:
            headers["x-vcc-profile"] = profile
            timeout = MODEL_TIMEOUT
        return await self.client.post(f"http://127.0.0.1:{endpoint.port}/_vcc/session/{action}",
                                      headers=headers, timeout=timeout)

    async def acquire(self, slot=None, *, remote=False, profile=None, runtime=None, weights=None):
        snapshot = self.worker.snapshot()
        if weights is not None and (snapshot["engines"][0]["engine_id"] != "rvc-hybrid"
                                    or not WEIGHT_PAIR.fullmatch(weights)):
            return error("shared_profile", 409)
        if runtime is not None and (snapshot["engines"][0]["engine_id"] != "rvc-hybrid"
                                    or runtime not in ("auto", "rtx", "torch", "ort", "ov")):
            return error("shared_profile", 409)
        if profile is not None and (snapshot["engines"][0]["engine_id"] != "rvc-hybrid"
                                    or not PROFILE.fullmatch(profile)):
            return error("shared_profile", 409)
        if remote and not (self.lan_enabled and self.pool(snapshot)):
            return error("unsupported_session_mode", 400)
        capacity = self.capacity(snapshot)
        if not capacity:
            return error("shared_unavailable", 409)
        if (slot is not None and snapshot["engines"][0]["engine_id"] != "rvc-hybrid"
                and slot != snapshot["model"].get("slot")):
            return error("shared_slot_unavailable", 409)
        if self.exclusive.busy:
            return error("session_busy", 409)
        # Lowering the runtime limit does not renumber surviving lanes.
        if len(self.lanes) >= capacity:
            return error("shared_capacity", 409)
        lane = next(i for i in range(capacity) if i not in self.lanes)
        # Reserve before the first await. Both modes share the writer sequence
        # so delayed controls from an earlier lease cannot take over a stream.
        session = AudioSession(self.exclusive.endpoint, lane)
        session.writer_generation = self.exclusive.writer_generation
        session.acquire(remote=remote)
        if snapshot["model"].get("backend") == "legacy" and not remote:
            # An earlier lane may be compiling RMVPE kernels while the other
            # local writers wait to submit their very first block. Once only.
            session.startup_grace = time.monotonic() + 60
        session.stop_id = secrets.token_hex(16)
        self.exclusive.writer_generation = session.writer_generation
        self.lanes[lane] = session
        opened = False
        try:
            with session.transfer(audio=True):
                reply = await self.control(session, "open", slot, profile, runtime, weights)
                if self.worker.endpoint is not session.endpoint:
                    return error("worker_changed", 409)
                if session.closing:
                    return error("session_expired", 409)
                if reply.status_code == 409:
                    if snapshot["engines"][0]["engine_id"] == "rvc-hybrid":
                        try:
                            code = reply.json()["error"]["code"]
                        except (ValueError, TypeError, KeyError):
                            code = None
                        if code in RESOURCE_ERRORS or code in ("shared_cold", "shared_profile"):
                            return error(code, 409)
                    return error("shared_unavailable", 409)
                reply.raise_for_status()
                data = reply.json()
                if profile is not None or runtime is not None or weights is not None:
                    # Older Workers can silently ignore a selection. Retire the
                    # lane unless the reply confirms every requested setting.
                    try:
                        pipeline = data["info"]["pipelineInfo"]
                        inference = pipeline["inference"]
                    except (KeyError, TypeError):
                        return error("shared_profile", 409)
                    if not isinstance(inference, dict):
                        return error("shared_profile", 409)
                    if profile is not None and (pipeline.get("profile") != profile or inference.get("version") != 1):
                        return error("shared_profile", 409)
                    if weights is not None and inference.get("weights") != weights:
                        return error("shared_profile", 409)
                    if runtime is not None and (inference.get("runtimePreference") != runtime or
                                                (runtime != "auto" and inference.get("runtime") != runtime)):
                        return error("shared_profile", 409)
                model = data["status"]["model"]
                if model["ready"] is not True:
                    return error("shared_unavailable", 409)
                if slot is not None and model.get("slot") != slot:
                    return error("shared_slot_unavailable", 409)
                opened = True
                return JSONResponse({"token": session.token, "mode": "shared-v1"},
                                    headers={"Cache-Control": "no-store"})
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return error("worker_transport", 502)
        finally:
            if not opened:
                session.release()
                await self.retire(session)

    async def retire(self, session):
        if session.retiring or session.busy or self.lanes.get(session.lane) is not session:
            return
        session.retiring = True
        try:
            if self.worker.endpoint is session.endpoint:
                reply = await self.control(session, "close")
                if reply.status_code != 200 or reply.json()["closed"] is not True:
                    return
            del self.lanes[session.lane]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            # Only the idempotent close is retried by the idle sweep.
            pass
        finally:
            session.retiring = False

    async def sweep(self):
        for session in tuple(self.lanes.values()):
            await self.retire(session)

    async def status(self, session, snapshot):
        endpoint = session.endpoint
        headers = {**endpoint.headers(), **session.ipc_headers(), "x-vcc-control": "status"}
        try:
            response = await self.client.get(f"http://127.0.0.1:{endpoint.port}/_vcc/status",
                                             headers=headers, timeout=3)
            session.expire()
            if self.worker.endpoint is not endpoint or not session.token or session.closing:
                return error("session_expired", 409)
            response.raise_for_status()
            data = response.json()
            snapshot.update(model=data["model"], metrics=data["metrics"], model_management=None)
            return JSONResponse(snapshot, headers={"Cache-Control": "no-store"})
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return error("worker_transport", 502)
