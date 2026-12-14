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

    def test_missing_and_read_only_diagnostics(self):
        result = self.command("doctor")
        self.assertEqual(result["component"]["version"], "")
        self.assertEqual(result["missing_resources"], [])
        self.assertFalse(self.data.exists())
        self.assertFalse(self.command("components", "scan", "--path", self.data)["packages"])
        self.command("operations", "wait", "--id", "../outside", ok=False)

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
