"""Host IPC v1 for the Hybrid Worker. HTTP and binary PCM share one history."""

import asyncio
import base64
import json
import secrets
import struct
import threading
import time
from urllib.parse import parse_qs
from uuid import uuid4

import numpy as np
from starlette.datastructures import Headers
from starlette.requests import Request, ClientDisconnect
from starlette.responses import JSONResponse, Response
from starlette.websockets import WebSocket, WebSocketDisconnect

if __package__:
    from .library import Library
else:
    from library import Library

HEADER = struct.Struct("<4s32sIII4f")
MAX_FRAMES = 9600


def error(code, status=409):
    return JSONResponse({"error": {"code": code}}, status_code=status)


class Transport:
    def __init__(self, runtime, token):
        self.runtime = runtime
        self.token = token.encode()
        self.lock = threading.RLock()
        self.library = Library(self)
        self.writer = 0
        self.lease = self.epoch = None
        self.revision = 0
        self.binary = False
        self.sequence = 0

    def change(self, headers, setting=None):
        with self.lock:
            writer = int(headers["x-vcc-writer"])
            lease = headers["x-vcc-lease"]
            if writer < self.writer or (writer == self.writer and lease != self.lease):
                return error("stale_session")
            # A failed edit also ends the stream. Never reuse history after an
            # attempted change, even if the client lost the HTTP response.
            self.writer, self.lease, self.epoch = writer, lease, None
            if setting is not None:
                try:
                    self.runtime.update(*setting)
                except (ValueError, KeyError, OSError, RecursionError):
                    return error("invalid_setting", 400)
                except Exception:
                    return error("model_update_failed")
                return JSONResponse(self.runtime.info)
            try:
                self.runtime.reset()
            except Exception:
                return error("reset_failed")
            self.epoch = uuid4().hex
            self.binary = headers.get("x-vcc-transport") == "pcm-v1"
            self.revision = self.revision % 0xffffffff + 1
            self.sequence = 1 if self.binary else 0
            result = {"stream_epoch": self.epoch}
            if self.binary:
                result["config_revision"] = self.revision
            return JSONResponse(result)

    def convert(self, headers, pcm, epoch, sequence, revision=None):
        with self.lock:
            started = time.perf_counter()
            if (not self.epoch or epoch != self.epoch or sequence != self.sequence
                    or headers.get("x-vcc-lease") != self.lease
                    or headers.get("x-vcc-writer") != str(self.writer)
                    or revision != (self.revision if self.binary else None)):
                return error("stale_session")
            if len(pcm) != self.runtime.frames * 2:
                return error("invalid_audio", 400)
            if self.runtime.engine is None:
                return error("model_unavailable")
            self.sequence += 1
            output = self.runtime.process(np.frombuffer(pcm, dtype="<i2").copy())
            return output, started, time.perf_counter()

    def packet(self, headers, frame, received):
        if not isinstance(frame, bytes) or not HEADER.size < len(frame) <= HEADER.size + 2 * MAX_FRAMES:
            return 1009
        magic, epoch, revision, sequence, count, *_ = HEADER.unpack_from(frame)
        if magic != b"VCP1" or not revision or not sequence or len(frame) != HEADER.size + 2 * count:
            return 1002
        try:
            stream = epoch.decode("ascii")
        except UnicodeError:
            return 1002
        result = self.convert(headers, memoryview(frame)[HEADER.size:], stream, sequence, revision)
        if isinstance(result, JSONResponse):
            return 1008
        output, started, finished = result
        elapsed = (finished - started) * 1000
        return HEADER.pack(magic, epoch, revision, sequence, count, elapsed,
                           (started - received) * 1000, 0, elapsed * 48 / count) + output

    async def websocket(self, ws):
        await ws.accept()
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                reply = await asyncio.to_thread(self.packet, ws.headers, message.get("bytes"), time.perf_counter())
                if isinstance(reply, int):
                    return await ws.close(code=reply)
                await ws.send_bytes(reply)
        except WebSocketDisconnect:
            return

    async def http(self, request):
        path, headers = request.scope["path"], request.headers
        if request.method == "GET" and path == "/_vcc/status":
            if headers.get("x-vcc-control") != "status":
                return Response(status_code=403)
            snapshot = self.runtime.status
            return JSONResponse({**snapshot, "metrics": {**snapshot["metrics"], "workerCpuSeconds": time.process_time()}})
        if request.method == "GET" and path == "/info":
            return JSONResponse(self.runtime.info, headers={"Cache-Control": "no-store"})
        if request.method == "GET" and path.startswith("/model_dir/"):
            content = await asyncio.to_thread(self.library.cover, path)
            if content:
                return Response(content, media_type="application/octet-stream",
                                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
            return Response(status_code=404)
        if request.method != "POST" or path not in ("/reset_audio", "/update_settings", "/test"):
            return Response(status_code=404)
        if not headers.get("x-vcc-lease") or not headers.get("x-vcc-writer", "").isdigit():
            return error("session_required")
        body = bytearray()
        limit = 2 * MAX_FRAMES * 4 // 3 + 4096 if path == "/test" else 1024
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                return error("body_too_large", 413)
            body.extend(chunk)
        if path == "/reset_audio":
            return await asyncio.to_thread(self.change, headers)
        if path == "/update_settings":
            try:
                form = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=2)
                setting = form["key"][0], form["val"][0]
            except (KeyError, ValueError):
                return error("invalid_setting", 400)
            return await asyncio.to_thread(self.change, headers, setting)
        try:
            data = json.loads(body)
            stamp, sequence, epoch = data["timestamp"], data["sequence"], data["stream_epoch"]
            if (type(stamp) is not int or type(sequence) is not int or not isinstance(epoch, str)
                    or not 0 <= sequence <= 9007199254740991):
                return error("invalid_audio", 400)
            pcm = base64.b64decode(data["buffer"], validate=True)
        except (KeyError, ValueError, TypeError, RecursionError):
            return error("invalid_audio", 400)
        result = await asyncio.to_thread(self.convert, headers, pcm, epoch, sequence)
        if isinstance(result, JSONResponse):
            return result
        return JSONResponse({"timestamp": stamp, "sequence": sequence, "stream_epoch": epoch,
                             "changedVoiceBase64": base64.b64encode(result[0]).decode("ascii")})

    async def __call__(self, scope, receive, send):
        headers = Headers(scope=scope)
        authorized = (headers.get("x-vcc-ipc") == "1"
                      and secrets.compare_digest(headers.get("x-vcc-token", "").encode(), self.token))
        if scope["type"] == "websocket":
            if (not authorized or scope["path"] != "/_vcc/audio" or headers.get("x-vcc-control") != "pcm-v1"
                    or not headers.get("x-vcc-lease")):
                return await send({"type": "websocket.close", "code": 1008})
            return await self.websocket(WebSocket(scope, receive, send))
        if not authorized:
            return await Response(status_code=403)(scope, receive, send)
        try:
            if scope["path"] == "/_vcc/models":
                if (scope["method"] != "POST" or headers.get("x-vcc-control") != "models"
                        or not headers.get("x-vcc-lease") or not headers.get("x-vcc-writer", "").isdigit()):
                    return await Response(status_code=403)(scope, receive, send)
                identity = int(headers["x-vcc-writer"]), headers["x-vcc-lease"]
                return await self.library.handle(scope, receive, send, identity)
            response = await self.http(Request(scope, receive))
            await response(scope, receive, send)
        except ClientDisconnect:
            return
