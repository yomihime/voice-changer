"""Installation integrity and distribution data boundaries."""

import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("vcclient_manage", Path(__file__).resolve().parents[1] / "manage.py")
manage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manage)


class DownloadIntegrityTest(unittest.TestCase):
    def test_corrupt_download_is_never_promoted_to_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "tool.zip"
            with patch.object(manage.urllib.request, "urlopen", return_value=io.BytesIO(b"corrupted")):
                with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                    manage.verified_download("https://example.invalid/tool.zip", "0" * 64, target)
            self.assertFalse(target.exists())

    def test_existing_archive_is_checked_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "tool.zip"
            target.write_bytes(b"verified archive")
            with patch.object(manage.urllib.request, "urlopen") as request:
                manage.verified_download("https://example.invalid/tool.zip", manage.file_hash(target), target)
                request.assert_not_called()


class DistributionBoundaryTest(unittest.TestCase):
    def test_client_launcher_is_packaged(self):
        self.assertIn("Start.bat", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn("scripts/windows/start-client-windows.bat", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn("scripts/start-client.ps1", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn("scripts/windows-launcher.ps1", manage.PACKAGE_SUPPORT_FILES)

    def test_legacy_assets_are_copied_without_compiling_and_old_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "client/demo/dist"
            (source / "assets").mkdir(parents=True)
            (source / "index.html").write_text("upstream", encoding="utf-8")
            (source / "assets/ui.js").write_text("upstream-js", encoding="utf-8")
            runtime = root / ".runtime"
            (runtime / "frontend").mkdir(parents=True)
            (runtime / "frontend/old.js").write_text("old fork output", encoding="utf-8")
            with patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", runtime), \
                    patch.object(manage, "run") as run:
                manage.build_frontend()
                self.assertEqual((runtime / "frontend.sha256").read_text(), manage.frontend_fingerprint())
            run.assert_not_called()
            self.assertEqual((runtime / "frontend/index.html").read_text(), "upstream")
            self.assertEqual((runtime / "frontend/assets/ui.js").read_text(), "upstream-js")
            self.assertFalse((runtime / "frontend/old.js").exists())
            backups = list(runtime.glob("frontend-backup-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / "old.js").read_text(), "old fork output")
        self.assertNotIn("start-frontend-windows.bat", manage.PACKAGE_SUPPORT_FILES)

    def test_server_gui_is_packaged(self):
        self.assertIn("StartServer.bat", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn("scripts/launchers/StartServerPython.bat", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn(manage.ROOT / "host/lan.py", manage.application_files())
        self.assertIn("scripts/windows/server-gui-windows.bat", manage.PACKAGE_SUPPORT_FILES)
        self.assertIn("scripts/server-gui.ps1", manage.PACKAGE_SUPPORT_FILES)
        for name in ("scripts/server_gui.py", "scripts/server_gui/app.py", "scripts/server_gui/view.py",
                     "scripts/server_gui/i18n.py",
                     "scripts/server_gui/voice-changer.png",
                     "scripts/server_gui/diagnostics.py",
                     "scripts/server_gui/runtime.py", "scripts/server_gui/__init__.py",
                     "server/requirements/windows-gui.lock", "docs/server-gui.md"):
            self.assertIn(name, manage.PACKAGE_SUPPORT_FILES)

    def test_gui_dependency_check_rejects_missing_or_different_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "gui.lock"
            lock.write_text("example-gui==1.2.3 \\\n    --hash=sha256:fixture\n", encoding="utf-8")
            requirements = manage.gui_requirements()
            for package in ("httpx", "cryptography", "uvicorn", "starlette", "pyqt6", "httpcore"):
                self.assertIn(package + "==", requirements)
            self.assertNotIn("torch==", requirements)
            with patch.object(manage, "gui_requirements", return_value=lock.read_text()):
                with patch.object(manage.metadata, "version", return_value="1.2.3"):
                    self.assertTrue(manage.gui_dependencies_ready())
                with patch.object(manage.metadata, "version", return_value="1.2.4"):
                    self.assertFalse(manage.gui_dependencies_ready())
                with patch.object(manage.metadata, "version", side_effect=manage.metadata.PackageNotFoundError):
                    self.assertFalse(manage.gui_dependencies_ready())

    def test_retired_desktop_builder_is_not_packaged(self):
        self.assertNotIn("scripts/desktop.py", manage.PACKAGE_SUPPORT_FILES)

    def test_portable_prune_removes_only_build_and_test_payloads(self):
        with tempfile.TemporaryDirectory() as directory:
            portable = Path(directory) / "portable"
            runtime = portable / "Lib/site-packages/torch/torch_cuda.dll"
            runtime.parent.mkdir(parents=True)
            runtime.write_text("runtime", encoding="utf-8")
            for relative in (
                "Lib/site-packages/onnx/backend/test/data/case.pb",
                "Lib/site-packages/pkg_resources/tests/data/case.txt",
                "Lib/site-packages/torch/include/header.h",
            ):
                target = portable / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("fixture", encoding="utf-8")
            manage.prune_portable_runtime(portable)
            self.assertTrue(runtime.is_file())
            self.assertFalse((portable / "Lib/site-packages/onnx/backend/test").exists())
            self.assertFalse((portable / "Lib/site-packages/torch/include").exists())

    def test_personal_data_is_excluded_from_application_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keep = {
                "server/MMVCServerSIO.py",
                "host/__main__.py",
                "host/pcm.py",
                "host/sessions.py",
                "server/restapi/pcm.py",
                "server/restapi/shared_legacy.py",
                "server/vcc_worker.py",
                "server/voice_changer/RVC/backend/hybrid.py",
                "third_party/rvc/LICENSE",
                "third_party/rvc/patches/runtime.patch",
            }
            private = {"server/stored_setting.json", "server/model_dir/0/sample_voice.pth", "server/pretrain/hubert.pt",
                       "server/keys/private.key", "server/upload_dir/input.wav", ".architecture-refactor/notes.md",
                       "server/voice_changer/AGENTS.md", "server/voice_changer/.agent-workspace/script.py",
                       "server/voice_changer/user_notes.md", "server/voice_changer/config.json",
                       "Codex任务书.md", "server/voice_changer/RVC/__pycache__/module.pyc"}
            for name in keep | private:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("fixture", encoding="utf-8")
            with patch.object(manage, "ROOT", root):
                actual = {p.relative_to(root).as_posix() for p in manage.application_files()}
            self.assertEqual(actual, keep)

    def test_archive_requires_exact_contents_and_hashes(self):
        import hashlib
        manifest = {"files": {"Start.bat": hashlib.sha256(b"ok").hexdigest()}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "server.zip"
            for payload, extra, error in ((b"ok", False, None), (b"ok", True, "file list"),
                                          (b"changed", False, "checksum")):
                with zipfile.ZipFile(path, "w") as bundle:
                    bundle.writestr("vcclient-windows-cuda/Start.bat", payload)
                    bundle.writestr("vcclient-windows-cuda/package-manifest.json", manage.manifest_bytes(manifest))
                    if extra:
                        bundle.writestr("vcclient-windows-cuda/AGENTS.md", b"private fixture")
                if error:
                    with self.assertRaisesRegex(RuntimeError, error):
                        manage.verify_archive(path, manifest)
                else:
                    manage.verify_archive(path, manifest)

    def test_fixed_browser_file_list_and_support_files_exist(self):
        root = manage.ROOT / "client/demo/dist"
        files = (manage.ROOT / "scripts/windows/browser-files.txt").read_text().splitlines()
        self.assertIn("index.html", files)
        self.assertIn("index.js", files)
        for name in files:
            self.assertTrue((root / name).is_file(), name)
            self.assertTrue((root / name).resolve().is_relative_to(root))
        for name in manage.PACKAGE_SUPPORT_FILES:
            self.assertTrue((manage.ROOT / name).is_file(), name)

    def test_installation_stamp_is_not_written_on_build_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", root / ".runtime"),
                  patch.object(manage.sys, "prefix", str(root / ".venv")),
                  patch.object(manage.sys, "version_info", (3, 12)), patch.object(manage, "run"),
                  patch.object(manage, "build_frontend", side_effect=RuntimeError("build failed"))):
                with self.assertRaisesRegex(RuntimeError, "build failed"):
                    manage.install()
            self.assertFalse((root / ".runtime/installed.sha256").exists())

    def test_repair_installs_pins_without_sync_or_rebuilding_frontend(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", root),
                  patch.object(manage.sys, "prefix", str(root / ".venv")),
                  patch.object(manage.sys, "version_info", (3, 12)), patch.object(manage, "run") as run,
                  patch.object(manage, "check") as check, patch.object(manage, "build_frontend") as build):
                manage.install(repair=True)
                command = run.call_args_list[0].args[0]
                self.assertEqual(command[1:7], ["pip", "install", "-r", manage.LOCK, "-r", manage.GUI_LOCK])
                self.assertIn("--require-hashes", command)
                build.assert_not_called()
                check.assert_called_once()
                self.assertTrue((root / "installed.sha256").is_file())

    def test_linux_source_does_not_bootstrap_windows_tools(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(manage.sys, "platform", "linux"), \
                patch.object(manage, "ROOT", Path(temp)), patch.object(manage, "RUNTIME", Path(temp)), \
                patch.object(manage, "install") as install:
            manage.ensure_installed()
            self.assertNotIn("ffmpeg.exe", manage.launch_env().get("PATH", ""))
            install.assert_not_called()

    def test_missing_or_outdated_stamp_never_installs_at_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            with patch.object(manage, "RUNTIME", runtime), patch.object(manage, "install") as install:
                for value in (None, "outdated"):
                    if value:
                        (runtime / "installed.sha256").write_text(value)
                    with self.assertRaisesRegex(RuntimeError, "install-windows"):
                        manage.ensure_installed()
                install.assert_not_called()

    def test_existing_install_leaves_current_compatibility_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / ".runtime"
            (runtime / "frontend").mkdir(parents=True)
            (runtime / "frontend/index.html").write_text("fresh", encoding="utf-8")
            (runtime / "frontend.sha256").write_text("fresh-source", encoding="ascii")
            (runtime / "installed.sha256").write_text(manage.file_hash(manage.LOCK), encoding="ascii")
            with (patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", runtime),
                  patch.object(manage, "frontend_fingerprint", return_value="fresh-source"),
                  patch.object(manage, "build_frontend") as build_frontend,
                  patch.object(manage, "install") as install):
                manage.ensure_installed()
            install.assert_not_called()
            build_frontend.assert_not_called()

    def test_existing_install_refreshes_changed_compatibility_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / ".runtime"
            (runtime / "frontend").mkdir(parents=True)
            (runtime / "frontend/index.html").write_text("old", encoding="utf-8")
            (runtime / "frontend.sha256").write_text("old-source", encoding="ascii")
            (runtime / "installed.sha256").write_text(manage.file_hash(manage.LOCK), encoding="ascii")
            with (patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", runtime),
                  patch.object(manage, "frontend_fingerprint", return_value="new-source"),
                  patch.object(manage, "build_frontend") as build_frontend,
                  patch.object(manage, "install") as install):
                manage.ensure_installed()
            install.assert_not_called()
            build_frontend.assert_called_once_with()

    def test_portable_install_returns_without_source_rebuilds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / ".runtime"
            (runtime / "portable").mkdir(parents=True)
            (runtime / "portable/python.exe").write_bytes(b"portable")
            with (patch.object(manage, "ROOT", root), patch.object(manage, "RUNTIME", runtime),
                  patch.object(manage, "build_frontend") as build_frontend,
                  patch.object(manage, "install") as install):
                manage.ensure_installed()
            install.assert_not_called()
            build_frontend.assert_not_called()


if __name__ == "__main__":
    unittest.main()
