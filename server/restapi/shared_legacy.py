"""Local Legacy and Official CUDA lanes. Host-authenticated IPC only."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from dataclasses import replace
import json
import math
import os
import re
import threading
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse

from restapi.MMVC_Rest_Fileuploader import MMVC_Rest_Fileuploader
from restapi.MMVC_Rest_VoiceChanger import MMVC_Rest_VoiceChanger, VoiceModel
from restapi.pcm import serve_audio
from voice_changer.RVC.backend.shared import LaneRandom, SharedStages


def resource(backend):
    return backend.pipeline if backend.name == "legacy" else backend.engine


def ready_resource(backend, device, index_ratio):
    loaded = resource(backend)
    if not backend._ready or loaded is None or str(loaded.device) != device:
        return False
    if index_ratio:
        if getattr(loaded, "index", None) is None:
            return False
        if backend.name == "legacy" and getattr(loaded, "big_npy", None) is None:
            return False
    # A live change from a different pitch detector can leave RMVPE unloaded.
    # Never let each Official lane lazily load a separate model during inference.
    return (backend.name == "legacy" or not loaded.if_f0
            or getattr(loaded, "model_rmvpe", None) is not None)


def error(code, status=409):
    return JSONResponse({"error": {"code": code}}, status_code=status)


def identity(headers):
    fields = ("x-vcc-lane", "x-vcc-writer", "x-vcc-lease")
    if any(len(headers.getlist(field)) != 1 for field in fields):
        return None
    lane, writer, lease = (headers[field] for field in fields)
    if (lane not in ("0", "1", "2", "3", "4") or not re.fullmatch("[1-9][0-9]{0,18}", writer)
            or not re.fullmatch("[0-9a-f]{32}", lease)):
        return None
    return int(lane), int(writer), lease


class Lane(MMVC_Rest_VoiceChanger):
    """Reuse the existing reset/epoch checks and the full VoiceChangerV2 DSP path."""

    def __init__(self, parent, key, stages, execution):
        # Do not construct another singleton manager, device loop or model.
        from voice_changer.VoiceChangerV2 import VoiceChangerV2

        manager = copy(parent)
        manager.settings = replace(parent.settings, passThrough=False)
        voice = VoiceChangerV2(parent.params)
        voice.settings = replace(parent.voiceChanger.settings, recordIO=0, performance=[0] * 4)
        self.rng = LaneRandom(stages)
        voice.setModel(parent.voiceChanger.voiceChanger.fork_shared(self.rng, staged=execution == "threads"))
        manager.voiceChanger = voice
        manager.voiceChangerModel = voice.voiceChanger
        # SharedLegacy dispatches requests directly. Registering bound routes
        # per lease retains closed lanes, their locks and the shared stages.
        super().__init__(manager, register_routes=False)
        self.tlock = threading.RLock()
        self.key = key
        self.serial_legacy = execution == "serial" and voice.voiceChanger.backend.name == "legacy"
        self.catalog = MMVC_Rest_Fileuploader(manager, register_routes=False)

    def admit_writer(self, request):
        return self.key is not None and request is not None and identity(request.headers) == self.key

    def _new_history(self):
        super()._new_history()
        self.rng.reset()

    def convert(self, *args, **kwargs):
        # Keep the serial Legacy baseline. All other paths guard the RNG
        # at the relevant stage inside the same per-lane conversion lock.
        if self.serial_legacy:
            with self.tlock:
                # A retired job may still be queued after a new pool opens.
                # It must not swap the process RNG outside that pool's lock.
                if self.key is None:
                    return error("stale_session")
                with self.rng.decoding():
                    return super().convert(*args, **kwargs)
        return super().convert(*args, **kwargs)

    def update(self, request, body):
        try:
            form = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=2)
            key, raw = form["key"][0], form["val"][0]
            low, high = {"tran": (-48, 48), "indexRatio": (0, 1), "protect": (0, .5)}[key]
            value = int(raw) if key == "tran" else float(raw)
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError()
        except (KeyError, ValueError, OverflowError):
            return error("invalid_setting", 400)
        with self.tlock:
            if not self.admit_writer(request):
                return error("stale_session")
            model = self.voiceChangerManager.voiceChanger.voiceChanger
            if not model.backend.supports_setting(key):
                return error("invalid_setting", 400)
            needs_index = key == "protect" or key == "indexRatio" and value
            if needs_index and getattr(resource(model.backend), "index", None) is None:
                return error("index_unavailable", 400)
            self.stream_epoch = None
            if not model.update_settings(key, value):
                return error("invalid_setting", 400)
            return self.catalog.get_info()

    def retire(self):
        with self.tlock:
            self.key = self.lease = self.stream_epoch = None
            self.voiceChangerManager.voiceChanger.voiceChanger.backend.close()


class SharedLegacy:
    capacity = 5

    def __init__(self, manager, audio, status):
        self.manager = manager
        self.audio = audio
        self.status = status
        self.lanes = {}
        self.last = [0] * self.capacity
        self.execution = "threads" if os.getenv("VCC_SHARED_EXECUTION", "threads") == "threads" else "serial"
        workers = self.capacity if self.execution == "threads" else 1
        self.executor = ThreadPoolExecutor(workers, thread_name_prefix="rvc-inference")
        self.stages = None

    def describe(self, snapshot):
        staged = self.execution == "threads" and snapshot["model"]["backend"] == "legacy"
        snapshot.update(shared_execution=self.execution, shared_inference="staged" if staged else "serial")

    def available(self, snapshot):
        model = snapshot["model"]
        voice = self.manager.voiceChanger
        rvc = getattr(voice, "voiceChanger", None)
        slot = getattr(rvc, "slotInfo", None)
        return (model["ready"] is True and model["backend"] in ("legacy", "official")
                and str(model["device"]).startswith("cuda:") and not model["error"]
                and getattr(slot, "isONNX", True) is False and slot.voiceChangerType == "RVC"
                and type(slot.slotIndex) is int and 0 <= slot.slotIndex < 500
                and slot.slotIndex == self.manager.settings.modelSlotIndex == model["slot"]
                and self.manager.voiceChangerModel is rvc
                and rvc.settings.rvcBackend == rvc.backend.name == model["backend"]
                and f"cuda:{rvc.settings.gpu}" == model["device"]
                and ready_resource(rvc.backend, model["device"], rvc.settings.indexRatio)
                and rvc.settings.f0Detector == "rmvpe"
                and not self.manager.settings.passThrough and not voice.settings.recordIO
                and voice.settings.inputSampleRate == voice.settings.outputSampleRate == 48000
                and not self.audio.server_device_running())

    def snapshot(self, lane):
        snapshot = self.status(lane.voiceChangerManager)
        self.describe(snapshot)
        snapshot["model_management"] = None
        return snapshot

    def control(self, key, opening, slots):
        number, writer, lease = key
        with self.audio.tlock:
            lane = self.lanes.get(number)
            if not opening:
                # A close may overtake its timed-out open. Fence that writer
                # even if the stream never made it into the registry.
                self.last[number] = max(self.last[number], writer)
                if lane and lane.key == key:
                    lane.retire()
                    del self.lanes[number]
                if not self.lanes:
                    with self.manager._model_registration_lock:
                        self.audio.writer_generation = max(self.audio.writer_generation, *self.last)
                        self.manager._shared_active = self.audio.shared_active = False
                        if self.stages is not None:
                            # Closed lanes can outlive their lease in ASGI references.
                            self.stages.index_matrix = None
                        self.stages = None
                return JSONResponse({"closed": True})
            with self.manager._model_registration_lock:
                if slots and slots != [str(self.manager.settings.modelSlotIndex)]:
                    return error("shared_slot_unavailable")
                if lane and lane.key == key:
                    return JSONResponse({"status": self.snapshot(lane)})
                if (lane or writer <= max(self.audio.writer_generation, self.last[number])
                        or any(s.key[1] == writer or s.key[2] == lease for s in self.lanes.values())):
                    return error("stale_session")
                self.last[number] = writer
                if not self.available(self.status(self.manager)):
                    return error("shared_unavailable")
                try:
                    if not self.lanes:
                        self.stages = SharedStages(resource(self.manager.voiceChangerModel.backend).device)
                    lane = Lane(self.manager, key, self.stages, self.execution)
                    result = JSONResponse({"status": self.snapshot(lane)})
                except Exception:
                    return error("shared_model_unavailable")
                self.audio.stream_epoch = None
                # A tokenless /test returning after shared mode needs a clean
                # SOLA and pitch history even when no exclusive lease preceded it.
                self.audio.epoch_required = True
                self.audio.legacy_until = 0
                self.manager._shared_active = self.audio.shared_active = True
                self.lanes[number] = lane
                return result

    async def http(self, lane, request):
        path = request.scope["path"]
        if request.method == "GET":
            if path == "/_vcc/status" and request.headers.get("x-vcc-control") == "status":
                return JSONResponse(await asyncio.to_thread(self.snapshot, lane))
            if path == "/info":
                return await asyncio.to_thread(lane.catalog.get_info)
        if request.method != "POST" or path not in ("/test", "/reset_audio", "/update_settings"):
            return error("shared_read_only", 403)
        body = bytearray()
        limit = 645000 if path == "/test" else 1024
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                return error("body_too_large", 413)
            body.extend(chunk)
        if path == "/reset_audio":
            reply = await asyncio.to_thread(lane.reset_audio, request)
            return JSONResponse(reply) if isinstance(reply, dict) else reply
        if path == "/update_settings":
            return await asyncio.to_thread(lane.update, request, body)
        try:
            frame = VoiceModel(**json.loads(body))
        except (TypeError, ValueError, RecursionError):
            return error("invalid_audio", 400)
        return await asyncio.get_running_loop().run_in_executor(self.executor, lane.test, frame, request)

    async def __call__(self, scope, receive, send):
        headers = Headers(scope=scope)
        key = identity(headers)
        lane = self.lanes.get(key[0]) if key else None
        path = scope["path"]
        control = headers.get("x-vcc-control")
        if scope["type"] == "websocket":
            if path != "/_vcc/audio" or control != "pcm-v1" or not lane or lane.key != key:
                return await send({"type": "websocket.close", "code": 1008})
            return await serve_audio(lane, scope, receive, send, executor=self.executor)
        if path in ("/_vcc/session/open", "/_vcc/session/close"):
            if not key or control != "sessions" or scope["method"] != "POST":
                response = error("invalid_control", 403)
            else:
                response = await asyncio.to_thread(self.control, key, path.endswith("/open"),
                                                   headers.getlist("x-vcc-slot"))
        elif not lane or lane.key != key:
            response = error("stale_session")
        else:
            try:
                response = await self.http(lane, Request(scope, receive))
            except ClientDisconnect:
                return
        await response(scope, receive, send)
