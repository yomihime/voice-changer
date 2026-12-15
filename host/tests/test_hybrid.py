"""Real Host and Hybrid Worker processes, isolated slots, synthetic engine only."""

import base64
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import unittest
from unittest.mock import patch

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from host.supervisor import discover
from host.tests import test_host


HYBRID = Path(__file__).resolve().parents[2] / "hybrid"
SESSION = "/api/v1/session/"


class HybridTest(unittest.TestCase):
    # Reuse loopback and process ownership helpers, not the VCC test cases.
    setUp = test_host.HostTest.setUp
    launch = test_host.HostTest.launch
    wait = test_host.HostTest.wait
    command = test_host.HostTest.command
    stop = test_host.HostTest.stop

    def test_manifest_is_restricted(self):
        spec, error = discover(HYBRID)
        self.assertIsNone(error)
        self.assertEqual(spec["engine_id"], "rvc-hybrid")
        for changes in ({"entry": "vcc_worker.py"}, {"capabilities": ["server_device"]},
                        {"capabilities": ["socket_io"]}):
            (self.data / "worker.json").write_text(json.dumps({**spec, **changes}))
            self.assertEqual(discover(self.data), (None, "invalid_manifest"))

    @unittest.skipUnless(os.environ.get("HYBRID_TEST_MANAGED_PYTHON"), "managed Hybrid environment required")
    def test_managed_install_probe_needs_no_weights(self):
        with patch.dict(os.environ, VC_CHECK_RVC_IMPORTS="1"):
            self.launch("--plugin-dir", HYBRID, "--worker-python", os.environ["HYBRID_TEST_MANAGED_PYTHON"],
                        "--pretrain-dir", self.data / "pretrain")
        state = self.wait("ready")
        self.assertEqual(state["model_management"], {"version": 1})
        self.assertFalse(state["model"]["ready"])
        info = self.http.get("/info").raise_for_status().json()
        self.assertEqual(info["clientCapabilities"]["modelFormats"], {"RVC": ["onnx"]})
        self.assertTrue(info["clientCapabilities"]["coverUpload"])
        self.assertEqual(info["modelSlots"], [])

    def test_host_lease_http_pcm_and_restart(self):
        plugin = self.data / "plugin"
        plugin.mkdir()
        for name in ("worker.json", "hybrid_worker.py", "transport.py", "catalog.py", "library.py"):
            shutil.copyfile(HYBRID / name, plugin / name)
        for name in ("const.py", "data/ModelSlot.py", "voice_changer/model_library.py",
                     "voice_changer/model_families.py", "voice_changer/beatrice_library.py",
                     "voice_changer/RVC/library_files.py", "voice_changer/RVC/onnx_tools.py",
                     "voice_changer/RVC/int8_graph.py"):
            target = self.data / "server" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HYBRID.parent / "server" / name, target)
        shutil.copyfile(HYBRID / "tests/test_worker_fixture.py", plugin / "engine.py")
        slot = self.data / "model_dir/8"
        slot.mkdir(parents=True)
        (slot / "params.json").write_text(json.dumps({
            "voiceChangerType": "RVC", "modelFile": "test.onnx", "version": "v2",
            "samplingRate": 48000, "isONNX": True, "f0": True,
        }))
        (slot / "test.onnx").write_bytes(b"fixture")
        with patch.dict(os.environ, VC_HYBRID_SLOT="8", VC_HYBRID_PROFILE="cpu"):
            self.launch("--plugin-dir", plugin, "--worker-python", os.getenv("HYBRID_TEST_PYTHON", sys.executable),
                        "--pretrain-dir", self.data / "pretrain")
        state = self.wait("ready")
        self.assertEqual(state["engines"][0]["engine_id"], "rvc-hybrid")
        self.assertTrue(state["audio_session"]["binary_pcm"])
        self.assertEqual(state["model_management"], {"version": 1})
        self.assertEqual(state["model"], {"ready": True, "slot": 8, "device": "CPU",
                                          "error": None, "backend": "hybrid"})
        self.assertNotEqual(state["worker"]["pid"], state["pid"])
        self.assertFalse(state["server_device"]["active"])
        self.assertEqual(self.http.get("/_vcc/status").status_code, 404)
        info = self.http.get("/info").raise_for_status().json()
        self.assertTrue(info["clientCapabilities"]["audioEpoch"])
        self.assertFalse(info["passThrough"])
        for route in ("/test", "/reset_audio", "/update_settings"):
            self.assertEqual(self.http.post(route).status_code, 409)
        self.assertEqual(info["pipelineInfo"]["backend"], "hybrid")
        self.assertEqual(info["modelSlots"][0]["descriptor"]["backends"], ["hybrid"])
        identity = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}
        token = self.http.post(SESSION + "acquire", headers=identity).raise_for_status().json()["token"]
        owner = {"x-vcc-session": token}
        self.assertEqual(self.http.post("/reset_audio").status_code, 409)
        models = SESSION + "models"
        edit = {"op": "edit", "slot": 8, "revision": info["modelSlots"][0]["revision"],
                "name": "test", "description": "test\nmetadata"}
        self.assertEqual(self.http.post(models, json=edit).status_code, 409)
        self.assertEqual(self.http.post("/_vcc/models", headers=owner, json=edit).status_code, 404)
        self.http.post(models, headers=owner, json=edit).raise_for_status()
        self.assertEqual(self.http.post(models, headers=owner, json=edit).status_code, 409)
        refreshed = self.http.get("/info").raise_for_status().json()
        self.assertEqual(refreshed["modelSlots"][0]["description"], edit["description"])
        self.assertEqual(refreshed["hostRuntimeInfo"], info["hostRuntimeInfo"])
        edit["revision"] = refreshed["modelSlots"][0]["revision"]
        reset = self.http.post(SESSION + "reset_audio", headers=owner, json={}).raise_for_status().json()
        self.assertEqual(self.http.post(models, headers=owner, json=edit).status_code, 409)
        frame = {"timestamp": 42, "sequence": 0, "stream_epoch": reset["stream_epoch"],
                 "buffer": base64.b64encode(b"\x01\x00" * 9600).decode()}
        reply = self.http.post(SESSION + "test", headers=owner, json=frame).raise_for_status().json()
        self.assertEqual(reply["stream_epoch"], reset["stream_epoch"])
        self.assertEqual(base64.b64decode(reply["changedVoiceBase64"]), b"\xff\xff" * 9600)
        self.assertEqual(self.http.post(SESSION + "test", headers=owner, json=frame).status_code, 409)
        update = self.http.post(SESSION + "update_settings", headers=owner,
                                data={"key": "serverReadChunkSize", "val": "45"}).raise_for_status().json()
        self.assertEqual(update["serverReadChunkSize"], 45)
        self.assertEqual(update["hostRuntimeInfo"], info["hostRuntimeInfo"])
        frame.update(sequence=1)
        self.assertEqual(self.http.post(SESSION + "test", headers=owner, json=frame).status_code, 409)
        binary = self.http.post(SESSION + "reset_audio", headers={**owner, "x-vcc-transport": "pcm-v1"},
                                json={}).raise_for_status().json()
        with connect(self.url.replace("http:", "ws:") + "/api/v1/audio", proxy=None) as ws:
            ws.send(json.dumps({**binary, "token": token}))
            self.assertTrue(json.loads(ws.recv(timeout=3))["ready"])
            for seq, sample, expected in ((1, 1, -1), (2, 13, 0), (3, 2, -2)):
                header = struct.pack("<4s32sIII4f", b"VCP1", binary["stream_epoch"].encode(),
                                     binary["config_revision"], seq, 5760, 60, 0, 0, 0)
                packet = header + struct.pack("<h", sample) * 5760
                ws.send(packet)
                reply = ws.recv(timeout=3)
                self.assertEqual(reply[:48], header[:48])
                self.assertEqual(reply[64:], struct.pack("<h", expected) * 5760)
            with self.assertRaises(ConnectionClosed):
                ws.send(packet)
                ws.recv(timeout=3)
        self.http.post(SESSION + "release", headers=owner).raise_for_status()
        self.command("restart")
        restarted = self.wait("ready")
        self.assertEqual(restarted["pid"], state["pid"])
        self.assertEqual(restarted["worker"]["generation"], state["worker"]["generation"] + 1)
        self.assertEqual(self.http.post(SESSION + "reset_audio", headers=owner).status_code, 409)
        self.assertEqual(self.http.get("/info").json()["serverReadChunkSize"], 75)
