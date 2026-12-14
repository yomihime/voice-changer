import struct
from datetime import datetime
import numpy as np
import socketio
from voice_changer.VoiceChangerManager import VoiceChangerManager, AudioStreamBusyError

import asyncio


class MMVC_Namespace(socketio.AsyncNamespace):
    sid: int = 0

    async def emitTo(self, data):
        timestamp = 0
        audio1 = np.zeros(1).astype(np.int16)
        bin = struct.pack("<%sh" % len(audio1), *audio1)
        perf = data

        await self.emit("response", [timestamp, bin, perf], to=self.sid)

    def emit_coroutine(self, data):
        asyncio.run(self.emitTo(data))

    def __init__(self, namespace: str, voiceChangerManager: VoiceChangerManager):
        super().__init__(namespace)
        self.voiceChangerManager = voiceChangerManager
        self.writers = {}
        self.processing = False
        # self.voiceChangerManager.voiceChanger.emitTo = self.emit_coroutine
        self.voiceChangerManager.setEmitTo(self.emit_coroutine)

    @classmethod
    def get_instance(cls, voiceChangerManager: VoiceChangerManager):
        if not hasattr(cls, "_instance"):
            cls._instance = cls("/test", voiceChangerManager)
        return cls._instance

    def on_connect(self, sid, environ):
        self.sid = sid
        value = environ.get("HTTP_X_VCC_WRITER", "0")
        self.writers[sid] = int(value) if value.isascii() and value.isdecimal() and len(value) < 16 else 0
        print("[{}] connet sid : {}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), sid))
        pass

    async def on_request_message(self, sid, msg):
        self.sid = sid
        timestamp = int(msg[0])
        data = msg[1]
        if isinstance(data, str):
            print(type(data))
            print(data)
            await self.emit("response", [timestamp, 0], to=sid)
        else:
            if self.processing or sid not in self.writers:
                await self.emit('exception', ['AUDIO_STREAM_BUSY', 'A block is already in progress'], to=sid)
                return
            if not isinstance(data, bytes) or not 0 < len(data) <= 480000 or len(data) % 2:
                await self.emit('exception', ['INVALID_AUDIO', 'Expected mono Int16 PCM'], to=sid)
                return
            unpackedData = np.frombuffer(data, dtype="<i2").copy()
            self.processing = True
            try:
                res = await asyncio.to_thread(self.audio.socket_audio, sid, unpackedData, self.writers[sid])
            except AudioStreamBusyError:
                await self.emit('exception', ['AUDIO_STREAM_BUSY', 'Another source owns the audio stream'], to=sid)
                return
            except ValueError:
                await self.emit('exception', ['RESET_FAILED', 'Unable to start a fresh stream'], to=sid)
                return
            finally:
                self.processing = False
            audio1 = res[0]
            perf = res[1] if len(res) == 2 else [0, 0, 0]
            bin = struct.pack("<%sh" % len(audio1), *audio1)
            await self.emit("response", [timestamp, bin, perf], to=sid)

    def on_disconnect(self, sid):
        self.writers.pop(sid, None)
