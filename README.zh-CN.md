# VCClient

[日本語](README.md) · 简体中文 · [English](README.en.md)

今天，想用什么声音说一句「欢迎回来」呢？

VCClient 是一款 Windows 实时变声工具。可以开着麦克风聊天，也可以拿同一小段 WAV 换几种音色听听，慢慢挑出最喜欢的那一个。

Windows x64 · [v1.0.0-rc.1 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.1)　｜　[安装包选择](docs/desktop-updates.zh-CN.md) · [常见问题](docs/faq.zh-CN.md)

**[下载 Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.1/voice-changer-desktop-1.0.0-rc.1-windows-x64.zip)** · [使用指南](docs/README.zh-CN.md) · [简单架构](docs/architecture.zh-CN.md)

[RC 1 更新说明](docs/development/rc1-notes.md#zh)　更新 Client 和 Server 后，记得在 Server 的「组件」里单独把 Hybrid 更新到 **1.18.0-rc.1**。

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

## 先试着说一句吧

一台 Windows x64 电脑，下载 **Desktop ZIP** 就有 Client 和 Server 了。再准备一个你有权使用的音色模型，跟着下面三步试试吧。

1. 从[发布页](https://github.com/yomihime/voice-changer/releases)选择 [`voice-changer-desktop-1.0.0-rc.1-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.1/voice-changer-desktop-1.0.0-rc.1-windows-x64.zip)，解压后打开 `Start.bat`。
2. 在 **Server** 的「组件」里准备 Python、uv、**RVC Hybrid** 和所需权重。所有下载都由你手动开始。
3. 启动服务，在 **Client** 的「模型管理」里导入音色。选好麦克风和主输出，监听选耳机，音量调小一点。开始变声，试着说一句「欢迎回来」吧。

有兼容的 NVIDIA 显卡，想直接用标准 RVC v2 PTH 时，先选 **PyTorch CUDA** 就好。

[首次配置](docs/windows-setup.zh-CN.md) · [音质与速度对比](docs/development/voice-score.zh-CN.md) · [更新方法](docs/desktop-updates.zh-CN.md)

## 想把声音调得更合心意

轻声说话时总有几个字不见了？先关掉噪声门。使用 NVIDIA AFX 的话，停止变声后也可以试试「仅输入」里的「轻声保护」。

先选 200 ms。让平常玩的游戏一起运行，声音连贯再试试 160 ms、120 ms。

[边玩游戏边调延迟](docs/hybrid.zh-CN.md) · [遇到问题](docs/faq.zh-CN.md)

## 把变声交给另一台电脑

想给游戏多留一点算力？麦克风和耳机继续接在游戏电脑上，把[变声交给局域网里的另一台电脑](docs/server-gui.zh-CN.md)就好。

![Client 通过 HTTPS 发送麦克风原声，另一台电脑的 Host 交给 Worker 变声，再将结果送回 Client 输出和监听](docs/images/lan-zh-CN.svg)

用 [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md) 跑 RVC 时，[最多可以同时连接 5 路](docs/server-gui.zh-CN.md#shared-lan)。每个 [Client](https://github.com/yomihime/voice-changer-client) 都能自己选音色、调音高，清缓冲也只会清掉自己这一份。

[声音从哪里来，又去了哪里](docs/architecture.zh-CN.md) · [声音和速度对比](docs/development/voice-score.zh-CN.md) · [哪些地方变快了](docs/development/hybrid-optimizations.zh-CN.md)

## 常用设置

- **模型**　各引擎共享槽位。标为“不支持”的模型需换用兼容引擎。Hybrid 1.15.0 起支持直接导入 Beatrice V2 rc.0 ZIP，默认优先 OpenVINO CPU，核显可在「推理设置」中选择 OpenVINO GPU。旧版自研引擎较慢，使用旧版时建议改用[原版](https://github.com/w-okada/voice-changer)。
- **实验性设备**　Intel NPU 和 ROCm 仅供试用，需要兼容环境。[查看条件](docs/hybrid-reference.md#experimental-devices)
- **外观**　两端默认跟随系统语言，支持简体中文、日文和英文，其他语言回退到日文。手动选择的语言、明暗和配色会分别自动保存。

同样一声「啊」，怎么就换了一副嗓音？来 [RVC 声音实验室](https://yomihime.github.io/rvc-sound-lab/zh-CN.html) 看看声音怎样穿过神经网络，或是动手[做一台小变声器](https://yomihime.github.io/rvc-sound-lab/zh-CN.html#maker)。打开浏览器就能试。

本项目由 yomihime 基于 w-okada 的 VCClient 独立维护。[使用指南](docs/README.zh-CN.md) · [使用条款](README.md#利用規約) · [许可证](LICENSE)


项目代码使用 [MIT 许可证](LICENSE)。想把喜欢的声音用在直播或作品里，也请先看一眼音色自己的使用条款。[组件与来源](LICENSE-NOTICE)
