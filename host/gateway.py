"""Loopback-only Host API and the VCC compatibility transport."""

import asyncio
from contextlib import contextmanager
import secrets
import time

import httpx
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .pcm import Stream, relay


HOP = {
    b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization",
    b"te", b"trailer", b"transfer-encoding", b"upgrade", b"proxy-connection",
}


def forward(headers):
    skip = HOP | {
        field.lower().strip() for name, value in headers if name.lower() == b"connection"
        for field in value.split(b",")
    }
    return [(k.lower(), v) for k, v in headers
            if k.lower() not in skip and not k.lower().startswith(b"x-vcc-")]


def error(code, status):
    return JSONResponse({"error": {"code": code, "source": "host"}}, status_code=status)


class AudioSession:
    """One per Worker. All admission decisions run on the Host's event loop.

    A transfer can outlast the idle timeout. Only count idle time after
    completion, including when a client cancels and immediately releases.
    Legacy REST clients have no stop message. They keep their original epoch
    semantics with each other and reserve the channel between audio blocks.
    """

    idle_seconds = 12

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.token = None
        self.remote = False
        self.deadline = 0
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
                self.deadline = time.monotonic() + self.idle_seconds


SESSION_WRITES = {
    "/api/v1/session/" + name: b"/" + name.encode()
    for name in ("reset_audio", "test", "update_settings", "update_model_info")
}
MODEL_ROUTE = b"/_vcc/models"
SESSION_WRITES["/api/v1/session/models"] = MODEL_ROUTE


class Gateway:
    def __init__(self, supervisor, client):
        self.worker = supervisor
        self.client = client
        self.session = AudioSession(supervisor.endpoint)
        self.lan = self.lan_control = None
        self.authorities = {f"{name}:{supervisor.config.port}" for name in ("localhost", "127.0.0.1")}
        if supervisor.config.port == 80:
            self.authorities.update(("localhost", "127.0.0.1"))
        self.origins = {f"{scheme}://{host}" for scheme in ("http", "https") for host in self.authorities}

    def current_session(self):
        if self.session.endpoint is not self.worker.endpoint:
            self.session = AudioSession(self.worker.endpoint)
        self.session.expire()
        return self.session

    def snapshot(self, *, local=True):
        snapshot = self.worker.snapshot()
        session = self.current_session()
        device = snapshot.get("server_device") or {}
        owns_audio = any(device.get(k) for k in ("requested", "active", "ownsAudio"))
        state = {"version": 1, "busy": session.busy or owns_audio}
        if local and "pcm_v1" in snapshot["capabilities"]:
            stream = session.stream
            state.update(binary_pcm=True, transport=session.transport, metrics=(
                stream.metrics if stream and time.monotonic() - stream.updated < 4 else None
            ))
        snapshot["audio_session"] = state
        if local and self.lan is not None:
            snapshot["lan"] = self.lan.status()
        return snapshot

    async def __call__(self, scope, receive, send):
        headers = Headers(scope=scope)
        websocket = scope["type"] == "websocket"
        if (headers.get("host") not in self.authorities or len(headers.getlist("host")) != 1
                or any(v not in self.origins for v in headers.getlist("origin"))):
            if websocket:
                return await send({"type": "websocket.close", "code": 1008})
            return await error("invalid_origin", 400)(scope, receive, send)

        path = scope["path"]
        endpoint = self.worker.endpoint
        session = self.current_session()
        if websocket:
            ws = WebSocket(scope, receive, send)
            if path == "/api/v1/events":
                return await self.events(ws)
            if path == "/api/v1/audio":
                return await relay(ws, session, self.worker)
            if path.rstrip("/") == "/socket.io" and endpoint:
                if "socket_io" not in self.worker.capabilities:
                    return await ws.close(code=1008)
                if session.token or session.legacy_socket or session.frame_active or session.legacy_http:
                    return await ws.close(code=1008)
                session.legacy_socket = ws
                session.deadline = time.monotonic() + session.idle_seconds
                try:
                    return await self.socket_io(ws, endpoint, session)
                finally:
                    if session.legacy_socket is ws:
                        session.legacy_socket = None
            return await ws.close(code=1008)

        request = Request(scope, receive)
        if path in SESSION_WRITES and request.method == "POST":
            route = SESSION_WRITES[path]
            if not session.owns(headers):
                response = error("session_expired", 409)
            elif route == b"/test" and session.transport == "pcm-v1":
                response = error("transport_mismatch", 409)
            elif "x-vcc-transport" in headers and (
                    route != b"/reset_audio" or "lan" in scope
                    or headers.getlist("x-vcc-transport") != ["pcm-v1"]
                    or "pcm_v1" not in self.worker.capabilities):
                response = error("unsupported_transport", 400)
            elif (session.library_active or session.changing or
                  (route == b"/test" and session.frame_active) or
                  (route in (MODEL_ROUTE, b"/update_model_info") and session.active)):
                # Reset/config writes invalidate in-flight frames immediately.
                # The Worker also serializes the actual change with inference.
                response = error("session_busy", 409)
            else:
                # Never expose a token to the Worker. A dedicated route also
                # prevents writes to older Hosts after a same-port restart.
                changing = route in (b"/reset_audio", b"/update_settings")
                with session.transfer(audio=True, library=route in (MODEL_ROUTE, b"/update_model_info"),
                                      changing=changing, frame=route == b"/test"):
                    if route == b"/reset_audio" and "x-vcc-transport" in headers:
                        return await self.reset_binary(request, send, session)
                    if route == b"/reset_audio":
                        session.transport = "http"
                    return await self.proxy(request, send, endpoint, route)
        elif path.startswith("/api/v1/"):
            response = await self.api(request)
        elif path.startswith("/_vcc/"):
            response = error("not_found", 404)
        elif not endpoint:
            response = error("worker_unavailable", 503)
        else:
            return await self.proxy(request, send, endpoint)
        await response(scope, receive, send)

    async def reset_binary(self, request, send, session):
        endpoint = session.endpoint
        headers = {**endpoint.headers(), "x-vcc-lease": session.lease_id, "x-vcc-transport": "pcm-v1",
                   "x-vcc-writer": str(session.writer_generation)}
        try:
            upstream = await self.client.send(httpx.Request(
                "POST", f"http://127.0.0.1:{endpoint.port}/reset_audio", headers=headers, json={}))
            if self.worker.endpoint is not endpoint or session.closing:
                response = error("worker_changed", 409)
            elif upstream.status_code != 200:
                response = JSONResponse(upstream.json(), status_code=upstream.status_code)
            else:
                data = upstream.json()
                session.stream = Stream(data["stream_epoch"], data["config_revision"])
                session.transport = "pcm-v1"
                response = JSONResponse(data, headers={"Cache-Control": "no-store"})
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            response = error("worker_transport", 502)
        await response(request.scope, request.receive, send)

    async def api(self, request):
        path = request.scope["path"]
        if request.method == "POST" and path == "/api/v1/lan/control" and self.lan_control and self.lan:
            return await self.lan_control.handle(request, self.lan)
        if request.method == "GET" and path in (
            "/api/v1/hello", "/api/v1/status", "/api/v1/engines"
        ):
            snapshot = self.snapshot(local="lan" not in request.scope)
            if "lan" in request.scope:
                snapshot["lan"] = request.scope["lan"]
                snapshot["model_management"] = None
                for item in (snapshot, *snapshot["engines"]):
                    item.pop("declared_capabilities", None)
                    item["capabilities"] = [
                        name for name in item["capabilities"]
                        if name == "client_device" or (name == "server_device" and snapshot["lan"]["server_device_control"])
                    ]
            if path.endswith("/engines"):
                snapshot = {"engines": snapshot["engines"]}
            return JSONResponse(snapshot, headers={"Cache-Control": "no-store"})
        if request.method == "POST" and path == "/api/v1/session/acquire":
            if not self.worker.endpoint:
                return error("worker_unavailable", 503)
            if (request.headers.getlist("x-vcc-instance") != [self.worker.config.instance_id]
                    or request.headers.getlist("x-vcc-generation") != [str(self.worker.generation)]):
                return error("instance_mismatch", 409)
            return self.session.acquire(remote="lan" in request.scope)
        if request.method == "POST" and path == "/api/v1/session/release":
            if not self.session.owns(request.headers):
                return error("session_expired", 409)
            return self.session.release()
        if request.method == "POST" and path in (
            "/api/v1/worker/start", "/api/v1/worker/stop", "/api/v1/worker/restart"
        ):
            # Bind destructive controls to the observed instance. This is a
            # loopback stale-instance guard, not remote authentication.
            if request.headers.get("x-vcc-instance") != self.worker.config.instance_id:
                return error("instance_mismatch", 409)
            await self.worker.control(path.rsplit("/", 1)[1])
            return JSONResponse(self.snapshot(), status_code=202)
        return error("unsupported", 404)

    async def events(self, ws):
        await ws.accept()
        sequence = 0
        try:
            while True:
                sequence += 1
                async with asyncio.timeout(3):
                    await ws.send_json({"sequence": sequence, "time": time.time(),
                                        "status": self.snapshot()})
                await asyncio.sleep(.5)
        except (WebSocketDisconnect, TimeoutError, OSError):
            return

    async def proxy(self, request, send, endpoint, route=None):
        # Fixed destination, no environment proxy, redirects, cookie jar replay
        # or automatic retries. Stream large model uploads and responses.
        scope = request.scope
        raw = route or scope["raw_path"]
        if scope["query_string"]:
            raw += b"?" + scope["query_string"]
        headers = forward(scope["headers"])
        headers.extend((k.encode(), v.encode()) for k, v in endpoint.headers().items())
        headers.append((b"x-vcc-writer", str(self.session.writer_generation).encode()))
        if route is not None and "lan" in scope and not scope["lan"]["server_device_control"]:
            # Add this only after stripping all user-provided x-vcc-* headers.
            # The Worker must recheck ownership at the point of mutation.
            headers.append((b"x-vcc-client-only", b"1"))
        try:
            url = httpx.URL(f"http://127.0.0.1:{endpoint.port}").copy_with(raw_path=raw)
            if route is not None:
                headers.append((b"x-vcc-lease", self.session.lease_id.encode()))
            if route == MODEL_ROUTE:
                # forward() removes client-supplied x-vcc-* headers. Bind
                # staged files to this lease without disclosing its token.
                headers.append((b"x-vcc-control", b"models"))
            elif url.path.startswith("/_vcc/"):
                return await error("not_found", 404)(scope, request.receive, send)
        except (httpx.InvalidURL, UnicodeError):
            return await error("invalid_path", 400)(scope, request.receive, send)

        # Check the effective Worker path, including normalization by HTTPX.
        # Polling transports can deliver audio via GET as well as POST.
        path = url.path.rstrip("/")
        socket_io = path == "/socket.io" or path.startswith("/socket.io/")
        if route is None and (request.method not in ("GET", "HEAD", "OPTIONS") or socket_io or path == "/onnx"):
            audio_write = path in ("/test", "/reset_audio")
            # Unleased writes to session-only workers must not start a legacy
            # audio lease, even for malformed or rejected requests.
            if socket_io and "socket_io" not in self.worker.capabilities:
                return await error("not_found", 404)(scope, request.receive, send)
            if (audio_write or path == "/update_settings") and "legacy_http" not in self.worker.capabilities:
                return await error("session_required", 409)(scope, request.receive, send)
            if (self.session.token or (self.session.legacy_http and path != "/test")
                    or (not socket_io and (self.session.active or self.session.legacy_socket))):
                return await error("session_busy", 409)(scope, request.receive, send)
            with self.session.transfer(audio=socket_io or audio_write, frame=audio_write):
                return await self.forward_request(request, send, endpoint, url, headers)
        return await self.forward_request(request, send, endpoint, url, headers)

    async def forward_request(self, request, send, endpoint, url, headers):
        scope = request.scope
        session = self.session
        binding = session.binding
        try:
            content = request.stream() if (
                "content-length" in request.headers or "transfer-encoding" in request.headers
            ) else None
            upstream = httpx.Request(request.method, url, headers=headers, content=content)
            if url.path == MODEL_ROUTE.decode("ascii"):
                # Model conversion can take longer than inference. Retain
                # the normal connect timeout and the exclusive session.
                upstream.extensions["timeout"] = httpx.Timeout(300, connect=3).as_dict()
            response = await self.client.send(upstream, stream=True)
        except ClientDisconnect:
            return
        except (httpx.InvalidURL, UnicodeError):
            return await error("invalid_path", 400)(scope, request.receive, send)
        except httpx.TimeoutException:
            return await error("worker_timeout", 504)(scope, request.receive, send)
        except httpx.HTTPError:
            return await error("worker_transport", 502)(scope, request.receive, send)
        try:
            # A reset can happen between the response headers and the
            # final PCM bytes. Buffer only the bounded audio response.
            audio = None
            if url.path == "/test":
                audio = bytearray()
                try:
                    async for chunk in response.aiter_raw():
                        if len(audio) + len(chunk) > 655360:
                            return await error("invalid_audio_response", 502)(scope, request.receive, send)
                        audio.extend(chunk)
                except httpx.HTTPError:
                    return await error("worker_transport", 502)(scope, request.receive, send)
            if self.worker.endpoint is not endpoint:
                return await error("worker_changed", 503)(scope, request.receive, send)
            if url.path == "/test" and binding is not session.binding:
                return await error("stale_session", 409)(scope, request.receive, send)
            if (not session.token and response.status_code == 200
                    and url.path.rstrip("/") in ("/test", "/reset_audio")):
                session.legacy_http = True
            await send({"type": "http.response.start", "status": response.status_code,
                        "headers": forward(response.headers.raw)})
            if audio is not None:
                return await send({"type": "http.response.body", "body": bytes(audio)})
            async for chunk in response.aiter_raw():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await response.aclose()

    async def socket_io(self, ws, endpoint, session):
        writer = session.writer_generation
        query = ws.scope["query_string"].decode("ascii")
        url = f"ws://127.0.0.1:{endpoint.port}/socket.io/?{query}"

        async def to_worker():
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                payload = message.get("bytes") if message.get("bytes") is not None else message["text"]
                session.expire()
                if (session.token or session.frame_active or session.legacy_http or self.worker.endpoint is not endpoint
                        or writer != session.writer_generation
                        or session.legacy_socket not in (None, ws)):
                    return
                # Engine.IO keepalives don't confer the right to resume a
                # previous stream after another writer takes over.
                if isinstance(payload, str) and payload[:1] in ("2", "3"):
                    await remote.send(payload)
                    continue
                session.legacy_socket = ws
                with session.transfer(audio=True):
                    await remote.send(payload)

        async def to_client():
            async for message in remote:
                if isinstance(message, bytes):
                    await ws.send_bytes(message)
                else:
                    await ws.send_text(message)

        try:
            async with connect(
                url, origin=ws.headers.get("origin"),
                additional_headers={**endpoint.headers(), "x-vcc-writer": str(writer)},
                proxy=None, max_size=16777216, close_timeout=1,
            ) as remote:
                await ws.accept()
                tasks = [asyncio.create_task(to_worker()), asyncio.create_task(to_client())]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except (WebSocketException, OSError):
            code = 1011
        else:
            code = 1000
        if (ws.client_state != WebSocketState.DISCONNECTED
                and ws.application_state != WebSocketState.DISCONNECTED):
            try:
                await ws.close(code=code)
            except WebSocketDisconnect:
                pass
