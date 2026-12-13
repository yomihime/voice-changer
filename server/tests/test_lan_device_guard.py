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
        app.include_router(MMVC_Rest_Fileuploader(self.manager).router)
        app.include_router(MMVC_Rest_VoiceChanger(self.manager).router)
        self.http = httpx.AsyncClient(base_url="http://worker", transport=httpx.ASGITransport(app=app))
        self.addAsyncCleanup(self.http.aclose)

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
        stop = {"key": "serverAudioStated", "val": "0"}
        self.assertEqual((await self.http.post("/update_settings", headers=CLIENT, data=stop)).status_code, 409)
        self.assertEqual((await self.http.post("/update_settings", data=stop)).status_code, 200)
        self.assertEqual(self.manager.update_settings.call_count, 2)

    async def test_queued_write_rechecks_after_start_request(self):
        starting, queued, finish = threading.Event(), threading.Event(), threading.Event()
        lock = self.manager._model_registration_lock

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

        self.manager._model_registration_lock = ObservedLock()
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
