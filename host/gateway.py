"""Loopback-only Host API and the VCC compatibility transport."""

import asyncio
import json
import re
import time

import httpx
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .pcm import Stream, relay
from .sessions import AudioSession, MODEL_TIMEOUT, SharedSessions, WEIGHT_PAIR, error, inference_load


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


SESSION_WRITES = {
    "/api/v1/session/" + name: b"/" + name.encode()
    for name in ("reset_audio", "test", "update_settings", "update_model_info")
}
MODEL_ROUTE = b"/_vcc/models"
COVER_ROUTE = re.compile(r"/api/v1/cover/(0|[1-9][0-9]?|[1-4][0-9]{2})")
MAX_COVER = 4 * 1024 * 1024
SESSION_WRITES["/api/v1/session/models"] = MODEL_ROUTE
SESSION_WRITES["/api/v1/session/live_profile"] = b"/_vcc/live_profile"


async def remote_info(response, device):
    """Do not forward local installation details from legacy Worker catalogs."""
    payload = bytearray()
    async for part in response.aiter_bytes():
        if len(payload) + len(part) > 4 * 1024 * 1024:
            raise ValueError("oversized remote catalog")
        payload.extend(part)
    info = json.loads(payload)
    if not isinstance(info, dict):
        raise ValueError("unexpected remote catalog")
    for key in ("voiceChangerParams", "python", "sampleModels"):
        info.pop(key, None)
    if not device:
        for key in ("serverAudioInputDevices", "serverAudioOutputDevices",
                    "serverInputDeviceId", "serverOutputDeviceId", "serverMonitorDeviceId"):
            info.pop(key, None)
    for slot in info.get("modelSlots") or ():
        if isinstance(slot, dict):
            for key in ("modelFile", "indexFile", "iconFile"):
                if isinstance(slot.get(key), str):
                    slot[key] = slot[key].replace("\\", "/").rsplit("/", 1)[-1]
    return JSONResponse(info, status_code=response.status_code, headers={"Cache-Control": "no-store"})


class Gateway:
    def __init__(self, supervisor, client):
        self.worker = supervisor
        self.client = client
        self.session = AudioSession(supervisor.endpoint)
        self.shared = SharedSessions(supervisor, client, self.session)
        self.lan = self.lan_control = None
        self.authorities = {f"{name}:{supervisor.config.port}" for name in ("localhost", "127.0.0.1")}
        if supervisor.config.port == 80:
            self.authorities.update(("localhost", "127.0.0.1"))
        self.origins = {f"{scheme}://{host}" for scheme in ("http", "https") for host in self.authorities}

    @property
    def hybrid(self):
        return bool(self.worker.manifest and self.worker.manifest["engine_id"] == "rvc-hybrid")

    def current_session(self):
        if self.session.endpoint is not self.worker.endpoint:
            self.session = AudioSession(self.worker.endpoint)
            self.shared = SharedSessions(self.worker, self.client, self.session,
                                         limit=self.shared.limit, lan_enabled=self.shared.lan_enabled)
        self.session.expire()
        return self.session

    async def reap_idle(self):
        while True:
            await asyncio.sleep(1)
            await self.shared.sweep()

    def snapshot(self, *, local=True, owner=None, admin=True):
        snapshot = self.worker.snapshot()
        session = owner or self.current_session()
        device = snapshot.get("server_device") or {}
        owns_audio = any(device.get(k) for k in ("requested", "active", "ownsAudio"))
        state = {"version": 1, "busy": session.busy or owns_audio or bool(self.shared.lanes)}
        state.update(self.shared.describe(snapshot, local=local, admin=admin))
        if self.hybrid and snapshot["worker"]["telemetry_fresh"]:
            load = inference_load(self.worker.telemetry)
            if load is not None:
                state["load"] = load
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
        remote = "lan" in scope
        if "x-vcc-session" in headers and (not remote or self.hybrid):
            owner = self.shared.owner(headers)
            if owner is not None and owner.remote == remote:
                session = owner
            elif not session.owns(headers) or (session.remote != remote and self.hybrid):
                # Never downgrade a revoked lease to a tokenless legacy write.
                if websocket:
                    return await send({"type": "websocket.close", "code": 1008})
                return await error("session_expired", 409)(scope, receive, send)
        if websocket:
            ws = WebSocket(scope, receive, send)
            if path == "/api/v1/events":
                return await self.events(ws, admin="x-vcc-session" not in headers)
            if path == "/api/v1/audio":
                return await relay(ws, session, self.worker)
            if path.rstrip("/") == "/socket.io" and endpoint:
                if "socket_io" not in self.worker.capabilities:
                    return await ws.close(code=1008)
                if self.shared.lanes or session.token or session.legacy_socket or session.frame_active or session.legacy_http:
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
            elif route == b"/_vcc/live_profile" and (remote or not self.hybrid):
                response = error("unsupported_profile", 403)
            elif session.lane is not None and route in (MODEL_ROUTE, b"/update_model_info"):
                response = error("shared_read_only", 409)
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
                    return await self.proxy(request, send, endpoint, route, session=session)
        elif path.startswith("/api/v1/"):
            response = await self.api(request, session)
        elif path.startswith("/_vcc/"):
            response = error("not_found", 404)
        elif not endpoint:
            response = error("worker_unavailable", 503)
        elif session.lane is not None and request.method == "GET" and path == "/info":
            return await self.proxy(request, send, endpoint, b"/info", session=session)
        else:
            return await self.proxy(request, send, endpoint)
        await response(scope, receive, send)

    async def reset_binary(self, request, send, session):
        endpoint = session.endpoint
        headers = {**endpoint.headers(), "x-vcc-transport": "pcm-v1", **session.ipc_headers()}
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

    async def api(self, request, session):
        path = request.scope["path"]
        if request.method == "POST" and path == "/api/v1/hybrid/predict":
            # Advisory, loopback only. Never open or renew an audio lease.
            endpoint = self.worker.endpoint
            headers = request.headers
            if ("lan" in request.scope or "x-vcc-session" in headers or not self.hybrid or not endpoint):
                return error("prediction_unavailable", 403)
            if (headers.getlist("x-vcc-instance") != [self.worker.config.instance_id]
                    or headers.getlist("x-vcc-generation") != [str(self.worker.generation)]):
                return error("instance_mismatch", 409)
            hints = headers.getlist("x-vcc-preset")
            # Only bounded single-card hints. Worker checks exact preset and policy.
            route = (r"(?:cuda-all(?:-[edfg])?|mix-g(?P<card>[0-9]|1[0-5])[ae]-"
                     r"g(?P=card)[afg]-g(?P=card)[ad](?:-q[aedfg])?)")
            if len(hints) != 1 or not re.fullmatch(
                    r"[0-9]{1,3}:[a-f0-9]{32}:" + route + r":[0-9]{1,3}:[0-9]{1,6}:[0-9]{1,5}"
                    + r"(?:@" + WEIGHT_PAIR.pattern + r")?", hints[0]):
                return error("invalid_setting", 400)
            if session.busy or self.shared.lanes:
                return error("session_busy", 409)
            try:
                result = await self.client.send(httpx.Request(
                    "POST", f"http://127.0.0.1:{endpoint.port}/_vcc/predict",
                    headers={**endpoint.headers(), "x-vcc-control": "predict", "x-vcc-preset": hints[0],
                             "x-vcc-writer": str(session.writer_generation)}))
            except httpx.HTTPError:
                return error("worker_transport", 502)
            return JSONResponse({"accepted": result.status_code == 202 and self.worker.endpoint is endpoint})
        if request.method == "GET" and path.startswith("/api/v1/cover/"):
            match = COVER_ROUTE.fullmatch(path)
            if (not self.hybrid or not match or request.scope["query_string"]
                    or request.scope["raw_path"] != path.encode("ascii")):
                return error("not_found", 404)
            return await self.cover(request, session, match[1])
        # Host controls are separate from audio leases. A shared client (or
        # a stale session) must never send a stop/restart to the whole pool.
        if (request.method == "POST" and "x-vcc-session" in request.headers
                and (path.startswith("/api/v1/worker/") or path == "/api/v1/lan/control"
                     or path.startswith("/api/v1/shared/"))):
            return error("host_control_required", 403)
        if request.method == "POST" and path.startswith("/api/v1/shared/"):
            if "lan" in request.scope:
                return error("host_control_required", 403)
            if request.headers.getlist("x-vcc-instance") != [self.worker.config.instance_id]:
                return error("instance_mismatch", 409)
            if not self.shared.pool(self.worker.snapshot()):
                return error("shared_unavailable", 409)
            config = re.fullmatch(r"/api/v1/shared/config/([1-5])/([01])", path)
            limit = re.fullmatch(r"/api/v1/shared/limit/([1-5])", path)
            lan = re.fullmatch(r"/api/v1/shared/lan/([01])", path)
            stop = re.fullmatch(r"/api/v1/shared/stop/([a-f0-9]{32})", path)
            if config:
                failure = await self.shared.configure(int(config[1]), config[2] == "1")
            elif limit:
                failure = await self.shared.configure(int(limit[1]), self.shared.lan_enabled)
            elif lan:
                failure = await self.shared.configure(self.shared.limit, lan[1] == "1")
            elif stop:
                failure = await self.shared.stop(stop[1])
            else:
                return error("invalid_control", 400)
            return failure or JSONResponse(self.snapshot(), status_code=202, headers={"Cache-Control": "no-store"})
        if request.method == "POST" and path == "/api/v1/lan/control" and self.lan_control and self.lan:
            return await self.lan_control.handle(request, self.lan)
        if request.method == "GET" and path in (
            "/api/v1/hello", "/api/v1/status", "/api/v1/engines"
        ):
            snapshot = self.snapshot(local="lan" not in request.scope, owner=session,
                                     admin="x-vcc-session" not in request.headers)
            if "lan" in request.scope:
                snapshot["lan"] = request.scope["lan"]
                snapshot["model_management"] = None
                for item in (snapshot, *snapshot["engines"]):
                    item.pop("declared_capabilities", None)
                    item["capabilities"] = [
                        name for name in item["capabilities"]
                        if name == "client_device" or (name == "server_device" and snapshot["lan"]["server_device_control"])
                    ]
            if session.lane is not None and not path.endswith("/engines"):
                return await self.shared.status(session, snapshot)
            if path.endswith("/engines"):
                snapshot = {"engines": snapshot["engines"]}
            return JSONResponse(snapshot, headers={"Cache-Control": "no-store"})
        if request.method == "POST" and path == "/api/v1/session/acquire":
            if not self.worker.endpoint:
                return error("worker_unavailable", 503)
            if (request.headers.getlist("x-vcc-instance") != [self.worker.config.instance_id]
                    or request.headers.getlist("x-vcc-generation") != [str(self.worker.generation)]):
                return error("instance_mismatch", 409)
            profiles = request.headers.getlist("x-vcc-profile")
            runtimes = request.headers.getlist("x-vcc-runtime")
            weights = request.headers.getlist("x-vcc-weights")
            if "x-vcc-mode" in request.headers or "x-vcc-slot" in request.headers or profiles or runtimes or weights:
                if request.headers.getlist("x-vcc-mode") != ["shared-v1"]:
                    return error("unsupported_session_mode", 400)
                if len(profiles) > 1 or len(runtimes) > 1 or len(weights) > 1:
                    return error("shared_profile", 409)
                slots = request.headers.getlist("x-vcc-slot")
                if slots and (len(slots) != 1 or not 1 <= len(slots[0]) <= 3 or not slots[0].isascii()
                              or not slots[0].isdecimal() or int(slots[0]) >= 500 or str(int(slots[0])) != slots[0]):
                    return error("invalid_slot", 400)
                return await self.shared.acquire(int(slots[0]) if slots else None, remote="lan" in request.scope,
                                                 profile=profiles[0] if profiles else None,
                                                 runtime=runtimes[0] if runtimes else None,
                                                 weights=weights[0] if weights else None)
            if self.shared.lanes:
                return error("session_busy", 409)
            return self.session.acquire(remote="lan" in request.scope)
        if request.method == "POST" and path == "/api/v1/session/release":
            if not session.owns(request.headers):
                return error("session_expired", 409)
            response = session.release()
            if session.lane is not None:
                await self.shared.retire(session)
            return response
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

    async def cover(self, request, session, slot):
        # Resolve the slot in the Worker. Neither a file name nor a client
        # header is part of this private request, even for a paired preview.
        endpoint = session.endpoint
        if not endpoint:
            return error("worker_unavailable", 503)
        headers = {**endpoint.headers(), "x-vcc-control": "cover"}
        try:
            url = f"http://127.0.0.1:{endpoint.port}/_vcc/cover/{slot}"
            async with self.client.stream("GET", url, headers=headers, timeout=5) as reply:
                if reply.status_code != 200:
                    return error("not_found", 404)
                content = bytearray()
                async for chunk in reply.aiter_bytes():
                    if len(content) + len(chunk) > MAX_COVER:
                        return error("invalid_cover", 502)
                    content.extend(chunk)
        except httpx.HTTPError:
            return error("worker_transport", 502)
        if self.worker.endpoint is not endpoint:
            return error("worker_changed", 409)
        if "lan" in request.scope and not request.scope["paired"]():
            return error("unauthorized", 401)
        if "x-vcc-session" in request.headers and not session.owns(request.headers):
            return error("session_expired", 409)
        if not content:
            return error("not_found", 404)
        return Response(bytes(content), media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    async def events(self, ws, *, admin):
        await ws.accept()
        sequence = 0
        try:
            while True:
                sequence += 1
                async with asyncio.timeout(3):
                    await ws.send_json({"sequence": sequence, "time": time.time(),
                                        "status": self.snapshot(admin=admin)})
                await asyncio.sleep(.5)
        except (WebSocketDisconnect, TimeoutError, OSError):
            return

    async def proxy(self, request, send, endpoint, route=None, *, session=None):
        # Fixed destination, no environment proxy, redirects, cookie jar replay
        # or automatic retries. Stream large model uploads and responses.
        scope = request.scope
        raw = route or scope["raw_path"]
        if scope["query_string"]:
            raw += b"?" + scope["query_string"]
        headers = forward(scope["headers"])
        headers.extend((k.encode(), v.encode()) for k, v in endpoint.headers().items())
        session = session or self.session
        headers.append((b"x-vcc-writer", str(session.writer_generation).encode()))
        if route is not None and "lan" in scope and not scope["lan"]["server_device_control"]:
            # Add this only after stripping all user-provided x-vcc-* headers.
            # The Worker must recheck ownership at the point of mutation.
            headers.append((b"x-vcc-client-only", b"1"))
        try:
            url = httpx.URL(f"http://127.0.0.1:{endpoint.port}").copy_with(raw_path=raw)
            if route is not None:
                headers.append((b"x-vcc-lease", session.lease_id.encode()))
                if session.lane is not None:
                    headers.append((b"x-vcc-lane", str(session.lane).encode()))
            if route == MODEL_ROUTE:
                # forward() removes client-supplied x-vcc-* headers. Bind
                # staged files to this lease without disclosing its token.
                headers.append((b"x-vcc-control", b"models"))
            elif route == b"/_vcc/live_profile":
                headers.append((b"x-vcc-control", b"live-profile"))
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
            if (self.shared.lanes or self.session.token or (self.session.legacy_http and path != "/test")
                    or (not socket_io and (self.session.active or self.session.legacy_socket))):
                return await error("session_busy", 409)(scope, request.receive, send)
            with self.session.transfer(audio=socket_io or audio_write, frame=audio_write):
                return await self.forward_request(request, send, endpoint, url, headers, session)
        return await self.forward_request(request, send, endpoint, url, headers, session)

    async def forward_request(self, request, send, endpoint, url, headers, session):
        scope = request.scope
        binding = session.binding
        try:
            content = request.stream() if (
                "content-length" in request.headers or "transfer-encoding" in request.headers
            ) else None
            upstream = httpx.Request(request.method, url, headers=headers, content=content)
            if url.path == MODEL_ROUTE.decode("ascii") or (url.path == "/update_settings" and self.hybrid):
                # Model conversion and loading a profile can take longer than inference.
                upstream.extensions["timeout"] = MODEL_TIMEOUT.as_dict()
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
            if (url.path == "/update_settings" and response.is_success and self.hybrid
                    and session is self.session and endpoint is self.worker.endpoint):
                self.worker.refresh_status.set()
            remote_catalog = None
            if "lan" in scope and url.path in ("/info", "/update_settings"):
                try:
                    remote_catalog = await remote_info(response, scope["lan"]["server_device_control"])
                except (ValueError, TypeError, RecursionError, httpx.HTTPError):
                    return await error("invalid_catalog_response", 502)(scope, request.receive, send)
            # Hold audio until the binding check and live acknowledgements
            # until the exclusive model status has caught up with the Worker.
            live = (url.path == "/_vcc/live_profile" and response.is_success
                    and session is self.session and self.hybrid)
            buffered = None
            if url.path == "/test" or live:
                buffered = bytearray()
                limit = 4096 if live else 655360
                try:
                    async for chunk in response.aiter_raw():
                        if len(buffered) + len(chunk) > limit:
                            raise ValueError("oversized response")
                        buffered.extend(chunk)
                    if live and self.worker.endpoint is endpoint:
                        ack = json.loads(buffered)
                        if not isinstance(ack, dict):
                            raise ValueError("invalid acknowledgement")
                        if ack.get("state") == "ok":
                            await self.worker.refresh_after_commit(ack.get("slot"))
                except (ValueError, RecursionError):
                    kind = "invalid_profile_response" if live else "invalid_audio_response"
                    return await error(kind, 502)(scope, request.receive, send)
                except httpx.HTTPError:
                    return await error("worker_transport", 502)(scope, request.receive, send)
            if self.worker.endpoint is not endpoint:
                return await error("worker_changed", 503)(scope, request.receive, send)
            if session.lane is not None:
                session.expire()
                if not session.token or session.closing:
                    return await error("session_expired", 409)(scope, request.receive, send)
            if "lan" in scope and not scope["paired"]():
                return await error("unauthorized", 401)(scope, request.receive, send)
            if remote_catalog is not None:
                return await remote_catalog(scope, request.receive, send)
            if url.path == "/test" and binding is not session.binding:
                return await error("stale_session", 409)(scope, request.receive, send)
            if (not session.token and response.status_code == 200
                    and url.path.rstrip("/") in ("/test", "/reset_audio")):
                session.legacy_http = True
            await send({"type": "http.response.start", "status": response.status_code,
                        "headers": forward(response.headers.raw)})
            if buffered is not None:
                return await send({"type": "http.response.body", "body": bytes(buffered)})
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
