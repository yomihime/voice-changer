"""Single-writer engine supervision. No plugin code runs in this process."""

import asyncio
import base64
import re
from dataclasses import dataclass
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4

import httpx


# Only explicitly registered entry points are executable. A manifest can
# narrow the protocol features of an adapter, never specify an arbitrary command.
FEATURES = frozenset({"client_device", "server_device", "legacy_http", "socket_io", "pcm_v1"})
ADAPTERS = {
    "vcc": ("vcc_worker.py", FEATURES),
    "rvc-official": ("official_worker.py", FEATURES),
    "rvc-hybrid": ("hybrid_worker.py", frozenset({"client_device", "pcm_v1"})),
}


@dataclass(frozen=True)
class Settings:
    instance_id: str
    port: int
    plugin_dir: Path | None
    worker_python: Path
    data_dir: Path
    pretrain_dir: Path
    frontend_dir: Path


def _version(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}(?:[-+][a-zA-Z0-9.+-]+)?", value) and len(value) <= 100:
        return value
    return None


def _metadata(path):
    try:
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) <= 1024 * 1024:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def server_version(root):
    """Local display metadata only. The updater owns signature verification."""
    info = _metadata(root / "desktop-app.json")
    if isinstance(info.get("payload"), str):
        try:
            info = json.loads(base64.b64decode(info["payload"], validate=True))
        except (ValueError, RecursionError):
            return None
    if isinstance(info, dict) and info.get("app") == "server":
        return _version(info.get("version"))
    return None


def engine_version(directory, manifest):
    if not manifest or not directory:
        return None
    engine = manifest["engine_id"]
    if directory.parent.name == "p":
        info = _metadata(directory.parent.parent / "manifest.json")
        if info.get("kind") == "engine" and info.get("engine") == engine:
            return _version(info.get("version"))
    elif engine == "rvc-hybrid":
        try:
            with (directory / "VERSION").open(encoding="ascii") as stream:
                return _version(stream.read(102).strip())
        except (OSError, UnicodeError):
            pass
    return None


def discover(directory):
    if directory is None:
        return None, None
    manifest = directory / "worker.json"
    if manifest.is_symlink():
        return None, "invalid_manifest"
    if not manifest.is_file():
        return None, None
    try:
        with manifest.open("rb") as stream:
            raw = stream.read(16385)
            if len(raw) > 16384:
                return None, "invalid_manifest"
            data = json.loads(raw)
        if not isinstance(data, dict):
            return None, "invalid_manifest"
        adapter = ADAPTERS.get(data.get("engine_id"))
        features = data.get("capabilities")
        if (
            adapter and data.get("entry") == adapter[0]
            and type(data.get("manifest_version")) is int and data["manifest_version"] == 1
            and type(data.get("ipc_version")) is int and data["ipc_version"] == 1
            and isinstance(features, list) and features
            and len(set(features)) == len(features) and set(features) <= adapter[1]
        ):
            entry = directory / data["entry"]
            if entry.is_file() and not entry.is_symlink():
                return data, None
            return None, "missing_entry"
    except (OSError, TypeError, ValueError, RecursionError):
        pass
    return None, "invalid_manifest"


@dataclass(frozen=True)
class Endpoint:
    port: int
    token: str

    def headers(self):
        return {"x-vcc-token": self.token, "x-vcc-ipc": "1", "x-vcc-request-id": uuid4().hex}


class Supervisor:
    def __init__(self, config):
        self.config = config
        self.manifest, self.error = discover(config.plugin_dir)
        self.server_version = server_version(Path(__file__).resolve().parents[1])
        self.engine_version = engine_version(config.plugin_dir, self.manifest)
        self.state = "failed" if self.error else ("stopped" if self.manifest else "absent")
        self.generation = 0
        self.pid = self.endpoint = self.exit_code = self.task = None
        self.telemetry = {}
        self.preparation = None
        self.updated = None
        self.lock = asyncio.Lock()
        self.refresh_status = asyncio.Event()
        self._next_refresh = None

    @property
    def capabilities(self):
        if self.state != "ready":
            return []
        # IPC v1 workers predating capability negotiation only implement
        # the original REST + Socket.IO transport.
        runtime = self.telemetry.get("capabilities", ("legacy_http", "socket_io", "client_device", "server_device"))
        return [c for c in self.manifest["capabilities"] if c in runtime]

    def snapshot(self):
        ready = self.state == "ready"
        available = self.manifest is not None
        age = time.monotonic() - self.updated if self.updated is not None else None
        fresh = ready and age is not None and age < 4
        telemetry = self.telemetry if fresh else {}
        return {
            "service_id": "voice-changer-host",
            "server_version": self.server_version,
            "api_version": 1,
            "instance_id": self.config.instance_id,
            "pid": os.getpid(),
            "capabilities": ["events", "worker_control"] + self.capabilities,
            "engines": [{
                "engine_id": self.manifest["engine_id"] if available else "vcc",
                "installed": available, "ready": ready,
                "version": self.engine_version,
                "capabilities": self.capabilities,
                "declared_capabilities": self.manifest["capabilities"] if available else [],
            }],
            "worker": {
                "preparation": self.preparation,
                "state": self.state, "generation": self.generation, "pid": self.pid,
                "ipc_version": 1, "error": self.error, "exit_code": self.exit_code,
                "telemetry_age_ms": int(age * 1000) if age is not None else None,
                "telemetry_fresh": fresh,
            },
            "model": telemetry.get("model", {"ready": None if ready else False}),
            "model_management": self.telemetry.get("model_management") if ready else None,
            "server_device": telemetry.get("server_device"),
            "metrics": telemetry.get("metrics"),
        }

    async def control(self, command):
        async with self.lock:
            if command in ("stop", "restart") and self.task is not None:
                self.endpoint = None
                self.state = "stopping"
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
                self.task = self.pid = self.updated = self.error = None
                self.state = "stopped"
            if command == "start" and self.state == "failed" and self.task:
                await self.task
            if command in ("start", "restart") and (self.task is None or self.task.done()):
                self.manifest, self.error = discover(self.config.plugin_dir)
                self.engine_version = engine_version(self.config.plugin_dir, self.manifest)
                if not self.manifest:
                    self.state = "failed" if self.error else "absent"
                    return
                self.exit_code = self.updated = None
                self.generation += 1
                self.state = "starting"
                self.task = asyncio.create_task(self._run())

    def _progress(self, event):
        phase, stage = event.get("preparation"), event.get("stage", "")
        done, total = event.get("done", 0), event.get("total", 0)
        if (phase not in ("runtime", "load", "stage", "convert", "cache", "compile", "transfer",
                          "warm", "predict", "idle") or stage not in ("", "vec", "rvc", "f0")
                or type(done) is not int or type(total) is not int or not 0 <= done <= total <= 3):
            return
        self.preparation = None if phase == "idle" else dict(phase=phase, stage=stage, done=done, total=total)

    async def _read_progress(self, pipe):
        # This pipe stays responsive while the engine is holding the model lock.
        try:
            while line := await pipe.readline():
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        self._progress(event)
                except ValueError:
                    continue
        finally:
            self.preparation = None

    async def _run(self):
        job = process = None
        stage = "worker_launch"
        try:
            if sys.platform == "win32":
                from .windows_job import WorkerJob
                job = WorkerJob()
            cfg = self.config
            cfg.data_dir.mkdir(exist_ok=True, parents=True)
            env = {k: v for k, v in os.environ.items()
                   if k.upper() not in {"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}}
            env.update(VC_FRONTEND_DIR=str(cfg.frontend_dir), PYTHONUTF8="1")
            process = await asyncio.create_subprocess_exec(
                str(cfg.worker_python), "-s", "-B", "-u", str(cfg.plugin_dir / self.manifest["entry"]),
                cwd=cfg.data_dir, env=env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, limit=16384,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            token = secrets.token_hex(32)
            stage = "worker_startup"
            progress = self.manifest["engine_id"] == "rvc-hybrid"
            process.stdin.write(json.dumps({
                **({"preparation_v1": True} if progress else {}),
                "engine_id": self.manifest["engine_id"],
                "ipc_version": 1, "job": job.name if job else None, "token": token,
                "public_port": cfg.port, "pretrain_dir": str(cfg.pretrain_dir),
            }).encode("ascii") + b"\n")
            await process.stdin.drain()
            async with asyncio.timeout(120):
                reply = json.loads(await process.stdout.readline())
                while progress and isinstance(reply, dict) and "preparation" in reply:
                    self._progress(reply)
                    reply = json.loads(await process.stdout.readline())
                self.preparation = None
                stage = "worker_protocol"
                if (reply.get("engine_id", "vcc") != self.manifest["engine_id"]
                        or reply["ipc_version"] != 1 or type(reply["port"]) is not int
                        or not 0 < reply["port"] <= 65535
                        or type(reply["pid"]) is not int or reply["pid"] < 1):
                    raise ValueError("Invalid startup reply")
                self.pid = reply["pid"]
                endpoint = Endpoint(reply["port"], token)
                async with httpx.AsyncClient(trust_env=False, timeout=3) as probe:
                    await self._sample(probe, endpoint)
            self.endpoint = endpoint
            self.state = "ready"
            stage = "worker_exit"
            polling = [asyncio.create_task(self._poll(endpoint))]
            if progress:
                polling.append(asyncio.create_task(self._read_progress(process.stdout)))
            try:
                await process.wait()
            finally:
                self.endpoint = None
                for task in polling:
                    task.cancel()
                await asyncio.gather(*polling, return_exceptions=True)
        except (TimeoutError, httpx.TimeoutException):
            stage = "worker_timeout"
        except Exception as exc:
            print(f"{stage}: {type(exc).__name__}", file=sys.stderr)
        finally:
            self.endpoint = None
            self.preparation = None
            if self.state != "stopping":
                self.state, self.error = "failed", stage
            if process is not None:
                process.stdin.close()
            try:
                if process is not None:
                    await asyncio.wait_for(process.wait(), 3)
            except TimeoutError:
                if process.returncode is None:
                    process.kill()
            finally:
                if job:
                    job.close()
                if process is not None:
                    self.exit_code = await process.wait()
                self.pid = self.updated = None

    async def refresh_after_commit(self, slot):
        """Wake the existing poller. Only a voice change needs a fresh slot for /status."""
        self.refresh_status.set()
        if slot is None or slot == self.telemetry.get("model", {}).get("slot"):
            return
        # A read already in flight may predate the first converted block.
        # Join only a sample that starts *after* this acknowledgement.
        if self._next_refresh is None:
            self._next_refresh = asyncio.Event()
        try:
            await asyncio.wait_for(self._next_refresh.wait(), timeout=.04)
        except asyncio.TimeoutError:
            # Preserve Client's independent, fail-closed readback on slow/failed probes.
            pass

    async def _poll(self, endpoint):
        async with httpx.AsyncClient(trust_env=False, timeout=2) as probe:
            # Shutdown revokes the endpoint before cancel(). A transport
            # completing concurrently can consume cancellation, so never
            # schedule another poll on a revoked worker.
            while self.endpoint is endpoint:
                # Profile/weight changes can enable or disable sharing. Wake the single
                # poller without adding an IPC round trip to the client's setting request.
                try:
                    await asyncio.wait_for(self.refresh_status.wait(), timeout=1)
                except asyncio.TimeoutError:
                    pass
                self.refresh_status.clear()
                notice, self._next_refresh = self._next_refresh, None
                if self.endpoint is not endpoint:
                    return
                try:
                    await self._sample(probe, endpoint)
                    if self.endpoint is endpoint:
                        self.error = None
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    # Slow model operations can delay a sample. Expire telemetry,
                    # never replay a failed frame or restart the worker implicitly.
                    if self.endpoint is endpoint:
                        self.error = "telemetry_unavailable"
                finally:
                    if notice is not None:
                        notice.set()

    async def _sample(self, probe, endpoint):
        response = await probe.get(
            f"http://127.0.0.1:{endpoint.port}/_vcc/status",
            headers={**endpoint.headers(), "x-vcc-control": "status"},
        )
        response.raise_for_status()
        snapshot = response.json()
        features = snapshot.get("capabilities", [])
        if (snapshot.get("engine_id", "vcc") != self.manifest["engine_id"]
                or not isinstance(features, list) or not all(isinstance(c, str) for c in features)
                or snapshot["ipc_version"] != 1 or snapshot["pid"] != self.pid
                or "ready" not in snapshot["model"]):
            raise ValueError("Mismatched worker")
        self.telemetry = snapshot
        self.updated = time.monotonic()
