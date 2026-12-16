# VCClient

[日本語](README.md) · 简体中文 · [English](README.en.md)

Windows 实时变声工具。选一个喜欢的声音，用麦克风实时变声，或先用 WAV 文件试听。

![Client 实时变声界面，显示输入输出设备、推理耗时和缓冲曲线](docs/images/live-zh-CN.png)

<details>
<summary>查看模型管理、推理设置、Server 和两端的关于页面</summary>

图中音色与负载为示例。

**模型管理**

![模型管理](docs/images/models-zh-CN.png)

**推理设置**

![推理设置](docs/images/compute-zh-CN.png)

**Server 组件**

![Server 组件](docs/images/components-zh-CN.png)

**关于 Client**

![关于 Client](docs/images/client-about-zh-CN.png)

**关于 Server**

![关于 Server](docs/images/server-about-zh-CN.png)

</details>

Windows x64 · [v0.1.0-alpha.1 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v0.1.0-alpha.1)　｜　[安装包选择](docs/desktop-updates.zh-CN.md) · [常见问题](docs/faq.zh-CN.md)

## 第一次使用

**一台 Windows x64 电脑只需先下载 Desktop ZIP。** 音色模型请自行准备。

1. 从[发布页](https://github.com/yomihime/voice-changer/releases)选择 [`voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip)，解压后打开 `Start.bat`。
2. 按 **Server** 的初次设置引导准备 Python、uv、**RVC Hybrid** 和所需权重。下载均由你手动开始。
3. 启动服务，在 **Client → 模型管理** 中导入有权使用的模型。选择麦克风和输出设备，开始变声。

使用 RVC v2 **PTH** 时，先在 Server 的「组件」里安装 [PTH 转换器](docs/windows-setup.zh-CN.md#pth)，再启动服务。已有兼容 ONNX 可跳过这一步。

[首次配置](docs/windows-setup.zh-CN.md) · [音质与速度对比](docs/development/voice-score.zh-CN.md) · [更新方法](docs/desktop-updates.zh-CN.md)

## 把变声交给另一台电脑

单机使用时，在同一台电脑上打开 Client 和 Server。想给游戏腾出算力，可以[在局域网内的另一台电脑上启动 Server](docs/server-gui.zh-CN.md)，麦克风和耳机仍接在游戏电脑上。

![Client 通过 HTTPS 发送麦克风原声，另一台电脑的 Host 交给 Worker 变声，再将结果送回 Client 输出和监听](docs/images/lan-zh-CN.svg)

[Client](https://github.com/yomihime/voice-changer-client) 负责选择音色和输出设备。在 Server 上，Host 管理连接，Worker 负责变声。使用 [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md) 时，[多个客户端可以共用一个 Worker](docs/server-gui.zh-CN.md#shared-lan)。各引擎都可以[独立更新和回滚](docs/desktop-updates.zh-CN.md)。

## 常用设置

- **音质与速度**　有 NVIDIA 显卡可先试 CUDA 均衡档。其他设备可选 OpenVINO 或 CPU。[查看对比](docs/development/voice-score.zh-CN.md)
- **模型**　各引擎共享槽位。标为“不支持”的模型需换用兼容引擎。Hybrid 1.15.0 支持直接导入 Beatrice V2 rc.0 ZIP，默认优先 OpenVINO CPU，核显可在「推理设置」中选择 OpenVINO GPU。旧版自研引擎较慢，使用旧版时建议改用[原版](https://github.com/w-okada/voice-changer)。
- **实验性设备**　Intel NPU 和 ROCm 仅供试用，需要兼容环境。[查看条件](docs/hybrid-reference.md#experimental-devices)
- **多人使用**　使用 Hybrid RVC 时，每人可以选择自己的音色。[设置共享会话](docs/server-gui.zh-CN.md#shared-lan)
- **外观**　两端默认跟随系统语言，支持简体中文、日文和英文，其他语言回退到日文。手动选择的语言、明暗和配色会分别自动保存。

本项目由 yomihime 基于 w-okada 的 VCClient 独立维护。[使用指南](docs/README.zh-CN.md) · [使用条款](README.md#利用規約) · [许可证](LICENSE)
