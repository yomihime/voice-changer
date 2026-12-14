"""One bounded binary stream per lease. Audio and observers never share a queue."""

import asyncio
from collections import deque
import json
import math
import re
import secrets
import struct
import time

from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException


HEADER = struct.Struct("<4s32sIII4f")
MAX_PACKET = HEADER.size + 480000


class Stream:
    def __init__(self, epoch, revision):
        if (not isinstance(epoch, str) or not re.fullmatch("[a-f0-9]{32}", epoch)
                or type(revision) is not int or not 0 < revision <= 0xffffffff):
            raise ValueError("Invalid Worker reset response")
        self.epoch = epoch
        self.revision = revision
        self.bound = False
        self.blocks = 0
        self.last_frames = 0
        self.processing = deque(maxlen=30)
        self.roundtrips = deque(maxlen=30)
        self.metrics = {}
        self.updated = 0

    def authenticate(self, hello, token):
        if (self.bound or not token or not isinstance(hello, dict)
                or not isinstance(hello.get("token"), str)
                or not secrets.compare_digest(hello["token"].encode(), token.encode())
                or hello.get("stream_epoch") != self.epoch
                or type(hello.get("config_revision")) is not int
                or hello["config_revision"] != self.revision):
            return False
        self.bound = True
        return True

    def valid(self, packet):
        if not isinstance(packet, bytes) or not HEADER.size < len(packet) <= MAX_PACKET:
            return False
        magic, epoch, rev, seq, count, *stats = HEADER.unpack_from(packet)
        return (magic == b"VCP1" and epoch == self.epoch.encode() and rev == self.revision
                and seq == self.blocks + 1 and len(packet) == HEADER.size + count * 2
                and all(math.isfinite(value) for value in stats))

    def complete(self, packet, reply, host_queue_ms):
        if not self.valid(reply):
            raise ValueError("Invalid Worker frame")
        _, _, _, _, count, rtt, main, monitor, drops = HEADER.unpack_from(packet)
        _, _, _, _, emitted, processing, queue, _, _ = HEADER.unpack_from(reply)
        if self.last_frames and 0 <= rtt <= 120000:
            self.processing.append((self.last_processing, self.last_frames))
            self.roundtrips.append((rtt, self.last_frames))
        self.last_processing = processing
        self.last_frames = count
        self.blocks += 1

        def ratio(samples):
            if samples:
                return sum(ms for ms, _ in samples) * 48 / sum(frames for _, frames in samples)

        self.updated = time.monotonic()
        self.metrics = {
            "blocks": self.blocks, "server_processing_ms": processing,
            "worker_queue_ms": queue, "host_queue_ms": host_queue_ms,
            "server_rtf": ratio(self.processing) if self.processing else processing * 48 / count,
            "link_rtf": ratio(self.roundtrips),
            "audio_roundtrip_ms": rtt if 0 <= rtt <= 120000 and self.blocks > 1 else None,
            "playback_queue_ms": main if 0 <= main <= 120000 else None,
            "monitor_queue_ms": monitor if 0 <= monitor <= 120000 else None,
            "input_dropped": int(drops) if 0 <= drops <= 2**32 else None,
        }
        # Request telemetry refers to the previous completed block. The
        # response identifies the current block and the actual emitted length.
        return packet[:44] + struct.pack("<I4f", emitted, processing, queue,
                                        host_queue_ms, processing * 48 / count) + reply[HEADER.size:]


async def relay(ws, session, worker):
    endpoint = session.endpoint
    stream = session.stream

    def current():
        session.expire()
        return (session.stream is stream and worker.endpoint is endpoint
                and session.token is not None and not session.closing)

    if not endpoint or not stream or ws.scope["query_string"]:
        return await ws.close(code=1008)
    await ws.accept()
    code = 1008
    try:
        async with asyncio.timeout(4):
            hello = (await ws.receive()).get("text")
            if not hello or len(hello) > 512 or not current():
                return
            if not stream.authenticate(json.loads(hello), session.token):
                return
        headers = {**endpoint.headers(), "x-vcc-control": "pcm-v1", "x-vcc-lease": session.lease_id,
                   "x-vcc-writer": str(session.writer_generation)}
        async with connect(
            f"ws://127.0.0.1:{endpoint.port}/_vcc/audio", additional_headers=headers,
            proxy=None, compression=None, max_size=MAX_PACKET, max_queue=1,
            open_timeout=3, close_timeout=1,
        ) as remote:
            if not current():
                return
            await ws.send_json({"ready": True})
            while current():
                async with asyncio.timeout(session.idle_seconds):
                    event = await ws.receive()
                received = time.perf_counter()
                if event["type"] == "websocket.disconnect":
                    return
                packet = event.get("bytes")
                if (not current() or session.library_active or session.changing
                        or session.frame_active or not stream.valid(packet)):
                    return
                # The socket itself does not reserve a perpetual lease.
                # Only a frame in progress delays expiry or transfer of ownership.
                with session.transfer(audio=True, frame=True):
                    delay = (time.perf_counter() - received) * 1000
                    async with asyncio.timeout(60 if not stream.blocks else 10):
                        await remote.send(packet)
                        reply = await remote.recv()
                    if not current():
                        return
                    result = stream.complete(packet, reply, delay)
                    async with asyncio.timeout(3):
                        await ws.send_bytes(result)
    except (ValueError, RecursionError):
        code = 1002
    except ConnectionClosed as exc:
        code = exc.rcvd.code if exc.rcvd and exc.rcvd.code in (1002, 1008, 1009) else 1011
    except (WebSocketException, OSError, TimeoutError):
        code = 1011
    except WebSocketDisconnect:
        return
    finally:
        try:
            await ws.close(code=code)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
