"""Portable CLI behavior and process ownership."""
import contextlib
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from scripts import vcctl


class PortableControl(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.data = Path(work.name).resolve() / "portable data"

    def command(self, *args, ok=True):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = vcctl.main([*map(str, args), "--data-dir", str(self.data),
                                 "--offline", "--json", "--no-input"])
        reply = json.loads(output.getvalue())
        self.assertEqual(result, 0 if ok else 1, reply)
        self.assertEqual(reply["ok"], ok, reply)
        return reply

    def test_lan_defaults_persist_validation_and_explicit_grant(self):
        local = "192.168.1.20"
        with patch.object(vcctl.lan_control, "addresses", return_value=[local]), \
                patch.object(vcctl.offline, "status", return_value={"engine_id": "vcc", "version": "1"}):
            self.assertFalse(self.command("lan", "get")["lan"]["configured"])
            self.command("lan", "set", "--ip", "0.0.0.0", ok=False)
            self.command("lan", "set", "--ip", "192.168.1.21", ok=False)
            self.command("lan", "set", "--port", "0", ok=False)
            settings = self.command("settings", "set", "--port", "19000", "--lan", "enabled")["lan"]
            self.assertEqual(settings["ip"], local)
            self.assertFalse(settings["server_device"])
            self.command("lan", "set", "--server-device", "on")
            self.assertTrue(self.command("lan", "get")["lan"]["server_device"])
            with patch.object(vcctl, "_status", return_value={}) as status:
                self.command("host", "status")
                status.assert_called_once_with(19000)
            with patch.object(vcctl.offline, "status", return_value={"engine_id": "rvc-hybrid", "version": "1"}):
                self.assertFalse(self.command("lan", "get")["lan"]["server_device"])
                self.command("lan", "set", "--server-device", "on", ok=False)
            settings = self.command("lan", "set", "--ip", "off")["lan"]
            self.assertEqual(settings["ip"], "")
            self.assertFalse(settings["server_device"])
            self.command("lan", "pair", "--instance", "00000000-0000-0000-0000-000000000000", ok=False)

    def test_remote_options_and_stale_launcher(self):
        ip = "192.168.4.6"
        with patch.object(vcctl.lan_control, "addresses", return_value=[ip]), \
                patch.object(vcctl.lan_control, "interfaces", return_value={ip: "Ethernet", "8.8.8.8": "Public"}):
            self.command("lan", "set", "--ip", ip, "--https", "off", ok=False)
            self.command("lan", "set", "--ip", "8.8.8.8", ok=False)
            anon = self.command("lan", "set", "--ip", ip, "--https", "off", "--pairing", "off")["lan"]
            self.assertFalse(anon["https"])
            self.assertFalse(anon["pairing"])
            self.command("lan", "set", "--wan-host", "voice.example.com", ok=False)
            self.command("lan", "set", "--server-device", "on", ok=False)
            self.command("lan", "set", "--https", "on", "--pairing", "on", "--wan-host", "http://a.org", ok=False)
            secure = self.command("lan", "set", "--https", "on", "--pairing", "on",
                                  "--wan-host", "Voice.example.com")["lan"]
            self.assertEqual(secure["wan_host"], "voice.example.com")
            self.assertNotEqual(secure["revision"], anon["revision"])
            self.assertEqual(secure["interfaces"][ip], "Ethernet")
            self.command("lan", "set", "--tls-key", str(self.data/"key.pem"), ok=False)
            args = vcctl._parser().parse_args(["host", "run", "--port", "18888", "--expect-listener",
                                               "18888," + ip + ",0," + anon["revision"]])
            with patch.object(vcctl, "_host") as start, self.assertRaisesRegex(RuntimeError, "settings changed"):
                vcctl._run(self.data, args)
            start.assert_not_called()
            self.command("lan", "set", "--ip", "off")
            self.assertNotIn("wan_host", vcctl.lan_control.read(self.data))

    def test_warm_slot_labels_only_read_local_metadata(self):
        for index, model in ((5, "Voice.pth"), (3, "Voice.onnx"), (7, "../Voice.pth"), (500, "old.pth")):
            folder = self.data / "server/model_dir" / str(index)
            folder.mkdir(parents=True)
            (folder / "params.json").write_text(json.dumps(dict(name="Voice", modelFile=model, voiceChangerType="RVC")))
            (folder / model).write_bytes(b"test")
        slots = self.command("engines", "slots")["slots"]
        self.assertEqual(slots, [dict(slot=3, name="Voice", format="ONNX"), dict(slot=5, name="Voice", format="PTH")])

    def test_changed_panel_settings_block_start_before_host_launch(self):
        self.command("lan", "set", "--ip", "off", "--port", "19000")
        args = vcctl._parser().parse_args(["host", "run", "--port", "18888",
                                          "--expect-listener", "18888,off,0"])
        with patch.object(vcctl, "_host") as start, self.assertRaisesRegex(RuntimeError, "settings changed"):
            vcctl._run(self.data, args)
        start.assert_not_called()

    def test_rmvpe_detector_uses_exactly_its_own_weight(self):
        names = ["hubert_base.pt", "rmvpe.onnx", "rmvpe.pt"]
        settings = self.data / "server/stored_setting.json"
        settings.parent.mkdir(parents=True)
        for config, needed in (({}, ["rmvpe.onnx"]), ({"f0Detector": "rmvpe"}, ["rmvpe.pt"]),
                               ({"f0Detector": "dio"}, []), ({"rvcBackend": "official"}, ["rmvpe.pt"])):
            settings.write_text(json.dumps(config))
            options = vcctl._resource_options(self.data, names)
            self.assertEqual(options["missing_resources"], ["hubert_base.pt", *needed])
            self.assertEqual(set(options["optional_resources"]), set(names[1:]) - set(needed))

    def test_resource_group_preflight_and_offline_mode(self):
        from scripts import downloads, offline
        names = ["content_vec_500.onnx", "rmvpe.onnx"]
        args = [names[0], "--also", names[1]]
        with patch.object(offline, "status", return_value={"resources": names}), \
                patch.object(downloads.httpx, "Client") as client:
            plans = self.command("resources", "plan", *args)["plans"]
            self.assertEqual([p["name"] for p in plans], names)
            self.command("resources", "install", *args, ok=False)
            self.command("resources", "install", *args, "--online", ok=False)
            self.command("resources", "plan", *args, "--also", names[0], ok=False)
            self.command("resources", "plan", *args, "--also", "rmvpe.pt", ok=False)
            self.command("resources", "install", *args, "--archive", "test", ok=False)
            client.assert_not_called()

    def test_resources_need_active_declaration_and_explicit_download(self):
        from scripts import downloads, offline
        with patch.object(downloads.httpx, "Client") as client:
            self.command("resources", "plan", "rmvpe.pt", ok=False)
            with patch.object(offline, "status", return_value={"resources": ["rmvpe.pt", "../../untrusted.pt"]}):
                self.command("resources", "plan", "hubert_base.pt", ok=False)
                self.command("resources", "plan", "../../untrusted.pt", ok=False)
                plan = self.command("resources", "plan", "rmvpe.pt")["plan"]
                self.assertEqual(plan["download_bytes"], 181184272)
                self.command("resources", "install", "rmvpe.pt", ok=False)
                self.command("resources", "install", "rmvpe.pt", "--online", ok=False)
                target = Path(plan["path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"user file")
                self.command("resources", "install", "rmvpe.pt", ok=False)
                self.assertEqual(target.read_bytes(), b"user file")
            client.assert_not_called()

    def test_missing_and_read_only_diagnostics(self):
        result = self.command("doctor")
        self.assertEqual(result["component"]["version"], "")
        self.assertEqual(result["missing_resources"], [])
        self.assertFalse(self.data.exists())
        self.assertFalse(self.command("components", "scan", "--path", self.data)["packages"])
        self.command("operations", "wait", "--id", "../outside", ok=False)

    def test_tool_management_keeps_offline_and_online_exclusive(self):
        from scripts import downloads
        with patch.object(downloads, "install_uv", return_value={"source": "archive"}) as install:
            self.command("tools", "install", "uv", "--online", ok=False)
            install.assert_not_called()
            archive = self.data / "uv.zip"
            result = self.command("tools", "install", "uv", "--archive", archive)
            self.assertEqual(result["tool"]["source"], "archive")
            from scripts.download_sources import Network
            install.assert_called_once_with(vcctl.ROOT, self.data, archive=archive, online=False, network=Network())
            install.side_effect = KeyboardInterrupt()
            self.assertEqual(self.command("tools", "install", "uv", ok=False)["code"], "CANCELLED")

    def test_install_receipt_and_plan_scope(self):
        path = self.data / "my plan.json"
        package = self.data / "trusted.zip"
        plan = {"path": str(package), "version": "1.2.3", "size": 32, "sha256": "a" * 64}
        with patch.object(vcctl.offline, "plan", return_value=plan):
            cmd = ("install", "plan", "--package", package, "--out", path)
            self.command(*cmd, "--sha256", "b" * 64, ok=False)
            self.assertFalse(path.exists())
            self.command(*cmd)
            self.command(*cmd, ok=False)
        with patch.object(vcctl, "_activate", return_value={"version": "1.2.3"}) as activate:
            first = self.command("install", "apply", "--plan", path)
            activate.assert_called_once_with(vcctl.ROOT, self.data, plan)
            self.assertEqual(self.command("operations", "wait", "--id", first["operation_id"]), first)
            self.assertEqual(first["checks"]["model_test_passed"], "not_run")
            self.data = self.data / "other"
            self.command("install", "apply", "--plan", path, ok=False)
            self.assertEqual(activate.call_count, 1)

    def test_plan_checks_both_digests_and_plugin_resources(self):
        plan = {"sha256": "b" * 64, "runtime": {"sha256": "c" * 64}, "runtime_state": "available",
                "resources": ["a.pt", "b.pt"]}
        target = self.data / "resources/pretrain/a.pt"
        target.parent.mkdir(parents=True)
        target.touch()
        with patch.object(vcctl.offline, "plan", return_value=plan):
            command = ("install", "plan", "--package", "a.zip", "--runtime", "b.zip", "--sha256", "b" * 64)
            self.command(*command, "--runtime-sha256", "a" * 64, ok=False)
            result = self.command(*command, "--runtime-sha256", "c" * 64)
        self.assertEqual(result["missing_resources"], ["b.pt"])

    def test_failed_operation_keeps_failure_status(self):
        with patch.object(vcctl, "_activate", side_effect=RuntimeError("Worker failed")):
            result = self.command("rollback", ok=False)
        again = self.command("operations", "wait", "--id", result["operation_id"], ok=False)
        self.assertEqual(again["message"], "Worker failed")
        self.assertEqual(again["phase"], "failed")

    def test_background_failure_is_observable_and_foreground_needs_input(self):
        path = self.data / "broken-plan.json"
        vcctl._write(path, {"data_dir": str(self.data), "plan": {}})
        self.command("install", "apply", "--plan", path, "--background", "--uv", "uv.exe", ok=False)
        response = self.command("install", "apply", "--plan", path, "--background",
                                "--uv", self.data / "uv.exe", "--python", self.data / "python.exe")
        self.assertEqual(response["phase"], "running")
        result = self.command("operations", "wait", "--id", response["operation_id"], "--timeout", 5, ok=False)
        self.assertEqual(result["code"], "ACTIVATION_FAILED")
        self.assertIn("host start", self.command("host", "run", ok=False)["message"])

    def test_stop_checks_live_instance(self):
        path = vcctl._owner(self.data, 12345)
        vcctl._write(path, {"instance": "a"})
        with patch.object(vcctl, "_status", return_value={"instance_id": "b"}):
            result = self.command("host", "stop", "--port", 12345, ok=False)
        self.assertIn("not owned", result["message"])
        self.assertEqual(list(path.parent.glob("stop-*")), [])

    def test_host_only_and_exclusive_data(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (self.data / "server").mkdir(parents=True)
        (self.data / "server/worker.json").write_text("invalid")
        info = self.command("host", "start", "--port", port)["status"]
        try:
            self.assertEqual(info["worker"]["state"], "absent")
            self.assertEqual(self.command("host", "status", "--port", port)["status"]["instance_id"],
                             info["instance_id"])
            self.command("verify", "--port", port, ok=False)
            with self.assertRaises((OSError, RuntimeError)), vcctl.offline.lock(self.data):
                self.fail("active Host must reserve its data directory")
        finally:
            self.command("host", "stop", "--port", port)
        with vcctl.offline.lock(self.data):
            self.assertFalse(vcctl._owner(self.data, port).exists())
        # Windows refuses the move while background.log is still open.
        self.data.rename(self.data.with_name("moved after shutdown"))
