"""Hybrid package variants and selection. Simulate uv and the Worker probe."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from scripts import build_desktop, build_offline, downloads, engines, hybrid_profiles, offline, offline_tools, recipes
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split
from scripts.tests.test_official_engines import official


def hybrid(version="1.0.0", *, profile="cpu", wheels=True, worker="hybrid_worker.py", omit=None,
           with_openvino=False, live_graph=False):
    files = {name: b"# fixture" for name in offline.HYBRID_FILES}
    descriptor = dict(engine_id="rvc-hybrid", entry=worker)
    if live_graph:
        descriptor["live_graph"] = True
    files["hybrid/worker.json"] = json.dumps(descriptor).encode()
    files[offline.HYBRID_LOCK] = profile.encode()
    if wheels:
        variant = "_gpu" if profile == "cuda" else ""
        files[f"wheels/onnxruntime{variant}-1.0-py3-none-any.whl"] = b"fixture"
        if with_openvino:
            for name in ("openvino", "openvino_telemetry"):
                files[f"wheels/{name}-1.0-py3-none-any.whl"] = b"fixture"
    index = {k: dict(size=len(v), sha256=sha256(v).hexdigest()) for k, v in files.items()}
    if omit:
        del files[omit], index[omit]
    metadata = build_offline.package_metadata(index, "engine", hybrid=profile, engine_version=version)
    manifest = json.loads(metadata["manifest.json"])
    metadata["manifest.json"] = json.dumps(dict(manifest, version=version)).encode()
    return {**metadata, **{"payload/" + k: v for k, v in files.items()}}


class HybridLifecycle(unittest.TestCase):
    def test_live_helper_is_required_only_when_advertised(self):
        for current in (False, True):
            content = hybrid("1.20.0-rc.1", wheels=False, omit=offline.HYBRID_LIVE_GRAPH, live_graph=current)
            path = archive(self.root / f"graph-{current}.zip", content)
            with offline._source(path) as source:
                if current:
                    with self.assertRaisesRegex(ValueError, "missing live switching module"):
                        source.inspect()
                else:
                    source.inspect()

    def test_pt_fronts_and_rollback_manifest(self):
        self.assertEqual(offline.hybrid_resources("1.19.0"), ("content_vec_500.onnx", "rmvpe.onnx"))
        self.assertEqual(offline.hybrid_resources("1.20.0-alpha.1"), ("hubert_base.pt", "rmvpe.pt"))
        for member in (*offline.HYBRID_FRONT_FILES, *offline.HYBRID_BANK_FILES):
            package = archive(self.root / "missing.zip", hybrid("1.20.0", wheels=False, omit=member))
            with self.assertRaises(ValueError), offline._source(package) as source:
                source.inspect()

    def test_recommend_rtx_on_secondary_card_and_keep_cuda_fallback(self):
        import ctypes
        driver = Mock()
        def set_value(out, value):
            out._obj.value = value
            return 0
        driver.cuInit.return_value = 0
        driver.cuDriverGetVersion.side_effect = lambda out: set_value(out, 13000)
        driver.cuDeviceGetCount.side_effect = lambda out: set_value(out, 2)
        driver.cuDeviceGet.side_effect = set_value
        cards = [(b"GeForce RTX 2080", 7, 0), (b"NVIDIA RTX Future", 15, 0)]
        def get_name(out, size, device):
            out.value = cards[device.value][0]
            return 0
        driver.cuDeviceGetName.side_effect = get_name
        driver.cuDeviceGetAttribute.side_effect = lambda out, key, device: set_value(
            out, cards[device.value][{75: 1, 35: 2}[key]])
        with patch.object(recipes.os, "name", "nt"), patch.object(ctypes, "WinDLL", return_value=driver, create=True):
            self.assertEqual(recipes._recommend_hybrid(), "torch-rtx-cuda")
            for card in ((b"NVIDIA A100", 8, 0), (b"Quadro RTX 6000", 7, 0), (b"NVIDIA RTX", 9, 1)):
                cards[1] = card
                self.assertEqual(recipes._recommend_hybrid(), "torch-cuda")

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

    def test_converter_required_only_for_new_hybrid_builds(self):
        missing = "server/model_converter/rvc/export.py"
        for version in ("1.14.0", "1.15.0-rc.1"):
            with offline._source(archive(self.root / f"{version}.zip", hybrid(version, wheels=False, omit=missing))) as source:
                source.inspect()
        damaged = archive(self.root / "damaged.zip", hybrid(build_offline.HYBRID_VERSION, wheels=False, omit=missing))
        with self.assertRaisesRegex(ValueError, "incomplete"), offline._source(damaged) as source:
            source.inspect()

    def test_beatrice_openvino_required_from_rc4(self):
        member = "hybrid/beatrice_ov.py"
        for version in ("1.15.0-rc.2", "1.15.0-rc.3"):
            old = archive(self.root / f"{version}.zip", hybrid(version, wheels=False, omit=member))
            with offline._source(old) as source:
                source.inspect()
        damaged = archive(self.root / "damaged.zip", hybrid(build_offline.HYBRID_VERSION, wheels=False, omit=member))
        with self.assertRaisesRegex(ValueError, "incomplete"), offline._source(damaged) as source:
            source.inspect()

    def test_three_engines_independent_configs_and_profiles(self):
        legacy = self.install(split())
        self.install(official())
        (self.data / "server").mkdir()
        for engine in ("vcc", "rvc-official"):
            offline._settings(self.data, engine).write_text(engine)
        cpu = self.install(hybrid(omit="hybrid/scheduling.py"))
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

    def test_stage_options_require_a_compatible_worker(self):
        for version, expected in (("1.4.0", False), ("1.5.0-rc.1", False), ("1.5.0", True)):
            self.install(hybrid(version, with_openvino=True))
            self.assertIs(engines.list_engines(self.data)[0]["hybrid_stage_options"], expected)

    def test_previous_hybrid_does_not_require_precision_converter(self):
        self.install(hybrid("1.3.0", with_openvino=True, omit="hybrid/precision.py"))
        self.assertEqual(offline.engine_id(offline.active(self.data, verify=True)), "rvc-hybrid")

    def test_invalid_or_failed_hybrid_does_not_replace_legacy(self):
        first = self.install(split())
        probe = Mock()
        for bad in (hybrid(worker="vcc_worker.py"), hybrid(wheels=False),
                    hybrid("1.1.0", omit="hybrid/scheduling.py"),
                    hybrid("1.2.0", omit="hybrid/policy.py"),
                    hybrid("1.2.0", omit="hybrid/cuda_binding.py"),
                    hybrid("1.4.0", with_openvino=True, omit="hybrid/precision.py"),
                    hybrid("1.6.0", with_openvino=True, omit="hybrid/ov_gpu.py"),
                    hybrid(omit="hybrid/library.py"), hybrid(profile="cuda", wheels=False)):
            with self.assertRaises(ValueError):
                self.install(bad, probe)
        probe.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "failed"):
            self.install(hybrid(), Mock(side_effect=RuntimeError("failed")))
        self.assertEqual(offline.status(self.data), first)
        self.assertEqual(len(engines.list_engines(self.data)), 1)

    def test_runtime_plan_preserves_variant_and_light_reuse_keeps_selector(self):
        self.install(hybrid("1.3.0", with_openvino=True))
        package = self.root / "engine.zip"
        plan = offline.plan(self.data, package, root=self.root)
        self.assertEqual(plan["hybrid_variant"], "cpu")
        with self.assertRaisesRegex(ValueError, "installation plan"):
            offline.apply(self.data, dict(plan, hybrid_variant="cuda-only"), Mock())
        archive(package, hybrid("1.3.0", wheels=False))
        row = next(r for r in offline.scan(self.root, self.data) if r["path"] == str(package))
        self.assertEqual(row["runtime_state"], "reused")
        self.assertIn("cuda-only", row["hybrid_variants"])
        auto = offline.plan(self.data, package, root=self.root, detect="auto")
        self.assertEqual(auto["runtime_state"], "reused")
        self.assertTrue(auto["selectable"])
        all_components = offline.plan(self.data, package, root=self.root, detect="hybrid-all")
        self.assertEqual(all_components["runtime_state"], "recipe")
        self.assertTrue(all_components["selectable"])

    def test_lightweight_install_without_runtime_explains_hybrid_dependencies(self):
        with self.assertRaisesRegex(ValueError, "Hybrid.*dependencies.*wheels"):
            self.install(hybrid(wheels=False))

    def test_reinstall_repairs_auxiliary_code_with_reused_runtime(self):
        first = self.install(hybrid())
        package = self.root / "engine.zip"
        plan = offline.plan(self.data, package, root=self.root)
        self.assertEqual(plan["runtime_state"], "reused")
        with self.assertRaisesRegex(RuntimeError, "already installed"):
            offline.apply(self.data, plan, Mock())
        module = offline.active(self.data) / "hybrid/engine.py"
        original = module.read_bytes()
        module.unlink()
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            offline.apply(self.data, plan, Mock(side_effect=RuntimeError("probe failed")))
        repaired = offline.apply(self.data, plan, Mock())
        self.assertEqual(repaired["runtime_id"], first["runtime_id"])
        self.assertFalse(repaired["can_rollback"])
        self.assertEqual((offline.active(self.data, verify=True) / "hybrid/engine.py").read_bytes(), original)

    def test_auxiliary_repair_preserves_rollback_with_verified_shared_runtime(self):
        first = self.install(hybrid())
        current = self.install(hybrid("1.1.0"))
        self.assertEqual(current["runtime_id"], first["runtime_id"])
        (offline.active(self.data) / "hybrid/engine.py").unlink()
        # Repacks may differ only in ZIP ordering or time. Make that
        # deterministic regardless of the filesystem timer resolution.
        repaired = self.install(dict(reversed(list(hybrid("1.1.0").items()))))
        self.assertNotEqual(repaired["sha256"], current["sha256"])
        self.assertTrue(repaired["can_rollback"])
        self.assertEqual(offline.rollback(self.data, Mock())["version"], first["version"])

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

    def test_dependency_checklist_matches_every_locked_plan(self):
        for engine in ("vcc", "rvc-official"):
            options = recipes.choices(engine, "1.1.0")
            self.assertTrue(options)
            self.assertTrue(all(p["variants"] == ["fixed"] for p in options))
        cpu = self.root / build_offline.HYBRID
        build_offline.build(cpu, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
        options = recipes.choices("rvc-hybrid", build_offline.HYBRID_VERSION)
        totals = {}
        for variant in offline.HYBRID_VARIANTS:
            plan = recipes.plan(self.data, cpu, variant=variant)
            expected = {(row["name"], row["version"], row["size"]) for row in plan["wheels"]}
            actual = {(row["name"], row["version"], row["size"]) for row in options if variant in row["variants"]}
            self.assertEqual(actual, expected)
            totals[variant] = sum(row[2] for row in actual)
        self.assertEqual(min(totals, key=totals.get), "ort-only")
        self.assertEqual(max(totals, key=totals.get), "torch-rtx-all")
        self.assertEqual(totals["torch-rtx-all"] - totals["torch-all"], 86_254_099)
        torch = next(row for row in options if row["name"] == "torch")
        self.assertEqual(torch["variants"], list(offline.HYBRID_TORCH_VARIANTS))

    def test_reuse_verified_wheel_from_previous_environment(self):
        self.install(hybrid("1.6.0", with_openvino=True))
        previous = offline._state(self.data)["current"]["runtime"]
        self.install(hybrid("1.6.0", profile="cuda", with_openvino=True))
        path = self.data / "envs" / previous["id"] / "wheels" / "onnxruntime-1.0-py3-none-any.whl"
        pin = dict(filename=path.name, size=path.stat().st_size, sha256=offline_tools._sha256(path))
        wrong = dict(pin, sha256="0"*64)
        roots = recipes._wheel_roots(self.data)
        self.assertIsNone(recipes._installed_wheel(roots, wrong))
        self.assertEqual(recipes._installed_wheel(roots, pin), path)
        self.assertFalse(recipes._cached(self.data, wrong))
        self.assertFalse(recipes._cached(self.data, pin))  # No duplicate download cache.

    def test_inactive_dependency_change_is_pinned_and_does_not_select_engine(self):
        self.install(hybrid("1.6.0", with_openvino=True))
        expected = offline.status(self.data)["sha256"]
        self.install(split())
        active = offline.status(self.data)
        path = archive(self.root / "new.zip", hybrid("1.6.0", profile="cuda", with_openvino=True))
        plan = offline.plan(self.data, path, root=self.root)
        with self.assertRaisesRegex(ValueError, "changed"):
            offline.apply(self.data, plan, Mock(), dependency_of="0"*64)
        with self.assertRaisesRegex(RuntimeError, "probe"):
            offline.apply(self.data, plan, Mock(side_effect=RuntimeError("probe")), dependency_of=expected)
        self.assertEqual(offline.status(self.data), active)
        offline.apply(self.data, plan, Mock(), dependency_of=expected)
        self.assertEqual(offline.status(self.data), active)
        other = next(e for e in engines.list_engines(self.data) if e["engine_id"] == "rvc-hybrid")
        self.assertEqual(other["hybrid_variant"], "cuda")
        self.assertFalse(other["active"])
        with self.assertRaisesRegex(ValueError, "changed"):
            recipes.installed_dependencies(self.data, "rvc-hybrid", expected)

    def test_dependency_change_cannot_replace_worker_code(self):
        self.install(hybrid("1.6.0", with_openvino=True))
        previous = offline.status(self.data)
        path = archive(self.root / "other.zip", hybrid("1.6.0", profile="cuda", with_openvino=True,
                                                       worker="another_worker.py"))
        with self.assertRaisesRegex(ValueError, "cannot replace worker code"):
            offline.apply(self.data, offline.plan(self.data, path, root=self.root), Mock(),
                          dependency_of=previous["sha256"])
        self.assertEqual(offline.status(self.data), previous)

    def test_variants_have_distinct_pins_and_no_torch(self):
        locks = offline.ROOT / "server/requirements"
        cpu = dict(offline_tools.locked_hashes(locks / "windows-hybrid.lock").keys())
        cuda = dict(offline_tools.locked_hashes(locks / "windows-hybrid-cuda.lock").keys())
        self.assertEqual(cpu.pop("onnxruntime"), cuda.pop("onnxruntime-gpu"))
        self.assertEqual(cpu, cuda)
        self.assertTrue({"faiss-cpu", "openvino", "onnx", "pillow"} <= cpu.keys())
        self.assertNotIn("torch", cpu)

    def test_lightweight_recipe_uses_only_selected_wheels_and_lock(self):
        cpu = self.root / build_offline.HYBRID
        build_offline.build(cpu, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
        variants = ["cpu", "ov-only", "ort-only", "cuda-only", "cuda",
                    "torch-cuda", "torch-ort", "torch-ov", "torch-all",
                    "torch-rtx-cuda", "torch-rtx-ort", "torch-rtx-ov", "torch-rtx-all", "rtx-only"]
        self.enterContext(patch.object(downloads.httpx, "Client", side_effect=AssertionError("unexpected network")))
        self.assertNotIn("rtx-only", offline.hybrid_variants("1.19.0"))
        with patch.object(recipes, "_recommend_hybrid", return_value="torch-rtx-cuda"):
            self.assertEqual(recipes.plan(self.data, cpu)["variant"], "rtx-only")
        with patch.object(recipes, "_recommend_hybrid", return_value="ov-only"):
            self.assertEqual(recipes.plan(self.data, cpu)["variant"], "ov-only")
            self.assertEqual(recipes.plan(self.data, cpu, variant="torch-cuda")["variant"], "torch-cuda")
        self.enterContext(patch.object(recipes, "_recommend_hybrid", return_value="torch-cuda"))
        default = recipes.plan(self.data, cpu)
        self.assertEqual(default["variant"], "torch-cuda")
        self.assertEqual(default["hybrid_variants"], variants)
        standalone = (offline.ROOT / "hybrid/windows-torch-cuda.lock").read_text().splitlines()
        self.assertEqual({line for line in standalone if "==" in line},
                         {f"{w['name']}=={w['version']} --hash=sha256:{w['sha256']}" for w in default["wheels"]})
        self.assertIn("/cu130/torch/", next(w["url"] for w in default["wheels"] if w["name"] == "torch"))
        self.assertFalse(self.data.exists())
        with self.assertRaisesRegex(ValueError, "Recipe changed"):
            recipes.fetch(self.data, cpu, variant="ov-only", plan=default, online=True)
        with self.assertRaisesRegex(ValueError, "variant"):
            recipes.plan(self.data, cpu, variant="ort")
        locks = set()
        for variant in variants:
            with self.subTest(variant=variant):
                plan = recipes.plan(self.data, cpu, variant=variant)
                names = {w["name"] for w in plan["wheels"]}
                self.assertEqual("torch" in names, variant.startswith("torch-"))
                base = variant.replace("torch-rtx-", "torch-")
                self.assertEqual("tensorrt-rtx-cu13-bindings" in names, base != variant or variant == "rtx-only")
                self.assertEqual("tensorrt-rtx-cu13-libs" in names, base != variant or variant == "rtx-only")
                self.assertEqual("openvino" in names, base in ("cpu", "ov-only", "cuda", "torch-ov", "torch-all"))
                self.assertEqual("openvino-telemetry" in names, "openvino" in names)
                self.assertEqual("onnxruntime" in names, variant in ("cpu", "ort-only"))
                self.assertEqual("onnxruntime-gpu" in names, base in ("cuda", "cuda-only", "torch-ort", "torch-all"))
                self.assertEqual("flatbuffers" in names, base not in ("ov-only", "torch-cuda", "torch-ov", "rtx-only"))
                # Exercise actual acquisition and ZIP assembly with a local test wheel lock.
                folder = self.root / variant
                folder.mkdir()
                if variant == "ov-only":
                    for name in ("onnxruntime", "onnxruntime_gpu"):
                        (folder / f"{name}-1.29.0-cp312-cp312-win_amd64.whl").write_bytes(b"unused")
                pins = []
                for wheel in plan["wheels"]:
                    path = folder / wheel["filename"]
                    info = "-".join(path.name.split("-")[:2]) + ".dist-info/"
                    with zipfile.ZipFile(path, "x") as z:
                        for key in ("WHEEL", "METADATA", "RECORD"):
                            z.writestr(info + key, b"test")
                    pins.append(f"{wheel['name']}=={wheel['version']} --hash=sha256:{offline_tools._sha256(path)}")
                lock = folder / "local.lock"
                lock.write_text("\n".join(pins), encoding="ascii")
                options = dict(variant=variant, wheel_dir=folder, wheel_lock=lock)
                confirmed = recipes.plan(self.data, cpu, **options)
                result = recipes.fetch(self.data, cpu, plan=confirmed, **options)
                full = Path(result["output"])
                self.assertEqual(result["downloaded_bytes"], 0)
                with offline._source(full) as source:
                    source.inspect()
                    source.verify()
                    self.assertEqual(source.manifest["profile"], variant)
                    locks.add(source.manifest["runtime"]["lock_sha256"])
                    packed = folder / "generated.lock"
                    packed.write_bytes(source.archive.read("payload/" + offline.HYBRID_LOCK))
                    self.assertEqual(offline_tools.locked_hashes(packed), offline_tools.locked_hashes(lock))
                installed = offline.apply(self.data, offline.plan(self.data, full, root=self.root), Mock())
                self.assertEqual(installed["hybrid_variant"], variant)
                plugin = offline.active(self.data, verify=True)
                self.assertEqual(offline.hybrid_variant(plugin), variant)
                self.assertEqual(offline.is_hybrid_cuda(plugin), "cuda" in variant or "torch" in names or variant == "rtx-only")
                engine = engines.list_engines(self.data)[0]
                self.assertEqual(engine["hybrid_variant"], variant)
                self.assertEqual(engine["hybrid_ort"], "flatbuffers" in names)
                self.assertEqual(engine["hybrid_ov"], "openvino" in names)
                self.assertEqual(engine["hybrid_torch"], "torch" in names)
                if variant == "rtx-only":
                    self.assertTrue(engine["hybrid_rtx_only"] and engine["hybrid_preset_cache"])
                self.assertEqual(engine.get("hybrid_rtx_fast", False), variant == "rtx-only")
                self.assertEqual(engine["hybrid_pitch_batch"], "torch" in names)
                self.assertEqual(engine["hybrid_beatrice"], base not in ("torch-cuda", "rtx-only"))
                self.assertEqual(engine["hybrid_beatrice_ov"], "openvino" in names)
                self.assertEqual(engine["hybrid_npu"], "openvino" in names)
        self.assertEqual(len(locks), len(variants))
        self.assertEqual(offline.rollback(self.data, Mock())["hybrid_variant"], "torch-rtx-all")

    def test_variant_selection_requires_a_new_lightweight_hybrid_package(self):
        for version in ("1.2.0", "1.3.0-rc.1"):
            path = self.root / f"{version}.zip"
            with patch.object(build_offline, "HYBRID_VERSION", version):
                build_offline.build(path, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
            self.assertNotIn("hybrid_variants", recipes.plan(self.data, path))
            with self.assertRaisesRegex(ValueError, "variant"):
                recipes.plan(self.data, path, variant="cuda")
            with self.assertRaises(ValueError):
                self.install(hybrid(version, profile="ov-only"))
        for version in ("1.10.0", "1.15.0", "1.15.1", "1.16.0-rc.1"):
            path = self.root / f"{version}.zip"
            build_offline.build(path, build_offline.hybrid_files(), kind="engine", hybrid="cpu", engine_version=version)
            old = ("cpu", "ov-only", "ort-only", "cuda-only", "cuda")
            self.assertEqual(offline.hybrid_variants(version), old)
            self.assertEqual(recipes.plan(self.data, path)["variant"], "cpu")
            with self.assertRaisesRegex(ValueError, "variant"):
                recipes.plan(self.data, path, variant="torch-cuda")
            row = next(item for item in offline.scan(self.root) if item["path"] == str(path))
            self.assertEqual(row["hybrid_variants"], list(old))
        with self.assertRaisesRegex(ValueError, "OpenVINO"):
            self.install(hybrid("1.3.0", profile="cpu"))
        with self.assertRaisesRegex(ValueError, "ONNX Runtime"):
            self.install(hybrid("1.3.0", profile="ov-only"))

    def test_torch_recipe_rejects_cross_profile_and_catalog_changes(self):
        path = self.root / build_offline.HYBRID
        build_offline.build(path, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
        plan = recipes.plan(self.data, path, variant="torch-cuda")
        torch = next(w for w in plan["wheels"] if w["name"] == "torch")
        with offline._source(path) as source:
            source.inspect()
            for wheels in ([w for w in plan["wheels"] if w is not torch],
                           [dict(w, filename=w["filename"].replace("+cu130", "")) for w in plan["wheels"]]):
                with self.assertRaisesRegex(ValueError, "PyTorch CUDA"):
                    recipes._metadata(source, wheels, "torch-cuda")
            for mismatch in ("torch-ort", "torch-ov"):
                with self.assertRaisesRegex(ValueError, "ONNX Runtime|OpenVINO"):
                    recipes._metadata(source, plan["wheels"], mismatch)
        rows = json.loads(recipes.CATALOG.read_bytes())
        next(row for row in rows if row["filename"] == torch["filename"])["sha256"] = "a" * 64
        bad = self.root / "catalog.json"
        bad.write_text(json.dumps(rows))
        with patch.object(recipes, "CATALOG", bad), self.assertRaisesRegex(ValueError, "differs"):
            recipes.plan(self.data, path, variant="torch-all")

    def test_early_115_can_omit_both_torch_modules_but_new_packages_require_them(self):
        files = [item for item in build_offline.hybrid_files()
                 if item[0] not in ("hybrid/torch_backend.py", "hybrid/torch_front.py")]
        old = self.root / "old.zip"
        build_offline.build(old, files, kind="engine", hybrid="cpu", engine_version="1.15.0")
        self.assertEqual(recipes.plan(self.data, old)["variant"], "cpu")
        new = self.root / "new.zip"
        build_offline.build(new, files, kind="engine", hybrid="cpu", engine_version="1.16.0")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            recipes.plan(self.data, new)

    def test_desktop_catalog_and_launcher_use_the_lightweight_cpu_recipe(self):
        cpu = self.root / build_offline.HYBRID
        build_offline.build(cpu, build_offline.hybrid_files(), kind="engine", hybrid="cpu")
        archive(self.root / build_offline.HYBRID_CUDA, hybrid(profile="cuda"))
        plan = recipes.plan(self.data, cpu, variant="cpu")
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
        self.assertEqual(rows[build_offline.HYBRID_CUDA]["hybrid_variant"], "cuda")
        self.assertEqual(rows[cpu.name]["hybrid_variant"], "cpu")
        self.assertFalse(rows[cpu.name]["hybrid_cuda"])
