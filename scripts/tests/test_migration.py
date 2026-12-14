"""Migration excludes user state and reuses the installer's verification and probe."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import bundle, offline, vcctl
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split


class Migration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "one"
        self.target = self.root / "two"
        self.export = self.root / "offline.zip"
        self.engine, self.runtime = self.root / "engine.zip", self.root / "runtime.zip"
        archive(self.engine, split())
        archive(self.runtime, split("runtime"))
        self.install()

    def install(self):
        plan = offline.plan(self.data, self.engine, runtime=self.runtime)
        offline.apply(self.data, plan, lambda p: None)

    def test_move_deduplicate_and_reprobe(self):
        for name in ("server/stored_setting.json", "state/downloads.json", "resources/pretrain/private.pt",
                     "recordings/test.wav", ".agent-workspace/personal"):
            path = self.data / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"private")
        result = bundle.export(self.data, self.export)
        with zipfile.ZipFile(self.export) as z:
            names = {n for n in z.namelist() if n.startswith("objects/")}
            entries = [json.loads(z.read(k + "/files.json")) for k in ("engine", "runtime")]
            self.assertLess(len(names), sum(map(len, entries)))
            self.assertNotIn(b"private", [z.read(n) for n in names])
            self.assertNotIn(str(self.root), z.read("bundle.lock").decode())
        checked = []
        installed = bundle.restore(self.target, self.export, checked.append, digest=result["sha256"])
        self.assertEqual(installed["version"], "1.0.0")
        self.assertEqual(checked, [offline.active(self.target, verify=True)])
        self.assertFalse((self.target / "server/stored_setting.json").exists())
        with self.assertRaises(ValueError):
            bundle.export(self.data, self.export)

    def test_tamper_and_hidden_files(self):
        bundle.export(self.data, self.export)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            bundle.restore(self.target, self.export, self.fail, digest="a" * 64)
        with zipfile.ZipFile(self.export) as z:
            original = {n: z.read(n) for n in z.namelist()}
        obj = next(n for n in original if n.startswith("objects/") and original[n])
        for changes in ({obj: b"x" * len(original[obj])}, {"../test": b"secret"}):
            archive(self.export, {**original, **changes})
            with self.assertRaises(ValueError):
                bundle.restore(self.target, self.export, self.fail)
            self.assertIsNone(offline.active(self.target))

    def test_untracked_plugin_files_block_export(self):
        (offline.active(self.data) / "user.wav").write_bytes(b"private")
        with self.assertRaises(ValueError):
            bundle.export(self.data, self.export)
        self.assertFalse(self.export.exists())

    def test_probe_failure_preserves_previous_installation(self):
        bundle.export(self.data, self.export)
        def fail(path):
            raise RuntimeError("probe failed")
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            bundle.restore(self.target, self.export, fail)
        self.assertIsNone(offline.active(self.target))

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            vcctl.main([*map(str, args), "--json", "--data-dir", str(self.data)])
        return json.loads(output.getvalue())

    def test_manual_settings_and_cancel(self):
        self.assertFalse(self.cli("settings", "set", "--mode", "proxy")["ok"])
        net = self.cli("settings", "set", "--mode", "proxy", "--proxy", "http://localhost:7890")["settings"]
        self.assertEqual(self.cli("settings", "get")["settings"], net)
        cancel = self.root / "cancel"
        cancel.touch()
        progress = self.root / "progress"
        with patch("httpx.Client") as client:
            self.assertEqual(self.cli("tools", "fetch", "python", "--online", "--cancel-file", cancel,
                                      "--progress-file", progress)["code"], "CANCELLED")
            client.assert_not_called()
        self.assertEqual(json.loads(progress.read_bytes()), {"current": 0, "total": 0})
        self.assertFalse(self.cli("doctor", "--quick")["verified"])
        self.assertTrue(self.cli("doctor")["verified"])
