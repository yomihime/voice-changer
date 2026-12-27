"""Event-loop tests with mocked processes, endpoints, preferences and tray."""

import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    from PyQt6.QtTest import QTest
    from scripts.server_gui import app as gui
    from scripts.server_gui.runtime import EndpointState, LanStatus, Settings
    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False


@unittest.skipUnless(QT_AVAILABLE, "Install requirements/windows-gui.lock to test the optional GUI")
class ServerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        gui.configure_fonts(cls.qt)
        # Keep a single module identity across the per-window sys.modules patches.
        # Otherwise lazy package discovery can replace the mocked select_engine.
        gui.launcher_module("engines")
        gui.launcher_module("download_sources")

    @classmethod
    def tearDownClass(cls):
        # Destroy the Windows Qt application before Python finalizes extension modules.
        if cls.qt is not None:
            from PyQt6 import sip
            sip.delete(cls.qt)
        cls.qt = None

    def setUp(self):
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window._quitting = True
            if window.refresh_timer:
                window.refresh_timer.stop()
            self.wait_for(lambda: not window._workers)
            window._allow_close = True
            window.close()
            window.deleteLater()
        if self.qt is not None:
            self.qt.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.windows.clear()

    def wait_for(self, predicate, timeout=3):
        until = time.monotonic() + timeout
        while not predicate() and time.monotonic() < until:
            QTest.qWait(10)
        self.assertTrue(predicate(), "Qt task failed to settle")

    def window(self, controller=None):
        controller = controller or Mock(running=False)
        controller.read_logs.return_value = "fixture log"
        with patch.object(gui, "ServerController", return_value=controller), \
             patch.object(gui, "read_settings", return_value=Settings()), \
             patch.object(gui.ServerWindow, "_create_tray"):
            window = gui.ServerWindow(Path.cwd(), launcher=False)
        window.refresh_timer.stop()
        self.windows.append(window)
        return window

    def launcher_window(self, version="", packages=(), *, lan=None, port=18888):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / "_runtime").mkdir()
        (root / "_runtime/python.exe").touch()
        service = Mock()
        service.data_root.return_value = root / "data"
        service.components.return_value = dict(
            version=version, can_rollback=bool(version), packages=list(packages),
            data_dir=str(root / "data"), missing_resources=["hubert_base.pt", "rmvpe.pt"],
        )
        service.lan.get.return_value = dict(port=18888, ip="", server_device=False, configured=False,
                                            addresses=[], device_supported=False) | (lan or {})

        def configure(data, port, ip, server_device):
            config = dict(service.lan.get.return_value, port=port, ip=ip, server_device=server_device, configured=True)
            service.lan.get.return_value = config
            return config

        service.lan.set_config.side_effect = configure
        self.enterContext(patch.dict(sys.modules, {"scripts.vcctl": service, "scripts.lan_control": service.lan}))
        self.enterContext(patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)))
        self.enterContext(patch.object(gui, "sample_system", return_value=("", [])))
        self.enterContext(patch.object(gui, "read_settings", return_value=Settings(port=port, bind_lan=True, open_client=True)))
        with patch.object(gui.ServerWindow, "_create_tray"):
            window = gui.ServerWindow(root)
        self.windows.append(window)
        window.refresh_timer.stop()
        window.resize(window.minimumSize())
        window.show()
        self.qt.processEvents()
        self.wait_for(lambda: not window._workers)
        service.components.assert_called_with(root)
        return window, service

    def test_download_preferences_and_proxy_only(self):
        from scripts import download_sources, downloads
        window, _ = self.launcher_window()
        for key, choices in window._network_ids.items():
            self.assertEqual(window.source_combos[key].count(), len(choices))
            self.assertEqual(window.source_combos[key].currentIndex(), 0)
        window.source_combos["pypi"].setCurrentIndex(1)
        window.source_combos["mode"].setCurrentIndex(2)
        self.assertFalse(window.uv_button.isEnabled())
        window.proxy_url.setText("http://name:secret@proxy:1234")
        self.assertNotIn("secret", download_sources.settings_path(window.data_root).read_text())
        self.assertFalse(window.uv_button.isEnabled())
        window.proxy_url.setText("http://127.0.0.1:7890")
        saved = download_sources.load(window.data_root)
        self.assertEqual((saved.pypi, saved.mode, saved.proxy), ("tuna", "proxy", "http://127.0.0.1:7890"))
        for index in (1, 2, 0):
            window.language_combo.setCurrentIndex(index)
            self.assertEqual(download_sources.load(window.data_root), saved)
        self.assertTrue(window.uv_button.isEnabled())
        with patch.object(downloads, "install_uv") as install:
            window.uv_button.click()
            self.wait_for(lambda: not window._workers)
            install.assert_called_once_with(window.root, window.data_root, online=True, network=saved,
                                            transfer=install.call_args.kwargs["transfer"])

    def test_missing_weight_needs_its_own_click(self):
        from scripts import downloads
        with patch.object(downloads, "install_resource") as install:
            window, _ = self.launcher_window(version="1.0.0")
            install.assert_not_called()
            button = window.weight_buttons["rmvpe.pt"]
            self.assertFalse(button.isHidden())
            self.assertIn("182 MB", button.text())
            button.click()
            self.wait_for(lambda: not window._workers)
            install.assert_called_once()
            self.assertEqual(install.call_args.args, (window.data_root, "rmvpe.pt"))
            self.assertTrue(install.call_args.kwargs["online"])

    def test_optional_weights_are_explicit_and_source_aware(self):
        window, _ = self.launcher_window(version="1.20.0")
        item = dict(name="rmvpe_256.pth", installed=False, invalid=False, needs_base=False,
                    can_generate=True, downloadable=False)
        state = dict(weight_choices=[item])
        with patch.object(gui.launcher_module("hybrid_weights"), "install", return_value={}) as install:
            window._show_banks(state)
            combo = window.bank_combo
            self.assertEqual(combo.count(), 2)
            self.assertEqual(combo.currentData(), ("rmvpe_256.pth", "generate"))
            self.assertEqual(combo.itemData(1), ("rmvpe_256.pth", "import"))
            install.assert_not_called()
            with patch.object(window, "_confirm", return_value=False):
                window.bank_apply.click()
            install.assert_not_called()
            with patch.object(window, "_confirm", return_value=True):
                window.bank_apply.click()
            self.wait_for(lambda: not window._workers)
            install.assert_called_once()
            self.assertTrue(install.call_args.kwargs["generate"])
            self.assertFalse(install.call_args.kwargs["online"])
            item.update(downloadable=True, can_generate=False)
            window._show_banks(state)
            self.assertEqual(combo.itemData(1), ("rmvpe_256.pth", "download"))
            item.update(installed=True)
            window._show_banks(state)
            self.assertTrue(window.bank_row.isHidden())

    def test_official_resources_and_installed_engine_selection(self):
        from scripts import downloads, engines
        window, service = self.launcher_window("1")
        names = [name for name in window._pins["vcc_resources"] if "/" in name]
        self.assertEqual(len(names), 3)
        state = service.components.return_value
        state.update(engine_id="rvc-official", missing_resources=names,
                     engines=[dict(engine_id=key, version="1") for key in ("vcc", "rvc-official")])
        with patch.object(downloads, "install_resource") as install, patch.object(engines, "select_engine") as select:
            window.links[2].click()
            self.wait_for(lambda: not window._workers)
            self.assertEqual(window.active_engine.text(), "RVC Official")
            self.assertFalse(window.select_engine_button.isEnabled())
            install.assert_not_called()
            for language, name in enumerate(names):
                window.language_combo.setCurrentIndex(language)
                window.links[3].click()
                self.qt.processEvents()
                self.assertEqual(window.settings_page.horizontalScrollBar().maximum(), 0)
                button = window.weight_buttons[name]
                self.assertTrue(button.isVisible())
                button.click()
                self.wait_for(lambda: not window._workers)
                self.assertEqual(install.call_args.args, (window.data_root, name))
            self.assertEqual(install.call_count, 3)
            window.links[2].click()
            self.wait_for(lambda: not window._workers)
            with patch.object(gui, "MessageBox") as dialog:
                dialog.return_value.exec.return_value = False
                window.rollback_button.click()
                self.assertIn("RVC Official", dialog.call_args.args[0])
            window.engine_combo.setCurrentIndex(0)
            self.assertFalse(window.rollback_button.isEnabled())
            window._components_state["engines"][0].update(can_rollback=True, previous_version="0.9.0")
            window._update_controls()
            with patch.object(window, "_confirm", return_value=True), patch.object(window, "_component_job") as job:
                window.rollback_button.click()
                job.call_args.args[0]()
                service.rollback.assert_called_once_with(window.root, "vcc")
            select.assert_not_called()
            window.select_engine_button.click()
            self.wait_for(lambda: not window._workers)
            select.assert_called_once_with(window.data_root, "vcc")

    def test_new_launcher_recommends_hybrid_and_puts_precision_in_client(self):
        legacy = dict(path="legacy.zip", engine_id="vcc", version="1", error="")
        hybrid = dict(path="hybrid.zip", engine_id="rvc-hybrid", version="1.4.0", error="",
                      kind="engine", runtime_state="missing")
        window, service = self.launcher_window(packages=[legacy, hybrid])
        self.assertEqual(window.package_combo.currentData(), hybrid)
        self.assertFalse(window.install_button.isEnabled())
        self.assertTrue(window.recipe_button.isEnabled())
        window.package_combo.setCurrentIndex(1)
        self.assertTrue(window.install_button.isEnabled())
        service.install.assert_not_called()
        current = dict(engine_id="rvc-hybrid", version="1.4.0", hybrid_cuda=True, hybrid_precision=True,
                       hybrid_profiles=["cpu", "cuda-all"])
        state = service.components.return_value
        state.update(**current, engines=[current])
        window._show_components(state)
        for language, phrase in enumerate(("五档", "5 段階", "five precision")):
            window.language_combo.setCurrentIndex(language)
            self.qt.processEvents()
            self.assertEqual(window.package_combo.currentData(), legacy)
            self.assertTrue(window.profile_row.isHidden())
            self.assertFalse(window.profile_button.isEnabled())
            self.assertIn(phrase, window.profile_note.text())
            self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
        current.update(hybrid_cuda=False)
        window._show_components(state)
        self.assertIn("CPU only", window.profile_note.text())
        current.update(hybrid_profile_saved=True)
        window._show_components(state)
        self.assertTrue(window.profile_row.isVisible())
        self.assertEqual(window.profile_combo.currentData(), "cpu")
        window.profile_combo.setCurrentIndex(0)
        self.assertEqual(window.profile_combo.currentData(), "auto")
        self.assertTrue(window.profile_button.isEnabled())

    def test_runtime_permissions_and_additive_recipe(self):
        package = dict(path="hybrid.zip", engine_id="rvc-hybrid", version="1.16.0", error="",
                       kind="engine", runtime_state="missing")
        window, service = self.launcher_window(packages=[package])
        current = dict(engine_id="rvc-hybrid", version="1.16.0", hybrid_cuda=True, hybrid_precision=True,
                       hybrid_torch=True, hybrid_ov=False, hybrid_ort=True, hybrid_variant="torch-ort")
        state = service.components.return_value
        state.update(**current, engines=[current])
        window._show_components(state)
        window._update_controls()
        checks = window.runtime_checks
        self.assertFalse(window.permission_row.isHidden())
        self.assertTrue(window.pitch_batch_row.isHidden())
        current["hybrid_pitch_batch"] = True
        window._show_components(state)
        window._update_controls()
        self.assertFalse(window.pitch_batch_row.isHidden())
        self.assertFalse(window.pitch_batch_check.isChecked())
        window.pitch_batch_check.click()
        self.assertEqual(gui.pitch_batch_preference(window.data_root), (True, True))
        self.assertFalse(checks["ov"].isEnabled())
        self.assertTrue(checks["ort"].isChecked())
        checks["torch"].click()
        self.assertEqual(gui.runtime_permissions(window.data_root, {"torch", "ort"}), {"ort"})
        self.assertFalse(window.pitch_batch_check.isEnabled())
        self.assertFalse(window.pitch_batch_check.isChecked())
        checks["torch"].click()
        self.assertTrue(window.pitch_batch_check.isEnabled())
        self.assertTrue(window.pitch_batch_check.isChecked())
        checks["torch"].click()
        with patch.object(window, "_notify") as notice:
            checks["ort"].click()
            notice.assert_called_once()
        self.assertTrue(checks["ort"].isChecked())
        window._component_controls(False)
        self.assertFalse(checks["torch"].isEnabled())
        window._update_controls()
        for lang in range(3):
            window.language_combo.setCurrentIndex(lang)
            self.qt.processEvents()
            self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)

        def choose(dialog):
            boxes = dialog.widget.findChildren(gui.CheckBox)
            self.assertEqual(len(boxes), 5)
            torch, rtx, gpu, ov, cpu = boxes
            self.assertTrue(torch.isChecked())
            rtx.click()
            torch.click()
            self.assertTrue(rtx.isChecked())
            self.assertTrue(dialog.yesButton.isEnabled())
            cpu.click()
            self.assertFalse(rtx.isChecked())
            torch.click()
            self.assertFalse(cpu.isChecked())
            self.assertTrue(gpu.isChecked())
            ov.click()
            rtx.click()
            return True

        with patch.object(gui.MessageBox, "exec", choose):
            plan = {"hybrid_variants": list(gui.HYBRID_COMPONENTS), "variant": "torch-cuda"}
            self.assertEqual(window._choose_hybrid_runtime(plan), "torch-rtx-all")

        def standalone(dialog):
            torch, rtx, gpu, ov, cpu = dialog.widget.findChildren(gui.CheckBox)
            rtx.click()
            self.assertFalse(any(box.isChecked() for box in (torch, gpu, ov, cpu)))
            return True

        with patch.object(gui.MessageBox, "exec", standalone):
            self.assertEqual(window._choose_hybrid_runtime(dict(plan, variant="ort-only")), "rtx-only")
        service.install.assert_not_called()

    def test_hybrid_profiles_only_apply_while_stopped_and_active(self):
        from scripts import downloads, engines
        profiles = ["cpu", "cpu-compact", "ort", "cuda", "npu-vec"]
        item = dict(engine_id="rvc-hybrid", version="1", hybrid_profile="cpu", hybrid_profiles=profiles, hybrid_cuda=True)
        package = dict(path="hybrid.zip", kind="engine", engine_id="rvc-hybrid", version="2", hybrid_cuda=False,
                       error="", runtime_state="reused")
        window, service = self.launcher_window("1", [package])
        status = service.components.return_value
        status.update(engine_id="vcc", engines=[dict(engine_id="vcc", version="1"), item])
        with patch.object(engines, "select_engine") as select, patch.object(downloads, "install_resource") as install:
            window.links[2].click()
            self.wait_for(lambda: not window._workers)
            self.assertTrue(window.profile_row.isHidden())
            self.assertIn("更新", window.install_button.text())
            self.assertIn("RVC Hybrid (CPU)", window.package_combo.currentText())
            with patch.object(gui, "MessageBox") as dialog:
                dialog.return_value.exec.return_value = False
                window.install_button.click()
                self.assertIn("RVC Hybrid (CPU)", dialog.call_args.args[0])
            service.install.assert_not_called()
            window.engine_combo.setCurrentIndex(1)
            status.update(engine_id="rvc-hybrid", hybrid_cuda=True,
                          missing_resources=["content_vec_500.onnx", "rmvpe.onnx"])
            window.select_engine_button.click()
            self.wait_for(lambda: not window._workers)
            select.assert_called_once_with(window.data_root, "rvc-hybrid")
            install.assert_not_called()
            self.assertFalse(window.weight_buttons["content_vec_500.onnx"].isHidden())
            self.assertTrue(window.weight_buttons["hubert_base.pt"].isHidden())
            window.weight_buttons["content_vec_500.onnx"].click()
            self.wait_for(lambda: not window._workers)
            install.assert_called_once()
            self.assertEqual(install.call_args.args, (window.data_root, "content_vec_500.onnx"))
            self.assertEqual(window.active_engine.text(), "RVC Hybrid (CUDA)")
            self.assertTrue(window.profile_row.isVisible())
            self.assertEqual(window.profile_combo.currentData(), "cpu")
            self.assertEqual(window.profile_combo.count(), len(profiles))
            self.assertFalse(window.profile_button.isEnabled())
            for language, name in enumerate(("应用配置", "設定を適用", "Apply profile")):
                window.language_combo.setCurrentIndex(language)
                self.qt.processEvents()
                self.assertEqual(window.profile_button.text(), name)
                self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
            window.profile_combo.setCurrentIndex(1)
            self.assertTrue(window.profile_button.isEnabled())
            window._show_state(EndpointState("VCClientReady", 18888, worker="ready", instance="external"))
            self.assertFalse(window.profile_combo.isEnabled())
            self.assertFalse(window.profile_button.isEnabled())
            window._show_state(EndpointState("Closed", 18888))
            window.engine_combo.setCurrentIndex(0)
            self.assertFalse(window.profile_button.isEnabled())
            window.engine_combo.setCurrentIndex(1)
            with patch("scripts.hybrid_profiles.set_profile") as save:
                item.update(hybrid_profile="cpu-compact", hybrid_profiles=profiles[:3])
                window.profile_button.click()
                self.wait_for(lambda: not window._workers)
                save.assert_called_once_with(window.data_root, "cpu-compact")
                self.assertEqual(window.profile_combo.count(), 3)
                self.assertEqual(window.profile_combo.currentData(), "cpu-compact")
                self.assertFalse(window.profile_button.isEnabled())
            service.components.side_effect = RuntimeError("scan failed")
            window.scan_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertTrue(window.profile_row.isHidden())
            self.assertFalse(window.profile_button.isEnabled())

    def test_hybrid_install_confirmed_plan_handles_reused_runtime(self):
        package = dict(path="hybrid.zip", kind="engine", engine_id="rvc-hybrid", version="1.3.0",
                       error="", runtime_state="reused", hybrid_variant="cuda-only", hybrid_cuda=True)
        plan = dict(path=package["path"], sha256="a" * 64, hybrid_variant="cuda-only",
                    runtime_state="reused", runtime={"id": "installed"})
        from scripts import offline
        with patch.object(offline, "plan", return_value=plan), patch.object(gui, "MessageBox") as dialog:
            window, service = self.launcher_window(packages=[package])
            service.offline = offline
            dialog.return_value.exec.return_value = True
            window.install_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertIn("ONNX Runtime CUDA", dialog.call_args.args[0])
            self.assertIn(plan["sha256"], dialog.call_args.args[1])
            service._activate.assert_called_once_with(window.root, window.data_root, plan)

    def test_optional_runtime_selection_replans_before_explicit_download(self):
        from scripts import recipes
        package = dict(path="hybrid.zip", kind="engine", engine_id="rvc-hybrid", version="1.3.0",
                       error="", runtime_state="reused", hybrid_variants=["cpu", "cuda-only"])
        preview = dict(count=19, cached=0, download_bytes=150000000, ready=True, sha256="a" * 64,
                       variant="cpu", hybrid_variants=["cpu", "cuda-only"])
        selected = dict(preview, variant="cuda-only", download_bytes=198000000)
        with patch.object(recipes, "plan", side_effect=[preview, selected]) as plan, \
                patch.object(recipes, "fetch") as fetch, patch.object(gui, "MessageBox") as dialog:
            window, service = self.launcher_window(packages=[package])
            dialog.return_value.exec.return_value = False
            with patch.object(window, "_choose_hybrid_runtime", return_value="cuda-only"):
                window.recipe_button.click()
                self.wait_for(lambda: not window._workers)
            self.assertEqual(plan.call_args.kwargs["variant"], "cuda-only")
            self.assertIn("198 MB", dialog.call_args.args[1])
            self.assertIn("ONNX Runtime CUDA", dialog.call_args.args[1])
            fetch.assert_not_called()
            service.install.assert_not_called()

    def test_hybrid_recipe_has_no_torch_download_prompt(self):
        from scripts import recipes
        package = dict(path="hybrid.zip", kind="engine", engine_id="rvc-hybrid", version="1",
                       error="", runtime_state="missing")
        preview = dict(count=4, cached=2, download_bytes=10500001, ready=True)
        with patch.object(recipes, "plan", return_value=preview), patch.object(recipes, "fetch") as fetch, \
                patch.object(gui, "MessageBox") as dialog:
            window, service = self.launcher_window(packages=[package])
            dialog.return_value.exec.return_value = False
            window.recipe_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertNotIn("PyTorch", dialog.call_args.args[1])
            fetch.assert_not_called()
            service.install.assert_not_called()

    def test_recipe_requires_review_and_does_not_install_output(self):
        from scripts import recipes
        package = dict(path="engine.zip", kind="engine", engine_id="rvc-official", version="1",
                       error="", runtime_state="missing")
        preview = dict(count=119, cached=3, download_bytes=10500001, ready=True)
        with patch.object(recipes, "plan", return_value=preview) as plan, \
                patch.object(recipes, "fetch", return_value=dict(output="assembled.zip")) as fetch, \
                patch.object(gui, "MessageBox") as dialog:
            window, service = self.launcher_window(packages=[package])
            window.source_combos["pypi"].setCurrentIndex(1)
            window.scan_button.click()
            self.wait_for(lambda: not window._workers)
            plan.assert_not_called()
            dialog.return_value.exec.return_value = False
            window.recipe_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertIn("119", dialog.call_args.args[1])
            self.assertIn("11 MB", dialog.call_args.args[1])
            self.assertIn("tuna", dialog.call_args.args[1])
            fetch.assert_not_called()
            dialog.return_value.exec.return_value = True
            service.components.return_value["packages"].append(dict(package, path="assembled.zip", runtime_state="wheels"))
            window.recipe_button.click()
            self.wait_for(lambda: not window._workers)
            fetch.assert_called_once()
            self.assertIs(fetch.call_args.kwargs["plan"], preview)
            self.assertTrue(fetch.call_args.kwargs["online"])
            self.assertEqual(fetch.call_args.kwargs["network"], window._network)
            service.install.assert_not_called()
            self.assertEqual(window.package_path.text(), "assembled.zip")
            self.assertTrue(window.install_button.isEnabled())
            self.assertTrue(window.recipe_button.isHidden())

    def test_recipe_cancellation_and_plan_failure(self):
        from scripts import recipes
        package = dict(path="engine.zip", kind="engine", version="1", error="", runtime_state="missing")
        window, service = self.launcher_window(packages=[package])

        def wait_for_cancel(*args, transfer, **kwargs):
            transfer.progress = (12000000, 24000000)
            transfer.cancelled.wait(3)
            transfer.check()

        with patch.object(recipes, "plan", side_effect=[ValueError("lock mismatch"),
                          dict(count=119, cached=0, download_bytes=24000000, ready=True)]), \
                patch.object(recipes, "fetch", side_effect=wait_for_cancel) as fetch, \
                patch.object(gui, "MessageBox") as dialog:
            window.recipe_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertIn("lock mismatch", window.outcome.text())
            dialog.assert_not_called()
            dialog.return_value.exec.return_value = True
            window.recipe_button.click()
            self.wait_for(lambda: "50%" in window.outcome.text())
            self.assertFalse(window.source_combos["mode"].isEnabled())
            window.cancel_recipe.click()
            self.wait_for(lambda: not window._workers)
            self.assertIn("已取消", window.outcome.text())
            self.assertTrue(window.cancel_recipe.isHidden())
            self.assertTrue(window.recipe_button.isEnabled())
            fetch.assert_called_once()
            service.install.assert_not_called()

    def test_bundle_import_requires_trust(self):
        from scripts import bundle
        window, _ = self.launcher_window("1")
        with patch.object(gui.QFileDialog, "getSaveFileName", return_value=("out.zip", "")), \
                patch.object(gui.QFileDialog, "getOpenFileName", return_value=("in.zip", "")), \
                patch.object(gui, "MessageBox") as dialog, \
                patch.object(bundle, "export") as export, patch.object(bundle, "restore") as restore:
            window.export_button.click()
            self.wait_for(lambda: not window._workers)
            export.assert_called_once_with(window.data_root, Path("out.zip"))
            dialog.return_value.exec.return_value = False
            window.import_button.click()
            restore.assert_not_called()
            dialog.return_value.exec.return_value = True
            window.import_button.click()
            self.wait_for(lambda: not window._workers)
            restore.assert_called_once_with(window.data_root, Path("in.zip"), window._probe_engine, root=window.root)

    def test_python_download_requires_click_and_cancellation_stays_offline(self):
        from scripts import downloads

        def wait_for_cancel(*args, **kwargs):
            self.assertTrue(kwargs["transfer"].cancelled.wait(5))
            kwargs["transfer"].check()

        with patch.object(downloads, "acquire", side_effect=wait_for_cancel) as fetch:
            window, _ = self.launcher_window()
            window.source_combos["python"].setCurrentIndex(1)
            window._request_refresh()
            self.wait_for(lambda: not window._workers)
            fetch.assert_not_called()
            window.python_button.click()
            self.wait_for(lambda: fetch.called)
            self.assertFalse(window.uv_button.isEnabled())
            window.cancel_download.click()
            self.wait_for(lambda: not window._workers)
            self.assertIsNone(window._transfer)
            self.assertTrue(window.cancel_download.isHidden())
            self.assertIn("已取消", window.uv_note.text())
            self.assertTrue(fetch.call_args.kwargs["online"])
            fetch.assert_called_once()

    def test_launcher_empty_state_and_host_only(self):
        window, service = self.launcher_window()
        self.assertIs(window.stackedWidget.currentWidget(), window.env_page)
        self.assertEqual(window.data_path.text(), str(window.root / "data"))
        self.assertIn("hubert_base.pt", window.resource_note.text())
        self.assertTrue(window.active_runtime.isHidden())
        self.assertIn("引擎包和运行环境包", window.package_note.text())
        self.assertIn("只需更新引擎包", window.package_note.text())
        self.assertFalse(window.install_button.isEnabled())
        self.assertFalse(window.rollback_button.isEnabled())
        self.assertTrue(window.zip_button.isEnabled())
        self.assertTrue(window.start_button.isEnabled())
        self.assertFalse(window.settings.bind_lan or window.settings.open_client)
        self.assertFalse(window.lan_switch.isEnabled())
        self.assertFalse(window.auto_client.items[1].isEnabled)
        window.back_button.click()
        self.wait_for(lambda: not window._workers)
        with patch.object(gui.ServerController, "running", True), patch.object(gui.ServerController, "owns_host", return_value=True):
            window._show_state(EndpointState("HostUnavailable", 18888, worker="absent", instance="ours"))
            self.assertTrue(window.stop_button.isEnabled())
            self.assertTrue(window.env_link.isVisible())
            self.assertFalse(window.retry_button.isEnabled())
            self.assertIn("Host", window.status_title.text())
            window._show_state(EndpointState("VCClientReady", 18888, worker="ready", instance="ours"))
            self.assertTrue(window.native_button.isEnabled())
            self.assertTrue(window.client_button.isHidden())
            with patch.object(window.controller, "open_client") as browser:
                window.open_client()
                browser.assert_not_called()
        service.install.assert_not_called()

    def test_managed_lan_settings_use_shared_port_and_reset_device_on_address_change(self):
        from PyQt6.QtCore import Qt
        addresses = ["10.0.0.12", "192.168.100.234"]
        window, service = self.launcher_window("1", lan=dict(addresses=addresses, device_supported=True),
                                               port=19012)
        window.lan_link.click()
        self.assertTrue(window.settings_page.isVisible())
        self.assertEqual(window.port_spin.value(), 19012)
        self.assertFalse(window.lan_switch.isChecked())
        self.assertFalse(window.lan_device.isEnabled())
        service.lan.set_config.assert_not_called()
        window.lan_ip.setCurrentIndex(1)
        window.lan_switch.indicator.setFocus()
        QTest.keyClick(window.lan_switch.indicator, Qt.Key.Key_Space)
        service.lan.set_config.assert_called_once_with(window.data_root, 19012, addresses[1], False)
        window.lan_device.setChecked(True)
        window.port_spin.setValue(19013)
        service.lan.set_config.assert_called_with(window.data_root, 19013, addresses[1], True)
        window.lan_ip.setCurrentIndex(0)
        service.lan.set_config.assert_called_with(window.data_root, 19013, addresses[0], False)
        self.assertFalse(window.lan_device.isChecked())
        window.auto_client.setCurrentIndex(2)
        self.assertFalse(window.settings.bind_lan)
        self.assertTrue(window.settings.open_native)
        window.lan_switch.setChecked(False)
        service.lan.set_config.assert_called_with(window.data_root, 19013, "", False)
        self.wait_for(lambda: not window._workers)

    def test_managed_lan_reads_and_writes_shared_file_without_starting_a_host(self):
        from scripts import lan_control
        ip = "10.1.1.2"
        window, service = self.launcher_window("1")
        service.lan.get.side_effect = lan_control.get
        service.lan.set_config.side_effect = lan_control.set_config
        with patch.object(lan_control, "addresses", return_value=[ip]):
            window.refresh_lan.click()
            window.lan_switch.setChecked(True)
            window.port_spin.setValue(19876)
            self.assertEqual(lan_control.read(window.data_root),
                             dict(port=19876, ip=ip, server_device=False, configured=True))
            lan_control.set_config(window.data_root, 19875, "", False)
            window.refresh_lan.click()
            self.assertFalse(window.lan_switch.isChecked())
            self.assertEqual(window.port_spin.value(), 19875)
            path = window.data_root / "state/listener.json"
            path.write_bytes(b"invalid")
            window.refresh_lan.click()
            self.assertFalse(window.start_button.isEnabled())
            self.assertFalse(window.reset_lan.isHidden())
            self.assertEqual(path.read_bytes(), b"invalid")
            window.reset_lan.click()
            self.assertEqual(lan_control.read(window.data_root),
                             dict(port=19875, ip="", server_device=False, configured=True))
            self.assertTrue(window.reset_lan.isHidden())
            self.wait_for(lambda: not window._workers)

    def test_managed_lan_stale_config_and_failed_write_do_not_override_external_choices(self):
        ip = "10.1.1.2"
        window, service = self.launcher_window("1", lan=dict(configured=True, ip=ip, port=19999))
        self.assertEqual(window.settings.port, 19999)
        self.assertFalse(window.start_button.isEnabled())
        self.assertFalse(window.lan_device.isEnabled())
        self.assertTrue(window.lan_switch.isEnabled())
        service.lan.get.return_value = dict(service.lan.get.return_value, addresses=[ip], port=18880)
        window.refresh_lan.click()
        self.wait_for(lambda: not window._workers)
        self.assertEqual(window.port_spin.value(), 18880)
        self.assertTrue(window.start_button.isEnabled())
        with patch.object(window, "_notify") as notify, patch.object(window.controller, "start") as start:
            service.lan.get.return_value = dict(service.lan.get.return_value, ip="")
            window.start_button.click()
            self.wait_for(lambda: not window._workers)
            start.assert_not_called()
            service.lan.set_config.assert_not_called()
            self.assertFalse(window.lan_switch.isChecked())
            service.lan.set_config.side_effect = RuntimeError("busy")
            window.lan_switch.setChecked(True)
            self.assertFalse(window.lan_switch.isChecked())
            self.assertEqual(notify.call_count, 2)

    def test_managed_lan_pairing_is_private_and_instance_bound(self):
        ip = "192.168.105.234"
        window, service = self.launcher_window("1", lan=dict(ip=ip, addresses=[ip], configured=True))
        window.lan_link.click()
        self.wait_for(lambda: not window._workers)
        state = EndpointState("VCClientReady", 18888, True, worker="ready", instance="ours",
                              lan=LanStatus(ip, 18888, False, True, "server.cer", "a" * 64))
        service.lan.command.return_value = {"pairing_code": "private-test-value"}
        with patch.object(gui.ServerController, "running", True), \
                patch.object(window.controller, "owns_host", return_value=True) as owns, \
                patch.object(gui, "probe_endpoint", return_value=state), \
                patch.object(gui.QApplication, "clipboard") as clipboard, \
                patch.object(gui.InfoBar, "success") as success, patch.object(window, "_notify") as error, \
                patch.object(window, "_confirm", return_value=False) as confirm:
            window._show_state(state)
            self.assertFalse(window.port_spin.isEnabled())
            self.assertFalse(window.lan_switch.isEnabled())
            self.assertTrue(window.pair_panel.isVisible())
            self.assertEqual(window.lan_url.text(), f"https://{ip}:18888")
            for language in (1, 2, 0):
                window.language_combo.setCurrentIndex(language)
                self.qt.processEvents()
                self.assertEqual(window.settings_page.horizontalScrollBar().maximum(), 0)
                self.assertTrue(window.copy_lan_url.accessibleName())
            window.rotate_pair.click()
            window.disconnect_pair.click()
            service.lan.command.assert_not_called()
            clipboard.assert_not_called()
            window.copy_lan_url.click()
            clipboard.return_value.setText.assert_called_once_with(state.lan.url)
            clipboard.reset_mock()
            window.copy_pair.click()
            self.wait_for(lambda: not window._workers)
            service.lan.command.assert_called_with(window.data_root, "pair", 18888, "ours")
            clipboard.return_value.setMimeData.assert_called_once()
            data = clipboard.return_value.setMimeData.call_args.args[0]
            self.assertEqual(data.text(), "private-test-value")
            if gui.sys.platform == "win32":
                self.assertTrue(any("ExcludeClipboardContentFromMonitorProcessing" in f for f in data.formats()))
            confirm.return_value = True
            for button, command in ((window.rotate_pair, "rotate"), (window.disconnect_pair, "disconnect")):
                button.click()
                self.wait_for(lambda: not window._workers)
                service.lan.command.assert_called_with(window.data_root, command, 18888, "ours")
            service.lan.command.side_effect = ValueError("private-test-value")
            window.copy_pair.click()
            self.wait_for(lambda: not window._workers)
            error.assert_called_once()
            self.assertNotIn("private-test-value", str((success.call_args_list, error.call_args_list)))
            self.assertNotIn("private-test-value", window.logs.toPlainText())
            clipboard.return_value.setMimeData.assert_called_once()
            service.lan.command.reset_mock()
            owns.return_value = False
            window._show_state(state)
            self.assertTrue(window.pair_panel.isHidden())
            self.assertEqual(window.lan_url.text(), "")
            window._pairing("pair")
            with self.assertRaises(RuntimeError):
                window.controller.lan_command(state, "rotate")
            service.lan.command.assert_not_called()

    def test_tray_restore_and_deferred_minimize_preserve_visible_window(self):
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)), \
                patch.object(gui, "QSystemTrayIcon") as tray:
            window = self.window()
            tray.isSystemTrayAvailable.return_value = True
            window._create_tray()
            menu = tray.return_value.setContextMenu.call_args.args[0]
            self.assertIsInstance(menu, gui.SystemTrayMenu)
            window.showMaximized()
            window.hide()
            window._show_window()
            self.assertTrue(window.isMaximized())
            window.showMinimized()
            window._show_window()
            self.qt.processEvents()
            self.assertTrue(window.isVisible())
            self.assertFalse(window.isMinimized())

    def test_launcher_split_package_selection_and_locales(self):
        runtime = dict(path="runtime.zip", version="2", error="", kind="runtime", runtime_state="")
        engine = dict(path="engine.zip", version="1", error="", kind="engine",
                      runtime_state="available", runtime_path="runtime.zip")
        window, service = self.launcher_window(packages=[runtime, engine])
        self.assertEqual(window.package_combo.currentData(), engine)
        self.assertTrue(window.install_button.isEnabled())
        self.assertTrue(window.runtime_path.isVisible())
        self.assertEqual(window.runtime_path.text(), runtime["path"])
        with patch.object(gui.QFileDialog, "getOpenFileName", return_value=(runtime["path"], "")):
            window.zip_button.click()
            self.wait_for(lambda: not window._workers)
        service.components.assert_called_with(window.root, Path(runtime["path"]))
        for language, name, note in ((1, "ランタイム", "単体"), (2, "Runtime", "on its own"), (0, "运行环境包", "单独")):
            window.language_combo.setCurrentIndex(language)
            self.qt.processEvents()
            self.assertEqual(window.package_combo.currentData(), runtime)
            self.assertIn(name, window.package_combo.currentText())
            self.assertIn(note, window.package_note.text())
            self.assertTrue(window.runtime_path.isHidden())
            self.assertFalse(window.install_button.isEnabled())
            self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
            window.install_button.click()
        service.install.assert_not_called()

    def test_launcher_runtime_states_and_legacy(self):
        window, service = self.launcher_window()
        status = service.components.return_value
        status.update(version="1.0", runtime_id="ca" * 32, runtime_mode="prebuilt")
        for mode, enabled, note in (("missing", False, "缺少"), ("conflict", False, "冲突"),
                                    ("wheels", True, "uv"), ("reused", True, "复用"), ("", False, "未知")):
            with self.subTest(mode=mode):
                status.update(packages=[dict(path="engine", version="2", error="", kind="engine", runtime_state=mode)])
                window.scan_button.click()
                self.wait_for(lambda: not window._workers)
                self.assertEqual(window.active_runtime.text(), status["runtime_id"])
                self.assertIn("预构建", window.runtime_label.text())
                self.assertTrue(window.active_runtime.isVisible())
                self.assertEqual(window.install_button.isEnabled(), enabled)
                self.assertIn(note, window.package_note.text())
                self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
        status.update(packages=[dict(path="old.zip", version="1", error="")], runtime_id="", runtime_mode="bundled")
        window.scan_button.click()
        self.wait_for(lambda: not window._workers)
        self.assertIn("完整包", window.package_note.text())
        self.assertTrue(window.install_button.isEnabled())
        self.assertEqual(window.active_runtime.text(), "")
        service.install.assert_not_called()

    def test_launcher_wheel_tools_and_sources(self):
        window, service = self.launcher_window()
        self.assertTrue(window.tool_sources.isHidden())
        engine = dict(path="engine.zip", version="2", kind="engine", runtime_state="wheels", error="")
        state = service.components.return_value
        state.update(version="1", runtime_mode="wheels", runtime_id="abc", packages=[engine],
                     python_source="managed", uv_source="explicit")
        for missing in (["uv"], ["python"], ["python", "uv"]):
            engine["missing_tools"] = missing
            window.scan_button.click()
            self.wait_for(lambda: not window._workers)
            for language, managed, explicit, absolute in ((1, "ランチャー管理", "ユーザー指定", "絶対パス"),
                                                           (2, "Launcher-managed", "User-specified", "absolute paths"),
                                                           (0, "启动器管理", "用户指定", "绝对路径")):
                window.language_combo.setCurrentIndex(language)
                self.qt.processEvents()
                self.assertTrue(window.tool_sources.isVisible())
                self.assertIn(managed, window.tool_sources.text())
                self.assertIn(explicit, window.tool_sources.text())
                self.assertFalse(window.install_button.isEnabled())
                self.assertIn("vcctl install apply", window.package_note.text())
                self.assertIn(absolute, window.package_note.text())
                for tool in ("python", "uv"):
                    self.assertEqual("--" + tool in window.package_note.text(), tool in missing)
                self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
                window.install_button.click()
        service.install.assert_not_called()
        engine["missing_tools"] = []
        state.update(runtime_mode="prebuilt", python_source="", uv_source="")
        window.scan_button.click()
        self.wait_for(lambda: not window._workers)
        self.assertTrue(window.install_button.isEnabled())
        self.assertTrue(window.tool_sources.isHidden())

    def test_launcher_locale_layout_and_invalid_package(self):
        package = dict(path=str(Path.cwd() / ("a" * 160 + ".zip")), version="1.0.0", error="bad manifest")
        window, service = self.launcher_window("0.9.0", [package])
        window.links[2].click()
        self.wait_for(lambda: not window._workers)
        for language, name in ((1, "オフライン管理"), (2, "Components"), (0, "离线组件")):
            window.language_combo.setCurrentIndex(language)
            self.qt.processEvents()
            self.assertEqual(window.links[2].text().strip(), name)
            self.assertLessEqual(window.links[2].sizeHint().width(), window.links[2].width())
            self.assertEqual(window.env_page.horizontalScrollBar().maximum(), 0)
            self.assertEqual(window.package_path.text(), package["path"])
            self.assertIn(package["error"], window.package_note.text())
            self.assertFalse(window.install_button.isEnabled())
            self.assertTrue(window.rollback_button.isEnabled())
        self.assertTrue((window.root / "data/.runtime/server-gui/settings.json").is_file())
        window._show_state(EndpointState("HostUnavailable", 18888, worker="absent", instance="external"))
        self.assertFalse(window.rollback_button.isEnabled())
        window.rollback_button.click()
        service.rollback.assert_not_called()

    def test_launcher_installs_only_after_confirmation_off_thread_and_refreshes(self):
        window, service = self.launcher_window()
        path = window.root / "手动选择.zip"
        runtime = window.root / "匹配环境.zip"
        service.components.return_value["packages"] = [
            dict(path=str(path), version="1.0.0", error="", kind="engine",
                 runtime_state="available", runtime_path=str(runtime))
        ]
        threads = []
        release = threading.Event()

        def install(*_, runtime):
            threads.append(threading.current_thread())
            release.wait(2)
            service.components.return_value.update(version="1.0.0", can_rollback=True)

        service.install.side_effect = install
        with patch.object(gui.QFileDialog, "getOpenFileName", return_value=(path.as_posix(), "")), \
                patch.object(gui, "MessageBox") as dialog:
            window.zip_button.click()
            self.wait_for(lambda: not window._workers)
            service.components.assert_called_with(window.root, path)
            self.assertEqual(window.package_path.text(), str(path))
            dialog.return_value.exec.return_value = False
            window.install_button.click()
            self.assertIn(str(path), dialog.call_args.args[1])
            self.assertIn(str(runtime), dialog.call_args.args[1])
            self.assertIn("可信", dialog.call_args.args[1])
            service.install.assert_not_called()
            dialog.return_value.exec.return_value = True
            try:
                window.install_button.click()
                self.wait_for(lambda: bool(threads))
                self.assertFalse(window.start_button.isEnabled())
                self.assertFalse(window.scan_button.isEnabled())
                self.assertFalse(window.install_button.isEnabled())
            finally:
                release.set()
            self.wait_for(lambda: not window._workers)
            service.install.assert_called_once_with(window.root, path, runtime=runtime)
            self.assertNotEqual(threads[0], threading.main_thread())
            self.assertEqual(window.active_version.text(), "1.0.0")
            self.assertTrue(window.rollback_button.isEnabled())
            window.rollback_button.click()
            self.wait_for(lambda: not window._workers)
            service.rollback.assert_called_once_with(window.root)
            self.assertIn("回退完成", window.outcome.text())

    def test_launcher_failed_update_and_scan_recovery(self):
        window, service = self.launcher_window("1.0.0")
        window.links[2].click()
        self.wait_for(lambda: not window._workers)
        path = window.root / "new version"
        service.components.return_value["packages"] = [dict(path=str(path), version="2.0.0", error="")]
        service.install.side_effect = RuntimeError("probe failed")
        with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(path)), \
                patch.object(gui, "MessageBox") as dialog:
            dialog.return_value.exec.return_value = True
            window.folder_button.click()
            self.wait_for(lambda: not window._workers)
            service.components.assert_called_with(window.root, path)
            window.install_button.click()
            self.wait_for(lambda: not window._workers)
            service.install.assert_called_once_with(window.root, path)
            self.assertEqual(window.active_version.text(), "1.0.0")
            self.assertIn("probe failed", window.outcome.text())
            self.assertTrue(window.install_button.isEnabled())
        service.components.side_effect = RuntimeError("cannot scan")
        window.scan_button.click()
        self.wait_for(lambda: not window._workers)
        self.assertFalse(window.install_button.isEnabled())
        self.assertFalse(window.rollback_button.isEnabled())
        self.assertIn("cannot scan", window.check_note.text())
        service.components.side_effect = None
        window.scan_button.click()
        self.wait_for(lambda: not window._workers)
        self.assertTrue(window.install_button.isEnabled())

    def test_integrated_title_bar_and_close_to_tray(self):
        from PyQt6.QtCore import QPoint, Qt

        window = self.window()
        self.assertTrue(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        window.resize(window.minimumSize())
        window.show()
        self.qt.processEvents()
        bar = window.titleBar
        self.assertTrue(bar.canDrag(QPoint(100, 16)))
        self.assertFalse(bar.canDrag(bar.closeBtn.geometry().center()))
        for button in (bar.minBtn, bar.maxBtn, bar.closeBtn):
            self.assertTrue(button.isVisible())
            self.assertTrue(button.accessibleName())
        for page in window.pages:
            window.stackedWidget.setCurrentWidget(page)
            self.qt.processEvents()
            self.assertGreaterEqual(page.mapTo(window, QPoint()).y(), bar.height())
        window.tray = Mock()
        window.tray.isVisible.return_value = True
        bar.closeBtn.click()
        self.assertTrue(window.isHidden())
        self.assertFalse(window._quitting)

    def test_server_brand_fits_sidebar_and_supplies_tray_icon(self):
        from PyQt6.QtWidgets import QLabel

        window = gui.ServerWindow(Path.cwd(), preview=True)
        self.windows.append(window)
        window.resize(window.minimumSize())
        window.show()
        self.qt.processEvents()
        title = window.findChild(QLabel, "brand")
        self.assertGreaterEqual(title.width(), title.sizeHint().width())
        self.assertLess(title.geometry().bottom(), window.links[0].geometry().top())
        with patch.object(gui, "QSystemTrayIcon") as tray:
            tray.isSystemTrayAvailable.return_value = True
            window._create_tray()
            icon, owner = tray.call_args.args
            self.assertIs(owner, window)
            self.assertEqual(icon.cacheKey(), window.windowIcon().cacheKey())
            for size in (16, 24, 32, 48):
                self.assertFalse(icon.pixmap(size, size).isNull())

    def test_language_switch_preserves_running_session_and_raw_log(self):
        state = EndpointState("VCClientReady", 18888, True, worker="ready",
                              host_pid=121, worker_pid=122, slot=15, device="cuda:0")
        controller = Mock(running=True, exit_code=None)
        with patch.object(gui, "probe_endpoint", return_value=state) as probe, \
                patch.object(gui, "save_settings") as save, patch.object(gui, "QSystemTrayIcon") as tray:
            window = self.window(controller)
            tray.isSystemTrayAvailable.return_value = True
            window._create_tray()
            window._show_state(state)
            window.log_source.setCurrentIndex(2)
            window.pause_button.setChecked(True)
            window.logs.setPlainText("启动服务")
            window.find_log.setText("启动")
            window.settings_button.click()
            self.wait_for(lambda: not window._workers)
            window.metrics[0].sample(50, "处理器利用率")
            epoch = window._state_epoch
            probe.reset_mock()
            save.reset_mock()
            for index, title, worker, action in (
                (1, "サーバー準備完了", "稼働中", "停止"),
                (2, "Server ready", "Running", "Stop server"),
                (0, "服务已就绪", "运行中", "停止服务"),
            ):
                window.language_combo.setCurrentIndex(index)
                self.assertEqual(window.status_title.text(), title)
                self.assertEqual(window.worker_value.text(), f"{worker}    PID 122")
                self.assertIn("15", window.model_value.text())
                self.assertEqual(window.stop_button.text(), action)
                self.assertEqual(window.tray_actions["stop"].text(), action)
                self.assertTrue(window.stop_button.isEnabled())
                self.assertEqual(window.latest.text(), "启动服务")
                self.assertEqual(window.logs.toPlainText(), "启动服务")
                self.assertEqual(window.find_log.text(), "启动")
                self.assertEqual(window.log_source.currentIndex(), 2)
                self.assertTrue(window.pause_button.isChecked())
                self.assertEqual(window.metrics[0].graph.points[-1], 50)
                self.assertEqual(window._state_epoch, epoch)
                self.assertIs(window.stackedWidget.currentWidget(), window.settings_page)
                self.assertEqual(save.call_args.args[1].language, index)
            self.assertEqual(save.call_count, 3)
            probe.assert_not_called()
            controller.start.assert_not_called()
            controller.stop.assert_not_called()
            controller.open_client.assert_not_called()
            controller.open_native.assert_not_called()

    def test_system_language_is_saved_as_a_mode_not_a_locale(self):
        with patch.object(gui, "QLocale") as locale, patch.object(gui, "read_settings", return_value=Settings()), \
                patch.object(gui, "save_settings") as save, patch.object(gui.ServerWindow, "_create_tray"), \
                patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            locale.system.return_value.uiLanguages.return_value = ["fr-FR"]
            window = gui.ServerWindow(Path.cwd(), launcher=False)
            self.windows.append(window)
            self.assertEqual(window.language, 1)
            self.assertEqual(window.language_combo.currentIndex(), 3)
            save.assert_not_called()
            window.language_combo.setCurrentIndex(2)
            self.assertEqual(window.language, 2)
            self.assertEqual(save.call_args.args[1].language, 2)
            locale.system.return_value.uiLanguages.return_value = ["zh-Hans-CN"]
            window.language_combo.setCurrentIndex(3)
            self.assertEqual(window.language, 0)
            self.assertEqual(save.call_args.args[1].language, 3)
            self.wait_for(lambda: not window._workers)

    def test_saved_language_applies_before_first_probe_and_survives_other_edits(self):
        with patch.object(gui, "read_settings", return_value=Settings(language=2)), \
                patch.object(gui, "save_settings") as save, patch.object(gui.ServerWindow, "_create_tray"), \
                patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            window = gui.ServerWindow(Path.cwd(), launcher=False)
            self.windows.append(window)
            self.assertEqual(window.settings_button.text().strip(), "Settings")
            self.assertEqual(window.language_combo.currentText(), "English")
            self.assertEqual(window.theme_combo.currentText(), "System")
            save.assert_not_called()
            window.auto_client.setCurrentIndex(1)
            self.assertEqual(save.call_args.args[1], Settings(language=2, open_client=True))
            self.wait_for(lambda: not window._workers)
            self.assertEqual(window.status_title.text(), "Start voice server")

    def test_language_switch_with_inflight_worker_error(self):
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)), \
                patch.object(gui, "save_settings"), patch.object(gui.InfoBar, "error") as notify:
            window = self.window()
            self.qt.processEvents()
            self.wait_for(lambda: not window._workers)

            def failure():
                raise RuntimeError(gui.Message("Host 未接受启动请求（HTTP {0}），请刷新状态。", 409))

            window._submit(failure, lambda _: None, operation="retry")
            window.language_combo.setCurrentIndex(2)
            self.wait_for(lambda: not window._workers)
            self.assertIn("HTTP 409", notify.call_args.kwargs["content"])
            self.assertIn("rejected", notify.call_args.kwargs["content"])

    def test_all_languages_fit_the_minimum_window(self):
        from scripts.server_gui.view import AboutDialog
        window = gui.ServerWindow(Path.cwd(), preview=True)
        self.windows.append(window)
        window.resize(window.minimumSize())
        window.show()
        window.audio_button.click()
        self.assertTrue(window.audio_panel.isVisible())
        for index in (1, 2, 0):
            window.language_combo.setCurrentIndex(index)
            for link, page in zip(window.links, window.pages):
                link.click()
                self.qt.processEvents()
                self.assertEqual(page.horizontalScrollBar().maximum(), 0, link.text())
                self.assertLessEqual(link.sizeHint().width(), link.width(), link.text())
            window._endpoint = EndpointState("VCClientReady", 19000, instance="secret-instance",
                                             device="CUDA / private-device", engine="rvc-hybrid", engine_version="1.15.0")
            dialog = AboutDialog(window)
            with patch("scripts.server_gui.view.QDesktopServices.openUrl") as navigate:
                dialog.releases.click()
                self.assertEqual(navigate.call_args.args[0].toString(), "https://github.com/yomihime/voice-changer/releases")
            with patch.object(QApplication, "clipboard") as clipboard:
                dialog._copy_info()
                clipboard.return_value.setText.assert_called_once_with(dialog.diagnostics)
            self.assertIn("Hybrid 1.15.0", dialog.diagnostics)
            self.assertNotIn("secret-instance", dialog.diagnostics)
            self.assertNotIn("private-device", dialog.diagnostics)
            self.assertEqual(dialog.windowTitle(), window.about_button.accessibleName())
            self.assertIn("Wataru Okada", dialog.document.toPlainText())
            dialog.deleteLater()

    def test_preview_does_not_touch_runtime_or_preferences(self):
        with patch.object(gui, "ServerController", side_effect=AssertionError("process access")), \
             patch.object(gui, "read_settings", side_effect=AssertionError("settings read")), \
             patch.object(gui, "save_settings", side_effect=AssertionError("settings write")), \
             patch.object(gui, "probe_endpoint", side_effect=AssertionError("network access")):
            window = gui.ServerWindow(Path.cwd(), preview=True)
            self.windows.append(window)
            self.qt.processEvents()
            self.assertFalse(window.windowIcon().pixmap(32, 32).isNull())
            self.assertIsNone(window.controller)
            self.assertIsNone(window.refresh_timer)
            self.assertIsNone(window.tray)
            self.assertEqual(window.windowTitle(), "Voice Changer Server")
            window.language_combo.setCurrentIndex(1)
            self.assertEqual(window.about_button.accessibleName(), "情報とライセンス")
            window.language_combo.setCurrentIndex(2)
            self.assertEqual(window.status_title.text(), "Server ready")

    def test_about_opens_from_settings_and_shows_local_notices(self):
        from PyQt6.QtCore import Qt, QTimer
        from scripts.server_gui.view import AboutDialog
        window = gui.ServerWindow(Path(__file__).resolve().parents[2], preview=True)
        self.windows.append(window)
        window.resize(window.minimumSize())
        window.show()
        window.settings_button.click()
        self.assertTrue(window.about_button.isVisible())
        shown = []

        def inspect():
            dialog = window.findChild(AboutDialog)
            if dialog is None:
                self.qt.closeAllWindows()
                return
            shown.append(dialog.document.toPlainText())
            dialog.selector.setCurrentIndex(3)
            shown.append(dialog.document.toPlainText())
            QTest.keyClick(dialog, Qt.Key.Key_Escape)

        QTimer.singleShot(60, inspect)
        window.about_button.click()
        self.assertIn("Wataru Okada", shown[0])
        self.assertIn("GNU GENERAL PUBLIC LICENSE", shown[1])
        self.assertTrue(window.settings_page.isVisible())

    def test_failed_server_exit_shows_code_and_allows_restart(self):
        controller = Mock(running=False, exit_code=7)
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            window = self.window(controller)
            window._show_state(EndpointState("Closed", 18888))
            self.assertIn("7", window.status_title.text())
            self.assertIn("已退出", window.status_badge.text())
            self.assertTrue(window.start_button.isEnabled())
            self.assertFalse(window.stop_button.isEnabled())

    def test_probe_is_nonblocking_and_never_overlaps(self):
        release = threading.Event()
        started = threading.Event()

        def probe(*_args, **_kwargs):
            started.set()
            release.wait(2)
            return EndpointState("Closed", 18888)

        with patch.object(gui, "probe_endpoint", side_effect=probe) as probe_mock:
            window = self.window()
            try:
                window.refresh()
                self.wait_for(started.is_set)
                for _ in range(5):
                    window.refresh()
                self.assertEqual(probe_mock.call_count, 1)
                self.assertTrue(window._probing)
            finally:
                release.set()
            self.wait_for(lambda: not window._workers)
            self.assertFalse(window._probing)

    def test_immediate_probe_completion_does_not_block_future_updates(self):
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)) as probe, \
                patch.object(gui, "QThreadPool") as pool:
            pool.globalInstance.return_value.start.side_effect = lambda task: task.run()
            window = self.window()
            window.refresh()
            window.refresh()
            self.assertFalse(window._probing)
            self.assertEqual(probe.call_count, 2)

    def test_auto_open_happens_once_and_on_worker_thread(self):
        called_threads = []
        controller = Mock(running=True)
        controller.open_client.side_effect = lambda _port: called_threads.append(threading.current_thread())
        state = EndpointState("VCClientReady", 18888, True)
        with patch.object(gui, "probe_endpoint", return_value=state):
            window = self.window(controller)
            window._auto_open = True
            window._show_state(state)
            window._show_state(state)
            self.wait_for(lambda: not window._workers)
            self.assertEqual(controller.open_client.call_count, 1)
            self.assertNotEqual(called_threads[0], threading.main_thread())

    def test_external_service_cannot_enable_stop(self):
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            window = self.window()
            window._show_state(EndpointState("VCClientReady", 18888, True))
            self.assertFalse(window.stop_button.isEnabled())
            self.assertTrue(window.client_button.isEnabled())
            self.assertEqual(window.owner_value.text(), "外部进程")
            self.wait_for(lambda: not window._workers)

    def test_hidden_or_paused_window_skips_logs_and_backs_off(self):
        state = EndpointState("VCClientReady", 18888, True, worker="ready", slot=10, device="cuda:0")
        with patch.object(gui, "probe_endpoint", return_value=state):
            window = self.window()
            window.refresh()
            self.wait_for(lambda: not window._workers)
            window.controller.read_logs.assert_not_called()
            self.assertEqual(window.refresh_timer.interval(), 15000)
            self.assertIn("10", window.model_value.text())
            self.assertEqual("CUDA:0", window.device_value.text())
            window.show()
            window.pause_button.click()
            window.refresh()
            self.wait_for(lambda: not window._workers)
            self.assertEqual(window.refresh_timer.interval(), 3000)
            window.controller.read_logs.assert_not_called()
            window.pause_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertEqual(window.logs.toPlainText(), "fixture log")

    def test_failed_external_worker_cannot_be_replaced_or_stopped(self):
        state = EndpointState("HostUnavailable", 18888, worker="failed")
        with patch.object(gui, "probe_endpoint", return_value=state):
            window = self.window()
            window._show_state(state)
            self.assertFalse(window.start_button.isEnabled())
            self.assertFalse(window.stop_button.isEnabled())
            self.assertFalse(window.client_button.isEnabled())
            self.assertIn("不可用", window.status_title.text())

    def test_owned_worker_failure_retry_and_manual_native_launch(self):
        controller = Mock(running=True)
        controller.owns_host.return_value = True
        failed = EndpointState("HostUnavailable", 18888, worker="failed", host_pid=42,
                               worker_exit=23, error="worker_exit", instance="owned")
        ready = EndpointState("VCClientReady", 18888, True, worker="ready", instance="owned",
                              host_pid=42, worker_pid=53)
        controller.retry_worker.return_value = ready
        with patch.object(gui, "probe_endpoint", return_value=failed):
            window = self.window(controller)
            self.qt.processEvents()
            self.wait_for(lambda: not window._workers)
            window._show_state(failed)
            self.assertTrue(window.retry_button.isEnabled())
            self.assertIn("42", window.host_value.text())
            self.assertIn("23", window.worker_value.text())
            self.assertFalse(window.native_button.isEnabled())
            window.retry_button.click()
            self.wait_for(lambda: not window._workers)
            controller.retry_worker.assert_called_once_with(failed)
            self.assertTrue(window.native_button.isEnabled())
            self.assertIn("53", window.worker_value.text())
            window.native_button.click()
            self.wait_for(lambda: not window._workers)
            controller.open_native.assert_called_once_with(18888)
            controller.stop.assert_not_called()

    def test_native_auto_open_once_and_disabled_for_lan(self):
        state = EndpointState("VCClientNoModel", 18888, worker="ready", instance="owned")
        controller = Mock(running=True)
        controller.owns_host.return_value = True
        with patch.object(gui, "probe_endpoint", return_value=state), patch.object(gui, "save_settings"):
            window = self.window(controller)
            window.settings = Settings(open_native=True)
            window._auto_open = True
            window._show_state(state)
            window._show_state(state)
            self.wait_for(lambda: not window._workers)
            controller.open_native.assert_called_once_with(18888)
            controller.open_client.assert_not_called()
            controller.running = False
            window.auto_client.setCurrentIndex(2)
            window.lan_switch.setChecked(True)
            self.assertEqual(window.auto_client.currentIndex(), 0)
            self.assertFalse(window.settings.open_native)
            self.wait_for(lambda: not window._workers)

    def test_port_conflict_and_external_worker_do_not_allow_mutation(self):
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            window = self.window()
            window._show_state(EndpointState("ForeignHttp", 18888))
            self.assertFalse(window.start_button.isEnabled())
            self.assertIn("18888", window.status_detail.text())
            window._show_state(EndpointState("HostUnavailable", 18888, worker="stopped", instance="other"))
            self.assertFalse(window.retry_button.isEnabled())
            window.retry_worker()
            window.controller.retry_worker.assert_not_called()
            window.controller.running = True
            window.controller.owns_host.return_value = False
            window._show_state(EndpointState("HostUnavailable", 18888, worker="failed", instance="replaced"))
            self.assertFalse(window.stop_button.isEnabled())
            self.assertFalse(window.retry_button.isEnabled())
            window.stop_server()
            window.controller.stop.assert_not_called()

    def test_audio_details_are_read_only_and_clear_on_disconnect(self):
        snapshot = gui.AudioSnapshot(busy=True, transport="http", blocks=42, input_dropped=0,
                                     server_processing_ms=40, audio_roundtrip_ms=50, server_rtf=.2,
                                     link_rtf=.25, playback_queue_ms=60, worker_queue_ms=0)
        state = EndpointState("VCClientReady", 18888, True, worker="ready", audio=snapshot)
        with patch.object(gui, "probe_endpoint", return_value=state) as probe, patch.object(gui, "save_settings"):
            window = self.window()
            window._show_state(state)
            self.assertTrue(window.audio_panel.isHidden())
            window.audio_button.click()
            self.assertFalse(window.audio_panel.isHidden())
            window.language_combo.setCurrentIndex(2)
            self.assertIn("42 blocks processed", window.audio_summary.text())
            self.assertIn("0 input drops", window.audio_summary.text())
            self.assertEqual({k: v.text() for k, v in window.audio_values.items()}, {
                "server_processing_ms": "40.0 ms", "audio_roundtrip_ms": "50.0 ms",
                "server_rtf": "0.200", "link_rtf": "0.250", "host_queue_ms": "—",
                "worker_queue_ms": "0.0 ms", "playback_queue_ms": "60.0 ms", "monitor_queue_ms": "—"})
            window._show_state(EndpointState("HttpTimeout", 18888))
            self.assertIn("unavailable", window.audio_summary.text())
            self.assertTrue(all(value.text() == "—" for value in window.audio_values.values()))
            window._show_state(state)
            self.assertIn("HTTP", window.audio_summary.text())
            probe.assert_not_called()

    def test_monitor_and_log_search_stay_on_their_own_pages(self):
        state = EndpointState("VCClientReady", 18888, True, worker="ready",
                              mean_ms=25.25, p95_ms=32.5, allocated_mib=600, failures=0)
        values = [(10, "cpu"), (25, "ram"), (None, ""), (None, "")]
        with patch.object(gui, "probe_endpoint", return_value=state), \
                patch.object(gui, "sample_system", return_value=("", values)) as sample:
            window = self.window()
            window.show()
            window._sample()
            self.wait_for(lambda: not window._workers)
            sample.assert_called_once()
            self.assertEqual(window.metrics[0].number.text(), "10%")
            self.assertEqual(window.metrics[2].number.text(), "—")
            window._show_state(state)
            self.assertEqual([v.text() for v in window.stats][1:], ["32.5 ms", "0", "600 MiB"])
            window.links[1].click()
            self.wait_for(lambda: not window._workers)
            window._last_sample = None
            window._sample()
            sample.assert_called_once()
            window.find_log.setText("fixture")
            window.next_match.click()
            self.assertEqual(window.logs.textCursor().selectedText(), "fixture")
            self.assertTrue(window.pause_button.isChecked())
            window.next_match.click()
            self.assertEqual(window.logs.textCursor().selectedText(), "fixture")
            window._show_state(EndpointState("Closed", 18888))
            self.assertTrue(all(v.text() == "—" for v in window.stats))

    def test_checks_repair_confirmation_and_port_gate(self):
        state = EndpointState("Closed", 18888)
        with patch.object(gui, "probe_endpoint", return_value=state), \
                patch.object(gui, "repair_available", return_value=True), \
                patch.object(gui, "run_diagnostic", return_value=(True, "checked")) as command, \
                patch.object(gui, "scan_environment", return_value=[("torch", True, "ok")]), \
                patch.object(gui, "MessageBox") as dialog:
            window = self.window()
            window.show()
            window._show_state(state)
            window.env_link.click()
            self.wait_for(lambda: not window._workers)
            self.assertEqual(window.checks.count(), 1)
            window.verify_button.click()
            self.wait_for(lambda: not window._workers)
            self.assertIn("通过", window.outcome.text())
            command.assert_called_once_with(Path.cwd(), 18888, False)
            command.reset_mock()
            dialog.return_value.exec.return_value = False
            window.repair_button.click()
            command.assert_not_called()
            dialog.return_value.exec.return_value = True
            window.repair_button.click()
            self.wait_for(lambda: not window._workers)
            command.assert_called_once_with(Path.cwd(), 18888, True)
            window._show_state(EndpointState("ForeignHttp", 18888))
            self.assertFalse(window.verify_button.isEnabled())
            self.assertFalse(window.repair_button.isEnabled())
            window._diagnose(True)
            self.assertEqual(command.call_count, 1)

    def test_failed_shutdown_keeps_the_window_and_event_loop(self):
        controller = Mock(running=True)
        controller.stop.side_effect = RuntimeError("fixture stop failure")
        with patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)), \
             patch.object(gui, "MessageBox") as dialog, \
             patch.object(gui.ServerWindow, "_notify") as notify, \
             patch.object(gui.ServerWindow, "_finish_quit") as quit_window:
            dialog.return_value.exec.return_value = True
            window = self.window(controller)
            window.request_exit()
            self.wait_for(lambda: not window._workers)
            self.assertFalse(window._quitting)
            self.assertFalse(window._allow_close)
            notify.assert_called_once()
            quit_window.assert_not_called()


if __name__ == "__main__":
    unittest.main()
