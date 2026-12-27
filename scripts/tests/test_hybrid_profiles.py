import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import hybrid_profiles as profiles, offline, vcctl


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.plugin = self.data / "plugin/payload"
        self.plugin.mkdir(parents=True)
        self.enterContext(patch.object(offline, "active", return_value=self.plugin))
        self.receipt()

    def receipt(self, engine="rvc-hybrid", profile="cpu", version="1.15.0"):
        (self.plugin.parent / "receipt.json").write_text(json.dumps(dict(engine_id=engine, profile=profile, version=version)))

    def test_pitch_batch_requires_explicit_opt_in_and_a_capable_package(self):
        worker = self.plugin / "hybrid"
        worker.mkdir()
        for filename in ("policy.py", "precision.py"):
            (worker / filename).touch()
        self.receipt(profile="torch-all", version="1.16.0")
        self.enterContext(patch.object(offline, "worker_python", return_value=self.data / "venv/Scripts/python.exe"))
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith("VC_HYBRID_"):
                del os.environ[key]
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        flag = "VC_HYBRID_PITCH_BATCH"

        def enabled(**changes):
            policy = dict(policy="333", graph=True, pitchBatch=True)
            policy.update(changes)
            path.write_text(json.dumps(dict(hybridPolicy=policy)))
            return flag in vcctl._env(self.data, self.plugin)

        self.assertFalse(enabled())
        (worker / "worker.json").write_text(json.dumps({"pitch_batch": True}))
        self.assertFalse(enabled(pitchBatch=False))
        self.assertFalse(enabled(pitchBatch="true"))
        self.assertFalse(enabled(graph=False))
        self.assertFalse(enabled(policy="313"))
        self.assertFalse(enabled(runtimes="ort,ov"))
        self.assertTrue(enabled())
        self.assertNotIn(flag, vcctl._env(self.data, self.plugin, checking=True))
        with patch.dict(os.environ, {flag: "0"}):
            self.assertFalse(enabled())

    def test_native_rtx_has_no_torch_or_external_converter(self):
        (self.plugin / "hybrid").mkdir()
        for name in ("policy.py", "precision.py", "prepare.py"):
            (self.plugin / "hybrid" / name).touch()
        self.receipt(profile="rtx-only", version="1.20.0-alpha.1")
        with patch.dict(os.environ, {}, clear=True), patch.object(vcctl, "_hybrid_exporter", side_effect=AssertionError):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_RUNTIMES"], "rtx")
            self.assertEqual(env["VC_HYBRID_ACCEL"], "graph")
            self.assertNotIn("VC_HYBRID_EXPORT_PYTHON", env)
            for value in ("0", "32", "64", "layer", "conv", "128", "bad"):
                with patch.dict(os.environ, VC_HYBRID_RTX_REFRESH=value):
                    actual = vcctl._env(self.data, self.plugin).get("VC_HYBRID_RTX_REFRESH")
                    self.assertEqual(actual, value if value in ("0", "32", "64", "layer", "conv") else None)
            for key, val in (("VC_HYBRID_RUNTIMES", "torch"), ("VC_HYBRID_POLICY", "131"), ("VC_HYBRID_ACCEL", "off")):
                with patch.dict(os.environ, {key: val}), self.assertRaises(ValueError):
                    vcctl._env(self.data, self.plugin)

    def test_fast_cache_requires_opt_in_disk_and_standalone_worker_support(self):
        worker = self.plugin / "hybrid"
        worker.mkdir()
        for name in ("policy.py", "precision.py", "prepare.py"):
            (worker / name).touch()
        self.receipt(profile="rtx-only", version="1.20.0-alpha.1")
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        flag = "VC_HYBRID_RTX_FAST"

        def launch(**prefs):
            path.write_text(json.dumps(dict(hybridPolicy=dict(policy="333", graph=True, **prefs))))
            return vcctl._env(self.data, self.plugin)

        self.assertNotIn(flag, launch(cacheFast=True))
        (worker / "worker.json").write_text(json.dumps({"rtx_fast": True}))
        self.assertNotIn(flag, launch())
        self.assertNotIn(flag, launch(cacheFast="true"))
        self.assertNotIn(flag, launch(cacheFast=True, cacheDisk=False))
        for delay in (5, 3600):
            env = launch(cacheFast=True, cacheVramSeconds=delay)
            self.assertEqual(env[flag], "1")
            self.assertEqual(env["VC_HYBRID_RTX_VRAM_SECONDS"], str(delay))
        self.assertNotIn(flag, vcctl._env(self.data, self.plugin, checking=True))
        for override in ("0", "true", "2"):
            with patch.dict(os.environ, {flag: override}):
                self.assertNotIn(flag, launch(cacheFast=True))
        with patch.dict(os.environ, {flag: "1"}):
            self.assertEqual(launch()[flag], "1")
            with patch.dict(os.environ, VC_HYBRID_RTX_DISK="0"):
                self.assertNotIn(flag, launch())
            self.receipt(profile="torch-rtx-all", version="1.19.0-rc.1")
            with patch.object(offline, "worker_python", return_value=self.data / "python.exe"):
                self.assertNotIn(flag, launch(cacheFast=True))

    def test_rtx_caches_are_independent_and_local_to_the_selected_engine(self):
        (self.plugin / "hybrid").mkdir()
        (self.plugin / "hybrid/policy.py").touch()
        self.receipt(profile="torch-rtx-all", version="1.19.0-rc.1")
        self.enterContext(patch.object(offline, "worker_python", return_value=self.data / "python.exe"))
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(hybridPolicy=dict(policy="333", cacheDisk=False, cacheRam=True,
                                                        cacheVram="keep", cacheRamMiB=4096, cacheVramSeconds=90, predict=False))))
        with patch.dict(os.environ, {}, clear=True):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_RTX_DISK"], "0")
            self.assertEqual(env["VC_HYBRID_RTX_RAM"], "1")
            self.assertEqual(env["VC_HYBRID_RTX_VRAM"], "keep")
            self.assertEqual(env["VC_HYBRID_RTX_RAM_MIB"], "4096")
            self.assertEqual(env["VC_HYBRID_RTX_VRAM_SECONDS"], "90")
            with patch.dict(os.environ, VC_HYBRID_RTX_RAM_MIB="70000", VC_HYBRID_RTX_VRAM_SECONDS="-5"):
                self.assertNotIn("VC_HYBRID_RTX_RAM_MIB", vcctl._env(self.data, self.plugin))
                self.assertNotIn("VC_HYBRID_RTX_VRAM_SECONDS", vcctl._env(self.data, self.plugin))
            self.assertEqual(env["VC_HYBRID_PREDICT"], "0")
            os.environ.update(VC_HYBRID_RTX_VRAM="off", VC_HYBRID_RTX_RAM="0")
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_RTX_VRAM"], "off")
            self.assertNotIn("VC_HYBRID_RTX_RAM", vcctl._env(self.data, self.plugin, checking=True))
            self.assertNotIn("VC_HYBRID_RTX_VRAM", vcctl._env(self.data))

    def test_cpu_sets_preserve_affinity_and_choose_physical_cores_first(self):
        rows = [(0, 0, 2, 0), (1, 0, 2, 0), (2, 1, 2, 0), (3, 1, 2, 0), (4, 2, 1, 0), (5, 3, 0, 0)]
        pools = profiles._cpu_sets(rows, 0b111110)
        self.assertEqual(pools, dict(auto=[1, 2, 4, 5, 3], p=[1, 2, 3], e=[4], lpe=[5]))
        self.assertEqual(profiles._cpu_sets(rows[:4], 15), dict(auto=[0, 2, 1, 3]))
        with patch.dict(os.environ, {}, clear=True), patch.object(profiles, "cpu_sets", return_value=pools):
            self.assertEqual(profiles.cpu_options({}), {})
            self.assertEqual(profiles.cpu_options(dict(cpuThreads=2, cpuCores="p")),
                             dict(VC_HYBRID_CPU_MASK="6", VC_HYBRID_CPU_THREADS="2"))
            self.assertEqual(profiles.cpu_options(dict(cpuThreads=4, cpuCores="e")),
                             dict(VC_HYBRID_CPU_MASK="16", VC_HYBRID_CPU_THREADS="1"))
            with self.assertRaises(ValueError):
                profiles.cpu_options(dict(cpuThreads=65))
            with patch.object(profiles, "cpu_sets", return_value={"auto": [0, 1]}), self.assertRaises(ValueError):
                profiles.cpu_options(dict(cpuCores="lpe"))

    def test_interleaved_cache_domains_keep_a_manual_pool_local(self):
        # Two homogeneous 8-core domains, interleaved numbering and SMT.
        rows = [(i, i // 2, 0, (i // 2) % 2) for i in range(32)]
        pools = profiles._cpu_sets(rows, (1 << 32) - 1)
        self.assertEqual(set(pools), {"auto", "llc0", "llc1"})
        self.assertEqual(pools["auto"][:8], list(range(0, 32, 4)))
        self.assertEqual(pools["auto"][8:16], list(range(2, 32, 4)))
        self.assertEqual(pools["llc1"][8:], list(range(3, 32, 4)))
        limited = profiles._cpu_sets(rows, 0xcccccccf)
        self.assertEqual(limited["auto"][:8], pools["llc1"][:8])
        self.assertEqual(limited["llc0"], [0, 1])
        with patch.dict(os.environ, {}, clear=True), patch.object(profiles, "cpu_sets", return_value=limited):
            self.assertEqual(profiles.cpu_options({}), {})
            self.assertEqual(profiles.cpu_options(dict(cpuThreads=8))["VC_HYBRID_CPU_MASK"], str(0x44444444))
            self.assertEqual(profiles.cpu_options(dict(cpuCores="llc0", cpuThreads=4)),
                             dict(VC_HYBRID_CPU_MASK="3", VC_HYBRID_CPU_THREADS="2"))
            with self.assertRaises(ValueError):
                profiles.cpu_options(dict(cpuCores="llc3"))

    def test_windows_cache_indices_are_distinct_from_numa_and_reservations(self):
        import ctypes as ct
        import struct
        from unittest.mock import Mock

        def record(cpu, cache, flags):
            return struct.pack("<IIIH6B12x", 32, 0, cpu + 100, 0, cpu, cpu, cache, 0, 0, flags)

        data = record(0, 3, 0) + record(1, 7, 0) + record(2, 3, 2) + record(3, 7, 6)

        def fill(buf, _size, used, *_):
            ct.cast(used, ct.POINTER(ct.c_ulong))[0] = len(data)
            if buf is not None:
                ct.memmove(buf, data, len(data))
            return buf is not None

        def affinity(proc, mask, system):
            ct.cast(mask, ct.POINTER(ct.c_size_t))[0] = 15
            return True

        api = Mock()
        api.GetActiveProcessorGroupCount.return_value = 1
        api.GetProcessAffinityMask.side_effect = affinity
        api.GetSystemCpuSetInformation.side_effect = fill
        with patch.object(profiles.sys, "platform", "win32"), patch.object(ct, "WinDLL", return_value=api, create=True):
            self.assertEqual(profiles.cpu_sets(), dict(auto=[1, 3, 0], llc3=[0], llc7=[1, 3]))
            api.GetActiveProcessorGroupCount.return_value = 2
            self.assertEqual(profiles.cpu_sets(), {})

    def test_saved_cpu_limits_only_apply_to_supported_workers(self):
        worker = self.plugin / "hybrid"
        worker.mkdir()
        for filename in ("policy.py", "precision.py"):
            (worker / filename).touch()
        self.receipt(profile="torch-all", version="1.20.0")
        self.enterContext(patch.object(offline, "worker_python", return_value=self.data / "venv/Scripts/python.exe"))
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        saved = dict(policy="111", runtimes="ov", cpuCores="p", cpuThreads=2, cpuHistory=True)
        path.write_text(json.dumps(dict(hybridPolicy=saved)))
        flags = dict(VC_HYBRID_CPU_MASK="5", VC_HYBRID_CPU_THREADS="2", VC_HYBRID_OV_HISTORY="1",
                     VC_HYBRID_OV_CPU_PLAN="both", VC_HYBRID_CPU_DEFAULT="g")
        with patch.dict(os.environ, {"VC_HYBRID_CPU_MASK": "255", "VC_HYBRID_OV_CPU_PLAN": "both"}, clear=True), patch.object(
                profiles, "cpu_sets", return_value={"p": [0, 2, 4], "llc1": [4, 6]}):
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data, self.plugin)))
            (worker / "worker.json").write_text(json.dumps({"cpu_policy": True}))
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual({k: env.get(k) for k in flags}, flags)
            for plan in ("off", "floatdecoder", "floatcontent"):
                with patch.dict(os.environ, VC_HYBRID_OV_CPU_PLAN=plan):
                    self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_OV_CPU_PLAN"], plan)
            saved["cpuCores"] = "llc1"
            path.write_text(json.dumps(dict(hybridPolicy=saved)))
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_CPU_MASK"], "80")
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data, self.plugin, checking=True)))
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data)))

    def test_stream_research_flags_only_reach_hybrid_inference(self):
        (self.plugin / "hybrid").mkdir()
        (self.plugin / "hybrid/policy.py").touch()
        self.receipt(profile="torch-all", version="1.17.0")
        self.enterContext(patch.object(offline, "worker_python", return_value=self.data / "python.exe"))
        flags = dict(VC_HYBRID_IDLE_SKIP="0", VC_HYBRID_ADAPTIVE_FADE="1",
                     VC_HYBRID_ADAPTIVE_INDEX="1", VC_HYBRID_OCTAVE_GUARD="1",
                     VC_HYBRID_TRIM_RESIDUALS="0", VC_HYBRID_OV_CACHE_DIR=str(self.data.resolve()),
                     VC_HYBRID_EXPERIMENTAL_DECODER="1", VC_HYBRID_OV_GPU_POLYPHASE="0", VC_HYBRID_OV_Q72="1", VC_HYBRID_OV_IGPU="1",
                     VC_HYBRID_OV_CACHE_MB="768", VC_HYBRID_OV_HISTORY="1")
        with patch.dict(os.environ, flags, clear=True):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual({k: env[k] for k in flags}, flags)
            with patch.dict(os.environ, VC_HYBRID_OV_HISTORY="0"):
                self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_OV_HISTORY"], "0")
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data, self.plugin, checking=True)))
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data)))
            with patch.dict(os.environ, VC_HYBRID_OV_CACHE_DIR="relative", VC_HYBRID_IDLE_SKIP="no"):
                env = vcctl._env(self.data, self.plugin)
                self.assertNotIn("VC_HYBRID_OV_CACHE_DIR", env)
                self.assertNotIn("VC_HYBRID_OV_CACHE_MB", env)
                self.assertNotIn("VC_HYBRID_IDLE_SKIP", env)

    def test_residual_options_require_explicit_torch_cuda_graph(self):
        worker = self.plugin / "hybrid"
        worker.mkdir()
        (worker / "policy.py").touch()
        self.receipt(profile="torch-all", version="1.17.0")
        self.enterContext(patch.object(offline, "worker_python", return_value=self.data / "python.exe"))
        flags = {"VC_HYBRID_GROUPED": "1", "VC_HYBRID_A_UNFOLD": "0"}
        with patch.dict(os.environ, flags, clear=True):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual({key: env[key] for key in flags}, flags)
            self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data, self.plugin, checking=True)))
            for overrides in ({"VC_HYBRID_ACCEL": "off"}, {"VC_HYBRID_RUNTIMES": "ov,ort"},
                              {"VC_HYBRID_GROUPED": "invalid", "VC_HYBRID_A_UNFOLD": "true"}):
                with patch.dict(os.environ, overrides):
                    self.assertTrue(flags.keys().isdisjoint(vcctl._env(self.data, self.plugin)))

    def test_torch_packages_use_their_own_python_and_runtime_permissions(self):
        (self.plugin / "hybrid").mkdir()
        for name in ("policy.py", "precision.py", "prepare.py", "ov_gpu.py", "rocm.py"):
            (self.plugin / "hybrid" / name).touch()
        (self.plugin / "hybrid/worker.json").write_text(json.dumps({"pitch_batch": True}))
        python = self.data / "venv/Scripts/python.exe"
        libs = self.data / "venv/Lib/site-packages/torch/lib"
        libs.mkdir(parents=True)
        (libs / "cudnn64_9.dll").touch()
        self.enterContext(patch.object(offline, "worker_python", return_value=python))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("HYBRID_CUDA_DLL_DIR", None)
        for variant, names in (("torch-cuda", "torch"), ("torch-ort", "torch,ort"),
                               ("torch-ov", "torch,ov"), ("torch-all", "torch,ort,ov")):
            self.receipt(profile=variant, version="1.16.0")
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_PROFILE"], "cuda-all")
            self.assertEqual(env["VC_HYBRID_ACCEL"], "graph")
            self.assertEqual(env["VC_HYBRID_POLICY"], "333")
            self.assertEqual(env["VC_HYBRID_RUNTIMES"], names)
            self.assertEqual("VC_HYBRID_OV_GPU" in env, "ov" in names)
            self.assertEqual(env.get("HYBRID_CUDA_DLL_DIR"), str(libs) if "ort" in names else None)
            self.assertEqual(env["VC_HYBRID_EXPORT_PYTHON"], str(python))
            with patch.dict(os.environ, VC_HYBRID_PITCH_BATCH="1"):
                self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PITCH_BATCH"], "1")
                self.assertNotIn("VC_HYBRID_PITCH_BATCH", vcctl._env(self.data, self.plugin, checking=True))
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"hybridPolicy":{"policy":"111","graph":false,"runtimes":"ov,ort"}}')
        self.receipt(profile="torch-ov", version="1.16.0")
        env = vcctl._env(self.data, self.plugin)
        self.assertEqual(env["VC_HYBRID_RUNTIMES"], "ov")
        self.assertEqual(env["VC_HYBRID_PROFILE"], "cpu")
        self.assertNotIn("VC_HYBRID_ACCEL", env)
        self.assertEqual(env["VC_HYBRID_POLICY"], "111")
        for bad in ("", "ort", "ov,ov", "ov,foo"):
            with patch.dict(os.environ, VC_HYBRID_RUNTIMES=bad):
                with self.assertRaises(ValueError):
                    vcctl._env(self.data, self.plugin)
                probe = vcctl._env(self.data, self.plugin, checking=True)
                self.assertEqual(probe["VC_HYBRID_RUNTIMES"], "torch,ov")
                self.assertEqual(probe["VC_HYBRID_ACCEL"], "graph")
                self.assertEqual(probe["VC_HYBRID_POLICY"], "333")
        with patch.object(profiles, "_check_device"):
            profiles.set_profile(self.data, "cuda-all")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            vcctl._env(self.data, self.plugin)
        self.receipt(profile="cuda")
        self.assertNotIn("VC_HYBRID_RUNTIMES", vcctl._env(self.data, self.plugin))

    def test_profile_selection_is_per_distribution_and_host(self):
        profiles.set_profile(self.data, "cpu-compact")
        with self.assertRaises(ValueError):
            profiles.set_profile(self.data, "cuda")
        self.receipt(profile="cuda")
        with patch.object(profiles, "_check_device"):
            profiles.set_profile(self.data, "cuda-vec")
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PROFILE"], "cuda-vec")
        self.receipt()
        with patch.dict(os.environ, VC_HYBRID_SLOT="8", VC_HYBRID_PROFILE="cuda", VC_HYBRID_FALLBACK="cpu"):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_PROFILE"], "cpu-compact")
            self.assertNotIn("VC_HYBRID_SLOT", env)
            self.assertNotIn("VC_HYBRID_FALLBACK", env)
            self.receipt("vcc")
            self.assertNotIn("VC_HYBRID_PROFILE", vcctl._env(self.data, self.plugin))
            with self.assertRaises(ValueError):
                profiles.set_profile(self.data, "cpu")

    def test_parallel_override_only_reaches_cuda_vec(self):
        with patch.dict(os.environ, VC_HYBRID_PARALLEL="threads"):
            self.assertNotIn("VC_HYBRID_PARALLEL", vcctl._env(self.data, self.plugin))
            self.receipt(profile="cuda")
            with patch.object(profiles, "_check_device"):
                profiles.set_profile(self.data, "cuda-vec")
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PARALLEL"], "threads")
            with patch.dict(os.environ, VC_HYBRID_WARM_SLOTS="3, 10"):
                self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_WARM_SLOTS"], "3,10")
                for value in ("3,03", "500", "1,2,3,4,5", "x"):
                    os.environ["VC_HYBRID_WARM_SLOTS"] = value
                    with self.assertRaises(ValueError):
                        vcctl._env(self.data, self.plugin)
            os.environ["VC_HYBRID_PARALLEL"] = "unknown"
            with self.assertRaises(ValueError):
                vcctl._env(self.data, self.plugin)
            self.receipt("vcc")
            self.assertNotIn("VC_HYBRID_PARALLEL", vcctl._env(self.data, self.plugin))

    def test_openvino_gpu_permissions_are_independent(self):
        (self.plugin / "hybrid").mkdir()
        for name in ("policy.py", "precision.py", "ov_gpu.py"):
            (self.plugin / "hybrid" / name).touch()
        for variant in ("ov-only", "cpu", "cuda", "cuda-only", "ort-only"):
            self.receipt(profile=variant)
            allowed = variant not in ("cuda-only", "ort-only")
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env.get("VC_HYBRID_OV_GPU"), "111" if allowed else None)
        self.receipt(profile="cpu")
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        for settings, expected in (({}, "000"), ({"ovGpu": "101"}, "101")):
            path.write_text(json.dumps(dict(hybridPolicy=dict(policy="111", **settings))))
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_OV_GPU"], expected)
        self.assertNotIn("VC_HYBRID_NPU", vcctl._env(self.data, self.plugin))
        path.write_text(json.dumps(dict(hybridPolicy=dict(policy="111", npu=True))))
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_NPU"], "1")
        path.write_text(json.dumps(dict(hybridPolicy=dict(policy="111", rocm=True))))
        self.assertNotIn("VC_HYBRID_ROCM", vcctl._env(self.data, self.plugin))
        (self.plugin / "hybrid/rocm.py").touch()
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_ROCM"], "1")
        with patch.dict(os.environ, VC_HYBRID_POLICY="111", VC_HYBRID_OV_GPU="xyz"):
            with self.assertRaisesRegex(ValueError, "OpenVINO GPU"):
                vcctl._env(self.data, self.plugin)

    def test_modern_default_allows_precision_without_forcing_cuda(self):
        self.receipt(profile="cuda")
        (self.plugin / "hybrid").mkdir()
        (self.plugin / "hybrid/policy.py").touch()
        self.assertNotIn("VC_HYBRID_POLICY", vcctl._env(self.data, self.plugin))
        (self.plugin / "hybrid/precision.py").touch()
        for variant, initial, policy in (("cuda", "cuda-all", "333"), ("cuda-only", "cuda-all", "333"),
                                         ("cpu", "cpu", "111"), ("ort-only", "ort", "111")):
            self.receipt(profile=variant)
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_POLICY"], policy)
            self.assertEqual(env["VC_HYBRID_PROFILE"], initial)
            self.assertEqual(env.get("VC_HYBRID_PREFER_QUALITY"), "1" if initial == "cuda-all" else None)
            self.assertEqual(env.get("VC_HYBRID_ACCEL"), "graph" if policy == "333" else None)
            self.assertEqual(env["VC_HYBRID_METRICS"], "0")
            self.assertEqual(env["VC_HYBRID_WARM_PROFILES"], "")
        self.receipt(profile="cuda")
        profiles.set_profile(self.data, "cpu")
        self.assertNotIn("VC_HYBRID_POLICY", vcctl._env(self.data, self.plugin))
        profiles.set_profile(self.data, "auto")
        with patch.dict(os.environ, VC_HYBRID_WARM_PROFILES="cuda-all-d,cuda-all-e"):
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_WARM_PROFILES"], "cuda-all-d,cuda-all-e")
        with patch.dict(os.environ, VC_HYBRID_POLICY="313", VC_HYBRID_ACCEL="off"):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_POLICY"], "313")
            self.assertNotIn("VC_HYBRID_ACCEL", env)
        path = self.data / ".runtime/server-gui/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(hybridPolicy=dict(policy="111", graph=False, metrics=True))))
        env = vcctl._env(self.data, self.plugin)
        self.assertEqual(env["VC_HYBRID_POLICY"], "111")
        self.assertNotIn("VC_HYBRID_ACCEL", env)
        self.assertEqual(env["VC_HYBRID_METRICS"], "0")
        path.write_text('{"hybridPolicy":null}')
        with self.assertRaisesRegex(ValueError, "policy"):
            vcctl._env(self.data, self.plugin)

    def test_background_start_preserves_named_controls_only(self):
        with patch.dict(os.environ, VC_HYBRID_POLICY="111", VC_HYBRID_ACCEL="off", VC_HYBRID_SLOT="3",
                        VC_HYBRID_RTX_FAST="1", VC_HYBRID_RTX_VRAM_SECONDS="60"), \
             patch.object(vcctl.subprocess, "Popen") as start, \
             patch.object(vcctl, "_wait", return_value={"worker": {"state": "ready"}}):
            vcctl._start(self.data, 18888)
            env = start.call_args.kwargs["env"]
        self.assertEqual(env["VC_HYBRID_POLICY"], "111")
        self.assertEqual(env["VC_HYBRID_ACCEL"], "off")
        self.assertEqual(env["VC_HYBRID_RTX_FAST"], "1")
        self.assertEqual(env["VC_HYBRID_RTX_VRAM_SECONDS"], "60")
        self.assertNotIn("VC_HYBRID_SLOT", env)

    def test_local_scans_suggest_hybrid_unless_an_engine_is_selected(self):
        legacy = dict(path="legacy.zip", engine_id="vcc", kind="legacy")
        recipe = dict(path="hybrid.zip", engine_id="rvc-hybrid", kind="engine", runtime_state="missing")
        full = dict(recipe, path="local.zip", runtime_state="wheels", missing_tools=["uv"])
        invalid = dict(full, error="invalid", missing_tools=[])
        args = vcctl._parser().parse_args(["components", "scan", "--data-dir", str(self.data)])
        for selected, expected in (("", full), ("vcc", legacy), ("rvc-hybrid", full)):
            with patch.object(offline, "status", return_value={"engine_id": selected}), \
                 patch.object(offline, "scan", return_value=[legacy, invalid, recipe, full]):
                self.assertEqual(vcctl._execute(args)["packages"][0], expected)
        self.assertFalse((self.data / "state/active.json").exists())

    def test_local_scan_prefers_new_stable_release_only_for_equivalent_candidates(self):
        old = dict(engine_id="rvc-hybrid", version="1.3.0", kind="engine", runtime_state="wheels")
        newer = dict(old, version="1.4.0")
        latest = dict(old, version="1.10.0+build-2")
        preview = dict(old, version="2.0.0-rc.1")
        remote = dict(old, version="3.0.0", runtime_state="missing")
        official = dict(old, engine_id="rvc-official", version="4.0.0")
        legacy = dict(old, engine_id="vcc", version="0.1.0")
        args = vcctl._parser().parse_args(["components", "scan", "--data-dir", str(self.data)])
        for active, candidates, expected in (
            ("", [old, newer], [newer, old]),
            ("", [remote, preview, old, newer, latest], [latest, newer, old, preview, remote]),
            ("vcc", [old, official, newer, legacy], [legacy, newer, official, old]),
        ):
            with patch.object(offline, "status", return_value={"engine_id": active}), \
                 patch.object(offline, "scan", return_value=candidates):
                self.assertEqual(vcctl._execute(args)["packages"], expected)

    def test_server_policy_fences_old_workers_and_cpu_packages(self):
        with patch.dict(os.environ, VC_HYBRID_POLICY="333", VC_HYBRID_METRICS="1",
                        VC_HYBRID_WARM_PROFILES="cpu"):
            with self.assertRaisesRegex(ValueError, "newer"):
                vcctl._env(self.data, self.plugin)
            (self.plugin / "hybrid").mkdir()
            (self.plugin / "hybrid/policy.py").touch()
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_POLICY"], "111")
            self.assertEqual(env["VC_HYBRID_METRICS"], "1")
            self.assertEqual(env["VC_HYBRID_WARM_PROFILES"], "cpu")
            for names in ("cpu,cpu", "cpu,", "cpu,cuda,cuda-vec,cuda-all"):
                with patch.dict(os.environ, VC_HYBRID_WARM_PROFILES=names):
                    with self.assertRaisesRegex(ValueError, "WARM_PROFILES"):
                        vcctl._env(self.data, self.plugin)
            os.environ["VC_HYBRID_POLICY"] = "232"
            with self.assertRaises(ValueError):
                vcctl._env(self.data, self.plugin)
            self.receipt(profile="cuda")
            self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_POLICY"], "232")
            with patch.dict(os.environ, VC_HYBRID_ACCEL="graph"):
                self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_ACCEL"], "graph")
                self.assertNotIn("VC_HYBRID_ACCEL", vcctl._env(self.data))
            with patch.dict(os.environ, VC_HYBRID_ACCEL="other"):
                with self.assertRaises(ValueError):
                    vcctl._env(self.data, self.plugin)
            self.receipt("vcc")
            self.assertNotIn("VC_HYBRID_POLICY", vcctl._env(self.data, self.plugin))

    def test_checkout_cuda_libraries_do_not_override_explicit_or_portable_settings(self):
        self.receipt(profile="cuda")
        libs = self.data / ".venv/Lib/site-packages/torch/lib"
        libs.mkdir(parents=True)
        for dll in ("cudnn64_9.dll", "cudart64_13.dll"):
            (libs / dll).touch()
        with patch.object(vcctl, "ROOT", self.data), patch("shutil.which", return_value=None), patch.dict(os.environ):
            os.environ.pop("HYBRID_CUDA_DLL_DIR", None)
            checkout = self.data / ".runtime/offline"
            self.assertNotIn("HYBRID_CUDA_DLL_DIR", vcctl._env(self.data, self.plugin))
            self.assertEqual(vcctl._env(checkout, self.plugin)["HYBRID_CUDA_DLL_DIR"], str(libs))
            os.environ["HYBRID_CUDA_DLL_DIR"] = "custom"
            self.assertEqual(vcctl._env(checkout, self.plugin)["HYBRID_CUDA_DLL_DIR"], "custom")

    def test_device_failure_lock_and_repair(self):
        profiles.set_profile(self.data, "ort")
        with patch.object(profiles, "_check_device", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                profiles.set_profile(self.data, "npu")
        if os.name == "nt":
            with offline.lock(self.data), self.assertRaises(RuntimeError):
                profiles.set_profile(self.data, "cpu")
        self.assertEqual(profiles.details(self.data)["hybrid_profile"], "ort")
        (self.data / "state/hybrid-profile.json").write_bytes(b"{")
        self.assertTrue(profiles.details(self.data)["hybrid_profile_invalid"])
        self.assertNotIn(profiles.details(self.data)["hybrid_profile"], profiles.BASE)
        with self.assertRaises(ValueError):
            vcctl._env(self.data, self.plugin)
        args = vcctl._parser().parse_args(["engines", "profile", "cpu", "--data-dir", str(self.data)])
        self.assertEqual(vcctl._execute(args)["hybrid_profile"], "cpu")
        self.assertFalse(profiles.details(self.data)["hybrid_profile_invalid"])

    def test_runtime_variants_use_separate_preferences_and_safe_defaults(self):
        (self.plugin / "hybrid").mkdir()
        (self.plugin / "hybrid/policy.py").touch()
        with patch.dict(os.environ, VC_HYBRID_VARIANT="spoofed"):
            for variant, choices in (("ov-only", ["cpu"]), ("ort-only", ["ort"]),
                                     ("cuda-only", ["ort", "cuda-all"])):
                self.receipt(profile=variant)
                self.assertEqual(profiles.details(self.data)["hybrid_profiles"], choices)
                env = vcctl._env(self.data, self.plugin)
                self.assertEqual(env["VC_HYBRID_VARIANT"], variant)
                self.assertEqual(env["VC_HYBRID_PROFILE"], choices[0])
                with self.assertRaises(ValueError):
                    profiles.set_profile(self.data, "cuda-vec")
                with patch.dict(os.environ, VC_HYBRID_POLICY="333"):
                    env = vcctl._env(self.data, self.plugin)
                    self.assertEqual(env["VC_HYBRID_PROFILE"], "cuda-all" if variant == "cuda-only" else choices[0])
                    self.assertEqual(env["VC_HYBRID_POLICY"], "333" if variant == "cuda-only" else "111")
            with patch.object(profiles, "_check_device"):
                profiles.set_profile(self.data, "cuda-all")
            self.receipt(profile="cuda")
            self.assertEqual(profiles.details(self.data)["hybrid_profile"], "cpu")
            self.receipt(profile="cuda-only")
            self.assertEqual(profiles.details(self.data)["hybrid_profile"], "cuda-all")
            self.assertNotIn("VC_HYBRID_VARIANT", vcctl._env(self.data))

    def test_no_auto_fallback_to_gpu_or_worker_import_in_host(self):
        with patch.object(offline, "worker_python", return_value=self.plugin / "python.exe"):
            cmd = vcctl._command(self.data, self.plugin, 18888, "test")
        self.assertEqual(cmd[cmd.index("--plugin-dir") + 1], str(self.plugin / "hybrid"))
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PROFILE"], "cpu")
