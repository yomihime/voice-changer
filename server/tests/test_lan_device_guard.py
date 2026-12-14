"""Exercise the actual Worker REST routes with a synthetic device and PCM."""

import asyncio
import base64
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from fastapi import FastAPI
import httpx

from restapi.MMVC_Rest_Fileuploader import MMVC_Rest_Fileuploader
from restapi.MMVC_Rest_VoiceChanger import MMVC_Rest_VoiceChanger
from vcc_worker import status


CLIENT = {"x-vcc-client-only": "1"}
PCM = base64.b64encode(bytes(range(128))).decode("ascii")


class DeviceGuardTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.device = SimpleNamespace(settings=SimpleNamespace(serverAudioStated=0),
                                      _device_state="stopped", _device_owns_audio=False, _active_streams=())
        self.manager = SimpleNamespace(
            serverDevice=self.device, _model_registration_lock=threading.RLock(),
            update_settings=Mock(return_value={"status": "OK"}), reset_audio_stream=Mock(),
            changeVoice=Mock(side_effect=lambda samples: (samples, [])))
        app = FastAPI()
        self.audio = audio = MMVC_Rest_VoiceChanger(self.manager)
        app.include_router(MMVC_Rest_Fileuploader(self.manager, audio).router)
        app.include_router(audio.router)
        self.http = httpx.AsyncClient(base_url="http://worker", transport=httpx.ASGITransport(app=app))
        self.addAsyncCleanup(self.http.aclose)

    async def test_legacy_writes_after_switch(self):
        epoch = (await self.http.post("/reset_audio")).json()["stream_epoch"]
        frame = {"timestamp": 1, "buffer": PCM, "stream_epoch": epoch, "sequence": 0}
        self.assertEqual((await self.http.post("/test", json=frame)).status_code, 200)
        change = {"key": "modelSlotIndex", "val": "2"}
        self.assertEqual((await self.http.post("/update_settings", data=change)).status_code, 200)
        frame["sequence"] += 1
        self.assertEqual((await self.http.post("/test", json=frame)).status_code, 409)
        current = {"x-vcc-ipc": "1", "x-vcc-writer": "2", "x-vcc-lease": "owner"}
        old = {"x-vcc-ipc": "1", "x-vcc-writer": "1"}
        frame["stream_epoch"] = (await self.http.post("/reset_audio", headers=current)).json()["stream_epoch"]
        self.assertEqual((await self.http.post("/test", json=frame, headers=current)).status_code, 200)
        late = await self.http.post("/test", json={"timestamp": 1, "buffer": PCM}, headers=old)
        self.assertEqual(late.status_code, 409)
        self.assertEqual((await self.http.post("/update_settings", data=change, headers=old)).status_code, 409)
        self.manager.update_settings.assert_called_once()
        frame["sequence"] += 1
        self.assertEqual((await self.http.post("/test", json=frame, headers=current)).status_code, 200)

    async def test_server_device_blocks_legacy_model_writes(self):
        self.device._device_owns_audio = True
        for path, form in (("/load_model", {"slot": "1", "isHalf": "0", "params": "{}"}),
                           ("/update_model_info", {"newData": "{}"}),
                           ("/upload_model_assets", {"params": "{}"}),
                           ("/merge_model", {"request": "{}"}), ("/update_model_default", {})):
            self.assertEqual((await self.http.post(path, data=form)).status_code, 409, path)

    async def test_recheck_after_admission(self):
        async def denied():
            for key in ("modelSlotIndex", "tran", "serverReadChunkSize"):
                result = await self.http.post("/update_settings", data={"key": key, "val": "10"}, headers=CLIENT)
                self.assertEqual(result.status_code, 409)
            self.assertEqual((await self.http.post("/reset_audio", headers=CLIENT)).status_code, 409)
            result = await self.http.post("/test", json={"timestamp": 1, "buffer": PCM}, headers=CLIENT)
            self.assertEqual(result.status_code, 409)

        # The Host's previously idle snapshot cannot override current state.
        self.device.settings.serverAudioStated = 1
        await denied()
        self.device.settings.serverAudioStated = 0
        for state in ("starting", "active", "stopping", "error", None):
            self.device._device_state = state
            await denied()
        self.device._device_state = "stopped"
        self.device._device_owns_audio = True
        await denied()
        self.device._device_owns_audio = False
        self.device._active_streams = (object(),)
        await denied()
        self.manager.update_settings.assert_not_called()
        self.manager.changeVoice.assert_not_called()
        self.manager.reset_audio_stream.assert_not_called()

    async def test_normal_pcm_and_unrestricted_stop(self):
        result = await self.http.post("/update_settings", data={"key": "tran", "val": "3"}, headers=CLIENT)
        self.assertEqual(result.status_code, 200)
        epoch = (await self.http.post("/reset_audio", headers=CLIENT)).json()["stream_epoch"]
        result = await self.http.post("/test", headers=CLIENT, json={
            "timestamp": 1, "stream_epoch": epoch, "sequence": 0, "buffer": PCM})
        self.assertEqual(result.json()["changedVoiceBase64"], PCM)
        self.device.settings.serverAudioStated = 1
        for headers in ({}, {"x-vcc-lease": "another"}):
            for key in ("passThrough", "modelSlotIndex"):
                reply = await self.http.post("/update_settings", data={"key": key, "val": "1"}, headers=headers)
                self.assertEqual(reply.status_code, 409)
        stop = {"key": "serverAudioStated", "val": "0"}
        self.assertEqual((await self.http.post("/update_settings", headers=CLIENT, data=stop)).status_code, 409)
        self.assertEqual((await self.http.post("/update_settings", data=stop)).status_code, 200)
        self.assertEqual(self.manager.update_settings.call_count, 2)

    async def test_queued_write_rechecks_after_start_request(self):
        starting, queued, finish = threading.Event(), threading.Event(), threading.Event()
        # Audio/settings serialization now precedes the device ownership lock.
        lock = self.audio.tlock

        class ObservedLock:
            def __enter__(self):
                if starting.is_set():
                    queued.set()
                lock.acquire()

            def __exit__(self, *args):
                lock.release()

        def start_device(key, value):
            self.assertEqual(key, "serverAudioStated")
            starting.set()
            self.assertTrue(finish.wait(5))
            self.device.settings.serverAudioStated = int(value)
            return {"status": "OK"}

        self.audio.tlock = ObservedLock()
        self.manager.update_settings.side_effect = start_device
        async with asyncio.TaskGroup() as tasks:
            start = tasks.create_task(self.http.post("/update_settings", data={"key": "serverAudioStated", "val": "1"}))
            try:
                self.assertTrue(await asyncio.to_thread(starting.wait, 2))
                edit = tasks.create_task(self.http.post("/update_settings", headers=CLIENT,
                                                        data={"key": "modelSlotIndex", "val": "1"}))
                self.assertTrue(await asyncio.to_thread(queued.wait, 2))
                self.assertFalse(edit.done())
            finally:
                finish.set()
        self.assertEqual(start.result().status_code, 200)
        self.assertEqual(edit.result().status_code, 409)
        self.manager.update_settings.assert_called_once()

    def test_requested_before_starting(self):
        self.manager.voiceChanger = None
        self.manager.settings = SimpleNamespace(modelSlotIndex=0)
        self.device.runtime_info = lambda: dict.fromkeys((
            "epoch", "queueDropCount", "queueUnderflowCount", "outputQueueBlocks", "monitorQueueBlocks",
            "queueCapacityBlocks", "callbackErrorCount", "loopErrorCount"), 0) | {
                "state": "stopped", "active": False, "ownsAudio": False}
        self.assertIs(status(self.manager)["server_device"]["requested"], False)
        self.device.settings.serverAudioStated = 1
        self.assertIs(status(self.manager)["server_device"]["requested"], True)
