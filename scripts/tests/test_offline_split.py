"""Offline v2 package lifecycle with independent runtime and engine versions."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from scripts import offline, vcctl
from scripts.tests.test_offline import archive, unpack, package
from scripts.tests.test_offline_tools import make_wheel


def split(kind="engine", version="1.0.0", *, lock=b"lock", revision="1", files=None, **changes):
    payload = {offline.LOCK_FILE: lock}
    manifest = dict(offline.COMPATIBLE, format=2, version=version, kind=kind,
                    runtime=dict(python="3.12.14", revision=revision, lock_sha256=sha256(lock).hexdigest()))
    if kind == "engine":
        payload.update({"server/worker.json": b"{}", "server/vcc_worker.py": b"# mock",
                        "third_party/rvc/LICENSE": b"test"})
        manifest.update(resources=["extra.pt"], wheels=False)
    else:
        payload["runtime/python.exe"] = version.encode()
    payload.update(files or {})
    index = json.dumps({k: dict(size=len(v), sha256=sha256(v).hexdigest())
                        for k, v in payload.items()}).encode()
    manifest.update(files_sha256=sha256(index).hexdigest(), **changes)
    return {"manifest.json": json.dumps(manifest).encode(), "files.json": index,
            **{"payload/" + k: v for k, v in payload.items()}}


class SplitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "test 日本"
        self.root.mkdir()
        self.data = self.root / "data"
        self.engine = archive(self.root / "engine.zip", split())
        self.runtime = archive(self.root / "environment.zip", split("runtime", "7.1.0"))

    def plan(self, **kwargs):
        return offline.plan(self.data, self.engine, root=self.root, **kwargs)

    def apply(self, probe=None):
        return offline.apply(self.data, json.loads(json.dumps(self.plan())), probe or Mock())

    def row(self):
        return next(p for p in offline.scan(self.root, self.data, self.engine) if p["path"] == str(self.engine))

    def test_manual_siblings_conflict_and_explicit_selection(self):
        other = self.root / "outside"
        other.mkdir()
        self.engine = self.engine.rename(other / "other.zip")
        self.runtime = self.runtime.rename(other / "other-env.zip")
        self.assertEqual(self.row()["runtime_path"], str(self.runtime))
        self.assertEqual(self.plan()["runtime"]["path"], str(self.runtime))
        unpack(self.root / "different", split("runtime", "3.0.0"))
        self.assertEqual(self.row()["runtime_state"], "conflict")
        with self.assertRaisesRegex(ValueError, "--runtime"):
            self.plan()
        self.assertEqual(self.plan(runtime=self.runtime)["runtime"]["version"], "7.1.0")
        with self.assertRaisesRegex(ValueError, "engine"):
            offline.plan(self.data, self.runtime)
        self.assertFalse(self.data.exists())

    def test_manifest_and_lock_mismatch(self):
        for variant in (dict(revision="2"), dict(lock=b"changed")):
            archive(self.runtime, split("runtime", **variant))
            self.assertEqual(self.row()["runtime_state"], "missing")
            with self.assertRaisesRegex(ValueError, "Missing"):
                self.plan()
            with self.assertRaisesRegex(ValueError, "does not match"):
                self.plan(runtime=self.runtime)
        for bad in (dict(files={offline.LOCK_FILE: b"changed"}), dict(resources=["../x"]),
                    dict(files={"runtime/python.exe": b"x"}), dict(wheels=True)):
            archive(self.engine, split(**bad))
            with self.assertRaises(ValueError):
                self.plan(runtime=self.runtime)

    def test_post_plan_replacement_and_payload_corruption(self):
        planned = self.plan()
        files = split("runtime")
        files["payload/runtime/python.exe"] = b"0.0.0"
        archive(self.runtime, files)
        probe = Mock()
        with self.assertRaisesRegex(ValueError, "changed"):
            offline.apply(self.data, planned, probe)
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.apply(probe)
        probe.assert_not_called()
        self.assertFalse(list((self.data / "envs").iterdir()))
        self.assertFalse(list((self.data / "plugins").iterdir()))

    def test_shared_runtime_and_v1_rollback(self):
        v1 = archive(self.root / "v1.zip", package())
        offline.apply(self.data, offline.plan(self.data, v1), Mock())
        first = self.apply()
        plugin = offline.active(self.data, verify=True)
        worker = offline.worker_python(plugin)
        self.assertEqual(worker, self.data / "envs" / first["runtime_id"] / "p/runtime/python.exe")
        self.assertFalse((plugin / "runtime").exists())
        self.assertEqual(vcctl._command(self.data / "scratch", plugin, 1234, "test")[-1], str(worker))
        self.assertEqual(first["resources"], ["extra.pt"])
        self.assertEqual(offline.rollback(self.data, Mock())["resources"], list(offline.V1_RESOURCES))
        self.assertEqual(offline.rollback(self.data, Mock())["runtime_id"], first["runtime_id"])
        archive(self.engine, split(version="2.0.0"))
        self.runtime.unlink()
        self.assertEqual(self.plan()["runtime_state"], "reused")
        self.assertEqual(self.apply()["runtime_id"], first["runtime_id"])
        self.assertEqual(len(list((self.data / "envs").iterdir())), 1)
        worker.write_bytes(b"0.0.0")
        for action in (lambda: offline.active(self.data, verify=True),
                       lambda: offline.rollback(self.data, Mock()), self.apply_next):
            with self.assertRaisesRegex(ValueError, "checksum"):
                action()
        self.assertEqual(offline.status(self.data)["version"], "2.0.0")
        worker.unlink()
        archive(self.runtime, split("runtime", "7.1.0"))
        self.assertFalse(self.apply()["can_rollback"])

    def apply_next(self):
        # This fixture exercises corrupt runtime reuse without the V3 native payload.
        archive(self.engine, split(version="2.0.1"))
        self.apply()

    def test_explicit_runtime_repairs_invalid_files_without_republishing_damage(self):
        first = self.apply()
        worker = offline.worker_python(offline.active(self.data))
        worker.write_bytes(b"invalid")
        plan = self.plan(runtime=self.runtime)
        restored = offline.apply(self.data, plan, Mock())
        self.assertNotEqual(restored["runtime_id"], first["runtime_id"])
        self.assertFalse(restored["can_rollback"])
        self.assertEqual(offline.worker_python(offline.active(self.data, verify=True)).read_bytes(), b"7.1.0")

    def test_failed_probe_preserves_old_environment_then_rolls_back_across_revisions(self):
        first = self.apply()
        settings = self.data / "server/stored_setting.json"
        settings.parent.mkdir()
        settings.write_bytes(b"saved")
        archive(self.engine, split(version="2.0.0", revision="2"))
        archive(self.runtime, split("runtime", revision="2"))
        probe = Mock(side_effect=RuntimeError("failed"))
        with self.assertRaisesRegex(RuntimeError, "failed"):
            self.apply(probe)
        self.assertEqual(offline.status(self.data), first)
        self.assertEqual(len(list((self.data / "envs").iterdir())), 1)
        second = self.apply()
        self.assertNotEqual(first["runtime_id"], second["runtime_id"])
        settings.write_bytes(b"updated")
        self.assertEqual(offline.rollback(self.data, Mock())["runtime_id"], first["runtime_id"])
        self.assertEqual(settings.read_bytes(), b"saved")

    def test_binary_sharing_checks_the_donor_and_falls_back(self):
        env = self.root / "donor"
        payload = self.root / "candidate"
        key = "venv/Lib/site-packages/demo/lib/test.dll"
        old = env / "p" / key
        new = payload / key
        for file in (old, new):
            file.parent.mkdir(parents=True)
            file.write_bytes(b"a" * 1024**2)
        files = offline._inventory(payload)
        raw = json.dumps(files).encode()
        (env / offline.INDEX).write_bytes(raw)
        binding = dict(spec=dict(python="3.12.14"), digest=sha256(raw).hexdigest())

        def share(version="3.12.14"):
            offline._share_binaries([(env, binding)], payload, files, version)
            self.assertEqual(offline._inventory(payload), files)
            self.assertFalse(old.samefile(new))

        share("3.13.0")
        with patch.object(offline.os, "link", side_effect=OSError):
            share()
        old.write_bytes(b"b" * 1024**2)
        share()

    def test_distinct_environments_share_archives_and_large_binaries(self):
        from scripts import storage

        if not (offline.ROOT / ".runtime/uv/uv.exe").is_file():
            self.skipTest("local uv not installed")
        make_wheel(self.root)
        wheel = next(self.root.glob("*.whl"))
        with zipfile.ZipFile(wheel, "a") as package:
            package.writestr("vc_offline_test/lib/kernel.lib", b"k" * 1024**2)
            package.writestr("vc_offline_test/lib/private.lib", b"small")
        digest = sha256(wheel.read_bytes()).hexdigest()
        lock = f"vc-offline-test==1.0 --hash=sha256:{digest}".encode()
        self.runtime.unlink()
        roots = []
        for revision in ("1", "2", "3"):
            # A different lock is a different environment, even for an unchanged wheel.
            archive(self.engine, split(version=f"1.0.{revision}", revision=revision, lock=lock + b"\n" * int(revision),
                                       files={"wheels/" + wheel.name: wheel.read_bytes()}, wheels=True))
            item = self.apply()
            roots.append(self.data / "envs" / item["runtime_id"])
        retired, old, new = roots
        self.assertNotEqual(old, new)
        self.assertFalse((old / "p/venv").samefile(new / "p/venv"))
        package_dir = Path("p/venv/Lib/site-packages/vc_offline_test")
        for name in ("__init__.py", "lib/private.lib"):
            self.assertFalse((old / package_dir / name).samefile(new / package_dir / name))
        binary = package_dir / "lib/kernel.lib"
        self.assertTrue((old / binary).samefile(new / binary))
        self.assertTrue((old / "wheels" / wheel.name).samefile(new / "wheels" / wheel.name))
        self.assertTrue((retired / "wheels" / wheel.name).samefile(new / "wheels" / wheel.name))
        report = storage.manage(self.data)
        self.assertEqual(report["unused"], 2)
        storage.manage(self.data, report["token"], "unused")
        self.assertFalse(retired.exists())
        self.assertEqual((new / binary).read_bytes(), b"k" * 1024**2)
        self.assertEqual((new / "wheels" / wheel.name).read_bytes(), wheel.read_bytes())
        offline.rollback(self.data, lambda plugin: None)
        self.assertEqual(offline.status(self.data)["runtime_id"], old.name)

    def test_wheel_install_with_real_local_uv_and_reuse(self):
        digest = make_wheel(self.root)
        wheel = next(self.root.glob("*.whl"))
        lock = f"vc-offline-test==1.0 --hash=sha256:{digest}".encode()
        archive(self.engine, split(lock=lock, files={"wheels/" + wheel.name: wheel.read_bytes()}, wheels=True))
        self.assertEqual(self.row()["missing_tools"], ["python", "uv"])
        archive(self.runtime, split("runtime", lock=lock))
        self.assertEqual(self.plan()["runtime_state"], "available")
        self.runtime.unlink()
        self.assertEqual(self.plan()["runtime_state"], "wheels")
        if not (offline.ROOT / ".runtime/uv/uv.exe").is_file():
            self.skipTest("local uv not installed")
        with patch.object(offline, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "Missing python"):
                self.apply()
        self.assertFalse(list((self.data / "envs").iterdir()))

        def probe(plugin):
            subprocess.run([offline.worker_python(plugin), "-I", "-B", "-c",
                            "import vc_offline_test as t; assert t.VALUE == 42"], check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=20)

        first = self.apply(probe)
        self.assertEqual((first["runtime_mode"], first["uv_source"]), ("wheels", "managed"))
        archive(self.engine, split(version="2.0.0", lock=lock))
        self.assertEqual(self.apply(probe)["runtime_id"], first["runtime_id"])
        from scripts import bundle
        migration = self.root / "move.zip"
        bundle.export(self.data, migration)
        restored = bundle.restore(self.root / "fresh", migration, probe)
        self.assertEqual(restored["version"], "2.0.0")
        self.assertEqual(restored["runtime_mode"], "wheels")
