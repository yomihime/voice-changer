"""IPC fixture launched from a test's private temporary plugin directory."""

import asyncio
import json
import os
import socket
import sys
import threading

import uvicorn
from starlette.responses import JSONResponse

config = json.loads(sys.stdin.buffer.readline())
pid = os.getpid()


async def app(scope, receive, send):
    if scope["path"] == "/simulate-exit":
        os._exit(23)
    headers = dict(scope["headers"])
    assert headers[b"x-vcc-token"] == config["token"].encode()
    assert headers[b"x-vcc-ipc"] == b"1"
    assert headers[b"x-vcc-request-id"]
    assert b"x-vcc-session" not in headers
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})
        while (await receive())["type"] != "websocket.disconnect":
            pass
        return
    if scope["path"] == "/slow-setting":
        await asyncio.sleep(.5)
    await JSONResponse({"ipc_version": 1, "pid": pid, "model": {"ready": False},
                        "server_device": {"state": "stopped", "active": False, "ownsAudio": False, "requested": False},
                        "path": scope["path"]})(scope, receive, send)


server = uvicorn.Server(uvicorn.Config(app, access_log=False, lifespan="off", log_level="warning"))


def stop_on_eof():
    sys.stdin.buffer.read(1)
    server.should_exit = True


threading.Thread(target=stop_on_eof, daemon=True).start()
with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    print(json.dumps({"pid": pid, "ipc_version": 1, "port": listener.getsockname()[1]}), flush=True)
    server.run(sockets=[listener])
