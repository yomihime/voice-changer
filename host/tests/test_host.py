"""No mic or speaker. The real VCC integration test uses a fresh, empty data dir."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from host.gateway import AudioSession, Gateway
from host.supervisor import Supervisor, engine_version, server_version


class WorkerShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_preparation_filters_events_and_clears_on_disconnect(self):
        worker = Supervisor.__new__(Supervisor)
        pipe = asyncio.StreamReader()
        worker.preparation = None
        reading = asyncio.create_task(worker._read_progress(pipe))
        pipe.feed_data(b'{"preparation":"compile","stage":"rvc","done":2,"total":3,"file":"private"}\n')
        pipe.feed_data(b'not-json\n{"preparation":"warm","done":5,"total":3}\n')
        await asyncio.sleep(0)
        self.assertEqual(worker.preparation, dict(phase="compile", stage="rvc", done=2, total=3))
        pipe.feed_data(b'{"preparation":"idle"}\n')
        await asyncio.sleep(0)
        self.assertIsNone(worker.preparation)
        pipe.feed_data(b'{"preparation":"warm"}\n')
        pipe.feed_eof()
        await asyncio.wait_for(reading, 1)
        self.assertIsNone(worker.preparation)

    async def test_live_slot_readback_cannot_use_a_sample_already_in_flight(self):
        worker = Supervisor.__new__(Supervisor)
        worker.endpoint = object()
        worker.refresh_status = asyncio.Event()
        worker._next_refresh = None
        worker.telemetry = {"model": {"slot": 1}}
        first, resume, second, finish = (asyncio.Event() for _ in range(4))

        async def sample(probe, endpoint):
            if not first.is_set():
                first.set()
                await resume.wait()
            else:
                second.set()
                await finish.wait()
                worker.telemetry = {"model": {"slot": 10}}

        worker._sample = sample
        worker.refresh_status.set()
        poll = asyncio.create_task(worker._poll(worker.endpoint))
        try:
            await asyncio.wait_for(first.wait(), 2)
            seen = asyncio.create_task(worker.refresh_after_commit(10))
            await asyncio.wait_for(worker.refresh_status.wait(), 1)
            resume.set()
            await asyncio.wait_for(second.wait(), 1)
            self.assertFalse(seen.done())
            finish.set()
            await seen
            self.assertEqual(worker.telemetry["model"]["slot"], 10)
        finally:
            worker.endpoint = None
            finish.set()
            resume.set()
            worker.refresh_status.set()
            await asyncio.wait_for(poll, 1)

    async def test_slow_status_refresh_keeps_original_telemetry_and_does_not_hang(self):
        worker = Supervisor.__new__(Supervisor)
        worker.refresh_status = asyncio.Event()
        worker._next_refresh = None
        worker.telemetry = {"model": {"slot": 1}}
        await asyncio.wait_for(worker.refresh_after_commit(10), timeout=1)
        self.assertTrue(worker.refresh_status.is_set())
        self.assertEqual(worker.telemetry["model"]["slot"], 1)

    async def test_sample_finishes_during_shutdown(self):
        endpoint = object()
        worker = Supervisor.__new__(Supervisor)
        worker.endpoint = endpoint
        worker.error = "stopping"
        worker.refresh_status = asyncio.Event()
        worker.refresh_status.set()
        worker._next_refresh = None
        started = asyncio.Event()

        async def sample(probe, active):
            self.assertIs(active, endpoint)
            self.assertFalse(started.is_set())
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                # An in-flight transport can finish while cancellation races it.
                return

        worker._sample = sample
        task = asyncio.create_task(worker._poll(endpoint))
        await asyncio.wait_for(started.wait(), 3)
        worker.endpoint = None
        task.cancel()
        await asyncio.wait_for(task, .5)
        self.assertEqual(worker.error, "stopping")


class ProductVersions(unittest.TestCase):
    def test_display_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / "desktop-app.json"
            self.assertIsNone(server_version(root))
            for label in ["1.2.3-alpha.1", "0.0.0-local"]:
                raw = json.dumps(dict(app="server", version=label))
                app.write_text(raw)
                self.assertEqual(server_version(root), label)
                app.write_text(json.dumps(dict(payload=base64.b64encode(raw.encode()).decode())))
                self.assertEqual(server_version(root), label)
            for obj in [dict(app="client", version="1.0.0"), dict(payload="!"),
                        dict(app="server", version="C:/personal"), []]:
                app.write_text(json.dumps(obj))
                self.assertIsNone(server_version(root))
            meta = dict(engine_id="rvc-hybrid")
            (root / "VERSION").write_text("1.15.0\n")
            self.assertEqual(engine_version(root, meta), "1.15.0")
            folder = root / "p/hybrid"
            (root / "manifest.json").write_text(json.dumps(dict(kind="engine",engine="rvc-hybrid",version="1.15.1")))
            self.assertEqual(engine_version(folder, meta), "1.15.1")
            self.assertIsNone(engine_version(folder, dict(engine_id="vcc")))


ROOT = Path(__file__).resolve().parents[2]


class SessionWriteTest(unittest.IsolatedAsyncioTestCase):
    async def test_http_reset_fences_delayed_reply_without_blocking_new_stream(self):
        from host.supervisor import Endpoint
        endpoint = Endpoint(50001, "private")
        worker = SimpleNamespace(endpoint=endpoint, config=SimpleNamespace(port=18888))
        entered, finish = asyncio.Event(), asyncio.Event()

        class DelayedFrame(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{"ok":'
                entered.set()
                await finish.wait()
                yield b'true}'

        async def responder(request):
            if request.url.query == b"delay":
                return httpx.Response(200, stream=DelayedFrame())
            return httpx.Response(200, stream=httpx.ByteStream(b'{"ok":true}'))

        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as upstream:
            gateway = Gateway(worker, upstream)
            gateway.session.acquire()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gateway), base_url="http://127.0.0.1:18888/api/v1/session/",
                headers={"x-vcc-session": gateway.session.token},
            ) as client:
                pending = asyncio.create_task(client.post("test?delay"))
                try:
                    await asyncio.wait_for(entered.wait(), 1)
                    self.assertEqual((await client.post("reset_audio")).status_code, 200)
                    self.assertEqual((await client.post("test")).status_code, 200)
                finally:
                    finish.set()
                self.assertEqual((await pending).status_code, 409)

    async def test_live_profile_is_leased_and_does_not_invalidate_pcm(self):
        worker = SimpleNamespace(endpoint=SimpleNamespace(port=18900, headers=dict), config=SimpleNamespace(port=18888),
                                 manifest={"engine_id": "rvc-hybrid"})
        async with httpx.AsyncClient() as upstream:
            gateway = Gateway(worker, upstream)
            session = gateway.session
            session.acquire()
            session.transport = "pcm-v1"
            binding = session.binding

            async def forward(request, send, endpoint, url, headers, owner):
                self.assertIs(owner, session)
                self.assertEqual(url.path, "/_vcc/live_profile")
                self.assertEqual(Headers(raw=headers).getlist("x-vcc-control"), ["live-profile"])
                self.assertFalse(session.changing)
                return await JSONResponse({})(request.scope, request.receive, send)

            gateway.forward_request = forward
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway),
                                         base_url="http://127.0.0.1:18888") as client:
                route = "/api/v1/session/live_profile"
                self.assertEqual((await client.post(route)).status_code, 409)
                client.headers.update({"x-vcc-session": session.token, "x-vcc-control": "ignored"})
                with session.transfer(audio=True, frame=True):
                    self.assertEqual((await client.post(route)).status_code, 200)
                    self.assertIs(session.binding, binding)
                    self.assertTrue(session.frame_active)
                worker.manifest["engine_id"] = "rvc-official"
                self.assertEqual((await client.post(route)).status_code, 403)

    async def test_confirmed_live_voice_refreshes_exclusive_model_before_reply(self):
        from host.supervisor import Endpoint
        worker = Supervisor.__new__(Supervisor)
        worker.endpoint = Endpoint(50002, "private")
        worker.manifest = {"engine_id": "rvc-hybrid"}
        worker.config = SimpleNamespace(port=18888)
        worker.telemetry = {"model": {"slot": 1}}
        worker.refresh_status = asyncio.Event()
        worker._next_refresh = None
        samples = []

        async def sample(probe, endpoint):
            self.assertIs(endpoint, worker.endpoint)
            samples.append(True)
            worker.telemetry = {"model": {"slot": 10}}

        async def responder(request):
            return httpx.Response(200, stream=httpx.ByteStream(await request.aread()))

        worker._sample = sample
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as upstream:
            gateway = Gateway(worker, upstream)
            gateway.session.acquire()
            binding = gateway.session.binding
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gateway), base_url="http://127.0.0.1:18888/api/v1/session/",
                headers={"x-vcc-session": gateway.session.token},
            ) as client:
                for state in ("preparing", "ready", "failed"):
                    reply = await client.post("live_profile", json=dict(slot=10, state=state))
                    self.assertEqual(reply.json()["state"], state)
                    self.assertFalse(worker.refresh_status.is_set())
                poll = asyncio.create_task(worker._poll(worker.endpoint))
                try:
                    await asyncio.sleep(0)
                    payload = dict(slot=10, state="ok", activeProfile="cuda-all-g")
                    reply = await client.post("live_profile", json=payload)
                    self.assertEqual(reply.json(), payload)
                    self.assertEqual(worker.telemetry["model"]["slot"], 10)
                    self.assertEqual(len(samples), 1)
                    self.assertIs(gateway.session.binding, binding)
                    for body in (b'{"state":"ok"', b' ' * 4097, b'[]'):
                        self.assertEqual((await client.post("live_profile", content=body)).status_code, 502)
                finally:
                    worker.endpoint = None
                    worker.refresh_status.set()
                    await asyncio.wait_for(poll, 1)

    async def test_changes_serialize_and_only_reset_or_settings_can_interrupt_audio(self):
        worker = SimpleNamespace(endpoint=object(), config=SimpleNamespace(port=18888))
        gateway = Gateway(worker, None)
        gateway.session.acquire()
        entered, finish = asyncio.Event(), asyncio.Event()

        async def proxy(request, send, endpoint, route, *, session):
            if "wait" in request.query_params:
                entered.set()
                await finish.wait()
            return await JSONResponse({"path": route.decode()})(request.scope, request.receive, send)

        gateway.proxy = proxy
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway), base_url="http://127.0.0.1:18888/api/v1/session/",
            headers={"x-vcc-session": gateway.session.token},
        ) as client:
            for pending in ("test", "models", "update_settings"):
                entered.clear()
                finish.clear()
                in_flight = asyncio.create_task(client.post(pending + "?wait"))
                try:
                    await asyncio.wait_for(entered.wait(), 1)
                    # Check the second frame *before* invalidating the first
                    # stream. A frame after reset belongs to a new stream.
                    for next_route in ("test", "models", "reset_audio", "update_settings"):
                        reply = await client.post(next_route)
                        expected = 200 if pending == "test" and next_route in ("reset_audio", "update_settings") else 409
                        self.assertEqual(reply.status_code, expected, (pending, next_route))
                finally:
                    finish.set()
                    self.assertEqual((await in_flight).status_code, 200)
            self.assertEqual((await client.post("models")).status_code, 200)


class HostTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.instance = str(uuid4())
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.http = httpx.Client(base_url=self.url, trust_env=False, timeout=5)
        self.addCleanup(self.http.close)

    def launch(self, *args):
        self.process = subprocess.Popen([
            sys.executable, "-B", "-m", "host", "--port", str(self.port),
            "--instance-id", self.instance, "--watch-stdin", "--data-dir", self.data,
            *args,
        ], stdin=subprocess.PIPE, cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(self.stop)

    def stop(self):
        self.process.stdin.close()
        try:
            self.assertEqual(self.process.wait(10), 0)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            raise

    def wait(self, expected):
        end = time.monotonic() + 60
        status = None
        while time.monotonic() < end:
            self.assertIsNone(self.process.poll())
            try:
                status = self.http.get("/api/v1/status", timeout=httpx.Timeout(5, connect=.5)).raise_for_status().json()
            except (httpx.ConnectError, httpx.ConnectTimeout):
                # Some Windows environments drop SYNs while the new child
                # binds its port. Only retry the startup status probe.
                time.sleep(.1)
                continue
            self.assertEqual(status["instance_id"], self.instance)
            if status["worker"]["state"] == expected:
                return status
            if status["worker"]["state"] == "failed":
                self.fail(str(status))
            time.sleep(.1)
        self.fail(str(status))

    def command(self, action):
        return self.http.post(f"/api/v1/worker/{action}",
                              headers={"x-vcc-instance": self.instance}).raise_for_status()

    def test_empty_then_invalid_manifest(self):
        self.launch("--plugin-dir", self.data)
        status = self.wait("absent")
        self.assertEqual(status["service_id"], "voice-changer-host")
        self.assertEqual(self.http.get("/info").status_code, 503)
        self.assertFalse(self.http.get("/api/v1/engines").json()["engines"][0]["installed"])
        self.assertEqual(self.http.post("/api/v1/worker/start").status_code, 409)
        self.assertEqual(self.http.get("/api/v1/status", headers={"origin": "https://example.org"}).status_code, 400)
        self.assertEqual(self.http.get("/info", headers={"host": "example.org"}).status_code, 400)
        with connect(self.url.replace("http:", "ws:") + "/api/v1/events", proxy=None) as ws:
            self.assertEqual(json.loads(ws.recv(timeout=3))["status"]["instance_id"], self.instance)
        (self.data / "worker.json").write_text('{"entry":"../bad.py"}')
        self.command("start")
        self.assertEqual(self.wait("failed")["worker"]["error"], "invalid_manifest")

    def test_missing_python(self):
        self.launch("--worker-python", self.data / "missing.exe")
        self.assertEqual(self.wait("failed")["worker"]["error"], "worker_launch")
        self.assertEqual(self.http.get("/api/v1/hello").status_code, 200)

    def test_metadata_only(self):
        self.launch("--no-worker")
        status = self.wait("stopped")
        self.assertTrue(status["engines"][0]["installed"])
        self.assertEqual(list(self.data.iterdir()), [])

    def test_worker_crash_and_recovery(self):
        shutil.copy(ROOT / "server/worker.json", self.data)
        shutil.copy(Path(__file__).with_name("fixture_worker.py"), self.data / "vcc_worker.py")
        self.launch("--plugin-dir", self.data)
        first = self.wait("ready")
        self.assertIn(self.http.post("/simulate-exit").status_code, (502, 503))
        failed = self.wait("failed")
        self.assertEqual(failed["worker"]["error"], "worker_exit")
        self.assertEqual(self.http.get("/info").status_code, 503)
        self.command("restart")
        second = self.wait("ready")
        self.assertEqual(first["pid"], second["pid"])
        self.assertEqual(first["worker"]["generation"] + 1, second["worker"]["generation"])
        self.assertEqual(self.http.get("/info", headers={"x-vcc-token": "wrong"}).status_code, 200)

    def test_session(self):
        shutil.copy(ROOT / "server/worker.json", self.data)
        shutil.copy(Path(__file__).with_name("fixture_worker.py"), self.data / "vcc_worker.py")
        self.launch("--plugin-dir", self.data)
        state = self.wait("ready")
        self.assertEqual(state["audio_session"], {"version": 1, "busy": False})
        api = "/api/v1/session/"
        expected = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}

        def acquire():
            return self.http.post(api + "acquire", headers=expected, json={})

        self.assertEqual(self.http.post(api + "acquire").status_code, 409)
        with ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(acquire) for _ in range(2)]
            responses = sorted((task.result() for task in tasks), key=lambda r: r.status_code)
        self.assertEqual([r.status_code for r in responses], [200, 409])
        token = responses[0].json()["token"]
        owner = {"x-vcc-session": token}
        status = self.http.get("/api/v1/status")
        self.assertNotIn(token, status.text)
        self.assertTrue(status.json()["audio_session"]["busy"])
        self.assertEqual(self.http.get("/info").status_code, 200)
        for route in ("test", "reset_audio", "update_settings"):
            self.assertEqual(self.http.post("/" + route).status_code, 409)
            self.assertEqual(self.http.post(api + route).status_code, 409)
            self.assertEqual(self.http.post(api + route, headers=owner, json={}).json()["path"], "/" + route)
        for route in ("/load_model", "/reset_audio/", "/%74est", "/socket.io/"):
            self.assertEqual(self.http.post(route).status_code, 409)
        for route in ("/socket.io/?EIO=4&transport=polling", "/socket.io/extra", "/socket%2Eio", "/onnx"):
            self.assertEqual(self.http.get(route).status_code, 409)
        with self.assertRaises(InvalidStatus):
            connect(self.url.replace("http:", "ws:") + "/socket.io/?EIO=4&transport=websocket", proxy=None)
        self.assertEqual(self.http.post(api + "release").status_code, 409)
        self.assertEqual(self.http.post(api + "release", headers=owner).status_code, 200)
        self.assertEqual(self.http.post(api + "reset_audio", headers=owner).status_code, 409)
        self.assertEqual(self.http.post("/reset_audio").status_code, 200)
        self.assertEqual(acquire().json()["error"]["code"], "session_busy")
        self.command("restart")
        state = self.wait("ready")
        self.assertEqual(acquire().json()["error"]["code"], "instance_mismatch")
        expected["x-vcc-generation"] = str(state["worker"]["generation"])
        token = acquire().json()["token"]
        self.command("restart")
        self.assertFalse(self.wait("ready")["audio_session"]["busy"])
        self.assertEqual(self.http.post(api + "test", headers={"x-vcc-session": token}).status_code, 409)
        for path in ("/test", "/reset_audio", "/update_settings"):
            self.assertEqual(self.http.post(path, headers={"x-vcc-session": token}).status_code, 409)
        self.assertEqual(self.http.get("/onnx", headers={"x-vcc-session": token}).status_code, 409)

    def test_legacy_transfer_blocks_session(self):
        shutil.copy(ROOT / "server/worker.json", self.data)
        shutil.copy(Path(__file__).with_name("fixture_worker.py"), self.data / "vcc_worker.py")
        self.launch("--plugin-dir", self.data)
        state = self.wait("ready")
        expected = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}

        def busy():
            return self.http.get("/api/v1/status").json()["audio_session"]["busy"]

        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.http.post, "/slow-setting")
            while not pending.done() and not busy():
                time.sleep(.01)
            self.assertTrue(busy())
            self.assertEqual(self.http.post("/api/v1/session/acquire", headers=expected).status_code, 409)
            self.assertEqual(pending.result().status_code, 200)
        self.assertFalse(busy())
        with connect(self.url.replace("http:", "ws:") + "/socket.io/?EIO=4&transport=websocket", proxy=None):
            self.assertTrue(busy())
            self.assertEqual(self.http.post("/test").status_code, 409)
            with self.assertRaises(InvalidStatus):
                connect(self.url.replace("http:", "ws:") + "/socket.io/?EIO=4&transport=websocket", proxy=None)
            self.assertEqual(self.http.post("/api/v1/session/acquire", headers=expected).status_code, 409)
        self.assertTrue(busy())

    def test_idle_timeout_and_release_during_transfer(self):
        session = AudioSession(object())
        with patch("host.gateway.time.monotonic") as clock:
            clock.return_value = 0
            session.acquire()
            headers = Headers({"x-vcc-session": session.token})
            with session.transfer(audio=True):
                clock.return_value = 100
                self.assertTrue(session.busy)
                self.assertTrue(session.owns(headers))
            self.assertTrue(session.busy)
            clock.return_value = 120
            self.assertFalse(session.owns(headers))
            self.assertFalse(session.busy)
            session.acquire()
            with session.transfer(audio=True):
                session.release()
                self.assertEqual(session.acquire().status_code, 409)
            self.assertFalse(session.busy)
            with session.transfer(audio=False):
                self.assertEqual(session.acquire().status_code, 409)
            self.assertFalse(session.busy)
            with session.transfer(audio=True):
                self.assertEqual(session.acquire().status_code, 409)
            self.assertTrue(session.busy)
            clock.return_value = 140
            self.assertFalse(session.busy)

    def test_real_empty_worker(self):
        self.launch("--frontend-dir", ROOT / "client/demo/dist",
                    "--worker-python", os.getenv("VCC_TEST_PYTHON", sys.executable))
        state = self.wait("ready")
        self.assertNotEqual(state["worker"]["pid"], state["pid"])
        self.assertFalse(state["model"]["ready"])
        self.assertFalse(state["server_device"]["active"])
        self.assertTrue((self.data / "stored_setting.json").is_file())
        self.assertTrue(self.http.get("/info").json()["clientCapabilities"]["audioEpoch"])
        self.check_model_session(state)
        self.check_binary_session(state)
        self.assertIn("text/html", self.http.get("/").raise_for_status().headers["content-type"])
        self.assertEqual(self.http.get("/_vcc/status").status_code, 404)
        response = self.http.post("/upload_file", data={"filename": "fixture.txt"},
                                  files={"file": ("fixture.txt", b"test")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((self.data / "upload_dir/fixture.txt").read_bytes(), b"test")
        setting = self.http.post("/update_settings", data={"key": "passThrough", "val": "true"})
        self.assertTrue(setting.json()["passThrough"])
        sio = "/socket.io/?EIO=4&transport="
        self.assertTrue(self.http.get(sio + "polling").text.startswith("0{"))
        with connect(self.url.replace("http:", "ws:") + sio + "websocket",
                     proxy=None, origin=self.url) as ws:
            self.assertTrue(ws.recv(timeout=5).startswith("0{"))
        # The client close handshake can finish before the gateway has
        # closed its second socket to the Worker. Only retry explicit busy.
        deadline = time.monotonic() + 3
        while True:
            reset = self.http.post("/reset_audio")
            if (reset.status_code != 409 or reset.json()["error"]["code"] != "session_busy"
                    or time.monotonic() >= deadline):
                break
            time.sleep(.03)
        epoch = reset.raise_for_status().json()["stream_epoch"]
        # Reject a stale frame before the engine, with no audio inference.
        stale = self.http.post("/test", json={
            "timestamp": 1, "buffer": "AAAAAA==", "stream_epoch": "old", "sequence": 0})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "stale_session")
        pcm = base64.b64encode(bytes(range(256)) * 75).decode("ascii")
        frame = {"timestamp": 2, "buffer": pcm, "stream_epoch": epoch, "sequence": 0}
        self.assertEqual(self.http.post("/test", json=frame).json()["changedVoiceBase64"], pcm)
        self.assertEqual(self.http.post("/test", json=frame).status_code, 409)
        for route in ("reset_audio", "update_settings", "load_model", "update_model_info"):
            self.assertEqual(self.http.post("/" + route).status_code, 409)
        self.assertEqual(self.http.get(sio + "polling").status_code, 409)
        self.assertEqual(self.http.post("/test", json=dict(frame, sequence=1)).status_code, 200)
        self.command("stop")
        self.wait("stopped")
        self.assertEqual(self.http.get("/info").status_code, 503)

    def check_binary_session(self, state):
        self.assertTrue(state["audio_session"]["binary_pcm"])
        api = "/api/v1/session/"
        identity = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}
        token = self.http.post(api + "acquire", headers=identity).raise_for_status().json()["token"]
        owner = {"x-vcc-session": token}
        self.http.post(api + "update_settings", headers=owner,
                       data={"key": "passThrough", "val": "true"}).raise_for_status()
        url = self.url.replace("http:", "ws:") + "/api/v1/"

        def reset():
            response = self.http.post(api + "reset_audio", json={},
                                      headers={**owner, "x-vcc-transport": "pcm-v1"})
            return {"token": token, **response.raise_for_status().json()}

        def frame(binding, seq):
            return struct.pack("<4s32sIII4f", b"VCP1", binding["stream_epoch"].encode(),
                               binding["config_revision"], seq, 9600, 80, 12, 13, 4) + bytes(range(256)) * 75

        def denied(ws, message):
            with self.assertRaises(ConnectionClosed):
                ws.send(message)
                ws.recv(timeout=3)

        first = reset()
        with connect(url + "audio", proxy=None) as wrong:
            denied(wrong, json.dumps({**first, "token": "bad"}))
        with connect(url + "audio", proxy=None) as invalid:
            invalid.send(json.dumps(first))
            self.assertTrue(json.loads(invalid.recv(timeout=3))["ready"])
            denied(invalid, frame(first, 1)[:-1])
        first = reset()
        with connect(url + "audio", proxy=None) as ws, connect(url + "events", proxy=None) as observer:
            ws.send(json.dumps(first))
            self.assertTrue(json.loads(ws.recv(timeout=3))["ready"])
            self.assertEqual(self.http.post(api + "test", headers=owner).status_code, 409)
            self.assertEqual(self.http.post("/reset_audio").status_code, 409)
            self.assertEqual(self.http.post(api + "acquire", headers=identity).status_code, 409)
            for seq in range(1, 4):
                packet = frame(first, seq)
                ws.send(packet)
                reply = ws.recv(timeout=3)
                self.assertEqual(reply[:48], packet[:48])
                self.assertEqual(reply[64:], packet[64:])
            for _ in range(6):
                event = observer.recv(timeout=3)
                self.assertNotIn(token, event)
                state = json.loads(event)["status"]["audio_session"]
                if state["metrics"]:
                    break
            self.assertEqual(state["transport"], "pcm-v1")
            self.assertEqual(state["metrics"]["blocks"], 3)
            self.assertAlmostEqual(state["metrics"]["link_rtf"], .4)
            self.assertEqual(state["metrics"]["monitor_queue_ms"], 13)
            second = reset()
            self.assertNotEqual(first["config_revision"], second["config_revision"])
            denied(ws, frame(first, 4))

        with connect(url + "audio", proxy=None) as stale:
            denied(stale, json.dumps(first))
        with connect(url + "audio", proxy=None) as ws:
            ws.send(json.dumps(second))
            self.assertTrue(json.loads(ws.recv(timeout=3))["ready"])
            ws.send(frame(second, 1))
            self.assertIsInstance(ws.recv(timeout=3), bytes)
            denied(ws, frame(second, 1))
        self.http.post(api + "release", headers=owner).raise_for_status()
        self.assertFalse(self.http.get("/api/v1/status").json()["audio_session"]["busy"])
    def test_pre_epoch_http(self):
        self.launch("--frontend-dir", ROOT / "client/demo/dist",
                    "--worker-python", os.getenv("VCC_TEST_PYTHON", sys.executable))
        state = self.wait("ready")
        self.check_binary_session(state)
        # A pre-epoch VCC client doesn't call reset on first use.
        pcm = base64.b64encode(bytes(range(256))).decode()
        legacy = self.http.post("/test", json={"timestamp": 1, "buffer": pcm})
        self.assertEqual(legacy.raise_for_status().json()["changedVoiceBase64"], pcm)

    def check_model_session(self, state):
        self.assertEqual(state["model_management"], {"version": 1})
        api = "/api/v1/session/"
        expected = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}
        spoof = {"x-vcc-control": "models", "x-vcc-lease": "fake"}
        for path in ("/_vcc/models", "/%5fvcc/models"):
            self.assertEqual(self.http.post(path, headers=spoof, json={}).status_code, 404)
        self.assertEqual(self.http.post(api + "models", headers=spoof, json={}).status_code, 409)

        def acquire():
            token = self.http.post(api + "acquire", headers=expected, json={}).json()["token"]
            return {"x-vcc-session": token, **spoof}

        def post(**data):
            return self.http.post(api + "models", headers=owner, json=data)

        owner = acquire()
        item = {"kind": "model", "name": "test.pth", "size": 3}
        identity = post(op="begin", slot=0, files=[item]).raise_for_status().json()["id"]
        self.assertEqual(post(op="chunk", id=identity, kind="model", offset=0, data="YWJj").json()["offset"], 3)
        self.http.post(api + "release", headers=owner).raise_for_status()
        owner = acquire()
        self.assertEqual(post(op="commit", id=identity).json()["error"]["code"], "upload_expired")
        self.assertEqual(post(op="edit", data="!" * 2097152).status_code, 400)
        root = self.data / "model_dir"
        self.assertFalse((root / "0").exists())
        slot = root / "499"
        slot.mkdir()
        (slot / "test.pth").write_bytes(b"abc")
        (slot / "params.json").write_text(json.dumps({"voiceChangerType": "RVC", "modelFile": "test.pth"}))

        def info(number):
            return self.http.get("/info").raise_for_status().json()["modelSlots"][number]

        previous = info(499)["revision"]
        post(op="edit", slot=499, revision=previous, name="テスト", description="fixture").raise_for_status()
        edited = info(499)
        self.assertEqual(edited["name"], "テスト")
        self.assertNotEqual(previous, edited["revision"])
        self.assertEqual(post(op="delete", slot=499, revision=previous).status_code, 409)
        post(op="move", slot=499, target=0, revision=edited["revision"]).raise_for_status()
        revision = info(0)["revision"]
        self.assertEqual(post(op="read", slot=0, revision=revision, kind="model", offset=0).json()["data"], "YWJj")
        post(op="delete", slot=0, revision=revision).raise_for_status()
        self.assertIsNone(info(0)["voiceChangerType"])
        self.assertEqual(next((self.data / ".model_dir-trash").glob("0-*/test.pth")).read_bytes(), b"abc")
        self.http.post(api + "release", headers=owner).raise_for_status()
