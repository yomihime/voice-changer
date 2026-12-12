"""Qt event loop, asynchronous control actions and tray lifecycle."""

import argparse
from dataclasses import replace
import os
from pathlib import Path
import sys

from PyQt6.QtCore import QEvent, QObject, QRunnable, QThreadPool, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QCloseEvent, QDesktopServices, QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from qfluentwidgets import FluentIcon, InfoBar, InfoBarPosition, MessageBox, Theme, setTheme, setThemeColor

from .runtime import Settings, ServerController, probe_endpoint, read_settings, save_settings
from .view import ServerWindowView


class _Signals(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    finished = pyqtSignal()


class _Task(QRunnable):
    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = _Signals()

    def run(self):
        try:
            self.signals.result.emit(self.action())
        except Exception as exc:
            self.signals.error.emit("\n".join([str(exc), *getattr(exc, "__notes__", [])]))
        finally:
            self.signals.finished.emit()


class ServerWindow(ServerWindowView):
    def __init__(self, root, *, preview=False):
        super().__init__()
        self.root = Path(root)
        self.preview = preview
        self.controller = None if preview else ServerController(self.root)
        self.settings = Settings() if preview else read_settings(self.root)
        self._workers = set()
        self._operation = None
        self._probing = False
        self._quitting = False
        self._allow_close = False
        self._auto_open = False
        self._ready = False
        self._state_epoch = 0
        self._last_logs = None
        self._last_state = None
        self._control_state = None
        self._host_present = False
        self.tray = None
        self.tray_actions = {}
        self.refresh_timer = None
        self.port_spin.setValue(self.settings.port)
        self.address_value.setText(f"127.0.0.1:{self.settings.port}")
        self.lan_switch.setChecked(self.settings.bind_lan)
        self.download_switch.setChecked(self.settings.skip_downloads)
        self.client_switch.setChecked(self.settings.open_client)
        self.theme_combo.setCurrentIndex(self.settings.theme)
        if self.settings.theme:
            setTheme((Theme.AUTO, Theme.LIGHT, Theme.DARK)[self.settings.theme])
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        self.pause_button.toggled.connect(self._pause_logs)
        if preview:
            self.status_title.setText("服务已就绪")
            self.status_badge.setText("●  在线")
            self.status_badge.setTextColor("#138468", "#65d6b6")
            self.status_detail.setText("本机 Host 已连接，推理服务运行正常。")
            self.owner_value.setText("由控制台管理")
            self.model_value.setText("槽位 10 · 已加载")
            self.device_value.setText("CUDA:0")
            self.start_button.hide()
            self.download_switch.setEnabled(False)
            self.logs.setPlainText(
                "[预览]  Host      http://127.0.0.1:18888\n"
                "[预览]  Worker    VCC · Ready\n"
                "[预览]  Model     Slot 10 · CUDA:0\n\n"
                "离线预览，未启动服务或音频设备。"
            )
            return
        self.start_button.clicked.connect(self.start_server)
        self.stop_button.clicked.connect(self.stop_server)
        self.client_button.clicked.connect(self.open_client)
        self.copy_url_button.clicked.connect(self.copy_url)
        self.log_folder_button.clicked.connect(self.open_log_folder)
        self.port_spin.valueChanged.connect(self._settings_changed)
        for switch in (self.lan_switch, self.download_switch, self.client_switch):
            switch.checkedChanged.connect(self._settings_changed)
        self._create_tray()
        self._update_controls()
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(3000)
        self.stackedWidget.currentChanged.connect(lambda _: self.refresh())
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start()
        QTimer.singleShot(0, self.refresh)

    def _theme_changed(self, index):
        setTheme((Theme.AUTO, Theme.LIGHT, Theme.DARK)[index])
        self.settings = replace(self.settings, theme=index)
        if not self.preview:
            self._save()

    def _pause_logs(self, paused):
        self.pause_button.setText("继续更新" if paused else "暂停滚动")
        self.pause_button.setIcon(FluentIcon.PLAY if paused else FluentIcon.PAUSE)
        self.log_note.setText("已暂停更新" if paused else "最近 240 行")
        if not paused:
            self.refresh()

    def _save(self):
        try:
            save_settings(self.root, self.settings)
        except Exception as exc:
            self._notify("无法保存设置", str(exc))

    def _settings_changed(self, *_):
        self._state_epoch += 1
        self.settings = Settings(
            port=self.port_spin.value(), bind_lan=self.lan_switch.isChecked(),
            skip_downloads=self.download_switch.isChecked(),
            open_client=self.client_switch.isChecked(), theme=self.theme_combo.currentIndex(),
        )
        self.address_value.setText(f"127.0.0.1:{self.settings.port}")
        self._save()
        self._ready = self._host_present = False
        self._update_controls()
        self.refresh()

    def _submit(self, action, callback, *, operation=None, probe=False):
        if operation:
            self._operation = operation
            self._update_controls()
        task = _Task(action)
        self._workers.add(task)

        def result(value):
            if operation:
                self._operation = None
            if not self._quitting:
                callback(value)
                if operation:
                    self._update_controls()

        def failed(message):
            if operation:
                self._operation = None
                self._auto_open = False
            if self._quitting:
                self._quitting = False
                if self.refresh_timer:
                    self.refresh_timer.start()
                self._show_window()
            if not self._quitting:
                self.status_title.setText("操作未完成")
                self.status_detail.setText(message)
                self.status_badge.setText("●  需要检查")
                self.status_badge.setTextColor("#ba4427", "#f0997f")
                self._last_state = None
                self._notify("操作未完成", message)
                self._update_controls()

        def finished():
            if probe:
                self._probing = False
            self._workers.discard(task)
            if self._quitting and not self._workers:
                self._finish_quit()

        task.signals.result.connect(result)
        task.signals.error.connect(failed)
        task.signals.finished.connect(finished)
        QThreadPool.globalInstance().start(task)
        return task

    def refresh(self):
        if self.preview or self._quitting or self._probing or self._operation:
            return
        self._probing = True
        port = self.settings.port
        epoch = self._state_epoch
        visible_logs = self._logs_visible()
        host_first = not self.settings.bind_lan and (not self._ready or self._host_present)

        def read():
            return (probe_endpoint(port, timeout=1.0, host_first=host_first),
                    self.controller.read_logs(max_lines=240) if visible_logs else None)

        def apply(result):
            if epoch != self._state_epoch or self._operation:
                return
            state, logs = result
            self._show_state(state)
            if logs is not None and logs != self._last_logs and self._logs_visible():
                bar = self.logs.verticalScrollBar()
                at_bottom = bar.value() >= bar.maximum() - 4
                previous = bar.value()
                self.logs.setPlainText(logs)
                bar.setValue(bar.maximum() if at_bottom else previous)
                self._last_logs = logs

        # Register completion before dispatch. A local snapshot can finish
        # before start() returns and would otherwise leave polling blocked.
        self._submit(read, apply, probe=True)

    def _logs_visible(self):
        return self.logs.isVisible() and not self.isMinimized() and not self.pause_button.isChecked()

    def _tune_polling(self, starting=False):
        if self.refresh_timer is None:
            return
        hidden = not self.isVisible() or self.isMinimized()
        interval = 1200 if starting else 15000 if hidden else 3000 if self._ready else 5000
        if self.refresh_timer.interval() != interval:
            self.refresh_timer.setInterval(interval)

    def _show_state(self, state):
        self._ready = state.ready
        self._host_present = bool(state.worker)
        owned = self.controller.running
        unavailable = state.worker in ("absent", "stopped", "failed")
        self._tune_polling(not state.ready and not unavailable and (owned or state.worker == "starting"))
        if not owned or unavailable:
            self._auto_open = False
        snapshot = (state, owned, self.controller.exit_code, self._state_epoch)
        if snapshot == self._last_state:
            return
        self._last_state = snapshot
        self.address_value.setText(f"127.0.0.1:{state.port}")
        self.owner_value.setText("由控制台管理" if owned else "外部进程" if state.ready or state.worker else "未启动")
        self.model_value.setText(
            f"槽位 {state.slot} · 已加载" if state.model_ready and state.slot is not None else
            "模型已加载" if state.model_ready else "正在同步" if state.model_ready is None else
            "等待选择模型" if state.ready else "等待服务")
        self.device_value.setText(state.device.upper() or ("未报告" if state.ready else "等待服务"))
        if state.ready:
            self.status_title.setText("服务已就绪")
            self.status_badge.setText("●  在线")
            self.status_badge.setTextColor("#138468", "#65d6b6")
            self.status_detail.setText(
                "本机 Host 已连接，推理服务运行正常。" if owned and state.worker else
                "局域网兼容服务已就绪。请仅在可信网络使用。" if owned else
                "已连接外部服务。请在原启动器中停止服务。"
            )
        elif unavailable:
            self.status_title.setText("推理服务不可用")
            self.status_badge.setText("●  离线")
            self.status_badge.setTextColor("#ba4427", "#f0997f")
            self.status_detail.setText("Host 仍在运行。请检查权重与日志，修复后重启服务。")
        elif owned or state.worker in ("starting", "stopping"):
            self.status_title.setText("正在启动服务")
            self.status_badge.setText("●  启动中")
            self.status_badge.setTextColor("#9c690c", "#efc070")
            self.status_detail.setText("正在等待服务就绪，首次启动可能需要准备依赖资源。")
        elif state.kind == "Closed":
            exit_code = self.controller.exit_code
            failed = isinstance(exit_code, int) and exit_code != 0
            self.status_title.setText(f"服务已退出 · 代码 {exit_code}" if failed else "尚未启动")
            self.status_badge.setText("●  已退出" if failed else "●  待机")
            self.status_badge.setTextColor("#ba4427" if failed else "#5c6675", "#f0997f" if failed else "#bdc5cf")
            self.status_detail.setText("服务异常退出，请查看下方日志后重新启动。" if failed else
                                       "启动本地服务，然后打开客户端开始使用。")
        else:
            self.status_title.setText("连接需要检查")
            self.status_badge.setText("●  无法连接")
            self.status_badge.setTextColor("#ba4427", "#f0997f")
            self.status_detail.setText(state.error or "此端口没有返回可识别的变声服务信息，请检查日志或更换端口。")
        self._update_controls()
        if self._auto_open and state.ready:
            self._auto_open = False
            self.open_client()

    def _update_controls(self):
        owned = bool(self.controller and self.controller.running)
        idle = self._operation is None and not self._quitting
        state = (owned, idle, self._operation, self._ready, self._host_present, self.lan_switch.isChecked())
        if state == self._control_state:
            return
        self._control_state = state
        self.start_button.setEnabled(idle and not owned and not self._ready and not self._host_present)
        self.stop_button.setEnabled(idle and owned)
        self.client_button.setEnabled(idle and self._ready)
        self.start_button.setVisible(not self._ready and not owned)
        self.client_button.setVisible(self._ready)
        self.stop_button.setVisible(owned)
        for name, button in (("start", self.start_button), ("stop", self.stop_button), ("client", self.client_button)):
            if name in self.tray_actions:
                self.tray_actions[name].setEnabled(button.isEnabled())
        self.start_button.setText("正在启动…" if self._operation == "start" else "启动服务")
        self.stop_button.setText("正在停止…" if self._operation == "stop" else "停止服务")
        self.download_switch.setEnabled(idle and not owned and self.lan_switch.isChecked())
        for control in (self.port_spin, self.lan_switch, self.client_switch):
            control.setEnabled(idle and not owned)

    def start_server(self):
        if self._operation or self._quitting or self.controller.running or self._ready or self._host_present:
            return
        self._state_epoch += 1
        settings = self.settings
        self._auto_open = settings.open_client
        self.status_title.setText("正在启动服务")
        self.status_badge.setText("●  启动中")
        self.status_badge.setTextColor("#9c690c", "#efc070")
        self.status_detail.setText("正在准备运行环境，请稍候。")
        self._submit(lambda: self.controller.start(settings), self._show_state, operation="start")

    def stop_server(self):
        if self._operation or self._quitting or not self.controller.running:
            return
        self._state_epoch += 1
        self._auto_open = False
        self._submit(self.controller.stop, lambda _: self.refresh(), operation="stop")

    def open_client(self):
        if self._operation or self._quitting or not self._ready:
            return
        port = self.settings.port
        self._submit(lambda: self.controller.open_client(port), lambda _: None, operation="client")

    def _notify(self, title, message):
        InfoBar.error(title=title, content=message, orient=Qt.Orientation.Horizontal, isClosable=True,
                      position=InfoBarPosition.TOP, duration=7000, parent=self)

    def copy_url(self):
        QApplication.clipboard().setText(f"http://127.0.0.1:{self.settings.port}/")
        InfoBar.success(title="地址已复制", content=f"http://127.0.0.1:{self.settings.port}/",
                        position=InfoBarPosition.TOP, duration=2000, parent=self)

    def open_log_folder(self):
        folder = self.root / ".runtime" / "server-gui"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self._notify("无法打开日志目录", str(folder))
        except OSError as exc:
            self._notify("无法打开日志目录", str(exc))

    def _create_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_hint.setText("当前环境没有系统托盘。关闭窗口时将退出控制台。")
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Voice Changer Server")
        menu = QMenu(self)
        show_action = QAction("显示 Voice Changer Server", menu)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)
        menu.addSeparator()
        for name, text, handler in (("start", "启动服务", self.start_server),
                                    ("stop", "停止服务", self.stop_server),
                                    ("client", "打开网页版", self.open_client)):
            action = QAction(text, menu)
            action.triggered.connect(handler)
            menu.addAction(action)
            self.tray_actions[name] = action
        menu.addSeparator()
        exit_action = QAction("退出控制台", menu)
        exit_action.triggered.connect(self.request_exit)
        menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_window() if reason in (
                QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick
            ) else None
        )
        self.tray.show()

    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def request_exit(self):
        if self._quitting:
            return
        if self._operation:
            self._show_window()
            self._notify("请稍候", "当前操作尚未完成，请完成后再退出控制台。")
            return
        if self.controller and self.controller.running:
            self._show_window()
            dialog = MessageBox("退出 Voice Changer Server", "退出时将停止由此控制台启动的服务。确定退出？", self)
            dialog.yesButton.setText("停止服务并退出")
            dialog.cancelButton.setText("取消")
            if not dialog.exec():
                return
        self._quitting = True
        if self.refresh_timer:
            self.refresh_timer.stop()
        self._update_controls()
        if self.controller and self.controller.running:
            # Keep the Qt event loop alive until process cleanup and pending probes finish.
            self._submit(self.controller.stop, lambda _: None)
        elif not self._workers:
            self._finish_quit()

    def _finish_quit(self):
        self._allow_close = True
        if self.tray:
            self.tray.hide()
        self.close()
        QApplication.instance().quit()

    def closeEvent(self, event: QCloseEvent):
        if self._allow_close or self.preview:
            event.accept()
        elif self.tray and self.tray.isVisible():
            self.hide()
            event.ignore()
        else:
            event.ignore()
            self.request_exit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and getattr(self, "tray", None):
            QTimer.singleShot(0, self.hide)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Voice Changer Server control panel")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--preview", type=Path, metavar="PNG", help="Render an offline preview without server or settings access")
    parser.add_argument("--self-test", action="store_true", help="Build and check the widgets without server or settings access")
    args = parser.parse_args(argv)
    offline = bool(args.preview or args.self_test)
    if offline:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if offline and sys.platform == "win32":
        # Windows' offscreen Qt plugin does not discover system fonts by itself.
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "msyh.ttc", "msyhbd.ttc"):
            QFontDatabase.addApplicationFont(str(fonts / name))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setApplicationName("Voice Changer Server")
    app.setOrganizationName("Voice Changer")
    setTheme(Theme.LIGHT if offline else Theme.AUTO)
    setThemeColor("#6045df")
    window = ServerWindow(args.root, preview=offline)
    window.show()
    if offline:
        app.processEvents()
        assert window.windowTitle() == "Voice Changer Server"
        assert window.controller is None and window.tray is None and window.refresh_timer is None
        assert window.logs.document().maximumBlockCount() == 240
        window.resize(window.minimumSize())
        app.processEvents()
        assert window.client_button.isVisible() and window.logs.isVisible()
        window.resize(1050, 760)
        app.processEvents()
        if args.preview:
            args.preview.parent.mkdir(parents=True, exist_ok=True)
            if not window.grab().save(str(args.preview)):
                raise RuntimeError(f"Could not save preview to {args.preview}")
            print(f"Preview saved: {args.preview}")
        print("Voice Changer Server UI self-test passed (offline).")
        window.close()
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
