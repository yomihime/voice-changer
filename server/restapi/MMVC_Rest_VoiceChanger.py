import base64
import numpy as np
import logging
import threading
import time
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from restapi.device_guard import client_device_access
from voice_changer.VoiceChangerManager import VoiceChangerManager, AudioStreamBusyError
from pydantic import BaseModel, Field


class VoiceModel(BaseModel):
    timestamp: int
    buffer: str = Field(max_length=640000)
    stream_epoch: str | None = Field(default=None, max_length=64)
    sequence: int | None = Field(default=None, ge=0, le=9007199254740991)


class MMVC_Rest_VoiceChanger:
    def __init__(self, voiceChangerManager: VoiceChangerManager, *, register_routes=True):
        self.voiceChangerManager = voiceChangerManager
        self.router = None
        if register_routes:
            self.router = APIRouter()
            self.router.add_api_route("/test", self.test, methods=["POST"])
            self.router.add_api_route("/reset_audio", self.reset_audio, methods=["POST"])

        self.tlock = threading.Lock()
        self.stream_epoch = uuid4().hex
        self.last_sequence = -1
        self.lease = None
        self.revision = 0
        self.binary = False
        self.socket_owner = None
        self.legacy_until = 0
        self.writer_generation = 0
        self.shared_active = False
        self.epoch_required = False

    @staticmethod
    def error(status, code, reason):
        return JSONResponse(status_code=status, content={"error": {"code": code, "reason": reason}})

    def server_device_running(self):
        device = self.voiceChangerManager.serverDevice
        return (device.settings.serverAudioStated == 1 or bool(device._active_streams)
            or bool(getattr(device, '_device_owns_audio', False)))

    def _new_history(self):
        self.voiceChangerManager.reset_audio_stream(strict=True)
        self.stream_epoch = uuid4().hex
        self.last_sequence = -1
        self.lease = self.socket_owner = None
        self.epoch_required = False
        self.binary = False
        self.legacy_until = 0

    def socket_audio(self, sid, samples, writer_generation=0):
        # Engine.IO polling and websocket upgrades can overlap. The namespace
        # SID, unlike a transport connection, identifies the same writer.
        with self.tlock:
            if self.shared_active or self.server_device_running() or writer_generation < self.writer_generation:
                raise AudioStreamBusyError()
            self.writer_generation = writer_generation
            if self.socket_owner != sid:
                if time.monotonic() < self.legacy_until:
                    raise AudioStreamBusyError()
                self._new_history()
                self.socket_owner = sid
            try:
                return self.voiceChangerManager.changeVoice(samples)
            finally:
                self.legacy_until = time.monotonic() + 12

    def admit_writer(self, request):
        """Called under tlock, after parsing and any wait for the previous frame."""
        if self.shared_active:
            return False
        if request and request.headers.get("x-vcc-ipc") == "1":
            writer = int(request.headers.get("x-vcc-writer", "0"))
            if writer < self.writer_generation:
                return False
            self.writer_generation = writer
        return True

    def reset_audio(self, request: Request = None):
        with self.tlock, client_device_access(self.voiceChangerManager, request) as allowed:
            if not allowed or self.server_device_running():
                return self.error(409, 'busy', 'Server Device owns the audio stream')
            lease = request.headers.get("x-vcc-lease") if request else None
            if not self.admit_writer(request):
                return self.error(409, 'stale_session', 'Writer changed')
            binary = bool(lease and request.headers.get("x-vcc-transport") == "pcm-v1")
            if not lease and self.socket_owner and time.monotonic() < self.legacy_until:
                return self.error(409, 'busy', 'Socket.IO owns the audio stream')
            settings = getattr(getattr(self.voiceChangerManager, "voiceChanger", None), "settings", None)
            if binary and any(getattr(settings, k, 48000) != 48000 for k in ("inputSampleRate", "outputSampleRate")):
                return self.error(409, 'unsupported', 'PCM v1 requires 48 kHz input and output')
            try:
                self._new_history()
            except ValueError as error:
                return self.error(409, 'unsupported', str(error))
            except Exception:
                logging.getLogger(__name__).exception('Audio stream reset failed')
                return self.error(500, 'failed', 'Audio stream reset failed')
            self.lease = lease
            self.revision = self.revision % 0xffffffff + 1
            self.binary = binary
            if self.binary:
                return {"stream_epoch": self.stream_epoch, "config_revision": self.revision}
            if not lease:
                self.epoch_required = True
                self.legacy_until = time.monotonic() + 12
            return {"stream_epoch": self.stream_epoch}

    def test(self, voice: VoiceModel, request: Request = None):
        try:
            wav = base64.b64decode(voice.buffer, validate=True)
            if not wav or len(wav) % 2 or len(wav) > 480000:
                return self.error(400, 'invalid_audio', 'Expected bounded mono little-endian Int16 PCM')
        except (ValueError, TypeError):
            return self.error(400, 'invalid_audio', 'Invalid base64 audio')
        result = self.convert(wav, voice.stream_epoch, voice.sequence, request)
        if isinstance(result, JSONResponse):
            return result
        pcm, _, _ = result
        data = {"timestamp": voice.timestamp,
                "changedVoiceBase64": base64.b64encode(pcm).decode('ascii')}
        if voice.stream_epoch is not None:
            data.update(stream_epoch=voice.stream_epoch, sequence=voice.sequence)
        return JSONResponse(content=data)

    def convert(self, wav, epoch, sequence, request, revision=None):
        """Both transports share a single history, reset barrier and DSP path."""
        with self.tlock, client_device_access(self.voiceChangerManager, request) as allowed:
            started = time.perf_counter()
            if not self.admit_writer(request):
                return self.error(409, 'stale_session', 'Writer changed')
            if not allowed or self.server_device_running():
                return self.error(409, 'busy', 'Server Device owns the audio stream')
            lease = request.headers.get("x-vcc-lease") if request else None
            if not lease and self.socket_owner and time.monotonic() < self.legacy_until:
                return self.error(409, 'busy', 'Socket.IO owns the audio stream')
            if not lease and epoch is None and not self.lease and self.epoch_required and time.monotonic() < self.legacy_until:
                return self.error(409, 'busy', 'An epoch-bound client owns the audio stream')
            if not lease and epoch is None and (self.lease or self.socket_owner or self.epoch_required):
                # The Host only admits legacy writes once the managed lease
                # has ended. Old clients don't send a reset or epoch.
                try:
                    self._new_history()
                except Exception:
                    return self.error(409, 'reset_failed', 'Unable to start a fresh legacy stream')
            if (lease != self.lease or (lease and not epoch)
                    or self.binary != (revision is not None)
                    or (self.binary and revision != self.revision)):
                return self.error(409, 'stale_session', 'Reset the stream before sending audio')
            if epoch is not None:
                if epoch != self.stream_epoch or sequence is None or sequence <= self.last_sequence:
                    return self.error(409, 'stale_session', 'The audio epoch or sequence is stale')
                self.last_sequence = sequence
                self.epoch_required = True
            try:
                samples = np.frombuffer(wav, dtype='<i2').copy()
                changed_voice, _performance = self.voiceChangerManager.changeVoice(samples)
                if not lease:
                    self.legacy_until = time.monotonic() + 12
                changed_voice = np.asarray(changed_voice, dtype='<i2')
                if changed_voice.ndim != 1 or changed_voice.size <= 1:
                    return self.error(409, 'model_unavailable', 'The engine did not emit a valid audio block')
                if changed_voice.size > 240000:
                    return self.error(500, 'invalid_audio_response', 'The engine emitted an oversized audio block')
                return changed_voice.tobytes(), started, time.perf_counter()
            except AudioStreamBusyError:
                return self.error(409, 'busy', 'Server Device owns the audio stream')
            except Exception:
                logging.getLogger(__name__).exception('Audio conversion failed')
                return self.error(500, 'failed', 'Audio conversion failed')
