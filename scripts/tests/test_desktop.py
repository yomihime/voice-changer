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

ROOT = Path(__file__).resolve().parents[2]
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
            self.assertIn("start-windows.bat", messages)
            self.assertFalse(list(Path(directory).iterdir()))


@unittest.skipUnless(os.name == "nt", "Windows launchers")
class DesktopEntryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="vc desktop ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "scripts").mkdir()
        for name in ("Start.bat", "StartServer.bat", "StartServerGUI.bat", "StartClient.bat", "Build.bat", "scripts/desktop.ps1", "scripts/windows-launcher.ps1",
                     "scripts/runtime-versions.json"):
            shutil.copyfile(ROOT / name, self.root / name)
        (self.root / "scripts/windows.ps1").write_text(
            "ConvertTo-Json -InputObject $args -Compress\nexit 0\n", encoding="utf-8")

    def run_bat(self, *args, env=None):
        return subprocess.run(["cmd.exe", "/d", "/c", *args], cwd=self.root, timeout=15,
                              text=True, capture_output=True, env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_gui_shortcut_forwards_to_server_without_opening_a_window(self):
        (self.root / "StartServer.bat").write_text("@echo off\necho %*\nexit /b 0\n")
        result = self.run_bat("StartServerGUI.bat")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "-Gui")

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
        result = self.run_bat("StartClient.bat", "--port", "23456", "sample file.wav")
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "[--port][23456][sample file.wav]")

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
        result = self.run_bat("Build.bat", "-DryRun")
        self.assertEqual(result.returncode, 0)
        self.assertIn("vcclient-windows-cuda.zip", result.stdout)
        self.assertIn("NSIS", result.stdout)
        self.assertFalse((self.root / "dist").exists())

    def make_tools(self):
        node = ROOT / ".runtime/node-v24.20.0-win-x64/node.exe"
        if not node.is_file():
            self.skipTest("Local Node 24 toolchain unavailable")
        tools = self.root / ".runtime/node-v24.20.0-win-x64"
        tools.mkdir(parents=True)
        shutil.copyfile(node, tools / "node.exe")
        (tools / "cargo.exe").touch()
        return tools

    def test_changed_asset_builds_only_exe_then_reuses_even_with_older_exe_timestamp(self):
        exe = self.make_client()
        tools = self.make_tools()
        (tools / "npm.cmd").write_text("@exit /b 1\n")
        frontend = self.root / "client/frontend"
        main = frontend / "src/ui.js"
        main.write_text("changed")
        future = exe.stat().st_mtime + 100
        os.utime(main, (future, future))
        cli = frontend / "node_modules/.bin/tauri.cmd"
        cli.parent.mkdir(parents=True)
        cli.write_text('@echo off\nif not "%*"=="build --no-bundle --ci" exit /b 1\n'
                       'echo build>>count.txt\necho exe>"src-tauri/target/release/voice-changer-client.exe"\n')
        for _ in range(2):
            result = self.run_bat("Start.bat", "-Port", "18889")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((frontend / "count.txt").read_text().splitlines(), ["build"])
        main.write_text("changed again")
        result = self.run_bat("Start.bat", "-Port", "18889")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((frontend / "count.txt").read_text().splitlines(), ["build", "build"])

    def test_combined_build_copies_only_expected_artifacts_and_preserves_previous_binaries(self):
        exe = self.make_client()
        exe.write_bytes(b"old exe")
        frontend = self.root / "client/frontend"
        (frontend / "src-tauri/tauri.conf.json").write_text('{"productName":"Demo Client","version":"1"}')
        nsis = "Demo Client_1_x64-setup.exe"
        installer = exe.parent / "bundle/nsis" / nsis
        installer.parent.mkdir(parents=True)
        installer.write_bytes(b"old installer")
        (self.root / "scripts/windows.ps1").write_text(
            "if ($args[1] -ne 'build' -or $args[2] -ne '--output') { exit 1 }\n"
            "Set-Content -LiteralPath $args[3] -Value 'server'\nexit 0\n")
        tools = self.make_tools()
        (tools / "npm.cmd").write_text(
            '@echo off\nif "%1"=="ci" exit /b 0\n'
            'if not "%*"=="run desktop:build -- --ci" exit /b 1\n'
            'echo exe>"src-tauri/target/release/voice-changer-client.exe"\n'
            f'echo installer>"src-tauri/target/release/bundle/nsis/{nsis}"\nexit /b 0\n')
        result = self.run_bat("Build.bat")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output, = (self.root / "dist").iterdir()
        expected = {exe.name, nsis, "vcclient-windows-cuda.zip"}
        self.assertEqual({path.name for path in output.iterdir()}, expected | {"SHA256SUMS"})
        self.assertEqual(set((output / "SHA256SUMS").read_text().splitlines()),
                         {hashlib.sha256((output / name).read_bytes()).hexdigest() + "  " + name for name in expected})
        backup, = (self.root / ".runtime/client-backups").iterdir()
        self.assertEqual((backup / exe.name).read_bytes(), b"old exe")
        self.assertEqual((backup / nsis).read_bytes(), b"old installer")


if __name__ == "__main__":
    unittest.main()
