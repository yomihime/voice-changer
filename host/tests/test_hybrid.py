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
ICON = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


def prepare_fixture(data, *, other_slot=False):
    plugin = data / "plugin"
    plugin.mkdir()
    for name in ("worker.json", "hybrid_worker.py", "transport.py", "catalog.py", "library.py", "scheduling.py",
                 "policy.py", "ov_gpu.py"):
        shutil.copyfile(HYBRID / name, plugin / name)
    for name in ("const.py", "data/ModelSlot.py", "voice_changer/model_library.py",
                 "voice_changer/model_families.py", "voice_changer/beatrice_library.py",
                 "voice_changer/RVC/library_files.py", "voice_changer/RVC/onnx_tools.py",
                 "voice_changer/RVC/int8_graph.py"):
        target = data / "server" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HYBRID.parent / "server" / name, target)
    shutil.copyfile(HYBRID / "tests/test_worker_fixture.py", plugin / "engine.py")
    slot = data / "model_dir/8"
    slot.mkdir(parents=True)
    (slot / "params.json").write_text(json.dumps({
        "voiceChangerType": "RVC", "modelFile": "test.onnx", "version": "v2",
        "samplingRate": 48000, "isONNX": True, "f0": True, "iconFile": "test.png",
    }))
    (slot / "test.onnx").write_bytes(b"fixture")
    (slot / "test.png").write_bytes(ICON)
    if other_slot:
        shutil.copytree(slot, data / "model_dir/9")
    return plugin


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

    def launch_fixture(self, *, other_slot=False):
        plugin = prepare_fixture(self.data, other_slot=other_slot)
        # Exercise the original, single-profile startup separately from the
        # policy-enabled paired HTTPS fixture in test_lan.
        with patch.dict(os.environ, VC_HYBRID_SLOT="8", VC_HYBRID_PROFILE="cpu", VC_HYBRID_METRICS="0"):
            os.environ.pop("VC_HYBRID_POLICY", None)
            self.launch("--plugin-dir", plugin, "--worker-python", os.getenv("HYBRID_TEST_PYTHON", sys.executable),
                        "--pretrain-dir", self.data / "pretrain")
        return self.wait("ready")

    def test_host_lease_http_pcm_and_restart(self):
        state = self.launch_fixture()
        self.assertEqual(state["engines"][0]["engine_id"], "rvc-hybrid")
        self.assertTrue(state["audio_session"]["binary_pcm"])
        self.assertNotIn("load", state["audio_session"])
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

    def test_shared_http_and_pcm_sessions(self):
        state = self.launch_fixture(other_slot=True)
        self.assertEqual(state["audio_session"]["shared_capacity"], 5)
        self.assertTrue(state["audio_session"]["shared_switch"])
        self.assertFalse(state["audio_session"]["shared_pool"]["lan_enabled"])
        identity = {"x-vcc-instance": self.instance, "x-vcc-generation": str(state["worker"]["generation"])}
        shared = {**identity, "x-vcc-mode": "shared-v1"}

        def acquire():
            reply = self.http.post(SESSION + "acquire", headers=shared).raise_for_status().json()
            self.assertEqual(reply["mode"], "shared-v1")
            return {"x-vcc-session": reply["token"]}

        def status(owner):
            return self.http.get("/api/v1/status", headers=owner).raise_for_status().json()

        def post(owner, name, **kwargs):
            return self.http.post(SESSION + name, headers=owner, **kwargs)

        def tune(owner, value):
            return post(owner, "update_settings", data={"key": "tran", "val": str(value)}).raise_for_status()

        exclusive = self.http.post(SESSION + "acquire", headers=identity).raise_for_status().json()
        self.assertEqual(post(shared, "acquire").status_code, 409)
        post({"x-vcc-session": exclusive["token"]}, "release").raise_for_status()
        for slot in ("-1", "00", "500", "x"):
            self.assertEqual(post({**shared, "x-vcc-slot": slot}, "acquire").status_code, 400)
        self.assertEqual(post({**identity, "x-vcc-slot": "8"}, "acquire").status_code, 400)
        self.assertEqual(post({**shared, "x-vcc-slot": "7"}, "acquire").status_code, 409)
        a = acquire()
        reply = post({**shared, "x-vcc-slot": "9"}, "acquire").raise_for_status().json()
        b = {"x-vcc-session": reply["token"]}
        self.assertEqual(status(a)["model"]["slot"], 8)
        self.assertEqual(status(b)["model"]["slot"], 9)
        self.assertEqual(self.http.get("/info", headers=b).json()["modelSlotIndex"], 9)
        self.assertNotEqual(a, b)
        self.assertEqual(status({})["audio_session"]["shared_active"], 2)
        more = [acquire() for _ in range(3)]
        self.assertEqual(post(shared, "acquire").json()["error"]["code"], "shared_capacity")
        for owner in more:
            post(owner, "release").raise_for_status()
        self.assertEqual(post(identity, "acquire").status_code, 409)
        self.assertEqual(post(a, "models", json={}).status_code, 409)
        forbidden = self.http.post("/api/v1/worker/stop", headers={**identity, **a})
        self.assertEqual(forbidden.status_code, 403)
        self.assertIsNone(status(a)["model_management"])
        self.assertNotEqual(status(a)["metrics"]["inferenceMetricsEpoch"], status(b)["metrics"]["inferenceMetricsEpoch"])
        tune(a, 3)
        tune(b, -4)
        for h, pitch in ((a, 3), (b, -4), ({}, 0)):
            self.assertEqual(self.http.get("/info", headers=h).json()["tran"], pitch)
        binary = post({**b, "x-vcc-transport": "pcm-v1"}, "reset_audio").raise_for_status().json()
        with connect(self.url.replace("http:", "ws:") + "/api/v1/audio", additional_headers=b, proxy=None) as ws:
            ws.send(json.dumps({**binary, "token": b["x-vcc-session"]}))
            self.assertTrue(json.loads(ws.recv(timeout=3))["ready"])

            def check_pcm(seq):
                header = struct.pack("<4s32sIII4f", b"VCP1", binary["stream_epoch"].encode(),
                                     binary["config_revision"], seq, 9600, 0, 0, 0, 0)
                ws.send(header + struct.pack("<h", 7) * 9600)
                reply = ws.recv(timeout=3)
                self.assertEqual(reply[:48], header[:48])
                self.assertEqual(reply[64:], struct.pack("<h", -7) * 9600)

            check_pcm(1)
            epoch = post(a, "reset_audio").raise_for_status().json()["stream_epoch"]
            frame = {"timestamp": 1, "sequence": 0, "stream_epoch": epoch,
                     "buffer": base64.b64encode(struct.pack("<h", 5) * 9600).decode()}
            reply = post({**a, "x-vcc-lane": "1", "x-vcc-writer": "999"}, "test", json=frame)
            self.assertEqual(base64.b64decode(reply.raise_for_status().json()["changedVoiceBase64"]),
                             struct.pack("<h", -5) * 9600)
            # A failed first frame is silent. The next attempt commits, without
            # invalidating the other PCM socket or changing the global slot.
            for seq, sample, outcome, expected_slot in ((2, 13, "failed", 8), (3, 7, "ok", 9)):
                updated = post(a, "update_settings", data={"key": "modelSlotIndex", "val": "9"})
                pipeline = updated.raise_for_status().json()["pipelineInfo"]
                self.assertTrue(pipeline["sharedSwitch"])
                self.assertEqual(pipeline["switchState"], "pending")
                self.assertEqual(post(a, "test", json={**frame, "sequence": 1}).status_code, 409)
                epoch = post(a, "reset_audio").raise_for_status().json()["stream_epoch"]
                self.assertEqual(post(a, "test", json=frame).status_code, 409)
                frame.update(stream_epoch=epoch, buffer=base64.b64encode(struct.pack("<h", sample) * 9600).decode())
                converted = post(a, "test", json=frame).raise_for_status().json()
                expected = 0 if outcome == "failed" else -sample
                self.assertEqual(base64.b64decode(converted["changedVoiceBase64"]), struct.pack("<h", expected) * 9600)
                info = self.http.get("/info", headers=a).raise_for_status().json()
                self.assertEqual(info["pipelineInfo"]["switchState"], outcome)
                self.assertEqual(info["modelSlotIndex"], expected_slot)
                self.assertEqual(status(a)["model"]["slot"], expected_slot)
                self.assertEqual(status({})["model"]["slot"], 8)
                check_pcm(seq)
            post(a, "release").raise_for_status()
            replacement = acquire()
            self.assertEqual(self.http.get("/info", headers=replacement).json()["tran"], 0)
            self.assertEqual(self.http.get("/info", headers=a).status_code, 409)
            self.assertEqual(post(a, "release").status_code, 409)
            self.assertEqual(post(a, "test", json=frame).status_code, 409)
            check_pcm(4)
            self.assertEqual(status(b)["metrics"]["inferenceCount"], 4)
            self.assertEqual(status(replacement)["metrics"]["inferenceCount"], 0)
            with connect(self.url.replace("http:", "ws:") + "/api/v1/events", proxy=None) as events:
                for _ in range(8):
                    pool = json.loads(events.recv(timeout=3))["status"]["audio_session"]["shared_pool"]
                    target = next((r for r in pool["lanes"] if r["slot"] == 8), None)
                    if target:
                        break
                self.assertIsNotNone(target)
                stop = "/api/v1/shared/stop/" + target["id"]
                self.assertEqual(self.http.post(stop, headers=identity).status_code, 202)
                self.assertEqual(post(replacement, "release").status_code, 409)
                check_pcm(5)
        post(b, "release").raise_for_status()
        self.assertFalse(status({})["audio_session"]["busy"])
        single = post(identity, "acquire").raise_for_status().json()
        post({"x-vcc-session": single["token"]}, "reset_audio").raise_for_status()
        post({"x-vcc-session": single["token"]}, "release").raise_for_status()
        old = acquire()
        self.command("restart")
        self.wait("ready")
        self.assertEqual(post(old, "reset_audio").status_code, 409)
        self.assertEqual(post(shared, "acquire").status_code, 409)
