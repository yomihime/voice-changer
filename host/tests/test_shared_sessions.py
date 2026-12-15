"""Exercise admission and retirement under overlapping Host requests."""

import asyncio
from types import SimpleNamespace
import unittest

import httpx

from host.sessions import AudioSession, SharedSessions
from host.supervisor import Endpoint


class SharedSessionsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.endpoint = Endpoint(50001, "private")
        self.state = {"worker": {"telemetry_fresh": True}, "engines": [{"engine_id": "rvc-hybrid"}],
                      "model": {"ready": True}}
        self.worker = SimpleNamespace(endpoint=self.endpoint, telemetry={"shared_capacity": 2},
                                      snapshot=lambda: self.state)
        self.exclusive = AudioSession(self.endpoint)
        client = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.MockTransport(self.reply)))
        self.pool = SharedSessions(self.worker, client, self.exclusive)
        self.opening, self.resume = asyncio.Event(), asyncio.Event()
        self.resume.set()
        self.fail_close = False
        self.closed = []

    async def reply(self, request):
        if request.url.path.endswith("/open"):
            self.assertEqual(request.extensions["timeout"]["read"], 60)
            self.opening.set()
            await self.resume.wait()
            return httpx.Response(200, json={"status": {"model": {"ready": True}}})
        self.assertEqual(request.extensions["timeout"]["read"], 3)
        self.closed.append(request.headers["x-vcc-lease"])
        if self.fail_close:
            raise httpx.ReadTimeout("close ack lost")
        return httpx.Response(200, json={"closed": True})

    async def test_reserve_before_open_and_cancel(self):
        self.resume.clear()
        first = asyncio.create_task(self.pool.acquire())
        await asyncio.wait_for(self.opening.wait(), 2)
        second = asyncio.create_task(self.pool.acquire())
        await asyncio.sleep(0)
        self.assertEqual((await self.pool.acquire()).status_code, 409)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        self.assertEqual(list(self.pool.lanes), [1])
        self.assertEqual(len(self.closed), 1)
        self.resume.set()
        self.assertEqual((await second).status_code, 200)
        self.assertEqual((await self.pool.acquire()).status_code, 200)
        self.assertGreater(self.pool.lanes[0].writer_generation, self.pool.lanes[1].writer_generation)

    async def test_close_retry_and_drain(self):
        await self.pool.acquire()
        await self.pool.acquire()
        a, b = self.pool.lanes.values()
        with a.transfer(audio=True, frame=True):
            a.release()
            await self.pool.sweep()
            self.assertFalse(self.closed)
        self.fail_close = True
        await self.pool.sweep()
        self.assertEqual((await self.pool.acquire()).status_code, 409)
        self.fail_close = False
        await self.pool.sweep()
        self.assertEqual(self.closed, [a.lease_id, a.lease_id])
        self.assertEqual(list(self.pool.lanes.values()), [b])
        b.deadline = -1
        await self.pool.sweep()
        self.assertFalse(self.pool.lanes)
        self.assertIsNone(b.token)

    async def test_capacity_requires_current_worker_and_open_model(self):
        for field, name, value in ((self.state["worker"], "telemetry_fresh", False),
                                   (self.state["model"], "ready", False),
                                   (self.state["engines"][0], "engine_id", "vcc")):
            old, field[name] = field[name], value
            self.assertEqual((await self.pool.acquire()).status_code, 409)
            field[name] = old
        self.assertFalse(self.opening.is_set())
        self.resume.clear()
        pending = asyncio.create_task(self.pool.acquire())
        await asyncio.wait_for(self.opening.wait(), 2)
        self.worker.endpoint = Endpoint(50002, "new")
        self.resume.set()
        self.assertEqual((await pending).status_code, 409)
        self.assertFalse(self.pool.lanes)
        self.assertFalse(self.closed)

    async def test_legacy_cuda_is_local_to_loaded_slot_and_idle_device(self):
        self.state["engines"][0]["engine_id"] = "vcc"
        self.state["model"].update(slot=1, device="cuda:0", backend="legacy")
        self.worker.telemetry["shared_capacity"] = 5
        self.assertEqual(self.pool.capacity(self.state), 5)
        self.assertEqual((await self.pool.acquire(0)).status_code, 409)
        self.assertFalse(self.opening.is_set())
        # Even an older worker ignoring the explicit slot cannot issue a lease.
        self.assertEqual((await self.pool.acquire(1)).status_code, 409)
        self.assertFalse(self.pool.lanes)
        for key in ("active", "requested", "ownsAudio"):
            self.state["server_device"] = {key: True}
            self.assertEqual(self.pool.capacity(self.state), 0)
        self.state["server_device"] = {}
        for limit in (True, 0, 6, "5"):
            self.worker.telemetry["shared_capacity"] = limit
            self.assertEqual(self.pool.capacity(self.state), 0)
