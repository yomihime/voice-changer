"""Exercise the public BAT contracts without opening windows or audio devices."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
NATIVE_ZIP = "voice-changer-native-windows-x64.zip"
sys.path.insert(0, str(ROOT / "scripts"))
import launch


def host(instance, state="ready"):
    return {"service_id": "voice-changer-host", "api_version": 1, "instance_id": instance,
            "worker": {"state": state}}


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.options = argparse.Namespace(port=18888, data_dir=None, client=None, browser=False)

    def test_existing_host_is_only_reused(self):
        with patch.object(launch, "host_status", return_value=host("external")), \
             patch.object(launch, "open_client") as client, patch.object(launch.subprocess, "Popen") as process:
            launch.launch(self.options)
            client.assert_called_once()
            process.assert_not_called()
            self.options.data_dir = Path("other")
            with self.assertRaises(launch.PortConflict):
                launch.launch(self.options)
            process.assert_not_called()

    def test_port_race_does_not_attach_to_another_host(self):
        with patch.object(launch, "host_status", return_value=host("other")):
            with self.assertRaises(launch.PortConflict):
                launch.wait_for_host(18888, "requested")

    def test_failed_worker_leaves_host_available_for_diagnosis(self):
        with patch.object(launch, "host_status", return_value=host("external", "failed")), \
             patch.object(launch, "open_client") as client, patch("builtins.print") as log:
            launch.launch(self.options)
            client.assert_called_once()
            self.assertIn("Inference is unavailable", str(log.call_args_list))

    def test_conflict_never_starts_or_installs_anything(self):
        for kind in ("ForeignHttp", "InvalidHttp", "TcpOnly", "HttpTimeout"):
            with self.subTest(kind=kind), patch.object(launch, "host_status", return_value=None), \
                 patch.object(launch, "probe_endpoint", return_value=argparse.Namespace(kind=kind, ready=False)), \
                 patch.object(launch.manage, "ensure_installed") as prepare:
                with self.assertRaises(launch.PortConflict):
                    launch.launch(self.options)
                prepare.assert_not_called()

    def test_panel_stop_during_preparation_and_worker_startup(self):
        stop = launch.threading.Event()
        closed = argparse.Namespace(kind="Closed", ready=False)
        with patch.object(launch, "host_status", return_value=None), \
             patch.object(launch, "probe_endpoint", return_value=closed), \
             patch.object(launch.manage, "ensure_installed", side_effect=stop.set), \
             patch.object(launch.subprocess, "Popen") as process:
            launch.launch(self.options, stop)
            process.assert_not_called()
        with patch.object(launch, "host_status") as probe:
            launch.wait_for_host(18888, "requested", stop=stop)
            probe.assert_not_called()

    def test_start_failure_only_closes_our_pipe(self):
        closed = argparse.Namespace(kind="Closed")
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(launch.manage, "ROOT", Path(directory)), \
             patch.object(launch.manage, "RUNTIME", Path(directory)), \
             patch.object(launch, "host_status", return_value=None), \
             patch.object(launch, "probe_endpoint", return_value=closed), \
             patch.object(launch.manage, "ensure_installed"), patch.object(launch.manage, "launch_env"), \
             patch.object(launch, "wait_for_host", side_effect=RuntimeError("timeout")), \
             patch.object(launch.subprocess, "Popen") as process:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                launch.launch(self.options)
            process.return_value.stdin.close.assert_called_once()
            process.return_value.wait.assert_called_once()
            process.return_value.kill.assert_not_called()

    def test_empty_pretrain_explains_requirements_without_downloading(self):
        with tempfile.TemporaryDirectory() as directory, patch("builtins.print") as log:
            launch.show_weight_guidance(Path(directory))
            messages = str(log.call_args_list)
            self.assertIn("content_vec_500.onnx", messages)
            self.assertIn("Official", messages)
            self.assertNotIn("start-windows.bat", messages)
            self.assertIn("will not download", messages)
            self.assertFalse(list(Path(directory).iterdir()))


@unittest.skipUnless(os.name == "nt", "Windows launchers")
class DesktopEntryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="vc desktop ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "scripts").mkdir()
        for name in ("Start.bat", "StartServer.bat", "StartClient.bat", "Build.bat", "scripts/desktop.ps1", "scripts/windows-launcher.ps1",
                     "scripts/runtime-versions.json"):
            shutil.copyfile(ROOT / name, self.root / name)
        (self.root / "scripts/windows.ps1").write_text(
            "ConvertTo-Json -InputObject $args -Compress\nexit 0\n", encoding="utf-8")

    def run_bat(self, *args, env=None):
        return subprocess.run(["cmd.exe", "/d", "/c", *args], cwd=self.root, timeout=15,
                              text=True, capture_output=True, env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_default_starts_both_native_panels(self):
        (self.root / "StartServer.bat").write_text("@echo off\necho server\nexit /b 0\n")
        (self.root / "StartClient.bat").write_text("@echo off\necho client %*\nexit /b 0\n")
        result = self.run_bat("Start.bat")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["server", "client", "--local-server"])
        result = self.run_bat("Start.bat", "-DryRun", "-Port", "21012")
        self.assertIn("VoiceChangerServer.exe --port 21012", result.stdout)
        self.assertIn("VoiceChangerNative.exe --port 21012", result.stdout)

    def test_gui_opens_native_even_without_a_python_environment(self):
        launchers = self.root / "scripts/launchers"
        launchers.mkdir()
        (launchers / "StartServerNative.bat").write_text("@echo off\necho Native Server\nexit /b 0\n")
        (launchers / "StartServerPython.bat").write_text("@echo off\necho Python Server %*\nexit /b 0\n")
        for args in [("StartServer.bat",), ("StartServer.bat", "-Gui")]:
            result = self.run_bat(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "Native Server")
        self.assertEqual(self.run_bat("StartServer.bat", "-Python").stdout.strip(), "Python Server -Launcher")
        portable = self.root / ".runtime/portable/python.exe"
        portable.parent.mkdir(parents=True)
        portable.touch()
        self.assertEqual(self.run_bat("StartServer.bat").stdout.strip(), "Python Server")

    def test_missing_checkout_and_toolchain_explain_recovery(self):
        for action in ("Start.bat", "Build.bat"):
            result = self.run_bat(action, "-ClientOnly")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("git submodule update --init", result.stdout)
        self.make_client()
        env = {**os.environ, "PATH": os.environ["SystemRoot"] + r"\System32\WindowsPowerShell\v1.0"}
        result = self.run_bat("Build.bat", "-ClientOnly", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Rust", result.stdout + result.stderr)

    def make_client(self):
        frontend = self.root / "client/frontend"
        for directory in ("src", "src-tauri/src", "src-tauri/permissions", "src-tauri/bootstrap",
                          "src-tauri/capabilities"):
            (frontend / directory).mkdir(parents=True)
        (frontend / "assets.json").write_text('{"files":["index.html"],"directories":{"src":"src"}}')
        for name in ("index.html", "src/ui.js", "build.cjs", "package.json", "package-lock.json",
                     "src-tauri/src/main.rs", "src-tauri/Cargo.toml", "src-tauri/Cargo.lock",
                     "src-tauri/build.rs", "src-tauri/tauri.conf.json"):
            (frontend / name).touch()
        exe = frontend / "src-tauri/target/release/voice-changer-client.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        return exe

    def test_native_client_without_server(self):
        result = self.run_bat("StartClient.bat", "--port", "23456")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("git submodule update --init", result.stdout)
        native = self.root / "client/frontend/native"
        native.mkdir(parents=True)
        (native / "Start.bat").write_text('@echo off\necho [%~1][%~2][%~3]\nexit /b 7\n')
        missing = self.run_bat("StartClient.bat", "--port", "23456")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("Build.bat", missing.stdout)
        binary = native.parent / "build/native-x64/VoiceChangerNative.exe"
        binary.parent.mkdir(parents=True)
        binary.touch()
        result = self.run_bat("StartClient.bat", "--port", "23456", "sample file.wav")
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "[--port][23456][sample file.wav]")

    def test_dedicated_server_uses_managed_engine_if_selected(self):
        active = self.root / ".runtime/offline/state/active.json"
        active.parent.mkdir(parents=True)
        active.write_text(json.dumps({"current": {"engine_id": "rvc-hybrid"}}))
        result = self.run_bat("StartServer.bat", "-Console", "-DryRun", "-Port", "23212")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("vcctl host run --port 23212", result.stdout)

    def test_dedicated_server_without_client(self):
        result = self.run_bat("StartServer.bat", "-Port", "23456", "-DataDir", "isolated data")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1]),
                         ["-Action", "launch", "--port", "23456", "--data-dir", "isolated data"])

    def test_start_preserves_paths_and_isolation_flags(self):
        exe = self.make_client()
        result = self.run_bat("Start.bat", "-DataDir", "empty data", "-ProfileDir", "new profile",
                              "-Hidden", "-DenyMedia", "-Port", "23456")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1]), [
            "-Action", "launch", "--port", "23456", "--data-dir", "empty data", "--client", str(exe),
            "--connect", "http://127.0.0.1:23456/", "--profile-dir", str(self.root / "new profile"),
            "--hidden", "--deny-media",
        ])

    def test_portable_uses_client_only_when_present(self):
        portable = self.root / ".runtime/portable"
        portable.mkdir(parents=True)
        (portable / "python.exe").touch()
        result = self.run_bat("Start.bat", "-DryRun")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Host + Worker", result.stdout)
        self.assertNotIn("--connect", result.stdout)
        (self.root / "voice-changer-client.exe").touch()
        result = self.run_bat("Start.bat", "-DryRun")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--connect", result.stdout)

    def test_build_dry_run_creates_no_output(self):
        self.make_client()
        self.make_native()
        result = self.run_bat("Build.bat", "-DryRun")
        self.assertEqual(result.returncode, 0)
        self.assertIn("voice-changer-server-native-0.0.0-local-windows-x64.zip", result.stdout)
        self.assertIn("voice-changer-native-0.0.0-local-windows-x64.zip", result.stdout)
        self.assertNotIn("NSIS", result.stdout)
        self.assertFalse((self.root / "dist").exists())
        self.assertFalse((self.root / ".runtime").exists())

    def test_desktop_pair_does_not_require_tauri(self):
        self.make_native()
        result = self.run_bat("Build.bat", "-Desktop", "-DryRun")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("voice-changer-desktop-0.0.0-local-windows-x64.zip", result.stdout)
        self.assertIn("desktop.json", result.stdout)
        self.assertNotIn("NSIS", result.stdout)
        self.assertNotEqual(self.run_bat("Build.bat", "-Desktop", "-NativeOnly", "-DryRun").returncode, 0)
        self.assertFalse((self.root / "dist").exists())

    def test_independent_build_modes_do_not_require_other_clients(self):
        result = self.run_bat("Build.bat", "-ServerOnly", "-DryRun")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(NATIVE_ZIP, result.stdout)
        result = self.run_bat("Build.bat", "-NativeOnly", "-DryRun")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("git submodule update --init", result.stdout)
        self.make_client()
        result = self.run_bat("Build.bat", "-ClientOnly", "-DryRun")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(NATIVE_ZIP, result.stdout)
        self.assertIn("NSIS", result.stdout)
        self.assertFalse((self.root / "dist").exists())

    def make_native(self, mode="Release"):
        (self.root / "scripts/build-center.ps1").write_text(
            "param($OutputDirectory, $Options)\nWrite-Host 'Packaging desktop components'\nexit 0\n")
        frontend = self.root / "client/frontend"
        native = frontend / "native"
        native.mkdir(parents=True)
        (frontend / "LICENSE").write_bytes(b"project license")
        (native / "Build.bat").write_text(
            '@echo off\n'
            'if not "%VC_BUILD_DIR%"=="%CD%\\.runtime\\native-release-x64" exit /b 2\n'
            'echo %* | findstr /C:"-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded" >nul || exit /b 3\n'
            'mkdir "%VC_BUILD_DIR%\\config"\n'
            f'echo CMAKE_BUILD_TYPE:STRING={mode}>"%VC_BUILD_DIR%\\CMakeCache.txt"\n'
            'echo GUI>"%VC_BUILD_DIR%\\VoiceChangerNative.exe"\n'
            'echo licenses>"%VC_BUILD_DIR%\\THIRD-PARTY-NOTICES.txt"\n'
            'for %%F in (vc-native.exe config\\client.json user.wav VoiceChangerNative.pdb '
            'AGENTS.md gui.cpp) do echo private>"%VC_BUILD_DIR%\\%%F"\nexit /b 0\n')

    def test_native_release_is_isolated_and_contains_only_gui_and_licenses(self):
        self.make_native()
        dev = self.root / "client/frontend/build/native-x64"
        dev.mkdir(parents=True)
        (dev / "VoiceChangerNative.exe").write_bytes(b"dev")
        result = self.run_bat("Build.bat", "-NativeOnly", env={**os.environ, "VC_BUILD_DIR": str(dev)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((dev / "VoiceChangerNative.exe").read_bytes(), b"dev")
        output, = (self.root / "dist").iterdir()
        self.assertEqual({file.name for file in output.iterdir()}, {NATIVE_ZIP, "SHA256SUMS"})
        archive = output / NATIVE_ZIP
        self.assertEqual((output / "SHA256SUMS").read_text().strip(),
                         hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + NATIVE_ZIP)
        with zipfile.ZipFile(archive) as package:
            self.assertEqual(len(package.namelist()), 3)
            self.assertEqual(package.read("VoiceChangerNative.exe").strip(), b"GUI")
            self.assertEqual(package.read("licenses/VoiceChangerNative/LICENSE"), b"project license")
            self.assertEqual(package.read("licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt").strip(), b"licenses")

    def test_native_build_rejects_debug_and_conflicting_modes(self):
        self.make_native(mode="Debug")
        for action, extra in (("Build.bat", "-ClientOnly"), ("Build.bat", "-ServerOnly"), ("Start.bat", "-DryRun")):
            with self.subTest(action=action, extra=extra):
                result = self.run_bat(action, "-NativeOnly", extra)
                self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "dist").exists())
        result = self.run_bat("Build.bat", "-NativeOnly")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires a Release build", result.stdout)
        self.assertFalse(list((self.root / "dist").rglob("*.zip")))

    def make_tools(self):
        # Match desktop.ps1 after a cleanup or on a fresh checkout.
        version = json.loads((ROOT / "scripts/runtime-versions.json").read_bytes())["node"]["version"]
        folder = Path(".runtime") / f"node-{version}-win-x64"
        node = ROOT / folder / "node.exe"
        if not node.is_file():
            system = shutil.which("node.exe")
            if not system:
                self.skipTest("Node 24.20 or later (24.x) unavailable")
            major, minor, *_ = subprocess.check_output(
                [system, "--version"], text=True, timeout=5).strip().removeprefix("v").split(".")
            if major != "24" or int(minor) < 20:
                self.skipTest("Node 24.20 or later (24.x) unavailable")
            node = Path(system)
        tools = self.root / folder
        tools.mkdir(parents=True)
        shutil.copyfile(node, tools / "node.exe")
        (tools / "cargo.exe").touch()
        return tools

    def test_start_does_not_build_or_fetch_changed_or_missing_client(self):
        exe = self.make_client()
        frontend = self.root / "client/frontend"
        main = frontend / "src/ui.js"
        main.write_text("changed")
        future = exe.stat().st_mtime + 100
        os.utime(main, (future, future))
        result = self.run_bat("Start.bat", "-Tauri", "-Port", "18889")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Using existing Client", result.stdout)
        exe.unlink()
        result = self.run_bat("Start.bat", "-Tauri", "-Port", "18889")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Build.bat -ClientOnly", result.stdout)

    def test_combined_build_copies_only_expected_artifacts_and_preserves_previous_binaries(self):
        exe = self.make_client()
        self.make_native()
        exe.write_bytes(b"old exe")
        frontend = self.root / "client/frontend"
        (frontend / "src-tauri/tauri.conf.json").write_text('{"productName":"Demo Client","version":"1"}')
        nsis = "Demo Client_1_x64-setup.exe"
        installer = exe.parent / "bundle/nsis" / nsis
        installer.parent.mkdir(parents=True)
        installer.write_bytes(b"old installer")
        (self.root / "scripts/build-server.ps1").write_text(
            "param($Target, $OutputDirectory)\n"
            "if ($Target -ne 'lightweight') { exit 1 }\n"
            "New-Item -Type Directory $OutputDirectory | Out-Null\n"
            "Set-Content -LiteralPath \"$OutputDirectory/voice-changer-server-native-windows-x64.zip\" -Value 'server'\n"
            "Set-Content -LiteralPath \"$OutputDirectory/SHA256SUMS\" -Value 'old'\nexit 0\n")
        tools = self.make_tools()
        (tools / "npm.cmd").write_text(
            '@echo off\nif "%1"=="ci" exit /b 0\n'
            'if not "%*"=="run desktop:build -- --ci" exit /b 1\n'
            'echo exe>"src-tauri/target/release/voice-changer-client.exe"\n'
            f'echo installer>"src-tauri/target/release/bundle/nsis/{nsis}"\nexit /b 0\n')
        result = self.run_bat("Build.bat", "-WithTauri")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output, = (self.root / "dist").iterdir()
        expected = {exe.name, nsis, NATIVE_ZIP, "voice-changer-server-native-windows-x64.zip"}
        self.assertEqual({path.name for path in output.iterdir()}, expected | {"SHA256SUMS"})
        self.assertEqual(set((output / "SHA256SUMS").read_text().splitlines()),
                         {hashlib.sha256((output / name).read_bytes()).hexdigest() + "  " + name for name in expected})
        backup, = (self.root / ".runtime/client-backups").iterdir()
        self.assertEqual((backup / exe.name).read_bytes(), b"old exe")
        self.assertEqual((backup / nsis).read_bytes(), b"old installer")


if __name__ == "__main__":
    unittest.main()
