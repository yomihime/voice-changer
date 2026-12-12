"""Fluent presentation layer; process and network work lives in runtime.py."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel, CardWidget, ComboBox, FluentIcon, FluentWindow,
    IconWidget, PrimaryPushButton, PushButton, ScrollArea, SpinBox,
    PlainTextEdit, StrongBodyLabel, SubtitleLabel, SwitchButton, TitleLabel,
    TransparentToolButton,
)


def caption(text, parent=None):
    label = CaptionLabel(text, parent)
    label.setWordWrap(True)
    label.setTextColor("#58617b", "#bdc6de")
    return label


def card(parent=None):
    widget = CardWidget(parent)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(14)
    return widget, layout


class VoiceMark(QWidget):
    """Static wave mark, matching the desktop client's violet accent."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(60, 60)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, 60, 60)
        gradient.setColorAt(0, QColor("#8257ee"))
        gradient.setColorAt(1, QColor("#503bd3"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(0, 0, 60, 60, 17, 17)
        painter.setPen(QPen(QColor("white"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i, h in enumerate((5, 13, 8, 18, 6)):
            painter.drawLine(14 + i * 8, 30 - h, 14 + i * 8, 30 + h)


class ServerWindowView(FluentWindow):
    """Widgets and layout only, so preview never needs a running server."""

    def __init__(self):
        super().__init__()
        self.setMicaEffectEnabled(False)
        self.setWindowTitle("Voice Changer Server")
        self.setWindowIcon(FluentIcon.MICROPHONE.icon())
        self.resize(1050, 760)
        self.setMinimumSize(820, 600)
        self.navigationInterface.setExpandWidth(190)
        self.dashboard = self._dashboard()
        self.settings_page = self._settings()
        self.addSubInterface(self.dashboard, FluentIcon.HOME, "服务概览")
        self.addSubInterface(self.settings_page, FluentIcon.SETTING, "启动设置")
        self.switchTo(self.dashboard)

    def _page(self, name, title, description):
        scroll = ScrollArea(self)
        scroll.setObjectName(name)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        scroll.setWidget(content)
        scroll.enableTransparentBackground()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(16)
        heading = QHBoxLayout()
        heading.addWidget(TitleLabel(title))
        heading.addStretch()
        layout.addLayout(heading)
        if description:
            layout.addWidget(caption(description))
        return scroll, layout, heading

    def _dashboard(self):
        page, layout, header = self._page("serverDashboard", "服务概览", "")
        self.status_badge = StrongBodyLabel("●  待机")
        header.addWidget(self.status_badge)
        header.addSpacing(10)
        self.settings_button = PushButton(FluentIcon.SETTING, "启动设置")
        self.settings_button.clicked.connect(lambda: self.switchTo(self.settings_page))
        header.addWidget(self.settings_button)
        status_card, status_layout = card()
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(VoiceMark())
        titles = QVBoxLayout()
        titles.setSpacing(6)
        self.status_title = SubtitleLabel("尚未启动")
        titles.addWidget(self.status_title)
        self.status_detail = caption("启动服务后，即可在本机连接变声客户端。")
        self.status_detail.setTextFormat(Qt.TextFormat.PlainText)
        titles.addWidget(self.status_detail)
        top.addLayout(titles, 1)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.start_button = PrimaryPushButton(FluentIcon.PLAY, "启动服务")
        self.stop_button = PushButton(FluentIcon.PAUSE, "停止服务")
        self.client_button = PrimaryPushButton(FluentIcon.LINK, "打开网页版")
        for button in (self.stop_button, self.start_button, self.client_button):
            button.setMinimumHeight(40)
            actions.addWidget(button)
        top.addLayout(actions)
        status_layout.addLayout(top)
        layout.addWidget(status_card)

        facts = QHBoxLayout()
        facts.setSpacing(14)
        self.copy_url_button = TransparentToolButton(FluentIcon.COPY)
        self.copy_url_button.setToolTip("复制服务地址")
        self.copy_url_button.setAccessibleName("复制服务地址")
        self.address_value = self._fact(facts, "本机地址", "127.0.0.1:18888", FluentIcon.LINK, self.copy_url_button)
        self.owner_value = self._fact(facts, "服务进程", "未启动", FluentIcon.APPLICATION)
        self.model_value = self._fact(facts, "变声模型", "等待服务", FluentIcon.MUSIC)
        self.device_value = self._fact(facts, "推理设备", "等待服务", FluentIcon.IOT)
        layout.addLayout(facts)

        log_card, log_layout = card()
        log_header = QHBoxLayout()
        log_header.addWidget(StrongBodyLabel("运行日志"))
        log_header.addSpacing(6)
        self.log_note = caption("最近 240 行")
        log_header.addWidget(self.log_note)
        log_header.addStretch()
        self.pause_button = PushButton(FluentIcon.PAUSE, "暂停滚动")
        self.pause_button.setCheckable(True)
        self.pause_button.setToolTip("暂停或继续更新日志，不影响变声服务")
        self.log_folder_button = PushButton(FluentIcon.FOLDER, "日志目录")
        log_header.addWidget(self.pause_button)
        log_header.addWidget(self.log_folder_button)
        log_layout.addLayout(log_header)
        self.logs = PlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setLineWrapMode(PlainTextEdit.LineWrapMode.NoWrap)
        self.logs.setMinimumHeight(130)
        self.logs.document().setMaximumBlockCount(240)
        self.logs.setPlaceholderText("服务启动后的输出将显示在这里。")
        log_font = QFont("Consolas", 10)
        log_font.setFamilies(["Consolas", "Microsoft YaHei UI"])
        self.logs.setFont(log_font)
        log_layout.addWidget(self.logs, 1)
        layout.addWidget(log_card, 1)
        self.tray_hint = caption("关闭窗口后服务继续在托盘运行。右键托盘图标可退出控制台。")
        layout.addWidget(self.tray_hint)
        return page

    def _fact(self, layout, title, value, icon, action=None):
        widget, content = card()
        content.setContentsMargins(16, 10, 16, 16)
        content.setSpacing(4)
        row = QHBoxLayout()
        symbol = IconWidget(icon)
        symbol.setFixedSize(16, 16)
        row.addWidget(symbol)
        row.addWidget(caption(title))
        row.addStretch()
        if action:
            action.setFixedSize(30, 30)
            row.addWidget(action)
        else:
            row.addStrut(30)
        content.addLayout(row)
        label = StrongBodyLabel(value)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        content.addWidget(label)
        layout.addWidget(widget, 1)
        return label

    def _settings(self):
        page, layout, _ = self._page("serverSettings", "启动设置", "连接设置会自动保存，在下次启动服务时生效。")
        connection, content = card()
        content.addWidget(SubtitleLabel("连接与启动"))
        self.port_spin = SpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(18888)
        self.port_spin.setFixedWidth(140)
        self._setting(content, "服务端口", "客户端通过此端口连接本机服务。", self.port_spin)
        self.lan_switch = SwitchButton()
        self._setting(content, "允许局域网连接", "默认启动本机 Host。开启后改用兼容服务，监听所有网卡，仅限可信网络。", self.lan_switch)
        self.download_switch = SwitchButton()
        self._setting(content, "跳过权重下载", "仅适用于局域网兼容服务。本机 Host 始终使用本地权重。", self.download_switch)
        self.client_switch = SwitchButton()
        self._setting(content, "就绪后打开网页版", "当本控制台启动的服务就绪时，自动打开一次默认浏览器。", self.client_switch)
        layout.addWidget(connection)
        appearance, content = card()
        content.addWidget(SubtitleLabel("外观"))
        self.theme_combo = ComboBox()
        self.theme_combo.addItems(["跟随系统", "浅色", "深色"])
        self.theme_combo.setFixedWidth(140)
        self._setting(content, "界面主题", "选择适合当前环境的显示方式。", self.theme_combo)
        layout.addWidget(appearance)
        layout.addWidget(caption("控制台只会停止由它启动的服务。已在其他窗口运行的服务会显示为外部进程。"))
        layout.addStretch()
        return page

    def _setting(self, layout, title, description, control):
        control.setAccessibleName(title)
        if isinstance(control, SwitchButton):
            control.setOnText("开启")
            control.setOffText("关闭")
        row = QHBoxLayout()
        row.setContentsMargins(0, 10, 0, 10)
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(StrongBodyLabel(title))
        text.addWidget(caption(description))
        row.addLayout(text, 1)
        row.addSpacing(24)
        row.addWidget(control)
        layout.addLayout(row)
