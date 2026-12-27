"""Qt event loop, asynchronous control actions and tray lifecycle."""

import argparse
import json
from dataclasses import replace
import os
from pathlib import Path
import sys
from time import monotonic

from PyQt6.QtCore import QLocale, QEvent, QMimeData, QObject, QRunnable, QSignalBlocker, QThreadPool, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QDesktopServices, QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QFileDialog, QSystemTrayIcon
from qfluentwidgets import Action, CheckBox, FluentIcon, InfoBar, InfoBarPosition, MessageBox, SystemTrayMenu, Theme, setTheme, setThemeColor

from .diagnostics import repair_available, run_diagnostic, sample_system, scan_environment
from .i18n import Message, display_language
from .runtime import (
    AudioSnapshot, EndpointState, Settings, ServerController, is_launcher, launcher_module,
    pitch_batch_preference, probe_endpoint, read_settings, runtime_permissions, save_settings,
)
from .view import ServerWindowView


PACKAGE_KINDS = {"engine": "引擎包", "runtime": "运行环境包", "legacy": "完整包"}
ENGINE_NAMES = {"vcc": "VCC", "rvc-official": "RVC Official", "rvc-hybrid": "RVC Hybrid"}
HYBRID_COMPONENTS = {
    "cpu": "OpenVINO + ONNX Runtime CPU",
    "ov-only": "OpenVINO",
    "ort-only": "ONNX Runtime CPU",
    "cuda-only": "ONNX Runtime CUDA",
    "cuda": "OpenVINO + ONNX Runtime CUDA",
    "torch-cuda": "PyTorch CUDA",
    "torch-ort": "PyTorch CUDA + ONNX Runtime CUDA",
    "torch-ov": "PyTorch CUDA + OpenVINO",
    "torch-all": "PyTorch CUDA + ONNX Runtime CUDA + OpenVINO",
}
HYBRID_SELECTIONS = {
    "torch-cuda": {"torch"}, "torch-ort": {"torch", "gpu"}, "torch-ov": {"torch", "ov"},
    "torch-all": {"torch", "gpu", "ov"}, "cuda-only": {"gpu"}, "cuda": {"gpu", "ov"},
    "ov-only": {"ov"}, "ort-only": {"cpu"}, "cpu": {"cpu", "ov"},
}
RUNTIME_LABELS = {"prebuilt": "当前运行环境 · 预构建", "wheels": "当前运行环境 · 本地 wheel"}
TOOL_SOURCES = {"managed": "启动器管理", "explicit": "用户指定"}
RUNTIME_NOTES = {
    "reused": "将复用已安装的运行环境。",
    "available": "已找到匹配的运行环境包。",
    "wheels": "将使用启动器管理的 Python 和 uv 从本地 wheel 创建运行环境。",
    "missing": "缺少匹配的运行环境包。请将它放在引擎包旁或 packages 目录中，再重新扫描。",
    "conflict": "多个运行环境包发生冲突。请将多余的包移出扫描目录，或在 vcctl install plan 中用 --runtime 指定一个包。",
    "bundled": "完整包已包含运行环境。",
}


for _base in ("torch-cuda", "torch-ort", "torch-ov", "torch-all"):
    _rtx = _base.replace("torch-", "torch-rtx-")
    HYBRID_COMPONENTS[_rtx] = "TensorRT-RTX + " + HYBRID_COMPONENTS[_base]
    HYBRID_SELECTIONS[_rtx] = HYBRID_SELECTIONS[_base] | {"rtx"}
HYBRID_SELECTIONS["rtx-only"] = {"rtx"}
HYBRID_COMPONENTS["rtx-only"] = "TensorRT-RTX"


def _engine_name(record):
    key = record.get("engine_id", "vcc")
    name = ENGINE_NAMES.get(key, key)
    if key == "rvc-hybrid" and "hybrid_cuda" in record:
        variant = record.get("hybrid_variant")
        if variant in HYBRID_COMPONENTS and variant.startswith("torch-"):
            name += " (TensorRT-RTX)" if variant.startswith("torch-rtx-") else " (PyTorch CUDA)"
        elif variant in ("ov-only", "ort-only", "cuda-only", "rtx-only"):
            name += f" ({HYBRID_COMPONENTS[variant]})"
        else:
            name += " (CUDA)" if record["hybrid_cuda"] else " (CPU)"
    return name


def _installable(package):
    if not package or package["error"] or package.get("missing_tools"):
        return False
    kind = package.get("kind", "legacy")
    return kind == "legacy" or (kind == "engine" and package.get("runtime_state") in ("available", "reused", "wheels"))


class _Signals(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(object)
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
            text = exc.args[0] if len(exc.args) == 1 and isinstance(exc.args[0], Message) else str(exc)
            for note in getattr(exc, "__notes__", []):
                text = Message("{0}\n{1}", Message(text) if not isinstance(text, Message) else text, note)
            self.signals.error.emit(text)
        finally:
            self.signals.finished.emit()


class ServerWindow(ServerWindowView):
    def __init__(self, root, *, preview=False, launcher=None):
        root = Path(root).resolve()
        super().__init__(launcher=is_launcher(root) if launcher is None else launcher,
                         download_settings=sys.platform == "win32" and (root / "scripts/download_sources.py").is_file())
        self.root = root
        self.preview = preview
        self.controller = None if preview else ServerController(self.root, launcher=self.launcher)
        self.data_root = self.controller.data_root if self.launcher and not preview else self.root
        self.settings = Settings() if preview else read_settings(self.data_root)
        if sys.platform != "win32":
            self.settings = replace(self.settings, bind_lan=False, open_native=False)
        if self.launcher:
            self.settings = replace(self.settings, bind_lan=False, open_client=False)
            self._components_state = None
            self._manual_package = None
            self._first_scan = True
            self._choosing = False
            self.data_path.setText(str(self.data_root))
            self._lan_config = None
            self.client_button.hide()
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
        self._endpoint = None
        self._refresh_pending = False
        self.tray = None
        self.tray_actions = {}
        self.refresh_timer = None
        self.port_spin.setValue(self.settings.port)
        self.address_value.setText(f"127.0.0.1:{self.settings.port}")
        self.lan_switch.setChecked(self.settings.bind_lan)
        self.auto_client.setCurrentIndex(2 if self.settings.open_native else int(self.settings.open_client))
        self.auto_client.setItemEnabled(2, sys.platform == "win32" and not self.settings.bind_lan)
        self.mode_value.setText("局域网兼容" if self.settings.bind_lan else "仅本机")
        if self.launcher and not preview:
            self._load_lan()
        self.language_combo.setCurrentIndex(self.settings.language)
        self.apply_language(self.settings.language)
        self.language_combo.currentIndexChanged.connect(self._language_changed)
        self.theme_combo.setCurrentIndex(self.settings.theme)
        if self.settings.theme:
            setTheme((Theme.AUTO, Theme.LIGHT, Theme.DARK)[self.settings.theme])
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        self.apply_theme()
        self.pause_button.toggled.connect(self._pause_logs)
        self._sampling = self._scanning = False
        self._last_sample = None
        self._repair_available = not preview and not self.launcher and repair_available(self.root)
        self.logs.textChanged.connect(self._latest_line)
        if preview:
            self.status_title.setText("服务已就绪")
            self.status_badge.setText("●  在线")
            self.status_badge.setStyleSheet("color: #65d6b6")
            self.status_detail.setText("打开客户端，选择音频设备即可开始变声。")
            self.owner_value.setText("由控制台管理")
            self._service_labels(EndpointState("VCClientReady", 18888, True, worker="ready",
                                               host_pid=4260, worker_pid=6184, mean_ms=31.8,
                                               p95_ms=46.2, failures=0, allocated_mib=1824,
                                               audio=AudioSnapshot(busy=True, transport="pcm-v1", blocks=214,
                                                                   input_dropped=0, server_processing_ms=40.1,
                                                                   audio_roundtrip_ms=46.2, server_rtf=.20,
                                                                   link_rtf=.23, host_queue_ms=0.1, worker_queue_ms=0.3,
                                                                   playback_queue_ms=60.0)), True)
            self.model_value.setText(Message("槽位 {0} · 已加载", 10))
            self.device_value.setText("CUDA:0")
            self.start_button.hide()
            from math import sin
            for i in range(30):
                for j, (item, note) in enumerate(zip(self.metrics, (
                    "处理器利用率", "14.4 / 32.0 GiB", "NVIDIA GPU 0", "7.2 / 24.0 GiB",
                ))):
                    value = (23, 45, 57, 30)[j] + (11, 2, 17, 4)[j] * sin(i * .73 + j) * sin((i - 29) * 1.51)
                    item.sample(value, note)
            self.sensor_note.setText("离线预览  ·  示例数据")
            self._preview_log()
            return
        self.refresh_button.clicked.connect(self._request_refresh)
        self.native_button.clicked.connect(self.open_native)
        self.retry_button.clicked.connect(self.retry_worker)
        self.log_source.currentIndexChanged.connect(self._change_log)
        self.start_button.clicked.connect(self.start_server)
        self.stop_button.clicked.connect(self.stop_server)
        self.client_button.clicked.connect(self.open_client)
        self.copy_url_button.clicked.connect(self.copy_url)
        self.log_folder_button.clicked.connect(self.open_log_folder)
        self.port_spin.valueChanged.connect(self._settings_changed)
        self.auto_client.currentIndexChanged.connect(self._settings_changed)
        self.lan_switch.checkedChanged.connect(self._settings_changed)
        self._installed_runtimes = set()
        self._batch_available = False
        self.scan_button.clicked.connect(self._scan)
        if self.download_settings:
            self._load_network()
        if self.launcher:
            self.refresh_lan.clicked.connect(self._reload_lan)
            self.reset_lan.clicked.connect(self._settings_changed)
            self.lan_device.checkedChanged.connect(self._settings_changed)
            self.lan_ip.currentIndexChanged.connect(self._settings_changed)
            self.copy_lan_url.clicked.connect(self._copy_lan_url)
            self.certificate.clicked.connect(self._certificate_info)
            self.copy_pair.clicked.connect(lambda: self._pairing("pair"))
            self.rotate_pair.clicked.connect(lambda: self._pairing("rotate"))
            self.disconnect_pair.clicked.connect(lambda: self._pairing("disconnect"))
            self.package_combo.currentIndexChanged.connect(self._show_package)
            self.zip_button.clicked.connect(lambda: self._choose_package(False))
            self.folder_button.clicked.connect(lambda: self._choose_package(True))
            self.install_button.clicked.connect(lambda: self._change_component(False))
            self.rollback_button.clicked.connect(lambda: self._change_component(True))
            self.storage_button.clicked.connect(self._storage)
            self.engine_combo.currentIndexChanged.connect(self._update_controls)
            self.select_engine_button.clicked.connect(self._select_engine)
            self.profile_combo.currentIndexChanged.connect(self._update_controls)
            self.profile_button.clicked.connect(self._apply_profile)
            self.pitch_batch_check.clicked.connect(self._save_pitch_batch)
            for check in self.runtime_checks.values():
                check.clicked.connect(self._save_permissions)
            self.recipe_button.clicked.connect(self._plan_recipe)
            self.cancel_recipe.clicked.connect(self._cancel_download)
            self.import_button.clicked.connect(lambda: self._migrate(False))
            self.export_button.clicked.connect(lambda: self._migrate(True))
            QTimer.singleShot(0, self._scan)
        else:
            self.verify_button.clicked.connect(lambda: self._diagnose(False))
            self.repair_button.clicked.connect(lambda: self._diagnose(True))
        self._create_tray()
        self._update_controls()
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(3000)
        self.stackedWidget.currentChanged.connect(self._page_changed)
        self.sample_timer = QTimer(self)
        self.sample_timer.setInterval(2000)
        self.sample_timer.timeout.connect(self._sample)
        self.sample_timer.start()
        QTimer.singleShot(0, self._sample)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start()
        QTimer.singleShot(0, self.refresh)

    def _preview_log(self):
        prefix = self.translated("预览")
        self.logs.setPlainText(
            f"[{prefix}]  Host      http://127.0.0.1:18888\n"
            f"[{prefix}]  Worker    VCC · Ready\n"
            f"[{prefix}]  Model     Slot 10 · CUDA:0\n\n"
            + self.translated("离线预览，未启动服务或音频设备。")
        )

    def apply_language(self, choice):
        languages = QLocale.system().uiLanguages()
        super().apply_language(display_language(choice, languages[0] if languages else ""))

    def _language_changed(self, index):
        self.settings = replace(self.settings, language=index)
        self.apply_language(index)
        if self.launcher and self._components_state:
            self._list_packages()
            self._show_banks(self._components_state)
        if self.preview:
            self._preview_log()
        else:
            self._save()

    def _theme_changed(self, index):
        setTheme((Theme.AUTO, Theme.LIGHT, Theme.DARK)[index])
        self.apply_theme()
        self.settings = replace(self.settings, theme=index)
        if not self.preview:
            self._save()

    def _pause_logs(self, paused):
        self.bind_text(self.pause_button.setText, "继续更新" if paused else "暂停更新")
        self.pause_button.setIcon(FluentIcon.PLAY if paused else FluentIcon.PAUSE)
        self.log_note.setText("已暂停更新" if paused else "最近 240 行")
        if not paused:
            self._request_refresh()

    def _latest_line(self):
        line = self.logs.document().lastBlock()
        while line.isValid() and not line.text().strip():
            line = line.previous()
        text = line.text().strip()
        # Service output is user data, even if it matches a UI translation key.
        self.latest.setText(Message("{0}", text) if text else "暂无日志")
        self.latest.setToolTip(text[:500])

    def _page_changed(self, _):
        if self.stackedWidget.currentWidget() is self.env_page:
            self._scan()
        else:
            self._sample()
        self._request_refresh()

    def _sample(self):
        if self._sampling or self._quitting or not self.dashboard.isVisible() or self.isMinimized():
            return
        now = monotonic()
        if self._last_sample and now - self._last_sample < 1.7:
            return
        if self._last_sample and now - self._last_sample > 5:
            for metric in self.metrics:
                metric.graph.points.clear()
        self._last_sample = now
        self._sampling = True

        def update(result):
            name, values = result
            self.sensor_note.setText(Message("整机占用  ·  {0}  ·  每 2 秒采样", name or Message("未检测到 NVIDIA 读数")))
            for item, (value, note) in zip(self.metrics, values):
                item.sample(value, note)

        self._submit(sample_system, update, background="sampling")

    def _scan(self, *, select=None):
        if self._scanning or self._quitting or self._operation in ("check", "repair", "install", "rollback", "download"):
            return
        self._scanning = True
        self.scan_button.setEnabled(False)
        if self.launcher:
            vcctl = launcher_module("vcctl")
            manual = self._manual_package
            self.check_note.setText("正在扫描本地插件包…")
            self._update_controls()
            self._submit(lambda: vcctl.components(self.root, manual) if manual else vcctl.components(self.root),
                         lambda state: self._show_components(state, select), background="scanning")
            return
        self.check_note.setText("正在核对依赖版本与本地文件…")
        self._submit(lambda: scan_environment(self.root, self.controller.native_path),
                     self.show_checks, background="scanning")

    def _show_components(self, state, select=None):
        self._components_state = state
        version = state["version"]
        active = state.get("engine_id", "vcc")
        self.active_engine.setText(_engine_name(state) if version else "当前引擎")
        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()
        for engine in state.get("engines", []):
            key = engine["engine_id"]
            self.engine_combo.addItem(f'{_engine_name(engine)}  ·  {engine["version"]}', userData=key)
            if key == active:
                self.engine_combo.setCurrentIndex(self.engine_combo.count() - 1)
        self.engine_combo.blockSignals(False)
        self._show_profiles(state)
        self._show_banks(state)
        self.active_version.setText(Message("{0}", version) if version else "未安装")
        self.runtime_label.setText(RUNTIME_LABELS.get(state.get("runtime_mode"), "当前运行环境"))
        self.active_runtime.setText(state.get("runtime_id", ""))
        self.active_runtime.setVisible(bool(version))
        self.runtime_label.setVisible(bool(version))
        self.tool_sources.setVisible(bool(state.get("python_source") or state.get("uv_source")))
        self.tool_sources.setText(Message("安装工具来源  ·  Python（{0}）  ·  uv（{1}）",
                                          Message(TOOL_SOURCES.get(state.get("python_source"), "未知")),
                                          Message(TOOL_SOURCES.get(state.get("uv_source"), "未知"))))
        missing = state["missing_resources"]
        self.resource_note.setVisible(bool(missing))
        self.resource_note.setText(Message("按需补充至 resources/pretrain  ·  {0}", ", ".join(missing)))
        self.check_note.setText(Message("扫描完成  ·  发现 {0} 个本地包", len(state["packages"])))
        self._list_packages(select)
        if self._first_scan and not version and self.stackedWidget.currentWidget() is self.dashboard:
            self.stackedWidget.setCurrentWidget(self.env_page)
        self._first_scan = False

    def _show_profiles(self, state):
        hybrid = state.get("engine_id") == "rvc-hybrid"
        current = next((item for item in state.get("engines", []) if item["engine_id"] == "rvc-hybrid"), state)
        modern = hybrid and current.get("hybrid_precision")
        fixed = hybrid and (not modern or current.get("hybrid_profile_saved"))
        self._profile = current.get("hybrid_profile", "cpu") if hybrid else None
        combo = self.profile_combo
        combo.blockSignals(True)
        combo.clear()
        if fixed:
            if modern:
                combo.addItem("auto", userData="auto")
            for profile in current.get("hybrid_profiles", []):
                combo.addItem(profile, userData=profile)
                if profile == self._profile:
                    combo.setCurrentIndex(combo.count() - 1)
        combo.blockSignals(False)
        if modern and fixed:
            note = "已保留原推理配置。停止服务后应用 auto，即可在客户端选择推理路线。"
        elif modern and current.get("hybrid_torch"):
            note = "PyTorch 直读 RVC v2 PTH，需要全程允许 CUDA 并启用 CUDA Graph。取消勾选会保留安装。"
        elif modern and current.get("hybrid_cuda"):
            note = "在客户端选择推理路线。允许全程 CUDA 并开启 CUDA Graph 后，兼容设备可选择五档精度。"
        elif modern:
            note = "在客户端选择推理路线。当前安装的组件仅支持 CPU。"
        else:
            note = "仅支持客户端音频。停止服务后可更改配置。CUDA 需兼容设备和驱动，NPU 为实验性选项。"
        self.profile_note.setText(note)
        self.profile_row.setVisible(bool(fixed))
        self.profile_note.setVisible(hybrid)
        self._installed_runtimes = {key for key in self.runtime_checks if hybrid and current.get("hybrid_" + key)}
        self.permission_row.setVisible(bool(self._installed_runtimes))
        self.pitch_batch_row.setVisible(bool("torch" in self._installed_runtimes and current.get("hybrid_pitch_batch")))
        if self._installed_runtimes:
            self._load_permissions()

    def _load_permissions(self):
        self._batch_available, checked = False, False
        try:
            allowed = runtime_permissions(self._policy_root(), self._installed_runtimes)
            if not self.pitch_batch_row.isHidden():
                self._batch_available, checked = pitch_batch_preference(self._policy_root())
        except (OSError, ValueError) as exc:
            allowed = set()
            self._notify("操作未完成", str(exc))
        for key, check in self.runtime_checks.items():
            check.setChecked(key in allowed)
            self.bind_text(check.setToolTip, "已安装" if key in self._installed_runtimes else "未安装")

        self.pitch_batch_check.setChecked(checked)

    def _save_pitch_batch(self):
        try:
            pitch_batch_preference(self._policy_root(), self.pitch_batch_check.isChecked())
        except (OSError, ValueError) as exc:
            self._notify("无法保存设置", str(exc))
            self._load_permissions()
            self._update_controls()

    def _policy_root(self):
        return self.root if self.data_root == self.root / ".runtime/offline" else self.data_root

    def _save_permissions(self):
        selected = {key for key, check in self.runtime_checks.items() if check.isChecked()}
        if not selected:
            self._notify("操作未完成", "请至少允许一种已安装的运行时。")
            return self._load_permissions()
        try:
            runtime_permissions(self._policy_root(), self._installed_runtimes, selected)
        except (OSError, ValueError) as exc:
            self._notify("无法保存设置", str(exc))
        self._load_permissions()
        self._update_controls()

    def _list_packages(self, select=None):
        combo = self.package_combo
        if not select and combo.currentData():
            select = Path(combo.currentData()["path"])
        combo.blockSignals(True)
        combo.clear()
        packages = launcher_module("engines").ordered_packages(
            self._components_state["packages"], self._components_state.get("engine_id"))
        for item in packages:
            name = Path(item["path"]).name
            caption = f'{item["version"]}  ·  {name}' if item["version"] else name
            kind = PACKAGE_KINDS.get(item.get("kind", "legacy"))
            if item["error"]:
                caption = "⚠  " + caption
            elif kind:
                if item.get("engine_id"):
                    caption = f'{_engine_name(item)}  ·  {caption}'
                caption = f"{self.translated(kind)}  ·  {caption}"
            combo.addItem(combo.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideMiddle, 450), userData=item)
            if select and Path(item["path"]) == select:
                combo.setCurrentIndex(combo.count() - 1)
        combo.blockSignals(False)
        self._show_package()

    def _show_package(self):
        package = self.package_combo.currentData()
        state = self._components_state or {}
        installed = {item["engine_id"] for item in state.get("engines", [])}
        if state.get("version"):
            installed.add(state.get("engine_id", "vcc"))
        update = package and package.get("engine_id", "vcc") in installed
        self.bind_text(self.install_button.setText, "更新插件…" if update else "安装插件…")
        self.package_combo.setVisible(bool(package))
        self.package_path.setVisible(bool(package))
        self.package_path.setText(package["path"] if package else "")
        runtime_path = package.get("runtime_path") if package else None
        self.runtime_path.setVisible(bool(runtime_path))
        self.runtime_path.setText(runtime_path or "")
        if not package:
            note = "首次安装推荐 RVC Hybrid。将引擎包和运行环境包放入 packages 后重新扫描，或手动选择引擎包。依赖不变时，只需更新引擎包。"
        elif package["error"]:
            note = Message("无法安装  ·  {0}", package["error"])
        elif package.get("kind") == "runtime":
            note = "运行环境包不能单独安装。请将它与引擎包放在同一目录，再选择引擎包。"
        elif package.get("kind", "legacy") == "legacy":
            note = RUNTIME_NOTES["bundled"]
        elif tools := package.get("missing_tools"):
            names = ", ".join("Python" if name == "python" else name for name in tools)
            flags = ", ".join("--" + name for name in tools)
            note = Message("本地 wheel 安装缺少 {0}。请在 vcctl install apply 中用 {1} 指定工具的绝对路径。", names, flags)
        else:
            note = ("请点击“预览依赖…”准备 Hybrid 运行环境，或选择包含 wheel 的离线包。"
                    if package.get("engine_id") == "rvc-hybrid" and package.get("runtime_state") == "missing"
                    else RUNTIME_NOTES.get(package.get("runtime_state"), "未知"))
        self.package_note.setText(note)
        self._update_controls()

    def _choose_package(self, folder):
        self._choosing = True
        try:
            if folder:
                path = QFileDialog.getExistingDirectory(self, self.translated("选择目录…"), str(self.root))
            else:
                path, _ = QFileDialog.getOpenFileName(self, self.translated("选择 ZIP…"), str(self.root), "ZIP (*.zip)")
        finally:
            self._choosing = False
        if path:
            self._manual_package = Path(path)
            self._scan(select=self._manual_package)

    def _load_network(self):
        if __package__ == "server_gui":
            import download_sources
        else:
            from .. import download_sources
        self._sources = download_sources
        self._network_dir = self.data_root if self.launcher else self.root / ".runtime/offline"
        self._network_ids = {k: tuple(v) for k, v in download_sources.SOURCES.items()}
        self._network_ids["mode"] = download_sources.MODES
        try:
            net = download_sources.load(self._network_dir)
        except (ValueError, OSError):
            net = download_sources.Network(mode="proxy")
        for key, combo in self.source_combos.items():
            combo.setCurrentIndex(self._network_ids[key].index(getattr(net, key)))
        self.proxy_url.setText(net.proxy)
        self._network_changed(save=False)
        for combo in self.source_combos.values():
            combo.currentIndexChanged.connect(self._network_changed)
        self.proxy_url.textChanged.connect(self._network_changed)
        manifest = Path(__file__).resolve().parents[1] / "runtime-versions.json"
        self._pins = json.loads(manifest.read_bytes())
        self._transfer = None
        self._transfer_timer = QTimer(self)
        self._transfer_timer.setInterval(150)
        self._transfer_timer.timeout.connect(self._show_progress)
        self.uv_button.clicked.connect(lambda: self._download_tool("uv"))
        self.python_button.clicked.connect(lambda: self._download_tool("python"))
        self.cancel_download.clicked.connect(self._cancel_download)
        self.bank_apply.clicked.connect(self._prepare_bank)
        for name, button in self.weight_buttons.items():
            button.clicked.connect(lambda _=False, key=name: self._download_tool(key))

    def _network_changed(self, *_args, save=True):
        options = {key: self._network_ids[key][box.currentIndex()] for key, box in self.source_combos.items()}
        strict = options["mode"] == "proxy"
        self.proxy_url.setVisible(strict)
        self._network = None
        try:
            try:
                net = self._sources.Network(**options, proxy=self.proxy_url.text().strip())
            except ValueError:
                # An unfinished edit must not restore the previous direct connection.
                net = self._sources.Network(**options)
            if save and not self.preview:
                self._sources.save(self._network_dir, net)
            net.client_options()
            self._network = net
            self.network_hint.setText("代理不可用时会停止下载，不会直连。" if strict else
                                      "默认使用官方源。选择镜像不会改变依赖版本。")
        except ValueError:
            self.network_hint.setText("请填写 HTTP 或 HTTPS 代理地址和端口，不含账号密码。")
        except OSError:
            self.network_hint.setText("无法保存下载设置，请检查目录权限。")
        self._update_controls()

    def _cancel_download(self):
        if self._transfer:
            self._transfer.cancelled.set()
            self.cancel_download.setEnabled(False)
            if self.launcher:
                self.cancel_recipe.setEnabled(False)

    def _show_progress(self):
        if self._transfer:
            current, total = self._transfer.progress
            if total == 100:
                self._progress_note.setText(Message("正在准备精简权重 · {0}%", current))
            elif total:
                self._progress_note.setText(f"{current / total:.0%}   ·   {current / 1e6:.1f} / {total / 1e6:.1f} MB")

    def _finish_download(self):
        self._transfer_timer.stop()
        self._transfer = None
        self.cancel_download.hide()
        if self.launcher:
            self.cancel_recipe.hide()

    def _run_transfer(self, action, done, *, recipe=False):
        if __package__ == "server_gui":
            import downloads
        else:
            from .. import downloads
        transfer = self._transfer = downloads.Transfer()
        self._progress_note = self.outcome if recipe else self.uv_note
        self._progress_note.show()
        cancel = self.cancel_recipe if recipe else self.cancel_download
        cancel.setEnabled(True)
        cancel.show()
        self._transfer_timer.start()

        def run():
            try:
                return action(transfer)
            except downloads.Cancelled:
                return None

        def complete(result):
            self._finish_download()
            if result is None:
                self._progress_note.setText("已取消。再次点击下载可重试。")
            else:
                done(result)
            self._request_refresh()

        self._submit(run, complete, operation="download")

    def _show_banks(self, state):
        if not hasattr(self, "bank_combo"):
            return
        combo = self.bank_combo
        combo.clear()
        for item in state.get("weight_choices", ()):
            if item["installed"] or item["invalid"] or item["needs_base"]:
                continue
            name = item["name"]
            if item["can_generate"]:
                combo.addItem(self.translated(Message("从完整版生成 {0}", name)), userData=(name, "generate"))
            combo.addItem(self.translated(Message("导入 {0}", name)), userData=(name, "import"))
            if item["downloadable"]:
                combo.addItem(self.translated(Message("下载精简版 {0}", name)), userData=(name, "download"))
        self.bank_row.setVisible(combo.count() > 0)

    def _prepare_bank(self):
        if self.preview or self._operation or not self.bank_apply.isEnabled() or not self.bank_combo.count():
            return
        name, mode = self.bank_combo.currentData()
        archive = None
        if mode == "import":
            path, _ = QFileDialog.getOpenFileName(self, name, str(self.root), "Hybrid (*.pth)")
            if not path:
                return
            archive = Path(path)
        if mode == "download" and self._network is None:
            return
        detail = ("在本机使用 CPU 生成，可能需要几分钟。保留完整版，在 Client 的推理设置中选择。"
                  if mode == "generate" else "请仅使用可信的 Hybrid 精简权重。安装后在 Client 的推理设置中选择。")
        if not self._confirm(self.bank_combo.currentText(), detail, "准备权重", self.bank_apply):
            return
        module = launcher_module("hybrid_weights")
        network = self._network

        def prepare(transfer):
            return module.install(self._network_dir, name, generate=mode == "generate", archive=archive,
                                  online=mode == "download", network=network, transfer=transfer)

        def done(_):
            self.uv_note.setText(Message("{0} 已就绪", name))
            self._scan()

        self.uv_note.setText(Message("正在准备精简权重 · {0}%", 0))
        self._run_transfer(prepare, done)

    def _download_tool(self, name):
        if self.preview or self._operation or not self.uv_button.isEnabled() or self._network is None:
            return
        if __package__ == "server_gui":
            import downloads
        else:
            from .. import downloads
        network = self._network
        if name in self.weight_buttons:
            self.uv_note.setText(Message("正在校验或下载 {0}…", name))
        else:
            self.uv_note.setText("正在检查 Python 归档…" if name == "python" else "正在检查 uv 和本地缓存，缺少时将下载…")

        def fetch(transfer):
            if name == "uv":
                downloads.install_uv(self.root, self._network_dir, online=True, network=network, transfer=transfer)
            elif name in self.weight_buttons:
                downloads.install_resource(self._network_dir, name, online=True, network=network, transfer=transfer)
            else:
                with downloads.offline.lock(self._network_dir):
                    downloads.acquire(self._network_dir, downloads.python_archive(network),
                                      online=True, network=network, transfer=transfer)
            return True

        def done(_):
            success = Message("{0} 已就绪", name) if name in self.weight_buttons else (
                "uv 已就绪" if name == "uv" else "Python 归档已缓存")
            self.uv_note.setText(success)
            if self.launcher:
                self._scan()

        self._run_transfer(fetch, done)

    def _confirm(self, title, detail, accept, button):
        dialog = MessageBox(self.translated(title), self.translated(detail), self)
        dialog.contentLabel.setTextFormat(Qt.TextFormat.PlainText)
        dialog.yesButton.setText(self.translated(accept))
        dialog.cancelButton.setText(self.translated("取消"))
        dialog.cancelButton.setFocus()
        self._choosing = True
        try:
            return dialog.exec() and button.isEnabled()
        finally:
            self._choosing = False
            dialog.deleteLater()

    def _choose_hybrid_runtime(self, plan):
        dialog = MessageBox(self.translated("选择 Hybrid 推理组件"),
                            self.translated("未安装的组件对应的推理方案将不可用。下一步可查看下载量。"), self)
        choices = {key: parts for key, parts in HYBRID_SELECTIONS.items() if key in plan["hybrid_variants"]}
        checks = {}

        def selected():
            parts = {key for key, box in checks.items() if box.isChecked()}
            return next((key for key, value in choices.items() if value == parts), None)

        def update(key):
            if key == "rtx" and checks[key].isChecked():
                if "rtx-only" in choices and not checks["torch"].isChecked():
                    for other in ("gpu", "ov", "cpu"):
                        if other in checks:
                            checks[other].setChecked(False)
                else:
                    checks["torch"].setChecked(True)
                    if checks["cpu"].isChecked():
                        checks["cpu"].setChecked(False)
                        checks["gpu"].setChecked(True)
            if "rtx" in checks and (key == "cpu" or not checks["torch"].isChecked() and (
                    "rtx-only" not in choices or any(checks[k].isChecked() for k in ("gpu", "ov", "cpu") if k in checks))):
                checks["rtx"].setChecked(False)
            if checks[key].isChecked():
                if key == "cpu":
                    for other in ("torch", "gpu"):
                        if other in checks:
                            checks[other].setChecked(False)
                elif key in ("torch", "gpu") and "cpu" in checks:
                    if key == "torch" and checks["cpu"].isChecked() and "gpu" in checks:
                        checks["gpu"].setChecked(True)
                    checks["cpu"].setChecked(False)
            dialog.yesButton.setEnabled(bool(selected()))

        for key, title in (("torch", self.translated("PyTorch CUDA · 推荐用于 RVC v2 PTH")),
                           ("rtx", "TensorRT-RTX · RVC v2 32/40/48 kHz F0" if "rtx-only" in choices else "TensorRT-RTX · PyTorch CUDA"),
                           ("gpu", self.translated("ONNX Runtime CUDA · 含 CPU")),
                           ("ov", "OpenVINO"), ("cpu", self.translated("ONNX Runtime CPU · 不安装 CUDA 组件"))):
            if any(key in parts for parts in choices.values()):
                box = checks[key] = CheckBox(title, dialog.widget)
                box.setChecked(key in choices.get(plan.get("variant"), ()))
                box.clicked.connect(lambda _, part=key: update(part))
                dialog.textLayout.addWidget(box)
        dialog.yesButton.setEnabled(bool(selected()))
        dialog.widget.setFixedSize(max(430, dialog.widget.width()), dialog.widget.height() + 42 * len(checks))
        dialog.yesButton.setText(self.translated("查看下载量"))
        dialog.cancelButton.setText(self.translated("取消"))
        dialog.cancelButton.setFocus()
        self._choosing = True
        try:
            if dialog.exec() and self.recipe_button.isEnabled():
                return selected()
        finally:
            self._choosing = False
            dialog.deleteLater()

    def _plan_recipe(self):
        if not self.recipe_button.isEnabled():
            return
        if __package__ == "server_gui":
            import recipes
        else:
            from .. import recipes
        item = self.package_combo.currentData()
        package = Path(item["path"])
        network = self._network
        self.outcome.setText("正在核对本地依赖和缓存…")

        def assembled(result):
            self._manual_package = Path(result["output"])
            self.outcome.setText("引擎 ZIP 已就绪。请核对来源后另行安装。")
            self._scan(select=self._manual_package)

        def choose(plan):
            self._update_controls()
            if not plan.get("hybrid_variants"):
                return review(plan)
            variant = self._choose_hybrid_runtime(plan)
            if not variant:
                self.outcome.setText(self.translated("取消"))
                return
            if variant == plan.get("variant"):
                return review(plan)
            def replan(transfer):
                chosen = recipes.plan(self.data_root, package, transfer=transfer, network=network, variant=variant)
                if chosen["sha256"] != plan["sha256"] or chosen["variant"] != variant:
                    raise ValueError("Hybrid package changed. Select it again.")
                return chosen

            self._run_transfer(replan, review, recipe=True)

        def review(plan):
            self._update_controls()
            if not plan["ready"]:
                self.outcome.setText(Message("缺少本地依赖  ·  {0}", ", ".join(plan["local_required"])))
                return
            summary = Message("{0} 项依赖  ·  已缓存 {1} 项  ·  最多下载 {2} MB",
                              plan["count"], plan["cached"], (plan["download_bytes"] + 999999) // 1000000)
            self.outcome.setText(summary)
            source = network.pypi
            options = {}
            if plan.get("hybrid_variants"):
                options["variant"] = plan["variant"]
                source += "  ·  " + HYBRID_COMPONENTS[plan["variant"]]
            if plan.get("engine", item.get("engine_id")) != "rvc-hybrid":
                source += " + PyTorch CUDA"
            detail = Message("{0}\n{1}\n\n将生成新的引擎 ZIP，不会自动安装。", summary, source)
            if not self.recipe_button.isEnabled() or not self._confirm(
                    "准备引擎依赖？", detail, "下载并组包", self.recipe_button):
                return
            self.outcome.setText("正在下载依赖并生成引擎 ZIP…")
            self._run_transfer(lambda transfer: recipes.fetch(
                self.data_root, package, plan=plan, online=True, transfer=transfer, network=network, **options),
                assembled, recipe=True)

        self._run_transfer(lambda transfer: recipes.plan(
            self.data_root, package, transfer=transfer, network=network), choose, recipe=True)

    def _probe_engine(self, path):
        vcctl = launcher_module("vcctl")
        vcctl._probe(self.root, self.data_root, path)

    def _select_engine(self):
        if not self.select_engine_button.isEnabled():
            return
        engines = launcher_module("engines")
        key = self.engine_combo.currentData()
        self._component_job(lambda: engines.select_engine(self.data_root, key),
                            "正在验证并切换引擎…", "引擎已切换")

    def _apply_profile(self):
        if not self.profile_button.isEnabled():
            return
        if __package__ == "server_gui":
            import hybrid_profiles
        else:
            from .. import hybrid_profiles
        profile = self.profile_combo.currentData()
        self._component_job(lambda: hybrid_profiles.set_profile(self.data_root, profile),
                            "正在保存推理配置…", "推理配置已保存")

    def _migrate(self, export):
        if __package__ == "server_gui":
            import bundle
        else:
            from .. import bundle
        button = self.export_button if export else self.import_button
        self._choosing = True
        try:
            choose = QFileDialog.getSaveFileName if export else QFileDialog.getOpenFileName
            path, _ = choose(self, button.text(), str(self.root), "ZIP (*.zip)")
        finally:
            self._choosing = False
        if not path or not button.isEnabled():
            return
        if export:
            self._component_job(lambda: bundle.export(self.data_root, Path(path)), "正在导出引擎…",
                                Message("已导出引擎  ·  {0}", path))
        elif self._confirm("信任并导入迁移包？",
                           Message("安装时将运行包内代码。请确认所有本地包的路径和来源可信。\n\n{0}", path),
                           "信任并安装", button):
            self._component_job(lambda: bundle.restore(self.data_root, Path(path), self._probe_engine, root=self.root),
                                "正在校验、安装并验证插件…", "安装完成")

    def _rollback_target(self):
        status = self._components_state or {}
        selected = self.engine_combo.currentData()
        row = next((row for row in status.get("engines", []) if row["engine_id"] == selected), None)
        if row is None or (selected == status.get("engine_id") and "can_rollback" not in row):
            return status
        return row

    def _storage(self):
        if not self.storage_button.isEnabled():
            return
        storage = launcher_module("storage")

        def preview(report):
            self._update_controls()
            detail = Message("服务数据 {0} MiB，预计可释放 {1} MiB。共享依赖已节省 {2} MiB。\n仅清理下载缓存和过期组件。保留模型、设置、回滚版本及 GPU 缓存。离线重装可能需要重新下载。",
                             round(report["total"] / 1048576, 1),
                             round(report["reclaimable"]["safe"] / 1048576, 1),
                             round(report.get("saved_bytes", 0) / 1048576, 1))
            if not report["counts"]["safe"]:
                self.outcome.show()
                self.outcome.setText(self.translated(detail))
            elif self._confirm("存储管理", detail, "安全清理", self.storage_button):
                self._component_job(lambda: storage.manage(self.data_root, report["token"]),
                                    "正在清理…", "清理完成")

        self._submit(lambda: storage.manage(self.data_root), preview, operation="check")

    def _change_component(self, rollback):
        vcctl = launcher_module("vcctl")
        button = self.rollback_button if rollback else self.install_button
        if not button.isEnabled():
            return
        package = self.package_combo.currentData()
        if rollback:
            target = self._rollback_target()
            engine = target.get("engine_id")
            label = _engine_name(target) if engine else self.active_engine.text()
            if target.get("previous_version"):
                label += f'  {target["version"]} → {target["previous_version"]}'
            title = Message("回退 {0} 并恢复对应配置？", label)
            detail = "将恢复上一版本及其配置。当前设置可能改变，模型文件会保留。"
        elif package.get("hybrid_variant"):
            def plan_hybrid():
                expected = vcctl.offline.plan(self.data_root, Path(package["path"]), root=self.root,
                                              runtime=Path(package["runtime_path"]) if package.get("runtime_path") else None)
                if expected.get("hybrid_variant") != package["hybrid_variant"]:
                    raise ValueError("Hybrid package changed. Select it again.")
                return expected

            def review(expected):
                self._update_controls()
                name = HYBRID_COMPONENTS[expected["hybrid_variant"]]
                title = Message("确认信任并安装 {0}？", f"Hybrid · {name}")
                lines = [expected["path"], "SHA-256  " + expected["sha256"]]
                if expected["runtime_state"] == "available":
                    lines.append(expected["runtime"]["path"])
                detail = Message("安装时将运行包内代码。请确认所有本地包的路径和来源可信。\n\n{0}", "\n".join(lines))
                if self._confirm(title, detail, "信任并安装", button):
                    self._component_job(lambda: vcctl._activate(self.root, self.data_root, expected),
                                        "正在校验、安装并验证插件…", "安装完成")

            self._submit(plan_hybrid, review, operation="install")
            return
        else:
            title = Message("确认信任并安装 {0}？", _engine_name(package))
            paths = [package["path"]]
            if package.get("runtime_path"):
                paths.append(package["runtime_path"])
            detail = Message("安装时将运行包内代码。请确认所有本地包的路径和来源可信。\n\n{0}", "\n".join(paths))
        if not self._confirm(title, detail, "确认回退" if rollback else "信任并安装", button):
            return

        def change():
            if rollback:
                if engine:
                    vcctl.rollback(self.root, engine)
                else:
                    vcctl.rollback(self.root)
            elif package.get("runtime_path"):
                vcctl.install(self.root, Path(package["path"]), runtime=Path(package["runtime_path"]))
            else:
                vcctl.install(self.root, Path(package["path"]))

        self._component_job(change, "正在回退并验证插件…" if rollback else "正在校验、安装并验证插件…",
                            "回退完成" if rollback else "安装完成", rollback=rollback)

    def _component_job(self, change, progress, success, *, rollback=False):
        self.outcome.show()
        self.outcome.setText(progress)

        def done(_):
            self.outcome.setText(success)
            self._scan()
            self._reload_lan()

        self._submit(change, done, operation="rollback" if rollback else "install")

    def _diagnose(self, repair):
        if (self._operation or self._quitting or self.controller.running
                or not self._endpoint or self._endpoint.kind != "Closed"):
            return
        if repair:
            if not self._repair_available:
                return
            dialog = MessageBox(
                self.translated("修复当前项目的 Python 依赖？"),
                self.translated("将联网安装缺失的依赖，并把不匹配的版本调整到锁文件指定的版本，随后执行 CUDA 验证。"
                                "下载可能达到数 GB。请先关闭其他使用此环境的程序。不会下载模型、权重或驱动。"),
                self,
            )
            dialog.yesButton.setText(self.translated("开始修复"))
            dialog.cancelButton.setText(self.translated("取消"))
            if not dialog.exec():
                return
        port = self.settings.port
        self.outcome.hide()
        self.bind_text(self.report.setPlainText, "正在修复依赖，随后将执行验证…" if repair else "正在验证推理环境，请稍候…")

        def done(result):
            ok, output = result
            label = "依赖修复与验证" if repair else "推理验证"
            status = "通过" if ok else "失败，请查看输出"
            self.outcome.setText(Message("{0}{1}", Message(label), Message(status)))
            self.outcome.show()
            self._bindings.pop(self.report.setPlainText, None)
            self.report.setPlainText(output)
            self.report.verticalScrollBar().setValue(self.report.verticalScrollBar().maximum())
            self._scan()
            self._request_refresh()

        self._submit(lambda: run_diagnostic(self.root, port, repair), done,
                     operation="repair" if repair else "check")

    def _save(self):
        try:
            save_settings(self.data_root, self.settings)
        except Exception as exc:
            self._notify("无法保存设置", str(exc))

    def _display_lan(self, config):
        self._lan_config = config
        port = config["port"] if config and config["configured"] else self.settings.port
        ip = config["ip"] if config else ""
        addresses = list(config["addresses"]) if config else []
        selected = ip or self.lan_ip.currentText()
        if ip and ip not in addresses:
            addresses.insert(0, ip)
        with QSignalBlocker(self.port_spin), QSignalBlocker(self.lan_switch), \
                QSignalBlocker(self.lan_ip), QSignalBlocker(self.lan_device):
            self.port_spin.setValue(port)
            self.lan_switch.setChecked(bool(ip))
            self.lan_ip.clear()
            self.lan_ip.addItems(addresses)
            self.lan_ip.setCurrentText(selected)
            self.lan_device.setChecked(bool(ip and config["server_device"]))
        self.settings = replace(self.settings, port=port)
        self.address_value.setText(f"127.0.0.1:{port}")

    def _load_lan(self):
        try:
            config = launcher_module("lan_control").get(self.data_root)
        except (OSError, ValueError, RuntimeError, ImportError):
            config = None
        self._display_lan(config)

    def _reload_lan(self):
        if self._operation or self.controller.running:
            return
        self._load_lan()
        self._connection_changed()

    def _save_lan(self):
        previous = self._lan_config
        ip = self.lan_ip.currentText() if self.lan_switch.isChecked() else ""
        device = bool(ip and self.lan_device.isChecked())
        port = self.port_spin.value()
        if not previous or self._operation or self.controller.running:
            self._display_lan(previous)
            return False
        if ip != previous["ip"]:
            device = False
        if self.sender() != self.reset_lan and (port, ip, device) == (
                self.settings.port, previous["ip"], previous["server_device"]):
            return True
        try:
            control = launcher_module("lan_control")
            current = control.get(self.data_root)
            if current != previous:
                self._display_lan(current)
                self._notify("操作未完成", "网络设置已更改，请核对后重试。")
                self._connection_changed()
                return False
            advanced = {k: current[k] for k in ("https", "pairing", "wan_host", "tls_cert", "tls_key")
                        if ip and ip == previous["ip"] and k in current}
            self._display_lan(control.set_config(self.data_root, port, ip, device, **advanced))
            return True
        except (OSError, ValueError, RuntimeError):
            self._load_lan()
            self._notify("无法保存设置", "请检查所选地址和数据目录权限。")
            self._connection_changed()
            return False

    def _settings_changed(self, *_):
        if self.launcher and not self._save_lan():
            return
        lan = not self.launcher and self.lan_switch.isChecked()
        if lan and self.auto_client.currentIndex() == 2:
            self.auto_client.blockSignals(True)
            self.auto_client.setCurrentIndex(0)
            self.auto_client.blockSignals(False)
        self.auto_client.setItemEnabled(2, sys.platform == "win32" and not lan)
        self.settings = replace(
            self.settings, port=self.port_spin.value(), bind_lan=lan,
            open_client=not self.launcher and self.auto_client.currentIndex() == 1,
            open_native=self.auto_client.currentIndex() == 2,
            theme=self.theme_combo.currentIndex(),
        )
        self._save()
        self._connection_changed()

    def _connection_changed(self):
        self._state_epoch += 1
        self._endpoint = None
        self._audio_labels(AudioSnapshot())
        self.mode_value.setText("局域网兼容" if self.settings.bind_lan else "仅本机")
        self.address_value.setText(f"127.0.0.1:{self.settings.port}")
        self._ready = self._host_present = False
        self._update_controls()
        self._request_refresh()

    def _request_refresh(self):
        if self._probing or self._operation:
            self._refresh_pending = True
        else:
            self.refresh()

    def _change_log(self, index):
        self._last_logs = None
        self.find_log.clear()
        self.logs.clear()
        self.bind_text(self.logs.setPlaceholderText, ("暂无启动日志。", "本次尚无 Host 日志。", "暂无启动输出。", "暂无错误输出。")[index])
        if self.pause_button.isChecked():
            self.pause_button.setChecked(False)
        else:
            self._request_refresh()

    def _submit(self, action, callback, *, operation=None, probe=False, background=None):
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
            if probe:
                self._audio_labels(AudioSnapshot())
            if background:
                if background == "scanning":
                    self.check_note.setText(Message("扫描失败  ·  {0}", message))
                    if self.launcher:
                        self._components_state = None
                        self.active_version.setText("未知")
                        self.active_engine.setText("当前引擎")
                        self.engine_combo.clear()
                        self._show_profiles({})
                        self.active_runtime.hide()
                        self.runtime_label.hide()
                        self.tool_sources.hide()
                        self.resource_note.hide()
                        self.package_combo.clear()
                        self._show_package()
                else:
                    self.sensor_note.setText("资源采样暂不可用")
                return
            if operation == "download":
                self._finish_download()
                self._operation = None
                self._progress_note.setText(Message("{0}  ·  {1}", Message("操作未完成"), message))
                self._update_controls()
                self._request_refresh()
                return
            if operation in ("install", "rollback"):
                self._operation = None
                self.outcome.setText(Message("{0}  ·  {1}", Message("操作未完成"), message))
                self._scan()
                self._request_refresh()
                return
            if operation in ("check", "repair"):
                self._operation = None
                self.bind_text(self.report.setPlainText, message)
                self._update_controls()
                self._request_refresh()
                return
            if operation:
                self._operation = None
                self._auto_open = False
            if self._quitting:
                self._quitting = False
                if self.refresh_timer:
                    self.refresh_timer.start()
                self._show_window()
            if not self._quitting:
                if operation in ("native", "client", "retry", "pairing"):
                    self._notify("操作未完成", message)
                    self._update_controls()
                    self._request_refresh()
                    return
                self.status_title.setText("操作未完成")
                self.status_detail.setText(message)
                self.status_badge.setText("●  需要检查")
                self.status_badge.setStyleSheet("color: #f0997f")
                self._last_state = None
                self._notify("操作未完成", message)
                self._update_controls()

        def finished():
            if background == "sampling":
                self._sampling = False
            elif background == "scanning":
                self._scanning = False
                self._update_controls()
            if probe:
                self._probing = False
            self._workers.discard(task)
            if self._quitting and not self._workers:
                self._finish_quit()
            elif self._refresh_pending and not self._operation and not self._probing:
                self._refresh_pending = False
                self.refresh()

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
        source = self.log_source.currentIndex()
        host_first = not self.settings.bind_lan and (not self._ready or self._host_present)

        def read():
            return (probe_endpoint(port, timeout=1.0, host_first=host_first),
                    self.controller.read_logs(max_lines=240, source=source) if visible_logs else None)

        def apply(result):
            if epoch != self._state_epoch or self._operation:
                return
            state, logs = result
            self._show_state(state)
            if source == self.log_source.currentIndex() and logs is not None and logs != self._last_logs and self._logs_visible():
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
        return ((self.dashboard.isVisible() or self.logs.isVisible())
                and not self.isMinimized() and not self.pause_button.isChecked())

    def _tune_polling(self, starting=False):
        if self.refresh_timer is None:
            return
        hidden = not self.isVisible() or self.isMinimized()
        interval = 1200 if starting else 15000 if hidden else 3000 if self._ready else 5000
        if self.refresh_timer.interval() != interval:
            self.refresh_timer.setInterval(interval)

    def _service_labels(self, state, owned):
        self.mode_value.setText("本机 Host" if state.worker else "兼容模式" if state.ready and not owned else
                                "局域网兼容" if self.settings.bind_lan else "仅本机")
        if state.worker:
            host = "在线"
            worker = {
                "ready": "运行中", "starting": "启动中", "stopping": "停止中",
                "absent": "未安装", "stopped": "已停止",
                "failed": "异常退出" if state.error == "worker_exit" else "启动失败",
            }.get(state.worker, "未知")
        elif state.ready:
            host, worker = "兼容服务", "直接连接"
        elif owned or state.kind == "Starting":
            host, worker = "准备中", "等待 Host"
        elif state.kind == "Closed":
            host = worker = "未启动"
        else:
            host, worker = "无法识别", "未知"
        if state.host_pid:
            host = Message("{0}    PID {1}", Message(host), state.host_pid)
        if state.worker_pid:
            worker = Message("{0}    PID {1}", Message(worker), state.worker_pid)
        elif state.worker_exit is not None and state.worker == "failed":
            worker = Message("{0}    退出码 {1}", Message(worker), state.worker_exit)
        for label, value, fmt in zip(
            self.stats, (state.mean_ms, state.p95_ms, state.failures, state.allocated_mib),
            ("{:.1f} ms", "{:.1f} ms", "{}", "{:.0f} MiB"),
        ):
            label.setText("—" if value is None else fmt.format(value))
        self.host_value.setText(host)
        self.worker_value.setText(worker)
        self._audio_labels(state.audio)

    def _audio_labels(self, audio):
        if audio.busy:
            transport = {"pcm-v1": "PCM / WebSocket", "http": "HTTP"}.get(audio.transport, "—")
            summary = Message("会话占用中  ·  {0}  ·  已处理 {1} 块  ·  输入丢块 {2}", transport,
                              audio.blocks if audio.blocks is not None else "—",
                              audio.input_dropped if audio.input_dropped is not None else "—")
        else:
            summary = "音频会话空闲" if audio.busy is False else "音频统计暂不可用"
        self.audio_summary.setText(summary)
        for key, label in self.audio_values.items():
            value = getattr(audio, key)
            label.setText("—" if value is None else f"{value:.1f} ms" if key.endswith("_ms") else f"{value:.3f}")

    def _owns_endpoint(self):
        state = self._endpoint
        if not self.controller or not self.controller.running:
            return False
        return not state or not state.instance or bool(self.controller.owns_host(state))

    def _show_state(self, state):
        self._endpoint = state
        self._ready = state.ready
        self._host_present = bool(state.worker)
        owned = self._owns_endpoint()
        unavailable = state.worker in ("absent", "stopped", "failed")
        self._tune_polling(not state.ready and not unavailable and (owned or state.worker == "starting"))
        if not owned or unavailable:
            self._auto_open = False
        snapshot = (state, owned, self.controller.exit_code, self._state_epoch)
        if snapshot == self._last_state:
            return
        self._last_state = snapshot
        self._service_labels(state, owned)
        self.address_value.setText(f"127.0.0.1:{state.port}")
        self.owner_value.setText("由控制台管理" if owned else "外部进程" if state.ready or state.worker else "")
        self.model_value.setText(
            Message("槽位 {0} · 已加载", state.slot) if state.model_ready and state.slot is not None else
            "模型已加载" if state.model_ready else "正在同步" if state.ready and state.model_ready is None else
            "等待选择模型" if state.ready else "等待服务")
        self.device_value.setText(state.device.upper() or ("未报告" if state.ready else "等待服务"))
        if state.ready:
            self.status_title.setText("服务已就绪" if state.model_ready else "等待选择模型" if state.model_ready is False else "服务已连接")
            self.status_badge.setText("●  在线")
            self.status_badge.setStyleSheet("color: #65d6b6")
            self.status_detail.setText(
                "推理进程正在运行，模型信息暂不可用。" if state.error == "telemetry_unavailable" else
                "请打开客户端选择模型。" if not state.model_ready and state.model_ready is not None and owned else
                "打开客户端，选择音频设备即可开始变声。" if owned and state.worker else
                "局域网兼容服务已就绪。请仅在可信网络使用。" if owned else
                "已连接外部服务。请在原启动器中停止服务。"
            )
        elif self.launcher and state.worker == "absent":
            self.status_title.setText("仅 Host 在线")
            self.status_badge.setText("●  在线")
            self.status_badge.setStyleSheet("color: #65d6b6")
            self.status_detail.setText("停止服务后，可在离线组件中安装引擎。" if owned else
                                       "已连接外部服务。请在原启动器中停止服务。")
        elif unavailable:
            self.status_title.setText("推理服务不可用")
            self.status_badge.setText("●  需处理")
            self.status_badge.setStyleSheet("color: #f0997f")
            reason = {
                "invalid_manifest": "请检查当前引擎的 worker.json 格式。",
                "missing_entry": "缺少推理进程入口，请检查当前引擎的安装文件。",
                "worker_launch": "无法创建进程，请检查 Python 环境与依赖。",
                "worker_startup": "初始化失败，请检查依赖、权重和 Host 日志。",
                "worker_protocol": "通信版本不匹配，请核对服务文件。",
                "worker_timeout": "初始化超时，请检查 Host 日志。",
                "worker_exit": "推理进程意外退出，请查看 Host 日志。",
            }.get(state.error, "Host 仍在线，请检查推理服务文件和日志。")
            self.status_detail.setText(reason if owned else "外部 Host 仍在线，请在原启动器中恢复推理进程。")
        elif state.worker == "stopping":
            self.status_title.setText("正在停止推理进程")
            self.status_badge.setText("●  停止中")
            self.status_badge.setStyleSheet("color: #efc070")
            self.status_detail.setText("请稍候，Host 仍可用于查看状态。")
        elif owned or state.worker == "starting":
            self.status_title.setText("正在启动服务")
            self.status_badge.setText("●  启动中")
            self.status_badge.setStyleSheet("color: #efc070")
            self.status_detail.setText("正在等待服务就绪，首次启动可能需要准备依赖资源。")
        elif state.kind == "Closed":
            exit_code = self.controller.exit_code
            failed = isinstance(exit_code, int) and exit_code != 0
            self.status_title.setText(Message("服务已退出 · 代码 {0}", exit_code) if failed else "启动变声服务")
            self.status_badge.setText("●  已退出" if failed else "●  待机")
            self.status_badge.setStyleSheet("color: #f0997f" if failed else "color: #bdc5cf")
            self.status_detail.setText("服务异常退出，请查看运行日志后重新启动。" if failed else
                                       "启动本地服务，然后打开客户端开始使用。")
        else:
            self.status_title.setText("连接需要检查")
            self.status_badge.setText("●  无法连接")
            self.status_badge.setStyleSheet("color: #f0997f")
            self.status_detail.setText(Message("端口 {0} 已占用或无响应，请在启动设置中更换端口。", state.port))
        self._update_controls()
        if self._auto_open and state.ready:
            self._auto_open = False
            if self.settings.open_native:
                self.open_native()
            else:
                self.open_client()

    def _component_controls(self, can_check):
        status = self._components_state
        idle = not self._operation and not self._quitting and not self._scanning
        self.scan_button.setEnabled(idle)
        available = bool(idle and status)
        for control in (self.zip_button, self.folder_button, self.package_combo):
            control.setEnabled(available)
        package = self.package_combo.currentData()
        self.install_button.setEnabled(available and can_check and _installable(package))
        self.rollback_button.setEnabled(bool(available and can_check and self._rollback_target().get("can_rollback")))
        self.storage_button.setEnabled(available and can_check)
        multiple = self.engine_combo.count() > 1
        self.engine_combo.setVisible(multiple)
        self.engine_combo.setEnabled(available)
        self.select_engine_button.setVisible(multiple)
        self.select_engine_button.setEnabled(bool(multiple and available and can_check
                                                 and self.engine_combo.currentData() != status.get("engine_id")))
        editable = bool(available and can_check and self.profile_combo.count()
                        and status.get("engine_id") == self.engine_combo.currentData() == "rvc-hybrid")
        self.profile_combo.setEnabled(editable)
        self.profile_button.setEnabled(editable and self.profile_combo.currentData() != self._profile)
        for key, check in self.runtime_checks.items():
            check.setEnabled(bool(available and can_check and key in self._installed_runtimes
                                  and self.engine_combo.currentData() == "rvc-hybrid"))
        self.pitch_batch_check.setEnabled(self._batch_available and not self.pitch_batch_row.isHidden()
                                          and self.runtime_checks["torch"].isEnabled())
        self.import_button.setEnabled(available and can_check)
        self.export_button.setEnabled(bool(available and can_check and status["version"]))
        recipe = bool(package and not package["error"] and package.get("kind") == "engine"
                      and (package.get("runtime_state") == "missing" or package.get("hybrid_variants"))
                      and Path(package["path"]).suffix.lower() == ".zip")
        self.recipe_button.setVisible(recipe)
        self.recipe_button.setEnabled(recipe and available and can_check and self._network is not None)
        self.check_hint.setText(
            "正在执行，请等待任务结束。" if self._operation or self._scanning else
            "请先停止服务，再安装或回退插件。" if not can_check else
            "安装或回退后，请从控制台启动服务。")

    def _diagnostic_controls(self, can_check):
        self.verify_button.setEnabled(sys.platform == "win32" and can_check)
        self.repair_button.setEnabled(can_check and self._repair_available)
        self.scan_button.setEnabled(not self._scanning and self._operation not in ("check", "repair"))
        self.check_hint.setText(
            "正在执行，请等待任务结束。" if self._operation in ("check", "repair") else
            "请先停止服务并确保端口空闲，再执行验证或修复。" if not can_check else
            "验证会短暂使用显卡。修复仅处理 Python 依赖，需联网。" if self._repair_available else
            "验证会短暂使用显卡。修复仅限带 uv 的源码环境，便携版请重新解压完整包。"
        )

    def _lan_controls(self, idle, owned):
        config = self._lan_config
        lan = self._endpoint.lan if owned and self._endpoint and self._endpoint.instance else None
        editable = idle and not self.controller.running
        ip = config["ip"] if config else ""
        addresses = config["addresses"] if config else []
        advanced = bool(config and config.get("revision"))
        if config and config.get("wan_host"):
            addresses = [*addresses, *config.get("public_addresses", ())]
        supported = bool(config and config["device_supported"] and not config.get("wan_host")
                         and config.get("pairing", True))
        self.refresh_lan.setEnabled(editable)
        self.reset_lan.setVisible(bool(config and config.get("invalid")))
        self.reset_lan.setEnabled(editable)
        self.lan_ip.setEnabled(editable and bool(addresses) and not advanced)
        self.lan_switch.setEnabled(editable and bool(ip or addresses))
        with QSignalBlocker(self.lan_device):
            self.lan_device.setChecked(lan.server_device if lan else bool(config and config["server_device"]))
        self.lan_device.setEnabled(editable and bool(ip) and supported)
        self.port_spin.setEnabled(editable and bool(config))
        self.device_hint.setText("允许已配对的客户端操作这台电脑的音频设备。" if supported or (lan and lan.server_device) else
                                 "当前引擎不支持远程控制音频设备。")
        remote = "WAN HTTPS" if config and config.get("wan_host") else (
            "LAN HTTP" if config and config.get("https") is False else "局域网 HTTPS")
        self.mode_value.setText(remote if lan or (ip and not self.controller.running) else "仅本机")
        self.pair_panel.setVisible(bool(lan))
        self.lan_url.setText(lan.url if lan else "")
        self.copy_lan_url.setEnabled(idle and bool(lan))
        self.copy_pair.setEnabled(idle and bool(lan))
        self.rotate_pair.setEnabled(idle and bool(lan and lan.pairing))
        self.disconnect_pair.setEnabled(idle and bool(lan and lan.paired))
        self.certificate.setEnabled(idle and bool(lan and lan.certificate_path and lan.certificate_sha256))
        if config and config.get("pairing") is False:
            hint = "免配对已开启，内网设备可查看模型和调整推理设置。"
        elif lan:
            hint = "配对码有效。仅向可信设备提供配对码。" if lan.paired else "等待配对。请先在客户端验证证书。"
        elif not config:
            hint = "无法读取网络设置，请检查配置并刷新。"
        elif config.get("invalid"):
            hint = "网络配置损坏，请重新设置或恢复为仅本机。"
        elif ip and ip not in addresses:
            hint = "原地址不可用，请重新选择或关闭局域网。"
        elif self._endpoint and self._endpoint.instance and not owned:
            hint = "外部服务的配对由原启动器管理。"
        elif not addresses:
            hint = "未找到私网地址，请连接网络后刷新。"
        elif ip:
            hint = "从此控制台启动服务后，即可复制连接地址和配对码。"
        else:
            hint = "仅本机"
        self.lan_hint.setText(hint)
        return bool(config) and not config.get("invalid") and (not ip or ip in addresses)

    def _update_controls(self):
        owned = self._owns_endpoint()
        idle = self._operation is None and not self._quitting
        endpoint = self._endpoint
        missing = bool(self.launcher and endpoint and endpoint.worker == "absent")
        can_retry = bool(owned and endpoint and endpoint.instance and not missing
                         and endpoint.worker in ("absent", "failed", "stopped"))
        native = sys.platform == "win32" and self._ready and self._host_present
        conflict = bool(endpoint and not owned and not self._ready and not self._host_present
                        and endpoint.kind not in ("Closed", "Starting"))
        can_check = bool(idle and not self.controller.running and endpoint and endpoint.kind == "Closed")
        if self.download_settings and hasattr(self, "_network"):
            for name, button in self.weight_buttons.items():
                state = self._components_state or {}
                optional = name in state.get("optional_resources", [])
                needed = bool(state.get("version") and name in self._pins["vcc_resources"]
                              and (optional or name in state.get("missing_resources", [])))
                button.setVisible(needed)
                if needed:
                    size = (self._pins["vcc_resources"][name]["size"] + 999999) // 1000000
                    caption = "可选 · 下载 {0}（最多 {1} MB）" if optional else "下载 {0}（最多 {1} MB）"
                    display = "HuBERT / " + Path(name).name if "/" in name else name
                    self.bind_text(button.setText, Message(caption, display, size))
            for button in (self.uv_button, self.python_button, *self.weight_buttons.values()):
                button.setEnabled(can_check and not self._scanning and self._network is not None)
            self.bank_row.setEnabled(can_check and not self._scanning)
            for option in (*self.source_combos.values(), self.proxy_url):
                option.setEnabled(self._operation != "download")
        if self.launcher:
            self._component_controls(can_check)
            valid = self._lan_controls(idle, owned)
        else:
            self._diagnostic_controls(can_check)
            valid = True
        state = (owned, idle, self._operation, self._ready, self._host_present, self.lan_switch.isChecked(),
                 can_retry, conflict, missing, valid)
        if state == self._control_state:
            return
        self._control_state = state
        self.start_button.setEnabled(valid and idle and not owned and not self._ready and not self._host_present and not conflict)
        self.refresh_button.setEnabled(idle)
        self.retry_button.setVisible(can_retry)
        self.retry_button.setEnabled(idle and can_retry)
        self.native_button.setVisible(native)
        self.native_button.setEnabled(idle and native)
        self.stop_button.setEnabled(idle and owned)
        self.client_button.setEnabled(idle and self._ready and not self.launcher)
        self.start_button.setVisible(not self._ready and not owned and not self._host_present and not conflict)
        self.settings_link.setVisible(conflict)
        self.env_link.setVisible(missing or can_retry or (not self._ready and not owned and not conflict and not self._host_present))
        self.client_button.setVisible(self._ready and not self.launcher)
        self.stop_button.setVisible(owned)
        for name, button in (("start", self.start_button), ("stop", self.stop_button), ("client", self.client_button),
                             ("native", self.native_button), ("retry", self.retry_button)):
            if name in self.tray_actions:
                self.tray_actions[name].setEnabled(button.isEnabled())
        self.bind_text(self.start_button.setText, "正在启动…" if self._operation == "start" else "启动服务")
        self.bind_text(self.stop_button.setText, "正在停止…" if self._operation == "stop" else "停止服务")
        if not self.launcher:
            self.lan_switch.setEnabled(sys.platform == "win32" and idle and not owned)
            self.port_spin.setEnabled(idle and not owned)
        self.auto_client.setEnabled(idle and not owned)

    def start_server(self):
        if self._operation or self._quitting or self.controller.running or self._ready or self._host_present:
            return
        if self.launcher:
            previous = self._lan_config
            self._load_lan()
            if previous != self._lan_config or not self._lan_config:
                self._connection_changed()
                self._notify("操作未完成", "网络设置已更改，请核对后重试。")
                return
            if not self.start_button.isEnabled():
                return
        self._state_epoch += 1
        settings = self.settings
        self._auto_open = settings.open_client or settings.open_native
        self._service_labels(EndpointState("Starting", settings.port), True)
        self.status_title.setText("正在启动服务")
        self.status_badge.setText("●  启动中")
        self.status_badge.setStyleSheet("color: #efc070")
        self.status_detail.setText("正在准备运行环境，请稍候。")
        config = self._lan_config if self.launcher else None
        self._submit(lambda: self.controller.start(settings, listener=config), self._show_state, operation="start")
        self.log_source.setCurrentIndex(0)
        self.pause_button.setChecked(False)

    def stop_server(self):
        if self._operation or self._quitting or not self._owns_endpoint():
            return
        self._state_epoch += 1
        self._auto_open = False
        self._ready = False
        self._endpoint = None
        self._last_state = None
        self._audio_labels(AudioSnapshot())
        self.status_title.setText("正在停止服务")
        self.status_detail.setText("正在等待服务退出并释放资源。")
        self.status_badge.setText("●  停止中")
        self.status_badge.setStyleSheet("color: #efc070")
        self._submit(self.controller.stop, lambda _: self._request_refresh(), operation="stop")

    def retry_worker(self):
        state = self._endpoint
        if (self._operation or self._quitting or not state or not self.retry_button.isEnabled()
                or not self.controller.owns_host(state)):
            return
        self._state_epoch += 1
        self._submit(lambda: self.controller.retry_worker(state), self._show_state, operation="retry")

    def open_native(self):
        if self._operation or self._quitting or not self._ready or not self._host_present:
            return
        port = self.settings.port
        self._submit(lambda: self.controller.open_native(port), lambda _: None, operation="native")

    def open_client(self):
        if self.launcher or self._operation or self._quitting or not self._ready:
            return
        port = self.settings.port
        self._submit(lambda: self.controller.open_client(port), lambda _: None, operation="client")

    def _notify(self, title, message):
        InfoBar.error(title=self.translated(title), content=self.translated(message), orient=Qt.Orientation.Horizontal, isClosable=True,
                      position=InfoBarPosition.TOP, duration=7000, parent=self)

    def copy_url(self):
        QApplication.clipboard().setText(f"http://127.0.0.1:{self.settings.port}/")
        InfoBar.success(title=self.translated("地址已复制"), content=f"http://127.0.0.1:{self.settings.port}/",
                        position=InfoBarPosition.TOP, duration=2000, parent=self)

    def _owned_lan(self):
        state = self._endpoint
        if (self.launcher and not self._operation and not self._quitting and state and state.lan
                and state.instance and self.controller.owns_host(state)):
            return state

    def _copy_lan_url(self):
        state = self._owned_lan()
        if state:
            QApplication.clipboard().setText(state.lan.url)
            InfoBar.success(title=self.translated("地址已复制"), content=state.lan.url,
                            position=InfoBarPosition.TOP, duration=2000, parent=self)

    def _certificate_info(self):
        state = self._owned_lan()
        if state and state.lan.certificate_path and state.lan.certificate_sha256:
            self.show_certificate(state.lan)

    def _pairing(self, action):
        state = self._owned_lan()
        if not state:
            return
        if action != "pair":
            rotate = action == "rotate"
            button = self.rotate_pair if rotate else self.disconnect_pair
            title = "重新生成配对码？" if rotate else "断开配对？"
            if not self._confirm(title, "当前配对和旧配对码将失效。", button.text(), button):
                return
            current = self._owned_lan()
            if not current or state.instance != current.instance or state.lan != current.lan:
                return
        self._state_epoch += 1

        def done(code):
            self._request_refresh()
            if not self.controller.owns_host(state):
                return
            if action == "pair":
                data = QMimeData()
                data.setText(code)
                if sys.platform == "win32":
                    data.setData('application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"',
                                 bytes(4))
                QApplication.clipboard().setMimeData(data)
                message = "配对码已复制"
            else:
                message = "配对码已更新，请复制新码。" if action == "rotate" else "配对已断开"
            InfoBar.success(title=self.translated(message), content="",
                            position=InfoBarPosition.TOP, duration=2500, parent=self)

        self._submit(lambda: self.controller.lan_command(state, action), done, operation="pairing")

    def open_log_folder(self):
        folder = self.data_root / ".runtime" / ("launcher" if self.log_source.currentIndex() == 1 else "server-gui")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self._notify("无法打开日志目录", str(folder))
        except OSError as exc:
            self._notify("无法打开日志目录", str(exc))

    def _create_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_hint.setText("系统托盘不可用，关闭窗口时退出控制台。")
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Voice Changer Server")
        menu = SystemTrayMenu(parent=self)
        menu.setItemHeight(34)
        show_action = Action(self.windowIcon(), "", menu)
        self.bind_text(show_action.setText, "显示 Voice Changer Server")
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)
        menu.addSeparator()
        for name, text, handler, icon in (("start", "启动服务", self.start_server, FluentIcon.PLAY),
                                          ("stop", "停止服务", self.stop_server, FluentIcon.PAUSE),
                                          ("retry", "重试推理进程", self.retry_worker, FluentIcon.SYNC),
                                          ("native", "打开 C++ 客户端", self.open_native, FluentIcon.APPLICATION),
                                          ("client", "打开网页版", self.open_client, FluentIcon.GLOBE)):
            if self.launcher and name == "client":
                continue
            action = Action(icon, "", menu)
            self.bind_text(action.setText, text)
            action.triggered.connect(handler)
            menu.addAction(action)
            self.tray_actions[name] = action
        menu.addSeparator()
        exit_action = Action(FluentIcon.POWER_BUTTON, "", menu)
        self.bind_text(exit_action.setText, "退出控制台")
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
        if self.isMaximized():
            self.showMaximized()
        else:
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
            dialog = MessageBox(self.translated("退出 Voice Changer Server"),
                                self.translated("退出时将停止由此控制台启动的服务。确定退出？"), self)
            dialog.yesButton.setText(self.translated("停止服务并退出"))
            dialog.cancelButton.setText(self.translated("取消"))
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
        if (event.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and getattr(self, "refresh_timer", None) and self.launcher and not self._choosing):
            self._scan()
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and getattr(self, "tray", None):
            QTimer.singleShot(0, self._hide_minimized)

    def _hide_minimized(self):
        if self.isMinimized() and self.tray and self.tray.isVisible():
            self.hide()


def configure_fonts(app):
    if app.platformName() == "offscreen" and sys.platform == "win32":
        # Windows' offscreen Qt plugin does not discover system fonts by itself.
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "msyh.ttc", "msyhbd.ttc", "YuGothM.ttc", "YuGothB.ttc"):
            QFontDatabase.addApplicationFont(str(fonts / name))
    app.setFont(QFont("Microsoft YaHei UI", 10))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Voice Changer Server control panel")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--launcher", action="store_true", default=None, help="Manage installed engines with vcctl")
    parser.add_argument("--preview", type=Path, metavar="PNG", help="Render an offline preview without server or settings access")
    parser.add_argument("--self-test", action="store_true", help="Build and check the widgets without server or settings access")
    args = parser.parse_args(argv)
    offline = bool(args.preview or args.self_test)
    if offline:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    elif sys.platform == "win32":
        # Give the launcher its own taskbar group instead of sharing pythonw's icon.
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceChanger.Server")
    existing = QApplication.instance()
    app = existing or QApplication(sys.argv[:1])
    configure_fonts(app)
    app.setApplicationName("Voice Changer Server")
    app.setOrganizationName("Voice Changer")
    setTheme(Theme.LIGHT if offline else Theme.AUTO)
    setThemeColor("#00788a")
    window = ServerWindow(args.root, preview=offline, launcher=args.launcher)
    app.setWindowIcon(window.windowIcon())
    window.show()
    if offline:
        app.processEvents()
        assert window.windowTitle() == "Voice Changer Server"
        assert window.controller is None and window.tray is None and window.refresh_timer is None
        assert window.logs.document().maximumBlockCount() == 240
        window.resize(window.minimumSize())
        app.processEvents()
        assert window.client_button.isVisible() != window.launcher and window.dashboard.isVisible()
        window.links[1].click()
        app.processEvents()
        assert window.logs.isVisible()
        window.back_button.click()
        window.resize(1110, 785)
        app.processEvents()
        if args.preview:
            args.preview.parent.mkdir(parents=True, exist_ok=True)
            if not window.grab().save(str(args.preview)):
                raise RuntimeError(f"Could not save preview to {args.preview}")
            print(f"Preview saved: {args.preview}")
        print("Voice Changer Server UI self-test passed (offline).")
        window.close()
        # In offscreen mode there is no event loop to dispose of the bound widgets.
        # Destroy them before Python finalizes the Windows Qt plugins.
        from PyQt6 import sip
        sip.delete(window)
        if existing is None:
            sip.delete(app)
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
