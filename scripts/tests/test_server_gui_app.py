"""Event-loop tests with mocked processes, endpoints, preferences and tray."""

import os
from pathlib import Path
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
    from scripts.server_gui.runtime import EndpointState, Settings
    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False


@unittest.skipUnless(QT_AVAILABLE, "Install requirements/windows-gui.lock to test the optional GUI")
class ServerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        gui.configure_fonts(cls.qt)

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
            window = gui.ServerWindow(Path.cwd())
        window.refresh_timer.stop()
        self.windows.append(window)
        return window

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

    def test_saved_language_applies_before_first_probe_and_survives_other_edits(self):
        with patch.object(gui, "read_settings", return_value=Settings(language=2)), \
                patch.object(gui, "save_settings") as save, patch.object(gui.ServerWindow, "_create_tray"), \
                patch.object(gui, "probe_endpoint", return_value=EndpointState("Closed", 18888)):
            window = gui.ServerWindow(Path.cwd())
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
            dialog = AboutDialog(window)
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
