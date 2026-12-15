# Voice Changer Server

Windows 默认使用 C++ 启动器。原生版解压后打开 `VoiceChangerServer.exe`，即使没有 Python 也能打开组件页。可选择本地 CPython 3.12.14 x64、导入指定归档，或手动点击下载。源码版先执行 `Build.bat -NativeServer`，再运行 `StartServer.bat`。源码中的原生启动器默认管理 `.runtime/offline` 的独立插件环境。

两种启动器应分目录解压。服务停止后再切换引擎、更新、回退或导入迁移包。VCC、独立 Official RVC 和 [Hybrid](hybrid.md) 共用模型库，分别保存配置，同一时间只激活一款引擎。迁移包只带当前引擎及重建推理环境所需的文件。模型、权重、录音和个人设置请单独保管。

## 原生启动器

- 顶栏的「中 / JA / EN」和「设置」都可以切换语言。语言、主题和关闭偏好会自动保存。下载源和代理需点击「保存下载设置」。
- 启动后可从托盘打开主窗口。首次点「×」可选择最小化到托盘或退出。勾选「下次不再询问」后，可从设置或托盘右键菜单改回「每次询问」。退出只停止此窗口启动的服务。
- 「局域网」默认仅本机。停止服务后选择私网地址、设置端口并保存，重新启动服务后再获取配对码。远程控制服务器音频设备需要单独授权。

### 多个客户端共用 Hybrid

1. 停止服务，在「推理策略」中选择特征提取、音高检测和解码各自允许使用的设备。要使用 OpenVINO 检测到的显卡，打开对应阶段的「OpenVINO GPU」。常用的推理配置和模型槽可以提前加载，启动时间和内存占用也会增加。
2. 启动服务，打开「共享会话」查看当前负载、调整人数上限或停止指定会话。最多可接入 5 个会话，实际可用数量取决于模型、设备和负载。即使还有空位，过载时也可能暂时拒绝新请求。
3. 客户端按 F5 刷新，停止变声后从「独占」切换到「共享」。客户端在服务器允许的范围内选择模型、设备和精度。只想清理自己的缓冲时按 F7，不必重启服务。
4. 跨电脑使用时还需完成 HTTPS 配对，并在「共享会话」中开启「局域网共享」。关闭该权限会结束远程共享会话。服务重启后，上限恢复为 5，局域网共享默认关闭。

## 手动使用 Python 启动器

Python 版继续维护。Windows 用户可自行准备环境后运行 `StartServer.bat -Python`，或用 `Build.bat -PythonLauncher` 单独构建。默认 Windows 包不包含 Qt，缺少原生程序时不会自动改用 Python 界面。以下界面说明针对 Python 版。

Python 服务端控制台使用 **PyQt6 + PyQt6-Fluent-Widgets 社区版**（Python 模块名 `qfluentwidgets`）。
Windows 托管模式与原生版共用 `vcctl` 和插件目录。独立运行 `scripts/launch.py` 时可使用原有的本地 VCC 环境。
“网页版”会在默认浏览器中打开兼容页面。首次使用默认不自动打开浏览器，已有设置保持不变。

在「启动设置」→「使用偏好」→「界面语言」中选择简体中文、日本語或 English。切换立即生效并自动保存，无需重启服务。首次使用默认显示简体中文。同一处的「界面主题」可以选择跟随系统、浅色或深色。客户端和启动器分别保存语言和主题，服务日志和许可证正文保留原文。

## 组件下载

在「启动设置」→「组件下载」中分别选择 Python、uv 和普通 Python 依赖包的来源。默认使用官方源。CUDA 版 PyTorch 使用对应的专用源。启动器按锁定的版本和摘要检查文件，镜像缺包时可切回官方源。

「下载连接」可选择跟随系统代理、直接连接或仅使用指定代理。选择「仅使用指定代理」后填写地址和端口，例如 `http://127.0.0.1:7890`。不接受带账号密码的地址。代理不可用时下载停止，已有的本地包和缓存仍可用。设置自动保存在数据目录，只影响组件下载，不改变系统代理、音频连接或源码版的安装脚本。

启动、扫描、检查连接和加载模型都不会下载文件。停止服务后可点「检查并下载 uv」或「下载 Python 归档」。已有匹配的工具或缓存时直接复用。Python 归档只存入缓存，不替换运行中的解释器。可在下载时取消，再次点击时会尝试续传。使用预构建环境包无需下载 uv。

轻量版安装 VCC 后，缺少的 `hubert_base.pt`、`rmvpe.onnx` 和 `rmvpe.pt` 会分别显示下载按钮和大小上限。默认检测器使用 `rmvpe.onnx`，切换至 PyTorch 版 RMVPE 时才需要 `rmvpe.pt`。只点击需要的文件。若已自行准备，可放入数据目录的 `resources/pretrain/` 后重新扫描。启动器不会覆盖已有权重。其他权重请按模型要求手动放置。

## 启动与依赖

**轻量版**　将可信的引擎 ZIP 放在 `packages\` 中。有匹配的预构建运行环境 ZIP 时，放入同一目录后安装引擎。没有运行环境时先准备 uv，选择引擎包预览依赖和下载量，确认下载后再安装生成的 ZIP。独立 Official RVC 使用 PTH 模型，需要 `rmvpe.pt` 和 `rvc-upstream-hubert-base` 下的三个 HuBERT 文件。组件页可逐项获取。

更新或回退前先停止服务。环境要求相同时，只需提供新引擎包，页面会提示复用。回退会同时恢复引擎、对应环境和服务配置。模型与权重独立保留。未安装引擎时可以单独运行 Host。[离线安装、工具选择和命令行操作](windows-setup.md#offline-launcher)

**源码版和完整包**

源码版运行 `StartServer.bat -Python` 打开 Qt，`StartServer.bat` 打开原生控制台。需要前台运行服务时使用 `StartServer.bat -Console`，自动化部署使用 `vcctl`。

源码版缺少 Python 或界面依赖时，只有在提示框明确选择下载后才会准备 Python、uv、Host 和界面依赖。取消后不会联网。要使用完整推理环境，请另行运行 `scripts/windows/install-windows.bat`。启动服务不会安装推理依赖。
完整安装同时同步 CUDA 与 GUI 两份锁文件；portable 分发包含 GUI 源码、Qt plugins、DLL 和依赖许可证。

```powershell
.venv\Scripts\python.exe scripts/manage.py gui-install
.venv\Scripts\python.exe scripts/server_gui.py
```

### Linux 源码入口

自行准备 Python、PyQt6、PyQt6-Fluent-Widgets、psutil 和所需的服务依赖后，在仓库根目录运行 `python3 scripts/server_gui.py`。界面和本机服务使用当前解释器。Windows 的组件下载、环境修复、旧局域网模式和原生客户端入口仅供 Windows 使用。Linux 环境与音频驱动由使用者准备。

## 关于与许可证

点击“启动设置”右上角的 ⓘ，可查看运行环境、项目许可、附加声明、RVC 和已安装的主要界面组件许可。切换下拉选项查看对应原文，按 Esc 关闭。模型和权重另有各自的许可条款。

## 启动和恢复

1. 在“启动设置”里确认端口和连接方式。默认只允许本机访问。切换到“控制台”，再点“启动服务”。
2. Host 和推理进程都就绪后，可打开 C++ 客户端或网页版。尚未加载模型时，可以先打开客户端选模型。“服务就绪后”可设置为不自动打开、网页版或 C++ 客户端。自动打开仅在本控制台启动服务后触发一次。
3. C++ 客户端会收到当前端口。源码版先运行 `client\frontend\native\Build.bat`，启动器优先查找 `client/frontend/build/native-x64/VoiceChangerNative.exe`。使用服务端分发包时，可将单独构建的 `VoiceChangerNative.exe` 放在启动脚本旁。停止服务不会关闭客户端。使用托管服务时，局域网和本机的客户端共用同一端口。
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
- 在服务停止时选择局域网、私有 IPv4 和端口。原生版在「局域网」页保存，Qt 版在「启动设置」里调整。启动服务后核对证书，点击复制配对码，按[局域网连接步骤](windows-setup.md#native-lan)连接。重新生成或断开会让旧码失效。只有需要远程控制服务端音频设备时才开启对应授权。
- 网络和进程操作在后台执行。本机模式优先通过专属管道通知启动器关闭 Host。只有控制台自己创建并核验身份的进程树可以停止。
- 连接外部服务时，可以查看状态与打开客户端，无法停止服务或重启其推理进程。
- 托盘图标可用时，点「×」会隐藏窗口并保持服务运行。右键点击托盘图标，选择「退出控制台」。如果本控制台启动的服务仍在运行，退出前会询问是否停止该服务。
- 托管服务的端口、局域网地址和设备授权保存在数据目录的 `state/listener.json`，不会保存配对码。主题、语言和启动偏好在 `.runtime/server-gui/settings.json`，Host 日志在数据目录的 `.runtime/launcher/host-端口.log`。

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
