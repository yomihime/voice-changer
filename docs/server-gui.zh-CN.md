# Voice Changer Server

[主页](../README.zh-CN.md) · [日本語](server-gui.md) · 简体中文 · [English](server-gui.en.md)

打开 `VoiceChangerServer.exe`，完成[首次配置](windows-setup.zh-CN.md)，选择引擎并启动。进度条显示准备状态，出现错误时查看日志。

- **切换引擎**　停止服务，在组件中切换后重新启动。各引擎共享模型槽位。
- **设备权限**　在 Server 允许可用设备，在 Client 选择实际推理设备。
- **托盘**　关闭窗口时选择最小化到托盘，服务会继续运行。
- **语言**　在设置中选择跟随系统、简体中文、日本語或 English。主题、配色和语言自动保存。

<a id="runtime"></a>
## 又遇到喜欢的音色了？

**Hybrid 1.16+ 和配套 Server** 可以随时补装运行时。比如已经用 PyTorch 跑着 PTH，又想试试一个 ONNX 音色，可以这样做。

1. 停止服务，在「组件 → 安装依赖」里选 Hybrid。
2. 保留想继续用的 PyTorch 勾选，再选 ONNX Runtime 或 OpenVINO。看一眼安装计划和下载量，确认后再开始。
3. 在「推理策略」里允许所需的运行时和设备，启动服务。取消授权也会保留已装好的文件。
4. 在 Client 按 F5 刷新，打开[推理设置](hybrid.zh-CN.md#runtime)就能选了。

## 释放磁盘空间

停止服务后打开「组件 → 存储管理」。安全清理会删除下载缓存和已过期的组件，保留模型、设置、其他已安装引擎和回滚版本。以后重新安装可能需要再次下载。

Windows 原生版还可以单独清理 GPU 缓存，清理后首次推理可能变慢。共享文件只计一次。

## 局域网连接

在可信的局域网内，停止服务，在「局域网」页选择内网地址、设置端口并保存。重新启动服务，把配对信息填入 Client。只用一台 Client 远程变声时，保留「独占」即可。

![麦克风和耳机连接 Client，另一台电脑上的 Server 负责变声](images/lan-zh-CN.svg)

图中使用的是客户端的麦克风和输出设备。控制服务器上的音频设备需要引擎支持和单独授权。

局域网客户端可以选择已登记的音色。导入、编辑和删除模型需要在运行 Server 的电脑上打开 Client，通过本机连接操作。

## ROCm（实验性）

Windows 环境下安装 AMD 版 PyTorch 后允许 ROCm 并重启服务。仅限 RVC 独占会话，未在 AMD 实机验证。[准备和限制](hybrid.zh-CN.md)

<a id="shared-lan"></a>
## 多个客户端共用一个 Hybrid Worker

大家可以各自挑音色、调音高，清理缓冲也只影响自己。配置兼容时，几个窗口可以共用已加载的模型，省下重复占用的显存。PyTorch CUDA 也支持共享。

多路声音同时送达、排队时间变长时，可以停止服务，打开「推理策略 → 音高微批处理」，再启动服务。需要支持此功能的 Hybrid 和 Server、全程 PyTorch CUDA 及 CUDA Graph。开启后会额外占用显存，单人使用保持默认关闭就好。

![Host 分别转发 A、B 两路音频，Hybrid Worker 为每路保留独立参数和缓冲，共用兼容的前置模型](images/shared-zh-CN.svg)

1. **Server**　启动 Hybrid，在「共享会话」开启「局域网共享」并设置上限。每次重启服务后都要重新开启。
2. **每台 Client**　完成配对，按 F5 刷新。停止变声，从「独占」切到「共享」，选择音色后开始变声。

最多允许 5 路会话，实际可用路数取决于模型、设备和当前负载。Beatrice 仅支持独占。

[Python 与 Linux 启动方式](server-reference.zh-CN.md#linux-源码入口) · [更新引擎](desktop-updates.zh-CN.md)

[声音从哪里来，又去了哪里](architecture.zh-CN.md) · [遇到问题](faq.zh-CN.md)
