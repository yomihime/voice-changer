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

from scripts import build_offline as builder, offline


class PackageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def test_combined_build_is_accepted_by_installer_and_hashes_three_archives(self):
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
        files = (builder.PLUGIN, builder.RUNTIME, builder.LAUNCHER)
        self.assertEqual(set((output / "SHA256SUMS").read_text().splitlines()),
                         {f"{hashlib.sha256((output / name).read_bytes()).hexdigest()}  {name}" for name in files})
        result = offline.plan(self.root, output / builder.PLUGIN, root=output)
        self.assertEqual(result["version"], builder.VERSION)
        self.assertEqual(result["runtime_state"], "available")
        with zipfile.ZipFile(output / builder.PLUGIN) as package:
            engine = json.loads(package.read("manifest.json"))
            self.assertEqual(engine["kind"], "engine")
            self.assertFalse(engine["wheels"])
            self.assertEqual(engine["resources"], ["hubert_base.pt", "rmvpe.pt"])
            index = json.loads(package.read("files.json"))
            self.assertIn("server/worker.json", index)
            self.assertIn("third_party/rvc/LICENSE", index)
            for name, entry in index.items():
                self.assertFalse(name.startswith(("host/", "scripts/", "runtime/", "server/model_dir/", "server/pretrain/")))
                self.assertNotIn("stored_setting.json", name)
                self.assertFalse(name.endswith((".pt", ".pth", ".wav", ".onnx", ".pyc")))
                self.assertEqual(hashlib.sha256(package.read("payload/" + name)).hexdigest(), entry["sha256"])
        with zipfile.ZipFile(output / builder.RUNTIME) as package:
            runtime = json.loads(package.read("manifest.json"))
            self.assertEqual(runtime["kind"], "runtime")
            self.assertNotIn("resources", runtime)
            self.assertNotIn("wheels", runtime)
            self.assertEqual(engine["runtime"], runtime["runtime"])
            self.assertEqual(runtime["runtime"]["lock_sha256"], builder.manage.file_hash(builder.manage.LOCK))
            self.assertEqual(set(json.loads(package.read("files.json"))),
                             {*builder.LICENSES, builder.LOCK, "runtime/python.exe"})
        with zipfile.ZipFile(output / builder.LAUNCHER) as package:
            for name in ("_runtime/python.exe", "host/__main__.py", "scripts/server_gui.py", "scripts/offline.py",
                         "scripts/offline_tools.py", "scripts/vcctl.py", "scripts/server_gui/voice-changer.png",
                         "packages/", "StartServerGUI.bat"):
                self.assertIn(name, package.namelist())
            self.assertFalse(any(n.startswith("server/") for n in package.namelist()))
            self.assertIn(b"host run %*", package.read("StartServer.bat"))
            ctl = package.read("vcctl.bat")
            self.assertIn(b'"%~dp0scripts\\vcctl.py" %*', ctl)
            self.assertNotIn(b"cd ", ctl.lower())

    def test_launcher_has_no_inference_dependencies(self):
        with patch.object(builder, "runtime_files", return_value=[]) as runtime:
            list(builder.launcher_files())
        deps = runtime.call_args.args[0]
        self.assertTrue({"httpx", "pyqt6", "cryptography", "websockets"} <= deps.keys())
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

        for flag, target in (("-Offline", "all"), ("-LauncherOnly", "launcher"), ("-PluginOnly", "plugin"),
                             ("-RuntimeOnly", "runtime")):
            result = dry_run(flag)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"Offline build ({target})".encode(), result.stdout)
        self.assertEqual(dry_run("-PluginOnly", "-WheelDir", "local wheels").returncode, 0)
        self.assertEqual(dry_run("-Offline", "-WheelDir", "local wheels", "-WheelLock", "trusted.lock").returncode, 0)
        for flags in (("-Offline", "-ServerOnly"), ("-PluginOnly", "-LauncherOnly"), ("-NativeOnly", "-PluginOnly"),
                      ("-RuntimeOnly", "-PluginOnly"), ("-RuntimeOnly", "-WheelDir", "wheels"),
                      ("-LauncherOnly", "-WheelDir", "wheels"), ("-WheelDir", "wheels"),
                      ("-PluginOnly", "-WheelLock", "trusted.lock"), ("-Offline", "-WheelLock", "trusted.lock")):
            self.assertNotEqual(dry_run(*flags).returncode, 0)


if __name__ == "__main__":
    unittest.main()
