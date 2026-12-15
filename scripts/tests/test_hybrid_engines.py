"""Hybrid package variants and selection. Simulate uv and the Worker probe."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import build_desktop, build_offline, engines, hybrid_profiles, offline, offline_tools, recipes
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split
from scripts.tests.test_official_engines import official


def hybrid(version="1.0.0", *, profile="cpu", wheels=True, worker="hybrid_worker.py", omit=None):
    files = {name: b"# fixture" for name in offline.HYBRID_FILES}
    files["hybrid/worker.json"] = json.dumps(dict(engine_id="rvc-hybrid", entry=worker)).encode()
    files[offline.HYBRID_LOCK] = profile.encode()
    if wheels:
        variant = "_gpu" if profile == "cuda" else ""
        files[f"wheels/onnxruntime{variant}-1.0-py3-none-any.whl"] = b"fixture"
    index = {k: dict(size=len(v), sha256=sha256(v).hexdigest()) for k, v in files.items()}
    if omit:
        del files[omit], index[omit]
    metadata = build_offline.package_metadata(index, "engine", hybrid=profile)
    manifest = json.loads(metadata["manifest.json"])
    metadata["manifest.json"] = json.dumps(dict(manifest, version=version)).encode()
    return {**metadata, **{"payload/" + k: v for k, v in files.items()}}


class HybridLifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data = self.root / "portable"
        archive(self.root / "runtime.zip", split("runtime"))
        self.enterContext(patch.object(offline_tools, "resolve", return_value=dict(
            python_source="managed", uv_source="managed")))
        self.enterContext(patch.object(offline_tools, "assemble", self.assemble))

    def assemble(self, tools, wheels, lock, destination):
        self.assertEqual(lock, wheels.parent / offline.HYBRID_LOCK)
        exe = destination / "Scripts/python.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(lock.read_bytes())
        (destination / "runtime.dll").write_bytes(b"fixture")

    def install(self, payload, probe=None):
        path = archive(self.root / "engine.zip", payload)
        plan = offline.plan(self.data, path, root=self.root)
        return offline.apply(self.data, plan, probe or Mock())

    def test_three_engines_independent_configs_and_profiles(self):
        legacy = self.install(split())
        self.install(official())
        (self.data / "server").mkdir()
        for engine in ("vcc", "rvc-official"):
            offline._settings(self.data, engine).write_text(engine)
        cpu = self.install(hybrid())
        self.assertNotEqual(cpu["runtime_id"], legacy["runtime_id"])
        self.assertEqual(offline.worker_dir(offline.active(self.data)).name, "hybrid")
        self.assertNotIn("cuda", engines.list_engines(self.data)[0]["hybrid_profiles"])
        hybrid_profiles.set_profile(self.data, "cpu-compact")
        settings = offline._settings(self.data, "rvc-hybrid")
        settings.write_text("cpu")
        updated = self.install(hybrid("1.1.0", wheels=False))
        self.assertEqual(cpu["runtime_id"], updated["runtime_id"])
        cuda = self.install(hybrid("1.1.0", profile="cuda"))
        self.assertNotEqual(cpu["runtime_id"], cuda["runtime_id"])
        self.assertTrue(offline.is_hybrid_cuda(offline.active(self.data, verify=True)))
        settings.write_text("cuda")
        engines.select_engine(self.data, "vcc", Mock())
        items = {item["engine_id"]: item for item in engines.list_engines(self.data)}
        self.assertEqual(set(items), set(offline.ENGINES))
        self.assertIn("cuda", items["rvc-hybrid"]["hybrid_profiles"])
        self.assertEqual(items["rvc-hybrid"]["hybrid_profile"], "cpu")
        engines.select_engine(self.data, "rvc-hybrid", Mock())
        self.assertFalse(offline.rollback(self.data, Mock())["hybrid_cuda"])
        self.assertEqual(engines.list_engines(self.data)[0]["hybrid_profile"], "cpu-compact")
        self.assertEqual(settings.read_text(), "cpu")
        engines.select_engine(self.data, "rvc-official", Mock())
        engines.uninstall_engine(self.data, "rvc-hybrid")
        self.assertEqual(settings.read_text(), "cpu")
        for engine in ("vcc", "rvc-official"):
            self.assertEqual(offline._settings(self.data, engine).read_text(), engine)

    def test_invalid_or_failed_hybrid_does_not_replace_legacy(self):
        first = self.install(split())
        probe = Mock()
        for bad in (hybrid(worker="vcc_worker.py"), hybrid(wheels=False),
                    hybrid(omit="hybrid/library.py"), hybrid(profile="cuda", wheels=False)):
            with self.assertRaises(ValueError):
                self.install(bad, probe)
        probe.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "failed"):
            self.install(hybrid(), Mock(side_effect=RuntimeError("failed")))
        self.assertEqual(offline.status(self.data), first)
        self.assertEqual(len(engines.list_engines(self.data)), 1)

    def test_lightweight_install_without_runtime_explains_hybrid_dependencies(self):
        with self.assertRaisesRegex(ValueError, "Hybrid.*dependencies.*wheels"):
            self.install(hybrid(wheels=False))

    def test_wheels_repair_missing_dll_for_reinstall_and_same_lock_update(self):
        first = self.install(hybrid())
        package = self.root / "engine.zip"
        self.assertEqual(offline.plan(self.data, package, root=self.root)["runtime_state"], "reused")
        for version in ("1.0.0", "1.1.0"):
            with self.subTest(version=version):
                exe = offline.worker_python(offline.active(self.data, verify=True))
                (exe.parents[1] / "runtime.dll").unlink()
                self.assertTrue(exe.is_file())
                if version != first["version"]:
                    archive(package, hybrid(version))
                plan = offline.plan(self.data, package, root=self.root)
                self.assertEqual(plan["runtime_state"], "wheels")
                self.assertIsNone(plan["runtime"])
                with self.assertRaisesRegex(RuntimeError, "failed"):
                    offline.apply(self.data, plan, Mock(side_effect=RuntimeError("failed")))
                self.assertEqual(offline.status(self.data), first)
                repaired = offline.apply(self.data, plan, Mock())
                self.assertEqual(repaired["version"], version)
                self.assertFalse(repaired["can_rollback"])
                self.assertNotEqual(first["runtime_id"], repaired["runtime_id"])
                first = repaired
        offline.active(self.data, verify=True)

    def test_variants_have_distinct_pins_and_no_torch(self):
        locks = offline.ROOT / "server/requirements"
        cpu = dict(offline_tools.locked_hashes(locks / "windows-hybrid.lock").keys())
        cuda = dict(offline_tools.locked_hashes(locks / "windows-hybrid-cuda.lock").keys())
        self.assertEqual(cpu.pop("onnxruntime"), cuda.pop("onnxruntime-gpu"))
        self.assertEqual(cpu, cuda)
        self.assertTrue({"faiss-cpu", "openvino", "onnx", "pillow"} <= cpu.keys())
        self.assertNotIn("torch", cpu)

    def test_desktop_catalog_and_launcher_use_the_lightweight_cpu_recipe(self):
        cpu = self.root / build_offline.HYBRID
        build_offline.build(cpu, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
        archive(self.root / build_offline.HYBRID_CUDA, hybrid(profile="cuda"))
        plan = recipes.plan(self.data, cpu)
        self.assertTrue(plan["ready"])
        self.assertIn("onnxruntime", {row["name"] for row in plan["wheels"]})
        self.assertFalse(self.data.exists())
        center = self.root / "stub.exe"
        center.touch()
        key = Mock()
        key.sign.return_value = b"fixture"
        with patch.object(build_desktop, "compile_center", return_value=center):
            build_desktop.assemble(self.root, config=(key, "", "", "1.0.0", 1))
        signed = json.loads((self.root / build_desktop.INDEX).read_bytes())
        components = json.loads(base64.b64decode(signed["payload"]))["components"]
        self.assertEqual(set(components), {"rvc-hybrid"})
        self.assertEqual(components["rvc-hybrid"]["name"], cpu.name)
        self.assertEqual(components["rvc-hybrid"]["sha256"], sha256(cpu.read_bytes()).hexdigest())
        rows = {Path(item["path"]).name: item for item in offline.scan(self.root, self.data)}
        self.assertTrue(rows[build_offline.HYBRID_CUDA]["hybrid_cuda"])
        self.assertFalse(rows[cpu.name]["hybrid_cuda"])
