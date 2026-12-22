"""Offline engine selection and rollback. Payloads and probes are inert."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import engines, offline
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split


def official(version="1.0.0", *, entry="official_worker.py"):
    worker = {"engine_id": "rvc-official", "entry": entry}
    return split(version=version, engine="rvc-official", files={
        "server/worker.json": json.dumps(worker).encode(),
        "server/official_worker.py": b"# mock",
        "server/voice_changer/RVC/backend/upstream.py": b"# mock",
        "third_party/rvc/UPSTREAM.md": b"test",
        "third_party/rvc/vendor-manifest.json": b"{}",
        "third_party/rvc/infer/rtrvc.py": b"# mock",
    })


class EngineLifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data = self.root / "portable"
        self.runtime = archive(self.root / "env.zip", split("runtime"))

    def install(self, package):
        path = archive(self.root / "package.zip", package)
        plan = offline.plan(self.data, path, root=self.root)
        return offline.apply(self.data, plan, Mock())

    def test_shared_runtime_separate_rollback_after_move(self):
        first = self.install(split())
        self.runtime.unlink()
        (self.data / "server").mkdir()
        offline._settings(self.data).write_bytes(b"vcc one")
        self.install(split(version="2.0.0"))
        offline._settings(self.data).write_bytes(b"vcc two")
        result = self.install(official())
        self.assertFalse(result["can_rollback"])
        self.assertEqual(result["runtime_id"], first["runtime_id"])
        self.assertEqual(offline.engine_id(offline.active(self.data)), "rvc-official")
        offline._settings(self.data, "rvc-official").write_bytes(b"official one")
        self.install(official("2.1.0"))
        offline._settings(self.data, "rvc-official").write_bytes(b"official two")
        self.data = self.data.rename(self.root / "日本語 転送")
        self.assertEqual([(r["engine_id"], r["active"], r["can_rollback"])
                          for r in engines.list_engines(self.data)],
                         [("rvc-official", True, True), ("vcc", False, True)])
        self.assertEqual(engines.select_engine(self.data, "vcc", Mock())["version"], "2.0.0")
        self.assertEqual(offline.rollback(self.data, Mock()), first | {"can_rollback": True})
        self.assertEqual(offline._settings(self.data).read_bytes(), b"vcc one")
        self.assertEqual(offline._settings(self.data, "rvc-official").read_bytes(), b"official two")
        self.assertEqual(engines.select_engine(self.data, "rvc-official", Mock())["version"], "2.1.0")
        self.assertEqual(offline.rollback(self.data, Mock())["version"], "1.0.0")
        self.assertEqual(offline._settings(self.data, "rvc-official").read_bytes(), b"official one")
        self.assertEqual(offline._settings(self.data).read_bytes(), b"vcc one")

    def test_only_legacy_bundles_beatrice_open(self):
        from scripts.build_offline import plugin_files, hybrid_files
        legacy = {name for name, *_ in plugin_files()}
        official = {name for name, *_ in plugin_files(official=True)}
        hybrid = {name for name, *_ in hybrid_files()}
        for name in ("rvcn.py", "native.py"):
            path = "server/voice_changer/RVC/backend/" + name
            self.assertIn(path, legacy)
            self.assertNotIn(path, official | hybrid)
        for path in ("server/voice_changer/Beatrice/open_stream.py", "server/voice_changer/Beatrice/open_network.py",
                     "server/model_converter/beatrice/network.py"):
            self.assertIn(path, legacy)
            self.assertNotIn(path, official | hybrid)
        self.assertIn("server/model_converter/beatrice/portable.py", hybrid)

    def test_vcc3_cannot_install_without_native_code(self):
        with self.assertRaises(ValueError):
            self.install(split(version="3.0.0"))

    def test_inactive_upgrade_and_rollback_preserve_active_engine(self):
        self.install(official())
        (self.data / "server").mkdir()
        settings = offline._settings(self.data, "rvc-official")
        settings.write_bytes(b"before")
        active = self.install(split())
        self.assertEqual(self.install(official("2.0.0")), active)
        settings.write_bytes(b"after")
        def row():
            return next(e for e in engines.list_engines(self.data) if not e["active"])
        self.assertEqual(row()["previous_version"], "1.0.0")
        with patch.object(offline, "_publish", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                offline.rollback(self.data, Mock(), "rvc-official")
        self.assertEqual(settings.read_bytes(), b"after")
        self.assertEqual(row()["version"], "2.0.0")
        self.assertEqual(offline.rollback(self.data, Mock(), "rvc-official"), active)
        self.assertEqual(row()["version"], "1.0.0")
        self.assertEqual(settings.read_bytes(), b"before")
        self.assertEqual(offline.rollback(self.data, Mock(), "rvc-official"), active)
        self.assertEqual(row()["version"], "2.0.0")
        self.assertEqual(settings.read_bytes(), b"after")

    def test_installed_selection_defers_runtime_to_start(self):
        self.install(split())
        self.install(official())
        with patch.object(offline, "_activate", side_effect=AssertionError("unexpected probe")):
            engines.select_engine(self.data, "vcc")
        plugin = offline.active(self.data, verify=True)
        self.assertEqual(offline.engine_id(plugin), "vcc")
        engines.select_engine(self.data, "rvc-official")
        (plugin / "server/vcc_worker.py").write_bytes(b"# damaged")
        with self.assertRaisesRegex(ValueError, "checksum|unexpected"):
            engines.select_engine(self.data, "vcc")
        self.assertEqual(offline.engine_id(offline.active(self.data)), "rvc-official")

    def test_old_vcc_receipt_and_failed_switch(self):
        self.install(split())
        state = offline._state(self.data)
        legacy = offline.active(self.data)
        del state["current"]["engine_id"]
        offline._save(legacy.parent / "receipt.json", state["current"])
        offline._save(self.data / "state/active.json", state)
        self.assertEqual(offline.engine_id(offline.active(self.data)), "vcc")
        installed = self.install(official())
        probe = Mock(side_effect=RuntimeError("startup failed"))
        with self.assertRaisesRegex(RuntimeError, "startup failed"):
            engines.select_engine(self.data, "vcc", probe)
        probe.assert_called_once_with(legacy)
        self.assertEqual(offline.status(self.data), installed)
        with offline.lock(self.data):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                engines.select_engine(self.data, "vcc", Mock())
            with self.assertRaisesRegex(RuntimeError, "busy"):
                engines.uninstall_engine(self.data, "vcc")
        (legacy / "server/vcc_worker.py").write_bytes(b"# fake")
        with self.assertRaisesRegex(ValueError, "checksum"):
            engines.select_engine(self.data, "vcc", Mock())
        self.assertEqual(offline.status(self.data), installed)

    def test_uninstall_keeps_shared_runtime_and_user_data(self):
        self.install(split())
        self.install(official())
        self.install(official("2.0.0"))
        worker = offline.worker_python(offline.active(self.data))
        model = self.data / "server/model_dir/0/test.pth"
        model.parent.mkdir(parents=True)
        model.write_bytes(b"user")
        with self.assertRaisesRegex(RuntimeError, "Select"):
            engines.uninstall_engine(self.data, "rvc-official")
        engines.select_engine(self.data, "vcc", Mock())
        self.assertEqual(engines.uninstall_engine(self.data, "rvc-official")["engine_id"], "vcc")
        self.assertEqual(len(list((self.data / "plugins").iterdir())), 1)
        self.assertEqual(offline.worker_python(offline.active(self.data, verify=True)), worker)
        engines.uninstall_engine(self.data, "vcc")
        self.assertEqual(engines.list_engines(self.data), [])
        self.assertIsNone(offline.active(self.data))
        self.assertEqual(model.read_bytes(), b"user")
        self.assertTrue(worker.is_file())

    def test_mismatched_worker_and_unknown_engines_are_not_selected(self):
        self.install(split())
        for files in (official(entry="vcc_worker.py"), split(engine="unknown"), split(engine="rvc-official")):
            with self.assertRaises(ValueError):
                self.install(files)
        self.assertEqual(offline.status(self.data)["engine_id"], "vcc")
        self.assertEqual(len(engines.list_engines(self.data)), 1)
