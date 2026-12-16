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

[安装包选择](docs/desktop-updates.zh-CN.md) · [常见问题](docs/faq.zh-CN.md)

## 第一次使用

1. 从[发布页](https://github.com/yomihime/voice-changer/releases)获取桌面版 ZIP，解压后打开 `Start.bat`。
2. 在 **Server → 组件** 准备 Python、uv 和引擎。初次使用推荐 RVC Hybrid。按需安装依赖，添加 ContentVec 和 RMVPE 权重，再启动服务。下载由你手动开始。
3. 在 **Client → 模型管理** 导入有权使用的 RVC v2 模型，选择麦克风和输出设备，开始变声。监听建议用耳机。

## 把变声交给另一台电脑

单机使用时，在同一台电脑上打开 Client 和 Server。想给游戏腾出算力，可以[在局域网内的另一台电脑上启动 Server](docs/server-gui.zh-CN.md)，麦克风和耳机仍接在游戏电脑上。

![Client 通过 HTTPS 发送麦克风原声，另一台电脑的 Host 交给 Worker 变声，再将结果送回 Client 输出和监听](docs/images/lan-zh-CN.svg)

[Client](https://github.com/yomihime/voice-changer-client) 负责选择音色和输出设备。在 Server 上，Host 管理连接，Worker 负责变声。使用 [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md) 时，[多个客户端可以共用一个 Worker](docs/server-gui.zh-CN.md#shared-lan)。各引擎都可以[独立更新和回滚](docs/desktop-updates.zh-CN.md)。

## 常用设置

- **音质与速度**　有 NVIDIA 显卡可先试 CUDA 均衡档。其他设备可选 OpenVINO 或 CPU。[查看对比](docs/development/voice-score.zh-CN.md)
- **模型**　各引擎共享槽位。标为“不支持”的模型需换用兼容引擎。Hybrid 1.15.0 支持直接导入 Beatrice V2 rc.0 ZIP，默认优先 OpenVINO CPU，核显可在「推理设置」中选择 OpenVINO GPU。旧版自研引擎较慢，使用旧版时建议改用[原版](https://github.com/w-okada/voice-changer)。
- **实验性 ROCm**　Hybrid 1.15.0 预留了独占模式下的 MIGraphX 路径。需自行准备兼容环境，Windows 标准包不含此环境。ROCm 和 NPU 均未经过实机验证。[试用与反馈](docs/hybrid-reference.md#experimental-devices)
- **实验性 NPU**　使用 Hybrid 1.14 或更高版本的独占模式。在服务端允许 Intel NPU 后重启服务，检测到设备时可在客户端选择。失败时请改用 CPU 或 GPU。
- **多人使用**　使用 Hybrid RVC 时，每人可以选择自己的音色。[设置共享会话](docs/server-gui.zh-CN.md#shared-lan)
- **外观**　两端默认跟随系统语言，支持简体中文、日文和英文，其他语言回退到日文。手动选择的语言、明暗和配色会分别自动保存。

本项目由 yomihime 基于 w-okada 的 VCClient 独立维护。[使用指南](docs/README.zh-CN.md) · [使用条款](README.md#利用規約) · [许可证](LICENSE)
