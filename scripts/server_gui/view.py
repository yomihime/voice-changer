"""Server console views. All service and system access lives outside this module."""

from collections import deque
from functools import partial
from importlib import metadata
import sys
from math import exp, sin
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)
from qframelesswindow import FramelessMainWindow
from qfluentwidgets import (
    CheckBox, ComboBox, FluentIcon as Icon, LineEdit, MessageBoxBase, PrimaryPushButton, PushButton,
    PlainTextEdit, ScrollArea, SpinBox, SwitchButton, ToolButton,
    isDarkTheme,
)

from .i18n import LANGUAGES, Message, translate


SCROLL_STYLE = """
    QScrollBar { background: transparent; }
    QScrollBar:vertical { width: 9px; }
    QScrollBar:horizontal { height: 9px; }
    QScrollBar::handle { background: #8498a9; border-radius: 4px;
                   min-height: 24px; min-width: 24px; }
    QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
    QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""


def layout(parent=None, *, row=False, pad=0, gap=12):
    box = (QHBoxLayout if row else QVBoxLayout)(parent)
    box.setContentsMargins(*((pad,) * 4 if isinstance(pad, int) else pad))
    box.setSpacing(gap)
    return box


class UiLabel(QLabel):
    """Keep the source text when a timer or worker updates a label."""

    def __init__(self, source):
        super().__init__()
        self.language = 0
        self.setText(source)

    def setText(self, source):
        self.source = source
        super().setText(translate(source, self.language))

    def localize(self, language):
        self.language = language
        self.setText(self.source)


def label(text, role="body", *, wrap=False):
    item = UiLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(role)
    item.setWordWrap(wrap)
    return item


def panel(name="panel"):
    frame = QFrame()
    frame.setObjectName(name)
    return frame


def button(text, role, icon, color):
    item = QPushButton(text)
    item.setObjectName(role)
    item.setIcon(icon.icon(color=QColor(color)))
    item.setIconSize(QSize(16, 16))
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    return item


def brand_label(window, size):
    item = QLabel()
    item.setPixmap(window.windowIcon().pixmap(QSize(size, size), window.devicePixelRatioF()))
    return item


class SignalPanel(QWidget):
    """Cache a decorative waveform independently of the live graphs."""

    _art = None

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        if self._art is None or self._art.deviceIndependentSize() != self.size() or self._art.devicePixelRatio() != ratio:
            self._art = QPixmap(self.size() * ratio)
            self._art.setDevicePixelRatio(ratio)
            self._art.fill(Qt.GlobalColor.transparent)
            self._draw()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._art)

    def _draw(self):
        w, h = self.width(), self.height()
        p = QPainter(self._art)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), 18, 18)
        p.setClipPath(clip)
        bg = QLinearGradient(0, h, w, 0)
        for x, c in [(0, "#10253d"), (.48, "#103857"), (1, "#086386")]:
            bg.setColorAt(x, QColor(c))
        p.fillRect(self.rect(), bg)
        span = max(0, min(w * .51, w - 410))
        p.setPen(QPen(QColor(184, 234, 255, 36), 1.6))
        for x in range(w - int(span * .75), w, 17):
            for y in range(14, h, 17):
                p.drawPoint(x, y)
        ink = QLinearGradient(w - span, 0, w, 0)
        for x, c in [(0, "#00ff6187"), (.29, "#caff7698"), (.46, "#c7ffb9cb"),
                     (.64, "#dd78f5ff"), (1, "#995ae3ff")]:
            ink.setColorAt(x, QColor(c))
        p.setPen(QPen(ink, .95))
        for i in range(25):
            path = QPainterPath()
            phase = i / 24
            for j in range(181):
                t = j / 180
                a = exp(-((t - .69) * 3.3) ** 2)
                y = .5 + a * (.34 * sin(t * 11 - phase * 3.8) + .075 * sin(19 * t + phase))
                y += (phase - .5) * (.21 + .16 * sin(t * 8))
                (path.lineTo if j else path.moveTo)(w + span * (t - 1), h * y)
            p.drawPath(path)
        p.end()


class Trend(QWidget):
    def __init__(self, color):
        super().__init__()
        self.color = QColor(color)
        self.points = deque(maxlen=30)
        self.setFixedHeight(62)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width() - 6, self.height() - 6
        p.setPen(QPen(QColor(130, 152, 178, 48), 1, Qt.PenStyle.DashLine))
        for y in (3, 3 + h // 2, 3 + h):
            p.drawLine(3, y, w + 3, y)
        if not self.points:
            return
        curve = QPainterPath()
        for i, value in enumerate(self.points):
            point = QPointF(3 + w * (1 - (len(self.points) - i - 1) / 29), 3 + h * (1 - value / 100))
            (curve.lineTo if i else curve.moveTo)(point)
        p.setPen(QPen(self.color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(curve)
        p.setBrush(self.color)
        p.drawEllipse(point, 2, 2)
        curve.lineTo(w + 3, h + 3)
        curve.lineTo(curve.elementAt(0).x, h + 3)
        fill = QLinearGradient(0, 0, 0, h + 3)
        tint = QColor(self.color)
        tint.setAlpha(88)
        fill.setColorAt(0, tint)
        tint.setAlpha(5)
        fill.setColorAt(1, tint)
        p.fillPath(curve, fill)


class Metric(QFrame):
    def __init__(self, name, color):
        super().__init__()
        self.setObjectName("panel")
        box = layout(self, pad=(15, 13, 15, 10), gap=3)
        self.number = label("—", "number")
        self.subtitle = label("等待读数", "small")
        self.graph = Trend(color)
        box.addWidget(label(name, "metric"))
        box.addWidget(self.number)
        box.addWidget(self.subtitle)
        box.addWidget(self.graph)

    def sample(self, value, note):
        self.number.setText(f"{value:.0f}%" if value is not None else "—")
        self.subtitle.setText(note if value is not None else "暂无读数")
        if value is None:
            self.graph.points.clear()
        else:
            self.graph.points.append(value)
        self.graph.update()


def license_documents(root, language=0):
    """Translate the selector and fallback messages, keeping license bodies intact."""
    def tr(text):
        return translate(text, language)

    for title, file in (
        ("项目许可   ·   MIT", "LICENSE"),
        ("项目附加声明", "LICENSE-NOTICE"),
        ("RVC   ·   MIT", "third_party/rvc/LICENSE"),
    ):
        try:
            text = (root / file).read_text(encoding="utf-8-sig")
        except OSError:
            text = tr(Message("未找到随附文件 {0}，请检查安装目录。", file))
        yield tr(title), text

    for package, license_id in (
        ("PyQt6", "GPLv3"), ("PyQt6-Qt6", "LGPLv3"), ("PyQt6-Fluent-Widgets", "GPLv3"),
        ("PyQt6-Frameless-Window", "GPLv3"), ("PyQt6-sip", ""), ("psutil", "BSD-3-Clause"),
        ("darkdetect", ""), ("pywin32", ""),
    ):
        try:
            dist = metadata.distribution(package)
            title = f"{package}  {dist.version}" + (f"   ·   {license_id}" if license_id else "")
            documents = []
            paths = ("LICENSE", "licenses/LICENSE")
            if package == "pywin32":
                paths = tuple(str(f).replace("\\", "/").split(".dist-info/", 1)[1]
                              for f in dist.files or () if ".dist-info/" in str(f).replace("\\", "/")
                              and f.name.lower().startswith("license"))
            for path in paths:
                source = dist.read_text(path)
                if source:
                    documents.append(f"{path}\n\n{source}" if len(paths) > 2 else source)
            yield title, "\n\n".join(documents) or tr("安装包中未找到许可文本，请查看对应组件的分发文件。")
        except (metadata.PackageNotFoundError, OSError, UnicodeError):
            yield package, tr("无法读取已安装包的许可信息。")


class AboutDialog(MessageBoxBase):
    def __init__(self, parent):
        super().__init__(parent)
        tr = parent.translated
        self.setWindowTitle(tr("关于与许可证"))
        self.widget.setFixedSize(670, 590)
        self.hideCancelButton()
        self.yesButton.setText(tr("确定"))
        self.yesButton.setFixedWidth(120)
        heading = layout(row=True)
        heading.addWidget(label(tr("关于与许可证"), "section"), 1)
        close = ToolButton(Icon.CLOSE)
        close.setAccessibleName(tr("关闭信息窗口"))
        close.setFixedSize(34, 34)
        close.clicked.connect(self.reject)
        heading.addWidget(close)
        self.viewLayout.addLayout(heading)
        banner = panel("infoBanner")
        banner.setStyleSheet("#infoBanner {background: #10253d; border-radius: 12px;}")
        row = layout(banner, row=True, pad=(16, 12, 16, 12), gap=12)
        row.addWidget(brand_label(parent, 60))
        summary = layout(gap=6)
        row.addLayout(summary, 1)
        name = label("Voice Changer Server   ·   Python GUI", "section")
        name.setStyleSheet("color: #67e8f2;")
        summary.addWidget(name)
        mode = tr("轻量版") if parent.launcher else (
            tr("便携版") if (parent.root / ".runtime/portable/python.exe").is_file() else tr("源码版"))
        detail = label(f"{mode}   ·   Python {sys.version.split()[0]}   ·   Host API v1   ·   {parent.mode_value.text()}")
        detail.setStyleSheet("color: white;")
        detail.setMinimumHeight(24)
        summary.addWidget(detail)
        self.viewLayout.addWidget(banner)
        state = parent._endpoint
        engine = {"rvc-hybrid": "Hybrid", "rvc-official": "RVC Official", "vcc": "VCC"}.get(
            state.engine if state else "", "—")
        if state and state.engine and state.engine_version:
            if state.engine == "vcc":
                engine = {"3": "VCC v3", "1": "VCC Legacy"}.get(state.engine_version.partition(".")[0], "VCC")
            engine += " " + state.engine_version
        server = state.server_version if state and state.server_version else "—"
        network = ("LAN" if state.lan else "local") if state and state.instance else "offline"
        device = next((token for token in ("CUDA", "NPU", "GPU", "CPU", "ROCM")
                       if state and token in state.device.upper()), "—")
        self.diagnostics = (f"Voice Changer Server / Python GUI\nPython {sys.version.split()[0]}"
                            f"\nHost API v1 / {network}\nServer: {server}\nEngine: {engine}\nDevice: {device}")
        connection = {"local": tr("本机连接"), "offline": tr("未连接"), "LAN": "LAN HTTPS"}[network]
        self.viewLayout.addWidget(label(f"Server  {server}    ·    {engine}    ·    {device}    ·    {connection}"))
        credit = layout(row=True, gap=6)
        credit.addWidget(label("如月怜 (yomihime)   ·   Based on VCClient by w-okada", "muted"), 1)
        self.releases = PushButton(tr("版本发布页"))
        self.releases.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://github.com/yomihime/voice-changer/releases")))
        credit.addWidget(self.releases)
        self.viewLayout.addLayout(credit)
        links = layout(row=True, gap=6)
        self.viewLayout.addLayout(links)
        root = "https://github.com/yomihime/voice-changer"
        suffix = (".zh-CN", "", ".en")[parent.language]
        for caption, url in (("GitHub", root), ("Client", root+"-client"), ("Hybrid", root+"-hybrid"),
                             (tr("使用指南"), root+f"/blob/master/docs/README{suffix}.md"),
                             (tr("反馈问题"), root+"/issues")):
            link = PushButton(caption)
            link.clicked.connect(lambda checked=False, target=url: QDesktopServices.openUrl(QUrl(target)))
            links.addWidget(link)
        self.copy_info = PushButton(Icon.COPY, tr("复制诊断信息"))
        self.copy_info.clicked.connect(self._copy_info)
        links.addWidget(self.copy_info)
        entries = list(license_documents(parent.root, parent.language))
        self.selector = ComboBox()
        self.selector.setAccessibleName(tr("选择组件许可证"))
        self.selector.addItems([name for name, _ in entries])
        self.viewLayout.addWidget(self.selector)
        self.document = PlainTextEdit()
        self.document.setAccessibleName(tr("许可证正文"))
        self.document.setReadOnly(True)
        colors = "background: #192836; color: #dce8f1;" if isDarkTheme() else "background: #f2f7fc; color: #142e47;"
        self.document.setStyleSheet("QPlainTextEdit {" + colors + " border-radius: 12px; padding: 12px; }" + SCROLL_STYLE)
        self.viewLayout.addWidget(self.document, 1)
        self.selector.currentIndexChanged.connect(lambda i: self.document.setPlainText(entries[i][1]))
        self.document.setPlainText(entries[0][1])
        self.viewLayout.addWidget(label(tr("模型和权重遵循各自的许可条款。"), "muted"))

    def _copy_info(self):
        QApplication.clipboard().setText(self.diagnostics)
        self.copy_info.setText(self.parent().translated("已复制"))


class ServerWindowView(FramelessMainWindow):
    def translated(self, text):
        return translate(text, self.language)

    def bind_text(self, setter, source):
        """Keep one binding per property, even for changing action captions."""
        self._bindings[setter] = source
        setter(self.translated(source))

    def _caption(self, widget):
        self.bind_text(widget.setText, widget.text())
        return widget

    def _choices(self, combo, choices):
        combo.addItems(choices)
        for index, source in enumerate(choices):
            self.bind_text(partial(combo.setItemText, index), source)

    def apply_language(self, language):
        self.language = language
        for item in self.findChildren(UiLabel):
            item.localize(language)
        for setter, source in self._bindings.items():
            setter(self.translated(source))

    def updateFrameless(self):
        # Preview and headless tests have no actual HWND for the DWM calls.
        if QApplication.platformName() == "offscreen":
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.winId()
            return
        super().updateFrameless()

    def _window_controls(self):
        bar = self.titleBar
        for control, text in ((bar.minBtn, "最小化窗口"), (bar.maxBtn, "最大化或还原窗口"),
                              (bar.closeBtn, "关闭窗口")):
            self.bind_text(control.setAccessibleName, text)
            self.bind_text(control.setToolTip, text)
        bar.raise_()

    def __init__(self, *, launcher=False, download_settings=False):
        super().__init__()
        self.launcher = launcher
        self.download_settings = launcher or download_settings
        self.env_title = "离线组件" if launcher else "环境检查"
        self.language = 0
        self._bindings = {}
        self.setWindowTitle("Voice Changer Server")
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("voice-changer.png"))))
        self.setMinimumSize(870, 620)
        self.resize(1110, 785)
        root = panel("shell")
        self.setCentralWidget(root)
        body = layout(root, row=True, gap=0)
        side = panel("side")
        side.setFixedWidth(192)
        body.addWidget(side)
        self.stackedWidget = QStackedWidget()
        # The transparent drag region spans both backgrounds. Keep page controls and
        # scroll bars below it, with the dark sidebar continuing to the top edge.
        self.stackedWidget.setContentsMargins(0, self.titleBar.height(), 0, 0)
        body.addWidget(self.stackedWidget, 1)
        nav = layout(side, pad=(15, 32, 15, 22), gap=6)
        logo = layout(gap=1)
        center = Qt.AlignmentFlag.AlignHCenter
        logo.addWidget(brand_label(self, 84), 0, center)
        logo.addSpacing(5)
        logo.addWidget(label("Voice Changer", "brand"), 0, center)
        logo.addWidget(label("S E R V E R", "tag"), 0, center)
        nav.addLayout(logo)
        nav.addSpacing(17)
        self.pages = []
        self.links = []
        for index, (name, icon, build) in enumerate((
            ("控制台", Icon.TILES, self._dashboard),
            ("运行日志", Icon.COMMAND_PROMPT, self._logs),
            (self.env_title, Icon.APPLICATION if launcher else Icon.SPEED_HIGH,
             self._components if launcher else self._environment),
            ("启动设置", Icon.SETTING, self._settings),
        )):
            link = button("", "nav", icon, "#b3cdd7")
            self.bind_text(link.setText, Message("  {0}", Message(name)))
            link.setCheckable(True)
            link.setAutoExclusive(True)
            link.clicked.connect(lambda _, i=index: self.stackedWidget.setCurrentIndex(i))
            nav.addWidget(link)
            self.links.append(link)
            page = ScrollArea()
            page.setWidgetResizable(True)
            page.setFrameShape(QFrame.Shape.NoFrame)
            content = panel("canvas")
            page.setWidget(content)
            self.stackedWidget.addWidget(page)
            self.pages.append(page)
            column = layout(content, pad=(28, 5, 28, 22), gap=15)
            header = layout(row=True)
            header.addWidget(label(name, "title"))
            header.addStretch()
            column.addLayout(header)
            build(column, header)
        self.dashboard, self.log_page, self.env_page, self.settings_page = self.pages
        self.back_button, _, _, self.settings_button = self.links
        self.back_button.setChecked(True)
        self.stackedWidget.currentChanged.connect(lambda i: self.links[i].setChecked(True))
        nav.addStretch()
        self.mode_value = label("仅本机", "tag")
        self.address_value = label("", "address")
        self.copy_url_button = self._caption(button("", "copy", Icon.COPY, "#b3cdd7"))
        self.bind_text(self.copy_url_button.setToolTip, "复制本机服务地址")
        self.bind_text(self.copy_url_button.setAccessibleName, "复制本机服务地址")
        address = layout(row=True, gap=0)
        address.addWidget(self.address_value, 1)
        address.addWidget(self.copy_url_button)
        nav.addWidget(self.mode_value)
        nav.addLayout(address)
        nav.addSpacing(12)
        self.tray_hint = label("关闭窗口后驻留系统托盘", "sideHint", wrap=True)
        nav.addWidget(self.tray_hint)
        self._window_controls()
        self.apply_theme()

    def _dashboard(self, column, header):
        if self.launcher:
            self.lan_link = self._caption(PushButton(Icon.WIFI, "局域网配对"))
            self.lan_link.clicked.connect(self._show_lan)
            header.addWidget(self.lan_link)
        self.refresh_button = self._caption(PushButton(Icon.SYNC, "刷新状态"))
        header.addWidget(self.refresh_button)
        hero = SignalPanel()
        box = layout(hero, pad=(26, 19, 24, 22), gap=6)
        meta = layout(row=True, gap=14)
        self.status_badge = label("●  正在检测", "badge")
        self.owner_value = label("", "owner")
        meta.addWidget(self.status_badge)
        meta.addWidget(self.owner_value)
        meta.addStretch()
        box.addLayout(meta)
        self.status_title = label("正在连接", "heroTitle")
        self.status_detail = label("正在检查本机服务状态。", "detail", wrap=True)
        self.status_detail.setMaximumWidth(405)
        box.addWidget(self.status_title)
        box.addWidget(self.status_detail)
        box.addSpacing(11)
        actions = layout(row=True, gap=10)
        self.start_button = self._caption(button("启动服务", "cta", Icon.PLAY_SOLID, "#092c42"))
        self.native_button = self._caption(button("打开 C++ 客户端", "cta", Icon.APPLICATION, "#092c42"))
        self.client_button = self._caption(button("网页版", "ghost", Icon.GLOBE, "#ffffff"))
        self.stop_button = self._caption(button("停止服务", "ghost", Icon.POWER_BUTTON, "#ffffff"))
        self.retry_button = self._caption(button("重启推理进程", "cta", Icon.SYNC, "#092c42"))
        self.retry_button.hide()
        self.settings_link = self._caption(button("更换端口", "cta", Icon.SETTING, "#092c42"))
        self.settings_link.clicked.connect(lambda: self.stackedWidget.setCurrentWidget(self.settings_page))
        self.env_link = self._caption(button(self.env_title, "ghost", Icon.APPLICATION if self.launcher else Icon.SPEED_HIGH,
                                             "#ffffff"))
        self.env_link.clicked.connect(lambda: self.stackedWidget.setCurrentWidget(self.env_page))
        self.settings_link.hide()
        self.env_link.hide()
        for item in (self.start_button, self.native_button, self.retry_button,
                     self.client_button, self.settings_link, self.env_link, self.stop_button):
            actions.addWidget(item)
        actions.addStretch()
        box.addLayout(actions)
        column.addWidget(hero)
        pipeline = panel()
        row = layout(pipeline, row=True, pad=(20, 16, 20, 16), gap=10)
        self.host_value, self.worker_value, self.model_value, self.device_value = (
            label("检测中", "metric", wrap=True) for _ in range(4)
        )
        for i, (name, value) in enumerate(zip(("Host 服务", "Worker 推理", "当前模型", "推理设备"),
                                             (self.host_value, self.worker_value, self.model_value, self.device_value))):
            if i:
                row.addWidget(panel("divider"))
                row.addSpacing(4)
            group = layout(gap=6)
            group.addWidget(label(name, "muted"))
            group.addWidget(value)
            row.addLayout(group, (11, 13, 10, 7)[i])
        column.addWidget(pipeline)
        section = layout(row=True)
        section.addWidget(label("系统资源", "section"))
        self.sensor_note = label("整机占用  ·  每 2 秒采样", "muted", wrap=True)
        self.sensor_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        section.addWidget(self.sensor_note, 1)
        column.addLayout(section)
        row = layout(row=True)
        self.metrics = []
        for title, color in (("CPU", "#218fda"), ("内存", "#00a7aa"), ("GPU", "#ec527f"), ("显存", "#e98e23")):
            metric = Metric(title, color)
            self.metrics.append(metric)
            row.addWidget(metric, 1)
        column.addLayout(row)
        section = layout(row=True)
        section.addWidget(label("推理统计", "section"))
        section.addStretch()
        section.addWidget(label("Worker 上报  ·  不含设备与缓冲延迟", "muted", wrap=True))
        self.audio_button = self._caption(PushButton(Icon.CHEVRON_RIGHT, "音频详情"))
        self.audio_button.setCheckable(True)
        section.addWidget(self.audio_button)
        column.addLayout(section)
        stats = panel()
        row = layout(stats, row=True, pad=(18, 12, 18, 12))
        self.stats = []
        for name in ("平均耗时", "P95 耗时", "失败次数", "已分配显存"):
            group = layout(gap=3)
            group.addWidget(label(name, "muted"))
            value = label("—", "stat")
            group.addWidget(value)
            row.addLayout(group, 1)
            self.stats.append(value)
        column.addWidget(stats)
        self.audio_panel = panel()
        self.audio_panel.hide()
        self.audio_button.toggled.connect(self.audio_panel.setVisible)
        self.audio_button.toggled.connect(
            lambda expanded: self.audio_button.setIcon(Icon.CHEVRON_DOWN_MED if expanded else Icon.CHEVRON_RIGHT)
        )
        details = layout(self.audio_panel, pad=(18, 12, 18, 12))
        self.audio_summary = label("音频统计暂不可用", "metric", wrap=True)
        details.addWidget(self.audio_summary)
        self.audio_values = {}
        for fields in (
            (("server_processing_ms", "服务端处理"), ("audio_roundtrip_ms", "音频往返"),
             ("server_rtf", "服务端 RTF"), ("link_rtf", "链路 RTF")),
            (("host_queue_ms", "Host 排队"), ("worker_queue_ms", "Worker 排队"),
             ("playback_queue_ms", "主输出缓冲"), ("monitor_queue_ms", "监听缓冲")),
        ):
            row = layout(row=True)
            for key, name in fields:
                group = layout(gap=3)
                group.addWidget(label(name, "muted", wrap=True))
                self.audio_values[key] = label("—", "stat", wrap=True)
                group.addWidget(self.audio_values[key])
                row.addLayout(group, 1)
            details.addLayout(row)
        details.addWidget(label("往返不含设备与播放缓冲延迟  ·  — 表示暂无读数", "muted", wrap=True))
        column.addWidget(self.audio_panel)
        footer = panel()
        last = layout(footer, row=True, pad=(17, 9, 12, 9))
        last.addWidget(label("日志摘录", "metric"))
        self.latest = label("暂无日志", "muted")
        self.latest.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        last.addWidget(self.latest, 1)
        link = self._caption(PushButton(Icon.CHEVRON_RIGHT, "查看日志"))
        link.clicked.connect(lambda: self.stackedWidget.setCurrentWidget(self.log_page))
        last.addWidget(link)
        column.addWidget(footer)
        column.addStretch()

    def _logs(self, column, header):
        self.log_folder_button = self._caption(PushButton(Icon.FOLDER, "打开日志目录"))
        header.addWidget(self.log_folder_button)
        tools = layout(row=True)
        self.log_source = ComboBox()
        self._choices(self.log_source, ["全部日志", "Host / Worker", "启动输出", "错误输出"])
        self.log_source.setMinimumWidth(136)
        self.pause_button = self._caption(PushButton(Icon.PAUSE, "暂停更新"))
        self.pause_button.setCheckable(True)
        self.log_note = label("最近 240 行", "muted")
        tools.addWidget(self.log_source)
        tools.addWidget(self.log_note)
        self.find_log = LineEdit()
        self.bind_text(self.find_log.setPlaceholderText, "搜索日志")
        self.find_log.setClearButtonEnabled(True)
        self.find_log.returnPressed.connect(self._find_next)
        self.find_log.setMinimumWidth(95)
        tools.addWidget(self.find_log, 1)
        self.next_match = self._caption(PushButton(Icon.SEARCH, "查找"))
        self.next_match.clicked.connect(self._find_next)
        tools.addWidget(self.next_match)
        tools.addWidget(self.pause_button)
        column.addLayout(tools)
        self.logs = self._terminal()
        self.bind_text(self.logs.setPlaceholderText, "服务启动后，运行日志将显示在这里。")
        column.addWidget(self.logs, 1)

    def _find_next(self):
        text = self.find_log.text()
        if not text:
            self.find_log.setFocus()
            return
        self.pause_button.setChecked(True)
        if not self.logs.find(text):
            cursor = self.logs.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            self.logs.setTextCursor(cursor)
            if not self.logs.find(text):
                self.log_note.setText("未找到匹配")
                return
        self.log_note.setText("已暂停更新")

    def _terminal(self):
        output = PlainTextEdit()
        output.setObjectName("terminal")
        output.setReadOnly(True)
        output.setMaximumBlockCount(240)
        output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        output.setMinimumHeight(115)
        return output

    def _components(self, column, header):
        self.storage_button = self._caption(PushButton("存储管理"))
        header.addWidget(self.storage_button)
        self.scan_button = self._caption(PushButton(Icon.SYNC, "重新扫描"))
        header.addWidget(self.scan_button)
        active = panel()
        group = layout(active, pad=18)
        row = layout(row=True)
        self.active_engine = label("当前引擎", "section")
        row.addWidget(self.active_engine)
        self.active_version = label("检测中", "metric", wrap=True)
        row.addWidget(self.active_version, 1)
        self.rollback_button = self._caption(PushButton(Icon.HISTORY, "回退版本…"))
        row.addWidget(self.rollback_button)
        group.addLayout(row)
        row = layout(row=True)
        self.engine_combo = ComboBox()
        self.bind_text(self.engine_combo.setAccessibleName, "已安装的引擎")
        self.select_engine_button = self._caption(PushButton("切换引擎"))
        row.addWidget(self.engine_combo, 1)
        row.addWidget(self.select_engine_button)
        group.addLayout(row)
        self.profile_row = QWidget()
        row = layout(self.profile_row, row=True)
        row.addWidget(label("推理配置", "muted"))
        self.profile_combo = ComboBox()
        self.bind_text(self.profile_combo.setAccessibleName, "推理配置")
        self.profile_button = self._caption(PushButton("应用配置"))
        row.addWidget(self.profile_combo, 1)
        row.addWidget(self.profile_button)
        group.addWidget(self.profile_row)
        self.profile_note = label("", "muted", wrap=True)
        group.addWidget(self.profile_note)
        self.profile_row.hide()
        self.profile_note.hide()
        self.permission_row = QWidget()
        row = layout(self.permission_row, row=True)
        row.addWidget(label("允许客户端使用", "muted"))
        self.runtime_checks = {}
        for key, name in (("torch", "PyTorch"), ("ort", "ONNX Runtime"), ("ov", "OpenVINO")):
            self.runtime_checks[key] = CheckBox(name)
            row.addWidget(self.runtime_checks[key])
        self.permission_row.hide()
        group.addWidget(self.permission_row)
        self.pitch_batch_row = QWidget()
        row = layout(self.pitch_batch_row, row=True)
        self.pitch_batch_check = self._caption(CheckBox("音高微批处理"))
        row.addWidget(self.pitch_batch_check)
        row.addWidget(label("合并多路音高估计，额外占用显存。需全程 PyTorch CUDA 和 CUDA Graph。", "muted", wrap=True), 1)
        self.pitch_batch_row.hide()
        group.addWidget(self.pitch_batch_row)
        row = layout(row=True)
        self.runtime_label = label("当前运行环境", "muted")
        row.addWidget(self.runtime_label)
        self.active_runtime = LineEdit()
        self.active_runtime.setReadOnly(True)
        self.bind_text(self.active_runtime.setAccessibleName, "当前运行环境")
        self.bind_text(self.active_runtime.setPlaceholderText, "完整包内置")
        row.addWidget(self.active_runtime, 1)
        group.addLayout(row)
        self.runtime_label.hide()
        self.active_runtime.hide()
        self.tool_sources = label("", "muted", wrap=True)
        self.tool_sources.hide()
        group.addWidget(self.tool_sources)
        group.addWidget(label("插件不含模型和预训练权重。仅启动 Host 时无需安装插件。", "muted", wrap=True))
        row = layout(row=True)
        row.addWidget(label("数据目录", "muted"))
        self.data_path = LineEdit()
        self.data_path.setReadOnly(True)
        self.bind_text(self.data_path.setAccessibleName, "数据目录")
        row.addWidget(self.data_path, 1)
        group.addLayout(row)
        self.resource_note = label("", "muted", wrap=True)
        group.addWidget(self.resource_note)
        column.addWidget(active)

        box = panel()
        group = layout(box, pad=18)
        row = layout(row=True)
        row.addWidget(label("本地插件包", "section"))
        row.addStretch()
        self.zip_button = self._caption(PushButton(Icon.FOLDER, "选择 ZIP…"))
        self.folder_button = self._caption(PushButton(Icon.FOLDER, "选择目录…"))
        row.addWidget(self.zip_button)
        row.addWidget(self.folder_button)
        group.addLayout(row)
        self.package_combo = ComboBox()
        self.bind_text(self.package_combo.setAccessibleName, "本地插件包")
        self.package_combo.setMaxVisibleItems(8)
        group.addWidget(self.package_combo)
        self.package_path = LineEdit()
        self.package_path.setReadOnly(True)
        self.bind_text(self.package_path.setAccessibleName, "插件包路径")
        group.addWidget(self.package_path)
        self.package_note = label("", "muted", wrap=True)
        group.addWidget(self.package_note)
        self.runtime_path = LineEdit()
        self.runtime_path.setReadOnly(True)
        self.bind_text(self.runtime_path.setAccessibleName, "运行环境包路径")
        self.runtime_path.hide()
        group.addWidget(self.runtime_path)
        row = layout(row=True)
        self.install_button = self._caption(PrimaryPushButton(Icon.DOWNLOAD, "安装插件…"))
        row.addWidget(self.install_button)
        self.recipe_button = self._caption(PushButton("预览依赖…"))
        self.cancel_recipe = self._caption(PushButton("取消下载"))
        self.recipe_button.hide()
        self.cancel_recipe.hide()
        row.addWidget(self.recipe_button)
        row.addWidget(self.cancel_recipe)
        self.check_hint = label("", "muted", wrap=True)
        row.addWidget(self.check_hint, 1)
        group.addLayout(row)
        column.addWidget(box)
        self.check_note = label("检测中", "muted", wrap=True)
        column.addWidget(self.check_note)
        self.outcome = label("", "metric", wrap=True)
        self.outcome.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.outcome.hide()
        column.addWidget(self.outcome)
        row = layout(row=True)
        self.import_button = self._caption(PushButton("导入迁移包…"))
        self.export_button = self._caption(PushButton("导出当前引擎…"))
        row.addWidget(self.import_button)
        row.addWidget(self.export_button)
        row.addStretch()
        column.addLayout(row)
        column.addStretch()

    def _environment(self, column, header):
        self.scan_button = self._caption(PushButton(Icon.SYNC, "重新扫描"))
        header.addWidget(self.scan_button)
        self.check_note = label("正在读取本机环境…", "muted", wrap=True)
        column.addWidget(self.check_note)
        box = panel()
        self.checks = layout(box, pad=(19, 14, 19, 14), gap=13)
        column.addWidget(box)
        column.addWidget(label("推理验证与修复", "section"))
        self.check_hint = label("", "muted", wrap=True)
        column.addWidget(self.check_hint)
        actions = layout(row=True)
        self.verify_button = self._caption(PrimaryPushButton(Icon.PLAY, "验证 CUDA 和 ONNX"))
        self.repair_button = self._caption(PushButton(Icon.SYNC, "修复依赖…"))
        actions.addWidget(self.verify_button)
        actions.addWidget(self.repair_button)
        actions.addStretch()
        column.addLayout(actions)
        self.outcome = label("", "metric", wrap=True)
        self.outcome.hide()
        column.addWidget(self.outcome)
        self.report = self._terminal()
        self.bind_text(self.report.setPlaceholderText, "验证结果将显示在这里。检查使用合成数据，不读取用户模型或音频。")
        column.addWidget(self.report, 1)

    def show_checks(self, results):
        while self.checks.count():
            self.checks.takeAt(0).widget().deleteLater()
        for name, ok, detail in results:
            row = QWidget()
            group = layout(row, row=True)
            status = label("●  正常" if ok else "●  注意", "good" if ok else "warn")
            status.setFixedWidth(80)
            group.addWidget(status)
            title = label(name, "metric")
            title.setFixedWidth(154)
            group.addWidget(title)
            group.addWidget(label(detail, "muted", wrap=True), 1)
            self.checks.addWidget(row)
            for item in row.findChildren(UiLabel):
                item.localize(self.language)
        count = sum(not ok for _, ok, _ in results)
        self.check_note.setText(Message("本机扫描完成  ·  {0} 项检查，{1} 项需要留意。可选项不影响其他引擎。", len(results), count))

    def _show_lan(self):
        self.stackedWidget.setCurrentWidget(self.settings_page)
        self.settings_page.verticalScrollBar().setValue(0)

    def _switch(self, name):
        switch = SwitchButton()
        self.bind_text(switch.setOnText, "开启")
        self.bind_text(switch.setOffText, "关闭")
        self.bind_text(switch.indicator.setAccessibleName, name)
        switch.indicator.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return switch

    def _lan_settings(self, group):
        row = layout(row=True)
        row.addWidget(label("私网 IPv4 地址", "metric"), 1)
        self.lan_ip = ComboBox()
        self.lan_ip.setMinimumWidth(166)
        self.bind_text(self.lan_ip.setAccessibleName, "私网 IPv4 地址")
        self.refresh_lan = ToolButton(Icon.SYNC)
        self.bind_text(self.refresh_lan.setAccessibleName, "刷新地址和设置")
        self.bind_text(self.refresh_lan.setToolTip, "刷新地址和设置")
        row.addWidget(self.lan_ip)
        row.addWidget(self.refresh_lan)
        group.addLayout(row)
        row = layout(row=True)
        text = layout(gap=5)
        text.addWidget(label("远程控制 Server Device", "metric"))
        self.device_hint = label("", "muted", wrap=True)
        text.addWidget(self.device_hint)
        row.addLayout(text, 1)
        self.lan_device = self._switch("远程控制 Server Device")
        self.lan_device.setMinimumWidth(166)
        row.addWidget(self.lan_device)
        group.addLayout(row)
        self.lan_hint = label("", "muted", wrap=True)
        row = layout(row=True)
        row.addWidget(self.lan_hint, 1)
        self.reset_lan = self._caption(PushButton("恢复为仅本机"))
        self.reset_lan.hide()
        row.addWidget(self.reset_lan)
        group.addLayout(row)
        self.pair_panel = QWidget()
        box = layout(self.pair_panel)
        row = layout(row=True)
        self.lan_url = label("", "lanUrl")
        self.copy_lan_url = ToolButton(Icon.COPY)
        self.bind_text(self.copy_lan_url.setToolTip, "复制地址")
        self.bind_text(self.copy_lan_url.setAccessibleName, "复制地址")
        self.certificate = self._caption(PushButton(Icon.CERTIFICATE, "验证证书"))
        row.addWidget(self.lan_url)
        row.addWidget(self.copy_lan_url)
        row.addStretch()
        row.addWidget(self.certificate)
        box.addLayout(row)
        row = layout(row=True)
        self.copy_pair = self._caption(PrimaryPushButton(Icon.COPY, "复制配对码"))
        self.rotate_pair = self._caption(PushButton(Icon.SYNC, "重新生成"))
        self.disconnect_pair = self._caption(PushButton(Icon.CLOSE, "断开配对"))
        for action in (self.copy_pair, self.rotate_pair, self.disconnect_pair):
            row.addWidget(action)
        row.addStretch()
        box.addLayout(row)
        group.addWidget(self.pair_panel)
        self.pair_panel.hide()

    def _settings(self, column, header):
        header.addWidget(label("更改自动保存", "muted"))
        self.about_button = ToolButton(Icon.INFO)
        self.about_button.setFixedSize(36, 36)
        self.about_button.setIconSize(QSize(19, 19))
        self.bind_text(self.about_button.setAccessibleName, "关于与许可证")
        self.bind_text(self.about_button.setToolTip, "关于与许可证")
        self.about_button.clicked.connect(self._about)
        header.addWidget(self.about_button)
        self.port_spin = SpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setKeyboardTracking(False)
        access = ("局域网 HTTPS", "仅在可信网络开启。其他设备需验证证书并使用配对码。") if self.launcher else (
            "局域网兼容模式", "允许其他设备访问，仅在可信网络使用。此模式不支持 C++ 客户端。")
        self.lan_switch = self._switch(access[0])
        self.auto_client = ComboBox()
        self._choices(self.auto_client, ["不自动打开", "网页版", "C++ 客户端"])
        if self.launcher:
            self.auto_client.setItemEnabled(1, False)
        self.language_combo = ComboBox()
        self._choices(self.language_combo, [*LANGUAGES, "跟随系统"])
        self.bind_text(self.language_combo.setAccessibleName, "界面语言")
        self.theme_combo = ComboBox()
        self._choices(self.theme_combo, ["跟随系统", "浅色", "深色"])
        for name, rows in (
            ("连接与访问", (
                ("服务端口", "客户端使用此端口连接服务。", self.port_spin),
                (*access, self.lan_switch),
            )),
            ("使用偏好", (
                ("服务就绪后", "仅在从此处启动服务时自动打开客户端。", self.auto_client),
                ("界面语言", "仅更改启动器的显示语言。", self.language_combo),
                ("界面主题", "立即应用到启动器。", self.theme_combo),
            )),
        ):
            column.addWidget(label(name, "section"))
            box = panel()
            group = layout(box, pad=(20, 15, 20, 15), gap=15)
            for title, desc, control in rows:
                row = layout(row=True)
                text = layout(gap=5)
                text.addWidget(label(title, "metric"))
                text.addWidget(label(desc, "muted", wrap=True))
                row.addLayout(text, 1)
                self.bind_text(control.setAccessibleName, title)
                control.setMinimumWidth(166)
                row.addWidget(control)
                group.addLayout(row)
            if self.launcher and name == "连接与访问":
                self._lan_settings(group)
            column.addWidget(box)
        column.addWidget(label("请先停止此控制台启动的服务，再修改连接和自动打开设置。", "muted", wrap=True))
        if self.download_settings:
            self._download_settings(column)
        column.addStretch()

    def _download_settings(self, column):
        column.addWidget(label("组件下载", "section"))
        box = panel()
        group = layout(box, pad=18, gap=12)
        self.source_combos = {}
        for family, title, choices in (
            ("pypi", "Python 依赖包", ["PyPI · 官方", "清华大学", "中国科学技术大学", "阿里云", "上海交通大学", "Kakao"]),
            ("python", "Python 解释器", ["Astral · 官方", "GitHub", "中国科学技术大学", "南京大学"]),
            ("uv", "uv 工具", ["GitHub · 官方", "Astral CDN"]),
            ("mode", "下载连接", ["跟随系统代理", "直接连接", "仅使用指定代理"]),
        ):
            row = layout(row=True)
            row.addWidget(label(title, "metric"), 1)
            combo = self.source_combos[family] = ComboBox()
            self._choices(combo, choices)
            self.bind_text(combo.setAccessibleName, title)
            combo.setMinimumWidth(224)
            row.addWidget(combo)
            group.addLayout(row)
        self.proxy_url = LineEdit()
        self.proxy_url.setPlaceholderText("http://127.0.0.1:7890")
        self.bind_text(self.proxy_url.setAccessibleName, "下载代理地址")
        group.addWidget(self.proxy_url)
        self.network_hint = label("", "muted", wrap=True)
        group.addWidget(self.network_hint)
        group.addWidget(label("仅影响组件下载。CUDA 依赖使用 PyTorch 专用源。", "muted", wrap=True))
        self.uv_button = self._caption(PushButton(Icon.DOWNLOAD, "检查并下载 uv"))
        self.python_button = self._caption(PushButton(Icon.DOWNLOAD, "下载 Python 归档"))
        self.cancel_download = self._caption(PushButton("取消下载"))
        self.cancel_download.hide()
        actions = layout(row=True)
        for button in (self.uv_button, self.python_button, self.cancel_download):
            actions.addWidget(button)
        group.addLayout(actions)
        self.weight_buttons = {}
        self.bank_row = QWidget()
        row = QHBoxLayout(self.bank_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.bank_combo = ComboBox()
        self.bank_apply = self._caption(PushButton("准备权重"))
        row.addWidget(self.bank_combo, 1)
        row.addWidget(self.bank_apply)
        self.bank_row.hide()
        if self.launcher:
            for name in ("hubert_base.pt", "content_vec_500.onnx", "rmvpe.onnx", "rmvpe.pt",
                         "rvc-upstream-hubert-base/config.json",
                         "rvc-upstream-hubert-base/preprocessor_config.json",
                         "rvc-upstream-hubert-base/pytorch_model.bin"):
                button = PushButton(Icon.DOWNLOAD, "")
                button.setToolTip(name)
                button.hide()
                self.weight_buttons[name] = button
                group.addWidget(button)
        group.addWidget(self.bank_row)
        group.addWidget(label("只在点击后下载。Python 归档仅缓存，不替换正在运行的解释器。", "muted", wrap=True))
        self.uv_note = label("仅从 wheel 安装依赖时需要。", "muted", wrap=True)
        group.addWidget(self.uv_note)
        column.addWidget(box)

    def _about(self):
        dialog = AboutDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def apply_theme(self):
        dark = isDarkTheme()
        base, surface, border, ink, soft = (
            ("#101b26", "#192836", "#283b4b", "#eff6ff", "#acbfd0") if dark else
            ("#f2f7fc", "#ffffff", "#dce8f1", "#142e47", "#536b81")
        )
        bar = self.titleBar
        for control in (bar.minBtn, bar.maxBtn, bar.closeBtn):
            control.setNormalColor(QColor(ink))
            if control is not bar.closeBtn:
                control.setHoverColor(QColor(ink))
                control.setPressedColor(QColor(ink))
                control.setHoverBackgroundColor(QColor("#274354" if dark else "#d8edf5"))
                control.setPressedBackgroundColor(QColor("#315368" if dark else "#bfdfef"))
        self.setStyleSheet(f"""
            #shell, #canvas, QScrollArea {{ background: {base}; }}
            #shell {{ border: 1px solid {border}; }}
            {SCROLL_STYLE}
            #panel {{ background: {surface}; border: 1px solid {border}; border-radius: 14px; }}
            #divider {{ background: {border}; min-width: 1px; max-width: 1px; }}
            #side {{ background: #10253d; }}
            QLabel {{ font-family: "Microsoft YaHei UI"; font-size: 14px; color: {ink}; background: transparent; }}
            #title {{ font-size: 25px; font-weight: bold; }}
            #section {{ font-size: 18px; font-weight: bold; }}
            #lanUrl {{ font: bold 16px "Segoe UI"; }}
            #stat {{ font: bold 19px "Segoe UI"; }}
            #metric {{ font-weight: bold; }}
            #muted, #small {{ color: {soft}; font-size: 13px; }}
            #small {{ font-size: 12px; }}
            #number {{ font: bold 28px "Segoe UI"; color: {ink}; }}
            #brand {{ font: bold 19px "Segoe UI"; color: #f4fbff; }}
            #tag {{ font-size: 12px; font-weight: bold; color: #67e8f2; }}
            #address {{ font: 14px "Segoe UI"; color: #e0f0f7; }}
            #sideHint {{ font-size: 12px; color: #91abbd; }}
            #nav, #copy {{ text-align: left; padding: 13px 12px; color: #bdd1dc;
                          border: none; border-radius: 9px; font: 15px "Microsoft YaHei UI"; }}
            #copy {{ padding: 7px; }}
            #nav:hover, #copy:hover {{ background: #1a3c55; }}
            #nav:checked {{ color: #89f4ff; font-weight: bold; background: #134961;
                            border-left: 3px solid #67e8f2; padding-left: 9px; }}
            #nav:focus, #copy:focus {{ outline: 1px solid #67e8f2; }}
            #badge {{ color: #79f7d5; font-size: 13px; font-weight: bold; }}
            #owner {{ color: #a8c5d3; font-size: 13px; }}
            #heroTitle {{ color: white; font-size: 29px; font-weight: bold; }}
            #detail {{ color: #c4dce3; }}
            #cta, #ghost {{ border: 1px solid #67e8f2; border-radius: 9px; background: #67e8f2;
                             font: bold 14px "Microsoft YaHei UI"; color: #092c42; padding: 10px 16px; }}
            #cta:hover {{ background: #a3f6ff; }}
            #cta:pressed {{ background: #42c8db; }}
            #ghost {{ border-color: #6387a2; background: #1c4565; color: white; }}
            #ghost:hover {{ background: #245b7e; }}
            #ghost:pressed {{ background: #112f49; }}
            #cta:focus, #ghost:focus {{ border-color: white; }}
            #cta:disabled, #ghost:disabled {{ background: #33505e; border-color: #33505e; color: #aec0c5; }}
            #good {{ color: {"#60dfbc" if dark else "#087967"}; }}
            #warn {{ color: {"#ffbd79" if dark else "#aa570e"}; }}
        """)
        for terminal in self.findChildren(PlainTextEdit, "terminal"):
            terminal.setStyleSheet("#terminal { background: #101f2c; color: #cce7eb; border: none; "
                                   "border-radius: 12px; padding: 14px; font: 14px 'Consolas','Microsoft YaHei UI'; }")

    def show_certificate(self, lan):
        dialog = MessageBoxBase(self)
        dialog.widget.setFixedWidth(min(self.width() - 100, 620))
        dialog.hideCancelButton()
        dialog.yesButton.setText(self.translated("确定"))
        dialog.viewLayout.addWidget(label(self.translated("验证证书"), "section"))
        dialog.viewLayout.addWidget(label(self.translated(
            "只将下方的 .cer 公钥证书提供给客户端。信任前，请比对 SHA-256 指纹。"), wrap=True))
        details = PlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(f"{lan.certificate_path}\n\nSHA-256\n{lan.certificate_sha256}")
        details.setAccessibleName(self.translated("证书路径和指纹"))
        dialog.viewLayout.addWidget(details)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
