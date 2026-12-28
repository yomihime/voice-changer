"""Check the offline distribution boundary without loading Qt or CUDA."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import build_offline as builder, build_native_server as native, offline


class PackageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def native_fixture(self):
        binary_dir = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.ROOT)))
        for name in ("VoiceChangerServer.exe", "Native-Notices.txt"):
            (binary_dir / name).write_bytes(b"test")

        self.enterContext(patch.object(native, "BINARY_DIR", binary_dir))
        return binary_dir

    def test_native_launcher_keeps_job_monitor_and_excludes_gui_runtime(self):
        binary_dir = self.native_fixture()

        def files(pins):
            yield "python.exe", builder.ROOT / "LICENSE", None
            for name in pins:
                yield f"Lib/site-packages/{name}/__init__.py", builder.ROOT / "LICENSE", None

        output = self.root / "portable"
        with patch.object(builder, "runtime_files", files):
            native.build(binary_dir, output)
        with zipfile.ZipFile(output / native.NAME) as archive:
            names = set(archive.namelist())
            self.assertTrue({"VoiceChangerServer.exe", "scripts/native-setup.ps1", "vcctl.bat",
                             "scripts/vcctl.py", "scripts/windows-cuda-wheels.json", "scripts/bundle.py",
                             "_support/site-packages/psutil/__init__.py", "scripts/server_gui/voice-changer.png"} <= names)
            self.assertFalse(any("pyqt" in n.lower() or n.startswith("_runtime/")
                                 or (n.startswith("scripts/server_gui") and n.endswith(".py")) for n in names))
            self.assertIn(b"Scripts\\python.exe", archive.read("vcctl.bat"))
        self.assertEqual((output / "SHA256SUMS").read_text().split()[0],
                         hashlib.sha256((output / native.NAME).read_bytes()).hexdigest())

    def test_combined_build_is_accepted_by_installer_and_hashes_four_archives(self):
        self.native_fixture()
        output = self.root / "release"
        with patch.object(builder, "runtime_files", return_value=[("python.exe", builder.ROOT / "LICENSE", None)]), \
                patch.object(sys, "prefix", str(builder.ROOT / ".venv")), \
                patch.object(sys, "base_prefix", str(builder.ROOT / ".runtime/python/local")), \
                patch.object(builder.sysconfig, "get_platform", return_value="win-amd64"), \
                patch.object(sys, "version", "3.12.14"), \
                patch.object(sys, "argv", ["build_offline.py", "all", str(output)]):
            builder.main()
            with self.assertRaises(FileExistsError):
                builder.main()
        files = (builder.PLUGIN, builder.OFFICIAL, builder.RUNTIME, native.NAME)
        self.assertEqual(set((output / "SHA256SUMS").read_text().splitlines()),
                         {f"{hashlib.sha256((output / name).read_bytes()).hexdigest()}  {name}" for name in files})
        result = offline.plan(self.root, output / builder.PLUGIN, root=output)
        self.assertEqual(result["version"], builder.VERSION)
        self.assertEqual(result["runtime_state"], "available")
        with zipfile.ZipFile(output / builder.PLUGIN) as package:
            engine = json.loads(package.read("manifest.json"))
            self.assertEqual(engine["kind"], "engine")
            self.assertFalse(engine["wheels"])
            self.assertEqual(engine["resources"], ["hubert_base.pt", "rmvpe.onnx", "rmvpe.pt"])
            index = json.loads(package.read("files.json"))
            self.assertIn("server/worker.json", index)
            self.assertIn("server/voice_changer/RVC/backend/official_index.py", index)
            self.assertIn("server/voice_changer/RVC/backend/rvcn.dll", index)
            self.assertIn("third_party/rvc/LICENSE", index)
            for name, entry in index.items():
                self.assertFalse(name.startswith(("host/", "scripts/", "runtime/", "server/model_dir/", "server/pretrain/")))
                self.assertNotIn("stored_setting.json", name)
                self.assertFalse(name.endswith((".pt", ".pth", ".wav", ".onnx", ".pyc")))
                self.assertEqual(hashlib.sha256(package.read("payload/" + name)).hexdigest(), entry["sha256"])
        official = offline.plan(self.root, output / builder.OFFICIAL, root=output)
        self.assertEqual(official["engine_id"], "rvc-official")
        self.assertEqual(official["runtime"], result["runtime"])
        self.assertEqual(official["resources"], [
            "rvc-upstream-hubert-base/config.json", "rvc-upstream-hubert-base/preprocessor_config.json",
            "rvc-upstream-hubert-base/pytorch_model.bin", "rmvpe.pt",
        ])
        with zipfile.ZipFile(output / builder.OFFICIAL) as package:
            index = json.loads(package.read("files.json"))
            worker = json.loads(package.read("payload/server/worker.json"))
            vendor = json.loads(package.read("payload/third_party/rvc/vendor-manifest.json"))
            self.assertEqual(worker["engine_id"], official["engine_id"])
            self.assertEqual(worker["entry"], "official_worker.py")
            self.assertIn("server/official_worker.py", index)
            self.assertIn("server/voice_changer/RVC/backend/official_index.py", index)
            self.assertNotIn("server/voice_changer/RVC/backend/rvcn.dll", index)
            self.assertNotIn("server/voice_changer/RVC/backend/legacy.py", index)
            self.assertEqual(vendor["upstreamCommit"], "81eed5e8f68b6bed1789f682fe78cdd324495afc")
            self.assertIn("third_party/rvc/LICENSE", index)
            self.assertIn("third_party/rvc/UPSTREAM.md", index)
            self.assertFalse(any(n.endswith((".pt", ".pth", ".onnx", ".bin", ".wav")) for n in index))
        with zipfile.ZipFile(output / builder.RUNTIME) as package:
            runtime = json.loads(package.read("manifest.json"))
            self.assertEqual(runtime["kind"], "runtime")
            self.assertNotIn("resources", runtime)
            self.assertNotIn("wheels", runtime)
            self.assertEqual(engine["runtime"], runtime["runtime"])
            self.assertEqual(runtime["runtime"]["lock_sha256"], builder.manage.file_hash(builder.manage.LOCK))
            self.assertEqual(set(json.loads(package.read("files.json"))),
                             {*builder.LICENSES, builder.LOCK, "runtime/python.exe"})
        with zipfile.ZipFile(output / native.NAME) as package:
            for name in ("_runtime/python.exe", "host/__main__.py", "VoiceChangerServer.exe", "scripts/offline.py",
                         "scripts/engines.py", "scripts/recipes.py", "scripts/windows-cuda-wheels.json", "scripts/bundle.py",
                         "scripts/offline_tools.py", "scripts/vcctl.py", "scripts/server_gui/voice-changer.png",
                         "scripts/downloads.py", "scripts/runtime-versions.json", "packages/", "StartServer.bat",
                         "scripts/lan_control.py", "host/lan_admin.py"):
                self.assertIn(name, package.namelist())
            self.assertIn("scripts/hybrid_profiles.py", package.namelist())
            self.assertIn("scripts/hybrid_weights.py", package.namelist())
            self.assertIn("scripts/windows-hybrid-wheels.json", package.namelist())
            self.assertEqual(package.read("scripts/windows-hybrid-cuda.lock"),
                             (builder.ROOT / offline.HYBRID_CUDA_LOCK).read_bytes())
            self.assertEqual(package.read("scripts/windows-hybrid-torch.lock"),
                             (builder.ROOT / offline.HYBRID_TORCH_LOCK).read_bytes())
            self.assertEqual({n for n in package.namelist() if n.startswith("server/")},
                             {builder.LOCK, offline.HYBRID_LOCK})
            self.assertIn(b"host run", package.read("StartServer.bat"))
            self.assertNotIn("StartServerGUI.bat", package.namelist())
            self.assertIn(b"VoiceChangerServer.exe", package.read("StartServer.bat"))
            self.assertNotIn("scripts/server_gui.py", package.namelist())
            ctl = package.read("vcctl.bat")
            self.assertIn(b'"%~dp0scripts\\vcctl.py" %*', ctl)
            self.assertNotIn(b"cd ", ctl.lower())

    def test_lightweight_build_excludes_runtime_and_wheelhouse(self):
        self.native_fixture()
        output = self.root / "lightweight"
        with patch.object(builder, "runtime_files", return_value=[]), \
                patch.object(builder, "environment_files", side_effect=AssertionError("unexpected runtime")), \
                patch.object(sys, "prefix", str(builder.ROOT / ".venv")), \
                patch.object(sys, "base_prefix", str(builder.ROOT / ".runtime/python/local")), \
                patch.object(builder.sysconfig, "get_platform", return_value="win-amd64"), \
                patch.object(sys, "version", "3.12.14"), \
                patch.object(sys, "argv", ["build_offline.py", "lightweight", str(output)]):
            builder.main()
        files = {builder.PLUGIN, builder.OFFICIAL, builder.HYBRID, native.NAME}
        self.assertEqual({f.name for f in output.iterdir()}, files | {"SHA256SUMS"})
        self.assertEqual(set((output / "SHA256SUMS").read_text().splitlines()),
                         {f"{builder.manage.file_hash(output / name)}  {name}" for name in files})
        with zipfile.ZipFile(output / builder.PLUGIN) as package:
            self.assertFalse(json.loads(package.read("manifest.json"))["wheels"])
            self.assertFalse(any(name.startswith(("payload/runtime/", "payload/wheels/"))
                                 for name in package.namelist()))
        with offline._source(output / builder.HYBRID) as source:
            source.inspect()
            source.verify()
            self.assertEqual(source.manifest["engine"], "rvc-hybrid")
            self.assertEqual(source.manifest["profile"], "cpu")
            self.assertEqual(source.manifest["resources"], ["hubert_base.pt", "rmvpe.pt"])
            self.assertFalse(source.manifest["wheels"])
            self.assertEqual(set(source.files), {*builder.LICENSES, *offline.HYBRID_FILES, offline.HYBRID_LOCK})
            self.assertFalse(any(n.startswith(("third_party/", "runtime/", "wheels/")) or
                                 n.endswith((".pt", ".onnx", ".wav", ".pyc")) for n in source.files))
            worker = json.loads(source.archive.read("payload/hybrid/worker.json"))
            self.assertEqual(worker["engine_id"], "rvc-hybrid")
            self.assertIs(worker["front_bank"], True)
            self.assertFalse(any(n.endswith(".pth") for n in source.files))
        with self.assertRaisesRegex(ValueError, "Missing"):
            offline.plan(self.root, output / builder.HYBRID, root=output)

    def test_offline_hybrid_uses_separate_wheels_and_bundled_uv(self):
        output = self.root / "offline"
        wheels = self.root / "hybrid wheels"
        with patch.object(builder, "build", return_value=""), patch.object(builder, "plugin_files") as cuda, \
                patch.object(builder.subprocess, "run") as compile_native, \
                patch.object(builder, "hybrid_files") as hybrid, patch.object(native, "archive", return_value="") as app, \
                patch.object(sys, "prefix", str(builder.ROOT / ".venv")), \
                patch.object(sys, "base_prefix", str(builder.ROOT / ".runtime/python/local")), \
                patch.object(builder.sysconfig, "get_platform", return_value="win-amd64"), \
                patch.object(sys, "version", "3.12.14"), \
                patch.object(sys, "argv", ["build_offline.py", "all", str(output),
                                           "--hybrid-wheel-dir", str(wheels)]):
            builder.main()
        self.assertEqual([call.args[0] for call in cuda.call_args_list], [None, None])
        compile_native.assert_called_once()
        self.assertEqual(cuda.call_args_list[0].kwargs["native"].name, "rvcn.dll")
        hybrid.assert_called_once_with(wheels, cuda=False, source=builder.HYBRID_ROOT)
        app.assert_called_once_with(native.BINARY_DIR, output, offline=True, include_uv=True)
        with patch.object(builder, "runtime_files", return_value=[]):
            inputs = list(native.sources(native.BINARY_DIR, offline=True, include_uv=True))
        self.assertIn(("_runtime/uv.exe", builder.ROOT / ".runtime/uv/uv.exe",
                       builder.offline_tools.uv_pin()["exe_sha256"]), inputs)
        notice = "third_party/uv/LICENSE-MIT"
        self.assertIn((notice, builder.ROOT / notice, None), inputs)
        self.assertIn("Astral Software Inc.", (builder.ROOT / notice).read_text())

    def test_trim_applies_only_to_launcher_and_preserves_notices(self):
        excluded = {
            "Lib/site-packages/PyWin32.chm", "Lib/site-packages/pythonwin/Scintilla.dll",
            "Lib/site-packages/pythonwin/pywin/framework/app.py", "DLLs/_tkinter.pyd",
            "DLLs/tcl86t.dll", "DLLs/tk86t.dll", "Lib/tkinter/__init__.py",
            "Lib/idlelib/main.py", "Lib/turtledemo/clock.py", "Lib/turtle.py",
        }
        retained = {
            "Lib/site-packages/pythonwin/License.txt", "Lib/site-packages/pythonwin/Scintilla-License.txt",
            "Lib/site-packages/pythonwin/pywin/idle/LICENSE.txt", "Lib/site-packages/pywin32.pth",
            "Lib/site-packages/pywin32-312.dist-info/RECORD", "Lib/site-packages/win32/win32api.pyd",
            "Lib/site-packages/PyQt6/Qt6/bin/Qt6Gui.dll", "DLLs/_ssl.pyd", "pythonw.exe", "python.exe",
        }
        records = [(name, self.root / name, None) for name in retained | excluded]
        with patch.object(builder, "runtime_files", return_value=records):
            launcher = {n.removeprefix("_runtime/") for n, _, _ in builder.launcher_files()
                        if n.startswith("_runtime/")}
            worker = {n.removeprefix("runtime/") for n, _, _ in builder.environment_files()
                      if n.startswith("runtime/")}
        self.assertEqual(launcher, retained)
        self.assertEqual(worker, retained | excluded)

    def test_launcher_has_no_inference_dependencies(self):
        with patch.object(builder, "runtime_files", return_value=[]) as runtime:
            list(builder.launcher_files())
        deps = runtime.call_args.args[0]
        self.assertTrue({"httpx", "pyqt6", "cryptography", "websockets", "packaging"} <= deps.keys())
        self.assertFalse({"torch", "numpy", "onnxruntime-gpu", "fastapi"} & deps.keys())

    def test_runtime_excludes_weights_and_private_files(self):
        for name in ("../../Scripts/tool.exe", "onnxruntime/datasets/mul.onnx", "torchcrepe/assets/full.pth",
                     "torchfcpe/assets/fcpe.pt", "sample.wav", "pkg.dist-info/direct_url.json",
                     *(f"pkg/{name.upper()}" for name in builder.manage.PRIVATE_NAMES)):
            self.assertFalse(builder.include_dependency(PurePosixPath(name)), name)
        for name in ("pywin32.pth", "distutils-precedence.pth", "torch/lib/c10.dll", "pkg.dist-info/licenses/LICENSE"):
            self.assertTrue(builder.include_dependency(PurePosixPath(name)), name)

    def test_wheel_native_libraries_survive_hidden_directory_filter(self):
        for dll in ("sklearn/.libs/vcomp140.dll", "sklearn/.libs/msvcp140.dll"):
            self.assertTrue(builder.include_dependency(PurePosixPath(dll)))
            for invalid in ("../", "pkg/.private/", "pkg/.git/"):
                self.assertFalse(builder.include_dependency(PurePosixPath(invalid + dll)))

    def test_modified_dependency_or_duplicate_path_never_publishes_archive(self):
        source = builder.ROOT / "LICENSE"
        for i, entries in enumerate(([("file", source, "0" * 64)], [("file", source, None), ("FILE", source, None)])):
            output = self.root / f"bad-{i}.zip"
            with self.assertRaises(RuntimeError):
                builder.build(output, entries, kind="engine")
            self.assertFalse(output.exists())

    def test_wheels_require_a_complete_compatible_locked_set(self):
        lock = self.root / "test.lock"
        wheel = self.root / "sample_pkg-1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as bundle:
            bundle.writestr("sample_pkg/__init__.py", b"")
            bundle.writestr("sample_pkg-1.0.dist-info/WHEEL", b"Wheel-Version: 1.0\n")
        digest = builder.manage.file_hash(wheel)
        pin = f"sample-pkg==1.0 --hash=sha256:{digest}\n"
        lock.write_text(pin)
        (self.root / "private.txt").write_text("not a wheel")
        items = builder.wheel_files(self.root, lock)
        self.assertEqual(items, [(f"wheels/{wheel.name}", wheel, digest)])
        records = {items[0][0]: {"sha256": digest}, builder.LOCK: {"sha256": builder.manage.file_hash(lock)}}
        manifest = builder.package_metadata(records, "engine")
        self.assertTrue(json.loads(manifest["manifest.json"])["wheels"])
        lock.write_text(pin + pin.replace("sample-pkg", "missing"))
        with self.assertRaisesRegex(ValueError, "Missing wheels"):
            builder.wheel_files(self.root, lock)
        lock.write_text(pin)
        wheel.write_bytes(b"unexpected contents")
        with self.assertRaisesRegex(ValueError, "does not match"):
            builder.wheel_files(self.root, lock)
        lock.write_text(pin.replace(digest, builder.manage.file_hash(wheel)))
        with self.assertRaisesRegex(ValueError, "Not a wheel"):
            builder.wheel_files(self.root, lock)
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("setup.py", b"")
        lock.write_text(pin.replace(digest, builder.manage.file_hash(wheel)))
        with self.assertRaisesRegex(ValueError, "Missing wheel metadata"):
            builder.wheel_files(self.root, lock)
        wheel.rename(self.root / "sample_pkg-1.0-cp310-cp310-linux_x86_64.whl")
        with self.assertRaisesRegex(ValueError, "incompatible"):
            builder.wheel_files(self.root, lock)

    def test_explicit_wheel_lock_replaces_only_hashes_for_both_components(self):
        base = self.root / "default.lock"
        base.write_text("sample-pkg==1.0 --hash=sha256:" + "0" * 64)
        wheel = self.root / "sample_pkg-1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as bundle:
            bundle.writestr("sample_pkg-1.0.dist-info/WHEEL", b"Wheel-Version: 1.0\n")
        alternate = self.root / "wheel hashes.lock"
        alternate.write_text("Sample_Pkg==1.0 --hash=sha256:" + builder.manage.file_hash(wheel))
        with patch.object(builder.manage, "LOCK", base):
            default, default_digest = builder.select_lock(None)
            self.assertEqual(default, base)
            with self.assertRaisesRegex(ValueError, "does not match"):
                builder.wheel_files(self.root, default)
            lock, digest = builder.select_lock(alternate)
            self.assertNotEqual(default_digest, digest)
            engine = list(builder.plugin_files(self.root, lock, digest))
            with patch.object(builder, "runtime_files", return_value=[]) as runtime_files:
                runtime = list(builder.environment_files(lock, digest))
            runtime_files.assert_called_once_with({"sample-pkg": "1.0"})
            self.assertIn((f"wheels/{wheel.name}", wheel, builder.manage.file_hash(wheel)), engine)
            for sources in (engine, runtime):
                self.assertIn((builder.LOCK, alternate, builder.manage.file_hash(alternate)), sources)
            self.assertEqual(builder.manage.file_hash(base), default_digest)

    def test_wheel_lock_cannot_change_pins_or_supply_sources(self):
        default = self.root / "default.lock"
        alternate = self.root / "wheel.lock"
        first = "pkg==1.0 --hash=sha256:" + "1" * 64 + "\n"
        second = first.replace("pkg", "pkg2")
        default.write_text(first + second)
        with patch.object(builder.manage, "LOCK", default):
            for change in (first, first + second + first.replace("pkg", "pkg3"),
                           first.replace("1.0", "1.1") + second, first + second + "pkg @ file:///extra.whl",
                           first + second + "--find-links other", first + second + first):
                alternate.write_text(change)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    builder.select_lock(alternate)

    def test_wheel_directory_entry_cannot_be_a_folder_or_link(self):
        lock = self.root / "test.lock"
        lock.write_text("pkg==1 --hash=sha256:" + "1" * 64)
        (self.root / "pkg-1-py3-none-any.whl").mkdir()
        with self.assertRaisesRegex(ValueError, "regular wheel"):
            builder.wheel_files(self.root, lock)
        with patch.object(Path, "resolve", return_value=self.root.parent):
            with self.assertRaisesRegex(ValueError, "unlinked"):
                builder.wheel_files(self.root, lock)

    @unittest.skipUnless(os.name == "nt", "Windows batch launchers")
    def test_bat_targets_and_conflicts(self):
        def dry_run(*flags):
            return subprocess.run(["cmd.exe", "/d", "/c", "Build.bat", *flags, "-DryRun"], cwd=builder.ROOT,
                                  timeout=20, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

        for flag, target in (("-Lightweight", "lightweight"), ("-Offline", "all"), ("-LauncherOnly", "launcher"),
                             ("-PluginOnly", "plugin"), ("-HybridOnly", "hybrid"),
                             ("-RuntimeOnly", "runtime")):
            result = dry_run(flag)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"build ({target})".encode(), result.stdout)
        self.assertEqual(dry_run("-PluginOnly", "-WheelDir", "local wheels").returncode, 0)
        self.assertEqual(dry_run("-Offline", "-WheelDir", "local wheels", "-WheelLock", "trusted.lock").returncode, 0)
        self.assertEqual(dry_run("-Offline", "-HybridWheelDir", "cpu wheels").returncode, 0)
        self.assertIn(b"build (hybrid-cuda)", dry_run("-HybridCudaOnly", "-WheelDir", "gpu wheels").stdout)
        self.assertIn(b"Hybrid", dry_run("-Desktop").stdout)
        self.assertIn(b"VoiceChangerServer.exe", dry_run("-Lightweight").stdout)
        self.assertIn(b"scripts/server_gui.py", dry_run("-PythonLauncher").stdout)
        for flags in (("-PythonLauncher", "-Lightweight"), ("-PythonLauncher", "-NativeServer"),
                      ("-Lightweight", "-Offline"), ("-Lightweight", "-WheelDir", "wheels"),
                      ("-Offline", "-ServerOnly"), ("-PluginOnly", "-LauncherOnly"), ("-NativeOnly", "-PluginOnly"),
                      ("-RuntimeOnly", "-PluginOnly"), ("-RuntimeOnly", "-WheelDir", "wheels"),
                      ("-HybridOnly", "-OfficialOnly"), ("-HybridCudaOnly",), ("-HybridWheelDir", "wheels"),
                      ("-HybridOnly", "-WheelDir", "wheels", "-WheelLock", "trusted.lock"),
                      ("-LauncherOnly", "-WheelDir", "wheels"), ("-WheelDir", "wheels"),
                      ("-PluginOnly", "-WheelLock", "trusted.lock"), ("-Offline", "-WheelLock", "trusted.lock")):
            self.assertNotEqual(dry_run(*flags).returncode, 0)


if __name__ == "__main__":
    unittest.main()
