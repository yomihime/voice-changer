"""Owner-only pairing channel for a launcher-managed Host.

No LAN bearer in status, argv, config, temporary files or the Host's output.
The local controller authenticates each exchange with a per-process key.
"""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
import secrets
import stat
import time
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from starlette.responses import Response

PATH = "/api/v1/lan/control"
ACTIONS = ("pair", "rotate", "disconnect")


def _path(data, instance):
    return data / "state" / f"control-{UUID(instance)}.bin"


def _wrap(key, encrypt):
    if os.name == "nt":
        from .lan import _dpapi
        return _dpapi(key, encrypt=encrypt)
    return key


@contextmanager
def owner(data, instance):
    path = _path(data, instance)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    protected = _wrap(key, True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as stream:
        stream.write(protected)
    try:
        yield Control(Fernet(key), instance)
    finally:
        path.unlink(missing_ok=True)


class Control:
    def __init__(self, box, instance):
        self.box, self.instance = box, instance
        self.used = {}

    async def handle(self, request, listener):
        if ("lan" in request.scope or "origin" in request.headers or request.url.query or
                request.headers.get("content-type") != "application/octet-stream" or
                "transfer-encoding" in request.headers):
            return Response(status_code=403)
        try:
            if not 1 <= int(request.headers.get("content-length", 0)) <= 1024:
                return Response(status_code=413)
            packet = await request.body()
            msg = json.loads(self.box.decrypt(packet, ttl=15))
            now = time.monotonic()
            self.used = {n: t for n, t in self.used.items() if t > now}
            nonce = msg["nonce"]
            if (msg["instance"] != self.instance or nonce in self.used or
                    msg["action"] not in ACTIONS or len(self.used) >= 256):
                return Response(status_code=409)
            self.used[nonce] = now + 90
        except (InvalidToken, ValueError, TypeError, KeyError):
            return Response(status_code=403)
        result = listener.manage(msg["action"])
        reply = self.box.encrypt(json.dumps(dict(nonce=nonce, result=result)).encode())
        return Response(reply, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


def command(data, action, port, instance):
    if action not in ACTIONS or not 1 <= port <= 65535:
        raise ValueError("Invalid LAN command")
    path = _path(data, instance)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 8192
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (os.name != "nt" and (info.st_mode & 0o077 or info.st_uid != os.getuid()))):
        raise ValueError("Unsafe LAN control file")
    box = Fernet(_wrap(path.read_bytes(), False))
    nonce = secrets.token_hex(16)
    body = box.encrypt(json.dumps(dict(nonce=nonce, instance=instance, action=action)).encode())
    conn = HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request("POST", PATH, body, {"Content-Type": "application/octet-stream"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError("LAN command rejected. Check the running instance.")
        result = json.loads(box.decrypt(response.read(2048), ttl=15))
        if result["nonce"] != nonce:
            raise RuntimeError("Stale LAN reply")
        return result["result"]
    finally:
        conn.close()
