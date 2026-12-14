# Voice Changer Server

服务端控制台使用 **PyQt6 + PyQt6-Fluent-Widgets 社区版**（Python 模块名 `qfluentwidgets`）。
它负责管理 Python 变声服务。本机模式通过 `scripts/launch.py` 启动 Host 和 VCC Worker，可供原生客户端、Tauri 和浏览器使用。
“网页版”会在默认浏览器中打开兼容页面。首次使用默认不自动打开浏览器，已有设置保持不变。

在「启动设置」→「使用偏好」→「界面语言」中选择简体中文、日本語或 English。切换立即生效并自动保存，无需重启服务。首次使用默认显示简体中文。同一处的「界面主题」可以选择跟随系统、浅色或深色。客户端和启动器分别保存语言和主题，服务日志和许可证正文保留原文。

## 启动与依赖

**轻量版**　首次使用时解压启动器，把可信的 VCC 引擎包和运行环境包一起放在 `packages\` 或启动器旁边。双击 `StartServerGUI.bat`，在「离线组件」里选择引擎，核对匹配的环境后安装。运行环境不能单独激活。缺少权重时，按组件页提示放入数据目录的 `resources\pretrain\`。

更新或回退前先停止服务。环境要求相同时，只需提供新引擎包，页面会提示复用。回退会同时恢复引擎、对应环境和服务配置。模型与权重独立保留。未安装引擎时可以单独运行 Host。[离线安装、工具选择和命令行操作](windows-setup.md#offline-launcher)

**源码版和完整包**

双击根目录的 [StartServerGUI.bat](../StartServerGUI.bat) 打开控制台。原命令 `.\StartServer.bat -Gui` 也可使用。直接双击 `StartServer.bat` 可只运行命令行服务。
也可双击 `scripts/windows/server-gui-windows.bat`。保留的 `scripts/server-gui.ps1` 只负责选择解释器、
检查依赖和转发参数；界面已经完全移至 Python / Qt，没有并行维护的 WinForms 界面。

源码环境缺少 UI 依赖时，入口会安装 `server/requirements/windows-gui.lock` 中校验哈希的固定版本。
这个过程不安装 CUDA 依赖或加载模型；点击“启动服务”才进入已有服务安装与启动流程。
完整安装同时同步 CUDA 与 GUI 两份锁文件；portable 分发包含 GUI 源码、Qt plugins、DLL 和依赖许可证。

```powershell
.venv\Scripts\python.exe scripts/manage.py gui-install
.venv\Scripts\python.exe scripts/server_gui.py
```

## 关于与许可证

点击“启动设置”右上角的 ⓘ，可查看运行环境、项目许可、附加声明、RVC 和已安装的主要界面组件许可。切换下拉选项查看对应原文，按 Esc 关闭。模型和权重另有各自的许可条款。

## 启动和恢复

1. 在“启动设置”里确认端口和连接方式。默认只允许本机访问。切换到“控制台”，再点“启动服务”。
2. Host 和推理进程都就绪后，可打开 C++ 客户端或网页版。尚未加载模型时，可以先打开客户端选模型。“服务就绪后”可设置为不自动打开、网页版或 C++ 客户端。自动打开仅在本控制台启动服务后触发一次。
3. C++ 客户端会收到当前端口。源码版先运行 `client\frontend\native\Build.bat`，启动器优先查找 `client/frontend/build/native-x64/VoiceChangerNative.exe`。使用服务端分发包时，可将单独构建的 `VoiceChangerNative.exe` 放在启动脚本旁。停止服务不会关闭客户端。开启局域网兼容模式后，自动打开 C++ 的选项会重置为不自动打开。
4. 如果只有推理进程不可用，请查看退出码和“Host / Worker”日志。处理依赖、权重或文件问题后，点“重启推理进程”可保留 Host 和端口。仅对本控制台创建的同一 Host 实例开放此操作。恢复后需要在客户端重新开始变声。

## 读懂控制台

- 先看顶部操作区。端口被占用时可直接切换到启动设置，Worker 异常时可以单独恢复。Host 就绪但未加载模型时，请先在客户端选择模型。
- “系统资源”只在控制台可见时采样，每 2 秒更新一次，保留最近 30 个点。CPU 和内存为整机数据。GPU 与显存通过 NVIDIA 驱动的 NVML 读取第 0 张物理卡，可能与推理设备编号不同。无法读取时显示“—”。
- “推理统计”来自 Host 的 Worker 快照，包含平均耗时、P95 耗时、失败次数、已分配显存。P95 表示约 95% 的统计样本耗时不超过该值。这里不计设备和播放缓冲延迟。兼容服务和暂时没有数据的指标显示“—”。

## 环境检查

进入页面自动核对 Python、两份锁文件中的依赖版本、Worker 入口、常用 RVC 权重文件与原生客户端。扫描只读，文件存在不代表模型可推理。可选的 Official 权重缺失不影响 Legacy。当前 Legacy 常用的 HuBERT 和 ContentVec 需要 hubert_base.pt。在原生客户端「模型设置 → 嵌入器覆盖」选择 ContentVec 500 时，另需 content_vec_500.onnx。它用于特征提取，与变声模型本身是否为 ONNX 无关。

请先停止服务。点击“验证 CUDA 和 ONNX”使用临时目录和合成数据运行推理环境测试，结果显示在下方。验证会短暂使用显卡，不加载个人音色，不启用音频设备。

源码版的“修复依赖”需要项目的 Python 3.12 虚拟环境和 uv。先关闭其他使用同一环境的服务。确认后按两份锁文件及哈希安装缺失或版本不符的依赖，再运行验证。下载可能达到数 GB。不会主动清理无关包，也不会安装驱动或下载模型与权重。便携版请从完整分发包恢复。

## 操作

- 服务概览显示本机地址、进程归属、模型槽位和推理设备。点击地址旁的图标可复制链接。
- 可切换全部日志、Host / Worker、启动输出和错误输出。点击“打开日志目录”可打开所选日志的目录。日志最多展示 240 行。“暂停更新”会暂停刷新日志，不影响推理。查找关键词时自动暂停，按回车跳到下一处，点击“继续更新”恢复。切至设置页、环境检查页或收起窗口时暂停读取日志，稳定运行时状态轮询间隔从前台的 3 秒延长至托盘的 15 秒。启动过程中仍快速检查服务状态。
- 本机模式仅监听 `127.0.0.1`，始终使用本地权重。启动前请按 [Windows 指南](windows-setup.md) 准备模型资源。
- 开启局域网连接会切换到旧版兼容服务，监听所有网卡，适合可信网络中的兼容客户端。此模式可选择跳过权重下载。C++ 客户端跨电脑连接请单独使用 [StartServerLAN.bat](../StartServerLAN.bat)，按[原生客户端局域网步骤](windows-setup.md#native-lan)核对证书并粘贴连接码。只有加上 `--lan-server-device` 才允许远程控制服务器音频设备。
- 网络和进程操作在后台执行。本机模式优先通过专属管道通知启动器关闭 Host。只有控制台自己创建并核验身份的进程树可以停止。
- 连接外部服务时，可以查看状态与打开客户端，无法停止服务或重启其推理进程。
- 托盘图标可用时，点「×」会隐藏窗口并保持服务运行。右键点击托盘图标，选择「退出控制台」。如果本控制台启动的服务仍在运行，退出前会询问是否停止该服务。
- 端口、局域网设置、跳过下载、就绪后打开的客户端、语言和主题会保存到 `.runtime/server-gui/settings.json`，兼容旧配置。启动器日志位于同目录，Host 日志在 `.runtime/launcher/host-端口.log`。

## 开发边界与测试

| 文件 | 职责 |
| --- | --- |
| `scripts/server_gui.py` | 可执行入口与启动错误报告 |
| `scripts/server_gui/view.py` | Fluent 组件、布局和展示 |
| `scripts/server_gui/i18n.py` | 中日英界面文案、状态与提示的翻译 |
| `scripts/server_gui/diagnostics.py` | 系统采样、环境扫描和推理验证 |
| `scripts/server_gui/app.py` | Qt 事件、异步操作、托盘与退出 |
| `scripts/server_gui/runtime.py` | 无 Qt 的设置、端点探测、进程身份与日志读取 |

```powershell
.venv\Scripts\python.exe scripts/server_gui.py --self-test
.venv\Scripts\python.exe scripts/server_gui.py --preview .runtime/server-gui-fluent-preview.png
.venv\Scripts\python.exe -m unittest discover -s scripts/tests
```

`--preview` 和 `--self-test` 不创建控制器、托盘或定时器，不探测网络、不加载真实模型、不读写个人设置。
预览中的在线状态是展示样例。真实服务和音频设备需另行测试。

## 依赖来源与许可证

- [PyQt6-Fluent-Widgets 1.11.3](https://pypi.org/project/PyQt6-Fluent-Widgets/1.11.3/)：仅使用社区版。
  [官方项目](https://github.com/zhiyiYo/PyQt-Fluent-Widgets#license)标明 GPLv3，并对商业使用提供单独授权说明；不是 MIT/BSD 依赖。
- [PyQt6](https://www.riverbankcomputing.com/commercial/license-faq)：GPLv3 / 商业授权。
- Qt、Frameless Window、darkdetect、psutil、pywin32 等许可证随安装的依赖保留；
  分发时不能仅以仓库根目录的 MIT LICENSE 代替这些依赖各自的许可。

本次未引入 Pro 组件，也不改变仓库其他源码原有的许可声明。
