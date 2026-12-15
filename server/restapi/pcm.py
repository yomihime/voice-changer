"""Private, authenticated Host IPC. No model code runs on the event loop."""

import asyncio
import struct
import time

from starlette.responses import JSONResponse
from starlette.websockets import WebSocket, WebSocketDisconnect


HEADER = struct.Struct("<4s32sIII4f")


def convert_block(audio, request, frame, received):
    if not isinstance(frame, bytes) or not HEADER.size < len(frame) <= HEADER.size + 480000:
        return 1009
    magic, epoch, revision, sequence, count, *stats = HEADER.unpack_from(frame)
    if magic != b"VCP1" or not sequence or not revision or count * 2 != len(frame) - HEADER.size:
        return 1002
    try:
        stream = epoch.decode("ascii")
    except UnicodeError:
        return 1002
    result = audio.convert(memoryview(frame)[HEADER.size:], stream, sequence, request, revision)
    if isinstance(result, JSONResponse):
        return 1008 if result.status_code < 500 else 1011
    pcm, started, finished = result
    processing = (finished - started) * 1000
    return HEADER.pack(magic, epoch, revision, sequence, len(pcm) // 2, processing,
                       (started - received) * 1000, 0, processing * 48 / count) + pcm


async def serve_audio(audio, scope, receive, send, *, executor=None):
    ws = WebSocket(scope, receive, send)
    await ws.accept()
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            args = audio, ws, message.get("bytes"), time.perf_counter()
            if executor is None:
                result = await asyncio.to_thread(convert_block, *args)
            else:
                result = await asyncio.get_running_loop().run_in_executor(executor, convert_block, *args)
            if isinstance(result, int):
                return await ws.close(code=result)
            await ws.send_bytes(result)
    except WebSocketDisconnect:
        return
