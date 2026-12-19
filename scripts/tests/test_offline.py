"""VCC package validation, activation and recovery, without executing payloads."""

from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "offline.py"
spec = importlib.util.spec_from_file_location("offline", SCRIPT)
offline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(offline)


def package(version="1.0.0", extra=None, **changes):
    data = {
        "server/worker.json": b"{}",
        "server/vcc_worker.py": b"raise AssertionError('not executable')",
        "runtime/python.exe": version.encode(),
        "third_party/rvc/LICENSE": b"license",
        **(extra or {}),
    }
    files = {key: dict(size=len(value), sha256=sha256(value).hexdigest()) for key, value in data.items()}
    index = json.dumps(files).encode()
    manifest = dict(offline.COMPATIBLE, version=version, files_sha256=sha256(index).hexdigest())
    manifest.update(changes)
    return {"manifest.json": json.dumps(manifest).encode(), "files.json": index,
            **{"payload/" + key: value for key, value in data.items()}}


def archive(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as output:
        for name, content in files.items():
            output.writestr(name, content)
    return path


def unpack(path, files):
    for name, content in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return path


class OfflineTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute() / "portable 日本語"
        self.root.mkdir()
        self.data = self.root / "other data"
        self.settings = self.data / "server/stored_setting.json"
        self.one = archive(self.root / "any name.zip", package())

    def install(self, path, probe=lambda plugin: None):
        planned = offline.plan(self.data, path)
        return offline.apply(self.data, json.loads(json.dumps(planned)), probe)

    def test_parallel_inventory_hashes_all_sizes_and_same_size_edits(self):
        root = self.root / "環境"
        root.mkdir()
        expected = {}
        for i, size in enumerate([0, 262143, 262144, 1048576, 1048577] + [17] * 512):
            data = bytes([i % 256]) * size
            name = f"{i}.bin"
            (root / name).write_bytes(data)
            expected[name] = dict(size=size, sha256=sha256(data).hexdigest())
        progress = Mock()
        self.assertEqual(offline._inventory(root, progress), expected)
        progress.assert_called()
        for i in (1, 3):
            with (root / f"{i}.bin").open("r+b") as stream:
                stream.write(b"x")
        changed = offline._inventory(root)
        self.assertEqual({name for name in expected if changed[name] != expected[name]},
                         {"1.bin", "3.bin"})

    def test_scan_is_manifest_only_and_skips_partial_candidates(self):
        folder = self.root / "packages"
        unpack(folder / "example", {"manifest.json": package("2.0.0")["manifest.json"]})
        archive(folder / "ignore.zip.partial", package())
        archive(folder / "voice-changer-launcher-windows-x64.zip", {"vcctl.bat": b"launcher"})
        archive(folder / "unsupported.ZIP", package(ipc=7))
        rows = {Path(item["path"]).name: item for item in offline.scan(self.root)}
        self.assertEqual(set(rows), {"example", self.one.name, "unsupported.ZIP"})
        self.assertEqual(rows["example"]["version"], "2.0.0")
        self.assertTrue(rows["unsupported.ZIP"]["error"])
        self.assertFalse(self.data.exists())

    def test_plan_hashes_archive_or_directory_manifest(self):
        planned = offline.plan(self.data, self.one)
        self.assertEqual(planned["sha256"], sha256(self.one.read_bytes()).hexdigest())
        path = unpack(self.root / "folder", package())
        directory = offline.plan(self.data, path)
        self.assertEqual(directory["sha256"], sha256((path / "manifest.json").read_bytes()).hexdigest())
        self.assertGreater(planned["size"], 0)
        self.assertEqual(planned["size"], directory["size"])
        self.assertFalse(self.data.exists())

    def test_invalid_metadata_and_payload_inventory(self):
        cases = [package(format=True), package(config_schema=2), package(platform="linux"),
                 package(version="../../"), package(weights=0), package(extra_key="x"),
                 package(files_sha256="0" * 64), dict(package(), unexpected=b"outside"),
                 {**package(), "payload/extra": b"unexpected"},
                 {**package(), "payload/runtime/python.exe": b"wrong size"}]
        missing = package()
        del missing["payload/runtime/python.exe"]
        duplicate = package()
        duplicate["manifest.json"] = b'{"format":1,' + duplicate["manifest.json"][1:]
        for files in cases + [missing, duplicate]:
            with self.subTest(files=files), self.assertRaises(ValueError):
                offline.plan(self.data, archive(self.one, files))

    def test_reject_windows_aliases_traversal_and_links(self):
        for name in ("../x", "a/./b", "C:/x", "//share", "a\\b", "bad:name", "b /a", "b./a",
                     "aux.txt", "a/COM1", "LPT².dat", "Runtime/Python.EXE"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                offline.plan(self.data, archive(self.one, package(extra={name: b"x"})))
        files = package()
        link = zipfile.ZipInfo("payload/runtime/python.exe")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        files[link] = files.pop(link.filename)
        with self.assertRaises(ValueError):
            offline.plan(self.data, archive(self.one, files))

    def test_reject_zip_or_directory_changed_after_planning(self):
        probe = Mock()
        plan = offline.plan(self.data, self.one)
        archive(self.one, package("2.0.0"))
        with self.assertRaises(ValueError):
            offline.apply(self.data, plan, probe)
        folder = unpack(self.root / "folder", package())
        plan = offline.plan(self.data, folder)
        (folder / "payload/runtime/python.exe").write_bytes(b"2.0.0")
        with self.assertRaisesRegex(ValueError, "checksum"):
            offline.apply(self.data, plan, probe)
        probe.assert_not_called()
        self.assertIsNone(offline.active(self.data))

    def test_reject_tampered_payload_even_when_archive_digest_matches(self):
        files = package()
        files["payload/runtime/python.exe"] = b"2.0.0"
        probe = Mock()
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.install(archive(self.one, files), probe)
        probe.assert_not_called()

    def test_disk_full_before_staging(self):
        with patch.object(offline.shutil, "disk_usage", return_value=Mock(free=0)):
            with self.assertRaisesRegex(RuntimeError, "disk space"):
                self.install(self.one)
        self.assertFalse(list((self.data / "plugins").iterdir()))

    def test_nonblocking_exclusive_lock_across_processes(self):
        with offline.lock(self.data):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                self.install(self.one)
            with self.assertRaisesRegex(RuntimeError, "busy"):
                offline.rollback(self.data, Mock())
            run = subprocess.run(
                [sys.executable, "-B", "-c",
                 "from pathlib import Path\nimport offline, sys\nwith offline.lock(Path(sys.argv[1])): pass",
                 str(self.data)], cwd=SCRIPT.parent, capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b"component busy", run.stderr)
        self.assertEqual(self.install(self.one)["version"], "1.0.0")

    def test_probe_failure_preserves_active_configuration_and_previous_version(self):
        self.assertEqual(offline.status(self.data)["version"], "")
        with self.assertRaises(RuntimeError):
            offline.rollback(self.data, Mock())
        probe = Mock(side_effect=RuntimeError("worker failed"))
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            self.install(self.one, probe)
        self.assertIsNone(offline.active(self.data))
        self.assertFalse(list((self.data / "plugins").iterdir()))
        self.assertFalse(self.install(self.one)["can_rollback"])
        self.settings.parent.mkdir()
        self.settings.write_bytes(b"original")
        old = offline.active(self.data)

        def fail(plugin):
            self.assertEqual(offline.active(self.data), old)
            self.assertNotEqual(plugin, old)
            self.settings.write_bytes(b"changed")
            raise RuntimeError("probe error")

        with self.assertRaisesRegex(RuntimeError, "probe error"):
            self.install(archive(self.one, package("2.0.0")), fail)
        self.assertEqual(self.settings.read_bytes(), b"original")
        self.assertEqual(offline.active(self.data), old)
        self.assertFalse(offline.status(self.data)["can_rollback"])
        self.assertEqual(list((self.data / "plugins").iterdir()), [old.parent])

    def test_repeated_installation_avoids_duplicate_copy_and_preserves_rollback(self):
        self.install(self.one)
        two = archive(self.one, package("2.0.0"))
        self.install(two)
        with patch.object(offline._Package, "verify") as copy:
            with self.assertRaisesRegex(RuntimeError, "already installed"):
                self.install(two)
        copy.assert_not_called()
        self.assertEqual(offline.rollback(self.data, Mock())["version"], "1.0.0")

    def test_missing_runtime_can_be_reinstalled_from_same_package(self):
        self.install(self.one)
        (offline.active(self.data) / "runtime/python.exe").unlink()
        self.assertFalse(self.install(self.one)["can_rollback"])
        self.assertTrue((offline.active(self.data) / "runtime/python.exe").is_file())

    def test_manual_config_after_crash_is_preserved(self):
        self.install(self.one)
        self.settings.parent.mkdir()
        self.settings.write_bytes(b"manual edit")
        record = offline._state(self.data)
        offline._save(self.data / "state/pending.json", {
            "current": record["current"], "settings": None, "target": sha256(b"old").hexdigest()})
        with offline.lock(self.data):
            self.assertEqual(self.settings.read_bytes(), b"manual edit")

    def test_late_failure_does_not_delete_committed_plugin(self):
        with patch.object(offline, "status", side_effect=RuntimeError("late failure")):
            with self.assertRaisesRegex(RuntimeError, "late failure"):
                self.install(self.one)
        self.assertTrue((offline.active(self.data) / "runtime/python.exe").is_file())

    def test_replaced_candidate_directory_is_not_deleted(self):
        def replace(plugin):
            plugin.parent.rename(plugin.parent.with_name("moved"))
            plugin.parent.mkdir()
            (plugin.parent / "other").write_text("preserve")
            raise RuntimeError("probe failed")

        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            self.install(self.one, replace)
        self.assertEqual(len(list((self.data / "plugins").glob("*/other"))), 1)

    def test_update_rollback_restores_exact_settings_and_preserves_models(self):
        self.install(self.one)
        initial = offline.active(self.data)
        model = self.data / "server/model_dir/voice/weights"
        model.parent.mkdir(parents=True)
        model.write_bytes(b"model")
        self.settings.write_bytes(b'{"first": 1}\r\n')
        two = unpack(self.root / "folder", package("2.0.0"))
        result = self.install(two)
        self.assertTrue(result["can_rollback"])
        self.assertEqual(result["version"], "2.0.0")
        updated = offline.active(self.data)
        self.settings.write_bytes(b"second")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            offline.rollback(self.data, Mock(side_effect=RuntimeError("failed")))
        self.assertEqual(offline.active(self.data), updated)
        self.assertEqual(self.settings.read_bytes(), b"second")
        restored = offline.rollback(self.data, lambda path: self.assertEqual(path, initial))
        self.assertEqual(restored["version"], "1.0.0")
        self.assertEqual(offline.active(self.data), initial)
        self.assertEqual(self.settings.read_bytes(), b'{"first": 1}\r\n')
        offline.rollback(self.data, Mock())
        self.assertEqual(offline.active(self.data), updated)
        self.assertEqual(self.settings.read_bytes(), b"second")
        self.assertEqual(model.read_bytes(), b"model")

    def test_rollback_to_absent_settings_and_verify_old_installation(self):
        self.install(self.one)
        old = offline.active(self.data)
        self.install(archive(self.one, package("2.0.0")))
        self.settings.parent.mkdir()
        self.settings.write_bytes(b"new")
        executable = old / "runtime/python.exe"
        executable.write_bytes(b"alter")
        probe = Mock()
        with self.assertRaisesRegex(ValueError, "checksum"):
            offline.rollback(self.data, probe)
        probe.assert_not_called()
        self.assertEqual(self.settings.read_bytes(), b"new")
        executable.write_bytes(b"1.0.0")
        offline.rollback(self.data, probe)
        self.assertFalse(self.settings.exists())

    def test_recovery_after_interrupted_rollback_before_and_after_commit(self):
        self.install(self.one)
        self.settings.parent.mkdir()
        self.settings.write_bytes(b"first")
        self.install(archive(self.one, package("2.0.0")))
        self.settings.write_bytes(b"second")
        save = offline._save

        def crash_before_commit(path, record):
            if path.name == "active.json":
                raise RuntimeError("simulated exit")
            save(path, record)

        for committed in (False, True):
            # Simulate exiting before the journal is consumed.
            with patch.object(offline, "_recover", side_effect=[None, RuntimeError("exit")]), \
                 patch.object(offline, "_save", side_effect=save if committed else crash_before_commit):
                with self.assertRaisesRegex(RuntimeError, "exit"):
                    offline.rollback(self.data, Mock())
            self.assertEqual(self.settings.read_bytes(), b"first")
            with offline.lock(self.data):
                self.assertEqual(self.settings.read_bytes(), b"first" if committed else b"second")
                self.assertEqual(offline.status(self.data)["version"], "1.0.0" if committed else "2.0.0")
            self.assertFalse((self.data / "state/pending.json").exists())


if __name__ == "__main__":
    unittest.main()
