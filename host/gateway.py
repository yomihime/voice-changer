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
        self.deadline = 0
        self.active = 0
        self.library_active = False
        self.closing = False

    def expire(self):
        if not self.active and time.monotonic() >= self.deadline:
            self.token = None
            self.deadline = 0

    @property
    def busy(self):
        self.expire()
        return bool(self.active or self.deadline)

    def acquire(self):
        if self.busy:
            return error("session_busy", 409)
        self.token = secrets.token_hex(32)
        self.lease_id = secrets.token_hex(16)
        self.deadline = time.monotonic() + self.idle_seconds
        self.closing = False
        return JSONResponse({"token": self.token}, headers={"Cache-Control": "no-store"})

    def owns(self, headers):
        self.expire()
        return self.token is not None and not self.closing and headers.getlist("x-vcc-session") == [self.token]

    def release(self):
        self.closing = True
        self.deadline = 0
        self.expire()
        return JSONResponse({"released": True})

    @contextmanager
    def transfer(self, *, audio, library=False):
        self.active += 1
        if library:
            self.library_active = True
        try:
            yield
        finally:
            if library:
                self.library_active = False
            self.active -= 1
            if self.token and self.closing:
                self.expire()
            elif audio:
                self.deadline = time.monotonic() + self.idle_seconds


SESSION_WRITES = {
    "/api/v1/session/" + name: b"/" + name.encode()
    for name in ("reset_audio", "test", "update_settings")
}
MODEL_ROUTE = b"/_vcc/models"
SESSION_WRITES["/api/v1/session/models"] = MODEL_ROUTE


class Gateway:
    def __init__(self, supervisor, client):
        self.worker = supervisor
        self.client = client
        self.session = AudioSession(supervisor.endpoint)
        self.authorities = {f"{name}:{supervisor.config.port}" for name in ("localhost", "127.0.0.1")}
        self.origins = {f"{scheme}://{host}" for scheme in ("http", "https") for host in self.authorities}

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
        if self.session.endpoint is not endpoint:
            self.session = AudioSession(endpoint)
        session = self.session
        session.expire()
        if websocket:
            ws = WebSocket(scope, receive, send)
            if path == "/api/v1/events":
                return await self.events(ws)
            if path.rstrip("/") == "/socket.io" and endpoint:
                if session.token:
                    return await ws.close(code=1008)
                with session.transfer(audio=True):
                    return await self.socket_io(ws, endpoint)
            return await ws.close(code=1008)

        request = Request(scope, receive)
        if path in SESSION_WRITES and request.method == "POST":
            route = SESSION_WRITES[path]
            if not session.owns(headers):
                response = error("session_expired", 409)
            elif session.library_active or (route == MODEL_ROUTE and session.active):
                # Serialize library operations against every write, but let
                # reset_audio queue behind an in-flight frame at the Worker.
                response = error("session_busy", 409)
            else:
                # Never expose a token to the Worker. A dedicated route also
                # prevents writes to older Hosts after a same-port restart.
                with session.transfer(audio=True, library=route == MODEL_ROUTE):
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

    async def api(self, request):
        path = request.scope["path"]
        if request.method == "GET" and path in (
            "/api/v1/hello", "/api/v1/status", "/api/v1/engines"
        ):
            snapshot = self.worker.snapshot()
            snapshot["audio_session"] = {"version": 1, "busy": self.session.busy}
            if "lan" in request.scope:
                snapshot["lan"] = request.scope["lan"]
                snapshot["model_management"] = None
                for item in (snapshot, *snapshot["engines"]):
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
            return self.session.acquire()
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
            return JSONResponse(self.worker.snapshot(), status_code=202)
        return error("unsupported", 404)

    async def events(self, ws):
        await ws.accept()
        sequence = 0
        try:
            while True:
                sequence += 1
                async with asyncio.timeout(3):
                    await ws.send_json({"sequence": sequence, "time": time.time(),
                                        "status": self.worker.snapshot()})
                await asyncio.sleep(1)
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
        if route is not None and "lan" in scope and not scope["lan"]["server_device_control"]:
            # Add this only after stripping all user-provided x-vcc-* headers.
            # The Worker must recheck ownership at the point of mutation.
            headers.append((b"x-vcc-client-only", b"1"))
        try:
            url = httpx.URL(f"http://127.0.0.1:{endpoint.port}").copy_with(raw_path=raw)
            if route == MODEL_ROUTE:
                # forward() removes client-supplied x-vcc-* headers. Bind
                # staged files to this lease without disclosing its token.
                headers.extend([(b"x-vcc-control", b"models"),
                                (b"x-vcc-lease", self.session.lease_id.encode())])
            elif url.path.startswith("/_vcc/"):
                return await error("not_found", 404)(scope, request.receive, send)
        except (httpx.InvalidURL, UnicodeError):
            return await error("invalid_path", 400)(scope, request.receive, send)

        # Check the effective Worker path, including normalization by HTTPX.
        # Polling transports can deliver audio via GET as well as POST.
        path = url.path.rstrip("/")
        socket_io = path == "/socket.io" or path.startswith("/socket.io/")
        if route is None and (request.method not in ("GET", "HEAD", "OPTIONS") or socket_io or path == "/onnx"):
            if self.session.token:
                return await error("session_busy", 409)(scope, request.receive, send)
            with self.session.transfer(audio=socket_io or path in ("/test", "/reset_audio")):
                return await self.forward_request(request, send, endpoint, url, headers)
        return await self.forward_request(request, send, endpoint, url, headers)

    async def forward_request(self, request, send, endpoint, url, headers):
        scope = request.scope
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
            if self.worker.endpoint is not endpoint:
                return await error("worker_changed", 503)(scope, request.receive, send)
            await send({"type": "http.response.start", "status": response.status_code,
                        "headers": forward(response.headers.raw)})
            async for chunk in response.aiter_raw():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await response.aclose()

    async def socket_io(self, ws, endpoint):
        query = ws.scope["query_string"].decode("ascii")
        url = f"ws://127.0.0.1:{endpoint.port}/socket.io/?{query}"

        async def to_worker():
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                await remote.send(message.get("bytes") if message.get("bytes") is not None else message["text"])

        async def to_client():
            async for message in remote:
                if isinstance(message, bytes):
                    await ws.send_bytes(message)
                else:
                    await ws.send_text(message)

        try:
            async with connect(
                url, origin=ws.headers.get("origin"), additional_headers=endpoint.headers(),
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
