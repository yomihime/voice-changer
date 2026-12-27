"""Shared administrative and paired HTTPS routing with synthetic IPC only."""

import asyncio
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest

import httpx

from host.gateway import Gateway
from host.lan import LanGateway, SESSION
from host.supervisor import Endpoint, Supervisor


ADMIN = {"x-vcc-instance": "fixture"}
SHARE = {**ADMIN, "x-vcc-generation": "0", "x-vcc-mode": "shared-v1"}
STATUS = "/api/v1/status"
CONTROL = "/api/v1/shared/"


class SharedGatewayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.worker = Supervisor(SimpleNamespace(plugin_dir=Path(__file__).resolve().parents[2] / "hybrid",
                                                 port=18888, instance_id="fixture"))
        self.worker.endpoint = Endpoint(17777, "private")
        self.worker.state = "ready"
        self.worker.updated = time.monotonic()
        self.pool = {"mode": "cpu", "lanes": [], "reason": "", "cpu_percent": 18, "gpu_percent": None,
                     "memory_free_mib": 1024, "vram_free_mib": None}
        self.worker.telemetry = {
            "capabilities": ["pcm_v1", "client_device"], "shared_capacity": 5, "shared_pool": self.pool,
            "model": {"ready": True, "slot": 8}, "model_management": {"version": 1},
            "server_device": {"state": "stopped", "requested": False, "ownsAudio": False, "active": False}}
        upstream = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.MockTransport(self.reply)))
        self.gateway = Gateway(self.worker, upstream)
        self.lan = LanGateway(self.gateway, "192.168.2.3", 18888, "paired", True)
        self.local = await self.enterAsyncContext(httpx.AsyncClient(
            base_url="http://127.0.0.1:18888", transport=httpx.ASGITransport(app=self.gateway)))
        self.remote = await self.enterAsyncContext(httpx.AsyncClient(
            base_url="https://192.168.2.3:18888", headers={"authorization": "Bearer paired"},
            transport=httpx.ASGITransport(app=self.lan, client=("10.0.0.10", 4321))))
        self.entered, self.resume = asyncio.Event(), asyncio.Event()
        self.resume.set()
        self.reject = None
        self.profile_reply = None
        self.cover = b"fixture-image"
        self.requests = []

    async def test_prediction_is_local_idle_and_does_not_grant_a_lease(self):
        route = "/api/v1/hybrid/predict"
        headers = {**ADMIN, "x-vcc-generation": "0", "x-vcc-preset": "8:"+"a"*32+":cuda-all:60:240000:4080"}
        self.assertGreaterEqual((await self.remote.post(route, headers=headers)).status_code, 400)
        for key, value, status in (("x-vcc-generation", "9", 409), ("x-vcc-preset", "cpu", 400),
                                   ("x-vcc-session", "not-a-session", 409)):
            self.assertEqual((await self.local.post(route, headers={**headers, key: value})).status_code, status)
        self.assertFalse(self.requests)
        allowed = ("cuda-all", "cuda-all-g", "mix-g1e-g1g-g1d", "mix-g15e-g15g-g15d-qg")
        for profile in allowed:
            hint = headers["x-vcc-preset"].replace("cuda-all", profile)
            reply = await self.local.post(route, headers={**headers, "x-vcc-preset": hint})
            self.assertTrue(reply.json()["accepted"])
        for tail in ("@v384.core32", "@full.full"):
            hint = headers["x-vcc-preset"] + tail
            reply = await self.local.post(route, headers={**headers, "x-vcc-preset": hint})
            self.assertTrue(reply.json()["accepted"])
            self.assertEqual(self.requests[-1].headers["x-vcc-preset"], hint)
        for tail in ("@v384.bad", "@full.w256@full.full", "@.pt"):
            hint = headers["x-vcc-preset"] + tail
            self.assertEqual((await self.local.post(route, headers={**headers, "x-vcc-preset": hint})).status_code, 400)
        for profile in ("cuda-all-x", "mix-g1e-g2g-g1d", "mix-g16e-g16g-g16d"):
            hint = headers["x-vcc-preset"].replace("cuda-all", profile)
            reply = await self.local.post(route, headers={**headers, "x-vcc-preset": hint})
            self.assertEqual(reply.status_code, 400)
        self.assertFalse(self.gateway.session.busy)
        self.gateway.session.acquire()
        self.assertEqual((await self.local.post(route, headers=headers)).status_code, 409)
        self.assertEqual(len(self.requests), len(allowed) + 2)

    async def reply(self, request):
        self.requests.append(request)
        headers = request.headers
        for key in ("authorization", "cookie", "x-vcc-session", "x-vcc-mode", "x-vcc-instance"):
            self.assertNotIn(key, headers)
        self.assertEqual(headers["x-vcc-token"], "private")
        path = request.url.path
        if path == "/_vcc/predict":
            self.assertEqual(headers["x-vcc-control"], "predict")
            self.assertNotIn("x-vcc-lease", headers)
            return httpx.Response(202)
        if path != "/_vcc/session/open":
            self.assertNotIn("x-vcc-profile", headers)
        if path.startswith("/_vcc/cover/"):
            self.assertEqual(headers["x-vcc-control"], "cover")
            self.assertNotIn("x-vcc-lease", headers)
            self.assertNotIn("x-vcc-lane", headers)
            self.entered.set()
            await self.resume.wait()
            return httpx.Response(200, content=self.cover, headers={"content-disposition": "private-path"})
        if path == "/update_settings" and "x-vcc-lane" not in headers:
            self.assertEqual(headers["x-vcc-lease"], self.gateway.session.lease_id)
            self.assertEqual(request.extensions["timeout"]["read"], 300)
            return httpx.Response(200, stream=httpx.ByteStream(b'{"hybridProfile":"cuda-vec-only"}'))
        lane, writer = int(headers["x-vcc-lane"]), int(headers["x-vcc-writer"])
        session = self.gateway.shared.lanes[lane]
        self.assertEqual(session.lease_id, headers["x-vcc-lease"])
        self.assertEqual(session.writer_generation, writer)
        if path == "/_vcc/session/close":
            return httpx.Response(200, json={"closed": True})
        self.entered.set()
        await self.resume.wait()
        status = {"model": {"ready": True, "slot": lane + 10}, "metrics": {"blocks": writer}}
        if path == "/_vcc/session/open":
            if self.reject:
                return httpx.Response(409, json={"error": {"code": self.reject}})
            if self.profile_reply:
                return httpx.Response(200, json={"status": status, "info": {"pipelineInfo": self.profile_reply}})
            return httpx.Response(200, json={"status": status})
        if path == "/_vcc/status":
            return httpx.Response(200, json=status)
        if path == "/update_settings" and self.reject:
            data = json.dumps({"error": {"code": self.reject}}).encode()
            return httpx.Response(409, stream=httpx.ByteStream(data))
        data = json.dumps({"modelSlotIndex": lane + 10, "processing_ms": 10, "worker_queue_ms": .8,
                           "server_rtf": .2}).encode()
        return httpx.Response(200, stream=httpx.ByteStream(data))

    async def config(self, limit, lan, *, client=None, headers=ADMIN):
        return await (client or self.local).post(CONTROL + f"config/{limit}/{lan}", headers=headers, json={})

    async def acquire(self, client):
        reply = await client.post(SESSION + "acquire", headers=SHARE, json={})
        return {"x-vcc-session": reply.raise_for_status().json()["token"]}

    async def test_local_legacy_grace_ends_on_first_block(self):
        self.worker.manifest["engine_id"] = "vcc"
        self.worker.telemetry["model"].update(slot=10, backend="legacy", device="cuda:0")
        owner = await self.acquire(self.local)
        lane = self.gateway.shared.lanes[0]
        self.assertGreater(lane.deadline - time.monotonic(), 45)
        with lane.transfer(audio=True, changing=True):
            pass
        self.assertGreater(lane.deadline - time.monotonic(), 45)
        with lane.transfer(audio=True, frame=True):
            pass
        self.assertLessEqual(lane.deadline - time.monotonic(), lane.idle_seconds)
        (await self.local.post(SESSION + "release", headers=owner)).raise_for_status()
        self.assertFalse(self.gateway.shared.lanes)

    async def test_official_sharing_is_local_and_requires_current_cuda_slot(self):
        for engine in ("vcc", "rvc-official"):
            self.worker.manifest["engine_id"] = engine
            self.worker.telemetry.update(shared_execution="threads", shared_inference="serial")
            self.worker.telemetry["model"].update(slot=10, backend="official", device="cuda:1")
            self.worker.updated = time.monotonic()
            state = (await self.local.get(STATUS)).json()["audio_session"]
            self.assertEqual(state["shared_capacity"], 5)
            self.assertEqual(state["shared_inference"], "serial")
            self.assertNotIn("shared_pool", state)
            path = SESSION + "acquire"
            self.assertEqual((await self.remote.post(path, headers=SHARE, json={})).status_code, 400)
            bad = await self.local.post(path, headers={**SHARE, "x-vcc-slot": "9"}, json={})
            self.assertEqual(bad.json()["error"]["code"], "shared_slot_unavailable")
            owner = await self.acquire(self.local)
            (await self.local.post(SESSION + "release", headers=owner)).raise_for_status()
            self.worker.telemetry["model"]["device"] = "cpu"
            self.assertNotIn("shared_capacity", (await self.local.get(STATUS)).json()["audio_session"])
            self.worker.telemetry["model"]["device"] = "cuda:0"
            self.worker.telemetry["server_device"]["requested"] = True
            self.assertNotIn("shared_capacity", (await self.local.get(STATUS)).json()["audio_session"])
            self.worker.telemetry["server_device"]["requested"] = False

    async def test_weight_pair_is_scoped_and_requires_exact_worker_acknowledgement(self):
        await self.config(5, 1)
        path = SESSION + "acquire"
        desired = {**SHARE, "x-vcc-slot": "10", "x-vcc-weights": "v384.core32"}
        for client in (self.remote, self.local):
            for pair in ("", "a.b", "full../file", "V384.full", "v384.core32,full.w256"):
                reply = await client.post(path, json={}, headers={**desired, "x-vcc-weights": pair})
                self.assertEqual(reply.status_code, 409)
            duplicate = [*desired.items(), ("x-vcc-weights", "full.full")]
            self.assertEqual((await client.post(path, json={}, headers=duplicate)).status_code, 409)
        self.assertFalse(self.requests)
        for ack in (None, "full.full"):
            self.profile_reply = {"profile": "cpu", "inference": {"weights": ack}}
            reply = await self.remote.post(path, json={}, headers=desired)
            self.assertEqual(reply.json()["error"]["code"], "shared_profile")
            self.assertTrue(self.requests[-1].url.path.endswith("/close"))
            self.assertFalse(self.gateway.shared.lanes)
        self.profile_reply = {"profile": "cpu", "inference": {"weights": "v384.core32"}}
        reply = await self.remote.post(path, json={}, headers=desired)
        owner = {"x-vcc-session": reply.raise_for_status().json()["token"]}
        self.assertEqual(self.requests[-1].headers["x-vcc-weights"], "v384.core32")
        self.assertEqual(self.requests[-1].extensions["timeout"]["read"], 300)
        (await self.remote.post(SESSION + "release", json={}, headers=owner)).raise_for_status()
        self.assertNotIn("x-vcc-weights", self.requests[-1].headers)

    async def test_missing_pipeline_acknowledgement_retires_a_shared_lane(self):
        await self.config(5, 1)
        for name, value in (("x-vcc-weights", "v384.w256"), ("x-vcc-runtime", "torch")):
            for pipeline in (None, ["old"], {"inference": None}):
                self.profile_reply = pipeline
                reply = await self.local.post(SESSION + "acquire", json={}, headers={**SHARE, name: value})
                self.assertEqual(reply.status_code, 409)
                self.assertEqual(reply.json()["error"]["code"], "shared_profile")
                self.assertTrue(self.requests[-1].url.path.endswith("/close"))
                self.assertFalse(self.gateway.shared.lanes)

    async def test_explicit_profile_never_downgrades_or_leaks(self):
        await self.config(5, 1)
        path = SESSION + "acquire"
        desired = {**SHARE, "x-vcc-profile": "cuda-vec-only", "x-vcc-slot": "10"}
        for client in (self.local, self.remote):
            for profile in ("", "CPU", "cuda_0", "cuda,all", "cuda:0", "cuda--all", "a" * 41):
                reply = await client.post(path, json={}, headers={**desired, "x-vcc-profile": profile})
                self.assertEqual(reply.json()["error"]["code"], "shared_profile")
            duplicate = [*desired.items(), ("x-vcc-profile", "cpu")]
            self.assertEqual((await client.post(path, json={}, headers=duplicate)).status_code, 409)
            exclusive = {k: v for k, v in desired.items() if k not in ("x-vcc-mode", "x-vcc-slot")}
            self.assertEqual((await client.post(path, json={}, headers=exclusive)).status_code, 400)
        self.assertFalse(self.requests)
        for pipeline in (None, {"profile": "cuda-vec-only"}, {"profile": "cpu", "inference": {"version": 1}}):
            self.profile_reply = pipeline
            reply = await self.remote.post(path, json={}, headers=desired)
            self.assertEqual(reply.json()["error"]["code"], "shared_profile")
            self.assertTrue(self.requests[-1].url.path.endswith("/close"))
            self.assertFalse(self.gateway.shared.lanes)
        for code in ("shared_profile", "shared_cold"):
            self.reject = code
            reply = await self.local.post(path, json={}, headers=desired)
            self.assertEqual(reply.json()["error"]["code"], code)
        self.reject = None
        self.profile_reply = {"profile": "cuda-vec-only", "inference": {"version": 1}}
        lease = await self.remote.post(path, json={}, headers=desired)
        owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
        ipc = self.requests[-1]
        self.assertEqual(ipc.headers["x-vcc-profile"], "cuda-vec-only")
        self.assertEqual(ipc.headers["x-vcc-slot"], "10")
        self.assertEqual(ipc.extensions["timeout"]["read"], 300)
        denied = await self.remote.post(SESSION + "update_settings", headers=owner,
                                        data={"key": "hybridProfile", "val": "cpu"})
        self.assertEqual(denied.status_code, 409)
        frame = await self.remote.post(SESSION + "test", headers={**owner, "x-vcc-profile": "cpu"}, json={})
        for key in ("processing_ms", "worker_queue_ms", "server_rtf"):
            self.assertIn(key, frame.raise_for_status().json())
        (await self.remote.post(SESSION + "release", headers=owner, json={})).raise_for_status()

    async def test_remote_exclusive_profile_and_non_hybrid_rejection(self):
        identity = {**ADMIN, "x-vcc-generation": "0"}
        lease = await self.remote.post(SESSION + "acquire", json={}, headers=identity)
        owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
        form = {"key": "hybridProfile", "val": "cuda-vec-only"}
        update = SESSION + "update_settings"
        (await self.remote.post(update, headers=owner, data=form)).raise_for_status()
        self.assertEqual(self.requests[-1].content, b"key=hybridProfile&val=cuda-vec-only")
        self.assertEqual((await self.remote.post(update, headers=owner, data={**form, "val": "cuda:-1"})).status_code,
                         403)
        (await self.remote.post(SESSION + "release", headers=owner, json={})).raise_for_status()
        self.worker.telemetry.update(inference_load={"cpu_percent": 45})
        for engine in ("vcc", "rvc-official"):
            self.worker.manifest["engine_id"] = engine
            self.worker.telemetry["model"].update(backend="legacy", device="cuda:0")
            for client in (self.local, self.remote):
                share = await client.post(SESSION + "acquire", headers={**SHARE, "x-vcc-profile": "cpu"}, json={})
                self.assertEqual(share.json()["error"]["code"], "shared_profile")
                self.assertNotIn("load", (await client.get(STATUS)).json()["audio_session"])
                self.assertEqual((await client.get("/api/v1/cover/10")).status_code, 404)
            self.assertEqual((await self.remote.post(update, headers=owner, data=form)).status_code, 403)
        self.assertEqual(len(self.requests), 1)

    async def test_load_is_opt_in_aggregate_and_fresh(self):
        async def state(client, headers=None):
            return (await client.get(STATUS, headers=headers)).raise_for_status().json()["audio_session"]
        self.assertNotIn("load", await state(self.remote))
        self.assertNotIn("load", await state(self.local))
        sample = {"cpu_percent": 22.5, "gpu_percent": None, "memory_free_mib": 500, "vram_free_mib": 0}
        self.worker.telemetry["inference_load"] = {**sample, "lanes": [{"id": "private"}], "writer": "hidden"}
        self.assertEqual((await state(self.local))["load"], sample)
        self.assertEqual((await state(self.remote))["load"], sample)
        await self.config(5, 1)
        owner = await self.acquire(self.remote)
        active = await state(self.remote, owner)
        self.assertEqual(active["shared_active"], 1)
        self.assertEqual(active["load"], sample)
        self.assertNotIn("shared_pool", active)
        self.worker.telemetry["inference_load"] = {
            "cpu_percent": True, "gpu_percent": 101, "vram_free_mib": -1, "memory_free_mib": float("nan")}
        self.assertEqual((await state(self.remote))["load"], dict.fromkeys(sample))
        self.worker.updated -= 5
        self.assertNotIn("load", await state(self.remote, owner))

    async def test_cover_only_by_slot_for_paired_preview_or_owner(self):
        path = "/api/v1/cover/"
        self.assertEqual((await self.remote.get(path + "10", headers={"Authorization": "bad"})).status_code, 401)
        for suffix in ("", "500", "-1", "00", "%31", "10/", "10/cover.png", "10?name=a", "10%2Ffile"):
            for client in (self.remote, self.local):
                self.assertIn((await client.get(path + suffix)).status_code, (400, 404))
        self.assertEqual((await self.remote.post(path + "10", json={})).status_code, 404)
        self.assertFalse(self.requests)
        for client, slot in ((self.remote, "0"), (self.local, "499")):
            reply = await client.get(path + slot, headers={"x-vcc-control": "models", "cookie": "private"})
            self.assertEqual(reply.raise_for_status().content, self.cover)
            self.assertEqual(self.requests[-1].url.path, "/_vcc/cover/" + slot)
            self.assertNotIn("content-disposition", reply.headers)
            self.assertEqual(reply.headers["cache-control"], "no-store")
        await self.config(5, 1)
        owner = await self.acquire(self.remote)
        self.assertEqual((await self.remote.get(path + "10", headers=owner)).content, self.cover)
        self.assertEqual((await self.local.get(path + "10", headers=owner)).status_code, 409)
        self.entered.clear()
        self.resume.clear()
        pending = asyncio.create_task(self.remote.get(path + "10"))
        try:
            await asyncio.wait_for(self.entered.wait(), 2)
            self.lan.manage("rotate")
        finally:
            self.resume.set()
        self.assertEqual((await pending).status_code, 401)

    async def test_admin_and_stale_stop(self):
        self.assertEqual((await self.config(2, 1, headers={})).status_code, 409)
        self.assertEqual((await self.config(2, 1, headers={"x-vcc-instance": "stale"})).status_code, 409)
        for limit, lan in ((0, 1), (6, 1), ("02", 1), (2, 2)):
            self.assertEqual((await self.config(limit, lan)).status_code, 400)
        self.assertEqual((await self.config(2, 1, client=self.remote)).status_code, 404)
        self.assertEqual((await self.config(2, 0)).status_code, 202)
        first, second = await self.acquire(self.local), await self.acquire(self.local)
        self.assertEqual((await self.config(3, 1, headers={**ADMIN, **first})).status_code, 403)
        self.assertEqual((await self.config(1, 1)).status_code, 409)
        self.assertFalse(self.gateway.shared.lan_enabled)
        a, b = self.gateway.shared.lanes.values()
        self.pool["lanes"] = [{"lane": s.lane, "writer": s.writer_generation, "slot": i,
                               "blocks": 16, "failures": 0, "rtf": .22, "queue_ms": .5}
                              for i, s in enumerate((a, b))]
        status = await self.local.get(STATUS)
        state = status.json()["audio_session"]
        self.assertEqual(state["shared_reason"], "shared_capacity")
        self.assertEqual(state["shared_capacity"], 2)
        rows = state["shared_pool"]["lanes"]
        self.assertEqual(len(rows), 2)
        self.assertRegex(rows[0]["id"], "^[0-9a-f]{32}$")
        for private in (a.lease_id, a.token, b.lease_id, b.token, "writer"):
            self.assertNotIn(private, status.text)
        stop = CONTROL + "stop/" + rows[0]["id"]
        self.assertEqual((await self.remote.post(stop, headers=ADMIN, json={})).status_code, 404)
        self.assertEqual((await self.local.post(stop, headers={**ADMIN, **second})).status_code, 403)
        self.assertEqual((await self.local.post(stop, headers=ADMIN)).status_code, 202)
        self.assertEqual((await self.local.get(STATUS, headers=first)).status_code, 409)
        # Lane one survives at a limit of one. Lane zero must not be reused yet.
        self.assertEqual((await self.config(1, 0)).status_code, 202)
        blocked = await self.local.post(SESSION + "acquire", headers=SHARE)
        self.assertEqual(blocked.json()["error"]["code"], "shared_capacity")
        await self.config(2, 0)
        replacement = await self.acquire(self.local)
        self.assertEqual((await self.local.post(stop, headers=ADMIN)).status_code, 409)
        stale = (await self.local.get(STATUS)).json()["audio_session"]["shared_pool"]
        self.assertEqual(stale["lanes"], [rows[1]])
        for owner in (second, replacement):
            state = (await self.local.get(STATUS, headers=owner)).raise_for_status().json()["audio_session"]
            self.assertNotIn("shared_pool", state)

    async def test_remote_ownership_and_revocation(self):
        state = (await self.remote.get(STATUS)).json()["audio_session"]
        self.assertNotIn("shared_capacity", state)
        self.assertEqual((await self.remote.post(SESSION + "acquire", headers=SHARE, json={})).status_code, 400)
        (await self.config(5, 1)).raise_for_status()
        local, remote = await self.acquire(self.local), await self.acquire(self.remote)
        for client, foreign in ((self.local, remote), (self.remote, local)):
            for path in ("/info", STATUS):
                self.assertEqual((await client.get(path, headers=foreign)).status_code, 409)
            for method in ("reset_audio", "release"):
                self.assertEqual((await client.post(SESSION + method, headers=foreign, json={})).status_code, 409)
        status = (await self.remote.get(STATUS, headers=remote)).raise_for_status().json()
        self.assertEqual(status["model"]["slot"], 11)
        self.assertEqual(status["capabilities"], ["client_device"])
        self.assertIsNone(status["model_management"])
        self.assertFalse(status["lan"]["server_device_control"])
        self.assertTrue(status["audio_session"]["shared_switch"])
        self.assertNotIn("shared_pool", status["audio_session"])
        self.assertNotIn("binary_pcm", status["audio_session"])
        spoof = {**remote, "x-vcc-lane": "0", "x-vcc-writer": "1"}
        info = await self.remote.get("/info", headers=spoof)
        self.assertEqual(info.json()["modelSlotIndex"], 11)
        switch = await self.remote.post(SESSION + "update_settings", headers=spoof,
                                        data={"key": "modelSlotIndex", "val": "8"})
        self.assertEqual(switch.json()["modelSlotIndex"], 11)
        pcm = await self.remote.post(SESSION + "reset_audio", json={},
                                     headers={**remote, "x-vcc-transport": "pcm-v1"})
        self.assertEqual(pcm.status_code, 400)
        (await self.config(5, 0)).raise_for_status()
        self.assertEqual((await self.remote.get("/info", headers=remote)).status_code, 409)
        self.assertEqual((await self.local.get("/info", headers=local)).status_code, 200)
        self.assertEqual(list(self.gateway.shared.lanes), [0])
        await self.config(5, 1)
        for action in ("rotate", "disconnect"):
            owner = await self.acquire(self.remote)
            self.lan.manage(action)
            self.assertEqual((await self.remote.get(STATUS, headers=owner)).status_code, 401)
            self.remote.headers["authorization"] = "Bearer " + self.lan.manage("pair")["pairing_code"].split()[1]
            self.assertEqual((await self.remote.get(STATUS, headers=owner)).status_code, 409)
            await self.gateway.shared.sweep()
            self.assertEqual(list(self.gateway.shared.lanes), [0])

    async def test_limit_change_does_not_restore_revoked_lan(self):
        (await self.config(4, 1)).raise_for_status()
        for path, limit, enabled in (("lan/0", 4, False), ("limit/3", 3, False), ("lan/1", 3, True)):
            result = await self.local.post(CONTROL + path, headers=ADMIN)
            self.assertEqual(result.status_code, 202)
            pool = result.json()["audio_session"]["shared_pool"]
            self.assertEqual((pool["limit"], pool["lan_enabled"]), (limit, enabled))

    async def test_revoke_during_open_and_frame(self):
        for method in ("acquire", "test"):
            await self.config(5, 1)
            headers = SHARE if method == "acquire" else await self.acquire(self.remote)
            self.entered.clear()
            self.resume.clear()
            pending = asyncio.create_task(self.remote.post(SESSION + method, headers=headers, json={}))
            try:
                await asyncio.wait_for(self.entered.wait(), 2)
                (await self.config(5, 0)).raise_for_status()
            finally:
                self.resume.set()
            self.assertEqual((await pending).status_code, 409)
            await self.gateway.shared.sweep()
            self.assertFalse(self.gateway.shared.lanes)

    async def test_lane_change_blocks_duplicate_reset_and_restart_expires_owner(self):
        (await self.config(2, 1)).raise_for_status()
        a, b = await self.acquire(self.local), await self.acquire(self.remote)
        self.entered.clear()
        self.resume.clear()
        pending = asyncio.create_task(self.local.post(SESSION + "update_settings", headers=a,
                                                      data={"key": "modelSlotIndex", "val": "9"}))
        try:
            await asyncio.wait_for(self.entered.wait(), 2)
            for _ in range(2):
                conflict = await self.local.post(SESSION + "reset_audio", headers=a, json={})
                self.assertEqual(conflict.json()["error"]["code"], "session_busy")
                self.assertEqual(self.gateway.shared.lanes[0].token, a["x-vcc-session"])
        finally:
            self.resume.set()
        (await pending).raise_for_status()
        (await self.remote.post(SESSION + "reset_audio", headers=b, json={})).raise_for_status()
        old = self.gateway.shared.lanes[0].stop_id
        self.worker.endpoint = Endpoint(17778, "new")
        for client, owner in ((self.local, a), (self.remote, b)):
            self.assertEqual((await client.get(STATUS, headers=owner)).status_code, 409)
        stale = await self.local.post(CONTROL + "stop/" + old, headers=ADMIN)
        self.assertEqual(stale.status_code, 409)
        pool = (await self.local.get(STATUS)).json()["audio_session"]["shared_pool"]
        self.assertTrue(pool["lan_enabled"])
        self.assertEqual(pool["limit"], 2)

    async def test_admission_reasons_and_legacy_isolation(self):
        for code in ("shared_memory", "shared_vram", "shared_overload"):
            self.reject = self.pool["reason"] = code
            state = (await self.local.get(STATUS)).json()["audio_session"]
            self.assertEqual(state["shared_reason"], code)
            reply = await self.local.post(SESSION + "acquire", headers=SHARE)
            self.assertEqual(reply.json()["error"]["code"], code)
            self.assertFalse(self.gateway.shared.lanes)
        self.reject, self.pool["reason"] = "shared_cold", ""
        reply = await self.local.post(SESSION + "acquire", headers=SHARE)
        self.assertEqual(reply.json()["error"]["code"], "shared_cold")
        self.assertFalse((await self.local.get(STATUS)).json()["audio_session"]["shared_reason"])
        self.pool.update(mode="streams", reason="")
        self.assertFalse((await self.local.get(STATUS)).json()["audio_session"]["shared_switch"])
        self.reject = None
        owner = await self.acquire(self.local)
        self.reject = "shared_cold"
        switch = await self.local.post(SESSION + "update_settings", headers=owner,
                                       data={"key": "modelSlotIndex", "val": "9"})
        self.assertEqual(switch.status_code, 409)
        self.assertEqual(switch.json()["error"]["code"], "shared_cold")
        (await self.local.post(SESSION + "release", headers=owner)).raise_for_status()
        await self.config(1, 1)
        self.worker.manifest["engine_id"] = "vcc"
        self.worker.telemetry["model"].update(backend="legacy", device="cuda:0")
        self.assertEqual((await self.config(2, 1)).status_code, 409)
        state = (await self.local.get(STATUS)).json()["audio_session"]
        self.assertEqual(state["shared_capacity"], 5)
        self.assertNotIn("shared_pool", state)
        self.assertEqual((await self.remote.post(SESSION + "acquire", headers=SHARE, json={})).status_code, 400)
