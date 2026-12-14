"""Official engine registration and IPC identity, without launching inference."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import httpx

from host.supervisor import Endpoint, Supervisor, discover


class OfficialAdapter(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = self.server / "worker.json"
        self.manifest.write_bytes((Path(__file__).resolve().parents[2] / "server/official_worker.json").read_bytes())
        (self.server / "official_worker.py").touch()

    def test_entry_cannot_be_replaced_by_another_registered_worker(self):
        spec, error = discover(self.server)
        self.assertIsNone(error)
        self.assertEqual(spec["engine_id"], "rvc-official")
        (self.server / "vcc_worker.py").touch()
        self.manifest.write_text(json.dumps(dict(spec, entry="vcc_worker.py")))
        self.assertEqual(discover(self.server), (None, "invalid_manifest"))

    async def test_old_vcc_telemetry_is_not_accepted_for_official(self):
        worker = Supervisor(SimpleNamespace(plugin_dir=self.server, instance_id="test"))
        worker.pid = 42
        data = {"pid": 42, "ipc_version": 1, "model": {"ready": False}}
        endpoint = Endpoint(10101, "test")
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=data))
        async with httpx.AsyncClient(transport=transport) as client:
            with self.assertRaisesRegex(ValueError, "Mismatched worker"):
                await worker._sample(client, endpoint)
            data["engine_id"] = "rvc-official"
            await worker._sample(client, endpoint)
        self.assertEqual(worker.snapshot()["engines"][0]["engine_id"], "rvc-official")
